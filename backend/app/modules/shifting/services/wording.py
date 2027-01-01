"""Which bill lines and flat charges read like a shifting charge. Wording only finds candidates for a person to look
at; it never settles anything by itself."""
import re

_SHIFTING = re.compile(r"shift|\bin\s*(&|and|/|-)\s*out\b|\bmove[\s-]*(in|out)\b|\bmoving\s+(in|out)\b", re.IGNORECASE)


def reads_like_shifting(text) -> bool:
    return bool(_SHIFTING.search(text or ""))
