# ========================================================================
#   About This File
# ========================================================================

"""
Covers step 7 of the standards cleanup
(docs/standards-cleanup/07-split-css.md): no tracked stylesheet runs past
800 lines, and every file the service worker precaches exists.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import re
import subprocess
import unittest
from pathlib import Path



# ========================================================================
#   Global Variables
# ========================================================================

REPO_ROOT     = Path(__file__).resolve().parent.parent
MAX_CSS_LINES = 800
SW_PATH       = REPO_ROOT / "static" / "js" / "sw.js"



# ========================================================================
#   Helpers
# ========================================================================

def _tracked_css() -> list:
    """
    Lists every CSS file git tracks in this repo

    Args:
        None

    Returns:
        list: Repo-relative paths, as strings
    """

    result = subprocess.run(
        ["git", "ls-files", "*.css"], cwd=REPO_ROOT, capture_output=True, text=True, check=True,
    )
    return result.stdout.splitlines()


def _line_count(path: Path) -> int:
    """
    Counts a file's lines, including a last line with no newline

    Args:
        path (Path): The file to count

    Returns:
        int: The number of lines
    """

    return len(path.read_text().splitlines())



# ========================================================================
#   Stylesheet Size
# ========================================================================

class CssSizeTest(unittest.TestCase):
    """
    No tracked stylesheet runs past the line cap
    """

    def test_no_css_file_runs_past_800_lines(self) -> None:
        """
        Checks that every tracked CSS file is 800 lines or fewer

        Args:
            None

        Returns:
            None
        """

        too_long = {
            name: _line_count(REPO_ROOT / name)
            for name in _tracked_css()
            if _line_count(REPO_ROOT / name) > MAX_CSS_LINES
        }
        self.assertEqual(too_long, {}, f"CSS files over {MAX_CSS_LINES} lines")

    def test_tracked_css_list_is_not_empty(self) -> None:
        """
        Checks that the size test actually sees the stylesheets

        Args:
            None

        Returns:
            None
        """

        self.assertIn("static/css/base.css", _tracked_css())



# ========================================================================
#   Service Worker Shell
# ========================================================================

class ServiceWorkerShellTest(unittest.TestCase):
    """
    Every static file the service worker precaches exists
    """

    def test_every_precached_static_file_exists(self) -> None:
        """
        Checks that each static path in SHELL_ASSETS names a real file

        Args:
            None

        Returns:
            None
        """

        listed  = re.findall(r'SCOPE \+ "(static/[^"]+)"', SW_PATH.read_text())
        missing = [path for path in listed if not (REPO_ROOT / path).is_file()]

        self.assertTrue(listed, "no static paths found in SHELL_ASSETS")
        self.assertEqual(missing, [], "precached files that do not exist")