"""ComicInfo fields grouped into editor categories, with plain labels for each field."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from .catalog_values import LIST_FIELDS, VALUE_FIELDS
from .comicinfo import ComicInfoXML

CATEGORIES = (
    ('Title & series', ('Title', 'Series', 'Number', 'Count', 'Volume', 'AlternateSeries', 'AlternateNumber',
                        'AlternateCount', 'StoryArc', 'StoryArcNumber', 'SeriesGroup')),
    ('Credits', ('Writer', 'Penciller', 'Inker', 'Colorist', 'Letterer', 'CoverArtist', 'Editor', 'Translator')),
    ('Publication', ('Publisher', 'Imprint', 'Format', 'Year', 'Month', 'Day', 'LanguageISO', 'GTIN', 'Web')),
    ('Story', ('Summary', 'Characters', 'MainCharacterOrTeam', 'Teams', 'Locations')),
    ('Genre & rating', ('Genre', 'Tags', 'AgeRating', 'CommunityRating', 'Manga', 'BlackAndWhite')),
    ('Notes', ('Notes', 'Review', 'ScanInformation')),
)

LABELS = {
    'Count': 'Total issues', 'AlternateSeries': 'Alternate series', 'AlternateNumber': 'Alternate number',
    'AlternateCount': 'Alternate total', 'StoryArc': 'Story arc', 'StoryArcNumber': 'Story arc number',
    'SeriesGroup': 'Series group', 'CoverArtist': 'Cover artist', 'LanguageISO': 'Language', 'GTIN': 'Barcode (GTIN)',
    'Web': 'Web page', 'MainCharacterOrTeam': 'Main character or team', 'AgeRating': 'Age rating',
    'CommunityRating': 'Community rating', 'BlackAndWhite': 'Black and white', 'ScanInformation': 'Scan information',
}

MULTILINE_FIELDS = frozenset(('Summary', 'Notes', 'Review'))
CHOICE_FIELDS = ComicInfoXML.ENUMS
FORMATS = ('TPB', 'HC', 'Single Issue', 'Web', 'Digital')
LANGUAGES = (('English', 'en'), ('French', 'fr'), ('Japanese', 'ja'), ('Spanish', 'es'), ('German', 'de'),
             ('Italian', 'it'), ('Chinese', 'zh'), ('Korean', 'ko'), ('Portuguese', 'pt'))
CHOICE_LABELS = {'YesAndRightToLeft': 'Yes (right to left)'}


def label(field):
    return LABELS.get(field, field)


def kind(field):
    """How a field is edited: 'list', 'value', 'choice', 'language', 'text' or 'multiline'."""
    if field in LIST_FIELDS:
        return 'list'
    if field in CHOICE_FIELDS:
        return 'choice'
    if field == 'LanguageISO':
        return 'language'
    if field in VALUE_FIELDS:
        return 'value'
    return 'multiline' if field in MULTILINE_FIELDS else 'text'


def categories(fields):
    """(title, fields) for every field present; fields no category names go last, under Other."""
    present = list(fields)
    placed = {field for _, group in CATEGORIES for field in group}
    result = [(title, tuple(field for field in group if field in present)) for title, group in CATEGORIES]
    other = tuple(field for field in present if field not in placed)
    if other:
        result.append(('Other', other))
    return [(title, group) for title, group in result if group]


def merged_suggestions(library, snapshots):
    """Library suggestions plus the values of the comics being edited, sorted like the library's."""
    from features.reading.comics.collection import suggestions
    own = suggestions(snapshots)
    result = {}
    for field in set(library or {}) | set(own):
        items = dict.fromkeys([*(library or {}).get(field, ()), *own.get(field, ())])
        result[field] = sorted(items, key=lambda text: (text.casefold(), text))[:1000]
    return result
