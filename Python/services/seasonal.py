"""Shared local-calendar policy for decorative snow on desktop and mobile."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from datetime import date

_START = (12, 15)
_END = (1, 3)


def snow_enabled(enabled=True, high_contrast=False, today=None):
    today = today or date.today()
    return bool(enabled and not high_contrast and
                ((today.month, today.day) >= _START or (today.month, today.day) < _END))


def next_snow_boundary(today):
    month_day = today.month, today.day
    if month_day >= _START:
        return date(today.year + 1, *_END)
    if month_day < _END:
        return date(today.year, *_END)
    return date(today.year, *_START)
