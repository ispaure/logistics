"""Build a QA app around one focused native probe and run it on an owned disposable device.

``probes`` catalogues every probe's QA bundle, entry point and result file;
``payload`` stages the Python app and probe fixtures; ``ios`` and ``android``
build or reuse the QA shell, lease a device, answer the probe's file requests
and always remove what they created. ``cli`` is the command-line front end:
``python -m mobile_build.validation.probe_runner ios --probe storage --output DIR``.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from pathlib import Path

# The checkout this package was loaded from. A probe runner loaded from a
# materialized revision (see ``frozen``) uses that revision's templates.
REPO = Path(__file__).resolve().parents[3]


def source_files():
    """Repository-relative paths of this package's modules, for source provenance receipts."""
    package = Path(__file__).resolve().parent
    return tuple(sorted(str(path.relative_to(REPO)).replace('\\', '/') for path in package.glob('*.py')))
