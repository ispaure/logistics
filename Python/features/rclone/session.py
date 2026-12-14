"""Application-lifetime credential access and bounded ZIP decoding."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from configparser import ConfigParser
import io
import os
from pathlib import Path
import re

from .credential_sessions import CredentialSessions

# rclone compares Go's Windows null-device spelling case-sensitively.
NULL_CONFIG = 'NUL' if os.name == 'nt' else os.devnull

# All application providers share this registry; isolated registries are available
# for tests or independent hosts without changing process credentials.
registry = CredentialSessions()
on_forget = registry.on_forget
remember = registry.remember
names = registry.names
paths = registry.paths
forget = registry.forget
forget_package_path = registry.forget_package_path
revocation_check = registry.revocation_check
launch = registry.launch
credentials = registry.credentials


def _provide_connection_credentials():
    from services.connection_credentials import provide
    # Look the name up per call so patches of this module's ``credentials`` apply.
    provide(lambda context: credentials(context))


_provide_connection_credentials()


def package_path(config_path):
    package = registry.package_path(config_path)
    if package is not None:
        return package
    from .desktop_catalog import read
    record = read(config_path) if Path(config_path).suffix == '.session' else None
    return record[0] if record is not None else None


def read_package(path, password):
    from commonUtils.archives.zip_access import open_archive, validate_members
    pending = {}
    total = 0
    path = Path(path)
    if path.stat().st_size > 1024 * 1024:
        raise ValueError('Credential ZIPs are limited to 1 MiB.')
    with open_archive(path, password=password) as archive:
        validate_members(archive)
        if not 0 < len(archive.infolist()) <= 64:
            raise ValueError('Credential ZIPs require 1–64 entries.')
        for member in archive.infolist():
            if member.is_dir():
                continue
            if not member.flag_bits & 1:
                raise ValueError('Every credential TXT entry must be password-protected.')
            if Path(member.filename).suffix.lower() != '.txt' or member.file_size > 256 * 1024:
                raise ValueError('Credential ZIPs must contain small TXT files.')
            with archive.open(member) as stream:
                data = stream.read(256 * 1024 + 1)
            total += len(data)
            if len(data) > 256 * 1024 or total > 1024 * 1024:
                raise ValueError('Credential ZIP exceeds its expanded size limit.')
            parser = ConfigParser(interpolation=None)
            parser.read_file(io.StringIO(data.decode('utf-8-sig')))
            if parser.defaults() or len(parser.sections()) != 1:
                raise ValueError('Each TXT file must define one remote.')
            name = parser.sections()[0]
            values = dict(parser[name])
            if name in pending or not values.get('type') or any(not re.fullmatch(r'[a-zA-Z0-9_]+', key) for key in values):
                raise ValueError('Invalid or duplicate remote settings.')
            if any('\n' in value or '\r' in value or '\x00' in value for value in values.values()):
                raise ValueError('Invalid remote setting.')
            pending[name] = values
    if not pending:
        raise ValueError('No credential TXT files found.')
    return pending
