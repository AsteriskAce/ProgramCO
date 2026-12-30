"""Konstanta terpusat (path aplikasi & daftar cabang resmi) untuk Dashboard Komplain Online."""

import os
import re
import sys
import threading

APP_DIR = os.path.dirname(
    os.path.abspath(sys.executable if getattr(sys, "frozen", False) else __file__)
)

CONFIG_FILE = os.path.join(APP_DIR, "config.json")
CONFIG_BACKUP_FILE = os.path.join(APP_DIR, "config.json.bak")
CONFIG_LOCK = threading.RLock()

SECRET_KEY_FILE = os.path.join(APP_DIR, ".app_secret.key")

APP_ERROR_LOG_FILE = os.path.join(APP_DIR, "app_error.log")
APP_ERROR_LOG_LOCK = threading.RLock()

SETUP_FILE = os.path.join(APP_DIR, "setup.ini")
VNC_PASSWORD_FILE = os.path.join(APP_DIR, "vnc_password.json")
VNC_PASSWORD_LOCK = threading.RLock()
HISTORY_LOG_DIR = os.path.join(APP_DIR, "history_log")
HISTORY_LOG_LOCK = threading.RLock()
LOG_BOT_FILE = os.path.join(APP_DIR, "log_auto.json")
MASALAH_SERING_FILE = os.path.join(APP_DIR, "masalah_sering.json")

SMART_ASSISTANT_CENTRAL_DIR = r"V:\dana\bot"
SMART_ASSISTANT_CENTRAL_FILE = os.path.join(SMART_ASSISTANT_CENTRAL_DIR, "smart_assistant.json")
SMART_ASSISTANT_FILE = os.path.join(APP_DIR, "smart_assistant.json")
SMART_ASSISTANT_LOCK = threading.RLock()

LAMPIRAN_DIR = os.path.join(APP_DIR, "lampiran_download")
LAMPIRAN_HISTORY_FILE = os.path.join(APP_DIR, "lampiran_history.json")
LAMPIRAN_LOCK = threading.RLock()

# Daftar tunggal kode cabang & nama resmi (digunakan oleh relasi.py, web_reg3.py, dan app.py)
CABANG_LIST = [
    ("G005", "BANDAR LAMPUNG"),
    ("G313", "BANDAR LAMPUNG 2"),
    ("G260", "BANGKA"),
    ("G092", "BANJARMASIN"),
    ("G312", "BANJARMASIN 2"),
    ("G165", "BENGKULU"),
    ("G241", "BULUNGAN"),
    ("G028", "CIREBON"),
    ("G309", "CIREBON 2"),
    ("G143", "JAMBI"),
    ("G156", "KLATEN"),
    ("G029", "PALEMBANG"),
    ("G245", "PONTIANAK"),
    ("G311", "PONTIANAK 2"),
    ("G290", "SAMARINDA"),
    ("G801", "SEMARANG 1"),
    ("G089", "SEMARANG 2"),
    ("G242", "TARAKAN"),
    ("G020", "YOGYA"),
]

CABANG_NAMA_MAP = {kode: nama for kode, nama in CABANG_LIST}
CABANG_BY_CODE = CABANG_NAMA_MAP
CABANG_LABELS = [f"{kode} - {nama}" for kode, nama in CABANG_LIST]

# Pengalihan tujuan cabang bawaan
CABANG_TUJUAN_REDIRECT = {
    "G260": "G029",  # BANGKA -> PALEMBANG
    "G241": "G290",  # BULUNGAN -> SAMARINDA
    "G242": "G290",  # TARAKAN -> SAMARINDA
    "G089": "G801",  # SEMARANG 2 -> SEMARANG 1
    "G143": "G165",  # JAMBI -> BENGKULU
}

DEFAULT_CABANG_TIDAK_BISA_RELASI = ["G089"]

DEFAULT_CABANG_RULES_RELASI = {
    "G089": {"mode": "block", "target": ""},
    "G143": {"mode": "redirect", "target": "G165"},
    "G260": {"mode": "redirect", "target": "G029"},
    "G241": {"mode": "redirect", "target": "G290"},
    "G242": {"mode": "redirect", "target": "G290"},
}

DEFAULT_CABANG_RULES_PARALEL = {
    "G089": {"mode": "redirect", "target": "G801"},
    "G143": {"mode": "redirect", "target": "G165"},
    "G260": {"mode": "redirect", "target": "G029"},
    "G241": {"mode": "redirect", "target": "G290"},
    "G242": {"mode": "redirect", "target": "G290"},
}


def _norm_alnum_basic(teks):
    return re.sub(r"[^a-z0-9]+", " ", str(teks or "").lower()).strip()


def normalisasi_kode_cabang(kdcab):
    raw = str(kdcab or "").strip().upper()
    m = re.search(r"\b(G\d{3})\b", raw)
    return m.group(1) if m else raw


def nama_cabang_dari_kode(kdcab):
    kode = normalisasi_kode_cabang(kdcab)
    return CABANG_NAMA_MAP.get(kode, "")


def kode_cabang_dari_nama(nama_cabang):
    """Cari kode cabang (Gxxx) dari nama cabang jika kdcab belum tersedia."""
    norm = _norm_alnum_basic(nama_cabang)
    if not norm:
        return ""
    for kode, nama in CABANG_NAMA_MAP.items():
        if _norm_alnum_basic(nama) == norm:
            return kode
    if norm == "yogyakarta":
        return "G020"
    if norm == "semarang":
        return "G801"
    return ""
