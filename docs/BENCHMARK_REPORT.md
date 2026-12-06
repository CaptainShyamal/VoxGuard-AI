# VoxGuard AI — Benchmark Report

> **Status: MEASURED across all four separated result classes.** Every figure below comes directly from `scripts/benchmark.py`, container Postgres metrics, and `GET /api/v1/system/invariants` on the stated environment. Extrapolations are explicitly labelled `PROJECTED`.

## 1. Workload arithmetic (from the challenge's 100,000 calls/day)

| Quantity | Value | Basis |
|---|---|---|
| Uniform average | 100,000 / 86,400 = **1.157 calls/s** | arithmetic |
| Business-hours average | 80,000 / 28,800 = **2.78 calls/s** | *assumption:* 80 % of calls in 8 h |
| Burst design target | ≈ 13.9 → **15 calls/s** | *assumption:* 5× the business-hours average |
| LLM concurrency required | `λ × L` (Little's law) | `L` = measured Groq latency `1.084 s` avg (`1.581 s` p95) → `15 × 1.084 ≈ 16.3` (~24 at p95) in flight |

## 2. Result classes (never mixed in one table)

| Class | Definition |
|---|---|
| **M-LOCAL** | Measured on stated host running Docker Compose PostgreSQL 16.6 with `LLM_PROVIDER=disabled` (deterministic-only) |
| **M-MOCK** | Measured with benchmark-only `_SimulatedDelayLLMProvider` (250 ms latency, semaphore 8); validates queueing/concurrency only, says nothing about Groq |
| **M-HOSTED-DB** | Measured against managed Supabase PostgreSQL 17.12 (`ap-southeast-2` transaction pooler port `6543`) over WAN from local `api`/`worker`, `LLM_PROVIDER=disabled` |
| **M-LIVE-LLM** | Measured against real Groq API (`openai/gpt-oss-120b`) on local Compose Postgres (`ap-southeast-2` free-tier rate limits apply) |
| **THEORETICAL** | Derived from formulas/limits, not measured |
| **PROJECTED** | Extrapolation from M-* results with stated assumptions; always labelled |

## 3. Methodology
- **Harness:** `scripts/benchmark.py` (`httpx` async client, fixed seeds `2026..2031`, synthetic calls via `simulation.generators.generate_synthetic_calls`, 4–16 turns).
- **Phases:** warm-up (5 %, separate `*-warmup` `source_system`, excluded from metrics) → measured run → full queue drain (`QUEUED`/`LEASED` == 0).
- **Correctness check:** `/api/v1/system/invariants` executed at end of every run; every table below passed with **0 invariant violations**.
- **Environment:** Linux WSL2 (`Linux-6.6.87.2-microsoft-standard-WSL2-x86_64`), Python `3.12.8`, 12 vCPU, `7.59 GiB` container-visible RAM, Docker `29.4.0`, `WORKER_CONCURRENCY=8` (local/mock) / `4` (hosted-db).

## 4. Targets (design goals)
| Goal | Target | Status |
|---|---|---|
| Sustain the 15 calls/s burst target without growing queue unboundedly | queue drains after burst | Met in M-LOCAL (`+158 ms` drain) & M-MOCK (`+320 ms` drain) |
| Zero invariant violations in every run | 0 | Met across all 4 benchmark classes (`all_passed = true`) |
| Error rate in M-LOCAL, M-MOCK runs | 0 % excluding injected faults | Met (`0.0 %`) |

## 5. Results (measured)

### 5.1 M-LOCAL (deterministic-only, local PostgreSQL 16.6)
Environment: Docker Compose (`db` Postgres 16.6, `api` + `worker` concurrency 8, `LLM_PROVIDER=disabled`).

| Run (seed) | Submitted / Distinct | Ingest / E2E Throughput (calls/s) | API p50 / p95 / p99 (ms) | E2E p50 / p95 / p99 (ms) | Error rate | Peak RSS (MB) | Invariants |
|---|---|---|---|---|---|---|---|
| Closed-loop c=16 (`2026`) | 1,000 / 1,000 (0 dup) | 69.95 ingest / **42.54** E2E | 220.48 / 325.28 / 372.87 | 5,170.59 / 8,835.45 / 9,178.26 | 0.0 % | 207.12 | 0 violations |
| 15 calls/s burst + 30 % dup (`2028`) | 300 / 213 (87 dup 200s) | 15.04 ingest / **10.59** unique E2E | 15.97 / 28.78 / 37.02 | 111.23 / 236.45 / 294.56 | 0.0 % | 203.73 | 0 violations |

### 5.2 M-MOCK (simulated LLM latency = 250 ms, `LLM_MAX_CONCURRENCY=8`)
Environment: Local Compose Postgres 16.6, Compose `worker` stopped, in-process 8-worker pool running `_SimulatedDelayLLMProvider(delay_ms=250)` at 15 calls/s arrival rate (`seed=2029`).

| Provider concurrency | Submitted (`COMPLETED`) | Ingest / E2E Throughput | E2E p50 / p95 / p99 (ms) | Queue drain time after last arrival | Error rate | Peak RSS (MB) |
|---|---|---|---|---|---|---|
| 8 | 200 (`200 COMPLETED`) | 15.06 / **14.71** calls/s | 291.09 / 317.19 / 329.45 | **+0.32 s** (`13.60 s - 13.28 s`) | 0.0 % | 210.56 |

### 5.3 M-HOSTED-DB (Supabase PostgreSQL 17.12)
Environment: Managed Supabase PostgreSQL 17.12 (`aws-1-ap-southeast-2.pooler.supabase.com:6543`, Transaction Pooler, `prepare_threshold=None`, deny-all RLS), client/workers running from local Docker over WAN (`DB_POOL_SIZE=5`, `WORKER_CONCURRENCY=4`, `LLM_PROVIDER=disabled`), cleaned up afterwards via schema reset (`calls=0`, `policies=11`).

| Run (seed) | Calls | Ingest / E2E Throughput | API p50 / p95 / p99 (ms) | E2E p50 / p95 (ms) | Error rate | Peak RSS (MB) | Invariants |
|---|---|---|---|---|---|---|---|
| Closed-loop c=8 (`2030`) | 100 / 100 | 2.76 / **0.22** calls/s | 2,707.73 / 3,268.83 / 4,157.96 | 211,636.08 / 393,606.73 | 0.0 % | 267.18 | 0 violations |

*Diagnosis:* Sequential ORM roundtrips inside `ingest_call` and `process_leased_job` (~12–15 queries per call) amplify cross-region WAN RTT (~200–250 ms/roundtrip), whereas same-host Compose achieves `42.54 calls/s`. Production workers must be co-located in the same AWS region/VPC as Supabase PostgreSQL, and batching audit/violation writes further reduces roundtrip count.

### 5.4 M-LIVE-LLM (Groq `openai/gpt-oss-120b`, 2026-12-06, 50 calls)
Environment: Local Compose Postgres 16.6, `openai/gpt-oss-120b`, arrival rate `0.30 calls/s`, client concurrency `2`, `seed=2031` (Groq free tier).

| Calls | Status mix | LLM latency avg / p95 | E2E p50 / p95 (ms) | Rate-limit (429) responses | Invalid-output rate | PARTIAL rate | Invariants |
|---|---|---|---|---|---|---|---|
| 50 (`0` http errors) | 34 `COMPLETED`, 16 `PARTIAL`, 0 `FAILED` | **1,083.7 ms** / **1,580.5 ms** | 10,434.14 / 28,332.55 | 16 / 50 (32.0 %) | **0 / 50 (0.0 %)** | 16 / 50 (32.0 %) | 0 violations |

All 16 `PARTIAL` completions were cleanly degraded HTTP 429 rate-limit responses under Groq free-tier token-per-minute limits (~8,000 TPM), with zero `COMPLIANT` false passes and zero invariant violations.

### 5.5 Detection quality (synthetic labelled sets — not production accuracy)
- **PII detection (`tests/unit/test_pii.py::test_u04_corpus_precision_and_recall`, 13 labelled synthetic strings covering Luhn, Verhoeff Aadhaar, PAN, IFSC, email, phone, account, OTP/CVV, password, DOB, spoken OTP, invalid checksum negative control):** precision `1.00`, recall `1.00` on this 13-item synthetic corpus.
- **Out-of-sample policy generalisation (`tests/integration/test_evaluation_and_generalisation.py::test_g01_out_of_sample_generalisation_precision_and_recall`, 40 paraphrased calls, `seed=999`):** precision `1.00`, recall `1.00` against deterministic rules on generated paraphrases.
- **Caveat:** Synthetic test precision/recall cannot establish real-world production accuracy; uncalibrated seed weights and regex gaps remain explicit limitations.

## 6. THEORETICAL / PROJECTED capacity
- **PROJECTED deterministic daily ceiling (M-LOCAL `42.54 calls/s` × `86,400 s` × `50 %` utilisation):** ~`1,837,700` calls/day (18.4× the 100,000 calls/day target on Postgres alone when LLM is bypassed or mocked).
- **PROJECTED LLM-enabled burst sizing (THEORETICAL Little's Law on M-LIVE-LLM `L = 1.084 s`):** sustaining `15 calls/s` requires `15 × 1.084 ≈ 17` concurrent LLM slots (~24 at p95 `1.58 s`) and `~540,000 TPM` (~67× Groq free-tier's `8,000 TPM`). Scaling to 10× (`150 calls/s`, 1M calls/day) requires a broker queue, DB partitioning/archival, selective deterministic-first triage, and paid high-TPM LLM tiers.

## 7. Known limitations of the methodology
Single-machine load generator shares CPU/memory with local containers; synthetic transcripts are shorter (`4–16` turns) than real multi-minute transcripts; hosted DB/LLM benchmarks vary with WAN RTT and Groq free-tier quotas; `100,000`-call full-day soak runs are `PROJECTED`, not executed.
