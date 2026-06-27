# Node functions for the triage graph.
# Each one gets the shared state and returns the fields it wants to update.
# Only classify() talks to the LLM - preprocess and router are plain python.

import os
import re
from typing import TypedDict

from google import genai
from langgraph.types import interrupt

from rules import CONFIDENCE_THRESHOLD, find_red_flags
from schema import BugClassification


# state that flows through the graph
class TriageState(TypedDict, total=False):
    raw_text: str          # the original report
    cleaned_text: str      # after whitespace + email masking
    metadata: dict         # ticket id / error code / how many emails we hid
    classification: dict   # BugClassification as a dict (filled by the LLM)
    route: str             # which branch the router picked
    reason: str            # human-readable reason for that route
    red_flags: list        # red-flag phrases the router matched (if any)
    response: str          # final text from whichever handler ran


# --- 1. preprocess (no LLM) ---

email_pattern = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
ticket_pattern = re.compile(r"\b[A-Z]{2,}-\d+\b")                       # e.g. JIRA-4821
error_pattern = re.compile(r"\b(?:err(?:or)?[ -]?\d+|E\d{2,})\b", re.IGNORECASE)  # E5031, ERR-12


def preprocess(state: TriageState) -> dict:
    raw = state["raw_text"]

    # hide emails first so PII never reaches the LLM
    masked, n_emails = email_pattern.subn("[EMAIL]", raw)

    # squeeze repeated whitespace/newlines into single spaces
    cleaned = re.sub(r"\s+", " ", masked).strip()

    ticket = ticket_pattern.search(cleaned)
    error = error_pattern.search(cleaned)

    metadata = {
        "emails_masked": n_emails,
        "ticket_id": ticket.group(0) if ticket else None,
        "error_code": error.group(0) if error else None,
    }
    return {"cleaned_text": cleaned, "metadata": metadata}


# --- 2. classify (LLM, structured output) ---

def get_client():
    # build the client only when we actually need it, so the graph can be
    # imported without a key being set
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        raise RuntimeError(
            "GEMINI_API_KEY is not set. Copy .env.example to .env and paste "
            "your key before running main.py."
        )
    return genai.Client(api_key=key)


def classify(state: TriageState) -> dict:
    client = get_client()

    prompt = (
    "You are a bug-report triage assistant. Classify the bug report below "
    "and fill in every field of the schema.\n"
    "- severity means impact on users or the system.\n"
    "- urgency means time pressure / how quickly it needs attention.\n"
    "- component must be one of the known system components in the schema.\n"
    "- confidence must be a number from 0.0 to 1.0.\n"
    "- rationale should be one short sentence explaining the severity, urgency and component.\n"
    "For missing_info, list anything a developer would still need "
    "(steps to reproduce, version, logs, environment...). "
    "Use an empty list if the report is already complete.\n\n"
    f"BUG REPORT:\n{state['cleaned_text']}"
    )

    # passing the pydantic model as response_schema forces valid JSON back
    resp = client.models.generate_content(
        model="gemini-2.5-flash",
        contents=prompt,
        config={
            "response_mime_type": "application/json",
            "response_schema": BugClassification,
        },
    )

    # resp.parsed is already a BugClassification; store it as a plain dict
    result: BugClassification = resp.parsed
    return {"classification": result.model_dump()}


# --- 3. router (no LLM) ---
# The classifier proposes a severity/component; the router makes the final call
# and can override the model. The priority order below is deliberate: anything
# that looks like a security/data-loss/outage issue goes to a human first, even
# if the report is incomplete or the model rated it low.

def router(state: TriageState) -> dict:
    c = state["classification"]
    red_flags = find_red_flags(state.get("cleaned_text", ""))

    if red_flags:
        route = "escalate_human"
        reason = "red-flag match: " + ", ".join(red_flags)
    elif c["missing_info"]:
        route = "request_info"
        reason = "missing info: " + ", ".join(c["missing_info"])
    elif c["confidence"] < CONFIDENCE_THRESHOLD:
        route = "escalate_human"
        reason = f"low confidence ({c['confidence']:.2f} < {CONFIDENCE_THRESHOLD})"
    elif c["severity"] == "critical":
        route = "escalate_human"
        reason = "model rated severity=critical"
    else:
        route = "auto_assign"
        reason = f"routine (severity={c['severity']}, confidence={c['confidence']:.2f})"

    return {"route": route, "reason": reason, "red_flags": red_flags}


def route_decision(state: TriageState) -> str:
    # used by the conditional edges - just hands back what the router decided
    return state["route"]


# --- handlers ---

# which team owns which component
teams = {
    "auth": "Identity Team",
    "billing": "Payments Team",
    "database": "Platform Team",
    "frontend": "Web Team",
    "api": "Backend Team",
    "checkout": "Payments Team",
}


def request_info(state: TriageState) -> dict:
    c = state["classification"]
    needed = "\n".join(f"  - {item}" for item in c["missing_info"])
    response = (
        "Thanks for the report! Before we can investigate, could you please "
        "provide the following:\n"
        f"{needed}\n\n"
        f"(Summary on file: {c['summary']})"
    )
    return {"response": response}


def auto_assign(state: TriageState) -> dict:
    c = state["classification"]
    team = teams.get(c["component"].lower(), "Triage Team")
    response = (
        f"Auto-acknowledged. Assigned to {team} "
        f"(component={c['component']}, severity={c['severity']}, urgency={c['urgency']}).\n"
        f"Summary: {c['summary']}\n"
        f"Rationale: {c['rationale']}\n"
        f"Routed here: {state.get('reason', '')}"
    )
    return {"response": response}


def escalate_human(state: TriageState) -> dict:
    c = state["classification"]
    meta = state.get("metadata", {})

    handoff = (
        "HUMAN HANDOFF - ESCALATED BUG\n"
        f"  Summary:      {c['summary']}\n"
        f"  Component:    {c['component']}\n"
        f"  Reproducible: {c['is_reproducible']}\n"
        f"  Ticket id:    {meta.get('ticket_id')}\n"
        f"  Error code:   {meta.get('error_code')}\n"
        f"  Severity:     {c['severity']}\n"
        f"  Urgency:      {c['urgency']}\n"
        f"  Confidence:   {c['confidence']:.2f}\n"
        f"  Rationale:    {c['rationale']}\n"
        f"  Routed here:  {state.get('reason', '')}\n"
    )

    # stop here and wait for a human. interrupt() pauses the graph and the value
    # we pass shows up to the caller; whatever they send back becomes `decision`.
    # (needs a checkpointer on the compiled graph)
    decision = interrupt({"handoff": handoff, "question": "Approve escalation? (yes/no)"})

    response = (
        f"{handoff}\n\n"
        f"Approval decision: {decision}\n"
        "Handoff finalized and sent to the on-call engineer."
    )
    return {"response": response}
