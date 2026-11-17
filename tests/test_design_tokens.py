# ========================================================================
#   About This File
# ========================================================================

"""
Covers step 8 of the standards cleanup
(docs/standards-cleanup/08-design-tokens.md): every tracked stylesheet
holds no raw color, font size, or line height outside static/css/
variables.css, the app's own templates and scripts carry no raw hex
color (the two documented exceptions aside), every cssToken() name a
script reads is defined, and the manifest and the theme-color meta tag
never drift from the token they copy.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import json
import re
import subprocess
import unittest
from pathlib import Path



# ========================================================================
#   Global Variables
# ========================================================================

REPO_ROOT     = Path(__file__).resolve().parent.parent
VARIABLES     = REPO_ROOT / "static" / "css" / "variables.css"
MANIFEST      = REPO_ROOT / "static" / "manifest.webmanifest"
BASE_HTML     = REPO_ROOT / "templates" / "main" / "base.html"

# Skips an HTML entity before matching a hex color
HEX           = re.compile(r"(?<![&\w])#(?:[0-9a-fA-F]{8}|[0-9a-fA-F]{6}|[0-9a-fA-F]{3,4})\b")
RGB           = re.compile(r"\brgba?\([^)]*\)")
CSSTOKEN_CALL = re.compile(r"""cssToken\(\s*["'](--[\w-]+)["']\s*\)""")

# Every color check_raw_values.py knows by name
NAMED_COLORS  = (
    "aliceblue antiquewhite aqua aquamarine azure beige bisque black "
    "blanchedalmond blue blueviolet brown burlywood cadetblue chartreuse "
    "chocolate coral cornflowerblue cornsilk crimson cyan darkblue darkcyan "
    "darkgoldenrod darkgray darkgreen darkgrey darkkhaki darkmagenta "
    "darkolivegreen darkorange darkorchid darkred darksalmon darkseagreen "
    "darkslateblue darkslategray darkslategrey darkturquoise darkviolet "
    "deeppink deepskyblue dimgray dimgrey dodgerblue firebrick floralwhite "
    "forestgreen fuchsia gainsboro ghostwhite gold goldenrod gray green "
    "greenyellow grey honeydew hotpink indianred indigo ivory khaki lavender "
    "lavenderblush lawngreen lemonchiffon lightblue lightcoral lightcyan "
    "lightgoldenrodyellow lightgray lightgreen lightgrey lightpink "
    "lightsalmon lightseagreen lightskyblue lightslategray lightslategrey "
    "lightsteelblue lightyellow lime limegreen linen magenta maroon "
    "mediumaquamarine mediumblue mediumorchid mediumpurple mediumseagreen "
    "mediumslateblue mediumspringgreen mediumturquoise mediumvioletred "
    "midnightblue mintcream mistyrose moccasin navajowhite navy oldlace "
    "olive olivedrab orange orangered orchid palegoldenrod palegreen "
    "paleturquoise palevioletred papayawhip peachpuff peru pink plum "
    "powderblue purple rebeccapurple red rosybrown royalblue saddlebrown "
    "salmon sandybrown seagreen seashell sienna silver skyblue slateblue "
    "slategray slategrey snow springgreen steelblue tan teal thistle tomato "
    "turquoise violet wheat white whitesmoke yellow yellowgreen"
).split()
NAMED                  = re.compile(r"(?<![-\w])(" + "|".join(NAMED_COLORS) + r")(?![-\w])", re.IGNORECASE)
QUOTED                 = re.compile(r'"[^"]*"|\'[^\']*\'|url\([^)]*\)')
FONT_SIZE              = re.compile(r"font-size\s*:\s*([0-9.]+)(px|rem|em)")
LINE_HEIGHT            = re.compile(r"line-height\s*:\s*([0-9.]+)\s*(?:;|$)")

# The sample for the entity-skipping self-check
ENTITY_AND_HEX_SAMPLE  = '&#9733; fill="#1D3557"'
EXPECTED_HEX_IN_SAMPLE = ["#1D3557"]

# The two template colors this step leaves alone
LOGIN_GOOGLE_LOGO_HEX  = {"#4285F4", "#34A853", "#FBBC05", "#EA4335"}
BASE_THEME_COLOR_HEX   = {"#ffffff"}

ALLOWED_TEMPLATE_HEX   = {
    "templates/auth/login.html": LOGIN_GOOGLE_LOGO_HEX,
    "templates/main/base.html":  BASE_THEME_COLOR_HEX,
}



# ========================================================================
#   Helpers
# ========================================================================

def _tracked(pattern: str) -> list:
    """
    Lists every file git tracks matching a glob pattern

    Args:
        pattern (str): A git ls-files pattern, such as "*.css"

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


def _css_declarations(line: str, state: dict) -> str:
    """
    Keeps the declaration text on one CSS line

    Drops comments, selectors, and custom property definitions

    Args:
        line (str): One line of a stylesheet
        state (dict): Comment and open-block state, updated in place

    Returns:
        str: The line's declarations, joined with semicolons
    """

    kept, buf, i = [], "", 0
    while i < len(line):
        if state["comment"]:
            end = line.find("*/", i)
            if end < 0:
                break
            state["comment"] = False
            i                = end + 2
            continue
        if line.startswith("/*", i):
            state["comment"] = True
            i += 2
            continue
        ch = line[i]
        if ch == "{":
            state["stack"].append(not buf.strip().startswith("@"))
            buf = ""
        elif ch == "}":
            if state["stack"] and state["stack"][-1]:
                kept.append(buf)
            if state["stack"]:
                state["stack"].pop()
            buf = ""
        else:
            buf += ch
        i += 1
    if state["stack"] and state["stack"][-1]:
        kept.append(buf)
    decls = [d for chunk in kept for d in chunk.split(";")]
    return ";".join(d for d in decls if not d.strip().startswith("--"))


def _raw_css_values(path: Path) -> list:
    """
    Finds every raw color, rgb(), font-size, and line-height in a stylesheet

    Args:
        path (Path): The stylesheet to check

    Returns:
        list: One "line:kind:value" string per raw value found
    """

    found = []
    state = {"comment": False, "stack": []}
    for n, raw_line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        line = _css_declarations(raw_line, state)
        if not line.strip():
            continue
        for hit in HEX.findall(line):
            found.append(f"{n}:color:{hit}")
        for decl in QUOTED.sub("", line).split(";"):
            if ":" not in decl:
                continue
            for hit in NAMED.findall(decl.split(":", 1)[1]):
                found.append(f"{n}:color:{hit}")
        for hit in RGB.findall(line):
            found.append(f"{n}:rgb:{hit}")
        for value, unit in FONT_SIZE.findall(line):
            found.append(f"{n}:font-size:{value}{unit}")
        for value in LINE_HEIGHT.findall(line):
            found.append(f"{n}:line-height:{value}")
    return found


def _token_values() -> dict:
    """
    Reads every token defined in static/css/variables.css

    Args:
        None

    Returns:
        dict: Each token's name mapped to its exact value
    """

    return dict(re.findall(r"^\s*(--[\w-]+)\s*:\s*([^;]+);", _read(str(VARIABLES.relative_to(REPO_ROOT))), re.M))



# ========================================================================
#   Stylesheets Hold No Raw Value
# ========================================================================

class CssRawValueTest(unittest.TestCase):
    """
    Every tracked stylesheet holds no raw value outside variables.css
    """

    def test_no_css_file_has_a_raw_value(self) -> None:
        """
        Checks that every tracked CSS file is clean of raw design values

        Args:
            None

        Returns:
            None
        """

        offenders = {
            name: _raw_css_values(REPO_ROOT / name)
            for name in _tracked("*.css")
            if _raw_css_values(REPO_ROOT / name)
        }
        self.assertEqual(offenders, {}, "raw values outside a token definition")

    def test_tracked_css_list_is_not_empty(self) -> None:
        """
        Checks that the raw-value test actually sees the stylesheets

        Args:
            None

        Returns:
            None
        """

        self.assertIn("static/css/variables.css", _tracked("*.css"))



# ========================================================================
#   Templates and Scripts Hold No Raw Hex Color
# ========================================================================

class NoHexOutsideTokensTest(unittest.TestCase):
    """
    Every template and script colors through a token, the two
    documented exceptions aside
    """

    def test_templates_have_no_undocumented_hex_color(self) -> None:
        """
        Checks a template's only hex colors are the documented exceptions

        Args:
            None

        Returns:
            None
        """

        offenders = {}
        for name in _tracked("templates/**/*.html"):
            found    = set(HEX.findall(_read(name)))
            allowed  = ALLOWED_TEMPLATE_HEX.get(name, set())
            leftover = found - allowed
            if leftover:
                offenders[name] = sorted(leftover)
        self.assertEqual(offenders, {}, "undocumented hex colors in templates")

    def test_scripts_have_no_hex_color(self) -> None:
        """
        Checks the app's own scripts read colors through cssToken(), not hex

        Args:
            None

        Returns:
            None
        """

        offenders = {
            name: sorted(set(HEX.findall(_read(name))))
            for name in _tracked("static/js/*.js")
            if HEX.findall(_read(name))
        }
        self.assertEqual(offenders, {}, "raw hex colors in the app's own scripts")

    def test_matcher_skips_html_entities(self) -> None:
        """
        Checks the hex matcher ignores a numeric HTML entity

        Args:
            None

        Returns:
            None
        """

        self.assertEqual(HEX.findall(ENTITY_AND_HEX_SAMPLE), EXPECTED_HEX_IN_SAMPLE)



# ========================================================================
#   Tokens a Script Reads
# ========================================================================

class ScriptTokensTest(unittest.TestCase):
    """
    Every token a script passes to cssToken() is defined in variables.css
    """

    def test_script_tokens_are_defined(self) -> None:
        """
        Checks every cssToken() name across the app's scripts is a real token

        Args:
            None

        Returns:
            None
        """

        defined = set(_token_values())
        read_by = {
            token
            for name in _tracked("static/js/*.js")
            for token in CSSTOKEN_CALL.findall(_read(name))
        }
        self.assertTrue(read_by, "no cssToken() calls found to check")
        self.assertEqual(sorted(read_by - defined), [])



# ========================================================================
#   The Manifest and Theme Color Never Drift
# ========================================================================

class PaletteDriftTest(unittest.TestCase):
    """
    The manifest and the theme-color meta tag match the token they copy
    """

    def test_manifest_background_color_matches_surface_token(self) -> None:
        """
        Checks manifest.webmanifest's background_color still equals --color-surface

        Args:
            None

        Returns:
            None
        """

        manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
        self.assertEqual(manifest["background_color"], _token_values()["--color-surface"])

    def test_manifest_theme_color_matches_navy_token(self) -> None:
        """
        Checks manifest.webmanifest's theme_color still equals --color-navy

        Args:
            None

        Returns:
            None
        """

        manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
        self.assertEqual(manifest["theme_color"], _token_values()["--color-navy"])

    def test_base_html_theme_color_meta_matches_surface_token(self) -> None:
        """
        Checks base.html's theme-color meta tag still equals --color-surface

        Args:
            None

        Returns:
            None
        """

        match = re.search(
            r'<meta name="theme-color" content="([^"]+)">', BASE_HTML.read_text(encoding="utf-8"),
        )
        self.assertIsNotNone(match, "no theme-color meta tag found in base.html")
        self.assertEqual(match.group(1), _token_values()["--color-surface"])