"""Penyimpanan rahasia Mode Portabel (Encrypt-then-MAC murni stdlib Python).

Kompatibel dengan Python 3.8+ (Windows 7 & Windows 10) tanpa dependensi eksternal.
Kunci disimpan di file '.app_secret.key' di folder aplikasi agar config.json yang
disinkronisasi ke drive lain (D:\ <-> V:\) tetap dapat didekripsi lintas PC
tanpa menampilkan password secara plaintext di dalam config.json.
"""

import base64
import copy
import hashlib
import hmac
import os
import threading

import constants

ENC_PREFIX = "enc:v1:"
_KEY_LOCK = threading.RLock()
_KEY_CACHE = {}


def _get_or_create_key(key_path=None):
    """Baca atau buat kunci master 32-byte portabel secara atomik & thread-safe."""
    path = str(key_path or constants.SECRET_KEY_FILE)
    with _KEY_LOCK:
        cached = _KEY_CACHE.get(path)
        if isinstance(cached, bytes) and len(cached) == 32:
            return cached

        if os.path.isfile(path):
            try:
                with open(path, "rb") as f:
                    raw = f.read().strip()
                key_bytes = base64.urlsafe_b64decode(raw)
                if len(key_bytes) == 32:
                    _KEY_CACHE[path] = key_bytes
                    return key_bytes
            except Exception:
                pass

        key_bytes = os.urandom(32)
        try:
            parent = os.path.dirname(path)
            if parent:
                os.makedirs(parent, exist_ok=True)
            tmp_p = path + ".tmp"
            with open(tmp_p, "wb") as f:
                f.write(base64.urlsafe_b64encode(key_bytes))
                f.flush()
            os.replace(tmp_p, path)
        except Exception:
            pass
        _KEY_CACHE[path] = key_bytes
        return key_bytes


def _derive_subkeys(master_key):
    enc_key = hashlib.sha256(master_key + b"|enc:v1").digest()
    mac_key = hashlib.sha256(master_key + b"|mac:v1").digest()
    return enc_key, mac_key


def _keystream(enc_key, nonce, length):
    out = bytearray()
    counter = 0
    while len(out) < length:
        block = hmac.new(enc_key, nonce + counter.to_bytes(4, "big"), hashlib.sha256).digest()
        out.extend(block)
        counter += 1
    return bytes(out[:length])


def is_encrypted(value):
    return isinstance(value, str) and value.startswith(ENC_PREFIX)


def encrypt_secret(plaintext, key_path=None):
    """Enkripsi teks rahasia menjadi format 'enc:v1:<base64url>' (idempoten)."""
    if plaintext is None:
        return ""
    text = str(plaintext)
    if not text:
        return ""
    if text.startswith(ENC_PREFIX):
        return text

    master = _get_or_create_key(key_path=key_path)
    enc_key, mac_key = _derive_subkeys(master)
    nonce = os.urandom(16)
    plain_bytes = text.encode("utf-8")
    stream = _keystream(enc_key, nonce, len(plain_bytes))
    cipher = bytes(a ^ b for a, b in zip(plain_bytes, stream))
    tag = hmac.new(mac_key, nonce + cipher, hashlib.sha256).digest()[:16]
    token = base64.urlsafe_b64encode(nonce + tag + cipher).decode("ascii")
    return ENC_PREFIX + token


def decrypt_secret(value, key_path=None):
    """Dekripsi token 'enc:v1:...' kembali ke plaintext. Nilai plaintext lama dikembalikan apa adanya."""
    if value is None:
        return ""
    text = str(value)
    if not text:
        return ""
    if not text.startswith(ENC_PREFIX):
        return text

    try:
        raw = base64.urlsafe_b64decode(text[len(ENC_PREFIX):].encode("ascii"))
        if len(raw) < 32:
            return ""
        nonce = raw[:16]
        tag = raw[16:32]
        cipher = raw[32:]
        master = _get_or_create_key(key_path=key_path)
        enc_key, mac_key = _derive_subkeys(master)
        expected = hmac.new(mac_key, nonce + cipher, hashlib.sha256).digest()[:16]
        if not hmac.compare_digest(tag, expected):
            return ""
        stream = _keystream(enc_key, nonce, len(cipher))
        plain = bytes(a ^ b for a, b in zip(cipher, stream))
        return plain.decode("utf-8")
    except Exception:
        return ""


def protect_config_secrets(config_dict, key_path=None):
    """Kembalikan salinan config_dict siap-simpan dengan seluruh password terenkripsi Mode Portabel."""
    out = copy.deepcopy(config_dict) if isinstance(config_dict, dict) else {}

    reg3_pw = out.get("reg3_password", "")
    if isinstance(reg3_pw, str) and reg3_pw:
        out["reg3_password"] = encrypt_secret(reg3_pw, key_path=key_path)

    profs = out.get("saved_login_profiles")
    if isinstance(profs, list):
        for prof in profs:
            if isinstance(prof, dict):
                pw = prof.get("pass", "")
                if isinstance(pw, str) and pw:
                    prof["pass"] = encrypt_secret(pw, key_path=key_path)

    return out


def unprotect_config_secrets(config_dict, key_path=None):
    """Dekripsi field password di config_dict secara in-place saat load.

    Mengembalikan True jika ditemukan password plaintext lama agar pemanggil bisa
    otomatis menyimpannya ulang dalam bentuk terenkripsi.
    """
    if not isinstance(config_dict, dict):
        return False

    needs_migration = False

    reg3_pw = config_dict.get("reg3_password", "")
    if isinstance(reg3_pw, str) and reg3_pw:
        if not is_encrypted(reg3_pw):
            needs_migration = True
        else:
            config_dict["reg3_password"] = decrypt_secret(reg3_pw, key_path=key_path)

    profs = config_dict.get("saved_login_profiles")
    if isinstance(profs, list):
        for prof in profs:
            if isinstance(prof, dict):
                pw = prof.get("pass", "")
                if isinstance(pw, str) and pw:
                    if not is_encrypted(pw):
                        needs_migration = True
                    else:
                        prof["pass"] = decrypt_secret(pw, key_path=key_path)

    return needs_migration
