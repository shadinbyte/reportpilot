"""Fails when the docs and the code disagree on facts a reviewer can check.

Checks:
- every test named in the LLD test table exists, and no test exists that the table leaves out
- the test count in the README and the LLD matches the real number of tests
- every repository path the docs mention in backticks exists
"""

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOCS = [ROOT / "README.md", *sorted((ROOT / "docs").glob("*.md"))]

TEST_DEF = re.compile(r"^def (test_\w+)\(", re.MULTILINE)
TABLE_TEST = re.compile(r"^\|[^|]+\| `(test_\w+)` \|", re.MULTILINE)
COUNT_CLAIMS = re.compile(r"(\d+) (?:tests|passed)\b")
# A backticked path that starts at a top level folder of this repository
REPO_PATH = re.compile(r"`((?:src|tests|scripts|docs|migrations|\.github)/[\w./-]+)`")


def actual_tests() -> set[str]:
    return {
        name
        for path in (ROOT / "tests").rglob("test_*.py")
        for name in TEST_DEF.findall(path.read_text(encoding="utf-8"))
    }


def main() -> int:
    problems: list[str] = []
    tests = actual_tests()

    listed = set(TABLE_TEST.findall((ROOT / "docs" / "LLD.md").read_text(encoding="utf-8")))
    problems += [f"LLD lists {name}, but no such test exists" for name in sorted(listed - tests)]
    problems += [f"test {name} is missing from the LLD table" for name in sorted(tests - listed)]

    for doc in DOCS:
        text = doc.read_text(encoding="utf-8")
        for claim in COUNT_CLAIMS.findall(text):
            # Small numbers are attempts, rows and the like, not the size of the suite
            if int(claim) >= 10 and int(claim) != len(tests):
                problems.append(f"{doc.name} says {claim} tests, the suite has {len(tests)}")
        for ref in REPO_PATH.findall(text):
            if not (ROOT / ref).exists():
                problems.append(f"{doc.name} mentions {ref}, which does not exist")

    for problem in problems:
        print(f"docs: {problem}")
    if not problems:
        print(f"docs: in sync, {len(tests)} tests")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
