"""Verify the complete unpacked delivery against its local SHA-256 inventory."""
import argparse
from hashlib import sha256
import os
from pathlib import Path, PurePosixPath
import re
import sys


def fingerprint(file):
    with file.open("rb") as stream:
        h = sha256()
        for block in iter(lambda: stream.read(1024 * 1024), b""):
            h.update(block)
        return h.hexdigest()


def inspect(root, *, checkout=False):
    expected = {}
    for line in (root / "SHA256SUMS").read_text(encoding="utf-8").splitlines():
        match = re.fullmatch(r"([a-f0-9]{64})  (.+)", line)
        if not match:
            raise ValueError("Malformed SHA256SUMS record")
        value, name = match.groups()
        rel = PurePosixPath(name)
        if rel.is_absolute() or rel.as_posix() != name or ".." in rel.parts or name in expected or name == "SHA256SUMS":
            raise ValueError("Unexpected or duplicate manifest path")
        expected[name] = value
    actual = set()
    for directory, folders, files in os.walk(root):
        base = Path(directory)
        if checkout and base == root and not (root / ".git").is_symlink():
            if ".git" in folders:
                folders.remove(".git")
            if ".git" in files:
                files.remove(".git")
        for name in folders + files:
            path = base / name
            if path.is_symlink():
                raise ValueError(f"Unexpected symlink: {path.relative_to(root)}")
        actual.update((base / name).relative_to(root).as_posix() for name in files
                      if base / name != root / "SHA256SUMS")
    if actual != set(expected):
        raise ValueError(f"Files missing: {sorted(expected.keys()-actual)}; unexpected: {sorted(actual-expected.keys())}")
    for name, ref in expected.items():
        if fingerprint(root / name) != ref:
            raise ValueError(f"Different bytes: {name}")
    return len(expected)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("directory", nargs="?", type=Path, default=Path(__file__).resolve().parents[1])
    parser.add_argument("--checkout", action="store_true", help="ignore only the top-level Git metadata of a checkout")
    try:
        args = parser.parse_args()
        print(f"{inspect(args.directory.resolve(), checkout=args.checkout)} files match SHA256SUMS.")
    except (ValueError, OSError) as error:
        sys.exit(str(error))
