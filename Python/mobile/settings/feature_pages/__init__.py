"""Settings → Features: one page per feature, its switch first, then its settings.

Every feature page is built by ``pages.feature_page``. A feature with its own
device settings has a module here named after the feature (``books.py`` for
Books & Comics, ``images.py`` for Image Tools) with
``settings_controls(app, box)``; ``SETTINGS_MODULES`` lists them. Mobile
features cannot import the mobile app, so their Settings pages live here, in
the host, while their keys stay in the app's preferences.

``sub_features(name)`` lists the parts of a feature that can be turned on or
off on their own: the sub-features shipped in ``features/<feature>/subfeatures/``.
Each gets one switch under "Sub-features"; see ``services.sub_features``.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

# Feature name → module in this package with ``settings_controls(app, box)``.
SETTINGS_MODULES = {
    'notes_library': 'notes_library',
    'notebooks': 'notebooks',
    'books': 'books',
    'pdf': 'pdf',
    'images': 'images',
    'video': 'video',
    'lm': 'lm',
    'rclone': 'rclone',
}


def sub_features(name):
    """The sub-features of a mobile feature, in display order."""
    from services.mobile_features import sub_features as shipped
    return shipped(name)
