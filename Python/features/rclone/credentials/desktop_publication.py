"""Desktop credential publication; no dialogs, extracted TXT files or network I/O."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
from threading import RLock
from . import application_session as session
from ..composition.service import CredentialGrant
from commonUtils.runtime.operations import check_cancelled
from .loading import CredentialStage, CredentialResult


def _config_revision(path):
    """Missing files have a stable sentinel; other storage errors stay visible."""
    try:
        info = path.stat()
    except FileNotFoundError:
        return None
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns


def _saved_config(path):
    return path.with_suffix('.conf') if path.suffix == '.session' else path


@dataclass(frozen=True)
class DesktopCredentialLoad:
    package: Path
    config: Path
    remember: bool = False
    crypt_remote: str | None = None

    def __post_init__(self):
        object.__setattr__(self, 'package', Path(self.package))
        object.__setattr__(self, 'config', Path(self.config))
        if type(self.remember) is not bool or self.config.suffix != ('.conf' if self.remember else '.session'):
            raise ValueError('Choose an explicit saved config or credential session.')


class DesktopCredentials:
    lock_scope = 'package'
    # Shared across service instances and windows, like the session registry.
    _saved_lock = RLock()
    _saved_generations: dict[Path, int] = {}

    def capture(self, key):
        key = Path(key)
        if key.suffix == '.session' or session.names(key) is not None:
            return CredentialGrant(key, session.revocation_check(key))
        try:
            original = _config_revision(key)
        except OSError:
            original = None
        if original is None:
            raise ValueError('This saved credential config is unavailable.')
        saved = key.absolute()
        with self._saved_lock:
            generation = self._saved_generations.setdefault(saved, 0)
        def revoked():
            try:
                current = _config_revision(key)
            except OSError:
                return True
            with self._saved_lock:
                return self._saved_generations.get(saved) != generation or current != original
        return CredentialGrant(key, revoked)

    def lock(self, key=None):
        with self._saved_lock:
            paths = [Path(key)] if key is not None else list(set(session.paths()) | set(self._saved_generations))
            for path in paths:
                saved = _saved_config(path).absolute()
                self._saved_generations[saved] = self._saved_generations.get(saved, 0) + 1
        # Attempt every revocation even if a view's cleanup callback fails.
        failure = None
        for path in paths:
            from ..remote.resources import invalidate_config
            # Saved config bytes are retained; existing views must still
            # retire. Explicitly reopening a saved config creates new access.
            for revoke in (lambda: session.forget(path),
                           lambda: invalidate_config(_saved_config(path))):
                try:
                    revoke()
                except Exception as error:
                    failure = failure or error
        if failure is not None:
            raise failure

    def retain(self, request):
        raise TypeError('Desktop retention is selected when loading a ZIP into a saved config.')

    def forget(self, key=None):
        from ..config.rclone_conf import get_all_conf_paths
        paths = [Path(key)] if key is not None else get_all_conf_paths()
        removed, failure = [], None
        for path in paths:
            if path.suffix.casefold() not in {'.conf', '.session'}:
                raise ValueError('Choose a saved config or credential session; original ZIPs are kept.')
        for path in paths:
            from ..remote import desktop_catalog
            existed = path.is_file() or session.names(path) is not None or (
                path.suffix == '.session' and desktop_catalog.read(path) is not None)
            try:
                self.lock(path)
            except Exception as error:
                failure = failure or error
            try:
                path.unlink(missing_ok=True)
                if path.suffix == '.session':
                    desktop_catalog.forget(path)
                session.forget_package_path(path)
                if existed:
                    removed.append(path)
            except Exception as error:
                failure = failure or error
        if failure is not None:
            raise failure
        return removed

    def prepare(self, request, password):
        from ..smb import desktop_servers as desktop_smb
        if isinstance(request, desktop_smb.DesktopSMBLoad):
            return desktop_smb.prepare(request, password)
        if not isinstance(request, DesktopCredentialLoad):
            raise TypeError('Choose a desktop credential package.')
        existing = session.names(request.config) is not None
        revoked = session.revocation_check(request.config)
        original = _config_revision(request.config) if request.remember else None
        package_revision = _config_revision(request.package)
        with request.package.open('rb') as stream:
            package_bytes = stream.read(1024 * 1024 + 1)
        if len(package_bytes) > 1024 * 1024:
            raise ValueError('Credential ZIPs are limited to 1 MiB.')
        package_identity = sha256(package_bytes).hexdigest()
        def valid():
            return (_config_revision(request.package) == package_revision and
                    (_config_revision(request.config) == original if request.remember else
                     not revoked() if existing else session.names(request.config) is None))
        values = session.read_package(request.package, password)
        def close():
            for settings in values.values():
                settings.clear()
            values.clear()
        try:
            if request.crypt_remote is not None:
                from ..localcrypt.mapping import backing_target
                backing_target(values, request.crypt_remote)
                if 'password' not in values[request.crypt_remote]:
                    raise ValueError('The credential ZIP is missing its crypt password setting.')
            names = tuple(sorted(values))
            def publish(context):
                if request.remember:
                    from commonUtils.persistence import atomic_write_bytes
                    content = '\n\n'.join('[' + name + ']\n' + '\n'.join(
                        f'{key} = {value}' for key, value in settings.items())
                        for name, settings in values.items()) + '\n'
                    request.config.parent.mkdir(parents=True, exist_ok=True)
                    def validate():
                        check_cancelled(context.cancelled)
                        if not context.valid() or not valid():
                            raise ValueError('Credentials changed while loading. Try again.')
                    atomic_write_bytes(request.config, content.encode('utf-8'), validate=validate)
                    from ..remote.resources import invalidate_config
                    invalidate_config(request.config)
                else:
                    from ..remote import desktop_catalog
                    state_identity, authorities = desktop_catalog.remember(
                        request.config, request.package, names, state_identity=package_identity,
                        legacy_authority=sha256(json.dumps(values, sort_keys=True).encode()).hexdigest())
                    session.remember(request.config, {name: dict(settings) for name, settings in values.items()},
                                     package_path=request.package, state_password=password,
                                     state_identity=state_identity, state_authorities=authorities)
                return CredentialResult(request.config, names, request.remember)
            return CredentialStage(publish, valid, close)
        except BaseException:
            close()
            raise

    def restore(self, *, create=False):
        raise TypeError('Desktop credentials are opened from an explicit config or ZIP.')


class SessionResumeProof:
    """Bounded, memory-only resume proof tied to the exact credential package."""
    def __init__(self, package):
        from hashlib import sha256
        from zipfile import ZipFile
        from services.session_auth import ResumePassword
        self.package = package
        self.digest = None
        if package is not None and package.stat().st_size <= 1024 * 1024:
            with ZipFile(package) as archive:
                if any(info.flag_bits & 1 for info in archive.infolist()):
                    self.digest = sha256(package.read_bytes()).digest()
        self.password_gate = ResumePassword() if self.digest is None else None

    def verify(self, secret):
        from hashlib import sha256
        values = None
        try:
            if self.password_gate is not None:
                return (self.password_gate.configure(secret) if self.password_gate.proof is None
                        else self.password_gate.verify(secret))
            if self.package.stat().st_size > 1024 * 1024 or sha256(self.package.read_bytes()).digest() != self.digest:
                return False
            values = session.read_package(self.package, secret)
            return True
        except (OSError, ValueError, RuntimeError):
            return False
        finally:
            if values is not None:
                for settings in values.values():
                    settings.clear()
                values.clear()


def session_package(key):
    return session.package_path(key)
