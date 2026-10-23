# ========================================================================
#   About This File
# ========================================================================

"""
Human-readable labels for the media_kind column.

media_kind is set at import time from the domain in a saved link:
youtube, instagram, tiktok, facebook, or other when the domain matches
none of those. "other" reads fine as a database value but confusing as
a label shown back to you, since every place that lands there was
actually saved from a plain website rather than a social platform.
"""



# ========================================================================
#   Global Variables
# ========================================================================

_LABELS = {
    "other": "website",
}



# ========================================================================
#   Labels
# ========================================================================

def media_label(media_kind: str) -> str:
    """
    Maps a stored media_kind to what should show on screen

    Args:
        media_kind (str): The raw value from the places table

    Returns:
        str: The label to display, or the original value unchanged
    """

    if not media_kind:
        return media_kind

    return _LABELS.get(media_kind, media_kind)