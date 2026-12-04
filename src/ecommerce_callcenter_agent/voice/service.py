"""Voice calls of this process: registry, bridge and the turns running in the background.

A call can be driven by text (``utterance``: the customer's words typed instead of spoken — a
one-machine demo, a staff rehearsal, the loopback before audio) or, from step 07 on, by audio
through WebRTC. Both go through :meth:`HarnessBridge.customer_turn`, so they behave alike.
"""
from __future__ import annotations

import asyncio
import importlib
import json
import logging
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING, Any, AsyncIterator, Awaitable, Callable

from ecommerce_callcenter_agent.agent.nodes.tool import _callback_change_text as _warm_callback_change  # noqa: F401
from ecommerce_callcenter_agent.agent.turn_kind import previous_agent_reply as _warm_previous_reply  # noqa: F401
from ecommerce_callcenter_agent.agent.catalog_resolver import default_resolver
from ecommerce_callcenter_agent.chat.errors import ChatError
from ecommerce_callcenter_agent.perception.intent import fold as _warm_fold  # noqa: F401

from .bridge import HarnessBridge, SpeechSynth
from .call import CallLimitError, CallRegistry, VoiceCall
from .config import VoiceConfig
from .copilot import Alert, Copilot, catalog_products, compose_opening_suggestion
from .dependencies import VoiceDependencyError
from .metrics import TurnClock
from .stt import stt_model_present
from .tts import AudioChunk, configured_zerotts_installed

if TYPE_CHECKING:  # the audio stack (aiortc, models) is imported only when a call has audio
    from .pipeline import AudioEngine, CallPipeline
    from .staff import StaffPipeline

LOGGER = logging.getLogger(__name__)
# The staff workspace uses C.6 for replies. Keep the legacy voice suggestions
# available for reactivation without disabling opening suggestions or price checks.
LEGACY_VOICE_REPLY_SUGGESTIONS = False


async def _audio_stack():
    """The audio modules (aiortc, PyAV, Pipecat: seconds to import) loaded off the event loop."""
    return await asyncio.get_running_loop().run_in_executor(
        None, importlib.import_module, "ecommerce_callcenter_agent.voice.pipeline")


#: The longest an offer waits for the filler lines. The browser gives up on a request after 130 s and the
#: softphone then shows an audio error, so this is kept short: a call that starts before they are all made is
#: only a little slower to answer (a filler is synthesized on the spot).
WARMUP_WAIT_S = 20


class VoiceError(Exception):
    def __init__(self, code: str):
        super().__init__(code)
        self.code = code


@lru_cache(maxsize=4)
def _catalog_names(path: str) -> dict[str, str]:
    with Path(path).open(encoding="utf-8") as stream:
        return {p["sku"]: p["name"] for p in json.load(stream)["products"]}


def catalog_product_name(sku: str, *, path: Path | None = None) -> str | None:
    """The product name to say for a SKU (read-only catalog file), or ``None``."""
    if path is None:
        product = default_resolver().products.get(sku)
        return product["name"] if product else None
    try:
        return _catalog_names(str(path)).get(sku)
    except (OSError, ValueError, KeyError):
        return None


def audio_models_present(config: VoiceConfig) -> bool:
    """Whether the STT and TTS models are installed (scripts/voice/setup_models.py)."""
    return stt_model_present(config.stt) and configured_zerotts_installed(config.tts)


def _audio_preflight(config: VoiceConfig) -> str | None:
    stt_package = "faster_whisper" if config.stt.backend.lower() == "whisper" else "sherpa_onnx"
    required = ("pipecat", "aiortc", "av", "onnxruntime", "zerotts", stt_package)
    missing = [package for package in required if importlib.util.find_spec(package) is None]
    if missing:
        LOGGER.warning("Voice dependencies missing: %s", ", ".join(missing))
        return "voice_dependencies"
    try:
        return None if audio_models_present(config) else "voice_unavailable"
    except (ImportError, OSError):
        LOGGER.exception("Voice dependencies could not be imported")
        return "voice_dependencies"
    except ValueError:
        LOGGER.exception("Voice STT config is invalid")
        return "voice_engine_failed"


class SilentTTS:
    """Text-only calls: sentences are published as events, no audio is made."""

    text_only = True

    async def speak(self, text: str, *, role: str = "bot", cancel=None) -> AsyncIterator[AudioChunk]:
        return
        yield  # pragma: no cover - makes this an async generator


class NullSink:
    """Plays instantly; for calls with no audio transport attached."""

    def __init__(self) -> None:
        self._played = 0.0

    async def send(self, chunk: AudioChunk) -> None:
        self._played += chunk.duration_ms

    async def flush(self) -> None:
        return None

    def position_ms(self) -> int:
        return round(self._played)

    async def drained(self) -> None:
        return None


class VoiceService:
    def __init__(self, chat, config: VoiceConfig, *, tts: SpeechSynth | None = None,
                 audio_ready: bool | None = None, product_name=catalog_product_name,
                 engine: AudioEngine | None = None, copilot: Copilot | None = None,
                 engine_loader: Callable[[VoiceConfig], Awaitable[AudioEngine]] | None = None) -> None:
        self.chat = chat
        self.config = config
        self.audio_error = (
            _audio_preflight(config) if audio_ready is None and engine is None
            else "voice_unavailable" if audio_ready is False else None
        )
        self.audio_ready = self.audio_error is None
        self._engine = engine
        self.copilot = copilot
        self._staff_pipelines: dict[str, StaffPipeline] = {}
        self._staff_says: dict[str, int] = {}
        self._engine_loader = engine_loader
        self._engine_task: asyncio.Task | None = None
        self._stack_task: asyncio.Task | None = None
        self._pipelines: dict[str, CallPipeline] = {}
        self._connected: dict[str, asyncio.Event] = {}
        self.registry = CallRegistry(max_concurrent=config.calls.max_concurrent,
                                     replay_events=config.calls.replay_events)
        self.bridge = HarnessBridge(chat, tts or SilentTTS(), config, product_name=product_name)
        self._tasks: dict[str, set[asyncio.Task]] = {}
        self._turn_locks: dict[str, asyncio.Lock] = {}

    # -- calls -----------------------------------------------------------------------------

    async def start_call(self, *, call_date: str, phone: str | None = None) -> VoiceCall:
        """A hotline conversation and its call; the agent's opening runs in the background."""
        if len(self.registry.active()) >= self.registry.max_concurrent:
            raise CallLimitError("no room for another call")
        identifiers = {"phone": phone} if phone else {}
        conversation = (await self.chat.create_conversation(
            channel="hotline", call_date=call_date, identifiers=identifiers))["conversation"]
        try:
            call = self.registry.create(conversation_id=conversation["id"], call_date=call_date, phone=phone)
        except CallLimitError:
            # Another call took the last slot meanwhile; do not leave an orphan conversation.
            try:
                await self.chat.close_conversation(conversation["id"])
            except Exception:  # noqa: BLE001 - the refusal is what the caller needs to see
                LOGGER.exception("closing the refused call's conversation failed")
            raise
        self.bridge.attach(call, NullSink(), SilentTTS())
        self._spawn(call, self._greet(call))
        return call

    async def _greet(self, call: VoiceCall) -> None:
        """The agent greets once the caller can hear it: when the browser's audio connects, or, for a
        caller without audio (no models, a typed call, an API client), once the wait for it runs out."""
        if self.audio_ready:
            connected = self._connected.setdefault(call.call_id, asyncio.Event())
            try:
                await asyncio.wait_for(connected.wait(), self.config.calls.audio_wait_ms / 1000)
            except TimeoutError:
                pass
        await self._locked(call, self.bridge.open(call, brief=self._brief))

    # -- audio -----------------------------------------------------------------------------

    def warm_up(self) -> None:
        """Start loading the STT/TTS models in the background so the first call does not pay for it."""
        if self.audio_ready and self._engine is None and self._engine_task is None:
            if self._engine_loader is None and self._stack_task is None:
                self._stack_task = asyncio.create_task(_audio_stack())
            self._engine_task = asyncio.create_task(self._load_engine())
            self._engine_task.add_done_callback(lambda task: None if task.cancelled() else task.exception())

    async def _load_engine(self) -> AudioEngine:
        try:
            loader = self._engine_loader
            if loader is None:
                loader = (await self._stack_task).load_audio_engine
            self._engine = await loader(self.config)
        except FileNotFoundError:
            LOGGER.exception("Voice model files are missing")
            raise VoiceError("voice_unavailable") from None
        except (VoiceDependencyError, ImportError):
            LOGGER.exception("Voice dependencies could not be loaded")
            raise VoiceError("voice_dependencies") from None
        except Exception:
            LOGGER.exception("Voice Audio Engine initialization failed")
            raise VoiceError("voice_engine_failed") from None
        return self._engine

    async def audio_engine(self) -> AudioEngine:
        if not self.audio_ready:
            raise VoiceError(self.audio_error or "voice_unavailable")
        if self._engine is None:
            self.warm_up()
            task = self._engine_task
            try:
                await asyncio.shield(task)
            except VoiceError:
                if self._engine_task is task:
                    self._engine_task = None
                    self._stack_task = None
                raise
        # While the stock lines are still being made (the first minutes after the models load) the CPU is busy
        # enough to starve a WebRTC handshake (1 call in 40 never connected, none once it was done): wait for it.
        warmed = getattr(self._engine.tts, "warmed", None)
        if warmed is not None and not warmed.is_set():
            try:
                await asyncio.wait_for(warmed.wait(), WARMUP_WAIT_S)
            except TimeoutError:
                LOGGER.warning("stock voice lines still being made after %s s; taking the call anyway", WARMUP_WAIT_S)
        return self._engine

    async def accept_offer(self, call_id: str, sdp: str, type: str) -> dict:  # noqa: A002 - the wire name
        """The browser's SDP offer: connect its audio to the call and return the answer."""
        call = self._live(call_id)
        if call_id in self._pipelines:
            raise VoiceError("audio_connected")
        engine = await self.audio_engine()
        CallPipeline = (await _audio_stack()).CallPipeline
        pipeline = CallPipeline(call, engine, self.bridge, self.config, submit=self._submit_turn,
                                on_closed=lambda: self.hangup(call_id))
        self._pipelines[call_id] = pipeline
        try:
            answer = await pipeline.accept(sdp, type)
        except Exception:
            self._pipelines.pop(call_id, None)
            await pipeline.close()
            raise
        self.bridge.attach_audio(call, pipeline.sink, engine.tts)
        self._connected.setdefault(call_id, asyncio.Event()).set()
        return answer

    def get(self, call_id: str) -> VoiceCall:
        try:
            return self.registry.get(call_id)
        except KeyError:
            raise VoiceError("call_not_found") from None

    def active(self) -> list[VoiceCall]:
        return self.registry.active()

    # -- staff -----------------------------------------------------------------------------

    async def takeover(self, call_id: str, staff_id: str) -> VoiceCall:
        """Staff take a call the bot handed over. The bot is silent from now on (owner = staff)."""
        call = self._live(call_id)
        handoff = self.chat.store.latest_handoff(call.conversation_id)
        if handoff is None:
            raise VoiceError("no_handoff" if call.state == "handoff_pending" else "not_waiting")
        try:
            await self._take_handoff(call, handoff, staff_id)
        except ChatError as error:
            raise VoiceError("already_assigned" if error.code == "handoff_already_assigned" else error.code) from None
        return call

    async def accept_handoff(self, handoff_id: str, *, staff_id: str) -> dict:
        """The shared staff queue also takes ownership of a live hotline call."""
        handoff = self.chat.store.get_handoff(handoff_id)
        call = next((item for item in self.registry.active()
                     if item.conversation_id == handoff["conversation_id"]), None)
        if call is None:
            return await self.chat.accept_handoff(handoff_id, staff_id=staff_id)
        accepted = await self._take_handoff(call, handoff, staff_id)
        return {**accepted, "voice_call_id": call.call_id}

    async def _take_handoff(self, call: VoiceCall, handoff: dict, staff_id: str) -> dict:
        if handoff["status"] not in ("queued", "unknown", "accepted"):
            raise ChatError("no_handoff")
        # The ticket can be visible before the bot has finished its announcement.
        rendered_handoff = handoff
        get_handoff = getattr(self.chat, "get_handoff", None)
        if callable(get_handoff):
            try:
                rendered_handoff = await get_handoff(handoff["id"])
            except Exception:  # noqa: BLE001
                rendered_handoff = handoff
        brief_snap = rendered_handoff.get("brief_snapshot") if isinstance(rendered_handoff, dict) else None
        reason = brief_snap.get("escalation_reason") if isinstance(brief_snap, dict) else None
        call.wait_for_staff(handoff["id"], reason=reason, handoff=rendered_handoff)
        if call.state not in ("handoff_pending", "staff_active"):
            raise ChatError("not_waiting")
        accepted = await self.chat.accept_handoff(handoff["id"], staff_id=staff_id)
        if not call.active:
            raise ChatError("call_ended")
        if call.state == "handoff_pending":
            call.staff_id = staff_id
            call.transition("staff_active")
            await self.bridge.stop_for_staff(call)
            self._spawn(call, self._publish_opening_suggestion(call, handoff, staff_id))
        return accepted

    def _call_transcript_turns(self, call: VoiceCall) -> list[dict]:
        turns: list[dict] = []
        for event in call.bus.history():
            etype = event.get("type")
            if etype == "transcript.final" and event.get("text"):
                turns.append({"speaker": event.get("speaker") or "customer", "text": event["text"]})
            elif etype == "agent.sentence" and event.get("kind") == "content" and event.get("text"):
                turns.append({"speaker": event.get("speaker") or "bot", "text": event["text"]})
        return turns

    async def _publish_opening_suggestion(self, call: VoiceCall, handoff: dict, staff_id: str) -> None:
        """Emit a context-aware continuation greeting suggestion from Handoff Brief + Call Brief + live turns."""
        try:
            staff_ctx = await self._brief(call)
        except Exception:  # noqa: BLE001
            staff_ctx = {}
        if isinstance(staff_ctx, dict) and staff_ctx and call.active:
            call.bus.publish("brief.ready", latency_ms=0, brief=staff_ctx)
        hb = (handoff or {}).get("brief_snapshot") if isinstance(handoff, dict) else None
        if not hb and isinstance(staff_ctx.get("handoff"), dict):
            hb = staff_ctx["handoff"].get("brief_snapshot")
        turns = self._call_transcript_turns(call)
        audio_state = self.bridge._calls.get(call.call_id)
        who = getattr(audio_state, "who", "anh/chị") if audio_state is not None else "anh/chị"
        if self.copilot is not None:
            suggestion = await self.copilot.suggest_opening(
                who=who,
                call_date=call.call_date,
                handoff_brief=hb,
                staff_context=staff_ctx,
                transcript_turns=turns,
                product_name_fn=self.bridge.product_name,
            )
        else:
            suggestion = compose_opening_suggestion(
                who=who,
                handoff_brief=hb,
                staff_context=staff_ctx,
                transcript_turns=turns,
                product_name_fn=self.bridge.product_name,
            )
        if suggestion and call.active and call.staff_id == staff_id:
            call.bus.publish(
                "copilot.suggestion",
                turn_id=f"{call.call_id}-takeover",
                staff_id=staff_id,
                kind="opening",
                text=suggestion,
            )

    def _held_by(self, call_id: str, staff_id: str) -> VoiceCall:
        call = self._live(call_id)
        if call.state != "staff_active":
            raise VoiceError("not_staff_active")
        if call.staff_id != staff_id:
            raise VoiceError("already_assigned")
        return call

    def _copilot_context(self, call: VoiceCall, turn_id: str) -> str | None:
        for event in reversed(call.bus.history()):
            if event["type"] != "transcript.final" or event["turn_id"] == turn_id:
                continue
            skus = self.copilot.products(event["text"])
            if skus:
                return skus[0] if len(skus) == 1 else None
        return None

    def _alert_fields(self, alert: Alert) -> dict:
        fields = alert.as_fields()
        if alert.sku:
            name = self.bridge.product_name(alert.sku)
            if name:
                fields["product_name"] = name
        return fields

    async def _alerts(self, call: VoiceCall, text: str, turn_id: str, *, publish: bool,
                      voice_staff_id: str | None = None) -> list[Alert]:
        if self.copilot is None:
            return []
        try:
            context = self._copilot_context(call, turn_id) if voice_staff_id else None
            alerts = await asyncio.wait_for(
                self.copilot.check(text, call_date=call.call_date, context_sku=context,
                                   report_unverified=voice_staff_id is not None), timeout=3,
            )
        except Exception:  # noqa: BLE001 - a copilot fault must not stop staff talking
            LOGGER.exception("copilot failed for %s", call.call_id)
            return []
        if publish and call.active and (not voice_staff_id or
                                        (call.state == "staff_active" and call.staff_id == voice_staff_id)):
            for alert in alerts:
                call.bus.publish("guard.alert", turn_id=turn_id, speaker="staff",
                                 **({"staff_id": voice_staff_id, "source": "voice"} if voice_staff_id else {}),
                                 **self._alert_fields(alert))
                if voice_staff_id and LEGACY_VOICE_REPLY_SUGGESTIONS:
                    if alert.status == "needs_product":
                        suggestion = "Dạ anh/chị cho em xin lại tên mẫu sản phẩm cụ thể để em kiểm tra đúng giá hiện hành cho mình nhé ạ."
                    elif alert.status == "quote_unavailable":
                        suggestion = "Dạ anh/chị chờ em một chút để em kiểm tra lại bảng giá hiện hành của mẫu này rồi báo chính xác cho mình nhé ạ."
                    elif alert.claim_kind == "discount":
                        suggestion = f"Dạ em đính chính, mức giảm theo báo giá hiện hành là {alert.expected} ạ."
                    else:
                        name = self.bridge.product_name(alert.sku) or alert.sku
                        suggestion = f"Dạ anh/chị cho em đính chính lại một chút ạ, giá hiện hành của {name} bên em là {alert.expected} ạ."
                    call.bus.publish("copilot.suggestion", turn_id=turn_id, staff_id=voice_staff_id,
                                     text=suggestion)
        return alerts

    async def _suggest_for_customer(self, call: VoiceCall, text: str, turn_id: str, staff_id: str) -> None:
        context_sku = self._copilot_context(call, turn_id)
        # Also check if the customer's spoken turn asserts an inaccurate price/discount (BTC Case 2, or 1-mic testing)
        try:
            cust_alerts = await asyncio.wait_for(
                self.copilot.check(
                    text,
                    call_date=call.call_date,
                    context_sku=context_sku,
                    report_unverified=False,
                    allow_questions=True,
                ),
                timeout=3,
            )
        except Exception:  # noqa: BLE001
            cust_alerts = []
        if cust_alerts and call.active and call.state == "staff_active" and call.staff_id == staff_id:
            for alert in cust_alerts:
                call.bus.publish(
                    "guard.alert",
                    turn_id=turn_id,
                    speaker="customer",
                    staff_id=staff_id,
                    source="voice",
                    **self._alert_fields(alert),
                )

        try:
            staff_ctx = await self._brief(call)
        except Exception:  # noqa: BLE001
            staff_ctx = {}
        if isinstance(staff_ctx, dict) and staff_ctx and call.active:
            call.bus.publish("brief.ready", latency_ms=0, brief=staff_ctx)
        if not LEGACY_VOICE_REPLY_SUGGESTIONS:
            return
        hb = (staff_ctx.get("handoff") or {}).get("brief_snapshot") if isinstance(staff_ctx.get("handoff"), dict) else None
        try:
            quotes = await asyncio.wait_for(self.copilot.suggest_reply(
                text,
                call_date=call.call_date,
                context_sku=context_sku,
                handoff_brief=hb,
                staff_context=staff_ctx,
                transcript_turns=self._call_transcript_turns(call),
            ), timeout=5.5)
        except Exception:  # noqa: BLE001 - a suggestion is optional
            LOGGER.exception("copilot suggestion failed for %s", call.call_id)
            return
        if call.state == "staff_active" and call.staff_id == staff_id:
            for sku, price in quotes:
                name = (self.bridge.product_name(sku) or sku) if sku else None
                call.bus.publish("copilot.suggestion", turn_id=turn_id, staff_id=staff_id,
                                 text=f"Giá hiện hành của {name} là {price}." if name else price)

    async def staff_say(self, call_id: str, staff_id: str, text: str, *, force: bool = False) -> dict:
        """Typed reply: checked first; with an alert it is held until staff send it anyway (``force``)."""
        call = self._held_by(call_id, staff_id)
        number = self._staff_says[call_id] = self._staff_says.get(call_id, 0) + 1
        turn_id = f"{call_id}-s{number}"
        alerts = await self._alerts(call, text, turn_id, publish=not force)
        if alerts and not force:
            self._staff_says[call_id] -= 1                 # nothing was sent: the next try is the same turn
            return {"sent": False, "alerts": [self._alert_fields(a) for a in alerts]}
        await self._record_staff(call, staff_id, turn_id, text)
        self._spawn(call, self._locked(call, self.bridge.say_as_staff(call, text)))
        return {"sent": True, "alerts": [self._alert_fields(a) for a in alerts]}

    async def _record_staff(self, call: VoiceCall, staff_id: str, turn_id: str, text: str) -> None:
        try:
            await self.chat.send_staff_message(call.conversation_id, staff_id=staff_id,
                                               client_message_id=turn_id, content=text)
        except ChatError as error:
            raise VoiceError(error.code) from None
        if call.active:
            call.bus.publish("transcript.final", turn_id=turn_id, speaker="staff", text=text)

    async def staff_offer(self, call_id: str, staff_id: str, sdp: str, type: str) -> dict:  # noqa: A002
        """Staff's microphone joins the call: their voice reaches the customer, the customer's reaches them."""
        from .staff import StaffPipeline

        call = self._held_by(call_id, staff_id)
        customer = self._pipelines.get(call_id)
        if customer is None or customer.track is None:
            raise VoiceError("no_audio")
        engine = await self.audio_engine()
        self._held_by(call_id, staff_id)
        if call_id in self._staff_pipelines:
            raise VoiceError("audio_connected")

        async def spoken(text: str) -> None:
            number = self._staff_says[call_id] = self._staff_says.get(call_id, 0) + 1
            turn_id = f"{call_id}-s{number}"
            await self._record_staff(call, staff_id, turn_id, text)
            await self._alerts(call, text, turn_id, publish=True, voice_staff_id=staff_id)

        async def disconnected() -> None:
            await self._close_staff_audio(call_id, pipeline)

        pipeline = StaffPipeline(call, engine, self.config, to_customer=customer.track,
                                 on_text=spoken, on_closed=disconnected)
        self._staff_pipelines[call_id] = pipeline
        try:
            answer = await pipeline.accept(sdp, type)
            if self._staff_pipelines.get(call_id) is not pipeline:
                raise VoiceError("call_ended" if not call.active else "offer_failed")
        except (Exception, asyncio.CancelledError):
            await self._close_staff_audio(call_id, pipeline)
            raise
        customer.tap = pipeline.hear
        return answer

    async def stop_staff_audio(self, call_id: str, staff_id: str, pc_id: str) -> None:
        self._held_by(call_id, staff_id)
        pipeline = self._staff_pipelines.get(call_id)
        if pipeline is not None and pipeline.pc_id == pc_id:
            await self._close_staff_audio(call_id, pipeline)

    async def _close_staff_audio(self, call_id: str, pipeline: StaffPipeline) -> None:
        if self._staff_pipelines.get(call_id) is not pipeline:
            return
        self._staff_pipelines.pop(call_id)
        customer = self._pipelines.get(call_id)
        if customer is not None:
            customer.tap = None
        await pipeline.close()

    async def utterance(self, call_id: str, text: str) -> dict:
        """The customer's words as text, committed as one turn (the same path as STT)."""
        call = self._live(call_id)
        clock = TurnClock()
        clock.mark("speech_end")
        if call.state == "speaking":
            await self.bridge.interrupt(call)
        self._submit_turn(call, text, clock, False)
        return {"call_id": call.call_id, "state": call.state}

    def _submit_turn(self, call: VoiceCall, text: str, clock: TurnClock, garbage: bool) -> None:
        """A committed customer turn, typed or recognized: the agent answers in the background."""
        self._spawn(call, self._locked(call, self._customer_turn(call, text, clock, garbage)))

    async def _customer_turn(self, call: VoiceCall, text: str, clock: TurnClock, garbage: bool) -> None:
        staff_id = call.staff_id if call.state == "staff_active" else None
        await self.bridge.customer_turn(call, text, clock, garbage=garbage)
        if self.copilot is None or not staff_id or garbage or not call.active:
            return
        for event in reversed(call.bus.history()):
            if event["type"] == "transcript.final" and event["speaker"] == "customer":
                self._spawn(call, self._suggest_for_customer(call, text, event["turn_id"], staff_id))
                break

    async def hangup(self, call_id: str) -> VoiceCall:
        call = self.get(call_id)
        if call.active:
            self.bridge.detach(call)
            for task in self._tasks.pop(call.call_id, set()):
                task.cancel()
            self.registry.end(call.call_id)
            pipeline = self._pipelines.pop(call.call_id, None)
            if pipeline is not None:
                await pipeline.close()
            staff_audio = self._staff_pipelines.pop(call.call_id, None)
            if staff_audio is not None:
                await staff_audio.close()
            self._staff_says.pop(call.call_id, None)
            self._connected.pop(call.call_id, None)
            try:
                await self.chat.close_conversation(call.conversation_id)
            except Exception:  # noqa: BLE001 - the call is over either way
                LOGGER.exception("closing conversation of %s failed", call.call_id)
        self._turn_locks.pop(call.call_id, None)
        return call

    async def idle(self, call_id: str) -> None:
        """Wait until nothing runs for this call (tests, loopback)."""
        while self._tasks.get(call_id):
            await asyncio.gather(*list(self._tasks[call_id]), return_exceptions=True)

    async def aclose(self) -> None:
        for call in self.registry.active():
            await self.hangup(call.call_id)
        if self._engine_task is not None and not self._engine_task.done():
            self._engine_task.cancel()
        if self._engine is not None:
            self._engine.close()
            self._engine = None

    # -- internals -------------------------------------------------------------------------

    def _live(self, call_id: str) -> VoiceCall:
        call = self.get(call_id)
        if not call.active:
            raise VoiceError("call_ended")
        return call

    async def _locked(self, call: VoiceCall, work) -> Any:
        async with self._turn_locks.setdefault(call.call_id, asyncio.Lock()):
            if not call.active:
                work.close()
                return None
            return await work

    def _spawn(self, call: VoiceCall, work) -> None:
        task = asyncio.create_task(work)
        tasks = self._tasks.setdefault(call.call_id, set())
        tasks.add(task)

        def done(finished: asyncio.Task) -> None:
            tasks.discard(finished)
            if not finished.cancelled() and finished.exception() is not None:
                LOGGER.error("voice turn of %s failed", call.call_id, exc_info=finished.exception())
        task.add_done_callback(done)

    async def _brief(self, call: VoiceCall) -> dict:
        context = await self.chat.get_staff_context(call.conversation_id)
        return {"identity": context["identity"], "memory": context["memory"],
                "handoff": context["handoff"]}
