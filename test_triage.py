# Deterministic tests for the parts that don't need the LLM:
# preprocessing, the red-flag rules, the routing decisions (including the hard
# override cases), and the audit log. None of these call Gemini.

import json

from audit import log_decision
from nodes import preprocess, router
from rules import CONFIDENCE_THRESHOLD, find_red_flags


def classification(**overrides):
    """A complete, valid classification dict; override fields per test."""
    base = {
        "severity": "low",
        "urgency": "low",
        "component": "billing",
        "is_reproducible": True,
        "missing_info": [],
        "confidence": 0.9,
        "rationale": "routine cosmetic issue",
        "summary": "a small bug",
    }
    base.update(overrides)
    return base


def route_of(text="a normal report", **overrides):
    """Run the router on a built state and return (route, reason)."""
    state = {"cleaned_text": text, "classification": classification(**overrides)}
    out = router(state)
    return out["route"], out["reason"]


# --- preprocessing ---

def test_preprocess_masks_email():
    out = preprocess({"raw_text": "contact me at jane.doe@gmail.com please"})
    assert "jane.doe@gmail.com" not in out["cleaned_text"]
    assert "[EMAIL]" in out["cleaned_text"]
    assert out["metadata"]["emails_masked"] == 1


def test_preprocess_extracts_ticket_and_error_code():
    out = preprocess({"raw_text": "JIRA-4821: checkout returns error E5031"})
    assert out["metadata"]["ticket_id"] == "JIRA-4821"
    assert out["metadata"]["error_code"] == "E5031"


def test_preprocess_no_pii_or_ids():
    out = preprocess({"raw_text": "the   save button   is misaligned"})
    assert out["metadata"]["emails_masked"] == 0
    assert out["metadata"]["ticket_id"] is None
    assert out["metadata"]["error_code"] is None
    assert out["cleaned_text"] == "the save button is misaligned"


# --- red-flag detection ---

def test_find_red_flags_matches_security_terms():
    assert find_red_flags("we think there was a data breach") == ["data breach"]
    assert "security" in find_red_flags("possible security issue here")


def test_find_red_flags_empty_when_clean():
    assert find_red_flags("the save button is misaligned") == []


# --- routing rules (priority order: red-flag, missing_info, confidence, severity) ---

def test_route_missing_info():
    route, _ = route_of(missing_info=["steps to reproduce"])
    assert route == "request_info"


def test_route_critical_escalates():
    route, reason = route_of(severity="critical")
    assert route == "escalate_human"
    assert "critical" in reason


def test_route_routine_auto_assign():
    route, _ = route_of(severity="low", confidence=0.95)
    assert route == "auto_assign"


def test_red_flag_overrides_low_model_severity():
    # model says "low", but the text mentions a security issue -> human
    route, reason = route_of(text="minor wording issue but possible security hole",
                             severity="low", confidence=0.99)
    assert route == "escalate_human"
    assert "red-flag" in reason


def test_red_flag_beats_missing_info():
    # data loss must reach a human even when the report is incomplete
    route, _ = route_of(text="users report data loss after sync",
                        missing_info=["steps to reproduce"])
    assert route == "escalate_human"


def test_low_confidence_escalates():
    route, reason = route_of(severity="medium", confidence=0.4)
    assert route == "escalate_human"
    assert "confidence" in reason


def test_confidence_threshold_boundary():
    # strictly below the threshold escalates; at/above it does not
    assert route_of(severity="low", confidence=CONFIDENCE_THRESHOLD - 0.01)[0] == "escalate_human"
    assert route_of(severity="low", confidence=CONFIDENCE_THRESHOLD)[0] == "auto_assign"


def test_missing_info_beats_low_confidence():
    route, _ = route_of(missing_info=["logs"], confidence=0.1)
    assert route == "request_info"


# --- audit log ---

def test_log_decision_appends_one_json_line(tmp_path):
    log = tmp_path / "decisions.log.jsonl"
    state = {
        "cleaned_text": "checkout is down",
        "classification": classification(severity="critical"),
        "route": "escalate_human",
        "reason": "model rated severity=critical",
    }
    log_decision(state, log_path=str(log))
    log_decision(state, log_path=str(log))

    lines = log.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 2
    record = json.loads(lines[0])
    assert record["route"] == "escalate_human"
    assert record["reason"] == "model rated severity=critical"
    assert "timestamp" in record
