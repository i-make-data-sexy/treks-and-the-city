# ========================================================================
#   About This File
# ========================================================================

"""
Keeps Python app code and templates near the 800-line target. A file
already past it is listed in its exception with a little headroom, so a
small fix still commits but the file cannot keep growing. An exception
goes away once its file is split back under the target.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import subprocess
import unittest
from pathlib import Path



# ========================================================================
#   Global Variables
# ========================================================================

REPO_ROOT      = Path(__file__).resolve().parent.parent
MAX_FILE_LINES = 800

# Files past the target, capped until split
FILE_LINE_EXCEPTIONS = {
    "services/resolver.py":       2000,
    "blueprints/main/tagging.py": 1700,
    "services/mapview.py":        1300,
    "services/tags.py":           900,
    "services/importers.py":      900,
}



# ========================================================================
#   Helpers
# ========================================================================

def _tracked_files() -> list:
    """
    Lists every tracked Python file and template outside the tests

    Args:
        None

    Returns:
        list: Repo-relative paths, as strings
    """

    result = subprocess.run(
        ["git", "ls-files", "*.py", "*.html"], cwd=REPO_ROOT, capture_output=True, text=True, check=True,
    )
    return [name for name in result.stdout.splitlines() if not name.startswith("tests/")]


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
#   File Size
# ========================================================================

class FileSizeTest(unittest.TestCase):
    """
    No tracked Python file or template runs past its line cap
    """

    def test_no_file_runs_past_its_cap(self) -> None:
        """
        Checks that every file is 800 lines or fewer, or within its exception

        Args:
            None

        Returns:
            None
        """

        too_long = {}
        for name in _tracked_files():
            cap   = FILE_LINE_EXCEPTIONS.get(name, MAX_FILE_LINES)
            lines = _line_count(REPO_ROOT / name)
            if lines > cap:
                too_long[name] = lines

        self.assertEqual(too_long, {}, f"files over {MAX_FILE_LINES} lines (or their exception)")

    def test_tracked_list_sees_python_and_templates(self) -> None:
        """
        Checks that the size test actually sees both kinds of file

        Args:
            None

        Returns:
            None
        """

        tracked = _tracked_files()

        self.assertIn("app.py", tracked)
        self.assertIn("templates/main/base.html", tracked)

    def test_every_exception_names_a_tracked_file(self) -> None:
        """
        Checks that no exception outlives the file it covers

        Args:
            None

        Returns:
            None
        """

        tracked = set(_tracked_files())
        self.assertEqual([n for n in FILE_LINE_EXCEPTIONS if n not in tracked], [])

    def test_no_exception_outlives_its_split(self) -> None:
        """
        Checks that a file back under the target drops its exception

        Args:
            None

        Returns:
            None
        """

        stale = [
            name for name in FILE_LINE_EXCEPTIONS
            if (REPO_ROOT / name).is_file() and _line_count(REPO_ROOT / name) <= MAX_FILE_LINES
        ]
        self.assertEqual(stale, [], "files now under the target; remove their exceptions")