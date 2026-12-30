# -*- coding: utf-8 -*-
"""Modul Remote Toko, Remote Masal (Slide), dan Tambah/Update Data Toko MySQL (research.masterip)."""
import os
import sys
import re
import json
import ipaddress
import time
import queue
import threading
import subprocess
import configparser
import tkinter as tk
from tkinter import ttk, messagebox, scrolledtext
from concurrent.futures import ThreadPoolExecutor, as_completed

try:
    import pymysql
except ImportError:
    pymysql = None

APP_DIR = os.path.dirname(os.path.abspath(sys.executable if getattr(sys, 'frozen', False) else __file__))
SETUP_FILE = os.path.join(APP_DIR, "setup.ini")
VNC_PASSWORD_FILE = os.path.join(APP_DIR, "vnc_password.json")
VNC_PASSWORD_LOCK = threading.RLock()
TOKO_FILE = os.path.join(APP_DIR, "toko.txt")
EXPORT_FILE = os.path.join(APP_DIR, "hasil_ping.txt")
VNC_OPTION_NORMAL = os.path.join(APP_DIR, "option.vnc")
VNC_OPTION_VSAT = os.path.join(APP_DIR, "option_vsat.vnc")
VNC_SCALE_PERCENT = 80
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)

MASTERIP_DEFAULT_SCHEMA = "research"
MASTERIP_TABLE = "masterip"

# Palet warna diselaraskan dengan tema dashboard utama (app.py)
BG_MAIN = "#181825"
BG_PANEL = "#1e1e2e"
BG_CARD = "#2a2b3d"
FG_TEXT = "#cdd6f4"
FG_MUTED = "#9399b2"
BG_BTN = "#313244"
BG_BTN_HOVER = "#45475a"
FG_BTN = "#ffffff"
BORDER_COLOR = "#45475a"
ACCENT_COLOR = "#89b4fa"
ERROR_COLOR = "#f38ba8"
OK_COLOR = "#a6e3a1"
WARN_COLOR = "#f9e2af"

# Daftar bawaan password VNC per gudang/cabang (dipakai untuk inisialisasi awal vnc_password.json)
DEFAULT_VNC_PASSWORDS = {
    "G005": {"pos": "t3mb@k", "ikios": "t3mb@k"},
    "G020": {"pos": "3dp@Yog", "ikios": "123"},
    "G028": {"pos": "EDP@GO28", "ikios": "EDP@GO28"},
    "G029": {"pos": "P@$$3dp02960", "ikios": "P@$$3dp02960"},
    "G050": {"pos": "qwerty20", "ikios": "qwerty20"},
    "G089": {"pos": "5mgH3bat", "ikios": "123"},
    "G092": {"pos": "835", "ikios": "835"},
    "G143": {"pos": "x@g165x", "ikios": "x@g165x"},
    "G156": {"pos": "3dp@Yog", "ikios": "123"},
    "G165": {"pos": "x@g165x", "ikios": "x@g165x"},
    "G241": {"pos": "qwerty20", "ikios": "qwerty20"},
    "G242": {"pos": "qwerty20", "ikios": "qwerty20"},
    "G245": {"pos": "Kopasus", "ikios": "Kopasus"},
    "G260": {"pos": "P@$$3dp02960", "ikios": "P@$$3dp02960"},
    "G290": {"pos": "qwerty20", "ikios": "qwerty20"},
    "G309": {"pos": "EDP@GO28", "ikios": "EDP@GO28"},
    "G311": {"pos": "Kopasus", "ikios": "Kopasus"},
    "G312": {"pos": "835", "ikios": "835"},
    "G313": {"pos": "t3mb@k", "ikios": "t3mb@k"},
    "G801": {"pos": "5mgH3bat", "ikios": "123"},
    "REG3": {"pos": "3dp@Yog", "ikios": "123"},
}

VNC_PASSWORDS_POS = {k: v["pos"] for k, v in DEFAULT_VNC_PASSWORDS.items()}
VNC_PASSWORDS_IKIOS = {k: v["ikios"] for k, v in DEFAULT_VNC_PASSWORDS.items()}
VNC_PASSWORDS = dict(VNC_PASSWORDS_POS)

_VNC_PW_CACHE = None
_VNC_PW_MTIME = None


def _normalize_cabang_code(raw_val):
    """Bersihkan kode gudang/cabang dari kurung, panah, atau teks tambahan (mis. '[G005] →' -> 'G005')."""
    s = str(raw_val or "").strip().upper()
    if not s:
        return ""
    m_g = re.search(r"\b(G\d{3}|REG\d+)\b", s)
    if m_g:
        return m_g.group(1)
    tok = re.split(r"[\s:|,\->\[\]()]+", s)
    for t in tok:
        clean = re.sub(r"[^A-Z0-9_-]", "", t)
        if clean:
            return clean
    return ""


def _sync_vnc_password_globals(pw_map):
    VNC_PASSWORDS_POS.clear()
    VNC_PASSWORDS_IKIOS.clear()
    VNC_PASSWORDS.clear()
    for cab, entry in sorted(pw_map.items()):
        pos_v = str((entry or {}).get("pos") or "").strip()
        ik_v = str((entry or {}).get("ikios") or "").strip()
        VNC_PASSWORDS_POS[cab] = pos_v
        VNC_PASSWORDS_IKIOS[cab] = ik_v
        VNC_PASSWORDS[cab] = pos_v


def save_vnc_passwords(pw_map):
    """Simpan mapping password VNC per gudang secara atomik ke vnc_password.json."""
    global _VNC_PW_CACHE, _VNC_PW_MTIME
    clean_map = {}
    for raw_k, raw_v in (pw_map or {}).items():
        cab = _normalize_cabang_code(raw_k)
        if not cab:
            continue
        if isinstance(raw_v, dict):
            pos_v = str(raw_v.get("pos") or "").strip()
            ik_v = str(raw_v.get("ikios") or "").strip()
        else:
            pos_v = str(raw_v or "").strip()
            ik_v = pos_v
        clean_map[cab] = {"pos": pos_v, "ikios": ik_v}
    ordered = {k: clean_map[k] for k in sorted(clean_map.keys())}
    with VNC_PASSWORD_LOCK:
        tmp_path = VNC_PASSWORD_FILE + ".tmp"
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(ordered, f, indent=4, ensure_ascii=False)
            f.flush()
            try:
                os.fsync(f.fileno())
            except Exception:
                pass
        os.replace(tmp_path, VNC_PASSWORD_FILE)
        try:
            _VNC_PW_MTIME = os.path.getmtime(VNC_PASSWORD_FILE)
        except OSError:
            _VNC_PW_MTIME = None
        _VNC_PW_CACHE = {k: dict(v) for k, v in ordered.items()}
        _sync_vnc_password_globals(_VNC_PW_CACHE)
    return {k: dict(v) for k, v in ordered.items()}


def load_vnc_passwords(force_reload=False):
    """Baca daftar password VNC per gudang dari vnc_password.json (auto-create bila belum ada, auto-reload bila file berubah)."""
    global _VNC_PW_CACHE, _VNC_PW_MTIME
    with VNC_PASSWORD_LOCK:
        if not os.path.isfile(VNC_PASSWORD_FILE):
            return save_vnc_passwords(DEFAULT_VNC_PASSWORDS)

        try:
            cur_mtime = os.path.getmtime(VNC_PASSWORD_FILE)
        except OSError:
            cur_mtime = None

        if (not force_reload) and _VNC_PW_CACHE is not None and cur_mtime == _VNC_PW_MTIME:
            return {k: dict(v) for k, v in _VNC_PW_CACHE.items()}

        try:
            with open(VNC_PASSWORD_FILE, "r", encoding="utf-8-sig") as f:
                raw_data = json.load(f)
            parsed = {}
            if isinstance(raw_data, dict):
                for raw_k, raw_v in raw_data.items():
                    cab = _normalize_cabang_code(raw_k)
                    if not cab:
                        continue
                    if isinstance(raw_v, dict):
                        pos_v = str(raw_v.get("pos") or "").strip()
                        ik_v = str(raw_v.get("ikios") or "").strip()
                    else:
                        pos_v = str(raw_v or "").strip()
                        ik_v = pos_v
                    parsed[cab] = {"pos": pos_v, "ikios": ik_v}
            elif isinstance(raw_data, list):
                for item in raw_data:
                    if not isinstance(item, dict):
                        continue
                    cab = _normalize_cabang_code(item.get("cabang") or item.get("gudang") or "")
                    if not cab:
                        continue
                    parsed[cab] = {
                        "pos": str(item.get("pos") or "").strip(),
                        "ikios": str(item.get("ikios") or "").strip(),
                    }
            ordered = {k: parsed[k] for k in sorted(parsed.keys())}
            _VNC_PW_CACHE = ordered
            _VNC_PW_MTIME = cur_mtime
            _sync_vnc_password_globals(ordered)
            return {k: dict(v) for k, v in ordered.items()}
        except Exception:
            if _VNC_PW_CACHE is not None:
                return {k: dict(v) for k, v in _VNC_PW_CACHE.items()}
            return {k: dict(v) for k, v in DEFAULT_VNC_PASSWORDS.items()}


def upsert_vnc_password(cabang, pos_pw, ikios_pw):
    """Tambah atau perbarui 1 baris password gudang di vnc_password.json."""
    cab = _normalize_cabang_code(cabang)
    if not cab:
        raise ValueError("Kode cabang/gudang tidak boleh kosong.")
    pos_v = str(pos_pw or "").strip()
    ik_v = str(ikios_pw or "").strip()
    if not pos_v and not ik_v:
        raise ValueError("Isi minimal salah satu password (POS atau iKios).")
    with VNC_PASSWORD_LOCK:
        cur = load_vnc_passwords(force_reload=True)
        cur[cab] = {"pos": pos_v, "ikios": ik_v or pos_v}
        return save_vnc_passwords(cur)


def delete_vnc_password(cabang):
    """Hapus 1 baris password gudang dari vnc_password.json."""
    cab = _normalize_cabang_code(cabang)
    if not cab:
        return load_vnc_passwords()
    with VNC_PASSWORD_LOCK:
        cur = load_vnc_passwords(force_reload=True)
        cur.pop(cab, None)
        return save_vnc_passwords(cur)


def get_vnc_password_for_cabang(cabang, role="pos"):
    """Ambil password VNC murni dari vnc_password.json berdasarkan gudang & tipe perangkat (ikiosk vs pos)."""
    cab = _normalize_cabang_code(cabang)
    if not cab:
        return ""
    pw_map = load_vnc_passwords()
    entry = pw_map.get(cab)
    if not entry:
        return ""
    role_l = str(role or "pos").strip().lower()
    if role_l in ("ikiosk", "ikios"):
        return str(entry.get("ikios") or entry.get("pos") or "").strip()
    return str(entry.get("pos") or entry.get("ikios") or "").strip()

DEFAULT_KONEKSI_OPTIONS = ["ASTINET", "VSAT"]

# Slot form -> (slot_key, default_station_masterip, is_induk_flag)
MANAGED_SLOTS = [
    ("induk", "KASIR_INDUK", "1"),
    ("anak1", "kasir_anak", "0"),
    ("anak2", "kasir_anak", "0"),
    ("anak3", "kasir_anak", "0"),
    ("anak4", "kasir_anak", "0"),
    ("anak5", "kasir_anak", "0"),
    ("ikiosk", "ikios", "0"),
]


def _refresh_palette_from_theme():
    """Sinkronkan palet RemoteMasalPanel & StoreFormPanel dengan Dark/Light mode aktif di theme.py."""
    global BG_MAIN, BG_PANEL, BG_CARD, FG_TEXT, FG_MUTED, BG_BTN, BG_BTN_HOVER
    global FG_BTN, BORDER_COLOR, ACCENT_COLOR, ERROR_COLOR, OK_COLOR, WARN_COLOR
    try:
        import theme as _th
        BG_MAIN = _th.c("BG_MAIN")
        BG_PANEL = _th.c("BG_INPUT")
        BG_CARD = _th.c("BG_SURFACE")
        FG_TEXT = _th.c("TEXT_PRIMARY")
        FG_MUTED = _th.c("TEXT_MUTED")
        BG_BTN = _th.c("BG_ELEVATED")
        BG_BTN_HOVER = _th.c("BG_HOVER")
        FG_BTN = _th.c("TEXT_PRIMARY")
        BORDER_COLOR = _th.c("BORDER_DEFAULT")
        ACCENT_COLOR = _th.c("ACCENT_TEXT")
        ERROR_COLOR = _th.c("DANGER_TEXT")
        OK_COLOR = _th.c("SUCCESS_TEXT")
        WARN_COLOR = _th.c("WARNING_TEXT")
    except Exception:
        pass


def _init_files():
    if not os.path.exists(SETUP_FILE):
        cfg = configparser.ConfigParser()
        cfg["DATABASE"] = {
            "host": "192.168.26.26",
            "user": "root",
            "password": "",
            "db": MASTERIP_DEFAULT_SCHEMA,
        }
        with open(SETUP_FILE, "w", encoding="utf-8") as f:
            cfg.write(f)
    if not os.path.exists(TOKO_FILE):
        with open(TOKO_FILE, "w", encoding="utf-8") as f:
            f.write("T001\nT002\n")
    load_vnc_passwords()


def _load_db_config():
    _init_files()
    cfg = configparser.ConfigParser()
    cfg.read(SETUP_FILE, encoding="utf-8")
    if "DATABASE" not in cfg:
        raise ValueError("Bagian [DATABASE] tidak ditemukan di setup.ini")
    return cfg, cfg["DATABASE"]


def _get_masterip_db(db_conf):
    """Gunakan schema 'research' secara otomatis (termasuk jika setup.ini lama masih berisi db=ip)."""
    db_raw = str(db_conf.get("db", "") or "").strip()
    if not db_raw or db_raw.lower() == "ip":
        return MASTERIP_DEFAULT_SCHEMA
    return db_raw


def _clean_db_val(val):
    if val is None:
        return ""
    s = str(val).strip()
    return "" if s.upper() == "NULL" else s


def _sql_escape(val):
    return str(val or "").replace("\\", "\\\\").replace("'", "\\'")


def _run_mysql_cli(db_conf, query):
    db_name = _get_masterip_db(db_conf)
    cmd = [
        "mysql", "-h", db_conf.get("host", ""), "-u", db_conf.get("user", ""),
        "-D", db_name, "-s", "-N", "-e", query
    ]
    if db_conf.get("password", ""):
        cmd.insert(5, "-p" + db_conf.get("password", ""))
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=15, creationflags=NO_WINDOW)
    if proc.returncode:
        return None, "Error MySQL: " + (proc.stderr.strip() or "perintah gagal")
    return proc.stdout, ""


def _apply_vnc_scale_to_file(cfg_path, scale_percent=VNC_SCALE_PERCENT):
    """Pastikan file .vnc memakai skala tampilan sesuai persen (default 80%, Auto off, Server Scale 1/1)."""
    if not cfg_path or not os.path.isfile(cfg_path):
        return cfg_path
    try:
        with open(cfg_path, "r", encoding="utf-8", errors="ignore") as f:
            original = f.read()
    except OSError:
        return cfg_path

    target_vals = {
        "autoscaling": ("AutoScaling", "0"),
        "scale_num": ("scale_num", str(int(scale_percent))),
        "scale_den": ("scale_den", "100"),
        "server_scale": ("server_scale", "1"),
        "viewersize": ("ViewerSize", str(int(scale_percent))),
    }

    lines = original.splitlines()
    out_lines = []
    in_options = False
    has_options_header = any(l.strip().lower() == "[options]" for l in lines)
    seen_keys = set()

    if not has_options_header:
        out_lines.append("[options]")
        in_options = True

    for line in lines:
        stripped = line.strip()
        if stripped.startswith("[") and stripped.endswith("]"):
            if in_options:
                for low_k, (canon_k, val) in target_vals.items():
                    if low_k not in seen_keys:
                        out_lines.append(f"{canon_k}={val}")
                        seen_keys.add(low_k)
            in_options = (stripped.lower() == "[options]")
            out_lines.append(line)
            continue

        if in_options and "=" in line and not stripped.startswith((";", "#")):
            k_raw = line.split("=", 1)[0].strip()
            k_low = k_raw.lower()
            if k_low in target_vals:
                canon_k, val = target_vals[k_low]
                if k_low not in seen_keys:
                    out_lines.append(f"{canon_k}={val}")
                    seen_keys.add(k_low)
                continue
        out_lines.append(line)

    if in_options:
        for low_k, (canon_k, val) in target_vals.items():
            if low_k not in seen_keys:
                out_lines.append(f"{canon_k}={val}")
                seen_keys.add(low_k)

    updated = "\n".join(out_lines) + "\n"
    if updated != original:
        try:
            with open(cfg_path, "w", encoding="utf-8") as f:
                f.write(updated)
        except OSError:
            pass
    return cfg_path


def _ensure_vsat_vnc_option():
    """Buat/perbarui option_vsat.vnc (ZRLE + Black & White + skala 80%) otomatis di APP_DIR."""
    if os.path.isfile(VNC_OPTION_VSAT):
        return _apply_vnc_scale_to_file(VNC_OPTION_VSAT, VNC_SCALE_PERCENT)
    isi_vsat = (
        "[options]\n"
        "use_encoding_0=1\n"
        "use_encoding_1=1\n"
        "use_encoding_2=1\n"
        "use_encoding_3=0\n"
        "use_encoding_4=1\n"
        "use_encoding_5=1\n"
        "use_encoding_6=1\n"
        "use_encoding_7=1\n"
        "use_encoding_8=1\n"
        "use_encoding_9=1\n"
        "use_encoding_10=1\n"
        "use_encoding_11=0\n"
        "use_encoding_12=0\n"
        "use_encoding_13=0\n"
        "use_encoding_14=0\n"
        "use_encoding_15=0\n"
        "use_encoding_16=1\n"
        "preferred_encoding=16\n"
        "AutoDetect=0\n"
        "8bit=6\n"
        "UseCopyRect=1\n"
        "UseCache=0\n"
        "UseCompressLevel=1\n"
        "CompressLevel=6\n"
        "UseJpeg=1\n"
        "JpegQuality=8\n"
        "PreemptiveUpdates=0\n"
        "UseZstd=1\n"
        "Emulate3=1\n"
        "SwapMouse=0\n"
        "Japanese=0\n"
        "LocalCursor=1\n"
        "ShowToolbar=1\n"
        "ViewOnly=0\n"
        "FullScreen=0\n"
        "AutoScaling=0\n"
        f"scale_num={VNC_SCALE_PERCENT}\n"
        "scale_den=100\n"
        "server_scale=1\n"
        f"ViewerSize={VNC_SCALE_PERCENT}\n"
        "Reconnect=3\n"
        "AutoReconnect=3\n"
        "FTTimeout=30\n"
        "Sponsor=0\n"
    )
    try:
        with open(VNC_OPTION_VSAT, "w", encoding="utf-8") as f:
            f.write(isi_vsat)
        return VNC_OPTION_VSAT
    except OSError:
        return None


def _is_vsat_connection(koneksi):
    """Deteksi koneksi VSAT atau IPC (case-insensitive)."""
    teks = str(koneksi or "").strip().upper()
    return ("VSAT" in teks) or ("IPC" in teks)


def _get_vnc_config_path(koneksi):
    """Pilih option_vsat.vnc untuk koneksi VSAT/IPC, atau option.vnc untuk koneksi normal (keduanya skala 80%)."""
    if _is_vsat_connection(koneksi):
        return _ensure_vsat_vnc_option()
    if os.path.isfile(VNC_OPTION_NORMAL):
        return _apply_vnc_scale_to_file(VNC_OPTION_NORMAL, VNC_SCALE_PERCENT)
    return None


def _classify_ip_role(record):
    """Klasifikasikan peran perangkat VNC dari kolom station (KASIR_INDUK, kasir_anak, ikios, PC) & is_induk."""
    explicit_role = str(record.get("role") or record.get("tipe_ip") or "").strip().lower()
    if explicit_role in ("induk", "anak", "point_coffee", "ikiosk"):
        return explicit_role

    flag = str(record.get("is_induk", "")).strip()
    station = str(record.get("station") or "").strip().upper()

    if flag == "2" or "POINT" in station or "COFFEE" in station or re.match(r"^PC\d*$", station):
        return "point_coffee"

    if "IKIOS" in station or "KIOSK" in station or re.match(r"^I\d+$", station):
        return "ikiosk"

    if "INDUK" in station or flag == "1":
        return "induk"

    if "ANAK" in station or re.match(r"^(?:ST)?\d+$", station):
        return "anak"

    return None


def _flag_for_role(role):
    if role == "induk":
        return "1"
    if role == "point_coffee":
        return "2"
    return "0"


def _row_masterip_to_record(row):
    """Konversi 1 baris (gudang, kdtk, nama_toko, iptoko, station, koneksi, vncpos, vncikios) ke dict standar."""
    gudang = _clean_db_val(row[0]).upper() if len(row) > 0 else ""
    kdtk = _clean_db_val(row[1]).upper() if len(row) > 1 else ""
    nama = _clean_db_val(row[2]) if len(row) > 2 else ""
    ip_val = _clean_db_val(row[3]) if len(row) > 3 else ""
    station_raw = _clean_db_val(row[4]) if len(row) > 4 else ""
    koneksi = _clean_db_val(row[5]) if len(row) > 5 else ""
    vncpos = _clean_db_val(row[6]) if len(row) > 6 else ""
    vncikios = _clean_db_val(row[7]) if len(row) > 7 else ""

    role = _classify_ip_role({"station": station_raw})
    flag = _flag_for_role(role)
    return {
        "kdcab": gudang,
        "gudang": gudang,
        "toko": kdtk,
        "kdtk": kdtk,
        "nama": nama,
        "nama_toko": nama,
        "ip": ip_val,
        "iptoko": ip_val,
        "station": station_raw.upper(),
        "station_raw": station_raw,
        "is_induk": flag,
        "role": role,
        "koneksi": koneksi,
        "vncpos": vncpos,
        "vncikios": vncikios,
        "versi": "",
    }


def _query_rows_masterip(db_conf, sql_template, params, sql_direct):
    rows_raw = []
    db_name = _get_masterip_db(db_conf)
    if pymysql:
        conn = pymysql.connect(
            host=db_conf.get("host", ""), user=db_conf.get("user", ""),
            password=db_conf.get("password", ""), database=db_name,
            autocommit=True, connect_timeout=10, charset="utf8"
        )
        try:
            with conn.cursor() as cur:
                cur.execute(sql_template, params)
                rows_raw = cur.fetchall()
        finally:
            conn.close()
        return rows_raw, ""

    stdout, err = _run_mysql_cli(db_conf, sql_direct)
    if err:
        return None, err
    for line in (stdout or "").splitlines():
        cols = line.split("\t")
        if len(cols) >= 5:
            rows_raw.append(cols)
    return rows_raw, ""


def _fetch_data_db(db_conf, codes):
    codes = list(dict.fromkeys(x.strip().upper() for x in codes if x.strip()))
    if not codes:
        return {}, ""
    try:
        placeholders = ",".join(["%s"] * len(codes))
        sql_py = (
            f"SELECT TRIM(gudang), TRIM(kdtk), TRIM(nama_toko), TRIM(iptoko), "
            f"TRIM(station), TRIM(koneksi), TRIM(vncpos), TRIM(vncikios) "
            f"FROM {MASTERIP_TABLE} WHERE TRIM(kdtk) IN ({placeholders})"
        )
        quoted = ",".join("'" + _sql_escape(c) + "'" for c in codes)
        sql_cli = (
            f"SELECT TRIM(gudang), TRIM(kdtk), TRIM(nama_toko), TRIM(iptoko), "
            f"TRIM(station), TRIM(koneksi), TRIM(vncpos), TRIM(vncikios) "
            f"FROM {MASTERIP_TABLE} WHERE TRIM(kdtk) IN ({quoted});"
        )
        rows_raw, error = _query_rows_masterip(db_conf, sql_py, codes, sql_cli)
        if error:
            return None, error

        result = {}
        rank_map = {}
        fallback_meta = {}

        for row in rows_raw or []:
            rec = _row_masterip_to_record(row)
            code = rec["toko"]
            if not code:
                continue

            # Kumpulkan metadata non-kosong lintas baris per kdtk
            meta = fallback_meta.setdefault(code, {})
            for k_m in ("kdcab", "nama", "koneksi", "vncpos", "vncikios"):
                if rec.get(k_m) and not meta.get(k_m):
                    meta[k_m] = rec[k_m]

            has_ip = 1 if rec["ip"] else 0
            is_induk_i = 1 if rec["is_induk"] == "1" else 0
            rank = (has_ip, is_induk_i)

            if code not in result or rank > rank_map[code]:
                result[code] = rec
                rank_map[code] = rank

        for code, rec in result.items():
            meta = fallback_meta.get(code) or {}
            for k_m in ("kdcab", "nama", "koneksi", "vncpos", "vncikios"):
                if not rec.get(k_m) and meta.get(k_m):
                    rec[k_m] = meta[k_m]
            rec["gudang"] = rec["kdcab"]
            rec["nama_toko"] = rec["nama"]

        return result, ""
    except FileNotFoundError:
        return None, "PyMySQL belum terpasang dan mysql.exe tidak ditemukan."
    except Exception as exc:
        return None, f"Gagal mengambil data database: {exc}"


def _ping(ip):
    try:
        proc = subprocess.run(["ping", "-n", "2", "-w", "3000", str(ip)],
                              capture_output=True, text=True, timeout=9, creationflags=NO_WINDOW)
        output = (proc.stdout or "") + "\n" + (proc.stderr or "")
        low = output.lower()
        if "ttl=" in low:
            matches = re.findall(r"(?:time|waktu)[=<]\s*([0-9]+ms)", low)
            return True, f"OK ({matches[-1]})" if matches else "OK"
        if "unreachable" in low or "tidak dapat dijangkau" in low:
            return False, "Destination Host Unreachable"
        if "timed out" in low or "batas waktu" in low or "habis" in low:
            return False, "Request Timed Out"
        if "could not find" in low or "tidak dapat menemukan" in low:
            return False, "Host Not Found"
        if "general failure" in low or "kegagalan umum" in low:
            return False, "General Failure"
        lines = [x.strip() for x in output.splitlines() if x.strip()]
        return False, lines[-1] if lines else "Unknown Error"
    except Exception as exc:
        return False, str(exc)


def _sort_ip_key(record):
    """Urutkan: Induk -> Anak (urut nomor station / IP) -> Point Coffee -> Ikiosk."""
    role = _classify_ip_role(record)
    role_order = {"induk": 0, "anak": 1, "point_coffee": 2, "ikiosk": 3}.get(role, 4)

    station = str(record.get("station") or "").strip().upper()
    m_num = re.search(r"(\d+)", station)
    station_key = (0, int(m_num.group(1))) if m_num else (1, station)

    ip_str = str(record.get("ip", "")).strip()
    try:
        ip_num = (0, int(ipaddress.ip_address(ip_str)))
    except ValueError:
        ip_num = (1, ip_str)
    return (role_order, station_key, ip_num)


def _fetch_all_ips_db(db_conf, code):
    """Ambil seluruh record IP VNC (Induk, Anak, Point Coffee, Ikiosk) milik satu kdtk dari research.masterip."""
    normalized = str(code or "").strip().upper()
    if not normalized:
        return [], "Kode toko kosong."
    try:
        sql_py = (
            f"SELECT TRIM(gudang), TRIM(kdtk), TRIM(nama_toko), TRIM(iptoko), "
            f"TRIM(station), TRIM(koneksi), TRIM(vncpos), TRIM(vncikios) "
            f"FROM {MASTERIP_TABLE} WHERE TRIM(kdtk) = %s"
        )
        quoted = "'" + _sql_escape(normalized) + "'"
        sql_cli = (
            f"SELECT TRIM(gudang), TRIM(kdtk), TRIM(nama_toko), TRIM(iptoko), "
            f"TRIM(station), TRIM(koneksi), TRIM(vncpos), TRIM(vncikios) "
            f"FROM {MASTERIP_TABLE} WHERE TRIM(kdtk) = {quoted};"
        )
        rows_raw, error = _query_rows_masterip(db_conf, sql_py, (normalized,), sql_cli)
        if error:
            return [], error

        by_ip = {}
        fallback_meta = {}
        for row in rows_raw or []:
            rec = _row_masterip_to_record(row)
            for k_m in ("kdcab", "nama", "koneksi", "vncpos", "vncikios"):
                if rec.get(k_m) and not fallback_meta.get(k_m):
                    fallback_meta[k_m] = rec[k_m]

            ip_val = rec["ip"]
            if not ip_val:
                continue
            role = rec["role"]
            if not role:
                continue
            if ip_val not in by_ip or role == "induk":
                by_ip[ip_val] = rec

        for rec in by_ip.values():
            for k_m in ("kdcab", "nama", "koneksi", "vncpos", "vncikios"):
                if not rec.get(k_m) and fallback_meta.get(k_m):
                    rec[k_m] = fallback_meta[k_m]
            rec["gudang"] = rec["kdcab"]
            rec["nama_toko"] = rec["nama"]

        records = sorted(by_ip.values(), key=_sort_ip_key)
        return records, ""
    except FileNotFoundError:
        return [], "PyMySQL belum terpasang dan mysql.exe tidak ditemukan."
    except Exception as exc:
        return [], f"Gagal mengambil data database: {exc}"


def lookup_all_ips_by_code(code):
    """Ambil semua record IP toko (Induk, Anak, Ikiosk) berdasarkan kdtk dari research.masterip."""
    normalized = str(code or "").strip().upper()
    if not normalized:
        return [], "Kode toko kosong."
    try:
        _cfg, db_conf = _load_db_config()
        records, error = _fetch_all_ips_db(db_conf, normalized)
        if error:
            return [], error
        if not records:
            return [], f"Kode toko {normalized} tidak ditemukan di database masterip."
        return records, ""
    except Exception as exc:
        return [], f"Gagal membaca konfigurasi/database: {exc}"


def lookup_store_by_code(code):
    """Ambil satu record toko dan IP Induk berdasarkan kdtk dari research.masterip."""
    normalized = str(code or "").strip().upper()
    if not normalized:
        return None, "Kode toko kosong."
    try:
        _cfg, db_conf = _load_db_config()
        records, error = _fetch_data_db(db_conf, [normalized])
        if error:
            return None, error
        record = (records or {}).get(normalized)
        if not record:
            return None, f"Kode toko {normalized} tidak ditemukan di database masterip."
        return record, ""
    except Exception as exc:
        return None, f"Gagal membaca konfigurasi/database: {exc}"


def lookup_store_by_ip(ip_addr):
    """Cari satu record toko berdasarkan iptoko di research.masterip (untuk VNC IP manual)."""
    target_ip = str(ip_addr or "").strip()
    if not target_ip:
        return None, "Alamat IP kosong."
    try:
        ipaddress.ip_address(target_ip)
    except ValueError:
        return None, f"Alamat IP tidak valid: {target_ip}"
    try:
        _cfg, db_conf = _load_db_config()
        sql_py = (
            f"SELECT TRIM(gudang), TRIM(kdtk), TRIM(nama_toko), TRIM(iptoko), "
            f"TRIM(station), TRIM(koneksi), TRIM(vncpos), TRIM(vncikios) "
            f"FROM {MASTERIP_TABLE} WHERE TRIM(iptoko) = %s LIMIT 1"
        )
        quoted = "'" + _sql_escape(target_ip) + "'"
        sql_cli = (
            f"SELECT TRIM(gudang), TRIM(kdtk), TRIM(nama_toko), TRIM(iptoko), "
            f"TRIM(station), TRIM(koneksi), TRIM(vncpos), TRIM(vncikios) "
            f"FROM {MASTERIP_TABLE} WHERE TRIM(iptoko) = {quoted} LIMIT 1;"
        )
        rows_raw, error = _query_rows_masterip(db_conf, sql_py, (target_ip,), sql_cli)
        if error:
            return None, error
        if not rows_raw:
            return None, f"IP {target_ip} tidak ditemukan di database masterip."
        return _row_masterip_to_record(rows_raw[0]), ""
    except FileNotFoundError:
        return None, "PyMySQL belum terpasang dan mysql.exe tidak ditemukan."
    except Exception as exc:
        return None, f"Gagal mencari IP di database: {exc}"


def fetch_vncpos_options():
    """Ambil daftar unik password VNC (POS & iKios) murni dari vnc_password.json."""
    pw_map = load_vnc_passwords()
    pw_list = []
    seen = set()
    for entry in pw_map.values():
        for k in ("pos", "ikios"):
            val = str((entry or {}).get(k) or "").strip()
            if val and val not in seen:
                seen.add(val)
                pw_list.append(val)
    return sorted(pw_list, key=lambda s: s.lower())


# =============================================================================
# 🏪 CRUD DATABASE MYSQL (TAMBAH / UPDATE DATA TOKO DI TABEL research.masterip)
# =============================================================================
def _assign_anak_slots(anak_rows):
    """Petakan daftar baris Anak (kasir_anak / kasir_anak1..5 / 02..06) ke slot anak1..anak5."""
    slots = {}
    leftovers = []
    sorted_anak = sorted(anak_rows, key=_sort_ip_key)
    for rec in sorted_anak:
        st = str(rec.get("station") or "").strip().upper()
        m = re.search(r"(\d+)", st)
        placed = False
        if m:
            num = int(m.group(1))
            if "ANAK" in st and 1 <= num <= 5:
                slot_name = f"anak{num}"
                if slot_name not in slots:
                    slots[slot_name] = rec
                    placed = True
            elif ("ANAK" not in st) and 2 <= num <= 6:
                slot_name = f"anak{num - 1}"
                if slot_name not in slots:
                    slots[slot_name] = rec
                    placed = True
        if not placed:
            leftovers.append(rec)

    for rec in leftovers:
        for idx in range(1, 6):
            slot_name = f"anak{idx}"
            if slot_name not in slots:
                slots[slot_name] = rec
                break
    return slots


def fetch_store_dropdown_options():
    """Ambil daftar Gudang (gudang) dari vnc_password.json + research.masterip; Tipe Koneksi tetap fixed ASTINET / VSAT."""
    gudang_set = list(sorted(load_vnc_passwords().keys()))
    koneksi_set = list(DEFAULT_KONEKSI_OPTIONS)
    try:
        _cfg, db_conf = _load_db_config()
        db_name = _get_masterip_db(db_conf)
        if pymysql:
            conn = pymysql.connect(
                host=db_conf.get("host", ""), user=db_conf.get("user", ""),
                password=db_conf.get("password", ""), database=db_name,
                autocommit=True, connect_timeout=8, charset="utf8"
            )
            try:
                with conn.cursor() as cur:
                    cur.execute(f"SELECT DISTINCT TRIM(gudang) FROM {MASTERIP_TABLE} WHERE gudang IS NOT NULL AND TRIM(gudang) <> '' ORDER BY TRIM(gudang)")
                    for r in cur.fetchall():
                        val = _clean_db_val(r[0]).upper()
                        if val and val not in gudang_set:
                            gudang_set.append(val)
            finally:
                conn.close()
        else:
            out_cab, err_c = _run_mysql_cli(db_conf, f"SELECT DISTINCT TRIM(gudang) FROM {MASTERIP_TABLE} WHERE TRIM(gudang) <> '' ORDER BY TRIM(gudang);")
            if not err_c and out_cab:
                for line in out_cab.splitlines():
                    val = _clean_db_val(line).upper()
                    if val and val not in gudang_set:
                        gudang_set.append(val)
    except Exception:
        pass
    return sorted(gudang_set), koneksi_set


def fetch_store_form_data(code):
    """Ambil data 1 toko dari research.masterip dalam format siap isi form Tambah/Update Toko."""
    normalized = str(code or "").strip().upper()
    if not normalized:
        return None, "Kode toko kosong."
    try:
        _cfg, db_conf = _load_db_config()
        sql_py = (
            f"SELECT TRIM(gudang), TRIM(kdtk), TRIM(nama_toko), TRIM(iptoko), "
            f"TRIM(station), TRIM(koneksi), TRIM(vncpos), TRIM(vncikios) "
            f"FROM {MASTERIP_TABLE} WHERE TRIM(kdtk) = %s"
        )
        quoted = "'" + _sql_escape(normalized) + "'"
        sql_cli = (
            f"SELECT TRIM(gudang), TRIM(kdtk), TRIM(nama_toko), TRIM(iptoko), "
            f"TRIM(station), TRIM(koneksi), TRIM(vncpos), TRIM(vncikios) "
            f"FROM {MASTERIP_TABLE} WHERE TRIM(kdtk) = {quoted};"
        )
        rows_raw, error = _query_rows_masterip(db_conf, sql_py, (normalized,), sql_cli)
        if error:
            return None, error

        form_data = {
            "exists": bool(rows_raw),
            "toko": normalized,
            "nama": "",
            "kdcab": "",
            "koneksi": "",
            "vncpos": "",
            "vncikios": "",
            "induk": "",
            "anak1": "", "anak2": "", "anak3": "", "anak4": "", "anak5": "",
            "ikiosk": "",
            "orig_stations": {},
            "orig_ips": {},
        }
        if not rows_raw:
            return form_data, ""

        anak_rows = []
        for row in rows_raw:
            rec = _row_masterip_to_record(row)
            if rec["kdcab"] and not form_data["kdcab"]:
                form_data["kdcab"] = rec["kdcab"]
            if rec["nama"] and not form_data["nama"]:
                form_data["nama"] = rec["nama"]
            if rec["koneksi"] and not form_data["koneksi"]:
                form_data["koneksi"] = rec["koneksi"].upper()
            if rec["vncpos"] and not form_data["vncpos"]:
                form_data["vncpos"] = rec["vncpos"]
            if rec["vncikios"] and not form_data["vncikios"]:
                form_data["vncikios"] = rec["vncikios"]

            role = rec["role"]
            st_raw = rec["station_raw"]
            ip_val = rec["ip"]

            if role == "induk":
                if ip_val or not form_data["induk"]:
                    form_data["induk"] = ip_val
                    form_data["orig_stations"]["induk"] = st_raw or "KASIR_INDUK"
                    form_data["orig_ips"]["induk"] = ip_val
                if rec["kdcab"]:
                    form_data["kdcab"] = rec["kdcab"]
                if rec["nama"]:
                    form_data["nama"] = rec["nama"]
                if rec["koneksi"]:
                    form_data["koneksi"] = rec["koneksi"].upper()
                if rec["vncpos"]:
                    form_data["vncpos"] = rec["vncpos"]
                if rec["vncikios"]:
                    form_data["vncikios"] = rec["vncikios"]
            elif role == "ikiosk":
                if (ip_val and not form_data["ikiosk"]) or ("ikiosk" not in form_data["orig_stations"]):
                    form_data["ikiosk"] = ip_val
                    form_data["orig_stations"]["ikiosk"] = st_raw or "ikios"
                    form_data["orig_ips"]["ikiosk"] = ip_val
                if rec["vncikios"]:
                    form_data["vncikios"] = rec["vncikios"]
            elif role == "anak":
                if ip_val:
                    anak_rows.append(rec)

        anak_map = _assign_anak_slots(anak_rows)
        for slot_name, rec in anak_map.items():
            form_data[slot_name] = rec["ip"]
            form_data["orig_stations"][slot_name] = rec["station_raw"] or "kasir_anak"
            form_data["orig_ips"][slot_name] = rec["ip"]

        return form_data, ""
    except FileNotFoundError:
        return None, "PyMySQL belum terpasang dan mysql.exe tidak ditemukan."
    except Exception as exc:
        return None, f"Gagal membaca data toko: {exc}"


def _default_value_for_mysql_type(col_type):
    low = str(col_type or "").lower()
    if any(t in low for t in ("int", "decimal", "numeric", "float", "double", "bit")):
        return 0
    if "datetime" in low or "timestamp" in low:
        return time.strftime("%Y-%m-%d %H:%M:%S")
    if "date" in low:
        return time.strftime("%Y-%m-%d")
    return ""


def _inspect_masterip_schema(cur):
    """Periksa struktur kolom & unique index tabel research.masterip agar INSERT/UPDATE/DELETE selalu aman."""
    cur.execute(f"SHOW COLUMNS FROM {MASTERIP_TABLE}")
    cols_info = cur.fetchall()
    col_map = {}
    pk_col = None
    extra_required = {}
    managed_lower = {"kdtk", "nama_toko", "iptoko", "station", "koneksi", "gudang", "vncpos", "vncikios"}

    for row in cols_info:
        cname = str(row[0])
        ctype = str(row[1] or "")
        is_null = str(row[2] or "").upper() == "YES"
        ckey = str(row[3] or "").upper()
        cdefault = row[4]
        cextra = str(row[5] or "").lower()
        low = cname.lower()
        col_map[low] = cname
        if ckey == "PRI" and "auto_increment" in cextra:
            pk_col = cname
        elif pk_col is None and ckey == "PRI" and low not in managed_lower:
            pk_col = cname
        if low not in managed_lower and (not is_null) and (cdefault is None) and ("auto_increment" not in cextra):
            extra_required[cname] = _default_value_for_mysql_type(ctype)

    # Deteksi apakah ada unique key pada (kdtk, station) tanpa iptoko
    station_unique_per_toko = False
    try:
        cur.execute(f"SHOW KEYS FROM {MASTERIP_TABLE} WHERE Non_unique = 0")
        idx_cols = {}
        for krow in cur.fetchall():
            # Table, Non_unique, Key_name, Seq_in_index, Column_name, ...
            if len(krow) >= 5:
                kname = str(krow[2])
                col_n = str(krow[4]).lower()
                idx_cols.setdefault(kname, set()).add(col_n)
        for cols_set in idx_cols.values():
            if {"kdtk", "station"}.issubset(cols_set) and ("iptoko" not in cols_set):
                station_unique_per_toko = True
                break
    except Exception:
        pass

    return col_map, pk_col, extra_required, station_unique_per_toko


def save_store_to_db(payload):
    """Simpan (Tambah baru / Update) data toko ke tabel MySQL `research.masterip` secara transaksional."""
    toko = str(payload.get("toko") or "").strip().upper()
    nama = str(payload.get("nama") or "").strip()
    kdcab = str(payload.get("kdcab") or "").strip().upper()
    koneksi = str(payload.get("koneksi") or "").strip().upper()
    vncpos = str(payload.get("vncpos") or "").strip()
    vncikios = str(payload.get("vncikios") or "").strip()
    orig_stations = dict(payload.get("orig_stations") or {})

    if not toko:
        return False, "Kode Toko wajib diisi."
    if not nama:
        return False, "Nama Toko wajib diisi."
    if not kdcab:
        return False, "Gudang (Kode Cabang) wajib diisi."

    if not vncpos:
        vncpos = get_vnc_password_for_cabang(kdcab, role="pos") or "123"
    if not vncikios:
        vncikios = get_vnc_password_for_cabang(kdcab, role="ikiosk") or "123"

    slot_ips = {}
    used_ips = {}
    for slot_key, _def_st, _flag in MANAGED_SLOTS:
        val = str(payload.get(slot_key) or "").strip()
        if val:
            try:
                norm_ip = str(ipaddress.ip_address(val))
            except ValueError:
                return False, f"Format IP tidak valid pada {slot_key.upper()}: '{val}'"
            if norm_ip in used_ips:
                return False, f"IP {norm_ip} duplikat antara {used_ips[norm_ip].upper()} dan {slot_key.upper()}."
            used_ips[norm_ip] = slot_key
            slot_ips[slot_key] = norm_ip
        else:
            slot_ips[slot_key] = ""

    if not slot_ips["induk"]:
        return False, "IP Induk wajib diisi."

    try:
        _cfg, db_conf = _load_db_config()
    except Exception as exc:
        return False, f"Gagal membaca setup.ini: {exc}"

    db_name = _get_masterip_db(db_conf)

    if pymysql:
        conn = None
        try:
            conn = pymysql.connect(
                host=db_conf.get("host", ""), user=db_conf.get("user", ""),
                password=db_conf.get("password", ""), database=db_name,
                autocommit=False, connect_timeout=10, charset="utf8"
            )
            with conn.cursor() as cur:
                col_map, pk_col, extra_required, station_unique_per_toko = _inspect_masterip_schema(cur)
                c_kdtk = col_map.get("kdtk", "kdtk")
                c_nama = col_map.get("nama_toko", "nama_toko")
                c_ip = col_map.get("iptoko", "iptoko")
                c_station = col_map.get("station", "station")
                c_koneksi = col_map.get("koneksi", "koneksi")
                c_gudang = col_map.get("gudang", "gudang")
                c_vncpos = col_map.get("vncpos")
                c_vncikios = col_map.get("vncikios")

                # Ambil seluruh baris eksisting untuk kdtk ini
                sel_pk = f"`{pk_col}`" if pk_col else "NULL"
                cur.execute(
                    f"SELECT {sel_pk}, TRIM(`{c_ip}`), TRIM(`{c_station}`) "
                    f"FROM {MASTERIP_TABLE} WHERE TRIM(`{c_kdtk}`) = %s",
                    (toko,)
                )
                existing_rows = cur.fetchall()
                is_update = len(existing_rows) > 0

                # Sinkronkan metadata toko ke seluruh baris eksisting toko tersebut
                if is_update:
                    set_meta_parts = [f"`{c_gudang}`=%s", f"`{c_nama}`=%s", f"`{c_koneksi}`=%s"]
                    set_meta_vals = [kdcab, nama, koneksi]
                    if c_vncpos:
                        set_meta_parts.append(f"`{c_vncpos}`=%s")
                        set_meta_vals.append(vncpos)
                    if c_vncikios:
                        set_meta_parts.append(f"`{c_vncikios}`=%s")
                        set_meta_vals.append(vncikios)
                    set_meta_vals.append(toko)
                    cur.execute(
                        f"UPDATE {MASTERIP_TABLE} SET {', '.join(set_meta_parts)} WHERE TRIM(`{c_kdtk}`) = %s",
                        set_meta_vals
                    )

                # Kelompokkan baris eksisting berdasarkan peran
                existing_by_slot = {}
                anak_existing = []
                for r in existing_rows:
                    pk_val = r[0]
                    ip_old = _clean_db_val(r[1])
                    st_old_raw = _clean_db_val(r[2])
                    rec_meta = {
                        "pk": pk_val,
                        "ip": ip_old,
                        "station": st_old_raw.upper(),
                        "station_raw": st_old_raw,
                    }
                    role = _classify_ip_role(rec_meta)
                    if role == "induk":
                        if "induk" not in existing_by_slot or (ip_old and not existing_by_slot["induk"]["ip"]):
                            existing_by_slot["induk"] = rec_meta
                    elif role == "ikiosk":
                        if "ikiosk" not in existing_by_slot or (ip_old and not existing_by_slot["ikiosk"]["ip"]):
                            existing_by_slot["ikiosk"] = rec_meta
                    elif role == "anak":
                        anak_existing.append(rec_meta)

                anak_assigned = _assign_anak_slots(anak_existing)
                existing_by_slot.update(anak_assigned)

                used_station_names = set()
                for slot_key, default_station, _flag_val in MANAGED_SLOTS:
                    new_ip = slot_ips[slot_key]
                    old_rec = existing_by_slot.get(slot_key)
                    station_use = (
                        (old_rec["station_raw"] if old_rec and old_rec.get("station_raw") else None)
                        or orig_stations.get(slot_key)
                        or default_station
                    )
                    if station_unique_per_toko and station_use.lower() in used_station_names:
                        m_idx = re.search(r"(\d+)$", slot_key)
                        suffix_num = m_idx.group(1) if m_idx else "2"
                        station_use = f"{default_station}{suffix_num}"

                    if new_ip:
                        used_station_names.add(station_use.lower())
                        if old_rec:
                            upd_parts = [
                                f"`{c_gudang}`=%s", f"`{c_nama}`=%s", f"`{c_ip}`=%s",
                                f"`{c_station}`=%s", f"`{c_koneksi}`=%s"
                            ]
                            upd_vals = [kdcab, nama, new_ip, station_use, koneksi]
                            if c_vncpos:
                                upd_parts.append(f"`{c_vncpos}`=%s")
                                upd_vals.append(vncpos)
                            if c_vncikios:
                                upd_parts.append(f"`{c_vncikios}`=%s")
                                upd_vals.append(vncikios)

                            if pk_col and old_rec["pk"] is not None:
                                upd_vals.append(old_rec["pk"])
                                cur.execute(
                                    f"UPDATE {MASTERIP_TABLE} SET {', '.join(upd_parts)} WHERE `{pk_col}`=%s",
                                    upd_vals
                                )
                            else:
                                upd_vals.extend([toko, old_rec["station_raw"], old_rec["ip"]])
                                cur.execute(
                                    f"UPDATE {MASTERIP_TABLE} SET {', '.join(upd_parts)} "
                                    f"WHERE TRIM(`{c_kdtk}`)=%s AND TRIM(`{c_station}`)=%s "
                                    f"AND COALESCE(TRIM(`{c_ip}`), '')=%s LIMIT 1",
                                    upd_vals
                                )
                        else:
                            ins_cols = [c_kdtk, c_nama, c_ip, c_station, c_koneksi, c_gudang]
                            ins_vals = [toko, nama, new_ip, station_use, koneksi, kdcab]
                            if c_vncpos:
                                ins_cols.append(c_vncpos)
                                ins_vals.append(vncpos)
                            if c_vncikios:
                                ins_cols.append(c_vncikios)
                                ins_vals.append(vncikios)
                            for ex_col, ex_val in extra_required.items():
                                ins_cols.append(ex_col)
                                ins_vals.append(ex_val)
                            cols_sql = ", ".join(f"`{c}`" for c in ins_cols)
                            ph_sql = ", ".join(["%s"] * len(ins_vals))
                            cur.execute(f"INSERT INTO {MASTERIP_TABLE} ({cols_sql}) VALUES ({ph_sql})", ins_vals)
                    else:
                        if old_rec and slot_key != "induk":
                            if pk_col and old_rec["pk"] is not None:
                                cur.execute(f"DELETE FROM {MASTERIP_TABLE} WHERE `{pk_col}`=%s", (old_rec["pk"],))
                            else:
                                cur.execute(
                                    f"DELETE FROM {MASTERIP_TABLE} WHERE TRIM(`{c_kdtk}`)=%s "
                                    f"AND TRIM(`{c_station}`)=%s AND COALESCE(TRIM(`{c_ip}`), '')=%s LIMIT 1",
                                    (toko, old_rec["station_raw"], old_rec["ip"])
                                )

            conn.commit()
            aksi_teks = "diperbarui" if is_update else "ditambahkan"
            return True, f"Data toko {toko} ({nama}) berhasil {aksi_teks} ke {db_name}.{MASTERIP_TABLE}."
        except Exception as exc:
            if conn:
                try:
                    conn.rollback()
                except Exception:
                    pass
            return False, f"Gagal menyimpan ke MySQL: {exc}"
        finally:
            if conn:
                conn.close()

    # Fallback CLI mysql.exe jika PyMySQL belum terpasang
    try:
        form_old, err_old = fetch_store_form_data(toko)
        if err_old:
            return False, err_old
        is_update = bool(form_old and form_old.get("exists"))
        stmts = ["START TRANSACTION;"]
        e_toko = _sql_escape(toko)
        e_nama = _sql_escape(nama)
        e_cab = _sql_escape(kdcab)
        e_kon = _sql_escape(koneksi)
        e_vpos = _sql_escape(vncpos)
        e_vik = _sql_escape(vncikios)

        if is_update:
            stmts.append(
                f"UPDATE {MASTERIP_TABLE} SET gudang='{e_cab}', nama_toko='{e_nama}', "
                f"koneksi='{e_kon}', vncpos='{e_vpos}', vncikios='{e_vik}' WHERE TRIM(kdtk)='{e_toko}';"
            )
        old_st_map = (form_old or {}).get("orig_stations") or {}
        old_ip_map = (form_old or {}).get("orig_ips") or {}
        for slot_key, default_station, _flag_val in MANAGED_SLOTS:
            new_ip = slot_ips[slot_key]
            has_old_row = slot_key in old_st_map
            old_ip = old_ip_map.get(slot_key, (form_old or {}).get(slot_key, ""))
            st_use = old_st_map.get(slot_key) or orig_stations.get(slot_key) or default_station
            e_st = _sql_escape(st_use)
            e_ip = _sql_escape(new_ip)
            e_old_ip = _sql_escape(old_ip)
            if new_ip:
                if has_old_row:
                    stmts.append(
                        f"UPDATE {MASTERIP_TABLE} SET gudang='{e_cab}', nama_toko='{e_nama}', "
                        f"iptoko='{e_ip}', koneksi='{e_kon}', vncpos='{e_vpos}', vncikios='{e_vik}' "
                        f"WHERE TRIM(kdtk)='{e_toko}' AND TRIM(station)='{e_st}' "
                        f"AND COALESCE(TRIM(iptoko), '')='{e_old_ip}' LIMIT 1;"
                    )
                else:
                    stmts.append(
                        f"INSERT INTO {MASTERIP_TABLE} (kdtk, nama_toko, iptoko, station, koneksi, gudang, vncpos, vncikios) "
                        f"VALUES ('{e_toko}', '{e_nama}', '{e_ip}', '{e_st}', '{e_kon}', '{e_cab}', '{e_vpos}', '{e_vik}');"
                    )
            elif has_old_row and slot_key != "induk":
                stmts.append(
                    f"DELETE FROM {MASTERIP_TABLE} WHERE TRIM(kdtk)='{e_toko}' AND TRIM(station)='{e_st}' "
                    f"AND COALESCE(TRIM(iptoko), '')='{e_old_ip}' LIMIT 1;"
                )
        stmts.append("COMMIT;")
        _, err_cli = _run_mysql_cli(db_conf, " ".join(stmts))
        if err_cli:
            return False, err_cli
        aksi_teks = "diperbarui" if is_update else "ditambahkan"
        return True, f"Data toko {toko} ({nama}) berhasil {aksi_teks} ke {db_name}.{MASTERIP_TABLE}."
    except FileNotFoundError:
        return False, "PyMySQL belum terpasang dan mysql.exe tidak ditemukan."
    except Exception as exc:
        return False, f"Gagal menyimpan ke MySQL: {exc}"


def ping_ip_replies(ip, count=4):
    """Ping singkat dan kembalikan maksimal beberapa baris Reply/hasil."""
    target = str(ip or "").strip()
    if not target:
        return False, ["IP Induk kosong."]
    try:
        proc = subprocess.run(
            ["ping", "-n", str(max(1, min(int(count), 4))), "-w", "1000", target],
            capture_output=True, text=True, timeout=7, creationflags=NO_WINDOW
        )
        output = (proc.stdout or "") + "\n" + (proc.stderr or "")
        lines = [line.strip() for line in output.splitlines() if line.strip()]
        replies = [line for line in lines if (
            re.search(r"\bTTL=", line, re.IGNORECASE)
            or re.search(r"^Reply from\b", line, re.IGNORECASE)
            or re.search(r"^Balasan dari\b", line, re.IGNORECASE)
        )]
        if replies:
            return True, replies[:4]
        errors = [line for line in lines if re.search(
            r"timed out|batas waktu|unreachable|tidak dapat dijangkau|destination host|general failure|kegagalan umum",
            line, re.IGNORECASE
        )]
        return False, (errors or lines[-4:] or ["Tidak ada balasan dari host."])[:4]
    except subprocess.TimeoutExpired:
        return False, ["Ping timeout: host tidak merespons dalam 7 detik."]
    except Exception as exc:
        return False, [f"Gagal menjalankan ping: {exc}"]


def launch_ping_console(ip, store_code, count=5):
    """Buka CMD baru; jalankan ping satu per satu dan tutup otomatis setelah N paket."""
    raw_ip = str(ip or "").strip()
    if not raw_ip:
        raise ValueError("IP Induk toko kosong.")
    try:
        target = str(ipaddress.ip_address(raw_ip))
    except ValueError:
        raise ValueError(f"Alamat IP tidak valid: {raw_ip}")

    jumlah = max(1, min(int(count), 5))
    kode_aman = re.sub(r"[^A-Za-z0-9_-]", "", str(store_code or "TOKO")) or "TOKO"
    judul = f"PING: {kode_aman} - IP: {target}"[:120]

    if os.name == "nt":
        command = f'title {judul} & ping -n {jumlah} -w 1000 {target}'
        return subprocess.Popen(
            ["cmd.exe", "/c", command],
            creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0x00000010)
        )

    return subprocess.Popen(["ping", "-c", str(jumlah), target], start_new_session=True)


def launch_vnc_for_store(record, co_code=None, role=None):
    """Buka satu sesi VNC; baca password murni per gudang dari vnc_password.json (kecuali override manual)."""
    if not record:
        raise ValueError("Data toko tidak tersedia.")
    ip = _clean_db_val(record.get("ip", "") or record.get("iptoko", ""))
    if not ip:
        raise ValueError("IP toko kosong.")

    # Prioritaskan kode gudang aktual milik toko (kdcab/gudang), baru fallback ke co_code (bersihkan tanda kurung/panah)
    cab = (
        _normalize_cabang_code(record.get("kdcab", ""))
        or _normalize_cabang_code(record.get("gudang", ""))
        or _normalize_cabang_code(co_code)
    )
    ip_role = str(role or record.get("role") or _classify_ip_role(record) or "").strip().lower()

    if record.get("manual_vnc_pw"):
        password = _clean_db_val(record.get("vncikios") if ip_role == "ikiosk" else record.get("vncpos"))
        if not password:
            password = _clean_db_val(record.get("vncpos") or record.get("vncikios"))
    else:
        password = get_vnc_password_for_cabang(cab, role=ip_role)

    if not password:
        jenis_lbl = "iKios" if ip_role == "ikiosk" else "POS"
        raise ValueError(
            f"Password VNC {jenis_lbl} untuk gudang '{cab or '-'}' belum terdaftar di vnc_password.json.\n"
            f"Tambahkan melalui menu Password VNC terlebih dahulu."
        )

    exe = os.path.join(APP_DIR, "vncviewer.exe")
    if not os.path.isfile(exe):
        exe = "vncviewer.exe"

    jenis_koneksi = record.get("jenis_koneksi", record.get("koneksi", ""))
    vnc_cfg = _get_vnc_config_path(jenis_koneksi)
    scale_arg = f"{VNC_SCALE_PERCENT}/100"
    if vnc_cfg and os.path.isfile(vnc_cfg):
        cmd = [exe, "-config", vnc_cfg, ip, "-password", password, "-scale", scale_arg]
    else:
        cmd = [exe, ip, "-password", password, "-scale", scale_arg]

    return subprocess.Popen(cmd, creationflags=NO_WINDOW)


def _apply_dark_ttk_style(widget):
    style = ttk.Style(widget)
    try:
        style.theme_use("clam")
    except tk.TclError:
        pass
    style.configure(
        "Remote.TButton", background=BG_BTN, foreground=FG_BTN,
        font=("Segoe UI", 9, "bold"), borderwidth=0, padding=5
    )
    style.map(
        "Remote.TButton",
        background=[("active", BG_BTN_HOVER), ("pressed", ACCENT_COLOR), ("disabled", "#232433")],
        foreground=[("disabled", "#6c7086")]
    )
    style.configure(
        "Remote.Horizontal.TProgressbar", background=ACCENT_COLOR,
        troughcolor=BG_PANEL, bordercolor=BORDER_COLOR, thickness=10
    )
    style.configure(
        "RemoteDark.TCombobox",
        fieldbackground=BG_PANEL, background=BG_BTN, foreground=FG_TEXT,
        arrowcolor=ACCENT_COLOR, bordercolor=BORDER_COLOR, lightcolor=BORDER_COLOR,
        darkcolor=BORDER_COLOR, insertcolor=FG_TEXT
    )
    style.map(
        "RemoteDark.TCombobox",
        fieldbackground=[("readonly", BG_PANEL), ("focus", BG_PANEL)],
        foreground=[("readonly", FG_TEXT), ("focus", FG_TEXT)],
        background=[("active", BG_BTN_HOVER)]
    )


def _style_flat_button(parent, text, command, bg=BG_BTN, fg=FG_BTN, hover=BG_BTN_HOVER, padx=8, pady=4, font=("Segoe UI", 9, "bold"), width=None):
    kwargs = dict(
        text=text, command=command, bg=bg, fg=fg,
        activebackground=hover, activeforeground=fg,
        disabledforeground="#6c7086",
        font=font, bd=0, relief="flat", padx=padx, pady=pady, cursor="hand2"
    )
    if width is not None:
        kwargs["width"] = width
    btn = tk.Button(parent, **kwargs)
    btn._base_bg = bg
    btn._hover_bg = hover

    def on_enter(_e, b=btn):
        if str(b.cget("state")) != "disabled":
            b.configure(bg=b._hover_bg)

    def on_leave(_e, b=btn):
        b.configure(bg=b._base_bg)

    btn.bind("<Enter>", on_enter)
    btn.bind("<Leave>", on_leave)
    return btn


# =============================================================================
# 📡 PANEL REMOTE MASAL (EMBEDDED SLIDE / STANDALONE)
# =============================================================================
class RemoteMasalPanel(tk.Frame):
    """Panel Remote Masal terintegrasi (bisa dipasang di slide drawer maupun Toplevel)."""

    def __init__(self, parent, on_close=None, initial_codes=None, auto_start=False, auto_vnc=False):
        _refresh_palette_from_theme()
        super().__init__(parent, bg=BG_MAIN, bd=0, highlightthickness=0)
        _init_files()
        self.on_close = on_close
        self.events = queue.Queue()
        self.stop_event = threading.Event()
        self.running = False
        self.last_data = []
        self.auto_vnc_after_ping = bool(auto_vnc)
        self._build_ui()
        if initial_codes:
            self.set_codes(initial_codes)
        elif os.path.exists(TOKO_FILE):
            try:
                with open(TOKO_FILE, "r", encoding="utf-8") as f:
                    self.txt_toko.insert("1.0", f.read())
            except OSError:
                pass
        self.after(40, self._process_events)
        if auto_start:
            self.after(250, self.start_ping)

    def set_codes(self, codes):
        self.txt_toko.delete("1.0", tk.END)
        teks = "\n".join(codes) if isinstance(codes, (list, tuple)) else str(codes or "")
        self.txt_toko.insert("1.0", teks)

    def _dialog_parent(self):
        try:
            return self.winfo_toplevel()
        except Exception:
            return self

    def _build_ui(self):
        _apply_dark_ttk_style(self)

        # Header panel slide
        header = tk.Frame(self, bg=BG_CARD, height=40, bd=0, highlightthickness=0)
        header.pack(fill="x", padx=8, pady=(8, 4))
        header.pack_propagate(False)

        tk.Label(
            header, text="📡  REMOTE MASAL - FAST EDITION",
            bg=BG_CARD, fg=ACCENT_COLOR, font=("Segoe UI", 11, "bold"), anchor="w"
        ).pack(side="left", padx=12)

        if self.on_close:
            _style_flat_button(
                header, text="➖", command=self.on_close,
                bg="#45475a", fg="white", hover="#585b70", padx=8, pady=2
            ).pack(side="right", padx=(4, 8), pady=6)

        body = tk.Frame(self, bg=BG_MAIN, bd=0, highlightthickness=0)
        body.pack(fill="both", expand=True, padx=8, pady=(2, 8))

        right = tk.Frame(body, bg=BG_MAIN, width=205)
        right.pack(side="right", fill="y", padx=(8, 0))
        right.pack_propagate(False)

        controls = tk.Frame(right, bg=BG_MAIN)
        controls.pack(side="bottom", fill="x")
        controls.columnconfigure(0, weight=1, uniform="rm_ctl")
        controls.columnconfigure(1, weight=1, uniform="rm_ctl")

        self.btn_start = _style_flat_button(
            controls, text="▶ START", command=self.start_ping,
            bg=OK_COLOR, fg="black", hover="#8be9fd", pady=5
        )
        self.btn_start.grid(row=0, column=0, sticky="ew", padx=(0, 3), pady=(0, 5))

        self.btn_stop = _style_flat_button(
            controls, text="■ STOP", command=self.stop_ping,
            bg="#451e28", fg=ERROR_COLOR, hover="#5c2635", pady=5
        )
        self.btn_stop.configure(state="disabled")
        self.btn_stop.grid(row=0, column=1, sticky="ew", padx=(3, 0), pady=(0, 5))

        self.btn_setup = _style_flat_button(
            controls, text="⚙ SETUP", command=self.open_setup,
            bg=BG_BTN, fg=FG_BTN, hover=BG_BTN_HOVER, pady=5
        )
        self.btn_setup.grid(row=1, column=0, sticky="ew", padx=(0, 3), pady=(0, 5))

        self.btn_export = _style_flat_button(
            controls, text="📄 EXPORT", command=self.export_data,
            bg=BG_BTN, fg=FG_BTN, hover=BG_BTN_HOVER, pady=5
        )
        self.btn_export.grid(row=1, column=1, sticky="ew", padx=(3, 0), pady=(0, 5))

        self.btn_vnc = _style_flat_button(
            controls, text="🖥️  REMOTE VNC", command=self.remote_vnc,
            bg=ACCENT_COLOR, fg="black", hover="#b4cffa", pady=6
        )
        self.btn_vnc.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(0, 6))

        self.progress = ttk.Progressbar(
            controls, orient="horizontal", mode="determinate",
            style="Remote.Horizontal.TProgressbar"
        )
        self.progress.grid(row=3, column=0, columnspan=2, sticky="ew", pady=(2, 0))

        input_box = tk.LabelFrame(
            right, text=" INPUT KODETOKO ", bg=BG_MAIN, fg=ACCENT_COLOR,
            font=("Segoe UI", 9, "bold"), bd=1, relief="solid",
            highlightthickness=1, highlightbackground=BORDER_COLOR
        )
        input_box.pack(side="top", fill="both", expand=True, pady=(0, 8))

        tools = tk.Frame(input_box, bg=BG_MAIN)
        tools.pack(fill="x", padx=5, pady=(4, 2))
        _style_flat_button(
            tools, text="CLEAR", command=self.clear_input,
            bg=BG_BTN, fg=ERROR_COLOR, hover="#451e28", padx=8, pady=2, font=("Segoe UI", 8, "bold")
        ).pack(side="right")

        self.txt_toko = scrolledtext.ScrolledText(
            input_box, bg=BG_PANEL, fg=FG_TEXT, insertbackground=FG_TEXT,
            font=("Consolas", 10), width=18, borderwidth=0,
            highlightthickness=1, highlightbackground=BORDER_COLOR
        )
        self.txt_toko.pack(fill="both", expand=True, padx=5, pady=(2, 5))

        left = tk.Frame(body, bg=BG_MAIN)
        left.pack(side="left", fill="both", expand=True)

        log_box = tk.LabelFrame(
            left, text=" LOG PING & KONEKSI ", bg=BG_MAIN, fg=ACCENT_COLOR,
            font=("Segoe UI", 9, "bold"), bd=1, relief="solid",
            highlightthickness=1, highlightbackground=BORDER_COLOR
        )
        log_box.pack(fill="both", expand=True)

        self.txt_log = scrolledtext.ScrolledText(
            log_box, bg=BG_PANEL, fg=FG_TEXT, insertbackground=FG_TEXT,
            font=("Consolas", 9), width=46, borderwidth=0,
            highlightthickness=1, highlightbackground=BORDER_COLOR, state="disabled"
        )
        self.txt_log.pack(fill="both", expand=True, padx=5, pady=5)
        for tag, color in {
            "DEFAULT": FG_TEXT, "INFO": ACCENT_COLOR, "OK": OK_COLOR,
            "WARN": WARN_COLOR, "ERROR": ERROR_COLOR
        }.items():
            self.txt_log.tag_config(tag, foreground=color)

    def _log(self, message, tag="DEFAULT"):
        self.events.put(("LOG", message, tag))

    def _process_events(self):
        if not self.winfo_exists():
            return
        try:
            while True:
                event = self.events.get_nowait()
                kind = event[0]
                if kind == "LOG":
                    self.txt_log.configure(state="normal")
                    self.txt_log.insert(tk.END, event[1] + "\n", event[2])
                    self.txt_log.see(tk.END)
                    self.txt_log.configure(state="disabled")
                elif kind == "PROGRESS_INIT":
                    self.progress.configure(maximum=max(1, event[1]), value=0)
                elif kind == "PROGRESS":
                    self.progress["value"] = event[1]
                elif kind == "VNC_ERROR_EXE":
                    messagebox.showerror(
                        "Error VNC",
                        "vncviewer.exe tidak ditemukan. Letakkan file tersebut di folder aplikasi.",
                        parent=self._dialog_parent()
                    )
                elif kind == "VNC_DONE":
                    if not self.running:
                        self.btn_vnc.configure(state="normal", text="🖥️  REMOTE VNC")
                elif kind == "DONE":
                    self.running = False
                    self.btn_start.configure(state="normal", text="▶ START")
                    self.btn_stop.configure(state="disabled", text="■ STOP")
                    self.btn_setup.configure(state="normal")
                    self.btn_export.configure(state="normal")
                    self.btn_vnc.configure(state="normal", text="🖥️  REMOTE VNC")
                    if self.auto_vnc_after_ping:
                        self.auto_vnc_after_ping = False
                        self.after(150, self.remote_vnc)
        except queue.Empty:
            pass
        self.after(40, self._process_events)

    def start_ping(self):
        if self.running:
            return
        codes = [x.strip().upper() for x in self.txt_toko.get("1.0", tk.END).splitlines() if x.strip()]
        if not codes:
            messagebox.showwarning("Input Kosong", "Masukkan minimal satu kode toko.", parent=self._dialog_parent())
            return
        self.running = True
        self.stop_event.clear()
        self.last_data = []
        self.btn_start.configure(state="disabled", text="PROSES...")
        self.btn_stop.configure(state="normal", text="■ STOP")
        self.btn_setup.configure(state="disabled")
        self.btn_export.configure(state="disabled")
        self.btn_vnc.configure(state="disabled")
        self.txt_log.configure(state="normal")
        self.txt_log.delete("1.0", tk.END)
        self.txt_log.configure(state="disabled")
        try:
            with open(TOKO_FILE, "w", encoding="utf-8") as f:
                f.write("\n".join(codes) + "\n")
        except OSError:
            pass
        threading.Thread(target=self._ping_batch, args=(codes,), daemon=True).start()

    def _ping_batch(self, codes):
        try:
            _, db_conf = _load_db_config()
            db_lbl = f"{_get_masterip_db(db_conf)}.{MASTERIP_TABLE}"
            self._log(f"Memeriksa DB {db_lbl} menggunakan {'PyMySQL' if pymysql else 'mysql.exe'}...", "INFO")
            db_data, error = _fetch_data_db(db_conf, codes)
            if error:
                self._log(error, "ERROR")
                return
            self._log(f"Memulai pengecekan paralel ({len(codes)} toko)...", "INFO")
            self.events.put(("PROGRESS_INIT", len(codes)))
            lock = threading.Lock()
            completed = 0
            results = []

            def check_one(code):
                if self.stop_event.is_set():
                    return {"kdcab": "-", "toko": code, "nama": "DIBATALKAN", "ip": "-", "koneksi": "OFFLINE", "jenis_koneksi": "", "vncpos": "", "vncikios": "", "log": "Dibatalkan"}
                row = db_data.get(code)
                if not row:
                    return {"kdcab": "-", "toko": code, "nama": "TIDAK ADA DI DB", "ip": "-", "koneksi": "OFFLINE", "jenis_koneksi": "", "vncpos": "", "vncikios": "", "log": "Tidak ada di database"}
                cab, name, ip, is_induk = row["kdcab"], row["nama"], row["ip"], row["is_induk"]
                jenis_koneksi = str(row.get("koneksi", "") or "").strip().upper()
                vncpos = row.get("vncpos", "")
                vncikios = row.get("vncikios", "")
                if str(is_induk) != "1":
                    return {"kdcab": cab, "toko": code, "nama": name, "ip": ip or "-", "koneksi": "OFFLINE", "jenis_koneksi": jenis_koneksi, "vncpos": vncpos, "vncikios": vncikios, "log": "Tidak ada IP Induk"}
                if not ip or str(ip).upper() == "NULL":
                    return {"kdcab": cab, "toko": code, "nama": name, "ip": "-", "koneksi": "OFFLINE", "jenis_koneksi": jenis_koneksi, "vncpos": vncpos, "vncikios": vncikios, "log": "IP Induk Kosong"}
                online, feedback = _ping(ip)
                return {
                    "kdcab": cab, "toko": code, "nama": name, "ip": ip,
                    "koneksi": "ONLINE" if online else "OFFLINE",
                    "jenis_koneksi": jenis_koneksi,
                    "vncpos": vncpos,
                    "vncikios": vncikios,
                    "log": feedback
                }

            with ThreadPoolExecutor(max_workers=5) as pool:
                futures = {pool.submit(check_one, code): code for code in codes}
                for future in as_completed(futures):
                    if self.stop_event.is_set():
                        break
                    item = future.result()
                    with lock:
                        results.append(item)
                        completed += 1
                    tag = "OK" if item["koneksi"] == "ONLINE" else ("WARN" if "database" in item["log"].lower() else "ERROR")
                    jk = item.get("jenis_koneksi", "")
                    konek_tag = f" [{jk}]" if jk else ""
                    self._log(f"{item['toko']} ({item['ip']}){konek_tag} : {item['log']}", tag)
                    self.events.put(("PROGRESS", completed))

            self.last_data = sorted(results, key=lambda x: (x["kdcab"], x["toko"]))
            online_count = sum(1 for x in self.last_data if x["koneksi"] == "ONLINE")
            offline_count = len(self.last_data) - online_count
            self._log("\n======== PENGUJIAN " + ("DIBATALKAN" if self.stop_event.is_set() else "SELESAI") + " ========", "INFO")
            self._log(f"ONLINE (OK)     : {online_count}", "OK")
            self._log(f"OFFLINE         : {offline_count}", "ERROR" if offline_count else "INFO")
        except Exception as exc:
            self._log(f"Kesalahan proses ping: {exc}", "ERROR")
        finally:
            self.events.put(("DONE",))

    def stop_ping(self):
        self.stop_event.set()
        self.btn_stop.configure(state="disabled", text="Batal...")
        self._log("[!] Perintah pembatalan diterima.", "WARN")

    def remote_vnc(self):
        if not self.last_data:
            messagebox.showwarning("Peringatan", "Jalankan START/Ping terlebih dahulu agar IP toko tersedia.", parent=self._dialog_parent())
            return
        online = [x for x in self.last_data if x.get("koneksi") == "ONLINE"]
        if not online:
            messagebox.showwarning("Peringatan", "Tidak ada toko ONLINE untuk di-remote.", parent=self._dialog_parent())
            return
        if not messagebox.askyesno(
            "Konfirmasi VNC Massal",
            f"Akan membuka VNC untuk {len(online)} toko ONLINE sesuai tipe koneksi masing-masing.\n\nLanjutkan?",
            parent=self._dialog_parent()
        ):
            return

        self.btn_vnc.configure(state="disabled", text="MEMBUKA VNC...")
        threading.Thread(target=self._worker_remote_vnc, args=(list(online),), daemon=True).start()

    def _worker_remote_vnc(self, online_items):
        self._log("\n[VNC] Membuka VNC Massal sesuai tipe koneksi toko...", "INFO")
        launched = 0
        for item in online_items:
            jenis_k = str(item.get("jenis_koneksi", "") or "").strip().upper()
            try:
                launch_vnc_for_store(item, co_code=item.get("kdcab"), role="induk")
                launched += 1
                if _is_vsat_connection(jenis_k):
                    mode_tag = f" [{jenis_k} -> VSAT/BW]"
                elif jenis_k:
                    mode_tag = f" [{jenis_k} -> NORMAL]"
                else:
                    mode_tag = " [NORMAL]"
                self._log(f"[VNC] {item['toko']} ({item['ip']}){mode_tag} berhasil dipanggil.", "OK")
                time.sleep(0.45)
            except FileNotFoundError:
                self._log("[ERROR] vncviewer.exe tidak ditemukan di folder aplikasi/PATH.", "ERROR")
                self.events.put(("VNC_ERROR_EXE",))
                break
            except ValueError as ve:
                self._log(f"[VNC] {item['toko']}: {ve}", "WARN")
            except Exception as exc:
                self._log(f"[VNC] Gagal membuka {item['toko']}: {exc}", "ERROR")
        self._log(f"[VNC] Selesai. Sesi dipanggil: {launched}.", "INFO")
        self.events.put(("VNC_DONE",))

    def export_data(self):
        if not self.last_data:
            messagebox.showwarning("Peringatan", "Belum ada hasil ping untuk diexport.", parent=self._dialog_parent())
            return
        try:
            with open(EXPORT_FILE, "w", encoding="utf-8") as f:
                for item in self.last_data:
                    f.write("{kdcab:<6} {toko:<10} {nama:<28} {ip:<16} {jk:<10} {status:<9} {log}\n".format(
                        kdcab=item["kdcab"], toko=item["toko"], nama=item["nama"][:27], ip=item["ip"],
                        jk=item.get("jenis_koneksi", "-") or "-",
                        status=item["koneksi"], log=item["log"]
                    ))
            subprocess.Popen(["notepad.exe", EXPORT_FILE], creationflags=NO_WINDOW)
        except Exception as exc:
            messagebox.showerror("Error", f"Gagal export: {exc}", parent=self._dialog_parent())

    def clear_input(self):
        self.txt_toko.delete("1.0", tk.END)

    def open_setup(self):
        try:
            cfg, db = _load_db_config()
        except Exception as exc:
            messagebox.showerror("Setup DB", str(exc), parent=self._dialog_parent())
            return
        dlg_parent = self._dialog_parent()
        top = tk.Toplevel(dlg_parent)
        top.title("Setup DB (research.masterip)")
        root_app = dlg_parent.winfo_toplevel() if dlg_parent is not None else None
        if hasattr(root_app, "posisikan_popup_samping_compact"):
            root_app.posisikan_popup_samping_compact(top, 360, 230)
        else:
            top.geometry("360x230")
        top.resizable(False, False)
        top.configure(bg=BG_MAIN)
        top.transient(self._dialog_parent())
        top.grab_set()
        fields = [("IP", "host"), ("User", "user"), ("Password", "password"), ("Schema DB", "db")]
        entries = {}
        for i, (label, key) in enumerate(fields):
            tk.Label(top, text=label, bg=BG_MAIN, fg=FG_TEXT, font=("Segoe UI", 9)).grid(row=i, column=0, sticky="w", padx=15, pady=6)
            ent = tk.Entry(top, bg=BG_PANEL, fg=FG_TEXT, insertbackground=FG_TEXT, relief="solid")
            ent.grid(row=i, column=1, padx=15, pady=6, sticky="ew")
            init_val = _get_masterip_db(db) if key == "db" else db.get(key, "")
            ent.insert(0, init_val)
            if key == "password":
                ent.config(show="*")
            entries[key] = ent
        top.columnconfigure(1, weight=1)

        def save():
            for key, ent in entries.items():
                cfg["DATABASE"][key] = ent.get().strip()
            with open(SETUP_FILE, "w", encoding="utf-8") as f:
                cfg.write(f)
            messagebox.showinfo("Sukses", "Konfigurasi database berhasil disimpan!", parent=top)
            top.destroy()

        _style_flat_button(top, text="💾 SAVE", command=save, bg=OK_COLOR, fg="black", hover="#8be9fd", padx=18, pady=5).grid(row=len(fields), column=0, columnspan=2, pady=15)


# =============================================================================
# 🏪 PANEL FORM TAMBAH / UPDATE TOKO (SLIDE DISAMPING SIDEBAR -> research.masterip)
# =============================================================================
class StoreFormPanel(tk.Frame):
    """Panel slide Tambah / Update data toko MySQL (research.masterip)."""

    def __init__(self, parent, on_close=None, on_saved=None):
        _refresh_palette_from_theme()
        super().__init__(parent, bg=BG_MAIN, bd=0, highlightthickness=0)
        _init_files()
        self.on_close = on_close
        self.on_saved = on_saved
        self.orig_stations = {}
        self.loaded_kode = ""
        self.is_existing = False
        self._busy = False
        self._saving = False
        self._req_token = 0
        self._build_ui()
        threading.Thread(target=self._load_dropdown_options_bg, daemon=True).start()

    def _dialog_parent(self):
        try:
            return self.winfo_toplevel()
        except Exception:
            return self

    def _build_ui(self):
        _apply_dark_ttk_style(self)

        # Header panel
        header = tk.Frame(self, bg=BG_CARD, height=40, bd=0, highlightthickness=0)
        header.pack(fill="x", padx=8, pady=(8, 4))
        header.pack_propagate(False)

        self.lbl_title = tk.Label(
            header, text="🏪  TAMBAH / UPDATE TOKO",
            bg=BG_CARD, fg=ACCENT_COLOR, font=("Segoe UI", 11, "bold"), anchor="w"
        )
        self.lbl_title.pack(side="left", padx=10)

        if self.on_close:
            _style_flat_button(
                header, text="➖", command=self.on_close,
                bg="#45475a", fg="white", hover="#585b70", padx=8, pady=2
            ).pack(side="right", padx=(4, 8), pady=6)

        self.lbl_badge = tk.Label(
            header, text="BARU", bg=OK_COLOR, fg="black",
            font=("Segoe UI", 8, "bold"), padx=6, pady=1
        )
        self.lbl_badge.pack(side="right", padx=4, pady=9)

        # Area form utama
        form_wrap = tk.Frame(self, bg=BG_MAIN, bd=0, highlightthickness=0)
        form_wrap.pack(fill="both", expand=True, padx=12, pady=(6, 4))
        form_wrap.columnconfigure(1, weight=1)

        def make_entry(parent_f, width=None):
            kw = dict(
                bg=BG_PANEL, fg=FG_TEXT, insertbackground=FG_TEXT,
                font=("Consolas", 10), bd=0, relief="flat",
                highlightthickness=1, highlightbackground=BORDER_COLOR, highlightcolor=ACCENT_COLOR
            )
            if width is not None:
                kw["width"] = width
            return tk.Entry(parent_f, **kw)

        # Baris 0: Kode Toko + Tombol CEK + RESET
        tk.Label(form_wrap, text="Kode Toko", bg=BG_MAIN, fg=FG_TEXT, font=("Segoe UI", 9, "bold"), anchor="w").grid(
            row=0, column=0, sticky="w", pady=4, padx=(0, 10)
        )
        row_kode = tk.Frame(form_wrap, bg=BG_MAIN)
        row_kode.grid(row=0, column=1, sticky="ew", pady=4)
        self.ent_kode = make_entry(row_kode, width=14)
        self.ent_kode.pack(side="left", fill="x", expand=True, ipady=4, padx=(0, 5))
        self.ent_kode.bind("<Return>", lambda _e: self.cek_kode_toko())

        self.btn_cek = _style_flat_button(
            row_kode, text="🔍 CEK", command=self.cek_kode_toko,
            bg=ACCENT_COLOR, fg="black", hover="#b4cffa", padx=10, pady=3, font=("Segoe UI", 8, "bold")
        )
        self.btn_cek.pack(side="left", padx=(0, 4))

        _style_flat_button(
            row_kode, text="BARU", command=self.reset_form,
            bg=BG_BTN, fg=FG_TEXT, hover=BG_BTN_HOVER, padx=8, pady=3, font=("Segoe UI", 8, "bold")
        ).pack(side="left")

        # Baris 1: Nama Toko
        tk.Label(form_wrap, text="Nama Toko", bg=BG_MAIN, fg=FG_TEXT, font=("Segoe UI", 9, "bold"), anchor="w").grid(
            row=1, column=0, sticky="w", pady=4, padx=(0, 10)
        )
        self.ent_nama = make_entry(form_wrap)
        self.ent_nama.grid(row=1, column=1, sticky="ew", pady=4, ipady=4)

        # Baris 2: Gudang (Kode Cabang)
        tk.Label(form_wrap, text="Gudang", bg=BG_MAIN, fg=FG_TEXT, font=("Segoe UI", 9, "bold"), anchor="w").grid(
            row=2, column=0, sticky="w", pady=4, padx=(0, 10)
        )
        self.var_gudang = tk.StringVar(value="")
        self.cmb_gudang = ttk.Combobox(
            form_wrap, textvariable=self.var_gudang,
            values=sorted(VNC_PASSWORDS_POS.keys()),
            style="RemoteDark.TCombobox", font=("Consolas", 10)
        )
        self.cmb_gudang.grid(row=2, column=1, sticky="ew", pady=4, ipady=2)
        self.cmb_gudang.bind("<<ComboboxSelected>>", self._on_gudang_selected)

        # Pemisah bagian Input Data IP
        sep = tk.Frame(form_wrap, bg=BG_MAIN)
        sep.grid(row=3, column=0, columnspan=2, sticky="ew", pady=(8, 4))
        tk.Label(
            sep, text="INPUT DATA IP TOKO (research.masterip)", bg=BG_MAIN, fg=WARN_COLOR,
            font=("Segoe UI", 9, "bold"), anchor="w"
        ).pack(side="left")
        tk.Frame(sep, bg="#313244", height=1).pack(side="left", fill="x", expand=True, padx=(8, 0))

        # Baris 4..10: Induk, Anak 1..5, Ikiosk
        ip_fields = [
            ("induk", "Induk *"),
            ("anak1", "Anak 1"),
            ("anak2", "Anak 2"),
            ("anak3", "Anak 3"),
            ("anak4", "Anak 4"),
            ("anak5", "Anak 5"),
            ("ikiosk", "Ikiosk"),
        ]
        self.ip_entries = {}
        for idx_offset, (key, label) in enumerate(ip_fields, start=4):
            lbl_color = OK_COLOR if key == "induk" else FG_TEXT
            tk.Label(form_wrap, text=label, bg=BG_MAIN, fg=lbl_color, font=("Segoe UI", 9, "bold"), anchor="w").grid(
                row=idx_offset, column=0, sticky="w", pady=3, padx=(0, 10)
            )
            ent = make_entry(form_wrap)
            ent.grid(row=idx_offset, column=1, sticky="ew", pady=3, ipady=3)
            self.ip_entries[key] = ent

        # Baris 11: Tipe Koneksi
        tk.Label(form_wrap, text="Tipe Koneksi", bg=BG_MAIN, fg=ACCENT_COLOR, font=("Segoe UI", 9, "bold"), anchor="w").grid(
            row=11, column=0, sticky="w", pady=(6, 4), padx=(0, 10)
        )
        self.var_koneksi = tk.StringVar(value="ASTINET")
        self.cmb_koneksi = ttk.Combobox(
            form_wrap, textvariable=self.var_koneksi,
            values=list(DEFAULT_KONEKSI_OPTIONS),
            state="readonly",
            style="RemoteDark.TCombobox", font=("Consolas", 10)
        )
        self.cmb_koneksi.grid(row=11, column=1, sticky="ew", pady=(6, 4), ipady=2)

        # Baris 12: Password VNC (vncpos & vncikios)
        tk.Label(form_wrap, text="VNC POS / iKios", bg=BG_MAIN, fg=WARN_COLOR, font=("Segoe UI", 9, "bold"), anchor="w").grid(
            row=12, column=0, sticky="w", pady=4, padx=(0, 10)
        )
        row_vnc_pw = tk.Frame(form_wrap, bg=BG_MAIN)
        row_vnc_pw.grid(row=12, column=1, sticky="ew", pady=4)
        row_vnc_pw.columnconfigure(0, weight=1)
        row_vnc_pw.columnconfigure(1, weight=1)

        self.var_vncpos = tk.StringVar(value="")
        default_vncpos_vals = sorted(set(VNC_PASSWORDS_POS.values()), key=lambda s: s.lower())
        self.ent_vncpos = ttk.Combobox(
            row_vnc_pw, textvariable=self.var_vncpos,
            values=default_vncpos_vals,
            style="RemoteDark.TCombobox", font=("Consolas", 10)
        )
        self.ent_vncpos.grid(row=0, column=0, sticky="ew", ipady=2, padx=(0, 4))
        self.ent_vncikios = make_entry(row_vnc_pw)
        self.ent_vncikios.grid(row=0, column=1, sticky="ew", ipady=3, padx=(4, 0))

        # Status bar ringkas
        self.lbl_status = tk.Label(
            form_wrap,
            text="Ketik Kode Toko lalu tekan Enter/CEK untuk cek data di research.masterip, atau langsung isi untuk tambah baru.",
            bg=BG_MAIN, fg=FG_MUTED, font=("Segoe UI", 8), anchor="w", justify="left", wraplength=375
        )
        self.lbl_status.grid(row=13, column=0, columnspan=2, sticky="ew", pady=(5, 4))

        # Footer tombol aksi
        footer = tk.Frame(self, bg=BG_CARD, bd=0, highlightthickness=0)
        footer.pack(fill="x", side="bottom", padx=8, pady=(4, 8))
        footer.columnconfigure(0, weight=2)
        footer.columnconfigure(1, weight=1)

        self.btn_simpan = _style_flat_button(
            footer, text="💾  SIMPAN KE MASTERIP", command=self.simpan_data,
            bg=OK_COLOR, fg="black", hover="#8be9fd", pady=7, font=("Segoe UI", 9, "bold")
        )
        self.btn_simpan.grid(row=0, column=0, sticky="ew", padx=(8, 4), pady=8)

        self.btn_batal = _style_flat_button(
            footer, text="✖  BATAL", command=self._aksi_batal,
            bg=BG_BTN, fg=FG_TEXT, hover=BG_BTN_HOVER, pady=7, font=("Segoe UI", 9, "bold")
        )
        self.btn_batal.grid(row=0, column=1, sticky="ew", padx=(4, 8), pady=8)

    def _on_gudang_selected(self, _event=None):
        cab = _normalize_cabang_code(self.var_gudang.get())
        if not cab:
            return
        if (not self.is_existing) or (not self.ent_vncpos.get().strip()):
            pw_p = get_vnc_password_for_cabang(cab, role="pos")
            if pw_p:
                self.ent_vncpos.delete(0, tk.END)
                self.ent_vncpos.insert(0, pw_p)
        if (not self.is_existing) or (not self.ent_vncikios.get().strip()):
            pw_i = get_vnc_password_for_cabang(cab, role="ikiosk")
            if pw_i:
                self.ent_vncikios.delete(0, tk.END)
                self.ent_vncikios.insert(0, pw_i)

    def _load_dropdown_options_bg(self):
        gudangs, _koneksis = fetch_store_dropdown_options()
        vncpos_vals = fetch_vncpos_options()

        def apply_opts():
            if not self.winfo_exists():
                return
            self.cmb_gudang.configure(values=gudangs)
            self.cmb_koneksi.configure(values=list(DEFAULT_KONEKSI_OPTIONS))
            if vncpos_vals and hasattr(self, "ent_vncpos") and self.ent_vncpos.winfo_exists():
                self.ent_vncpos.configure(values=vncpos_vals)

        self.after(0, apply_opts)

    def _set_status(self, text, color=FG_MUTED):
        if self.winfo_exists() and self.lbl_status.winfo_exists():
            self.lbl_status.configure(text=text, fg=color)

    def _set_mode_badge(self, is_update, kode=""):
        self.is_existing = bool(is_update)
        if not self.winfo_exists():
            return
        if is_update:
            self.lbl_title.configure(text=f"✏  UPDATE TOKO ({kode})")
            self.lbl_badge.configure(text="UPDATE", bg=WARN_COLOR, fg="black")
        else:
            self.lbl_title.configure(text="🏪  TAMBAH TOKO BARU")
            self.lbl_badge.configure(text="BARU", bg=OK_COLOR, fg="black")

    def reset_form(self, keep_kode=""):
        # Batalkan hasil query cek_kode_toko sebelumnya agar tidak menimpa form baru
        self._req_token += 1
        self._busy = False
        self.orig_stations = {}
        self.loaded_kode = ""
        if hasattr(self, "btn_cek") and self.btn_cek.winfo_exists():
            self.btn_cek.configure(state="normal", text="🔍 CEK")
        self.ent_kode.delete(0, tk.END)
        if keep_kode:
            self.ent_kode.insert(0, str(keep_kode).strip().upper())
        self.ent_nama.delete(0, tk.END)
        self.var_gudang.set("")
        for ent in self.ip_entries.values():
            ent.delete(0, tk.END)
        self.var_koneksi.set("ASTINET")
        self.ent_vncpos.delete(0, tk.END)
        self.ent_vncikios.delete(0, tk.END)
        self._set_mode_badge(False)
        self._set_status("Mode Tambah Toko Baru (research.masterip). Lengkapi data lalu klik SIMPAN.", FG_MUTED)
        self.ent_kode.focus_set()

    def load_store(self, kode=""):
        kode_u = str(kode or "").strip().upper()
        if not kode_u:
            self.reset_form()
            return
        self.reset_form(keep_kode=kode_u)
        self.cek_kode_toko()

    def cek_kode_toko(self):
        if self._saving:
            return
        kode = self.ent_kode.get().strip().upper()
        if not kode:
            self._set_status("Masukkan Kode Toko terlebih dahulu.", WARN_COLOR)
            return
        self._req_token += 1
        req_token = self._req_token
        self.ent_kode.delete(0, tk.END)
        self.ent_kode.insert(0, kode)
        self._busy = True
        self.btn_cek.configure(state="disabled", text="...")
        self._set_status(f"Memeriksa data {kode} di research.masterip...", ACCENT_COLOR)

        def worker():
            data, err = fetch_store_form_data(kode)

            def done():
                if req_token != self._req_token or not self.winfo_exists():
                    return
                self._busy = False
                self.btn_cek.configure(state="normal", text="🔍 CEK")
                if err:
                    self._set_status(err, ERROR_COLOR)
                    return
                self.orig_stations = dict(data.get("orig_stations") or {})
                self.ent_nama.delete(0, tk.END)
                self.ent_nama.insert(0, data.get("nama", ""))
                self.var_gudang.set(data.get("kdcab", ""))
                for key, ent in self.ip_entries.items():
                    ent.delete(0, tk.END)
                    val = data.get(key, "")
                    if val:
                        ent.insert(0, val)
                kon_db = str(data.get("koneksi", "") or "").strip().upper()
                self.var_koneksi.set("VSAT" if _is_vsat_connection(kon_db) else "ASTINET")
                self.ent_vncpos.delete(0, tk.END)
                if data.get("vncpos"):
                    self.ent_vncpos.insert(0, data.get("vncpos"))
                self.ent_vncikios.delete(0, tk.END)
                if data.get("vncikios"):
                    self.ent_vncikios.insert(0, data.get("vncikios"))
                if data.get("exists"):
                    self.loaded_kode = kode
                    self._set_mode_badge(True, kode)
                    self._set_status(f"Data {kode} ditemukan di masterip. Ubah field yang perlu lalu klik SIMPAN.", OK_COLOR)
                else:
                    self.loaded_kode = ""
                    self._set_mode_badge(False)
                    self._set_status(f"Kode {kode} belum terdaftar di masterip. Lengkapi form untuk menambah toko baru.", WARN_COLOR)
                    self.ent_nama.focus_set()

            self.after(0, done)

        threading.Thread(target=worker, daemon=True).start()

    def simpan_data(self):
        if self._saving:
            return
        toko_val = self.ent_kode.get().strip().upper()
        orig_map = dict(self.orig_stations) if (toko_val and toko_val == self.loaded_kode) else {}
        payload = {
            "toko": toko_val,
            "nama": self.ent_nama.get().strip(),
            "kdcab": self.var_gudang.get().strip().upper(),
            "koneksi": "VSAT" if _is_vsat_connection(self.var_koneksi.get()) else "ASTINET",
            "vncpos": self.ent_vncpos.get().strip(),
            "vncikios": self.ent_vncikios.get().strip(),
            "orig_stations": orig_map,
        }
        for key, ent in self.ip_entries.items():
            payload[key] = ent.get().strip()

        self._req_token += 1
        self._busy = False
        self._saving = True
        self.btn_simpan.configure(state="disabled", text="MENYIMPAN...")
        self._set_status(f"Menyimpan data {payload['toko']} ke research.masterip...", ACCENT_COLOR)

        def worker():
            ok, msg = save_store_to_db(payload)

            def done():
                self._saving = False
                if not self.winfo_exists():
                    return
                self.btn_simpan.configure(state="normal", text="💾  SIMPAN KE MASTERIP")
                if not ok:
                    self._set_status(msg, ERROR_COLOR)
                    messagebox.showwarning("Simpan Toko", msg, parent=self._dialog_parent())
                    return

                self.loaded_kode = payload["toko"]
                self._set_mode_badge(True, payload["toko"])
                self._set_status(msg, OK_COLOR)
                if callable(self.on_saved):
                    try:
                        self.on_saved(payload["toko"], {
                            "kdcab": payload["kdcab"],
                            "gudang": payload["kdcab"],
                            "toko": payload["toko"],
                            "kdtk": payload["toko"],
                            "nama": payload["nama"],
                            "nama_toko": payload["nama"],
                            "ip": payload["induk"],
                            "iptoko": payload["induk"],
                            "station": "KASIR_INDUK",
                            "is_induk": "1",
                            "role": "induk",
                            "koneksi": payload["koneksi"],
                            "vncpos": payload["vncpos"] or VNC_PASSWORDS_POS.get(payload["kdcab"], "123"),
                            "vncikios": payload["vncikios"] or VNC_PASSWORDS_IKIOS.get(payload["kdcab"], "123"),
                            "versi": "",
                        })
                    except Exception:
                        pass
                # Refresh pilihan dropdown di background jika ada gudang/koneksi baru
                threading.Thread(target=self._load_dropdown_options_bg, daemon=True).start()

            self.after(0, done)

        threading.Thread(target=worker, daemon=True).start()

    def _aksi_batal(self):
        if callable(self.on_close):
            self.on_close()


class RemoteTokoWindow:
    """Wrapper Toplevel opsional untuk kompatibilitas pemanggilan standalone."""

    def __init__(self, parent, initial_codes=None, auto_start=False, auto_vnc=False):
        _refresh_palette_from_theme()
        _init_files()
        self.parent = parent
        self.win = tk.Toplevel(parent)
        self.win.title("PING TOKO - FAST EDITION")
        root_app = parent.winfo_toplevel() if parent is not None else None
        if hasattr(root_app, "posisikan_popup_samping_compact"):
            root_app.posisikan_popup_samping_compact(self.win, 680, 480)
        else:
            self.win.geometry("680x480")
        self.win.minsize(580, 420)
        self.win.configure(bg=BG_MAIN)
        self.win.transient(parent)
        self.win.protocol("WM_DELETE_WINDOW", self.close)
        self.panel = RemoteMasalPanel(
            self.win, on_close=self.close,
            initial_codes=initial_codes, auto_start=auto_start, auto_vnc=auto_vnc
        )
        self.panel.pack(fill="both", expand=True)

    def close(self):
        self.panel.stop_event.set()
        try:
            self.win.destroy()
        except tk.TclError:
            pass


def open_remote_toko(parent, initial_codes=None, auto_start=False, auto_vnc=False):
    """Buka jendela Remote Toko sebagai Toplevel di atas dashboard."""
    return RemoteTokoWindow(parent, initial_codes, auto_start, auto_vnc)
# =============================================================================
# 🔑 MANAJER PASSWORD VNC PER GUDANG (vnc_password.json) — DUAL THEME (DARK/LIGHT)
# =============================================================================
def open_vnc_password_manager(parent, on_changed=None):
    """Buka jendela pengaturan Daftar Password VNC per Gudang (cabang | pos | ikios) -> vnc_password.json."""
    try:
        import theme as _th
        bg_main = _th.c("BG_MAIN")
        bg_surf = _th.c("BG_SURFACE")
        bg_card = _th.c("BG_CARD")
        bg_in = _th.c("BG_INPUT")
        bg_elev = _th.c("BG_ELEVATED")
        bg_hov = _th.c("BG_HOVER")
        brd_def = _th.c("BORDER_DEFAULT")
        txt_pri = _th.c("TEXT_PRIMARY")
        txt_sec = _th.c("TEXT_SECONDARY")
        txt_mut = _th.c("TEXT_MUTED")
        acc = _th.c("ACCENT")
        acc_hov = _th.c("ACCENT_HOVER")
        suc = _th.c("SUCCESS")
        suc_hov = _th.c("SUCCESS_HOVER")
        dng_bg = _th.c("DANGER_BG")
        dng_txt = _th.c("DANGER_TEXT")
        dng_brd = _th.c("DANGER_BORDER")
    except Exception:
        bg_main, bg_surf, bg_card, bg_in = BG_MAIN, BG_PANEL, BG_CARD, BG_PANEL
        bg_elev, bg_hov, brd_def = BG_BTN, BG_BTN_HOVER, BORDER_COLOR
        txt_pri, txt_sec, txt_mut = FG_TEXT, FG_TEXT, FG_MUTED
        acc, acc_hov, suc, suc_hov = ACCENT_COLOR, "#2563eb", OK_COLOR, "#15803d"
        dng_bg, dng_txt, dng_brd = "#2d171c", ERROR_COLOR, "#642833"

    # Cegah duplikat jendela
    existing = getattr(parent, "_vnc_pw_manager_win", None)
    if existing is not None:
        try:
            if existing.winfo_exists():
                existing.lift()
                existing.focus_force()
                return existing
        except Exception:
            pass

    win = tk.Toplevel(parent)
    win.title("Password VNC per Gudang (vnc_password.json)")
    w_w, w_h = 460, 520
    root_app = parent.winfo_toplevel() if parent is not None else None
    if hasattr(root_app, "posisikan_popup_samping_compact"):
        root_app.posisikan_popup_samping_compact(win, w_w, w_h)
    else:
        try:
            parent.update_idletasks()
            px = max(20, parent.winfo_x() + (parent.winfo_width() // 2) - (w_w // 2))
            py = max(20, parent.winfo_y() + (parent.winfo_height() // 2) - (w_h // 2))
            win.geometry(f"{w_w}x{w_h}+{px}+{py}")
        except Exception:
            win.geometry(f"{w_w}x{w_h}")
    win.minsize(420, 440)
    win.configure(bg=bg_main)
    win.transient(parent)
    win.attributes("-topmost", True)
    try:
        parent._vnc_pw_manager_win = win
    except Exception:
        pass

    # Header
    hdr = tk.Frame(win, bg=bg_surf, height=46, bd=0, highlightthickness=0)
    hdr.pack(fill="x", side="top")
    hdr.pack_propagate(False)
    tk.Label(
        hdr, text="Password VNC per Gudang",
        bg=bg_surf, fg=txt_pri, font=("Segoe UI", 11, "bold"), anchor="w"
    ).pack(side="left", padx=14, pady=10)
    tk.Label(
        hdr, text="vnc_password.json",
        bg=bg_elev, fg=txt_mut, font=("Consolas", 8, "bold"), padx=7, pady=2
    ).pack(side="right", padx=14, pady=12)
    tk.Frame(win, height=1, bg=brd_def).pack(fill="x")

    # Form Input (Cabang, POS, Ikios)
    frm = tk.Frame(win, bg=bg_card, bd=0, highlightthickness=1, highlightbackground=brd_def)
    frm.pack(fill="x", padx=12, pady=(10, 8))
    frm.columnconfigure(1, weight=1)

    def make_inp(master_f):
        return tk.Entry(
            master_f, bg=bg_in, fg=txt_pri, insertbackground=txt_pri,
            font=("Consolas", 10), bd=0, relief="flat",
            highlightthickness=1, highlightbackground=brd_def, highlightcolor=acc
        )

    tk.Label(frm, text="Cabang", bg=bg_card, fg=txt_sec, font=("Segoe UI", 9, "bold"), anchor="w").grid(
        row=0, column=0, sticky="w", padx=(12, 10), pady=(10, 4)
    )
    ent_cab = make_inp(frm)
    ent_cab.grid(row=0, column=1, sticky="ew", padx=(0, 8), pady=(10, 4), ipady=4)

    tk.Label(frm, text="POS", bg=bg_card, fg=txt_sec, font=("Segoe UI", 9, "bold"), anchor="w").grid(
        row=1, column=0, sticky="w", padx=(12, 10), pady=4
    )
    ent_pos = make_inp(frm)
    ent_pos.grid(row=1, column=1, sticky="ew", padx=(0, 8), pady=4, ipady=4)

    tk.Label(frm, text="Ikios", bg=bg_card, fg=txt_sec, font=("Segoe UI", 9, "bold"), anchor="w").grid(
        row=2, column=0, sticky="w", padx=(12, 10), pady=(4, 10)
    )
    ent_ik = make_inp(frm)
    ent_ik.grid(row=2, column=1, sticky="ew", padx=(0, 8), pady=(4, 10), ipady=4)

    col_btn = tk.Frame(frm, bg=bg_card)
    col_btn.grid(row=0, column=2, rowspan=3, sticky="ns", padx=(0, 10), pady=10)

    # Bar cari cepat
    bar_cari = tk.Frame(win, bg=bg_main)
    bar_cari.pack(fill="x", padx=12, pady=(0, 6))
    tk.Label(bar_cari, text="Daftar Password", bg=bg_main, fg=txt_sec, font=("Segoe UI", 9, "bold")).pack(side="left")
    var_cari = tk.StringVar(value="")
    ent_cari = make_inp(bar_cari)
    ent_cari.configure(textvariable=var_cari, width=18)
    ent_cari.pack(side="right", ipady=3)
    tk.Label(bar_cari, text="Cari:", bg=bg_main, fg=txt_mut, font=("Segoe UI", 8)).pack(side="right", padx=(0, 5))

    # Tabel Treeview (Cabang | POS | Ikios)
    tbl_wrap = tk.Frame(win, bg=bg_card, highlightthickness=1, highlightbackground=brd_def)
    tbl_wrap.pack(fill="both", expand=True, padx=12, pady=(0, 8))

    st_tv = ttk.Style(win)
    try:
        st_tv.theme_use("clam")
    except tk.TclError:
        pass
    st_tv.configure(
        "VncPw.Treeview",
        background=bg_card, fieldbackground=bg_card, foreground=txt_pri,
        rowheight=26, font=("Consolas", 10), borderwidth=0
    )
    st_tv.map("VncPw.Treeview", background=[("selected", acc)], foreground=[("selected", "#ffffff")])
    st_tv.configure(
        "VncPw.Treeview.Heading",
        background=bg_elev, foreground=txt_sec,
        font=("Segoe UI", 9, "bold"), relief="flat", borderwidth=0
    )
    st_tv.map("VncPw.Treeview.Heading", background=[("active", bg_hov)])

    cols = ("cabang", "pos", "ikios")
    tree = ttk.Treeview(tbl_wrap, columns=cols, show="headings", style="VncPw.Treeview", selectmode="browse")
    tree.heading("cabang", text="Cabang", anchor="w")
    tree.heading("pos", text="POS", anchor="w")
    tree.heading("ikios", text="Ikios", anchor="w")
    tree.column("cabang", width=85, minwidth=70, anchor="w", stretch=False)
    tree.column("pos", width=165, minwidth=110, anchor="w", stretch=True)
    tree.column("ikios", width=165, minwidth=110, anchor="w", stretch=True)

    sb = ttk.Scrollbar(tbl_wrap, orient="vertical", command=tree.yview)
    tree.configure(yscrollcommand=sb.set)
    tree.pack(side="left", fill="both", expand=True)
    sb.pack(side="right", fill="y")

    lbl_stat = tk.Label(win, text="", bg=bg_main, fg=txt_mut, font=("Segoe UI", 8), anchor="w")
    lbl_stat.pack(fill="x", padx=12, pady=(0, 8))

    def refresh_table(select_cab=""):
        q = var_cari.get().strip().upper()
        for iid in tree.get_children():
            tree.delete(iid)
        pw_map = load_vnc_passwords(force_reload=True)
        shown = 0
        for cab, info in sorted(pw_map.items()):
            pos_v = info.get("pos", "")
            ik_v = info.get("ikios", "")
            if q and (q not in cab.upper()) and (q not in pos_v.upper()) and (q not in ik_v.upper()):
                continue
            tree.insert("", "end", iid=cab, values=(cab, pos_v, ik_v))
            shown += 1
        lbl_stat.configure(text=f"Total {shown} gudang terdaftar di vnc_password.json (klik baris untuk edit).", fg=txt_mut)
        if select_cab and tree.exists(select_cab):
            tree.selection_set(select_cab)
            tree.see(select_cab)

    def clear_form():
        ent_cab.delete(0, tk.END)
        ent_pos.delete(0, tk.END)
        ent_ik.delete(0, tk.END)
        for sel in tree.selection():
            tree.selection_remove(sel)
        ent_cab.focus_set()

    def on_select(_e=None):
        sel = tree.selection()
        if not sel:
            return
        vals = tree.item(sel[0], "values")
        if len(vals) >= 3:
            ent_cab.delete(0, tk.END)
            ent_cab.insert(0, vals[0])
            ent_pos.delete(0, tk.END)
            ent_pos.insert(0, vals[1])
            ent_ik.delete(0, tk.END)
            ent_ik.insert(0, vals[2])

    def aksi_simpan(_e=None):
        cab = _normalize_cabang_code(ent_cab.get())
        pos_v = ent_pos.get().strip()
        ik_v = ent_ik.get().strip()
        if not cab:
            lbl_stat.configure(text="Kode Cabang/Gudang tidak boleh kosong (contoh: G020).", fg=dng_txt)
            ent_cab.focus_set()
            return
        if not pos_v and not ik_v:
            lbl_stat.configure(text="Isi minimal password POS atau Ikios.", fg=dng_txt)
            ent_pos.focus_set()
            return
        try:
            upsert_vnc_password(cab, pos_v, ik_v or pos_v)
            refresh_table(select_cab=cab)
            lbl_stat.configure(text=f"Tersimpan: {cab} (POS: {pos_v or ik_v} | Ikios: {ik_v or pos_v})", fg=suc)
            if callable(on_changed):
                try:
                    on_changed()
                except Exception:
                    pass
        except Exception as exc:
            lbl_stat.configure(text=f"Gagal menyimpan: {exc}", fg=dng_txt)

    def aksi_hapus():
        cab = _normalize_cabang_code(ent_cab.get())
        if not cab:
            sel = tree.selection()
            if sel:
                cab = sel[0]
        if not cab:
            lbl_stat.configure(text="Pilih baris gudang yang ingin dihapus.", fg=dng_txt)
            return
        if not messagebox.askyesno("Hapus Password VNC", f"Hapus password gudang '{cab}' dari vnc_password.json?", parent=win):
            return
        delete_vnc_password(cab)
        clear_form()
        refresh_table()
        lbl_stat.configure(text=f"Gudang {cab} dihapus dari vnc_password.json.", fg=txt_sec)
        if callable(on_changed):
            try:
                on_changed()
            except Exception:
                pass

    _style_flat_button(
        col_btn, text="Simpan", command=aksi_simpan,
        bg=acc, fg="#ffffff", hover=acc_hov, padx=14, pady=4, width=8
    ).pack(fill="x", pady=(0, 4))

    _style_flat_button(
        col_btn, text="Hapus", command=aksi_hapus,
        bg=dng_bg, fg=dng_txt, hover=bg_hov, padx=14, pady=4, width=8
    ).pack(fill="x", pady=(0, 4))

    _style_flat_button(
        col_btn, text="Baru", command=clear_form,
        bg=bg_elev, fg=txt_sec, hover=bg_hov, padx=14, pady=4, width=8
    ).pack(fill="x")

    tree.bind("<<TreeviewSelect>>", on_select)
    ent_cab.bind("<Return>", lambda _e: ent_pos.focus_set())
    ent_pos.bind("<Return>", lambda _e: ent_ik.focus_set())
    ent_ik.bind("<Return>", aksi_simpan)
    var_cari.trace_add("write", lambda *_a: refresh_table())
    win.bind("<Escape>", lambda _e: win.destroy())

    refresh_table()
    ent_cab.focus_set()
    return win
# compact-popup-sync
