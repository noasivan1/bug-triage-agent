# Shared logic for running one report through the graph.
# Both the demo (main.py) and the CLI (cli.py) use this so the streaming,
# the human-approval pause, and the audit logging behave the same everywhere.

import os
import sys

from langgraph.types import Command

from audit import log_decision


def ensure_api_key() -> None:
    """Fail fast with a friendly message if the key is missing."""
    if not os.environ.get("GEMINI_API_KEY"):
        sys.exit(
            "ERROR: GEMINI_API_KEY is not set.\n"
            "Copy .env.example to .env and add your key, e.g. GEMINI_API_KEY=your_key_here"
        )


def print_step(node, update):
    """One readable line per node, so a run isn't a black box."""
    if node == "preprocess":
        m = update.get("metadata", {})
        print(f"  preprocess  -> masked {m.get('emails_masked', 0)} email(s), "
              f"ticket={m.get('ticket_id')}, error={m.get('error_code')}")
    elif node == "classify":
        c = update["classification"]
        print(f"  classify    -> severity={c['severity']}, urgency={c['urgency']}, "
              f"component={c['component']}, confidence={c['confidence']:.2f}, "
              f"missing_info={c['missing_info']}")
    elif node == "router":
        print(f"  router      -> route={update['route']}  ({update['reason']})")
    else:
        print(f"  {node} done")


def _drive(graph, payload, config, stream):
    """Run (or resume) the graph once. Returns True if it paused on approval."""
    interrupted = False
    for chunk in graph.stream(payload, config, stream_mode="updates"):
        if "__interrupt__" in chunk:
            interrupted = True
            info = chunk["__interrupt__"][0].value
            if stream:
                print("  PAUSED for human approval:")
                print("     " + info["handoff"].replace("\n", "\n     "))
                print(f"     {info['question']}")
        elif stream:
            for node, update in chunk.items():
                print_step(node, update)
    return interrupted


def run_report(graph, text, thread_id, auto_approve=False, stream=True,
               log_path="decisions.log.jsonl"):
    """Run one report end to end. Returns the final state.

    auto_approve=True resumes the escalate pause automatically (needed for
    batch / non-interactive use so it never hangs). With auto_approve=False
    and an interactive terminal, it asks; if stdin is closed it defaults to no.
    """
    config = {"configurable": {"thread_id": thread_id}}

    interrupted = _drive(graph, {"raw_text": text}, config, stream)

    if interrupted:
        if auto_approve:
            decision = "yes"
            if stream:
                print("  auto-approving escalation (--auto-approve)")
        else:
            try:
                decision = input("     approve escalation? (yes/no): ").strip() or "no"
            except EOFError:
                decision = "no"
        _drive(graph, Command(resume=decision), config, stream)

    final = graph.get_state(config).values
    log_decision(final, log_path)
    return final
