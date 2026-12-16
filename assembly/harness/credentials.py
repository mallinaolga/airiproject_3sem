"""Per-user credentials kept outside experiments. Run as a module to replace a key."""

import argparse
import ctypes
from getpass import getpass
import json
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile

STORE = Path(__file__).resolve().parents[2] / ".local/assembly-keys"
PROVIDERS = ("cloudflare", "groq")


class Blob(ctypes.Structure):
    _fields_ = [("size", ctypes.c_uint32), ("data", ctypes.c_void_p)]


def _dpapi(data, *, decrypt=False):
    if os.name != "nt":
        raise OSError("Windows DPAPI required")
    buf = ctypes.create_string_buffer(data)
    source = Blob(len(data), ctypes.addressof(buf))
    output = Blob()
    api = ctypes.windll.crypt32
    fn = api.CryptUnprotectData if decrypt else api.CryptProtectData
    # CRYPTPROTECT_UI_FORBIDDEN, current Windows user only.
    if not fn(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(output)):
        raise OSError("DPAPI unavailable")
    try:
        return ctypes.string_at(output.data, output.size)
    finally:
        ctypes.windll.kernel32.LocalFree(ctypes.c_void_p(output.data))


def _file(provider):
    if provider not in PROVIDERS:
        raise ValueError("Unknown provider")
    return STORE / (provider + ".dpapi")


def _validate(provider, account, token):
    if provider == "cloudflare" and not re.fullmatch(r"[a-fA-F0-9]{32}", account):
        raise ValueError("Invalid Cloudflare Account ID")
    if not re.fullmatch(r"[A-Za-z0-9._~-]{16,512}", token):
        raise ValueError("Invalid API token")
    return account, token


def save(provider, account, token):
    path = _file(provider)
    data = json.dumps(_validate(provider, account, token)).encode()
    encrypted = _dpapi(data)
    if _dpapi(encrypted, decrypt=True) != data:
        raise OSError("DPAPI verification failed")
    path.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        tmp.write(encrypted)
    try:
        os.replace(tmp.name, path)
    finally:
        Path(tmp.name).unlink(missing_ok=True)


def credentials(provider):
    try:
        raw = _dpapi(_file(provider).read_bytes(), decrypt=True)
        return _validate(provider, *json.loads(raw))
    except (OSError, ValueError, TypeError):
        return None


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("provider", choices=PROVIDERS)
    provider = parser.parse_args().provider
    account = (
        getpass("Cloudflare Account ID: ").strip() if provider == "cloudflare" else ""
    )
    token = getpass("API token: ").strip()
    save(provider, account, token)
    print(
        "Saved and verified"
        if credentials(provider) == (account, token)
        else "Read failed"
    )
