"""Saved reMarkable connection settings and root passwords, and their sealing.

The host's ``mobile.settings.remarkable_credentials`` keeps the sealed file and obtains the
256-bit key from the device key store (iOS Keychain or Android Keystore).
The file uses encrypt-then-MAC with HMAC-SHA256 as both the keystream PRF and
the authenticator, so no third-party cryptography package is required.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import base64
from dataclasses import dataclass, field, replace
import hashlib
import hmac
import json
import re
import secrets

DEFAULT_HOST = '10.11.99.1'
DEFAULT_PORT = '22'
MAX_TABLETS = 16
MAX_FILE = 64 * 1024
_CONTEXT = b'Logistics tablet credentials v1'
FINGERPRINT = re.compile(r'SHA256:[A-Za-z0-9+/]{43}')


@dataclass(frozen=True)
class SavedTablet:
    label: str
    password: str = field(repr=False)
    fingerprint: str = ''  # Empty until the tablet is verified from Settings.


ENDPOINT_DEFAULTS = {'host': DEFAULT_HOST, 'port': DEFAULT_PORT}


@dataclass(frozen=True)
class TabletSettings:
    host: str = DEFAULT_HOST
    port: str = DEFAULT_PORT
    tablets: tuple = ()
    # The connection fields the person saved, even at their USB default. The
    # others follow the default, and Settings shows no reset (↶) for them.
    chosen: frozenset = frozenset()

    def validate(self):
        from .tablet import tablet_endpoint
        tablet_endpoint(self.host, self.port)
        if not set(self.chosen) <= set(ENDPOINT_DEFAULTS):
            raise ValueError('Saved tablet settings are unreadable. Forget them in Settings → reMarkable.')
        if len(self.tablets) > MAX_TABLETS:
            raise ValueError(f'Save up to {MAX_TABLETS} tablets.')
        labels = set()
        for tablet in self.tablets:
            label = tablet.label.strip()
            if not 0 < len(label) <= 80 or any(c in label for c in '\r\n\x00'):
                raise ValueError('Name each tablet with up to 80 characters.')
            if label.casefold() in labels:
                raise ValueError('Each saved tablet needs a different name.')
            labels.add(label.casefold())
            if not 0 < len(tablet.password) <= 256 or any(c in tablet.password for c in '\r\n\x00'):
                raise ValueError('Enter the root password shown on the tablet.')
            if tablet.fingerprint and not FINGERPRINT.fullmatch(tablet.fingerprint):
                raise ValueError('Invalid saved tablet fingerprint.')
        return self

    def with_tablet(self, tablet, *, previous=None):
        tablets = [item for item in self.tablets if item.label != (previous or tablet.label)]
        tablets.append(tablet)
        return replace(self, tablets=tuple(sorted(tablets, key=lambda item: item.label.casefold()))).validate()

    def without(self, label):
        return replace(self, tablets=tuple(item for item in self.tablets if item.label != label))

    def candidates(self, fingerprint):
        """Saved tablets that already proved this host key, in name order."""
        return [item for item in self.tablets if item.fingerprint == fingerprint]


def _keystream(key, nonce, length):
    blocks = []
    for counter in range((length + 31) // 32):
        blocks.append(hmac.new(key, nonce + counter.to_bytes(8, 'big'), hashlib.sha256).digest())
    return b''.join(blocks)[:length]


def _subkeys(key):
    if not isinstance(key, bytes) or len(key) != 32:
        raise ValueError('The device encryption key is unavailable.')
    return (hmac.new(key, _CONTEXT + b' encrypt', hashlib.sha256).digest(),
            hmac.new(key, _CONTEXT + b' authenticate', hashlib.sha256).digest())


def seal(key, plaintext):
    encrypt, authenticate = _subkeys(key)
    nonce = secrets.token_bytes(16)
    data = bytes(a ^ b for a, b in zip(plaintext, _keystream(encrypt, nonce, len(plaintext))))
    tag = hmac.new(authenticate, _CONTEXT + nonce + data, hashlib.sha256).digest()
    return json.dumps({'schema': 1, 'nonce': base64.b64encode(nonce).decode(),
                       'data': base64.b64encode(data).decode(), 'tag': base64.b64encode(tag).decode()}).encode()


def open_sealed(key, sealed):
    encrypt, authenticate = _subkeys(key)
    try:
        record = json.loads(sealed)
        if not isinstance(record, dict) or record.get('schema') != 1:
            raise ValueError
        nonce, data, tag = (base64.b64decode(record[name], validate=True) for name in ('nonce', 'data', 'tag'))
    except (ValueError, KeyError, TypeError) as error:
        raise ValueError('Saved tablet settings are unreadable. Forget them in Settings → reMarkable.') from error
    expected = hmac.new(authenticate, _CONTEXT + nonce + data, hashlib.sha256).digest()
    if len(nonce) != 16 or not hmac.compare_digest(expected, tag):
        raise ValueError('Saved tablet settings failed their integrity check. Forget them in Settings → reMarkable.')
    return bytes(a ^ b for a, b in zip(data, _keystream(encrypt, nonce, len(data))))


def encode(settings):
    settings.validate()
    return json.dumps({'host': settings.host, 'port': settings.port, 'tablets': [
        {'label': item.label, 'password': item.password, 'fingerprint': item.fingerprint}
        for item in settings.tablets], 'chosen': sorted(settings.chosen)}).encode()


def decode(data):
    try:
        values = json.loads(data)
        host, port = str(values['host']), str(values['port'])
        chosen = values.get('chosen')
        if chosen is None:
            # Written before the saved fields were recorded: a value other
            # than the USB default can only have been saved by the person.
            chosen = [name for name, value in (('host', host), ('port', port)) if value != ENDPOINT_DEFAULTS[name]]
        settings = TabletSettings(host, port, tuple(
            SavedTablet(str(item['label']), str(item['password']), str(item.get('fingerprint', '')))
            for item in values['tablets']), frozenset(str(name) for name in chosen))
    except (ValueError, KeyError, TypeError) as error:
        raise ValueError('Saved tablet settings are unreadable. Forget them in Settings → reMarkable.') from error
    return settings.validate()
