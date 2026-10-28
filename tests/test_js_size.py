# ========================================================================
#   About This File
# ========================================================================

"""
Covers step 7B of the standards cleanup
(docs/standards-cleanup/07b-split-javascript.md): no tracked script runs
past 1,000 lines. The base template loads every script it names, with
the shared map helpers and the lasso ahead of the maps that call them
on load.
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

REPO_ROOT    = Path(__file__).resolve().parent.parent
MAX_JS_LINES = 1000
BASE_HTML    = REPO_ROOT / "templates" / "main" / "base.html"

# Scripts allowed past the cap, by path
JS_LINE_EXCEPTIONS = {}



# ========================================================================
#   Helpers
# ========================================================================

def _tracked_js() -> list:
    """
    Lists every JavaScript file git tracks in this repo

    Args:
        None

    Returns:
        list: Repo-relative paths, as strings
    """

    result = subprocess.run(
        ["git", "ls-files", "*.js"], cwd=REPO_ROOT, capture_output=True, text=True, check=True,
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


def _base_scripts() -> list:
    """
    Lists the local scripts the base template loads, in order

    Args:
        None

    Returns:
        list: Paths under static/, as strings
    """

    return re.findall(r"static_url\(\"(js/[^\"]+)\"\)|static_url\('(js/[^']+)'\)", BASE_HTML.read_text())



# ========================================================================
#   Script Size
# ========================================================================

class JsSizeTest(unittest.TestCase):
    """
    No tracked script runs past its line cap
    """

    def test_no_js_file_runs_past_its_cap(self) -> None:
        """
        Checks that every tracked script is 1,000 lines or fewer, or within its exception

        Args:
            None

        Returns:
            None
        """

        too_long = {}
        for name in _tracked_js():
            cap   = JS_LINE_EXCEPTIONS.get(name, MAX_JS_LINES)
            lines = _line_count(REPO_ROOT / name)
            if lines > cap:
                too_long[name] = lines

        self.assertEqual(too_long, {}, f"scripts over {MAX_JS_LINES} lines (or their exception)")

    def test_tracked_js_list_is_not_empty(self) -> None:
        """
        Checks that the size test actually sees the scripts

        Args:
            None

        Returns:
            None
        """

        self.assertIn("static/js/map.js", _tracked_js())

    def test_every_exception_names_a_tracked_file(self) -> None:
        """
        Checks that no exception outlives the file it covers

        Args:
            None

        Returns:
            None
        """

        tracked = set(_tracked_js())
        self.assertEqual([n for n in JS_LINE_EXCEPTIONS if n not in tracked], [])



# ========================================================================
#   Script Load Order
# ========================================================================

class BaseScriptsTest(unittest.TestCase):
    """
    The base template loads real scripts in a working order
    """

    def _names(self) -> list:
        """
        Flattens the regex groups into one ordered list of script paths

        Args:
            None

        Returns:
            list: Paths under static/, as strings
        """

        return [a or b for a, b in _base_scripts()]

    def test_every_loaded_script_exists(self) -> None:
        """
        Checks that each script the base template names is a real file

        Args:
            None

        Returns:
            None
        """

        names   = self._names()
        missing = [n for n in names if not (REPO_ROOT / "static" / n).is_file()]

        self.assertTrue(names, "no scripts found in base.html")
        self.assertEqual(missing, [], "scripts base.html loads that do not exist")

    def test_map_helpers_load_before_the_maps(self) -> None:
        """
        Checks that map-tiles.js loads ahead of both files that call it on load

        Args:
            None

        Returns:
            None
        """

        names = self._names()
        tiles = names.index("js/map-tiles.js")

        self.assertLess(tiles, names.index("js/map.js"))
        self.assertLess(tiles, names.index("js/options-panel.js"))

    def test_lasso_loads_before_the_map(self) -> None:
        """
        Checks that map-lasso.js loads ahead of map.js, which calls it on load

        Args:
            None

        Returns:
            None
        """

        names = self._names()

        self.assertLess(names.index("js/map-lasso.js"), names.index("js/map.js"))