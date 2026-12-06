# VoxGuard AI — AI Assistance Log

This log supports section 8 of `SUBMISSION.md`. Every entry reflects a real flaw or bug observed, diagnosed, and verified with tests or execution during development.

## 1. Tools used
| Tool | Used for | Phase |
|---|---|---|
| Claude (Anthropic) | Requirements analysis, architecture and schema design, initial documentation drafting, lockfile generation | Blueprint |
| Coding Agent / Assistant | Backend implementation, Alembic migrations, Groq integration, React/TypeScript UI, test suites, benchmarking scripts | Implementation |
| Groq (`openai/gpt-oss-120b`) | Runtime contextual policy evaluation inside the product (not a code-generation tool) | Runtime evaluation |

## 2. Reviewed AI-generated flaws

| # | Phase | What was generated / assumed | Why it was wrong | Diagnosis and fix | Evidence |
|---|---|---|---|---|---|
| 0 | Blueprint (minor) | First draft of `Dockerfile` included a stray `pip install --require-virtualenv --help` line before `pip install -r requirements.txt` | Pointless step adding build noise and masking install behaviour | Caught in blueprint review; removed stray line leaving plain `pip install -r requirements.txt` | `Dockerfile` |
| 1 | Implementation (security / policy engine) | Initial ReDoS static scanner (`_has_nested_unbounded_quantifier` in `src/voxguard/schemas/policies.py`) skipped `]` when tracking character classes (`in_char_class`), without inspecting the quantifier immediately following `]` | Allowed pathological patterns like `([a-zA-Z]+)*` past policy validation even though a group containing `+` was followed by outer `*` | Caught when adversarial test `test_t5_redos_static_screen_rejects_pathological_regexes[([a-zA-Z]+)*]` failed with `DID NOT RAISE`; fixed loop so `]` invokes `_read_quantifier(i + 1)` cleanly | `tests/adversarial/test_security_and_redos.py` |
| 2 | Implementation (FastAPI dependency wiring) | Initial `create_app(settings_override=...)` stored custom settings for middleware/startup, but routes calling `Depends(get_settings)` still read process `.env` via `lru_cache` instead of `settings_override` | Auth tests (`INGEST_API_KEY="test-ingest-key"`) failed with `HTTP 401` whenever a local `.env` existed in the workspace | Caught by `test_a02_ingest_codes_and_batch_and_a03_keyset_pagination`; fixed by registering `app.dependency_overrides[get_settings] = lambda: settings` inside `create_app()` | `src/voxguard/main.py`, `tests/api/test_api_contracts.py` |
| 3 | Implementation (zero-key Compose env + analytics double-count) | (a) `.env.example` put inline `# comments` after `GROQ_API_KEY=` and `GROQ_MODEL=`, which Docker Compose `env_file:` passed literally as strings starting with `#`, triggering Groq `HTTP 401` (`auth_error`) instead of `unconfigured`; (b) Overview UI added `partial_calls + failed_calls + needs_review_calls` (`13` out of `10` total calls) | (a) Zero-key runs falsely reported `INVALID_OUTPUT` / `auth_error` instead of `UNAVAILABLE` / `unconfigured`; (b) calls that were both `PARTIAL` and `NEEDS_REVIEW` were counted twice | (a) Caught during cold zero-key Docker verification: moved comments to preceding lines in `.env.example` and stripped leading `#` placeholders in `config.py`; (b) caught during screenshot inspection: added distinct `needing_attention_calls` SQL filter (`OR`) in `analytics.py` | `src/voxguard/config.py`, `.env.example`, `src/voxguard/services/analytics.py`, `docs/screenshots/02-overview-1440.png` |
| 4 | Implementation (Groq free-tier TPM & long calls) | Single-shot Groq calls on 220-turn transcripts (`demo-long-001`) exceeded Groq's 8,000 TPM limit (`HTTP 413`) and ignored `Retry-After` headers on burst HTTP 429 | Long transcripts failed contextual evaluation under free-tier token limits rather than grading cleanly | Caught running `demo.py` against live Groq `openai/gpt-oss-120b`: added `_split_transcript_windows` overlapping turn chunking in `ai_evaluator.py` + `retry_after_seconds` header extraction in `groq_provider.py` | `src/voxguard/services/ai_evaluator.py`, `src/voxguard/llm/groq_provider.py`, `tests/unit/test_ai_evaluator.py` |

## 3. Review discipline
All generated code was read, executed inside clean Docker containers against real PostgreSQL, covered by unit/DB/invariant/adversarial/Vitest tests, and scanned with `scripts/secret_scan.py` before local commits. Seed thresholds and category weights remain explicitly documented as unvalidated starting assumptions.
