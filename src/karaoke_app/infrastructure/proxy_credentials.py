"""Windows generic credentials scoped to a single KaraokeMaker proxy endpoint."""
import ctypes as c
from ctypes import wintypes as w


class Credential(c.Structure):
    _fields_ = [
        ("Flags", w.DWORD), ("Type", w.DWORD), ("TargetName", w.LPWSTR),
        ("Comment", w.LPWSTR), ("LastWritten", w.FILETIME),
        ("CredentialBlobSize", w.DWORD), ("CredentialBlob", c.c_void_p),
        ("Persist", w.DWORD), ("AttributeCount", w.DWORD),
        ("Attributes", c.c_void_p), ("TargetAlias", w.LPWSTR), ("UserName", w.LPWSTR),
    ]


def _api():
    if not hasattr(c, "WinDLL"):
        raise ValueError("Proxy authentication needs Windows Credential Manager.")
    api = c.WinDLL("Advapi32.dll", use_last_error=True)
    api.CredReadW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, c.POINTER(c.POINTER(Credential))]
    api.CredWriteW.argtypes = [c.POINTER(Credential), w.DWORD]
    api.CredDeleteW.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD]
    api.CredFree.argtypes = [c.c_void_p]
    api.CredFree.restype = None
    return api


def write(target, username, password):
    secret = password.encode("utf-16-le")
    buffer = c.create_string_buffer(secret)
    # CRED_TYPE_GENERIC, CRED_PERSIST_LOCAL_MACHINE (current Windows user).
    cred = Credential(Type=1, Persist=2, TargetName=target, UserName=username,
                      CredentialBlobSize=len(secret), CredentialBlob=c.addressof(buffer))
    try:
        if not _api().CredWriteW(c.byref(cred), 0):
            raise ValueError("Windows Credential Manager could not save proxy credentials.")
    finally:
        c.memset(buffer, 0, len(secret))


def read(target):
    api = _api()
    pointer = c.POINTER(Credential)()
    if not api.CredReadW(target, 1, 0, c.byref(pointer)):
        raise ValueError("Re-enter proxy credentials in Settings > Network.")
    try:
        item = pointer.contents
        return item.UserName, c.string_at(item.CredentialBlob, item.CredentialBlobSize).decode("utf-16-le")
    finally:
        api.CredFree(pointer)


def delete(target):
    return bool(_api().CredDeleteW(target, 1, 0)) or c.get_last_error() == 1168
