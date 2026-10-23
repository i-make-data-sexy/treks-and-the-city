# ========================================================================
#   About This File
# ========================================================================

"""
Covers step 3 of the standards cleanup
(docs/standards-cleanup/03-requirements.md): every line in
requirements.txt, requirements-dev.txt, and constraints.txt is pinned
with ==, requirements.txt loads constraints.txt, and no package is
pinned in both files at once.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import re
import unittest
from pathlib import Path



# ========================================================================
#   Global Variables
# ========================================================================

REPO_ROOT    = Path(__file__).resolve().parent.parent
PINNED_RE    = re.compile(r"[A-Za-z0-9_.\-]+ *==[A-Za-z0-9_.+\-]+")
NAME_SPLIT   = re.compile(r"[=<>!~\[ ]")
SEPARATORS   = re.compile(r"[-_.]+")



# ========================================================================
#   Helpers
# ========================================================================

def _requirement_lines(name: str) -> list:
    """
    Reads the package lines from a requirements file

    Args:
        name (str): The file at the repo root

    Returns:
        list: Non-blank lines, stripped, without comments or pip options such as -r or -c
    """

    text = (REPO_ROOT / name).read_text()
    return [ln.strip() for ln in text.splitlines()
            if ln.strip() and not ln.strip().startswith(("#", "-"))]


def _package_name(line: str) -> str:
    """
    Reads the package name from a pinned line, normalized the way pip compares names

    Args:
        line (str): A line such as Flask-WTF ==1.3.0

    Returns:
        str: The name, lowercase, with runs of -, _, and . as one hyphen
    """

    name = NAME_SPLIT.split(line, maxsplit=1)[0]
    return SEPARATORS.sub("-", name).lower()



# ========================================================================
#   Pinned Versions
# ========================================================================

class RequirementsArePinnedTest(unittest.TestCase):
    """
    Every package in every requirements file is pinned with ==
    """

    def test_requirements_are_pinned_exactly(self) -> None:
        """
        Checks that requirements.txt pins every package with ==

        Args:
            None

        Returns:
            None
        """

        loose = [ln for ln in _requirement_lines("requirements.txt")
                 if not PINNED_RE.fullmatch(ln)]
        self.assertEqual(loose, [])

    def test_requirements_dev_are_pinned_exactly(self) -> None:
        """
        Checks that requirements-dev.txt pins every package with ==

        Args:
            None

        Returns:
            None
        """

        loose = [ln for ln in _requirement_lines("requirements-dev.txt")
                 if not PINNED_RE.fullmatch(ln)]
        self.assertEqual(loose, [])

    def test_constraints_are_pinned_exactly(self) -> None:
        """
        Checks that constraints.txt pins every package with ==

        Args:
            None

        Returns:
            None
        """

        loose = [ln for ln in _requirement_lines("constraints.txt")
                 if not PINNED_RE.fullmatch(ln)]
        self.assertEqual(loose, [])



# ========================================================================
#   Constraints Wiring
# ========================================================================

class ConstraintsAreWiredInTest(unittest.TestCase):
    """
    requirements.txt loads constraints.txt, and the two never pin the same package
    """

    def test_requirements_load_the_constraints(self) -> None:
        """
        Checks that requirements.txt carries the -c constraints.txt line

        Args:
            None

        Returns:
            None
        """

        lines = (REPO_ROOT / "requirements.txt").read_text().splitlines()
        self.assertIn("-c constraints.txt", lines)

    def test_constraints_skip_packages_requirements_pins(self) -> None:
        """
        Checks that each version lives in one file, so a bump cannot disagree with a constraint

        Args:
            None

        Returns:
            None
        """

        pinned = {_package_name(ln) for ln in _requirement_lines("requirements.txt")}
        both   = sorted(pinned & {_package_name(ln) for ln in _requirement_lines("constraints.txt")})
        self.assertEqual(both, [])



# ========================================================================
#   Entry Point
# ========================================================================

if __name__ == "__main__":
    unittest.main()