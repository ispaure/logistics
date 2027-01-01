"""rclone's error output as fixed text: desktop runs and the mobile bridge share it."""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import re


class RemoteCommandError(OSError):
    """A redacted rclone error with a transport retry decision."""

    def __init__(self, error, *, smb=False):
        super().__init__(remote_failure(error, smb=smb))
        detail = error.stderr.decode('utf-8', errors='replace').casefold()
        self.retryable = (error.returncode == 5 or bool(re.search(
            r'(?:error |status(?: code)?[ :]+|http[ /]+)(?:408|429|500|502|503|504)\b', detail))
            or any(token in detail for token in (
                'connection reset', 'connection refused', 'network is unreachable',
                'temporary failure in name resolution', 'i/o timeout', 'tls handshake timeout',
                'unexpected eof', 'ratelimitexceeded', 'rate limit exceeded', 'too many requests',
            )))


def remote_failure(error, *, smb=False):
    """Translate provider diagnostics to fixed text; never echo secrets or paths."""
    detail = error.stderr.decode('utf-8', errors='replace').casefold()
    if smb:
        if any(value in detail for value in ('logon_failure', 'logon failure', 'attempted logon is invalid', 'wrong_password',
                                             'account_disabled', 'account_restriction', 'password_expired',
                                             'authentication failed', 'login failure', 'current password is not correct',
                                             'account is currently disabled', 'invalid logon attempts')):
            return 'The SMB server declined sign-in. Check the username, password, domain, or guest access.'
        if any(value in detail for value in ('bad_network_name', 'bad network name', 'network name not found',
                                             'network_name_deleted', 'network name was deleted', 'directory not found',
                                             'object_path_not_found', 'path not found', 'share not found')):
            return 'The SMB share or folder was not found. Refresh the server’s shares and check the share name.'
        if any(value in detail for value in ('object not found', 'file not found', 'object name is not found')):
            return 'The SMB file was not found. Refresh the folder and choose the file again.'
        if any(value in detail for value in ('access_denied', 'access denied', 'permission denied')):
            return 'The SMB server denied access. Check your account and share permissions.'
        if any(value in detail for value in ('dial tcp', 'no such host', 'timed out', 'timeout',
                                             'connection refused', 'network is unreachable', 'connection reset')):
            return 'Could not reach the SMB server. Check its address, port, and network connection, then retry.'
        if 'couldn\'t connect smb:' in detail:
            return 'The SMB server did not complete sign-in. Check the credentials and the server’s SMB settings.'
        return 'The SMB operation failed. Check server availability, sign-in, and share permissions.'
    if any(value in detail for value in ('invalid_grant', 'invalid_client', 'unauthorized_client',
                                         'token has been expired or revoked',
                                         'empty token found', 'invalid authentication credentials')):
        return ('The storage service rejected the account authorization. For Google Drive, '
                'renew the underlying Drive remote authorization, update the credential ZIP, '
                'then lock and unlock the account with the updated ZIP.')
    if "didn't find section in config file" in detail or 'could not find config section' in detail:
        return ('A backing remote is missing from this credential package. Include the crypt '
                'remote and every remote it references, including the underlying Google Drive '
                'account, in the same ZIP, then unlock it again.')
    if 'failed to decrypt password' in detail:
        return ('The crypt password setting could not be decoded. Restore the original rclone '
                'crypt settings in the credential ZIP, then unlock it again.')
    if any(value in detail for value in ('ratelimitexceeded', 'rate limit exceeded', 'quota exceeded',
                                         'userratelimitexceeded', 'too many requests')):
        return 'The storage service rate limit was reached. Wait a moment and retry.'
    if any(value in detail for value in ('directory not found', 'folder not found', 'filenotfound')):
        return ('The remote folder was not found or is inaccessible to this account. '
                'Check the crypt remote path, Drive root folder and shared-folder access.')
    if any(value in detail for value in ('permission denied', 'insufficientpermissions',
                                         'insufficient authentication scopes', 'access denied')):
        return ('The storage service denied access. Check the account permissions and '
                'the underlying remote authorization scope.')
    if any(value in detail for value in ('no such host', 'dial tcp', 'i/o timeout',
                                         'tls handshake timeout', 'x509:', 'network is unreachable')):
        return 'Could not connect securely to the storage service. Check the network connection and retry.'
    status = getattr(error, 'returncode', None)
    return (f'rclone could not read this remote{f" (exit status {status})" if status is not None else ""}. '
            'Check the credential package, underlying account authorization and remote folder access.')
