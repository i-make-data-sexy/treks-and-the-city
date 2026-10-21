"""
Turns the links in a note's text into something clickable.

Three shapes live in a note: a bare http(s) address, a credited
@handle, and a [words](address) link written by the note editor's
Ctrl-K / Command-K shortcut (see static/js/link-shortcut.js). linkify()
is the Jinja filter that renders all three as anchors. propose_link_sweep()
is the other direction -- it finds a note's bare addresses and rewrites
them into the [words](address) form, which is what the admin link-sweep
screen (services/link_sweep.py) proposes for review before anything is
actually saved.

Both functions parse off the same COMBINED_PATTERN, so a link the
sweep already wrote correctly reads as "already a link" to the renderer
too, and the two never drift out of step with each other.
"""

import re
from urllib.parse import urlparse

from markupsafe import Markup, escape

URL_PATTERN = r"https?://[^\s<>\"']+"

MENTION_PATTERN = r"@[A-Za-z0-9_.]{1,30}"

MARKDOWN_LINK_PATTERN = r"\[([^\[\]]{1,300})\]\((https?://[^\s()<>\"']+)\)"

COMBINED_PATTERN = re.compile(
    f"{MARKDOWN_LINK_PATTERN}|({URL_PATTERN})|({MENTION_PATTERN})"
)

BARE_URL_TRAILING = ".,;:!?)"

LABEL_PATTERN = re.compile(r"(?:^|[\s(])([A-Za-z][\w /&'-]{0,39}):[ \t]*$")

REEL_DOMAINS = ("instagram.com", "facebook.com", "fb.com", "tiktok.com")

TRAILING_LINK_NO_PUNCTUATION = re.compile(
    r"(\]\([^()]+\))[ \t]*(?=\r?\n\r?\n|\s*$)"
)

LABEL_ENDING_IN_HERE = re.compile(r"\bhere$", re.IGNORECASE)

_REEL_SEGMENT = r"Reel \[here\]\(([^()]+)\)\.?"
REEL_RUN_PATTERN = re.compile(
    r"(?P<label>(?:(?<=^)|(?<=\n))[A-Za-z][\w /&'-]{0,39}:[ \t]*\r?\n+)?"
    rf"(?P<segments>(?:{_REEL_SEGMENT}\s+)*{_REEL_SEGMENT})"
)


def _merge_reel_runs(text):
    """
    Collapses a run of independently-"Reel"-labeled addresses into one

    "Reel [here](a)\n\nReel [here](b)." becomes "Reel [here](a) and
    [here](b)."; a redundant standalone label line immediately above a
    run ("Reel:\nReel [here](a)." or "Reels:\nReel [here](a)\nReel
    [here](b).") is dropped, since the segments already carry their own
    "Reel" framing. A single segment with no label above it is left
    exactly as it is -- there's nothing to merge or drop.

    Args:
        text (str): Text already rewritten by the main loop below,
            where every unlabeled reel-domain address has become its
            own "Reel [here](url)" segment

    Returns:
        str: The text with any such run collapsed
    """
    def replace(match):
        urls = re.findall(r"Reel \[here\]\(([^()]+)\)", match.group("segments"))
        if len(urls) < 2 and not match.group("label"):
            return match.group(0)
        return "Reel " + " and ".join("[here](%s)" % u for u in urls) + "."

    return REEL_RUN_PATTERN.sub(replace, text)


def _is_reel_domain(url):
    """
    Checks whether an address belongs to a platform that's clearly reels

    Args:
        url (str): The address to check

    Returns:
        bool: Whether the address's domain is in REEL_DOMAINS
    """
    netloc = urlparse(url).netloc.lower().removeprefix("www.")
    return any(netloc == d or netloc.endswith("." + d) for d in REEL_DOMAINS)


def linkify(value):
    """
    Escapes text and turns any URL, [label](url), or @handle into a link

    A bare URL links to itself, a Ctrl/Cmd-K-written [label](url) links
    its chosen label, and an @handle links to its Instagram profile.

    Splitting on the matches and escaping each part separately avoids
    double-escaping the href, which is what breaks a link carrying a
    query string.

    Args:
        value (str): The raw note text

    Returns:
        Markup: Safe HTML with links in place
    """
    if not value:
        return Markup("")

    out = []
    cursor = 0

    for match in COMBINED_PATTERN.finditer(value):
        out.append(str(escape(value[cursor:match.start()])))

        if match.group(1) is not None:
            label = match.group(1)
            url = match.group(2)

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
            handle = match.group(4).rstrip(".,;:!?")
            profile_url = "https://www.instagram.com/%s/" % handle[1:]

            out.append(
                '<a href="%s" target="_blank" rel="noopener" class="note-link">%s</a>'
                % (escape(profile_url), escape(handle))
            )
            cursor = match.start() + len(handle)

    out.append(str(escape(value[cursor:])))
    return Markup("".join(out))


def propose_link_sweep(text):
    """
    Rewrites a note's bare addresses into [label](url) links, in place

    Tries to find a short "Label: " lead-in immediately before each bare
    address ("Reel: https://..." becomes "Reel [here](https://...)").
    Without one, an address on a platform that's clearly reels
    (Instagram, Facebook, TikTok -- see REEL_DOMAINS) is labeled "Reel";
    any other unlabeled address is simply replaced with "[here](address)"
    where it stood, since guessing a label for a listicle or a venue's
    own website is worse than leaving it bare for review. An address
    already written as [label](url), or an @handle, is left exactly as
    it is -- this only ever touches a bare one. If a link is followed
    by nothing but whitespace before the end of the whole note or a
    paragraph break, a period is added, since a sentence that ends on
    a bare link reads as unfinished.

    This is the proposal only; nothing is written to the database here.
    See services/link_sweep.py for the admin screen that reviews these
    before they're saved.

    Args:
        text (str | None): A note's current, stored text

    Returns:
        tuple[str, bool, list[str]]: The proposed text (unchanged from
            the input when nothing needed rewriting), whether it
            actually changed, and the bare addresses it found, in the
            order they appeared
    """
    if not text:
        return text or "", False, []

    out = []
    cursor = 0
    urls = []

    for match in COMBINED_PATTERN.finditer(text):
        if match.group(3) is None:
            continue

        raw_url = match.group(3)
        url = raw_url.rstrip(BARE_URL_TRAILING)
        if not url:
            continue
        urls.append(url)

        line_start = text.rfind("\n", 0, match.start()) + 1
        label_source = text[line_start:match.start()]
        label_match = LABEL_PATTERN.search(label_source)

        if label_match:
            label_text = label_match.group(1).rstrip()
            replace_start = line_start + label_match.start(1)

            here_match = LABEL_ENDING_IN_HERE.search(label_text)
            if here_match:
                prefix = label_text[:here_match.start()]
                replacement = "%s[here](%s)" % (prefix, url)
            else:
                replacement = "%s [here](%s)" % (label_text, url)
        elif _is_reel_domain(url):
            replace_start = match.start()
            replacement = "Reel [here](%s)" % url
        else:
            replace_start = match.start()
            replacement = "[here](%s)" % url

        out.append(text[cursor:replace_start])
        out.append(replacement)
        cursor = match.start() + len(url)

    out.append(text[cursor:])
    after = "".join(out)

    after = _merge_reel_runs(after)

    after = TRAILING_LINK_NO_PUNCTUATION.sub(lambda m: m.group(1) + ".", after)

    return after, after != text, urls
