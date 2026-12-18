"""Keep the latest two bounded log segments from a long-running native probe."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import argparse
from pathlib import Path
import sys

DEFAULT_SEGMENT_LIMIT = 13_107_200
READ_CHUNK = 64 * 1024


def capture_bounded_segments(source, destination, limit):
    """Copy source into destination, rotating to a single .previous segment every limit bytes."""
    if limit <= 0:
        raise ValueError('Log segment limit must be positive.')
    destination = Path(destination)
    previous = destination.with_name(destination.stem + '.previous' + destination.suffix)
    previous.unlink(missing_ok=True)
    written = 0
    stream = destination.open('wb', buffering=0)
    try:
        while chunk := source.read1(min(limit, READ_CHUNK)):
            while chunk:
                if written == limit:
                    stream.close()
                    destination.replace(previous)
                    stream = destination.open('wb', buffering=0)
                    written = 0
                part, chunk = chunk[:limit - written], chunk[limit - written:]
                stream.write(part)
                written += len(part)
    finally:
        stream.close()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('destination', type=Path)
    parser.add_argument('--limit', type=int, default=DEFAULT_SEGMENT_LIMIT)
    args = parser.parse_args()
    capture_bounded_segments(sys.stdin.buffer, args.destination, args.limit)
