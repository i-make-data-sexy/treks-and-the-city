# ========================================================================
#   About This File
# ========================================================================

"""
Covers step 9 of the standards cleanup
(docs/standards-cleanup/09-inline-code.md): no template carries a style
block, a style= attribute, an on*= handler, or an executable inline
script, so step 10's policy can forbid inline code outright.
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

REPO_ROOT = Path(__file__).resolve().parent.parent

# Script types that stay inline, not banned as code
DATA_SCRIPT_TYPES = ("application/json", "application/ld+json")

STYLE_TAG_RE     = re.compile(r"<style\b", re.IGNORECASE)
STYLE_ATTR_RE    = re.compile(r'\sstyle\s*=\s*["\']', re.IGNORECASE)
EVENT_HANDLER_RE = re.compile(r'\bon[a-z]+\s*=\s*["\']', re.IGNORECASE)
SCRIPT_TAG_RE    = re.compile(r"<script\b([^>]*)>", re.IGNORECASE)
ATTR_RE          = re.compile(r'([a-zA-Z_:][-a-zA-Z0-9_:.]*)\s*=\s*"([^"]*)"')



# ========================================================================
#   Helpers
# ========================================================================

def _templates() -> list:
    """
    Lists every template this repo tracks

    Args:
        None

    Returns:
        list: Repo-relative paths under templates/ ending in .html
    """

    result = subprocess.run(
        ["git", "ls-files"], cwd=REPO_ROOT, capture_output=True, text=True, check=True,
    )
    return sorted(f for f in result.stdout.splitlines()
                  if f.startswith("templates/") and f.endswith(".html"))


def _executable_scripts(html: str) -> list:
    """
    Finds every script tag in the markup that is neither external nor a data script

    Args:
        html (str): One template's full source

    Returns:
        list: The opening tag text of each executable inline script
    """

    bad = []
    for match in SCRIPT_TAG_RE.finditer(html):
        attrs = dict(ATTR_RE.findall(match.group(1)))
        if "src" in attrs:
            continue
        if attrs.get("type", "").lower() in DATA_SCRIPT_TYPES:
            continue
        bad.append(match.group(0))
    return bad



# ========================================================================
#   Inline Code
# ========================================================================

class NoInlineCodeTest(unittest.TestCase):
    """
    No template carries a style block, a style= attribute, an on*= handler, or an executable inline script
    """

    def test_no_style_blocks(self) -> None:
        """
        Checks that no template defines a style block

        Args:
            None

        Returns:
            None
        """

        offenders = [path for path in _templates()
                     if STYLE_TAG_RE.search((REPO_ROOT / path).read_text(encoding="utf-8"))]
        self.assertEqual(offenders, [])

    def test_no_style_attributes(self) -> None:
        """
        Checks that no template sets a style= attribute

        Args:
            None

        Returns:
            None
        """

        offenders = [path for path in _templates()
                     if STYLE_ATTR_RE.search((REPO_ROOT / path).read_text(encoding="utf-8"))]
        self.assertEqual(offenders, [])

    def test_no_event_handler_attributes(self) -> None:
        """
        Checks that no template sets an on*= event handler attribute

        Args:
            None

        Returns:
            None
        """

        offenders = [path for path in _templates()
                     if EVENT_HANDLER_RE.search((REPO_ROOT / path).read_text(encoding="utf-8"))]
        self.assertEqual(offenders, [])

    def test_no_executable_inline_scripts(self) -> None:
        """
        Checks that every script tag either loads a file or carries JSON data

        Args:
            None

        Returns:
            None
        """

        offenders = {}
        for path in _templates():
            bad = _executable_scripts((REPO_ROOT / path).read_text(encoding="utf-8"))
            if bad:
                offenders[path] = bad
        self.assertEqual(offenders, {})



# ========================================================================
#   Entry Point
# ========================================================================

if __name__ == "__main__":
    unittest.main()