"""Check publishable files for local data, recognizable credentials and private paths.

Uses Git's tracked + non-ignored files when available. Before git init it uses a
conservative source-tree fallback. This complements, not replaces, human review.
Never prints matching content or key values. Does not scan Git history.
"""

import hashlib
import os
import re
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOCAL_DIRS = {
    ".git",
    ".venv",
    "venv",
    "data",
    "traces",
    "node_modules",
    "__pycache__",
    ".ruff_cache",
    ".pytest_cache",
    "build",
    "dist",
    ".idea",
    ".vscode",
}
GENERATED = {".DS_Store", ".coverage"}
DEMO_KEYS = {"sk-proj-abcdefghijklmnop"}  # Explicit dummy used by the redaction test.
# Exact hashes of visually reviewed public documentation assets. Replacing an
# image requires another review; arbitrary binary files remain flagged.
REVIEWED_IMAGES = {
    "docs/images/execution_example.png": "6f644fe4b3be0ead47ed16b30ba4652a17ff8424a9cfec86380db2e1e67bed09",
}
PATTERNS = {
    "credential-shaped token": re.compile(
        r"sk-[A-Za-z0-9_-]{20,}|gh[pousr]_[A-Za-z0-9]{30,}|AKIA[A-Z0-9]{16}"
    ),
    "private key": re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH )?PRIVATE KEY-----"),
    "private absolute path": re.compile(r"/Users/[A-Za-z0-9_.-]+/|/home/[A-Za-z0-9_.-]+/"),
}


def local_path(path):
    return (
        any(part in LOCAL_DIRS or part.endswith(".egg-info") for part in path.parts)
        or path.name in GENERATED
        or path.name.startswith(".env")
        and path.name != ".env.example"
        or path.suffix in {".key", ".pem", ".p12", ".pfx", ".sqlite", ".sqlite3", ".db", ".log"}
    )


def candidates():
    result = subprocess.run(
        ["git", "rev-parse", "--show-toplevel"], cwd=ROOT, capture_output=True, text=True
    )
    if result.returncode == 0 and Path(result.stdout.strip()).resolve() == ROOT.resolve():
        names = set()
        for args in (["--cached"], ["--others", "--exclude-standard"]):
            output = subprocess.check_output(["git", "ls-files", "-z", *args], cwd=ROOT)
            names.update(Path(n.decode()) for n in output.split(b"\0") if n)
        return sorted(names)
    return sorted(
        p.relative_to(ROOT)
        for p in ROOT.rglob("*")
        if p.is_file() and not local_path(p.relative_to(ROOT))
    )


def main():
    findings = []
    paths = candidates()
    # Also catch exact local credentials accidentally copied under a different name.
    known = [os.getenv("OPENAI_API_KEY", "")]
    env = ROOT / ".env"
    if env.is_file():
        for line in env.read_text().splitlines():
            if line.strip().startswith("OPENAI_API_KEY="):
                known.append(line.split("=", 1)[1].strip().strip("\"'"))
    for path in paths:
        if local_path(path):
            findings.append((path, "local/generated file must not be committed"))
            continue
        absolute = ROOT / path
        if absolute.is_symlink():
            findings.append((path, "symlink requires manual review"))
            continue
        try:
            text = absolute.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            expected = REVIEWED_IMAGES.get(path.as_posix())
            if expected and absolute.is_file():
                if hashlib.sha256(absolute.read_bytes()).hexdigest() == expected:
                    continue
            findings.append((path, "non-text or unreadable file requires manual review"))
            continue
        if any(len(secret) >= 8 and secret in text for secret in known):
            findings.append((path, "contains a configured credential"))
        for label, pattern in PATTERNS.items():
            if any(match.group() not in DEMO_KEYS for match in pattern.finditer(text)):
                findings.append((path, label))
    for path, label in findings:
        print(f"{path}: {label}")
    print(
        f"Checked {len(paths)} publishable files; {len(findings)} findings. Matching content is never printed."
    )
    return bool(findings)


if __name__ == "__main__":
    raise SystemExit(main())
