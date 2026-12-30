import ast
import json
import re
import threading
import time
from datetime import datetime
from urllib.parse import urljoin

import customtkinter as ctk
import requests
from bs4 import BeautifulSoup
import security_store
import theme
from constants import CABANG_LIST, CABANG_BY_CODE, CABANG_LABELS


BASE_URL = "http://192.168.26.18/new-reg3/public"
LOGIN_URL = f"{BASE_URL}/"
MTC_URL = f"{BASE_URL}/mtc-data-toko"

DEFAULT_USERS = [
    "ADI SULISTIYANTO",
    "ADITIYA SETIAWAN",
    "ADITYA DWI NURCAHYO",
    "ADITYA RIZKY MARTIANSYAH",
    "AFIF SHAFARA",
    "AHMAD RIDWAN",
    "AHMAD VALENTINO PRAMODYA",
    "ALFAN RAMA DEWA",
    "ALIF NAUFAL FARRAZ AZMI",
    "AMBROSCIUS EKA CHANDRA P",
    "ANDI PRAM",
    "ANDRE RIFALDI",
    "ARIF FAJAR NURTANTO",
    "ARIF MUARIF SAPRUDIN",
    "ARIF SUPARYANTO",
    "AULIA TOLDO",
    "BAGAS ADITYA ARDAN",
    "BENY PRISMATIKA SETIAWAN",
    "BIMMO",
    "BUDI PRASETIO",
    "BUDIMAN",
    "CAHYA ADITYA WIJAYANTO",
    "DANANG DWI PRASETYA",
    "DANDI SAPUTRA",
    "DANIEL CHRISTIAN N",
    "DEDY NOVIANTO",
    "DHIKA WAHYU PRATAMA",
    "DONI SEPTIAWAN",
    "DZULFAN NUR FACHRUDIN",
    "FERDHY BAGUS PAMUNGKAS",
    "FERRY GUSTIANSYAH",
    "FIRMANSYAKURI",
    "HAFIDZ MUHAMMAD KHOIRUDDIN",
    "HEAVEN SIPANGKAR",
    "IBNU MAJID",
    "IHSAN RIFKI ADITYA",
    "ISMAIL NUR RAHMAT",
    "ISNAN ALI ANSYAH",
    "KHUSNUL HUDA",
    "M. BADAI SYAHBANA",
    "MUHAMAD SEFRIYANDI",
    "MUHAMMAD FATKHUL HASAN",
    "MUHAMMAD HASBI GHIBRAN",
    "MUHAMMAD IHWAHDUL UMAM",
    "MUHAMMAD INDRA MAULANA",
    "MUHAMMAD KHOIRUL ANAM",
    "MUHAMMAD NUR SYAFII",
    "MUHAMMAD RIZAL",
    "MUHAMMAD ROMADHONI",
    "MUZAKKI ILHAM ALAMSYAH",
    "PONCO ABDI BANGUN PERSADA",
    "PUTRO SULASTRIO",
    "RECKY EKA PRATAMA",
    "REUBEN DANU ARBITO",
    "RICO ANGGA SAPUTRA",
    "RIDHO AMINULLAH SAPUTRA",
    "RIKI ADI PRASETYO",
    "RIZKI HIDAYATULLAH",
    "ROMI NOVRIANSYAH",
    "SARIPIN",
    "SETIABUDI",
    "SUKMA APRI YADI",
    "SUKMA BAYU PRATAMA",
    "SYAEPUL ULA",
    "SYAMSUL HIDAYAT",
    "TATA ADITYA MAHENDRA",
    "TAUHFIK HIDAYAT",
    "ULUL AMRIZA ROHIM",
    "VICKY GALIH PRASETYAWAN",
    "WAHYU ARIFAI",
    "WAHYU SAHBANDI",
    "YHUSTYA RESTU WARDHANA",
    "YUVAN NIDANA ALOKA SETIA",
]

KATEGORI_LABEL_TO_VAL = {
    "POS REPLIKASI": "Replikasi",
    "SIAGA": "Siaga",
}
KATEGORI_VAL_TO_LABEL = {
    "replikasi": "POS REPLIKASI",
    "pos replikasi": "POS REPLIKASI",
    "siaga": "SIAGA",
}

TUGAS_LIST = [
    "MAINTENANCE IBDATA",
    "MAINTENANCE PERANGKAT KOMPUTER",
    "KOMPUTER INDUK MATI",
    "PEREMAJAAN KOMPUTER",
    "INSTALL ULANG UPDATE WINDOWS",
    "SQL MATI / KORUP",
    "HDD RUSAK",
]

SATUAN_LIST = ["MB", "GB"]
USER_PLACEHOLDER = ".:: Pilih User ::."
TUGAS_PLACEHOLDER = "Pilih Tugas"
DEFAULT_STATUS_OPTIONS = [
    ("BELUM", "BELUM (PROSES)"),
    ("SELESAI", "SELESAI"),
]
DEFAULT_NONREP_ITEMS = [
    "Permintaan EDP OPR cabang / lapangan",
    "Backup restore data siaga di st 02",
    "Selisih data transaksi > 10 row",
    "Tim EDP lapangan copy manual data komputer lama",
    "Komputer induk mati / pergantian perangkat",
    "Install ulang OS dan restore data siaga",
]
DEFAULT_NONREP_PINNED = DEFAULT_NONREP_ITEMS[:4]


def _make_soup(html_text):
    try:
        return BeautifulSoup(html_text or "", "lxml")
    except Exception:
        return BeautifulSoup(html_text or "", "html.parser")


def _norm_name(text):
    return re.sub(r"\s+", " ", str(text or "").strip()).upper()


def _parse_toko_code(text):
    raw = str(text or "").strip().upper()
    if not raw:
        return ""
    if "-" in raw:
        return raw.split("-", 1)[0].strip().split()[0]
    return raw.split()[0]


def _extract_livewire_meta(html_text, page_url):
    """Ekstrak CSRF token dan Livewire 3 update URI secara dinamis dari halaman."""
    soup = _make_soup(html_text)
    csrf = ""
    update_uri = ""

    meta_csrf = soup.find("meta", attrs={"name": "csrf-token"})
    if meta_csrf and meta_csrf.get("content"):
        csrf = meta_csrf.get("content").strip()

    for sc in soup.find_all("script"):
        if sc.get("data-csrf") and not csrf:
            csrf = sc.get("data-csrf").strip()
        if sc.get("data-update-uri"):
            update_uri = sc.get("data-update-uri").strip()

    if not csrf:
        m_c = re.search(r'data-csrf=["\']([^"\']+)["\']', html_text or "")
        if m_c:
            csrf = m_c.group(1).strip()

    if not update_uri:
        m_u = re.search(r'data-update-uri=["\']([^"\']+)["\']', html_text or "")
        if m_u:
            update_uri = m_u.group(1).strip()

    if update_uri and not update_uri.startswith("http"):
        update_uri = urljoin(page_url, update_uri)

    return soup, csrf, update_uri


def _find_component_snapshot(soup, component_name):
    """Cari elemen Livewire berdasarkan wire:name dan kembalikan (snapshot_str, snapshot_dict)."""
    tag = soup.find(attrs={"wire:name": component_name})
    if tag and tag.get("wire:snapshot"):
        snap_str = tag.get("wire:snapshot")
        try:
            return snap_str, json.loads(snap_str)
        except Exception:
            return snap_str, {}

    for el in soup.find_all(attrs={"wire:snapshot": True}):
        snap_str = el.get("wire:snapshot")
        try:
            snap_obj = json.loads(snap_str)
            if snap_obj.get("memo", {}).get("name") == component_name:
                return snap_str, snap_obj
        except Exception:
            continue
    return None, None


def _extract_users_from_soup(soup):
    sel = soup.find("select", attrs={"wire:model": "pic2"})
    if not sel:
        sel = soup.find("select", attrs={"wire:model.live": "pic2"})
    if not sel:
        return []
    users = []
    for opt in sel.find_all("option"):
        val = str(opt.get("value", "") or "").strip()
        if val:
            users.append(val)
    return users


def _extract_logged_name(soup, snap_dict):
    data_map = (snap_dict or {}).get("data", {})
    pic1_snap = str(data_map.get("pic1", "") or "").strip()
    if pic1_snap:
        return pic1_snap
    prof = soup.select_one(".profile-username .fw-bold")
    if prof:
        txt = prof.get_text(" ", strip=True)
        if txt:
            return txt
    return ""


def _extract_status_options(html_fragment):
    """Ekstrak opsi <select wire:model...="statusKerjakan"> secara dinamis dari HTML Livewire."""
    if not html_fragment:
        return []
    soup = _make_soup(html_fragment)
    sel = None
    for tag in soup.find_all("select"):
        for attr_k, attr_v in tag.attrs.items():
            if attr_k.startswith("wire:model") and str(attr_v).strip() == "statusKerjakan":
                sel = tag
                break
        if sel:
            break
    if not sel:
        return []

    options = []
    for opt in sel.find_all("option"):
        val = str(opt.get("value", "") or "").strip()
        lbl = opt.get_text(" ", strip=True)
        if not val and not lbl:
            continue
        if val == "" and ("pilih" in lbl.lower() or "::" in lbl):
            continue
        options.append((val, lbl or val))
    return options


def _is_status_selesai(text):
    t = str(text or "").strip().lower()
    return ("selesai" in t) or (t in ("1", "y", "yes", "done", "true"))


def _resolve_status_value(desired, html_fragment="", fallback_opts=None):
    """Cocokkan pilihan status (BELUM/PROSES atau SELESAI) ke value <option> aktual di server."""
    opts = _extract_status_options(html_fragment) or list(fallback_opts or [])
    want_str = str(desired or "").strip()
    want_low = want_str.lower()
    want_selesai = _is_status_selesai(want_str)

    if opts:
        for val, lbl in opts:
            if val.strip().lower() == want_low or lbl.strip().lower() == want_low:
                return val
        if want_selesai:
            for val, lbl in opts:
                if "selesai" in lbl.lower() or "selesai" in val.lower():
                    return val
            for val, lbl in opts:
                if val.strip().upper() in ("1", "Y", "DONE"):
                    return val
        else:
            for val, lbl in opts:
                if any(k in lbl.lower() or k in val.lower() for k in ("belum", "proses", "pending")):
                    return val
            for val, lbl in opts:
                if "selesai" not in lbl.lower() and "selesai" not in val.lower():
                    return val
        return opts[0][0]

    return "SELESAI" if want_selesai else "BELUM"


def _extract_errors_from_livewire(snap_dict, effects):
    """Kumpulkan pesan error validasi dari memo.errors, dispatches, atau HTML."""
    pesan = []
    memo = (snap_dict or {}).get("memo", {})
    errors = memo.get("errors", {})

    if isinstance(errors, dict):
        for _field, msgs in errors.items():
            if isinstance(msgs, list):
                for m in msgs:
                    pesan.append(f"• {m}")
            elif msgs:
                pesan.append(f"• {msgs}")
    elif isinstance(errors, list):
        for m in errors:
            if m:
                pesan.append(f"• {m}")

    dispatches = (effects or {}).get("dispatches", [])
    if isinstance(dispatches, list):
        for disp in dispatches:
            if not isinstance(disp, dict):
                continue
            name = str(disp.get("name", "")).lower()
            params = disp.get("params", {})
            if isinstance(params, list) and params and isinstance(params[0], dict):
                params = params[0]
            if isinstance(params, dict):
                icon = str(params.get("icon", params.get("type", ""))).lower()
                text_val = params.get("text") or params.get("message") or params.get("title") or ""
                if icon in ("error", "warning") or "error" in name or "fail" in name:
                    if text_val:
                        pesan.append(f"• {text_val}")

    html_fx = (effects or {}).get("html", "")
    if not pesan and html_fx:
        soup_fx = _make_soup(html_fx)
        for err_el in soup_fx.select(".invalid-feedback, .alert-danger, .text-danger"):
            txt = err_el.get_text(" ", strip=True)
            if txt and len(txt) > 2:
                pesan.append(f"• {txt}")

    unik = []
    for p in pesan:
        if p not in unik:
            unik.append(p)
    return "\n".join(unik)


def _extract_success_message(effects):
    dispatches = (effects or {}).get("dispatches", [])
    if isinstance(dispatches, list):
        for disp in dispatches:
            if not isinstance(disp, dict):
                continue
            params = disp.get("params", {})
            if isinstance(params, list) and params and isinstance(params[0], dict):
                params = params[0]
            if isinstance(params, dict):
                icon = str(params.get("icon", params.get("type", ""))).lower()
                if icon == "success":
                    return str(params.get("text") or params.get("message") or params.get("title") or "").strip()
    return ""


def _parse_call_args(args_str):
    """Parse argumen fungsi JS seperti `'TTPC', '2026-11-29', 'NAMA'` menjadi list Python."""
    try:
        parsed = ast.literal_eval(f"({args_str},)")
        return [str(x) for x in parsed]
    except Exception:
        return [m.strip() for m in re.findall(r"['\"]([^'\"]*)['\"]", args_str or "")]


def _parse_table_rows(html_text):
    """Ekstrak baris tabel mtc-data-toko beserta argumen editData(...)."""
    soup = _make_soup(html_text)
    tbody = soup.find("tbody")
    if not tbody:
        return []

    rows = []
    for tr in tbody.find_all("tr"):
        tds = tr.find_all("td")
        if len(tds) < 16:
            continue
        toko_full = tds[2].get_text(" ", strip=True)
        kdtk = _parse_toko_code(toko_full)
        if not kdtk:
            continue

        edit_args = None
        btn_edit = tr.find(attrs={"wire:click": re.compile(r"editData\s*\(", re.IGNORECASE)})
        if btn_edit:
            m_ed = re.search(r"editData\s*\((.*)\)", btn_edit.get("wire:click", ""), re.IGNORECASE)
            if m_ed:
                args = _parse_call_args(m_ed.group(1))
                if len(args) >= 3:
                    edit_args = {
                        "kdtk": args[0],
                        "tanggal": args[1],
                        "pic1": args[2],
                    }

        tgl_txt = tds[3].get_text(" ", strip=True)
        tgl_ymd = ""
        m_dmy = re.match(r"^(\d{2})-(\d{2})-(\d{4})$", tgl_txt)
        if m_dmy:
            tgl_ymd = f"{m_dmy.group(3)}-{m_dmy.group(2)}-{m_dmy.group(1)}"

        rows.append(
            {
                "kdcab": tds[1].get_text(" ", strip=True).upper(),
                "toko_full": toko_full,
                "kdtk": kdtk,
                "tanggal_display": tgl_txt,
                "tanggal_ymd": (edit_args or {}).get("tanggal") or tgl_ymd,
                "jenis_tugas_display": tds[4].get_text(" ", strip=True),
                "tugas": tds[5].get_text(" ", strip=True),
                "status": tds[6].get_text(" ", strip=True).upper(),
                "pic1": tds[7].get_text(" ", strip=True),
                "pic2": tds[8].get_text(" ", strip=True),
                "pic3": tds[9].get_text(" ", strip=True),
                "ibdata_before": tds[10].get_text(" ", strip=True),
                "ibdata_after": tds[11].get_text(" ", strip=True),
                "waktu_kerjakan": tds[12].get_text(" ", strip=True),
                "waktu_selesai": tds[13].get_text(" ", strip=True),
                "keterangan": tds[14].get_text(" ", strip=True),
                "keterangan2": tds[15].get_text(" ", strip=True),
                "edit_key": edit_args,
            }
        )
    return rows


def _find_toko_click_call(html_fragment, kode_toko):
    """Cari pemanggilan wire:click untuk memilih toko di dropdown modal Livewire."""
    if not html_fragment or not kode_toko:
        return None, None
    kode_u = kode_toko.strip().upper()
    soup = _make_soup(html_fragment)
    scope = soup.find(id="modalMtc") or soup

    ignored_methods = {
        "pilihcabang",
        "opencreatemodal",
        "savedata",
        "editdata",
        "hapusdata",
        "sortby",
        "exportcsv",
        "toggleopen",
        "$dispatch",
    }

    fallback_match = None
    for el in scope.find_all(attrs={"wire:click": True}):
        wc = el.get("wire:click", "").strip()
        m = re.match(r"^([a-zA-Z0-9_]+)\s*\((.*)\)$", wc)
        if not m:
            continue
        method = m.group(1)
        m_low = method.lower()
        if m_low in ignored_methods or "cabang" in m_low:
            continue

        args = _parse_call_args(m.group(2))
        if not args:
            continue

        # 1. Cocokkan langsung argumen (mendukung 'TTPC' maupun 'TTPC - PANEROKAN')
        arg_hit = any(
            str(a).strip().upper() == kode_u or _parse_toko_code(a) == kode_u
            for a in args
        )
        if arg_hit:
            if any(k in m_low for k in ("toko", "kdtk", "store", "pilih", "select")):
                return method, args
            if fallback_match is None:
                fallback_match = (method, args)
            continue

        # 2. Fallback: cocokkan teks tampilan item dropdown (mis. <strong>TTPC</strong> - PANEROKAN)
        el_code = _parse_toko_code(el.get_text(" ", strip=True))
        if el_code == kode_u and any(k in m_low for k in ("toko", "kdtk", "store", "pilih", "select")):
            if fallback_match is None:
                fallback_match = (method, args)

    return fallback_match if fallback_match else (None, None)


class Reg3Client:
    """Client HTTP + Livewire 3 thread-safe untuk web lokal REG3 TOOLS."""

    def __init__(self):
        self.session = requests.Session()
        self.session.headers.update(
            {
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
                )
            }
        )
        self.lock = threading.Lock()
        self.csrf = ""
        self.update_uri = ""
        self.logged_nik = ""
        self.logged_name = ""
        self.users_cache = list(DEFAULT_USERS)

    def _post_livewire(self, snapshot_str, updates=None, calls=None, referer=MTC_URL):
        if not self.update_uri:
            raise RuntimeError("Endpoint update Livewire tidak ditemukan pada halaman REG3.")
        payload = {
            "_token": self.csrf,
            "components": [
                {
                    "snapshot": snapshot_str,
                    "updates": updates or {},
                    "calls": calls or [],
                }
            ],
        }
        headers = {
            "Content-Type": "application/json",
            "Accept": "application/json",
            "X-Livewire": "true",
            "X-CSRF-TOKEN": self.csrf,
            "X-Requested-With": "XMLHttpRequest",
            "Referer": referer,
        }
        res = self.session.post(self.update_uri, json=payload, headers=headers, timeout=20)
        if res.status_code == 419:
            raise RuntimeError("Sesi/CSRF Web REG3 kadaluarsa (HTTP 419). Silakan coba lagi.")
        if res.status_code >= 400:
            raise RuntimeError(f"Server REG3 menolak request (HTTP {res.status_code}).")
        data = res.json()
        comps = data.get("components", [])
        if not comps:
            raise RuntimeError("Respons Livewire REG3 tidak valid.")
        comp = comps[0]
        new_snap_str = comp.get("snapshot", snapshot_str)
        try:
            new_snap_dict = json.loads(new_snap_str)
        except Exception:
            new_snap_dict = {}
        return new_snap_str, new_snap_dict, comp.get("effects", {})

    def _fetch_mtc_page(self, nik, password, force_relogin=False):
        """Pastikan sesi login REG3 aktif dan kembalikan (soup, snap_str, snap_dict, html_text)."""
        if force_relogin or (self.logged_nik and self.logged_nik != nik):
            self.session.cookies.clear()
            self.logged_nik = ""

        res = self.session.get(MTC_URL, timeout=15)
        soup, csrf, update_uri = _extract_livewire_meta(res.text, res.url)
        snap_str, snap_dict = _find_component_snapshot(soup, "pages.mtc-data-toko")

        if snap_str and not _find_component_snapshot(soup, "auth.login")[0]:
            self.csrf = csrf
            self.update_uri = update_uri
            self.logged_nik = nik
            self._refresh_meta_from_mtc(soup, snap_dict)
            return soup, snap_str, snap_dict, res.text

        # Belum login -> lakukan autentikasi Livewire 3 (auth.login)
        if not _find_component_snapshot(soup, "auth.login")[0]:
            res_login = self.session.get(LOGIN_URL, timeout=15)
            soup_login, csrf_l, uri_l = _extract_livewire_meta(res_login.text, res_login.url)
            login_url_ref = res_login.url
        else:
            soup_login, csrf_l, uri_l = soup, csrf, update_uri
            login_url_ref = res.url

        self.csrf = csrf_l
        self.update_uri = uri_l
        login_snap_str, _ = _find_component_snapshot(soup_login, "auth.login")

        if login_snap_str:
            _, login_snap_dict, login_effects = self._post_livewire(
                login_snap_str,
                updates={"username": str(nik).strip(), "password": str(password), "remember": False},
                calls=[{"path": "", "method": "login", "params": []}],
                referer=login_url_ref,
            )
            err_login = _extract_errors_from_livewire(login_snap_dict, login_effects)
            if err_login and not login_effects.get("redirect"):
                raise RuntimeError(f"Login Web REG3 gagal:\n{err_login}")
        else:
            form = soup_login.find("form")
            if not form:
                raise RuntimeError("Halaman login Web REG3 tidak dikenali.")
            action_url = urljoin(login_url_ref, form.get("action") or "")
            payload_form = {"_token": csrf_l}
            for inp in form.find_all("input"):
                nm = inp.get("name")
                if not nm:
                    continue
                t_in = (inp.get("type") or "text").lower()
                if t_in == "hidden":
                    payload_form[nm] = inp.get("value", "")
                elif t_in == "password":
                    payload_form[nm] = password
                elif t_in in ("text", "email"):
                    payload_form[nm] = nik
            self.session.post(action_url, data=payload_form, timeout=15)

        res_after = self.session.get(MTC_URL, timeout=15)
        soup2, csrf2, uri2 = _extract_livewire_meta(res_after.text, res_after.url)
        snap_str2, snap_dict2 = _find_component_snapshot(soup2, "pages.mtc-data-toko")
        if not snap_str2:
            raise RuntimeError("Login Web REG3 gagal (NIK atau Password REG3 salah).")

        self.csrf = csrf2
        self.update_uri = uri2
        self.logged_nik = nik
        self._refresh_meta_from_mtc(soup2, snap_dict2)
        return soup2, snap_str2, snap_dict2, res_after.text

    def _refresh_meta_from_mtc(self, soup, snap_dict):
        nm = _extract_logged_name(soup, snap_dict)
        if nm:
            self.logged_name = nm
        users_live = _extract_users_from_soup(soup)
        if users_live:
            self.users_cache = users_live

    def cek_data_toko_tanggal(self, nik, password, kode_toko, tanggal_ymd):
        """Cek apakah kode_toko sudah diinput pada tanggal_ymd di Web REG3."""
        kode_u = _parse_toko_code(kode_toko)
        with self.lock:
            _, snap_str, _snap_dict, html_awal = self._fetch_mtc_page(nik, password)

            hasil = {
                "ok": True,
                "logged_name": self.logged_name,
                "users": list(self.users_cache),
                "found": False,
                "record": None,
                "all_matches": [],
                "status_options": list(DEFAULT_STATUS_OPTIONS),
            }
            if not kode_u:
                return hasil

            dt_obj = datetime.strptime(tanggal_ymd, "%Y-%m-%d")
            updates_filter = {
                "filter_tanggal": dt_obj.strftime("%d"),
                "filter_bulan": dt_obj.strftime("%m"),
                "filter_tahun": dt_obj.strftime("%Y"),
                "perPage": "all",
                "search": kode_u,
            }
            snap_str, _snap_dict, effects = self._post_livewire(snap_str, updates=updates_filter, calls=[])
            html_table = effects.get("html") or html_awal
            rows = _parse_table_rows(html_table)

            matches = [r for r in rows if r["kdtk"].upper() == kode_u]
            hasil["all_matches"] = matches
            if not matches:
                return hasil

            proses_rows = [r for r in matches if "PROSES" in r["status"]]
            target_row = proses_rows[0] if proses_rows else matches[0]
            hasil["found"] = True
            hasil["record"] = dict(target_row)

            edit_key = target_row.get("edit_key")
            if edit_key:
                try:
                    _, ed_snap_dict, ed_effects = self._post_livewire(
                        snap_str,
                        updates={},
                        calls=[
                            {
                                "path": "",
                                "method": "editData",
                                "params": [edit_key["kdtk"], edit_key["tanggal"], edit_key["pic1"]],
                            }
                        ],
                    )
                    ed_data = (ed_snap_dict or {}).get("data", {})
                    if ed_data:
                        hasil["record"]["snapshot_data"] = {
                            "gudang": str(ed_data.get("gudang") or target_row.get("kdcab") or ""),
                            "kdtk": str(ed_data.get("kdtk") or target_row.get("kdtk") or ""),
                            "tanggal": str(ed_data.get("tanggal") or edit_key["tanggal"] or tanggal_ymd),
                            "pic1": str(ed_data.get("pic1") or target_row.get("pic1") or ""),
                            "pic2": str(ed_data.get("pic2") or ""),
                            "pic3": str(ed_data.get("pic3") or ""),
                            "jenisTugas": str(ed_data.get("jenisTugas") or "Replikasi"),
                            "tugas": str(ed_data.get("tugas") or target_row.get("tugas") or ""),
                            "ibdata1": str(ed_data.get("ibdata1") or ""),
                            "satuanData1": str(ed_data.get("satuanData1") or "MB"),
                            "ibdata2": str(ed_data.get("ibdata2") or ""),
                            "satuanData2": str(ed_data.get("satuanData2") or "MB"),
                            "keterangan": str(ed_data.get("keterangan") or target_row.get("keterangan") or ""),
                            "keterangan2": str(ed_data.get("keterangan2") or target_row.get("keterangan2") or ""),
                            "statusKerjakan": str(ed_data.get("statusKerjakan") or ""),
                        }
                    opts = _extract_status_options(ed_effects.get("html", ""))
                    if opts:
                        hasil["status_options"] = opts
                except Exception:
                    pass

            return hasil

    def simpan_data_baru(self, nik, password, form_data):
        """Input data maintenance baru ke Web REG3 via Livewire 3."""
        with self.lock:
            _, snap_str, snap_dict, _ = self._fetch_mtc_page(nik, password)

            # 1. Buka modal mode BARU
            snap_str, snap_dict, _ = self._post_livewire(
                snap_str,
                updates={},
                calls=[{"path": "", "method": "openCreateModal", "params": []}],
            )

            # 2. Pilih cabang lewat method Livewire pilihCabang(kdcab, namaCabang)
            kdcab = form_data["kdcab"]
            nama_cabang = CABANG_BY_CODE.get(kdcab, form_data.get("nama_cabang", ""))
            snap_str, snap_dict, fx_cab = self._post_livewire(
                snap_str,
                updates={},
                calls=[{"path": "", "method": "pilihCabang", "params": [kdcab, nama_cabang]}],
            )

            # 3. Pilih toko lewat dropdown Livewire (cari di HTML hasil pilihCabang, lalu filter searchToko)
            kode_toko = form_data["kdtk"]
            toko_full = form_data.get("toko_full") or kode_toko
            method_toko, args_toko = _find_toko_click_call(fx_cab.get("html", ""), kode_toko)
            if not method_toko:
                snap_str, snap_dict, fx_toko = self._post_livewire(
                    snap_str,
                    updates={"searchToko": kode_toko},
                    calls=[],
                )
                method_toko, args_toko = _find_toko_click_call(fx_toko.get("html", ""), kode_toko)

            toko_terpilih_via_click = False
            if method_toko and args_toko:
                snap_str, snap_dict, _ = self._post_livewire(
                    snap_str,
                    updates={},
                    calls=[{"path": "", "method": method_toko, "params": args_toko}],
                )
                toko_terpilih_via_click = True

            # Cek state snapshot setelah pilihCabang & pilihToko agar tidak mengirim ulang 'gudang'
            # (mengirim ulang 'gudang' di updates dapat memicu hook updatedGudang() yang mereset kdtk & searchToko)
            snap_data_now = (snap_dict or {}).get("data", {})
            gudang_server = str(snap_data_now.get("gudang") or "").strip().upper()
            kdtk_server = str(snap_data_now.get("kdtk") or "").strip().upper()
            search_toko_server = str(snap_data_now.get("searchToko") or "").strip()

            updates_save = {}
            if gudang_server != kdcab:
                updates_save["gudang"] = kdcab
            if not kdtk_server:
                updates_save["kdtk"] = kode_toko
            if not search_toko_server and not toko_terpilih_via_click:
                updates_save["searchToko"] = toko_full

            updates_save.update(
                {
                    "tanggal": form_data["tanggal"],
                    "pic2": form_data.get("pic2", ""),
                    "pic3": form_data.get("pic3", ""),
                    "jenisTugas": form_data["jenisTugas"],
                    "tugas": form_data["tugas"],
                    "ibdata1": form_data.get("ibdata1", ""),
                    "satuanData1": form_data.get("satuanData1", "MB"),
                    "ibdata2": form_data.get("ibdata2", ""),
                    "satuanData2": form_data.get("satuanData2", "MB"),
                    "keterangan": form_data["keterangan"],
                    "keterangan2": form_data.get("keterangan2", ""),
                }
            )

            final_snap_str, final_snap, final_fx = self._post_livewire(
                snap_str,
                updates=updates_save,
                calls=[{"path": "", "method": "saveData", "params": []}],
            )

            err_msg = _extract_errors_from_livewire(final_snap, final_fx)
            if err_msg:
                if "toko" in err_msg.lower() or "kdtk" in err_msg.lower():
                    status_dd = "ketemu" if toko_terpilih_via_click else "tidak ada di cabang ini"
                    info_det = f"\n({kdcab} / {kode_toko}: {status_dd})"
                    return False, err_msg + info_det
                return False, err_msg

            # Jika user memilih status SELESAI saat input baru, lanjutkan update statusKerjakan via editData -> saveData
            desired_status = form_data.get("statusKerjakan", "")
            if _is_status_selesai(desired_status):
                pic1_baru = str(
                    (final_snap or {}).get("data", {}).get("pic1")
                    or self.logged_name
                    or form_data.get("pic1")
                    or ""
                ).strip()
                try:
                    ed_snap_str, ed_snap, ed_fx = self._post_livewire(
                        final_snap_str,
                        updates={},
                        calls=[
                            {
                                "path": "",
                                "method": "editData",
                                "params": [kode_toko, form_data["tanggal"], pic1_baru],
                            }
                        ],
                    )
                    err_ed = _extract_errors_from_livewire(ed_snap, ed_fx)
                    if err_ed:
                        # Refresh halaman 1x lalu coba editData lagi
                        _, fresh_snap_str, _, _ = self._fetch_mtc_page(nik, password)
                        ed_snap_str, ed_snap, ed_fx = self._post_livewire(
                            fresh_snap_str,
                            updates={},
                            calls=[
                                {
                                    "path": "",
                                    "method": "editData",
                                    "params": [kode_toko, form_data["tanggal"], pic1_baru],
                                }
                            ],
                        )

                    resolved_selesai = _resolve_status_value(desired_status, ed_fx.get("html", ""))
                    _, st_snap, st_fx = self._post_livewire(
                        ed_snap_str,
                        updates={"statusKerjakan": resolved_selesai},
                        calls=[{"path": "", "method": "saveData", "params": []}],
                    )
                    err_st = _extract_errors_from_livewire(st_snap, st_fx)
                    if err_st:
                        return True, f"Data {kode_toko} tersimpan, namun update status SELESAI gagal: {err_st}"
                    ok_msg = _extract_success_message(st_fx) or f"Data maintenance {kode_toko} berhasil disimpan (SELESAI)!"
                    return True, ok_msg
                except Exception as exc_st:
                    return True, f"Data {kode_toko} tersimpan, namun update status SELESAI gagal: {exc_st}"

            ok_msg = _extract_success_message(final_fx) or f"Data maintenance {kode_toko} berhasil disimpan (BELUM / PROSES)!"
            return True, ok_msg

    def simpan_data_edit(self, nik, password, edit_key, form_data):
        """Update / lanjutkan data maintenance hari ini (PIC 2 / PIC 3 / Status) via Livewire 3."""
        with self.lock:
            _, snap_str, _, _ = self._fetch_mtc_page(nik, password)

            snap_str, ed_snap, ed_fx = self._post_livewire(
                snap_str,
                updates={},
                calls=[
                    {
                        "path": "",
                        "method": "editData",
                        "params": [edit_key["kdtk"], edit_key["tanggal"], edit_key["pic1"]],
                    }
                ],
            )
            err_open = _extract_errors_from_livewire(ed_snap, ed_fx)
            if err_open:
                return False, f"Gagal membuka data lama untuk update:\n{err_open}"

            updates_save = {
                "pic2": form_data.get("pic2", ""),
                "pic3": form_data.get("pic3", ""),
                "jenisTugas": form_data["jenisTugas"],
                "tugas": form_data["tugas"],
                "ibdata1": form_data.get("ibdata1", ""),
                "satuanData1": form_data.get("satuanData1", "MB"),
                "ibdata2": form_data.get("ibdata2", ""),
                "satuanData2": form_data.get("satuanData2", "MB"),
                "keterangan": form_data["keterangan"],
                "keterangan2": form_data.get("keterangan2", ""),
            }
            if form_data.get("statusKerjakan") is not None and form_data.get("statusKerjakan") != "":
                updates_save["statusKerjakan"] = _resolve_status_value(
                    form_data["statusKerjakan"],
                    html_fragment=ed_fx.get("html", ""),
                )

            _, final_snap, final_fx = self._post_livewire(
                snap_str,
                updates=updates_save,
                calls=[{"path": "", "method": "saveData", "params": []}],
            )

            err_msg = _extract_errors_from_livewire(final_snap, final_fx)
            if err_msg:
                return False, err_msg

            ok_msg = _extract_success_message(final_fx) or f"Data maintenance {edit_key['kdtk']} berhasil diperbarui di Web REG3!"
            return True, ok_msg


class WebReg3Handler:
    """Popup CustomTkinter untuk input & lanjutkan data maintenance ke Web REG3."""

    def __init__(self, app):
        self.app = app
        existing = getattr(app, "_reg3_client", None)
        if existing is None or not isinstance(existing, Reg3Client):
            baru = Reg3Client()
            if existing is not None:
                # Pertahankan sesi login REG3 saat modul web_reg3 di-hot-reload
                for attr in ("session", "csrf", "update_uri", "logged_nik", "logged_name", "users_cache"):
                    if hasattr(existing, attr):
                        setattr(baru, attr, getattr(existing, attr))
            app._reg3_client = baru
        self.client = app._reg3_client

    def _ambil_nik_program(self):
        return str((getattr(self.app, "kredensial", {}) or {}).get("user", "") or "").strip()

    def _ambil_nik_login(self):
        cfg = getattr(self.app, "config_data", {}) or {}
        nik_reg3 = str(cfg.get("reg3_nik", "") or "").strip()
        if nik_reg3:
            return nik_reg3
        return self._ambil_nik_program()

    def _simpan_nik_reg3(self, nik_baru):
        self.app.config_data["reg3_nik"] = str(nik_baru or "").strip()
        self.app.save_config()

    def _ambil_nama_login(self):
        if self.client.logged_name:
            return self.client.logged_name
        return str(getattr(self.app, "nama_user", "") or self._ambil_nik_login() or "USER").strip().upper()

    def _ambil_password_reg3(self):
        raw = str((getattr(self.app, "config_data", {}) or {}).get("reg3_password", "") or "")
        return security_store.decrypt_secret(raw)

    def _simpan_password_reg3(self, password_baru):
        self.app.config_data["reg3_password"] = str(password_baru or "")
        self.app.save_config()

    def _reset_sesi_reg3(self):
        with self.client.lock:
            self.client.session.cookies.clear()
            self.client.csrf = ""
            self.client.logged_nik = ""
            self.client.logged_name = ""

    def _load_ket_by_tugas(self):
        raw = (getattr(self.app, "config_data", {}) or {}).get("reg3_ket_by_tugas")
        if not isinstance(raw, dict):
            return {}
        return {str(k).strip(): str(v).strip() for k, v in raw.items() if str(k).strip() and str(v).strip()}

    def _save_ket_by_tugas(self, mapping):
        self.app.config_data["reg3_ket_by_tugas"] = dict(mapping or {})
        self.app.save_config()

    def _load_nonrep_store(self):
        cfg = getattr(self.app, "config_data", {}) or {}
        if "reg3_nonrep_items" not in cfg:
            items = list(DEFAULT_NONREP_ITEMS)
            pinned = list(DEFAULT_NONREP_PINNED)
            return items, pinned
        raw_items = cfg.get("reg3_nonrep_items")
        raw_pinned = cfg.get("reg3_nonrep_pinned")
        items = []
        if isinstance(raw_items, list):
            for x in raw_items:
                t = str(x or "").strip()
                if t and t not in items:
                    items.append(t)
        pinned = []
        if isinstance(raw_pinned, list):
            for x in raw_pinned:
                t = str(x or "").strip()
                if t and t in items and t not in pinned:
                    pinned.append(t)
        return items, pinned

    def _save_nonrep_store(self, items, pinned):
        self.app.config_data["reg3_nonrep_items"] = list(items)
        self.app.config_data["reg3_nonrep_pinned"] = list(pinned)
        self.app.save_config()

    def _set_entry(self, entry, text, state_after="normal"):
        entry.configure(state="normal")
        entry.delete(0, "end")
        if text:
            entry.insert(0, str(text))
        entry.configure(state=state_after)

    def _set_textbox(self, box, text):
        box.delete("1.0", "end")
        if text:
            box.insert("1.0", str(text))

    def _pilih_label_cabang(self, kdcab):
        k_u = str(kdcab or "").strip().upper()
        if k_u in CABANG_BY_CODE:
            return f"{k_u} - {CABANG_BY_CODE[k_u]}"
        return ""

    def _cocokkan_user(self, raw_val, users_list):
        val = str(raw_val or "").strip()
        if not val or val == USER_PLACEHOLDER:
            return ""
        val_u = _norm_name(val)
        for u in users_list:
            if _norm_name(u) == val_u:
                return u
        cocok = [u for u in users_list if val_u in _norm_name(u)]
        if len(cocok) == 1:
            return cocok[0]
        return None

    def _hitung_pic_lanjutan(self, pic1_existing, pic2_existing, pic3_existing, user_login, users_list):
        """
        Aturan pengisian bertingkat saat melanjutkan data PROSES hari ini:
        1. Jika PIC 1 == user login -> biarkan PIC 2 & PIC 3 sesuai data web.
        2. Jika user login sudah ada di PIC 2 / PIC 3 -> pertahankan posisinya.
        3. Jika PIC 2 kosong -> isi PIC 2 dengan user login.
        4. Jika PIC 2 terisi orang lain & PIC 3 kosong -> isi PIC 3 dengan user login.
        """
        u_match = self._cocokkan_user(user_login, users_list) or user_login
        u_norm = _norm_name(u_match)
        p1_norm = _norm_name(pic1_existing)
        p2_norm = _norm_name(pic2_existing)
        p3_norm = _norm_name(pic3_existing)

        new_p2 = pic2_existing.strip()
        new_p3 = pic3_existing.strip()
        slot_auto = ""

        if not u_norm or p1_norm == u_norm:
            return new_p2, new_p3, slot_auto
        if p2_norm == u_norm or p3_norm == u_norm:
            return new_p2, new_p3, slot_auto

        if not new_p2:
            new_p2 = u_match
            slot_auto = "PIC 2"
        elif not new_p3:
            new_p3 = u_match
            slot_auto = "PIC 3"
        return new_p2, new_p3, slot_auto

    def tampilkan_popup_input(self, no_komplain=None, data_tiket=None):
        is_mode_co = bool(no_komplain or data_tiket)
        data_tiket = dict(data_tiket or {})

        win = ctk.CTkToplevel(self.app)
        win.title("Input Web REG3 - Maintenance Data Toko")

        self.app.update_idletasks()
        scr_w = max(900, int(win.winfo_screenwidth()))
        scr_h = max(650, int(win.winfo_screenheight()))
        w_w = min(680, max(580, int(scr_w * 0.48)))
        w_h = min(700, max(540, int(scr_h * 0.80)))

        if hasattr(self.app, "posisikan_popup_samping_compact"):
            self.app.posisikan_popup_samping_compact(win, w_w, w_h)
        else:
            try:
                ref_x = self.app.winfo_x() if self.app.winfo_ismapped() else 40
                ref_y = self.app.winfo_y() if self.app.winfo_ismapped() else 40
                ref_w = self.app.winfo_width() if self.app.winfo_ismapped() else w_w
                ref_h = self.app.winfo_height() if self.app.winfo_ismapped() else w_h
                px = ref_x + max(10, (ref_w - w_w) // 2)
                py = ref_y + max(10, (ref_h - w_h) // 2)
            except Exception:
                px, py = 40, 40

            px = max(12, min(px, scr_w - w_w - 12))
            py = max(12, min(py, scr_h - w_h - 36))
            win.geometry(f"{w_w}x{w_h}+{px}+{py}")
        win.minsize(560, 480)
        win.configure(fg_color=theme.T["BG_MAIN"])
        win.transient(self.app)
        win.lift()
        win.focus_force()

        state = {
            "mode": "baru",
            "existing_record": None,
            "edit_key": None,
            "users_list": list(self.client.users_cache or DEFAULT_USERS),
            "status_options": list(DEFAULT_STATUS_OPTIONS),
            "status_label_to_val": {lbl: val for val, lbl in DEFAULT_STATUS_OPTIONS},
            "status_val_to_label": {val: lbl for val, lbl in DEFAULT_STATUS_OPTIONS},
            "akun_terbuka": not bool(self._ambil_password_reg3()),
            "check_token": 0,
            "submitting": False,
            "default_co_ket": "",
            "default_kdcab": "",
            "default_toko_full": "",
        }

        kode_toko_awal = str(data_tiket.get("kode_toko", "") or "").strip().upper()
        kdcab_awal = str(data_tiket.get("kdcab", "") or data_tiket.get("cabang_relasi", "") or "").strip().upper()
        nama_toko_awal = str(data_tiket.get("nama_toko", "") or data_tiket.get("nama_toko_asal", "") or "").strip()
        if not nama_toko_awal and kode_toko_awal:
            cached = getattr(self.app, "_store_info_cache", {}).get(kode_toko_awal)
            if isinstance(cached, dict):
                if not kdcab_awal:
                    kdcab_awal = str(cached.get("kdcab", "") or "").strip().upper()
                nama_toko_awal = str(cached.get("nama", "") or "").strip()

        toko_full_awal = f"{kode_toko_awal} - {nama_toko_awal}" if (kode_toko_awal and nama_toko_awal and nama_toko_awal != "-") else kode_toko_awal
        state["default_kdcab"] = kdcab_awal
        state["default_toko_full"] = toko_full_awal

        if is_mode_co:
            desk_raw = re.sub(r"\s+", " ", str(data_tiket.get("deskripsi", "") or "").strip())
            if desk_raw.startswith("(") and "tidak terdeteksi" in desk_raw.lower():
                desk_raw = str(data_tiket.get("masalah", "") or "").strip()
            pref_co = f"CO {no_komplain} | {desk_raw}" if no_komplain else desk_raw
            if len(pref_co) > 200:
                pref_co = pref_co[:197].rstrip() + "..."
            state["default_co_ket"] = pref_co

        # 1. HEADER
        header = ctk.CTkFrame(win, fg_color=theme.T["BG_CARD"], corner_radius=0, height=50)
        header.pack(fill="x", side="top")
        header.pack_propagate(False)

        ctk.CTkLabel(
            header,
            text="🌐  INPUT DATA MAINTENANCE (WEB REG3)",
            font=theme.get_font(self.app, size=13, weight="bold"),
            text_color=theme.T["INFO_TEXT"],
        ).pack(side="left", padx=(14, 8), pady=12)

        badge_text = f"CO: {no_komplain}" if is_mode_co else "📋 NON-CO"
        badge_fg = theme.T["WARNING_BG"] if is_mode_co else theme.T["INFO_BG"]
        badge_tc = theme.T["WARNING_TEXT"] if is_mode_co else theme.T["INFO_TEXT"]
        ctk.CTkLabel(
            header,
            text=f" {badge_text} ",
            fg_color=badge_fg,
            text_color=badge_tc,
            corner_radius=6,
            font=theme.get_font(self.app, size=11, weight="bold"),
        ).pack(side="left", padx=4, pady=13)

        btn_toggle_akun = ctk.CTkButton(
            header,
            text="🔑 Akun REG3",
            width=102,
            height=28,
            fg_color=theme.T["BG_ELEVATED"],
            hover_color=theme.T["BG_HOVER"],
            text_color=theme.T["WARNING_TEXT"],
            border_width=1,
            border_color=theme.T["WARNING_BORDER"] if state["akun_terbuka"] else theme.T["BORDER_DEFAULT"],
            font=theme.get_font(self.app, size=11, weight="bold"),
        )
        btn_toggle_akun.pack(side="right", padx=14, pady=11)

        # 2. FOOTER (di-pack side="bottom" duluan agar tidak terpotong di non-fullscreen)
        footer = ctk.CTkFrame(win, fg_color=theme.T["BG_CARD"], corner_radius=0)
        footer.pack(fill="x", side="bottom")

        row_footer = ctk.CTkFrame(footer, fg_color="transparent")
        row_footer.pack(fill="x", padx=14, pady=10)
        row_footer.columnconfigure(0, weight=1)
        row_footer.columnconfigure(1, weight=2)

        btn_batal = ctk.CTkButton(
            row_footer,
            text="BATAL",
            height=36,
            fg_color="transparent",
            border_width=1,
            border_color=theme.T["BORDER_DEFAULT"],
            text_color=theme.T["TEXT_PRIMARY"],
            hover_color=theme.T["BG_HOVER"],
            font=theme.get_font(self.app, size=11, weight="bold"),
            command=win.destroy,
        )
        btn_batal.grid(row=0, column=0, padx=(0, 6), sticky="ew")

        btn_simpan = ctk.CTkButton(
            row_footer,
            text="💾  SIMPAN KE WEB REG3",
            height=36,
            fg_color=theme.T["SUCCESS"],
            text_color=theme.T["TEXT_ON_SOLID"],
            hover_color=theme.T["SUCCESS_HOVER"],
            font=theme.get_font(self.app, size=11, weight="bold"),
        )
        btn_simpan.grid(row=0, column=1, padx=(6, 0), sticky="ew")

        # 3. BODY SCROLLABLE
        scroll = ctk.CTkScrollableFrame(win, fg_color="transparent")
        scroll.pack(fill="both", expand=True, padx=14, pady=(6, 6))

        def _sync_scroll_layout():
            try:
                if win.winfo_exists():
                    win.update_idletasks()
                    canvas = getattr(scroll, "_parent_canvas", None)
                    if canvas is not None:
                        canvas.configure(scrollregion=canvas.bbox("all"))
            except Exception:
                pass

        # 3B. BAR AKUN REG3 (COLLAPSIBLE — pack `after=header` agar valid untuk direct sibling di win)
        bar_akun = ctk.CTkFrame(
            win,
            fg_color=theme.T["BG_SURFACE"],
            corner_radius=8,
            border_width=1,
            border_color=theme.T["WARNING_BORDER"],
        )

        row_ak = ctk.CTkFrame(bar_akun, fg_color="transparent")
        row_ak.pack(fill="x", padx=10, pady=8)

        ctk.CTkLabel(row_ak, text="NIK:", font=theme.get_font(self.app, size=11, weight="bold"), text_color=theme.T["TEXT_MUTED"]).pack(side="left", padx=(0, 4))
        ent_nik_reg = ctk.CTkEntry(row_ak, width=115, height=28, fg_color=theme.T["BG_INPUT"], text_color=theme.T["TEXT_PRIMARY"], border_color=theme.T["BORDER_DEFAULT"], font=theme.get_font(self.app, size=11, weight="bold"))
        ent_nik_reg.insert(0, self._ambil_nik_login())
        ent_nik_reg.pack(side="left", padx=(0, 10))

        ctk.CTkLabel(row_ak, text="Password REG3:", font=theme.get_font(self.app, size=11, weight="bold"), text_color=theme.T["TEXT_MUTED"]).pack(side="left", padx=(0, 4))
        ent_pass_reg = ctk.CTkEntry(row_ak, height=28, show="•", fg_color=theme.T["BG_INPUT"], text_color=theme.T["TEXT_PRIMARY"], border_color=theme.T["BORDER_DEFAULT"], placeholder_text="Password web REG3...")
        ent_pass_reg.insert(0, self._ambil_password_reg3())
        ent_pass_reg.pack(side="left", fill="x", expand=True, padx=(0, 4))

        pass_vis = {"show": False}

        def toggle_pw():
            pass_vis["show"] = not pass_vis["show"]
            ent_pass_reg.configure(show="" if pass_vis["show"] else "•")
            btn_eye.configure(text="🙈" if pass_vis["show"] else "👁")

        btn_eye = ctk.CTkButton(row_ak, text="👁", width=32, height=28, fg_color=theme.T["BG_ELEVATED"], hover_color=theme.T["BG_HOVER"], command=toggle_pw)
        btn_eye.pack(side="left", padx=(0, 4))

        # 3C. BANNER PERINGATAN NIK WEB REG3 TIDAK SESUAI LOGIN PROGRAM + KELAP-KELIP TOMBOL AKUN REG3
        bar_nik_mismatch = ctk.CTkFrame(
            win,
            fg_color=theme.T["DANGER_BG"],
            corner_radius=8,
            border_width=1,
            border_color=theme.T["DANGER_BORDER"],
        )
        lbl_nik_mismatch = ctk.CTkLabel(
            bar_nik_mismatch,
            text="",
            font=theme.get_font(self.app, size=11, weight="bold"),
            text_color=theme.T["DANGER_TEXT"],
            anchor="w",
            justify="left",
            wraplength=580,
        )
        lbl_nik_mismatch.pack(fill="x", padx=10, pady=6)

        nik_blink_state = {"aktif": False, "step": 0, "after_id": None}

        def _hentikan_kelip_akun():
            aid = nik_blink_state.get("after_id")
            if aid is not None:
                try:
                    win.after_cancel(aid)
                except Exception:
                    pass
                nik_blink_state["after_id"] = None
            nik_blink_state["aktif"] = False
            if win.winfo_exists() and btn_toggle_akun.winfo_exists():
                btn_toggle_akun.configure(
                    fg_color=theme.T["BG_ELEVATED"],
                    text_color=theme.T["WARNING_TEXT"],
                    hover_color=theme.T["BG_HOVER"],
                    border_width=1,
                    border_color=theme.T["WARNING_BORDER"] if state["akun_terbuka"] else theme.T["BORDER_DEFAULT"],
                )

        def _warna_kelip_akun(step):
            return theme.PULSE_WARN[int(step) % len(theme.PULSE_WARN)]

        def _loop_kelip_akun():
            nik_blink_state["after_id"] = None
            if (not nik_blink_state["aktif"]) or (not win.winfo_exists()) or (not btn_toggle_akun.winfo_exists()):
                return
            fg_c, tc_c, hov_c, brd_c = _warna_kelip_akun(nik_blink_state["step"])
            nik_blink_state["step"] = (nik_blink_state["step"] + 1) % len(theme.PULSE_WARN)
            btn_toggle_akun.configure(
                fg_color=fg_c,
                text_color=tc_c,
                hover_color=hov_c,
                border_width=1,
                border_color=brd_c,
            )
            nik_blink_state["after_id"] = win.after(theme.PULSE_INTERVAL_MS, _loop_kelip_akun)

        def _mulai_kelip_akun():
            if not nik_blink_state["aktif"]:
                nik_blink_state["aktif"] = True
                nik_blink_state["step"] = 0
                _loop_kelip_akun()

        def _tutup_win_bersih():
            _hentikan_kelip_akun()
            if win.winfo_exists():
                win.destroy()

        win.protocol("WM_DELETE_WINDOW", _tutup_win_bersih)
        btn_batal.configure(command=_tutup_win_bersih)

        def _posisi_pack_banner_nik():
            if not bar_nik_mismatch.winfo_exists():
                return
            anchor_w = bar_akun if (state["akun_terbuka"] and bar_akun.winfo_manager()) else header
            if bar_nik_mismatch.winfo_manager():
                bar_nik_mismatch.pack_forget()
            bar_nik_mismatch.pack(fill="x", side="top", padx=14, pady=(6, 0), after=anchor_w)

        def cek_kesesuaian_nik_web(tampilkan_toast=False):
            nik_prog = self._ambil_nik_program()
            nik_web = ent_nik_reg.get().strip() or self._ambil_nik_login()
            mismatch = bool(nik_prog and nik_web.upper() != nik_prog.upper())
            if mismatch:
                lbl_nik_mismatch.configure(
                    text=(
                        f"⚠ NIK login web tidak sesuai! "
                        f"(Web REG3: {nik_web or '-'} ≠ Login Program: {nik_prog}) "
                        f"— Klik tombol Akun REG3 untuk menyesuaikan."
                    )
                )
                _posisi_pack_banner_nik()
                _mulai_kelip_akun()
                if tampilkan_toast:
                    self.app.tampilkan_toast_kecil(
                        f"NIK login web tidak sesuai ({nik_web or '-'} ≠ {nik_prog})", 3200, "error"
                    )
            else:
                if bar_nik_mismatch.winfo_manager():
                    bar_nik_mismatch.pack_forget()
                _hentikan_kelip_akun()
            _sync_scroll_layout()
            return (not mismatch), nik_web, nik_prog

        def simpan_akun_reg():
            nik_baru = ent_nik_reg.get().strip()
            pwd = ent_pass_reg.get()
            if not nik_baru:
                self.app.tampilkan_popup_modern("Akun REG3", "NIK REG3 tidak boleh kosong.", "warning")
                return
            if not pwd:
                self.app.tampilkan_popup_modern("Akun REG3", "Password REG3 tidak boleh kosong.", "warning")
                return
            self._simpan_nik_reg3(nik_baru)
            self._simpan_password_reg3(pwd)
            self._reset_sesi_reg3()
            sesuai_nik, nik_w, nik_p = cek_kesesuaian_nik_web(tampilkan_toast=False)
            if not sesuai_nik:
                self.app.tampilkan_toast_kecil(
                    f"NIK login web tidak sesuai ({nik_w} ≠ {nik_p})! Sesuaikan NIK di Akun REG3.", 3200, "error"
                )
                return
            toggle_bar_akun(force=False)
            self.app.tampilkan_toast_kecil(f"Akun Web REG3 ({nik_baru}) tersimpan di config.json", 2200, "success")
            kode_now = _parse_toko_code(ent_toko.get())
            if kode_now:
                mulai_cek_reg3(kode_now)

        ctk.CTkButton(
            row_ak,
            text="💾 Simpan",
            width=78,
            height=28,
            fg_color=theme.T["SUCCESS"],
            text_color=theme.T["TEXT_ON_SOLID"],
            hover_color=theme.T["SUCCESS_HOVER"],
            font=theme.get_font(self.app, size=11, weight="bold"),
            command=simpan_akun_reg,
        ).pack(side="left")

        ent_nik_reg.bind("<KeyRelease>", lambda _e: cek_kesesuaian_nik_web(tampilkan_toast=False))

        def toggle_bar_akun(force=None):
            if force is None:
                state["akun_terbuka"] = not state["akun_terbuka"]
            else:
                state["akun_terbuka"] = bool(force)
            if state["akun_terbuka"]:
                if not bar_akun.winfo_manager():
                    bar_akun.pack(fill="x", side="top", padx=14, pady=(8, 0), after=header)
                if not nik_blink_state["aktif"]:
                    btn_toggle_akun.configure(border_color=theme.T["WARNING_BORDER"])
                try:
                    ent_nik_reg.focus_set()
                except Exception:
                    pass
            else:
                if bar_akun.winfo_manager():
                    bar_akun.pack_forget()
                if not nik_blink_state["aktif"]:
                    btn_toggle_akun.configure(border_color=theme.T["BORDER_DEFAULT"])
            if bar_nik_mismatch.winfo_manager():
                _posisi_pack_banner_nik()
            _sync_scroll_layout()

        btn_toggle_akun.configure(command=toggle_bar_akun)
        if state["akun_terbuka"]:
            bar_akun.pack(fill="x", side="top", padx=14, pady=(8, 0), after=header)

        # 4A. BAR CARI TOKO CEPAT (KHUSUS MODE NON-CO)
        ent_cari_toko = None
        lbl_cari_status = None
        if not is_mode_co:
            box_cari = ctk.CTkFrame(
                scroll,
                fg_color=theme.T["BG_CARD"],
                corner_radius=8,
                border_width=1,
                border_color=theme.T["BORDER_SUBTLE"],
            )
            box_cari.pack(fill="x", pady=(2, 8))

            row_c = ctk.CTkFrame(box_cari, fg_color="transparent")
            row_c.pack(fill="x", padx=10, pady=8)

            ctk.CTkLabel(
                row_c,
                text="Kode Toko:",
                font=theme.get_font(self.app, size=11, weight="bold"),
                text_color=theme.T["INFO_TEXT"],
            ).pack(side="left", padx=(0, 6))

            ent_cari_toko = ctk.CTkEntry(
                row_c,
                width=120,
                height=30,
                fg_color=theme.T["BG_INPUT"],
                text_color=theme.T["TEXT_PRIMARY"],
                border_color=theme.T["BORDER_DEFAULT"],
                placeholder_text="Mis. TQZM",
                font=theme.get_font(self.app, size=12, weight="bold"),
            )
            ent_cari_toko.pack(side="left", padx=(0, 6))

            btn_cek_toko = ctk.CTkButton(
                row_c,
                text="🔍 CEK",
                width=72,
                height=30,
                fg_color=theme.T["ACCENT"],
                text_color=theme.T["TEXT_ON_SOLID"],
                hover_color=theme.T["ACCENT_HOVER"],
                font=theme.get_font(self.app, size=11, weight="bold"),
            )
            btn_cek_toko.pack(side="left", padx=(0, 10))

            lbl_cari_status = ctk.CTkLabel(
                row_c,
                text="Ketik kode toko lalu Enter untuk auto-isi cabang & cek data hari ini",
                font=theme.get_font(self.app, size=11),
                text_color=theme.T["TEXT_MUTED"],
                anchor="w",
                justify="left",
                wraplength=290,
            )
            lbl_cari_status.pack(side="left", fill="x", expand=True)

        # 4B. BANNER DETEKSI DATA HARI INI (DINAMIS — langsung di scroll tanpa wrapper kosong)
        banner_frame = ctk.CTkFrame(
            scroll,
            fg_color=theme.T["WARNING_BG"],
            corner_radius=8,
            border_width=1,
            border_color=theme.T["WARNING_BORDER"],
        )
        lbl_banner_msg = ctk.CTkLabel(
            banner_frame,
            text="",
            font=theme.get_font(self.app, size=11, weight="bold"),
            text_color=theme.T["WARNING_TEXT"],
            anchor="w",
            justify="left",
            wraplength=580,
        )
        lbl_banner_msg.pack(fill="x", padx=10, pady=(7, 4))

        row_mode_btns = ctk.CTkFrame(banner_frame, fg_color="transparent")
        btn_mode_lanjut = ctk.CTkButton(
            row_mode_btns,
            text="🔄 Lanjutkan di PIC 2",
            height=26,
            fg_color=theme.T["WARNING"],
            text_color=theme.T["TEXT_ON_SOLID"],
            hover_color=theme.T["WARNING_HOVER"],
            font=theme.get_font(self.app, size=11, weight="bold"),
        )
        btn_mode_lanjut.pack(side="left", padx=(0, 6))

        btn_mode_baru = ctk.CTkButton(
            row_mode_btns,
            text="➕ Buat Data Baru",
            height=26,
            fg_color=theme.T["BG_ELEVATED"],
            text_color=theme.T["TEXT_PRIMARY"],
            hover_color=theme.T["BG_HOVER"],
            font=theme.get_font(self.app, size=11, weight="bold"),
        )
        btn_mode_baru.pack(side="left")

        # 4C. GRID 2 KOLOM UTAMA
        grid_main = ctk.CTkFrame(scroll, fg_color="transparent")
        grid_main.pack(fill="x", pady=(2, 4))
        grid_main.columnconfigure(0, weight=1, uniform="reg3_col")
        grid_main.columnconfigure(1, weight=1, uniform="reg3_col")

        # Row 0: Cabang | Toko
        f_cab = ctk.CTkFrame(grid_main, fg_color="transparent")
        f_cab.grid(row=0, column=0, sticky="ew", padx=(0, 6), pady=4)
        ctk.CTkLabel(f_cab, text="Cabang", font=theme.get_font(self.app, size=11, weight="bold"), anchor="w").pack(fill="x")
        cb_cabang = ctk.CTkComboBox(
            f_cab,
            values=CABANG_LABELS,
            height=30,
            fg_color=theme.T["BG_INPUT"],
            border_color=theme.T["BORDER_DEFAULT"],
            button_color=theme.T["BG_ELEVATED"],
            button_hover_color=theme.T["BG_HOVER"],
            text_color=theme.T["TEXT_PRIMARY"],
            dropdown_fg_color=theme.T["BG_SURFACE"],
            dropdown_hover_color=theme.T["BG_HOVER"],
            dropdown_text_color=theme.T["TEXT_PRIMARY"],
            font=theme.get_font(self.app, size=11),
        )
        cab_lbl_awal = self._pilih_label_cabang(kdcab_awal)
        cb_cabang.set(cab_lbl_awal if cab_lbl_awal else "Pilih Cabang...")
        cb_cabang.pack(fill="x", pady=(2, 0))

        f_toko = ctk.CTkFrame(grid_main, fg_color="transparent")
        f_toko.grid(row=0, column=1, sticky="ew", padx=(6, 0), pady=4)
        ctk.CTkLabel(f_toko, text="Toko (Kode - Nama)", font=theme.get_font(self.app, size=11, weight="bold"), anchor="w").pack(fill="x")
        ent_toko = ctk.CTkEntry(
            f_toko,
            height=30,
            fg_color=theme.T["BG_INPUT"],
            text_color=theme.T["TEXT_PRIMARY"],
            border_color=theme.T["BORDER_DEFAULT"],
            placeholder_text="Contoh: TTPC - PANEROKAN",
            font=theme.get_font(self.app, size=11, weight="bold"),
        )
        if toko_full_awal:
            ent_toko.insert(0, toko_full_awal)
        ent_toko.pack(fill="x", pady=(2, 0))

        # Row 1: Tanggal | PIC 1 (Auto)
        f_tgl = ctk.CTkFrame(grid_main, fg_color="transparent")
        f_tgl.grid(row=1, column=0, sticky="ew", padx=(0, 6), pady=4)
        row_tgl_lbl = ctk.CTkFrame(f_tgl, fg_color="transparent")
        row_tgl_lbl.pack(fill="x")
        ctk.CTkLabel(row_tgl_lbl, text="Tanggal (YYYY-MM-DD)", font=theme.get_font(self.app, size=11, weight="bold"), anchor="w").pack(side="left")

        row_tgl_in = ctk.CTkFrame(f_tgl, fg_color="transparent")
        row_tgl_in.pack(fill="x", pady=(2, 0))
        ent_tanggal = ctk.CTkEntry(
            row_tgl_in,
            height=30,
            fg_color=theme.T["BG_INPUT"],
            text_color=theme.T["TEXT_PRIMARY"],
            border_color=theme.T["BORDER_DEFAULT"],
            font=theme.get_font(self.app, size=11, weight="bold"),
        )
        ent_tanggal.insert(0, time.strftime("%Y-%m-%d"))
        ent_tanggal.pack(side="left", fill="x", expand=True, padx=(0, 4))

        btn_recheck_tgl = ctk.CTkButton(
            row_tgl_in,
            text="🔄",
            width=30,
            height=30,
            fg_color=theme.T["BG_ELEVATED"],
            hover_color=theme.T["BG_HOVER"],
            text_color=theme.T["ACCENT_TEXT"],
            font=theme.get_font(self.app, size=11, weight="bold"),
        )
        btn_recheck_tgl.pack(side="left")

        f_pic1 = ctk.CTkFrame(grid_main, fg_color="transparent")
        f_pic1.grid(row=1, column=1, sticky="ew", padx=(6, 0), pady=4)
        lbl_pic1_title = ctk.CTkLabel(f_pic1, text="PIC 1 (Auto)", font=theme.get_font(self.app, size=11, weight="bold"), anchor="w")
        lbl_pic1_title.pack(fill="x")
        ent_pic1 = ctk.CTkEntry(
            f_pic1,
            height=30,
            fg_color=theme.T["BG_INPUT"],
            border_color=theme.T["BORDER_SUBTLE"],
            text_color=theme.T["SUCCESS_TEXT"],
            font=theme.get_font(self.app, size=11, weight="bold"),
        )
        self._set_entry(ent_pic1, self._ambil_nama_login(), state_after="readonly")
        ent_pic1.pack(fill="x", pady=(2, 0))

        # Row 2: PIC 2 | PIC 3
        user_values_init = [USER_PLACEHOLDER] + state["users_list"]

        f_pic2 = ctk.CTkFrame(grid_main, fg_color="transparent")
        f_pic2.grid(row=2, column=0, sticky="ew", padx=(0, 6), pady=4)
        lbl_pic2_title = ctk.CTkLabel(f_pic2, text="PIC 2 (Opsional)", font=theme.get_font(self.app, size=11, weight="bold"), anchor="w")
        lbl_pic2_title.pack(fill="x")
        cb_pic2 = ctk.CTkComboBox(
            f_pic2,
            values=user_values_init,
            height=30,
            fg_color=theme.T["BG_INPUT"],
            border_color=theme.T["BORDER_DEFAULT"],
            button_color=theme.T["BG_ELEVATED"],
            button_hover_color=theme.T["BG_HOVER"],
            text_color=theme.T["TEXT_PRIMARY"],
            dropdown_fg_color=theme.T["BG_SURFACE"],
            dropdown_hover_color=theme.T["BG_HOVER"],
            dropdown_text_color=theme.T["TEXT_PRIMARY"],
            font=theme.get_font(self.app, size=11),
        )
        cb_pic2.set(USER_PLACEHOLDER)
        cb_pic2.pack(fill="x", pady=(2, 0))

        f_pic3 = ctk.CTkFrame(grid_main, fg_color="transparent")
        f_pic3.grid(row=2, column=1, sticky="ew", padx=(6, 0), pady=4)
        lbl_pic3_title = ctk.CTkLabel(f_pic3, text="PIC 3 (Opsional)", font=theme.get_font(self.app, size=11, weight="bold"), anchor="w")
        lbl_pic3_title.pack(fill="x")
        cb_pic3 = ctk.CTkComboBox(
            f_pic3,
            values=user_values_init,
            height=30,
            fg_color=theme.T["BG_INPUT"],
            border_color=theme.T["BORDER_DEFAULT"],
            button_color=theme.T["BG_ELEVATED"],
            button_hover_color=theme.T["BG_HOVER"],
            text_color=theme.T["TEXT_PRIMARY"],
            dropdown_fg_color=theme.T["BG_SURFACE"],
            dropdown_hover_color=theme.T["BG_HOVER"],
            dropdown_text_color=theme.T["TEXT_PRIMARY"],
            font=theme.get_font(self.app, size=11),
        )
        cb_pic3.set(USER_PLACEHOLDER)
        cb_pic3.pack(fill="x", pady=(2, 0))

        # Row 3: Kategori Tugas | Tugas
        f_kat = ctk.CTkFrame(grid_main, fg_color="transparent")
        f_kat.grid(row=3, column=0, sticky="ew", padx=(0, 6), pady=4)
        ctk.CTkLabel(f_kat, text="Kategori Tugas", font=theme.get_font(self.app, size=11, weight="bold"), anchor="w").pack(fill="x")
        opt_kategori = ctk.CTkOptionMenu(
            f_kat,
            values=["POS REPLIKASI", "SIAGA"],
            height=30,
            fg_color=theme.T["BG_INPUT"],
            button_color=theme.T["BG_ELEVATED"],
            button_hover_color=theme.T["BG_HOVER"],
            text_color=theme.T["TEXT_PRIMARY"],
            dropdown_fg_color=theme.T["BG_SURFACE"],
            dropdown_hover_color=theme.T["BG_HOVER"],
            dropdown_text_color=theme.T["TEXT_PRIMARY"],
            font=theme.get_font(self.app, size=11, weight="bold"),
        )
        opt_kategori.set("POS REPLIKASI")
        opt_kategori.pack(fill="x", pady=(2, 0))

        f_tugas = ctk.CTkFrame(grid_main, fg_color="transparent")
        f_tugas.grid(row=3, column=1, sticky="ew", padx=(6, 0), pady=4)
        ctk.CTkLabel(f_tugas, text="Tugas", font=theme.get_font(self.app, size=11, weight="bold"), anchor="w").pack(fill="x")
        opt_tugas = ctk.CTkOptionMenu(
            f_tugas,
            values=[TUGAS_PLACEHOLDER] + TUGAS_LIST,
            height=30,
            fg_color=theme.T["BG_INPUT"],
            button_color=theme.T["BG_ELEVATED"],
            button_hover_color=theme.T["BG_HOVER"],
            text_color=theme.T["TEXT_PRIMARY"],
            dropdown_fg_color=theme.T["BG_SURFACE"],
            dropdown_hover_color=theme.T["BG_HOVER"],
            dropdown_text_color=theme.T["TEXT_PRIMARY"],
            font=theme.get_font(self.app, size=11),
        )
        opt_tugas.set(TUGAS_PLACEHOLDER)
        opt_tugas.pack(fill="x", pady=(2, 0))

        # 4D. KONDISIONAL 1: IBDATA SEBELUM & SESUDAH (HANYA MAINTENANCE IBDATA — langsung di scroll)
        box_ibdata = ctk.CTkFrame(scroll, fg_color=theme.T["BG_CARD"], corner_radius=8, border_width=1, border_color=theme.T["BORDER_DEFAULT"])
        grid_ib = ctk.CTkFrame(box_ibdata, fg_color="transparent")
        grid_ib.pack(fill="x", padx=10, pady=8)
        grid_ib.columnconfigure(0, weight=1, uniform="ib_col")
        grid_ib.columnconfigure(1, weight=1, uniform="ib_col")

        f_ib1 = ctk.CTkFrame(grid_ib, fg_color="transparent")
        f_ib1.grid(row=0, column=0, sticky="ew", padx=(0, 6))
        ctk.CTkLabel(f_ib1, text="IBDATA Sebelum", font=theme.get_font(self.app, size=11, weight="bold"), text_color=theme.T["ACCENT_TEXT"], anchor="w").pack(fill="x")
        r_ib1 = ctk.CTkFrame(f_ib1, fg_color="transparent")
        r_ib1.pack(fill="x", pady=(2, 0))
        ent_ibdata1 = ctk.CTkEntry(r_ib1, height=28, fg_color=theme.T["BG_INPUT"], text_color=theme.T["TEXT_PRIMARY"], border_color=theme.T["BORDER_DEFAULT"], placeholder_text="Contoh: 12.5")
        ent_ibdata1.pack(side="left", fill="x", expand=True, padx=(0, 4))
        opt_satuan1 = ctk.CTkOptionMenu(r_ib1, values=SATUAN_LIST, width=68, height=28, fg_color=theme.T["BG_INPUT"], text_color=theme.T["TEXT_PRIMARY"], button_color=theme.T["BG_ELEVATED"], button_hover_color=theme.T["BG_HOVER"], dropdown_fg_color=theme.T["BG_SURFACE"], dropdown_hover_color=theme.T["BG_HOVER"], dropdown_text_color=theme.T["TEXT_PRIMARY"])
        opt_satuan1.set("MB")
        opt_satuan1.pack(side="left")

        f_ib2 = ctk.CTkFrame(grid_ib, fg_color="transparent")
        f_ib2.grid(row=0, column=1, sticky="ew", padx=(6, 0))
        ctk.CTkLabel(f_ib2, text="IBDATA Sesudah", font=theme.get_font(self.app, size=11, weight="bold"), text_color=theme.T["SUCCESS_TEXT"], anchor="w").pack(fill="x")
        r_ib2 = ctk.CTkFrame(f_ib2, fg_color="transparent")
        r_ib2.pack(fill="x", pady=(2, 0))
        ent_ibdata2 = ctk.CTkEntry(r_ib2, height=28, fg_color=theme.T["BG_INPUT"], text_color=theme.T["TEXT_PRIMARY"], border_color=theme.T["BORDER_DEFAULT"], placeholder_text="Contoh: 1.2")
        ent_ibdata2.pack(side="left", fill="x", expand=True, padx=(0, 4))
        opt_satuan2 = ctk.CTkOptionMenu(r_ib2, values=SATUAN_LIST, width=68, height=28, fg_color=theme.T["BG_INPUT"], text_color=theme.T["TEXT_PRIMARY"], button_color=theme.T["BG_ELEVATED"], button_hover_color=theme.T["BG_HOVER"], dropdown_fg_color=theme.T["BG_SURFACE"], dropdown_hover_color=theme.T["BG_HOVER"], dropdown_text_color=theme.T["TEXT_PRIMARY"])
        opt_satuan2.set("MB")
        opt_satuan2.pack(side="left")

        # 4F. KETERANGAN UTAMA + SIMPAN FIELD PER TUGAS
        ket_by_tugas = self._load_ket_by_tugas()
        nonrep_items, nonrep_pinned = self._load_nonrep_store()
        state["ket_by_tugas"] = ket_by_tugas
        state["nonrep_items"] = nonrep_items
        state["nonrep_pinned"] = nonrep_pinned
        state["nonrep_mgr_open"] = False

        f_ket1 = ctk.CTkFrame(scroll, fg_color="transparent")
        f_ket1.pack(fill="x", pady=(6, 4))

        row_k1_hdr = ctk.CTkFrame(f_ket1, fg_color="transparent")
        row_k1_hdr.pack(fill="x", pady=(0, 3))

        lbl_ket1_title = ctk.CTkLabel(
            row_k1_hdr,
            text="Keterangan",
            font=theme.get_font(self.app, size=11, weight="bold"),
            anchor="w",
        )
        lbl_ket1_title.pack(side="left")

        lbl_cnt_ket1 = ctk.CTkLabel(
            row_k1_hdr,
            text="0/200",
            font=theme.get_font(self.app, size=11, weight="bold"),
            text_color=theme.T["DANGER_TEXT"],
        )
        lbl_cnt_ket1.pack(side="right", padx=(6, 0))

        btn_simpan_ket1 = ctk.CTkButton(
            row_k1_hdr,
            text="💾 Simpan Field",
            width=102,
            height=24,
            fg_color=theme.T["BG_ELEVATED"],
            hover_color=theme.T["BG_HOVER"],
            text_color=theme.T["SUCCESS_TEXT"],
            font=theme.get_font(self.app, size=11, weight="bold"),
        )
        btn_simpan_ket1.pack(side="right", padx=(4, 0))

        btn_hapus_ket1 = ctk.CTkButton(
            row_k1_hdr,
            text="🗑",
            width=26,
            height=24,
            fg_color=theme.T["BG_ELEVATED"],
            hover_color=theme.T["DANGER_BG"],
            text_color=theme.T["DANGER_TEXT"],
            font=theme.get_font(self.app, size=11, weight="bold"),
            state="disabled",
        )
        btn_hapus_ket1.pack(side="right", padx=(4, 0))

        btn_pakai_ket1 = ctk.CTkButton(
            row_k1_hdr,
            text="📥 Pakai Template",
            width=104,
            height=24,
            fg_color=theme.T["INFO_BG"],
            hover_color=theme.T["BG_HOVER"],
            text_color=theme.T["INFO_TEXT"],
            font=theme.get_font(self.app, size=11, weight="bold"),
        )

        txt_ket1 = ctk.CTkTextbox(
            f_ket1,
            height=84,
            fg_color=theme.T["BG_INPUT"],
            text_color=theme.T["TEXT_PRIMARY"],
            border_width=1,
            border_color=theme.T["BORDER_DEFAULT"],
            font=theme.get_font(self.app, size=11),
            wrap="word",
        )
        txt_ket1.pack(fill="x", pady=(2, 0))
        if state["default_co_ket"]:
            txt_ket1.insert("1.0", state["default_co_ket"])

        # 4G. KONDISIONAL 3: KETERANGAN NON REPLIKASI (HANYA SIAGA) + QUICK-PICK & PIN (langsung di scroll)
        f_ket2 = ctk.CTkFrame(scroll, fg_color="transparent")
        row_k2_hdr = ctk.CTkFrame(f_ket2, fg_color="transparent")
        row_k2_hdr.pack(fill="x", pady=(0, 4))

        ctk.CTkLabel(
            row_k2_hdr,
            text="Keterangan Non Replikasi (SIAGA)",
            font=theme.get_font(self.app, size=11, weight="bold"),
            text_color=theme.T["WARNING_TEXT"],
            anchor="w",
        ).pack(side="left")

        lbl_cnt_ket2 = ctk.CTkLabel(
            row_k2_hdr,
            text="0/200",
            font=theme.get_font(self.app, size=11, weight="bold"),
            text_color=theme.T["DANGER_TEXT"],
        )
        lbl_cnt_ket2.pack(side="right", padx=(6, 0))

        btn_pin_ket2 = ctk.CTkButton(
            row_k2_hdr,
            text="☆ Pin Teks Ini",
            width=96,
            height=24,
            fg_color=theme.T["BG_ELEVATED"],
            hover_color=theme.T["BG_HOVER"],
            text_color=theme.T["WARNING_TEXT"],
            font=theme.get_font(self.app, size=11, weight="bold"),
        )
        btn_pin_ket2.pack(side="right", padx=(4, 0))

        # Box Quick-Pick Masalah Non Replikasi (Grid 2 kolom tombol cepat + Lainnya)
        box_nonrep_quick = ctk.CTkFrame(
            f_ket2,
            fg_color=theme.T["BG_SURFACE"],
            corner_radius=8,
            border_width=1,
            border_color=theme.T["BORDER_SUBTLE"],
        )
        box_nonrep_quick.pack(fill="x", pady=(0, 6))

        grid_nonrep_pinned = ctk.CTkFrame(box_nonrep_quick, fg_color="transparent")
        grid_nonrep_pinned.pack(fill="x", padx=8, pady=(8, 4))
        grid_nonrep_pinned.columnconfigure(0, weight=1, uniform="nr_pin_col")
        grid_nonrep_pinned.columnconfigure(1, weight=1, uniform="nr_pin_col")

        btn_nonrep_lainnya = ctk.CTkButton(
            box_nonrep_quick,
            text="+ Lainnya (Cari / Tambah Masalah & Pin ☆ ke Cepat)...",
            height=28,
            fg_color=theme.T["BG_ELEVATED"],
            hover_color=theme.T["BG_HOVER"],
            text_color=theme.T["TEXT_SECONDARY"],
            font=theme.get_font(self.app, size=11, weight="bold"),
        )
        btn_nonrep_lainnya.pack(fill="x", padx=8, pady=(2, 8))

        # Panel Kelola & Tambah Masalah Non Replikasi (collapsible inline)
        box_nonrep_mgr = ctk.CTkFrame(
            box_nonrep_quick,
            fg_color=theme.T["BG_INSET"],
            corner_radius=8,
            border_width=1,
            border_color=theme.T["BORDER_DEFAULT"],
        )

        row_mgr_hdr = ctk.CTkFrame(box_nonrep_mgr, fg_color="transparent")
        row_mgr_hdr.pack(fill="x", padx=8, pady=(6, 4))
        ctk.CTkLabel(
            row_mgr_hdr,
            text="KELOLA & TAMBAH MASALAH NON REPLIKASI",
            font=theme.get_font(self.app, size=11, weight="bold"),
            text_color=theme.T["ACCENT_TEXT"],
            anchor="w",
        ).pack(side="left")
        btn_close_mgr = ctk.CTkButton(
            row_mgr_hdr,
            text="✕",
            width=24,
            height=22,
            fg_color=theme.T["BG_ELEVATED"],
            hover_color=theme.T["DANGER_BG"],
            text_color=theme.T["DANGER_TEXT"],
            font=theme.get_font(self.app, size=11, weight="bold"),
        )
        btn_close_mgr.pack(side="right")

        row_mgr_in = ctk.CTkFrame(box_nonrep_mgr, fg_color="transparent")
        row_mgr_in.pack(fill="x", padx=8, pady=(0, 6))
        ent_nonrep_new = ctk.CTkEntry(
            row_mgr_in,
            height=28,
            fg_color=theme.T["BG_INPUT"],
            text_color=theme.T["TEXT_PRIMARY"],
            border_color=theme.T["BORDER_DEFAULT"],
            placeholder_text="Cari atau ketik masalah baru (min. 15 karakter)...",
            font=theme.get_font(self.app, size=11),
        )
        ent_nonrep_new.pack(side="left", fill="x", expand=True, padx=(0, 6))

        btn_add_nonrep = ctk.CTkButton(
            row_mgr_in,
            text="➕ Tambah & Pin",
            width=106,
            height=28,
            fg_color=theme.T["SUCCESS"],
            hover_color=theme.T["SUCCESS_HOVER"],
            text_color=theme.T["TEXT_ON_SOLID"],
            font=theme.get_font(self.app, size=11, weight="bold"),
        )
        btn_add_nonrep.pack(side="left")

        scroll_nonrep_mgr = ctk.CTkScrollableFrame(
            box_nonrep_mgr,
            height=128,
            fg_color=theme.T["BG_INPUT"],
            corner_radius=6,
        )
        scroll_nonrep_mgr.pack(fill="x", padx=8, pady=(0, 8))

        txt_ket2 = ctk.CTkTextbox(
            f_ket2,
            height=72,
            fg_color=theme.T["BG_INPUT"],
            text_color=theme.T["TEXT_PRIMARY"],
            border_width=1,
            border_color=theme.T["BORDER_DEFAULT"],
            font=theme.get_font(self.app, size=11),
            wrap="word",
        )
        txt_ket2.pack(fill="x", pady=(2, 0))

        # 4H. STATUS KERJAKAN (SELALU TAMPIL DI BAWAH SEBELUM SIMPAN, SESUAI WEB REG3)
        f_status = ctk.CTkFrame(scroll, fg_color="transparent")
        f_status.pack(fill="x", pady=(4, 8))

        ctk.CTkLabel(
            f_status,
            text="Status Kerjakan",
            font=theme.get_font(self.app, size=11, weight="bold"),
            text_color=theme.T["WARNING_TEXT"],
            anchor="w",
        ).pack(fill="x")

        opt_status = ctk.CTkOptionMenu(
            f_status,
            values=[lbl for _, lbl in DEFAULT_STATUS_OPTIONS],
            height=30,
            fg_color=theme.T["BG_INPUT"],
            button_color=theme.T["BG_ELEVATED"],
            button_hover_color=theme.T["BG_HOVER"],
            text_color=theme.T["TEXT_PRIMARY"],
            dropdown_fg_color=theme.T["BG_SURFACE"],
            dropdown_hover_color=theme.T["BG_HOVER"],
            dropdown_text_color=theme.T["TEXT_PRIMARY"],
            font=theme.get_font(self.app, size=11, weight="bold"),
        )
        opt_status.set(DEFAULT_STATUS_OPTIONS[0][1])
        opt_status.pack(fill="x", pady=(2, 0))

        # 5. LOGIKA DINAMIS UI
        def update_counter(box, lbl):
            if not (box.winfo_exists() and lbl.winfo_exists()):
                return
            n = len(box.get("1.0", "end-1c").strip())
            warna = theme.T["SUCCESS_TEXT"] if 15 <= n <= 200 else theme.T["DANGER_TEXT"]
            lbl.configure(text=f"{n}/200 (min 15)", text_color=warna)

        txt_ket1.bind("<KeyRelease>", lambda _e: update_counter(txt_ket1, lbl_cnt_ket1))
        txt_ket2.bind("<KeyRelease>", lambda _e: update_counter(txt_ket2, lbl_cnt_ket2))
        update_counter(txt_ket1, lbl_cnt_ket1)
        update_counter(txt_ket2, lbl_cnt_ket2)

        # --- Helper Simpan Field Keterangan per Tugas ---
        def gabung_template_ket1(template_teks):
            tpl = str(template_teks or "").strip()
            if not tpl:
                return ""
            if is_mode_co and no_komplain and state["mode"] == "baru":
                pref = f"CO {no_komplain} | "
                if tpl.upper().startswith(pref.upper()):
                    hasil = tpl
                else:
                    hasil = pref + tpl
            else:
                hasil = tpl
            if len(hasil) > 200:
                hasil = hasil[:197].rstrip() + "..."
            return hasil

        def bersihkan_prefix_co(teks):
            t = str(teks or "").strip()
            if no_komplain:
                m_pref = re.match(rf"^CO\s+{re.escape(str(no_komplain))}\s*\|\s*", t, re.IGNORECASE)
                if m_pref:
                    t = t[m_pref.end():].strip()
            return t

        def refresh_ket1_toolbar():
            if not win.winfo_exists():
                return
            tgs = opt_tugas.get().strip()
            valid_tgs = bool(tgs and tgs != TUGAS_PLACEHOLDER)
            ada_tpl = valid_tgs and (tgs in state["ket_by_tugas"])

            if valid_tgs:
                tgs_ringkas = tgs if len(tgs) <= 24 else (tgs[:21] + "...")
                lbl_ket1_title.configure(text=f"Keterangan ({tgs_ringkas})")
            else:
                lbl_ket1_title.configure(text="Keterangan")

            if ada_tpl:
                btn_hapus_ket1.configure(state="normal", fg_color=theme.T["DANGER_BG"], text_color=theme.T["DANGER_TEXT"])
                if not btn_pakai_ket1.winfo_manager():
                    btn_pakai_ket1.pack(side="right", padx=(4, 0))
            else:
                btn_hapus_ket1.configure(state="disabled", fg_color=theme.T["BG_WELL"], text_color=theme.T["TEXT_MUTED"])
                if btn_pakai_ket1.winfo_manager():
                    btn_pakai_ket1.pack_forget()

        def simpan_field_ket1():
            tgs = opt_tugas.get().strip()
            if not tgs or tgs == TUGAS_PLACEHOLDER:
                self.app.tampilkan_popup_modern("Simpan Field", "Pilih Tugas terlebih dahulu sebelum menyimpan template Keterangan.", "warning")
                return
            isi = bersihkan_prefix_co(txt_ket1.get("1.0", "end-1c"))
            if not isi:
                self.app.tampilkan_popup_modern("Simpan Field", "Kotak Keterangan masih kosong.", "warning")
                return
            if len(isi) > 200:
                self.app.tampilkan_popup_modern("Simpan Field", f"Teks Keterangan melebihi 200 karakter ({len(isi)} karakter).", "warning")
                return
            state["ket_by_tugas"][tgs] = isi
            self._save_ket_by_tugas(state["ket_by_tugas"])
            refresh_ket1_toolbar()
            self.app.tampilkan_toast_kecil(f"Template Keterangan untuk '{tgs}' tersimpan", 2200, "success")

        def hapus_field_ket1():
            tgs = opt_tugas.get().strip()
            if tgs not in state["ket_by_tugas"]:
                return
            state["ket_by_tugas"].pop(tgs, None)
            self._save_ket_by_tugas(state["ket_by_tugas"])
            refresh_ket1_toolbar()
            self.app.tampilkan_toast_kecil(f"Template Keterangan '{tgs}' dihapus", 2000, "info")

        def pakai_template_ket1():
            tgs = opt_tugas.get().strip()
            tpl = state["ket_by_tugas"].get(tgs, "")
            if not tpl:
                return
            self._set_textbox(txt_ket1, gabung_template_ket1(tpl))
            update_counter(txt_ket1, lbl_cnt_ket1)
            self.app.tampilkan_toast_kecil(f"Template '{tgs}' diterapkan", 1600, "info")

        btn_simpan_ket1.configure(command=simpan_field_ket1)
        btn_hapus_ket1.configure(command=hapus_field_ket1)
        btn_pakai_ket1.configure(command=pakai_template_ket1)

        # --- Helper Quick-Pick & Pin Keterangan Non Replikasi ---
        def pakai_nonrep(teks_item):
            if not win.winfo_exists():
                return
            self._set_textbox(txt_ket2, teks_item)
            update_counter(txt_ket2, lbl_cnt_ket2)

        def unpin_nonrep(teks_item):
            if teks_item in state["nonrep_pinned"]:
                state["nonrep_pinned"].remove(teks_item)
                self._save_nonrep_store(state["nonrep_items"], state["nonrep_pinned"])
                render_nonrep_pinned()
                if state["nonrep_mgr_open"]:
                    render_nonrep_manager()

        def toggle_pin_nonrep(teks_item):
            if teks_item in state["nonrep_pinned"]:
                state["nonrep_pinned"].remove(teks_item)
            else:
                if teks_item not in state["nonrep_items"]:
                    state["nonrep_items"].insert(0, teks_item)
                state["nonrep_pinned"].append(teks_item)
            self._save_nonrep_store(state["nonrep_items"], state["nonrep_pinned"])
            render_nonrep_pinned()
            if state["nonrep_mgr_open"]:
                render_nonrep_manager()

        def hapus_permanen_nonrep(teks_item):
            if teks_item in state["nonrep_items"]:
                state["nonrep_items"].remove(teks_item)
            if teks_item in state["nonrep_pinned"]:
                state["nonrep_pinned"].remove(teks_item)
            self._save_nonrep_store(state["nonrep_items"], state["nonrep_pinned"])
            render_nonrep_pinned()
            if state["nonrep_mgr_open"]:
                render_nonrep_manager()

        def render_nonrep_pinned():
            if not (win.winfo_exists() and grid_nonrep_pinned.winfo_exists()):
                return
            for child in grid_nonrep_pinned.winfo_children():
                child.destroy()

            pinned = state["nonrep_pinned"]
            if not pinned:
                ctk.CTkLabel(
                    grid_nonrep_pinned,
                    text="Belum ada masalah di-pin. Klik '+ Lainnya' atau '☆ Pin Teks Ini' untuk menambah pintasan cepat.",
                    font=theme.get_font(self.app, size=11, slant="italic"),
                    text_color=theme.T["TEXT_MUTED"],
                    anchor="w",
                ).grid(row=0, column=0, columnspan=2, sticky="ew", pady=4)
                return

            for idx, item_txt in enumerate(pinned):
                r_i = idx // 2
                c_i = idx % 2
                cell = ctk.CTkFrame(grid_nonrep_pinned, fg_color="transparent")
                cell.grid(
                    row=r_i,
                    column=c_i,
                    sticky="ew",
                    padx=(0, 4) if c_i == 0 else (4, 0),
                    pady=3,
                )

                disp = item_txt if len(item_txt) <= 34 else (item_txt[:31].rstrip() + "...")
                ctk.CTkButton(
                    cell,
                    text=disp,
                    height=28,
                    anchor="w",
                    fg_color=theme.T["BG_ELEVATED"],
                    hover_color=theme.T["BG_HOVER"],
                    text_color=theme.T["TEXT_PRIMARY"],
                    font=theme.get_font(self.app, size=11, weight="bold"),
                    command=lambda t=item_txt: pakai_nonrep(t),
                ).pack(side="left", fill="x", expand=True, padx=(0, 3))

                ctk.CTkButton(
                    cell,
                    text="✕",
                    width=26,
                    height=28,
                    fg_color=theme.T["DANGER_BG"],
                    hover_color=theme.T["DANGER_BG"],
                    text_color=theme.T["DANGER_TEXT"],
                    font=theme.get_font(self.app, size=11, weight="bold"),
                    command=lambda t=item_txt: unpin_nonrep(t),
                ).pack(side="left")

        def render_nonrep_manager(_event=None):
            if not (win.winfo_exists() and scroll_nonrep_mgr.winfo_exists()):
                return
            for child in scroll_nonrep_mgr.winfo_children():
                child.destroy()

            q = ent_nonrep_new.get().strip().lower()
            items_filtered = [it for it in state["nonrep_items"] if (not q or q in it.lower())]

            if not items_filtered:
                msg_empty = (
                    "Tidak ditemukan — klik '➕ Tambah & Pin' untuk menyimpan teks di atas."
                    if q
                    else "Daftar masalah kosong. Ketik masalah baru di atas lalu klik '➕ Tambah & Pin'."
                )
                ctk.CTkLabel(
                    scroll_nonrep_mgr,
                    text=msg_empty,
                    font=theme.get_font(self.app, size=11, slant="italic"),
                    text_color=theme.T["TEXT_MUTED"],
                    anchor="w",
                    wraplength=500,
                ).pack(fill="x", padx=6, pady=10)
                return

            for item_txt in items_filtered:
                is_pin = item_txt in state["nonrep_pinned"]
                row_m = ctk.CTkFrame(scroll_nonrep_mgr, fg_color=theme.T["BG_SURFACE"], corner_radius=6)
                row_m.pack(fill="x", padx=2, pady=2)

                ctk.CTkButton(
                    row_m,
                    text="★" if is_pin else "☆",
                    width=28,
                    height=24,
                    fg_color=theme.T["WARNING_BG"] if is_pin else theme.T["BG_ELEVATED"],
                    hover_color=theme.T["BG_HOVER"],
                    text_color=theme.T["WARNING_TEXT"] if is_pin else theme.T["TEXT_MUTED"],
                    font=theme.get_font(self.app, size=12, weight="bold"),
                    command=lambda t=item_txt: toggle_pin_nonrep(t),
                ).pack(side="left", padx=(4, 6), pady=4)

                ctk.CTkLabel(
                    row_m,
                    text=item_txt,
                    font=theme.get_font(self.app, size=11),
                    text_color=theme.T["TEXT_PRIMARY"],
                    anchor="w",
                    justify="left",
                    wraplength=330,
                ).pack(side="left", fill="x", expand=True, pady=4)

                ctk.CTkButton(
                    row_m,
                    text="🗑",
                    width=26,
                    height=24,
                    fg_color=theme.T["DANGER_BG"],
                    hover_color=theme.T["DANGER_BG"],
                    text_color=theme.T["DANGER_TEXT"],
                    font=theme.get_font(self.app, size=11),
                    command=lambda t=item_txt: hapus_permanen_nonrep(t),
                ).pack(side="right", padx=(2, 4), pady=4)

                ctk.CTkButton(
                    row_m,
                    text="Pakai",
                    width=52,
                    height=24,
                    fg_color=theme.T["INFO_BG"],
                    hover_color=theme.T["BG_HOVER"],
                    text_color=theme.T["INFO_TEXT"],
                    font=theme.get_font(self.app, size=11, weight="bold"),
                    command=lambda t=item_txt: pakai_nonrep(t),
                ).pack(side="right", padx=(4, 2), pady=4)

        def tambah_dan_pin_nonrep(teks_raw, dari_textbox=False):
            teks = re.sub(r"\s+", " ", str(teks_raw or "").strip())
            if len(teks) < 15 or len(teks) > 200:
                self.app.tampilkan_popup_modern(
                    "Validasi Masalah Non Replikasi",
                    f"Teks masalah harus 15–200 karakter agar siap dipakai ke Web REG3 (saat ini: {len(teks)} karakter).",
                    "warning",
                )
                return
            if teks not in state["nonrep_items"]:
                state["nonrep_items"].insert(0, teks)
            if teks not in state["nonrep_pinned"]:
                state["nonrep_pinned"].append(teks)
            self._save_nonrep_store(state["nonrep_items"], state["nonrep_pinned"])
            if not dari_textbox:
                ent_nonrep_new.delete(0, "end")
            render_nonrep_pinned()
            if state["nonrep_mgr_open"]:
                render_nonrep_manager()
            self.app.tampilkan_toast_kecil("Masalah Non Replikasi disimpan & di-pin", 2000, "success")

        def toggle_nonrep_mgr(force=None):
            if force is None:
                state["nonrep_mgr_open"] = not state["nonrep_mgr_open"]
            else:
                state["nonrep_mgr_open"] = bool(force)
            if state["nonrep_mgr_open"]:
                box_nonrep_mgr.pack(fill="x", padx=8, pady=(0, 8))
                btn_nonrep_lainnya.configure(text="▴ Tutup Daftar Masalah Non Replikasi")
                render_nonrep_manager()
                ent_nonrep_new.focus_set()
            else:
                box_nonrep_mgr.pack_forget()
                btn_nonrep_lainnya.configure(text="+ Lainnya (Cari / Tambah Masalah & Pin ☆ ke Cepat)...")
            _sync_scroll_layout()

        btn_nonrep_lainnya.configure(command=toggle_nonrep_mgr)
        btn_close_mgr.configure(command=lambda: toggle_nonrep_mgr(False))
        btn_add_nonrep.configure(command=lambda: tambah_dan_pin_nonrep(ent_nonrep_new.get(), dari_textbox=False))
        ent_nonrep_new.bind("<KeyRelease>", render_nonrep_manager)
        ent_nonrep_new.bind("<Return>", lambda _e: tambah_dan_pin_nonrep(ent_nonrep_new.get(), dari_textbox=False))
        btn_pin_ket2.configure(command=lambda: tambah_dan_pin_nonrep(txt_ket2.get("1.0", "end-1c"), dari_textbox=True))

        render_nonrep_pinned()

        def refresh_kondisional(_choice=None):
            if not win.winfo_exists():
                return
            if opt_tugas.get() == "MAINTENANCE IBDATA":
                if not box_ibdata.winfo_manager():
                    box_ibdata.pack(fill="x", pady=(6, 4), before=f_ket1)
            else:
                if box_ibdata.winfo_manager():
                    box_ibdata.pack_forget()

            if opt_kategori.get() == "SIAGA":
                if not f_ket2.winfo_manager():
                    f_ket2.pack(fill="x", pady=(6, 4), before=f_status)
            else:
                if f_ket2.winfo_manager():
                    f_ket2.pack_forget()

            refresh_ket1_toolbar()
            _sync_scroll_layout()

        def on_tugas_change(choice=None):
            refresh_kondisional(choice)
            tgs = opt_tugas.get().strip()
            if state["mode"] == "baru" and tgs in state["ket_by_tugas"]:
                self._set_textbox(txt_ket1, gabung_template_ket1(state["ket_by_tugas"][tgs]))
                update_counter(txt_ket1, lbl_cnt_ket1)

        opt_kategori.configure(command=refresh_kondisional)
        opt_tugas.configure(command=on_tugas_change)

        def refresh_dropdown_users(users_baru):
            if not users_baru or not win.winfo_exists():
                return
            state["users_list"] = list(users_baru)
            vals = [USER_PLACEHOLDER] + state["users_list"]
            p2_now = cb_pic2.get()
            p3_now = cb_pic3.get()
            cb_pic2.configure(values=vals)
            cb_pic3.configure(values=vals)
            cb_pic2.set(p2_now if p2_now else USER_PLACEHOLDER)
            cb_pic3.set(p3_now if p3_now else USER_PLACEHOLDER)

        def refresh_dropdown_status(status_opts, selected_val=""):
            if not win.winfo_exists():
                return
            opts = status_opts or list(DEFAULT_STATUS_OPTIONS)
            state["status_options"] = opts
            state["status_label_to_val"] = {lbl: val for val, lbl in opts}
            state["status_val_to_label"] = {val: lbl for val, lbl in opts}
            labels = [lbl for _, lbl in opts]
            opt_status.configure(values=labels)

            if selected_val in state["status_val_to_label"]:
                opt_status.set(state["status_val_to_label"][selected_val])
                return

            sel_str = str(selected_val or "").strip()
            matched = next(
                (lbl for val, lbl in opts if val.upper() == sel_str.upper() or lbl.upper() == sel_str.upper()),
                None,
            )
            if not matched and sel_str:
                want_selesai = _is_status_selesai(sel_str)
                if want_selesai:
                    matched = next((lbl for val, lbl in opts if _is_status_selesai(lbl) or _is_status_selesai(val)), None)
                else:
                    matched = next((lbl for val, lbl in opts if not (_is_status_selesai(lbl) or _is_status_selesai(val))), None)
            opt_status.set(matched or labels[0])

        def terapkan_mode_baru(reset_field=False):
            if not win.winfo_exists():
                return
            state["mode"] = "baru"
            state["edit_key"] = None
            cb_cabang.configure(state="normal")
            ent_toko.configure(state="normal")
            ent_tanggal.configure(state="normal")
            lbl_pic1_title.configure(text="PIC 1 (Auto)", text_color=theme.T["TEXT_PRIMARY"])
            lbl_pic2_title.configure(text="PIC 2 (Opsional)", text_color=theme.T["TEXT_PRIMARY"])
            lbl_pic3_title.configure(text="PIC 3 (Opsional)", text_color=theme.T["TEXT_PRIMARY"])
            self._set_entry(ent_pic1, self._ambil_nama_login(), state_after="readonly")

            if reset_field:
                cb_pic2.set(USER_PLACEHOLDER)
                cb_pic3.set(USER_PLACEHOLDER)
                opt_kategori.set("POS REPLIKASI")
                opt_tugas.set(TUGAS_PLACEHOLDER)
                self._set_entry(ent_ibdata1, "")
                self._set_entry(ent_ibdata2, "")
                opt_satuan1.set("MB")
                opt_satuan2.set("MB")
                self._set_textbox(txt_ket1, state["default_co_ket"] if is_mode_co else "")
                self._set_textbox(txt_ket2, "")
                refresh_dropdown_status(state["status_options"], selected_val="BELUM")
                update_counter(txt_ket1, lbl_cnt_ket1)
                update_counter(txt_ket2, lbl_cnt_ket2)

            btn_mode_baru.configure(fg_color=theme.T["ACCENT"], text_color=theme.T["TEXT_ON_SOLID"])
            btn_mode_lanjut.configure(fg_color=theme.T["BG_ELEVATED"], text_color=theme.T["TEXT_PRIMARY"])
            btn_simpan.configure(
                text="💾  SIMPAN DATA BARU KE REG3",
                fg_color=theme.T["SUCCESS"],
                text_color=theme.T["TEXT_ON_SOLID"],
            )
            refresh_kondisional()

        def terapkan_mode_edit(rec):
            if not win.winfo_exists() or not rec:
                return
            state["mode"] = "edit"
            state["edit_key"] = rec.get("edit_key")
            snap_d = rec.get("snapshot_data") or {}

            kdcab_r = snap_d.get("gudang") or rec.get("kdcab") or ""
            cab_lbl = self._pilih_label_cabang(kdcab_r)
            if cab_lbl:
                cb_cabang.configure(state="normal")
                cb_cabang.set(cab_lbl)
            cb_cabang.configure(state="disabled")

            toko_lbl = rec.get("toko_full") or snap_d.get("kdtk") or ent_toko.get()
            self._set_entry(ent_toko, toko_lbl, state_after="readonly")

            tgl_r = snap_d.get("tanggal") or rec.get("tanggal_ymd") or ent_tanggal.get()
            self._set_entry(ent_tanggal, tgl_r, state_after="readonly")

            pic1_r = snap_d.get("pic1") or rec.get("pic1") or ""
            pic2_r = snap_d.get("pic2") if "pic2" in snap_d else (rec.get("pic2") or "")
            pic3_r = snap_d.get("pic3") if "pic3" in snap_d else (rec.get("pic3") or "")

            self._set_entry(ent_pic1, pic1_r, state_after="readonly")
            lbl_pic1_title.configure(text="PIC 1 (PIC Awal - Readonly)", text_color=theme.T["WARNING_TEXT"])

            p2_final, p3_final, slot_auto = self._hitung_pic_lanjutan(
                pic1_r, pic2_r, pic3_r, self._ambil_nama_login(), state["users_list"]
            )
            cb_pic2.set(p2_final if p2_final else USER_PLACEHOLDER)
            cb_pic3.set(p3_final if p3_final else USER_PLACEHOLDER)

            lbl_pic2_title.configure(
                text="PIC 2 (Auto nama Anda ✓)" if slot_auto == "PIC 2" else "PIC 2 (Opsional)",
                text_color=theme.T["SUCCESS_TEXT"] if slot_auto == "PIC 2" else theme.T["TEXT_PRIMARY"],
            )
            lbl_pic3_title.configure(
                text="PIC 3 (Auto nama Anda ✓)" if slot_auto == "PIC 3" else "PIC 3 (Opsional)",
                text_color=theme.T["SUCCESS_TEXT"] if slot_auto == "PIC 3" else theme.T["TEXT_PRIMARY"],
            )

            jt_raw = str(snap_d.get("jenisTugas") or rec.get("jenis_tugas_display") or "Replikasi").strip().lower()
            opt_kategori.set(KATEGORI_VAL_TO_LABEL.get(jt_raw, "POS REPLIKASI"))

            tgs_raw = str(snap_d.get("tugas") or rec.get("tugas") or "").strip()
            if tgs_raw in TUGAS_LIST:
                opt_tugas.set(tgs_raw)

            self._set_entry(ent_ibdata1, snap_d.get("ibdata1", ""))
            self._set_entry(ent_ibdata2, snap_d.get("ibdata2", ""))
            if snap_d.get("satuanData1") in SATUAN_LIST:
                opt_satuan1.set(snap_d["satuanData1"])
            if snap_d.get("satuanData2") in SATUAN_LIST:
                opt_satuan2.set(snap_d["satuanData2"])

            ket1_r = snap_d.get("keterangan") if "keterangan" in snap_d else (rec.get("keterangan") or "")
            ket2_r = snap_d.get("keterangan2") if "keterangan2" in snap_d else (rec.get("keterangan2") or "")
            self._set_textbox(txt_ket1, ket1_r)
            self._set_textbox(txt_ket2, ket2_r)
            update_counter(txt_ket1, lbl_cnt_ket1)
            update_counter(txt_ket2, lbl_cnt_ket2)

            st_val = snap_d.get("statusKerjakan") or rec.get("status") or "PROSES"
            refresh_dropdown_status(state["status_options"], selected_val=st_val)

            btn_mode_lanjut.configure(fg_color=theme.T["WARNING"], text_color=theme.T["TEXT_ON_SOLID"])
            btn_mode_baru.configure(fg_color=theme.T["BG_ELEVATED"], text_color=theme.T["TEXT_PRIMARY"])
            label_slot = f" ({slot_auto})" if slot_auto else ""
            btn_simpan.configure(
                text=f"💾  UPDATE LANJUTKAN{label_slot}",
                fg_color=theme.T["WARNING"],
                text_color=theme.T["TEXT_ON_SOLID"],
            )
            refresh_kondisional()

        btn_mode_baru.configure(command=lambda: terapkan_mode_baru(reset_field=True))
        btn_mode_lanjut.configure(command=lambda: terapkan_mode_edit(state["existing_record"]))

        def tampilkan_banner(teks, warna=None, bg=None, show_buttons=False, label_lanjut="🔄 Lanjutkan (PIC 2)"):
            if not win.winfo_exists():
                return
            w_c = warna or theme.T["ACCENT_TEXT"]
            bg = bg or theme.T["BG_SURFACE"]
            banner_frame.configure(fg_color=bg, border_color=w_c)
            lbl_banner_msg.configure(text=teks, text_color=w_c)
            if show_buttons:
                lbl_banner_msg.pack_configure(pady=(7, 4))
                btn_mode_lanjut.configure(text=label_lanjut)
                if not row_mode_btns.winfo_manager():
                    row_mode_btns.pack(fill="x", padx=10, pady=(0, 8))
            else:
                lbl_banner_msg.pack_configure(pady=(7, 7))
                if row_mode_btns.winfo_manager():
                    row_mode_btns.pack_forget()
            if not banner_frame.winfo_manager():
                banner_frame.pack(fill="x", pady=(2, 6), before=grid_main)
            _sync_scroll_layout()

        # 6. BACKGROUND LOOKUP TOKO + CEK DATA HARI INI DI WEB REG3
        def mulai_cek_reg3(kode_toko_target, do_db_lookup=False):
            kode_u = _parse_toko_code(kode_toko_target)
            if not kode_u:
                return
            tgl_val = ent_tanggal.get().strip() or time.strftime("%Y-%m-%d")
            try:
                datetime.strptime(tgl_val, "%Y-%m-%d")
            except ValueError:
                tgl_val = time.strftime("%Y-%m-%d")
                self._set_entry(ent_tanggal, tgl_val)

            state["check_token"] += 1
            tok = state["check_token"]

            nik_val = ent_nik_reg.get().strip() or self._ambil_nik_login()
            pwd_val = ent_pass_reg.get() or self._ambil_password_reg3()

            if do_db_lookup and lbl_cari_status and lbl_cari_status.winfo_exists():
                lbl_cari_status.configure(text=f"⏳ Mencari {kode_u} di database toko & Web REG3...", text_color=theme.T["ACCENT_TEXT"])

            if pwd_val:
                tampilkan_banner(
                    f"⏳ Mengecek data {kode_u} tanggal {tgl_val} di Web REG3...",
                    warna=theme.T["ACCENT_TEXT"],
                    bg=theme.T["ACCENT_BG"],
                    show_buttons=False,
                )
            elif not do_db_lookup:
                tampilkan_banner(
                    "🔑 Masukkan & simpan Password REG3 terlebih dahulu agar cek data hari ini & simpan aktif.",
                    warna=theme.T["WARNING_TEXT"],
                    bg=theme.T["WARNING_BG"],
                    show_buttons=False,
                )

            def worker():
                db_rec = None
                db_err = None
                if do_db_lookup or not state["default_kdcab"]:
                    try:
                        import remote_toko

                        db_rec, db_err = remote_toko.lookup_store_by_code(kode_u)
                    except Exception as exc_db:
                        db_err = str(exc_db)

                def apply_db_lookup():
                    if not win.winfo_exists() or state["check_token"] != tok:
                        return
                    if db_rec:
                        cab_d = str(db_rec.get("kdcab") or "").strip().upper()
                        nm_d = str(db_rec.get("nama") or "").strip()
                        lbl_cab = self._pilih_label_cabang(cab_d)
                        if lbl_cab and state["mode"] == "baru":
                            cb_cabang.configure(state="normal")
                            cb_cabang.set(lbl_cab)
                        full_d = f"{kode_u} - {nm_d}" if nm_d else kode_u
                        if state["mode"] == "baru":
                            self._set_entry(ent_toko, full_d)
                        state["default_kdcab"] = cab_d
                        state["default_toko_full"] = full_d
                        if lbl_cari_status and lbl_cari_status.winfo_exists():
                            lbl_cari_status.configure(text=f"✓ {cab_d} | {full_d}", text_color=theme.T["SUCCESS_TEXT"])
                    elif do_db_lookup:
                        if state["mode"] == "baru":
                            self._set_entry(ent_toko, kode_u)
                        if lbl_cari_status and lbl_cari_status.winfo_exists():
                            msg_db = db_err or f"{kode_u} tidak ada di DB lokal (pilih cabang manual)"
                            lbl_cari_status.configure(text=f"⚠ {msg_db}", text_color=theme.T["WARNING_TEXT"])

                self.app.after(0, apply_db_lookup)

                if not pwd_val:
                    return
                try:
                    res_cek = self.client.cek_data_toko_tanggal(nik_val, pwd_val, kode_u, tgl_val)
                except Exception as exc_reg:
                    err_s = str(exc_reg)

                    def show_err_cek():
                        if not win.winfo_exists() or state["check_token"] != tok:
                            return
                        tampilkan_banner(
                            f"⚠ Gagal cek Web REG3: {err_s}",
                            warna=theme.T["DANGER_TEXT"],
                            bg=theme.T["DANGER_BG"],
                            show_buttons=False,
                        )
                        if "login" in err_s.lower() or "password" in err_s.lower():
                            toggle_bar_akun(force=True)

                    self.app.after(0, show_err_cek)
                    return

                def apply_reg_cek():
                    if not win.winfo_exists() or state["check_token"] != tok:
                        return
                    if res_cek.get("users"):
                        refresh_dropdown_users(res_cek["users"])
                    if res_cek.get("logged_name") and state["mode"] == "baru":
                        self._set_entry(ent_pic1, res_cek["logged_name"], state_after="readonly")

                    state["status_options"] = res_cek.get("status_options") or state["status_options"]

                    if not res_cek.get("found"):
                        state["existing_record"] = None
                        terapkan_mode_baru(reset_field=False)
                        tampilkan_banner(
                            f"✓ Belum ada inputan untuk {kode_u} pada {tgl_val} — Siap input DATA BARU.",
                            warna=theme.T["SUCCESS_TEXT"],
                            bg=theme.T["SUCCESS_BG"],
                            show_buttons=False,
                        )
                        return

                    rec = res_cek["record"]
                    state["existing_record"] = rec
                    st_row = str(rec.get("status") or "").upper()
                    pic1_r = rec.get("pic1") or "-"
                    tugas_r = rec.get("tugas") or "-"

                    if "PROSES" in st_row:
                        tampilkan_banner(
                            f"⚠ {kode_u} sudah diinput tanggal {tgl_val} oleh {pic1_r} ({tugas_r} • Status: PROSES).\n"
                            f"Otomatis dialihkan ke mode LANJUTKAN agar masuk PIC 2 / PIC 3 tanpa duplikat.",
                            warna=theme.T["WARNING_TEXT"],
                            bg=theme.T["WARNING_BG"],
                            show_buttons=True,
                            label_lanjut="🔄 Lanjutkan (PIC 2)",
                        )
                        terapkan_mode_edit(rec)
                    else:
                        tampilkan_banner(
                            f"ℹ {kode_u} sudah ada inputan tanggal {tgl_val} oleh {pic1_r} ({tugas_r} • Status: {st_row}).\n"
                            f"Default tetap mode DATA BARU, atau klik Edit jika ingin memperbarui data tersebut.",
                            warna=theme.T["ACCENT_TEXT"],
                            bg=theme.T["INFO_BG"],
                            show_buttons=True,
                            label_lanjut="✏ Edit Data Lama",
                        )
                        terapkan_mode_baru(reset_field=False)

                self.app.after(0, apply_reg_cek)

            threading.Thread(target=worker, daemon=True).start()

        btn_recheck_tgl.configure(command=lambda: mulai_cek_reg3(ent_toko.get(), do_db_lookup=False))

        if not is_mode_co and ent_cari_toko is not None:
            def aksi_cari_non_co(_e=None):
                k = ent_cari_toko.get().strip().upper()
                if not k:
                    self.app.tampilkan_popup_modern("Cek Toko", "Masukkan kode toko terlebih dahulu.", "warning")
                    return
                mulai_cek_reg3(k, do_db_lookup=True)

            btn_cek_toko.configure(command=aksi_cari_non_co)
            ent_cari_toko.bind("<Return>", aksi_cari_non_co)
            win.after(120, lambda: ent_cari_toko.focus_set() if ent_cari_toko.winfo_exists() else None)
        elif kode_toko_awal:
            win.after(100, lambda: mulai_cek_reg3(kode_toko_awal, do_db_lookup=not bool(kdcab_awal)))

        # 7. VALIDASI & SUBMIT KE WEB REG3 (BACKGROUND THREAD)
        def aksi_simpan():
            if state["submitting"]:
                return

            nik_val = ent_nik_reg.get().strip() or self._ambil_nik_login()
            pwd_val = ent_pass_reg.get() or self._ambil_password_reg3()
            if not nik_val or not pwd_val:
                toggle_bar_akun(force=True)
                self.app.tampilkan_popup_modern("Akun REG3", "NIK dan Password Web REG3 wajib diisi terlebih dahulu.", "warning")
                return
            sesuai_nik, nik_w, nik_p = cek_kesesuaian_nik_web(tampilkan_toast=True)
            if not sesuai_nik:
                toggle_bar_akun(force=True)
                self.app.tampilkan_popup_modern(
                    "NIK Login Web Tidak Sesuai",
                    f"NIK login web tidak sesuai dengan NIK login program!\n\n"
                    f"NIK Web REG3: {nik_w or '-'}\n"
                    f"NIK Login Program: {nik_p}\n\n"
                    f"Silakan sesuaikan NIK pada menu Akun REG3 terlebih dahulu.",
                    "warning",
                )
                return
            if nik_val != self._ambil_nik_login() or pwd_val != self._ambil_password_reg3():
                self._simpan_nik_reg3(nik_val)
                self._simpan_password_reg3(pwd_val)
                self._reset_sesi_reg3()

            cab_raw = cb_cabang.get().strip()
            kdcab_val = cab_raw.split("-", 1)[0].strip().upper() if "-" in cab_raw else cab_raw.upper()
            if state["mode"] == "baru" and kdcab_val not in CABANG_BY_CODE:
                self.app.tampilkan_popup_modern("Validasi", "Silakan pilih Cabang yang valid.", "warning")
                return

            kdtk_val = _parse_toko_code(ent_toko.get())
            if not kdtk_val:
                self.app.tampilkan_popup_modern("Validasi", "Kode Toko tidak boleh kosong.", "warning")
                return

            tgl_val = ent_tanggal.get().strip()
            try:
                datetime.strptime(tgl_val, "%Y-%m-%d")
            except ValueError:
                self.app.tampilkan_popup_modern("Validasi", "Format Tanggal harus YYYY-MM-DD (contoh: 2026-11-29).", "warning")
                return

            pic2_val = self._cocokkan_user(cb_pic2.get(), state["users_list"])
            if pic2_val is None:
                self.app.tampilkan_popup_modern("Validasi", f"Nama PIC 2 '{cb_pic2.get()}' tidak ada di daftar user REG3.", "warning")
                return

            pic3_val = self._cocokkan_user(cb_pic3.get(), state["users_list"])
            if pic3_val is None:
                self.app.tampilkan_popup_modern("Validasi", f"Nama PIC 3 '{cb_pic3.get()}' tidak ada di daftar user REG3.", "warning")
                return

            kat_lbl = opt_kategori.get()
            jenis_tugas_val = KATEGORI_LABEL_TO_VAL.get(kat_lbl, "Replikasi")

            tugas_val = opt_tugas.get().strip()
            if not tugas_val or tugas_val == TUGAS_PLACEHOLDER:
                self.app.tampilkan_popup_modern("Validasi", "Silakan pilih Tugas maintenance terlebih dahulu.", "warning")
                return

            ib1_val = ent_ibdata1.get().strip() if tugas_val == "MAINTENANCE IBDATA" else ""
            ib2_val = ent_ibdata2.get().strip() if tugas_val == "MAINTENANCE IBDATA" else ""
            sat1_val = opt_satuan1.get() if tugas_val == "MAINTENANCE IBDATA" else "MB"
            sat2_val = opt_satuan2.get() if tugas_val == "MAINTENANCE IBDATA" else "MB"
            if tugas_val == "MAINTENANCE IBDATA" and (not ib1_val or not ib2_val):
                self.app.tampilkan_popup_modern("Validasi", "IBDATA Sebelum dan IBDATA Sesudah wajib diisi untuk tugas MAINTENANCE IBDATA.", "warning")
                return

            ket1_val = txt_ket1.get("1.0", "end-1c").strip()
            if len(ket1_val) < 15 or len(ket1_val) > 200:
                self.app.tampilkan_popup_modern("Validasi", f"Keterangan harus 15–200 karakter (saat ini: {len(ket1_val)} karakter).", "warning")
                return

            ket2_val = ""
            if jenis_tugas_val == "Siaga":
                ket2_val = txt_ket2.get("1.0", "end-1c").strip()
                if len(ket2_val) < 15 or len(ket2_val) > 200:
                    self.app.tampilkan_popup_modern("Validasi", f"Keterangan Non Replikasi (SIAGA) harus 15–200 karakter (saat ini: {len(ket2_val)} karakter).", "warning")
                    return

            st_lbl = opt_status.get()
            status_val = state["status_label_to_val"].get(st_lbl, st_lbl)

            form_payload = {
                "kdcab": kdcab_val,
                "nama_cabang": CABANG_BY_CODE.get(kdcab_val, ""),
                "kdtk": kdtk_val,
                "toko_full": ent_toko.get().strip(),
                "tanggal": tgl_val,
                "pic1": ent_pic1.get().strip(),
                "pic2": pic2_val,
                "pic3": pic3_val,
                "jenisTugas": jenis_tugas_val,
                "tugas": tugas_val,
                "ibdata1": ib1_val,
                "satuanData1": sat1_val,
                "ibdata2": ib2_val,
                "satuanData2": sat2_val,
                "keterangan": ket1_val,
                "keterangan2": ket2_val,
                "statusKerjakan": status_val,
            }

            state["submitting"] = True
            teks_btn_lama = btn_simpan.cget("text")
            btn_simpan.configure(state="disabled", text="⏳  MENGIRIM KE WEB REG3...")
            btn_batal.configure(state="disabled")

            mode_kirim = state["mode"]
            edit_key_kirim = dict(state["edit_key"]) if state.get("edit_key") else None

            def worker_kirim():
                try:
                    if mode_kirim == "edit" and edit_key_kirim:
                        ok, msg = self.client.simpan_data_edit(nik_val, pwd_val, edit_key_kirim, form_payload)
                    else:
                        ok, msg = self.client.simpan_data_baru(nik_val, pwd_val, form_payload)
                except Exception as exc_send:
                    ok, msg = False, str(exc_send)

                def selesai():
                    if not win.winfo_exists():
                        if ok:
                            self.app.tampilkan_toast_kecil(msg, 3000, "success")
                        return
                    state["submitting"] = False
                    if ok:
                        _tutup_win_bersih()
                        self.app.tampilkan_toast_kecil(msg, 3200, "success")
                    else:
                        btn_simpan.configure(state="normal", text=teks_btn_lama)
                        btn_batal.configure(state="normal")
                        if "login" in msg.lower() or "password" in msg.lower():
                            toggle_bar_akun(force=True)
                        self.app.tampilkan_popup_modern("Gagal Simpan Web REG3", msg, "error")

                self.app.after(0, selesai)

            threading.Thread(target=worker_kirim, daemon=True).start()

        btn_simpan.configure(command=aksi_simpan)
        win.bind("<Escape>", lambda _e: _tutup_win_bersih())
        win.bind("<Control-Return>", lambda _e: aksi_simpan())
        refresh_kondisional()
        cek_kesesuaian_nik_web(tampilkan_toast=True)
