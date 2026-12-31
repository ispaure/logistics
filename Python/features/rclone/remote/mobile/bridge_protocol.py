"""Version-one native bridge actions and response envelope validation.

Request fields and action examples are documented beside the owning feature.
Changing these names requires updating the Python/Go contract fixtures together.
"""

# AUTHORSHIP INFORMATION

__author__ = "Marc-André Voyer"
__copyright__ = "Copyright (C) 2026, Marc-André Voyer"
__license__ = "MIT License"
__maintainer__ = "Marc-André Voyer"
__email__ = "marcandre.voyer@gmail.com"
__status__ = "Production"

import json
from typing import Protocol, TypedDict, Required

ACTIONS = frozenset(
    (
        "add_smb",
        "cancel",
        "clear",
        "connection_identity",
        "crypt_archive",
        "crypt_decode",
        "crypt_describe",
        "crypt_encode",
        "crypt_write_buffer",
        "crypt_manifest",
        "crypt_metadata",
        "crypt_path",
        "crypt_paths",
        "crypt_range",
        "crypt_raw_read",
        "crypt_raw_write",
        "crypt_remotes",
        "crypt_sizes",
        "crypt_stat",
        "crypt_thumbnail",
        "document_lists_open",
        "document_lists_seal",
        "download_range",
        "download_stat",
        "download_stream",
        "file_archive",
        "file_thumbnail",
        "forget_package",
        "image_thumbnail",
        "import",
        "list",
        "mirror_info",
        "mirror_playback_range",
        "mirror_progress",
        "mirror_review",
        "mirror_review_clear",
        "mirror_review_progress",
        "mirror_sync",
        "upload_item",
        "mirror_validate",
        "probe",
        "protect_package",
        "remarkable_probe",
        "remarkable_list",
        "remarkable_get",
        "remarkable_stage",
        "remarkable_send",
        "remarkable_send_status",
        "remote_archive",
        "remote_cache_archive",
        "remote_cache_close",
        "remote_cache_open",
        "remote_cache_status",
        "remote_range",
        "remote_stat",
        "remote_thumbnail",
        "remove_smb",
        "sd_publish",
        "unprotect_package",
        "vault_info",
        "vault_open",
    )
)


def decode_envelope(data):
    reply = json.loads(data)
    if not isinstance(reply, dict) or type(reply.get("ok")) is not bool:
        raise ValueError(
            "The native rclone bridge returned an invalid response envelope."
        )
    return reply


# Python limits bound the encoded JSON, before crossing ctypes. Native review
# decoding intentionally has no cap; Python callers still use the general cap.
PACKAGE_LIMIT = 1024 * 1024
MAX_ACTIVE_TRANSFERS = 10


def request_limit_bytes(action):
    return PACKAGE_LIMIT * {"crypt_write_buffer": 45, "image_thumbnail": 24}.get(
        action, 2
    )


def validate_result(action, value):
    """Reject malformed native results before callers use fields or file counts."""
    from services.identifiers import digest

    def invalid():
        raise ValueError("Invalid native result for " + action + ".")

    if action == "mirror_info":
        if (
            not isinstance(value, dict)
            or type(value.get("crypt")) is not bool
            or not digest(value.get("identity"))
            or not isinstance(value.get("prefix"), str)
        ):
            invalid()
        cipher = value.get("cipher_identity")
        if not (digest(cipher) if value["crypt"] else cipher == ""):
            invalid()
    elif action == "download_stat":
        if (not isinstance(value, dict) or type(value.get("supported")) is not bool
                or type(value.get("size")) is not int or value["size"] < 0):
            invalid()
        if value["supported"]:
            if not digest(value.get("version")) or type(value.get("encoded")) is not bool:
                invalid()
            lengths = {"": 0, "md5": 32, "sha1": 40, "sha256": 64}
            algorithm, checksum = value.get("algorithm"), value.get("checksum")
            if (not isinstance(algorithm, str) or algorithm not in lengths or not isinstance(checksum, str)
                    or len(checksum) != lengths[algorithm] or any(c not in "0123456789abcdef" for c in checksum)):
                invalid()
    elif action == "download_stream":
        if type(value) is not int or value <= 0:
            invalid()
    elif action in ("download_range", "mirror_playback_range"):
        if not isinstance(value, str) or len(value) > 6 * PACKAGE_LIMIT:
            invalid()
    elif action == "crypt_path":
        if not isinstance(value, dict) or not isinstance(value.get("path"), str):
            invalid()
    elif action == "mirror_progress":
        if (
            not isinstance(value, dict)
            or not isinstance(value.get("phase"), str)
            or not {"done", "total"} <= value.keys()
        ):
            invalid()
        for field in (
            "done",
            "total",
            "files",
            "total_files",
            "file_delete_attempts",
            "folder_removal_attempts",
            "checks",
            "listed",
            "active",
            "attempt",
            "max_attempts",
        ):
            if field in value and (type(value[field]) is not int or value[field] < 0):
                invalid()
        if "active_files" in value:
            rows = value['active_files']
            if not isinstance(rows, list) or len(rows) > MAX_ACTIVE_TRANSFERS:
                invalid()
            for row in rows:
                if (not isinstance(row, dict) or not isinstance(row.get('name'), str)
                        or not row['name'] or len(row['name'].encode('utf-8')) > 4096
                        or any(type(row.get(key)) is not int or row[key] < 0 for key in ('bytes', 'size'))):
                    invalid()
        if "retrying" in value and type(value["retrying"]) is not bool:
            invalid()
    elif action in ("mirror_sync", "upload_item"):
        if type(value) is not int or value < 0:
            invalid()
    return value


class BridgeClient(Protocol):
    def request(self, action: str, **values): ...


class MirrorInfo(TypedDict):
    identity: str
    cipher_identity: str
    crypt: bool
    prefix: str


class MirrorProgress(TypedDict, total=False):
    phase: Required[str]
    done: Required[int]
    total: Required[int]
    files: int
    total_files: int
    file_delete_attempts: int
    folder_removal_attempts: int
    checks: int
    listed: int
    active: int
    attempt: int
    max_attempts: int
    retrying: bool
    active_files: list[dict]


def mirror_info(
    client: BridgeClient, remote: str, path: str, *, decrypted=False
) -> MirrorInfo:
    return validate_result(
        "mirror_info",
        client.request("mirror_info", remote=remote, path=path, decrypted=decrypted),
    )


def mirror_progress(client: BridgeClient, run: str) -> MirrorProgress:
    return validate_result(
        "mirror_progress", client.request("mirror_progress", run=run)
    )


def crypt_path(
    client: BridgeClient, *, remote: str, path: str, identity: str, directory=False
) -> str:
    result = client.request(
        "crypt_path",
        remote=remote,
        path=path,
        identity=identity,
        directory=directory,
        decode=True,
    )
    return validate_result("crypt_path", result)["path"]
