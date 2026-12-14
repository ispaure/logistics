"""Stable contribution API for features that live outside this repository.

Out-of-tree features (linked into ``Python/features``) import
``features.contributions``; in-tree code imports ``feature_registry.contributions``.
Keep this alias so such features keep loading when the registry moves.
"""

from feature_registry.contributions import *  # noqa: F401,F403
