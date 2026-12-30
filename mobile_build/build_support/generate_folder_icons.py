"""Regenerate passive folder indicators from the shared vector source (Pillow).

Run from any directory with the desktop development interpreter. Native mobile
controls and desktop Qt use the vectors directly; these PNGs serve ImageViews.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import argparse
from io import BytesIO
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'Python'))

from services.folders.appearance import FOLDER_FILLS, FOLDER_PATHS, FOLDER_STROKE_WIDTH, TRANSFER_PATHS


def render(name):
    from PIL import Image, ImageDraw

    # Supersample the 24-point drawing, including round joins and caps, then
    # retain a 3x PNG for the native template-image adapters to tint.
    scale = 12
    image = Image.new('RGBA', (24 * scale, 24 * scale))
    draw = ImageDraw.Draw(image)
    paths = TRANSFER_PATHS if name in TRANSFER_PATHS else FOLDER_PATHS
    width = round((1.8 if name in TRANSFER_PATHS else FOLDER_STROKE_WIDTH) * scale)
    radius = width / 2
    for line in paths[name]:
        points = [(x * scale, y * scale) for x, y in line]
        draw.line(points, fill='black', width=width)
        for x, y in points:
            draw.ellipse((x - radius, y - radius, x + radius, y + radius), fill='black')
    for index, contour in enumerate(FOLDER_FILLS.get(name, ())):
        draw.polygon([(x * scale, y * scale) for x, y in contour],
                     fill='black' if index == 0 else (0, 0, 0, 0))
    output = BytesIO()
    image.resize((72, 72), Image.Resampling.LANCZOS).save(output, format='PNG')
    return output.getvalue()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--check', action='store_true', help='Fail if generated indicators are stale.')
    args = parser.parse_args()
    assets = ROOT / 'Python/mobile/ui/assets'
    rendered = {assets / f'{name}.png': render(name) for name in ('folder_locked', 'folder_unlocked', 'storage_drive', 'copy_to', 'upload')}
    stale = [path for path, data in rendered.items() if not path.is_file() or path.read_bytes() != data]
    if args.check:
        if stale:
            parser.exit(1, 'Folder indicators are stale; run mobile_build/build_support/generate_folder_icons.py.\n')
        print('Folder indicators match the shared artwork.')
    else:
        for path in stale:
            path.write_bytes(rendered[path])
        print(f'Updated folder indicators in {assets}')


if __name__ == '__main__':
    main()
