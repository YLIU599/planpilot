# PlanPilot: Adaptive Scheduling Agent

PlanPilot turns messy notes about tasks, deadlines, calendar events, availability and work preferences into a weekly schedule that is checked against hard constraints, and replans the remaining work when progress changes.

Live demo: https://planpilot-407136000438.us-central1.run.app (start with **Quick examples**)

Scheduling and constraint checks are plain code; a language model is optional and only helps read the input. A parser (rule-based by default, Gemini optional) builds a typed request, a scheduler places work blocks, a separate validator checks every hard constraint, and an explainer and a replanner work on the validated plan.

## Architecture

```mermaid
flowchart LR
  UI[Web UI] -->|POST /api/v1/plan| P[Parser: rules, optional Gemini via LiteLLM]
  ICS[.ics calendar import] --> P
  P --> REQ[Typed ScheduleRequest]
  REQ --> S[Scheduler: 30-minute grid, urgency and preference scoring]
  S --> V[Validator: conflicts, deadlines, capacity, stage order, unscheduled work]
  V --> E[Explainer: first block, risks, assumptions]
  E --> UI
  UI -->|POST /api/v1/replan| R[Replanner: apply progress, reschedule remaining work]
  R --> S
  EV[Evaluator: same cases, three strategies] --> S
```

| Component | Where | What it does |
|---|---|---|
| Parser | [`app/agents/task_parser.py`](app/agents/task_parser.py), [`fallback_parser.py`](app/agents/fallback_parser.py) | Turns free text into typed tasks (type, effort estimate, deadline, priority, stages) and preferences. Gemini parsing through LiteLLM is optional; the rule-based parser is the default and the fallback. |
| Effort estimation | `fallback_parser.py` | Estimates duration from metadata such as problem count, page count or project deliverables when the user does not give one. |
| Scheduler | [`app/scheduling/engine.py`](app/scheduling/engine.py), [`scoring.py`](app/scheduling/scoring.py) | Builds free intervals from availability minus fixed events, splits tasks into blocks by task type (longer deep-work blocks for problem sets and coding), ranks by urgency, priority and remaining work, and places blocks greedily. Project stages get `not_before` constraints. |
| Validator | [`app/scheduling/validator.py`](app/scheduling/validator.py) | Independently re-checks the rendered schedule: calendar conflicts, overlaps, deadline violations, daily capacity, stage order, unscheduled minutes. |
| Replanner | [`app/agents/replanner.py`](app/agents/replanner.py) | Applies a progress update ("I only did 30 min of Stats HW") and regenerates the remaining work from the updated state. |
| Evaluator | [`app/evals/`](app/evals) | Runs the same cases through PlanPilot and two baselines and aggregates validity and quality metrics. |

All requests and responses are Pydantic models ([`app/schemas.py`](app/schemas.py)).

## Evaluation

`uv run python -m app.evals.runner` runs five synthetic cases (simple feasible homework, calendar-conflict avoidance, a deliberately infeasible deadline, mixed task types, and an evening-focus preference) through three strategies. Results from a run on 2026-12-11:

| Strategy | Valid schedules | Calendar conflicts | Deadline violations | Unscheduled minutes | Mean objective score |
|---|---|---|---|---|---|
| PlanPilot | 5/5 | 0 | 0 | 480 | 96.1 |
| Earliest deadline first | 5/5 | 0 | 0 | 480 | 93.8 |
| Naive equal split | 5/5 | 0 | 0 | 480 | 93.8 |

All three strategies use the same scheduler core and validator, so none of them produces conflicts or deadline violations. The 480 unscheduled minutes all come from the infeasible case, which checks that work that cannot fit is reported. The objective score is PlanPilot's own scoring function (urgency, preference fit, fragmentation): the higher score means its ranking does better on that function, and is not an independent measure of plan quality. Details: [docs/EVALUATION.md](docs/EVALUATION.md).

## Run locally

```bash
uv sync
uv run uvicorn app.main:app --port 8000      # http://localhost:8000, then "Quick examples"
uv run pytest
uv run python -m app.evals.runner
```

Optional Gemini parsing (Vertex AI through LiteLLM): authenticate with `gcloud auth application-default login`, then set `ENABLE_LLM_PARSING=true`, `VERTEX_PROJECT_ID=<project>`, `MODEL=<LiteLLM model string>`. If the model call fails, the app falls back to the rule-based parser. The public demo uses Gemini parsing (`vertex_ai/gemini-3.5-flash`), which adds about 15 seconds per plan. Model calls are capped at 10 per minute and 200 per day per instance; over the cap the demo uses the rule-based parser. The response field `parser_mode` says which parser ran.

## API

| Endpoint | Method | Purpose |
|---|---|---|
| `/` | GET | Web UI |
| `/health` | GET | Health check |
| `/api/v1/sample` | GET | Sample planning input |
| `/api/v1/parse` | POST | Parse planning input |
| `/api/v1/plan` | POST | Parse, schedule, validate and explain |
| `/api/v1/replan` | POST | Apply a progress update and replan |
| `/api/v1/evaluate` | GET | Run the evaluation |

## Deployment

Docker image on Cloud Run, built with Cloud Build: `scripts/deploy_cloudrun.ps1 -ProjectId <gcp-project>`. See [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).

## Limitations

- The scheduler is greedy, not an optimiser (no CP-SAT or MIP); it can miss a better arrangement that a solver would find.
- Calendar import is `.ics` upload; there is no Google Calendar OAuth, so no calendar tokens are stored.
- The rule-based parser handles common phrasings; unusual inputs parse better with the optional model.
- Effort estimates come from task metadata, not from the user's history.

More background: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md), [docs/business-case.md](docs/business-case.md).
