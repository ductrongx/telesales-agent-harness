"""C.6 Copilot on a chat conversation: the agent drafts, a staff member answers.

Mixed into :class:`ChatService`. A conversation is in ``auto`` mode (the default, unchanged)
or ``copilot`` mode. In copilot mode a customer message is drafted by the agent on the same
call (same checkpoint, same tools) but nothing is sent: the customer's message stays
``processing`` until the staff member sends a reply, and a write tool waits for approval.

The pending draft is process-local, like the runtime checkpoint it belongs to.
"""
from __future__ import annotations

import asyncio
import re
from uuid import uuid4

from ecommerce_callcenter_agent.agent.contracts import AgentRequest
from ecommerce_callcenter_agent.agent.copilot import (
    BadEdit, blocking, check_reply, evidence, validate_edits,
)
from ecommerce_callcenter_agent.chat.errors import ChatError

#: Tone presets of "Soạn lại" / "Đổi giọng".
TONE_HINTS = {
    "shorter": "ngắn gọn hơn, tối đa hai câu",
    "softer": "mềm mỏng, lịch sự hơn",
    "warmer": "thân thiện, gần gũi hơn",
    "formal": "trang trọng hơn",
}
_NUMBER = re.compile(r"\d[\d.,:/]*")


class CopilotUnacknowledged(ChatError):
    """A reply with blocking findings was sent without "Vẫn gửi"."""

    def __init__(self, findings: list[dict]):
        super().__init__("copilot_unacknowledged")
        self.findings = findings


def _numbers(text: str) -> list[str]:
    return sorted(match.group().rstrip(".,") for match in _NUMBER.finditer(text or ""))


class CopilotMixin:
    """Copilot methods of the chat service. Needs ``store``, ``runtime``, ``coordinator``."""

    @property
    def _copilot_drafts(self) -> dict[str, dict]:
        drafts = getattr(self, "_copilot_pending", None)
        if drafts is None:
            drafts = self._copilot_pending = {}
        return drafts

    def conversation_mode(self, conversation_id: str) -> str:
        reader = getattr(self.store, "conversation_mode", None)
        return reader(conversation_id) if reader is not None else "auto"

    def _require_copilot_runtime(self) -> None:
        if not hasattr(self.runtime, "copilot_suggest"):
            raise ChatError("copilot_unavailable")

    # ------------------------------------------------------------ mode

    async def set_mode(self, conversation_id: str, mode: str) -> dict:
        conversation = self.store.get_conversation(conversation_id)
        if mode == "copilot":
            self._require_copilot_runtime()
            if conversation["status"] != "active":
                raise ChatError("conversation_closed")
        if mode == "auto" and conversation_id in self._copilot_drafts:
            # A draft or an action is waiting: send, discard or decide first.
            raise ChatError("copilot_pending")
        self.store.set_conversation_mode(conversation_id, mode)
        return await self.copilot_state(conversation_id)

    async def copilot_state(self, conversation_id: str) -> dict:
        self.store.get_conversation(conversation_id)
        return {"mode": self.conversation_mode(conversation_id),
                "pending": await self._pending_view(conversation_id)}

    def check_copilot_mode(self, conversation_id: str) -> None:
        """Voice stays automatic in this version: refuse a turn while copilot is on."""
        if self.conversation_mode(conversation_id) == "copilot":
            raise ChatError("copilot_mode")

    # ------------------------------------------------------------ drafting

    async def _copilot_customer_turn(self, conversation_id: str, *, client_message_id: str,
                                     content: str) -> dict:
        """A customer message in copilot mode: stored, drafted, not answered yet."""
        if conversation_id in self._copilot_drafts:
            existing = self._copilot_drafts[conversation_id]
            if existing.get("client_message_id") != client_message_id:
                raise ChatError("copilot_pending")
        with self.store.transaction():
            incoming = self.store.begin_message(
                conversation_id, client_message_id=client_message_id,
                content=self._protected(conversation_id, content),
                sender_type="customer", sender_id=conversation_id)
        receipt = incoming["receipt"]
        if not incoming["is_new"] or receipt["status"] != "processing":
            return receipt
        message = incoming["message"]
        try:
            async with self._locks.setdefault(conversation_id, asyncio.Lock()):
                current = await self.coordinator.refresh(conversation_id)
                if current["status"] != "active" or current["owner_type"] != "agent":
                    return self.store.finish_message(conversation_id, message["id"])
                self._bind_vault(conversation_id)
                self._started.add(conversation_id)
                draft = await self.runtime.copilot_suggest(AgentRequest(
                    session_id=conversation_id, turn_id=client_message_id, message=content,
                    channel=current["channel"], call_date=current["call_date"],
                    identifiers=self._identifiers(conversation_id, current), input_mode="text"))
                response = draft.get("response")
                if draft["kind"] == "reply" and (response is None or response.status != "completed"):
                    code = (response.error.code if response is not None and response.error
                            else "execution_error")
                    if response is not None and response.status == "staff_owned":
                        return self.store.finish_message(conversation_id, message["id"])
                    return self.store.finish_message(conversation_id, message["id"], error_code=code)
                self._copilot_drafts[conversation_id] = {
                    "message_id": message["id"], "client_message_id": client_message_id,
                    "kind": draft["kind"], "text": draft.get("text"),
                    "suggested": draft.get("text"), "actions": draft.get("actions") or [],
                    "assists": 0, "rewrites": 0, "action_log": [],
                }
        except asyncio.CancelledError:
            self.store.finish_message(conversation_id, message["id"], error_code="turn_interrupted")
            raise
        except ChatError:
            raise
        except Exception:
            return self.store.finish_message(conversation_id, message["id"], error_code="backend_error")
        return receipt

    async def copilot_suggest(self, conversation_id: str, *, text: str) -> dict:
        """The staff member relays what the customer said; the agent drafts the answer."""
        self._require_copilot_runtime()
        if self.conversation_mode(conversation_id) != "copilot":
            raise ChatError("copilot_off")
        receipt = await self._copilot_customer_turn(
            conversation_id, client_message_id=f"copilot-{uuid4().hex}", content=text)
        if conversation_id not in self._copilot_drafts:
            error = (receipt.get("error") or {}).get("code") if isinstance(receipt, dict) else None
            raise ChatError(error or "backend_error")
        return await self._pending_view(conversation_id)

    async def _pending_view(self, conversation_id: str) -> dict | None:
        draft = self._copilot_drafts.get(conversation_id)
        if draft is None:
            return None
        state = await self.runtime.session_state(conversation_id)
        view = {"kind": draft["kind"], "turn_id": draft["client_message_id"],
                "message_id": draft["message_id"], "text": draft["text"],
                "suggested": draft["suggested"], "actions": draft["actions"],
                "evidence": evidence(state, draft["client_message_id"]),
                "findings": []}
        if draft["kind"] == "reply" and draft["text"]:
            view["findings"] = check_reply(draft["text"], self._check_state(state))
        return view

    def _pending(self, conversation_id: str, kind: str) -> dict:
        draft = self._copilot_drafts.get(conversation_id)
        if draft is None:
            raise ChatError("copilot_nothing_pending")
        if draft["kind"] != kind:
            raise ChatError("copilot_wrong_pending")
        return draft

    # ------------------------------------------------------------ actions

    async def copilot_decide(self, conversation_id: str, *, approve: bool,
                             reason: str | None = None, edits: dict | None = None) -> dict:
        draft = self._pending(conversation_id, "action")
        try:
            clean = validate_edits(draft["actions"], edits) if approve else {}
        except BadEdit:
            raise ChatError("bad_edit") from None
        async with self._locks.setdefault(conversation_id, asyncio.Lock()):
            result = await self.runtime.copilot_resume(conversation_id, {
                "approve": bool(approve), "reason": reason, "edits": clean})
        for action in draft["actions"]:
            draft["action_log"].append({
                "name": action["name"],
                "decision": ("edited" if action["id"] in clean else "approved") if approve else "rejected",
                **({"reason": reason} if reason and not approve else {})})
        draft.update(kind=result["kind"], text=result.get("text"),
                     suggested=result.get("text"), actions=result.get("actions") or [])
        return await self._pending_view(conversation_id)

    # ------------------------------------------------------------ wording

    def _check_state(self, state: dict | None) -> dict:
        """The call as the rules read it, without the draft itself as a source."""
        state = dict(state or {})
        messages = list(state.get("messages") or [])
        if messages and messages[-1].type == "ai" \
                and messages[-1].additional_kwargs.get("copilot") == "pending":
            messages = messages[:-1]
        state["messages"] = messages
        return state

    async def copilot_check(self, conversation_id: str, *, text: str) -> dict:
        self.store.get_conversation(conversation_id)
        state = await self.runtime.session_state(conversation_id)
        return {"findings": check_reply(text, self._check_state(state))}

    async def _ask_model(self, instruction: str, text: str) -> str | None:
        context = getattr(self.runtime, "context", None)
        client = getattr(context, "client", None)
        if client is None:
            return None
        response = await asyncio.wait_for(client.acompletion(
            model=context.model, messages=[
                {"role": "system", "content": instruction},
                {"role": "user", "content": text}]), timeout=10.0)
        try:
            content = response.choices[0].message.content
        except (AttributeError, IndexError):
            return None
        return content.strip() if isinstance(content, str) and content.strip() else None

    async def copilot_revise(self, conversation_id: str, *, text: str,
                             hint: str | None = None) -> dict:
        """A suggested rewording of the sentence being typed. Saves nothing.

        No ``hint``: fix it against its findings, with this turn's evidence. With ``hint``:
        change the tone only; every figure must stay and no new finding may appear.
        """
        self.store.get_conversation(conversation_id)
        state = self._check_state(await self.runtime.session_state(conversation_id))
        before = check_reply(text, state)
        protected = self._protected(conversation_id, text)
        if hint:
            tone = TONE_HINTS.get(hint, hint)
            instruction = ("Bạn viết lại câu trả lời của nhân viên bán hàng gửi khách, tiếng Việt, "
                           f"với giọng {tone}. Giữ nguyên mọi con số, tên sản phẩm và ý; không thêm "
                           "thông tin mới. Chỉ trả về câu đã viết lại. Giữ nguyên các mã [[...]].")
        else:
            draft = self._copilot_drafts.get(conversation_id) or {}
            facts = evidence(state, draft.get("client_message_id"))
            import json

            instruction = (
                "Bạn sửa câu trả lời của nhân viên bán hàng gửi khách (tiếng Việt) cho đúng. "
                "Các lỗi đã phát hiện: " + json.dumps(
                    [{"loi": f["label"], "cho": f["detail"]} for f in before], ensure_ascii=False)
                + ". Dữ kiện đã tra trong cuộc: " + json.dumps(facts, ensure_ascii=False)[:4000]
                + ". Chỉ dùng con số có trong dữ kiện; không có thì bỏ con số đó. Không nhắc hệ "
                  "thống hay công cụ nội bộ. Chỉ trả về câu đã sửa. Giữ nguyên các mã [[...]].")
        candidate = None
        for _ in range(2):
            try:
                written = await self._ask_model(instruction, protected)
            except Exception:
                written = None
            if not written:
                continue
            shown = self._display(conversation_id, written)
            after = check_reply(shown, state)
            if hint:
                if _numbers(shown) == _numbers(text) and len(after) <= len(before):
                    candidate = (shown, after)
                    break
            elif len([f for f in after if f["severity"] == "error"]) < \
                    len([f for f in before if f["severity"] == "error"]) or not after:
                candidate = (shown, after)
                break
        draft = self._copilot_drafts.get(conversation_id)
        if candidate is None:
            return {"text": text, "findings": before, "changed": False,
                    "message": "Chưa sửa được câu này."}
        if draft is not None:
            draft["assists"] += 1
        return {"text": candidate[0], "findings": candidate[1], "changed": True}

    async def copilot_rewrite(self, conversation_id: str, *, hint: str) -> dict:
        """"Soạn lại": the draft itself reworded (shorter, softer, or a request)."""
        draft = self._pending(conversation_id, "reply")
        revised = await self.copilot_revise(conversation_id, text=draft["text"], hint=hint)
        if revised["changed"]:
            draft["text"] = revised["text"]
            draft["suggested"] = revised["text"]
            draft["rewrites"] += 1
            draft["assists"] -= 1
        view = await self._pending_view(conversation_id)
        return {**view, "changed": revised["changed"]}

    def _display(self, conversation_id: str, text: str) -> str:
        from ecommerce_callcenter_agent.guardrails.output import display_text

        vault = self.display_vault(conversation_id)
        return display_text(text, vault) if vault is not None else text

    # ------------------------------------------------------------ sending

    async def copilot_send(self, conversation_id: str, *, text: str, acknowledged: bool = False,
                           staff_id: str | None = None) -> dict:
        draft = self._pending(conversation_id, "reply")
        state = await self.runtime.session_state(conversation_id)
        findings = check_reply(text, self._check_state(state))
        if blocking(findings) and not acknowledged:
            raise CopilotUnacknowledged(findings)
        edited = text.strip() != (draft["suggested"] or "").strip()
        async with self._locks.setdefault(conversation_id, asyncio.Lock()):
            sent = await self.runtime.copilot_send(conversation_id, text, edited=edited)
            receipt = self.store.finish_message(
                conversation_id, draft["message_id"],
                agent_text=self._protected(conversation_id, sent["text"]))
        await self.coordinator.refresh(conversation_id, consume_callbacks=True)
        self._copilot_drafts.pop(conversation_id, None)
        self.store.record_copilot_feedback(
            conversation_id, turn_id=draft["client_message_id"], author=staff_id, data={
                "copilot": {
                    "suggested": self._protected(conversation_id, draft["suggested"] or ""),
                    "edited": edited, "author": staff_id,
                    "acknowledged": bool(acknowledged and blocking(findings)),
                    "kind": "edited" if edited else "verbatim",
                    "assists": draft["assists"], "rewrites": draft["rewrites"],
                    "actions": draft["action_log"],
                    "findings": [f["code"] for f in findings],
                }})
        return receipt

    async def copilot_discard_pending(self, conversation_id: str) -> None:
        draft = self._copilot_drafts.pop(conversation_id, None)
        if draft is None:
            return
        discard = getattr(self.runtime, "copilot_discard", None)
        if discard is not None:
            await discard(conversation_id)
        self.store.finish_message(conversation_id, draft["message_id"],
                                  error_code="copilot_discarded")

    async def copilot_feedback(self, conversation_id: str | None = None, *, limit: int = 200) -> list:
        return self.store.list_copilot_feedback(conversation_id, limit=limit)

    def copilot_stats(self, rows: list[dict]) -> dict:
        """Per staff member: how drafts were used (B4)."""
        stats: dict[str, dict] = {}
        for row in rows:
            data = row.get("copilot") or {}
            entry = stats.setdefault(row.get("author") or "", {
                "turns": 0, "verbatim": 0, "edited": 0, "acknowledged": 0, "assists": 0,
                "actions_approved": 0, "actions_rejected": 0})
            entry["turns"] += 1
            entry["edited" if data.get("edited") else "verbatim"] += 1
            entry["acknowledged"] += int(bool(data.get("acknowledged")))
            entry["assists"] += int(data.get("assists") or 0)
            for action in data.get("actions") or []:
                key = "actions_rejected" if action.get("decision") == "rejected" else "actions_approved"
                entry[key] += 1
        return stats
