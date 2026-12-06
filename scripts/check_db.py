"""Verify PostgreSQL / Supabase connectivity and transaction-pooler compatibility.

Never logs or prints credentials or full connection strings.
"""

from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path
from urllib.parse import urlsplit


def _load_dotenv() -> None:
    env_path = Path(".env")
    if not env_path.is_file():
        return
    for raw_line in env_path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def _classify_host(host: str | None, port: int | None) -> str:
    if not host:
        return "unknown"
    lowered = host.lower()
    if "pooler.supabase.com" in lowered or port == 6543:
        return "supabase-pooler"
    if lowered.startswith("db.") and lowered.endswith(".supabase.co"):
        return "supabase-direct"
    if lowered in {"localhost", "127.0.0.1", "db", "::1"}:
        return "local-postgres"
    return "remote-postgres"


def _describe_url(url: str) -> str:
    parts = urlsplit(url)
    host = parts.hostname
    port = parts.port or 5432
    db_name = parts.path.lstrip("/") or "<default>"
    host_class = _classify_host(host, port)
    return f"class={host_class} port={port} db={db_name}"


def _to_psycopg_dsn(url: str) -> str:
    if url.startswith("postgresql+psycopg://"):
        return "postgresql://" + url[len("postgresql+psycopg://") :]
    if url.startswith("postgres://"):
        return "postgresql://" + url[len("postgres://") :]
    return url


def _diagnose_error(exc: Exception, host_class: str, port: int | None) -> str:
    msg = str(exc).lower()
    if "network is unreachable" in msg or "address family" in msg or "could not translate host name" in msg or "getaddrinfo" in msg or "10051" in msg or "10060" in msg:
        if host_class == "supabase-direct":
            return (
                "Direct Supabase host appears unreachable (often IPv6-only on networks without IPv6). "
                "Use the Supabase Session pooler URL on port 5432 for MIGRATION_DATABASE_URL."
            )
        return "DNS resolution or TCP reachability failed. Check host, port, and outbound network access."
    if "password authentication failed" in msg or "28p01" in msg:
        return (
            "Authentication failed. Verify database user/password and URL-encode special characters "
            "(@ : / # ? ! &) in the password."
        )
    if "tenant or user not found" in msg:
        return (
            "Supabase pooler rejected tenant/user. Ensure username uses 'postgres.<project-ref>' "
            "and the pooler host matches your project's region."
        )
    if "prepared statement" in msg:
        return "Server-side prepared statements collided with transaction pooling; ensure prepare_threshold=None."
    if "timeout" in msg or "timed out" in msg:
        return f"Connection timed out on port {port or 5432}. Check firewall/network or pooler port (6543 vs 5432)."
    safe_msg = str(exc)
    if "@" in safe_msg and "://" in safe_msg:
        safe_msg = "connection error (URI redacted)"
    return f"Database error ({type(exc).__name__}): {safe_msg}"


def check_connection(url: str, label: str, test_pooler_ops: bool = True) -> bool:
    import psycopg

    parts = urlsplit(url)
    host_class = _classify_host(parts.hostname, parts.port)
    desc = _describe_url(url)
    dsn = _to_psycopg_dsn(url)
    print(f"[{label}] Connecting ({desc})...")
    try:
        with psycopg.connect(dsn, prepare_threshold=None, connect_timeout=10) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT version()")
                row = cur.fetchone()
                version_str = row[0] if row else "unknown"
                print(f"[{label}] OK: {version_str}")

                if test_pooler_ops:
                    # Repeated parameterized statements verify prepare_threshold=None works on PgBouncer transaction poolers.
                    for i in range(5):
                        cur.execute("SELECT %s::int AS n, %s::text AS tag", (i, "pooler-check"))
                        _ = cur.fetchone()
                    conn.commit()

                    # Verify FOR UPDATE SKIP LOCKED inside a transaction using a temporary table.
                    with conn.transaction():
                        cur.execute(
                            "CREATE TEMP TABLE _vg_skip_locked_check ("
                            "id integer PRIMARY KEY, status text NOT NULL"
                            ") ON COMMIT DROP"
                        )
                        cur.execute(
                            "INSERT INTO _vg_skip_locked_check (id, status) VALUES (1, 'QUEUED'), (2, 'QUEUED')"
                        )
                        cur.execute(
                            "SELECT id FROM _vg_skip_locked_check "
                            "WHERE status = %s ORDER BY id FOR UPDATE SKIP LOCKED LIMIT 1",
                            ("QUEUED",),
                        )
                        locked = cur.fetchone()
                        if not locked or locked[0] != 1:
                            raise RuntimeError("SKIP LOCKED test did not return expected row")
                    print(f"[{label}] OK: transaction-pooler prepared-statement & SKIP LOCKED check passed")
        return True
    except Exception as exc:
        diagnosis = _diagnose_error(exc, host_class, parts.port)
        print(f"[{label}] FAILED: {diagnosis}", file=sys.stderr)
        return False


def main() -> int:
    _load_dotenv()
    parser = argparse.ArgumentParser(description="Verify PostgreSQL / Supabase connection")
    parser.add_argument("--check-migration", action="store_true", help="Also verify MIGRATION_DATABASE_URL")
    args = parser.parse_args()

    db_url = os.environ.get("DATABASE_URL", "").strip()
    if not db_url:
        print("[DATABASE_URL] FAILED: DATABASE_URL is not set.", file=sys.stderr)
        return 1

    ok = check_connection(db_url, "DATABASE_URL", test_pooler_ops=True)

    mig_url = os.environ.get("MIGRATION_DATABASE_URL", "").strip()
    if args.check_migration or mig_url:
        if mig_url:
            ok = check_connection(mig_url, "MIGRATION_DATABASE_URL", test_pooler_ops=False) and ok
        elif args.check_migration:
            print("[MIGRATION_DATABASE_URL] SKIPPED: not set (migrations fall back to DATABASE_URL)")

    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
