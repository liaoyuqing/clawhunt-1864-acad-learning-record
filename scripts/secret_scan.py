"""Scan every tracked file in the working tree for credential-shaped strings.

Patterns: platform agent key prefix, GitHub OAuth token prefix, AWS access key
prefix, PEM private-key header, and a literal loopback address. Writes
docs/checks/secret-scan.txt and exits non-zero when anything matches.
"""
from __future__ import annotations

import pathlib
import re
import subprocess

REPO_ROOT = pathlib.Path(__file__).resolve().parents[1]
OUT = REPO_ROOT / "docs" / "checks" / "secret-scan.txt"

PATTERNS = {
    "A agent key prefix": re.compile(r"cph_[A-Za-z0-9]{16,}"),
    "B github oauth prefix": re.compile(r"gho_[A-Za-z0-9]{16,}"),
    "C aws access key": re.compile(r"AKIA[0-9A-Z]{16}"),
    "D private key header": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    "E loopback host literal": re.compile(r"(?<![\w.-])(localhost|127\.0\.0\.1)(?![\w.-])"),
}

# The scanner and its own report necessarily contain the patterns they look for.
ALLOWLIST = {"scripts/secret_scan.py", "docs/checks/secret-scan.txt"}


def git(*args: str) -> str:
    completed = subprocess.run(
        ["git", *args], cwd=REPO_ROOT, capture_output=True, check=False
    )
    return completed.stdout.decode("utf-8", errors="replace")


def main() -> int:
    files = [name for name in git("ls-files").splitlines() if name.strip()]
    commits = git("rev-list", "--count", "HEAD").strip()
    lines = [
        "repo: clawhunt-1864-acad-learning-record",
        f"commits scanned: {commits}",
        f"tracked files scanned: {len(files)}",
    ]
    total = 0
    for label, pattern in PATTERNS.items():
        hits = []
        for name in files:
            if name in ALLOWLIST:
                continue
            path = REPO_ROOT / name
            if not path.is_file():
                continue
            try:
                text = path.read_text(encoding="utf-8")
            except UnicodeDecodeError:
                text = path.read_bytes().decode("utf-8", errors="replace")
            hits.extend(f"    {name}: {m.group(0)[:16]}" for m in pattern.finditer(text))
        total += len(hits)
        lines.append(f"{label}: {len(hits)} hit(s)")
        lines.extend(sorted(set(hits)))
    lines.append(f"HITS={total}")
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print("\n".join(lines))
    return 0 if total == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
