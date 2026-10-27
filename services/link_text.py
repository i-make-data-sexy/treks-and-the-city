# ========================================================================
#   About This File
# ========================================================================

"""
Turns the links in a note's text into something clickable.

Three shapes live in a note: a bare http(s) address, a credited
@handle, and a [words](address) link written by the note editor's
Ctrl-K / Command-K shortcut (see static/js/link-shortcut.js). linkify()
is the Jinja filter that renders all three as anchors. note_preview()
renders the same three shapes as plain text instead, trimmed to a
tooltip-length opening line. propose_link_sweep() runs the other
direction. It finds a note's bare addresses and rewrites them into the
[words](address) form, which is what the admin link-sweep screen
(services/link_sweep.py) proposes for review before anything is
actually saved.

All three functions parse off the same COMBINED_PATTERN, so a link the
sweep already wrote correctly reads as "already a link" to the renderer
too, and none of them drift out of step with each other.
"""



# ========================================================================
#   Imports
# ========================================================================

# Python built-ins
import re
from urllib.parse import urlparse

# Third party
from markupsafe import Markup, escape



# ========================================================================
#   Global Variables
# ========================================================================

URL_PATTERN           = r"https?://[^\s<>\"']+"

MENTION_PATTERN       = r"@[A-Za-z0-9_.]{1,30}"

MARKDOWN_LINK_PATTERN = r"\[([^\[\]]{1,300})\]\((https?://[^\s()<>\"']+)\)"

COMBINED_PATTERN      = re.compile(
    f"{MARKDOWN_LINK_PATTERN}|({URL_PATTERN})|({MENTION_PATTERN})"
)

BARE_URL_TRAILING = ".,;:!?)"

LABEL_PATTERN     = re.compile(r"(?:^|[\s(])([A-Za-z][\w /&'-]{0,39}):[ \t]*$")

REEL_DOMAINS      = ("instagram.com", "facebook.com", "fb.com", "tiktok.com")

NOTE_PREVIEW_LENGTH = 160

TRAILING_LINK_NO_PUNCTUATION = re.compile(
    r"(\]\([^()]+\))[ \t]*(?=\r?\n\r?\n|\s*$)"
)

LABEL_ENDING_IN_HERE = re.compile(r"\bhere$", re.IGNORECASE)

_REEL_SEGMENT        = r"Reel \[here\]\(([^()]+)\)\.?"
REEL_RUN_PATTERN     = re.compile(
    r"(?P<label>(?:(?<=^)|(?<=\n))[A-Za-z][\w /&'-]{0,39}:[ \t]*\r?\n+)?"
    rf"(?P<segments>(?:{_REEL_SEGMENT}\s+)*{_REEL_SEGMENT})"
)



# ========================================================================
#   Rendering Links
# ========================================================================

def linkify(value: str) -> Markup:
    """
    Escapes text and turns any URL, [label](url), or @handle into a link

    Args:
        value (str): The raw note text

    Returns:
        Markup: Safe HTML with links in place
    """

    if not value:
        return Markup("")

    out    = []
    cursor = 0

    for match in COMBINED_PATTERN.finditer(value):
        out.append(str(escape(value[cursor:match.start()])))

        if match.group(1) is not None:
            label = match.group(1)
            url   = match.group(2)

            out.append(
                '<a href="%s" target="_blank" rel="noopener" class="note-link">%s</a>'
                % (escape(url), escape(label))
            )
            cursor = match.end()
        elif match.group(3):
            url = match.group(3).rstrip(BARE_URL_TRAILING)

            label = url.split("://", 1)[-1]
            if len(label) > 42:
                label = label.split("/", 1)[0].removeprefix("www.")

            out.append(
                '<a href="%s" target="_blank" rel="noopener" class="note-link">%s</a>'
                % (escape(url), escape(label))
            )
            cursor = match.start() + len(url)
        else:
            handle      = match.group(4).rstrip(".,;:!?")
            profile_url = "https://www.instagram.com/%s/" % handle[1:]

            out.append(
                '<a href="%s" target="_blank" rel="noopener" class="note-link">%s</a>'
                % (escape(profile_url), escape(handle))
            )
            cursor = match.start() + len(handle)

    out.append(str(escape(value[cursor:])))
    return Markup("".join(out))



# ========================================================================
#   Plain-Text Preview
# ========================================================================

def note_preview(value: str | None, limit: int = NOTE_PREVIEW_LENGTH) -> str:
    """
    Turns a note's raw text into a plain-text opening line for a tooltip

    Args:
        value (str | None): The note's raw text
        limit (int): Max characters before the ellipsis

    Returns:
        str: The note's opening words with any link reduced to its label or handle, "" when there's no note
    """

    if not value:
        return ""

    out    = []
    cursor = 0

    for match in COMBINED_PATTERN.finditer(value):
        out.append(value[cursor:match.start()])

        if match.group(1) is not None:
            # Markdown link: keep its label, drop the address
            out.append(match.group(1))
            cursor = match.end()
        elif match.group(3):
            url = match.group(3).rstrip(BARE_URL_TRAILING)

            label = url.split("://", 1)[-1]
            if len(label) > 42:
                label = label.split("/", 1)[0].removeprefix("www.")

            out.append(label)
            cursor = match.start() + len(url)
        else:
            handle = match.group(4).rstrip(".,;:!?")
            out.append(handle)
            cursor = match.start() + len(handle)

    out.append(value[cursor:])

    text = " ".join("".join(out).split())
    if len(text) <= limit:
        return text
    return text[:limit].rsplit(" ", 1)[0].rstrip(",.;:-") + "…"



# ========================================================================
#   Proposing a Link Sweep
# ========================================================================

def _merge_reel_runs(text: str) -> str:
    """
    Collapses a run of independently-"Reel"-labeled addresses into one

    Args:
        text (str): Text already rewritten by the main loop below, where every unlabeled reel-domain address has become its own "Reel [here](url)" segment

    Returns:
        str: The text with any such run collapsed
    """

    def replace(match: re.Match) -> str:
        """
        Collapses one matched run of Reel segments into a single sentence

        Args:
            match (re.Match): One run matched by REEL_RUN_PATTERN

        Returns:
            str: The joined "Reel [here](url) and [here](url)." sentence, or the run unchanged when it is not actually a run
        """

        urls = re.findall(r"Reel \[here\]\(([^()]+)\)", match.group("segments"))
        if len(urls) < 2 and not match.group("label"):
            return match.group(0)
        return "Reel " + " and ".join("[here](%s)" % u for u in urls) + "."

    return REEL_RUN_PATTERN.sub(replace, text)


def _is_reel_domain(url: str) -> bool:
    """
    Checks whether an address belongs to a platform that's clearly reels

    Args:
        url (str): The address to check

    Returns:
        bool: Whether the address's domain is in REEL_DOMAINS
    """

    netloc = urlparse(url).netloc.lower().removeprefix("www.")
    return any(netloc == d or netloc.endswith("." + d) for d in REEL_DOMAINS)


def propose_link_sweep(text: str | None) -> tuple[str, bool, list[str]]:
    """
    Rewrites a note's bare addresses into [label](url) links, in place

    Args:
        text (str | None): A note's current, stored text

    Returns:
        tuple[str, bool, list[str]]: The proposed text (unchanged from the input when nothing needed rewriting), whether it actually changed, and the bare addresses it found, in the order they appeared
    """

    if not text:
        return text or "", False, []

    out    = []
    cursor = 0
    urls   = []

    for match in COMBINED_PATTERN.finditer(text):
        if match.group(3) is None:
            continue

        raw_url = match.group(3)
        url     = raw_url.rstrip(BARE_URL_TRAILING)
        if not url:
            continue
        urls.append(url)

        line_start   = text.rfind("\n", 0, match.start()) + 1
        label_source = text[line_start:match.start()]
        label_match  = LABEL_PATTERN.search(label_source)

        if label_match:
            label_text    = label_match.group(1).rstrip()
            replace_start = line_start + label_match.start(1)

            here_match = LABEL_ENDING_IN_HERE.search(label_text)
            if here_match:
                prefix      = label_text[:here_match.start()]
                replacement = "%s[here](%s)" % (prefix, url)
            else:
                replacement = "%s [here](%s)" % (label_text, url)
        elif _is_reel_domain(url):
            replace_start = match.start()
            replacement   = "Reel [here](%s)" % url
        else:
            replace_start = match.start()
            replacement   = "[here](%s)" % url

        out.append(text[cursor:replace_start])
        out.append(replacement)
        cursor = match.start() + len(url)

    out.append(text[cursor:])
    after = "".join(out)

    after = _merge_reel_runs(after)

    after = TRAILING_LINK_NO_PUNCTUATION.sub(lambda m: m.group(1) + ".", after)

    return after, after != text, urls