"""Stream the reply sentence by sentence, each sentence through the guards before it is sent
(design 18.2).

A sentence already sent cannot be taken back, so a sentence goes out only once it has passed
the same checks as the whole-reply path. The first one that fails stops the stream:

* nothing sent yet -- the reply is handled exactly as if it had not been streamed;
* something sent -- what is left of the draft is *held* and goes through the whole-reply
  checks and rewrite, with the model told what the customer has already heard. The final
  reply is the sent sentences followed by the checked remainder.

Every model reply that is not a host continuation is streamed this way.
"""
from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import dataclass

LOGGER = logging.getLogger(__name__)

MAX_SENTENCE_CHARS = 200   # a longer run with no stop is cut at its last comma
#: The longest wait for the next piece of a stream, the first one included (which normally
#: comes within 4 s). Past it the stream is dropped and the reply asked for unstreamed,
#: through the client's own stall fallback.
STREAM_STALL_S = 8.0
#: The longest a whole stream may take. An answer is a few hundred tokens and comes in 1-3 s;
#: one trickling in for 26 s was measured, every gap under the stall limit.
STREAM_TOTAL_S = 15.0

#: Told to the model when part of this turn's reply has already reached the customer.
HEARD_NOTE = (
    "Khách đã nghe phần đầu câu trả lời của lượt này: «{heard}». Chỉ viết phần tiếp theo sau "
    "đó: không chào lại, không lặp lại điều đã nói, và không nói ngược với nó.")

_ABBREV = ("TP", "Q", "P", "v.v", "Tp", "St", "Mr", "Ms")
_STOPS = ".!?…"


# -- cutting a token stream into sentences ----------------------------------------------


class SentenceSplitter:
    """Turns arbitrary token pieces into complete sentences.

    A stop is only a boundary once the character after it has arrived, because a token may
    end right after a full stop ("4." then "890.000đ"). Numbers, abbreviations, hyphenated
    codes and URLs are never cut.
    """

    def __init__(self) -> None:
        self._buffer = ""
        self._scanned = 0

    def feed(self, text: str) -> list[str]:
        self._buffer += text or ""
        out: list[str] = []
        while True:
            end = self._next_boundary()
            if end is None:
                cut = self._cut_long()
                if cut is None:
                    break
                end = cut
            sentence = self._buffer[:end].strip()
            self._buffer = self._buffer[end:]
            self._scanned = 0
            if sentence:
                out.append(sentence)
        return out

    def flush(self) -> str | None:
        rest = self._buffer.strip()
        self._buffer, self._scanned = "", 0
        return rest or None

    def _next_boundary(self) -> int | None:
        buffer = self._buffer
        for i in range(self._scanned, len(buffer)):
            char = buffer[i]
            if char == "\n":
                return i + 1
            if char not in _STOPS:
                continue
            if i + 1 >= len(buffer):
                self._scanned = i          # wait for the next character before deciding
                return None
            if not buffer[i + 1].isspace():
                continue                   # "4.890", "TP.HCM", "x.y"
            if char == ".":
                verdict = self._is_not_a_stop(i)
                if verdict is None:
                    self._scanned = i      # the next word has not arrived yet
                    return None
                if verdict:
                    continue
            return i + 1
        self._scanned = len(buffer)
        return None

    def _is_not_a_stop(self, i: int) -> bool | None:
        """True: not a boundary. False: a boundary. None: cannot tell until more text comes."""
        before = self._buffer[:i]
        word = before.rsplit(None, 1)[-1] if before.strip() else ""
        if word in _ABBREV or word.lower().startswith(("http", "www")):
            return True
        if "-" not in word:
            return False
        after = self._buffer[i + 1:].lstrip()
        if not after:
            return None
        # "SKU-AB-1. ạ" is a code followed by more words, not the end of a sentence.
        return after[0].islower() or after[0].isdigit()

    def _cut_long(self) -> int | None:
        if len(self._buffer) <= MAX_SENTENCE_CHARS:
            return None
        comma = self._buffer.rfind(",", 0, MAX_SENTENCE_CHARS)
        return comma + 1 if comma > 0 else None


# -- the guards, one sentence at a time -------------------------------------------------


def check_sentence(sentence: str, state: dict) -> str | None:
    """The kind of problem a sentence has, or None. The same checks as the whole-reply path."""
    from ecommerce_callcenter_agent.agent.ask_guard import redundant_questions
    from ecommerce_callcenter_agent.agent.offers import offer_block_reason
    from ecommerce_callcenter_agent.agent.persona import _INTERNAL, TOOL_MARKUP
    from ecommerce_callcenter_agent.agent.verifier import drop_unsupported
    from ecommerce_callcenter_agent.guardrails.output import grounded_output

    if TOOL_MARKUP.search(sentence):
        return "tool_markup"
    if grounded_output(sentence, state) != sentence:
        return "state_claim"
    _, missing = drop_unsupported(sentence, state)
    if missing:
        return "price_claim" if any(c.kind in ("money", "percent") for c in missing) \
            else "policy_claim"
    if reason := offer_block_reason(sentence, state):
        return reason
    if redundant_questions(sentence, state):
        return "ask"
    if _INTERNAL.search(sentence):
        return "internal"
    return None


def render_sentence(sentence: str, state: dict) -> str:
    """The formatting steps of ``finalize_reply``, applied to one sentence."""
    from ecommerce_callcenter_agent.agent.nodes.respond import normalize_style
    from ecommerce_callcenter_agent.agent.persona import (
        apply_persona, scrub_internal, strip_internal_notes,
    )

    text = strip_internal_notes(sentence)
    text = apply_persona(normalize_style(text), state)
    return scrub_internal(text, state)


def stream_allowed(state: dict, context) -> bool:
    """A host continuation (the call is ending, no customer words) is not streamed.

    A required transfer used to be excluded here, because it relied on a compulsory rewrite.
    The host makes that transfer now (design 11.5), and the reply that follows is ordinary.
    """
    return not getattr(context, "final_continuation", False)


# -- one streamed model call ------------------------------------------------------------


@dataclass(frozen=True)
class StreamOutcome:
    text: str            # what the customer was sent, joined
    held: str | None     # the raw draft from the first failed sentence on, still to check
    reason: str | None   # why that sentence failed


def _noop_writer(_event: dict) -> None:
    return None


def _writer():
    try:
        from langgraph.config import get_stream_writer

        return get_stream_writer()
    except Exception:    # not inside a graph run: nobody is listening
        return _noop_writer


async def stream_completion(state: dict, context, messages: list[dict], kwargs: dict,
                            *, writer=None):
    """Call the model with ``stream=True`` and send guarded sentences as they complete.

    Returns ``(response, outcome)``: the full ``ModelResponse`` rebuilt from the chunks, and
    a ``StreamOutcome`` when at least one sentence was sent (None otherwise). Once a sentence
    fails after others were sent, the stream is read to the end but nothing more is sent:
    the rest comes back as ``outcome.held`` for the whole-reply checks.
    """
    import litellm

    from ecommerce_callcenter_agent.llm.usage import METER

    import time

    from ecommerce_callcenter_agent.agent import timeline

    writer = writer or _writer()
    began = time.perf_counter()
    first_chunk_ms = first_content_ms = None
    stream = await context.client.acompletion(
        model=context.model, messages=messages, stream=True,
        stream_options={"include_usage": True}, **kwargs)
    if isinstance(stream, litellm.ModelResponse):
        # A provider (or a fallback model) that answers a streamed request with the whole
        # response at once: nothing was sent, so the turn is handled as an unstreamed one.
        # The client has already recorded its usage.
        return stream, None
    splitter = SentenceSplitter()
    chunks: list = []
    sent: list[str] = []
    held: list[str] = []
    mode = "stream"          # stream | tools | rewrite | held
    reason: str | None = None
    announced = False

    from ecommerce_callcenter_agent.agent.offers import offer_block_reason
    from ecommerce_callcenter_agent.agent.verifier import bound_reply

    def handle(sentence: str) -> None:
        nonlocal mode, reason
        if mode == "held":
            held.append(sentence)
            return
        if mode != "stream":
            return
        if sent and offer_block_reason(sentence, state):
            return
        # A price stated for the wrong product is corrected before any check sees it.
        sentence = bound_reply(sentence, state, prior_reply=sent[-1] if sent else "")
        kind = check_sentence(sentence, state)
        if kind is None:
            line = render_sentence(sentence, state)
            if line:
                writer({"type": "sentence", "text": line})
                sent.append(line)
            return
        if not sent:                      # nothing out yet: rewrite it all, unstreamed
            mode = "rewrite"
            return
        # Something is out: keep reading, but hold the rest for the whole-reply checks.
        mode, reason = "held", kind
        held.append(sentence)

    from ecommerce_callcenter_agent.llm.client import hard_timeout

    pieces = stream.__aiter__()
    stalled = False
    while True:
        left = STREAM_TOTAL_S - (time.perf_counter() - began)
        try:
            chunk = await hard_timeout(pieces.__anext__(), max(0.0, min(STREAM_STALL_S, left)))
        except StopAsyncIteration:
            break
        except TimeoutError:
            stalled = True
            break
        if first_chunk_ms is None:
            first_chunk_ms = int((time.perf_counter() - began) * 1000)
        chunks.append(chunk)
        choices = getattr(chunk, "choices", None) or []
        if not choices:
            continue                      # the trailing usage chunk
        delta = choices[0].delta
        if getattr(delta, "tool_calls", None):
            mode = "tools"
        content = getattr(delta, "content", None)
        if content and first_content_ms is None:
            first_content_ms = int((time.perf_counter() - began) * 1000)
        if content and mode != "tools":
            if not announced:
                announced = True
                writer({"type": "first_token"})
            for sentence in splitter.feed(content):
                handle(sentence)
    if stalled:
        return await _after_stall(context, messages, kwargs, sent, began)
    tail = splitter.flush()
    if tail and mode in ("stream", "held"):
        handle(tail)

    response = litellm.stream_chunk_builder(chunks, messages=messages)
    if response is None:
        raise ValueError("The model stream carried no content.")
    METER.record(response)               # the client only records non-streamed calls
    timeline.record("llm", began=began, stream=True, purpose="model",
                    first_chunk_ms=first_chunk_ms, first_content_ms=first_content_ms,
                    tool_calls=mode == "tools", sentences_sent=len(sent),
                    **timeline.usage_fields(response))
    if sent:
        # Also when the model went on to call a tool: those sentences were heard, and the
        # next pass must continue from them.
        return response, StreamOutcome(" ".join(sent), " ".join(held) or None, reason)
    return response, None


async def _after_stall(context, messages: list[dict], kwargs: dict, sent: list[str], began):
    """A stream that stopped arriving: ask for the reply unstreamed instead.

    What was already sent stands; the model is told it and writes only the rest, which then
    goes through the whole-reply checks like any held remainder.
    """
    import time

    from ecommerce_callcenter_agent.agent import timeline

    LOGGER.warning("model stream stalled after %.1f s and %d sentences; asking unstreamed",
                   time.perf_counter() - began, len(sent))
    timeline.record("llm", began=began, stream=True, purpose="model", stalled=True,
                    sentences_sent=len(sent))
    heard = " ".join(sent)
    if heard:
        messages = [*messages, {"role": "system", "content": HEARD_NOTE.format(heard=heard)}]
    response = await context.client.acompletion(model=context.model, messages=messages, **kwargs)
    if not sent:
        return response, None
    content = response.choices[0].message.content
    rest = content if isinstance(content, str) and content.strip() else None
    return response, StreamOutcome(heard, rest, "stalled")
