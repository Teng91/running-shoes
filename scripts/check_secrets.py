"""Fail when tracked source contains strong indicators of committed credentials."""

import re
import subprocess
import sys
from collections.abc import Iterable
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PATTERNS = {
    "private key": re.compile(rb"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
    "age private key": re.compile(rb"AGE-SECRET-KEY-1[0-9A-Z]{58}", re.IGNORECASE),
    "Fly.io token": re.compile(
        rb"(?:FlyV1\s+fm[0-9][a-z]?_[A-Za-z0-9+/=_-]{20,}|fo1_[A-Za-z0-9_-]{30,})"
    ),
    "GitHub token": re.compile(rb"gh[pousr]_[A-Za-z0-9]{30,}"),
    "GitHub fine-grained PAT": re.compile(rb"github_pat_[A-Za-z0-9_]{30,}"),
    "OpenRouter key": re.compile(rb"sk-or-v1-[A-Za-z0-9]{20,}"),
}


def tracked_files() -> list[Path]:
    result = subprocess.run(
        ["git", "ls-files", "--cached", "--others", "--exclude-standard", "-z"],
        cwd=ROOT,
        capture_output=True,
        check=True,
    )
    return [ROOT / item.decode("utf-8") for item in result.stdout.split(b"\0") if item]


def scan_files(files: Iterable[Path], root: Path = ROOT) -> list[str]:
    findings: list[str] = []
    for path in files:
        try:
            content = path.read_bytes()
        except OSError:
            continue
        for label, pattern in PATTERNS.items():
            if pattern.search(content):
                findings.append(f"{path.relative_to(root)}: possible {label}")
    return findings


def main() -> None:
    files = tracked_files()
    findings = scan_files(files, root=ROOT)
    if findings:
        print("Secret scan failed:\n" + "\n".join(findings), file=sys.stderr)
        raise SystemExit(1)
    print(f"Secret scan passed: {len(files)} repository files checked.")


if __name__ == "__main__":
    main()
