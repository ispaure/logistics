"""Independent mobile document host; importing its core never loads a UI."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

# Services reach mobile-only objects through services.mobile_host, never by
# importing this package; provide them whenever the package loads.
from .app.composition.service_hooks import install_service_hooks  # noqa: E402

install_service_hooks()
