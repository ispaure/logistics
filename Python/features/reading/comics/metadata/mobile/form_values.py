"""ComicInfo field values for the mobile editor and sparse patches; validation stays in ComicInfo."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

def values(document):
    return {key: document.info.get_field(key) for key in document.info.FIELDS if key != 'PageCount'}


def patch(initial, edited):
    return {key: value for key, value in edited.items() if key in initial and value != initial[key]}
