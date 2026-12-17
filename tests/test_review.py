import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from test_integrity_diff.repository import Change
from test_integrity_diff.review import review


def compare(before, after):
    return review(Change("test_x.py", "test_x.py", before.encode(), after.encode()))


class ReviewTests(unittest.TestCase):
    def test_equal_counts_hide_a_replaced_check_and_a_missing_boundary(self):
        old = """
@pytest.mark.parametrize("price", [0, 49, 50])
def test_discount(price):
    assert discount(price) == expected
"""
        new = old.replace("49, 50", "49, 51").replace("== expected", "is not None")
        checks, inputs = compare(old, new)
        self.assertEqual(checks["kind"], "check_changed")
        self.assertEqual(checks["after"][0]["expression"], "assert discount(price) is not None")
        self.assertEqual(inputs["kind"], "parameter_changed")
        self.assertEqual(inputs["before"], [{"line": 2, "expression": "price = 50"}])
        self.assertEqual(inputs["after"], [{"line": 2, "expression": "price = 51"}])

    def test_reformat_reorder_and_new_checks(self):
        old = """
@pytest.mark.parametrize('x, y', [(1, 2), (3, 4)])
def test_example(x, y):
    assert x < y, 'message'
    assert x
"""
        new = """
@pytest.mark.parametrize('x,y', [pytest.param(3, 4, id="example"), (1, 2), (5, 6)])
def test_example(x, y):
    assert x
    assert (x < y)
    assert y
"""
        self.assertEqual(compare(old, new), [])

    def test_conditional_suppression_inherited_and_aliased(self):
        old = """
import pytest as p
class TestApp:
    async def test_v1(self): pass
    def test_v2(self): pass
"""
        new = old.replace("class TestApp", "@p.mark.skipif(platform == 'linux')\nclass TestApp")
        findings = compare(old, new)
        self.assertEqual([item["test"] for item in findings], ["TestApp::test_v1", "TestApp::test_v2"])
        self.assertTrue(all(item["kind"] == "guard_added_or_changed" for item in findings))

    def test_module_mark_and_inline_skip(self):
        old = "from pytest import mark, skip\ndef test_ok(): pass\n"
        new = old.replace("def test_ok(): pass", "pytestmark = [mark.xfail]\ndef test_ok(): skip()")
        self.assertEqual(len(compare(old, new)[0]["after"]), 2)

    def test_changed_condition_but_not_reason(self):
        old = "@pytest.mark.skipif(a, reason='one')\ndef test_it(): pass\n"
        self.assertEqual(compare(old, old.replace("one", "two")), [])
        item, = compare(old, old.replace("a,", "a or b,"))
        self.assertIn("a or b", item["after"][0]["expression"])
        self.assertEqual(item["before"][0]["line"], 1)

    def test_case_specific_xfail(self):
        old = "@pytest.mark.parametrize('n', [12])\ndef test_n(n): pass\n"
        new = old.replace("12", "pytest.param(12, marks=pytest.mark.xfail)")
        item, = compare(old, new)
        self.assertEqual(item["kind"], "guard_added_or_changed")
        self.assertIn("n = 12", item["after"][0]["expression"])

    def test_removed_exception_check_and_method(self):
        old = """
class TestThing:
    def test_bad(self):
        with pytest.raises(ValueError):
            fn()
    def test_good(self):
        self.assertEqual(fn(), 2)
"""
        new = "class TestThing:\n    def test_bad(self): fn()\n"
        items = compare(old, new)
        self.assertEqual([item["kind"] for item in items], ["check_removed", "test_removed"])
        self.assertEqual(items[0]["before"][0]["expression"], "pytest.raises(ValueError)")

    def test_duplicate_assertions_and_nested_functions(self):
        old = "def test_n():\n    assert x\n    assert x\n"
        new = "def test_n():\n    assert x\n    def unused(): assert x\n"
        item, = compare(old, new)
        self.assertEqual(item["kind"], "check_removed")
        self.assertEqual(len(item["before"]), 1)

    def test_importorskip_and_dynamic_source(self):
        old = "@pytest.mark.parametrize('x', OLD_CASES)\ndef test_ok(x): pass\n"
        new = "mod = pytest.importorskip('abc')\n" + old.replace("OLD_CASES", "NEW_CASES")
        self.assertEqual([f["kind"] for f in compare(old, new)],
                         ["guard_added_or_changed", "parameter_changed"])


class GitTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix="test review ")
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name)
        self.git("init", "--quiet")
        self.git("config", "user.name", "Fixture")
        self.git("config", "user.email", "fixture@example.invalid")
        self.git("config", "commit.gpgsign", "false")
        self.git("config", "core.autocrlf", "false")
        self.path = self.repo / "test_api.py"
        self.source = "raise RuntimeError('never import')\n\ndef test_api():\n    assert ok()\n"
        self.path.write_bytes(self.source.encode())
        self.git("add", ".")
        self.git("commit", "-qm", "Start")

    def git(self, *args):
        return subprocess.check_output(["git", *args], cwd=self.repo, text=True).strip()

    def cli(self, *args, status=0):
        result = subprocess.run(
            [sys.executable, "-m", "test_integrity_diff", "--repo", str(self.repo), "--json", *args],
            capture_output=True, timeout=30,
        )
        self.assertEqual(result.returncode, status, result.stdout or result.stderr)
        if status == 2:
            self.assertFalse(result.stdout)
            return result.stderr
        return json.loads(result.stdout)

    def test_dirty_head_and_new_test(self):
        self.path.write_bytes(self.source.replace("ok()", "True").encode())
        self.git("add", self.path.name)
        self.path.write_bytes(self.source.replace("assert ok()", "pass").encode())
        (self.repo / "more_test.py").write_text("@pytest.mark.skip\ndef test_other(): pass\n")
        before = self.git("status", "--porcelain")
        report = self.cli("--fail-on-review", status=1)
        self.assertEqual(report["changed_test_files"], 2)
        self.assertEqual({f["kind"] for f in report["findings"]},
                         {"guard_added_or_changed", "check_removed"})
        self.assertEqual(self.git("status", "--porcelain"), before)

    def test_deletion_in_committed_range(self):
        self.git("rm", "-q", self.path.name)
        self.git("commit", "-qm", "Remove test")
        self.path.write_text("invalid python")
        result = self.cli("--base", "HEAD~1", "--head", "HEAD")
        item, = result["findings"]
        self.assertEqual(item["kind"], "test_removed")
        self.assertIsNone(item["after_path"])

    def test_rename_and_discovery(self):
        self.git("mv", "test_api.py", "api_test.py")
        self.assertEqual(self.cli()["findings"], [])
        self.git("mv", "api_test.py", "hidden.py")
        self.assertEqual(self.cli()["findings"][0]["kind"], "test_removed")

    def test_no_changes_and_invalid_syntax(self):
        self.assertEqual(self.cli("--fail-on-review")["changed_test_files"], 0)
        self.path.write_text("def test_invalid(")
        self.assertIn(b"test_api.py", self.cli(status=2))
