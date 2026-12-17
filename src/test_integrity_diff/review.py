from collections import Counter

from .analyze import Case, Fact, analyze
from .repository import Change


def unmatched(source: list[Fact], other: list[Fact]) -> list[Fact]:
    """Cancel exact matches independent of order, preserving multiplicity."""
    available = Counter(item.key for item in other)
    result = []
    for item in source:
        if available[item.key]:
            available[item.key] -= 1
        else:
            result.append(item)
    return result


def evidence(facts):
    return [{"line": item.line, "expression": item.expression} for item in facts]


def review(change: Change):
    before = analyze(change.before, change.before_path)
    after = analyze(change.after, change.after_path)
    findings = []
    for name in sorted(before.keys() | after.keys()):
        old = before.get(name, Case(0))
        new = after.get(name)
        location = {"before_path": change.before_path, "after_path": change.after_path,
                    "test": name}
        if new is None:
            findings.append({**location, "kind": "test_removed",
                             "before": [{"line": old.line, "expression": name}], "after": []})
            continue
        guards = unmatched(new.guards, old.guards)
        if guards:
            findings.append({**location, "kind": "guard_added_or_changed",
                             "before": evidence(unmatched(old.guards, new.guards)),
                             "after": evidence(guards)})
        for category, previous, current in (
            ("check", old.checks, new.checks),
            ("parameter", old.parameters, new.parameters),
        ):
            lost = unmatched(previous, current)
            if lost:
                added = unmatched(current, previous)
                kind = category + ("_changed" if added else "_removed")
                findings.append({**location, "kind": kind,
                                 "before": evidence(lost), "after": evidence(added)})
    return findings
