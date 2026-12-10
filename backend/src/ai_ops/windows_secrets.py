"""Read a local Windows secret protected for the current user with DPAPI."""

import ctypes
import os
from ctypes import wintypes
from pathlib import Path


class _DataBlob(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("data", ctypes.POINTER(ctypes.c_ubyte))]


def read_dpapi_secret(filename):
    """Read the UTF-16LE secret emitted by PowerShell ConvertFrom-SecureString."""
    if os.name != "nt":
        raise OSError("Windows DPAPI is unavailable")
    path = Path(filename)
    if not path.is_absolute():
        raise ValueError("DPAPI secret path must be absolute")
    with path.open(encoding="ascii") as stream:
        encoded = stream.read(65537).strip()
    if not encoded or len(encoded) > 65536:
        raise ValueError("Invalid DPAPI secret file")
    encrypted = bytes.fromhex(encoded)
    source = (ctypes.c_ubyte * len(encrypted)).from_buffer_copy(encrypted)
    source_blob = _DataBlob(len(source), source)
    secret_blob = _DataBlob()
    decrypt = ctypes.WinDLL("crypt32", use_last_error=True).CryptUnprotectData
    decrypt.argtypes = [ctypes.POINTER(_DataBlob), ctypes.c_void_p, ctypes.c_void_p,
                        ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(_DataBlob)]
    decrypt.restype = wintypes.BOOL
    if not decrypt(ctypes.byref(source_blob), None, None, None, None, 1, ctypes.byref(secret_blob)):
        raise OSError("Cannot unlock the current user's DPAPI secret")

    release = ctypes.WinDLL("kernel32").LocalFree
    release.argtypes = [ctypes.c_void_p]
    release.restype = ctypes.c_void_p
    try:
        return ctypes.string_at(secret_blob.data, secret_blob.size).decode("utf-16-le")
    finally:
        ctypes.memset(secret_blob.data, 0, secret_blob.size)
        release(secret_blob.data)
