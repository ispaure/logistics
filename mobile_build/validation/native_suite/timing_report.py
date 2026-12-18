"""Summarize native section timings from an acceptance report or timing cache."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import argparse
import json
from pathlib import Path


def summarize(report):
    """Return total elapsed time, sections by descending self time, and the timing note."""
    timings = report.get('timings', report.get('summary', report))
    sections = timings['sections']
    return dict(elapsed_s=timings['elapsed_s'],
                sections=sorted(sections, key=lambda row: row['self_s'], reverse=True),
                note=timings['note'])


def main():
    """Print the slowest native sections of a report or timing cache."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('report', type=Path)
    args = parser.parse_args()
    summary = summarize(json.loads(args.report.read_text()))
    print(f"Native suite: {summary['elapsed_s']:.3f}s")
    print('Self seconds | Inclusive seconds | Count | Section / panel')
    for row in summary['sections']:
        label = row['name'] + (' / ' + row['panel'] if row['panel'] else '')
        print(f"{row['self_s']:12.3f} | {row['elapsed_s']:17.3f} | {row['count']:5} | {label}")
    print(summary['note'])


if __name__ == '__main__':
    main()
