# ========================================================================
#   About This File
# ========================================================================

"""
Covers step 10 of the standards cleanup
(docs/standards-cleanup/10-csp.md), decision 27: Mulish and Playfair
Display load from static/css/fonts.css, never from Google Fonts, which
an enforced policy without 'unsafe-inline' would otherwise block.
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

REPO_ROOT  = Path(__file__).resolve().parent.parent
FONTS_CSS  = REPO_ROOT / "static" / "css" / "fonts.css"

GOOGLE_FONTS_HOSTS = ("fonts.googleapis.com", "fonts.gstatic.com")
URL_RE             = re.compile(r"url\(([^)]+)\)")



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



# ========================================================================
#   No Google Fonts Host
# ========================================================================

class GoogleFontsHostTest(unittest.TestCase):
    """
    No rendered page mentions either Google Fonts host
    """

    def test_no_template_mentions_a_google_fonts_host(self) -> None:
        """
        Checks that no template names fonts.googleapis.com or fonts.gstatic.com

        Args:
            None

        Returns:
            None
        """

        offenders = {}
        for path in _templates():
            text = (REPO_ROOT / path).read_text(encoding="utf-8")
            hit  = [host for host in GOOGLE_FONTS_HOSTS if host in text]
            if hit:
                offenders[path] = hit

        self.assertEqual(offenders, {})



# ========================================================================
#   Font Files Exist
# ========================================================================

class FontFilesExistTest(unittest.TestCase):
    """
    Every url() in fonts.css names a file that exists
    """

    def test_every_font_file_exists(self) -> None:
        """
        Checks that each relative url() in fonts.css resolves to a real file

        Args:
            None

        Returns:
            None
        """

        text  = FONTS_CSS.read_text(encoding="utf-8")
        urls  = URL_RE.findall(text)
        self.assertTrue(urls, "no url() references found in fonts.css")

        missing = [url for url in urls
                   if not (FONTS_CSS.parent / url).resolve().is_file()]
        self.assertEqual(missing, [])



# ========================================================================
#   Entry Point
# ========================================================================

if __name__ == "__main__":
    unittest.main()