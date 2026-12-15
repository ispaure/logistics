# Reading development

Reading is one feature, `Python/features/reading/`, with a folder per topic:
`epub/` (the EPUB format and the desktop and mobile book readers), `comics/`
(archives, ComicInfo metadata, the comic readers and collection tools), `pdf/`
(the PDF readers, annotation commands and search), `library/` (the shared Books
& Comics index and the Edit Metadata editor), `speech/` (read-aloud),
`desktop/` (the File Browser controller and the settings page) and `mobile/`
(native Android sources). Calibre is the sub-feature `reading.calibre` in
`subfeatures/calibre/`; Reading never imports it.

Notes Library shows PDFs inline through the shared document layer:
`pdf/embedding.py` lends the PDF reader through
`services.documents.embedded_readers` when Reading starts, and Notes Library
shows page images when no reader is lent. Reading may use Notebooks for PDF
annotation copies; Notebooks never imports Reading.

Reading keeps the settings file it had as Books: personal overrides stay in
`configuration/features/books/config.ini` (`feature_registry.settings.KEPT_PERSONAL_NAMES`).
Stored on/off choices for the former `books`, `comics`, `pdf` and `calibre`
features move to `reading` and `reading.calibre` (`RENAMED_FEATURES`,
`reading-bundle-v1`); Reading stays on if any former part was on.

- [EPUB reader and metadata](books.md)
- [Comic reader and archives](comics.md)
- [Comic compression contract](compression.md)
- [PDF reader](pdf.md)
- [Calibre library and export](calibre.md)
