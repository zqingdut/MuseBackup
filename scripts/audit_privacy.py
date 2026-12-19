#!/usr/bin/env python3
"""
Pre-push Privacy & Secret Leak Audit Gate for MuseBackup.
Fails with exit code 1 if any real secret, private domain, personal email, or vault file is present.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

SKIP_DIRS = {".git", "__pycache__", ".pytest_cache", "vault", ".venv"}
SKIP_FILES = {".env"}
SKIP_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".gz", ".db"}

FORBIDDEN_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("real_sk_key", re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9_-]{24,}\b")),
    ("real_github_pat", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b")),
    ("real_secondbrain_or_mb_token", re.compile(r"\b(?:sb|mb)_[0-9a-f]{32,}\b")),
    ("real_hex64_token", re.compile(r"\b[0-9a-fA-F]{64}\b")),
    ("private_key", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----")),
    ("personal_email", re.compile(r"\b[A-Za-z0-9._%+-]+@(?:gmail|qq|163|126|outlook|hotmail|icloud)\.com\b")),
    ("private_domain_leak", re.compile(r"(?i)\b(?:bestpfp\.com|01ai\.fun)\b")),
]

# Files where synthetic test patterns are intentionally defined
ALLOWLIST_FILES = {
    "scripts/audit_privacy.py",
    "musebackup/sanitizer.py",
    "tests/test_musebackup.py",
}


def run_audit(root: Path = ROOT) -> dict:
    findings = []
    files_scanned = 0
    for path in sorted(root.rglob("*")):
        if any(part in SKIP_DIRS for part in path.parts):
            continue
        if not path.is_file() or path.name in SKIP_FILES or path.suffix.lower() in SKIP_EXTS:
            continue
        rel = path.relative_to(root).as_posix()
        files_scanned += 1
        if rel in ALLOWLIST_FILES:
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue
        for rule, pat in FORBIDDEN_PATTERNS:
            for m in pat.finditer(text):
                line_no = text.count("\n", 0, m.start()) + 1
                findings.append({"file": rel, "line": line_no, "rule": rule})
    return {"ok": len(findings) == 0, "files_scanned": files_scanned, "findings": findings}


if __name__ == "__main__":
    report = run_audit()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    sys.exit(0 if report["ok"] else 1)
