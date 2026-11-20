"""Stream the reply sentence by sentence, each sentence through the guards before it is sent
(design 18.2).

Two phases, because a sentence already sent cannot be taken back:

* **A** -- nothing sent yet. A bad first sentence cancels the stream and the whole reply is
  rewritten exactly as it is without streaming.
* **B** -- at least one sentence sent. A bad sentence stops the stream; a short safe line
  replaces it where one makes sense, and the model is not called again.

Off by default (``SUDO_STREAM``), so an A/B run is a one-variable change.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass

STREAM_ENV = "SUDO_STREAM"
MAX_SENTENCE_CHARS = 200   # a longer run with no stop is cut at its last comma

#: The sentence a customer gets in place of one that failed in phase B. None: drop it, say nothing.
SAFE_LINES: dict[str, str | None] = {
    "price_claim": "Dạ phần giá em kiểm tra lại chính xác rồi báo mình ngay ạ.",
    "policy_claim": "Dạ phần chính sách này em xác nhận lại rồi báo mình ạ.",
    "state_claim": "Dạ em đang xác minh lại thông tin này ạ.",
    "ask": None,
    "internal": None,
}

_ABBREV = ("TP", "Q", "P", "v.v", "Tp", "St", "Mr", "Ms")
_STOPS = ".!?…"


def enabled() -> bool:
    return (os.environ.get(STREAM_ENV) or "").strip().lower() in ("1", "on", "true")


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
        # "SKU-AP-X. ạ" is a code followed by more words, not the end of a sentence.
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
    from ecommerce_callcenter_agent.agent.persona import _INTERNAL
    from ecommerce_callcenter_agent.agent.verifier import drop_unsupported
    from ecommerce_callcenter_agent.guardrails.output import grounded_output

    if grounded_output(sentence, state) != sentence:
        return "state_claim"
    _, missing = drop_unsupported(sentence, state)
    if missing:
        return "price_claim" if any(c.kind in ("money", "percent") for c in missing) \
            else "policy_claim"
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
    """False sends the turn down the old path.

    A required transfer used to be excluded here, because it relied on a compulsory rewrite.
    The host makes that transfer now (design 11.5), and the reply that follows is ordinary.
    """
    return enabled() and not getattr(context, "final_continuation", False)


# -- one streamed model call ------------------------------------------------------------


@dataclass(frozen=True)
class StreamOutcome:
    text: str            # what the customer was sent, joined
    cut: str | None      # the problem that stopped phase B, if any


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
    a ``StreamOutcome`` when at least one sentence was sent (None otherwise).
    """
    import litellm

    from ecommerce_callcenter_agent.llm.usage import METER

    writer = writer or _writer()
    stream = await context.client.acompletion(
        model=context.model, messages=messages, stream=True,
        stream_options={"include_usage": True}, **kwargs)
    splitter = SentenceSplitter()
    chunks: list = []
    sent: list[str] = []
    mode = "stream"          # stream | tools | rewrite | cut
    cut: str | None = None
    announced = False

    def handle(sentence: str) -> None:
        nonlocal mode, cut
        if mode not in ("stream",):
            return
        kind = check_sentence(sentence, state)
        if kind is None:
            line = render_sentence(sentence, state)
            if line:
                writer({"type": "sentence", "text": line})
                sent.append(line)
            return
        if not sent:                      # phase A: nothing out yet, so rewrite it all
            mode = "rewrite"
            return
        mode, cut = "cut", kind           # phase B: stop here, never call the model again
        safe = SAFE_LINES.get(kind)
        if safe:
            writer({"type": "sentence", "text": safe})
            sent.append(safe)

    async for chunk in stream:
        chunks.append(chunk)
        choices = getattr(chunk, "choices", None) or []
        if not choices:
            continue                      # the trailing usage chunk
        delta = choices[0].delta
        if getattr(delta, "tool_calls", None):
            mode = "tools"
        content = getattr(delta, "content", None)
        if content and mode != "tools":
            if not announced:
                announced = True
                writer({"type": "first_token"})
            for sentence in splitter.feed(content):
                handle(sentence)
    tail = splitter.flush()
    if tail and mode == "stream":
        handle(tail)

    response = litellm.stream_chunk_builder(chunks, messages=messages)
    if response is None:
        raise ValueError("The model stream carried no content.")
    METER.record(response)               # the client only records non-streamed calls
    if sent and not getattr(response.choices[0].message, "tool_calls", None):
        return response, StreamOutcome(" ".join(sent), cut)
    return response, None
