"""Private staff suggestions, plus compatibility with older agent-owned C.6 turns."""
from __future__ import annotations

import asyncio
import logging
import re
from uuid import uuid4

from ecommerce_callcenter_agent.agent.contracts import AgentRequest
from ecommerce_callcenter_agent.agent.copilot import (
    BadEdit, blocking, check_reply, evidence, validate_edits,
)
from ecommerce_callcenter_agent.chat.errors import ChatError

logger = logging.getLogger(__name__)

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


def price_patch(text, alert):
    """Return one exact UTF-16 span for a verified, unambiguous price mismatch."""
    if (alert.status != "mismatch" or getattr(alert, "claim_kind", "money") != "money"
            or not alert.expected or not alert.sentence):
        return None
    sentence = alert.sentence.strip()
    offset = text.find(sentence)
    if offset < 0 or text.find(sentence, offset + 1) >= 0:
        return None
    matches = [match for match in re.finditer(
        r"(?<![\d.,])\d[\d.,]*[ \t]*(?:đồng|vnđ|vnd|đ|₫|d)(?!\w)", sentence, re.I)
        if int(re.sub(r"\D", "", match.group())) == alert.said]
    if len(matches) != 1:
        return None
    match = matches[0]
    start, end = offset + match.start(), offset + match.end()
    return {"start": len(text[:start].encode("utf-16-le")) // 2,
            "end": len(text[:end].encode("utf-16-le")) // 2,
            "original": text[start:end], "replacement": alert.expected}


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

    def require_copilot_staff(self, conversation_id, staff_id):
        current = self.store.get_conversation(conversation_id)
        if current["owner_type"] == "staff":
            if staff_id is None or current["assigned_staff_id"] != staff_id:
                raise ChatError("staff_not_assigned")
            if current["status"] != "active":
                raise ChatError("conversation_closed")
        return current

    def start_copilot_worker(self, conversation_id):
        if conversation_id not in self._copilot_workers:
            self._copilot_workers[conversation_id] = asyncio.create_task(
                self._drain_staff_copilot(conversation_id))

    async def stop_copilot_workers(self):
        workers = list(self._copilot_workers.values())
        for worker in workers:
            worker.cancel()
        await asyncio.gather(*workers, return_exceptions=True)

    def _staff_runtime_guard(self, conversation_id):
        # LangGraph runs synchronous routing predicates in executor threads.
        guards = self._copilot_guards
        token = guards.setdefault(conversation_id, object())
        return lambda: guards.get(conversation_id) is token

    def _staff_turn_valid(self, turn):
        try:
            current = self.store.get_conversation(turn["conversation_id"])
        except ChatError:
            return False
        return (current["status"] == "active" and current["owner_type"] == "staff"
                and current["version"] == turn["owner_version"]
                and self.conversation_mode(current["id"]) == "copilot")

    def _store_copilot_value(self, conversation_id, value):
        if isinstance(value, dict):
            return {key: self._store_copilot_value(conversation_id, item)
                    for key, item in value.items()}
        if isinstance(value, (list, tuple)):
            return [self._store_copilot_value(conversation_id, item) for item in value]
        if isinstance(value, str):
            return self._protected(conversation_id, self._display(conversation_id, value))
        return value

    @staticmethod
    def _callback_cancel_notice(state, turn_id):
        return next((notice for notice in state.get("callback_notices") or []
                     if notice.get("action") == "cancel" and notice.get("turn_id") == turn_id), None)

    async def _decide_callback_cancel(self, cid, turn_id, payload, approve):
        state = await self.runtime.session_state(cid)
        notice = self._callback_cancel_notice(state, turn_id)
        if not notice or payload["actions"][0]["args"]["callback_id"] != notice["target_id"]:
            raise ChatError("copilot_stale")
        if approve:
            self.store.cancel_customer_callback(
                cid, customer_ref=notice["customer_ref"], target_id=notice["target_id"],
                expected_at=notice["expected_at"])
        # Once decided, the ordinary chat coordinator must never see a pending cancellation.
        await self.runtime.graph.aupdate_state(
            {"configurable": {"thread_id": cid}},
            {"callback_notices": [entry for entry in state.get("callback_notices") or []
                                  if entry != notice]}, as_node="orchestrator")
        return {"kind": "reply", "text": ("Dạ, em đã hủy lịch hẹn gọi lại theo yêu cầu ạ."
                                          if approve else "Dạ, lịch gọi lại vẫn đang được giữ ạ."),
                "tool_calls": [{"name": "callback_cancel", "result": {"cancelled": approve}}],
                "local_evidence": {"name": "Hủy lịch gọi lại", "ok": True,
                                   "result": {"Giờ hẹn": notice["expected_at"],
                                              "Trạng thái": "Đã hủy" if approve else "Giữ lịch"}}}

    async def _save_staff_result(self, turn, result, *, action_log=()):
        cid = turn["conversation_id"]
        state = await self.runtime.session_state(cid)
        text = result.get("text")
        status = "awaiting_approval" if result["kind"] == "action" else "ready" if text else "failed"
        sources = evidence(state, turn["message_id"])
        if result.get("local_evidence"):
            sources["tools"].append(result["local_evidence"])
        payload = {"kind": result["kind"], "text": text, "suggested": text,
                   "actions": result.get("actions") or [], "action_log": list(action_log),
                   "evidence": sources,
                   "tool_results": result.get("tool_calls") or [],
                   "variants": {str(turn["revision"] + 1): text} if text else {},
                   "findings": check_reply(text, self._check_state(state)) if text else []}
        if self._staff_turn_valid(turn):
            latest = self.store.copilot_turn(cid)
            if latest and latest["message_id"] != turn["message_id"]:
                status = "superseded"
            self.store.advance_copilot(turn, status, self._store_copilot_value(cid, payload))

    async def _drain_staff_copilot(self, cid):
        try:
            async with self._locks.setdefault(cid, asyncio.Lock()):
                while (turn := self.store.copilot_turn(cid)) is not None and turn["status"] == "queued":
                    if not self._staff_turn_valid(turn):
                        self.store.advance_copilot(turn, "superseded", {})
                        break
                    if not self.store.advance_copilot(turn, "drafting", {}):
                        continue
                    turn = {**turn, "status": "drafting", "revision": turn["revision"] + 1}
                    try:
                        current = self.store.get_conversation(cid)
                        self._bind_vault(cid)
                        await self.runtime.copilot_discard(cid)
                        if (await self.runtime.session_state(cid)).get("owner") != "staff":
                            await self.runtime.set_owner(cid, "staff")
                        source = self.store.copilot_source(turn["message_id"])
                        history = self.store.list_messages(cid, before_sequence=source["sequence"], limit=100)
                        result = await self.runtime.copilot_suggest(AgentRequest(
                            session_id=cid, turn_id=source["id"],
                            message=self._display(cid, source["content"]),
                            channel=current["channel"], call_date=current["call_date"],
                            identifiers=self._identifiers(cid, current), input_mode="text"),
                            staff_guard=self._staff_runtime_guard(cid),
                            history=[{**row, "content": self._display(cid, row["content"]),
                                      "runtime_turn_id": row["id"] if self.store.copilot_turn(cid, row["id"])
                                      else row["client_message_id"]} for row in history])
                        if result["kind"] == "reply":
                            state = await self.runtime.session_state(cid)
                            notice = self._callback_cancel_notice(state, source["id"])
                            if notice:
                                # Cancellation is a deterministic runtime operation, not a graph tool.
                                result = {"kind": "action", "actions": [{
                                    "id": source["id"], "name": "callback_cancel",
                                    "label": "Hủy lịch gọi lại", "editable": [],
                                    "args": {"callback_id": notice["target_id"],
                                             "callback_at": notice["expected_at"]}}]}
                        await self._save_staff_result(turn, result)
                    except Exception as exc:
                        logger.error("Staff Copilot draft failed: %s", type(exc).__name__)
                        self.store.advance_copilot(turn, "failed", {})
        finally:
            self._copilot_workers.pop(cid, None)

    def _staff_pending(self, cid, staff_id, turn_id, revision, status):
        self.require_copilot_staff(cid, staff_id)
        turn = self.store.copilot_turn(cid)
        if (not turn or not self._staff_turn_valid(turn) or turn["status"] != status
                or turn["message_id"] != turn_id or turn["revision"] != revision):
            raise ChatError("copilot_stale")
        return turn

    def _staff_view(self, turn):
        if turn is None or turn["status"] in ("sent", "superseded", "discarded"):
            return None
        payload = ({key: turn["payload"].get(key) for key in
                    ("kind", "text", "suggested", "actions", "evidence", "findings")}
                   if turn["status"] in ("ready", "awaiting_approval") else {})
        return {**payload, "status": turn["status"], "turn_id": turn["message_id"],
                "message_id": turn["message_id"], "revision": turn["revision"]}

    async def staff_copilot_decide(self, cid, *, staff_id, turn_id, revision,
                                   approve, reason, edits):
        async with self._locks.setdefault(cid, asyncio.Lock()):
            self.require_copilot_staff(cid, staff_id)
            prior = self.store.copilot_turn(cid)
            if prior and prior["message_id"] == turn_id and self._staff_turn_valid(prior):
                requested = self._store_copilot_value(cid, {
                    "approve": approve, "reason": reason, "edits": (edits or {}) if approve else {},
                })
                for entry in prior["payload"].get("action_log", []):
                    if (entry["revision"] == revision and entry["staff_id"] == staff_id
                            and entry["decision"] == requested):
                        return self._staff_view(prior)
            turn = self._staff_pending(cid, staff_id, turn_id, revision, "awaiting_approval")
            payload = turn["payload"]
            try:
                clean = validate_edits(payload["actions"], edits) if approve else {}
            except BadEdit:
                raise ChatError("bad_edit") from None
            decision = {"approve": approve, "reason": reason, "edits": clean}
            log = [*payload.get("action_log", []), {
                "revision": revision, "staff_id": staff_id, "actions": payload["actions"],
                "decision": self._store_copilot_value(cid, decision)}]
            saved = {**payload, "action_log": log}
            if not self.store.advance_copilot(turn, "resuming", saved):
                raise ChatError("copilot_stale")
            turn = {**turn, "status": "resuming", "revision": revision + 1}
            try:
                if payload["actions"][0]["name"] == "callback_cancel":
                    result = await self._decide_callback_cancel(cid, turn_id, payload, approve)
                else:
                    result = await self.runtime.copilot_resume(
                        cid, decision, staff_guard=self._staff_runtime_guard(cid))
                    await self.coordinator.commit_copilot_actions(cid, paused=result["kind"] == "action")
                await self._save_staff_result(turn, result, action_log=log)
                # A later customer message may already be queued.
                self.store.advance_copilot(turn, "superseded", saved)
            except Exception as exc:
                logger.error("Staff Copilot approval interrupted: %s", type(exc).__name__)
                self.store.advance_copilot(turn, "interrupted", saved)
            return self._staff_view(self.store.copilot_turn(cid))

    async def staff_copilot_discard(self, cid, *, staff_id, turn_id, revision):
        async with self._locks.setdefault(cid, asyncio.Lock()):
            turn = self._staff_pending(cid, staff_id, turn_id, revision, "ready")
            if not self.store.advance_copilot(turn, "discarded", turn["payload"]):
                raise ChatError("copilot_stale")
            await self.runtime.copilot_discard(cid)
        return {"discarded": True}

    async def staff_copilot_rewrite(self, cid, *, staff_id, turn_id, revision, hint):
        if hint not in TONE_HINTS:
            raise ChatError("bad_edit")
        turn = self._staff_pending(cid, staff_id, turn_id, revision, "ready")
        payload = turn["payload"]
        result = await self.copilot_revise(cid, text=self._display(cid, payload["text"]), hint=hint)
        if result["changed"]:
            revised = {**payload, "text": result["text"], "suggested": result["text"],
                       "findings": result["findings"], "rewrites": payload.get("rewrites", 0) + 1,
                       "variants": {**payload.get("variants", {}), str(revision + 1): result["text"]}}
            if not self.store.advance_copilot(turn, "ready", self._store_copilot_value(cid, revised)):
                raise ChatError("copilot_stale")
        view = self._staff_view(self.store.copilot_turn(cid))
        if view is None or view["turn_id"] != turn_id:
            raise ChatError("copilot_stale")
        return {**view, "changed": result["changed"]}

    # ------------------------------------------------------------ mode

    async def set_mode(self, conversation_id: str, mode: str, staff_id=None) -> dict:
        conversation = self.store.get_conversation(conversation_id)
        if not staff_id or conversation["owner_type"] != "staff" or conversation["assigned_staff_id"] != staff_id:
            raise ChatError("staff_not_assigned")
        if mode == "copilot":
            self._require_copilot_runtime()
        if self.store.set_staff_copilot_mode(conversation_id, staff_id, mode):
            self._copilot_guards.pop(conversation_id, None)
        return await self.copilot_state(conversation_id, staff_id=staff_id)

    async def copilot_state(self, conversation_id: str, staff_id=None) -> dict:
        current = self.require_copilot_staff(conversation_id, staff_id)
        if current["owner_type"] == "staff":
            mode = self.conversation_mode(conversation_id)
            turn = self.store.copilot_turn(conversation_id) if mode == "copilot" else None
            if turn and self._staff_turn_valid(turn) and turn["status"] == "queued":
                self.start_copilot_worker(conversation_id)
            return {"mode": mode, "pending": self._staff_view(turn) if turn and
                    self._staff_turn_valid(turn) else None}
        return {"mode": "auto", "pending": None}

    def check_copilot_mode(self, conversation_id: str) -> None:
        """An agent-owned voice turn stays automatic: refuse it while copilot is on.

        A staff-held call is different: its customer turns are queued for the staff Copilot."""
        if (self.conversation_mode(conversation_id) == "copilot"
                and self.store.get_conversation(conversation_id)["owner_type"] != "staff"):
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
                products = getattr(getattr(self, "copilot", None), "products", None)
                same_products = products is None or set(products(shown)) == set(products(text))
                before_codes = {(finding["code"], finding["detail"]) for finding in before}
                after_codes = {(finding["code"], finding["detail"]) for finding in after}
                if (_numbers(shown) == _numbers(text) and same_products
                        and after_codes <= before_codes):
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
