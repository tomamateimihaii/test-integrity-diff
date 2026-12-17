# Test Integrity Diff

**Did the patch fix the bug, or did the test stop checking it?** Test Integrity Diff shows reviewers which pytest assertions, input cases and skip conditions changed in a Git diff. Run it after a coding agent edits your tests, before you decide whether to merge.

A discount starts at 50. Changing a test input from 50 to 51 keeps the case count identical and loses the boundary. Here's the relevant part of the report.

```text
parameter_changed  test_discount
  - test_discount.py:4  price = 50
  + test_discount.py:4  price = 51
```

## Try it

Use Python 3.11+ and Git in a virtual environment. The demo installs pytest and runs a small shop example in a temporary Git repository.

```sh
git clone https://github.com/tomamateimihaii/test-integrity-diff.git
cd test-integrity-diff
python -m pip install ".[demo]"
python examples/demo.py
```

The example breaks two functions and runs the same suite again. Then it edits only the tests.

```text
Original suite 4 passed
After two regressions 2 failed, 2 passed
After editing just the tests 3 passed, 1 xfailed
Changed test files: 1  |  Review items: 3
```

The report shows exactly where the patch replaced the expected discount with an `is not None` check, moved the boundary case and marked an expired coupon failure as expected. Both bugs are still present. [Cheat Index](https://github.com/B0yko/cheat-index) has more examples of coding agents changing tests to make a task pass. See [pytest's guide to skip and xfail](https://docs.pytest.org/en/stable/how-to/skipping.html) for how those marks affect results.

## Review a patch

The CLI needs no runtime Python dependencies. It parses Python source without importing the project or running its tests.

```sh
python -m pip install git+https://github.com/tomamateimihaii/test-integrity-diff.git
test-integrity-diff
```

By default the comparison is from HEAD to the working tree, including staged edits, unstaged edits and new, non-ignored test files. Use `--repo PATH` to point at another checkout. Compare two committed snapshots with `--base` and `--head`. For a pull request, fetch enough history to find the common ancestor and pass it explicitly. In a POSIX shell you can run

```sh
base=$(git merge-base origin/main HEAD)
test-integrity-diff --base "$base" --head HEAD --json --fail-on-review
```

- **Exit codes** — 0 on success, 1 when `--fail-on-review` finds changes to review, 2 on input errors such as an unknown commit or unparseable file.
- **Evidence** — Text output shows up to four entries per side per finding and shortens long expressions. JSON includes every matched difference, with paths, line numbers and normalized expressions. Reports can include your source code.
- **Review policy** — Start in report-only mode. A stricter assertion or a legitimate platform exception may also deserve review.

## Replay a real change

[PyPA packaging #1226](https://github.com/pypa/packaging/commit/4f4d8c393b65aeeec23e5b1949610c86bddf91f8) adjusted a Linux test to require glibc. You can inspect the change without installing packaging.

```sh
git clone --no-checkout https://github.com/pypa/packaging.git
test-integrity-diff --repo packaging --base "4f4d8c3~1" --head 4f4d8c3
```

Of two changed test files, the tool reports one changed `skipif` in `test_is_manylinux_compatible_old`. Check whether the narrower platform scope is appropriate. For a comparison, try [the version parsing fix](https://github.com/pypa/packaging/commit/210d878577f7f5d95b50904063c889139654813a), which adds cases and produces zero review items.

```sh
test-integrity-diff --repo packaging --base "210d878~1" --head 210d878
```

## What it compares

The tool scans changed `test_*.py` and `*_test.py` files for synchronous and asynchronous functions starting with `test`, including methods in `Test*` classes. It matches tests by name within a file, follows Git-detected file renames and compares syntax trees. Order and formatting are ignored. Duplicate checks count separately.

| Report | What to inspect |
| --- | --- |
| `test_removed` | A test disappeared or changed names. Check where its coverage went. |
| `check_removed`, `check_changed` | An old `assert`, `pytest.raises`, `pytest.warns` or `self.assert*` call is missing or different. |
| `parameter_removed`, `parameter_changed` | A literal parameter row disappeared or the expression supplying cases changed. Case IDs are ignored. |
| `guard_added_or_changed` | A skip, expected failure or import guard appeared or changed. Includes module and class marks and individual `pytest.param` marks. |

New assertions and extra cases alone are quiet. A change groups unmatched entries by test and category. They may have no one-to-one pairing. Review helper functions, fixtures, plugins, generated values, control flow and custom discovery separately. An unchanged assertion inside a new conditional can still stop running. A clean report cannot establish that the suite catches a regression.

## Development

After installing as above, run `python -m unittest discover -s tests -v` and `python examples/demo.py`. The tests use temporary local repositories and require no network access.

[MIT license](LICENSE)
