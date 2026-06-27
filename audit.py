# Decision audit log: one JSON line per triaged report.
# Useful for after-the-fact review of what the system decided and why.
# The file is git-ignored (it can contain report text).

import json
from datetime import datetime

DEFAULT_LOG = "decisions.log.jsonl"


def log_decision(state: dict, log_path: str = DEFAULT_LOG) -> dict:
    """Append one decision record to the audit log and return it."""
    record = {
        "timestamp": datetime.now().isoformat(timespec="seconds"),
        "input_excerpt": state.get("cleaned_text", "")[:200],
        "classification": state.get("classification"),
        "route": state.get("route"),
        "reason": state.get("reason"),
    }
    with open(log_path, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")
    return record
