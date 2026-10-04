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

# Stop before trailing punctuation, since a note usually reads
# "Reel: https://example.com/x. Press R in the elevator." and the full
# stop belongs to the sentence rather than to the link
URL_PATTERN = r"https?://[^\s<>\"']+"

# A credited Instagrammer's handle ("Instagrammer @handle"), linked to
# their profile. Instagram usernames are letters, digits, periods, and
# underscores, so an @ followed by that alone is unambiguous, since
# nothing else in ordinary note text takes that shape.
MENTION_PATTERN = r"@[A-Za-z0-9_.]{1,30}"

# Markdown-style [label](url), the one the note editor's Ctrl/Cmd-K
# shortcut writes (see the "Link shortcut" section of app.js) and the
# one the link-sweep rewrites a bare address into. Checked first in the
# alternation below so the URL inside the parens is consumed as part of
# the link rather than separately matched by URL_PATTERN a moment
# later. The label stops at the first ']' and the url at the first
# ')', which is the same boundary every other Markdown renderer draws;
# a label or url that itself needs a literal bracket or paren isn't
# supported.
MARKDOWN_LINK_PATTERN = r"\[([^\[\]]{1,300})\]\((https?://[^\s()<>\"']+)\)"

COMBINED_PATTERN = re.compile(
    f"{MARKDOWN_LINK_PATTERN}|({URL_PATTERN})|({MENTION_PATTERN})"
)

# Trailing characters that belong to the sentence a bare address sits
# in, not to the address itself ("Reel: https://x.com/y. Press R...")
BARE_URL_TRAILING = ".,;:!?)"

# A short "Label: " run immediately before a bare address, on the same
# line -- "Reel: ", "(pic: ", "Video: " -- that the sweep keeps as the
# plain-text lead-in. Deliberately narrow: letters/digits/spaces/a
# handful of connector characters, capped at 40, anchored to the very
# end of whatever precedes the address. A longer or odder run of
# characters isn't a label, it's prose that happens to end in a colon,
# and matching it anyway is how a rewrite invents a label that was
# never really there. (?:^|[\s(]) is the lookback boundary -- the start
# of the line, a space, or an opening paren ("Bryant Park (pic: ...)")
# -- and isn't part of the captured label itself.
LABEL_PATTERN = re.compile(r"(?:^|[\s(])([A-Za-z][\w /&'-]{0,39}):[ \t]*$")

# Platforms whose content is unambiguously a short video/post (reels,
# Stories-style shares, TikToks), which a bare, unlabeled address on one
# of them can safely be labeled "Reel" without reading as a guess. A
# listicle, a venue's own website, or a shortened bit.ly link isn't
# "clearly a reel" and keeps the bare fallback instead -- see the
# Timeout speakeasies notes for why a wrong label is worse than none.
REEL_DOMAINS = ("instagram.com", "facebook.com", "fb.com", "tiktok.com")

# A markdown link with nothing after it but whitespace before either
# the end of the whole text OR a paragraph break (a blank line) --
# "Reel [here](url)\n\nWelcome to..." ends a sentence just as surely as
# "Reel [here](url)" at the very end of the note does, since every note
# in this app uses a blank line to separate complete sentences. Only
# the lookahead's boundary looks past the link; any horizontal
# whitespace right after the closing paren is captured (group 1 is
# everything up to but not including it) so the substitution below can
# drop it rather than leave a stray space before the period.
TRAILING_LINK_NO_PUNCTUATION = re.compile(
    r"(\]\([^()]+\))[ \t]*(?=\r?\n\r?\n|\s*$)"
)

# A detected label that already ends in the word "here" ("Instructions
# here:", "Register here:") -- written before the Ctrl-K shortcut
# existed, back when a plain-English "here" was the only way to point
# at the link that followed. Appending another "[here]" after it reads
# as "Instructions here here"; this is matched so that existing "here"
# becomes the link instead of bolting on a second one.
LABEL_ENDING_IN_HERE = re.compile(r"\bhere$", re.IGNORECASE)

# One "Reel [here](url)" segment, the shape the reel-domain default
# above produces for each unlabeled address in turn. A run of two or
# more of these (a "Reels:" or "Cool videos:" label with several
# addresses stacked under it, each independently defaulted to "Reel")
# reads as "Reel here. Reel here." -- repetitive where "Reel here and
# here." says the same thing once. A single one with its own redundant
# label line above it ("Reel:\nReel here.") has the same problem in
# miniature. REEL_RUN below catches both: an optional standalone
# "Label:" line, immediately followed (nothing but whitespace between)
# by one or more Reel segments.
_REEL_SEGMENT = r"Reel \[here\]\(([^()]+)\)\.?"
REEL_RUN_PATTERN = re.compile(
    # Lookbehind, not a consuming (?:^|\n): the label match has to start
    # AT the label's first letter rather than swallowing the newline
    # before it, or replacing the whole match discards the paragraph
    # break that separated the label from whatever prose came before it.
    # \r? before each \n: a note pasted from somewhere Windows-flavored
    # carries \r\n line endings, and a bare \n+ would silently fail to
    # recognize the label line on one of those (\r is neither [ \t] nor
    # \n, so the match stops dead on it).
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
            # [label](url): the label is exactly what was typed or
            # selected when the link was made, so unlike a bare URL
            # there's no stub-label truncation to apply here. The url
            # is already bounded by the closing paren, so there's no
            # trailing sentence punctuation to strip off it either.
            label = match.group(1)
            url = match.group(2)

            out.append(
                '<a href="%s" target="_blank" rel="noopener" class="note-link">%s</a>'
                % (escape(url), escape(label))
            )
            cursor = match.end()
        elif match.group(3):
            # Stop before trailing punctuation, same reason as the note
            # above ("Reel: https://example.com/x. Press R...")
            url = match.group(3).rstrip(BARE_URL_TRAILING)

            # Show a readable stub rather than a 90 character URL. A
            # short link keeps its whole path; a long one shows just
            # its domain, since a label chopped mid-path with an
            # ellipsis reads as a rendering bug rather than a choice.
            # The href always carries the full URL either way.
            label = url.split("://", 1)[-1]
            if len(label) > 42:
                label = label.split("/", 1)[0].removeprefix("www.")

            out.append(
                '<a href="%s" target="_blank" rel="noopener" class="note-link">%s</a>'
                % (escape(url), escape(label))
            )
            cursor = match.start() + len(url)
        else:
            # A trailing period after a mention is ordinarily sentence
            # punctuation, not part of the handle ("...for sledding.
            # @handle." reads as one credit at the end of a sentence).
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
            # Already [label](url), or an @handle -- leave it exactly
            # as it is. cursor doesn't move, so this span is copied
            # verbatim once a later match (or the final flush below)
            # catches up to it.
            continue

        raw_url = match.group(3)
        url = raw_url.rstrip(BARE_URL_TRAILING)
        if not url:
            continue
        urls.append(url)

        # Look for a "Label: " run on the same line, immediately before
        # this address
        line_start = text.rfind("\n", 0, match.start()) + 1
        label_source = text[line_start:match.start()]
        label_match = LABEL_PATTERN.search(label_source)

        if label_match:
            label_text = label_match.group(1).rstrip()
            replace_start = line_start + label_match.start(1)

            here_match = LABEL_ENDING_IN_HERE.search(label_text)
            if here_match:
                # The label's own trailing "here" becomes the link, so
                # "Instructions here:" doesn't turn into "Instructions
                # here [here](url)"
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

    # Collapse a run of independently-defaulted "Reel [here](url)"
    # segments (and any now-redundant "Reels:" / "Cool videos:" label
    # above them) into one "Reel here and here." -- see _merge_reel_runs
    after = _merge_reel_runs(after)

    # A sentence that ends on the link itself, with nothing after it but
    # whitespace before the note ends or a paragraph breaks, needs a
    # period -- "Reel here" reads as cut off where "Reel here." reads as
    # finished, whether that's the very end of the note or just the end
    # of that paragraph. No count limit, since a note can have more than
    # one such link (one per paragraph) that each need their own period.
    # Runs even on a note with no bare addresses of its own, since an
    # already-written [label](url) link (left untouched above) can be
    # missing its period too -- which is also why `changed` below
    # compares the text itself rather than just checking whether any
    # bare address was found.
    after = TRAILING_LINK_NO_PUNCTUATION.sub(lambda m: m.group(1) + ".", after)

    return after, after != text, urls
