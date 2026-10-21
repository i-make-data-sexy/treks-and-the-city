# ========================================================================
#   About This File
# ========================================================================

"""
Refuses a commit when a staged file holds a comment longer than one line.
Banners, About This File descriptions, and doc comments are allowed.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import re
import subprocess
import sys



# ========================================================================
#   Global Variables
# ========================================================================

# Lines that are part of a banner
BANNER = re.compile(r"^\s*(\{#|/\*|#)?\s*={20,}")

# Block comment openers and closers
PAIRS = [("{#", "#}"), ("/*", "*/"), ("<!--", "-->")]

# File types the check covers
CHECKED = (".py", ".js", ".css", ".html")



# ========================================================================
#   Checks
# ========================================================================

def follows_about(lines: list, first: int) -> bool:
    """
    Says whether a comment is the About This File description

    Args:
        lines (list): The file's lines
        first (int): The comment's first line, counted from zero

    Returns:
        bool: True when the About This File banner sits just above it
    """

    above = [k for k in range(first) if lines[k].strip()]

    return bool(above) and any("About This File" in lines[k] for k in above[-3:])


def block_findings(text: str, lines: list) -> list:
    """
    Finds block comments that run past one line

    Args:
        text (str): The file's contents
        lines (list): The same contents split into lines

    Returns:
        list: The first line number of each long block comment
    """

    found = []

    for start, end in PAIRS:
        i = 0
        while True:
            a = text.find(start, i)
            if a < 0:
                break
            b = text.find(end, a + len(start))
            if b < 0:
                break
            body  = text[a:b + len(end)]
            i     = b + len(end)
            first = text.count("\n", 0, a)
            if "\n" in body and "=====" not in body and not body.startswith("/**") and not follows_about(lines, first):
                found.append(first + 1)

    return found


def line_findings(lines: list, marker: str) -> list:
    """
    Finds runs of two or more single-line comments in a row

    Args:
        lines (list): The file's lines
        marker (str): The language's line-comment marker

    Returns:
        list: The first line number of each run
    """

    found = []
    run   = []

    for n, line in enumerate(lines + [""], 1):
        stripped = line.strip()
        if stripped.startswith(marker) and not BANNER.match(line) and not stripped.startswith("#!"):
            run.append(n)
            continue
        if len(run) > 1:
            found.append(run[0])
        run = []

    return found


def check_file(path: str) -> list:
    """
    Lists every long comment in one file

    Args:
        path (str): The file to check

    Returns:
        list: One "path:line" entry per long comment
    """

    with open(path, encoding="utf-8") as handle:
        text = handle.read()

    lines = text.split("\n")
    found = []

    if not path.endswith(".py"):
        found += block_findings(text, lines)
    if path.endswith((".py", ".js")):
        found += line_findings(lines, "#" if path.endswith(".py") else "//")

    return [f"{path}:{n}" for n in sorted(found)]



# ========================================================================
#   Run the Check
# ========================================================================

def staged_files() -> list:
    """
    Lists the staged files the check covers

    Args:
        None

    Returns:
        list: Paths of staged files with a checked extension
    """

    names = subprocess.run(
        ["git", "diff", "--cached", "--name-only", "--diff-filter=ACM"],
        capture_output = True,
        text           = True,
        check          = True,
    ).stdout.split()

    return [n for n in names if n.endswith(CHECKED) and "/vendor/" not in n and ".min." not in n]


def main() -> int:
    """
    Checks the staged files, or the paths given, and reports every long comment

    Args:
        None

    Returns:
        int: 0 when every comment is one line, 1 otherwise
    """

    paths    = sys.argv[1:] or staged_files()
    findings = [hit for path in paths for hit in check_file(path)]

    if findings:
        print("Comments must be one line. Shorten or delete these:")
        for hit in findings:
            print("  " + hit)
        return 1

    return 0


if __name__ == "__main__":
    sys.exit(main())