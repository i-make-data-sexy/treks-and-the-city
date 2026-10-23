# ========================================================================
#   About This File
# ========================================================================

"""
Covers step 4 of the standards cleanup
(docs/standards-cleanup/04-root-files.md): no template or Python file
strays into the wrong half of the split between code and
templates/static.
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

REPO_ROOT = Path(__file__).resolve().parent.parent

# Directories where a template has no business
PYTHON_ONLY_DIRS = ("blueprints/", "services/", "scripts/")



# ========================================================================
#   Helpers
# ========================================================================

def _tracked_files() -> list:
    """
    Lists every file git tracks in this repo

    Args:
        None

    Returns:
        list: Repo-relative paths, as strings
    """

    result = subprocess.run(
        ["git", "ls-files"], cwd=REPO_ROOT, capture_output=True, text=True, check=True,
    )
    return result.stdout.splitlines()



# ========================================================================
#   Template and Static Layout
# ========================================================================

class TemplateAndStaticLayoutTest(unittest.TestCase):
    """
    No Python file lives under templates/ or static/, and no template lives inside a Python package
    """

    def test_templates_and_static_hold_no_python(self) -> None:
        """
        Checks that no .py file is tracked under templates/ or static/

        Args:
            None

        Returns:
            None
        """

        stray = [f for f in _tracked_files()
                 if f.endswith(".py") and (f.startswith("templates/") or f.startswith("static/"))]
        self.assertEqual(stray, [])

    def test_no_template_lives_inside_a_python_package(self) -> None:
        """
        Checks that no .html or .xml template is tracked under blueprints/, services/, or scripts/

        Args:
            None

        Returns:
            None
        """

        stray = [f for f in _tracked_files()
                 if f.endswith((".html", ".xml")) and f.startswith(PYTHON_ONLY_DIRS)]
        self.assertEqual(stray, [])



# ========================================================================
#   Entry Point
# ========================================================================

if __name__ == "__main__":
    unittest.main()