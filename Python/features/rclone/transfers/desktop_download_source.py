"""Version-bound sources for the desktop selected-file transfer worker."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

from contextlib import ExitStack, contextmanager
from http.client import IncompleteRead
import json
from pathlib import Path
import re
from socket import EAI_AGAIN, gaierror
from ssl import SSLEOFError
from time import monotonic, sleep
from types import SimpleNamespace
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlsplit
from urllib.request import Request, urlopen

from features.rclone.localcrypt.storage_locations import application_root
from features.rclone.credentials import application_session as session
from features.rclone.remote.failures import RemoteCommandError
from services.documents.credential_state import credential_authority
from services.location_cache.sealing import keeping_for, session_only
from .desktop_download_stream import DownloadInterrupted, open_rclone_stream
from .download_recovery import DownloadQueue, RestartRequired


RETRY_DELAYS = (1, 2, 4, 8, 15, 30, 60)


def retry_download(work, check, retrying, offset, total):
    for attempt, delay in enumerate((*RETRY_DELAYS, None), 1):
        check()
        try:
            return work()
        except (TimeoutError, ConnectionError, IncompleteRead, SSLEOFError, RemoteCommandError) as error:
            if isinstance(error, RemoteCommandError) and not error.retryable:
                raise
            if delay is None:
                raise OSError('The connection kept failing. Resume this download from its saved progress.') from None
            retrying(offset, total, attempt, delay)
            deadline = monotonic() + delay
            while (remaining := deadline - monotonic()) > 0:
                check()
                sleep(min(.1, remaining))


def _file_command(provider, operation, path, *flags, **options):
    """``operation`` on one file, named on rclone's standard input where the provider can."""
    run = getattr(provider, 'file_command', None) or provider.command
    return run(operation, path, *flags, **options)


def desktop_queue(provider):
    provider.check()
    authority = [str(provider.config_path), provider.remote, credential_authority(provider)]
    if session_only(provider):
        try:
            cipher = keeping_for(provider, required=True).cipher
        except PermissionError:
            raise RestartRequired('This session has no password-bound transfer record. Download from byte zero?') from None
        authority.append(cipher.identity)
    else:
        from services.documents.video_state import DesktopCipher
        saved = DesktopCipher(SimpleNamespace(provider=provider))
        class SavedCipher:
            def transform(self, data, decode=False):
                return saved.transform(data, 'Logistics download queue v1', decode)
        cipher = SavedCipher()
    return DownloadQueue(application_root(), authority, provider.check, cipher)


class HttpRanges:
    """Require a strong entity tag, conditional GET and the exact requested interval."""
    def __init__(self, url, check):
        self.url, self.check = url, check

    def request(self, method, headers):
        self.check()
        request = Request(self.url, headers={'Accept-Encoding': 'identity', **headers}, method=method)
        try:
            return urlopen(request, timeout=30)
        except HTTPError as error:
            error.close()
            if method == 'HEAD' and error.code in (405, 501):
                raise RestartRequired('The server cannot verify the source version. Download from byte zero?') from None
            if error.code in (412, 416):
                raise ValueError('The server file changed. Inspect the interrupted download.') from None
            if error.code in (408, 429, 500, 502, 503, 504):
                raise DownloadInterrupted(f'The download server returned HTTP {error.code}.') from None
            raise OSError(f'The download server returned HTTP {error.code}.') from None
        except URLError as error:
            reason = error.reason
            if (isinstance(reason, (TimeoutError, ConnectionError, SSLEOFError))
                    or isinstance(reason, gaierror) and reason.errno == EAI_AGAIN):
                raise DownloadInterrupted('The connection to the download server was interrupted.') from None
            raise OSError('Could not connect to the download server. Check the connection settings.') from None

    def stat(self):
        with self.request('HEAD', {}) as reply:
            tag = reply.headers.get('ETag', '')
            length = reply.headers.get('Content-Length', '')
            if (not re.fullmatch(r'"[^"\s]*"', tag) or not length.isdecimal()
                    or reply.headers.get('Accept-Ranges', '').lower() != 'bytes'
                    or reply.headers.get('Content-Encoding', 'identity') != 'identity'):
                raise RestartRequired('The server did not confirm a stable version and byte ranges. Download from byte zero?')
            return dict(size=int(length), version=[reply.geturl(), tag], encoded=False)

    @contextmanager
    def stream(self, version, offset, count, check):
        end = offset + count - 1
        url, tag = version['version']
        with self.request('GET', {'Range': f'bytes={offset}-{end}', 'If-Match': tag}) as reply:
            if (reply.status != 206 or reply.geturl() != url or reply.headers.get('ETag') != tag
                    or reply.headers.get('Content-Range') != f"bytes {offset}-{end}/{version['size']}"
                    or reply.headers.get('Content-Length', str(count)) != str(count)
                    or reply.headers.get('Content-Encoding', 'identity') != 'identity'):
                raise RestartRequired('The server did not honor the verified byte range. Download from byte zero?')
            yield HttpDownloadStream(reply, check)

    def read(self, version, offset, count):
        with self.stream(version, offset, count, self.check) as stream:
            data = stream.read(count)
            stream.finish()
            return data


class HttpDownloadStream:
    def __init__(self, reply, check):
        self.reply, self.check = reply, check

    def read(self, count):
        data = bytearray()
        while len(data) < count:
            self.check()
            block = self.reply.read1(min(256 * 1024, count - len(data)))
            if not block:
                raise DownloadInterrupted('The remote connection ended before the requested bytes arrived.')
            data.extend(block)
        return data

    def finish(self):
        self.check()
        if self.reply.read1(1):
            raise RestartRequired('The server returned more than the requested range. Download from byte zero?')


class DesktopRanges:
    def __init__(self, provider, path, *, retrying=lambda *_: None, selection_check=None):
        self.provider, self.path = provider, path
        self.retrying = retrying
        self.selection_check = selection_check
        self.values = session.credentials(provider.context)
        self.options = self.values[provider.remote]
        self.raw_local = None
        self.http = None
        self.backing = None
        self.crypt = self.options['type'] == 'crypt'
        options = self.options
        if self.crypt:
            from features.rclone.localcrypt.transport import CryptCommand
            commands = CryptCommand(provider.binary, provider.context, provider._cancellation,
                provider.check, closed=lambda: provider.closed, remote=provider.remote)
            path = commands.encode(path)
            backing = options['remote']
            if Path(backing).is_absolute():
                self.raw_local = Path(backing) / path
            else:
                remote, _, prefix = backing.partition(':')
                options = self.values.get(remote, {})
                path = '/'.join(p for p in (prefix.rstrip('/'), path) if p)
                if options.get('type') == 'local' and Path(path).is_absolute():
                    self.raw_local = Path(path)
                elif options.get('type') in ('s3', 'drive', 'onedrive', 'dropbox', 'smb', 'webdav'):
                    self.backing = (CryptCommand(provider.binary, provider.context, provider._cancellation,
                        provider.check, closed=lambda: provider.closed, remote=remote), path)
        if options.get('type') == 'alias' and Path(options['remote']).is_absolute():
            self.raw_local = Path(options['remote']) / path
        if options.get('type') == 'http' and set(options) == {'type', 'url'} and not self.crypt:
            url = urlsplit(options['url'])
            if url.scheme in ('https', 'http') and url.netloc and not (url.username or url.query or url.fragment):
                self.http = HttpRanges(options['url'].rstrip('/') + '/' + quote(path), provider.check)
        self.chunk_size = 16 * 1024 * 1024
        self.cloud_hash = not self.crypt and options.get('type') in ('s3', 'drive', 'onedrive', 'webdav')

    def stat(self):
        if self.http:
            return self.http.stat()
        if self.raw_local is not None:
            info = self.raw_local.stat()
            size = self.provider.entry(self.path)['size'] if self.crypt else info.st_size
            return dict(size=size, encoded=False, version=[info.st_dev, info.st_ino,
                        info.st_size, info.st_mtime_ns, info.st_ctime_ns])
        if self.backing:
            backing, raw_path = self.backing
            header = _file_command(backing, 'cat', raw_path, '--offset', '0', '--count', '32', limit=32)
            if len(header) != 32 or not header.startswith(b'RCLONE\x00\x00'):
                raise ValueError('Invalid encrypted source header.')
            row = self.provider.entry(self.path)
            return dict(size=row['size'], encoded=False, version=[header.hex(), row['modified']])
        if self.cloud_hash:
            if hasattr(self.provider, 'file_command'):
                rows = json.loads(self.provider.file_command('lsjson', self.path, '--hash', '--no-mimetype', missing=True))
                if not rows:
                    raise FileNotFoundError('The remote file was not found.')
                row = rows[0]
            else:
                row = json.loads(self.provider.command('lsjson', self.path, '--stat', '--hash', '--no-mimetype'))
            hashes = {key.lower(): value for key, value in (row.get('Hashes') or {}).items()}
            for algorithm, digits in (('sha256', 64), ('sha1', 40), ('md5', 32)):
                checksum = hashes.get(algorithm, '')
                if re.fullmatch('[0-9a-fA-F]{%d}' % digits, checksum) and row['Size'] >= 0:
                    return dict(size=row['Size'], encoded=False, version=row.get('ID'),
                                algorithm=algorithm, checksum=checksum.lower())
        raise RestartRequired('This source has no supported version and byte-range combination. Download from byte zero?')

    def download_stat(self, check, offset, total):
        def describe():
            if self.selection_check is not None:
                self.selection_check()
            return self.stat()

        return retry_download(describe, check, self.retrying, offset, total)

    @contextmanager
    def download_reader(self, version, check):
        with ExitStack() as connection:
            stream = None
            first = True

            def read(_version, offset, count):
                def receive():
                    nonlocal stream, first
                    try:
                        if stream is None:
                            if (offset or not first) and self.stat() != version:
                                raise ValueError('The source version changed. Inspect the interrupted download.')
                            first = False
                            remaining = version['size'] - offset
                            opener = (self.http.stream(version, offset, remaining, check) if self.http else
                                      open_rclone_stream(self.provider, self.path, offset, remaining, check))
                            stream = connection.enter_context(opener)
                        data = stream.read(count)
                        if offset + count == version['size']:
                            stream.finish()
                        return data
                    except BaseException:
                        connection.close()
                        stream = None
                        raise

                return retry_download(receive, check, self.retrying, offset, version['size'])

            yield read

    def playback_range(self, version, offset, count):
        if self.stat() != version:
            raise ValueError('The source changed before the playback range.')
        data = self.read(version, offset, count)
        if self.stat() != version:
            raise ValueError('The source changed during the playback range.')
        return data

    def read(self, version, offset, count):
        if self.http:
            return self.http.read(version, offset, count)
        self.provider.check()
        if (self.raw_local is not None or self.backing) and self.stat() != version:
            raise ValueError('The source changed. Inspect the interrupted download.')
        return _file_command(self.provider, 'cat', self.path, '--offset', str(offset), '--count', str(count), limit=count)
