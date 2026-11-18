# ========================================================================
#   About This File
# ========================================================================

"""
Covers step 12 of the standards cleanup (docs/standards-cleanup/
12-design-rules.md): no template reaches for a native title= tooltip,
and no stylesheet falls back to the CSS-only content: attr(data-tooltip)
bubble. Both predate the portaled [data-tip] bubble in
static/js/options-panel.js and would read as a second, unstyled
tooltip system if either crept back in.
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

REPO_ROOT             = Path(__file__).resolve().parent.parent

# Matches a title= attribute and its tag name
TAG_WITH_TITLE        = re.compile(r"<(\w+)\b[^>]*\btitle=\"([^\"]*)\"[^>]*>")

# Tags whose title is not standing in for a tooltip
TITLE_EXEMPT_TAGS     = ("abbr", "iframe")

# The CSS-only tooltip the portaled bubble replaced
CONTENT_ATTR_TOOLTIP  = re.compile(r"content\s*:\s*attr\(\s*data-tooltip\s*\)")



# ========================================================================
#   Helpers
# ========================================================================

def _tracked(pattern: str) -> list:
    """
    Lists every file git tracks matching a glob pattern

    Args:
        pattern (str): A git ls-files pattern, such as "*.html"

    Returns:
        list: Repo-relative paths, as strings
    """

    result = subprocess.run(
        ["git", "ls-files", pattern], cwd=REPO_ROOT, capture_output=True, text=True, check=True,
    )
    return result.stdout.splitlines()


def _read(name: str) -> str:
    """
    Reads a repo-relative file as UTF-8 text

    Args:
        name (str): The file's path from the repo root

    Returns:
        str: The file's contents
    """

    return (REPO_ROOT / name).read_text(encoding="utf-8")


def _has_visible_text(html: str) -> bool:
    """
    Checks whether a tag's inner markup would render any visible text

    Strips nested tags and Jinja control blocks first, so a bare icon include doesn't count

    Args:
        html (str): The markup between an opening and closing tag

    Returns:
        bool: True if anything would render as visible text
    """

    stripped = re.sub(r"<[^>]+>", " ", html)
    stripped = re.sub(r"\{%-?.*?-?%\}", " ", stripped, flags=re.DOTALL)
    return bool(stripped.strip())


def _title_tooltip_violations(html: str) -> list:
    """
    Finds every title= attribute standing in for a tooltip

    Exempts an abbr, an iframe, and a link whose own text is already visible

    Args:
        html (str): A template's full source, or a markup sample

    Returns:
        list: (tag name, title text) pairs that need a data-tip instead
    """

    violations = []
    for match in TAG_WITH_TITLE.finditer(html):
        tag = match.group(1).lower()
        if tag in TITLE_EXEMPT_TAGS:
            continue
        if tag == "a":
            rest  = html[match.end():]
            close = re.search(r"</a\s*>", rest, re.IGNORECASE)
            inner = rest[:close.start()] if close else rest
            if _has_visible_text(inner):
                continue
        violations.append((tag, match.group(2)))
    return violations



# ========================================================================
#   Title Tooltips
# ========================================================================

class TitleTooltipTest(unittest.TestCase):
    """
    No template reaches for a native title= tooltip
    """

    def test_no_template_uses_title_as_a_tooltip(self) -> None:
        """
        Checks every tracked template for a title= that is not an
        abbreviation, an iframe, or a link that already shows its text

        Args:
            None

        Returns:
            None
        """

        offenders = {}
        for name in _tracked("*.html"):
            found = _title_tooltip_violations(_read(name))
            if found:
                offenders[name] = found

        self.assertEqual(offenders, {}, "templates using title= as a tooltip")

    def test_detector_catches_a_bare_span_title(self) -> None:
        """
        Checks the detector flags a title= with no exemption to lean on

        Args:
            None

        Returns:
            None
        """

        sample = '<span class="ai-flag" title="Unconfirmed">unconfirmed</span>'
        self.assertEqual(_title_tooltip_violations(sample), [("span", "Unconfirmed")])

    def test_detector_allows_an_abbreviation(self) -> None:
        """
        Checks the detector exempts an abbr's title

        Args:
            None

        Returns:
            None
        """

        sample = '<abbr title="Eastern Daylight Time">EDT</abbr>'
        self.assertEqual(_title_tooltip_violations(sample), [])

    def test_detector_allows_an_iframe(self) -> None:
        """
        Checks the detector exempts an iframe's accessibility title

        Args:
            None

        Returns:
            None
        """

        sample = '<iframe title="An embedded map" src="/map/"></iframe>'
        self.assertEqual(_title_tooltip_violations(sample), [])

    def test_detector_allows_a_link_with_visible_text(self) -> None:
        """
        Checks the detector exempts a link that already shows its text

        Args:
            None

        Returns:
            None
        """

        sample = '<a href="/map/" title="See it on a map">map</a>'
        self.assertEqual(_title_tooltip_violations(sample), [])

    def test_detector_catches_a_link_with_no_visible_text(self) -> None:
        """
        Checks the detector still flags a link whose only content is an icon

        Args:
            None

        Returns:
            None
        """

        sample = '<a href="/edit/" title="Edit"><svg></svg></a>'
        self.assertEqual(_title_tooltip_violations(sample), [("a", "Edit")])



# ========================================================================
#   CSS-Only Tooltip
# ========================================================================

class ContentAttrTooltipTest(unittest.TestCase):
    """
    No stylesheet falls back to the content: attr(data-tooltip) bubble
    """

    def test_no_stylesheet_uses_content_attr_data_tooltip(self) -> None:
        """
        Checks every tracked stylesheet for the retired CSS-only tooltip

        Args:
            None

        Returns:
            None
        """

        offenders = [name for name in _tracked("*.css") if CONTENT_ATTR_TOOLTIP.search(_read(name))]

        self.assertEqual(offenders, [], "stylesheets still using content: attr(data-tooltip)")