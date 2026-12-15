"""Reading: EPUB books (epub), comics (comics) and PDFs (pdf), the shared Books & Comics library with Edit Metadata (library), read-aloud (speech) and the optional Calibre sub-feature."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

FEATURE_DESCRIPTION = 'Read EPUB books, comics and PDFs, edit metadata and manage comic libraries.'


def register():
    """Return this feature's unified declaration."""
    from .declaration import declare
    return declare()
