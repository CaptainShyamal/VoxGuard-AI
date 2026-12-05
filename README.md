# VoxGuard AI

Voice-agent safety and compliance auditing framework — **Yubi Engineering Campus Challenge, Problem 4: AI Voice Agent Safety & Invariant Verification**.
Candidate: Shyamal Jana · VIT-AP University · 23BCE7177

## Implementation status (read first)
| Area | Status |
|---|---|
| Documentation and design (`docs/`, `SUBMISSION.md`) | Complete (blueprint) |
| Pinned dependencies (`requirements.txt`, `frontend/package-lock.json`) | Generated and resolved; build in a clean container not yet verified |
| Seed policies and synthetic sample calls (`data/`) | Created |
| Dockerfile / Compose / Makefile | Written; they reference code under `src/`, `migrations/`, `scripts/` that **does not exist yet** |
| Backend, frontend, migrations, tests, scripts | **Not implemented** |
| Benchmarks | **Not measured** — see `docs/BENCHMARK_REPORT.md` |

Nothing in this repository claims measured results. `make run` below is the *target* behaviour once implementation lands.

## One-command run (target)
```bash
make run      # build, start db+api+worker+frontend, seed policies, ingest data/sample_calls.json, print summary
```
Open the dashboard at http://localhost:8080 and the API docs at http://localhost:8000/docs. No credentials are needed; without `GROQ_API_KEY` contextual (AI) policies cannot run and affected calls are reported **PARTIAL / NEEDS_REVIEW**, never compliant. Other targets: `make test`, `make test-invariants`, `make bench`, `make simulate`, `make down`, `make clean`.

## What it does
Transcripts → validate/normalise → PII redaction → deterministic policy rules → LLM contextual evaluation (redacted text only) → bounded risk score and verdict → incidents, audit log, analytics, dashboard. The deterministic engine is authoritative for critical rules; the LLM can only add findings. See [ARCHITECTURE](docs/ARCHITECTURE.md) for diagrams and component contracts.

## Documentation
| Document | Contents |
|---|---|
| [SUBMISSION.md](SUBMISSION.md) | Yubi write-up (≤ 800 words) |
| [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md) | Components, sequence/failure/LLM flows, frontend, capacity model |
| [docs/DESIGN_DECISIONS.md](docs/DESIGN_DECISIONS.md) | ADRs, risk-score formula and worked examples |
| [docs/INVARIANTS.md](docs/INVARIANTS.md) | The 10 invariants: rule, why, enforcement, tests, failure behaviour |
| [docs/DATABASE_SCHEMA.md](docs/DATABASE_SCHEMA.md) | Tables, constraints, indexes, pooling |
| [docs/API_DOCUMENTATION.md](docs/API_DOCUMENTATION.md) | Endpoints and semantics |
| [docs/TESTING.md](docs/TESTING.md) | Test matrix and acceptance criteria |
| [docs/BENCHMARK_REPORT.md](docs/BENCHMARK_REPORT.md) | Methodology and (empty) result tables |
| [docs/SECURITY.md](docs/SECURITY.md) | Threat model and residual risks |
| [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) | Local, Supabase, scaling, operations |
| [docs/AI_ASSISTANCE_LOG.md](docs/AI_ASSISTANCE_LOG.md) | AI tools and reviewed flaws |
| [docs/ANTIGRAVITY_MASTER_PROMPT.md](docs/ANTIGRAVITY_MASTER_PROMPT.md) | **Primary prompt** to paste into Antigravity (with credential setup steps) |
| [docs/ANTIGRAVITY_PROMPTS.md](docs/ANTIGRAVITY_PROMPTS.md) | Fallback: smaller step-by-step phase prompts |
| [docs/LEARNING_GUIDE.md](docs/LEARNING_GUIDE.md) | Teaching guide, defence questions, glossary, checklist |

## Repository structure
Planned; items marked ✔ exist now.
```
.
├── README.md ✔  SUBMISSION.md ✔
├── Dockerfile ✔  docker-compose.yml ✔  Makefile ✔
├── requirements.in ✔  requirements.txt ✔ (frozen)  .env.example ✔  .gitignore ✔
├── alembic.ini                      # to implement
├── migrations/                      # Alembic versions implementing DATABASE_SCHEMA.md
├── src/voxguard/
│   ├── main.py  config.py  worker.py
│   ├── api/            # routers: calls, policies, violations, incidents, analytics, system
│   ├── schemas/        # Pydantic request/response and rule-definition models
│   ├── services/       # ingestion, preprocessing, pii, policy_engine, ai_evaluator,
│   │                   # risk, invariants, incidents, audit, analytics
│   ├── llm/            # base.py, groq_provider.py, disabled_provider.py, prompts.py
│   ├── db/             # models, session, repositories
│   └── simulation/     # seeded synthetic + adversarial transcript generators
├── scripts/            # seed_policies.py, evaluate_samples.py, benchmark.py, simulate_adversarial.py
├── tests/              # unit, integration, api, db, invariants, adversarial, performance
├── data/               # policies.default.json ✔  sample_calls.json ✔
├── frontend/           # package.json ✔ package-lock.json ✔ Dockerfile ✔ nginx.conf ✔; src/ to implement
└── docs/               # ✔ all documents listed above
```

## Assumptions needing your approval
1. Local PostgreSQL by default for the one-command run; Supabase via `DATABASE_URL` (benchmarks will state which).
2. Burst design target of 15 calls/s (80 % of daily calls in 8 h, ×5 burst).
3. Static API keys for v1; operators paste the dashboard key at sign-in.
4. Backend lives in `src/voxguard/` to match the required `src/` layout (not a separate `backend/` directory).
5. Seed severity values, category weights and thresholds are unvalidated starting values.
6. Groq model `llama-3.3-70b-versatile` is a default to verify on your account.
7. Docs other than README/SUBMISSION live in `docs/`.

## Before submitting
Fill the repository URL and commit SHA in `SUBMISSION.md`, complete the benchmark tables only from real runs, add a real AI-flaw incident, and freeze the commit before the Sunday 5:00 PM IST cutoff.
