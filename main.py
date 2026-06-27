# Demo: run three sample bug reports through the triage graph with streaming.
# Each report is built to take a different route. Escalations are auto-approved
# here so the demo finishes on its own.

import sys

from dotenv import load_dotenv
from google.genai import errors as genai_errors

from graph import build_graph
from runner import ensure_api_key, run_report

# Some terminals (Windows) aren't UTF-8 by default; make output safe either way.
try:
    sys.stdout.reconfigure(encoding="utf-8")
except (AttributeError, ValueError):
    pass

load_dotenv()  # reads GEMINI_API_KEY from .env


SAMPLES = [
    (
        "Critical outage (expected route: escalate_human)",
        """
        URGENT JIRA-4821: The production checkout service is completely down.
        Every payment request returns error E5031 and customers cannot pay.
        Steps to reproduce: 1) open checkout 2) enter card 3) submit -> 500.
        Happens 100% of the time on app version 4.2.0, started after today's deploy.
        Attached server logs show a database connection pool exhaustion.
        Reported by ops@example.com - please escalate immediately.
        """,
    ),
    (
        "Vague report (expected route: request_info)",
        """
        hey the app is broken on my phone it doesnt work anymore plz fix
        contact me at jane.doe@gmail.com
        """,
    ),
    (
        "Routine bug (expected route: auto_assign)",
        """
        Minor: on the billing settings page the 'Save' button label is
        misaligned by a few pixels on Firefox 126. Not urgent. To reproduce,
        open Settings > Billing on a 1080p screen. Version 4.2.0.
        """,
    ),
]


def main():
    ensure_api_key()
    graph = build_graph()

    try:
        for i, (title, text) in enumerate(SAMPLES):
            print("=" * 70)
            print(f"REPORT: {title}")
            print("=" * 70)
            final = run_report(graph, text, thread_id=f"demo-{i}", auto_approve=True)
            print("\n  FINAL RESULT:")
            print("  " + final.get("response", "(no response)").replace("\n", "\n  "))
            print()
    except genai_errors.ClientError as exc:
        sys.exit(f"\nGemini API error: {exc.message}\n"
                 "Check that GEMINI_API_KEY in .env is a valid key.")

    print("Decisions were appended to decisions.log.jsonl")


if __name__ == "__main__":
    main()
