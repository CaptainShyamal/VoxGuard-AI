"""Scan tracked repository files and built frontend bundle for accidental secret leakage."""

from __future__ import annotations

import re
import shutil
import subprocess
import sys
from pathlib import Path

PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("groq_api_key", re.compile(r"gsk" + r"_[A-Za-z0-9]{10,}")),
    ("supabase_key", re.compile(r"sb_" + r"(?:secret|publishable)_[A-Za-z0-9_-]{10,}")),
    (
        "postgres_url_with_password",
        re.compile(r"postgres(?:ql)?(?:\+[a-z0-9_]+)?://[^:\s'\"<>]+:([^@\s'\"<>]+)@[^/\s'\"<>]+"),
    ),
    ("jwt_token", re.compile(r"eyJ[A-Za-z0-9_-]{10,}\.eyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}")),
]

BENIGN_PG_PASSWORDS = {
    "voxguard",
    "postgres",
    "password",
    "pass",
    "secret",
    "test",
    "example",
    "changeme",
    "change-me",
    "<password>",
    "...",
}

SKIP_DIR_NAMES = {".git", ".venv", "node_modules", "__pycache__", ".pytest_cache", ".mypy_cache"}


def _git_available() -> bool:
    return shutil.which("git") is not None and Path(".git").exists()


def _git_tracked_files() -> list[Path]:
    proc = subprocess.run(
        ["git", "ls-files", "-z"],
        check=True,
        capture_output=True,
    )
    items = [p for p in proc.stdout.decode("utf-8", errors="replace").split("\0") if p]
    return [Path(item) for item in items]


def _workspace_files() -> list[Path]:
    files: list[Path] = []
    for p in Path(".").rglob("*"):
        if not p.is_file():
            continue
        if any(part in SKIP_DIR_NAMES for part in p.parts):
            continue
        if p.name == ".env" or (p.name.startswith(".env.") and p.name != ".env.example"):
            continue
        files.append(p)
    return files


def _check_dotenv_ignored() -> list[str]:
    if not _git_available():
        return []
    errors: list[str] = []
    tracked = {str(p).replace("\\", "/") for p in _git_tracked_files()}
    if ".env" in tracked:
        errors.append(".env is tracked in git!")
    ignore_proc = subprocess.run(["git", "check-ignore", "-q", ".env"], check=False)
    if ignore_proc.returncode != 0:
        errors.append(".env is NOT ignored by .gitignore!")
    return errors


def _scan_file(path: Path) -> list[str]:
    findings: list[str] = []
    if not path.is_file():
        return findings
    try:
        text = path.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        return findings

    for lineno, line in enumerate(text.splitlines(), start=1):
        for rule_name, pattern in PATTERNS:
            for match in pattern.finditer(line):
                if rule_name == "postgres_url_with_password":
                    pwd = match.group(1)
                    if (
                        pwd.lower() in BENIGN_PG_PASSWORDS
                        or (pwd.startswith("<") and pwd.endswith(">"))
                        or (pwd.startswith("${") and pwd.endswith("}"))
                    ):
                        continue
                findings.append(f"{path}:{lineno}: matched {rule_name}")
    return findings


def main() -> int:
    errors = _check_dotenv_ignored()
    files_to_scan = _git_tracked_files() if _git_available() else _workspace_files()

    dist_dir = Path("frontend/dist")
    if dist_dir.is_dir():
        files_to_scan.extend(p for p in dist_dir.rglob("*") if p.is_file())

    for path in files_to_scan:
        errors.extend(_scan_file(path))

    if errors:
        print("SECRET SCAN FAILED:", file=sys.stderr)
        for err in errors:
            print(f"  - {err}", file=sys.stderr)
        return 1

    print(f"SECRET SCAN PASSED: {len(files_to_scan)} files scanned, 0 leaks.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
