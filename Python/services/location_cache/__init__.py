"""Everything Logistics keeps per location, owned by one manager with pluggable stores.

See ``docs/development/architecture/configuration-and-data.md``.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from .manager import LocationCache
from .store import DESKTOP, MOBILE, Store, register, stores

__all__ = ['DESKTOP', 'MOBILE', 'LocationCache', 'Store', 'register', 'stores']
