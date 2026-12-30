import os
import sys
import re
import json
import time
from datetime import datetime
import hashlib
import queue
import threading
import html as html_lib
import tkinter as tk
from urllib.parse import urlparse, urljoin
import requests
import customtkinter as ctk
from bs4 import BeautifulSoup
import theme
from constants import (
    APP_DIR,
    MASALAH_SERING_FILE,
    CABANG_NAMA_MAP,
    CABANG_TUJUAN_REDIRECT,
    DEFAULT_CABANG_TIDAK_BISA_RELASI,
    DEFAULT_CABANG_RULES_RELASI,
    DEFAULT_CABANG_RULES_PARALEL,
    normalisasi_kode_cabang,
    nama_cabang_dari_kode,
    kode_cabang_dari_nama,
)

_RE_TBODY_OUTBOUND = re.compile(r"<tbody\b[^>]*ui-datatable-data[^>]*>.*?</tbody>", re.IGNORECASE | re.DOTALL)
MASALAH_SERING_LOCK = threading.RLock()

MASALAH_CABANG_SERING = [
    "Koneksi Komputer induk / anak",
    "PDA / WDCP (Cek Masalah)",
    "CCTV Online (Software)",
    "EDC Online",
    "Printer Kecil Sales (Cek Masalah)",
    "Printer Besar Toko (Cek Masalah)",
]

MASALAH_HO_SERING = [
    "Invalid password",
    "Prodmast belum ada",
    "Prodmast belum ada (toko baru)",
    "DT3 corrupt",
]

MASALAH_HO_SD7_SERING = []

OPSI_CABANG_TIDAK_BISA_RELASI = "🚫 Cabang ini tidak bisa direlasi"

# Seluruh cabang kini dapat direlasi maupun dibuatkan Paralel CO (kecuali yang diset blokir di aturan cabang).
CABANG_BISA_RELASI = set(CABANG_NAMA_MAP.keys())


def _norm_text(teks):
    return re.sub(r"\s+", " ", str(teks or "").strip()).lower()


def _norm_alnum(teks):
    """Normalisasi tanpa tanda baca (/, -, (, ), dll.) agar beda spasi di sekitar '/' tetap cocok."""
    return re.sub(r"[^a-z0-9]+", " ", str(teks or "").lower()).strip()


def _norm_tokens(teks):
    return [t for t in _norm_alnum(teks).split() if t]


def _dedup_list_masalah(items):
    hasil = []
    seen = set()
    for x in items or []:
        s = re.sub(r"\s+", " ", str(x or "").strip())
        k = _norm_alnum(s)
        if s and k and k not in seen:
            seen.add(k)
            hasil.append(s)
    return hasil


def _template_key(grup_key, nama_masalah):
    return f"{str(grup_key or '').strip().upper()}::{_norm_alnum(nama_masalah)}"


def load_masalah_sering():
    """Baca daftar 'Sering Digunakan', template deskripsi, dan field tersimpan dari masalah_sering.json."""
    defaults = {
        "CABANG": list(MASALAH_CABANG_SERING),
        "HO_SD4": list(MASALAH_HO_SERING),
        "HO_SD7": list(MASALAH_HO_SD7_SERING),
        "TEMPLATES": {},
        "CO_BARU_FIELDS": {},
        "AUTO_KDTK": True,
        "CABANG_REDIRECT_CUSTOM": {},
        "CABANG_TIDAK_BISA_RELASI": list(DEFAULT_CABANG_TIDAK_BISA_RELASI),
    }
    with MASALAH_SERING_LOCK:
        if not os.path.isfile(MASALAH_SERING_FILE):
            return {
                "CABANG": list(defaults["CABANG"]),
                "HO_SD4": list(defaults["HO_SD4"]),
                "HO_SD7": list(defaults["HO_SD7"]),
                "TEMPLATES": {},
                "CO_BARU_FIELDS": {},
                "AUTO_KDTK": True,
                "CABANG_REDIRECT_CUSTOM": {},
                "CABANG_TIDAK_BISA_RELASI": list(DEFAULT_CABANG_TIDAK_BISA_RELASI),
            }
        try:
            with open(MASALAH_SERING_FILE, "r", encoding="utf-8-sig") as f:
                raw = json.load(f)
            if not isinstance(raw, dict):
                return {
                    "CABANG": list(defaults["CABANG"]),
                    "HO_SD4": list(defaults["HO_SD4"]),
                    "HO_SD7": list(defaults["HO_SD7"]),
                    "TEMPLATES": {},
                    "CO_BARU_FIELDS": {},
                    "AUTO_KDTK": True,
                    "CABANG_REDIRECT_CUSTOM": {},
                    "CABANG_TIDAK_BISA_RELASI": list(DEFAULT_CABANG_TIDAK_BISA_RELASI),
                }
            out = {}
            for k in ("CABANG", "HO_SD4", "HO_SD7"):
                val = raw.get(k, defaults[k])
                out[k] = _dedup_list_masalah(val if isinstance(val, list) else defaults[k])
            tpl_raw = raw.get("TEMPLATES", {})
            out["TEMPLATES"] = dict(tpl_raw) if isinstance(tpl_raw, dict) else {}
            fld_raw = raw.get("CO_BARU_FIELDS", {})
            out["CO_BARU_FIELDS"] = dict(fld_raw) if isinstance(fld_raw, dict) else {}
            out["AUTO_KDTK"] = bool(raw.get("AUTO_KDTK", True))
            redir_raw = raw.get("CABANG_REDIRECT_CUSTOM", {})
            out["CABANG_REDIRECT_CUSTOM"] = dict(redir_raw) if isinstance(redir_raw, dict) else {}
            if "CABANG_TIDAK_BISA_RELASI" in raw and isinstance(raw.get("CABANG_TIDAK_BISA_RELASI"), list):
                out["CABANG_TIDAK_BISA_RELASI"] = [
                    str(x).strip().upper() for x in raw.get("CABANG_TIDAK_BISA_RELASI") if str(x or "").strip()
                ]
            else:
                out["CABANG_TIDAK_BISA_RELASI"] = list(DEFAULT_CABANG_TIDAK_BISA_RELASI)
            if isinstance(raw.get("CABANG_RULES_RELASI"), dict):
                out["CABANG_RULES_RELASI"] = dict(raw.get("CABANG_RULES_RELASI"))
            if isinstance(raw.get("CABANG_RULES_PARALEL"), dict):
                out["CABANG_RULES_PARALEL"] = dict(raw.get("CABANG_RULES_PARALEL"))
            return out
        except Exception:
            return {
                "CABANG": list(defaults["CABANG"]),
                "HO_SD4": list(defaults["HO_SD4"]),
                "HO_SD7": list(defaults["HO_SD7"]),
                "TEMPLATES": {},
                "CO_BARU_FIELDS": {},
                "AUTO_KDTK": True,
                "CABANG_REDIRECT_CUSTOM": {},
                "CABANG_TIDAK_BISA_RELASI": list(DEFAULT_CABANG_TIDAK_BISA_RELASI),
            }


def save_masalah_sering(data_dict):
    """Simpan daftar 'Sering Digunakan', template deskripsi, custom redirect/block cabang, dan field tersimpan ke masalah_sering.json secara atomik."""
    existing = load_masalah_sering()
    tpls = data_dict.get("TEMPLATES", existing.get("TEMPLATES", {}))
    flds = data_dict.get("CO_BARU_FIELDS", existing.get("CO_BARU_FIELDS", {}))
    auto_kdtk = data_dict.get("AUTO_KDTK", existing.get("AUTO_KDTK", True))
    redirs = data_dict.get("CABANG_REDIRECT_CUSTOM", existing.get("CABANG_REDIRECT_CUSTOM", {}))
    no_rel = data_dict.get("CABANG_TIDAK_BISA_RELASI", existing.get("CABANG_TIDAK_BISA_RELASI", DEFAULT_CABANG_TIDAK_BISA_RELASI))
    clean_no_rel = sorted({str(x).strip().upper() for x in (no_rel or []) if str(x or "").strip()})
    clean = {
        "CABANG": _dedup_list_masalah(data_dict.get("CABANG", existing.get("CABANG", MASALAH_CABANG_SERING))),
        "HO_SD4": _dedup_list_masalah(data_dict.get("HO_SD4", existing.get("HO_SD4", MASALAH_HO_SERING))),
        "HO_SD7": _dedup_list_masalah(data_dict.get("HO_SD7", existing.get("HO_SD7", MASALAH_HO_SD7_SERING))),
        "TEMPLATES": dict(tpls) if isinstance(tpls, dict) else {},
        "CO_BARU_FIELDS": dict(flds) if isinstance(flds, dict) else {},
        "AUTO_KDTK": bool(auto_kdtk),
        "CABANG_REDIRECT_CUSTOM": dict(redirs) if isinstance(redirs, dict) else {},
        "CABANG_TIDAK_BISA_RELASI": clean_no_rel,
    }
    rules_rel = data_dict.get("CABANG_RULES_RELASI", existing.get("CABANG_RULES_RELASI"))
    if isinstance(rules_rel, dict):
        clean["CABANG_RULES_RELASI"] = dict(rules_rel)
    rules_par = data_dict.get("CABANG_RULES_PARALEL", existing.get("CABANG_RULES_PARALEL"))
    if isinstance(rules_par, dict):
        clean["CABANG_RULES_PARALEL"] = dict(rules_par)
    with MASALAH_SERING_LOCK:
        tmp_path = MASALAH_SERING_FILE + ".tmp"
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(clean, f, indent=4, ensure_ascii=False)
        os.replace(tmp_path, MASALAH_SERING_FILE)
    return clean


def get_auto_kdtk():
    return bool(load_masalah_sering().get("AUTO_KDTK", True))


def set_auto_kdtk(enabled):
    with MASALAH_SERING_LOCK:
        data = load_masalah_sering()
        data["AUTO_KDTK"] = bool(enabled)
        save_masalah_sering(data)
    return bool(enabled)


_RE_KDTK_PREFIX = re.compile(
    r"^\s*kode\s+toko\s+(?:[A-Za-z0-9]{3,6}(?:\s+G\d{3})?|G\d{3})(?:\s*[-:|]\s*|\s+|$)",
    re.IGNORECASE,
)


def format_kdtk_prefix(kode_toko="", kdcab=""):
    """Susun prefix 'kode toko <KDTK> <CABANG>' (mis. 'kode toko T70X G020')."""
    kt = re.sub(r"\s+", "", str(kode_toko or "").strip()).upper()
    kc = normalisasi_kode_cabang(kdcab)
    if kt and kc and kt != kc:
        return f"kode toko {kt} {kc}"
    if kt:
        return f"kode toko {kt}"
    if kc:
        return f"kode toko {kc}"
    return ""


def has_kdtk_prefix(teks):
    return bool(_RE_KDTK_PREFIX.match(str(teks or "")))


def strip_kdtk_prefix(teks):
    """Hapus prefix 'kode toko <KDTK> [Gxxx]' di awal kalimat agar template bersih & tidak dobel."""
    return _RE_KDTK_PREFIX.sub("", str(teks or ""), count=1).lstrip()


def apply_kdtk_prefix(teks, kode_toko="", kdcab=""):
    """Sisipkan atau ganti prefix 'kode toko <KDTK> <CABANG>' di awal kalimat keterangan."""
    body = strip_kdtk_prefix(teks)
    pref = format_kdtk_prefix(kode_toko, kdcab)
    if not pref:
        return body
    return f"{pref} {body}" if body else f"{pref} "


def get_template_deskripsi(grup_key, nama_masalah):
    if not grup_key or not nama_masalah:
        return ""
    data = load_masalah_sering()
    return str(data.get("TEMPLATES", {}).get(_template_key(grup_key, nama_masalah), "") or "")


def save_template_deskripsi(grup_key, nama_masalah, teks):
    if not grup_key or not nama_masalah:
        return False
    tkey = _template_key(grup_key, nama_masalah)
    teks_clean = str(teks or "").strip()
    with MASALAH_SERING_LOCK:
        data = load_masalah_sering()
        tpls = dict(data.get("TEMPLATES", {}))
        if teks_clean:
            tpls[tkey] = teks_clean
        else:
            tpls.pop(tkey, None)
        data["TEMPLATES"] = tpls
        save_masalah_sering(data)
    return True


def save_co_baru_fields(fields_dict):
    with MASALAH_SERING_LOCK:
        data = load_masalah_sering()
        data["CO_BARU_FIELDS"] = dict(fields_dict or {})
        save_masalah_sering(data)
    return True


def load_co_baru_fields():
    return dict(load_masalah_sering().get("CO_BARU_FIELDS", {}))


def toggle_pin_masalah_sering(grup_key, nama_masalah):
    """Pin / unpin 1 kategori masalah ke menu Sering Digunakan pada masalah_sering.json."""
    nama_clean = re.sub(r"\s+", " ", str(nama_masalah or "").strip())
    if not nama_clean or grup_key not in ("CABANG", "HO_SD4", "HO_SD7"):
        return False, []
    target_norm = _norm_alnum(nama_clean)
    with MASALAH_SERING_LOCK:
        data = load_masalah_sering()
        lst = list(data.get(grup_key, []))
        ada_idx = next((i for i, x in enumerate(lst) if _norm_alnum(x) == target_norm), -1)
        if ada_idx >= 0:
            lst.pop(ada_idx)
            pinned = False
        else:
            lst.append(nama_clean)
            pinned = True
        data[grup_key] = lst
        saved = save_masalah_sering(data)
        return pinned, saved[grup_key]


def _filter_pelaksana_str(tujuan, pelaksana_target=None):
    """Tentukan kata kunci filter kolom Pelaksana di dialog server CO."""
    pel_u = str(pelaksana_target or "").strip().upper()
    if pel_u == "SD7":
        return "sd7"
    if pel_u == "SD4":
        return "sd4"
    if pel_u == "EDP":
        return "EDP"
    if tujuan == "HO":
        return "sd4"
    if tujuan == "CABANG":
        return "EDP"
    return ""


def _pelaksana_cocok(pelaksana_val, tujuan, pelaksana_target=None):
    """Filter ketat pelaksana: CABANG -> EDP, HO SD4 -> SD4, HO SD7 -> SD7."""
    pel_norm = _norm_text(pelaksana_val)
    if not pel_norm:
        return True
    pel_u = str(pelaksana_target or "").strip().upper()
    if pel_u == "SD7":
        return "sd7" in pel_norm
    if pel_u == "SD4":
        return "sd4" in pel_norm
    if tujuan == "CABANG" or pel_u == "EDP":
        toks = _norm_tokens(pelaksana_val)
        return pel_norm == "edp" or (toks == ["edp"]) or ("edp" in toks and "non" not in toks)
    if tujuan == "HO":
        return "sd4" in pel_norm
    return True


# Helper cabang diimpor terpusat dari constants.py


def _norm_cabang_rules_dict(raw_map):
    """Normalisasi peta aturan cabang ke bentuk {Gxxx: {'mode': 'block'|'redirect'|'normal', 'target': 'Gxxx'|''}}."""
    out = {}
    if not isinstance(raw_map, dict):
        return out
    for k, v in raw_map.items():
        ka = normalisasi_kode_cabang(k)
        if not ka or not re.match(r"^G\d{3}$", ka):
            continue
        if isinstance(v, dict):
            m = str(v.get("mode") or "normal").strip().lower()
            tgt = normalisasi_kode_cabang(v.get("target") or "")
        elif isinstance(v, str):
            vs = v.strip().lower()
            if vs in ("block", "blokir", "tidak_bisa"):
                m, tgt = "block", ""
            elif vs in ("normal", ""):
                m, tgt = "normal", ""
            else:
                m, tgt = "redirect", normalisasi_kode_cabang(v)
        else:
            continue

        if m == "block":
            out[ka] = {"mode": "block", "target": ""}
        elif m == "redirect" and tgt and re.match(r"^G\d{3}$", tgt):
            out[ka] = {"mode": "redirect", "target": tgt}
        else:
            out[ka] = {"mode": "normal", "target": ""}
    return out


def get_default_cabang_rules(mode="relasi"):
    src_d = DEFAULT_CABANG_RULES_PARALEL if str(mode or "").lower() == "paralel" else DEFAULT_CABANG_RULES_RELASI
    return {k: dict(v) for k, v in src_d.items()}


def load_cabang_rules(app=None):
    """Muat aturan cabang permanen untuk mode 'relasi' dan 'paralel' (prioritas config.json -> masalah_sering.json -> migrasi default)."""
    cfg = getattr(app, "config_data", None) if app is not None else None
    has_cfg_rel = isinstance(cfg, dict) and isinstance(cfg.get("cabang_rules_relasi"), dict)
    has_cfg_par = isinstance(cfg, dict) and isinstance(cfg.get("cabang_rules_paralel"), dict)

    ms_data = load_masalah_sering()
    has_ms_rel = isinstance(ms_data.get("CABANG_RULES_RELASI"), dict)
    has_ms_par = isinstance(ms_data.get("CABANG_RULES_PARALEL"), dict)

    if has_cfg_rel or has_cfg_par:
        rel_rules = _norm_cabang_rules_dict(cfg.get("cabang_rules_relasi")) if has_cfg_rel else get_default_cabang_rules("relasi")
        par_rules = _norm_cabang_rules_dict(cfg.get("cabang_rules_paralel")) if has_cfg_par else get_default_cabang_rules("paralel")
        return {"relasi": rel_rules, "paralel": par_rules}

    if has_ms_rel or has_ms_par:
        rel_rules = _norm_cabang_rules_dict(ms_data.get("CABANG_RULES_RELASI")) if has_ms_rel else get_default_cabang_rules("relasi")
        par_rules = _norm_cabang_rules_dict(ms_data.get("CABANG_RULES_PARALEL")) if has_ms_par else get_default_cabang_rules("paralel")
        return {"relasi": rel_rules, "paralel": par_rules}

    # Migrasi pertama kali dari aturan bawaan + settingan lama (CABANG_REDIRECT_CUSTOM & CABANG_TIDAK_BISA_RELASI)
    rel_rules = get_default_cabang_rules("relasi")
    par_rules = get_default_cabang_rules("paralel")

    legacy_redirs = ms_data.get("CABANG_REDIRECT_CUSTOM", {})
    if isinstance(legacy_redirs, dict):
        for k, v in legacy_redirs.items():
            ka = normalisasi_kode_cabang(k)
            kt = normalisasi_kode_cabang(v)
            if ka and kt and re.match(r"^G\d{3}$", ka) and re.match(r"^G\d{3}$", kt):
                par_rules[ka] = {"mode": "redirect", "target": kt} if kt != ka else {"mode": "normal", "target": ""}
                if rel_rules.get(ka, {}).get("mode") != "block":
                    rel_rules[ka] = {"mode": "redirect", "target": kt} if kt != ka else {"mode": "normal", "target": ""}

    legacy_blocked = ms_data.get("CABANG_TIDAK_BISA_RELASI", DEFAULT_CABANG_TIDAK_BISA_RELASI)
    if isinstance(legacy_blocked, list):
        blocked_set = {normalisasi_kode_cabang(x) for x in legacy_blocked if normalisasi_kode_cabang(x)}
        for ka in list(rel_rules.keys()):
            if rel_rules[ka].get("mode") == "block" and ka not in blocked_set:
                rel_rules.pop(ka, None)
        for ka in blocked_set:
            if re.match(r"^G\d{3}$", ka):
                rel_rules[ka] = {"mode": "block", "target": ""}

    return {"relasi": rel_rules, "paralel": par_rules}


def save_cabang_rules(relasi_rules, paralel_rules, app=None):
    """Simpan aturan cabang permanen (Relasi & Paralel) ke config.json dan cerminkan ke masalah_sering.json."""
    clean_rel = _norm_cabang_rules_dict(relasi_rules)
    clean_par = _norm_cabang_rules_dict(paralel_rules)

    if app is not None and isinstance(getattr(app, "config_data", None), dict):
        app.config_data["cabang_rules_relasi"] = clean_rel
        app.config_data["cabang_rules_paralel"] = clean_par
        if hasattr(app, "save_config"):
            app.save_config()

    with MASALAH_SERING_LOCK:
        ms = load_masalah_sering()
        ms["CABANG_RULES_RELASI"] = clean_rel
        ms["CABANG_RULES_PARALEL"] = clean_par
        ms["CABANG_TIDAK_BISA_RELASI"] = sorted(
            k for k, v in clean_rel.items() if isinstance(v, dict) and v.get("mode") == "block"
        )
        save_masalah_sering(ms)

    return {"relasi": clean_rel, "paralel": clean_par}


def resolve_cabang_rule(kdcab="", nama_cabang="", mode="relasi", app=None):
    """Selesaikan aturan cabang untuk mode 'relasi' atau 'paralel' secara permanen."""
    kode_asal = normalisasi_kode_cabang(kdcab)
    if not kode_asal and nama_cabang:
        kode_asal = normalisasi_kode_cabang(nama_cabang)
        if not re.match(r"^G\d{3}$", kode_asal):
            kode_asal = kode_cabang_dari_nama(nama_cabang)

    nama_asal = nama_cabang_dari_kode(kode_asal) or str(nama_cabang or "").strip()
    if not kode_asal:
        return {
            "kode_asal": "",
            "nama_asal": nama_asal,
            "blocked": False,
            "kode_tujuan": "",
            "nama_tujuan": nama_asal,
            "is_redirected": False,
            "source": "normal",
        }

    mode_key = "paralel" if str(mode or "").lower() == "paralel" else "relasi"
    rules_map = load_cabang_rules(app=app).get(mode_key, {})
    rule = rules_map.get(kode_asal)

    if isinstance(rule, dict):
        r_mode = rule.get("mode", "normal")
        r_tgt = normalisasi_kode_cabang(rule.get("target") or "")
        if r_mode == "block":
            return {
                "kode_asal": kode_asal,
                "nama_asal": nama_asal,
                "blocked": True,
                "kode_tujuan": "",
                "nama_tujuan": "",
                "is_redirected": False,
                "source": "rule_block",
            }
        if r_mode == "redirect" and r_tgt:
            nama_tuj = nama_cabang_dari_kode(r_tgt) or (nama_asal if r_tgt == kode_asal else "")
            is_red = (r_tgt != kode_asal)
            return {
                "kode_asal": kode_asal,
                "nama_asal": nama_asal,
                "blocked": False,
                "kode_tujuan": r_tgt,
                "nama_tujuan": nama_tuj,
                "is_redirected": is_red,
                "source": "rule_redirect" if is_red else "normal",
            }

    return {
        "kode_asal": kode_asal,
        "nama_asal": nama_asal,
        "blocked": False,
        "kode_tujuan": kode_asal,
        "nama_tujuan": nama_asal,
        "is_redirected": False,
        "source": "normal",
    }


def get_custom_cabang_redirects(app=None, mode="relasi"):
    """Kompatibilitas: baca peta pengalihan cabang aktif untuk mode terkait."""
    rules_map = load_cabang_rules(app=app).get("paralel" if mode == "paralel" else "relasi", {})
    return {
        k: v["target"]
        for k, v in rules_map.items()
        if isinstance(v, dict) and v.get("mode") == "redirect" and v.get("target")
    }


def set_custom_cabang_redirect(kdcab_asal, kdcab_tujuan, app=None, mode="both"):
    ka = normalisasi_kode_cabang(kdcab_asal)
    kt = normalisasi_kode_cabang(kdcab_tujuan)
    if not ka or not kt:
        return False
    all_r = load_cabang_rules(app=app)
    entry = {"mode": "redirect", "target": kt} if kt != ka else {"mode": "normal", "target": ""}
    if mode in ("relasi", "both"):
        all_r["relasi"][ka] = dict(entry)
    if mode in ("paralel", "both"):
        all_r["paralel"][ka] = dict(entry)
    save_cabang_rules(all_r["relasi"], all_r["paralel"], app=app)
    return True


def reset_custom_cabang_redirect(kdcab_asal, app=None):
    ka = normalisasi_kode_cabang(kdcab_asal)
    if not ka:
        return False
    all_r = load_cabang_rules(app=app)
    def_rel = get_default_cabang_rules("relasi")
    def_par = get_default_cabang_rules("paralel")
    if ka in def_rel:
        all_r["relasi"][ka] = def_rel[ka]
    else:
        all_r["relasi"].pop(ka, None)
    if ka in def_par:
        all_r["paralel"][ka] = def_par[ka]
    else:
        all_r["paralel"].pop(ka, None)
    save_cabang_rules(all_r["relasi"], all_r["paralel"], app=app)
    return True


def resolve_cabang_tujuan_detail(kdcab="", nama_cabang="", respect_custom=True, mode="relasi", app=None):
    """Kembalikan (kode_tujuan, nama_tujuan, dialihkan, source_tag) sesuai aturan cabang permanen."""
    if not respect_custom:
        kode_asal = normalisasi_kode_cabang(kdcab)
        if not kode_asal and nama_cabang:
            kode_asal = kode_cabang_dari_nama(nama_cabang)
        if not kode_asal:
            return "", str(nama_cabang or "").strip(), False, "normal"
        def_map = get_default_cabang_rules(mode)
        r_def = def_map.get(kode_asal)
        if isinstance(r_def, dict) and r_def.get("mode") == "redirect" and r_def.get("target"):
            kt = r_def["target"]
            return kt, nama_cabang_dari_kode(kt), (kt != kode_asal), "default_redirect"
        nt = nama_cabang_dari_kode(kode_asal) or str(nama_cabang or "").strip()
        return kode_asal, nt, False, "normal"

    res = resolve_cabang_rule(kdcab=kdcab, nama_cabang=nama_cabang, mode=mode, app=app)
    return res["kode_tujuan"], res["nama_tujuan"], res["is_redirected"], res["source"]


def resolve_cabang_tujuan(kdcab="", nama_cabang="", respect_custom=True, mode="relasi", app=None):
    """Kembalikan (kode_tujuan, nama_tujuan, dialihkan) sesuai aturan cabang permanen."""
    kt, nt, redir, _src = resolve_cabang_tujuan_detail(
        kdcab, nama_cabang, respect_custom=respect_custom, mode=mode, app=app
    )
    return kt, nt, redir


def resolve_target_dari_data_tiket(data_tiket, fallback_nama="", mode_paralel=False, app=None):
    """Selesaikan cabang target dari data_tiket sesuai mode (relasi/paralel) & aturan cabang permanen."""
    dt = data_tiket if isinstance(data_tiket, dict) else {}
    if dt.get("cabang_manual_override"):
        k_man = normalisasi_kode_cabang(dt.get("kdcab") or "")
        n_man = str(dt.get("nama_cabang") or "").strip() or nama_cabang_dari_kode(k_man) or str(fallback_nama or "").strip()
        if not k_man and n_man:
            k_man = kode_cabang_dari_nama(n_man)
        return k_man, n_man
    k_raw = dt.get("kdcab_asal") or dt.get("kdcab") or ""
    n_raw = str(dt.get("nama_cabang") or "").strip() or str(fallback_nama or "").strip()
    mode_str = "paralel" if mode_paralel else "relasi"
    res = resolve_cabang_rule(k_raw, n_raw, mode=mode_str, app=app)
    kt = res["kode_tujuan"] or normalisasi_kode_cabang(dt.get("kdcab") or k_raw)
    nt = res["nama_tujuan"] or nama_cabang_dari_kode(kt) or n_raw
    return kt, nt


def get_cabang_tidak_bisa_relasi(app=None):
    """Kembalikan set kode cabang yang diset TIDAK BISA RELASI."""
    rel_rules = load_cabang_rules(app=app).get("relasi", {})
    return {k for k, v in rel_rules.items() if isinstance(v, dict) and v.get("mode") == "block"}


def set_cabang_tidak_bisa_relasi(kdcab_asal, blocked=True, app=None):
    ka = normalisasi_kode_cabang(kdcab_asal)
    if not ka:
        return False
    all_r = load_cabang_rules(app=app)
    if blocked:
        all_r["relasi"][ka] = {"mode": "block", "target": ""}
    else:
        if all_r["relasi"].get(ka, {}).get("mode") == "block":
            all_r["relasi"].pop(ka, None)
    save_cabang_rules(all_r["relasi"], all_r["paralel"], app=app)
    return True


def cabang_bisa_direlasi(kdcab, app=None):
    kode = normalisasi_kode_cabang(kdcab)
    if not kode:
        return True
    return not resolve_cabang_rule(kode, mode="relasi", app=app)["blocked"]


class RelasiHandler:
    def __init__(self, main_app):
        self.app = main_app

    # =========================================================================
    # ⚙️ HELPER TIMEOUT EKSTRAK & ANTRE PER IP (DARI PENGATURAN SISTEM)
    # =========================================================================
    def _is_antre_per_ip(self):
        try:
            if hasattr(self.app, "is_antre_per_ip"):
                return bool(self.app.is_antre_per_ip())
            return bool(self.app.config_data.get("antre_per_ip", False))
        except Exception:
            return False

    def _timeout_ekstrak_detik(self):
        try:
            if hasattr(self.app, "get_timeout_ekstrak_detik"):
                return int(self.app.get_timeout_ekstrak_detik())
            return max(5, min(300, int(self.app.config_data.get("timeout_ekstrak_detik", 15))))
        except Exception:
            return 15

    def _http_timeout(self, default_normal=20):
        """Ikuti Timeout Ekstrak CO (Detik) dari Pengaturan (minimal default_normal)."""
        if hasattr(self.app, "get_http_timeout"):
            return self.app.get_http_timeout(min_read=default_normal)
        t_r = max(int(default_normal), self._timeout_ekstrak_detik())
        t_c = 15 if t_r >= 45 else 10
        return (t_c, t_r)

    def _get_slow_relasi_host_key(self, base_url):
        if hasattr(self.app, "_get_rage_host_key"):
            return self.app._get_rage_host_key(base_url)
        p = urlparse(str(base_url or "").strip())
        return (p.netloc or str(base_url or "default")).lower()

    def _get_slow_relasi_semaphore(self, base_url):
        """Batasi maks. 1 proses Relasi/CO/Tutup aktif per IP server saat Mode MIDDLE & RAGE agar koneksi lemot tidak tabrakan."""
        host_key = self._get_slow_relasi_host_key(base_url)
        lock_obj = getattr(self.app, "lock_tiket", None)
        if lock_obj is not None:
            with lock_obj:
                sem_map = getattr(self.app, "_rage_relasi_semaphores", None)
                if not isinstance(sem_map, dict):
                    sem_map = {}
                    self.app._rage_relasi_semaphores = sem_map
                sem = sem_map.get(host_key)
                if sem is None:
                    sem = threading.BoundedSemaphore(1)
                    sem_map[host_key] = sem
                return sem, host_key
        sem_map = getattr(self.app, "_rage_relasi_semaphores", None)
        if not isinstance(sem_map, dict):
            sem_map = {}
            self.app._rage_relasi_semaphores = sem_map
        sem = sem_map.get(host_key)
        if sem is None:
            sem = threading.BoundedSemaphore(1)
            sem_map[host_key] = sem
        return sem, host_key

    # =========================================================================
    # ✅ FITUR RESOLVED: MONITORING OTOMATIS, PENCARIAN & TUTUP TIKET RESOLVED (OUTBOUND)
    # =========================================================================
    def _parse_ts_co(self, ts_str):
        """Parse format tanggal CO '26-Nov-2026 09:22:11' menjadi epoch float untuk pengurutan."""
        if not ts_str:
            return 0.0
        s = re.sub(r"\s+", " ", str(ts_str).strip())
        bulan_id_map = {
            "agt": "Aug", "agu": "Aug", "okt": "Oct", "nop": "Nov", "des": "Dec",
            "mei": "May", "peb": "Feb", "jan": "Jan", "mar": "Mar", "apr": "Apr",
            "jun": "Jun", "jul": "Jul", "sep": "Sep",
        }
        m = re.match(r"^(\d{1,2})-([A-Za-z]{3})-(\d{4})\s+(\d{1,2}):(\d{2}):(\d{2})$", s)
        if m:
            d_s, mon_s, y_s, hh, mm, ss = m.groups()
            mon_en = bulan_id_map.get(mon_s.lower(), mon_s.capitalize())
            try:
                return datetime.strptime(f"{int(d_s):02d}-{mon_en}-{y_s} {int(hh):02d}:{mm}:{ss}", "%d-%b-%Y %H:%M:%S").timestamp()
            except Exception:
                return 0.0
        return 0.0

    def _dapatkan_url_resolved(self):
        url_tab = (
            self.app.config_data.get("tab10")
            or self.app.config_data.get("tab1")
            or ""
        )
        if not url_tab:
            for i in range(1, 21):
                u = self.app.config_data.get(f"tab{i}", "")
                if u:
                    url_tab = u
                    break
        if hasattr(self.app, "pilih_server_terbaik_untuk_aksi"):
            base_url, app_name, _lbl = self.app.pilih_server_terbaik_untuk_aksi(preferred_url=url_tab)
            if base_url and app_name:
                url_resolved = f"{base_url}/{app_name}/complaint/info_complaintv2_outbound.xhtml?destination=1&status=3"
                return url_resolved, base_url, app_name
        if not url_tab:
            return "", "", ""
        parsed = urlparse(url_tab)
        base_url = f"{parsed.scheme}://{parsed.netloc}"
        parts = [p for p in parsed.path.split("/") if p]
        app_name = parts[0] if parts else "coweb1"
        url_resolved = f"{base_url}/{app_name}/complaint/info_complaintv2_outbound.xhtml?destination=1&status=3"
        return url_resolved, base_url, app_name

    def _ekstrak_info_tabel_outbound(self, html_text):
        """Parse form_id, dt_id, kolom pembuat/status, input filter, dan rppDD pada tabel outbound RESOLVED."""
        soup = BeautifulSoup(html_text, "lxml")
        form_tag = soup.find("form", action=re.compile("outbound", re.I)) or soup.find("form")
        form_id = (form_tag.get("id") or form_tag.get("name")) if form_tag else "j_idt30"

        dt_div = soup.find("div", class_=re.compile(r"\bui-datatable\b"))
        dt_id = dt_div.get("id") if dt_div else None

        filter_name = None
        idx_pembuat = None
        idx_status = None
        all_filter_inputs = []

        headers = (dt_div.find_all("th") if dt_div else soup.find_all("th")) or []
        for i, th in enumerate(headers):
            lbl = _norm_text(th.get_text(" ", strip=True) + " " + (th.get("aria-label") or ""))
            inp = th.find("input")
            inp_name = inp.get("name") if inp else None
            if inp_name:
                all_filter_inputs.append(inp_name)
                if not dt_id and ":" in inp_name:
                    dt_id = ":".join(inp_name.split(":")[:-2])
            if "pembuat" in lbl or "creator" in lbl or "pelapor" in lbl:
                idx_pembuat = i
                if inp_name:
                    filter_name = inp_name
            elif "status" in lbl and idx_status is None:
                idx_status = i

        if not dt_id:
            dt_id = f"{form_id}:allTicketId"

        rpp_dd = None
        for sel in soup.find_all("select"):
            sname = sel.get("name") or sel.get("id") or ""
            if "rppdd" in sname.lower():
                rpp_dd = sname
                break

        form_extra = self.app.ekstrak_field_tambahan_form(soup, form_id)
        return {
            "form_id": form_id,
            "dt_id": dt_id,
            "filter_name": filter_name,
            "idx_pembuat": idx_pembuat,
            "idx_status": idx_status,
            "all_filter_inputs": all_filter_inputs,
            "rpp_dd": rpp_dd,
            "form_extra": form_extra,
        }

    def _ekstrak_info_tabel_outbound_cached(self, html_text, base_url, app_name):
        """Cache metadata struktur tabel outbound RESOLVED selama 10 menit agar tidak parse full HTML setiap 15 detik."""
        cache = getattr(self.app, "_resolved_meta_cache", None)
        if not isinstance(cache, dict):
            cache = {}
            self.app._resolved_meta_cache = cache
        key = (str(base_url or "").lower(), str(app_name or "").lower())
        now_ts = time.time()
        hit = cache.get(key)
        if isinstance(hit, tuple) and len(hit) == 2 and (now_ts - hit[0]) < 600.0 and isinstance(hit[1], dict) and hit[1].get("dt_id"):
            return dict(hit[1])
        meta_new = self._ekstrak_info_tabel_outbound(html_text)
        if meta_new and meta_new.get("dt_id"):
            cache[key] = (now_ts, dict(meta_new))
        return meta_new

    def _ekstrak_total_records_pf(self, raw_txt):
        txt = raw_txt or ""
        m_json = re.search(r'"totalRecords"\s*:\s*(\d+)', txt, re.IGNORECASE)
        if m_json:
            try:
                return int(m_json.group(1))
            except ValueError:
                pass
        m_tot = re.search(r'\d+\s*-\s*\d+\s*(?:dari|of)\s*(\d+)', txt, re.IGNORECASE)
        if m_tot:
            try:
                return int(m_tot.group(1))
            except ValueError:
                pass
        return None

    def _kirim_filter_outbound(self, sess, url_resolved, meta, vs_curr, nilai_filter):
        """Kirim AJAX filter PrimeFaces (form_extra di-merge DULUAN agar filter_name tidak tertimpa kosong!)."""
        dt_id = meta["dt_id"]
        form_id = meta["form_id"]
        filter_name = meta.get("filter_name")

        payload = {}
        # PENTING: masukkan form_extra lebih dulu, lalu timpa dengan field filter & ViewState terbaru
        payload.update(meta.get("form_extra") or {})
        for fn in meta.get("all_filter_inputs") or []:
            payload[fn] = ""
        payload.update({
            "javax.faces.partial.ajax": "true",
            "javax.faces.source": dt_id,
            "javax.faces.partial.execute": dt_id,
            "javax.faces.partial.render": dt_id,
            "javax.faces.behavior.event": "filter",
            "javax.faces.partial.event": "filter",
            dt_id: dt_id,
            f"{dt_id}_filtering": "true",
            f"{dt_id}_encodeFeature": "true",
            form_id: form_id,
            "javax.faces.ViewState": vs_curr,
        })
        if filter_name:
            payload[filter_name] = nilai_filter

        headers = {
            "Faces-Request": "partial/ajax",
            "X-Requested-With": "XMLHttpRequest",
            "Referer": url_resolved,
        }
        res = sess.post(url_resolved, data=payload, headers=headers, timeout=self._http_timeout(25))
        vs_new = self.app.extract_viewstate(res.text) or vs_curr
        return res.text, vs_new

    def _kirim_page_outbound(self, sess, url_resolved, meta, vs_curr, first_idx, rows_per_page=10, nilai_filter=""):
        """Kirim AJAX pagination PrimeFaces untuk menarik halaman 2, 3, ... pada tabel outbound RESOLVED."""
        dt_id = meta["dt_id"]
        form_id = meta["form_id"]
        filter_name = meta.get("filter_name")

        payload = {}
        payload.update(meta.get("form_extra") or {})
        for fn in meta.get("all_filter_inputs") or []:
            payload[fn] = ""
        payload.update({
            "javax.faces.partial.ajax": "true",
            "javax.faces.source": dt_id,
            "javax.faces.partial.execute": dt_id,
            "javax.faces.partial.render": dt_id,
            "javax.faces.behavior.event": "page",
            "javax.faces.partial.event": "page",
            dt_id: dt_id,
            f"{dt_id}_pagination": "true",
            f"{dt_id}_first": str(first_idx),
            f"{dt_id}_rows": str(rows_per_page),
            f"{dt_id}_encodeFeature": "true",
            form_id: form_id,
            "javax.faces.ViewState": vs_curr,
        })
        if meta.get("rpp_dd"):
            payload[meta["rpp_dd"]] = str(rows_per_page)
        if filter_name and nilai_filter:
            payload[filter_name] = nilai_filter

        headers = {
            "Faces-Request": "partial/ajax",
            "X-Requested-With": "XMLHttpRequest",
            "Referer": url_resolved,
        }
        res = sess.post(url_resolved, data=payload, headers=headers, timeout=self._http_timeout(25))
        vs_new = self.app.extract_viewstate(res.text) or vs_curr
        return res.text, vs_new

    def _ekstrak_baris_outbound(self, html_or_xml, meta, keywords_match, page_first=0, rpp=10, blacklist_set=None):
        """Ekstrak baris outbound RESOLVED yang cocok dengan nama/NIK pembuat (mengabaikan CLOSED/blacklist)."""
        teks_parse = html_or_xml or ""
        if "<partial-response" in teks_parse:
            blocks = re.findall(r'<!\[CDATA\[(.*?)\]\]>', teks_parse, re.DOTALL)
            teks_parse = "\n".join(b for b in blocks if "<tr" in b or "<td" in b)
        if teks_parse and "<tr" in teks_parse.lower() and "<table" not in teks_parse.lower():
            teks_parse = f"<table><tbody>{teks_parse}</tbody></table>"

        soup = BeautifulSoup(teks_parse, "lxml")
        baris_list = soup.find_all("tr", role="row")
        if not baris_list:
            tbody = soup.find("tbody", class_=re.compile("ui-datatable-data")) or soup.find("tbody")
            if tbody:
                baris_list = tbody.find_all("tr")

        idx_pembuat = meta.get("idx_pembuat")
        idx_status = meta.get("idx_status")
        kw_list = [re.sub(r"\s+", " ", str(k or "").strip().lower()) for k in (keywords_match or []) if str(k or "").strip()]
        bl = blacklist_set or set()

        total_baris_tabel = 0
        hasil = []
        for baris in baris_list:
            kolom = baris.find_all("td")
            if len(kolom) < 2:
                continue
            teks_row_low = _norm_text(baris.get_text(" ", strip=True))
            if "no records found" in teks_row_low or "tidak ada data" in teks_row_low:
                continue

            total_baris_tabel += 1
            tag_a = kolom[1].find("a")
            no_k = tag_a.get_text(strip=True) if tag_a else kolom[1].get_text(strip=True)
            id_link = tag_a.get("id") if tag_a else None
            if not no_k or not id_link or no_k in bl:
                continue

            if idx_status is not None and len(kolom) > idx_status:
                st_txt = kolom[idx_status].get_text(" ", strip=True).upper()
                if "CLOSED" in st_txt or "TUTUP" in st_txt:
                    continue

            # Cocokkan terutama di kolom Pembuat agar tidak salah menangkap tiket milik orang lain
            if idx_pembuat is not None and len(kolom) > idx_pembuat:
                teks_pembuat_asli = re.sub(r"\s+", " ", kolom[idx_pembuat].get_text(" ", strip=True)).strip()
                teks_cek = teks_pembuat_asli.lower()
            else:
                teks_pembuat_asli = kw_list[0].upper() if kw_list else ""
                teks_cek = teks_row_low

            if kw_list and not any(kw in teks_cek for kw in kw_list):
                continue

            hasil.append({
                "no_komplain": no_k,
                "id_link": id_link,
                "pembuat": teks_pembuat_asli or (kw_list[0].upper() if kw_list else ""),
                "page_first": page_first,
                "rpp": rpp,
            })

        return hasil, total_baris_tabel

    def _tarik_detail_satu_resolved(self, sess, url_resolved, meta, target, filter_val):
        """Buka halaman detail 1 tiket RESOLVED outbound & ekstrak solusi, penyelesai, tanggal terbaru, tombol tutup."""
        res_reset = sess.get(url_resolved, timeout=self._http_timeout(25))
        vs_loop = self.app.extract_viewstate(res_reset.text)

        if meta.get("filter_name") and filter_val:
            _, vs_loop = self._kirim_filter_outbound(sess, url_resolved, meta, vs_loop, filter_val)

        if target.get("page_first", 0) > 0:
            _, vs_loop = self._kirim_page_outbound(
                sess, url_resolved, meta, vs_loop,
                target["page_first"], rows_per_page=target.get("rpp", 10),
                nilai_filter=filter_val
            )

        form_id_link = target["id_link"].split(":")[0] if ":" in target["id_link"] else meta["form_id"]
        payload_klik = {
            "javax.faces.partial.ajax": "true",
            "javax.faces.source": target["id_link"],
            "javax.faces.partial.execute": "@all",
            "javax.faces.partial.render": "@all",
            target["id_link"]: target["id_link"],
            form_id_link: form_id_link,
            "javax.faces.ViewState": vs_loop,
        }
        headers = {
            "Faces-Request": "partial/ajax",
            "X-Requested-With": "XMLHttpRequest",
            "Referer": url_resolved,
        }
        res_klik = sess.post(url_resolved, data=payload_klik, headers=headers, timeout=self._http_timeout(25))

        url_detail = None
        if "redirect" in res_klik.text.lower():
            match_redir = re.search(r'<redirect\s+url=["\']([^"\']+)["\']', res_klik.text, re.IGNORECASE)
            if match_redir:
                url_detail = html_lib.unescape(match_redir.group(1))

        if not url_detail:
            return None

        parsed = urlparse(url_resolved)
        if not url_detail.startswith("http"):
            url_detail = f"{parsed.scheme}://{parsed.netloc}{url_detail}"

        res_detail = sess.get(url_detail, timeout=self._http_timeout(25))
        html_detail = res_detail.text
        url_action_post = res_detail.url
        soup_detail = BeautifulSoup(html_detail, "lxml")
        vs_baru = self.app.extract_viewstate(html_detail) or vs_loop

        deskripsi = ""
        for title in soup_detail.find_all(lambda t: t.name in ["span", "div", "td"] and "deskripsi masalah" in t.get_text(strip=True).lower()):
            titlebar = title.find_parent("div", class_=re.compile("titlebar|header", re.I))
            if titlebar:
                content = titlebar.find_next_sibling("div", class_=re.compile("content", re.I))
                if content:
                    deskripsi = content.get_text(separator=" ", strip=True)
                    break
            tr = title.find_parent("tr")
            if tr:
                next_tr = tr.find_next_sibling("tr")
                if next_tr:
                    deskripsi = next_tr.get_text(separator=" ", strip=True)
                    break

        if not deskripsi or len(deskripsi) < 5:
            teks_halaman = soup_detail.get_text(separator="||")
            match_plain = re.search(r"Deskripsi\s*Masalah\|+(.*?)\|+(?:Informasi\s*Komplain|Aktifitas|Status|Panjang\s*deskripsi)", teks_halaman, re.IGNORECASE | re.DOTALL)
            if match_plain:
                deskripsi = match_plain.group(1).replace("||", " ").strip()

        if deskripsi:
            deskripsi = re.sub(r"\s+", " ", deskripsi)
        if not deskripsi or len(deskripsi) < 3:
            deskripsi = "(Deskripsi tidak terdeteksi)"

        jawaban_solusi, penyelesai, pengambil, tgl_selesai = "", "", "", ""
        tgl_ts = 0.0

        # Pilih timestamp terbaru (tanggal selesai/resolved aktual, bukan tanggal buat awal)
        all_timestamps = re.findall(r"\d{1,2}-[A-Za-z]{3}-\d{4}\s+\d{2}:\d{2}:\d{2}", html_detail)
        if all_timestamps:
            terbaik = None
            for ts_cand in all_timestamps:
                val_ts = self._parse_ts_co(ts_cand)
                if terbaik is None or val_ts > terbaik[0]:
                    terbaik = (val_ts, ts_cand)
            if terbaik:
                tgl_ts, tgl_selesai = terbaik

        hyphenates = soup_detail.find_all("span", class_=re.compile("hyphenate", re.I))
        for hyp in hyphenates:
            isi = re.sub(r"\s+", " ", hyp.get_text(separator=" ", strip=True))
            if "diambil oleh" in isi.lower():
                m = re.search(r"diambil oleh\s+(.+?)\s+dan", isi, re.IGNORECASE)
                if m:
                    pengambil = m.group(1).strip()
            elif "diselesaikan oleh" in isi.lower():
                m = re.search(r"diselesaikan oleh\s+([^.]+)", isi, re.IGNORECASE)
                if m:
                    penyelesai = m.group(1).strip()
            elif isi and not isi.lower().startswith("komplain"):
                jawaban_solusi = isi

        if not penyelesai:
            m_rep = re.search(r'id=["\'][^"\']*reportNameId["\'][^>]*>(.*?)<\/span>', html_detail, re.IGNORECASE | re.DOTALL)
            if m_rep:
                penyelesai = m_rep.group(1).strip()

        no_komplain_asal, lokasi_asal_kode = "", ""
        m_asal = re.search(r"No\.\s*Komplain\s*Asal.*?(\b\d{2}[A-Za-z]\d{6,8}\b)", html_detail, re.IGNORECASE | re.DOTALL)
        if m_asal and m_asal.group(1).upper() != target["no_komplain"].upper():
            no_komplain_asal = m_asal.group(1).upper()

        tutup_id, form_tutup = None, None
        tutup_extra = {}
        for btn in soup_detail.find_all(["button", "input", "a"]):
            teks_btn = (btn.get_text(strip=True) or btn.get("value", "")).lower()
            id_btn = (btn.get("id") or "").lower()
            onclick_attr = (btn.get("onclick") or "").lower()
            if "ui-confirmdialog" in " ".join(btn.get("class", [])).lower():
                continue
            if (
                "tutup" in teks_btn or "close" in teks_btn or "selesai" in teks_btn
                or "processclose" in onclick_attr or "processresolve" in onclick_attr
                or "btntutup" in id_btn
            ):
                tutup_id = btn.get("id")
                konf = self.app.ekstrak_konfigurasi_pf_ajax(soup_detail, btn.get("onclick", ""))
                if konf.get("source"):
                    tutup_id = konf["source"]
                form_tutup = konf.get("form") or (tutup_id.split(":")[0] if tutup_id and ":" in tutup_id else "j_idt30")
                tutup_extra = self.app.ekstrak_field_tambahan_form(soup_detail, form_tutup)
                break

        return {
            "no_komplain": target["no_komplain"],
            "no_komplain_asal": no_komplain_asal,
            "lokasi_asal_kode": lokasi_asal_kode,
            "pembuat": target["pembuat"],
            "pengambil": pengambil,
            "jawaban_solusi": jawaban_solusi,
            "tgl_selesai": tgl_selesai,
            "tgl_ts": tgl_ts,
            "penyelesai": penyelesai,
            "deskripsi": deskripsi,
            "tutup_id": tutup_id,
            "extra_fields": tutup_extra,
            "form_id": form_tutup,
            "url_action": url_action_post,
            "vs": vs_baru,
        }

    def ambil_tiket_resolved_server(
        self,
        nama_dicari,
        nik_fallback="",
        session_pakai=None,
        cache_dict=None,
        blacklist_set=None,
        on_total_found=None,
        on_item_ready=None,
        check_cancel=None,
        is_background_poll=False,
    ):
        """Ambil SEMUA tiket outbound RESOLVED (multi-halaman + cache metadata + Hash-Skip <tbody> + throttle NIK fallback)."""
        url_resolved, base_url, app_name = self._dapatkan_url_resolved()
        if not url_resolved:
            return [], False, "URL server komplain belum dikonfigurasi."

        borrowed_key = None
        sess = session_pakai
        if sess is None:
            borrowed_key, sess = self._akuisisi_session_relasi(base_url, app_name)

        try:
            return self._ambil_tiket_resolved_server_impl(
                url_resolved, base_url, app_name, sess,
                nama_dicari, nik_fallback, cache_dict, blacklist_set,
                on_total_found, on_item_ready, check_cancel, is_background_poll,
            )
        finally:
            if borrowed_key is not None:
                self._lepas_session_relasi(borrowed_key, sess)

    def _ambil_tiket_resolved_server_impl(
        self,
        url_resolved,
        base_url,
        app_name,
        sess,
        nama_dicari,
        nik_fallback,
        cache_dict,
        blacklist_set,
        on_total_found,
        on_item_ready,
        check_cancel,
        is_background_poll,
    ):
        res_q = sess.get(url_resolved, timeout=self._http_timeout(25))
        if "login" in res_q.url.lower() or "j_spring_security_check" in res_q.text.lower() or "Password ESS" in res_q.text:
            self.app._lakukan_login_http(sess, base_url, app_name)
            res_q = sess.get(url_resolved, timeout=self._http_timeout(25))
            if "login" in res_q.url.lower() or "Password ESS" in res_q.text:
                return [], False, "Sesi login habis."

        if res_q.status_code != 200:
            return [], False, f"HTTP {res_q.status_code}"

        meta = self._ekstrak_info_tabel_outbound_cached(res_q.text, base_url, app_name)
        vs_curr = self.app.extract_viewstate(res_q.text)

        kandidat_filter = []
        if nama_dicari and str(nama_dicari).strip():
            kandidat_filter.append(str(nama_dicari).strip())
        if nik_fallback and str(nik_fallback).strip():
            nk = str(nik_fallback).strip()
            if nk.lower() not in {x.lower() for x in kandidat_filter}:
                kandidat_filter.append(nk)

        keywords_match = list(kandidat_filter)
        daftar_target = []
        seen_nos = set()
        filter_terpakai = kandidat_filter[0] if kandidat_filter else ""
        cache_ref = cache_dict if isinstance(cache_dict, dict) else {}
        bl_sig = frozenset(blacklist_set or ())

        def _extract_tbody_hash(raw_html_or_xml):
            txt_s = raw_html_or_xml or ""
            if "<partial-response" in txt_s:
                blocks = re.findall(r'<!\[CDATA\[(.*?)\]\]>', txt_s, re.DOTALL)
                joined = "\n".join(b for b in blocks if "<tr" in b or "<td" in b or "no records" in b.lower())
            else:
                m_tb = _RE_TBODY_OUTBOUND.search(txt_s)
                joined = m_tb.group(0) if m_tb else ""
            if not joined:
                return None, ""
            return hashlib.blake2b(joined.encode("utf-8", errors="ignore"), digest_size=8).digest(), joined

        def kumpulkan_semua_halaman(filter_val):
            nonlocal vs_curr
            hasil_lokal = []
            seen_lokal = set()

            if meta.get("filter_name") and filter_val:
                res_p1, vs_curr = self._kirim_filter_outbound(sess, url_resolved, meta, vs_curr, filter_val)
            else:
                res_p1 = res_q.text

            # Fast-path tanpa BeautifulSoup jika hasil filter langsung "No records found"
            if "no records found" in (res_p1 or "").lower() and "<a" not in (res_p1 or "").lower():
                return hasil_lokal, None

            h_p1, _ = _extract_tbody_hash(res_p1)
            if is_background_poll and h_p1 is not None:
                prev_state = getattr(self.app, "_resolved_poll_hash_state", None)
                if (
                    isinstance(prev_state, dict)
                    and prev_state.get("hash") == h_p1
                    and prev_state.get("filter") == filter_val
                    and prev_state.get("bl_sig") == bl_sig
                    and prev_state.get("single_page", False)
                ):
                    prev_ids = prev_state.get("ids") or ()
                    if all((nk_p in cache_ref) for nk_p in prev_ids):
                        return "__HASH_HIT__", prev_ids

            total_rec = self._ekstrak_total_records_pf(res_p1)
            rows_p1, count_raw_p1 = self._ekstrak_baris_outbound(
                res_p1, meta, keywords_match, page_first=0, rpp=10, blacklist_set=blacklist_set
            )
            rpp = max(1, count_raw_p1) if count_raw_p1 else 10
            for r in rows_p1:
                r["rpp"] = rpp
                if r["no_komplain"] not in seen_lokal:
                    seen_lokal.add(r["no_komplain"])
                    hasil_lokal.append(r)

            need_more = bool(
                (total_rec and total_rec > count_raw_p1)
                or (total_rec is None and count_raw_p1 >= 10)
            )
            if need_more:
                max_pages = min(25, (total_rec + rpp - 1) // rpp) if total_rec else 15
                seen_page_sigs = {tuple(x["no_komplain"] for x in rows_p1)}
                for pg in range(1, max_pages):
                    if callable(check_cancel) and check_cancel():
                        return hasil_lokal, None
                    first_i = pg * rpp
                    res_pg, vs_curr = self._kirim_page_outbound(
                        sess, url_resolved, meta, vs_curr, first_i, rows_per_page=rpp, nilai_filter=filter_val
                    )
                    rows_pg, count_raw_pg = self._ekstrak_baris_outbound(
                        res_pg, meta, keywords_match, page_first=first_i, rpp=rpp, blacklist_set=blacklist_set
                    )
                    if count_raw_pg == 0:
                        break
                    sig_pg = tuple(x["no_komplain"] for x in rows_pg)
                    if sig_pg and sig_pg in seen_page_sigs:
                        break
                    if sig_pg:
                        seen_page_sigs.add(sig_pg)
                    for r in rows_pg:
                        if r["no_komplain"] not in seen_lokal:
                            seen_lokal.add(r["no_komplain"])
                            hasil_lokal.append(r)
                    if total_rec and (first_i + count_raw_pg) >= total_rec:
                        break
                    if count_raw_pg < rpp:
                        break

            return hasil_lokal, (h_p1 if not need_more else None)

        hash_single_page = None
        if kandidat_filter:
            for idx_k, kw_f in enumerate(kandidat_filter):
                if idx_k > 0:
                    # Throttle fallback NIK saat polling background & hasil kosong (cukup cek di scan ke-1 dan tiap 4 siklus)
                    if is_background_poll:
                        streak_empty = int(getattr(self.app, "_resolved_empty_streak", 0))
                        if streak_empty > 0 and (streak_empty % 4) != 0:
                            break
                    res_q2 = sess.get(url_resolved, timeout=self._http_timeout(25))
                    vs_curr = self.app.extract_viewstate(res_q2.text)
                hasil_k, h_sp = kumpulkan_semua_halaman(kw_f)
                if hasil_k == "__HASH_HIT__":
                    cached_out = [dict(cache_ref[nk_p]) for nk_p in h_sp if nk_p in cache_ref]
                    cached_out.sort(key=lambda x: (float(x.get("tgl_ts") or 0.0), str(x.get("no_komplain") or "")), reverse=True)
                    return cached_out, True, ""
                if hasil_k:
                    filter_terpakai = kw_f
                    hash_single_page = h_sp
                    self.app._resolved_empty_streak = 0
                    for r in hasil_k:
                        if r["no_komplain"] not in seen_nos:
                            seen_nos.add(r["no_komplain"])
                            daftar_target.append(r)
                    break
            else:
                if is_background_poll:
                    self.app._resolved_empty_streak = int(getattr(self.app, "_resolved_empty_streak", 0)) + 1
        else:
            hasil_all, h_sp = kumpulkan_semua_halaman("")
            if hasil_all == "__HASH_HIT__":
                cached_out = [dict(cache_ref[nk_p]) for nk_p in h_sp if nk_p in cache_ref]
                cached_out.sort(key=lambda x: (float(x.get("tgl_ts") or 0.0), str(x.get("no_komplain") or "")), reverse=True)
                return cached_out, True, ""
            daftar_target = hasil_all
            hash_single_page = h_sp

        if callable(check_cancel) and check_cancel():
            return [], False, "Dibatalkan."

        if callable(on_total_found):
            on_total_found(len(daftar_target))

        if not daftar_target:
            return [], True, ""

        hasil_detail = []
        cache_ref = cache_dict if isinstance(cache_dict, dict) else {}

        for target in daftar_target:
            if callable(check_cancel) and check_cancel():
                return hasil_detail, False, "Dibatalkan."
            no_k = target["no_komplain"]
            cached_item = cache_ref.get(no_k)
            if isinstance(cached_item, dict) and cached_item.get("no_komplain") == no_k:
                tk_data = dict(cached_item)
            else:
                try:
                    tk_data = self._tarik_detail_satu_resolved(sess, url_resolved, meta, target, filter_terpakai)
                except Exception as inner_e:
                    print(f"Gagal memuat detail resolved {no_k}: {inner_e}")
                    tk_data = None
                if tk_data:
                    cache_ref[no_k] = dict(tk_data)

            if tk_data:
                hasil_detail.append(tk_data)
                if callable(on_item_ready):
                    on_item_ready(tk_data)

        # Urutkan terbaru paling atas berdasarkan tgl_ts lalu no_komplain
        hasil_detail.sort(key=lambda x: (float(x.get("tgl_ts") or 0.0), str(x.get("no_komplain") or "")), reverse=True)
        if is_background_poll and hash_single_page is not None:
            self.app._resolved_poll_hash_state = {
                "hash": hash_single_page,
                "filter": filter_terpakai,
                "bl_sig": bl_sig,
                "single_page": True,
                "ids": tuple(d["no_komplain"] for d in hasil_detail),
            }
        return hasil_detail, True, ""

    def cari_relasi_otomatis(self):
        """Refresh otomatis tiket RESOLVED atas nama user/NIK yang sedang login."""
        nama_target = getattr(self.app, "nama_user", "") or self.app.kredensial.get("user", "")
        nik_target = self.app.kredensial.get("user", "")
        if not nama_target:
            self.app.tampilkan_popup_modern("Peringatan", "Nama user login tidak terdeteksi!", "warning")
            return
        self.app._resolved_view_mode = "auto"
        self._mulai_pencarian_visual(nama_target, nik_fallback=nik_target, sinkron_state_utama=True)

    def tampilkan_popup_relasi(self):
        """Dialog popup untuk input nama pencarian tiket RESOLVED secara manual."""
        dialog_cari = ctk.CTkToplevel(self.app)
        dialog_cari.title("Pencarian Resolved Manual")
        dialog_cari.configure(fg_color=theme.T["BG_MAIN"])

        window_width = 450
        window_height = 240
        if hasattr(self.app, "posisikan_popup_samping_compact"):
            self.app.posisikan_popup_samping_compact(dialog_cari, window_width, window_height)
        else:
            self.app.update_idletasks()
            x = self.app.winfo_x() + (self.app.winfo_width() // 2) - (window_width // 2)
            y = self.app.winfo_y() + (self.app.winfo_height() // 2) - (window_height // 2)
            dialog_cari.geometry(f"{window_width}x{window_height}+{x}+{y}")
        dialog_cari.attributes("-topmost", True)
        dialog_cari.resizable(False, False)
        dialog_cari.grab_set()

        frame_dalam = ctk.CTkFrame(dialog_cari, fg_color=theme.T["BG_SURFACE"], corner_radius=12, border_width=1, border_color=theme.T["BORDER_DEFAULT"])
        frame_dalam.pack(expand=True, fill="both", padx=15, pady=15)

        ctk.CTkLabel(frame_dalam, text="🔍 PENCARIAN TIKET RESOLVED", font=theme.get_font(self.app, size=15, weight="bold"), text_color=theme.T["SUCCESS_TEXT"]).pack(pady=(20, 10))
        ctk.CTkLabel(frame_dalam, text="Silahkan masukkan nama / NIK pembuat laporan:", text_color=theme.T["TEXT_MUTED"], font=theme.get_font(self.app, size=12)).pack(pady=(0, 15))

        ent_nama = ctk.CTkEntry(frame_dalam, width=320, height=35, fg_color=theme.T["BG_INPUT"], text_color=theme.T["TEXT_PRIMARY"], border_color=theme.T["BORDER_DEFAULT"], placeholder_text="Ketik Nama / NIK Pembuat...", font=theme.get_font(self.app, size=13))
        ent_nama.pack(pady=(0, 20))
        ent_nama.focus()

        frame_tombol = ctk.CTkFrame(frame_dalam, fg_color="transparent")
        frame_tombol.pack(fill="x", padx=40)

        def proses_pencarian(event=None):
            nama_dicari = ent_nama.get().strip()
            if nama_dicari:
                dialog_cari.destroy()
                self.app._resolved_view_mode = "manual"
                self._mulai_pencarian_visual(nama_dicari, nik_fallback="", sinkron_state_utama=False)

        ent_nama.bind("<Return>", proses_pencarian)
        dialog_cari.bind("<Escape>", lambda _e: dialog_cari.destroy() if dialog_cari.winfo_exists() else None)

        ctk.CTkButton(frame_tombol, text="BATAL", width=100, height=35, fg_color="transparent", border_width=1, border_color=theme.T["BORDER_DEFAULT"], hover_color=theme.T["BG_HOVER"], command=dialog_cari.destroy).pack(side="left", expand=True, padx=5)
        ctk.CTkButton(frame_tombol, text="CARI TIKET", width=120, height=35, fg_color=theme.T["SUCCESS"], text_color=theme.T["TEXT_ON_SOLID"], font=theme.get_font(self.app, weight="bold"), command=proses_pencarian).pack(side="right", expand=True, padx=5)

    def _mulai_pencarian_visual(self, nama_dicari, nik_fallback="", sinkron_state_utama=False):
        self.app._resolved_search_token = int(getattr(self.app, "_resolved_search_token", 0)) + 1
        token_cari = self.app._resolved_search_token

        for w in self.app.scroll_relasi.winfo_children():
            w.destroy()

        loading_card = ctk.CTkFrame(self.app.scroll_relasi, fg_color=theme.T["BG_INSET"], corner_radius=8, border_width=1, border_color=theme.T["BORDER_SUBTLE"])
        loading_card.pack(fill="x", pady=4, padx=5)
        ctk.CTkLabel(loading_card, text="✅ RESOLVED", font=theme.get_font(self.app, size=11, weight="bold"), text_color=theme.T["SUCCESS_TEXT"]).pack(side="left", padx=10, pady=8)
        ctk.CTkLabel(loading_card, text=f"Menelusuri semua tiket resolved '{nama_dicari}'...", font=theme.get_font(self.app, size=11, slant="italic"), text_color=theme.T["WARNING_TEXT"]).pack(side="left", padx=5)

        threading.Thread(
            target=self.proses_pencarian_relasi,
            args=(nama_dicari, nik_fallback, token_cari, sinkron_state_utama),
            daemon=True,
        ).start()

    def proses_pencarian_relasi(self, nama_dicari, nik_fallback="", token_cari=None, sinkron_state_utama=False):
        try:
            def is_cancelled():
                return token_cari is not None and getattr(self.app, "_resolved_search_token", 0) != token_cari

            cache_use = self.app._resolved_outbound_cache if sinkron_state_utama else {}
            bl_use = getattr(self.app, "tiket_resolved_tutup_blacklist", set())

            hasil_list, ok, err_msg = self.ambil_tiket_resolved_server(
                nama_dicari,
                nik_fallback=nik_fallback,
                session_pakai=None,
                cache_dict=cache_use,
                blacklist_set=bl_use,
                check_cancel=is_cancelled,
            )

            if is_cancelled():
                return

            if not ok and err_msg:
                self.app.after(0, lambda m=err_msg: self.app.tampilkan_toast_kecil(f"Gagal memuat RESOLVED: {m}", 2600, "error"))
                self.app.after(0, lambda: self.siapkan_layar_hasil(0, nama_dicari))
                return

            if sinkron_state_utama:
                self.app.tiket_resolved_aktif = {tk_d["no_komplain"]: tk_d for tk_d in hasil_list}
                self.app._resolved_render_sig = tuple(tk_d["no_komplain"] for tk_d in hasil_list)
                self.app.after(0, self.app.update_count_kanan)

            def render_semua():
                if is_cancelled():
                    return
                self.render_daftar_resolved(hasil_list, nama_dicari)

            self.app.after(0, render_semua)
        except Exception as e:
            err_s = str(e)
            self.app.after(0, lambda m=err_s: self.app.tampilkan_popup_modern("Pencarian Gagal", f"Terjadi kesalahan:\n{m}", "error"))

    def siapkan_layar_hasil(self, jumlah, nama_dicari):
        if not (hasattr(self.app, "scroll_relasi") and self.app.scroll_relasi.winfo_exists()):
            return
        for widget in self.app.scroll_relasi.winfo_children():
            widget.destroy()

        self.app._resolved_header_status_lbl = None
        if jumlah == 0:
            lbl_st = ctk.CTkLabel(
                self.app.scroll_relasi,
                text=f"✅ Tidak ada tiket Resolved terbuka atas nama '{nama_dicari}'.",
                text_color=theme.T["TEXT_MUTED"],
                font=theme.get_font(self.app, size=12, weight="bold"),
                wraplength=320
            )
            lbl_st.pack(pady=15)
            self.app._resolved_header_status_lbl = lbl_st
        else:
            lbl_st = ctk.CTkLabel(
                self.app.scroll_relasi,
                text=f"✅ Ditemukan {jumlah} tiket resolved ({nama_dicari})",
                text_color=theme.T["SUCCESS_TEXT"],
                font=theme.get_font(self.app, size=12, weight="bold"),
                wraplength=340
            )
            lbl_st.pack(pady=5)
            self.app._resolved_header_status_lbl = lbl_st

    def _sinkronkan_teks_jumlah_resolved(self):
        """Perbarui teks jumlah di dalam panel scroll_relasi agar selalu sinkron dengan jumlah kartu."""
        if getattr(self.app, "_resolved_view_mode", "auto") != "auto":
            return
        jml = len(getattr(self.app, "tiket_resolved_aktif", {}))
        nama_lbl = getattr(self.app, "nama_user", "") or self.app.kredensial.get("user", "")
        lbl_st = getattr(self.app, "_resolved_header_status_lbl", None)
        if lbl_st is not None and lbl_st.winfo_exists():
            if jml == 0:
                lbl_st.configure(
                    text=f"✅ Tidak ada tiket Resolved terbuka atas nama '{nama_lbl}'.",
                    text_color=theme.T["TEXT_MUTED"]
                )
            else:
                lbl_st.configure(
                    text=f"✅ Ditemukan {jml} tiket resolved ({nama_lbl})",
                    text_color=theme.T["SUCCESS_TEXT"]
                )

    def render_daftar_resolved(self, daftar_tiket, nama_label=""):
        """Render ulang seluruh daftar kartu RESOLVED secara bersih (terurut terbaru paling atas)."""
        if not (hasattr(self.app, "scroll_relasi") and self.app.scroll_relasi.winfo_exists()):
            return
        daftar_urut = sorted(
            daftar_tiket or [],
            key=lambda x: (float(x.get("tgl_ts") or 0.0), str(x.get("no_komplain") or "")),
            reverse=True,
        )
        lbl_nama = nama_label or getattr(self.app, "nama_user", "") or self.app.kredensial.get("user", "")
        self.siapkan_layar_hasil(len(daftar_urut), lbl_nama)
        for tk_data in daftar_urut:
            self.render_satu_kartu_relasi(tk_data)

    def render_satu_kartu_relasi(self, tiket):
        card = ctk.CTkFrame(self.app.scroll_relasi, fg_color=theme.T["BG_CARD"], corner_radius=10, border_width=1, border_color=theme.T["BORDER_DEFAULT"])
        card.pack(fill="x", pady=4, padx=5)

        content_frame = ctk.CTkFrame(card, fg_color="transparent")
        content_frame.pack(fill="both", expand=True, padx=12, pady=10)

        top_row = ctk.CTkFrame(content_frame, fg_color="transparent")
        top_row.pack(fill="x", pady=(0, 6))

        ctk.CTkButton(
            top_row,
            text=tiket["no_komplain"],
            font=theme.get_font(self.app, size=14, weight="bold"),
            fg_color="transparent",
            hover_color=theme.T["BG_HOVER"],
            text_color=theme.T["TEXT_PRIMARY"],
            width=10,
            height=24,
            anchor="w",
            cursor="hand2",
            command=lambda n=tiket["no_komplain"]: self.app.salin_dengan_toast(n)
        ).pack(side="left")

        no_asal = tiket.get("no_komplain_asal", "")
        if no_asal and no_asal != "-":
            ctk.CTkButton(
                top_row,
                text=f"> Asal: {no_asal}",
                font=theme.get_font(self.app, size=12, weight="bold"),
                fg_color="transparent",
                hover_color=theme.T["BG_HOVER"],
                text_color=theme.T["INFO_TEXT"],
                width=10,
                height=24,
                anchor="w",
                cursor="hand2",
                command=lambda n=no_asal: self.app.salin_dengan_toast(n)
            ).pack(side="left", padx=4)

        info_frame = ctk.CTkFrame(content_frame, fg_color="transparent")
        info_frame.pack(fill="x")

        row_idx = 0

        def buat_baris_info(label, teks, warna):
            nonlocal row_idx
            if teks and teks != "-":
                ctk.CTkLabel(info_frame, text=label, width=80, anchor="w", text_color=theme.T["TEXT_MUTED"], font=theme.get_font(self.app, size=11)).grid(row=row_idx, column=0, sticky="w", pady=1)
                ctk.CTkLabel(info_frame, text=f": {teks}", text_color=warna, font=theme.get_font(self.app, size=11, weight="bold")).grid(row=row_idx, column=1, sticky="w", pady=1)
                row_idx += 1

        buat_baris_info("Pembuat", tiket.get("pembuat"), theme.T["ACCENT_TEXT"])
        buat_baris_info("Pengambil", tiket.get("pengambil"), theme.T["SUCCESS_TEXT"])
        buat_baris_info("Penyelesai", tiket.get("penyelesai"), theme.T["WARNING_TEXT"])
        buat_baris_info("Tgl Resolved", tiket.get("tgl_selesai"), theme.T["INFO_TEXT"])

        ui_sc_rel = self.app._ambil_skala_widget(card) if hasattr(self.app, "_ambil_skala_widget") else 0.8

        def buat_kotak_teks_copy(label, teks, warna, tinggi=48):
            nonlocal row_idx
            if teks and teks != "-":
                ctk.CTkLabel(info_frame, text=label, width=80, anchor="nw", text_color=theme.T["TEXT_MUTED"], font=theme.get_font(self.app, size=11)).grid(row=row_idx, column=0, sticky="nw", pady=(4, 1))

                tb = theme.FastTextBox(info_frame, height=tinggi, fg_color=theme.c("BG_CARD"), text_color=warna, font=theme.get_font(self.app, size=11), wrap="word", ui_scale=ui_sc_rel, bg_token="BG_CARD")
                tb.grid(row=row_idx, column=1, sticky="nsew", pady=(4, 1), padx=(0, 5))
                tb.insert("1.0", f": {teks}")
                tb.configure(state="disabled")
                row_idx += 1

        buat_kotak_teks_copy("Solusi", tiket.get("jawaban_solusi"), theme.c("INFO_TEXT"), tinggi=45)
        buat_kotak_teks_copy("Deskripsi", tiket.get("deskripsi"), theme.c("TEXT_PRIMARY"), tinggi=55)

        aksi_frame = ctk.CTkFrame(content_frame, fg_color="transparent")
        aksi_frame.pack(fill="x", pady=(8, 0))

        if tiket.get("tutup_id"):
            btn_tutup = ctk.CTkButton(aksi_frame, text="✅ TUTUP TIKET", height=26, fg_color=theme.T["SUCCESS"], text_color=theme.T["TEXT_ON_SOLID"], hover_color=theme.T["SUCCESS_HOVER"], font=theme.get_font(self.app, size=11, weight="bold"))

            def aksi_klik(btn_widget=btn_tutup, tk_data=tiket, crd=card):
                no_k_klik = tk_data["no_komplain"]
                if no_k_klik in getattr(self.app, "tiket_resolved_sedang_ditutup", set()):
                    return
                if hasattr(self.app, "tiket_resolved_sedang_ditutup"):
                    self.app.tiket_resolved_sedang_ditutup.add(no_k_klik)
                if hasattr(self.app, "tiket_resolved_tutup_blacklist"):
                    self.app.tiket_resolved_tutup_blacklist.add(no_k_klik)
                if hasattr(self.app, "tiket_resolved_aktif"):
                    self.app.tiket_resolved_aktif.pop(no_k_klik, None)
                if hasattr(self.app, "_resolved_outbound_cache"):
                    self.app._resolved_outbound_cache.pop(no_k_klik, None)
                if crd and crd.winfo_exists():
                    crd.destroy()
                self.app.update_count_kanan()
                self._sinkronkan_teks_jumlah_resolved()
                # Buat kartu progres LOG langsung di main thread agar bebas race condition saat tutup 2+ CO sekaligus
                log_ui = None
                if hasattr(self.app, "frame_list_log") and self.app.frame_list_log.winfo_exists():
                    log_ui = self._tampilkan_log_tutup_resolved(no_k_klik, no_asal=tk_data.get("no_komplain_asal", ""))
                threading.Thread(target=self.eksekusi_tutup_tiket_otomatis, args=(tk_data, log_ui), daemon=True).start()

            btn_tutup.configure(command=aksi_klik)
            btn_tutup.pack(side="right")

    def _tampilkan_log_tutup_resolved(self, no_komplain, no_asal=""):
        """Buat kartu progres tutup tiket RESOLVED di tab LOG panel kanan bawah."""
        warna_aksen = self.app.COLOR_SUCCESS
        log_key = f"CLS_{no_komplain}"

        old_card = self.app.log_kirim_aktif.get(log_key)
        if old_card is not None and old_card.winfo_exists():
            try:
                old_card.destroy()
            except Exception:
                pass

        card_log = ctk.CTkFrame(
            self.app.frame_list_log, fg_color=theme.T["BG_INSET"], corner_radius=8,
            border_width=1, border_color=warna_aksen
        )
        card_log.pack(fill="x", pady=4, padx=2)

        row_hdr = ctk.CTkFrame(card_log, fg_color="transparent")
        row_hdr.pack(fill="x", padx=10, pady=(8, 0))
        ctk.CTkLabel(
            row_hdr, text=f"✅ Tutup {no_komplain}",
            font=theme.get_font(self.app, size=12, weight="bold"), text_color=warna_aksen
        ).pack(side="left")
        if no_asal and no_asal != "-":
            ctk.CTkLabel(
                row_hdr, text=f"Asal: {no_asal}",
                font=theme.get_font(self.app, size=11, weight="bold"), text_color=theme.T["INFO_TEXT"]
            ).pack(side="right")

        lbl_status = ctk.CTkLabel(
            card_log, text="Menyiapkan sesi tutup tiket...",
            font=theme.get_font(self.app, size=11), text_color=theme.T["WARNING_TEXT"],
            anchor="w", justify="left"
        )
        lbl_status.pack(anchor="w", padx=10, pady=(2, 4))

        progress = ctk.CTkProgressBar(card_log, height=8, progress_color=warna_aksen)
        progress.pack(fill="x", padx=10, pady=(0, 10))
        progress.set(0.1)

        self.app.log_kirim_aktif[log_key] = card_log
        self.app.update_count_kanan()
        if not getattr(self.app, "compact_mode", False):
            self.app.switch_tab_kanan("log")
        return log_key, card_log, lbl_status, progress

    def eksekusi_tutup_tiket_otomatis(self, tiket_data, log_ui=None):
        no_k = tiket_data["no_komplain"]
        no_asal = tiket_data.get("no_komplain_asal", "")
        log_key = f"CLS_{no_k}"
        ui_ref = {"card": None, "lbl": None, "prog": None}

        if isinstance(log_ui, tuple) and len(log_ui) == 4:
            log_key, ui_ref["card"], ui_ref["lbl"], ui_ref["prog"] = log_ui
        else:
            def init_card():
                if not (hasattr(self.app, "frame_list_log") and self.app.frame_list_log.winfo_exists()):
                    return
                k_l, c_l, l_s, p_b = self._tampilkan_log_tutup_resolved(no_k, no_asal=no_asal)
                ui_ref["card"] = c_l
                ui_ref["lbl"] = l_s
                ui_ref["prog"] = p_b
            self.app.after(0, init_card)

        def update_log(pesan, persen, warna=self.app.COLOR_WARNING, border_c=None):
            def apply_u():
                c_l = ui_ref.get("card") or self.app.log_kirim_aktif.get(log_key)
                l_s = ui_ref.get("lbl")
                p_b = ui_ref.get("prog")
                if c_l is not None and c_l.winfo_exists():
                    if border_c:
                        c_l.configure(border_color=border_c)
                    if l_s is not None and l_s.winfo_exists():
                        l_s.configure(text=pesan, text_color=warna)
                    if p_b is not None and p_b.winfo_exists():
                        if border_c:
                            p_b.configure(progress_color=border_c)
                        p_b.set(max(0.0, min(1.0, float(persen))))
            self.app.after(0, apply_u)

        def hapus_log():
            c_l = ui_ref.get("card")
            c_map = self.app.log_kirim_aktif.pop(log_key, None)
            for target_c in (c_l, c_map):
                if target_c is not None and target_c.winfo_exists():
                    try:
                        target_c.destroy()
                    except Exception:
                        pass
            self.app.update_count_kanan()

        def pulihkan_tiket(pesan_toast, tipe_toast="warning"):
            if hasattr(self.app, "tiket_resolved_sedang_ditutup"):
                self.app.tiket_resolved_sedang_ditutup.discard(no_k)
            if hasattr(self.app, "tiket_resolved_tutup_blacklist"):
                self.app.tiket_resolved_tutup_blacklist.discard(no_k)
            if hasattr(self.app, "tiket_resolved_aktif"):
                self.app.tiket_resolved_aktif[no_k] = tiket_data
            self.app.update_count_kanan()
            if getattr(self.app, "_resolved_view_mode", "auto") == "auto":
                self.render_daftar_resolved(list(self.app.tiket_resolved_aktif.values()))
            self.app.tampilkan_toast_kecil(pesan_toast, 3000, tipe_toast)

        url_action_orig = tiket_data["url_action"]
        kandidat_srv = self._dapatkan_daftar_server_aksi({"detail_url": url_action_orig})
        if not kandidat_srv:
            parsed_o = urlparse(url_action_orig)
            b_o = f"{parsed_o.scheme}://{parsed_o.netloc}" if parsed_o.scheme and parsed_o.netloc else ""
            p_o = [p for p in parsed_o.path.split("/") if p]
            a_o = p_o[0] if p_o else "coweb1"
            kandidat_srv = [(b_o, a_o, f"{parsed_o.netloc}/{a_o}", "NORMAL")]

        max_coba = max(1, min(3, len(kandidat_srv)))
        err_akhir = ""

        for idx_srv in range(max_coba):
            base_url, app_name, host_lbl, _srv_st = kandidat_srv[idx_srv]
            url_action = (
                self.app.ganti_server_url(url_action_orig, base_url, app_name)
                if hasattr(self.app, "ganti_server_url") and base_url
                else url_action_orig
            )
            tag_srv = f" [{host_lbl}]" if host_lbl else ""
            t_start = time.time()
            slow_sem_t = None
            slow_sem_t_acq = False
            pool_key_t = None
            session = None
            try:
                t_eks_t = self._timeout_ekstrak_detik()
                suf_slow_t = f" (batas {t_eks_t} dtk)" if t_eks_t >= 30 else ""
                if self._is_antre_per_ip() and base_url:
                    slow_sem_t, host_lbl_t = self._get_slow_relasi_semaphore(base_url)
                    if not slow_sem_t.acquire(blocking=False):
                        update_log(f"⏸ Antre tutup CO di {host_lbl_t} (1 req/IP)...", 0.08, self.app.COLOR_WARNING)
                        while getattr(self.app, "sistem_berjalan", True):
                            if slow_sem_t.acquire(timeout=0.5):
                                slow_sem_t_acq = True
                                break
                            if not self._is_antre_per_ip():
                                break
                    else:
                        slow_sem_t_acq = True

                update_log(f"Menghubungkan{tag_srv} & buka detail{suf_slow_t}...", 0.25, self.app.COLOR_WARNING)
                pool_key_t, session = self._akuisisi_session_relasi(base_url, app_name)

                res_fresh = session.get(url_action, timeout=self._http_timeout(30))
                if "login" in res_fresh.url.lower() or "Password ESS" in res_fresh.text:
                    self.app._lakukan_login_http(session, base_url, app_name)
                    res_fresh = session.get(url_action, timeout=self._http_timeout(30))

                vs_fresh = self.app.extract_viewstate(res_fresh.text) or tiket_data.get("vs", "")
                soup_fresh = BeautifulSoup(res_fresh.text, "lxml")

                update_log(f"Mendeteksi tombol Tutup{tag_srv}...", 0.55, self.app.COLOR_ACCENT)
                tutup_id = None
                form_tutup = None
                tutup_extra = {}

                for btn in soup_fresh.find_all(["button", "input", "a"]):
                    teks = (btn.get_text(strip=True) or btn.get("value", "")).lower()
                    id_btn = (btn.get("id") or "").lower()
                    onclick = (btn.get("onclick") or "").lower()

                    if "ui-confirmdialog" in " ".join(btn.get("class", [])).lower():
                        continue

                    if teks == "tutup" or "btnselesai" in id_btn or "btntutup" in id_btn or "processresolve" in onclick or "processclose" in onclick:
                        tutup_id = btn.get("id")
                        konf = self.app.ekstrak_konfigurasi_pf_ajax(soup_fresh, btn.get("onclick", ""))
                        if konf.get("source"):
                            tutup_id = konf["source"]
                        form_tutup = konf.get("form") or (tutup_id.split(":")[0] if tutup_id and ":" in tutup_id else "j_idt30")
                        tutup_extra = self.app.ekstrak_field_tambahan_form(soup_fresh, form_tutup)
                        break

                if not tutup_id:
                    teks_up = res_fresh.text.upper()
                    if "CLOSED" in teks_up and "RESOLVED" not in teks_up:
                        if hasattr(self.app, "_catat_kesehatan_link") and base_url:
                            self.app._catat_kesehatan_link(base_url, app_name, sukses=True, latency=max(0.05, time.time() - t_start), is_ekstrak=True)
                        update_log("✅ Tiket sudah berstatus CLOSED!", 1.0, self.app.COLOR_SUCCESS, self.app.COLOR_SUCCESS)
                        def selesai_sudah_tutup():
                            if hasattr(self.app, "tiket_resolved_sedang_ditutup"):
                                self.app.tiket_resolved_sedang_ditutup.discard(no_k)
                            self.app.update_count_kanan()
                            self._sinkronkan_teks_jumlah_resolved()
                            self.app.tampilkan_toast_kecil(f"CO {no_k} sudah tertutup di server.", 2400, "success")
                        self.app.after(0, selesai_sudah_tutup)
                        self.app.after(2200, hapus_log)
                        return

                    update_log("❌ Tombol Tutup tidak ditemukan di server!", 0.0, self.app.COLOR_DANGER, self.app.COLOR_DANGER)
                    self.app.after(0, lambda: pulihkan_tiket(f"Tombol Tutup {no_k} tidak terdeteksi di server.", "error"))
                    self.app.after(3500, hapus_log)
                    return

                update_log(f"Mengirim konfirmasi tutup{tag_srv}...", 0.80, self.app.COLOR_ACCENT)
                payload = {}
                payload.update(tutup_extra)
                payload.update({
                    "javax.faces.partial.ajax": "true",
                    "javax.faces.source": tutup_id,
                    "javax.faces.partial.execute": "@all",
                    "javax.faces.partial.render": "@all",
                    tutup_id: tutup_id,
                    form_tutup: form_tutup,
                    "javax.faces.ViewState": vs_fresh,
                })

                headers = {"Faces-Request": "partial/ajax", "X-Requested-With": "XMLHttpRequest", "Referer": url_action}
                res_tutup = session.post(url_action, data=payload, headers=headers, timeout=self._http_timeout(30))
                text_final = res_tutup.text.lower()

                if "error" not in text_final or "sukses" in text_final or "berhasil" in text_final or "info" in text_final:
                    if hasattr(self.app, "_catat_kesehatan_link") and base_url:
                        self.app._catat_kesehatan_link(base_url, app_name, sukses=True, latency=max(0.05, time.time() - t_start), is_ekstrak=True)
                    update_log("✅ Tiket berhasil ditutup!", 1.0, self.app.COLOR_SUCCESS, self.app.COLOR_SUCCESS)

                    def setelah_tutup():
                        if hasattr(self.app, "tiket_resolved_sedang_ditutup"):
                            self.app.tiket_resolved_sedang_ditutup.discard(no_k)
                        self.app.update_count_kanan()
                        self._sinkronkan_teks_jumlah_resolved()
                        if no_asal and no_asal != "-":
                            self.app.tampilkan_toast_kecil(f"CO {no_k} ditutup (Asal: {no_asal})", 2800, "success")
                        else:
                            self.app.tampilkan_toast_kecil(f"CO {no_k} berhasil ditutup!", 2400, "success")

                    self.app.after(0, setelah_tutup)
                    self.app.after(2500, hapus_log)
                    return
                else:
                    update_log("⚠️ Server tidak merespon sukses.", 0.5, self.app.COLOR_WARNING, self.app.COLOR_WARNING)
                    self.app.after(0, lambda: pulihkan_tiket(f"Gagal menutup CO {no_k} (respon server tidak sukses)", "warning"))
                    self.app.after(3500, hapus_log)
                    return

            except Exception as e:
                err_akhir = str(e)
                is_net_err = (
                    self.app._is_error_jaringan_server(e)
                    if hasattr(self.app, "_is_error_jaringan_server")
                    else isinstance(e, (requests.exceptions.Timeout, requests.exceptions.ConnectionError))
                )
                if is_net_err and base_url and hasattr(self.app, "_catat_kesehatan_link"):
                    self.app._catat_kesehatan_link(base_url, app_name, sukses=False, err_msg=err_akhir)
                if is_net_err and (idx_srv + 1) < max_coba:
                    next_lbl = kandidat_srv[idx_srv + 1][2]
                    update_log(f"🔀 Timeout — pindah ke {next_lbl}...", 0.12, self.app.COLOR_WARNING)
                    time.sleep(0.5)
                    continue
                update_log(f"❌ Gagal: {err_akhir[:48]}", 0.0, self.app.COLOR_DANGER, self.app.COLOR_DANGER)
                self.app.after(0, lambda m=err_akhir: pulihkan_tiket(f"Gagal menutup CO {no_k}: {m[:45]}", "error"))
                self.app.after(4000, hapus_log)
                return
            finally:
                if pool_key_t is not None and session is not None:
                    self._lepas_session_relasi(pool_key_t, session)
                if slow_sem_t_acq and slow_sem_t is not None:
                    try:
                        slow_sem_t.release()
                    except Exception:
                        pass

    # =========================================================================
    # 🔗 FITUR BARU: BUAT RELASI KOMPLAIN & PARALEL CO (HTTP MURNI)
    # =========================================================================
    def _pasang_pemilih_masalah(self, win, body, box_pilihan, state, on_pilih_berubah, get_fetch_params):
        """Komponen pemilih masalah bersama (Sering Digunakan + Cari + Pin ⭐ ke masalah_sering.json)."""
        lbl_step_masalah = ctk.CTkLabel(
            body, text="2. Pilih Masalah (Sering Digunakan):",
            font=theme.get_font(self.app, size=12, weight="bold"), text_color=theme.T["TEXT_PRIMARY"], anchor="w"
        )
        lbl_step_masalah.pack(fill="x", pady=(4, 4), before=box_pilihan)

        frame_freq = ctk.CTkFrame(body, fg_color=theme.T["BG_CARD"], corner_radius=8)
        frame_freq.pack(fill="x", pady=(0, 8), before=box_pilihan)

        frame_lainnya = ctk.CTkFrame(body, fg_color=theme.T["BG_INSET"], corner_radius=8, border_width=1, border_color=theme.T["BORDER_DEFAULT"])

        row_search_lain = ctk.CTkFrame(frame_lainnya, fg_color="transparent")
        row_search_lain.pack(fill="x", padx=8, pady=(8, 4))

        ent_cari_lain = ctk.CTkEntry(
            row_search_lain, height=30,
            fg_color=theme.T["BG_INPUT"], text_color=theme.T["TEXT_PRIMARY"],
            border_color=theme.T["BORDER_DEFAULT"],
            placeholder_text="🔍 Cari kategori / nama masalah...",
            font=theme.get_font(self.app, size=11)
        )
        ent_cari_lain.pack(side="left", fill="x", expand=True, padx=(0, 6))

        btn_refresh_lain = ctk.CTkButton(
            row_search_lain, text="🔄", width=32, height=30,
            fg_color=theme.T["BG_ELEVATED"], hover_color=theme.T["BG_HOVER"], text_color=theme.T["TEXT_PRIMARY"],
            font=theme.get_font(self.app, size=12, weight="bold")
        )
        btn_refresh_lain.pack(side="right")

        lbl_status_lain = ctk.CTkLabel(
            frame_lainnya, text="", font=theme.get_font(self.app, size=11), text_color=theme.T["WARNING_TEXT"],
            anchor="w", justify="left", wraplength=520
        )
        lbl_status_lain.pack(fill="x", padx=10, pady=(0, 4))

        scroll_lain = ctk.CTkScrollableFrame(frame_lainnya, fg_color="transparent", height=175)
        scroll_lain.pack(fill="x", padx=6, pady=(0, 8))

        def get_grup_key():
            if state["tujuan"] == "CABANG":
                return "CABANG"
            return "HO_SD7" if state.get("pelaksana") == "SD7" else "HO_SD4"

        def label_pelaksana_teks():
            if state["tujuan"] == "CABANG":
                return "Cabang (Pelaksana EDP)"
            return f"IT HO (Pelaksana {state.get('pelaksana') or 'SD4'})"

        def tandai_tombol_freq(nama_aktif):
            for nm, b in state["freq_buttons"].items():
                if not b.winfo_exists():
                    continue
                if nm == nama_aktif:
                    b.configure(fg_color=theme.T["ACCENT"], text_color=theme.T["TEXT_ON_SOLID"], hover_color=theme.T["ACCENT_HOVER"])
                elif nm == "__LAINNYA__":
                    b.configure(
                        fg_color=theme.T["WARNING"] if state["mode_lainnya"] else theme.T["BG_ELEVATED"],
                        text_color=theme.T["TEXT_ON_SOLID"] if state["mode_lainnya"] else theme.T["WARNING_TEXT"],
                        hover_color=theme.T["WARNING_HOVER"] if state["mode_lainnya"] else theme.T["BG_HOVER"]
                    )
                else:
                    b.configure(fg_color=theme.T["BG_ELEVATED"], text_color=theme.T["TEXT_PRIMARY"], hover_color=theme.T["BG_HOVER"])

        def pilih_masalah_sering(nama_masalah):
            state["masalah"] = nama_masalah
            state["masalah_item"] = None
            state["mode_lainnya"] = False
            if frame_lainnya.winfo_manager():
                frame_lainnya.pack_forget()
            tandai_tombol_freq(nama_masalah)
            on_pilih_berubah(fokus_ket=True)

        def bangun_grid_sering():
            for w in frame_freq.winfo_children():
                w.destroy()
            state["freq_buttons"] = {}

            grup_key = get_grup_key()
            daftar_sering = load_masalah_sering().get(grup_key, [])

            grid_f = ctk.CTkFrame(frame_freq, fg_color="transparent")
            grid_f.pack(fill="x", padx=8, pady=8)
            grid_f.columnconfigure(0, weight=1, uniform="freq_cols")
            grid_f.columnconfigure(1, weight=1, uniform="freq_cols")

            for idx, nama_m in enumerate(daftar_sering):
                r, c = divmod(idx, 2)
                slot = ctk.CTkFrame(grid_f, fg_color="transparent")
                slot.grid(row=r, column=c, padx=3, pady=3, sticky="ew")
                slot.columnconfigure(0, weight=1)

                b = ctk.CTkButton(
                    slot, text=nama_m, height=32, width=1,
                    fg_color=theme.T["BG_ELEVATED"], text_color=theme.T["TEXT_PRIMARY"], hover_color=theme.T["BG_HOVER"],
                    font=theme.get_font(self.app, size=11, weight="bold"), anchor="w",
                    command=lambda nm=nama_m: pilih_masalah_sering(nm)
                )
                b.grid(row=0, column=0, padx=(0, 2), sticky="ew")

                def lepas_pin_cepat(nm=nama_m, gk=grup_key):
                    toggle_pin_masalah_sering(gk, nm)
                    bangun_grid_sering()
                    if state["mode_lainnya"]:
                        render_list_lainnya()
                    on_pilih_berubah(fokus_ket=False)
                    if hasattr(self.app, "tampilkan_toast_kecil"):
                        self.app.tampilkan_toast_kecil(f"'{nm}' dihapus dari Sering Digunakan", 1800, "info")

                btn_x = ctk.CTkButton(
                    slot, text="✕", width=24, height=32,
                    fg_color=theme.T["DANGER_BG"], text_color=theme.T["DANGER_TEXT"],
                    hover_color=theme.T["DANGER_BG"], font=theme.get_font(self.app, size=11, weight="bold"),
                    command=lepas_pin_cepat
                )
                btn_x.grid(row=0, column=1, sticky="e")
                state["freq_buttons"][nama_m] = b

            row_lain = (len(daftar_sering) + 1) // 2
            teks_btn_lain = (
                "🔍  Cari Kategori Masalah (Klik ☆ di hasil untuk pin ke Sering Digunakan)..."
                if not daftar_sering
                else "➕  Lainnya (Cari kategori masalah / Pin ☆ ke Sering Digunakan)..."
            )
            btn_lain = ctk.CTkButton(
                grid_f, text=teks_btn_lain, height=32,
                fg_color=theme.T["BG_ELEVATED"], text_color=theme.T["WARNING_TEXT"], hover_color=theme.T["BG_HOVER"],
                border_width=1, border_color=theme.T["WARNING_BORDER"],
                font=theme.get_font(self.app, size=11, weight="bold"),
                command=klik_lainnya
            )
            btn_lain.grid(row=row_lain, column=0, columnspan=2, padx=3, pady=(6 if daftar_sering else 2, 2), sticky="ew")
            state["freq_buttons"]["__LAINNYA__"] = btn_lain
            tandai_tombol_freq(state["masalah"])
            return len(daftar_sering)

        def render_list_lainnya(event=None):
            for w in scroll_lain.winfo_children():
                w.destroy()

            if state["loading_lainnya"]:
                ctk.CTkLabel(scroll_lain, text="⏳ Menarik daftar masalah dari server CO...", text_color=theme.T["ACCENT_TEXT"], font=theme.get_font(self.app, size=11)).pack(pady=16)
                return

            q = ent_cari_lain.get().strip().lower()
            grup_key = get_grup_key()
            sering_norm = {_norm_alnum(x) for x in load_masalah_sering().get(grup_key, [])}

            items = []
            for it in state["daftar_lainnya"]:
                gabung = f"{it.get('kategori', '')} {it.get('masalah', '')} {it.get('deskripsi', '')} {it.get('pelaksana', '')}".lower()
                if q and q not in gabung:
                    continue
                items.append(it)

            if not items:
                ctk.CTkLabel(scroll_lain, text="Tidak ada kategori masalah yang cocok.", text_color=theme.T["TEXT_MUTED"], font=theme.get_font(self.app, size=11)).pack(pady=16)
                return

            for it in items:
                masalah_txt = it.get("masalah", "")
                kat_txt = it.get("kategori", "")
                pel_txt = it.get("pelaksana", "")
                is_sel = _norm_text(state["masalah"]) == _norm_text(masalah_txt)
                is_pinned = _norm_alnum(masalah_txt) in sering_norm

                row_bg = theme.c("ACCENT_BG") if is_sel else theme.c("BG_CARD")
                row_wrap = tk.Frame(scroll_lain, bg=row_bg, highlightbackground=theme.c("BORDER_SUBTLE"), highlightthickness=1, bd=0)
                row_wrap.pack(fill="x", padx=2, pady=2)

                btn_txt = f"{masalah_txt}"
                if kat_txt or pel_txt:
                    meta = " | ".join(x for x in (kat_txt, pel_txt) if x)
                    btn_txt = f"{masalah_txt}   —   {meta}"

                def klik_item(rec=it):
                    state["masalah"] = rec.get("masalah", "")
                    state["masalah_item"] = rec
                    tandai_tombol_freq(state["masalah"])
                    on_pilih_berubah(fokus_ket=True)
                    render_list_lainnya()

                def klik_pin(nm=masalah_txt, gk=grup_key):
                    pinned_now, _ = toggle_pin_masalah_sering(gk, nm)
                    bangun_grid_sering()
                    render_list_lainnya()
                    if hasattr(self.app, "tampilkan_toast_kecil"):
                        pesan_p = f"'{nm}' ditambahkan ke Sering Digunakan" if pinned_now else f"'{nm}' dihapus dari Sering Digunakan"
                        self.app.tampilkan_toast_kecil(pesan_p, 1800, "success" if pinned_now else "info")

                btn_pin = tk.Button(
                    row_wrap,
                    text="★" if is_pinned else "☆",
                    bg=theme.c("WARNING_BG") if is_pinned else theme.c("BG_ELEVATED"),
                    activebackground=theme.c("BG_HOVER"),
                    fg=theme.c("WARNING_TEXT") if is_pinned else theme.c("TEXT_MUTED"),
                    activeforeground=theme.c("WARNING_TEXT"),
                    font=("Segoe UI", 10, "bold"),
                    width=3, bd=0, relief="flat", pady=4, cursor="hand2",
                    command=klik_pin
                )
                btn_pin.pack(side="right", fill="y", padx=(2, 0))

                btn_row = tk.Button(
                    row_wrap,
                    text=btn_txt,
                    bg=row_bg, activebackground=theme.c("BG_HOVER"),
                    fg=theme.c("SUCCESS_TEXT") if is_sel else theme.c("TEXT_PRIMARY"),
                    activeforeground=theme.c("TEXT_PRIMARY"),
                    font=("Segoe UI", 9, "bold" if is_sel else "normal"),
                    anchor="w", justify="left", wraplength=445,
                    bd=0, relief="flat", padx=8, pady=5, cursor="hand2",
                    command=klik_item
                )
                btn_row.pack(side="left", fill="x", expand=True)

        def muat_daftar_lainnya(force_refresh=False):
            mode_now = state["mode_pilihan"]
            tujuan_now = state["tujuan"]
            pel_now = state.get("pelaksana") or ("EDP" if tujuan_now == "CABANG" else "SD4")
            if not tujuan_now:
                return

            no_k_ref, dt_fetch, paralel_now = get_fetch_params()
            cache_key = f"{'PARALEL' if paralel_now else 'RELASI'}_{tujuan_now}_{pel_now}"
            cached = self.app._cache_masalah_relasi.get(cache_key)
            if cached and not force_refresh:
                state["daftar_lainnya"] = cached
                state["loading_lainnya"] = False
                lbl_status_lain.configure(
                    text=f"Total {len(cached)} masalah {label_pelaksana_teks()} di server. Klik ☆ di kanan baris untuk pin ke Sering Digunakan.",
                    text_color=theme.T["TEXT_MUTED"]
                )
                render_list_lainnya()
                return

            state["loading_lainnya"] = True
            t_eks_m = self._timeout_ekstrak_detik()
            suf_m = f" (batas {t_eks_m} dtk)" if t_eks_m >= 30 else ""
            lbl_status_lain.configure(
                text=f"⏳ Mengambil daftar masalah {label_pelaksana_teks()} dari server CO{suf_m}...",
                text_color=theme.T["ACCENT_TEXT"]
            )
            render_list_lainnya()

            def worker_fetch():
                items, err = self._ambil_daftar_masalah_server(
                    no_k_ref, dt_fetch, tujuan_now, mode_paralel=paralel_now, pelaksana_target=pel_now
                )

                def selesai():
                    if not win.winfo_exists():
                        return
                    if state["mode_pilihan"] != mode_now:
                        return
                    state["loading_lainnya"] = False
                    if err:
                        state["daftar_lainnya"] = []
                        lbl_status_lain.configure(text=f"❌ {err}", text_color=theme.T["DANGER_TEXT"])
                        render_list_lainnya()
                        return
                    self.app._cache_masalah_relasi[cache_key] = items
                    state["daftar_lainnya"] = items
                    lbl_status_lain.configure(
                        text=f"Total {len(items)} masalah {label_pelaksana_teks()} di server. Klik ☆ di kanan baris untuk pin ke Sering Digunakan.",
                        text_color=theme.T["TEXT_MUTED"]
                    )
                    render_list_lainnya()

                self.app.after(0, selesai)

            threading.Thread(target=worker_fetch, daemon=True).start()

        def buka_panel_cari(auto_focus=True):
            state["mode_lainnya"] = True
            if not frame_lainnya.winfo_manager():
                frame_lainnya.pack(fill="x", pady=(0, 8), before=box_pilihan)
            tandai_tombol_freq("__LAINNYA__")
            muat_daftar_lainnya(force_refresh=False)
            if auto_focus and ent_cari_lain.winfo_exists():
                ent_cari_lain.focus_set()

        def tutup_panel_cari():
            state["mode_lainnya"] = False
            if frame_lainnya.winfo_manager():
                frame_lainnya.pack_forget()
            tandai_tombol_freq(state["masalah"])

        def klik_lainnya():
            if state["mode_lainnya"]:
                tutup_panel_cari()
            else:
                buka_panel_cari(auto_focus=True)

        ent_cari_lain.bind("<KeyRelease>", render_list_lainnya)
        btn_refresh_lain.configure(command=lambda: muat_daftar_lainnya(force_refresh=True))

        return {
            "lbl_step": lbl_step_masalah,
            "ent_cari": ent_cari_lain,
            "get_grup_key": get_grup_key,
            "bangun_grid_sering": bangun_grid_sering,
            "render_list_lainnya": render_list_lainnya,
            "buka_panel_cari": buka_panel_cari,
            "tutup_panel_cari": tutup_panel_cari,
            "tandai_tombol_freq": tandai_tombol_freq,
        }

    def buka_popup_set_aturan_cabang(self, parent_win=None, initial_tab="relasi", highlight_cabang="", on_saved=None):
        """Popup permanen ⚙ Set Aturan Cabang dengan 2 tab terpisah: RELASI CABANG (EDP) & PARALEL CO CABANG."""
        win = ctk.CTkToplevel(parent_win or self.app)
        win.title("Set Aturan Cabang (Permanen)")
        w_w, w_h = 680, 520
        if hasattr(self.app, "posisikan_popup_samping_compact") and getattr(self.app, "compact_mode", False):
            self.app.posisikan_popup_samping_compact(win, w_w, w_h)
        else:
            ref = parent_win if (parent_win is not None and parent_win.winfo_exists()) else self.app
            try:
                ref.update_idletasks()
                px = max(20, ref.winfo_x() + (ref.winfo_width() // 2) - (w_w // 2))
                py = max(20, ref.winfo_y() + (ref.winfo_height() // 2) - (w_h // 2))
            except Exception:
                px, py = 60, 60
            win.geometry(f"{w_w}x{w_h}+{px}+{py}")
        win.minsize(620, 440)
        win.configure(fg_color=theme.T["BG_MAIN"])
        win.attributes("-topmost", True)
        if parent_win is not None and parent_win.winfo_exists():
            try:
                win.transient(parent_win)
            except Exception:
                pass
        win.grab_set()

        cabang_opts = [f"{k} - {v}" for k, v in sorted(CABANG_NAMA_MAP.items())]
        cabang_by_code = {k: f"{k} - {v}" for k, v in CABANG_NAMA_MAP.items()}

        MODE_LABELS = {
            "relasi": {
                "block": "⛔ TIDAK BISA RELASI",
                "redirect": "🔀 Relasi ke Cabang",
                "normal": "✅ Normal (Asal)",
            },
            "paralel": {
                "block": "⛔ TIDAK BISA PARALEL",
                "redirect": "🔀 Paralel ke Cabang",
                "normal": "✅ Normal (Asal)",
            },
        }
        LABEL_TO_MODE = {
            tab_k: {lbl: m_k for m_k, lbl in mp.items()}
            for tab_k, mp in MODE_LABELS.items()
        }

        loaded = load_cabang_rules(app=self.app)

        def dict_to_rows(r_dict):
            rows = []
            for k in sorted(r_dict.keys()):
                v = r_dict[k]
                rows.append({
                    "asal": k,
                    "mode": v.get("mode", "normal"),
                    "target": v.get("target", "") or k,
                })
            return rows

        draft = {
            "relasi": dict_to_rows(loaded["relasi"]),
            "paralel": dict_to_rows(loaded["paralel"]),
        }
        ui_state = {
            "tab": "paralel" if str(initial_tab or "").lower() == "paralel" else "relasi",
            "highlight": normalisasi_kode_cabang(highlight_cabang),
        }

        # Header
        hdr = ctk.CTkFrame(win, fg_color=theme.T["BG_CARD"], corner_radius=0, height=48)
        hdr.pack(fill="x", side="top")
        hdr.pack_propagate(False)
        ctk.CTkLabel(
            hdr, text="⚙  SET ATURAN CABANG (PERMANEN)",
            font=theme.get_font(self.app, size=14, weight="bold"), text_color=theme.T["ACCENT_TEXT"]
        ).pack(side="left", padx=16, pady=12)

        # Footer (pack side="bottom" duluan agar tombol tidak pernah terpotong)
        footer = ctk.CTkFrame(win, fg_color=theme.T["BG_CARD"], corner_radius=0)
        footer.pack(fill="x", side="bottom")
        row_f = ctk.CTkFrame(footer, fg_color="transparent")
        row_f.pack(fill="x", padx=14, pady=10)

        btn_reset_def = ctk.CTkButton(
            row_f, text="↺ Reset Default", width=124, height=34,
            fg_color=theme.T["BG_ELEVATED"], text_color=theme.T["WARNING_TEXT"], hover_color=theme.T["BG_HOVER"],
            border_width=1, border_color=theme.T["BORDER_DEFAULT"],
            font=theme.get_font(self.app, size=11, weight="bold")
        )
        btn_reset_def.pack(side="left")

        btn_simpan_set = ctk.CTkButton(
            row_f, text="💾  SIMPAN", width=130, height=34,
            fg_color=theme.T["SUCCESS"], text_color=theme.T["TEXT_ON_SOLID"], hover_color=theme.T["SUCCESS_HOVER"],
            font=theme.get_font(self.app, size=11, weight="bold")
        )
        btn_simpan_set.pack(side="right", padx=(8, 0))

        ctk.CTkButton(
            row_f, text="BATAL", width=92, height=34,
            fg_color="transparent", border_width=1, border_color=theme.T["BORDER_DEFAULT"],
            text_color=theme.T["TEXT_PRIMARY"], hover_color=theme.T["BG_HOVER"],
            font=theme.get_font(self.app, size=11, weight="bold"),
            command=win.destroy
        ).pack(side="right")

        # Body
        body = ctk.CTkFrame(win, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=14, pady=(10, 6))

        # 2 Tab Utama dengan jumlah aturan live: RELASI CABANG (N) | PARALEL CO (M)
        row_tabs = ctk.CTkFrame(body, fg_color="transparent")
        row_tabs.pack(fill="x", pady=(0, 6))
        row_tabs.columnconfigure(0, weight=1, uniform="set_tabs")
        row_tabs.columnconfigure(1, weight=1, uniform="set_tabs")

        btn_tab_rel = ctk.CTkButton(
            row_tabs, text="🏢  RELASI CABANG (0)", height=34,
            font=theme.get_font(self.app, size=11, weight="bold")
        )
        btn_tab_rel.grid(row=0, column=0, padx=(0, 4), sticky="ew")

        btn_tab_par = ctk.CTkButton(
            row_tabs, text="🔀  PARALEL CO (0)", height=34,
            font=theme.get_font(self.app, size=11, weight="bold")
        )
        btn_tab_par.grid(row=0, column=1, padx=(4, 0), sticky="ew")

        # Filter cepat cabang
        row_filter_set = ctk.CTkFrame(body, fg_color="transparent")
        row_filter_set.pack(fill="x", pady=(0, 6))
        ent_filter_cab = ctk.CTkEntry(
            row_filter_set, height=28, fg_color=theme.T["BG_INPUT"], border_color=theme.T["BORDER_DEFAULT"],
            placeholder_text="🔍 Filter cabang (mis. G089, Jambi, G165)...",
            font=theme.get_font(self.app, size=11)
        )
        ent_filter_cab.pack(side="left", fill="x", expand=True)

        # Inline Undo bar (muncul otomatis saat 1 baris dihapus agar aman dari salah klik)
        undo_state = {"last": None}
        bar_undo = ctk.CTkFrame(body, fg_color=theme.T["WARNING_BG"], corner_radius=6, border_width=1, border_color=theme.T["WARNING_BORDER"])
        lbl_undo = ctk.CTkLabel(
            bar_undo, text="", font=theme.get_font(self.app, size=11, weight="bold"),
            text_color=theme.T["WARNING_TEXT"], anchor="w"
        )
        lbl_undo.pack(side="left", fill="x", expand=True, padx=(10, 6), pady=4)
        btn_undo_row = ctk.CTkButton(
            bar_undo, text="↩ Undo", width=68, height=24,
            fg_color=theme.T["WARNING"], text_color=theme.T["TEXT_ON_SOLID"], hover_color=theme.T["WARNING_HOVER"],
            font=theme.get_font(self.app, size=11, weight="bold")
        )
        btn_undo_row.pack(side="right", padx=(0, 6), pady=4)

        # Header Kolom Tabel
        col_hdr = ctk.CTkFrame(body, fg_color=theme.T["BG_SURFACE"], corner_radius=6, height=30)
        col_hdr.pack(fill="x", pady=(0, 4))
        col_hdr.pack_propagate(False)
        ctk.CTkLabel(col_hdr, text="Cabang Asal", width=182, anchor="w", font=theme.get_font(self.app, size=11, weight="bold"), text_color=theme.T["TEXT_MUTED"]).pack(side="left", padx=(10, 6))
        ctk.CTkLabel(col_hdr, text="Aturan", width=178, anchor="w", font=theme.get_font(self.app, size=11, weight="bold"), text_color=theme.T["TEXT_MUTED"]).pack(side="left", padx=(0, 6))
        ctk.CTkLabel(col_hdr, text="Tujuan Cabang", anchor="w", font=theme.get_font(self.app, size=11, weight="bold"), text_color=theme.T["TEXT_MUTED"]).pack(side="left", fill="x", expand=True, padx=(0, 38))

        scroll_rows = ctk.CTkScrollableFrame(body, fg_color=theme.T["BG_INPUT"], corner_radius=8, border_width=1, border_color=theme.T["BORDER_SUBTLE"])
        scroll_rows.pack(fill="both", expand=True, pady=(0, 6))

        row_add_bar = ctk.CTkFrame(body, fg_color="transparent")
        row_add_bar.pack(fill="x", pady=(0, 2))

        btn_tambah_row = ctk.CTkButton(
            row_add_bar, text="➕  Tambah Cabang", width=148, height=28,
            fg_color=theme.T["SUCCESS_BG"], text_color=theme.T["SUCCESS_TEXT"], hover_color=theme.T["BG_HOVER"],
            border_width=1, border_color=theme.T["SUCCESS_BORDER"],
            font=theme.get_font(self.app, size=11, weight="bold")
        )
        btn_tambah_row.pack(side="left")

        ctk.CTkLabel(
            row_add_bar,
            text="* Cabang di luar daftar otomatis mengikuti cabang asal. Tersimpan permanen di config.json.",
            font=theme.get_font(self.app, size=11), text_color=theme.T["TEXT_MUTED"], anchor="e"
        ).pack(side="right", padx=(8, 0))

        def render_tab_rows(_event=None):
            tab_k = ui_state["tab"]
            cnt_rel = len(draft["relasi"])
            cnt_par = len(draft["paralel"])
            if tab_k == "relasi":
                btn_tab_rel.configure(text=f"🏢  RELASI CABANG ({cnt_rel})", fg_color=theme.T["ACCENT"], text_color=theme.T["TEXT_ON_SOLID"], hover_color=theme.T["ACCENT_HOVER"], border_width=0)
                btn_tab_par.configure(text=f"🔀  PARALEL CO ({cnt_par})", fg_color=theme.T["BG_ELEVATED"], text_color=theme.T["TEXT_PRIMARY"], hover_color=theme.T["BG_HOVER"], border_width=1, border_color=theme.T["BORDER_DEFAULT"])
            else:
                btn_tab_par.configure(text=f"🔀  PARALEL CO ({cnt_par})", fg_color=theme.T["WARNING"], text_color=theme.T["TEXT_ON_SOLID"], hover_color=theme.T["WARNING_HOVER"], border_width=0)
                btn_tab_rel.configure(text=f"🏢  RELASI CABANG ({cnt_rel})", fg_color=theme.T["BG_ELEVATED"], text_color=theme.T["TEXT_PRIMARY"], hover_color=theme.T["BG_HOVER"], border_width=1, border_color=theme.T["BORDER_DEFAULT"])

            for w in scroll_rows.winfo_children():
                w.destroy()

            rows_list = draft[tab_k]
            q_f = ent_filter_cab.get().strip().lower() if ent_filter_cab.winfo_exists() else ""
            filtered_pairs = []
            for idx_r, row_rec in enumerate(rows_list):
                if q_f:
                    asal_s = f"{row_rec['asal']} {CABANG_NAMA_MAP.get(row_rec['asal'], '')}".lower()
                    tgt_s = f"{row_rec.get('target', '')} {CABANG_NAMA_MAP.get(row_rec.get('target', ''), '')}".lower()
                    if (q_f not in asal_s) and (q_f not in tgt_s) and (q_f not in row_rec.get("mode", "").lower()):
                        continue
                filtered_pairs.append((idx_r, row_rec))

            if not filtered_pairs:
                msg_kosong = (
                    f"Tidak ada aturan yang cocok dengan '{q_f}'."
                    if q_f
                    else "Belum ada aturan khusus pada tab ini (semua cabang berjalan normal sesuai cabang asal).\nKlik '➕ Tambah Cabang' di bawah untuk menambah aturan."
                )
                ctk.CTkLabel(
                    scroll_rows,
                    text=msg_kosong,
                    font=theme.get_font(self.app, size=11), text_color=theme.T["TEXT_MUTED"], justify="center"
                ).pack(pady=36)
                return

            mode_lbl_map = MODE_LABELS[tab_k]
            lbl_to_m = LABEL_TO_MODE[tab_k]
            mode_opt_vals = [mode_lbl_map["block"], mode_lbl_map["redirect"], mode_lbl_map["normal"]]

            for idx_r, row_rec in filtered_pairs:
                is_hl = bool(ui_state["highlight"] and row_rec["asal"] == ui_state["highlight"])
                rf = ctk.CTkFrame(
                    scroll_rows,
                    fg_color=theme.T["ACCENT_BG"] if is_hl else theme.T["BG_CARD"],
                    corner_radius=6,
                    border_width=1,
                    border_color=theme.T["ACCENT_BORDER"] if is_hl else theme.T["BORDER_SUBTLE"],
                )
                rf.pack(fill="x", padx=4, pady=3)

                asal_lbl_init = cabang_by_code.get(row_rec["asal"], cabang_opts[0])
                var_asal = ctk.StringVar(value=asal_lbl_init)

                mode_lbl_init = mode_lbl_map.get(row_rec["mode"], mode_lbl_map["normal"])
                var_mode = ctk.StringVar(value=mode_lbl_init)

                tgt_code_init = row_rec["target"] if row_rec["target"] in cabang_by_code else row_rec["asal"]
                tgt_lbl_init = cabang_by_code.get(tgt_code_init, cabang_opts[0])
                var_tgt = ctk.StringVar(value=tgt_lbl_init)

                opt_asal = ctk.CTkOptionMenu(
                    rf, variable=var_asal, values=cabang_opts, width=178, height=28,
                    fg_color=theme.T["BG_INPUT"], button_color=theme.T["BG_ELEVATED"], button_hover_color=theme.T["BG_HOVER"],
                    dropdown_fg_color=theme.T["BG_SURFACE"], dropdown_hover_color=theme.T["BG_HOVER"],
                    dropdown_text_color=theme.T["TEXT_PRIMARY"], text_color=theme.T["TEXT_PRIMARY"], font=theme.get_font(self.app, size=11, weight="bold")
                )
                opt_asal.pack(side="left", padx=(6, 6), pady=5)

                opt_mode = ctk.CTkOptionMenu(
                    rf, variable=var_mode, values=mode_opt_vals, width=174, height=28,
                    fg_color=theme.T["BG_INPUT"], button_color=theme.T["BG_ELEVATED"], button_hover_color=theme.T["BG_HOVER"],
                    dropdown_fg_color=theme.T["BG_SURFACE"], dropdown_hover_color=theme.T["BG_HOVER"],
                    dropdown_text_color=theme.T["TEXT_PRIMARY"], text_color=theme.T["TEXT_PRIMARY"], font=theme.get_font(self.app, size=11, weight="bold")
                )
                opt_mode.pack(side="left", padx=(0, 6), pady=5)

                opt_tgt = ctk.CTkOptionMenu(
                    rf, variable=var_tgt, values=cabang_opts, width=182, height=28,
                    fg_color=theme.T["BG_INPUT"], button_color=theme.T["BG_ELEVATED"], button_hover_color=theme.T["BG_HOVER"],
                    dropdown_fg_color=theme.T["BG_SURFACE"], dropdown_hover_color=theme.T["BG_HOVER"],
                    dropdown_text_color=theme.T["TEXT_PRIMARY"], text_color=theme.T["TEXT_PRIMARY"], font=theme.get_font(self.app, size=11, weight="bold")
                )
                opt_tgt.pack(side="left", fill="x", expand=True, padx=(0, 6), pady=5)

                def sync_row_target_ui(rec=row_rec, om=opt_mode, ot=opt_tgt, vt=var_tgt):
                    m_now = rec["mode"]
                    if m_now == "block":
                        om.configure(text_color=theme.T["DANGER_TEXT"])
                        ot.configure(state="disabled", fg_color=theme.T["BG_WELL"], button_color=theme.T["BG_ELEVATED"], text_color=theme.T["TEXT_MUTED"])
                        vt.set("--- terkunci ---")
                    elif m_now == "normal":
                        om.configure(text_color=theme.T["SUCCESS_TEXT"])
                        ot.configure(state="disabled", fg_color=theme.T["BG_WELL"], button_color=theme.T["BG_ELEVATED"], text_color=theme.T["TEXT_MUTED"])
                        vt.set(f"Otomatis ({rec['asal']})")
                    else:
                        om.configure(text_color=theme.T["WARNING_TEXT"])
                        ot.configure(state="normal", fg_color=theme.T["BG_INPUT"], button_color=theme.T["BG_ELEVATED"], text_color=theme.T["TEXT_PRIMARY"])
                        t_k = rec["target"] if rec["target"] in cabang_by_code else rec["asal"]
                        rec["target"] = t_k
                        vt.set(cabang_by_code.get(t_k, cabang_opts[0]))

                def on_asal_chg(val_s, rec=row_rec, fn_sync=sync_row_target_ui):
                    rec["asal"] = normalisasi_kode_cabang(val_s)
                    fn_sync()

                def on_mode_chg(val_s, rec=row_rec, fn_sync=sync_row_target_ui, ltm=lbl_to_m):
                    rec["mode"] = ltm.get(val_s, "normal")
                    fn_sync()

                def on_tgt_chg(val_s, rec=row_rec):
                    kt = normalisasi_kode_cabang(val_s)
                    if kt:
                        rec["target"] = kt

                opt_asal.configure(command=on_asal_chg)
                opt_mode.configure(command=on_mode_chg)
                opt_tgt.configure(command=on_tgt_chg)
                sync_row_target_ui()

                def hapus_row(i_del=idx_r, tk_now=tab_k):
                    if 0 <= i_del < len(draft[tk_now]):
                        removed = draft[tk_now].pop(i_del)
                        undo_state["last"] = (tk_now, i_del, dict(removed))
                        nm_c = CABANG_NAMA_MAP.get(removed.get("asal", ""), "")
                        lbl_undo.configure(text=f"🗑 Aturan {removed.get('asal', '')} {nm_c} dihapus dari daftar.".strip())
                        if not bar_undo.winfo_manager():
                            bar_undo.pack(fill="x", pady=(0, 6), before=col_hdr)
                        render_tab_rows()

                ctk.CTkButton(
                    rf, text="🗑", width=30, height=28,
                    fg_color=theme.T["DANGER_BG"], text_color=theme.T["DANGER_TEXT"], hover_color=theme.T["DANGER_BG"],
                    font=theme.get_font(self.app, size=11, weight="bold"),
                    command=hapus_row
                ).pack(side="right", padx=(0, 6), pady=5)

        def pindah_tab(tab_target):
            ui_state["tab"] = tab_target
            render_tab_rows()

        def tambah_baris_baru():
            tab_k = ui_state["tab"]
            terpakai = {r["asal"] for r in draft[tab_k]}
            k_pick = ""
            if ui_state["highlight"] and ui_state["highlight"] in cabang_by_code and ui_state["highlight"] not in terpakai:
                k_pick = ui_state["highlight"]
            else:
                for k_c in sorted(CABANG_NAMA_MAP.keys()):
                    if k_c not in terpakai:
                        k_pick = k_c
                        break
            if not k_pick:
                self.app.tampilkan_toast_kecil("Semua cabang sudah ada di daftar tab ini", 2000, "warning")
                return
            draft[tab_k].append({
                "asal": k_pick,
                "mode": "redirect",
                "target": k_pick,
            })
            render_tab_rows()

        def reset_tab_default():
            tab_k = ui_state["tab"]
            draft[tab_k] = dict_to_rows(get_default_cabang_rules(tab_k))
            render_tab_rows()
            lbl_t = "RELASI CABANG" if tab_k == "relasi" else "PARALEL CO"
            self.app.tampilkan_toast_kecil(f"Tab {lbl_t} dikembalikan ke default (klik SIMPAN untuk menerapkan)", 2400, "info")

        def simpan_semua_aturan():
            hasil_simpan = {"relasi": {}, "paralel": {}}
            for tk_k, nama_tab in (("relasi", "RELASI CABANG"), ("paralel", "PARALEL CO")):
                seen_k = set()
                for row_r in draft[tk_k]:
                    ka = normalisasi_kode_cabang(row_r.get("asal", ""))
                    if not ka:
                        continue
                    if ka in seen_k:
                        ui_state["tab"] = tk_k
                        render_tab_rows()
                        self.app.tampilkan_popup_modern(
                            "Cabang Duplikat",
                            f"Cabang {ka} muncul lebih dari 1 kali pada tab {nama_tab}.\nHapus salah satu baris duplikat sebelum menyimpan.",
                            "warning",
                        )
                        return
                    seen_k.add(ka)
                    m_r = row_r.get("mode", "normal")
                    if m_r == "block":
                        hasil_simpan[tk_k][ka] = {"mode": "block", "target": ""}
                    elif m_r == "redirect":
                        kt = normalisasi_kode_cabang(row_r.get("target", "")) or ka
                        hasil_simpan[tk_k][ka] = (
                            {"mode": "redirect", "target": kt}
                            if kt != ka
                            else {"mode": "normal", "target": ""}
                        )
                    else:
                        hasil_simpan[tk_k][ka] = {"mode": "normal", "target": ""}

            save_cabang_rules(hasil_simpan["relasi"], hasil_simpan["paralel"], app=self.app)
            if win.winfo_exists():
                win.destroy()
            if callable(on_saved):
                try:
                    on_saved()
                except Exception:
                    pass
            if hasattr(self.app, "tampilkan_toast_kecil"):
                self.app.tampilkan_toast_kecil("Aturan cabang Relasi & Paralel tersimpan permanen!", 2400, "success")

        def lakukan_undo_row():
            item_u = undo_state.get("last")
            if not item_u:
                return
            tk_u, idx_u, rec_u = item_u
            pos = max(0, min(int(idx_u), len(draft[tk_u])))
            draft[tk_u].insert(pos, rec_u)
            undo_state["last"] = None
            if bar_undo.winfo_manager():
                bar_undo.pack_forget()
            ui_state["tab"] = tk_u
            render_tab_rows()

        btn_undo_row.configure(command=lakukan_undo_row)
        ent_filter_cab.bind("<KeyRelease>", render_tab_rows)
        win.bind("<Escape>", lambda _e: win.destroy() if win.winfo_exists() else None)
        win.bind("<Control-Return>", lambda _e: simpan_semua_aturan())

        btn_tab_rel.configure(command=lambda: pindah_tab("relasi"))
        btn_tab_par.configure(command=lambda: pindah_tab("paralel"))
        btn_tambah_row.configure(command=tambah_baris_baru)
        btn_reset_def.configure(command=reset_tab_default)
        btn_simpan_set.configure(command=simpan_semua_aturan)

        render_tab_rows()

    def tampilkan_popup_buat_relasi(self, no_komplain, data_tiket, mode_cabang_paralel=False):
        """Popup Relasi / Paralel CO: Grid 2x2 (RELASI CABANG | PARALEL CO | IT HO SD4 | IT HO SD7)."""
        if not hasattr(self.app, "_cache_masalah_relasi"):
            self.app._cache_masalah_relasi = {}

        kode_toko = str(data_tiket.get("kode_toko") or "").strip().upper()
        kdcab_asal = normalisasi_kode_cabang(data_tiket.get("kdcab", ""))
        nama_toko_tiket = str(data_tiket.get("nama_toko") or "").strip()

        if not kdcab_asal and kode_toko:
            rec_cache = getattr(self.app, "_store_info_cache", {}).get(kode_toko)
            if isinstance(rec_cache, dict):
                kdcab_asal = normalisasi_kode_cabang(rec_cache.get("kdcab", ""))
                if not nama_toko_tiket:
                    nama_toko_tiket = str(rec_cache.get("nama") or "").strip()

        nama_fallback = self._ekstrak_cabang_fallback(data_tiket)
        if not kdcab_asal and nama_fallback:
            kdcab_asal = kode_cabang_dari_nama(nama_fallback)

        nama_cabang_asal = nama_cabang_dari_kode(kdcab_asal) or nama_fallback
        rule_rel_init = resolve_cabang_rule(kdcab_asal, nama_cabang_asal, mode="relasi", app=self.app)
        rule_par_init = resolve_cabang_rule(kdcab_asal, nama_cabang_asal, mode="paralel", app=self.app)
        kdcab_tujuan = rule_rel_init["kode_tujuan"]
        nama_cabang_tujuan = rule_rel_init["nama_tujuan"]
        is_redirected = rule_rel_init["is_redirected"]
        cabang_source_init = rule_rel_init["source"]

        label_cabang_asal = (
            f"{kdcab_asal} - {nama_cabang_asal}"
            if (kdcab_asal and nama_cabang_asal)
            else (kdcab_asal or nama_cabang_asal or "CABANG")
        )

        win = ctk.CTkToplevel(self.app)
        win.title(f"Relasi / Paralel CO - {no_komplain}")
        win.configure(fg_color=theme.T["BG_MAIN"])
        w_width, w_height = 610, 740
        if hasattr(self.app, "posisikan_popup_samping_compact"):
            self.app.posisikan_popup_samping_compact(win, w_width, w_height)
        else:
            self.app.update_idletasks()
            pos_x = max(20, self.app.winfo_x() + (self.app.winfo_width() // 2) - (w_width // 2))
            pos_y = max(20, self.app.winfo_y() + (self.app.winfo_height() // 2) - (w_height // 2))
            win.geometry(f"{w_width}x{w_height}+{pos_x}+{pos_y}")
        win.minsize(560, 620)
        win.attributes("-topmost", True)
        win.grab_set()

        state = {
            "mode_pilihan": None,        # "RELASI_CABANG", "PARALEL_CABANG", "RELASI_HO_SD4", "RELASI_HO_SD7"
            "tujuan": None,              # "CABANG" atau "HO"
            "pelaksana": "EDP",          # "EDP", "SD4", atau "SD7"
            "mode_paralel": False,
            "kdcab_asal": kdcab_asal,
            "nama_cabang_asal": nama_cabang_asal,
            "kdcab": kdcab_tujuan,
            "nama_cabang": nama_cabang_tujuan,
            "is_redirected": is_redirected,
            "cabang_source": cabang_source_init,
            "cabang_manual_override": bool(is_redirected),
            "relasi_blocked": bool(rule_rel_init["blocked"]),
            "paralel_blocked": bool(rule_par_init["blocked"]),
            "blocked_aktif": False,
            "masalah": "",
            "masalah_item": None,
            "mode_lainnya": False,
            "daftar_lainnya": [],
            "loading_lainnya": False,
            "freq_buttons": {},
            "auto_paralel_prefix": "",
            "auto_kdtk": get_auto_kdtk(),
            "last_auto_text": "",
        }

        def is_paralel_aktif():
            return bool(state["mode_paralel"])

        # Header
        header = ctk.CTkFrame(win, fg_color=theme.T["BG_CARD"], corner_radius=0, height=54)
        header.pack(fill="x")
        header.pack_propagate(False)

        lbl_hdr_title = ctk.CTkLabel(
            header, text=f"🔗 RELASI / PARALEL CO — {no_komplain}",
            font=theme.get_font(self.app, size=15, weight="bold"),
            text_color=theme.T["ACCENT_TEXT"]
        )
        lbl_hdr_title.pack(side="left", padx=16, pady=(8, 0))

        info_toko_lbl = f"Toko: {kode_toko} ({label_cabang_asal})" if kode_toko else label_cabang_asal
        ctk.CTkLabel(
            header, text=info_toko_lbl,
            font=theme.get_font(self.app, size=11, weight="bold"), text_color=theme.T["TEXT_SECONDARY"]
        ).pack(side="right", padx=14)

        body = ctk.CTkScrollableFrame(win, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=14, pady=(10, 6))

        # --- LANGKAH 1: PILIH MODE & TUJUAN (GRID 2x2) ---
        ctk.CTkLabel(
            body, text="1. Pilih Mode & Tujuan:",
            font=theme.get_font(self.app, size=12, weight="bold"), text_color=theme.T["TEXT_PRIMARY"], anchor="w"
        ).pack(fill="x", pady=(2, 6))

        grid_tujuan = ctk.CTkFrame(body, fg_color="transparent")
        grid_tujuan.pack(fill="x", pady=(0, 8))
        grid_tujuan.columnconfigure(0, weight=1, uniform="tujuan_rel_2x2")
        grid_tujuan.columnconfigure(1, weight=1, uniform="tujuan_rel_2x2")

        btn_relasi_cabang = ctk.CTkButton(
            grid_tujuan, text="🏢  RELASI CABANG (EDP)", width=1, height=34,
            fg_color=theme.T["BG_ELEVATED"], text_color=theme.T["TEXT_PRIMARY"], hover_color=theme.T["BG_HOVER"],
            border_width=1, border_color=theme.T["BORDER_DEFAULT"],
            font=theme.get_font(self.app, size=11, weight="bold")
        )
        btn_relasi_cabang.grid(row=0, column=0, padx=(0, 4), pady=(0, 4), sticky="ew")

        btn_paralel_cabang = ctk.CTkButton(
            grid_tujuan, text="📤  PARALEL CO CABANG", width=1, height=34,
            fg_color=theme.T["BG_ELEVATED"], text_color=theme.T["TEXT_PRIMARY"], hover_color=theme.T["BG_HOVER"],
            border_width=1, border_color=theme.T["BORDER_DEFAULT"],
            font=theme.get_font(self.app, size=11, weight="bold")
        )
        btn_paralel_cabang.grid(row=0, column=1, padx=(4, 0), pady=(0, 4), sticky="ew")

        btn_tujuan_sd4 = ctk.CTkButton(
            grid_tujuan, text="🏛️  RELASI IT HO (SD4)", width=1, height=34,
            fg_color=theme.T["BG_ELEVATED"], text_color=theme.T["TEXT_PRIMARY"], hover_color=theme.T["BG_HOVER"],
            border_width=1, border_color=theme.T["BORDER_DEFAULT"],
            font=theme.get_font(self.app, size=11, weight="bold")
        )
        btn_tujuan_sd4.grid(row=1, column=0, padx=(0, 4), pady=(2, 0), sticky="ew")

        btn_tujuan_sd7 = ctk.CTkButton(
            grid_tujuan, text="🏛️  RELASI IT HO (SD7)", width=1, height=34,
            fg_color=theme.T["BG_ELEVATED"], text_color=theme.T["TEXT_PRIMARY"], hover_color=theme.T["BG_HOVER"],
            border_width=1, border_color=theme.T["BORDER_DEFAULT"],
            font=theme.get_font(self.app, size=11, weight="bold")
        )
        btn_tujuan_sd7.grid(row=1, column=1, padx=(4, 0), pady=(2, 0), sticky="ew")

        def get_label_cabang_tujuan():
            kc_t = state.get("kdcab") or ""
            nm_t = state.get("nama_cabang") or ""
            if kc_t and nm_t:
                return f"{kc_t} - {nm_t}"
            return kc_t or nm_t or "CABANG"

        # Banner info tujuan cabang + 1 tombol permanen ⚙ Set
        banner_info = ctk.CTkFrame(body, fg_color=theme.T["BG_SURFACE"], corner_radius=8, border_width=1, border_color=theme.T["ACCENT_BORDER"])
        row_ban_top = ctk.CTkFrame(banner_info, fg_color="transparent")
        row_ban_top.pack(fill="x", padx=10, pady=6)

        lbl_banner_info = ctk.CTkLabel(
            row_ban_top, text="",
            font=theme.get_font(self.app, size=11, weight="bold"), text_color=theme.T["ACCENT_TEXT"],
            anchor="w", justify="left", wraplength=450
        )
        lbl_banner_info.pack(side="left", fill="x", expand=True, padx=(0, 8))

        btn_set_cabang = ctk.CTkButton(
            row_ban_top, text="⚙ Set", width=66, height=24,
            fg_color=theme.T["BG_ELEVATED"], text_color=theme.T["WARNING_TEXT"], hover_color=theme.T["BG_HOVER"],
            border_width=1, border_color=theme.T["WARNING_BORDER"],
            font=theme.get_font(self.app, size=11, weight="bold")
        )
        btn_set_cabang.pack(side="right", anchor="n")

        # Ringkasan pilihan aktif (anchor untuk pemilih masalah) + tombol Pin langsung
        box_pilihan = ctk.CTkFrame(body, fg_color=theme.T["BG_SURFACE"], corner_radius=8, border_width=1, border_color=theme.T["BORDER_SUBTLE"])
        box_pilihan.pack(fill="x", pady=(2, 8))
        row_pil_inner = ctk.CTkFrame(box_pilihan, fg_color="transparent")
        row_pil_inner.pack(fill="x", padx=10, pady=6)

        lbl_terpilih = ctk.CTkLabel(
            row_pil_inner,
            text="Masalah Terpilih: (belum dipilih)",
            font=theme.get_font(self.app, size=11, weight="bold"),
            text_color=theme.T["WARNING_TEXT"],
            anchor="w", justify="left", wraplength=410
        )
        lbl_terpilih.pack(side="left", fill="x", expand=True, padx=(0, 6))

        btn_pin_terpilih = ctk.CTkButton(
            row_pil_inner, text="☆ Pin Sering", width=96, height=24,
            fg_color=theme.T["BG_ELEVATED"], text_color=theme.T["WARNING_TEXT"], hover_color=theme.T["BG_HOVER"],
            border_width=1, border_color=theme.T["BORDER_DEFAULT"],
            font=theme.get_font(self.app, size=11, weight="bold"), state="disabled"
        )
        btn_pin_terpilih.pack(side="right")

        # --- LANGKAH 3: KETERANGAN (OPSI B: 1 BARIS RINGKAS + AUTO-TOGGLE ISI KDTK) ---
        row_ket_hdr = ctk.CTkFrame(body, fg_color="transparent")
        row_ket_hdr.pack(fill="x", pady=(2, 4))
        lbl_ket_judul = ctk.CTkLabel(
            row_ket_hdr, text="3. Keterangan:",
            font=theme.get_font(self.app, size=12, weight="bold"), text_color=theme.T["TEXT_PRIMARY"]
        )
        lbl_ket_judul.pack(side="left", padx=(0, 6))

        lbl_counter = ctk.CTkLabel(
            row_ket_hdr, text="0 / 500",
            font=theme.get_font(self.app, size=11), text_color=theme.T["TEXT_MUTED"]
        )
        lbl_counter.pack(side="right", padx=(6, 0))

        btn_hapus_tpl_rel = ctk.CTkButton(
            row_ket_hdr, text="🗑", width=26, height=22,
            fg_color=theme.T["BG_ELEVATED"], text_color=theme.T["TEXT_MUTED"], hover_color=theme.T["DANGER_BG"],
            border_width=1, border_color=theme.T["BORDER_DEFAULT"],
            font=theme.get_font(self.app, size=11, weight="bold"), state="disabled"
        )
        btn_hapus_tpl_rel.pack(side="right", padx=(3, 0))

        btn_simpan_tpl_rel = ctk.CTkButton(
            row_ket_hdr, text="💾 Simpan", width=74, height=22,
            fg_color=theme.T["BG_ELEVATED"], text_color=theme.T["SUCCESS_TEXT"], hover_color=theme.T["BG_HOVER"],
            border_width=1, border_color=theme.T["SUCCESS_BORDER"],
            font=theme.get_font(self.app, size=11, weight="bold")
        )
        btn_simpan_tpl_rel.pack(side="right", padx=(3, 0))

        btn_isi_kdtk_rel = ctk.CTkButton(
            row_ket_hdr, text="🏷 KDTK: ON", width=86, height=22,
            fg_color=theme.T["INFO_BG"], text_color=theme.T["INFO_TEXT"], hover_color=theme.T["BG_HOVER"],
            border_width=1, border_color=theme.T["INFO_BORDER"],
            font=theme.get_font(self.app, size=11, weight="bold")
        )
        btn_isi_kdtk_rel.pack(side="right", padx=(3, 0))

        btn_muat_tpl_rel = ctk.CTkButton(
            row_ket_hdr, text="📥 Template", width=84, height=22,
            fg_color=theme.T["BG_ELEVATED"], text_color=theme.T["ACCENT_TEXT"], hover_color=theme.T["BG_HOVER"],
            border_width=1, border_color=theme.T["BORDER_DEFAULT"],
            font=theme.get_font(self.app, size=11, weight="bold"), state="disabled"
        )
        btn_muat_tpl_rel.pack(side="right", padx=(3, 0))

        txt_ket = ctk.CTkTextbox(
            body, height=95, font=theme.get_font(self.app, size=12),
            fg_color=theme.T["BG_INPUT"], text_color=theme.T["TEXT_PRIMARY"],
            border_width=1, border_color=theme.T["BORDER_DEFAULT"], wrap="word"
        )
        txt_ket.pack(fill="x", pady=(0, 8))

        def update_counter(event=None):
            isi = txt_ket.get("1.0", "end-1c")
            pjg = len(isi)
            warna = theme.T["DANGER_TEXT"] if pjg > 500 else theme.T["TEXT_MUTED"]
            lbl_counter.configure(text=f"{pjg} / 500", text_color=warna)

        txt_ket.bind("<KeyRelease>", update_counter)

        # Footer tombol kirim
        footer = ctk.CTkFrame(win, fg_color=theme.T["BG_CARD"], corner_radius=0)
        footer.pack(fill="x", side="bottom")
        footer_inner = ctk.CTkFrame(footer, fg_color="transparent")
        footer_inner.pack(fill="x", padx=14, pady=10)
        footer_inner.columnconfigure(0, weight=1)
        footer_inner.columnconfigure(1, weight=2)

        ctk.CTkButton(
            footer_inner, text="BATAL", height=36,
            fg_color="transparent", border_width=1, border_color=theme.T["BORDER_DEFAULT"],
            text_color=theme.T["TEXT_PRIMARY"], hover_color=theme.T["BG_HOVER"],
            font=theme.get_font(self.app, size=12, weight="bold"),
            command=win.destroy
        ).grid(row=0, column=0, padx=(0, 6), sticky="ew")

        btn_kirim = ctk.CTkButton(
            footer_inner, text="🚀  KIRIM RELASI", height=36,
            fg_color=theme.T["SUCCESS"], text_color=theme.T["TEXT_ON_SOLID"], hover_color=theme.T["SUCCESS_HOVER"],
            font=theme.get_font(self.app, size=12, weight="bold")
        )
        btn_kirim.grid(row=0, column=1, padx=(6, 0), sticky="ew")

        def perbarui_ringkasan(fokus_ket=False):
            paralel = is_paralel_aktif()
            pel_now = state.get("pelaksana") or "SD4"
            if state["tujuan"] == "CABANG":
                lbl_tuj_now = get_label_cabang_tujuan()
                tuj_lbl = (
                    f"PARALEL CO -> {lbl_tuj_now}"
                    if paralel
                    else f"RELASI CABANG ({lbl_tuj_now})"
                )
            elif state["tujuan"] == "HO":
                tuj_lbl = f"RELASI IT HO ({pel_now})"
            else:
                tuj_lbl = "-"

            if state["masalah"]:
                kat_extra = ""
                if isinstance(state.get("masalah_item"), dict) and state["masalah_item"].get("kategori"):
                    kat_extra = f"  [{state['masalah_item']['kategori']}]"
                lbl_terpilih.configure(
                    text=f"Tujuan: {tuj_lbl}  |  Masalah: {state['masalah']}{kat_extra}",
                    text_color=theme.T["SUCCESS_TEXT"]
                )
            else:
                lbl_terpilih.configure(
                    text=f"Tujuan: {tuj_lbl}  |  Masalah: (pilih salah satu di atas)",
                    text_color=theme.T["WARNING_TEXT"]
                )

            if state["tujuan"] == "CABANG" and state.get("blocked_aktif"):
                lbl_ket_judul.configure(text="3. Deskripsi:" if paralel else "3. Keterangan:")
                btn_kirim.configure(
                    text="⛔  TIDAK BISA PARALEL" if paralel else "⛔  TIDAK BISA RELASI",
                    state="disabled",
                    fg_color=theme.T["DANGER_BG"], text_color=theme.T["DANGER_TEXT"], hover_color=theme.T["DANGER_BG"]
                )
            elif paralel:
                lbl_ket_judul.configure(text="3. Deskripsi:")
                btn_kirim.configure(
                    text="📤  KIRIM PARALEL CO",
                    state="normal",
                    fg_color=theme.T["WARNING"], text_color=theme.T["TEXT_ON_SOLID"], hover_color=theme.T["WARNING_HOVER"]
                )
            else:
                lbl_ket_judul.configure(text="3. Keterangan:")
                btn_kirim.configure(
                    text="🚀  KIRIM RELASI",
                    state="normal",
                    fg_color=theme.T["SUCCESS"], text_color=theme.T["TEXT_ON_SOLID"], hover_color=theme.T["SUCCESS_HOVER"]
                )
            if callable(state.get("_sync_pin_tpl")):
                state["_sync_pin_tpl"](auto_fill=fokus_ket)
            if fokus_ket and txt_ket.winfo_exists():
                txt_ket.focus_set()

        def get_fetch_params():
            dt_f = dict(data_tiket)
            dt_f["kdcab_asal"] = state["kdcab_asal"]
            dt_f["kdcab"] = state["kdcab"]
            dt_f["nama_cabang"] = state["nama_cabang"]
            dt_f["cabang_manual_override"] = bool(state.get("cabang_manual_override"))
            return no_komplain, dt_f, is_paralel_aktif()

        picker = self._pasang_pemilih_masalah(win, body, box_pilihan, state, perbarui_ringkasan, get_fetch_params)

        def get_kdtk_cab_rel():
            return kode_toko, (state.get("kdcab_asal") or state.get("kdcab") or "")

        def render_tombol_kdtk_rel():
            if state.get("auto_kdtk"):
                btn_isi_kdtk_rel.configure(
                    text="🏷 KDTK: ON",
                    fg_color=theme.T["INFO_BG"], text_color=theme.T["INFO_TEXT"],
                    border_color=theme.T["INFO_BORDER"], hover_color=theme.T["BG_HOVER"]
                )
            else:
                btn_isi_kdtk_rel.configure(
                    text="🏷 Isi KDTK",
                    fg_color=theme.T["BG_ELEVATED"], text_color=theme.T["TEXT_SECONDARY"],
                    border_color=theme.T["BORDER_DEFAULT"], hover_color=theme.T["BG_HOVER"]
                )

        def format_teks_dengan_kdtk_rel(teks_dasar):
            if state.get("auto_kdtk"):
                kt, kc = get_kdtk_cab_rel()
                return apply_kdtk_prefix(teks_dasar, kt, kc)
            return strip_kdtk_prefix(teks_dasar)

        def aman_untuk_autofill_rel(isi_strip):
            if not isi_strip:
                return True
            if state.get("auto_paralel_prefix") and isi_strip == state["auto_paralel_prefix"].strip():
                return True
            if state.get("last_auto_text") and isi_strip == state["last_auto_text"].strip():
                return True
            if has_kdtk_prefix(isi_strip) and not strip_kdtk_prefix(isi_strip):
                return True
            return False

        def set_ket_otomatis_rel(teks_baru):
            txt_ket.delete("1.0", "end")
            if teks_baru:
                txt_ket.insert("1.0", teks_baru)
            state["last_auto_text"] = teks_baru.strip()
            update_counter()

        def sinkronkan_tombol_pin_dan_tpl_rel(auto_fill=False):
            render_tombol_kdtk_rel()
            gk = picker["get_grup_key"]()
            nm = state.get("masalah", "")
            if not nm:
                btn_pin_terpilih.configure(text="☆ Pin Sering", state="disabled", fg_color=theme.T["BG_ELEVATED"], text_color=theme.T["TEXT_MUTED"], border_color=theme.T["BORDER_DEFAULT"])
                btn_muat_tpl_rel.configure(state="disabled", text_color=theme.T["TEXT_MUTED"], border_color=theme.T["BORDER_DEFAULT"])
                btn_hapus_tpl_rel.configure(state="disabled", text_color=theme.T["TEXT_MUTED"], border_color=theme.T["BORDER_DEFAULT"])
                return
            sering_now = {_norm_alnum(x) for x in load_masalah_sering().get(gk, [])}
            if _norm_alnum(nm) in sering_now:
                btn_pin_terpilih.configure(text="★ Dipin", state="normal", fg_color=theme.T["WARNING_BG"], text_color=theme.T["WARNING_TEXT"], border_color=theme.T["WARNING_BORDER"])
            else:
                btn_pin_terpilih.configure(text="☆ Pin Sering", state="normal", fg_color=theme.T["BG_ELEVATED"], text_color=theme.T["WARNING_TEXT"], border_color=theme.T["WARNING_BORDER"])
            tpl_ada = get_template_deskripsi(gk, nm)
            isi_now = txt_ket.get("1.0", "end-1c").strip()
            if tpl_ada:
                btn_muat_tpl_rel.configure(state="normal", text_color=theme.T["ACCENT_TEXT"], border_color=theme.T["ACCENT_BORDER"])
                btn_hapus_tpl_rel.configure(state="normal", text_color=theme.T["DANGER_TEXT"], border_color=theme.T["DANGER_BORDER"])
                if auto_fill and aman_untuk_autofill_rel(isi_now):
                    if (not state.get("auto_kdtk")) and state.get("auto_paralel_prefix") and isi_now == state["auto_paralel_prefix"].strip():
                        hasil_isi = f"{state['auto_paralel_prefix']}{strip_kdtk_prefix(tpl_ada)}"
                    else:
                        hasil_isi = format_teks_dengan_kdtk_rel(tpl_ada)
                    set_ket_otomatis_rel(hasil_isi)
            else:
                btn_muat_tpl_rel.configure(state="disabled", text_color=theme.T["TEXT_MUTED"], border_color=theme.T["BORDER_DEFAULT"])
                btn_hapus_tpl_rel.configure(state="disabled", text_color=theme.T["TEXT_MUTED"], border_color=theme.T["BORDER_DEFAULT"])
                if auto_fill and state.get("auto_kdtk") and aman_untuk_autofill_rel(isi_now):
                    kt, kc = get_kdtk_cab_rel()
                    pref_only = apply_kdtk_prefix("", kt, kc)
                    if pref_only:
                        set_ket_otomatis_rel(pref_only)

        state["_sync_pin_tpl"] = sinkronkan_tombol_pin_dan_tpl_rel

        # Re-bind callback wrapper
        def aksi_pin_rel():
            nm = state.get("masalah", "")
            if not nm:
                return
            gk = picker["get_grup_key"]()
            pinned_now, _ = toggle_pin_masalah_sering(gk, nm)
            picker["bangun_grid_sering"]()
            if state["mode_lainnya"]:
                picker["render_list_lainnya"]()
            sinkronkan_tombol_pin_dan_tpl_rel(auto_fill=False)
            if hasattr(self.app, "tampilkan_toast_kecil"):
                msg_p = f"'{nm}' disimpan ke Sering Digunakan" if pinned_now else f"'{nm}' dihapus dari Sering Digunakan"
                self.app.tampilkan_toast_kecil(msg_p, 2000, "success" if pinned_now else "info")

        def aksi_toggle_kdtk_rel():
            kt, kc = get_kdtk_cab_rel()
            state["auto_kdtk"] = not state.get("auto_kdtk", True)
            set_auto_kdtk(state["auto_kdtk"])
            render_tombol_kdtk_rel()
            isi_now = txt_ket.get("1.0", "end-1c")
            if state["auto_kdtk"]:
                if not format_kdtk_prefix(kt, kc):
                    if hasattr(self.app, "tampilkan_toast_kecil"):
                        self.app.tampilkan_toast_kecil("Auto Isi KDTK aktif (kode toko belum terdeteksi)", 1800, "warning")
                    return
                teks_dasar = isi_now
                if state.get("auto_paralel_prefix") and isi_now.startswith(state["auto_paralel_prefix"]):
                    teks_dasar = isi_now[len(state["auto_paralel_prefix"]):]
                hasil = apply_kdtk_prefix(teks_dasar, kt, kc)
                txt_ket.delete("1.0", "end")
                txt_ket.insert("1.0", hasil)
                if aman_untuk_autofill_rel(isi_now.strip()):
                    state["last_auto_text"] = hasil.strip()
                update_counter()
                txt_ket.focus_set()
                if hasattr(self.app, "tampilkan_toast_kecil"):
                    self.app.tampilkan_toast_kecil(f"Auto KDTK aktif: {format_kdtk_prefix(kt, kc)}", 1800, "info")
            else:
                if has_kdtk_prefix(isi_now):
                    bersih = strip_kdtk_prefix(isi_now)
                    txt_ket.delete("1.0", "end")
                    if bersih:
                        txt_ket.insert("1.0", bersih)
                    if aman_untuk_autofill_rel(isi_now.strip()):
                        state["last_auto_text"] = bersih.strip()
                    update_counter()
                if hasattr(self.app, "tampilkan_toast_kecil"):
                    self.app.tampilkan_toast_kecil("Auto Isi KDTK dimatikan", 1600, "info")

        def aksi_simpan_tpl_rel():
            nm = state.get("masalah", "")
            ket_raw = txt_ket.get("1.0", "end").strip()
            if not nm:
                self.app.tampilkan_popup_modern("Simpan Field", "Pilih kategori masalah terlebih dahulu sebelum menyimpan template field.", "warning")
                return
            ket_bersih = strip_kdtk_prefix(ket_raw)
            if state.get("auto_paralel_prefix") and ket_bersih.startswith(state["auto_paralel_prefix"].strip()):
                ket_bersih = ket_bersih[len(state["auto_paralel_prefix"].strip()):].lstrip(" -")
            if not ket_bersih:
                self.app.tampilkan_popup_modern("Simpan Field", "Isi kalimat keterangan masalah (selain kode toko) tidak boleh kosong untuk disimpan.", "warning")
                return
            gk = picker["get_grup_key"]()
            save_template_deskripsi(gk, nm, ket_bersih)
            sinkronkan_tombol_pin_dan_tpl_rel(auto_fill=False)
            if hasattr(self.app, "tampilkan_toast_kecil"):
                self.app.tampilkan_toast_kecil(f"Template '{nm}' tersimpan (tanpa hardcode KDTK)!", 2200, "success")

        def aksi_hapus_tpl_rel():
            nm = state.get("masalah", "")
            if not nm:
                return
            gk = picker["get_grup_key"]()
            save_template_deskripsi(gk, nm, "")
            sinkronkan_tombol_pin_dan_tpl_rel(auto_fill=False)
            if hasattr(self.app, "tampilkan_toast_kecil"):
                self.app.tampilkan_toast_kecil(f"Template '{nm}' dihapus", 1800, "info")

        def aksi_muat_tpl_rel():
            nm = state.get("masalah", "")
            gk = picker["get_grup_key"]()
            tpl_ada = get_template_deskripsi(gk, nm)
            if tpl_ada:
                hasil = format_teks_dengan_kdtk_rel(tpl_ada)
                set_ket_otomatis_rel(hasil)
                txt_ket.focus_set()

        btn_pin_terpilih.configure(command=aksi_pin_rel)
        btn_isi_kdtk_rel.configure(command=aksi_toggle_kdtk_rel)
        btn_simpan_tpl_rel.configure(command=aksi_simpan_tpl_rel)
        btn_hapus_tpl_rel.configure(command=aksi_hapus_tpl_rel)
        btn_muat_tpl_rel.configure(command=aksi_muat_tpl_rel)
        render_tombol_kdtk_rel()

        def pilih_mode(mode_kode):
            state["mode_pilihan"] = mode_kode
            state["tujuan"] = "CABANG" if mode_kode in ("RELASI_CABANG", "PARALEL_CABANG") else "HO"
            state["mode_paralel"] = (mode_kode == "PARALEL_CABANG")
            state["pelaksana"] = "SD7" if mode_kode == "RELASI_HO_SD7" else ("SD4" if mode_kode == "RELASI_HO_SD4" else "EDP")
            state["masalah"] = ""
            state["masalah_item"] = None
            picker["tutup_panel_cari"]()
            picker["ent_cari"].delete(0, "end")

            paralel = is_paralel_aktif()

            for b_opt in (btn_relasi_cabang, btn_paralel_cabang, btn_tujuan_sd4, btn_tujuan_sd7):
                b_opt.configure(fg_color=theme.T["BG_ELEVATED"], text_color=theme.T["TEXT_PRIMARY"], border_color=theme.T["BORDER_DEFAULT"])

            if mode_kode == "RELASI_CABANG":
                btn_relasi_cabang.configure(fg_color=theme.T["ACCENT"], text_color=theme.T["TEXT_ON_SOLID"], border_color=theme.T["ACCENT_BORDER"])
                lbl_hdr_title.configure(text=f"🔗 RELASI CABANG — {no_komplain}", text_color=theme.T["ACCENT_TEXT"])
            elif mode_kode == "PARALEL_CABANG":
                btn_paralel_cabang.configure(fg_color=theme.T["WARNING"], text_color=theme.T["TEXT_ON_SOLID"], border_color=theme.T["WARNING_BORDER"])
                lbl_hdr_title.configure(text=f"📤 PARALEL CO — {no_komplain}", text_color=theme.T["WARNING_TEXT"])
            elif mode_kode == "RELASI_HO_SD7":
                btn_tujuan_sd7.configure(fg_color=theme.T["INFO_BG"], text_color=theme.T["INFO_TEXT"], border_color=theme.T["INFO_BORDER"])
                lbl_hdr_title.configure(text=f"🏛️ RELASI IT HO (SD7) — {no_komplain}", text_color=theme.T["INFO_TEXT"])
            else:
                btn_tujuan_sd4.configure(fg_color=theme.T["ACCENT"], text_color=theme.T["TEXT_ON_SOLID"], border_color=theme.T["ACCENT_BORDER"])
                lbl_hdr_title.configure(text=f"🏛️ RELASI IT HO (SD4) — {no_komplain}", text_color=theme.T["ACCENT_TEXT"])

            def terapkan_aturan_cabang_aktif():
                rule_rel = resolve_cabang_rule(kdcab_asal, nama_cabang_asal, mode="relasi", app=self.app)
                rule_par = resolve_cabang_rule(kdcab_asal, nama_cabang_asal, mode="paralel", app=self.app)
                state["relasi_blocked"] = bool(rule_rel["blocked"])
                state["paralel_blocked"] = bool(rule_par["blocked"])
                state["_rule_rel"] = rule_rel
                state["_rule_par"] = rule_par

                is_par = (state.get("mode_pilihan") == "PARALEL_CABANG")
                aktif_r = rule_par if is_par else rule_rel
                state["blocked_aktif"] = bool(aktif_r["blocked"]) if state.get("tujuan") == "CABANG" else False
                state["kdcab"] = aktif_r["kode_tujuan"]
                state["nama_cabang"] = aktif_r["nama_tujuan"]
                state["is_redirected"] = bool(aktif_r["is_redirected"])
                state["cabang_source"] = aktif_r["source"]
                state["cabang_manual_override"] = bool(aktif_r["is_redirected"])

            def render_banner_cabang():
                terapkan_aturan_cabang_aktif()
                lbl_tuj_now = get_label_cabang_tujuan()
                is_par = (state.get("mode_pilihan") == "PARALEL_CABANG")

                if state.get("tujuan") != "CABANG":
                    if banner_info.winfo_manager():
                        banner_info.pack_forget()
                    return

                if state.get("blocked_aktif"):
                    mode_txt = "TIDAK BISA PARALEL" if is_par else "TIDAK BISA RELASI"
                    teks_b = f"⛔ Cabang {label_cabang_asal} disetting {mode_txt}"
                    warna_b, bg_b, brd_b = theme.T["DANGER_TEXT"], theme.T["DANGER_BG"], theme.T["DANGER_BORDER"]
                else:
                    if state["is_redirected"]:
                        tag_src = f"🏢 Tujuan Cabang: {lbl_tuj_now} (Aturan: {kdcab_asal} → {state['kdcab']})"
                        warna_b, bg_b, brd_b = theme.T["WARNING_TEXT"], theme.T["WARNING_BG"], theme.T["WARNING_BORDER"]
                    else:
                        tag_src = f"🏢 Tujuan Cabang: {lbl_tuj_now}"
                        warna_b, bg_b, brd_b = theme.T["ACCENT_TEXT"], theme.T["ACCENT_BG"], theme.T["ACCENT_BORDER"]

                    if is_par:
                        warna_b, bg_b, brd_b = theme.T["WARNING_TEXT"], theme.T["WARNING_BG"], theme.T["WARNING_BORDER"]
                        teks_b = f"{tag_src}\nℹ️ Mode PARALEL CO membuat CO baru & otomatis menyelesaikan tiket INPROGRESS asal."
                    else:
                        teks_b = tag_src

                banner_info.configure(fg_color=bg_b, border_color=brd_b)
                lbl_banner_info.configure(text=teks_b, text_color=warna_b)
                btn_set_cabang.configure(border_color=brd_b, text_color=theme.T["WARNING_TEXT"])
                if not banner_info.winfo_manager():
                    banner_info.pack(fill="x", pady=(0, 8), before=picker["lbl_step"])

            state["_render_banner_cabang"] = render_banner_cabang
            render_banner_cabang()

            isi_now = txt_ket.get("1.0", "end-1c")
            if state.get("auto_kdtk"):
                if state["auto_paralel_prefix"] and isi_now.strip() == state["auto_paralel_prefix"].strip():
                    txt_ket.delete("1.0", "end")
                    isi_now = ""
                    state["auto_paralel_prefix"] = ""
                if aman_untuk_autofill_rel(isi_now.strip()):
                    kt_m, kc_m = get_kdtk_cab_rel()
                    pref_m = apply_kdtk_prefix("", kt_m, kc_m)
                    if pref_m:
                        set_ket_otomatis_rel(pref_m)
            elif paralel:
                if not isi_now.strip():
                    info_t = f"{kode_toko} - {nama_toko_tiket}" if (kode_toko and nama_toko_tiket) else kode_toko
                    prefix_txt = f"Toko {info_t} (Ref CO: {no_komplain}) - " if info_t else f"(Ref CO: {no_komplain}) - "
                    txt_ket.insert("1.0", prefix_txt)
                    state["auto_paralel_prefix"] = prefix_txt
                    update_counter()
            else:
                if state["auto_paralel_prefix"] and isi_now.strip() == state["auto_paralel_prefix"].strip():
                    txt_ket.delete("1.0", "end")
                    state["auto_paralel_prefix"] = ""
                    update_counter()

            if state["tujuan"] == "CABANG":
                picker["lbl_step"].configure(
                    text=f"2. Pilih Masalah {'Paralel CO ' if paralel else ''}Cabang - Pelaksana EDP (Sering Digunakan):"
                )
            else:
                picker["lbl_step"].configure(
                    text=f"2. Pilih Masalah IT HO - Pelaksana {state['pelaksana']}:"
                )

            jml_sering = picker["bangun_grid_sering"]()
            perbarui_ringkasan(fokus_ket=False)
            # Jika daftar Sering Digunakan masih kosong (seperti SD7 awal), langsung buka kotak cari kategori
            if jml_sering == 0:
                picker["buka_panel_cari"](auto_focus=True)

        def sinkronkan_tombol_mode_cabang():
            r_rel = state.get("_rule_rel") or resolve_cabang_rule(kdcab_asal, nama_cabang_asal, mode="relasi", app=self.app)
            r_par = state.get("_rule_par") or resolve_cabang_rule(kdcab_asal, nama_cabang_asal, mode="paralel", app=self.app)
            lbl_asal_short = kdcab_asal or "CABANG"

            if r_rel.get("blocked"):
                btn_relasi_cabang.configure(text=f"⛔ RELASI CABANG ({lbl_asal_short} Tdk Bisa)")
            elif r_rel.get("is_redirected"):
                btn_relasi_cabang.configure(text=f"🏢  RELASI CABANG → {r_rel['kode_tujuan']}")
            else:
                btn_relasi_cabang.configure(text="🏢  RELASI CABANG (EDP)")

            if r_par.get("blocked"):
                btn_paralel_cabang.configure(text=f"⛔ PARALEL CO ({lbl_asal_short} Tdk Bisa)")
            elif r_par.get("is_redirected"):
                btn_paralel_cabang.configure(text=f"📤  PARALEL CO → {r_par['kode_tujuan']}")
            else:
                btn_paralel_cabang.configure(text="📤  PARALEL CO CABANG")

        def refresh_setelah_simpan_aturan():
            if not win.winfo_exists():
                return
            if callable(state.get("_render_banner_cabang")):
                state["_render_banner_cabang"]()
            sinkronkan_tombol_mode_cabang()
            perbarui_ringkasan(fokus_ket=False)

        def buka_set_aturan():
            tab_awal = "paralel" if state.get("mode_pilihan") == "PARALEL_CABANG" else "relasi"
            self.buka_popup_set_aturan_cabang(
                parent_win=win,
                initial_tab=tab_awal,
                highlight_cabang=kdcab_asal,
                on_saved=refresh_setelah_simpan_aturan,
            )

        btn_set_cabang.configure(command=buka_set_aturan)

        btn_relasi_cabang.configure(command=lambda: (pilih_mode("RELASI_CABANG"), sinkronkan_tombol_mode_cabang()))
        btn_paralel_cabang.configure(command=lambda: (pilih_mode("PARALEL_CABANG"), sinkronkan_tombol_mode_cabang()))
        btn_tujuan_sd4.configure(command=lambda: (pilih_mode("RELASI_HO_SD4"), sinkronkan_tombol_mode_cabang()))
        btn_tujuan_sd7.configure(command=lambda: (pilih_mode("RELASI_HO_SD7"), sinkronkan_tombol_mode_cabang()))

        def aksi_kirim_relasi():
            if not state["tujuan"]:
                self.app.tampilkan_popup_modern("Peringatan", "Pilih mode & tujuan terlebih dahulu.", "warning")
                return
            if state["tujuan"] == "CABANG" and state.get("blocked_aktif"):
                mode_lbl = "PARALEL" if is_paralel_aktif() else "RELASI"
                self.app.tampilkan_popup_modern(
                    f"Tidak Bisa {mode_lbl.title()}",
                    f"Cabang {label_cabang_asal} disetting TIDAK BISA {mode_lbl}.\nKlik tombol ⚙ Set jika ingin mengubah aturan permanen cabang ini.",
                    "warning",
                )
                return
            if not state["masalah"]:
                self.app.tampilkan_popup_modern("Peringatan", "Pilih masalah terlebih dahulu.", "warning")
                return
            ket = txt_ket.get("1.0", "end").strip()
            if not ket:
                self.app.tampilkan_popup_modern("Peringatan", "Keterangan / deskripsi masalah tidak boleh kosong!", "warning")
                return
            if len(ket) > 500:
                self.app.tampilkan_popup_modern("Peringatan", "Keterangan masalah melebihi batas maksimum 500 karakter.", "warning")
                return

            tujuan_kirim = state["tujuan"]
            pel_kirim = state["pelaksana"]
            masalah_kirim = state["masalah"]
            masalah_item = state.get("masalah_item")
            paralel_kirim = is_paralel_aktif()
            dt_send = dict(data_tiket)
            dt_send["kdcab_asal"] = state["kdcab_asal"]
            dt_send["kdcab"] = state["kdcab"]
            dt_send["nama_cabang"] = state["nama_cabang"]
            dt_send["cabang_manual_override"] = bool(state.get("cabang_manual_override"))
            win.destroy()

            self._mulai_kirim_relasi(
                no_komplain, dt_send, tujuan_kirim, masalah_kirim, ket, masalah_item,
                mode_paralel=paralel_kirim, pelaksana_target=pel_kirim, is_co_baru=False
            )

        btn_kirim.configure(command=aksi_kirim_relasi)
        win.bind("<Escape>", lambda _e: win.destroy() if win.winfo_exists() else None)
        win.bind("<Control-Return>", lambda _e: aksi_kirim_relasi())
        mode_awal = "PARALEL_CABANG" if (mode_cabang_paralel or (state.get("relasi_blocked") and not state.get("paralel_blocked"))) else "RELASI_CABANG"
        pilih_mode(mode_awal)
        sinkronkan_tombol_mode_cabang()

    def tampilkan_popup_buat_co_baru(self):
        """Popup Buat CO Baru mandiri (ke Cabang EDP, IT HO SD4, atau IT HO SD7 via new_complaint.xhtml)."""
        if not hasattr(self.app, "_cache_masalah_relasi"):
            self.app._cache_masalah_relasi = {}

        win = ctk.CTkToplevel(self.app)
        win.title("Buat CO Baru")
        win.configure(fg_color=theme.T["BG_MAIN"])
        w_width, w_height = 610, 760
        if hasattr(self.app, "posisikan_popup_samping_compact"):
            self.app.posisikan_popup_samping_compact(win, w_width, w_height)
        else:
            self.app.update_idletasks()
            pos_x = max(20, self.app.winfo_x() + (self.app.winfo_width() // 2) - (w_width // 2))
            pos_y = max(20, self.app.winfo_y() + (self.app.winfo_height() // 2) - (w_height // 2))
            win.geometry(f"{w_width}x{w_height}+{pos_x}+{pos_y}")
        win.minsize(560, 640)
        win.attributes("-topmost", True)
        win.grab_set()

        state = {
            "mode_pilihan": None,        # "CO_CABANG", "CO_HO_SD4", "CO_HO_SD7"
            "tujuan": None,              # "CABANG" atau "HO"
            "pelaksana": "EDP",          # "EDP", "SD4", atau "SD7"
            "kode_toko": "",
            "nama_toko": "",
            "kdcab_asal": "",
            "nama_cabang_asal": "",
            "kdcab": "",
            "nama_cabang": "",
            "is_redirected": False,
            "cabang_source": "normal",
            "cabang_manual_override": False,
            "paralel_blocked": False,
            "masalah": "",
            "masalah_item": None,
            "mode_lainnya": False,
            "daftar_lainnya": [],
            "loading_lainnya": False,
            "freq_buttons": {},
            "auto_kdtk": get_auto_kdtk(),
            "last_auto_text": "",
        }

        # Header
        header = ctk.CTkFrame(win, fg_color=theme.T["BG_CARD"], corner_radius=0, height=54)
        header.pack(fill="x")
        header.pack_propagate(False)

        lbl_hdr_title = ctk.CTkLabel(
            header, text="📝  BUAT CO BARU",
            font=theme.get_font(self.app, size=15, weight="bold"),
            text_color=theme.T["SUCCESS_TEXT"]
        )
        lbl_hdr_title.pack(side="left", padx=16, pady=(8, 0))

        ctk.CTkLabel(
            header, text="Cabang (EDP) • IT HO (SD4 / SD7)",
            font=theme.get_font(self.app, size=11, weight="bold"), text_color=theme.T["TEXT_SECONDARY"]
        ).pack(side="right", padx=14)

        body = ctk.CTkScrollableFrame(win, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=14, pady=(10, 6))

        # --- LANGKAH 1: DATA TOKO & CABANG ---
        row_s1_hdr = ctk.CTkFrame(body, fg_color="transparent")
        row_s1_hdr.pack(fill="x", pady=(2, 4))
        ctk.CTkLabel(
            row_s1_hdr, text="1. Data Toko & Cabang:",
            font=theme.get_font(self.app, size=12, weight="bold"), text_color=theme.T["TEXT_PRIMARY"], anchor="w"
        ).pack(side="left")

        btn_muat_field_co = ctk.CTkButton(
            row_s1_hdr, text="↩ Muat Field Tersimpan", width=142, height=22,
            fg_color=theme.T["BG_ELEVATED"], text_color=theme.T["ACCENT_TEXT"], hover_color=theme.T["BG_HOVER"],
            border_width=1, border_color=theme.T["BORDER_DEFAULT"],
            font=theme.get_font(self.app, size=11, weight="bold")
        )
        btn_muat_field_co.pack(side="right")

        row_toko = ctk.CTkFrame(body, fg_color="transparent")
        row_toko.pack(fill="x", pady=(0, 4))

        ent_kode_toko = ctk.CTkEntry(
            row_toko, height=32, width=160,
            fg_color=theme.T["BG_INPUT"], text_color=theme.T["TEXT_PRIMARY"],
            border_color=theme.T["BORDER_DEFAULT"],
            placeholder_text="Kode Toko (mis. FDZT)",
            font=theme.get_font(self.app, size=11, weight="bold")
        )
        ent_kode_toko.pack(side="left", padx=(0, 6))

        btn_cek_toko = ctk.CTkButton(
            row_toko, text="🔍 CEK", width=72, height=32,
            fg_color=theme.T["ACCENT"], text_color=theme.T["TEXT_ON_SOLID"], hover_color=theme.T["ACCENT_HOVER"],
            font=theme.get_font(self.app, size=11, weight="bold")
        )
        btn_cek_toko.pack(side="left", padx=(0, 8))

        opsi_cabang_manual = ["-- Pilih Cabang Manual (Opsional) --"] + [
            f"{k} - {v}" for k, v in sorted(CABANG_NAMA_MAP.items())
        ]
        var_cabang_manual = ctk.StringVar(value=opsi_cabang_manual[0])
        opt_cabang_manual = ctk.CTkOptionMenu(
            row_toko, variable=var_cabang_manual, values=opsi_cabang_manual, height=32,
            fg_color=theme.T["BG_INPUT"], button_color=theme.T["BG_ELEVATED"], button_hover_color=theme.T["BG_HOVER"],
            dropdown_fg_color=theme.T["BG_SURFACE"], dropdown_hover_color=theme.T["BG_HOVER"],
            dropdown_text_color=theme.T["TEXT_PRIMARY"], text_color=theme.T["TEXT_PRIMARY"], font=theme.get_font(self.app, size=11, weight="bold")
        )
        opt_cabang_manual.pack(side="left", fill="x", expand=True)

        lbl_info_toko = ctk.CTkLabel(
            body,
            text="Ketik Kode Toko lalu klik CEK (opsional untuk IT HO, wajib Kode Toko / pilih Cabang untuk tujuan Cabang).",
            font=theme.get_font(self.app, size=11), text_color=theme.T["TEXT_MUTED"], anchor="w", justify="left", wraplength=545
        )
        lbl_info_toko.pack(fill="x", pady=(0, 6))

        # --- LANGKAH 2: PILIH TUJUAN (3 TOMBOL SEJAJAR) ---
        ctk.CTkLabel(
            body, text="2. Pilih Tujuan:",
            font=theme.get_font(self.app, size=12, weight="bold"), text_color=theme.T["TEXT_PRIMARY"], anchor="w"
        ).pack(fill="x", pady=(2, 6))

        row_tujuan = ctk.CTkFrame(body, fg_color="transparent")
        row_tujuan.pack(fill="x", pady=(0, 8))
        for c_i in range(3):
            row_tujuan.columnconfigure(c_i, weight=1, uniform="co_baru_tujuan")

        btn_tuj_cab = ctk.CTkButton(
            row_tujuan, text="🏢  CABANG (EDP)", width=1, height=34,
            fg_color=theme.T["BG_ELEVATED"], text_color=theme.T["TEXT_PRIMARY"], hover_color=theme.T["BG_HOVER"],
            border_width=1, border_color=theme.T["BORDER_DEFAULT"],
            font=theme.get_font(self.app, size=11, weight="bold")
        )
        btn_tuj_cab.grid(row=0, column=0, padx=(0, 4), sticky="ew")

        btn_tuj_sd4 = ctk.CTkButton(
            row_tujuan, text="🏛️  IT HO (SD4)", width=1, height=34,
            fg_color=theme.T["BG_ELEVATED"], text_color=theme.T["TEXT_PRIMARY"], hover_color=theme.T["BG_HOVER"],
            border_width=1, border_color=theme.T["BORDER_DEFAULT"],
            font=theme.get_font(self.app, size=11, weight="bold")
        )
        btn_tuj_sd4.grid(row=0, column=1, padx=4, sticky="ew")

        btn_tuj_sd7 = ctk.CTkButton(
            row_tujuan, text="🏛️  IT HO (SD7)", width=1, height=34,
            fg_color=theme.T["BG_ELEVATED"], text_color=theme.T["TEXT_PRIMARY"], hover_color=theme.T["BG_HOVER"],
            border_width=1, border_color=theme.T["BORDER_DEFAULT"],
            font=theme.get_font(self.app, size=11, weight="bold")
        )
        btn_tuj_sd7.grid(row=0, column=2, padx=(4, 0), sticky="ew")

        banner_redirect = ctk.CTkFrame(body, fg_color=theme.T["WARNING_BG"], corner_radius=8, border_width=1, border_color=theme.T["WARNING_BORDER"])
        row_ban_co_top = ctk.CTkFrame(banner_redirect, fg_color="transparent")
        row_ban_co_top.pack(fill="x", padx=10, pady=6)

        lbl_banner_redirect = ctk.CTkLabel(
            row_ban_co_top, text="",
            font=theme.get_font(self.app, size=11, weight="bold"), text_color=theme.T["WARNING_TEXT"],
            anchor="w", justify="left", wraplength=450
        )
        lbl_banner_redirect.pack(side="left", fill="x", expand=True, padx=(0, 8))

        btn_set_cab_co = ctk.CTkButton(
            row_ban_co_top, text="⚙ Set", width=66, height=24,
            fg_color=theme.T["BG_ELEVATED"], text_color=theme.T["WARNING_TEXT"], hover_color=theme.T["BG_HOVER"],
            border_width=1, border_color=theme.T["WARNING_BORDER"],
            font=theme.get_font(self.app, size=11, weight="bold")
        )
        btn_set_cab_co.pack(side="right", anchor="n")

        # Ringkasan pilihan aktif + tombol Pin ke Sering Digunakan langsung
        box_pilihan = ctk.CTkFrame(body, fg_color=theme.T["BG_SURFACE"], corner_radius=8, border_width=1, border_color=theme.T["BORDER_SUBTLE"])
        box_pilihan.pack(fill="x", pady=(2, 8))
        row_pil_co = ctk.CTkFrame(box_pilihan, fg_color="transparent")
        row_pil_co.pack(fill="x", padx=10, pady=6)

        lbl_terpilih = ctk.CTkLabel(
            row_pil_co, text="Masalah Terpilih: (belum dipilih)",
            font=theme.get_font(self.app, size=11, weight="bold"), text_color=theme.T["WARNING_TEXT"],
            anchor="w", justify="left", wraplength=410
        )
        lbl_terpilih.pack(side="left", fill="x", expand=True, padx=(0, 6))

        btn_pin_co = ctk.CTkButton(
            row_pil_co, text="☆ Pin Sering", width=96, height=24,
            fg_color=theme.T["BG_ELEVATED"], text_color=theme.T["WARNING_TEXT"], hover_color=theme.T["BG_HOVER"],
            border_width=1, border_color=theme.T["BORDER_DEFAULT"],
            font=theme.get_font(self.app, size=11, weight="bold"), state="disabled"
        )
        btn_pin_co.pack(side="right")

        # --- LANGKAH 4: DESKRIPSI (OPSI B: 1 BARIS RINGKAS + AUTO-TOGGLE ISI KDTK) ---
        row_ket_hdr = ctk.CTkFrame(body, fg_color="transparent")
        row_ket_hdr.pack(fill="x", pady=(2, 4))
        lbl_ket_judul = ctk.CTkLabel(
            row_ket_hdr, text="4. Deskripsi:",
            font=theme.get_font(self.app, size=12, weight="bold"), text_color=theme.T["TEXT_PRIMARY"]
        )
        lbl_ket_judul.pack(side="left", padx=(0, 6))

        lbl_counter = ctk.CTkLabel(
            row_ket_hdr, text="0 / 500",
            font=theme.get_font(self.app, size=11), text_color=theme.T["TEXT_MUTED"]
        )
        lbl_counter.pack(side="right", padx=(6, 0))

        btn_hapus_tpl_co = ctk.CTkButton(
            row_ket_hdr, text="🗑", width=26, height=22,
            fg_color=theme.T["BG_ELEVATED"], text_color=theme.T["TEXT_MUTED"], hover_color=theme.T["DANGER_BG"],
            border_width=1, border_color=theme.T["BORDER_DEFAULT"],
            font=theme.get_font(self.app, size=11, weight="bold"), state="disabled"
        )
        btn_hapus_tpl_co.pack(side="right", padx=(3, 0))

        btn_simpan_field_co = ctk.CTkButton(
            row_ket_hdr, text="💾 Simpan", width=74, height=22,
            fg_color=theme.T["BG_ELEVATED"], text_color=theme.T["SUCCESS_TEXT"], hover_color=theme.T["BG_HOVER"],
            border_width=1, border_color=theme.T["SUCCESS_BORDER"],
            font=theme.get_font(self.app, size=11, weight="bold")
        )
        btn_simpan_field_co.pack(side="right", padx=(3, 0))

        btn_isi_kdtk_co = ctk.CTkButton(
            row_ket_hdr, text="🏷 KDTK: ON", width=86, height=22,
            fg_color=theme.T["INFO_BG"], text_color=theme.T["INFO_TEXT"], hover_color=theme.T["BG_HOVER"],
            border_width=1, border_color=theme.T["INFO_BORDER"],
            font=theme.get_font(self.app, size=11, weight="bold")
        )
        btn_isi_kdtk_co.pack(side="right", padx=(3, 0))

        btn_muat_tpl_co = ctk.CTkButton(
            row_ket_hdr, text="📥 Template", width=84, height=22,
            fg_color=theme.T["BG_ELEVATED"], text_color=theme.T["ACCENT_TEXT"], hover_color=theme.T["BG_HOVER"],
            border_width=1, border_color=theme.T["BORDER_DEFAULT"],
            font=theme.get_font(self.app, size=11, weight="bold"), state="disabled"
        )
        btn_muat_tpl_co.pack(side="right", padx=(3, 0))

        txt_ket = ctk.CTkTextbox(
            body, height=95, font=theme.get_font(self.app, size=12),
            fg_color=theme.T["BG_INPUT"], text_color=theme.T["TEXT_PRIMARY"],
            border_width=1, border_color=theme.T["BORDER_DEFAULT"], wrap="word"
        )
        txt_ket.pack(fill="x", pady=(0, 8))

        def update_counter(event=None):
            isi = txt_ket.get("1.0", "end-1c")
            pjg = len(isi)
            warna = theme.T["DANGER_TEXT"] if pjg > 500 else theme.T["TEXT_MUTED"]
            lbl_counter.configure(text=f"{pjg} / 500", text_color=warna)

        txt_ket.bind("<KeyRelease>", update_counter)

        # Footer
        footer = ctk.CTkFrame(win, fg_color=theme.T["BG_CARD"], corner_radius=0)
        footer.pack(fill="x", side="bottom")
        footer_inner = ctk.CTkFrame(footer, fg_color="transparent")
        footer_inner.pack(fill="x", padx=14, pady=10)
        footer_inner.columnconfigure(0, weight=1)
        footer_inner.columnconfigure(1, weight=2)

        ctk.CTkButton(
            footer_inner, text="BATAL", height=36,
            fg_color="transparent", border_width=1, border_color=theme.T["BORDER_DEFAULT"],
            text_color=theme.T["TEXT_PRIMARY"], hover_color=theme.T["BG_HOVER"],
            font=theme.get_font(self.app, size=12, weight="bold"),
            command=win.destroy
        ).grid(row=0, column=0, padx=(0, 6), sticky="ew")

        btn_kirim = ctk.CTkButton(
            footer_inner, text="📝  KIRIM CO BARU", height=36,
            fg_color=theme.T["SUCCESS"], text_color=theme.T["TEXT_ON_SOLID"], hover_color=theme.T["SUCCESS_HOVER"],
            font=theme.get_font(self.app, size=12, weight="bold")
        )
        btn_kirim.grid(row=0, column=1, padx=(6, 0), sticky="ew")

        def label_cabang_target():
            if state["kdcab"] and state["nama_cabang"]:
                return f"{state['kdcab']} - {state['nama_cabang']}"
            return state["kdcab"] or state["nama_cabang"] or "Pilih Cabang / Cek Toko"

        def sinkronkan_banner_cabang():
            if state["tujuan"] == "CABANG" and (state["kdcab"] or state["kdcab_asal"]):
                asal_lbl = f"{state['kdcab_asal']} - {state['nama_cabang_asal']}" if state["nama_cabang_asal"] else (state["kdcab_asal"] or "-")
                tuj_lbl = label_cabang_target()
                if state.get("paralel_blocked"):
                    teks_b = f"⛔ Cabang {asal_lbl} disetting TIDAK BISA PARALEL"
                    warna_b, bg_b, brd_b = theme.T["DANGER_TEXT"], theme.T["DANGER_BG"], theme.T["DANGER_BORDER"]
                elif state["is_redirected"]:
                    teks_b = f"🏢 Tujuan Cabang: {tuj_lbl} (Aturan: {state['kdcab_asal']} → {state['kdcab']})"
                    warna_b, bg_b, brd_b = theme.T["WARNING_TEXT"], theme.T["WARNING_BG"], theme.T["WARNING_BORDER"]
                else:
                    teks_b = f"🏢 Tujuan Cabang: {tuj_lbl}"
                    warna_b, bg_b, brd_b = theme.T["ACCENT_TEXT"], theme.T["ACCENT_BG"], theme.T["ACCENT_BORDER"]

                banner_redirect.configure(fg_color=bg_b, border_color=brd_b)
                lbl_banner_redirect.configure(text=teks_b, text_color=warna_b)
                btn_set_cab_co.configure(border_color=brd_b, text_color=theme.T["WARNING_TEXT"])
                if not banner_redirect.winfo_manager():
                    banner_redirect.pack(fill="x", pady=(0, 8), before=picker["lbl_step"])
            else:
                if banner_redirect.winfo_manager():
                    banner_redirect.pack_forget()

        def refresh_aturan_co_baru():
            if not win.winfo_exists():
                return
            if state.get("kdcab_asal"):
                terapkan_cabang_asal(state["kdcab_asal"])
            else:
                perbarui_ringkasan(fokus_ket=False)

        def buka_set_cab_co():
            self.buka_popup_set_aturan_cabang(
                parent_win=win,
                initial_tab="paralel",
                highlight_cabang=state.get("kdcab_asal") or "",
                on_saved=refresh_aturan_co_baru,
            )

        btn_set_cab_co.configure(command=buka_set_cab_co)

        def perbarui_ringkasan(fokus_ket=False):
            sinkronkan_banner_cabang()
            pel_now = state.get("pelaksana") or "EDP"
            if state["tujuan"] == "CABANG":
                tuj_lbl = f"CO BARU -> CABANG ({label_cabang_target()})"
            elif state["tujuan"] == "HO":
                tuj_lbl = f"CO BARU -> IT HO ({pel_now})"
            else:
                tuj_lbl = "-"

            toko_tag = f"Toko {state['kode_toko']} | " if state["kode_toko"] else ""
            if state["masalah"]:
                kat_extra = ""
                if isinstance(state.get("masalah_item"), dict) and state["masalah_item"].get("kategori"):
                    kat_extra = f"  [{state['masalah_item']['kategori']}]"
                lbl_terpilih.configure(
                    text=f"{toko_tag}{tuj_lbl}  |  Masalah: {state['masalah']}{kat_extra}",
                    text_color=theme.T["SUCCESS_TEXT"]
                )
            else:
                lbl_terpilih.configure(
                    text=f"{toko_tag}{tuj_lbl}  |  Masalah: (pilih salah satu di atas)",
                    text_color=theme.T["WARNING_TEXT"]
                )
            if state["tujuan"] == "CABANG" and state.get("paralel_blocked"):
                btn_kirim.configure(
                    text="⛔  TIDAK BISA PARALEL",
                    state="disabled",
                    fg_color=theme.T["DANGER_BG"], text_color=theme.T["DANGER_TEXT"], hover_color=theme.T["DANGER_BG"]
                )
            else:
                btn_kirim.configure(
                    text="📝  KIRIM CO BARU",
                    state="normal",
                    fg_color=theme.T["SUCCESS"], text_color=theme.T["TEXT_ON_SOLID"], hover_color=theme.T["SUCCESS_HOVER"]
                )
            if callable(state.get("_sync_pin_tpl_co")):
                state["_sync_pin_tpl_co"](auto_fill=fokus_ket)
            if fokus_ket and txt_ket.winfo_exists():
                txt_ket.focus_set()

        def terapkan_cabang_asal(kdcab_in, nama_toko_in="", kode_toko_in=""):
            k_norm = normalisasi_kode_cabang(kdcab_in)
            nm_asal = nama_cabang_dari_kode(k_norm)
            r_par = resolve_cabang_rule(k_norm, nm_asal, mode="paralel", app=self.app)
            state["kdcab_asal"] = k_norm
            state["nama_cabang_asal"] = nm_asal
            state["kdcab"] = r_par["kode_tujuan"]
            state["nama_cabang"] = r_par["nama_tujuan"]
            state["is_redirected"] = bool(r_par["is_redirected"])
            state["cabang_source"] = r_par["source"]
            state["cabang_manual_override"] = bool(r_par["is_redirected"])
            state["paralel_blocked"] = bool(r_par["blocked"])
            if kode_toko_in:
                state["kode_toko"] = kode_toko_in
            if nama_toko_in:
                state["nama_toko"] = nama_toko_in
            if callable(state.get("_sync_kdtk_in_textbox_co")):
                state["_sync_kdtk_in_textbox_co"]()
            perbarui_ringkasan(fokus_ket=False)

        def on_pilih_cabang_manual(pilihan):
            if pilihan.startswith("--"):
                if not state["kode_toko"]:
                    terapkan_cabang_asal("")
                return
            kode_pilih = normalisasi_kode_cabang(pilihan)
            terapkan_cabang_asal(kode_pilih)

        opt_cabang_manual.configure(command=on_pilih_cabang_manual)

        def cek_toko_baru(event=None):
            kode = ent_kode_toko.get().strip().upper()
            state["kode_toko"] = kode
            if not kode:
                lbl_info_toko.configure(text="Kode toko dikosongkan. Pilih cabang manual jika tujuan ke Cabang.", text_color=theme.T["TEXT_MUTED"])
                perbarui_ringkasan(fokus_ket=False)
                return

            lbl_info_toko.configure(text=f"⏳ Mencari data toko {kode} di MySQL...", text_color=theme.T["ACCENT_TEXT"])
            btn_cek_toko.configure(state="disabled", text="...")

            def worker_cek():
                rec = getattr(self.app, "_store_info_cache", {}).get(kode)
                err = ""
                if not rec:
                    try:
                        import remote_toko
                        rec, err = remote_toko.lookup_store_by_code(kode)
                        if rec and not err:
                            self.app._store_info_cache[kode] = rec
                    except Exception as exc:
                        err = str(exc)

                def selesai_cek():
                    if not win.winfo_exists():
                        return
                    btn_cek_toko.configure(state="normal", text="🔍 CEK")
                    if rec and not err:
                        kdcab_r = normalisasi_kode_cabang(rec.get("kdcab", ""))
                        nama_t = str(rec.get("nama") or "").strip()
                        terapkan_cabang_asal(kdcab_r, nama_toko_in=nama_t, kode_toko_in=kode)
                        lbl_asal = f"{kdcab_r} - {nama_cabang_dari_kode(kdcab_r)}" if nama_cabang_dari_kode(kdcab_r) else kdcab_r
                        if lbl_asal in opsi_cabang_manual:
                            var_cabang_manual.set(lbl_asal)
                        lbl_info_toko.configure(
                            text=f"✓ {kode} - {nama_t} ({lbl_asal})",
                            text_color=theme.T["SUCCESS_TEXT"]
                        )
                    else:
                        lbl_info_toko.configure(
                            text=f"⚠️ {err or f'Toko {kode} tidak ditemukan.'} Silakan pilih cabang manual di kanan.",
                            text_color=theme.T["WARNING_TEXT"]
                        )
                        perbarui_ringkasan(fokus_ket=False)

                self.app.after(0, selesai_cek)

            threading.Thread(target=worker_cek, daemon=True).start()

        btn_cek_toko.configure(command=cek_toko_baru)
        ent_kode_toko.bind("<Return>", cek_toko_baru)

        def get_fetch_params():
            dt_f = {
                "tab_id": 10,
                "kode_toko": ent_kode_toko.get().strip().upper(),
                "kdcab_asal": state["kdcab_asal"],
                "kdcab": state["kdcab"] or "G020",
                "nama_cabang": state["nama_cabang"] or "YOGYA",
                "cabang_manual_override": bool(state.get("cabang_manual_override")),
            }
            return "CO_BARU", dt_f, True

        picker = self._pasang_pemilih_masalah(win, body, box_pilihan, state, perbarui_ringkasan, get_fetch_params)

        def pilih_tujuan_co_baru(mode_kode):
            state["mode_pilihan"] = mode_kode
            state["tujuan"] = "CABANG" if mode_kode == "CO_CABANG" else "HO"
            state["pelaksana"] = "EDP" if mode_kode == "CO_CABANG" else ("SD7" if mode_kode == "CO_HO_SD7" else "SD4")
            state["masalah"] = ""
            state["masalah_item"] = None
            picker["tutup_panel_cari"]()
            picker["ent_cari"].delete(0, "end")

            for b_opt in (btn_tuj_cab, btn_tuj_sd4, btn_tuj_sd7):
                b_opt.configure(fg_color=theme.T["BG_ELEVATED"], text_color=theme.T["TEXT_PRIMARY"], border_color=theme.T["BORDER_DEFAULT"])

            if mode_kode == "CO_CABANG":
                btn_tuj_cab.configure(fg_color=theme.T["WARNING"], text_color=theme.T["TEXT_ON_SOLID"], border_color=theme.T["WARNING_BORDER"])
                picker["lbl_step"].configure(text="3. Pilih Masalah Cabang - Pelaksana EDP (Sering Digunakan):")
            elif mode_kode == "CO_HO_SD7":
                btn_tuj_sd7.configure(fg_color=theme.T["INFO_BG"], text_color=theme.T["INFO_TEXT"], border_color=theme.T["INFO_BORDER"])
                picker["lbl_step"].configure(text="3. Pilih Masalah IT HO - Pelaksana SD7:")
            else:
                btn_tuj_sd4.configure(fg_color=theme.T["ACCENT"], text_color=theme.T["TEXT_ON_SOLID"], border_color=theme.T["ACCENT_BORDER"])
                picker["lbl_step"].configure(text="3. Pilih Masalah IT HO - Pelaksana SD4:")

            jml_sering = picker["bangun_grid_sering"]()
            perbarui_ringkasan(fokus_ket=False)
            if jml_sering == 0:
                picker["buka_panel_cari"](auto_focus=True)

        btn_tuj_cab.configure(command=lambda: pilih_tujuan_co_baru("CO_CABANG"))
        btn_tuj_sd4.configure(command=lambda: pilih_tujuan_co_baru("CO_HO_SD4"))
        btn_tuj_sd7.configure(command=lambda: pilih_tujuan_co_baru("CO_HO_SD7"))

        def aksi_kirim_co_baru():
            kode_now = ent_kode_toko.get().strip().upper()
            state["kode_toko"] = kode_now
            if state["tujuan"] == "CABANG" and state.get("paralel_blocked"):
                self.app.tampilkan_popup_modern(
                    "Tidak Bisa Paralel",
                    f"Cabang {state['kdcab_asal']} disetting TIDAK BISA PARALEL.\nKlik tombol ⚙ Set untuk mengubah aturan permanen.",
                    "warning"
                )
                return
            if state["tujuan"] == "CABANG" and not state["kdcab"]:
                self.app.tampilkan_popup_modern(
                    "Peringatan",
                    "Untuk tujuan CABANG, isi Kode Toko lalu klik CEK atau pilih Cabang manual terlebih dahulu.",
                    "warning"
                )
                return
            if not state["masalah"]:
                self.app.tampilkan_popup_modern("Peringatan", "Pilih kategori masalah terlebih dahulu.", "warning")
                return
            ket = txt_ket.get("1.0", "end").strip()
            if not ket:
                self.app.tampilkan_popup_modern("Peringatan", "Deskripsi masalah tidak boleh kosong!", "warning")
                return
            if len(ket) > 500:
                self.app.tampilkan_popup_modern("Peringatan", "Deskripsi masalah melebihi batas maksimum 500 karakter.", "warning")
                return

            dt_send = {
                "tab_id": 10,
                "kode_toko": kode_now,
                "nama_toko": state["nama_toko"],
                "kdcab_asal": state["kdcab_asal"],
                "kdcab": state["kdcab"],
                "nama_cabang": state["nama_cabang"],
                "cabang_manual_override": bool(state.get("cabang_manual_override")),
            }
            ref_lbl = kode_now or (state["kdcab"] if state["tujuan"] == "CABANG" else state["pelaksana"])
            tujuan_kirim = state["tujuan"]
            pel_kirim = state["pelaksana"]
            masalah_kirim = state["masalah"]
            masalah_item = state.get("masalah_item")
            win.destroy()

            self._mulai_kirim_relasi(
                ref_lbl, dt_send, tujuan_kirim, masalah_kirim, ket, masalah_item,
                mode_paralel=True, pelaksana_target=pel_kirim, is_co_baru=True
            )

        def get_kdtk_cab_co():
            kt_now = ent_kode_toko.get().strip().upper() or state.get("kode_toko", "")
            kc_now = state.get("kdcab_asal") or state.get("kdcab") or ""
            return kt_now, kc_now

        def render_tombol_kdtk_co():
            if state.get("auto_kdtk"):
                btn_isi_kdtk_co.configure(
                    text="🏷 KDTK: ON",
                    fg_color=theme.T["INFO_BG"], text_color=theme.T["INFO_TEXT"],
                    border_color=theme.T["INFO_BORDER"], hover_color=theme.T["BG_HOVER"]
                )
            else:
                btn_isi_kdtk_co.configure(
                    text="🏷 Isi KDTK",
                    fg_color=theme.T["BG_ELEVATED"], text_color=theme.T["TEXT_SECONDARY"],
                    border_color=theme.T["BORDER_DEFAULT"], hover_color=theme.T["BG_HOVER"]
                )

        def format_teks_dengan_kdtk_co(teks_dasar):
            if state.get("auto_kdtk"):
                kt, kc = get_kdtk_cab_co()
                return apply_kdtk_prefix(teks_dasar, kt, kc)
            return strip_kdtk_prefix(teks_dasar)

        def aman_untuk_autofill_co(isi_strip):
            if not isi_strip:
                return True
            if state.get("last_auto_text") and isi_strip == state["last_auto_text"].strip():
                return True
            if has_kdtk_prefix(isi_strip) and not strip_kdtk_prefix(isi_strip):
                return True
            return False

        def set_ket_otomatis_co(teks_baru):
            txt_ket.delete("1.0", "end")
            if teks_baru:
                txt_ket.insert("1.0", teks_baru)
            state["last_auto_text"] = teks_baru.strip()
            update_counter()

        def sync_kdtk_in_textbox_co(_event=None):
            """Perbarui prefix KDTK + cabang di txt_ket otomatis saat kode toko/cabang berubah & Auto-KDTK aktif."""
            if not state.get("auto_kdtk"):
                return
            kt, kc = get_kdtk_cab_co()
            if not format_kdtk_prefix(kt, kc):
                return
            isi_now = txt_ket.get("1.0", "end-1c")
            if isi_now.strip() or state.get("masalah"):
                was_auto = aman_untuk_autofill_co(isi_now.strip())
                hasil = apply_kdtk_prefix(isi_now, kt, kc)
                if hasil != isi_now:
                    txt_ket.delete("1.0", "end")
                    txt_ket.insert("1.0", hasil)
                    if was_auto:
                        state["last_auto_text"] = hasil.strip()
                    update_counter()

        state["_sync_kdtk_in_textbox_co"] = sync_kdtk_in_textbox_co
        ent_kode_toko.bind("<FocusOut>", sync_kdtk_in_textbox_co)

        def sinkronkan_pin_dan_tpl_co(auto_fill=False):
            render_tombol_kdtk_co()
            gk = picker["get_grup_key"]()
            nm = state.get("masalah", "")
            saved_f = load_co_baru_fields()
            if saved_f:
                btn_muat_field_co.configure(state="normal", text_color=theme.T["ACCENT_TEXT"], border_color=theme.T["ACCENT_BORDER"])
            else:
                btn_muat_field_co.configure(state="disabled", text_color=theme.T["TEXT_MUTED"], border_color=theme.T["BORDER_DEFAULT"])

            if not nm:
                btn_pin_co.configure(text="☆ Pin Sering", state="disabled", fg_color=theme.T["BG_ELEVATED"], text_color=theme.T["TEXT_MUTED"], border_color=theme.T["BORDER_DEFAULT"])
                btn_muat_tpl_co.configure(state="disabled", text_color=theme.T["TEXT_MUTED"], border_color=theme.T["BORDER_DEFAULT"])
                btn_hapus_tpl_co.configure(state="disabled", text_color=theme.T["TEXT_MUTED"], border_color=theme.T["BORDER_DEFAULT"])
                return

            sering_now = {_norm_alnum(x) for x in load_masalah_sering().get(gk, [])}
            if _norm_alnum(nm) in sering_now:
                btn_pin_co.configure(text="★ Dipin", state="normal", fg_color=theme.T["WARNING_BG"], text_color=theme.T["WARNING_TEXT"], border_color=theme.T["WARNING_BORDER"])
            else:
                btn_pin_co.configure(text="☆ Pin Sering", state="normal", fg_color=theme.T["BG_ELEVATED"], text_color=theme.T["WARNING_TEXT"], border_color=theme.T["WARNING_BORDER"])

            tpl_ada = get_template_deskripsi(gk, nm)
            isi_now = txt_ket.get("1.0", "end-1c").strip()
            if tpl_ada:
                btn_muat_tpl_co.configure(state="normal", text_color=theme.T["ACCENT_TEXT"], border_color=theme.T["ACCENT_BORDER"])
                btn_hapus_tpl_co.configure(state="normal", text_color=theme.T["DANGER_TEXT"], border_color=theme.T["DANGER_BORDER"])
                if auto_fill and aman_untuk_autofill_co(isi_now):
                    set_ket_otomatis_co(format_teks_dengan_kdtk_co(tpl_ada))
            else:
                btn_muat_tpl_co.configure(state="disabled", text_color=theme.T["TEXT_MUTED"], border_color=theme.T["BORDER_DEFAULT"])
                btn_hapus_tpl_co.configure(state="disabled", text_color=theme.T["TEXT_MUTED"], border_color=theme.T["BORDER_DEFAULT"])
                if auto_fill and state.get("auto_kdtk") and aman_untuk_autofill_co(isi_now):
                    kt, kc = get_kdtk_cab_co()
                    pref_only = apply_kdtk_prefix("", kt, kc)
                    if pref_only:
                        set_ket_otomatis_co(pref_only)

        state["_sync_pin_tpl_co"] = sinkronkan_pin_dan_tpl_co

        def aksi_pin_co():
            nm = state.get("masalah", "")
            if not nm:
                return
            gk = picker["get_grup_key"]()
            pinned_now, _ = toggle_pin_masalah_sering(gk, nm)
            picker["bangun_grid_sering"]()
            if state["mode_lainnya"]:
                picker["render_list_lainnya"]()
            sinkronkan_pin_dan_tpl_co(auto_fill=False)
            if hasattr(self.app, "tampilkan_toast_kecil"):
                msg_p = f"'{nm}' disimpan ke Sering Digunakan" if pinned_now else f"'{nm}' dihapus dari Sering Digunakan"
                self.app.tampilkan_toast_kecil(msg_p, 2000, "success" if pinned_now else "info")

        def aksi_toggle_kdtk_co():
            kt, kc = get_kdtk_cab_co()
            state["auto_kdtk"] = not state.get("auto_kdtk", True)
            set_auto_kdtk(state["auto_kdtk"])
            render_tombol_kdtk_co()
            isi_now = txt_ket.get("1.0", "end-1c")
            if state["auto_kdtk"]:
                pref = format_kdtk_prefix(kt, kc)
                if not pref:
                    if hasattr(self.app, "tampilkan_toast_kecil"):
                        self.app.tampilkan_toast_kecil("Auto KDTK aktif — isi Kode Toko / klik CEK agar otomatis terisi", 2200, "info")
                    return
                hasil = apply_kdtk_prefix(isi_now, kt, kc)
                was_auto = aman_untuk_autofill_co(isi_now.strip())
                txt_ket.delete("1.0", "end")
                txt_ket.insert("1.0", hasil)
                if was_auto:
                    state["last_auto_text"] = hasil.strip()
                update_counter()
                txt_ket.focus_set()
                if hasattr(self.app, "tampilkan_toast_kecil"):
                    self.app.tampilkan_toast_kecil(f"Auto KDTK aktif: {pref}", 1800, "info")
            else:
                if has_kdtk_prefix(isi_now):
                    bersih = strip_kdtk_prefix(isi_now)
                    was_auto = aman_untuk_autofill_co(isi_now.strip())
                    txt_ket.delete("1.0", "end")
                    if bersih:
                        txt_ket.insert("1.0", bersih)
                    if was_auto:
                        state["last_auto_text"] = bersih.strip()
                    update_counter()
                if hasattr(self.app, "tampilkan_toast_kecil"):
                    self.app.tampilkan_toast_kecil("Auto Isi KDTK dimatikan", 1600, "info")

        def aksi_simpan_field_co():
            kode_now = ent_kode_toko.get().strip().upper()
            nm = state.get("masalah", "")
            ket_raw = txt_ket.get("1.0", "end").strip()
            ket_bersih = strip_kdtk_prefix(ket_raw)
            gk = picker["get_grup_key"]()

            if not kode_now and not state["kdcab_asal"] and not nm and not ket_bersih:
                self.app.tampilkan_popup_modern("Simpan Field", "Belum ada isi field yang bisa disimpan.", "warning")
                return

            # Simpan snapshot field form Buat CO Baru (deskripsi disimpan bersih tanpa hardcode KDTK)
            save_co_baru_fields({
                "kode_toko": kode_now,
                "nama_toko": state.get("nama_toko", ""),
                "kdcab_asal": state.get("kdcab_asal", ""),
                "mode_pilihan": state.get("mode_pilihan", "CO_CABANG"),
                "masalah": nm,
                "deskripsi": ket_bersih,
            })
            # Jika masalah & kalimat deskripsi terisi, simpan juga sebagai template otomatis (tanpa hardcode KDTK)
            if nm and ket_bersih:
                save_template_deskripsi(gk, nm, ket_bersih)
            sinkronkan_pin_dan_tpl_co(auto_fill=False)
            if hasattr(self.app, "tampilkan_toast_kecil"):
                self.app.tampilkan_toast_kecil("Field & template tersimpan (tanpa hardcode KDTK)!", 2400, "success")

        def aksi_hapus_tpl_co():
            nm = state.get("masalah", "")
            if not nm:
                return
            gk = picker["get_grup_key"]()
            save_template_deskripsi(gk, nm, "")
            sinkronkan_pin_dan_tpl_co(auto_fill=False)
            if hasattr(self.app, "tampilkan_toast_kecil"):
                self.app.tampilkan_toast_kecil(f"Template '{nm}' dihapus", 1800, "info")

        def aksi_muat_field_co():
            saved = load_co_baru_fields()
            if not saved:
                return
            kode_s = str(saved.get("kode_toko") or "").strip().upper()
            kdcab_s = str(saved.get("kdcab_asal") or "").strip().upper()
            nama_s = str(saved.get("nama_toko") or "").strip()
            mode_s = str(saved.get("mode_pilihan") or "CO_CABANG")
            masalah_s = str(saved.get("masalah") or "").strip()
            desk_s = str(saved.get("deskripsi") or "").strip()

            ent_kode_toko.delete(0, "end")
            if kode_s:
                ent_kode_toko.insert(0, kode_s)
            if kdcab_s:
                terapkan_cabang_asal(kdcab_s, nama_toko_in=nama_s, kode_toko_in=kode_s)
                lbl_asal = f"{kdcab_s} - {nama_cabang_dari_kode(kdcab_s)}" if nama_cabang_dari_kode(kdcab_s) else kdcab_s
                if lbl_asal in opsi_cabang_manual:
                    var_cabang_manual.set(lbl_asal)
                if kode_s:
                    lbl_info_toko.configure(text=f"✓ {kode_s} - {nama_s} ({lbl_asal})", text_color=theme.T["SUCCESS_TEXT"])

            if mode_s in ("CO_CABANG", "CO_HO_SD4", "CO_HO_SD7"):
                pilih_tujuan_co_baru(mode_s)

            if masalah_s:
                state["masalah"] = masalah_s
                state["masalah_item"] = None
                picker["tandai_tombol_freq"](masalah_s)
            if desk_s:
                set_ket_otomatis_co(format_teks_dengan_kdtk_co(desk_s))
            perbarui_ringkasan(fokus_ket=False)
            if hasattr(self.app, "tampilkan_toast_kecil"):
                self.app.tampilkan_toast_kecil("Field tersimpan dimuat kembali", 1800, "info")

        def aksi_muat_tpl_co():
            nm = state.get("masalah", "")
            gk = picker["get_grup_key"]()
            tpl_ada = get_template_deskripsi(gk, nm)
            if tpl_ada:
                set_ket_otomatis_co(format_teks_dengan_kdtk_co(tpl_ada))
                txt_ket.focus_set()

        btn_pin_co.configure(command=aksi_pin_co)
        btn_isi_kdtk_co.configure(command=aksi_toggle_kdtk_co)
        btn_simpan_field_co.configure(command=aksi_simpan_field_co)
        btn_hapus_tpl_co.configure(command=aksi_hapus_tpl_co)
        btn_muat_field_co.configure(command=aksi_muat_field_co)
        btn_muat_tpl_co.configure(command=aksi_muat_tpl_co)
        render_tombol_kdtk_co()

        btn_kirim.configure(command=aksi_kirim_co_baru)
        win.bind("<Escape>", lambda _e: win.destroy() if win.winfo_exists() else None)
        win.bind("<Control-Return>", lambda _e: aksi_kirim_co_baru())
        pilih_tujuan_co_baru("CO_CABANG")

    # =========================================================================
    # 🌐 ENGINE HTTP BUAT RELASI KOMPLAIN & PARALEL CO (PRIMEFACES / JSF)
    # =========================================================================
    def _dapatkan_daftar_server_aksi(self, data_tiket=None):
        """Kembalikan daftar kandidat server [(base_url, app_name, label, status)] dengan prioritas WHITELIST tercepat."""
        detail_url = data_tiket.get("detail_url") if isinstance(data_tiket, dict) else None
        tab_id = data_tiket.get("tab_id", 10) if isinstance(data_tiket, dict) else 10
        ref_url = (
            detail_url
            or self.app.config_data.get(f"tab{tab_id}")
            or self.app.config_data.get("tab10")
            or self.app.config_data.get("tab1", "")
        )
        if hasattr(self.app, "pilih_daftar_server_aksi"):
            daftar = self.app.pilih_daftar_server_aksi(preferred_url=ref_url)
            if daftar:
                return daftar
        parsed = urlparse(ref_url)
        base_url = f"{parsed.scheme}://{parsed.netloc}" if parsed.scheme and parsed.netloc else ""
        parts = [p for p in parsed.path.split("/") if p]
        app_name = parts[0] if parts else "coweb1"
        if not base_url:
            return []
        return [(base_url, app_name, f"{parsed.netloc}/{app_name}", "NORMAL")]

    def _dapatkan_base_dan_app(self, data_tiket):
        daftar = self._dapatkan_daftar_server_aksi(data_tiket)
        if not daftar:
            return "", "coweb1"
        b_u, a_n, _lbl, _st = daftar[0]
        return b_u, a_n

    def _buat_session_baru(self, base_url, app_name):
        sess = requests.Session()
        try:
            from requests.adapters import HTTPAdapter
            adapter = HTTPAdapter(pool_connections=4, pool_maxsize=4)
            sess.mount("http://", adapter)
            sess.mount("https://", adapter)
        except Exception:
            pass
        sess.headers.update({
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36"
        })
        res_login = self.app._lakukan_login_http(sess, base_url, app_name)
        if "login" in res_login.url.lower() and "Password ESS" in res_login.text:
            raise Exception("Gagal login sesi khusus untuk Komplain Online.")
        return sess

    def _akuisisi_session_relasi(self, base_url, app_name):
        """Pinjam sesi HTTP hangat dari pool per-server agar tidak perlu login ulang pada setiap aksi."""
        pools = getattr(self.app, "_relasi_session_pools", None)
        if not isinstance(pools, dict):
            pools = {}
            self.app._relasi_session_pools = pools
        key = (str(base_url or "").rstrip("/").lower(), str(app_name or "").strip("/").lower())
        q_pool = pools.get(key)
        if q_pool is None:
            q_pool = queue.Queue(maxsize=3)
            pools[key] = q_pool
        try:
            sess = q_pool.get_nowait()
            return key, sess
        except queue.Empty:
            return key, self._buat_session_baru(base_url, app_name)

    def _lepas_session_relasi(self, pool_key, sess):
        """Kembalikan sesi HTTP ke pool agar bisa dipakai ulang secara instan oleh aksi berikutnya."""
        if pool_key is None or sess is None:
            return
        pools = getattr(self.app, "_relasi_session_pools", None)
        if not isinstance(pools, dict):
            return
        q_pool = pools.get(pool_key)
        if q_pool is not None:
            try:
                q_pool.put_nowait(sess)
            except queue.Full:
                pass

    def _ekstrak_pf_ab(self, teks_sumber):
        teks = teks_sumber or ""
        def ambil(kunci):
            m = re.search(rf'(?<![A-Za-z0-9_]){kunci}\s*:\s*["\']([^"\']+)["\']', teks)
            return m.group(1) if m else None
        return {
            "source": ambil("s"),
            "form": ambil("f"),
            "render": ambil("u"),
            "execute": ambil("p"),
        }

    def _ekstrak_remote_command_cfg(self, html_text, fn_name):
        if not html_text or not fn_name:
            return {}
        m = re.search(
            rf'{re.escape(fn_name)}\s*=\s*function\s*\([^)]*\)\s*\{{(.*?)\}}\s*;',
            html_text,
            re.DOTALL
        )
        if not m:
            return {}
        return self._ekstrak_pf_ab(m.group(1))

    def _ekstrak_open_dialog_info(self, xml_text):
        if not xml_text:
            return None
        teks = xml_text.replace("\\/", "/")
        m_block = re.search(
            r'(?:(?:PrimeFaces|pf)(?:\.dialog\.DialogHandler)?\.)?openDialog\s*\((.*?)\)\s*;?',
            teks,
            re.DOTALL
        )
        sumber = m_block.group(1) if m_block else teks
        m_url = re.search(r'url\s*:\s*["\']([^"\']+)["\']', sumber)
        url_dlg = html_lib.unescape(m_url.group(1)) if m_url else None
        m_cid = (
            re.search(r'pfdlgcid\s*:\s*["\']([^"\']+)["\']', sumber)
            or re.search(r'pfdlgcid\s*:\s*["\']([^"\']+)["\']', teks)
        )
        pfdlgcid = m_cid.group(1) if m_cid else None
        if not pfdlgcid and url_dlg:
            m_u = re.search(r'pfdlgcid=([^&"\']+)', url_dlg)
            if m_u:
                pfdlgcid = m_u.group(1)
        m_src = (
            re.search(r'sourceComponentId\s*:\s*["\']([^"\']+)["\']', sumber)
            or re.search(r'sourceComponentId\s*:\s*["\']([^"\']+)["\']', teks)
        )
        source_comp = m_src.group(1) if m_src else None
        if not url_dlg:
            return None
        return {"url": url_dlg, "pfdlgcid": pfdlgcid, "sourceComponentId": source_comp}

    def _ekstrak_dialog_return_cfg(self, html_text, source_comp):
        if not html_text:
            return {}
        pola = r'["\']?dialogReturn["\']?\s*:\s*function[^{]*\{.*?(?:PrimeFaces|pf)\.ab\s*\(\s*\{(.*?)\}'
        kandidat = []
        for m in re.finditer(pola, html_text, re.DOTALL):
            blok = m.group(1)
            cfg = self._ekstrak_pf_ab(blok)
            if cfg.get("source") or cfg.get("render") or cfg.get("execute"):
                kandidat.append((blok, cfg))
                if source_comp and (source_comp == cfg.get("source") or source_comp in blok):
                    return cfg
        return kandidat[0][1] if kandidat else {}

    def _ekstrak_close_dialog_pfdlgcid(self, xml_text):
        if not xml_text:
            return None
        m = re.search(r'closeDialog\s*\([^)]*pfdlgcid\s*:\s*["\']([^"\']+)["\']', xml_text, re.DOTALL | re.IGNORECASE)
        return m.group(1) if m else None

    def _ekstrak_pesan_dialog_xml(self, xml_text, dialog_id):
        if not xml_text or not dialog_id:
            return ""
        m = re.search(
            rf'<update\s+id=["\'][^"\']*{re.escape(dialog_id)}[^"\']*["\']><!\[CDATA\[(.*?)\]\]></update>',
            xml_text,
            re.DOTALL | re.IGNORECASE
        )
        if not m:
            return ""
        soup = BeautifulSoup(m.group(1), "lxml")
        konten = soup.find("div", class_="ui-dialog-content") or soup
        for btn in konten.find_all(["button", "script"]):
            btn.decompose()
        return re.sub(r"\s+", " ", konten.get_text(separator=" ", strip=True)).strip()

    def _buka_halaman_buat_komplain_baru(self, sess, base_url, app_name, data_tiket, debug_trace):
        """Buka langsung menu Buat Komplain (new_complaint.xhtml) untuk PARALEL CO ke cabang."""
        url_new = f"{base_url}/{app_name}/complaint/new_complaint.xhtml"
        res_new = sess.get(url_new, timeout=self._http_timeout(20))
        if "login" in res_new.url.lower() or "Password ESS" in res_new.text:
            self.app._lakukan_login_http(sess, base_url, app_name)
            res_new = sess.get(url_new, timeout=self._http_timeout(20))
        if "login" in res_new.url.lower():
            raise Exception("Sesi terputus saat membuka halaman Buat Komplain.")

        html_new = res_new.text
        debug_trace["url_relasi_page"] = res_new.url
        if "complaintType" not in html_new and "locationType" not in html_new:
            raise Exception("Halaman Buat Komplain (new_complaint.xhtml) tidak termuat sempurna.")

        kdcab, cabang_nama = resolve_target_dari_data_tiket(
            data_tiket, fallback_nama=self._ekstrak_cabang_fallback(data_tiket),
            mode_paralel=True, app=self.app
        )
        debug_trace["cabang_asal"] = cabang_nama
        debug_trace["kdcab_target"] = kdcab
        return res_new.url, html_new, cabang_nama

    def _buka_halaman_buat_relasi(self, sess, base_url, app_name, no_komplain, data_tiket, debug_trace):
        """Buka detail tiket INPROGRESS lalu klik '+ Buat Relasi Komplain' hingga masuk new_pending_complaint.xhtml."""
        url_inprog = f"{base_url}/{app_name}/complaint/info_complaint_inbound.xhtml?destination=0&status=2"
        res_list = sess.get(url_inprog, timeout=self._http_timeout(20))
        if "login" in res_list.url.lower() or "Password ESS" in res_list.text:
            self.app._lakukan_login_http(sess, base_url, app_name)
            res_list = sess.get(url_inprog, timeout=self._http_timeout(20))

        soup_list = BeautifulSoup(res_list.text, "lxml")
        vs_list = self.app.extract_viewstate(res_list.text)
        tag_a = soup_list.find("a", string=re.compile(re.escape(str(no_komplain)), re.IGNORECASE))
        if not tag_a:
            for a in soup_list.find_all("a"):
                if str(no_komplain).strip() in a.get_text(strip=True):
                    tag_a = a
                    break

        url_detail_aktif = None
        html_detail = None

        if tag_a and tag_a.get("id"):
            id_link = tag_a.get("id")
            form_id = id_link.split(":")[0] if ":" in id_link else "form"
            payload_klik = {
                "javax.faces.partial.ajax": "true",
                "javax.faces.source": id_link,
                "javax.faces.partial.execute": "@all",
                "javax.faces.partial.render": "@all",
                form_id: form_id,
                id_link: id_link,
                "javax.faces.ViewState": vs_list,
            }
            headers_ajax = {
                "Faces-Request": "partial/ajax",
                "X-Requested-With": "XMLHttpRequest",
                "Referer": url_inprog,
            }
            res_post = sess.post(url_inprog, data=payload_klik, headers=headers_ajax, timeout=self._http_timeout(20))
            m_redir = re.search(r'<redirect\s+url=["\']([^"\']+)["\']', res_post.text, re.IGNORECASE)
            if m_redir:
                url_det = html_lib.unescape(m_redir.group(1))
                if not url_det.startswith("http"):
                    url_det = urljoin(base_url + "/", url_det.lstrip("/"))
                res_det = sess.get(url_det, timeout=self._http_timeout(20))
                url_detail_aktif = res_det.url
                html_detail = res_det.text

        if not html_detail:
            detail_url = data_tiket.get("detail_url") if isinstance(data_tiket, dict) else None
            if detail_url and "detail_complaint" in detail_url:
                url_try = re.sub(r'status=1\b', 'status=2', detail_url)
                if hasattr(self.app, "ganti_server_url"):
                    url_try = self.app.ganti_server_url(url_try, base_url, app_name)
                res_det = sess.get(url_try, timeout=self._http_timeout(20))
                url_detail_aktif = res_det.url
                html_detail = res_det.text

        if not html_detail:
            raise Exception(f"Tiket {no_komplain} tidak ditemukan pada halaman detail INPROGRESS.")

        debug_trace["url_detail_aktif"] = url_detail_aktif
        soup_det = BeautifulSoup(html_detail, "lxml")

        # Ekstrak Cabang Asal (mis. KLATEN) dari detail_complaint.xhtml
        cabang_asal = ""
        for td in soup_det.find_all(["td", "label", "span"]):
            if _norm_text(td.get_text()) == "cabang asal":
                tr = td.find_parent("tr")
                if tr:
                    next_tr = tr.find_next_sibling("tr")
                    tds = tr.find_all("td")
                    if len(tds) >= 2 and _norm_text(tds[-1].get_text()) != "cabang asal":
                        cabang_asal = tds[-1].get_text(strip=True)
                    elif next_tr:
                        cabang_asal = next_tr.get_text(strip=True)
                break
        if not cabang_asal:
            m_cab = re.search(r'Cabang\s*Asal\s*</[^>]+>\s*(?:<[^>]+>\s*)*([A-Za-z0-9 ._-]{2,40})', html_detail, re.IGNORECASE)
            if m_cab:
                cabang_asal = m_cab.group(1).strip()
        debug_trace["cabang_asal"] = cabang_asal

        # Cari tombol '+ Buat Relasi Komplain'
        btn_relasi = None
        for btn in soup_det.find_all(["button", "input", "a"]):
            teks = (btn.get_text(separator=" ", strip=True) or btn.get("value", "") or "").lower()
            onclick = (btn.get("onclick", "") or "").lower()
            if "buat relasi" in teks or "processpending" in onclick:
                btn_relasi = btn
                break

        if not btn_relasi:
            raise Exception("Tombol '+ Buat Relasi Komplain' tidak ditemukan pada halaman detail tiket.")

        onclick_btn = btn_relasi.get("onclick", "") or ""
        btn_id = btn_relasi.get("id") or btn_relasi.get("name")
        form_parent = btn_relasi.find_parent("form")
        form_btn = (form_parent.get("id") or form_parent.get("name")) if form_parent else (btn_id.split(":")[0] if btn_id and ":" in btn_id else "j_idt217")

        rc_cfg = {}
        m_fn = re.search(r'(process\w+)\s*\(', onclick_btn)
        if m_fn:
            rc_cfg = self._ekstrak_remote_command_cfg(html_detail, m_fn.group(1))
        btn_cfg = self._ekstrak_pf_ab(onclick_btn)
        if not btn_cfg.get("source"):
            btn_cfg["source"] = btn_id

        vs_det = self.app.extract_viewstate(html_detail)
        headers_ajax = {
            "Faces-Request": "partial/ajax",
            "X-Requested-With": "XMLHttpRequest",
            "Accept": "application/xml, text/xml, */*; q=0.01",
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
            "Referer": url_detail_aktif,
        }

        langkah_klik = []
        if rc_cfg.get("source"):
            langkah_klik.append(("rc_pending", rc_cfg))
        if btn_cfg.get("source") and btn_cfg.get("source") != rc_cfg.get("source"):
            langkah_klik.append(("btn_relasi", btn_cfg))

        url_pending_page = None
        vs_curr = vs_det
        for tag_k, cfg_k in langkah_klik:
            src_k = cfg_k["source"]
            frm_k = cfg_k.get("form") or (src_k.split(":")[0] if ":" in src_k else form_btn)
            payload_k = {
                "javax.faces.partial.ajax": "true",
                "javax.faces.source": src_k,
                "javax.faces.partial.execute": cfg_k.get("execute") or "@all",
                src_k: src_k,
                frm_k: frm_k,
                "javax.faces.ViewState": vs_curr,
            }
            if cfg_k.get("render"):
                payload_k["javax.faces.partial.render"] = cfg_k["render"]
            res_k = sess.post(url_detail_aktif, data=payload_k, headers=headers_ajax, timeout=self._http_timeout(20))
            debug_trace[f"res_open_relasi_{tag_k}"] = res_k.text
            vs_curr = self.app.extract_viewstate(res_k.text) or vs_curr
            m_red = re.search(r'<redirect\s+url=["\']([^"\']+)["\']', res_k.text, re.IGNORECASE)
            if m_red:
                url_pending_page = html_lib.unescape(m_red.group(1))
                break

        if not url_pending_page:
            url_pending_page = f"/{app_name}/complaint/new_pending_complaint.xhtml"

        if not url_pending_page.startswith("http"):
            url_pending_page = urljoin(base_url + "/", url_pending_page.lstrip("/"))

        res_rel = sess.get(url_pending_page, timeout=self._http_timeout(20))
        if "login" in res_rel.url.lower():
            raise Exception("Sesi terputus saat membuka halaman Buat Relasi Komplain.")

        html_rel = res_rel.text
        debug_trace["url_relasi_page"] = res_rel.url
        if "complaintType" not in html_rel and "locationType" not in html_rel:
            raise Exception("Halaman Buat Relasi Komplain (new_pending_complaint.xhtml) tidak termuat sempurna.")

        return res_rel.url, html_rel, cabang_asal

    def _set_jenis_dan_tujuan(self, sess, url_relasi, html_rel, tujuan, cabang_asal, data_tiket, debug_trace, mode_paralel=False):
        """Set Jenis Komplain = Toko Indomaret, Tujuan Komplain = Branch/HO, dan pastikan Lokasi ke* terisi."""
        soup = BeautifulSoup(html_rel, "lxml")
        vs_page = self.app.extract_viewstate(html_rel)
        headers_ajax = {
            "Faces-Request": "partial/ajax",
            "X-Requested-With": "XMLHttpRequest",
            "Accept": "application/xml, text/xml, */*; q=0.01",
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
            "Referer": url_relasi,
        }

        # Cari nilai option 'Toko Indomaret' (default '1')
        val_jenis = "1"
        render_jenis = "formId:complaintType formId:problemTxt formId:problemCatNameTxt formId:detailComplaintPanel"
        sel_jenis = soup.find("select", id="formId:complaintType_input")
        if sel_jenis:
            cfg_j = self._ekstrak_pf_ab(sel_jenis.get("onchange", ""))
            if cfg_j.get("render"):
                render_jenis = cfg_j["render"]
            for opt in sel_jenis.find_all("option"):
                if "toko indomaret" in opt.get_text(strip=True).lower():
                    val_jenis = opt.get("value", "1")
                    break

        # Cari nilai option 'HO' (default '1') atau 'Branch' (default '2')
        val_tujuan = "1" if tujuan == "HO" else "2"
        render_tujuan = "formId:locationTxt formId:problemTxt formId:problemCatNameTxt formId:detailComplaintPanel"
        sel_tujuan = soup.find("select", id="formId:locationType_input")
        if sel_tujuan:
            cfg_t = self._ekstrak_pf_ab(sel_tujuan.get("onchange", ""))
            if cfg_t.get("render"):
                render_tujuan = cfg_t["render"]
            target_lbl = "ho" if tujuan == "HO" else "branch"
            for opt in sel_tujuan.find_all("option"):
                if opt.get_text(strip=True).lower() == target_lbl:
                    val_tujuan = opt.get("value", val_tujuan)
                    break

        # Cari nilai Lokasi Asal (default '39598')
        val_loc_name = ""
        sel_loc_name = soup.find("select", id="formId:locationName_input")
        if sel_loc_name:
            opt_sel = sel_loc_name.find("option", selected=True) or sel_loc_name.find("option")
            if opt_sel:
                val_loc_name = opt_sel.get("value", "")

        # 1. AJAX valueChange: Jenis Komplain = Toko Indomaret
        payload_jenis = {
            "javax.faces.partial.ajax": "true",
            "javax.faces.source": "formId:complaintType",
            "javax.faces.partial.execute": "formId:complaintType",
            "javax.faces.partial.render": render_jenis,
            "javax.faces.behavior.event": "valueChange",
            "javax.faces.partial.event": "valueChange",
            "formId:complaintType_input": val_jenis,
            "formId": "formId",
            "javax.faces.ViewState": vs_page,
        }
        if val_loc_name:
            payload_jenis["formId:locationName_input"] = val_loc_name
        res_jenis = sess.post(url_relasi, data=payload_jenis, headers=headers_ajax, timeout=self._http_timeout(20))
        debug_trace["res_set_jenis"] = res_jenis.text
        vs_page = self.app.extract_viewstate(res_jenis.text) or vs_page

        # 2. AJAX valueChange: Tujuan Komplain = HO / Branch
        payload_tujuan = {
            "javax.faces.partial.ajax": "true",
            "javax.faces.source": "formId:locationType",
            "javax.faces.partial.execute": "formId:locationType",
            "javax.faces.partial.render": render_tujuan,
            "javax.faces.behavior.event": "valueChange",
            "javax.faces.partial.event": "valueChange",
            "formId:complaintType_input": val_jenis,
            "formId:locationType_input": val_tujuan,
            "formId": "formId",
            "javax.faces.ViewState": vs_page,
        }
        if val_loc_name:
            payload_tujuan["formId:locationName_input"] = val_loc_name
        res_tujuan = sess.post(url_relasi, data=payload_tujuan, headers=headers_ajax, timeout=self._http_timeout(20))
        debug_trace["res_set_tujuan"] = res_tujuan.text
        vs_page = self.app.extract_viewstate(res_tujuan.text) or vs_page

        # Cek apakah formId:locationTxt otomatis terisi oleh server setelah memilih Tujuan Komplain
        lokasi_terisi = ""
        m_loc_val = re.search(r'id=["\']formId:locationTxt["\'][^>]*value=["\']([^"\']*)["\']', res_tujuan.text, re.IGNORECASE)
        if m_loc_val:
            lokasi_terisi = html_lib.unescape(m_loc_val.group(1)).strip()
        debug_trace["lokasi_auto_terisi"] = lokasi_terisi

        # Ekstrak ID tombol search Lokasi & Masalah terbaru
        html_terbaru = res_tujuan.text + "\n" + html_rel
        soup_panel = BeautifulSoup(res_tujuan.text, "lxml")

        def cari_btn_search_panel(panel_id, default_id):
            pnl = soup_panel.find(id=panel_id) or soup.find(id=panel_id)
            if pnl:
                for b in pnl.find_all("button"):
                    if b.find("span", class_=re.compile("ui-icon-search")):
                        return b.get("id") or default_id
            return default_id

        default_loc_btn = "formId:j_idt59" if mode_paralel else "formId:j_idt64"
        default_prob_btn = "formId:j_idt65" if mode_paralel else "formId:j_idt68"
        btn_loc_search = cari_btn_search_panel("formId:locationPanel", default_loc_btn)
        btn_prob_search = cari_btn_search_panel("formId:problemPanel", default_prob_btn)

        # 3. Tentukan cabang target (hormati override manual/kustom) lalu pastikan Lokasi ke* sesuai target
        fallback_nm = cabang_asal or self._ekstrak_cabang_fallback(data_tiket)
        kdcab_target, nama_cabang_target = resolve_target_dari_data_tiket(
            data_tiket, fallback_nama=fallback_nm, mode_paralel=mode_paralel, app=self.app
        )
        if not nama_cabang_target:
            nama_cabang_target = fallback_nm
        is_manual_ovr = bool(isinstance(data_tiket, dict) and data_tiket.get("cabang_manual_override"))
        debug_trace["kdcab_target_resolved"] = kdcab_target
        debug_trace["nama_cabang_target_resolved"] = nama_cabang_target
        debug_trace["cabang_manual_override"] = is_manual_ovr

        def _lokasi_cocok_target(loc_val, kd_t, nm_t):
            loc_a = _norm_alnum(loc_val)
            if not loc_a:
                return False
            if kd_t and re.search(rf"\b{re.escape(kd_t.lower())}\b", loc_a):
                return True
            nm_a = _norm_alnum(nm_t)
            if nm_a and (nm_a == loc_a or nm_a in loc_a):
                return True
            if nm_a == "yogya" and "yogyakarta" in loc_a:
                return True
            return False

        def _btn_loc_disabled():
            pnl = soup_panel.find(id="formId:locationPanel") or soup.find(id="formId:locationPanel")
            if pnl:
                for b in pnl.find_all("button"):
                    if b.find("span", class_=re.compile("ui-icon-search")):
                        cls_b = " ".join(b.get("class") or []).lower()
                        return b.has_attr("disabled") or ("ui-state-disabled" in cls_b)
            return False

        perlu_pilih_lokasi = (not lokasi_terisi)
        if lokasi_terisi and tujuan == "CABANG" and is_manual_ovr and not _lokasi_cocok_target(lokasi_terisi, kdcab_target, nama_cabang_target):
            if _btn_loc_disabled():
                tuj_disp = f"{kdcab_target} - {nama_cabang_target}" if (kdcab_target and nama_cabang_target) else (kdcab_target or nama_cabang_target)
                raise Exception(
                    f"Lokasi tujuan pada mode Relasi dikunci server ke '{lokasi_terisi}' sehingga tidak bisa dialihkan ke '{tuj_disp}'.\n"
                    f"Gunakan mode PARALEL CO CABANG untuk mengirim ke cabang tersebut."
                )
            perlu_pilih_lokasi = True

        res_loc_ret = ""
        if perlu_pilih_lokasi:
            target_loc_text = "Kantor Pusat Indomaret" if tujuan == "HO" else nama_cabang_target
            vs_page, lokasi_terisi, res_loc_ret = self._pilih_lokasi_di_dialog(
                sess, url_relasi, html_terbaru, btn_loc_search, vs_page,
                target_loc_text, kdcab_target if tujuan != "HO" else "", debug_trace
            )
            debug_trace["lokasi_terpilih_dialog"] = lokasi_terisi
            if res_loc_ret:
                html_terbaru = res_loc_ret + "\n" + html_terbaru
                soup_loc = BeautifulSoup(res_loc_ret, "lxml")
                pnl_prob = soup_loc.find(id="formId:problemPanel")
                if pnl_prob:
                    for b in pnl_prob.find_all("button"):
                        if b.find("span", class_=re.compile("ui-icon-search")):
                            btn_prob_search = b.get("id") or btn_prob_search
                            break

        return {
            "vs_page": vs_page,
            "val_jenis": val_jenis,
            "val_tujuan": val_tujuan,
            "val_loc_name": val_loc_name,
            "btn_prob_search": btn_prob_search,
            "html_terbaru": html_terbaru,
            "lokasi_terisi": lokasi_terisi,
            "mode_paralel": bool(mode_paralel),
            "kode_toko": str(data_tiket.get("kode_toko") or "").strip().upper(),
        }

    def _ekstrak_cabang_fallback(self, data_tiket):
        lok_asli = str(data_tiket.get("lokasi_asli") or "").strip()
        if "-" in lok_asli:
            return lok_asli.split("-")[-1].strip()
        return ""

    def _parse_datatable_dialog(self, html_dlg):
        """Parse form, DataTable, kolom header + filter inputs, baris data, dan paginator di dialog PrimeFaces."""
        soup = BeautifulSoup(html_dlg, "lxml")
        vs_dlg = self.app.extract_viewstate(html_dlg)
        form_tag = soup.find("form")
        form_id = (form_tag.get("id") or form_tag.get("name")) if form_tag else "form"
        form_action = form_tag.get("action") if form_tag else None

        dt_div = soup.find("div", class_=re.compile(r"\bui-datatable\b"))
        dt_id = dt_div.get("id") if dt_div else None

        col_idx = {}
        filter_inputs = {}
        ths = (dt_div.find_all("th") if dt_div else soup.find_all("th")) or []
        for idx, th in enumerate(ths):
            lbl = _norm_text(th.get_text(" ", strip=True))
            inp = th.find("input")
            inp_name = inp.get("name") if inp else None
            if inp_name and not dt_id and ":" in inp_name:
                dt_id = ":".join(inp_name.split(":")[:-2])

            if "kategori" in lbl:
                col_idx["kategori"] = idx
                if inp_name:
                    filter_inputs["kategori"] = inp_name
            elif "deskripsi" in lbl:
                col_idx["deskripsi"] = idx
                if inp_name:
                    filter_inputs["deskripsi"] = inp_name
            elif "pelaksana" in lbl:
                col_idx["pelaksana"] = idx
                if inp_name:
                    filter_inputs["pelaksana"] = inp_name
            elif "masalah" in lbl and "pilih" not in lbl:
                col_idx["masalah"] = idx
                if inp_name:
                    filter_inputs["masalah"] = inp_name
            elif "kode" in lbl or "code" in lbl:
                if "kode" not in col_idx:
                    col_idx["kode"] = idx
                if inp_name and "kode" not in filter_inputs:
                    filter_inputs["kode"] = inp_name
            elif "nama" in lbl or "lokasi" in lbl or "cabang" in lbl or "branch" in lbl:
                if "lokasi" not in col_idx:
                    col_idx["lokasi"] = idx
                if inp_name and "lokasi" not in filter_inputs:
                    filter_inputs["lokasi"] = inp_name

            if inp_name:
                filter_inputs.setdefault("__all__", []).append(inp_name)

        rpp_dd = None
        for sel in soup.find_all("select"):
            sname = sel.get("name") or sel.get("id") or ""
            if "rppdd" in sname.lower():
                rpp_dd = sname
                break

        return {
            "soup": soup,
            "vs": vs_dlg,
            "form_id": form_id,
            "form_action": form_action,
            "dt_id": dt_id,
            "col_idx": col_idx,
            "filter_inputs": filter_inputs,
            "rpp_dd": rpp_dd,
        }

    def _ekstrak_baris_tabel(self, html_or_cdata, col_idx):
        """Ekstrak daftar baris {kategori, masalah, deskripsi, pelaksana, kode, lokasi, all_text, btn_id} dari HTML/CDATA."""
        teks_parse = html_or_cdata or ""
        if "<partial-response" in teks_parse:
            blocks = re.findall(r'<!\[CDATA\[(.*?)\]\]>', teks_parse, re.DOTALL)
            teks_parse = "\n".join(b for b in blocks if "<tr" in b or "<td" in b)
        if teks_parse and "<tr" in teks_parse.lower() and "<table" not in teks_parse.lower():
            teks_parse = f"<table><tbody>{teks_parse}</tbody></table>"
        soup = BeautifulSoup(teks_parse, "lxml")

        rows = []
        tr_list = soup.find_all("tr", role="row")
        if not tr_list:
            tbody = soup.find("tbody", class_=re.compile("ui-datatable-data")) or soup.find("tbody")
            if tbody:
                tr_list = tbody.find_all("tr")

        for tr in tr_list:
            tds = tr.find_all("td")
            if not tds:
                continue
            full_text = _norm_text(tr.get_text(" ", strip=True))
            if "no records found" in full_text or "tidak ada data" in full_text:
                continue

            btn_pilih = None
            for b in tr.find_all(["button", "a", "input"]):
                t_b = _norm_text(b.get_text(" ", strip=True) or b.get("value", ""))
                if "pilih" in t_b or "select" in t_b or b.get("id"):
                    btn_pilih = b
                    if "pilih" in t_b:
                        break
            if not btn_pilih:
                continue

            btn_id = btn_pilih.get("id") or btn_pilih.get("name")
            onclick_b = btn_pilih.get("onclick", "") or ""
            cfg_b = self._ekstrak_pf_ab(onclick_b)
            if cfg_b.get("source"):
                btn_id = cfg_b["source"]

            def ambil_col(key, fallback_idx):
                i = col_idx.get(key, fallback_idx)
                if i is not None and 0 <= i < len(tds):
                    return re.sub(r"\s+", " ", tds[i].get_text(" ", strip=True)).strip()
                return ""

            rows.append({
                "kategori": ambil_col("kategori", 1 if len(tds) >= 5 else None),
                "masalah": ambil_col("masalah", 2 if len(tds) >= 5 else (1 if len(tds) >= 3 else 0)),
                "deskripsi": ambil_col("deskripsi", 3 if len(tds) >= 5 else None),
                "pelaksana": ambil_col("pelaksana", 4 if len(tds) >= 5 else None),
                "kode": ambil_col("kode", None),
                "lokasi": ambil_col("lokasi", 1 if len(tds) >= 2 else 0),
                "all_text": " ".join(td.get_text(" ", strip=True) for td in tds),
                "btn_id": btn_id,
                "btn_cfg": cfg_b,
            })

        total_records = None
        raw_txt = html_or_cdata or ""
        m_json = re.search(r'"totalRecords"\s*:\s*(\d+)', raw_txt, re.IGNORECASE)
        if m_json:
            try:
                total_records = int(m_json.group(1))
            except ValueError:
                pass
        if total_records is None:
            m_tot = re.search(r'\d+\s*-\s*\d+\s*(?:dari|of)\s*(\d+)', raw_txt, re.IGNORECASE)
            if m_tot:
                try:
                    total_records = int(m_tot.group(1))
                except ValueError:
                    pass
        return rows, total_records

    def _kirim_filter_datatable(self, sess, dlg_url_post, dlg_meta, vs_curr, filter_map):
        dt_id = dlg_meta.get("dt_id")
        form_id = dlg_meta.get("form_id") or "form"
        if not dt_id:
            return None, vs_curr

        payload = {
            "javax.faces.partial.ajax": "true",
            "javax.faces.source": dt_id,
            "javax.faces.partial.execute": dt_id,
            "javax.faces.partial.render": dt_id,
            "javax.faces.behavior.event": "filter",
            "javax.faces.partial.event": "filter",
            dt_id: dt_id,
            f"{dt_id}_filtering": "true",
            f"{dt_id}_encodeFeature": "true",
            form_id: form_id,
            "javax.faces.ViewState": vs_curr,
        }
        for inp_n in dlg_meta["filter_inputs"].get("__all__", []):
            payload[inp_n] = ""
        for k_field, val in filter_map.items():
            inp_name = dlg_meta["filter_inputs"].get(k_field)
            if inp_name:
                payload[inp_name] = val

        headers_dlg = {
            "Faces-Request": "partial/ajax",
            "X-Requested-With": "XMLHttpRequest",
            "Accept": "application/xml, text/xml, */*; q=0.01",
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
            "Referer": dlg_url_post,
        }
        res = sess.post(dlg_url_post, data=payload, headers=headers_dlg, timeout=self._http_timeout(20))
        vs_new = self.app.extract_viewstate(res.text) or vs_curr
        return res.text, vs_new

    def _kirim_page_datatable(self, sess, dlg_url_post, dlg_meta, vs_curr, first_idx, rows_per_page=10, filter_map=None):
        dt_id = dlg_meta.get("dt_id")
        form_id = dlg_meta.get("form_id") or "form"
        if not dt_id:
            return None, vs_curr

        payload = {
            "javax.faces.partial.ajax": "true",
            "javax.faces.source": dt_id,
            "javax.faces.partial.execute": dt_id,
            "javax.faces.partial.render": dt_id,
            "javax.faces.behavior.event": "page",
            "javax.faces.partial.event": "page",
            dt_id: dt_id,
            f"{dt_id}_pagination": "true",
            f"{dt_id}_first": str(first_idx),
            f"{dt_id}_rows": str(rows_per_page),
            f"{dt_id}_encodeFeature": "true",
            form_id: form_id,
            "javax.faces.ViewState": vs_curr,
        }
        if dlg_meta.get("rpp_dd"):
            payload[dlg_meta["rpp_dd"]] = str(rows_per_page)
        for inp_n in dlg_meta["filter_inputs"].get("__all__", []):
            payload[inp_n] = ""
        for k_field, val in (filter_map or {}).items():
            inp_name = dlg_meta["filter_inputs"].get(k_field)
            if inp_name:
                payload[inp_name] = val

        headers_dlg = {
            "Faces-Request": "partial/ajax",
            "X-Requested-With": "XMLHttpRequest",
            "Accept": "application/xml, text/xml, */*; q=0.01",
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
            "Referer": dlg_url_post,
        }
        res = sess.post(dlg_url_post, data=payload, headers=headers_dlg, timeout=self._http_timeout(20))
        vs_new = self.app.extract_viewstate(res.text) or vs_curr
        return res.text, vs_new

    def _klik_pilih_dan_dialog_return(self, sess, url_parent, html_parent, dlg_url_post, dlg_meta, dlg_info, btn_pilih_id, btn_cfg, vs_dlg, vs_parent, default_src_comp, default_render, debug_trace, tag_prefix):
        """Klik tombol 'Pilih' di dialog (retry hingga closeDialog) lalu kirim event dialogReturn ke halaman induk."""
        form_dlg = (btn_cfg or {}).get("form") or dlg_meta.get("form_id") or "form"
        headers_dlg = {
            "Faces-Request": "partial/ajax",
            "X-Requested-With": "XMLHttpRequest",
            "Accept": "application/xml, text/xml, */*; q=0.01",
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
            "Referer": dlg_url_post,
        }

        pfdlgcid_close = None
        vs_d = vs_dlg
        for coba in range(1, 4):
            payload_p = {
                "javax.faces.partial.ajax": "true",
                "javax.faces.source": btn_pilih_id,
                "javax.faces.partial.execute": (btn_cfg or {}).get("execute") or "@all",
                btn_pilih_id: btn_pilih_id,
                form_dlg: form_dlg,
                "javax.faces.ViewState": vs_d,
            }
            if (btn_cfg or {}).get("render"):
                payload_p["javax.faces.partial.render"] = btn_cfg["render"]

            res_p = sess.post(dlg_url_post, data=payload_p, headers=headers_dlg, timeout=self._http_timeout(20))
            debug_trace[f"res_{tag_prefix}_pilih_{coba}"] = res_p.text
            vs_d = self.app.extract_viewstate(res_p.text) or vs_d
            pfdlgcid_close = self._ekstrak_close_dialog_pfdlgcid(res_p.text)
            if pfdlgcid_close or "closedialog" in res_p.text.lower():
                break
            time.sleep(0.2)

        pfdlgcid_final = pfdlgcid_close or dlg_info.get("pfdlgcid")
        src_comp = dlg_info.get("sourceComponentId") or default_src_comp
        ret_cfg = self._ekstrak_dialog_return_cfg(html_parent, src_comp)
        src_send = ret_cfg.get("source") or src_comp
        render_send = ret_cfg.get("render") or default_render

        headers_parent = {
            "Faces-Request": "partial/ajax",
            "X-Requested-With": "XMLHttpRequest",
            "Accept": "application/xml, text/xml, */*; q=0.01",
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
            "Referer": url_parent,
        }
        payload_ret = {
            "javax.faces.partial.ajax": "true",
            "javax.faces.source": src_send,
            "javax.faces.partial.execute": ret_cfg.get("execute") or src_send,
            "javax.faces.partial.render": render_send,
            "javax.faces.behavior.event": "dialogReturn",
            "javax.faces.partial.event": "dialogReturn",
            f"{src_send}_pfdlgcid": pfdlgcid_final,
            "formId": "formId",
            "javax.faces.ViewState": vs_parent,
        }
        res_ret = sess.post(url_parent, data=payload_ret, headers=headers_parent, timeout=self._http_timeout(20))
        debug_trace[f"res_{tag_prefix}_dialogReturn"] = res_ret.text
        vs_parent_new = self.app.extract_viewstate(res_ret.text) or vs_parent
        return res_ret.text, vs_parent_new

    def _buka_dialog_dari_tombol(self, sess, url_relasi, btn_id, vs_page, debug_trace, tag_prefix):
        headers_ajax = {
            "Faces-Request": "partial/ajax",
            "X-Requested-With": "XMLHttpRequest",
            "Accept": "application/xml, text/xml, */*; q=0.01",
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
            "Referer": url_relasi,
        }
        payload_open = {
            "javax.faces.partial.ajax": "true",
            "javax.faces.source": btn_id,
            "javax.faces.partial.execute": btn_id,
            btn_id: btn_id,
            "formId": "formId",
            "javax.faces.ViewState": vs_page,
        }
        res_open = sess.post(url_relasi, data=payload_open, headers=headers_ajax, timeout=self._http_timeout(20))
        debug_trace[f"res_{tag_prefix}_open"] = res_open.text
        vs_parent_new = self.app.extract_viewstate(res_open.text) or vs_page

        dlg_info = self._ekstrak_open_dialog_info(res_open.text)
        if not dlg_info:
            raise Exception(f"Server tidak membuka dialog ({tag_prefix}).")

        dialog_url = urljoin(url_relasi, dlg_info["url"])
        if dlg_info.get("pfdlgcid") and "pfdlgcid=" not in dialog_url:
            sep = "&" if "?" in dialog_url else "?"
            dialog_url = f"{dialog_url}{sep}pfdlgcid={dlg_info['pfdlgcid']}"

        headers_html = {
            "Referer": url_relasi,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
        }
        res_dlg = None
        for _ in range(3):
            res_dlg = sess.get(dialog_url, headers=headers_html, timeout=self._http_timeout(20))
            if res_dlg.status_code == 200 and (res_dlg.text or "").strip():
                break
            time.sleep(0.4)

        if not res_dlg or not (res_dlg.text or "").strip():
            raise Exception(f"Halaman dialog {tag_prefix} kosong dari server.")

        dlg_meta = self._parse_datatable_dialog(res_dlg.text)
        dlg_url_post = urljoin(res_dlg.url or dialog_url, dlg_meta["form_action"]) if dlg_meta.get("form_action") else (res_dlg.url or dialog_url)
        if dlg_info.get("pfdlgcid") and "pfdlgcid=" not in dlg_url_post:
            sep = "&" if "?" in dlg_url_post else "?"
            dlg_url_post = f"{dlg_url_post}{sep}pfdlgcid={dlg_info['pfdlgcid']}"

        return dlg_info, dlg_meta, dlg_url_post, res_dlg.text, vs_parent_new

    def _pilih_lokasi_di_dialog(self, sess, url_relasi, html_parent, btn_loc_search, vs_page, target_loc_text, kdcab_target, debug_trace):
        dlg_info, dlg_meta, dlg_url_post, html_dlg, vs_parent = self._buka_dialog_dari_tombol(
            sess, url_relasi, btn_loc_search, vs_page, debug_trace, "lokasi"
        )
        debug_trace["lokasi_dlg_meta"] = {
            "dt_id": dlg_meta.get("dt_id"),
            "col_idx": dlg_meta.get("col_idx"),
            "filter_inputs": dlg_meta.get("filter_inputs"),
        }
        vs_dlg = dlg_meta["vs"]
        kode_u = normalisasi_kode_cabang(kdcab_target)
        target_alnum = _norm_alnum(target_loc_text)

        def cocok_lokasi(rows_list):
            if not rows_list:
                return None
            # 1. Prioritas tertinggi: kecocokan kode cabang eksak (mis. G311 vs G245, G089 vs G801)
            if kode_u:
                pola_kode = re.compile(rf"\b{re.escape(kode_u)}\b", re.IGNORECASE)
                for r in rows_list:
                    if pola_kode.search(r.get("kode", "")) or pola_kode.search(r.get("all_text", "")):
                        return r
            # 2. Exact match nama lokasi alfanumerik (mis. "pontianak 2" == "pontianak 2")
            if target_alnum:
                for r in rows_list:
                    if _norm_alnum(r.get("lokasi")) == target_alnum:
                        return r
                # 3. Substring match dengan perlindungan angka akhiran (agar "pontianak 2" tidak kena "pontianak")
                ada_angka_2 = target_alnum.endswith(" 2")
                kandidat = []
                for r in rows_list:
                    ra = _norm_alnum(r.get("all_text"))
                    if target_alnum in ra:
                        kandidat.append((2, r))
                    elif target_alnum == "yogya" and "yogyakarta" in ra:
                        kandidat.append((2, r))
                if kandidat:
                    for _, r in kandidat:
                        rl = _norm_alnum(r.get("lokasi"))
                        if ada_angka_2 and (" 2" in rl or rl.endswith("2")):
                            return r
                        if not ada_angka_2 and not rl.endswith(" 2"):
                            return r
                    return kandidat[0][1]
            return None

        chosen = None
        rows_now, tot_now = self._ekstrak_baris_tabel(html_dlg, dlg_meta["col_idx"])
        chosen = cocok_lokasi(rows_now)

        # Coba filter memakai kode cabang (jika kolom filter kode ada)
        if not chosen and kode_u and dlg_meta["filter_inputs"].get("kode"):
            res_fk, vs_dlg = self._kirim_filter_datatable(sess, dlg_url_post, dlg_meta, vs_dlg, {"kode": kode_u})
            rows_fk, _ = self._ekstrak_baris_tabel(res_fk or "", dlg_meta["col_idx"])
            chosen = cocok_lokasi(rows_fk)

        # Coba filter memakai nama cabang (jika kolom filter lokasi ada)
        if not chosen and target_loc_text and dlg_meta["filter_inputs"].get("lokasi"):
            res_fl, vs_dlg = self._kirim_filter_datatable(sess, dlg_url_post, dlg_meta, vs_dlg, {"lokasi": target_loc_text})
            rows_fl, tot_fl = self._ekstrak_baris_tabel(res_fl or "", dlg_meta["col_idx"])
            chosen = cocok_lokasi(rows_fl)
            if not chosen and target_loc_text.upper() == "YOGYA":
                res_fy, vs_dlg = self._kirim_filter_datatable(sess, dlg_url_post, dlg_meta, vs_dlg, {"lokasi": "YOGYAKARTA"})
                rows_fy, _ = self._ekstrak_baris_tabel(res_fy or "", dlg_meta["col_idx"])
                chosen = cocok_lokasi(rows_fy)
            if not chosen and tot_fl and rows_fl and tot_fl > len(rows_fl):
                rpp = max(1, len(rows_fl))
                for pg in range(1, min(6, (tot_fl + rpp - 1) // rpp)):
                    res_pg, vs_dlg = self._kirim_page_datatable(sess, dlg_url_post, dlg_meta, vs_dlg, pg * rpp, rows_per_page=rpp, filter_map={"lokasi": target_loc_text})
                    rows_pg, _ = self._ekstrak_baris_tabel(res_pg or "", dlg_meta["col_idx"])
                    chosen = cocok_lokasi(rows_pg)
                    if chosen:
                        break

        # Coba sapu semua halaman bila masih belum ketemu
        if not chosen and tot_now and rows_now and tot_now > len(rows_now):
            rpp = max(1, len(rows_now))
            for pg in range(1, min(10, (tot_now + rpp - 1) // rpp)):
                res_pg, vs_dlg = self._kirim_page_datatable(sess, dlg_url_post, dlg_meta, vs_dlg, pg * rpp, rows_per_page=rpp)
                rows_pg, _ = self._ekstrak_baris_tabel(res_pg or "", dlg_meta["col_idx"])
                chosen = cocok_lokasi(rows_pg)
                if chosen:
                    break

        if not chosen and rows_now and not kode_u and not target_loc_text:
            chosen = rows_now[0]

        if not chosen or not chosen.get("btn_id"):
            tujuan_str = f"{kode_u} {target_loc_text}".strip()
            raise Exception(f"Lokasi tujuan '{tujuan_str}' tidak ditemukan pada dialog Pilih Lokasi.")

        debug_trace["lokasi_row_chosen"] = {
            "kode": chosen.get("kode"),
            "lokasi": chosen.get("lokasi"),
            "btn_id": chosen.get("btn_id"),
        }

        res_ret, vs_parent_new = self._klik_pilih_dan_dialog_return(
            sess, url_relasi, html_parent, dlg_url_post, dlg_meta, dlg_info,
            chosen["btn_id"], chosen.get("btn_cfg"), vs_dlg, vs_parent,
            btn_loc_search,
            "formId:complaintType formId:locationTxt formId:problemTxt formId:problemCatNameTxt formId:detailComplaintPanel formId:storeCodeTxt",
            debug_trace, "lokasi"
        )
        m_loc = re.search(r'id=["\']formId:locationTxt["\'][^>]*value=["\']([^"\']*)["\']', res_ret, re.IGNORECASE)
        loc_val = html_lib.unescape(m_loc.group(1)).strip() if m_loc else (chosen.get("lokasi") or target_loc_text)
        return vs_parent_new, loc_val, res_ret

    def _ambil_daftar_masalah_server(self, no_komplain, data_tiket, tujuan, mode_paralel=False, pelaksana_target=None):
        """Ambil daftar masalah live dari dialog 'Pilih Masalah' (utamakan server WHITELIST + auto-failover)."""
        kandidat_srv = self._dapatkan_daftar_server_aksi(data_tiket)
        if not kandidat_srv:
            return [], "URL server komplain belum dikonfigurasi."
        max_coba = max(1, min(3, len(kandidat_srv)))
        err_last = ""
        for idx_srv in range(max_coba):
            base_url, app_name, host_lbl, srv_st = kandidat_srv[idx_srv]
            t_start = time.time()
            debug_trace = {
                "action": "fetch_lainnya", "tujuan": tujuan, "mode_paralel": mode_paralel,
                "pelaksana_target": pelaksana_target, "server_aktif": host_lbl, "server_status": srv_st,
            }
            pool_key_m = None
            sess = None
            try:
                pool_key_m, sess = self._akuisisi_session_relasi(base_url, app_name)
                if mode_paralel:
                    url_relasi, html_rel, cabang_asal = self._buka_halaman_buat_komplain_baru(
                        sess, base_url, app_name, data_tiket, debug_trace
                    )
                else:
                    url_relasi, html_rel, cabang_asal = self._buka_halaman_buat_relasi(
                        sess, base_url, app_name, no_komplain, data_tiket, debug_trace
                    )
                ctx = self._set_jenis_dan_tujuan(
                    sess, url_relasi, html_rel, tujuan, cabang_asal, data_tiket, debug_trace, mode_paralel=mode_paralel
                )
                dlg_info, dlg_meta, dlg_url_post, html_dlg, _ = self._buka_dialog_dari_tombol(
                    sess, url_relasi, ctx["btn_prob_search"], ctx["vs_page"], debug_trace, "masalah_list"
                )

                vs_dlg = dlg_meta["vs"]
                filter_aktif = {}
                if dlg_meta["filter_inputs"].get("pelaksana"):
                    pel_str = _filter_pelaksana_str(tujuan, pelaksana_target)
                    if pel_str:
                        filter_aktif = {"pelaksana": pel_str}
                if filter_aktif:
                    res_f, vs_dlg = self._kirim_filter_datatable(sess, dlg_url_post, dlg_meta, vs_dlg, filter_aktif)
                    rows_p1, total_rec = self._ekstrak_baris_tabel(res_f or html_dlg, dlg_meta["col_idx"])
                else:
                    rows_p1, total_rec = self._ekstrak_baris_tabel(html_dlg, dlg_meta["col_idx"])

                semua = []
                seen = set()

                def tambah_baris(lst):
                    for r in lst:
                        if not _pelaksana_cocok(r.get("pelaksana"), tujuan, pelaksana_target):
                            continue
                        k = (_norm_text(r.get("kategori")), _norm_text(r.get("masalah")), _norm_text(r.get("pelaksana")))
                        if r.get("masalah") and k not in seen:
                            seen.add(k)
                            semua.append({
                                "kategori": r.get("kategori", ""),
                                "masalah": r.get("masalah", ""),
                                "deskripsi": r.get("deskripsi", ""),
                                "pelaksana": r.get("pelaksana", ""),
                            })

                tambah_baris(rows_p1)
                rpp = max(1, len(rows_p1)) if rows_p1 else 10
                # PrimeFaces AJAX filter hanya mengembalikan halaman 1 (10 baris) + totalRecords di JSON extension;
                # tetap tarik halaman 2, 3, ... baik saat total_rec > len(rows_p1) maupun fallback jika halaman 1 penuh (>= 10 baris).
                need_more = bool(
                    (total_rec and total_rec > len(rows_p1))
                    or (total_rec is None and len(rows_p1) >= 10)
                )
                if need_more:
                    max_pages = min(30, (total_rec + rpp - 1) // rpp) if total_rec else 20
                    for page_idx in range(1, max_pages):
                        first_i = page_idx * rpp
                        res_pg, vs_dlg = self._kirim_page_datatable(
                            sess, dlg_url_post, dlg_meta, vs_dlg, first_i, rows_per_page=rpp, filter_map=filter_aktif
                        )
                        if not res_pg:
                            break
                        rows_pg, tot_pg = self._ekstrak_baris_tabel(res_pg, dlg_meta["col_idx"])
                        if not rows_pg:
                            break
                        sebelum = len(semua)
                        tambah_baris(rows_pg)
                        if len(semua) == sebelum:
                            # Berhenti jika halaman mengulang baris yang sama
                            break
                        if tot_pg and len(semua) >= tot_pg:
                            break
                        if len(rows_pg) < rpp:
                            break

                if hasattr(self.app, "_catat_kesehatan_link") and base_url:
                    self.app._catat_kesehatan_link(base_url, app_name, sukses=True, latency=max(0.05, time.time() - t_start), is_ekstrak=True)
                self._lepas_session_relasi(pool_key_m, sess)
                return semua, ""
            except Exception as exc:
                err_last = str(exc)
                self._simpan_debug_log(no_komplain, debug_trace)
                is_net_err = (
                    self.app._is_error_jaringan_server(exc)
                    if hasattr(self.app, "_is_error_jaringan_server")
                    else isinstance(exc, (requests.exceptions.Timeout, requests.exceptions.ConnectionError))
                )
                if is_net_err and base_url and hasattr(self.app, "_catat_kesehatan_link"):
                    self.app._catat_kesehatan_link(base_url, app_name, sukses=False, err_msg=err_last)
                if is_net_err and (idx_srv + 1) < max_coba:
                    continue
                return [], f"Gagal memuat daftar masalah: {err_last}"
        return [], f"Gagal memuat daftar masalah: {err_last}"

    def _pilih_masalah_di_dialog(self, sess, url_relasi, ctx, tujuan, masalah_target, masalah_item, debug_trace, pelaksana_target=None):
        dlg_info, dlg_meta, dlg_url_post, html_dlg, vs_parent = self._buka_dialog_dari_tombol(
            sess, url_relasi, ctx["btn_prob_search"], ctx["vs_page"], debug_trace, "masalah"
        )
        debug_trace["masalah_dlg_meta"] = {
            "form_id": dlg_meta.get("form_id"),
            "dt_id": dlg_meta.get("dt_id"),
            "col_idx": dlg_meta.get("col_idx"),
            "filter_inputs": dlg_meta.get("filter_inputs"),
            "dlg_url_post": dlg_url_post,
        }
        debug_trace["html_dlg_masalah_head"] = (html_dlg or "")[:2500]

        vs_dlg = dlg_meta["vs"]
        target_norm = _norm_text(masalah_target)
        target_alnum = _norm_alnum(masalah_target)
        target_tokens = _norm_tokens(masalah_target)
        kat_target_norm = _norm_text((masalah_item or {}).get("kategori", ""))

        def cari_cocok(rows_list):
            if not rows_list:
                return None

            rows_list = [r for r in rows_list if _pelaksana_cocok(r.get("pelaksana"), tujuan, pelaksana_target)]
            if not rows_list:
                return None
            if tujuan == "CABANG":
                # Prioritaskan pelaksana persis 'EDP' di urutan atas
                rows_list.sort(key=lambda r: 0 if _norm_text(r.get("pelaksana")) == "edp" else 1)

            def kategori_ok(r):
                return (not kat_target_norm) or (_norm_text(r.get("kategori")) == kat_target_norm)

            for r in rows_list:
                if _norm_text(r.get("masalah")) == target_norm and kategori_ok(r):
                    return r
            for r in rows_list:
                if _norm_alnum(r.get("masalah")) == target_alnum and kategori_ok(r):
                    return r
            for r in rows_list:
                if _norm_alnum(r.get("masalah")) == target_alnum:
                    return r
            for r in rows_list:
                ra = _norm_alnum(r.get("masalah"))
                if target_alnum and ra and (target_alnum in ra or ra in target_alnum) and kategori_ok(r):
                    return r
            for r in rows_list:
                ra = _norm_alnum(r.get("masalah"))
                if target_alnum and ra and (target_alnum in ra or ra in target_alnum):
                    return r
            if target_tokens:
                t_set = set(target_tokens)
                kandidat_skor = []
                for r in rows_list:
                    r_mas_toks = set(_norm_tokens(r.get("masalah")))
                    r_all_toks = set(_norm_tokens(f"{r.get('masalah', '')} {r.get('deskripsi', '')}"))
                    if t_set.issubset(r_mas_toks):
                        kandidat_skor.append((3, len(t_set), -abs(len(r_mas_toks) - len(t_set)), r))
                    elif t_set.issubset(r_all_toks):
                        kandidat_skor.append((2, len(t_set), -abs(len(r_all_toks) - len(t_set)), r))
                    else:
                        irisan = len(t_set & r_mas_toks)
                        rasio = irisan / max(1, len(t_set))
                        if len(t_set) >= 2 and irisan >= 2 and rasio >= 0.75:
                            kandidat_skor.append((1, irisan, -abs(len(r_mas_toks) - len(t_set)), r))
                if kandidat_skor:
                    kandidat_skor.sort(key=lambda x: (x[0], x[1], x[2]), reverse=True)
                    return kandidat_skor[0][3]
            return None

        base_filter = {}
        if dlg_meta["filter_inputs"].get("pelaksana"):
            pel_str = _filter_pelaksana_str(tujuan, pelaksana_target)
            if pel_str:
                base_filter["pelaksana"] = pel_str

        def kumpulkan_sampel_debug(lst):
            return [f"{r.get('masalah', '')} [{r.get('kategori', '')} | {r.get('pelaksana', '')}]" for r in (lst or [])[:15]]

        kandidat_filter = []
        def tambah_kw(kw):
            kw_s = re.sub(r"\s+", " ", str(kw or "").strip())
            if kw_s and kw_s.lower() not in {x.lower() for x in kandidat_filter}:
                kandidat_filter.append(kw_s)

        tambah_kw(masalah_target)
        tambah_kw(re.sub(r"\s*/\s*", "/", masalah_target))
        tanpa_kurung = re.sub(r"\([^)]*\)", "", masalah_target).strip()
        kata_list = [w for w in re.split(r"[\s/\-]+", tanpa_kurung) if w]
        if len(kata_list) >= 2:
            tambah_kw(" ".join(kata_list[:2]))
        kata_umum = {"cek", "masalah", "program", "belum", "ada", "toko", "baru", "online", "software", "hardware"}
        kata_spesifik = [w for w in kata_list if w.lower() not in kata_umum and len(w) >= 3]
        if kata_spesifik:
            tambah_kw(kata_spesifik[0])
            if len(kata_spesifik) >= 2:
                tambah_kw(kata_spesifik[1])

        chosen = None
        last_rows = []
        last_total = None

        if dlg_meta["filter_inputs"].get("masalah"):
            for idx_kw, kw in enumerate(kandidat_filter, start=1):
                f_map = dict(base_filter)
                f_map["masalah"] = kw
                res_f, vs_dlg = self._kirim_filter_datatable(sess, dlg_url_post, dlg_meta, vs_dlg, f_map)
                debug_trace[f"res_masalah_filter_{idx_kw}_kw"] = kw
                debug_trace[f"res_masalah_filter_{idx_kw}"] = (res_f or "")[:3000]
                rows_f, tot_f = self._ekstrak_baris_tabel(res_f or "", dlg_meta["col_idx"])
                debug_trace[f"rows_masalah_filter_{idx_kw}"] = kumpulkan_sampel_debug(rows_f)
                chosen = cari_cocok(rows_f)
                if chosen:
                    break
                if rows_f:
                    last_rows = rows_f
                    last_total = tot_f
                    if (tot_f and tot_f > len(rows_f)) or (tot_f is None and len(rows_f) >= 10):
                        rpp = max(1, len(rows_f))
                        max_pg = min(10, (tot_f + rpp - 1) // rpp) if tot_f else 8
                        seen_sigs = {tuple(r.get("masalah", "") for r in rows_f)}
                        for pg in range(1, max_pg):
                            res_pg, vs_dlg = self._kirim_page_datatable(
                                sess, dlg_url_post, dlg_meta, vs_dlg, pg * rpp, rows_per_page=rpp, filter_map=f_map
                            )
                            rows_pg, _ = self._ekstrak_baris_tabel(res_pg or "", dlg_meta["col_idx"])
                            if not rows_pg:
                                break
                            sig_pg = tuple(r.get("masalah", "") for r in rows_pg)
                            if sig_pg in seen_sigs:
                                break
                            seen_sigs.add(sig_pg)
                            chosen = cari_cocok(rows_pg)
                            if chosen:
                                break
                            if len(rows_pg) < rpp:
                                break
                    if chosen:
                        break
        else:
            rows_init, tot_init = self._ekstrak_baris_tabel(html_dlg, dlg_meta["col_idx"])
            debug_trace["rows_masalah_init"] = kumpulkan_sampel_debug(rows_init)
            chosen = cari_cocok(rows_init)
            last_rows = rows_init
            last_total = tot_init

        if not chosen:
            if dlg_meta["filter_inputs"].get("masalah"):
                res_all, vs_dlg = self._kirim_filter_datatable(sess, dlg_url_post, dlg_meta, vs_dlg, base_filter)
                rows_p1, tot_all = self._ekstrak_baris_tabel(res_all or html_dlg, dlg_meta["col_idx"])
            else:
                rows_p1, tot_all = last_rows, last_total

            debug_trace["rows_masalah_all_p1"] = kumpulkan_sampel_debug(rows_p1)
            chosen = cari_cocok(rows_p1)
            if not chosen and rows_p1 and ((tot_all and tot_all > len(rows_p1)) or (tot_all is None and len(rows_p1) >= 10)):
                rpp = max(1, len(rows_p1))
                max_pg = min(30, (tot_all + rpp - 1) // rpp) if tot_all else 20
                seen_sigs = {tuple(r.get("masalah", "") for r in rows_p1)}
                for pg in range(1, max_pg):
                    res_pg, vs_dlg = self._kirim_page_datatable(
                        sess, dlg_url_post, dlg_meta, vs_dlg, pg * rpp, rows_per_page=rpp, filter_map=base_filter
                    )
                    rows_pg, _ = self._ekstrak_baris_tabel(res_pg or "", dlg_meta["col_idx"])
                    if not rows_pg:
                        break
                    sig_pg = tuple(r.get("masalah", "") for r in rows_pg)
                    if sig_pg in seen_sigs:
                        break
                    seen_sigs.add(sig_pg)
                    chosen = cari_cocok(rows_pg)
                    if chosen:
                        break
                    if len(rows_pg) < rpp:
                        break

        if not chosen or not chosen.get("btn_id"):
            contoh = ", ".join(r.get("masalah", "") for r in last_rows[:3] if r.get("masalah"))
            hint_contoh = f"\n(Contoh yang terbaca: {contoh})" if contoh else ""
            raise Exception(f"Masalah '{masalah_target}' tidak ditemukan di dialog Pilih Masalah server CO.{hint_contoh}")

        debug_trace["masalah_row_chosen"] = {
            "kategori": chosen.get("kategori"),
            "masalah": chosen.get("masalah"),
            "pelaksana": chosen.get("pelaksana"),
            "btn_id": chosen.get("btn_id"),
        }

        default_render_prob = (
            "formId:problemPanel formId:problemCatNameTxt formId:successDialog formId:failedDialog formId:infoDialog formId:detailComplaintPanel formId:saranaPanel formId:acPanel formId:listAcPanel formId:grid formId:subProblemTxt formId:subProblem formId:dynamicGrid"
            if ctx.get("mode_paralel")
            else "formId:problemPanel formId:problemCatNameTxt formId:successDialog formId:failedDialog formId:infoDialog formId:detailComplaintPanel"
        )
        res_ret, vs_parent_new = self._klik_pilih_dan_dialog_return(
            sess, url_relasi, ctx["html_terbaru"], dlg_url_post, dlg_meta, dlg_info,
            chosen["btn_id"], chosen.get("btn_cfg"), vs_dlg, vs_parent,
            ctx["btn_prob_search"], default_render_prob,
            debug_trace, "masalah"
        )

        low_ret = res_ret.lower()
        if "pf('faileddialog').show()" in low_ret:
            pesan_err = self._ekstrak_pesan_dialog_xml(res_ret, "failedDialog") or "Server menolak pilihan masalah."
            raise Exception(pesan_err)
        if "pf('faileddialog2').show()" in low_ret:
            pesan_err = self._ekstrak_pesan_dialog_xml(res_ret, "failedDialog2") or "Server menolak pilihan masalah."
            raise Exception(pesan_err)

        return vs_parent_new, res_ret

    def _ekstrak_extra_fields_dinamis(self, html_fragment, kode_toko):
        """Kumpulkan input/select aktif tambahan di detailComplaintPanel (termasuk storeCodeTxt pada new_complaint.xhtml)."""
        extra = {}
        if not html_fragment:
            return extra
        teks_gabung = html_fragment
        if "<partial-response" in html_fragment:
            blocks = re.findall(r'<!\[CDATA\[(.*?)\]\]>', html_fragment, re.DOTALL)
            teks_gabung = "\n".join(blocks)
        soup = BeautifulSoup(teks_gabung, "lxml")

        for tag in soup.find_all(["input", "select"]):
            name = tag.get("name")
            if not name or name in ("javax.faces.ViewState", "formId"):
                continue
            if tag.has_attr("disabled"):
                continue
            if tag.name == "input":
                tp = (tag.get("type") or "text").lower()
                if tp in ("submit", "button", "file", "image", "reset"):
                    continue
                if tp in ("checkbox", "radio"):
                    if tag.has_attr("checked"):
                        extra[name] = tag.get("value", "on")
                    continue
                val = tag.get("value", "")
                if kode_toko and ("storecode" in name.lower() or "kodetoko" in name.lower()) and not val:
                    val = kode_toko
                extra[name] = val
            elif tag.name == "select":
                opt_sel = tag.find("option", selected=True)
                if opt_sel:
                    extra[name] = opt_sel.get("value", "")
        return extra

    def _simpan_buat_relasi(self, sess, url_relasi, html_rel, ctx, vs_page, keterangan, debug_trace, res_prob_ret=""):
        """Eksekusi klik Simpan -> oncomplete processCreatePending (Relasi) / processCreate (Paralel CO)."""
        soup_rel = BeautifulSoup(html_rel, "lxml")
        is_paralel = bool(ctx.get("mode_paralel"))

        # Temukan tombol Simpan di footer
        btn_simpan_id = "j_idt135:j_idt139" if is_paralel else "j_idt132:j_idt134"
        form_simpan_id = "j_idt135" if is_paralel else "j_idt132"
        rc_name = "processCreate" if is_paralel else "processCreatePending"
        for b in soup_rel.find_all("button"):
            teks_b = _norm_text(b.get_text(" ", strip=True))
            oncl = b.get("onclick", "") or ""
            if teks_b == "simpan" or "processcreatepending" in oncl.lower() or "processcreate(" in oncl.lower():
                btn_simpan_id = b.get("id") or btn_simpan_id
                f_p = b.find_parent("form")
                form_simpan_id = (f_p.get("id") or f_p.get("name")) if f_p else (btn_simpan_id.split(":")[0] if ":" in btn_simpan_id else form_simpan_id)
                m_rc = re.search(r'(process\w+)\s*\(', oncl)
                if m_rc:
                    rc_name = m_rc.group(1)
                break

        rc_cfg = self._ekstrak_remote_command_cfg(html_rel, rc_name)
        rc_source = rc_cfg.get("source") or ("formId:j_idt112" if is_paralel else "formId:j_idt110")
        rc_form = rc_cfg.get("form") or "formId"
        rc_exec = rc_cfg.get("execute") or (
            "formId:successDialog formId formId:failedDialog"
            if is_paralel
            else "formId:successDialog formId formId:failedDialog formId:failedDialogTicketValidation"
        )
        rc_render = rc_cfg.get("render") or rc_exec

        # Nama textarea: new_complaint.xhtml memakai 'formId:descriptionArea', new_pending_complaint.xhtml memakai 'formId:descriotionArea'
        ta_name = "formId:descriptionArea" if is_paralel else "formId:descriotionArea"
        ta_tag = soup_rel.find("textarea", id=re.compile(r"descri[op]t|desc", re.I)) or soup_rel.find("textarea")
        if ta_tag and (ta_tag.get("name") or ta_tag.get("id")):
            ta_name = ta_tag.get("name") or ta_tag.get("id")

        headers_ajax = {
            "Faces-Request": "partial/ajax",
            "X-Requested-With": "XMLHttpRequest",
            "Accept": "application/xml, text/xml, */*; q=0.01",
            "Content-Type": "application/x-www-form-urlencoded; charset=UTF-8",
            "Referer": url_relasi,
        }

        # Tahap 1: Klik tombol Simpan pada footer form
        payload_btn = {
            "javax.faces.partial.ajax": "true",
            "javax.faces.source": btn_simpan_id,
            "javax.faces.partial.execute": "@all",
            btn_simpan_id: btn_simpan_id,
            form_simpan_id: form_simpan_id,
            "javax.faces.ViewState": vs_page,
        }
        res_btn = sess.post(url_relasi, data=payload_btn, headers=headers_ajax, timeout=self._http_timeout(20))
        debug_trace["res_simpan_step1"] = res_btn.text
        vs_page = self.app.extract_viewstate(res_btn.text) or vs_page

        # Gabungkan field dinamis yang mungkin muncul di detailComplaintPanel (mis. storeCodeTxt pada new_complaint.xhtml)
        extra_dyn = {}
        extra_dyn.update(self._ekstrak_extra_fields_dinamis(ctx.get("html_terbaru", ""), ctx.get("kode_toko", "")))
        extra_dyn.update(self._ekstrak_extra_fields_dinamis(res_prob_ret, ctx.get("kode_toko", "")))

        # Tahap 2: oncomplete -> processCreate() / processCreatePending()
        payload_rc = {}
        payload_rc.update(extra_dyn)
        payload_rc.update({
            "javax.faces.partial.ajax": "true",
            "javax.faces.source": rc_source,
            "javax.faces.partial.execute": rc_exec,
            "javax.faces.partial.render": rc_render,
            rc_source: rc_source,
            rc_form: rc_form,
            "formId:complaintType_input": ctx["val_jenis"],
            "formId:locationType_input": ctx["val_tujuan"],
            ta_name: keterangan[:500],
            "javax.faces.ViewState": vs_page,
        })
        if ctx.get("val_loc_name"):
            payload_rc["formId:locationName_input"] = ctx["val_loc_name"]

        debug_trace["payload_create_final"] = {k: v for k, v in payload_rc.items() if k != "javax.faces.ViewState"}
        res_rc = sess.post(url_relasi, data=payload_rc, headers=headers_ajax, timeout=self._http_timeout(25))
        debug_trace["res_simpan_step2"] = res_rc.text
        low_rc = res_rc.text.lower()

        if "pf('faileddialogticketvalidation').show()" in low_rc or 'pf("faileddialogticketvalidation").show()' in low_rc:
            msg = self._ekstrak_pesan_dialog_xml(res_rc.text, "failedDialogTicketValidation") or "Validasi tiket gagal saat menyimpan."
            raise Exception(msg)
        if "pf('faileddialog2').show()" in low_rc or 'pf("faileddialog2").show()' in low_rc:
            msg = self._ekstrak_pesan_dialog_xml(res_rc.text, "failedDialog2") or "Server menolak pembuatan komplain."
            raise Exception(msg)
        if "pf('faileddialog').show()" in low_rc or 'pf("faileddialog").show()' in low_rc:
            msg = self._ekstrak_pesan_dialog_xml(res_rc.text, "failedDialog") or "Server gagal menyimpan komplain."
            raise Exception(msg)

        sukses_msg = self._ekstrak_pesan_dialog_xml(res_rc.text, "successDialog")
        if (
            "pf('successdialog').show()" in low_rc
            or 'pf("successdialog").show()' in low_rc
            or "berhasil" in (sukses_msg or "").lower()
            or "berhasil" in low_rc
        ):
            default_ok = "Paralel CO baru berhasil dibuat." if is_paralel else "Relasi komplain berhasil dibuat."
            return True, sukses_msg or default_ok

        return False, "Server tidak mengembalikan konfirmasi sukses saat menyimpan."

    def _tampilkan_log_relasi(self, no_komplain, mode_paralel=False, is_co_baru=False):
        if is_co_baru:
            warna_aksen = self.app.COLOR_SUCCESS
            judul_log = f"📝 CO Baru ({no_komplain})"
            teks_awal = "Menyiapkan pembuatan CO baru..."
            prefix_k = f"NEW_{int(time.time())}"
        elif mode_paralel:
            warna_aksen = self.app.COLOR_ORANGE
            judul_log = f"📤 Paralel CO ({no_komplain})"
            teks_awal = "Menyiapkan pembuatan Paralel CO..."
            prefix_k = "PAR"
        else:
            warna_aksen = ("#7c3aed", "#cba6f7")
            judul_log = f"🔗 Relasi {no_komplain}"
            teks_awal = "Menyiapkan relasi komplain..."
            prefix_k = "REL"

        card_log = ctk.CTkFrame(self.app.frame_list_log, fg_color=theme.T["BG_INSET"], corner_radius=8, border_width=1, border_color=warna_aksen)
        card_log.pack(fill="x", pady=4, padx=2)

        ctk.CTkLabel(card_log, text=judul_log, font=theme.get_font(self.app, size=12, weight="bold"), text_color=warna_aksen).pack(anchor="w", padx=10, pady=(8, 0))

        lbl_status = ctk.CTkLabel(
            card_log, text=teks_awal,
            font=theme.get_font(self.app, size=11), text_color=theme.T["WARNING_TEXT"]
        )
        lbl_status.pack(anchor="w", padx=10, pady=(2, 4))

        progress = ctk.CTkProgressBar(card_log, height=8, progress_color=warna_aksen)
        progress.pack(fill="x", padx=10, pady=(0, 10))
        progress.set(0)

        log_key = f"{prefix_k}_{no_komplain}"
        self.app.log_kirim_aktif[log_key] = card_log
        self.app.update_count_kanan()
        if not getattr(self.app, "compact_mode", False):
            self.app.after(0, lambda: self.app.switch_tab_kanan("log"))
        return log_key, card_log, lbl_status, progress

    def _ringkas_viewstate_log(self, teks):
        if not teks:
            return ""
        s = str(teks)
        s = re.sub(r'(name="javax\.faces\.ViewState"[^>]*value=")[^"]+(")', r'\1[VIEWSTATE_TRIMMED]\2', s)
        s = re.sub(r'(<update id="[^"]*javax\.faces\.ViewState[^"]*"><!\[CDATA\[).*?(\]\]></update>)', r'\1[VIEWSTATE_TRIMMED]\2', s, flags=re.DOTALL)
        return s

    def _simpan_debug_log(self, no_komplain, info_dict):
        log_path = os.path.join(APP_DIR, "debug_buat_relasi.log")
        try:
            with open(log_path, "w", encoding="utf-8") as f:
                f.write(f"=== DEBUG BUAT RELASI / PARALEL CO {no_komplain} ({time.strftime('%Y-%m-%d %H:%M:%S')}) ===\n")
                for k, v in info_dict.items():
                    teks = self._ringkas_viewstate_log(v)
                    if len(teks) > 6000:
                        teks = teks[:6000] + "... [dipotong]"
                    f.write(f"\n--- {k} ---\n{teks}\n")
        except Exception:
            pass
        return log_path

    def _mulai_kirim_relasi(self, no_komplain, data_tiket, tujuan, masalah_target, keterangan, masalah_item, mode_paralel=False, pelaksana_target=None, is_co_baru=False):
        tiket_asal_backup = None
        if not is_co_baru:
            if hasattr(self.app, "tiket_inprogress_aktif") and no_komplain in self.app.tiket_inprogress_aktif:
                tiket_asal_backup = dict(self.app.tiket_inprogress_aktif.get(no_komplain) or {})
            elif isinstance(data_tiket, dict):
                tiket_asal_backup = dict(data_tiket)
            if hasattr(self.app, "tiket_sedang_eksekusi"):
                self.app.tiket_sedang_eksekusi.add(no_komplain)
            if hasattr(self.app, "tiket_inprogress_aktif"):
                self.app.tiket_inprogress_aktif.pop(no_komplain, None)
            if hasattr(self.app, "_hapus_kartu_inprogress"):
                self.app._hapus_kartu_inprogress(no_komplain)

        log_key, card_log, lbl_status, progress = self._tampilkan_log_relasi(
            no_komplain, mode_paralel=mode_paralel, is_co_baru=is_co_baru
        )

        def update_log(pesan, persen, warna=None):
            if warna is None or warna == "white":
                warna = theme.T["TEXT_PRIMARY"]
            def set_ui():
                if card_log and card_log.winfo_exists():
                    lbl_status.configure(text=pesan, text_color=warna)
                    progress.set(persen)
            self.app.after(0, set_ui)

        def hapus_log(lepas_lock_segera=True):
            if card_log and card_log.winfo_exists():
                card_log.destroy()
            self.app.log_kirim_aktif.pop(log_key, None)
            if lepas_lock_segera and not is_co_baru and hasattr(self.app, "tiket_sedang_eksekusi"):
                self.app.tiket_sedang_eksekusi.discard(no_komplain)
            self.app.update_count_kanan()

        def pulihkan_kartu_inprog():
            if is_co_baru or not isinstance(tiket_asal_backup, dict):
                return
            if hasattr(self.app, "tiket_sedang_eksekusi"):
                self.app.tiket_sedang_eksekusi.discard(no_komplain)
            if hasattr(self.app, "tiket_inprogress_aktif"):
                self.app.tiket_inprogress_aktif[no_komplain] = dict(tiket_asal_backup)
            if hasattr(self.app, "_render_satu_kartu_inprogress_instan"):
                self.app._render_satu_kartu_inprogress_instan(no_komplain)

        def worker():
            pel_label = str(pelaksana_target or ("SD4" if tujuan == "HO" else "EDP")).upper()
            debug_trace = {
                "no_komplain": no_komplain,
                "mode_paralel": mode_paralel,
                "is_co_baru": is_co_baru,
                "tujuan": tujuan,
                "pelaksana_target": pel_label,
                "kdcab": data_tiket.get("kdcab", ""),
                "nama_cabang": data_tiket.get("nama_cabang", ""),
                "masalah_target": masalah_target,
                "keterangan_len": len(keterangan),
            }
            kandidat_srv = self._dapatkan_daftar_server_aksi(data_tiket)
            if not kandidat_srv:
                err_msg = "URL server komplain belum dikonfigurasi."
                aksi_lbl = "CO Baru" if is_co_baru else ("Paralel CO" if mode_paralel else "Relasi")
                update_log(f"❌ Gagal membuat {aksi_lbl}!", 0.0, self.app.COLOR_DANGER)
                self.app.after(0, pulihkan_kartu_inprog)
                self.app.after(0, lambda m=err_msg, a=aksi_lbl: self.app.tampilkan_popup_modern(f"Gagal Buat {a}", f"Gagal memproses {a} ({no_komplain}):\n{m}", "error"))
                self.app.after(4000, lambda: hapus_log(lepas_lock_segera=True))
                return

            max_coba_srv = max(1, min(3, len(kandidat_srv)))
            for idx_srv in range(max_coba_srv):
                base_url, app_name, host_lbl_srv, srv_st_r = kandidat_srv[idx_srv]
                tag_srv_r = f" [{host_lbl_srv}]" if host_lbl_srv else ""
                t_start_r = time.time()
                slow_sem_r = None
                slow_sem_r_acq = False
                pool_key_r = None
                sess = None
                try:
                    t_eks_r = self._timeout_ekstrak_detik()
                    antre_r = self._is_antre_per_ip()
                    suf_slow_r = f" (batas {t_eks_r} dtk)" if t_eks_r >= 30 else ""
                    debug_trace["timeout_ekstrak_detik"] = t_eks_r
                    debug_trace["antre_per_ip"] = antre_r
                    debug_trace["server_aktif"] = host_lbl_srv
                    debug_trace["server_status"] = srv_st_r

                    if antre_r and base_url:
                        slow_sem_r, host_lbl_r = self._get_slow_relasi_semaphore(base_url)
                        if not slow_sem_r.acquire(blocking=False):
                            update_log(f"⏸ Antre proses di {host_lbl_r} (1 req/IP)...", 0.06, self.app.COLOR_WARNING)
                            while getattr(self.app, "sistem_berjalan", True):
                                if slow_sem_r.acquire(timeout=0.5):
                                    slow_sem_r_acq = True
                                    break
                                if not self._is_antre_per_ip():
                                    break
                        else:
                            slow_sem_r_acq = True

                    update_log(
                        (f"Menghubungkan{tag_srv_r} & buka Buat Komplain{suf_slow_r}..." if mode_paralel else f"Menghubungkan{tag_srv_r} & buka Buat Relasi{suf_slow_r}..."),
                        0.18, self.app.COLOR_WARNING
                    )
                    pool_key_r, sess = self._akuisisi_session_relasi(base_url, app_name)
                    if mode_paralel:
                        url_relasi, html_rel, cabang_asal = self._buka_halaman_buat_komplain_baru(
                            sess, base_url, app_name, data_tiket, debug_trace
                        )
                    else:
                        url_relasi, html_rel, cabang_asal = self._buka_halaman_buat_relasi(
                            sess, base_url, app_name, no_komplain, data_tiket, debug_trace
                        )

                    kdcab_log, nama_log = resolve_target_dari_data_tiket(
                        data_tiket, fallback_nama=(cabang_asal or ""),
                        mode_paralel=mode_paralel, app=self.app
                    )
                    label_log_cab = f"{kdcab_log} - {nama_log}" if (kdcab_log and nama_log) else (kdcab_log or nama_log or "Auto")
                    tuj_teks = f"IT HO ({pel_label})" if tujuan == "HO" else f"Cabang ({label_log_cab})"
                    update_log(f"Mengatur tujuan ke {tuj_teks}{suf_slow_r}...", 0.40, self.app.COLOR_ACCENT)
                    ctx = self._set_jenis_dan_tujuan(
                        sess, url_relasi, html_rel, tujuan, cabang_asal, data_tiket, debug_trace, mode_paralel=mode_paralel
                    )

                    update_log(f"Memilih masalah: {masalah_target[:24]}{suf_slow_r}...", 0.65, self.app.COLOR_ACCENT)
                    vs_after_prob, res_prob_ret = self._pilih_masalah_di_dialog(
                        sess, url_relasi, ctx, tujuan, masalah_target, masalah_item, debug_trace,
                        pelaksana_target=pel_label
                    )

                    update_log(
                        (f"Menyimpan CO baru ke server{suf_slow_r}..." if is_co_baru else (f"Menyimpan Paralel CO ke server{suf_slow_r}..." if mode_paralel else f"Menyimpan relasi ke server CO{suf_slow_r}...")),
                        0.85, "white"
                    )
                    ok, msg_sukses = self._simpan_buat_relasi(
                        sess, url_relasi, html_rel, ctx, vs_after_prob, keterangan, debug_trace, res_prob_ret=res_prob_ret
                    )

                    if not ok:
                        if not mode_paralel:
                            url_inprog = f"{base_url}/{app_name}/complaint/info_complaint_inbound.xhtml?destination=0&status=2"
                            res_chk = sess.get(url_inprog, timeout=self._http_timeout(15))
                            if str(no_komplain).strip() not in res_chk.text:
                                ok = True
                                msg_sukses = f"Relasi komplain {no_komplain} berhasil dibuat (status pindah dari INPROGRESS)."
                        if not ok:
                            log_p = self._simpan_debug_log(no_komplain, debug_trace)
                            raise Exception(f"{msg_sukses}\nDetail disimpan di: {log_p}")

                    if hasattr(self.app, "_catat_kesehatan_link") and base_url:
                        self.app._catat_kesehatan_link(base_url, app_name, sukses=True, latency=max(0.05, time.time() - t_start_r), is_ekstrak=True)

                    if mode_paralel:
                        m_no_baru = re.search(r"\b(\d{2}[A-Za-z]\d{6,8})\b", msg_sukses or "")
                        no_co_baru = m_no_baru.group(1).upper() if m_no_baru else ""
                        judul_ok = "CO Baru" if is_co_baru else "Paralel CO"

                        # Susun teks solusi otomatis untuk kartu INPROGRESS asal
                        if tujuan == "HO":
                            solusi_otomatis_par = f"N.kendala {masalah_target} kami bantu paralel CO ulang ke IT HO"
                        else:
                            kode_cab_sol = kdcab_log or normalisasi_kode_cabang(data_tiket.get("kdcab") or "") or "CABANG"
                            solusi_otomatis_par = f"N.kendala {masalah_target} kami bantu paralel CO ulang ke cabang {kode_cab_sol}"
                        cb_solusi_par = data_tiket.get("_on_solusi_paralel") if isinstance(data_tiket, dict) else None

                        def on_sukses_paralel():
                            if not is_co_baru:
                                dt_exec = dict(tiket_asal_backup or data_tiket or {})
                                dt_exec["tab_id"] = dt_exec.get("tab_id", 10)
                                if hasattr(self.app, "eksekusi_inprogress"):
                                    self.app.eksekusi_inprogress(no_komplain, solusi_otomatis_par, dt_exec)
                                elif callable(cb_solusi_par):
                                    try:
                                        cb_solusi_par(solusi_otomatis_par)
                                    except Exception:
                                        pass
                            if no_co_baru and hasattr(self.app, "salin_dengan_toast"):
                                self.app.salin_dengan_toast(no_co_baru, label=judul_ok)
                            elif hasattr(self.app, "tampilkan_toast_kecil"):
                                self.app.tampilkan_toast_kecil(f"{judul_ok} ke {tuj_teks} berhasil dibuat!", 2800, "success")
                            info_auto = f"\nSolusi CO asal otomatis dikirim:\n{solusi_otomatis_par}" if (not is_co_baru) else ""
                            self.app.tampilkan_popup_modern(
                                f"{judul_ok} Berhasil",
                                f"{msg_sukses}\n\nTujuan: {ctx.get('lokasi_terisi') or tuj_teks}" + (f"\nNo. CO Baru ({no_co_baru}) otomatis disalin." if no_co_baru else "") + info_auto,
                                "info"
                            )

                        update_log(f"✅ {judul_ok} terkirim! {no_co_baru}", 1.0, self.app.COLOR_SUCCESS)
                        self.app.after(0, on_sukses_paralel)
                        self.app.after(3000, lambda: hapus_log(lepas_lock_segera=is_co_baru))
                        return
                    else:
                        def on_sukses_relasi():
                            self.app.tiket_inprogress_aktif.pop(no_komplain, None)
                            self.app._hapus_kartu_inprogress(no_komplain)
                            if hasattr(self.app, "catat_history"):
                                kd_r_h = str(data_tiket.get("kode_toko") or "").strip().upper()
                                self.app.catat_history("SELESAI", no_komplain, kd_r_h or "-", f"Relasi ({tuj_teks}) - {masalah_target}")
                            if hasattr(self.app, "tampilkan_toast_kecil"):
                                self.app.tampilkan_toast_kecil(f"Relasi {no_komplain} ({tuj_teks}) berhasil dibuat!", 2600, "success")
                            else:
                                self.app.tampilkan_popup_modern("Relasi Berhasil", msg_sukses, "info")

                        update_log("✅ Relasi berhasil disimpan!", 1.0, self.app.COLOR_SUCCESS)
                        self.app.after(0, on_sukses_relasi)
                        self.app.after(2500, lambda: hapus_log(lepas_lock_segera=False))
                        self.app.after(6000, lambda k=no_komplain: self.app.tiket_sedang_eksekusi.discard(k) if hasattr(self.app, "tiket_sedang_eksekusi") else None)
                        return

                except Exception as exc:
                    err_msg = str(exc)
                    self._simpan_debug_log(no_komplain, debug_trace)
                    is_net_err = (
                        self.app._is_error_jaringan_server(exc)
                        if hasattr(self.app, "_is_error_jaringan_server")
                        else isinstance(exc, (requests.exceptions.Timeout, requests.exceptions.ConnectionError))
                    )
                    if is_net_err and base_url and hasattr(self.app, "_catat_kesehatan_link"):
                        self.app._catat_kesehatan_link(base_url, app_name, sukses=False, err_msg=err_msg)
                    if is_net_err and (idx_srv + 1) < max_coba_srv:
                        next_lbl = kandidat_srv[idx_srv + 1][2]
                        update_log(f"🔀 Timeout/RTO — pindah ke {next_lbl} ({idx_srv + 2}/{max_coba_srv})...", 0.12, self.app.COLOR_WARNING)
                        time.sleep(0.6)
                        continue
                    aksi_lbl = "CO Baru" if is_co_baru else ("Paralel CO" if mode_paralel else "Relasi")
                    update_log(f"❌ Gagal membuat {aksi_lbl}!", 0.0, self.app.COLOR_DANGER)
                    self.app.after(0, pulihkan_kartu_inprog)
                    self.app.after(
                        0,
                        lambda m=err_msg, a=aksi_lbl: self.app.tampilkan_popup_modern(
                            f"Gagal Buat {a}",
                            f"Gagal memproses {a} ({no_komplain}):\n{m}",
                            "error"
                        )
                    )
                    self.app.after(4000, lambda: hapus_log(lepas_lock_segera=True))
                    return
                finally:
                    if pool_key_r is not None and sess is not None:
                        self._lepas_session_relasi(pool_key_r, sess)
                    if slow_sem_r_acq and slow_sem_r is not None:
                        try:
                            slow_sem_r.release()
                        except Exception:
                            pass

        threading.Thread(target=worker, daemon=True).start()
