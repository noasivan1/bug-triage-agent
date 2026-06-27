# Deterministic rules that augment the LLM.
# The classifier proposes a severity/urgency/component; these rules let the
# router override it on cases we don't want to leave to a model's judgement.

import re

# Confidence below this means the model isn't sure enough to auto-handle the
# report, so we send it to a human instead.
CONFIDENCE_THRESHOLD = 0.6

# Phrases that must always reach a human, no matter what the model decided.
# These are the "if in doubt, wake someone up" categories: security, data loss,
# and full outages. Matched case-insensitively on word boundaries.
RED_FLAG_PATTERNS = [
    r"data breach",
    r"security",
    r"vulnerabilit(?:y|ies)",
    r"production down",
    r"prod down",
    r"outage",
    r"data loss",
    r"payment",
    r"unauthorized",
]

_RED_FLAG_RE = re.compile("|".join(f"(?:{p})" for p in RED_FLAG_PATTERNS), re.IGNORECASE)


def find_red_flags(text: str) -> list[str]:
    """Return the distinct red-flag phrases found in the text (lowercased)."""
    if not text:
        return []
    found = [m.group(0).lower() for m in _RED_FLAG_RE.finditer(text)]
    # de-duplicate while keeping order
    seen = {}
    for f in found:
        seen.setdefault(f, None)
    return list(seen)
