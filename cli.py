# Command-line entry point for triaging reports.
#
#   single report from a file:   python cli.py --file report.txt
#   single report from stdin:    echo "..." | python cli.py
#   batch a folder of .txt:      python cli.py --batch ./reports
#   batch a CSV:                 python cli.py --batch reports.csv
#
# Use --auto-approve so escalations don't block in batch / non-interactive runs.

import argparse
import csv
import glob
import os
import sys

from dotenv import load_dotenv
from google.genai import errors as genai_errors

from graph import build_graph
from runner import ensure_api_key, run_report

try:
    sys.stdout.reconfigure(encoding="utf-8")
except (AttributeError, ValueError):
    pass


def load_batch(path):
    """Return a list of (id, text) from a folder of .txt files or a CSV."""
    items = []
    if os.path.isdir(path):
        for fp in sorted(glob.glob(os.path.join(path, "*.txt"))):
            with open(fp, encoding="utf-8") as f:
                items.append((os.path.basename(fp), f.read()))
    elif path.lower().endswith(".csv"):
        with open(path, newline="", encoding="utf-8") as f:
            for i, row in enumerate(csv.DictReader(f)):
                text = (row.get("report") or row.get("text")
                        or row.get("description") or next(iter(row.values())))
                items.append((row.get("id") or f"row-{i}", text))
    else:
        raise SystemExit(f"--batch expects a folder or a .csv file, got: {path}")
    if not items:
        raise SystemExit(f"No reports found in: {path}")
    return items


def parse_args():
    p = argparse.ArgumentParser(description="Triage bug reports with LangGraph + Gemini.")
    src = p.add_mutually_exclusive_group()
    src.add_argument("--file", help="classify a single report from this file")
    src.add_argument("--batch", help="classify every report in a folder (*.txt) or CSV")
    p.add_argument("--auto-approve", action="store_true",
                   help="auto-approve escalations (use for batch / non-interactive)")
    p.add_argument("--quiet", action="store_true", help="suppress per-step streaming")
    return p.parse_args()


def run_one(graph, rid, text, args):
    final = run_report(graph, text, thread_id=f"cli-{rid}",
                       auto_approve=args.auto_approve, stream=not args.quiet)
    c = final.get("classification", {})
    print(f"[{rid}] route={final.get('route')} "
          f"severity={c.get('severity')} confidence={c.get('confidence')} "
          f"-> {final.get('reason')}")
    return final


def main():
    args = parse_args()
    load_dotenv()
    ensure_api_key()
    graph = build_graph()

    try:
        if args.batch:
            items = load_batch(args.batch)
            tally = {}
            for rid, text in items:
                final = run_one(graph, rid, text, args)
                tally[final.get("route")] = tally.get(final.get("route"), 0) + 1
            print("\nSummary:", ", ".join(f"{k}={v}" for k, v in sorted(tally.items())))
        else:
            text = open(args.file, encoding="utf-8").read() if args.file else sys.stdin.read()
            if not text.strip():
                raise SystemExit("No input. Pass --file, --batch, or pipe text on stdin.")
            final = run_one(graph, "single", text, args)
            print("\nResponse:")
            print(final.get("response", "(no response)"))
    except genai_errors.ClientError as exc:
        sys.exit(f"\nGemini API error: {exc.message}\n"
                 "Check that GEMINI_API_KEY in .env is a valid key.")

    print("\nDecisions were appended to decisions.log.jsonl")


if __name__ == "__main__":
    main()
