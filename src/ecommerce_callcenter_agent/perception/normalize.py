"""Conservative chat cleaning; original evidence is retained by the caller."""
import re
import unicodedata

from ecommerce_callcenter_agent.guardrails.pii import TOKEN, safe_text

CHAT_WORDS = {"ko": "không", "khoong": "không", "sp": "sản phẩm", "dc": "được"}



def normalize(text: str) -> str:
    if not isinstance(text, str) or not text.strip():
        raise ValueError("Expected nonblank tokenized chat text")
    safe_text(text)
    def clean(part: str) -> str:
        part = unicodedata.normalize("NFC", part)
        part = re.sub(r"\s+", " ", part)
        # Hyphenated SKU/identifier components are deliberately not expanded.
        return re.sub(r"(?<![\w-])(?:ko|khoong|sp|dc)(?![\w-])",
                      lambda m: CHAT_WORDS[m.group().lower()], part, flags=re.I)
    result, offset = [], 0
    for match in TOKEN.finditer(text):
        result.extend((clean(text[offset:match.start()]), match.group()))
        offset = match.end()
    result.append(clean(text[offset:]))
    return "".join(result).strip()
