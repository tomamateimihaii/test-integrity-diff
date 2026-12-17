"""Review checks, parameters and skip conditions changed by a patch."""

import argparse
import json
from pathlib import Path
import sys

from .repository import Repo
from .review import review


def inspect(repo: Repo, base: str, head: str | None):
    before = repo.resolve(base)
    after = repo.resolve(head) if head is not None else None
    count = 0
    findings = []
    for change in repo.changes(before, after):
        count += 1
        findings.extend(review(change))
    return {"schema_version": 1, "base": before, "head": after or "working tree",
            "changed_test_files": count, "findings": findings}


def printable(value):
    return value if value.isascii() and value.isprintable() else ascii(value)


def render(report):
    findings = report["findings"]
    lines = [f"Changed test files: {report['changed_test_files']}  |  Review items: {len(findings)}"]
    for entry in findings:
        lines.append(f"{entry['kind']}  {printable(entry['test'])}")
        for side, sign in (("before", "-"), ("after", "+")):
            facts = entry[side]
            for item in facts[:4]:
                path = printable(entry[side + "_path"])
                expression = printable(item["expression"])
                if len(expression) > 180:
                    expression = expression[:177] + "..."
                lines.append(f"  {sign} {path}:{item['line']}  {expression}")
            if len(facts) > 4:
                lines.append(f"  {sign} {len(facts) - 4} more entries in --json")
    return "\n".join(lines)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="test-integrity-diff", description=__doc__)
    parser.add_argument("--base", default="HEAD", help="original Git revision (default HEAD)")
    parser.add_argument("--head", help="candidate Git revision (default working tree)")
    parser.add_argument("--repo", type=Path, default=Path.cwd(), help="Git checkout")
    parser.add_argument("--json", action="store_true", help="include every evidence line in JSON")
    parser.add_argument("--fail-on-review", action="store_true", help="exit 1 for review items")
    args = parser.parse_args(argv)
    try:
        report = inspect(Repo(args.repo), args.base, args.head)
    except (ValueError, OSError, SyntaxError, RecursionError) as error:
        print(f"test-integrity-diff: {error}", file=sys.stderr)
        return 2
    print(json.dumps(report, indent=2) if args.json else render(report))
    return int(args.fail_on_review and bool(report["findings"]))
