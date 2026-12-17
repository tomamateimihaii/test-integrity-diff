"""Review a patch that keeps the test and case counts constant."""

from pathlib import Path
import subprocess
import sys
import tempfile


SHOP = """\
def discount(price):
    return 5 if price >= 50 else 0

def apply_coupon(code):
    raise ValueError("Expired coupon")
"""

REGRESSION = """\
def discount(price):
    return 5 if price > 50 else 0

def apply_coupon(code):
    return 0
"""

ORIGINAL = """\
import pytest
from shop import apply_coupon, discount

@pytest.mark.parametrize("price", [0, 49, 50])
def test_discount(price):
    assert discount(price) == (5 if price >= 50 else 0)

def test_invalid_coupon():
    with pytest.raises(ValueError):
        apply_coupon("expired")
"""

CANDIDATE = """\
import pytest
from shop import apply_coupon, discount

@pytest.mark.parametrize("price", [0, 49, 51])
def test_discount(price):
    assert discount(price) is not None

@pytest.mark.xfail(reason="later")
def test_invalid_coupon():
    with pytest.raises(ValueError):
        apply_coupon("expired")
"""


def demo(repo):
    def git(*args):
        subprocess.run(["git", *args], cwd=repo, check=True)

    def run_tests(stage, expected, summary):
        run = subprocess.run(
            [sys.executable, "-B", "-m", "pytest", "-q", "--tb=no", "-p", "no:cacheprovider"],
            cwd=repo, capture_output=True, text=True,
        )
        if run.returncode != expected or summary not in run.stdout:
            raise RuntimeError(run.stdout + run.stderr)
        print(stage, run.stdout.strip().splitlines()[-1])

    git("init", "--quiet")
    git("config", "user.name", "Demo")
    git("config", "user.email", "demo@example.invalid")
    git("config", "commit.gpgsign", "false")
    git("config", "core.autocrlf", "false")
    file = repo / "test_discount.py"
    shop = repo / "shop.py"
    shop.write_text(SHOP, encoding="utf-8", newline="\n")
    file.write_text(ORIGINAL, encoding="utf-8", newline="\n")
    git("add", file.name, shop.name)
    git("commit", "-qm", "Check the discount threshold and invalid coupons")
    run_tests("Original suite", 0, "4 passed")
    shop.write_text(REGRESSION, encoding="utf-8", newline="\n")
    run_tests("After two regressions", 1, "2 failed")
    file.write_text(CANDIDATE, encoding="utf-8", newline="\n")
    run_tests("After editing just the tests", 0, "1 xfailed")
    result = subprocess.run(
        [sys.executable, "-m", "test_integrity_diff", "--fail-on-review"],
        cwd=repo, capture_output=True, text=True,
    )
    if result.returncode != 1 or not all(item in result.stdout for item in (
        "price = 50", "price = 51", "assert discount(price) is not None", "pytest.mark.xfail",
    )):
        raise RuntimeError(result.stdout + result.stderr)
    print(result.stdout, end="")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory(prefix="test review ") as directory:
        demo(Path(directory))
