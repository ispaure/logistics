"""What the PDF Reader feature declares to the app, with the callbacks it binds."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

def launch(parent):
    from ui_toolkit.qt.documents.opening.readers import choose_reader_document
    return choose_reader_document(parent, 'pdf')


def activate(context):
    from .reader.desktop.window import open_pdf
    return open_pdf(context.path)


def declare():
    from commonUtils.ui.features import FileType, BrowserExtension, FileActivation
    from feature_registry.contributions import Feature, DocumentLauncherContribution
    return Feature(id='pdf', label='PDF Reader',
        file_types=[FileType('features.pdf.reader.file_type:PDFFile', extensions=('pdf',))],
        browser=BrowserExtension(activation=[FileActivation('features.pdf.reader.file_type:PDFFile', activate)]),
        document_launchers=[DocumentLauncherContribution('pdf', 'PDF Reader', launch, 'book', 45,
            description='Read PDF documents, jump to pages, and swipe vertically.')])
