# Bug Triage Workflow

[![CI](https://github.com/<owner>/<repo>/actions/workflows/ci.yml/badge.svg)](https://github.com/<owner>/<repo>/actions/workflows/ci.yml)

A small triage service for incoming bug reports. A report comes in, gets cleaned
and stripped of obvious PII, an LLM classifies it, and a deterministic router
decides what to do with it: ask the reporter for more detail, auto-assign it to a
team, or escalate it to a human. I built it to practice structured LLM output and
the kind of guardrails I'd want before letting a model drive a real workflow.

The LLM proposes a classification. It does not get the final say. A plain-Python
router makes the routing decision and can override the model on anything that
looks risky.

## Quick start

You need a Google Gemini API key. Put it in a `.env` file (see `.env.example`
for the format):

```
GEMINI_API_KEY=your_key_here
```

### Run with Docker

```bash
cp .env.example .env        # then paste your real key into .env
docker compose up --build
```

The key is read from `.env` at runtime. It is never copied into the image.

### Run locally

```bash
python -m venv .venv
source .venv/bin/activate        # Windows: .\.venv\Scripts\activate
pip install -r requirements.txt
cp .env.example .env             # then paste your real key into .env
python main.py
```

`main.py` runs three sample reports that each take a different route. For a real
report, use the CLI:

```bash
python cli.py --file report.txt                 # one report from a file
echo "checkout is down" | python cli.py         # one report from stdin
python cli.py --batch ./reports --auto-approve  # a folder of .txt files
python cli.py --batch reports.csv --auto-approve # a CSV (report/text/description column)
```

Use `--auto-approve` for batch or any non-interactive run so an escalation never
blocks waiting for input.

## How it works

```mermaid
flowchart TD
    START([report in]) --> P[preprocess]
    P --> C[classify with Gemini]
    C --> R{router}
    R -->|red flag OR low confidence OR critical| EH[escalate_human]
    R -->|missing info| RI[request_info]
    R -->|otherwise| AA[auto_assign]
    EH --> E([done])
    RI --> E
    AA --> E
```

The graph has four stages:

1. **preprocess** (plain Python, no LLM). Normalizes whitespace, masks email
   addresses so PII never reaches the model, and pulls out a ticket id and error
   code with regex.
2. **classify** (Gemini). Returns a typed `BugClassification` with severity,
   urgency, component, reproducibility, missing info, a confidence score, and a
   one-line rationale.
3. **router** (plain Python). Looks at the classification and the cleaned text
   and picks the route. This is where the model can be overridden.
4. **handlers**. `request_info` drafts a reply asking for the missing fields,
   `auto_assign` routes to a team by component, and `escalate_human` builds a
   handoff and pauses for human approval before finalizing.

The router applies these rules in order, and records a short reason for the one
that fired:

1. A red-flag phrase in the text (`security`, `data breach`, `data loss`,
   `payment`, `outage`, and similar) forces `escalate_human`, even if the model
   rated the bug low or the report is incomplete.
2. `missing_info` is non-empty, so we can't act yet, route to `request_info`.
3. `confidence` is below 0.6, the model isn't sure enough to auto-handle it, so a
   human looks at it.
4. The model rated `severity == "critical"`, escalate.
5. Otherwise, `auto_assign`.

Putting red flags first is deliberate. A report that mentions a security or
data-loss issue should reach a person even when the model underrates it or the
reporter left out the details.

Every decision is appended as one JSON line to `decisions.log.jsonl` (git-ignored)
so you can review what was decided and why.

## Tech stack

- Python 3.12
- [LangGraph](https://langchain-ai.github.io/langgraph/) for the workflow graph,
  checkpointing, and the human-in-the-loop interrupt
- Google Gemini (`gemini-2.5-flash`) via the `google-genai` SDK
- Pydantic for the typed response schema
- pytest for the test suite
- Docker / Docker Compose for a one-command run
- GitHub Actions for CI

## Example

Input (one of the demo reports):

```
URGENT JIRA-4821: The production checkout service is completely down.
Every payment request returns error E5031 and customers cannot pay.
...
Reported by ops@example.com - please escalate immediately.
```

Output (trimmed):

```
  preprocess  -> masked 1 email(s), ticket=JIRA-4821, error=E5031
  classify    -> severity=critical, urgency=high, component=checkout, confidence=1.00, missing_info=[]
  router      -> route=escalate_human  (red-flag match: payment)
  PAUSED for human approval:
     HUMAN HANDOFF - ESCALATED BUG
       Summary:      The production checkout service is completely down ...
       Severity:     critical
       Routed here:  red-flag match: payment
  auto-approving escalation (--auto-approve)

  FINAL RESULT:
  ... Approval decision: yes
  Handoff finalized and sent to the on-call engineer.
```

The other two demo reports route to `request_info` (a vague report missing steps
and version) and `auto_assign` (a low-severity cosmetic bug).

## Tests

```bash
pytest
```

The tests are deterministic and never call Gemini, so they run anywhere without a
key. They cover:

- preprocessing: email masking, ticket-id and error-code extraction, whitespace
- red-flag detection
- every routing rule, including the hard cases: a red flag overriding a low model
  severity, a red flag beating missing info, low-confidence escalation, and the
  confidence threshold boundary
- the audit log writing one valid JSON line per decision

## Quality gates

| Gate | How it's enforced |
|------|-------------------|
| Structured output is valid | Gemini is given the Pydantic model as `response_schema`; the reply is parsed with `resp.parsed`, not hand-rolled JSON parsing |
| Routing rules hold | Unit tests assert the route for each rule and priority order |
| Red-flag override works | Tests confirm a security/data-loss report escalates even at low model severity or with missing info |
| Preprocessing is correct | Tests on email masking and id/error extraction |
| CI is green | GitHub Actions runs `pytest` on every push and PR |

## Engineering decisions and tradeoffs

**Why LangGraph.** The problem is naturally a small state machine: a few nodes,
one branch point, and a step that needs to pause and resume. LangGraph gives me
the conditional edges, the streamed per-node updates, and the interrupt-with-
checkpointer pattern without writing that plumbing myself.

**Why a deterministic router instead of letting the model route.** I want the
routing logic to be readable, testable, and stable. A model can rate a security
report as "low" or return slightly different severities across runs. By keeping
the decision in plain Python, the risky paths are guaranteed and covered by tests
that don't depend on the model's mood that day. The model classifies; the code
decides.

**Why confidence-based escalation.** A confident wrong answer is worse than an
honest "I'm not sure". When the model reports low confidence, the cheaper and
safer move is to put a human in the loop rather than auto-assign and hope.

**Why the tests skip the LLM.** Tests that call Gemini would be slow, cost money,
need a key in CI, and flake when the model's wording shifts. The valuable logic to
test is the deterministic part: preprocessing and routing. So I test that directly
and keep the suite fast and reproducible.

## Known limitations

- Red-flag matching is keyword and regex based, so it can miss a paraphrase
  ("someone got into our database") and can fire on a quoted false positive.
- The team-by-component mapping is a small hardcoded table, not a real directory.
- The component taxonomy is fixed in code. A new component means a code change.
- The human approval step is simulated in the demo and CLI. There's no real queue
  or UI behind it.
- Classification quality depends on the model and the prompt; I haven't tuned it
  against a large labeled set.

## What I'd improve next

- Add an embeddings-based or LLM-judge second pass for red flags to catch
  paraphrased security and data-loss reports.
- Track classification accuracy against a labeled dataset and report it in CI.
- Move the component taxonomy and team mapping into config instead of code.
- Replace the simulated approval with a real review queue and notifications.
- Add structured logging and basic metrics (route counts, escalation rate) on top
  of the audit log.
