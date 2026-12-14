"""The unlocked connection settings a credential context holds, without importing their owner.

rclone owns desktop connection credentials. A service or feature that only
needs the settings behind a document source's credential context (video
resume keys derive from them) asks ``credentials(context)`` here instead of
importing rclone. rclone provides the lookup when its credential session
module loads, which happens before any credential can be unlocked, so an
absent provider simply means no credentials are loaded.
"""

_lookup = None


def provide(lookup):
    """Register ``lookup(context) -> dict | None``, the credential owner's answer."""
    global _lookup
    _lookup = lookup


def credentials(context):
    """The unlocked settings for ``context``, or None when none are loaded."""
    return _lookup(context) if _lookup is not None else None
