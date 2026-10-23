# ========================================================================
#   About This File
# ========================================================================

"""
Covers step 4 of the standards cleanup
(docs/standards-cleanup/04-root-files.md): the repo root carries only
the allowlisted files.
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

ROOT_ALLOWLIST = {
    ".comment-style-allow",
    ".env.example",
    ".gitignore",
    "CLAUDE.md",
    "DEPLOY.md",
    "README.md",
    "app.py",
    "constraints.txt",
    "pytest.ini",
    "requirements-dev.txt",
    "requirements.txt",
    "wsgi.py",
}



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
#   Root Files
# ========================================================================

class RootFilesTest(unittest.TestCase):
    """
    The repo root carries only the allowlisted files
    """

    def test_repo_root_holds_only_allowlisted_files(self) -> None:
        """
        Checks that every tracked file directly at the repo root is on the allowlist

        Args:
            None

        Returns:
            None
        """

        root_files = {f for f in _tracked_files() if "/" not in f}
        extra      = root_files - ROOT_ALLOWLIST
        self.assertEqual(extra, set())



# ========================================================================
#   Entry Point
# ========================================================================

if __name__ == "__main__":
    unittest.main()