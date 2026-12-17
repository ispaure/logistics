"""Bounded orientation metadata for accepted still-image documents.

Only the primary TIFF IFD is inspected. Malformed optional metadata does not
make otherwise decodable pixels unavailable; native decoders validate pixels.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"


from commonUtils.formats.image_headers import tiff_values


def _tiff_orientation(data):
    orientation, = tiff_values(data, (274,))
    return orientation if 1 <= orientation <= 8 else 1

def image_orientation(data):
    if data.startswith((b'II*\0', b'MM\0*')):
        return _tiff_orientation(data)
    if data.startswith(b'\xff\xd8'):
        offset = 2
        while offset + 4 <= len(data) and data[offset] == 255:
            while offset < len(data) and data[offset] == 255:
                offset += 1
            if offset >= len(data):
                break
            marker = data[offset]
            offset += 1
            if marker in (0xDA, 0xD9):
                break
            if marker == 1 or 0xD0 <= marker <= 0xD8:
                continue
            size = int.from_bytes(data[offset:offset + 2], 'big')
            if size < 2 or offset + size > len(data):
                break
            payload = data[offset + 2:offset + size]
            if marker == 0xE1 and payload.startswith(b'Exif\0\0'):
                return _tiff_orientation(payload)
            offset += size
    elif data[:4] == b'RIFF' and data[8:12] == b'WEBP':
        offset = 12
        while offset + 8 <= len(data):
            kind = data[offset:offset + 4]
            size = int.from_bytes(data[offset + 4:offset + 8], 'little')
            if offset + 8 + size > len(data):
                break
            if kind == b'EXIF':
                return _tiff_orientation(data[offset + 8:offset + 8 + size])
            offset += 8 + size + (size & 1)
    elif data.startswith(b'\x89PNG\r\n\x1a\n'):
        offset = 8
        while offset + 12 <= len(data):
            size = int.from_bytes(data[offset:offset + 4], 'big')
            if offset + 12 + size > len(data):
                break
            if data[offset + 4:offset + 8] == b'eXIf':
                return _tiff_orientation(data[offset + 8:offset + 8 + size])
            offset += 12 + size
    return 1
