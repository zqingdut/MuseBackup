"""Secret and sensitive-data scanner / optional redactor for MuseBackup exports."""

from __future__ import annotations

import re
from typing import Any

SECRET_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("openai_or_sk_key", re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9_-]{20,}\b")),
    ("github_pat", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b")),
    ("github_fine_grained", re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}\b")),
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("private_key_block", re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----")),
    ("bearer_token", re.compile(r"(?i)(Authorization\s*:\s*Bearer\s+)([A-Za-z0-9._-]{16,})")),
    ("generic_secret_kv", re.compile(r"(?i)\b(api[_-]?key|secret[_-]?key|access[_-]?token|password)\s*[:=]\s*['\"]?([A-Za-z0-9._/-]{16,})['\"]?")),
]


def scan_text(text: str, location: str = "") -> list[dict[str, Any]]:
    """Return list of potential secret findings in text without exposing raw secrets."""
    findings: list[dict[str, Any]] = []
    if not text:
        return findings
    for rule_name, pattern in SECRET_PATTERNS:
        for match in pattern.finditer(text):
            raw = match.group(0)
            preview = raw[:6] + "..." + raw[-3:] if len(raw) > 12 else "***"
            line_no = text.count("\n", 0, match.start()) + 1
            findings.append(
                {
                    "rule": rule_name,
                    "location": location,
                    "line": line_no,
                    "preview": preview,
                }
            )
    return findings


def redact_text(text: str) -> tuple[str, int]:
    """Replace detected secret literals with safe placeholders."""
    if not text:
        return text, 0
    count = 0
    out = text
    for rule_name, pattern in SECRET_PATTERNS:
        if rule_name == "bearer_token":
            def _repl_bearer(m: re.Match[str]) -> str:
                nonlocal count
                count += 1
                return f"{m.group(1)}[REDACTED_BEARER_TOKEN]"
            out = pattern.sub(_repl_bearer, out)
        elif rule_name == "generic_secret_kv":
            def _repl_kv(m: re.Match[str]) -> str:
                nonlocal count
                count += 1
                return f"{m.group(1)}=[REDACTED_SECRET]"
            out = pattern.sub(_repl_kv, out)
        else:
            def _repl_all(m: re.Match[str], rn: str = rule_name) -> str:
                nonlocal count
                count += 1
                return f"[REDACTED_{rn.upper()}]"
            out = pattern.sub(_repl_all, out)
    return out, count


def sanitize_bundle(bundle: dict[str, Any], redact: bool = False) -> tuple[dict[str, Any], dict[str, Any]]:
    """Scan (and optionally redact) all text fields in a Muse snapshot bundle."""
    findings: list[dict[str, Any]] = []
    redacted_count = 0

    def _process(text: str, loc: str) -> str:
        nonlocal redacted_count
        findings.extend(scan_text(text, loc))
        if redact:
            cleaned, n = redact_text(text)
            redacted_count += n
            return cleaned
        return text

    result = json_clone(bundle)

    for cf in result.get("core_files", []):
        cf["content"] = _process(cf.get("content", ""), f"core_files/{cf.get('name', '')}")

    for sk in result.get("skills", []):
        slug = sk.get("slug", "unknown")
        if "skill_md" in sk:
            sk["skill_md"] = _process(sk.get("skill_md", ""), f"skills/{slug}/SKILL.md")
        for extra in sk.get("files", []):
            extra["content"] = _process(extra.get("content", ""), f"skills/{slug}/{extra.get('path', '')}")

    for mem in result.get("memories", []):
        mem["content"] = _process(mem.get("content", ""), f"memories/{mem.get('path', '')}")

    for td in result.get("todos", []):
        tid = td.get("id", "todo")
        for field in ("title", "context", "progress", "next_step"):
            if td.get(field):
                td[field] = _process(str(td[field]), f"todos/{tid}.{field}")

    for tf in result.get("todo_files", []):
        tf["content"] = _process(tf.get("content", ""), f"todo_files/{tf.get('path', '')}")

    report = {
        "scanned": True,
        "redacted": redact,
        "findings_count": len(findings),
        "redacted_count": redacted_count,
        "findings": findings[:50],
    }
    return result, report


def json_clone(obj: Any) -> Any:
    import json
    return json.loads(json.dumps(obj, ensure_ascii=False))
