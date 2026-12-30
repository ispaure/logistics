"""Small bundled line icons; decoded by native Toga images, with no runtime imaging dependency.

The PNG artwork lives in mobile/ui/assets/. Native adapters receive base64 text, so
ICONS keeps that form. Generated files (do not edit their bitmaps by hand):

- nav_*.png come from desktop.shell.sidebar.DestinationIcon through
  mobile_build/build_support/generate_navigation_icons.py.
- Folder locks, storage_drive, copy_to and upload come from services/folders/appearance.py through
  mobile_build/build_support/generate_folder_icons.py.
- breadcrumb_chevron.png is rendered from commonUtils' File Browser BreadcrumbSeparator.
- storage_remote/storage_local.png are passive browser indicators rendered from
  control_icons.ICONS on its 24-point grid.
"""
from base64 import b64decode, b64encode
from functools import lru_cache
from pathlib import Path
import toga
from services.documents.entry_icons import ENTRY_ICONS

ASSETS = Path(__file__).with_name('assets')
BUNDLED = (
    'breadcrumb_chevron', 'nav_notebooks', 'nav_settings', 'nav_chat', 'nav_documents', 'nav_files',
    'storage_drive', 'copy_to', 'upload',
    'nav_home', 'storage_remote', 'storage_local', 'folder_locked', 'folder_unlocked', 'archives',
    'comic', 'epub', 'text', 'folder_hub', 'books', 'chat', 'markdown',
)

ICONS = {
    **ENTRY_ICONS,
    **{name: b64encode((ASSETS / f'{name}.png').read_bytes()).decode('ascii') for name in BUNDLED},
}


@lru_cache(maxsize=12)
def icon(name):
    return toga.Image(src=b64decode(ICONS.get(name, ICONS["documents"])))
