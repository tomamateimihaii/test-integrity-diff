"""Read the old and new sides of changed pytest files."""

from dataclasses import dataclass
import os
from pathlib import Path, PurePosixPath
import subprocess


def test_file(path: str) -> bool:
    name = PurePosixPath(path).name
    return name.endswith("_test.py") or (name.startswith("test_") and name.endswith(".py"))


@dataclass(frozen=True)
class Change:
    before_path: str | None
    after_path: str | None
    before: bytes
    after: bytes


class Repo:
    def __init__(self, path: Path):
        self.root = path
        self.env = os.environ.copy()
        for key in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR", "GIT_PREFIX"):
            self.env.pop(key, None)
        self.env["GIT_NO_LAZY_FETCH"] = "1"
        self.root = Path(self.git("rev-parse", "--show-toplevel").decode(
            "utf-8", "surrogateescape").rstrip("\r\n"))

    def git(self, *args):
        process = subprocess.run(
            ["git", "--no-optional-locks", "-c", "core.fsmonitor=false", *args],
            cwd=self.root, env=self.env, capture_output=True,
        )
        if process.returncode:
            raise ValueError(process.stderr.decode(errors="replace").strip()
                             or f"Git {args[0]} failed")
        return process.stdout

    def resolve(self, ref: str) -> str:
        return self.git("rev-parse", "--verify", "--end-of-options",
                        ref + "^{commit}").decode("ascii").strip()

    def local(self, path: str) -> bytes:
        file = self.root / path
        if file.is_symlink() or not file.is_file() or not file.resolve().is_relative_to(self.root.resolve()):
            raise ValueError(f"Expected a regular test file inside the checkout: {path!r}")
        return file.read_bytes()

    def changes(self, base: str, head: str | None):
        revisions = [base, head] if head else [base]
        raw = self.git("diff", "--raw", "--no-abbrev", "--find-renames", "-z",
                       "--no-ext-diff", "--no-textconv", *revisions, "--")
        fields = iter(raw.split(b"\0")[:-1])
        for header in fields:
            old_mode, new_mode, old_id, new_id, status = header[1:].decode("ascii").split()
            old = next(fields).decode("utf-8", "surrogateescape")
            new = next(fields).decode("utf-8", "surrogateescape") if status.startswith("R") else old
            if not (test_file(old) or test_file(new)):
                continue
            if status.startswith("U"):
                raise ValueError(f"Resolve the conflict in {old!r} before reviewing")
            before = old if old_mode != "000000" and test_file(old) else None
            after = new if new_mode != "000000" and test_file(new) else None
            if (before and not old_mode.startswith("100")) or (after and not new_mode.startswith("100")):
                raise ValueError(f"Cannot inspect a non-regular test file: {new!r}")
            old_code = self.git("cat-file", "blob", old_id) if before else b""
            new_code = b""
            if after:
                new_code = self.git("cat-file", "blob", new_id) if head else self.local(after)
            yield Change(before, after, old_code, new_code)
        if not head:
            for raw_path in self.git("ls-files", "--others", "--exclude-standard", "-z").split(b"\0"):
                path = raw_path.decode("utf-8", "surrogateescape")
                if test_file(path):
                    yield Change(None, path, b"", self.local(path))
