"""The color paper simulation, shared by the raster and web presentation layers."""

from functools import lru_cache

from .profile import PAPER_DEFAULTS, TEXTURE

_BAYER = ((0, 8, 2, 10), (12, 4, 14, 6), (3, 11, 1, 9), (15, 7, 13, 5))
REFRESH_IDLE_MS = 85
REFRESH_COOLDOWN_MS = 480
REFRESH_DURATION_MS = 345
REFRESH_FRAME_MS = 48
REFRESH_STOPS = ((0., .32), (.14, .32), (.28, .12), (.42, .03),
                 (.56, .17), (.70, .08), (.84, .02), (1., 0.))
WEB_INK_CHANGE_THRESHOLD = 24


TEXTURE_SIZE = 8
TEXTURE_DOTS = ((0, 1, 4), (4, 0, 3), (6, 2, 6), (2, 3, 5), (7, 5, 4),
                (1, 6, 3), (4, 6, 5), (5, 4, 4), (2, 7, 4))
IMPRINT_CLEAR_MS = 20_000
IMPRINT_STOPS = ((0., .21), (.004, .21), (.02, .105), (.38, .055), (1., 0.))
IMPRINT_MAX_EDGE = 640
INK_CHANGE_THRESHOLD = 6



def imprint_matrix(dark):
    """Ignore paper and keep only pixels far enough toward the ink tone."""
    weights = (.2126, .7152, .0722)
    if dark:
        return .96, tuple(1.3 * value for value in weights), -.27
    return .08, tuple(-1.3 * value for value in weights), 1.03


def ink_change(before, after):
    """Extract only the pixels that became stronger in the first ink mask."""
    from PIL import ImageChops

    if before.size != after.size:
        return None
    strength = ImageChops.subtract(before.getchannel('A'), after.getchannel('A'))
    result = before.copy()
    result.putalpha(strength.point([max(0, min(255, round((value - INK_CHANGE_THRESHOLD) * 1.18)))
                                    for value in range(256)]))
    return result

def waveform_opacity(stops, fraction):
    """Sample the same progressive ink drive at a desktop animation frame."""
    for (start, ink), (end, next_ink) in zip(stops, stops[1:]):
        if fraction <= end:
            return ink + (next_ink - ink) * (fraction - start) / (end - start)
    return 0.


def stepped_refresh_stops():
    """Hold each pigment drive level between refresh frames."""
    values = []
    previous = REFRESH_STOPS[0][1]
    for offset, opacity in REFRESH_STOPS:
        if offset:
            values.append((offset - .0001, previous))
        values.append((offset, opacity))
        previous = opacity
    return tuple(values)


@lru_cache(maxsize=16)
def texture_png(dark=False, intensity=PAPER_DEFAULTS[TEXTURE]):
    """One small, irregular grain tile for all the window and web presenters."""
    from struct import pack
    from zlib import compress, crc32

    def chunk(kind, data):
        return pack('>I', len(data)) + kind + data + pack('>I', crc32(kind + data))

    tint = (218, 217, 211) if dark else (38, 37, 33)
    rows = [bytearray(1 + 4 * TEXTURE_SIZE) for _ in range(TEXTURE_SIZE)]
    for x, y, opacity in TEXTURE_DOTS:
        start = 1 + 4 * x
        rows[y][start:start + 4] = bytes((*tint, round(opacity * intensity / 24)))
    header = pack('>IIBBBBB', TEXTURE_SIZE, TEXTURE_SIZE, 8, 6, 0, 0, 0)
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', header)
            + chunk(b'IDAT', compress(b''.join(rows))) + chunk(b'IEND', b''))


def notebook_tone(profile):
    """Map an opaque ink composite to the same paper luminance as its surround."""
    from .high_contrast import colors

    def filter_for(dark):
        values = colors(profile, dark)
        paper = bytes.fromhex(values['window'][1:])
        ink = bytes.fromhex(values['text'][1:])
        black, white = (paper, ink) if dark else (ink, paper)
        channels = ''.join(f'<feFunc{channel} type="linear" slope="{(end - start) / 255:.6f}" '
                           f'intercept="{start / 255:.6f}"/>'
                           for channel, start, end in zip('RGB', black, white))
        return (f'<filter id="logistics-notebook-paper-{"dark" if dark else "light"}" '
                'x="0%" y="0%" width="100%" height="100%" color-interpolation-filters="sRGB">'
                f'<feComponentTransfer>{channels}</feComponentTransfer></filter>')

    return filter_for(False) + filter_for(True)


@lru_cache(maxsize=4)
def _thresholds(width, height):
    from PIL import Image
    rows = [
        (bytes(level for level in row) * ((width + 3) // 4))[:width]
        for row in _BAYER
    ]
    tile = b''.join(rows)
    return Image.frombytes('L', (width, height), (tile * ((height + 3) // 4))[:width * height])


def grain(rgb):
    """Keep dark detail while adding stable, spatially ordered color steps."""
    from PIL import Image, ImageChops

    thresholds = _thresholds(*rgb.size)
    channels = []
    for channel, low, high in zip(rgb.split(), (22, 24, 21), (230, 228, 219)):
        stepped = ImageChops.add(channel, thresholds, offset=-8).point(
            [round(low + (high - low) * round(level / 12) / 21) for level in range(256)])
        channels.append(Image.blend(channel, stepped, .78))
    return Image.merge('RGB', channels)


def web_filter():
    """An inline SVG filter. Every page can use it without loading a network asset."""
    return '''<filter id="logistics-paper" x="0%" y="0%" width="100%" height="100%"
        color-interpolation-filters="sRGB">
        <feComponentTransfer result="paper">
          <feFuncR type="table" tableValues=".07 .23 .38 .53 .66 .79 .90"/>
          <feFuncG type="table" tableValues=".08 .24 .39 .52 .65 .78 .89"/>
          <feFuncB type="table" tableValues=".07 .22 .37 .50 .63 .75 .86"/>
        </feComponentTransfer>
        <feTurbulence baseFrequency=".67" numOctaves="1" seed="11" result="grain"/>
        <feDisplacementMap in="paper" in2="grain" scale=".64" xChannelSelector="R" yChannelSelector="G"/>
        </filter>'''
