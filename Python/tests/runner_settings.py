"""Logistics runner policy; shared mechanism defaults live in commonUtils."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

ISOLATED_FILE_TIMEOUT = 300
# Files that run a deliberate workload twice (native and offscreen Qt) and so
# need more than one ordinary file's time on a 3-core hosted runner.
FILE_TIMEOUTS = {
    'Python/features/ide/tests/desktop/test_ide_search_load.py': 780,
}
PROGRESS_INTERVAL = 60
