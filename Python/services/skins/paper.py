"""The color paper simulation, shared by the raster and web presentation layers."""

from functools import lru_cache


_BAYER = ((0, 8, 2, 10), (12, 4, 14, 6), (3, 11, 1, 9), (15, 7, 13, 5))
REFRESH_IDLE_MS = 85
REFRESH_COOLDOWN_MS = 480
REFRESH_DURATION_MS = 155
REFRESH_INK = '#252925'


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
