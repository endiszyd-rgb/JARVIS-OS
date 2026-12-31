"""CL-106: secrets kept in the database so that the database alone, or its backup, does not give them away.

Windows encrypts them for this Windows account (DPAPI). Elsewhere the key is a separate private file next to the database, which the
backups do not take. A database moved to another computer therefore cannot be read there: the owner pairs again.
"""
import base64
import ctypes
import os
from pathlib import Path
import secrets
import sys

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

WINDOWS = sys.platform == 'win32'
PURPOSE = b'JARVIS bridge link v1'
NO_WINDOW = 1  # CRYPTPROTECT_UI_FORBIDDEN


class _Blob(ctypes.Structure):
    _fields_ = [('size', ctypes.c_uint32), ('data', ctypes.c_void_p)]


def _dpapi(name, data):
    """``CryptProtectData`` or ``CryptUnprotectData``: the same arguments, the second one (a description) unused."""
    call = getattr(ctypes.WinDLL('crypt32', use_last_error=True), name)
    call.argtypes = [ctypes.POINTER(_Blob), ctypes.c_void_p, ctypes.POINTER(_Blob), ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32, ctypes.POINTER(_Blob)]
    call.restype = ctypes.c_int
    free = ctypes.WinDLL('kernel32').LocalFree
    free.argtypes, free.restype = [ctypes.c_void_p], ctypes.c_void_p
    held = [ctypes.create_string_buffer(part, len(part)) for part in (data, PURPOSE)]  # alive until the call ends
    source, purpose = (_Blob(len(part), ctypes.cast(part, ctypes.c_void_p)) for part in held)
    result = _Blob()
    if not call(ctypes.byref(source), None, ctypes.byref(purpose), None, None, NO_WINDOW, ctypes.byref(result)):
        raise OSError(f'{name}: {ctypes.get_last_error()}')
    try:
        return ctypes.string_at(result.data, result.size)
    finally:
        free(result.data)


def _new_key(path):
    """Written completely or not at all: a power cut must not leave half a key."""
    key, part = secrets.token_bytes(32), path.with_name(path.name + '.new')
    part.unlink(missing_ok=True)
    with open(os.open(part, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_BINARY', 0), 0o600), 'wb') as file:
        file.write(key)
        file.flush()
        os.fsync(file.fileno())
    os.replace(part, path)
    return key


def _key(path):
    try:
        key = path.read_bytes()
    except FileNotFoundError:
        return None
    return key if len(key) == 32 else None


def seal(text, key_file: Path):
    """OSError: it could not be protected, so it must not be stored."""
    data = text.encode()
    if WINDOWS:
        return base64.b64encode(_dpapi('CryptProtectData', data)).decode()
    nonce = secrets.token_bytes(12)
    return base64.b64encode(nonce + AESGCM(_key(key_file) or _new_key(key_file)).encrypt(nonce, data, PURPOSE)).decode()


def unseal(text, key_file: Path):
    """OSError or ValueError: not readable here."""
    data = base64.b64decode(text, validate=True)
    if WINDOWS:
        return _dpapi('CryptUnprotectData', data).decode()
    key = _key(key_file)
    if key is None or len(data) < 28:
        raise ValueError('no key')
    try:
        return AESGCM(key).decrypt(data[:12], data[12:], PURPOSE).decode()
    except InvalidTag:
        raise ValueError('another key') from None
