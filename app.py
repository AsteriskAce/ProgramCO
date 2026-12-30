import customtkinter as ctk
import tkinter as tk
from tkinter import messagebox
from bs4 import BeautifulSoup, XMLParsedAsHTMLWarning
from PIL import Image, ImageTk
import requests
import json
import os
import shutil
import re
import io
import sys
import hashlib
import threading
import queue
import time
import importlib
import warnings
import mimetypes
import tempfile
import configparser
from urllib.parse import urlparse, urljoin
import concurrent.futures
import remote_toko  # PyInstaller hidden-import anchor
import constants
import security_store
import theme
from constants import (
    APP_DIR,
    CONFIG_FILE,
    CONFIG_BACKUP_FILE,
    CONFIG_LOCK,
    APP_ERROR_LOG_FILE,
    APP_ERROR_LOG_LOCK,
    SETUP_FILE,
    LOG_BOT_FILE,
    SMART_ASSISTANT_CENTRAL_DIR,
    SMART_ASSISTANT_CENTRAL_FILE,
    SMART_ASSISTANT_FILE,
    SMART_ASSISTANT_LOCK,
    LAMPIRAN_DIR,
    LAMPIRAN_HISTORY_FILE,
    LAMPIRAN_LOCK,
)
from sql_tools import SqlToolsMixin
from sync_tools import SyncToolsMixin
from lampiran_manager import LampiranManagerMixin

# Pastikan file kode di atas kamu simpan sebagai 'toolkit_edp.py' satu folder dengan app.py
from toolkit_edp import DatabaseUtilityFrame 

warnings.filterwarnings("ignore", category=XMLParsedAsHTMLWarning)
_RE_TBODY_DATA = re.compile(r'<tbody\b[^>]*ui-datatable-data[^>]*>.*?</tbody>', re.IGNORECASE | re.DOTALL)
_RE_NO_CO = re.compile(r'^\d{2}[A-Za-z]\d{5,}$')
_APP_ERROR_LOG_QUEUE = queue.Queue(maxsize=400)
_APP_ERROR_LOG_STARTED = False
_APP_ERROR_LOG_START_LOCK = threading.Lock()
HISTORY_LOG_DIR = getattr(constants, "HISTORY_LOG_DIR", os.path.join(APP_DIR, "history_log"))
HISTORY_LOG_LOCK = getattr(constants, "HISTORY_LOG_LOCK", threading.RLock())
_HISTORY_TXT_QUEUE = queue.Queue(maxsize=800)
_HISTORY_TXT_STARTED = False
_HISTORY_TXT_START_LOCK = threading.Lock()


def _history_txt_writer_loop():
    """Writer latar belakang tunggal untuk file history harian .txt agar drive jaringan tidak pernah macet."""
    while True:
        filepath, baris = _HISTORY_TXT_QUEUE.get()
        try:
            with HISTORY_LOG_LOCK:
                os.makedirs(os.path.dirname(filepath), exist_ok=True)
                with open(filepath, "a", encoding="utf-8", errors="ignore") as f_h:
                    f_h.write(baris)
        except Exception:
            pass


def _ensure_history_txt_worker():
    global _HISTORY_TXT_STARTED
    if _HISTORY_TXT_STARTED:
        return
    with _HISTORY_TXT_START_LOCK:
        if not _HISTORY_TXT_STARTED:
            _HISTORY_TXT_STARTED = True
            threading.Thread(target=_history_txt_writer_loop, daemon=True).start()


def _error_log_writer_loop():
    """Writer latar belakang tunggal agar main thread & worker tidak pernah macet saat menulis ke disk/V:."""
    while True:
        baris, max_bytes = _APP_ERROR_LOG_QUEUE.get()
        try:
            with APP_ERROR_LOG_LOCK:
                if os.path.isfile(APP_ERROR_LOG_FILE):
                    try:
                        if os.path.getsize(APP_ERROR_LOG_FILE) >= int(max_bytes):
                            bak_log = APP_ERROR_LOG_FILE + ".1"
                            try:
                                if os.path.isfile(bak_log):
                                    os.remove(bak_log)
                            except OSError:
                                pass
                            os.replace(APP_ERROR_LOG_FILE, bak_log)
                    except OSError:
                        pass
                with open(APP_ERROR_LOG_FILE, "a", encoding="utf-8", errors="ignore") as f_err:
                    f_err.write(baris)
        except Exception:
            pass


def _ensure_error_log_worker():
    global _APP_ERROR_LOG_STARTED
    if _APP_ERROR_LOG_STARTED:
        return
    with _APP_ERROR_LOG_START_LOCK:
        if not _APP_ERROR_LOG_STARTED:
            _APP_ERROR_LOG_STARTED = True
            threading.Thread(target=_error_log_writer_loop, daemon=True).start()


class _FastLabel(tk.Label):
    """Pengganti CTkLabel ringan berbasis tk.Label native dengan dukungan live Dark/Light theme."""

    @staticmethod
    def _resolve_color(val, fallback_token):
        if val is None or val == "transparent":
            return theme.c(fallback_token)
        if isinstance(val, (tuple, list)) and len(val) >= 2:
            return val[0 if theme.get_mode() == "light" else 1]
        if isinstance(val, str) and val in theme.DARK:
            return theme.c(val)
        return val

    def __init__(self, master, text="", text_color=None, fg_color=None, font=None,
                 anchor="w", justify="left", wraplength=0, ui_scale=0.8,
                 bg_token="BG_CARD", fg_token="TEXT_PRIMARY", **kwargs):
        self._ui_scale = float(ui_scale) if ui_scale and ui_scale > 0 else 1.0
        self._theme_bg_token = bg_token
        self._theme_fg_token = fg_token
        bg_val = self._resolve_color(fg_color, bg_token)
        fg_val = self._resolve_color(text_color, fg_token)
        tk_kw = {
            "text": text,
            "fg": fg_val,
            "bg": bg_val,
            "anchor": anchor,
            "justify": justify,
            "bd": 0,
            "highlightthickness": 0,
            "padx": kwargs.pop("padx", 0),
            "pady": kwargs.pop("pady", 0),
        }
        if font is not None:
            if hasattr(font, "create_scaled_tuple"):
                try:
                    tk_kw["font"] = font.create_scaled_tuple(self._ui_scale)
                except Exception:
                    tk_kw["font"] = font
            else:
                tk_kw["font"] = font
        if wraplength:
            tk_kw["wraplength"] = max(40, int(wraplength * self._ui_scale))
        if "width" in kwargs and kwargs["width"]:
            tk_kw["width"] = kwargs.pop("width")
        super().__init__(master, **tk_kw)

    def configure(self, cnf=None, **kwargs):
        if "fg_token" in kwargs:
            self._theme_fg_token = kwargs.pop("fg_token")
        if "bg_token" in kwargs:
            self._theme_bg_token = kwargs.pop("bg_token")
        if "text_color" in kwargs:
            kwargs["fg"] = self._resolve_color(kwargs.pop("text_color"), getattr(self, "_theme_fg_token", "TEXT_PRIMARY"))
        if "fg_color" in kwargs:
            kwargs["bg"] = self._resolve_color(kwargs.pop("fg_color"), getattr(self, "_theme_bg_token", "BG_CARD"))
        if "wraplength" in kwargs:
            wl = kwargs.pop("wraplength")
            kwargs["wraplength"] = max(40, int(wl * self._ui_scale)) if wl else 0
        return super().configure(cnf, **kwargs)

ctk.set_appearance_mode("Dark")
ctk.set_default_color_theme("blue")

ctk.set_widget_scaling(0.8)
ctk.set_window_scaling(0.8)

# =============================================================================
# 🔒 SINGLE-INSTANCE GUARD & HELPER WIN32 TASKBAR (AMAN 32-BIT WIN7 & 64-BIT WIN10)
# =============================================================================
_WIN32_API_CACHE = None


def _get_win32_apis():
    """Inisialisasi fungsi Win32 dengan argtypes/restype wintypes agar aman di Python 32-bit & 64-bit."""
    global _WIN32_API_CACHE
    if _WIN32_API_CACHE is not None:
        return _WIN32_API_CACHE
    if os.name != "nt":
        _WIN32_API_CACHE = (None, None)
        return _WIN32_API_CACHE
    try:
        import ctypes
        from ctypes import wintypes

        user32 = ctypes.WinDLL("user32", use_last_error=True)
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

        user32.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
        user32.GetAncestor.restype = wintypes.HWND

        user32.GetParent.argtypes = [wintypes.HWND]
        user32.GetParent.restype = wintypes.HWND

        user32.GetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.GetWindowLongW.restype = wintypes.LONG

        user32.SetWindowLongW.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.LONG]
        user32.SetWindowLongW.restype = wintypes.LONG

        user32.SetWindowPos.argtypes = [
            wintypes.HWND, wintypes.HWND,
            ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
            wintypes.UINT,
        ]
        user32.SetWindowPos.restype = wintypes.BOOL

        user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.ShowWindow.restype = wintypes.BOOL

        user32.SetForegroundWindow.argtypes = [wintypes.HWND]
        user32.SetForegroundWindow.restype = wintypes.BOOL

        user32.BringWindowToTop.argtypes = [wintypes.HWND]
        user32.BringWindowToTop.restype = wintypes.BOOL

        user32.AllowSetForegroundWindow.argtypes = [wintypes.DWORD]
        user32.AllowSetForegroundWindow.restype = wintypes.BOOL

        user32.IsWindow.argtypes = [wintypes.HWND]
        user32.IsWindow.restype = wintypes.BOOL

        user32.IsIconic.argtypes = [wintypes.HWND]
        user32.IsIconic.restype = wintypes.BOOL

        kernel32.CreateMutexW.argtypes = [wintypes.LPVOID, wintypes.BOOL, wintypes.LPCWSTR]
        kernel32.CreateMutexW.restype = wintypes.HANDLE

        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL

        _WIN32_API_CACHE = (user32, kernel32)
    except Exception:
        _WIN32_API_CACHE = (None, None)
    return _WIN32_API_CACHE


def _get_root_hwnd_win32(tk_win):
    """Ambil top-level HWND yang valid untuk widget Tk/CTk di Windows 32-bit & 64-bit."""
    if os.name != "nt" or tk_win is None:
        return 0
    user32, _ = _get_win32_apis()
    if user32 is None:
        return 0
    try:
        if not tk_win.winfo_exists():
            return 0
        tk_win.update_idletasks()
        raw_id = int(tk_win.winfo_id())
        GA_ROOT = 2
        hwnd = int(user32.GetAncestor(raw_id, GA_ROOT) or 0)
        if not hwnd:
            hwnd = int(user32.GetParent(raw_id) or 0)
        return hwnd or raw_id
    except Exception:
        return 0


def _ensure_taskbar_style_win32(hwnd, force_reregister=False):
    """Pastikan jendela frameless (overrideredirect) terdaftar di Taskbar & Alt+Tab Windows."""
    if os.name != "nt" or not hwnd:
        return False
    user32, _ = _get_win32_apis()
    if user32 is None:
        return False
    try:
        if not user32.IsWindow(hwnd):
            return False
        GWL_EXSTYLE = -20
        WS_EX_APPWINDOW = 0x00040000
        WS_EX_TOOLWINDOW = 0x00000080
        SW_HIDE = 0
        SW_SHOW = 5
        SWP_NOMOVE = 0x0002
        SWP_NOSIZE = 0x0001
        SWP_NOZORDER = 0x0004
        SWP_NOACTIVATE = 0x0010
        SWP_FRAMECHANGED = 0x0020

        style = int(user32.GetWindowLongW(hwnd, GWL_EXSTYLE))
        new_style = (style & ~WS_EX_TOOLWINDOW) | WS_EX_APPWINDOW
        need_update = bool(force_reregister or (new_style != style))
        if not need_update:
            return True

        # Transisi SW_HIDE -> SetWindowLongW -> SW_SHOW memaksa Explorer/Taskbar mendaftarkan ikon kembali
        if force_reregister:
            user32.ShowWindow(hwnd, SW_HIDE)
        user32.SetWindowLongW(hwnd, GWL_EXSTYLE, new_style)
        user32.SetWindowPos(
            hwnd, 0, 0, 0, 0, 0,
            SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED,
        )
        if force_reregister:
            user32.ShowWindow(hwnd, SW_SHOW)
        return True
    except Exception:
        return False


class _SingleInstanceGuard:
    """Mencegah program terbuka lebih dari 1 kali per folder & memunculkan ulang jendela yang ada."""

    def __init__(self, app_dir):
        norm_dir = os.path.normcase(os.path.abspath(str(app_dir or ".")))
        self.key = hashlib.sha1(norm_dir.encode("utf-8", errors="ignore")).hexdigest()[:12]
        self.mutex_name = f"Local\\KomplainOnlineV2_SingleInstance_{self.key}"
        base_local = os.environ.get("LOCALAPPDATA") or tempfile.gettempdir()
        self.state_dir = os.path.join(base_local, "KomplainOnlineV2")
        self.state_file = os.path.join(self.state_dir, f"instance_{self.key}.json")
        self.wakeup_file = os.path.join(self.state_dir, f"wakeup_{self.key}.sig")
        self._mutex_handle = None
        self._owned = False

    def acquire(self):
        """Ambil kunci single-instance. Kembalikan True jika ini instance pertama, False jika sudah berjalan."""
        if os.name != "nt":
            self._owned = True
            return True
        try:
            import ctypes
            _, kernel32 = _get_win32_apis()
            if kernel32 is None:
                self._owned = True
                return True
            ctypes.set_last_error(0)
            handle = kernel32.CreateMutexW(None, False, self.mutex_name)
            err = ctypes.get_last_error()
            ERROR_ALREADY_EXISTS = 183
            if not handle:
                self._owned = True
                return True
            if err == ERROR_ALREADY_EXISTS:
                try:
                    kernel32.CloseHandle(handle)
                except Exception:
                    pass
                self._mutex_handle = None
                self._owned = False
                return False
            self._mutex_handle = handle
            self._owned = True
            try:
                if os.path.isfile(self.wakeup_file):
                    os.remove(self.wakeup_file)
            except OSError:
                pass
            return True
        except Exception:
            self._owned = True
            return True

    def update_window_info(self, hwnd=0, login_hwnd=0):
        """Catat PID & HWND jendela aktif ke disk lokal agar instance kedua bisa langsung membangunkannya."""
        if not self._owned:
            return
        try:
            os.makedirs(self.state_dir, exist_ok=True)
            payload = {
                "pid": os.getpid(),
                "hwnd": int(hwnd or 0),
                "login_hwnd": int(login_hwnd or 0),
                "ts": time.time(),
            }
            tmp = self.state_file + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fp:
                json.dump(payload, fp)
            os.replace(tmp, self.state_file)
        except Exception:
            pass

    def signal_existing_instance(self):
        """Kirim sinyal bangun + angkat jendela instance pertama ke depan dan kembalikan ikon Taskbar."""
        try:
            os.makedirs(self.state_dir, exist_ok=True)
            tmp = self.wakeup_file + ".tmp"
            with open(tmp, "w", encoding="utf-8") as fp:
                fp.write(str(time.time()))
            os.replace(tmp, self.wakeup_file)
        except Exception:
            pass

        if os.name != "nt":
            return
        try:
            user32, _ = _get_win32_apis()
            if user32 is None or not os.path.isfile(self.state_file):
                return
            with open(self.state_file, "r", encoding="utf-8") as fp:
                info = json.load(fp)
            pid = int(info.get("pid") or 0)
            if pid > 0:
                try:
                    user32.AllowSetForegroundWindow(pid)
                except Exception:
                    pass
            target_hwnd = int(info.get("login_hwnd") or 0)
            if not (target_hwnd and user32.IsWindow(target_hwnd)):
                target_hwnd = int(info.get("hwnd") or 0)
            if target_hwnd and user32.IsWindow(target_hwnd):
                SW_RESTORE = 9
                SW_SHOW = 5
                if user32.IsIconic(target_hwnd):
                    user32.ShowWindow(target_hwnd, SW_RESTORE)
                else:
                    user32.ShowWindow(target_hwnd, SW_SHOW)
                _ensure_taskbar_style_win32(target_hwnd, force_reregister=False)
                user32.BringWindowToTop(target_hwnd)
                user32.SetForegroundWindow(target_hwnd)
        except Exception:
            pass

    def consume_wakeup_signal(self):
        """Periksa & konsumsi sinyal bangun dari instance kedua."""
        if not self._owned:
            return False
        if not os.path.isfile(self.wakeup_file):
            return False
        try:
            os.remove(self.wakeup_file)
        except OSError:
            pass
        return True

    def release(self):
        """Lepaskan kernel Mutex & bersihkan file state saat aplikasi ditutup normal."""
        if self._owned:
            for p_del in (self.state_file, self.wakeup_file):
                try:
                    if os.path.isfile(p_del):
                        os.remove(p_del)
                except OSError:
                    pass
        if self._mutex_handle and os.name == "nt":
            try:
                _, kernel32 = _get_win32_apis()
                if kernel32 is not None:
                    kernel32.CloseHandle(self._mutex_handle)
            except Exception:
                pass
            self._mutex_handle = None
        self._owned = False


class AplikasiKomplain(ctk.CTk, SqlToolsMixin, SyncToolsMixin, LampiranManagerMixin):
    def __init__(self, instance_guard=None):
        super().__init__()
        self._instance_guard = instance_guard
        self._map_restore_bound = False
        self._single_inst_after_id = None
        self._taskbar_check_tick = 0
        self.title("Dashboard Komplain Online - PT Indomarco Prismatama")
        
        self.geometry("1600x900")
        self.minsize(1100, 700)
        
        self.withdraw()
        self.load_config()

        saved_mode = str(self.config_data.get("ui_theme", "dark") or "dark").strip().lower()
        theme.set_mode(saved_mode, apply_ctk=True)
        self._sinkronkan_atribut_tema()
        self.configure(fg_color=theme.T["BG_MAIN"])

        self.load_log_bot()
        self.reset_state()
        self.protocol("WM_DELETE_WINDOW", self._konfirmasi_keluar_aplikasi)
        self.tampilkan_jendela_login()
        self.tiket_sla_diperingatkan = set()
        self._mulai_pantau_single_instance()

    def _sinkronkan_atribut_tema(self):
        """Sinkronkan atribut warna instance dengan palet aktif (Dark / Light) di theme.py."""
        self.BG_MAIN = theme.c("BG_MAIN")
        self.BG_WELL = theme.c("BG_WELL")
        self.BG_SURFACE = theme.c("BG_SURFACE")
        self.BG_CARD = theme.c("BG_CARD")
        self.BG_INSET = theme.c("BG_INSET")
        self.COLOR_ACCENT = theme.c("ACCENT")
        self.COLOR_SUCCESS = theme.c("SUCCESS_TEXT")
        self.COLOR_DANGER = theme.c("DANGER_TEXT")
        self.COLOR_WARNING = theme.c("WARNING_TEXT")
        self.COLOR_ORANGE = theme.c("ORANGE_TEXT")
        self.FG_MUTED = theme.c("TEXT_MUTED")
        self.FG_TEXT = theme.c("TEXT_PRIMARY")
        self.BG_HEADER = self.BG_SURFACE
        self.BG_SIDEBAR = self.BG_SURFACE

    def terapkan_tema_ui(self, mode_baru, simpan=True):
        """Ganti tema Gelap <-> Terang secara live tanpa menutup aplikasi atau menghentikan worker."""
        mode = theme.set_mode(mode_baru, apply_ctk=True)
        self._sinkronkan_atribut_tema()
        if simpan and isinstance(getattr(self, "config_data", None), dict):
            self.config_data["ui_theme"] = mode
            self.save_config()

        try:
            self.configure(fg_color=theme.T["BG_MAIN"])
        except Exception:
            pass

        # Perbarui semua native tk widgets (_FastLabel, FastTextBox, tk.Frame)
        theme.refresh_tk_tree(self)

        # Reset cache style agar indikator dinamis langsung beradaptasi dengan tema baru
        self._last_reopen_btn_sig = None
        self._last_resolved_btn_sig = None
        self._last_tab_btn_style = {}
        self._last_umur_label_state = {}

        ico_tema = "☀" if mode == "dark" else "☾"
        for b_t in (getattr(self, "btn_toggle_tema", None), getattr(self, "btn_compact_tema", None)):
            if b_t is not None and b_t.winfo_exists():
                b_t.configure(text=ico_tema)
        try:
            self._render_panel_history(force=True)
            self._angkat_resize_grips()
        except Exception:
            pass

        try:
            self._sinkronkan_tombol_sort_umur()
            self._sinkronkan_tombol_filter_ai()
            self._sinkronkan_badge_link_health()
            self._sinkronkan_badge_mode_rage()
            self._terapkan_gaya_tombol_reopen()
            self._terapkan_gaya_tombol_resolved()
        except Exception:
            pass

        self._tutup_semua_popover()
        try:
            self._sinkronkan_gaya_tab_compact()
            self._sinkronkan_tombol_pin_compact()
        except Exception:
            pass
        try:
            if hasattr(self, "_panel_quick_ai_terbuka") and self._panel_quick_ai_terbuka():
                self._quick_ai_render_sig = None
                self._refresh_quick_ai_search(force=True)
        except Exception:
            pass

    def toggle_tema_ui(self):
        target = "light" if theme.get_mode() == "dark" else "dark"
        self.terapkan_tema_ui(target, simpan=True)
        lbl_m = "Mode Terang aktif" if target == "light" else "Mode Gelap aktif"
        self.tampilkan_toast_kecil(lbl_m, 1600, "info")

    def _ambil_skala_widget(self, widget=None):
        """Ambil faktor skala widget CustomTkinter dengan aman (CTk root tidak punya __widget_scaling)."""
        if widget is not None and hasattr(widget, "_get_widget_scaling"):
            try:
                val = float(widget._get_widget_scaling())
                if val > 0:
                    return val
            except Exception:
                pass
        try:
            st = getattr(ctk, "ScalingTracker", None)
            if st is not None and hasattr(st, "get_widget_scaling"):
                val = float(st.get_widget_scaling(widget or self))
                if val > 0:
                    return val
        except Exception:
            pass
        if hasattr(self, "_get_window_scaling"):
            try:
                val = float(self._get_window_scaling())
                if val > 0:
                    return val
            except Exception:
                pass
        return 0.8

    def _get_font(self, size=11, weight="normal", slant="roman", underline=False, family=None):
        """Cache global CTkFont agar pembuatan kartu & popup tidak menciptakan ratusan handle font baru."""
        cache = getattr(self, "_font_cache", None)
        if cache is None:
            cache = {}
            self._font_cache = cache
        key = (family, int(size), str(weight), str(slant), bool(underline))
        fnt = cache.get(key)
        if fnt is None:
            kw = {"size": int(size), "weight": str(weight), "slant": str(slant), "underline": bool(underline)}
            if family:
                kw["family"] = family
            fnt = ctk.CTkFont(**kw)
            cache[key] = fnt
        return fnt

    def catat_error_log(self, konteks, err, max_bytes=1572864, throttle_sec=10.0):
        """Catat error secara non-blocking dengan rate-limiting per-konteks (anti-spam & anti-freeze drive V:)."""
        try:
            pesan = str(err or "").strip()
            if not pesan:
                return
            now_m = time.monotonic()
            rate_map = getattr(self, "_error_log_rate_map", None)
            if rate_map is None:
                rate_map = {}
                self._error_log_rate_map = rate_map
            sig = (str(konteks), pesan[:90])
            rec = rate_map.get(sig)
            suppressed = 0
            if isinstance(rec, list):
                last_ts, cnt_sup = rec[0], rec[1]
                if throttle_sec and (now_m - last_ts) < float(throttle_sec):
                    rec[1] = cnt_sup + 1
                    return
                suppressed = cnt_sup
                rec[0] = now_m
                rec[1] = 0
            else:
                if len(rate_map) >= 200:
                    rate_map.clear()
                rate_map[sig] = [now_m, 0]

            _ensure_error_log_worker()
            suf_sup = f" (+{suppressed} berulang)" if suppressed > 0 else ""
            baris = f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] [{konteks}] {pesan}{suf_sup}\n"
            try:
                _APP_ERROR_LOG_QUEUE.put_nowait((baris, int(max_bytes)))
            except queue.Full:
                pass
        except Exception:
            pass

    def _batal_housekeeping_memori(self):
        aid = getattr(self, "_housekeeping_after_id", None)
        if aid is not None:
            try:
                self.after_cancel(aid)
            except Exception:
                pass
            self._housekeeping_after_id = None

    def _jadwalkan_housekeeping_memori(self, interval_ms=600000):
        """Jadwalkan pembersihan cache & set berkala tiap 10 menit agar RAM tetap stabil di shift panjang."""
        self._batal_housekeeping_memori()
        if not getattr(self, "sistem_berjalan", False):
            return
        self._housekeeping_after_id = self.after(int(interval_ms), self._jalankan_housekeeping_memori)

    def _jalankan_housekeeping_memori(self):
        self._housekeeping_after_id = None
        if not getattr(self, "sistem_berjalan", False):
            return
        now_ts = time.time()
        try:
            with self.lock_tiket:
                # 1. Bersihkan cooldown & verifikasi yang sudah kadaluarsa
                for d_name in ("_open_release_cooldown", "_open_verified_alive_until"):
                    d_obj = getattr(self, d_name, None)
                    if isinstance(d_obj, dict):
                        for k_ex in [k for k, v in list(d_obj.items()) if float(v or 0.0) <= now_ts]:
                            d_obj.pop(k_ex, None)

                # 2. Bersihkan metadata DataTable yang expired (> 180s)
                dt_c = getattr(self, "_dt_meta_cache", None)
                if isinstance(dt_c, dict):
                    for k_ex in [k for k, v in list(dt_c.items()) if not (isinstance(v, tuple) and (now_ts - float(v[0])) < 180.0)]:
                        dt_c.pop(k_ex, None)

                # 3. Batasi ukuran set yang tumbuh sepanjang shift (pertahankan tiket aktif/pending)
                aktif_set = set(getattr(self, "tiket_inprogress_aktif", {}).keys()) | set(getattr(self, "antrian_pending", {}).keys())
                for s_name, lim in (("tiket_diabaikan", 400), ("tiket_resolved_blacklist", 400), ("tiket_sla_diperingatkan", 300)):
                    s_obj = getattr(self, s_name, None)
                    if isinstance(s_obj, set) and len(s_obj) > lim:
                        keep = {x for x in s_obj if x in aktif_set or (isinstance(x, str) and x.startswith("OPN_") and x[4:] in aktif_set)}
                        s_obj.clear()
                        s_obj.update(keep)

                # 4. Batasi cache detail & info toko
                for c_name, lim in (("_store_info_cache", 500), ("_inprogress_detail_cache", 150), ("_resolved_outbound_cache", 100)):
                    c_obj = getattr(self, c_name, None)
                    if isinstance(c_obj, dict) and len(c_obj) > lim:
                        kelebihan = len(c_obj) - (lim - 40)
                        for k_old in list(c_obj.keys())[:max(1, kelebihan)]:
                            if k_old not in aktif_set:
                                c_obj.pop(k_old, None)

                # 5. Batasi cache daftar masalah relasi
                cmr = getattr(self, "_cache_masalah_relasi", None)
                if isinstance(cmr, dict) and len(cmr) > 20:
                    for k_old in list(cmr.keys())[:len(cmr) - 12]:
                        cmr.pop(k_old, None)
        except Exception as exc_hk:
            self.catat_error_log("HOUSEKEEPING", exc_hk)
        finally:
            if getattr(self, "sistem_berjalan", False):
                self._jadwalkan_housekeeping_memori(600000)

    def switch_tab_kanan(self, tab_name):
        if tab_name == "history":
            tab_name = "log"
        for frm_n in ("frame_list_pending", "frame_history_panel", "frame_list_lampiran"):
            frm = getattr(self, frm_n, None)
            if frm is not None and frm.winfo_exists():
                frm.pack_forget()

        for btn_n in ("btn_tab_pending", "btn_tab_log", "btn_tab_lampiran"):
            btn = getattr(self, btn_n, None)
            if btn is not None and btn.winfo_exists():
                btn.configure(fg_color="transparent", text_color=theme.T["TEXT_MUTED"], border_width=1, border_color=theme.T["BORDER_SUBTLE"])

        if tab_name == "pending":
            self.frame_list_pending.pack(fill="both", expand=True, padx=10, pady=(5, 20))
            self.btn_tab_pending.configure(fg_color=theme.T["BG_ELEVATED"], text_color=theme.T["SUCCESS_TEXT"], border_width=1, border_color=theme.T["BORDER_DEFAULT"])
        elif tab_name == "lampiran":
            if hasattr(self, "frame_list_lampiran") and self.frame_list_lampiran.winfo_exists():
                self.frame_list_lampiran.pack(fill="both", expand=True, padx=10, pady=(5, 20))
            if hasattr(self, "btn_tab_lampiran") and self.btn_tab_lampiran.winfo_exists():
                self.btn_tab_lampiran.configure(fg_color=theme.T["BG_ELEVATED"], text_color=theme.T["INFO_TEXT"], border_width=1, border_color=theme.T["BORDER_DEFAULT"])
            self._render_panel_lampiran()
        else:
            if hasattr(self, "frame_history_panel") and self.frame_history_panel.winfo_exists():
                self.frame_history_panel.pack(fill="both", expand=True, padx=8, pady=(4, 14))
            self.btn_tab_log.configure(fg_color=theme.T["BG_ELEVATED"], text_color=theme.T["ACCENT_TEXT"], border_width=1, border_color=theme.T["BORDER_DEFAULT"])
            self._render_panel_history(force=True)

    def _sembunyikan_overlay_reopen(self):
        btn_ov = getattr(self, '_reopen_pulse_btn', None)
        if btn_ov is not None and btn_ov.winfo_exists():
            try:
                btn_ov.place_forget()
            except Exception:
                pass

    def _warna_kelip_reopen(self, step):
        return theme.PULSE_REOPEN[int(step) % len(theme.PULSE_REOPEN)]

    def _terapkan_gaya_tombol_reopen(self):
        """Terapkan subtle breathing pulse 2 warna (Merah <-> Surface) pada tombol REOPEN agar jelas tanpa melelahkan mata."""
        self._sembunyikan_overlay_reopen()
        if not (hasattr(self, 'btn_toggle_reopen') and self.btn_toggle_reopen.winfo_exists()):
            return
        jml_reop = len(getattr(self, 'tiket_reopen_aktif', {}))
        panel_open = bool(getattr(self, 'reopen_panel_terbuka', False))
        step_now = (int(getattr(self, 'blink_step', 0)) % 2) if jml_reop > 0 else -1
        sig = (jml_reop, panel_open, step_now)
        if getattr(self, '_last_reopen_btn_sig', None) == sig:
            return
        self._last_reopen_btn_sig = sig

        if jml_reop > 0:
            fg_c, tc_c, hov_c, brd_c = self._warna_kelip_reopen(step_now)
            self.btn_toggle_reopen.configure(
                text=f"Reopen ({jml_reop})",
                fg_color=fg_c,
                text_color=tc_c,
                hover_color=hov_c,
                border_width=1,
                border_color=brd_c
            )
        elif panel_open:
            self.btn_toggle_reopen.configure(
                text=f"Reopen ({jml_reop})",
                fg_color=theme.T["DANGER_BG"],
                text_color=theme.T["DANGER_TEXT"],
                hover_color=theme.T["BG_HOVER"],
                border_width=1,
                border_color=theme.T["DANGER_BORDER"]
            )
        else:
            self.btn_toggle_reopen.configure(
                text=f"Reopen ({jml_reop})",
                fg_color=theme.T["BG_ELEVATED"],
                text_color=theme.T["TEXT_SECONDARY"],
                hover_color=theme.T["BG_HOVER"],
                border_width=1,
                border_color=theme.T["BORDER_SUBTLE"]
            )
        self._sinkronkan_label_tab_compact("reopen", f"Reop ({jml_reop})", pulse=(jml_reop > 0), pulse_step=step_now, accent_tok="DANGER_TEXT")

    def _terapkan_gaya_tombol_resolved(self):
        """Update counter & subtle breathing pulse 2 warna pada tombol RESOLVED."""
        jml_res = len(getattr(self, 'tiket_resolved_aktif', {}))
        if hasattr(self, 'lbl_header_resolved') and self.lbl_header_resolved.winfo_exists():
            txt_hdr = f"RESOLVED ({jml_res})"
            if getattr(self, '_last_resolved_hdr_txt', None) != txt_hdr:
                self._last_resolved_hdr_txt = txt_hdr
                self.lbl_header_resolved.configure(text=txt_hdr)

        if not (hasattr(self, 'btn_toggle_relasi') and self.btn_toggle_relasi.winfo_exists()):
            return
        panel_open = bool(getattr(self, 'relasi_panel_terbuka', False))
        step_now = (int(getattr(self, 'resolved_blink_step', 0)) % 2) if jml_res > 0 else -1
        sig = (jml_res, panel_open, step_now)
        if getattr(self, '_last_resolved_btn_sig', None) == sig:
            return
        self._last_resolved_btn_sig = sig

        if jml_res > 0:
            fg_c, tc_c, hov_c, brd_c = theme.PULSE_RESOLVED[step_now % len(theme.PULSE_RESOLVED)]
            self.btn_toggle_relasi.configure(
                text=f"Resolved ({jml_res})",
                fg_color=fg_c,
                text_color=tc_c,
                hover_color=hov_c,
                border_width=1,
                border_color=brd_c
            )
        elif panel_open:
            self.btn_toggle_relasi.configure(
                text=f"Resolved ({jml_res})",
                fg_color=theme.T["SUCCESS_BG"],
                text_color=theme.T["SUCCESS_TEXT"],
                hover_color=theme.T["BG_HOVER"],
                border_width=1,
                border_color=theme.T["SUCCESS_BORDER"]
            )
        else:
            self.btn_toggle_relasi.configure(
                text=f"Resolved ({jml_res})",
                fg_color=theme.T["BG_ELEVATED"],
                text_color=theme.T["TEXT_SECONDARY"],
                hover_color=theme.T["BG_HOVER"],
                border_width=1,
                border_color=theme.T["BORDER_SUBTLE"]
            )
        self._sinkronkan_label_tab_compact("relasi", f"Res ({jml_res})", pulse=(jml_res > 0), pulse_step=step_now, accent_tok="SUCCESS_TEXT")

    def _loop_kelip_reopen(self):
        """Loop subtle pulse ringan (800ms) untuk REOPEN & RESOLVED saat ada data masuk."""
        self._reopen_blink_after_id = None
        if not getattr(self, 'sistem_berjalan', False):
            self._sembunyikan_overlay_reopen()
            return

        # Hemat CPU saat jendela sedang di-minimize
        try:
            if self.state() == "iconic":
                self._reopen_blink_after_id = self.after(1200, self._loop_kelip_reopen)
                return
        except Exception:
            pass

        jml_reop = len(getattr(self, 'tiket_reopen_aktif', {}))
        jml_res = len(getattr(self, 'tiket_resolved_aktif', {}))
        if jml_reop > 0:
            self.blink_step = (int(getattr(self, 'blink_step', 0)) + 1) % 2
            self._terapkan_gaya_tombol_reopen()
        if jml_res > 0:
            self.resolved_blink_step = (int(getattr(self, 'resolved_blink_step', 0)) + 1) % 2
            self._terapkan_gaya_tombol_resolved()

        jeda_ms = theme.PULSE_INTERVAL_MS if (jml_reop > 0 or jml_res > 0) else 1500
        self._reopen_blink_after_id = self.after(jeda_ms, self._loop_kelip_reopen)

    def update_count_kanan(self):
        # Deteksi otomatis CO yang dikirim lewat inprogres.py (log_kirim_aktif) agar ikut tercatat di HIS .txt
        try:
            self._pantau_perubahan_log_kirim_ke_history()
        except Exception:
            pass

        jml_pending = len(getattr(self, 'antrian_pending', {}))
        # Angka HIS khusus menghitung proses INPROGRESS yang sedang berjalan (1 saat berjalan, kembali 0 saat selesai)
        jml_his = len(getattr(self, 'log_kirim_aktif', {}))
        jml_lamp = len(getattr(self, 'lampiran_history', [])) + len(getattr(self, '_dl_active_tasks', {}) or {})
        jml_bot = len(getattr(self, 'log_bot_data', []))

        prev = getattr(self, '_last_count_kanan_vals', None) or ()
        cur = (jml_pending, jml_his, jml_lamp, jml_bot)
        if prev != cur:
            self._last_count_kanan_vals = cur
            if hasattr(self, 'btn_tab_pending') and self.btn_tab_pending.winfo_exists():
                self.btn_tab_pending.configure(text=f"PND ({jml_pending})")
            if hasattr(self, 'btn_tab_log') and self.btn_tab_log.winfo_exists():
                self.btn_tab_log.configure(text=f"HIS ({jml_his})")
            if hasattr(self, 'btn_tab_lampiran') and self.btn_tab_lampiran.winfo_exists():
                self.btn_tab_lampiran.configure(text=f"LMP ({jml_lamp})")
            flt_btns = getattr(self, '_his_filter_btns', None) or {}
            btn_inp_f = flt_btns.get("INP")
            if btn_inp_f is not None and btn_inp_f.winfo_exists():
                btn_inp_f.configure(text=f"INP({jml_his})" if jml_his > 0 else "INP")
            btn_bot_f = flt_btns.get("Bot")
            if btn_bot_f is not None and btn_bot_f.winfo_exists():
                btn_bot_f.configure(text=f"Bot({jml_bot})" if jml_bot > 0 else "Bot")
            for attr_d, txt_d in (
                ("btn_dock_pnd", f"PND {jml_pending}"),
                ("btn_dock_log", f"HIS {jml_his}"),
                ("btn_dock_lmp", f"LMP {jml_lamp}"),
            ):
                b_d = getattr(self, attr_d, None)
                if b_d is not None and b_d.winfo_exists():
                    b_d.configure(text=txt_d)
            self._sinkronkan_gaya_tab_compact()

        # Update counter & status warna / kelap-kelip tombol RESOLVED & REOPEN
        self._terapkan_gaya_tombol_resolved()
        self._terapkan_gaya_tombol_reopen()
        if getattr(self, "_notepad_visible", False):
            self._perbarui_angka_notepad()

    def reset_state(self):
        self.nama_user = ""
        self.btn_filter = {}
        
        self.log_kirim_aktif = {} 
        self.sessions = {}
        self.view_states = {}
        self.tab_buttons = {} 
        
        self.sistem_berjalan = False
        self.sistem_pause = False
        self.limit_notif_shown = False
        self.blink_toggle = False
        self.blink_step = 0
        self.reopen_pulse_idx = 0
        self._reopen_blink_after_id = None
        self._reopen_pulse_btn = None
        self._reopen_pulse_fonts = {}
        self._radar_wakeup_event = threading.Event()
        self._open_wakeup_events = {}
        self._inprogress_detail_cache = {}
        self._dedicated_action_sessions = {}
        self._dedicated_action_locks = {}
        self._dl_session_pools = {}
        self._dl_pool_semaphores = {}
        self._dl_active_tasks = {}
        self._dl_manager_frame = None
        self._dl_manager_widgets = None
        self._dl_task_seq = 0
        self._dl_preview_offset = 0

        # Tambahkan flag untuk mengontrol status hidup/mati setiap node secara individu
        self.worker_aktif = {i: True for i in range(1, 21)}
        
        # Cari node tertinggi dari config.json
        max_node = 20
        if hasattr(self, 'config_data'):
            for k in self.config_data.keys():
                if k.startswith('tab') and self.config_data[k]:
                    try: max_node = max(max_node, int(k.replace('tab', '')))
                    except Exception: pass
                    
        # Ekstensi radar memory hingga max_node (dinamis)
        self.hasil_worker = {i: None for i in range(1, max_node + 1)} 
        self.worker_state = {i: "orange" for i in range(1, max_node + 1)} 
        self.tiket_terakhir_diambil = {i: None for i in range(1, max_node + 1)}
        self.rendered_data = {i: None for i in range(1, max_node + 1)}
        self.worker_aktif = {i: True for i in range(1, max_node + 1)}
        disabled_init = self.get_disabled_nodes() if hasattr(self, 'config_data') else set()
        self.worker_paused = {tid: True for tid in disabled_init}
        self._worker_gen = {}
        
        self.waktu_tiket_masuk = {} 
        self.ui_timer_labels = {} 
        self.tiket_diabaikan = set() 
        self.tiket_resolved_blacklist = set()
        self.tiket_sedang_eksekusi = set()
        self.tiket_open_sedang_proses = {}
        self.worker_rto_streak = {}
        self.worker_cooldown_until = {}
        self._last_queue_scan_ts = {}
        self._open_miss_counts = {}
        self._open_release_cooldown = {}
        self._open_verifying_release = set()
        self._open_verified_alive_until = {}
        self._node_stuck_since = {}
        self._open_auto_ambil_user = set()
        self._last_open_sort_order = None
        self._last_inprog_sort_order = None
        self._quick_ai_pending_close = False
        self._rage_host_semaphores = {}
        self._rage_close_semaphores = {}
        self._rage_host_backoff_until = {}
        self._rage_host_rto_streak = {}
        self._rage_host_last_poll_ts = {}
        self._rage_host_has_more = {}
        self._worker_queue_keys = {}
        self._worker_logged_in = set()
        self._link_health = {}
        self._node_active_server = {}
        self._link_blacklist_ttl = 150.0
        self._store_info_cache = {}
        self.kredensial = {"user": "", "pass": ""}

        if not hasattr(self, 'lock_tiket'):
            self.lock_tiket = threading.Lock()
            
        self.tap_sedang_proses = set()
        self.tiket_sedang_diedit = {}
        self.saran_aktif = None
        
        self.tiket_inprogress_aktif = {} 
        self.card_inprog_widgets = {}

        self.tiket_reopen_aktif = {}
        self.card_reopen_widgets = {}
        self.tiket_reopen_dinotif = set()
        self._reopen_taking_set = set()
        self._force_reopen_check = False

        self.tiket_resolved_aktif = {}
        self.tiket_resolved_tutup_blacklist = set()
        self.tiket_resolved_sedang_ditutup = set()
        self._resolved_header_status_lbl = None
        self.tiket_resolved_dinotif = set()
        self._resolved_outbound_cache = {}
        self._resolved_wakeup_event = threading.Event()
        self._resolved_search_token = 0
        self._resolved_view_mode = "auto"
        self._resolved_render_sig = None
        self.resolved_blink_step = 0

        self.relasi_panel_terbuka = False
        self.reopen_panel_terbuka = False
        self.ai_panel_maximized = False
        self.compact_mode = False
        self.compact_tab_aktif = "open"
        self.compact_sheet_aktif = None
        self.compact_always_on_top = False
        self._full_window_geometry = None
        self._full_window_state = None
        self._compact_nodes_popover = None
        self._compact_more_popover = None
        self._last_compact_node_txt = None
        self._floating_sa_win = None
        self._floating_sa_scroll = None
        self._floating_sa_no_co = None
        self._floating_sa_target_widget = None
        self._floating_sa_opened_ts = 0.0
        self._floating_sa_focus_after_id = None
        self._aktif_solusi_widget = None
        self._aktif_solusi_no_co = None
        self._floating_db_win = None
        self._floating_db_shell = None
        self._floating_db_opened_ts = 0.0
        self._floating_db_focus_after_id = None
        self._sedang_minimized = False
        self._frameless_aktif = False
        self._drag_win_offset = None
        self._full_is_workarea_max = False
        self._prev_log_kirim_keys = set()
        self.history_items = []
        self.resolved_history_items = []
        self.history_filter_val = "Semua"
        self._history_render_sig = None
        self._history_date_loaded = ""
        self._history_view_date = ""
        self._history_user_loaded = ""
        self.draft_solusi_co = {}
        self._draft_solusi_lock = threading.RLock()
        self._running_notif_queue = []
        self._running_notif_active = False
        self._running_notif_after_id = None
        self._running_notif_token = 0
        self._animating_open_nodes = {}
        self._anim_seq = 0
        self._active_fly_canvases = set()
        self._ping_popups = []
        self._resize_grips = []
        self._notepad_overlay = None
        self._notepad_text_lbl = None
        self._notepad_visible = False
        self._notepad_outside_since = None
        self._notepad_poll_after_id = None
        self._notepad_last_counts = None
        self._quick_ai_after_id = None
        self._quick_ai_batch_after_id = None
        self._quick_ai_batch_token = 0
        self._quick_ai_last_query = ""
        self._quick_ai_render_sig = None
        self._quick_ai_widgets = None
        self._quick_ai_fonts = None
        self._sa_cache_mtime = None
        self._sa_cache_data = None
        self._sa_cache_path = None
        self.quick_ai_sort_val = "Paling sering digunakan"
        self.quick_ai_filter_val = "Filter: Semua"
        self.quick_ai_author_val = "Semua"
        self.lampiran_history = self._load_lampiran_history()
        self._backup_login_checked = False
        self._exit_backup_dialog_open = False

        self.antrian_pending = {} 
        self.ui_umur_labels = {}
        self.waktu_eksekusi_terakhir = 0
        self._inprog_handler_cache = None
        self._last_reopen_btn_sig = None
        self._last_resolved_btn_sig = None
        self._last_resolved_hdr_txt = None
        self._last_count_kanan_vals = None
        self._last_hdr_open_txt = None
        self._last_hdr_inprog_txt = None
        self._last_tab_btn_style = {}
        self._last_umur_label_state = {}
        self._last_timer_label_text = {}
        self._dt_meta_cache = {}
        self._open_tbody_parse_cache = {}
        self._open_tbody_parse_lock = threading.Lock()
        self._pagination_locks = {}
        self._pagination_cooldown_until = {}
        self._sort_open_after_id = None
        self._sort_inprog_after_id = None
        self._housekeeping_after_id = None
        self._error_log_rate_map = {}
        self._notif_melayang_aktif = []

    def tampilkan_popup_modern(self, judul, pesan, tipe="info"):
        notif = ctk.CTkToplevel(self)
        notif.title(judul)
        
        window_width = 400
        window_height = 220
        notif.configure(fg_color=theme.T["BG_MAIN"])
        self.posisikan_popup_samping_compact(notif, window_width, window_height)
        
        notif.attributes("-topmost", True)
        notif.resizable(False, False)
        notif.grab_set() 
        
        warna = self.COLOR_SUCCESS if tipe == "info" else self.COLOR_DANGER
        icon = "✅" if tipe == "info" else "❌"
        if tipe == "warning":
            warna = self.COLOR_WARNING
            icon = "⚠️"

        bg_frame = ctk.CTkFrame(notif, fg_color=theme.T["BG_SURFACE"], corner_radius=15, border_width=2, border_color=warna)
        bg_frame.pack(fill="both", expand=True, padx=10, pady=10)

        ctk.CTkLabel(bg_frame, text=f"{icon}  {judul}", font=ctk.CTkFont(size=18, weight="bold"), text_color=warna).pack(pady=(25, 10))
        ctk.CTkLabel(bg_frame, text=pesan, font=ctk.CTkFont(size=13), text_color=theme.T["TEXT_PRIMARY"], wraplength=340, justify="center").pack(pady=(0, 20))
        
        ctk.CTkButton(bg_frame, text="MENGERTI", width=140, height=35, fg_color=warna, text_color="black", hover_color="#ffffff", font=ctk.CTkFont(weight="bold"), command=notif.destroy).pack(pady=(0, 20))

    def _tampilkan_bar_running_notif(self):
        """Tampilkan bar notifikasi berjalan tepat di atas dock '+ Buat CO / Web REG3' (atau di bawah body saat Mode Penuh)."""
        bar = getattr(self, "frame_running_notif", None)
        if bar is None or not bar.winfo_exists():
            return False
        if not bar.winfo_manager():
            body = getattr(self, "frame_body", None)
            if body is not None and body.winfo_exists() and body.winfo_manager():
                bar.pack(side="bottom", fill="x", before=body)
            else:
                bar.pack(side="bottom", fill="x")
        return True

    def _sembunyikan_bar_running_notif(self):
        bar = getattr(self, "frame_running_notif", None)
        if bar is not None and bar.winfo_exists() and bar.winfo_manager():
            try:
                bar.pack_forget()
            except Exception:
                pass

    def _lewati_running_notif_aktif(self, _event=None):
        """Klik bar notif berjalan untuk langsung lanjut ke notif berikutnya atau menutup."""
        aid = getattr(self, "_running_notif_after_id", None)
        if aid is not None:
            try:
                self.after_cancel(aid)
            except Exception:
                pass
            self._running_notif_after_id = None
        self._running_notif_token = int(getattr(self, "_running_notif_token", 0)) + 1
        self._running_notif_active = False
        self._proses_antrean_running_notif()

    def _proses_antrean_running_notif(self):
        """Jalankan satu per satu teks notifikasi meluncur dari KIRI ke KANAN di atas dock bawah."""
        if getattr(self, "_running_notif_active", False):
            return
        q = getattr(self, "_running_notif_queue", None)
        if not q:
            self._sembunyikan_bar_running_notif()
            return

        bar = getattr(self, "frame_running_notif", None)
        cv = getattr(self, "_running_notif_canvas", None)
        if bar is None or cv is None or (not bar.winfo_exists()) or (not cv.winfo_exists()):
            q.clear()
            return

        import math
        pesan, durasi_ms, tipe, _besar = q.pop(0)
        self._running_notif_active = True
        self._running_notif_token = int(getattr(self, "_running_notif_token", 0)) + 1
        token = self._running_notif_token

        gaya_tok = {
            "success": ("SUCCESS_BG", "SUCCESS_TEXT", "SUCCESS", "✓"),
            "error": ("DANGER_BG", "DANGER_TEXT", "DANGER", "✕"),
            "warning": ("WARNING_BG", "WARNING_TEXT", "WARNING", "⚡"),
            "info": ("ACCENT_BG", "ACCENT_TEXT", "ACCENT", "ℹ"),
        }
        bg_tok, fg_tok, line_tok, ikon_t = gaya_tok.get(str(tipe or "success").lower(), gaya_tok["success"])
        bg_c = theme.c(bg_tok)
        fg_c = theme.c(fg_tok)
        ln_c = theme.c(line_tok)

        self._tampilkan_bar_running_notif()
        try:
            bar.configure(fg_color=bg_c)
            cv.configure(bg=bg_c)
            cv.delete("all")
            self.update_idletasks()
            cw = max(240, int(cv.winfo_width() or 390))
            ch = max(20, int(cv.winfo_height() or 24))

            # Garis aksen 2px di sisi atas bar agar pemisahnya jelas
            cv.create_line(0, 1, cw + 40, 1, fill=ln_c, width=2, tags="accent_line")

            teks_clean = re.sub(r"[\r\n]+", "  •  ", str(pesan or "").strip())
            teks_full = f"{ikon_t}  {teks_clean}"
            txt_id = cv.create_text(
                -100, (ch // 2) + 1, text=teks_full, fill=fg_c,
                font=("Segoe UI", 9, "bold"), anchor="w", tags="marquee_txt"
            )
            bbox = cv.bbox(txt_id)
            tw = max(40, (bbox[2] - bbox[0])) if bbox else max(80, len(teks_full) * 7)

            x_start = float(-tw - 14)
            x_end = float(cw + 16)
            total_dist = x_end - x_start
            dur_total_ms = max(2400, min(4200, int(durasi_ms or 2600) + 450))
            step_ms = 20
            total_steps = max(45, int(dur_total_ms / step_ms))

            def _ease_marquee(p):
                if p <= 0.0:
                    return 0.0
                if p >= 1.0:
                    return 1.0
                return p - 0.14 * (math.sin(2.0 * math.pi * p) / (2.0 * math.pi))

            def _tick(step=0):
                if getattr(self, "_running_notif_token", 0) != token:
                    return
                if not cv.winfo_exists():
                    self._running_notif_active = False
                    return
                if step > total_steps:
                    self._running_notif_after_id = None
                    self._running_notif_active = False
                    self._proses_antrean_running_notif()
                    return
                p = step / float(total_steps)
                x_now = x_start + total_dist * _ease_marquee(p)
                try:
                    cv.coords(txt_id, x_now, (ch // 2) + 1)
                except Exception:
                    self._running_notif_active = False
                    return
                self._running_notif_after_id = self.after(step_ms, lambda nxt=step + 1: _tick(nxt))

            _tick(0)
        except Exception:
            self._running_notif_active = False
            self._sembunyikan_bar_running_notif()

    def tampilkan_toast_kecil(self, pesan, durasi_ms=2200, tipe="success", besar=False):
        """Tampilkan notifikasi berjalan (kiri -> kanan) tepat di atas menu '+ Buat CO / Web REG3'."""
        try:
            teks = str(pesan or "").strip()
            if not teks:
                return
            if not hasattr(self, "_running_notif_queue") or self._running_notif_queue is None:
                self._running_notif_queue = []

            if not (hasattr(self, "frame_running_notif") and self.frame_running_notif.winfo_exists()):
                return

            if self._running_notif_queue and self._running_notif_queue[-1][0] == teks:
                return
            if len(self._running_notif_queue) >= 4:
                self._running_notif_queue.pop(0)

            self._running_notif_queue.append((teks, int(durasi_ms or 2400), str(tipe or "success").lower(), bool(besar)))
            if not getattr(self, "_running_notif_active", False):
                self._proses_antrean_running_notif()
        except Exception:
            pass

    def salin_dengan_toast(self, teks, label=""):
        """Salin teks ke clipboard lalu tampilkan mini toast tanpa popup konfirmasi."""
        nilai = str(teks or "").strip()
        if not nilai:
            return
        try:
            self.clipboard_clear()
            self.clipboard_append(nilai)
            self.update_idletasks()
            pesan = f"{label} '{nilai}' disalin" if label else f"{nilai} disalin"
            self.tampilkan_toast_kecil(pesan)
        except Exception:
            pass

    def reload_aplikasi_penuh(self, event=None):
        try:
            kredensial_lama = dict(self.kredensial)
            nama_user_lama = self.nama_user
            config_lama = dict(self.config_data)

            self._flush_semua_draft_sebelum_tutup()
            self.sistem_berjalan = False
            self.sistem_pause = True
            time.sleep(0.3)

            for widget in self.winfo_children():
                widget.destroy()

            import app
            importlib.reload(app)
            for mod_name in ['constants', 'security_store', 'theme', 'sql_tools', 'sync_tools', 'lampiran_manager', 'inprogres', 'relasi', 'web_reg3']:
                if mod_name in sys.modules:
                    importlib.reload(sys.modules[mod_name])

            self.reset_state()
            self.kredensial = kredensial_lama
            self.nama_user = nama_user_lama
            self.config_data = config_lama

            self._load_history_hari_ini()
            self._load_draft_solusi_user()
            self.buat_antarmuka()
            self.set_mode_ringkas(True)
            self.after(60, self._aktifkan_frameless_window)
            self.mulai_semua_worker()

            self.tampilkan_toast_kecil("System Hot-Reload: app.py & seluruh modul diperbarui!", 2200, "info")
        except Exception as e:
            self.tampilkan_popup_modern("Reload Gagal", f"Terjadi kesalahan saat memuat ulang app.py:\n{e}", "error")
    
    def _cek_tiket_open_sudah_ada(self, no_k, exclude_tab_id=None, cek_sedang_proses=True, lease_detik=2.8):
        """Pastikan CO yang sama tidak diproses/tampil ganda; izinkan takeover otomatis bila node pengklaim macet/RTO."""
        if not no_k:
            return True
        if cek_sedang_proses:
            proses_map = getattr(self, 'tiket_open_sedang_proses', None)
            if isinstance(proses_map, dict):
                klaim = proses_map.get(no_k)
                if isinstance(klaim, dict):
                    owner_tid = klaim.get("tab_id")
                    umur_klaim = time.time() - float(klaim.get("ts") or 0.0)
                    owner_rto = int(getattr(self, 'worker_rto_streak', {}).get(owner_tid, 0) or 0) > 0
                    if owner_tid != exclude_tab_id and (not owner_rto) and umur_klaim < float(lease_detik):
                        return True
            elif isinstance(proses_map, set) and no_k in proses_map:
                return True
        if (
            no_k in getattr(self, 'tiket_inprogress_aktif', {})
            or no_k in getattr(self, 'antrian_pending', {})
            or no_k in getattr(self, 'tiket_sedang_eksekusi', set())
            or no_k in getattr(self, 'log_kirim_aktif', {})
            or no_k in getattr(self, 'tiket_resolved_blacklist', set())
        ):
            return True
        for tid, d in list(getattr(self, 'hasil_worker', {}).items()):
            if tid == exclude_tab_id:
                continue
            if isinstance(d, dict) and d.get("no_komplain") == no_k and not d.get("detail_loading"):
                return True
        for tid, val in list(getattr(self, 'tiket_terakhir_diambil', {}).items()):
            if tid == exclude_tab_id:
                continue
            if val == no_k:
                return True
        return False

    def _lepas_klaim_tiket_open(self, no_k, tab_id):
        """Lepaskan klaim sementara CO hanya jika masih dimiliki oleh tab_id ini (tidak menghapus takeover node lain)."""
        proses_map = getattr(self, 'tiket_open_sedang_proses', None)
        if isinstance(proses_map, dict):
            klaim = proses_map.get(no_k)
            if isinstance(klaim, dict) and klaim.get("tab_id") == tab_id:
                proses_map.pop(no_k, None)
        elif isinstance(proses_map, set):
            proses_map.discard(no_k)

    def _normalisasi_queue_key(self, url_queue):
        """Normalisasi URL antrian OPEN menjadi kunci unik (host:port, path, query) untuk sinkronisasi lintas node."""
        raw = str(url_queue or "").strip()
        p = urlparse(raw)
        if not p.netloc:
            return raw.lower()
        path_clean = re.sub(r';jsessionid=[^/?#]+', '', p.path or '', flags=re.IGNORECASE).lower()
        q_parts = sorted(kv for kv in (p.query or "").split("&") if kv and not kv.lower().startswith("jsessionid"))
        return (p.netloc.lower(), path_clean, "&".join(q_parts).lower())

    def _ekstrak_antrian_open_dari_html(self, html_q):
        """Parse SEMUA <tbody ... ui-datatable-data ...> dari HTML antrian OPEN; kembalikan (status, baris_list, live_ids).
        status: 'ROWS', 'EMPTY', atau 'INVALID'. Memakai Hash-Skip <tbody> agar BeautifulSoup dilewati 100% saat antrian tidak berubah."""
        if not html_q or "ui-datatable-data" not in html_q:
            return "INVALID", [], set()

        matches_dt = list(_RE_TBODY_DATA.finditer(html_q))
        if not matches_dt:
            return "INVALID", [], set()

        raw_chunks = [m.group(0) for m in matches_dt]
        # Fast-path tanpa BeautifulSoup jika semua <tbody> kosong
        if all(("no records found" in c.lower() and "<a" not in c.lower()) or ("<td" not in c.lower()) for c in raw_chunks):
            if any("no records found" in c.lower() for c in raw_chunks):
                return "EMPTY", [], set()
            return "INVALID", [], set()

        # Hash-Skip cache: jika isi <tbody> identik dengan scan sebelumnya, langsung pakai hasil parse tersimpan
        tb_sig = hashlib.blake2b("\x00".join(raw_chunks).encode("utf-8", errors="ignore"), digest_size=8).digest()
        parse_cache = getattr(self, "_open_tbody_parse_cache", None)
        parse_lock = getattr(self, "_open_tbody_parse_lock", None)
        if parse_cache is not None and parse_lock is not None:
            with parse_lock:
                hit = parse_cache.get(tb_sig)
                if hit is not None:
                    return hit[0], list(hit[1]), set(hit[2])

        best_baris = []
        best_ids = set()
        ada_empty_resmi = False

        for raw_tb in raw_chunks:
            raw_low = raw_tb.lower()
            if "no records found" in raw_low and "<a" not in raw_low:
                ada_empty_resmi = True
                continue
            if "<td" not in raw_low:
                continue

            frag = f"<table>{raw_tb}</table>"
            try:
                soup_tb = BeautifulSoup(frag, 'lxml')
            except Exception:
                soup_tb = BeautifulSoup(frag, 'html.parser')
            tbody = soup_tb.find('tbody')
            if tbody is None:
                continue

            txt_low = tbody.get_text(" ", strip=True).lower()
            if "no records found" in txt_low:
                ada_empty_resmi = True
                continue

            baris_list = tbody.find_all('tr', role='row') or tbody.find_all('tr')
            ids_tb = set()
            valid_rows = []
            for baris in baris_list:
                kol = baris.find_all('td')
                if len(kol) > 1:
                    a_t = kol[1].find('a')
                    nk = a_t.get_text(strip=True) if a_t else kol[1].get_text(strip=True)
                    if nk and (a_t is not None or _RE_NO_CO.match(nk)):
                        ids_tb.add(nk)
                        valid_rows.append(baris)

            if ids_tb and len(ids_tb) > len(best_ids):
                best_ids = ids_tb
                best_baris = valid_rows

        if best_ids:
            res_tuple = ("ROWS", best_baris, best_ids)
        elif ada_empty_resmi:
            res_tuple = ("EMPTY", [], set())
        else:
            res_tuple = ("INVALID", [], set())

        if parse_cache is not None and parse_lock is not None:
            with parse_lock:
                if len(parse_cache) >= 32:
                    parse_cache.clear()
                parse_cache[tb_sig] = (res_tuple[0], tuple(res_tuple[1]), frozenset(res_tuple[2]))

        return res_tuple[0], list(res_tuple[1]), set(res_tuple[2])

    def _ekstrak_no_komplain_open_dari_html(self, html_q):
        """Ekstrak set nomor CO OPEN dari <tbody ui-datatable-data> antrian; kembalikan None jika respons tidak valid."""
        status, _, ids = self._ekstrak_antrian_open_dari_html(html_q)
        if status == "ROWS":
            return ids
        if status == "EMPTY":
            return set()
        return None

    def _ekstrak_total_records_open(self, raw_txt):
        """Ekstrak totalRecords dari HTML/AJAX PrimeFaces DataTable OPEN (jika tersedia)."""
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

    def _ekstrak_info_halaman_open(self, raw_txt):
        """Kembalikan (page_start, total_records) dari paginator DataTable OPEN (mis. '1 - 10 dari 25' -> (1, 25))."""
        txt = raw_txt or ""
        page_start = 1
        total_rec = self._ekstrak_total_records_open(txt)
        m_range = re.search(r'(\d+)\s*-\s*(\d+)\s*(?:dari|of)\s*(\d+)', txt, re.IGNORECASE)
        if m_range:
            try:
                page_start = int(m_range.group(1))
                if total_rec is None:
                    total_rec = int(m_range.group(3))
            except ValueError:
                pass
        return page_start, total_rec

    def _ekstrak_meta_tabel_open(self, html_q):
        """Ekstrak form_id, dt_id, input filter, rpp_dd, form_extra, & total_records dari halaman antrian OPEN."""
        if not html_q:
            return None
        try:
            soup = BeautifulSoup(html_q, 'lxml')
        except Exception:
            soup = BeautifulSoup(html_q, 'html.parser')

        re_no_co = re.compile(r'^\d{2}[A-Za-z]\d{5,}$')
        best_tbody = None
        best_cnt = -1
        for tb in soup.find_all('tbody', class_=re.compile(r'ui-datatable-data', re.I)):
            rows = tb.find_all('tr', role='row') or tb.find_all('tr')
            cnt = 0
            for r in rows:
                kol = r.find_all('td')
                if len(kol) > 1:
                    a_t = kol[1].find('a')
                    nk = a_t.get_text(strip=True) if a_t else kol[1].get_text(strip=True)
                    if nk and (a_t is not None or re_no_co.match(nk)):
                        cnt += 1
            if cnt > best_cnt:
                best_cnt = cnt
                best_tbody = tb

        dt_id = None
        dt_div = None
        form_tag = None

        if best_tbody is not None:
            tb_id = str(best_tbody.get('id') or '').strip()
            if tb_id.endswith('_data'):
                dt_id = tb_id[:-5]
            dt_div = best_tbody.find_parent('div', class_=re.compile(r'\bui-datatable\b', re.I))
            if (not dt_id) and dt_div is not None and dt_div.get('id'):
                dt_id = dt_div.get('id')
            form_tag = best_tbody.find_parent('form')

        if dt_div is None:
            dt_div = soup.find('div', class_=re.compile(r'\bui-datatable\b', re.I))
            if (not dt_id) and dt_div is not None and dt_div.get('id'):
                dt_id = dt_div.get('id')

        if form_tag is None:
            form_tag = (dt_div.find_parent('form') if dt_div is not None else None) or soup.find('form', action=re.compile(r'inbound|complaint', re.I)) or soup.find('form')

        form_id = (form_tag.get('id') or form_tag.get('name')) if form_tag is not None else None
        if (not form_id) and dt_id and ':' in dt_id:
            form_id = dt_id.split(':')[0]
        if not form_id:
            form_id = 'form'
        if not dt_id:
            return None

        all_filter_inputs = []
        scope_hdr = dt_div if dt_div is not None else soup
        for th in scope_hdr.find_all('th'):
            inp = th.find('input')
            if inp and inp.get('name'):
                all_filter_inputs.append(inp.get('name'))

        rpp_dd = None
        for sel in scope_hdr.find_all('select'):
            sname = sel.get('name') or sel.get('id') or ''
            if 'rppdd' in sname.lower():
                rpp_dd = sname
                break

        form_extra = self.ekstrak_field_tambahan_form(soup, form_id)
        return {
            'form_id': form_id,
            'dt_id': dt_id,
            'all_filter_inputs': all_filter_inputs,
            'rpp_dd': rpp_dd,
            'form_extra': form_extra,
            'total_records': self._ekstrak_total_records_open(html_q),
        }

    def _kirim_page_open(self, session_worker, url_queue, meta, vs_curr, first_idx, rows_per_page=10, http_timeout=15):
        """Kirim AJAX pagination PrimeFaces untuk mengambil halaman 2, 3, ... dari tabel OPEN."""
        dt_id = meta['dt_id']
        form_id = meta['form_id']
        payload = {}
        payload.update(meta.get('form_extra') or {})
        for fn in meta.get('all_filter_inputs') or []:
            payload[fn] = ""
        payload.update({
            'javax.faces.partial.ajax': 'true',
            'javax.faces.source': dt_id,
            'javax.faces.partial.execute': dt_id,
            'javax.faces.partial.render': dt_id,
            'javax.faces.behavior.event': 'page',
            'javax.faces.partial.event': 'page',
            dt_id: dt_id,
            f'{dt_id}_pagination': 'true',
            f'{dt_id}_first': str(first_idx),
            f'{dt_id}_rows': str(rows_per_page),
            f'{dt_id}_encodeFeature': 'true',
            form_id: form_id,
            'javax.faces.ViewState': vs_curr,
        })
        if meta.get('rpp_dd'):
            payload[meta['rpp_dd']] = str(rows_per_page)
        headers = {
            'Faces-Request': 'partial/ajax',
            'X-Requested-With': 'XMLHttpRequest',
            'Referer': url_queue,
        }
        res = session_worker.post(url_queue, data=payload, headers=headers, timeout=http_timeout)
        vs_new = self.extract_viewstate(res.text) or vs_curr
        return res, vs_new

    def _ekstrak_baris_open_dari_ajax_page(self, xml_or_html):
        """Ekstrak (baris_list, live_ids) dari respons AJAX pagination PrimeFaces (<partial-response> CDATA <tr>...</tr>)."""
        teks_parse = str(xml_or_html or "")
        if not teks_parse:
            return [], set()

        if "<partial-response" in teks_parse.lower():
            blocks = re.findall(r'<!\[CDATA\[(.*?)\]\]>', teks_parse, re.DOTALL)
            teks_parse = "\n".join(b for b in blocks if "<tr" in b.lower() or "<td" in b.lower())
        elif re.search(r'<tbody\b[^>]*ui-datatable-data', teks_parse, re.IGNORECASE):
            st_h, brs_h, ids_h = self._ekstrak_antrian_open_dari_html(teks_parse)
            return (brs_h, ids_h) if st_h == "ROWS" else ([], set())

        if not teks_parse.strip():
            return [], set()
        if "no records found" in teks_parse.lower() and "<a" not in teks_parse.lower():
            return [], set()

        if "<table" not in teks_parse.lower():
            teks_parse = f"<table><tbody>{teks_parse}</tbody></table>"

        try:
            soup_p = BeautifulSoup(teks_parse, 'lxml')
        except Exception:
            soup_p = BeautifulSoup(teks_parse, 'html.parser')

        re_no_co = re.compile(r'^\d{2}[A-Za-z]\d{5,}$')
        baris_list = soup_p.find_all('tr', role='row') or soup_p.find_all('tr')
        valid_rows = []
        ids_set = set()
        for baris in baris_list:
            kol = baris.find_all('td')
            if len(kol) > 1:
                a_t = kol[1].find('a')
                nk = a_t.get_text(strip=True) if a_t else kol[1].get_text(strip=True)
                if nk and (a_t is not None or re_no_co.match(nk)):
                    ids_set.add(nk)
                    valid_rows.append(baris)
        return valid_rows, ids_set

    def _lepas_tiket_open_sudah_diambil(self, tab_id, no_komplain, alasan="sudah diambil PIC lain", cooldown_detik=10.0, tampilkan_toast=True):
        """Lepaskan otomatis node OPEN karena CO terkonfirmasi sudah tidak OPEN; pakai cooldown singkat (bukan blacklist permanen)."""
        d_prev_open = dict(self.hasil_worker.get(tab_id) or {}) if isinstance(self.hasil_worker.get(tab_id), dict) else {}
        with self.lock_tiket:
            if tab_id in self.tap_sedang_proses:
                return False
            if self.tiket_terakhir_diambil.get(tab_id) != no_komplain:
                return False
            if not hasattr(self, '_open_release_cooldown') or self._open_release_cooldown is None:
                self._open_release_cooldown = {}
            self.tiket_diabaikan.discard(f"OPN_{no_komplain}")
            if cooldown_detik and cooldown_detik > 0:
                self._open_release_cooldown[no_komplain] = time.time() + float(cooldown_detik)
            self._open_auto_ambil_user.discard(no_komplain)
            self.tiket_terakhir_diambil[tab_id] = None
            self.waktu_tiket_masuk.pop(tab_id, None)
            self.rendered_data[tab_id] = None
            self.ui_timer_labels.pop(tab_id, None)
            self.ui_umur_labels.pop(f"OPN_{tab_id}", None)
            self.worker_state[tab_id] = "red"
            self.hasil_worker[tab_id] = {"standby": "Area bersih. Monitoring dilanjutkan..."}
            self._open_miss_counts.pop(no_komplain, None)
            if hasattr(self, '_open_verified_alive_until') and isinstance(self._open_verified_alive_until, dict):
                self._open_verified_alive_until.pop(no_komplain, None)
            self._node_stuck_since.pop(tab_id, None)

        if "inprogress" not in str(alasan or "").lower():
            kd_t = str(d_prev_open.get("kode_toko") or "").strip()
            cab_t = str(d_prev_open.get("cabang_relasi") or "").strip()
            sub_t = f"{kd_t} ({cab_t})" if (kd_t and cab_t and cab_t != kd_t) else (kd_t or f"N-{tab_id}")
            self.catat_history("DULUAN", no_komplain, sub_t, f"{alasan} (N-{tab_id})")
            self.after(0, lambda t=tab_id, al=alasan: self._mainkan_animasi_kartu_inline(t, "stolen", extra_text=al))

        self._bangunkan_worker_open(target_tab_id=tab_id)
        if tampilkan_toast:
            self.after(0, lambda k=no_komplain, t=tab_id, al=alasan: self.tampilkan_toast_kecil(
                f"CO {k} {al} — N-{t} kembali memantau", 2000, "info"
            ))
        return True

    def _verifikasi_detail_sebelum_lepas_open(self, tab_id, no_komplain, detail_url):
        """Verifikasi langsung ke detail_url lewat sesi terisolasi sebelum melepas kartu OPEN.
        Wajib pastikan nomor CO eksak tampil & status field (bukan menu navigasi) benar-benar bukan OPEN."""
        try:
            base_u, app_n = self._parse_server_dari_url(detail_url)
            if not base_u or not app_n:
                return
            sesi_iso, lock_iso = self._dapatkan_sesi_terisolasi(base_u, app_n, force_relogin=False)
            with lock_iso:
                r_det = sesi_iso.get(detail_url, timeout=(4, 8))
                if self._cek_halaman_login(r_det):
                    self._lakukan_login_http(sesi_iso, base_u, app_n)
                    r_det = sesi_iso.get(detail_url, timeout=(4, 8))
                if r_det.status_code != 200 or self._cek_halaman_login(r_det):
                    return
                html_v = r_det.text or ""
                url_v = str(r_det.url or "").lower()
                if ("detail_complaint" not in url_v) and ("deskripsi masalah" not in html_v.lower()):
                    return

                # WAJIB: nomor CO eksak harus muncul di halaman detail! Jika sesi terisolasi hanya memuat template kosong / CO lain -> JANGAN lepas kartu!
                nk_u = str(no_komplain or "").strip().upper()
                if len(nk_u) >= 6 and (nk_u not in html_v.upper()):
                    return

                try:
                    soup_v = BeautifulSoup(html_v, 'lxml')
                except Exception:
                    soup_v = BeautifulSoup(html_v, 'html.parser')

                ambil_id_v, _, _ = self._ekstrak_tombol_ambil_dari_soup(soup_v)
                if ambil_id_v:
                    # TERBUKTI MASIH OPEN (tombol AMBIL masih ada!): JANGAN hapus kartu!
                    with self.lock_tiket:
                        self._open_miss_counts.pop(no_komplain, None)
                        if not hasattr(self, '_open_verified_alive_until') or self._open_verified_alive_until is None:
                            self._open_verified_alive_until = {}
                        self._open_verified_alive_until[no_komplain] = time.time() + 15.0
                    return

                # Baca field STATUS aktual di halaman detail (JANGAN cek substring di seluruh HTML karena menu samping selalu berisi kata INPROGRESS/RESOLVED/CLOSED!)
                status_aktual = ""
                status_label = soup_v.find(
                    lambda tag: tag.name in ['td', 'span', 'label', 'div'] and tag.get_text(strip=True).upper().rstrip(':') == 'STATUS'
                )
                if status_label:
                    parent_status = status_label.find_parent(['tr', 'div'])
                    if parent_status:
                        status_aktual = parent_status.get_text(separator=' ', strip=True).upper()

                if "OPEN" in status_aktual and "REOPEN" not in status_aktual:
                    # Status aktual masih OPEN -> pertahankan kartu!
                    with self.lock_tiket:
                        self._open_miss_counts.pop(no_komplain, None)
                        if not hasattr(self, '_open_verified_alive_until') or self._open_verified_alive_until is None:
                            self._open_verified_alive_until = {}
                        self._open_verified_alive_until[no_komplain] = time.time() + 15.0
                    return

                logs_v = self._ekstrak_daftar_pengambil_log(html_v)
                status_berubah = bool(
                    status_aktual
                    and any(st in status_aktual for st in ("INPROGRESS", "IN PROGRESS", "RESOLVED", "CLOSED", "PENDING"))
                )
                terkonfirmasi_diambil = bool(logs_v or status_berubah)
                if not terkonfirmasi_diambil:
                    return

                if logs_v and self._nama_cocok_user_login(logs_v[0]):
                    self._lepas_tiket_open_sudah_diambil(tab_id, no_komplain, alasan="sudah masuk INPROGRESS", cooldown_detik=15.0, tampilkan_toast=False)
                elif logs_v:
                    self._lepas_tiket_open_sudah_diambil(tab_id, no_komplain, alasan=f"sudah diambil {logs_v[0]}", cooldown_detik=15.0, tampilkan_toast=True)
                else:
                    self._lepas_tiket_open_sudah_diambil(tab_id, no_komplain, alasan="sudah diambil PIC lain", cooldown_detik=15.0, tampilkan_toast=True)
        except Exception:
            # Jika gagal cek jaringan/RTO, JANGAN pernah menghapus kartu OPEN dari layar
            pass
        finally:
            with self.lock_tiket:
                if hasattr(self, '_open_verifying_release') and isinstance(self._open_verifying_release, set):
                    self._open_verifying_release.discard(no_komplain)

    def _sinkronkan_tiket_open_hilang(self, queue_key, live_open_ids, total_baris_halaman=None, total_records=None, page_start=1):
        """Bandingkan kartu OPEN dengan daftar live Halaman 1. Abaikan jika snapshot bukan Halaman 1 atau masih ada halaman berikutnya."""
        now_ts = time.time()
        if not hasattr(self, '_last_queue_scan_ts') or self._last_queue_scan_ts is None:
            self._last_queue_scan_ts = {}
        if not hasattr(self, '_open_miss_counts') or self._open_miss_counts is None:
            self._open_miss_counts = {}
        if not hasattr(self, '_open_verifying_release') or self._open_verifying_release is None:
            self._open_verifying_release = set()
        if not hasattr(self, '_open_verified_alive_until') or self._open_verified_alive_until is None:
            self._open_verified_alive_until = {}
        self._last_queue_scan_ts[queue_key] = now_ts

        if not self.is_auto_release_open():
            return

        # Jika respons berasal dari Halaman 2+ (mis. paginator '11 - 14 dari 14'), JANGAN bandingkan terhadap kartu Halaman 1!
        if int(page_start or 1) > 1:
            return

        min_scans_rel = self.get_auto_release_scans()
        min_detik_rel = self.get_auto_release_detik()

        live_set = set(live_open_ids or ())
        halaman_penuh = (
            len(live_set) >= 10
            or (total_baris_halaman is not None and int(total_baris_halaman) >= 10)
            or (total_records is not None and int(total_records) > len(live_set))
        )

        kandidat_verifikasi = []
        kandidat_lepas_rage = []
        with self.lock_tiket:
            for tid, d_hw in list(self.hasil_worker.items()):
                if tid == 10 or tid in self.tap_sedang_proses:
                    continue
                if not (isinstance(d_hw, dict) and d_hw.get("no_komplain")):
                    continue
                if d_hw.get("detail_loading"):
                    continue
                if d_hw.get("queue_key") != queue_key:
                    continue
                no_k = d_hw.get("no_komplain")
                if self.tiket_terakhir_diambil.get(tid) != no_k:
                    continue
                waktu_masuk = float(d_hw.get("waktu_masuk") or self.waktu_tiket_masuk.get(tid, now_ts))
                if (now_ts - waktu_masuk) < 4.0:
                    continue
                if float(self._open_verified_alive_until.get(no_k, 0.0) or 0.0) > now_ts:
                    continue

                if no_k in live_set:
                    self._open_miss_counts.pop(no_k, None)
                elif halaman_penuh:
                    # Halaman 1 penuh (>= 10 baris / masih ada Hal. 2+): CO mungkin tergeser ke halaman 2, JANGAN auto-hapus!
                    continue
                elif int(d_hw.get("page_first") or 0) > 0 and (total_records is None or int(total_records) > len(live_set)):
                    # Kartu berasal dari Hal. 2+ dan tidak ada bukti total record <= live_set
                    continue
                else:
                    rec = self._open_miss_counts.get(no_k)
                    if not isinstance(rec, dict):
                        self._open_miss_counts[no_k] = {
                            "first_ts": now_ts,
                            "last_ts": now_ts,
                            "scans": 1,
                        }
                    else:
                        if (now_ts - float(rec.get("last_ts", 0.0))) >= 0.8:
                            rec["last_ts"] = now_ts
                            rec["scans"] = int(rec.get("scans", 1)) + 1

                        det_u = str(d_hw.get("detail_url") or "").strip()
                        if det_u and "detail_complaint" in det_u.lower():
                            if (now_ts - float(rec.get("first_ts", now_ts))) >= min_detik_rel and int(rec.get("scans", 1)) >= min_scans_rel:
                                if no_k not in self._open_verifying_release:
                                    self._open_verifying_release.add(no_k)
                                    kandidat_verifikasi.append((tid, no_k, det_u))
                        else:
                            # Tanpa detail_url: butuh konfirmasi sedikit lebih ketat (+1.5 dtk & +1 scan)
                            if (now_ts - float(rec.get("first_ts", now_ts))) >= (min_detik_rel + 1.5) and int(rec.get("scans", 1)) >= (min_scans_rel + 1):
                                kandidat_lepas_rage.append((tid, no_k))

        for tid, no_k, det_u in kandidat_verifikasi:
            threading.Thread(
                target=self._verifikasi_detail_sebelum_lepas_open,
                args=(tid, no_k, det_u),
                daemon=True
            ).start()

        for tid, no_k in kandidat_lepas_rage:
            self._lepas_tiket_open_sudah_diambil(tid, no_k, alasan="sudah tidak ada di antrian OPEN", cooldown_detik=3.0)

    def _cek_lepas_node_nyangkut(self, sekarang_ts):
        """Watchdog: lepaskan node yang nyangkut di PENDING_/REOPEN_/status standby terkunci padahal tugasnya sudah selesai."""
        stuck_map = getattr(self, '_node_stuck_since', None)
        if stuck_map is None:
            stuck_map = {}
            self._node_stuck_since = stuck_map

        antrian_pend = getattr(self, 'antrian_pending', {})
        sedang_eks = getattr(self, 'tiket_sedang_eksekusi', set())
        tap_proses = getattr(self, 'tap_sedang_proses', set())

        for tid in list(self.tiket_terakhir_diambil.keys()):
            if tid == 10:
                continue
            held = self.tiket_terakhir_diambil.get(tid)
            if held is None:
                stuck_map.pop(tid, None)
                continue

            held_str = str(held)
            perlu_lepas = False
            pesan_standby = "Area bersih. Monitoring dilanjutkan..."

            if held_str.startswith("PENDING_"):
                no_p = held_str[len("PENDING_"):]
                if (no_p not in antrian_pend) and (no_p not in sedang_eks):
                    perlu_lepas = True
            elif held_str.startswith("REOPEN_"):
                if tid not in tap_proses:
                    perlu_lepas = True
            else:
                if (held_str in antrian_pend) or (held_str in sedang_eks):
                    perlu_lepas = False
                else:
                    hw = self.hasil_worker.get(tid)
                    punya_kartu = isinstance(hw, dict) and ("no_komplain" in hw)
                    if (not punya_kartu) and (tid not in tap_proses):
                        perlu_lepas = True

            if perlu_lepas:
                sejak = stuck_map.get(tid)
                if sejak is None:
                    stuck_map[tid] = sekarang_ts
                elif (sekarang_ts - sejak) >= 3.0:
                    stuck_map.pop(tid, None)
                    with self.lock_tiket:
                        if self.tiket_terakhir_diambil.get(tid) == held and tid not in self.tap_sedang_proses:
                            self.tiket_terakhir_diambil[tid] = None
                            self.waktu_tiket_masuk.pop(tid, None)
                            self.rendered_data[tid] = None
                            self.ui_timer_labels.pop(tid, None)
                            self.ui_umur_labels.pop(f"OPN_{tid}", None)
                            self.worker_state[tid] = "red"
                            self.hasil_worker[tid] = {"standby": pesan_standby}
                    if tid != 10:
                        self._bangunkan_worker_open(target_tab_id=tid)
            else:
                stuck_map.pop(tid, None)

    def _format_pesan_error_node(self, exc, base_url=""):
        """Ringkas pesan error jaringan/RTO agar ringkas dan tombol RELOGIN tidak terpotong."""
        s = str(exc or "").strip()
        s_low = s.lower()
        host_lbl = ""
        m_host = re.search(r"host='([^']+)'", s)
        if m_host:
            host_lbl = m_host.group(1)
        elif base_url:
            try:
                host_lbl = urlparse(base_url).hostname or ""
            except Exception:
                host_lbl = ""

        if "read timed out" in s_low or "connect timeout" in s_low or "timed out" in s_low:
            return f"RTO / Timeout ({host_lbl}) — dialihkan ke node lain" if host_lbl else "RTO / Timeout — dialihkan ke node lain"
        if "connection refused" in s_low or "failed to establish" in s_low or "max retries exceeded" in s_low:
            return f"Server tidak merespons ({host_lbl}) — dialihkan ke node lain" if host_lbl else "Server tidak merespons — dialihkan"
        if len(s) > 68:
            return f"Kegagalan sinyal: {s[:65]}..."
        return f"Kegagalan sinyal: {s}"

    def _ekstrak_nama_toko_fallback(self, lokasi_asli, kode_toko):
        """Ambil fallback nama toko dari teks lokasi web jika belum ditemukan di DB."""
        teks = str(lokasi_asli or "").strip()
        if not teks:
            return "-"
        parts = [p.strip() for p in teks.split("-") if p.strip()]
        kode_u = str(kode_toko or "").strip().upper()
        sisa = [p for p in parts if p.upper() != kode_u]
        return sisa[0] if sisa else "-"

    def _cek_info_co_cabang(self, kode_toko, lokasi_asli="", cabang_relasi=""):
        """Deteksi apakah CO berasal langsung dari cabang (mis. G028 - CIREBON, bukan toko/relasi toko).
        Kembalikan (is_co_cabang, nama_lokasi_cabang)."""
        kode_u = str(kode_toko or "").strip().upper()
        cab_rel_u = str(cabang_relasi or "").strip().upper()
        is_cabang = bool(re.match(r"^G\d{3}$", kode_u)) and (not cab_rel_u or cab_rel_u == kode_u)
        if not is_cabang:
            return False, ""
        nama_lok = self._ekstrak_nama_toko_fallback(lokasi_asli, kode_u)
        if not nama_lok or nama_lok == "-":
            try:
                import relasi
                nama_lok = relasi.nama_cabang_dari_kode(kode_u) or ""
            except Exception:
                nama_lok = ""
        return True, str(nama_lok or "").strip()

    def _get_open_wakeup_event(self, tab_id):
        ev = self._open_wakeup_events.get(tab_id)
        if ev is None:
            ev = threading.Event()
            self._open_wakeup_events[tab_id] = ev
        return ev

    def _bangunkan_worker_open(self, target_tab_id=None, exclude_tab_id=None, maksimal=None, prioritaskan_sehat=True):
        """Bangunkan worker OPEN secara instan (0 ms), prioritaskan node yang sehat (bukan RTO)."""
        if target_tab_id is not None:
            ev = self._open_wakeup_events.get(target_tab_id)
            if ev is not None:
                ev.set()
            return

        now_ts = time.time()
        rto_map = getattr(self, 'worker_rto_streak', {})
        cd_map = getattr(self, 'worker_cooldown_until', {})
        kandidat = []
        for tid, ev in list(self._open_wakeup_events.items()):
            if tid == exclude_tab_id or tid == 10:
                continue
            if (not self.worker_aktif.get(tid, True)) or self.worker_paused.get(tid, False):
                continue
            if self.tiket_terakhir_diambil.get(tid) is not None:
                continue
            rto_cnt = int(rto_map.get(tid, 0) or 0)
            sedang_cd = 1 if float(cd_map.get(tid, 0.0) or 0.0) > now_ts else 0
            st_orange = 1 if self.worker_state.get(tid) == "orange" else 0
            kandidat.append(((sedang_cd, rto_cnt, st_orange, tid), tid, ev))

        if prioritaskan_sehat:
            kandidat.sort(key=lambda item: item[0])

        dibangunkan = 0
        for _prio, _tid, ev in kandidat:
            ev.set()
            dibangunkan += 1
            if maksimal is not None and dibangunkan >= maksimal:
                break

    def _hitung_tiket_belum_terklaim(self, live_ids, exclude_tab_id=None, lease_detik=4.0):
        """Filter daftar nomor CO dari tabel OPEN untuk menyisakan HANYA tiket yang benar-benar belum terklaim/terproses."""
        if not live_ids:
            return []
        now_ts = time.time()
        unclaimed = []
        with self.lock_tiket:
            cd_map = getattr(self, '_open_release_cooldown', None) or {}
            for no_k in live_ids:
                if not no_k:
                    continue
                if f"OPN_{no_k}" in self.tiket_diabaikan:
                    continue
                cd_u = float(cd_map.get(no_k, 0.0) or 0.0)
                if cd_u > now_ts:
                    continue
                if no_k in self.antrian_pending:
                    continue
                if self._cek_tiket_open_sudah_ada(no_k, exclude_tab_id=exclude_tab_id, cek_sedang_proses=True, lease_detik=lease_detik):
                    continue
                unclaimed.append(no_k)
        return unclaimed

    def _apakah_node_scout_open(self, tab_id, queue_key, max_scouts=2):
        """Tentukan apakah node idle ini termasuk Scout pengintai cepat (maks. 2 per server/queue_key).
        Node idle selebihnya menjadi Standby Reserve yang tidur santai (~3.5s) dan bangun instan (0 ms) saat Scout menemukan CO baru."""
        now_ts = time.time()
        rto_map = getattr(self, 'worker_rto_streak', None) or {}
        cd_map = getattr(self, 'worker_cooldown_until', None) or {}
        q_map = getattr(self, '_worker_queue_keys', None) or {}
        logged_set = getattr(self, '_worker_logged_in', None) or set()

        kandidat = []
        for tid, qk in list(q_map.items()):
            if tid == 10 or qk != queue_key:
                continue
            if tid not in logged_set:
                continue
            if (not self.worker_aktif.get(tid, True)) or self.worker_paused.get(tid, False):
                continue
            if self.tiket_terakhir_diambil.get(tid) is not None:
                continue
            sedang_cd = 1 if float(cd_map.get(tid, 0.0) or 0.0) > now_ts else 0
            rto_cnt = int(rto_map.get(tid, 0) or 0)
            kandidat.append(((sedang_cd, rto_cnt, tid), tid))

        if len(kandidat) <= max_scouts:
            return True
        kandidat.sort(key=lambda x: x[0])
        scouts = {tid for _, tid in kandidat[:max_scouts]}
        return tab_id in scouts

    def _ambil_dt_meta_open_cached(self, queue_key, html_q):
        """Cache metadata DataTable PrimeFaces per queue_key (TTL 120s) agar tidak mem-parse full HTML berulang kali."""
        now_ts = time.time()
        cache = getattr(self, "_dt_meta_cache", None)
        if cache is None:
            cache = {}
            self._dt_meta_cache = cache
        entry = cache.get(queue_key)
        if isinstance(entry, tuple) and len(entry) == 2:
            ts_c, meta_c = entry
            if (now_ts - ts_c) < 120.0 and isinstance(meta_c, dict) and meta_c.get("dt_id"):
                return meta_c
        meta_new = self._ekstrak_meta_tabel_open(html_q)
        if meta_new and meta_new.get("dt_id"):
            cache[queue_key] = (now_ts, meta_new)
        return meta_new

    def _get_pagination_lock(self, queue_key):
        with self.lock_tiket:
            locks = getattr(self, "_pagination_locks", None)
            if locks is None:
                locks = {}
                self._pagination_locks = locks
            lk = locks.get(queue_key)
            if lk is None:
                lk = threading.Lock()
                locks[queue_key] = lk
            return lk

    def refresh_semua_tiket_open(self):
        with self.lock_tiket:
            proses_obj = getattr(self, 'tiket_open_sedang_proses', {})
            sedang_proses = set(proses_obj.keys()) if isinstance(proses_obj, dict) else set(proses_obj)
            self.tiket_diabaikan = {
                k for k in self.tiket_diabaikan
                if (not k.startswith("OPN_")) or (k[4:] in sedang_proses)
            }
            self.worker_rto_streak.clear()
            self.worker_cooldown_until.clear()
            self._open_miss_counts.clear()
            if hasattr(self, '_open_release_cooldown') and self._open_release_cooldown is not None:
                self._open_release_cooldown.clear()
            if hasattr(self, '_open_verifying_release') and isinstance(self._open_verifying_release, set):
                self._open_verifying_release.clear()
            if hasattr(self, '_open_verified_alive_until') and isinstance(self._open_verified_alive_until, dict):
                self._open_verified_alive_until.clear()
            self._node_stuck_since.clear()
            self._open_auto_ambil_user.clear()
            if hasattr(self, '_pagination_cooldown_until') and isinstance(self._pagination_cooldown_until, dict):
                self._pagination_cooldown_until.clear()
            if hasattr(self, '_dt_meta_cache') and isinstance(self._dt_meta_cache, dict):
                self._dt_meta_cache.clear()
        
        # Mengecek seluruh Node ON selain Master Radar ke-10 (lewati node yang sedang OFF/dinonaktifkan)
        disabled_set = self.get_disabled_nodes()
        for i in [n for n in list(self.hasil_worker.keys()) if n != 10]:
            if i in disabled_set or self.worker_paused.get(i, False) or self.worker_state.get(i) == "disabled":
                continue
            self.tiket_terakhir_diambil[i] = None
            self.rendered_data[i] = None
            self.worker_state[i] = "red"
            self.hasil_worker[i] = {"standby": "Area bersih. Monitoring dilanjutkan..."}

        self._reset_rage_host_state()
        self.reset_blacklist_link(tampilkan_toast=False)
        # Bangunkan seluruh worker OPEN segera agar scan ulang langsung berjalan
        self._bangunkan_worker_open()
        self.tampilkan_toast_kecil("Radar OPEN di-refresh, memindai ulang antrian...", 1600, "info")

    def get_timeout_ekstrak_detik(self):
        """Batas waktu tunggu server (detik) untuk ekstrak CO, Ambil, Tutup, Relasi, REOPEN, RESOLVED & Lampiran."""
        try:
            val = int(self.config_data.get("timeout_ekstrak_detik", 15) or 15)
        except Exception:
            val = 15
        return max(5, min(600, val))

    def get_http_timeout(self, min_read_sec=0, min_read=0, min_connect=0, **_kwargs):
        """Kembalikan tuple (connect_timeout, read_timeout) berdasarkan pengaturan Timeout Ekstrak CO."""
        req_read = max(int(min_read_sec or 0), int(min_read or 0))
        read_sec = max(req_read, self.get_timeout_ekstrak_detik())
        conn_sec = max(int(min_connect or 0), min(15, max(4, read_sec // 3)))
        return (conn_sec, read_sec)

    def is_antre_per_ip(self):
        """Aktif jika user mencentang 'Antre Gantian per IP Server (1 Req/IP)' di Pengaturan."""
        return bool(self.config_data.get("antre_per_ip", False))

    def is_urut_umur_terkecil(self):
        """Aktif jika user mencentang 'Urutkan Umur CO Terkecil di Atas' di Pengaturan."""
        return bool(self.config_data.get("urut_umur_terkecil", False))

    def get_max_pages_open(self):
        try:
            val = int(self.config_data.get("max_pages_open", 15) or 15)
        except Exception:
            val = 15
        return max(1, min(30, val))

    def get_polling_preset(self):
        val = str(self.config_data.get("polling_preset", "seimbang") or "seimbang").strip().lower()
        return val if val in ("cepat", "seimbang", "hemat") else "seimbang"

    def get_polling_intervals(self, preset_override=None):
        p = str(preset_override or self.get_polling_preset()).strip().lower()
        if p == "cepat":
            return {
                "open_busy": 0.25, "open_idle": 0.5,
                "node10": 2.0, "node10_hemat": 5.0, "reopen_hemat": 12.0,
                "resolved": 10.0, "resolved_hemat": 20.0,
                "label": "OPEN: 0.5s  •  Node 10: 2s  •  Resolved: 10s",
            }
        if p == "hemat":
            return {
                "open_busy": 1.5, "open_idle": 3.0,
                "node10": 6.0, "node10_hemat": 12.0, "reopen_hemat": 30.0,
                "resolved": 30.0, "resolved_hemat": 45.0,
                "label": "OPEN: 3.0s  •  Node 10: 6s  •  Resolved: 30s",
            }
        return {
            "open_busy": 0.45, "open_idle": 1.0,
            "node10": 3.0, "node10_hemat": 8.0, "reopen_hemat": 20.0,
            "resolved": 15.0, "resolved_hemat": 30.0,
            "label": "OPEN: 1.0s  •  Node 10: 3s  •  Resolved: 15s",
        }

    def is_link_auto_failover(self):
        return bool(self.config_data.get("link_auto_failover", True))

    def get_link_blacklist_fail_threshold(self):
        try:
            val = int(self.config_data.get("link_blacklist_fail_threshold", 2) or 2)
        except Exception:
            val = 2
        return max(1, min(10, val))

    def get_link_blacklist_ttl(self):
        try:
            val = int(self.config_data.get("link_blacklist_ttl", 150) or 150)
        except Exception:
            val = 150
        return max(15, min(1800, val))

    def is_auto_release_open(self):
        return bool(self.config_data.get("auto_release_open_aktif", True))

    def get_auto_release_scans(self):
        try:
            val = int(self.config_data.get("auto_release_scans", 3) or 3)
        except Exception:
            val = 3
        return max(1, min(15, val))

    def get_auto_release_detik(self):
        try:
            val = float(self.config_data.get("auto_release_detik", 4.5) or 4.5)
        except Exception:
            val = 4.5
        return max(1.0, min(60.0, val))

    def _get_rage_host_key(self, url_or_base):
        raw = str(url_or_base or "").strip()
        p = urlparse(raw)
        if p.netloc:
            return p.netloc.lower()
        return raw.lower() or "default"

    def _rage_http_timeout(self, read_sec=None):
        if read_sec is not None:
            return self.get_http_timeout(min_read_sec=0)
        return self.get_http_timeout()

    def _get_rage_host_semaphore(self, host_key, max_conc=1):
        if not hasattr(self, "_rage_host_semaphores") or self._rage_host_semaphores is None:
            self._rage_host_semaphores = {}
        with self.lock_tiket:
            sem = self._rage_host_semaphores.get(host_key)
            if sem is None:
                sem = threading.BoundedSemaphore(max(1, int(max_conc)))
                self._rage_host_semaphores[host_key] = sem
            return sem

    def _reset_rage_host_state(self):
        with self.lock_tiket:
            if hasattr(self, "_rage_host_backoff_until") and isinstance(self._rage_host_backoff_until, dict):
                self._rage_host_backoff_until.clear()
            if hasattr(self, "_rage_host_rto_streak") and isinstance(self._rage_host_rto_streak, dict):
                self._rage_host_rto_streak.clear()
            if hasattr(self, "_rage_host_last_poll_ts") and isinstance(self._rage_host_last_poll_ts, dict):
                self._rage_host_last_poll_ts.clear()
            if hasattr(self, "_rage_host_has_more") and isinstance(self._rage_host_has_more, dict):
                self._rage_host_has_more.clear()

    def _sinkronkan_badge_mode_rage(self):
        """Tampilkan indikator status singkat di header hanya saat Antre 1 Req/IP atau Timeout >= 30 dtk aktif."""
        btn_b = getattr(self, "btn_badge_mode_rage", None)
        if btn_b is None or not btn_b.winfo_exists():
            return
        t_ek = self.get_timeout_ekstrak_detik()
        if self.is_antre_per_ip():
            btn_b.configure(
                text=f"1 Req/IP ({t_ek}s)", width=106,
                fg_color=theme.T["WARNING_BG"], text_color=theme.T["WARNING_TEXT"],
                hover_color=theme.T["BG_HOVER"], border_color=theme.T["WARNING_BORDER"]
            )
            if not btn_b.winfo_manager():
                btn_b.pack(side="left", pady=6, padx=(0, 6))
        elif t_ek >= 30:
            btn_b.configure(
                text=f"Timeout {t_ek}s", width=96,
                fg_color=theme.T["ACCENT_BG"], text_color=theme.T["ACCENT_TEXT"],
                hover_color=theme.T["BG_HOVER"], border_color=theme.T["ACCENT_BORDER"]
            )
            if not btn_b.winfo_manager():
                btn_b.pack(side="left", pady=6, padx=(0, 6))
        else:
            if btn_b.winfo_manager():
                btn_b.pack_forget()

    # =========================================================================
    # 🛡️ MANAJEMEN KESEHATAN LINK SERVER CO (WHITELIST / BLACKLIST + FAILOVER)
    # =========================================================================
    def _sig_server_link(self, url_or_base, app_name=None):
        if app_name:
            b_u = str(url_or_base or "").rstrip("/")
            a_n = str(app_name or "").strip("/")
        else:
            b_u, a_n = self._parse_server_dari_url(url_or_base)
        if not b_u or not a_n:
            return None, None, None, ""
        host_lbl = f"{urlparse(b_u).netloc or b_u}/{a_n}"
        return (b_u.lower(), a_n.lower()), b_u, a_n, host_lbl

    def _catat_kesehatan_link(self, url_or_base, app_name=None, sukses=True, latency=None, err_msg="", is_ekstrak=False):
        """Catat hasil ekstraksi/koneksi link server CO ke Whitelist atau Blacklist (dengan TTL cooldown)."""
        sig, b_u, a_n, host_lbl = self._sig_server_link(url_or_base, app_name)
        if not sig:
            return
        now_ts = time.time()
        ttl = float(self.get_link_blacklist_ttl())
        self._link_blacklist_ttl = ttl
        batas_gagal = self.get_link_blacklist_fail_threshold()
        ubah_status = False
        with self.lock_tiket:
            if not hasattr(self, "_link_health") or self._link_health is None:
                self._link_health = {}
            rec = self._link_health.get(sig)
            if rec is None:
                rec = {
                    "status": "NORMAL",
                    "base_url": b_u,
                    "app_name": a_n,
                    "label": host_lbl,
                    "url_sample": str(url_or_base or ""),
                    "fail_streak": 0,
                    "ok_count": 0,
                    "fail_count": 0,
                    "blacklist_until": 0.0,
                    "last_ok_ts": 0.0,
                    "last_fail_ts": 0.0,
                    "last_latency": 99.0,
                    "last_err": "",
                }
                self._link_health[sig] = rec
            if str(url_or_base or "").startswith("http") and "info_complaint" in str(url_or_base or "").lower():
                rec["url_sample"] = str(url_or_base)

            prev_st = rec["status"]
            if sukses:
                rec["fail_streak"] = 0
                rec["blacklist_until"] = 0.0
                rec["ok_count"] = int(rec.get("ok_count", 0)) + 1
                rec["last_ok_ts"] = now_ts
                rec["last_err"] = ""
                if latency is not None:
                    rec["last_latency"] = round(float(latency), 2)
                if is_ekstrak or rec["status"] != "WHITELIST":
                    rec["status"] = "WHITELIST"
            else:
                rec["fail_streak"] = int(rec.get("fail_streak", 0)) + 1
                rec["fail_count"] = int(rec.get("fail_count", 0)) + 1
                rec["last_fail_ts"] = now_ts
                rec["last_err"] = str(err_msg or "")[:80]
                # Masuk Blacklist sementara sesuai batas gagal beruntun di Pengaturan
                if rec["fail_streak"] >= batas_gagal:
                    rec["status"] = "BLACKLIST"
                    rec["blacklist_until"] = now_ts + ttl
            ubah_status = (prev_st != rec["status"])

        if ubah_status:
            st_baru = rec["status"]
            if st_baru == "BLACKLIST":
                self.catat_history(
                    "BLACKLIST", "SERVER", host_lbl,
                    f"{rec['fail_streak']}x gagal beruntun (cooldown {int(ttl)}s) — {rec.get('last_err') or 'Timeout'}"
                )
            elif st_baru == "WHITELIST" and prev_st == "BLACKLIST":
                self.catat_history("WHITELIST", "SERVER", host_lbl, "Server kembali sehat (WHITELIST)")
            self.after(0, self._sinkronkan_badge_link_health)

    def _normalisasi_url_open_inbound(self, url_raw):
        """Paksa URL node/failover OPEN ke format Inbound (info_complaint_inbound.xhtml?destination=0&status=1)."""
        raw = str(url_raw or "").strip()
        if not raw:
            return ""
        base_u, app_n = self._parse_server_dari_url(raw)
        if base_u and app_n:
            return f"{base_u}/{app_n}/complaint/info_complaint_inbound.xhtml?destination=0&status=1"
        return raw

    def _normalisasi_semua_tab_config(self):
        """Normalisasi otomatis seluruh URL tab1..tabN di config_data ke format Inbound OPEN; return True jika ada perubahan."""
        if not isinstance(getattr(self, "config_data", None), dict):
            return False
        berubah = False
        for k in list(self.config_data.keys()):
            if k.startswith("tab") and k[3:].isdigit():
                val_lama = str(self.config_data.get(k, "") or "").strip()
                if not val_lama:
                    continue
                val_norm = self._normalisasi_url_open_inbound(val_lama)
                if val_norm and val_norm != val_lama:
                    self.config_data[k] = val_norm
                    berubah = True
        return berubah

    def _kumpulkan_semua_url_open_terdaftar(self):
        """Kembalikan list (sig, url_open, label) unik dari semua tab terdaftar di config.json (selalu Inbound OPEN)."""
        hasil = []
        seen = set()
        tab_keys = []
        for k in self.config_data.keys():
            if k.startswith("tab") and k[3:].isdigit():
                tab_keys.append((int(k[3:]), k))
        tab_keys.sort(key=lambda x: x[0])
        for _idx, k in tab_keys:
            u_raw = str(self.config_data.get(k, "") or "").strip()
            if not u_raw:
                continue
            u_open = self._normalisasi_url_open_inbound(u_raw)
            sig, _b, _a, lbl = self._sig_server_link(u_open)
            if sig and sig not in seen:
                seen.add(sig)
                hasil.append((sig, u_open, lbl))
        return hasil

    def _pilih_link_aktif_untuk_node(self, tab_id, url_asal):
        """Pilih link terbaik untuk node OPEN: utamakan link asal jika sehat; jika Blacklist, failover ke link Whitelist dengan beban paling ringan."""
        sig_asal, _b0, _a0, lbl_asal = self._sig_server_link(url_asal)
        if not sig_asal:
            return url_asal, False, lbl_asal
        if not self.is_link_auto_failover():
            with self.lock_tiket:
                active_map = getattr(self, "_node_active_server", None)
                if isinstance(active_map, dict):
                    active_map[tab_id] = sig_asal
            return url_asal, False, lbl_asal

        now_ts = time.time()
        semua_url = self._kumpulkan_semua_url_open_terdaftar()

        with self.lock_tiket:
            lh = getattr(self, "_link_health", None) or {}
            active_map = getattr(self, "_node_active_server", None) or {}

            rec_asal = lh.get(sig_asal)
            asal_bl = bool(rec_asal and rec_asal.get("status") == "BLACKLIST" and float(rec_asal.get("blacklist_until") or 0.0) > now_ts)

            # Jika link asal sehat atau masa cooldown Blacklist-nya sudah habis -> pakai link asal (probe otomatis)
            if not asal_bl:
                if rec_asal and rec_asal.get("status") == "BLACKLIST" and float(rec_asal.get("blacklist_until") or 0.0) <= now_ts:
                    rec_asal["status"] = "NORMAL"
                    rec_asal["fail_streak"] = 0
                    self.after(0, self._sinkronkan_badge_link_health)
                active_map[tab_id] = sig_asal
                return url_asal, False, lbl_asal

            # Hitung distribusi beban node per server agar Whitelist tidak overload
            beban_srv = {}
            for tid_a, s_a in active_map.items():
                if tid_a != tab_id and s_a:
                    beban_srv[s_a] = beban_srv.get(s_a, 0) + 1

            kandidat_wl = []
            kandidat_norm = []
            for sig_c, u_c, lbl_c in semua_url:
                if sig_c == sig_asal:
                    continue
                rc = lh.get(sig_c)
                st_c = rc.get("status", "NORMAL") if rc else "NORMAL"
                bl_until_c = float(rc.get("blacklist_until") or 0.0) if rc else 0.0
                if st_c == "BLACKLIST" and bl_until_c > now_ts:
                    continue
                lat_c = float(rc.get("last_latency", 5.0)) if rc else 5.0
                load_c = beban_srv.get(sig_c, 0)
                if st_c == "WHITELIST":
                    kandidat_wl.append(((load_c, lat_c), sig_c, u_c, lbl_c))
                else:
                    kandidat_norm.append(((load_c, lat_c), sig_c, u_c, lbl_c))

            if kandidat_wl:
                kandidat_wl.sort(key=lambda x: x[0])
                _, sig_pick, u_pick, lbl_pick = kandidat_wl[0]
                active_map[tab_id] = sig_pick
                return u_pick, True, lbl_pick

            if kandidat_norm:
                kandidat_norm.sort(key=lambda x: x[0])
                _, sig_pick, u_pick, lbl_pick = kandidat_norm[0]
                active_map[tab_id] = sig_pick
                return u_pick, True, lbl_pick

            # Fallback: semua link sedang Blacklist -> izinkan link asal mencoba ulang agar sistem tidak berhenti total
            active_map[tab_id] = sig_asal
            return url_asal, False, lbl_asal

    def _is_error_jaringan_server(self, exc):
        """Deteksi error jaringan/timeout/server mati yang layak memicu Blacklist & auto-failover ke server lain."""
        if isinstance(exc, (requests.exceptions.Timeout, requests.exceptions.ConnectionError, requests.exceptions.ChunkedEncodingError)):
            return True
        s = str(exc or "").lower()
        tanda = (
            "timed out", "timeout", "connection", "max retries", "remote end closed",
            "failed to establish", "http 5", "502", "503", "504", "readerror",
            "halaman dialog kosong", "tidak merespons", "protocolerror", "incompleteread",
            "broken pipe", "reset by peer", "refused"
        )
        return any(k in s for k in tanda)

    def ganti_server_url(self, url_asli, base_url_baru, app_name_baru):
        """Arahkan path/query URL komplain ke server Whitelist (base_url_baru, app_name_baru)."""
        raw = str(url_asli or "").strip()
        b_new = str(base_url_baru or "").rstrip("/")
        a_new = str(app_name_baru or "").strip("/")
        if not raw or not b_new or not a_new:
            return raw
        p = urlparse(raw)
        if not p.scheme or not p.netloc:
            return raw
        parts = [seg for seg in (p.path or "").split("/") if seg]
        if not parts:
            new_path = f"/{a_new}/"
        else:
            tail = "/".join(parts[1:])
            new_path = f"/{a_new}/{tail}" if tail else f"/{a_new}/"
        q_part = f"?{p.query}" if p.query else ""
        return f"{b_new}{new_path}{q_part}"

    def pilih_daftar_server_aksi(self, preferred_url=None):
        """Susun urutan kandidat server [(base_url, app_name, label, status)] untuk Relasi, Tutup INPROGRESS & RESOLVED.
        Urutan prioritas: WHITELIST (latensi tercepat) -> NORMAL -> BLACKLIST aktif (fallback darurat)."""
        now_ts = time.time()
        semua = []
        seen = set()

        for sig, u_open, lbl in self._kumpulkan_semua_url_open_terdaftar():
            b_u, a_n = self._parse_server_dari_url(u_open)
            if sig and b_u and a_n and sig not in seen:
                seen.add(sig)
                semua.append((sig, b_u, a_n, lbl))

        sig_pref = None
        if preferred_url:
            sig_p, b_p, a_p, lbl_p = self._sig_server_link(preferred_url)
            if sig_p and b_p and a_p:
                sig_pref = sig_p
                if sig_p not in seen:
                    seen.add(sig_p)
                    semua.append((sig_p, b_p, a_p, lbl_p))

        if not semua:
            return []

        auto_fo = self.is_link_auto_failover()
        kandidat_wl = []
        kandidat_norm = []
        kandidat_bl = []
        pref_entry = None

        with self.lock_tiket:
            lh = getattr(self, "_link_health", None) or {}
            expired_changed = False
            for sig, b_u, a_n, lbl in semua:
                rc = lh.get(sig)
                st = rc.get("status", "NORMAL") if rc else "NORMAL"
                bl_until = float(rc.get("blacklist_until") or 0.0) if rc else 0.0
                if st == "BLACKLIST" and bl_until <= now_ts:
                    rc["status"] = "NORMAL"
                    rc["fail_streak"] = 0
                    st = "NORMAL"
                    expired_changed = True
                lat = float(rc.get("last_latency", 5.0)) if rc else 5.0
                is_pref = 0 if (sig_pref and sig == sig_pref) else 1

                item = (b_u, a_n, lbl, st)
                if (not auto_fo) and is_pref == 0:
                    pref_entry = item
                    continue

                if st == "WHITELIST":
                    kandidat_wl.append(((lat, is_pref, lbl), item))
                elif st == "BLACKLIST":
                    kandidat_bl.append(((bl_until, is_pref, lbl), item))
                else:
                    kandidat_norm.append(((is_pref, lat, lbl), item))

            if expired_changed:
                self.after(0, self._sinkronkan_badge_link_health)

        kandidat_wl.sort(key=lambda x: x[0])
        kandidat_norm.sort(key=lambda x: x[0])
        kandidat_bl.sort(key=lambda x: x[0])

        hasil = []
        if pref_entry is not None:
            hasil.append(pref_entry)
        hasil.extend(it for _, it in kandidat_wl)
        hasil.extend(it for _, it in kandidat_norm)
        hasil.extend(it for _, it in kandidat_bl)
        return hasil

    def pilih_server_terbaik_untuk_aksi(self, preferred_url=None):
        """Kembalikan (base_url, app_name, host_lbl) terbaik (utamakan WHITELIST) untuk 1 aksi server."""
        daftar = self.pilih_daftar_server_aksi(preferred_url=preferred_url)
        if not daftar:
            return "", "", ""
        b_u, a_n, lbl, _st = daftar[0]
        return b_u, a_n, lbl

    def reset_blacklist_link(self, tampilkan_toast=True):
        """Reset seluruh status Blacklist agar semua link server CO dicoba ulang."""
        with self.lock_tiket:
            for rec in (getattr(self, "_link_health", None) or {}).values():
                if rec.get("status") == "BLACKLIST":
                    rec["status"] = "NORMAL"
                    rec["fail_streak"] = 0
                    rec["blacklist_until"] = 0.0
        self.after(0, self._sinkronkan_badge_link_health)
        if tampilkan_toast:
            self.tampilkan_toast_kecil("🔄 Blacklist link server CO direset — seluruh link akan diuji ulang", 2200, "info")

    def _sinkronkan_badge_link_health(self):
        """Update indikator status sistem di title bar ('● Sistem Normal' / '● X BL · Y RTO') & ringkasan server di panel HIS."""
        now_ts = time.time()
        wl_cnt = 0
        bl_cnt = 0
        rto_cnt = 0
        with self.lock_tiket:
            for rec in (getattr(self, "_link_health", None) or {}).values():
                st = rec.get("status", "NORMAL")
                if st == "WHITELIST":
                    wl_cnt += 1
                elif st == "BLACKLIST" and float(rec.get("blacklist_until") or 0.0) > now_ts:
                    bl_cnt += 1
            for tid_s, st_s in (getattr(self, "worker_state", None) or {}).items():
                if tid_s == 10:
                    continue
                if st_s == "orange" and int((getattr(self, "worker_rto_streak", None) or {}).get(tid_s, 0) or 0) > 0:
                    rto_cnt += 1

        # 1. Ringkasan server di bagian atas panel HIS
        lbl_srv_his = getattr(self, "lbl_his_server_summary", None)
        if lbl_srv_his is not None and lbl_srv_his.winfo_exists():
            lbl_srv_his.configure(
                text=f"Server: {wl_cnt} WL · {bl_cnt} BL",
                text_color=theme.T["DANGER_TEXT"] if bl_cnt > 0 else (theme.T["SUCCESS_TEXT"] if wl_cnt > 0 else theme.T["TEXT_MUTED"])
            )

        # 2. Indikator tenang di Baris 1 Header (Mode Penuh & Mode Ringkas)
        if bl_cnt > 0 or rto_cnt > 0:
            parts_err = []
            if bl_cnt > 0:
                parts_err.append(f"{bl_cnt} BL")
            if rto_cnt > 0:
                parts_err.append(f"{rto_cnt} RTO")
            txt_sys = "● " + " · ".join(parts_err)
            tc_sys = theme.T["DANGER_TEXT"] if bl_cnt > 0 else theme.T["WARNING_TEXT"]
        else:
            txt_sys = "● Sistem Normal"
            tc_sys = theme.T["SUCCESS_TEXT"]

        for btn_sys in (getattr(self, "btn_sys_status_full", None), getattr(self, "btn_sys_status_compact", None)):
            if btn_sys is not None and btn_sys.winfo_exists():
                btn_sys.configure(text=txt_sys, text_color=tc_sys)

    def _tutup_link_health_popover(self):
        pop = getattr(self, "_link_health_popover", None)
        if pop is not None:
            try:
                if pop.winfo_exists():
                    pop.destroy()
            except Exception:
                pass
        self._link_health_popover = None

    def buka_popup_kesehatan_link(self):
        """Anchored popover status server CO (menempel di bawah badge WL/BL — tanpa jendela OS baru)."""
        if getattr(self, "_link_health_popover", None) is not None and self._link_health_popover.winfo_exists():
            self._tutup_link_health_popover()
            return
        self._tutup_filter_ai_popover()

        pop = ctk.CTkFrame(
            self, width=420, height=340,
            fg_color=theme.T["BG_SURFACE"], corner_radius=10,
            border_width=1, border_color=theme.T["BORDER_ACTIVE"]
        )
        pop.pack_propagate(False)
        self._link_health_popover = pop

        hdr = ctk.CTkFrame(pop, fg_color="transparent")
        hdr.pack(fill="x", padx=12, pady=(10, 6))
        ctk.CTkLabel(
            hdr, text="Status Server CO",
            font=self._get_font(size=12, weight="bold"), text_color=theme.T["TEXT_PRIMARY"]
        ).pack(side="left")

        btn_reset_bl = ctk.CTkButton(
            hdr, text="Reset Blacklist", width=96, height=24,
            fg_color="transparent", hover_color=theme.T["BG_ELEVATED"],
            text_color=theme.T["WARNING_TEXT"], border_width=1, border_color=theme.T["WARNING_BORDER"],
            font=self._get_font(size=11, weight="bold")
        )
        btn_reset_bl.pack(side="right", padx=(4, 0))

        btn_ref_lh = ctk.CTkButton(
            hdr, text="↻", width=26, height=24,
            fg_color=theme.T["BG_ELEVATED"], hover_color=theme.T["BG_HOVER"],
            text_color=theme.T["TEXT_SECONDARY"],
            font=self._get_font(size=12, weight="bold")
        )
        btn_ref_lh.pack(side="right")

        ctk.CTkFrame(pop, height=1, fg_color=theme.T["BORDER_SUBTLE"]).pack(fill="x", padx=10)

        scroll_lh = ctk.CTkScrollableFrame(pop, fg_color="transparent")
        scroll_lh.pack(fill="both", expand=True, padx=8, pady=6)

        def render_isi():
            if not scroll_lh.winfo_exists():
                return
            for w in scroll_lh.winfo_children():
                w.destroy()
            now_ts = time.time()
            semua = self._kumpulkan_semua_url_open_terdaftar()
            lh = getattr(self, "_link_health", None) or {}
            if not semua:
                ctk.CTkLabel(scroll_lh, text="Belum ada link server CO terdaftar.", text_color=theme.T["TEXT_MUTED"], font=self._get_font(size=11)).pack(pady=24)
                return

            for sig, _u, lbl in semua:
                rec = lh.get(sig) or {}
                st = rec.get("status", "NORMAL")
                bl_sisa = max(0, int(float(rec.get("blacklist_until") or 0.0) - now_ts))
                if st == "BLACKLIST" and bl_sisa <= 0:
                    st = "NORMAL"

                if st == "WHITELIST":
                    badge_txt, badge_fg, badge_tc = "WHITELIST", theme.T["SUCCESS_BG"], theme.T["SUCCESS_TEXT"]
                elif st == "BLACKLIST":
                    badge_txt, badge_fg, badge_tc = f"BLACKLIST ({bl_sisa}s)", theme.T["DANGER_BG"], theme.T["DANGER_TEXT"]
                else:
                    badge_txt, badge_fg, badge_tc = "STANDBY", theme.T["BG_ELEVATED"], theme.T["TEXT_MUTED"]

                card = ctk.CTkFrame(scroll_lh, fg_color=theme.T["BG_CARD"], corner_radius=6, border_width=1, border_color=theme.T["BORDER_SUBTLE"])
                card.pack(fill="x", pady=3)
                top = ctk.CTkFrame(card, fg_color="transparent")
                top.pack(fill="x", padx=8, pady=(6, 2))
                ctk.CTkLabel(top, text=lbl, font=self._get_font(size=11, weight="bold"), text_color=theme.T["TEXT_PRIMARY"]).pack(side="left")
                ctk.CTkLabel(top, text=badge_txt, fg_color=badge_fg, text_color=badge_tc, corner_radius=4, padx=6, pady=1, font=self._get_font(size=10, weight="bold")).pack(side="right")

                ok_c = int(rec.get("ok_count", 0))
                fl_c = int(rec.get("fail_count", 0))
                lat = rec.get("last_latency", 0)
                lat_txt = f"{lat:.2f}s" if (ok_c > 0 and lat < 90) else "-"
                err_t = str(rec.get("last_err") or "").strip()
                meta_txt = f"OK: {ok_c}  ·  Gagal: {fl_c}  ·  Respon: {lat_txt}"
                if err_t and st == "BLACKLIST":
                    meta_txt += f"\n{err_t}"
                ctk.CTkLabel(card, text=meta_txt, font=self._get_font(size=10), text_color=theme.T["TEXT_MUTED"], anchor="w", justify="left").pack(fill="x", padx=8, pady=(0, 6))

        btn_reset_bl.configure(command=lambda: (self.reset_blacklist_link(tampilkan_toast=True), render_isi()))
        btn_ref_lh.configure(command=render_isi)
        render_isi()

        # Posisikan menempel rapi di dekat tombol Lihat Server (di panel HIS) atau di bawah status bar
        try:
            self.update_idletasks()
            anchor_w = getattr(self, "btn_his_lihat_server", None)
            if anchor_w is None or (not anchor_w.winfo_exists()) or (not anchor_w.winfo_ismapped()):
                anchor_w = getattr(self, "btn_sys_status_compact", None) if getattr(self, "compact_mode", False) else getattr(self, "btn_sys_status_full", None)
            sc = self._ambil_skala_widget(self) or 0.8
            win_w_log = self.winfo_width() / sc
            win_h_log = self.winfo_height() / sc
            pop_w = min(400, max(300, int(win_w_log - 24)))
            pop.configure(width=pop_w)
            if anchor_w is not None and anchor_w.winfo_exists():
                rx = (anchor_w.winfo_rootx() - self.winfo_rootx()) / sc
                ry = (anchor_w.winfo_rooty() + anchor_w.winfo_height() - self.winfo_rooty()) / sc + 4
            else:
                rx, ry = 12, 54
            max_x = max(8, win_w_log - pop_w - 10)
            max_y = max(48, win_h_log - 350)
            pop.place(x=max(8, min(rx, max_x)), y=max(34, min(ry, max_y)))
            pop.tkraise()
        except Exception:
            pop.place(x=12, y=54)
            pop.tkraise()

    def _parse_umur_komplain_detik(self, teks_umur):
        """Parse teks umur CO dari web (termasuk angka minus seperti -0d 00:02:15 atau -00:01:20).
        Kembalikan tuple (umur_detik_signed, valid_bool)."""
        raw = str(teks_umur or "").strip()
        if not raw:
            return 0, False
        norm = raw.replace("−", "-").replace("–", "-")
        m = re.search(r'(?:(-?\d+)\s*d\s*)?(-?\d{1,2}):(\d{1,2}):(\d{1,2})', norm, re.IGNORECASE)
        if not m:
            return 0, False
        d_str, h_str, m_str, s_str = m.groups()
        is_neg = (
            norm.lstrip().startswith("-")
            or (d_str is not None and d_str.startswith("-"))
            or h_str.startswith("-")
        )
        d = abs(int(d_str)) if d_str is not None else 0
        h = abs(int(h_str))
        mnt = abs(int(m_str))
        sec = abs(int(s_str))
        total = (d * 86400) + (h * 3600) + (mnt * 60) + sec
        if is_neg:
            total = -total
        return total, True

    def _format_umur_co_tampil(self, umur_detik):
        """Format umur CO signed (detik) menjadi (teks_label, warna_teks, is_sla_minus, d, h, m, s)."""
        val = int(umur_detik)
        is_sla = val < 0
        abs_u = abs(val)
        d = abs_u // 86400
        sisa_u = abs_u % 86400
        h = sisa_u // 3600
        sisa_u %= 3600
        m = sisa_u // 60
        s = sisa_u % 60
        tanda = "-" if is_sla else ""
        teks = f"{tanda}{d}d {h:02d}:{m:02d}:{s:02d}"
        warna = theme.c("DANGER_TEXT") if val <= 300 else theme.c("TEXT_MUTED")
        return teks, warna, is_sla, d, h, m, s

    def _hitung_umur_sisa_detik(self, data_tiket, now_ts=None):
        """Hitung sisa umur/SLA CO dalam detik (mendukung nilai minus agar CO lewat SLA paling atas)."""
        if not isinstance(data_tiket, dict):
            return 999999999
        if not data_tiket.get("umur_valid", True):
            return 999999999
        umur_str = str(data_tiket.get("umur_str_asli") or "").strip()
        if not umur_str and int(data_tiket.get("umur_detik_awal", 0) or 0) == 0:
            return 999999999
        ts_now = time.time() if now_ts is None else float(now_ts)
        umur_awal = int(data_tiket.get("umur_detik_awal", 0) or 0)
        waktu_scr = float(data_tiket.get("waktu_scrape") or ts_now)
        return umur_awal - int(ts_now - waktu_scr)

    def _urutkan_kartu_open_ui(self, force=False):
        """Susun ulang posisi kartu OPEN yang sudah terekstrak agar umur CO paling sedikit muncul paling atas."""
        if not self.is_urut_umur_terkecil():
            self._last_open_sort_order = None
            return
        if not (hasattr(self, "card_frames") and isinstance(self.card_frames, dict)):
            return

        now_ts = time.time()
        kandidat = []
        for tid, frame_node in list(self.card_frames.items()):
            if tid == 10 or frame_node is None or not frame_node.winfo_exists():
                continue
            d_hw = self.hasil_worker.get(tid)
            r_cur = self.rendered_data.get(tid)
            if not (isinstance(d_hw, dict) and d_hw.get("no_komplain")):
                continue
            if not (isinstance(r_cur, dict) and r_cur.get("no_komplain") == d_hw.get("no_komplain")):
                continue
            is_load = 1 if d_hw.get("detail_loading") else 0
            umur_sisa = self._hitung_umur_sisa_detik(d_hw, now_ts)
            kandidat.append(((is_load, umur_sisa, tid), tid))

        if len(kandidat) <= 1:
            self._last_open_sort_order = tuple(tid for _, tid in kandidat)
            return

        kandidat.sort(key=lambda item: item[0])
        order_sig = tuple(tid for _, tid in kandidat)
        if (not force) and getattr(self, "_last_open_sort_order", None) == order_sig:
            return

        self._last_open_sort_order = order_sig
        for tid in order_sig:
            frm = self.card_frames.get(tid)
            if frm is not None and frm.winfo_exists():
                frm.pack_forget()
        for tid in order_sig:
            frm = self.card_frames.get(tid)
            if frm is not None and frm.winfo_exists():
                frm.pack(side="top", fill="x", pady=4)

    def _sinkronkan_tombol_sort_umur(self):
        btn = getattr(self, "btn_sort_umur_open", None)
        if btn is None or not btn.winfo_exists():
            return
        if self.is_urut_umur_terkecil():
            btn.configure(
                text="↕ SLA •",
                fg_color=theme.T["ACCENT_BG"],
                text_color=theme.T["ACCENT_TEXT"],
                hover_color=theme.T["BG_HOVER"],
                border_color=theme.T["ACCENT_BORDER"]
            )
        else:
            btn.configure(
                text="↕ SLA",
                fg_color=theme.T["BG_ELEVATED"],
                text_color=theme.T["TEXT_SECONDARY"],
                hover_color=theme.T["BG_HOVER"],
                border_color=theme.T["BORDER_DEFAULT"]
            )

    def _urutkan_kartu_inprogress_ui(self, force=False):
        """Susun ulang posisi kartu INPROGRESS agar umur CO paling sedikit muncul paling atas."""
        if not self.is_urut_umur_terkecil():
            self._last_inprog_sort_order = None
            return
        if not (hasattr(self, "card_inprog_widgets") and isinstance(self.card_inprog_widgets, dict)):
            return

        now_ts = time.time()
        kandidat = []
        for no_k, frm in list(self.card_inprog_widgets.items()):
            if frm is None or not frm.winfo_exists():
                continue
            d_inp = self.tiket_inprogress_aktif.get(no_k)
            if not isinstance(d_inp, dict):
                continue
            umur_sisa = self._hitung_umur_sisa_detik(d_inp, now_ts)
            kandidat.append(((umur_sisa, str(no_k)), no_k))

        if len(kandidat) <= 1:
            self._last_inprog_sort_order = tuple(nk for _, nk in kandidat)
            return

        kandidat.sort(key=lambda item: item[0])
        order_sig = tuple(nk for _, nk in kandidat)
        if (not force) and getattr(self, "_last_inprog_sort_order", None) == order_sig:
            return

        self._last_inprog_sort_order = order_sig
        for nk in order_sig:
            frm = self.card_inprog_widgets.get(nk)
            if frm is not None and frm.winfo_exists():
                frm.pack_forget()
        for nk in order_sig:
            frm = self.card_inprog_widgets.get(nk)
            if frm is not None and frm.winfo_exists():
                frm.pack(side="top", fill="x", pady=4)

    def _jadwalkan_urut_kartu_open(self, delay_ms=130):
        """Debounce pengurutan kartu OPEN agar burst tiket masuk tidak melakukan re-pack berulang kali."""
        if not self.is_urut_umur_terkecil():
            return
        aid = getattr(self, "_sort_open_after_id", None)
        if aid is not None:
            try:
                self.after_cancel(aid)
            except Exception:
                pass
        def _run():
            self._sort_open_after_id = None
            self._urutkan_kartu_open_ui(force=True)
        self._sort_open_after_id = self.after(delay_ms, _run)

    def _jadwalkan_urut_kartu_inprogress(self, delay_ms=130):
        """Debounce pengurutan kartu INPROGRESS agar burst kartu tidak melakukan re-pack berulang kali."""
        if not self.is_urut_umur_terkecil():
            return
        aid = getattr(self, "_sort_inprog_after_id", None)
        if aid is not None:
            try:
                self.after_cancel(aid)
            except Exception:
                pass
        def _run():
            self._sort_inprog_after_id = None
            self._urutkan_kartu_inprogress_ui(force=True)
        self._sort_inprog_after_id = self.after(delay_ms, _run)

    def toggle_sort_umur_open(self):
        """Aktifkan / nonaktifkan pengurutan kartu OPEN & INPROGRESS berdasarkan umur CO paling sedikit di atas."""
        status_baru = not self.is_urut_umur_terkecil()
        self.config_data["urut_umur_terkecil"] = status_baru
        self.save_config()
        self._sinkronkan_tombol_sort_umur()
        if status_baru:
            self._urutkan_kartu_open_ui(force=True)
            self._urutkan_kartu_inprogress_ui(force=True)
            self.tampilkan_toast_kecil("Sort umur CO (OPEN & INPROGRESS) diaktifkan", 2000, "success")
        else:
            self._last_open_sort_order = None
            self._last_inprog_sort_order = None
            self.tampilkan_toast_kecil("Sort umur CO dinonaktifkan", 2000, "info")

    # =========================================================================
    # 📎 MANAJEMEN HISTORY & PANEL LAMPIRAN (TERMASUK HAPUS FILE SUMBER)
    # =========================================================================
    # =========================================================================
    # 🔄 SYNKRONISASI FOLDER (PYTHON NATIVE MULTI-THREADED + NOTIF BACKUP LOGIN)
    # =========================================================================
    def _konfirmasi_keluar_aplikasi(self):
        """Dipicu saat user menekan tombol X pada jendela utama."""
        if not getattr(self, "sistem_berjalan", False):
            self._eksekusi_keluar_aplikasi()
            return
        self._tampilkan_pengingat_backup_keluar(mode="close")

    def _eksekusi_keluar_aplikasi(self):
        """Hentikan seluruh monitoring worker lalu tutup aplikasi dengan bersih."""
        self._flush_semua_draft_sebelum_tutup()
        self._exit_backup_dialog_open = False
        self.sistem_berjalan = False
        self.sistem_pause = False
        self._henti_pantau_mode_notepad()
        self._batal_housekeeping_memori()
        try:
            if hasattr(self, "_radar_wakeup_event") and self._radar_wakeup_event is not None:
                self._radar_wakeup_event.set()
            if hasattr(self, "_resolved_wakeup_event") and self._resolved_wakeup_event is not None:
                self._resolved_wakeup_event.set()
            self._bangunkan_worker_open()
        except Exception:
            pass
        if getattr(self, "_single_inst_after_id", None):
            try:
                self.after_cancel(self._single_inst_after_id)
            except Exception:
                pass
            self._single_inst_after_id = None
        if getattr(self, "_instance_guard", None) is not None:
            try:
                self._instance_guard.release()
            except Exception:
                pass
        try:
            self.quit()
        except Exception:
            pass
        try:
            self.destroy()
        except Exception:
            pass

    def _eksekusi_logout(self):
        """Hentikan seluruh monitoring worker dan kembali ke jendela login."""
        self._flush_semua_draft_sebelum_tutup()
        self._exit_backup_dialog_open = False
        self.sistem_berjalan = False
        self.sistem_pause = False
        self._batal_housekeeping_memori()

        for child in list(self.winfo_children()):
            try:
                child.destroy()
            except Exception:
                pass

        self._henti_pantau_mode_notepad()
        self._tutup_semua_popover()
        try:
            self.overrideredirect(False)
            self._frameless_aktif = False
        except Exception:
            pass
        self.withdraw()
        self.reset_state()
        self.tampilkan_jendela_login()

    def _format_ip_options(self, records):
        """Susun label dropdown terbedakan berdasarkan station (KASIR_INDUK, kasir_anak, ikios, PC)."""
        opsi_list = []
        mapping = {}
        anak_idx = 0

        for rec in records:
            ip_addr = str(rec.get("ip", "")).strip()
            if not ip_addr:
                continue
            station = str(rec.get("station") or "").strip().upper()
            flag = str(rec.get("is_induk", "0")).strip()
            role = str(rec.get("role") or "").strip().lower()

            if not role:
                if flag == "2" or "POINT" in station or "COFFEE" in station or re.match(r"^PC\d*$", station):
                    role = "point_coffee"
                elif "IKIOS" in station or "KIOSK" in station or re.match(r"^I\d+$", station):
                    role = "ikiosk"
                elif "INDUK" in station or flag == "1":
                    role = "induk"
                elif "ANAK" in station or re.match(r"^(?:ST)?\d+$", station):
                    role = "anak"
                else:
                    continue

            if role == "induk":
                if station in ("", "KASIR_INDUK", "KASIR INDUK", "INDUK"):
                    lbl = f"{ip_addr} - Induk"
                elif station.isdigit():
                    lbl = f"{ip_addr} - Induk (ST{station})"
                else:
                    lbl = f"{ip_addr} - Induk ({station})"
            elif role == "point_coffee":
                if station in ("", "PC", "POINT_COFFEE", "POINT COFFEE"):
                    lbl = f"{ip_addr} - Point Coffee"
                elif station.isdigit():
                    lbl = f"{ip_addr} - Point Coffee (ST{station})"
                else:
                    lbl = f"{ip_addr} - Point Coffee ({station})"
            elif role == "ikiosk":
                if station in ("", "IKIOS", "IKIOSK"):
                    lbl = f"{ip_addr} - Ikiosk"
                else:
                    lbl = f"{ip_addr} - Ikiosk ({station})"
            else:
                anak_idx += 1
                if station in ("", "KASIR_ANAK", "KASIR ANAK", "ANAK"):
                    lbl = f"{ip_addr} - Anak {anak_idx}"
                elif station.isdigit():
                    lbl = f"{ip_addr} - Anak (ST{station})"
                else:
                    lbl = f"{ip_addr} - Anak ({station})"

            if lbl in mapping:
                lbl = f"{lbl} [{rec.get('kdcab', '')}]"

            rec_copy = dict(rec)
            rec_copy["role"] = role
            opsi_list.append(lbl)
            mapping[lbl] = rec_copy

        return opsi_list, mapping

    def batalkan_pending_co(self, no_komplain):
        """Delegasikan pembatalan 1 tiket PENDING ke InprogressHandler."""
        try:
            import inprogres
            return inprogres.InprogressHandler(self).batal_pending(no_komplain)
        except Exception as exc:
            self.tampilkan_popup_modern("Error Batal Pending", f"Gagal membatalkan pending:\n{exc}", "error")
            return False

    def is_sql_button_aktif(self):
        """Status aktif/nonaktif tampilan tombol SQL pada Remote Toko, kartu CO OPEN, dan INPROGRESS."""
        return bool(self.config_data.get("sql_button_aktif", True)) if hasattr(self, "config_data") else True

    def _terapkan_layout_aksi_open(self, refs, show_sql=None):
        """Susun ulang grid tombol bawah kartu CO OPEN (4 kolom jika SQL aktif, 3 kolom jika nonaktif)."""
        if not isinstance(refs, dict):
            return
        act_frm = refs.get("action_frame")
        btn_sql = refs.get("btn_sql_open")
        btn_ping = refs.get("btn_ping_open")
        btn_ambil = refs.get("btn_ambil")
        if act_frm is None or not act_frm.winfo_exists():
            return
        aktif = self.is_sql_button_aktif() if show_sql is None else bool(show_sql)
        if aktif:
            for c in range(4):
                act_frm.columnconfigure(c, weight=1, uniform="aksi_open")
            if btn_sql is not None and btn_sql.winfo_exists():
                btn_sql.grid(row=0, column=1, padx=3, sticky="ew")
            if btn_ping is not None and btn_ping.winfo_exists():
                btn_ping.grid(row=0, column=2, padx=3, sticky="ew")
            if btn_ambil is not None and btn_ambil.winfo_exists():
                btn_ambil.grid(row=0, column=3, padx=(3, 0), sticky="ew")
        else:
            if btn_sql is not None and btn_sql.winfo_exists():
                btn_sql.grid_remove()
            for c in range(3):
                act_frm.columnconfigure(c, weight=1, uniform="aksi_open")
            act_frm.columnconfigure(3, weight=0, uniform="", minsize=0)
            if btn_ping is not None and btn_ping.winfo_exists():
                btn_ping.grid(row=0, column=1, padx=3, sticky="ew")
            if btn_ambil is not None and btn_ambil.winfo_exists():
                btn_ambil.grid(row=0, column=2, padx=(3, 0), sticky="ew")

    def _terapkan_layout_aksi_inprogress(self, refs, show_sql=None):
        """Susun ulang grid tombol aksi kartu CO INPROGRESS (3 kolom jika SQL aktif, 2 kolom 50:50 jika nonaktif)."""
        if not isinstance(refs, dict):
            return
        btn_box = refs.get("btn_box")
        btn_ping = refs.get("btn_ping")
        btn_sql = refs.get("btn_sql")
        if btn_box is None or not btn_box.winfo_exists():
            return
        aktif = self.is_sql_button_aktif() if show_sql is None else bool(show_sql)
        if aktif:
            for c in range(3):
                btn_box.columnconfigure(c, weight=1, uniform="aksi_inprogress")
            if btn_ping is not None and btn_ping.winfo_exists():
                btn_ping.grid(row=0, column=1, padx=3, pady=2, sticky="ew")
            if btn_sql is not None and btn_sql.winfo_exists():
                btn_sql.grid(row=0, column=2, padx=(3, 0), pady=2, sticky="ew")
        else:
            if btn_sql is not None and btn_sql.winfo_exists():
                btn_sql.grid_remove()
            for c in range(2):
                btn_box.columnconfigure(c, weight=1, uniform="aksi_inprogress")
            btn_box.columnconfigure(2, weight=0, uniform="", minsize=0)
            if btn_ping is not None and btn_ping.winfo_exists():
                btn_ping.grid(row=0, column=1, padx=(3, 0), pady=2, sticky="ew")

    def _terapkan_visibilitas_tombol_sql(self):
        """Perbarui tampilan semua tombol SQL secara real-time di Remote Toko, CO OPEN, dan INPROGRESS."""
        aktif = self.is_sql_button_aktif()

        # 1. Bar Remote Toko inline (SQL, B & R ikut aktif/nonaktif bersamaan)
        btn_sql_top = getattr(self, "btn_inline_sql", None)
        btn_bck_top = getattr(self, "btn_inline_backup", None)
        btn_rst_top = getattr(self, "btn_inline_restore", None)
        btn_tmb_top = getattr(self, "btn_inline_tambah", None)
        sql_group = [
            (btn_sql_top, (0, 3)),
            (btn_bck_top, (0, 2)),
            (btn_rst_top, (0, 3)),
        ]
        if aktif:
            anchor_before = btn_tmb_top if (btn_tmb_top is not None and btn_tmb_top.winfo_exists() and btn_tmb_top.winfo_manager()) else None
            for btn_g, pad_g in sql_group:
                if btn_g is not None and btn_g.winfo_exists() and not btn_g.winfo_manager():
                    if anchor_before is not None:
                        btn_g.pack(side="left", padx=pad_g, before=anchor_before)
                    else:
                        btn_g.pack(side="left", padx=pad_g)
        else:
            for btn_g, _pad_g in sql_group:
                if btn_g is not None and btn_g.winfo_exists() and btn_g.winfo_manager():
                    btn_g.pack_forget()

        # 2. Seluruh kartu CO OPEN yang tampil
        for frm_o in list(getattr(self, "card_frames", {}).values()):
            if frm_o is not None and frm_o.winfo_exists():
                refs_o = getattr(frm_o, "_open_card_refs", None)
                if isinstance(refs_o, dict):
                    self._terapkan_layout_aksi_open(refs_o, show_sql=aktif)

        # 3. Seluruh kartu CO INPROGRESS yang tampil
        for frm_i in list(getattr(self, "card_inprog_widgets", {}).values()):
            if frm_i is not None and frm_i.winfo_exists():
                refs_i = getattr(frm_i, "_inprog_card_refs", None)
                if isinstance(refs_i, dict):
                    self._terapkan_layout_aksi_inprogress(refs_i, show_sql=aktif)

    def _batal_buka_remote_hover(self, _event=None):
        aid = getattr(self, "_eye_hover_open_after_id", None)
        if aid is not None:
            try:
                self.after_cancel(aid)
            except Exception:
                pass
            self._eye_hover_open_after_id = None

    def _jadwalkan_buka_remote_hover(self, delay_ms=220):
        """Buka bar Remote Toko setelah hover-intent 220ms agar tidak terpencet tidak sengaja saat lewat ke kotak cari."""
        if getattr(self, "_remote_bar_visible", False):
            return
        now_m = time.monotonic()
        if (now_m - float(getattr(self, "_remote_bar_hide_ts", 0.0) or 0.0)) < 0.35:
            return
        if getattr(self, "_eye_hover_open_after_id", None) is not None:
            return

        def _eksekusi_buka():
            self._eye_hover_open_after_id = None
            if getattr(self, "_remote_bar_visible", False):
                return
            bar = getattr(self, "frame_quick_ai_bar", None)
            if bar is None or not bar.winfo_exists() or not bar.winfo_ismapped():
                return
            try:
                px, py = self.winfo_pointerxy()
                bx = bar.winfo_rootx()
                by = bar.winfo_rooty()
                if (bx - 16 <= px <= bx + 92) and (by - 22 <= py <= by + 20):
                    self._tampilkan_remote_top_bar(fokus_kode=False)
            except Exception:
                pass

        self._eye_hover_open_after_id = self.after(delay_ms, _eksekusi_buka)

    def _fokus_pencarian_smart_ai(self, _event=None):
        """Shortcut Ctrl+F: fokuskan langsung ke kotak pencarian Smart Assistant."""
        ent = getattr(self, "ent_quick_ai_search", None)
        if ent is not None and ent.winfo_exists():
            try:
                ent.focus_set()
                ent.select_range(0, "end")
            except Exception:
                pass
        return "break"

    def _fokus_remote_toko_shortcut(self, _event=None):
        """Shortcut Ctrl+L: buka bar Remote Toko & fokuskan langsung ke kotak Kode Toko."""
        self._tampilkan_remote_top_bar(fokus_kode=True)
        ent = getattr(self, "ent_inline_kode_toko", None)
        if ent is not None and ent.winfo_exists():
            def _sel():
                if ent.winfo_exists():
                    try:
                        ent.focus_set()
                        ent.select_range(0, "end")
                    except Exception:
                        pass
            self.after(30, _sel)
        return "break"

    def _tampilkan_ikon_eye_remote(self):
        """Sinkronkan gaya tombol Remote di dalam bar pencarian (selalu sejajar & tidak pernah terpotong)."""
        btn_eye = getattr(self, "btn_eye_remote", None)
        if btn_eye is None or not btn_eye.winfo_exists():
            return
        aktif = bool(getattr(self, "_remote_bar_visible", False))
        try:
            if aktif:
                btn_eye.configure(
                    fg_color=theme.T["ACCENT_BG"],
                    text_color=theme.T["ACCENT_TEXT"],
                    border_color=theme.T["ACCENT_BORDER"]
                )
            else:
                btn_eye.configure(
                    fg_color=theme.T["BG_ELEVATED"],
                    text_color=theme.T["TEXT_SECONDARY"],
                    border_color=theme.T["BORDER_DEFAULT"]
                )
        except Exception:
            pass

    def _batal_auto_hide_remote_bar(self):
        aid = getattr(self, "_remote_bar_auto_hide_after_id", None)
        if aid is not None:
            try:
                self.after_cancel(aid)
            except Exception:
                pass
            self._remote_bar_auto_hide_after_id = None

    def _pointer_di_remote_bar(self):
        bar = getattr(self, "frame_remote_top_bar", None)
        if bar is None or (not bar.winfo_exists()) or (not bar.winfo_ismapped()):
            return False
        try:
            px, py = self.winfo_pointerxy()
            bx = bar.winfo_rootx()
            by = bar.winfo_rooty()
            bw = bar.winfo_width()
            bh = bar.winfo_height()
            return (bx - 8 <= px <= bx + bw + 8) and (by - 8 <= py <= by + bh + 8)
        except Exception:
            return False

    def _jadwalkan_auto_hide_remote_bar(self, delay_ms=5000):
        """Jadwalkan auto-hide bar Remote Toko setelah 5 detik tanpa interaksi tombol/kursor."""
        self._batal_auto_hide_remote_bar()
        if not getattr(self, "_remote_bar_visible", False):
            return
        self._remote_bar_auto_hide_after_id = self.after(max(600, int(delay_ms)), self._cek_auto_hide_remote_bar)

    def _sentuh_interaksi_remote_bar(self, _event=None):
        """Reset timer 5 detik setiap kali ada interaksi kursor, klik tombol, atau ketikan pada bar Remote Toko."""
        now_m = time.monotonic()
        prev_m = float(getattr(self, "_remote_bar_last_activity_ts", 0.0) or 0.0)
        self._remote_bar_last_activity_ts = now_m
        if not getattr(self, "_remote_bar_visible", False):
            return
        if getattr(self, "_remote_bar_auto_hide_after_id", None) is None or (now_m - prev_m) >= 0.4:
            self._jadwalkan_auto_hide_remote_bar(5000)

    def _cek_auto_hide_remote_bar(self):
        self._remote_bar_auto_hide_after_id = None
        if not getattr(self, "_remote_bar_visible", False):
            return
        # Jangan sembunyikan saat form tambah/edit toko di side drawer sedang aktif atau kursor masih di bar Remote
        if getattr(self, "drawer_aktif", None) == "toko_form" or self._pointer_di_remote_bar():
            self._remote_bar_last_activity_ts = time.monotonic()
            self._jadwalkan_auto_hide_remote_bar(5000)
            return
        elapsed = time.monotonic() - float(getattr(self, "_remote_bar_last_activity_ts", 0.0) or 0.0)
        if elapsed < 4.7:
            sisa_ms = int((5.0 - elapsed) * 1000) + 120
            self._jadwalkan_auto_hide_remote_bar(max(500, sisa_ms))
            return
        self._sembunyikan_remote_top_bar()

    def _ikat_interaksi_remote_bar_rekursif(self, widget):
        """Pasang listener interaksi ringan pada seluruh widget anak di dalam bar Remote Toko."""
        if widget is None:
            return
        for ev in ("<Enter>", "<Motion>", "<Button-1>", "<KeyPress>"):
            try:
                widget.bind(ev, self._sentuh_interaksi_remote_bar, add="+")
            except Exception:
                pass
        for sub_attr in ("_entry", "_canvas", "_text_label"):
            sub_w = getattr(widget, sub_attr, None)
            if sub_w is not None and sub_w is not widget:
                for ev in ("<Enter>", "<Motion>", "<Button-1>", "<KeyPress>"):
                    try:
                        sub_w.bind(ev, self._sentuh_interaksi_remote_bar, add="+")
                    except Exception:
                        pass
        try:
            for child in widget.winfo_children():
                self._ikat_interaksi_remote_bar_rekursif(child)
        except Exception:
            pass

    def _tampilkan_remote_top_bar(self, fokus_kode=True):
        """Tampilkan bar Remote Toko tepat di atas pencarian Smart Assistant (auto-hide 30 detik jika idle)."""
        self._remote_bar_visible = True
        self._remote_bar_pending_close = False
        self._batal_buka_remote_hover()
        self._batal_sembunyi_eye_remote()
        self._tampilkan_ikon_eye_remote()
        if hasattr(self, "frame_remote_top_bar") and self.frame_remote_top_bar.winfo_exists():
            if not self.frame_remote_top_bar.winfo_manager():
                if hasattr(self, "frame_quick_ai_bar") and self.frame_quick_ai_bar.winfo_exists():
                    self.frame_remote_top_bar.pack(fill="x", padx=5, pady=(0, 3), before=self.frame_quick_ai_bar)
                else:
                    self.frame_remote_top_bar.pack(fill="x", padx=5, pady=(0, 3))
        self._remote_bar_last_activity_ts = time.monotonic()
        self._jadwalkan_auto_hide_remote_bar(5000)
        if fokus_kode and hasattr(self, "ent_inline_kode_toko") and self.ent_inline_kode_toko.winfo_exists():
            self.after(20, lambda: self.ent_inline_kode_toko.focus_set() if self.ent_inline_kode_toko.winfo_exists() else None)

    def _sembunyikan_remote_top_bar(self):
        """Sembunyikan bar Remote Toko secara otomatis lalu munculkan kembali indikator area mata."""
        self._remote_bar_visible = False
        self._remote_bar_pending_close = False
        self._batal_auto_hide_remote_bar()
        self._remote_bar_hide_ts = time.monotonic()
        if hasattr(self, "frame_remote_top_bar") and self.frame_remote_top_bar.winfo_exists():
            if self.frame_remote_top_bar.winfo_manager():
                self.frame_remote_top_bar.pack_forget()
        self.after(20, self._tampilkan_ikon_eye_remote)

    def buka_remote_toko_dengan_kode(self, kode_toko, salin=True):
        """Salin kode toko ke clipboard, buka bar Remote Toko otomatis, isi kode toko & muat IP-nya."""
        kode_u = str(kode_toko or "").strip().upper()
        if not kode_u:
            return
        if salin:
            self.salin_dengan_toast(kode_u)
        self._remote_bar_keep_until = time.monotonic() + 0.45
        self._remote_bar_pending_close = False
        self._tampilkan_remote_top_bar(fokus_kode=False)
        if hasattr(self, "ent_inline_kode_toko") and self.ent_inline_kode_toko.winfo_exists():
            self.ent_inline_kode_toko.delete(0, "end")
            self.ent_inline_kode_toko.insert(0, kode_u)
        cb_cari = getattr(self, "_cari_ip_inline_cb", None)
        if callable(cb_cari):
            try:
                cb_cari()
            except Exception:
                pass

    def _batal_sembunyi_eye_remote(self):
        if getattr(self, "_eye_remote_hide_after_id", None):
            try:
                self.after_cancel(self._eye_remote_hide_after_id)
            except Exception:
                pass
            self._eye_remote_hide_after_id = None

    def _jadwalkan_sembunyi_eye_remote(self, _event=None):
        """No-op saat ikon mata tetap tampil sebagai indikator area hover Remote Toko."""
        return

    def _cek_hover_dekat_eye_remote(self, event=None):
        """Buka langsung bar Remote Toko saat kursor mouse mendekati area ikon mata di pojok kiri atas Smart Assistant."""
        if event is None or getattr(self, "_remote_bar_visible", False):
            return
        now_m = time.monotonic()
        if (now_m - float(getattr(self, "_remote_bar_hide_ts", 0.0) or 0.0)) < 0.35:
            return
        if (now_m - float(getattr(self, "_eye_remote_last_motion_ts", 0.0) or 0.0)) < 0.05:
            return
        self._eye_remote_last_motion_ts = now_m

        bar = getattr(self, "frame_quick_ai_bar", None)
        if bar is None or (not bar.winfo_exists()) or (not bar.winfo_ismapped()):
            return

        try:
            mx = int(getattr(event, "x_root", -9999))
            my = int(getattr(event, "y_root", -9999))
            bx = bar.winfo_rootx()
            by = bar.winfo_rooty()
        except Exception:
            return

        dekat_area_mata = (bx - 16 <= mx <= bx + 92) and (by - 22 <= my <= by + 20)
        if dekat_area_mata:
            self._jadwalkan_buka_remote_hover(220)
        else:
            self._batal_buka_remote_hover()

    def toggle_panel_remote_toko_inline(self):
        """Toggle buka/tutup bar Remote Toko secara instan saat tombol Remote diklik."""
        if getattr(self, "_remote_bar_visible", False):
            self._sembunyikan_remote_top_bar()
        else:
            self._tampilkan_remote_top_bar(fokus_kode=True)

    def refresh_semua_tiket_inprogress(self):
        for no_k in list(self.tiket_inprogress_aktif.keys()):
            self.tiket_inprogress_aktif.pop(no_k, None)
            self._hapus_kartu_inprogress(no_k)

        # Bangunkan Master Radar Node 10 segera tanpa menunggu jeda tidur 3 detik
        if hasattr(self, '_radar_wakeup_event') and self._radar_wakeup_event is not None:
            self._radar_wakeup_event.set()

        self.tampilkan_toast_kecil("Menyegarkan daftar INPROGRESS & IP toko...", 1800)
        
    def reload_semua_modul(self, event=None):
        modul_berhasil = []
        modul_gagal = []

        self._inprog_handler_cache = None
        for nama_modul in ['constants', 'security_store', 'theme', 'inprogres', 'relasi', 'remote_toko', 'web_reg3']:
            try:
                mod = importlib.import_module(nama_modul)
                importlib.reload(mod)
                modul_berhasil.append(nama_modul)
            except Exception as e:
                modul_gagal.append(f"{nama_modul} ({str(e)})")

        if modul_gagal:
            self.tampilkan_popup_modern("Reload Warning", "Modul gagal dimuat ulang:\n" + "\n".join(modul_gagal), "warning")
        else:
            self.tampilkan_toast_kecil(f"Hot-Reload: {', '.join(modul_berhasil)}.py diperbarui!", 2000, "info")

    def tambah_worker_dinamis(self, url_baru):
        # 1. Tentukan ID baru (Gunakan ID 21 ke atas)
        existing_ids = list(self.hasil_worker.keys()) + [20]
        for k in self.config_data.keys():
            if k.startswith("tab") and k[3:].isdigit():
                existing_ids.append(int(k[3:]))
        id_baru = max(existing_ids) + 1
        
        # 2. Inisialisasi State di memori
        self.hasil_worker[id_baru] = {"standby": "Inisialisasi Node Baru..."}
        self.worker_state[id_baru] = "orange"
        self.tiket_terakhir_diambil[id_baru] = None
        self.rendered_data[id_baru] = None
        self.worker_aktif[id_baru] = True
        self.worker_paused[id_baru] = False
        
        # 3. Simpan ke Config secara permanen (otomatis dinormalisasi ke Inbound OPEN)
        url_open = self._normalisasi_url_open_inbound(url_baru)
        self.config_data[f"tab{id_baru}"] = url_open
        self.save_config()
        
        # 4. Tambahkan Indikator ke UI Header
        if hasattr(self, 'frame_tabs_container') and self.frame_tabs_container.winfo_exists():
            if hasattr(self, 'btn_tambah_node') and self.btn_tambah_node.winfo_exists():
                self.btn_tambah_node.pack_forget()

            btn_baru = ctk.CTkLabel(self.frame_tabs_container, text=str(id_baru), width=22, height=24, fg_color="#313244", text_color="#a6adc8", corner_radius=4, font=ctk.CTkFont(size=11, weight="bold"))
            btn_baru.pack(side="left", padx=1)
            self.tab_buttons[id_baru] = btn_baru

            if hasattr(self, 'btn_tambah_node') and self.btn_tambah_node.winfo_exists():
                self.btn_tambah_node.pack(side="left", padx=(5, 0))
            
        # 5. Jalankan Thread Pekerja Langsung!
        t = threading.Thread(target=self.tugas_worker_tap, args=(id_baru, url_open), daemon=True)
        t.start()
        
        self.tampilkan_toast_kecil(f"Node {id_baru} ditambahkan dan mulai memantau!", 2200, "success")
        return id_baru

    def get_disabled_nodes(self):
        """Kembalikan set integer ID node yang dinonaktifkan (OFF) dari config.json (Node 10 selalu aktif)."""
        raw = self.config_data.get("disabled_nodes", []) if hasattr(self, "config_data") else []
        out = set()
        if isinstance(raw, (list, tuple, set)):
            for x in raw:
                try:
                    tid = int(x)
                    if tid != 10 and tid >= 1:
                        out.add(tid)
                except Exception:
                    pass
        return out

    def is_node_disabled(self, tab_id):
        try:
            tid = int(tab_id)
        except Exception:
            return False
        return tid != 10 and tid in self.get_disabled_nodes()

    def _simpan_disabled_nodes(self, disabled_set):
        clean = sorted({int(x) for x in (disabled_set or set()) if int(x) != 10 and int(x) >= 1})
        self.config_data["disabled_nodes"] = clean
        self.save_config()
        return clean

    def set_node_enabled(self, tab_id, enabled, save=True):
        """Aktifkan (ON) atau nonaktifkan (OFF) node 1-9, 11-20, maupun 21+ secara permanen & real-time."""
        tid = int(tab_id)
        if tid == 10:
            return True

        disabled_set = self.get_disabled_nodes()
        if enabled:
            disabled_set.discard(tid)
        else:
            disabled_set.add(tid)

        if save:
            self._simpan_disabled_nodes(disabled_set)
        else:
            self.config_data["disabled_nodes"] = sorted(disabled_set)

        if not enabled:
            self.worker_paused[tid] = True
            if self.tiket_terakhir_diambil.get(tid) is None:
                self.worker_state[tid] = "disabled"
                self.hasil_worker[tid] = {"standby": "⏸ Node dinonaktifkan (OFF)."}
                self.rendered_data[tid] = None
                def _hide_card(t=tid):
                    frm_c = getattr(self, 'card_frames', {}).get(t)
                    if frm_c is not None and frm_c.winfo_exists():
                        try:
                            frm_c.pack_forget()
                        except Exception:
                            pass
                try:
                    self.after(0, _hide_card)
                except Exception:
                    pass
            ev_w = self._open_wakeup_events.get(tid)
            if ev_w is not None:
                ev_w.set()
            return False

        # Mode ON: aktifkan kembali atau start thread jika belum pernah jalan saat startup
        self.worker_paused[tid] = False
        self.worker_aktif[tid] = True
        url = str(self.config_data.get(f"tab{tid}", "") or "").strip()
        sudah_jalan = bool(self._worker_gen.get(tid, 0) > 0 and tid in self.sessions)

        if not sudah_jalan:
            if url:
                self.worker_state[tid] = "orange"
                self.hasil_worker[tid] = {"standby": "Mengaktifkan node..."}
                self.rendered_data[tid] = None
                url_open = self._normalisasi_url_open_inbound(url)
                threading.Thread(target=self.tugas_worker_tap, args=(tid, url_open), daemon=True).start()
            else:
                self.worker_state[tid] = "orange"
                self.hasil_worker[tid] = {"error": "URL Belum Disetting"}
                self.rendered_data[tid] = None
        else:
            if self.tiket_terakhir_diambil.get(tid) is None:
                self.worker_state[tid] = "red"
                self.hasil_worker[tid] = {"standby": "Area bersih. Monitoring dilanjutkan..."}
                self.rendered_data[tid] = None
            self._bangunkan_worker_open(target_tab_id=tid)
        return True

    def toggle_pause_worker_dinamis(self, tab_id):
        """Toggle ON/OFF 1 node (1-9, 11-20, 21+) secara permanen; kembalikan True jika kini OFF/dijeda."""
        sedang_off = bool(self.worker_paused.get(tab_id, False) or self.is_node_disabled(tab_id))
        self.set_node_enabled(tab_id, enabled=sedang_off, save=True)
        return not sedang_off

    def hapus_worker_dinamis(self, tab_id):
        # 1. Matikan siklus thread di tugas_worker_tap & bangunkan agar segera keluar
        self.worker_aktif[tab_id] = False
        self.worker_paused.pop(tab_id, None)
        disabled_set = self.get_disabled_nodes()
        disabled_set.discard(int(tab_id))
        self.config_data["disabled_nodes"] = sorted(disabled_set)
        ev_w = self._open_wakeup_events.pop(tab_id, None)
        if ev_w is not None:
            ev_w.set()
        
        # 2. Hapus UI Kartu Open dari layar
        if hasattr(self, 'card_frames') and tab_id in self.card_frames:
            frm_c = self.card_frames.pop(tab_id, None)
            if frm_c is not None and frm_c.winfo_exists():
                frm_c.destroy()
            
        # 3. Hapus tombol indikator di header
        if tab_id in self.tab_buttons:
            btn_t = self.tab_buttons.pop(tab_id, None)
            if btn_t is not None and btn_t.winfo_exists():
                btn_t.destroy()
            
        # 4. Bersihkan dari seluruh state memori & config
        self.hasil_worker.pop(tab_id, None)
        self.worker_state.pop(tab_id, None)
        self.tiket_terakhir_diambil.pop(tab_id, None)
        self.rendered_data.pop(tab_id, None)
        self.waktu_tiket_masuk.pop(tab_id, None)
        self.ui_timer_labels.pop(tab_id, None)
        self.ui_umur_labels.pop(f"OPN_{tab_id}", None)
        self.sessions.pop(tab_id, None)
        self.view_states.pop(tab_id, None)
        self.config_data.pop(f"tab{tab_id}", None)
        self.save_config()

    def tampilkan_popup_tambah_node(self, parent_win=None, on_added=None):
        top = ctk.CTkToplevel(parent_win or self)
        top.title("Tambah Worker Baru")
        w_w, w_h = 460, 175
        if getattr(self, "compact_mode", False):
            self.posisikan_popup_samping_compact(top, w_w, w_h)
        else:
            self.update_idletasks()
            ref = parent_win if (parent_win is not None and parent_win.winfo_exists()) else self
            px = max(20, ref.winfo_x() + (ref.winfo_width() // 2) - (w_w // 2))
            py = max(20, ref.winfo_y() + (ref.winfo_height() // 2) - (w_h // 2))
            top.geometry(f"{w_w}x{w_h}+{px}+{py}")
        top.resizable(False, False)
        top.attributes("-topmost", True)
        top.grab_set()

        ctk.CTkLabel(top, text="🔗 Masukkan Link OPEN Baru:", font=ctk.CTkFont(size=13, weight="bold")).pack(pady=(15, 5), padx=15, anchor="w")
        
        ent_url = ctk.CTkEntry(top, width=420, placeholder_text="http://172.24.../complaint/info_complaint_inbound.xhtml?...")
        ent_url.pack(padx=15, pady=5, fill="x")
        ent_url.focus()

        def eksekusi_tambah(_e=None):
            url_baru = ent_url.get().strip()
            if not url_baru:
                self.tampilkan_popup_modern("Gagal", "URL tidak boleh kosong!", "warning")
                return
            
            new_id = self.tambah_worker_dinamis(url_baru)
            top.destroy()
            if callable(on_added):
                try:
                    on_added(new_id, url_baru)
                except Exception:
                    pass

        ent_url.bind("<Return>", eksekusi_tambah)
        ctk.CTkButton(top, text="🚀 JALANKAN NODE", fg_color=theme.T["SUCCESS"], text_color=theme.T["TEXT_ON_SOLID"], hover_color=theme.T["SUCCESS_HOVER"], font=ctk.CTkFont(weight="bold"), command=eksekusi_tambah).pack(pady=15, padx=15, fill="x")

    def tampilkan_jendela_log_bot(self):
        win_log = ctk.CTkToplevel(self)
        win_log.title("Laporan Eksekusi Bot Mata Elang")
        self.posisikan_popup_samping_compact(win_log, 850, 700)
        win_log.attributes("-topmost", True)
        
        # Header Log
        header = ctk.CTkFrame(win_log, fg_color=theme.T["BG_CARD"], height=60, corner_radius=0)
        header.pack(fill="x")
        header.pack_propagate(False)
        
        ctk.CTkLabel(header, text="🦅 LOG HASIL TANGKAPAN BOT", font=ctk.CTkFont(size=16, weight="bold"), text_color=theme.T["ACCENT_TEXT"]).pack(side="left", padx=20, pady=15)
        
        def reset_log():
            konfirmasi = messagebox.askyesno("Reset Log", "Yakin ingin menghapus semua history log Mata Elang?", parent=win_log)
            if konfirmasi:
                self.log_bot_data = []
                #self.save_log_mata_elang() # Jika menggunakan method terpisah, atau jalankan kode bawah:
                with open(LOG_BOT_FILE, 'w') as f:
                    json.dump([], f, indent=4)
                self.update_count_kanan()
                render_isi_log() # Refresh UI
                self.tampilkan_popup_modern("Direset", "Semua log berhasil dibersihkan.", "info")

        ctk.CTkButton(header, text="🗑️ RESET LOG", fg_color=theme.T["DANGER"], hover_color=theme.T["DANGER_BG"], text_color=theme.T["TEXT_ON_SOLID"], font=ctk.CTkFont(weight="bold"), command=reset_log).pack(side="right", padx=20, pady=15)

        # Container Scrollable
        scroll_log = ctk.CTkScrollableFrame(win_log, fg_color="transparent")
        scroll_log.pack(fill="both", expand=True, padx=10, pady=10)

        def render_isi_log():
            # Bersihkan frame
            for widget in scroll_log.winfo_children():
                widget.destroy()
                
            if not getattr(self, 'log_bot_data', []):
                ctk.CTkLabel(scroll_log, text="Belum ada tiket yang ditangkap oleh Bot.", text_color=theme.T["TEXT_MUTED"], font=ctk.CTkFont(size=14)).pack(pady=50)
                return

            for item in self.log_bot_data:
                # Menentukan warna badge berdasarkan tipe bot
                tipe = item.get("tipe_bot", "UNKNOWN")
                warna_badge = self.COLOR_WARNING
                if tipe == "VIP": warna_badge = self.COLOR_DANGER
                elif tipe == "PRODMAST": warna_badge = self.COLOR_SUCCESS
                elif tipe == "TARGET": warna_badge = self.COLOR_ACCENT
                
                card = ctk.CTkFrame(scroll_log, fg_color=theme.T["BG_CARD"], corner_radius=10, border_width=1, border_color=theme.T["BORDER_SUBTLE"])
                card.pack(fill="x", pady=6, padx=5)
                
                # Baris 1: Badge, Nomor Komplain, Sisa Waktu
                row1 = ctk.CTkFrame(card, fg_color="transparent")
                row1.pack(fill="x", padx=12, pady=(10, 5))
                
                badge = ctk.CTkLabel(row1, text=f" {tipe} ", fg_color=warna_badge, text_color=theme.T["TEXT_ON_SOLID"], font=ctk.CTkFont(size=10, weight="bold"), corner_radius=5)
                badge.pack(side="left")
                
                ctk.CTkLabel(row1, text=f"Tiket: {item.get('no_komplain', '-')}", font=ctk.CTkFont(size=12, weight="bold"), text_color=theme.T["TEXT_PRIMARY"]).pack(side="left", padx=10)
                ctk.CTkLabel(row1, text=f"Sisa Waktu: {item.get('sisa_waktu', '-')}", font=ctk.CTkFont(size=11), text_color=theme.T["DANGER_TEXT"]).pack(side="right")

                # Baris 2: Informasi Toko
                row2 = ctk.CTkFrame(card, fg_color="transparent")
                row2.pack(fill="x", padx=12, pady=2)
                ctk.CTkLabel(row2, text="🏬 Toko:", text_color=theme.T["TEXT_MUTED"], width=60, anchor="w").pack(side="left")
                ctk.CTkLabel(row2, text=f"{item.get('kode_toko', '')} - {item.get('nama_toko', '')}", font=ctk.CTkFont(weight="bold"), text_color=theme.T["ACCENT_TEXT"]).pack(side="left")
                ctk.CTkLabel(row2, text=f" ({item.get('cabang', '')})", text_color=theme.T["TEXT_MUTED"]).pack(side="left")
                ctk.CTkLabel(row2, text=item.get('waktu', ''), text_color=theme.T["TEXT_MUTED"], font=ctk.CTkFont(size=10)).pack(side="right")

                # Baris 3: Deskripsi & Solusi
                row3 = ctk.CTkFrame(card, fg_color="transparent")
                row3.pack(fill="x", padx=12, pady=(5, 10))
                row3.columnconfigure(0, weight=1)
                row3.columnconfigure(1, weight=1)
                
                box_desc = ctk.CTkTextbox(row3, height=60, fg_color=theme.T["BG_INPUT"], text_color=theme.T["TEXT_PRIMARY"], wrap="word")
                box_desc.grid(row=0, column=0, sticky="ew", padx=(0, 5))
                box_desc.insert("1.0", f"Masalah:\n{item.get('deskripsi', '')}")
                box_desc.configure(state="disabled")

                box_solusi = ctk.CTkTextbox(row3, height=60, fg_color=theme.T["BG_INPUT"], text_color=theme.T["SUCCESS_TEXT"], wrap="word")
                box_solusi.grid(row=0, column=1, sticky="ew", padx=(5, 0))
                box_solusi.insert("1.0", f"Solusi (Bot):\n{item.get('solusi', '')}")
                box_solusi.configure(state="disabled")

        render_isi_log()

    def _tampilkan_peringatan_sla_inprogress(self, no_komplain, pesan_singkat):
        """Peringatan SLA Kritis non-blocking: nyalakan border merah + banner inline pada kartu INPROGRESS terkait + toast."""
        try:
            frm_inp = getattr(self, "card_inprog_widgets", {}).get(no_komplain)
            if frm_inp is not None and frm_inp.winfo_exists():
                refs = getattr(frm_inp, "_inprog_card_refs", None)
                if isinstance(refs, dict):
                    card_w = refs.get("card")
                    if card_w is not None and card_w.winfo_exists():
                        card_w.configure(border_width=2, border_color=self.COLOR_DANGER)
                    hdr_acc = refs.get("header_accent")
                    if hdr_acc is not None and hdr_acc.winfo_exists():
                        hdr_acc.configure(fg_color=self.COLOR_DANGER)
                    sla_ban = refs.get("sla_banner")
                    sla_lbl = refs.get("sla_lbl")
                    if sla_lbl is not None and sla_lbl.winfo_exists():
                        sla_lbl.configure(text=f"⚠ SLA KRITIS — {pesan_singkat}")
                    if sla_ban is not None and sla_ban.winfo_exists() and not sla_ban.winfo_manager():
                        content_w = refs.get("content_frame")
                        if content_w is not None and content_w.winfo_exists():
                            sla_ban.pack(fill="x", padx=10, pady=(6, 0), before=content_w)
                        else:
                            sla_ban.pack(fill="x", padx=10, pady=(6, 0))
            self.tampilkan_toast_kecil(f"⏳ SLA Kritis {no_komplain}: {pesan_singkat}", 4000, "error")
        except Exception:
            pass

    def periksa_sla_kritis(self, no_komplain, teks_sla):
        """Mengekstrak waktu real-time dan memicu peringatan SLA non-blocking jika < 15 menit."""
        if no_komplain in self.tiket_sla_diperingatkan:
            return

        try:
            teks_waktu = teks_sla.split("|")[-1].strip() if "|" in teks_sla else teks_sla.strip()
            umur_dtk, valid_u = self._parse_umur_komplain_detik(teks_waktu)
            if not valid_u:
                return
            if umur_dtk < 900:
                _t, _w, is_sla, d_u, h_u, m_u, s_u = self._format_umur_co_tampil(umur_dtk)
                if is_sla:
                    pesan_sla = f"Lewat SLA (-{d_u}d {h_u:02d}:{m_u:02d}:{s_u:02d})! Segera selesaikan."
                else:
                    total_menit = max(0, umur_dtk // 60)
                    pesan_sla = f"Sisa {total_menit}m {s_u:02d}d! Segera selesaikan."
                self._tampilkan_peringatan_sla_inprogress(no_komplain, pesan_sla)
                self.tiket_sla_diperingatkan.add(no_komplain)
        except Exception:
            pass

    def eksekusi_inprogress(self, no_komplain, text, data, is_pending=False):
        try:
            import inprogres
            handler = inprogres.InprogressHandler(self)
            handler.eksekusi_penyelesaian_inline(no_komplain, text, data, is_pending)
        except Exception as e:
            self.catat_error_log("EKSEKUSI_INPROGRESS", e)
            self.tampilkan_popup_modern("Error Plugin", f"Gagal menjalankan penyelesaian:\n{e}", "error")

    def eksekusi_relasi(self):
        try:
            import relasi
            handler = relasi.RelasiHandler(self)
            handler.tampilkan_popup_relasi()
        except Exception as e:
            self.catat_error_log("EKSEKUSI_RELASI", e)
            self.tampilkan_popup_modern("Error Plugin", f"Gagal menjalankan plugin relasi:\n{e}", "error")

    def buka_buat_co_baru(self):
        try:
            import relasi
            handler = relasi.RelasiHandler(self)
            handler.tampilkan_popup_buat_co_baru()
        except Exception as e:
            self.catat_error_log("BUAT_CO_BARU", e)
            self.tampilkan_popup_modern("Error Buat CO Baru", f"Gagal membuka form Buat CO Baru:\n{e}", "error")

    def buka_input_web_reg(self, no_komplain=None, data_tiket=None):
        try:
            import web_reg3
            handler = web_reg3.WebReg3Handler(self)
            handler.tampilkan_popup_input(no_komplain=no_komplain, data_tiket=data_tiket)
        except Exception as e:
            self.catat_error_log("WEB_REG3", e)
            self.tampilkan_popup_modern("Error Web REG3", f"Gagal membuka form Input Web REG3:\n{e}", "error")

    def _parse_server_dari_url(self, target_url):
        """Ekstrak (base_url, app_name) dari URL web komplain."""
        parsed = urlparse(str(target_url or "").strip())
        if not parsed.scheme or not parsed.netloc:
            return None, None
        base_url = f"{parsed.scheme}://{parsed.netloc}"
        parts = [p for p in parsed.path.split('/') if p]
        app_name = parts[0] if parts else "coweb1"
        return base_url, app_name

    def _dapatkan_sesi_terisolasi(self, base_url, app_name, force_relogin=False):
        """Sediakan (session, lock) khusus per server agar ViewState tidak bentrok dengan polling worker."""
        if not hasattr(self, '_dedicated_action_sessions') or self._dedicated_action_sessions is None:
            self._dedicated_action_sessions = {}
        if not hasattr(self, '_dedicated_action_locks') or self._dedicated_action_locks is None:
            self._dedicated_action_locks = {}

        key = (str(base_url).rstrip('/'), str(app_name).strip('/'))
        with self.lock_tiket:
            lock_srv = self._dedicated_action_locks.get(key)
            if lock_srv is None:
                lock_srv = threading.RLock()
                self._dedicated_action_locks[key] = lock_srv
            sesi = self._dedicated_action_sessions.get(key)
            if sesi is None or force_relogin:
                sesi = requests.Session()
                try:
                    from requests.adapters import HTTPAdapter
                    adapter = HTTPAdapter(pool_connections=4, pool_maxsize=4)
                    sesi.mount('http://', adapter)
                    sesi.mount('https://', adapter)
                except Exception:
                    pass
                self._dedicated_action_sessions[key] = sesi
                force_relogin = True

        if force_relogin:
            with lock_srv:
                res_login = self._lakukan_login_http(sesi, key[0], key[1])
                if "login" in res_login.url.lower() and "Password ESS" in res_login.text:
                    raise RuntimeError("Login otomatis ke server komplain ditolak.")
        return sesi, lock_srv

    def _cek_halaman_login(self, response):
        """Deteksi apakah respons server merupakan halaman login (sesi habis)."""
        if response is None:
            return True
        url_low = str(getattr(response, 'url', '') or '').lower()
        if "login" in url_low:
            return True
        try:
            txt = response.text[:6000]
            if "Password ESS" in txt or 'id="loginForm"' in txt or "loginForm:nik" in txt:
                return True
        except Exception:
            pass
        return False

    def _parse_submit_params_js(self, onclick_str):
        """Ekstrak pasangan key:value dari PrimeFaces.addSubmitParam(...) atau mojarra.jsfcljs(...)."""
        params = {}
        form_from_js = None
        if not onclick_str:
            return form_from_js, params

        m_pf = re.search(r"PrimeFaces\.addSubmitParam\(\s*['\"]([^'\"]+)['\"]\s*,\s*\{(.*?)\}\s*\)", onclick_str, re.DOTALL)
        if m_pf:
            form_from_js = m_pf.group(1).strip()
            body = m_pf.group(2)
            for k, v in re.findall(r"['\"]([^'\"]+)['\"]\s*:\s*['\"]([^'\"]*)['\"]", body):
                params[k] = v
            return form_from_js, params

        m_mj = re.search(r"jsfcljs\(\s*document\.getElementById\(\s*['\"]([^'\"]+)['\"]\s*\)\s*,\s*\{(.*?)\}", onclick_str, re.DOTALL)
        if m_mj:
            form_from_js = m_mj.group(1).strip()
            body = m_mj.group(2)
            for k, v in re.findall(r"['\"]([^'\"]+)['\"]\s*:\s*['\"]([^'\"]*)['\"]", body):
                params[k] = v
            return form_from_js, params

        return form_from_js, params

    def _ekstrak_tombol_ambil_dari_soup(self, soup):
        """Ekstrak (ambil_id, render_target, extra_fields) dari halaman detail komplain."""
        dynamic_ambil_id = None
        render_target = None
        extra_fields = {}
        for btn in soup.find_all(['button', 'input', 'a']):
            teks_btn = (btn.get_text(strip=True) or btn.get('value', '')).lower()
            onclick_attr_asli = btn.get('onclick', '')
            onclick_attr = onclick_attr_asli.lower()
            id_btn = btn.get('id', '').lower()

            if 'ambil' in teks_btn or 'processtake' in onclick_attr or 'btnambil' in id_btn:
                dynamic_ambil_id = btn.get('id')
                konfigurasi = self.ekstrak_konfigurasi_pf_ajax(soup, onclick_attr_asli)
                if konfigurasi.get('source'):
                    dynamic_ambil_id = konfigurasi['source']
                render_target = konfigurasi.get('render')

                form_id_form = konfigurasi.get('form') or (
                    dynamic_ambil_id.split(':')[0] if dynamic_ambil_id and ':' in dynamic_ambil_id else 'form'
                )
                extra_fields = self.ekstrak_field_tambahan_form(soup, form_id_form)
                break
        return dynamic_ambil_id, render_target, extra_fields

    def _ekstrak_daftar_pengambil_log(self, html_or_xml):
        """Ambil seluruh nama pengambil dari kalimat 'telah diambil oleh ...' secara berurutan."""
        hasil = []
        if not html_or_xml:
            return hasil
        for raw_m in re.findall(r'telah diambil oleh\s+([^<\n\r]+)', html_or_xml, re.IGNORECASE):
            nama_c = re.sub(r'\s+dan\s+sedang.*', '', str(raw_m), flags=re.IGNORECASE)
            nama_c = re.sub(r'\s+', ' ', nama_c).strip(" .:-")
            if nama_c:
                hasil.append(nama_c)
        return hasil

    def _nama_cocok_user_login(self, nama_kandidat):
        """Cek apakah nama pengambil cocok dengan user yang sedang login."""
        cand = re.sub(r'\s+', ' ', str(nama_kandidat or '')).strip().lower()
        if not cand:
            return False
        nama_login = re.sub(r'\s+', ' ', str(self.nama_user or '')).strip().lower()
        nik_login = str(self.kredensial.get("user", "") or "").strip().lower()
        if nama_login and (nama_login in cand or cand in nama_login):
            return True
        if nik_login and nik_login in cand:
            return True
        return False

    def _format_ukuran_bytes(self, num_bytes):
        """Format ukuran byte menjadi B / KB / MB yang rapi."""
        n = max(0.0, float(num_bytes or 0))
        if n >= 1024 * 1024:
            return f"{n / (1024 * 1024):.2f} MB"
        if n >= 1024:
            return f"{n / 1024:.1f} KB"
        return f"{int(n)} B"

    def load_config(self):
        if not os.path.exists(CONFIG_FILE):
            default_config = {
                "tab1": "http://172.24.16.110:8080/coweb1/complaint/info_complaint_inbound.xhtml?destination=0&status=1",
                "tab2": "", "tab3": "", "tab4": "", "tab5": "", "tab6": "", "tab7": "", "tab8": "", "tab9": "", "tab10": "",
                "tab11": "", "tab12": "", "tab13": "", "tab14": "", "tab15": "", "tab16": "", "tab17": "", "tab18": "", "tab19": "", "tab20": "",
                "auto_skip_detik": 180,
                "limit_bot_aktif": False,   # <-- TAMBAHKAN INI
                "limit_bot_target": 20,     # <-- TAMBAHKAN INI
                
                "auto_vip": False,           # <-- BARU
                "vip_keywords": "",
                "vip_negatives": "",    
                "auto_biasa": False,         # <-- BARU
                "target_keywords": "",
                "target_negatives": "", 
                "custom_targets": [],        # <-- BARU (Menyimpan target tambahan dinamis)

                "auto_prodmast": False,
                "filter_toko_g": True,
                "ar_prodmast_aktif": False,
                "ar_prodmast_menit": "0",
                "ar_prodmast_detik": "0",
                "ar_prodmast_template": "Done, sudah dicek dan normal. Terima kasih.",
                "ar_vip_aktif": False,
                "ar_vip_menit": "0",
                "ar_vip_detik": "0",
                "ar_vip_template": "Laporan VIP diterima dan sudah dieksekusi.",
                "ar_biasa_aktif": False,
                "ar_biasa_menit": "0",
                "ar_biasa_detik": "0",
                "ar_biasa_template": "Done.",
                "sql_port": "3306",
                "sql_button_aktif": True,
                "reg3_password": "",
                "timeout_ekstrak_detik": 15,
                "antre_per_ip": False,
                "urut_umur_terkecil": False,
                "max_pages_open": 15,
                "polling_preset": "seimbang",
                "link_auto_failover": True,
                "link_blacklist_fail_threshold": 2,
                "link_blacklist_ttl": 150,
                "auto_release_open_aktif": True,
                "auto_release_scans": 3,
                "auto_release_detik": 4.5,
                "disabled_nodes": [],
                "smart_assistant_path": "",
                "ui_theme": "dark",
                "animasi_kartu_aktif": True,
                "mode_notepad_aktif": False,
                "stealth_custom_text": ""
            }
            self.config_data = default_config
            self.save_config()
            return

        with CONFIG_LOCK:
            try:
                with open(CONFIG_FILE, 'r', encoding='utf-8-sig') as f:
                    loaded = json.load(f)
                if not isinstance(loaded, dict):
                    raise ValueError("Format config.json bukan object JSON.")
                self.config_data = loaded
                perlu_simpan_migrasi = security_store.unprotect_config_secrets(self.config_data)
                if self._normalisasi_semua_tab_config() or perlu_simpan_migrasi:
                    self.save_config()
            except Exception as exc_cfg:
                self.catat_error_log("LOAD_CONFIG", f"config.json gagal dibaca ({exc_cfg}), mencoba pulihkan dari backup.")
                recovered = None
                if os.path.isfile(CONFIG_BACKUP_FILE):
                    try:
                        with open(CONFIG_BACKUP_FILE, 'r', encoding='utf-8-sig') as f_bak:
                            cand_bak = json.load(f_bak)
                        if isinstance(cand_bak, dict):
                            recovered = cand_bak
                    except Exception as exc_bak:
                        self.catat_error_log("LOAD_CONFIG_BAK", exc_bak)
                if recovered is not None:
                    self.config_data = recovered
                    security_store.unprotect_config_secrets(self.config_data)
                    self._normalisasi_semua_tab_config()
                    self.save_config()
                else:
                    self.config_data = {
                        "tab1": "http://172.24.16.110:8080/coweb1/complaint/info_complaint_inbound.xhtml?destination=0&status=1",
                        "auto_skip_detik": 180,
                        "disabled_nodes": [],
                        "smart_assistant_path": "",
                    }
                    self.save_config()

    def load_log_bot(self):
        if not os.path.exists(LOG_BOT_FILE):
            with open(LOG_BOT_FILE, 'w') as f:
                json.dump([], f, indent=4)
        try:
            with open(LOG_BOT_FILE, 'r') as f:
                self.log_bot_data = json.load(f)
        except Exception:
            self.log_bot_data = []

    def simpan_log_bot(self, data_baru):
        # Masukkan data baru di urutan paling atas
        self.log_bot_data.insert(0, data_baru)
        
        # Batasi maksimal 200 log agar file JSON tidak bengkak dan aplikasi tidak lag
        if len(self.log_bot_data) > 200:
            self.log_bot_data = self.log_bot_data[:200]
            
        try:
            with open(LOG_BOT_FILE, 'w') as f:
                json.dump(self.log_bot_data, f, indent=4)
        except Exception as e:
            self.catat_error_log("SIMPAN_LOG_BOT", e)
            
        # Update angka di tab kanan jika sedang aktif
        self.update_count_kanan()

    def cek_keyword_bot(self, teks, keywords_string, min_match=1, negative_string=""):
        if not keywords_string or not teks: return False
        teks_lower = teks.lower()
        
        if negative_string:
            negatives = [n.strip().lower() for n in negative_string.split(',') if n.strip()]
            for n in negatives:
                pola_regex = r'\b' + re.escape(n) + r'\b'
                if re.search(pola_regex, teks_lower):
                    return False 
                    
        keywords = [k.strip().lower() for k in keywords_string.split(',') if k.strip()]
        match_count = 0
        
        for k in keywords:
            pola_regex = r'\b' + re.escape(k) + r'\b'
            if re.search(pola_regex, teks_lower): 
                match_count += 1
        
        target_match = min(min_match, len(keywords))
        return match_count >= target_match

    def _pilih_pemicu_bot(self, is_vip, is_prodmast, is_target, is_custom, custom_name, custom_data):
        """Pilih kategori pemicu Bot Mata Elang secara eksplisit (trigger_source) agar nama Target Kustom tidak bentrok dengan kategori bawaan."""
        kandidat = []
        if is_vip:
            ar_on = bool(self.config_data.get("ar_vip_aktif", False)) and bool(str(self.config_data.get("ar_vip_template", "") or "").strip())
            kandidat.append((0 if ar_on else 1, 0, "VIP", "vip", {}))
        if is_custom and isinstance(custom_data, dict):
            ar_on = bool(custom_data.get("ar_aktif", False)) and bool(str(custom_data.get("template", "") or "").strip())
            lbl_c = str(custom_name or custom_data.get("nama") or "KUSTOM_BOT").strip().upper() or "KUSTOM_BOT"
            kandidat.append((0 if ar_on else 1, 1, lbl_c, "custom", dict(custom_data)))
        if is_prodmast:
            ar_on = bool(self.config_data.get("ar_prodmast_aktif", False)) and bool(str(self.config_data.get("ar_prodmast_template", "") or "").strip())
            kandidat.append((0 if ar_on else 1, 2, "PRODMAST", "prodmast", {}))
        if is_target:
            ar_on = bool(self.config_data.get("ar_biasa_aktif", False)) and bool(str(self.config_data.get("ar_biasa_template", "") or "").strip())
            kandidat.append((0 if ar_on else 1, 3, "TARGET", "target", {}))

        if not kandidat:
            return None, None, {}
        kandidat.sort(key=lambda x: (x[0], x[1]))
        _, _, tipe_bot, trigger_source, c_data = kandidat[0]
        return tipe_bot, trigger_source, c_data

    def cek_toko_g(self, kode_toko, lokasi):
        kode_clean = str(kode_toko or "").strip()
        if kode_clean and kode_clean != "-":
            teks = kode_clean
        else:
            teks = str(lokasi or "").strip()
        if not teks or teks == "-":
            return False
        kode = teks.split('-')[0].strip().upper()
        return kode.startswith('G')

    def _ekstrak_lokasi_relasi_asal_dari_soup(self, soup, html_detail):
        """Ekstrak nilai 'Lokasi Asal' di panel 'Asal Relasi Komplain' (dukung layout bertumpuk 2-baris maupun sejajar 2-kolom)."""
        def bersihkan_nilai(val):
            s = re.sub(r"\s+", " ", str(val or "").strip())
            if not s or s in ("-", "--", "—", ":") or s.lower() in ("lokasi asal", "none", "null"):
                return ""
            return s

        if "lokasi asal" not in (html_detail or "").lower():
            return ""

        for tag in soup.find_all(["td", "th", "label", "span", "div"]):
            t_norm = re.sub(r"\s+", " ", tag.get_text(" ", strip=True)).strip().rstrip(":").lower()
            if t_norm != "lokasi asal":
                continue

            parent_tr = tag.find_parent("tr")
            if parent_tr:
                cells = parent_tr.find_all(["td", "th"], recursive=False) or parent_tr.find_all(["td", "th"])
                # Cek apakah nilai ada di kolom kanan dalam <tr> yang sama
                if len(cells) >= 2:
                    for c_td in cells[1:]:
                        kandidat = bersihkan_nilai(c_td.get_text(" ", strip=True))
                        if kandidat:
                            return kandidat
                # Cek baris <tr> tepat di bawahnya (layout panelGrid PrimeFaces pada detail_complaint.xhtml)
                next_tr = parent_tr.find_next_sibling("tr")
                if next_tr:
                    kandidat = bersihkan_nilai(next_tr.get_text(" ", strip=True))
                    if kandidat and not any(k in kandidat.lower() for k in ("no. komplain", "bagian asal", "asal relasi")):
                        return kandidat

            # Fallback sibling langsung bila tidak memakai <table>
            nxt = tag.find_next_sibling(["div", "span", "p", "td"])
            if nxt:
                kandidat = bersihkan_nilai(nxt.get_text(" ", strip=True))
                if kandidat:
                    return kandidat

        # Fallback regex berbasis teks bersih halaman
        try:
            teks_all = soup.get_text(separator="||")
            m_lok = re.search(r"Lokasi\s*Asal\|+(.*?)(\|+|$)", teks_all, re.IGNORECASE)
            if m_lok:
                kandidat = bersihkan_nilai(m_lok.group(1))
                if kandidat and not any(k in kandidat.lower() for k in ("deskripsi", "aktifitas", "no. komplain", "bagian asal")):
                    return kandidat
        except Exception:
            pass
        return ""

    def _parse_lokasi_relasi_asal(self, lokasi_relasi_asal, kode_cabang):
        """Pecah 'TFHI - SULTAN AGUNG KEDATON 046' menjadi (cabang_relasi, kode_toko_target, nama_toko_asal, prefix_lokasi)."""
        lok_clean = re.sub(r"\s+", " ", str(lokasi_relasi_asal or "").strip())
        cab_clean = str(kode_cabang or "").strip().upper()
        if not lok_clean or lok_clean in ("-", "--", "—"):
            return "", cab_clean, "", ""

        if "-" in lok_clean:
            parts = [p.strip() for p in lok_clean.split("-", 1)]
            kode_asal = parts[0].split()[0].strip().upper() if parts[0] else ""
            nama_asal = parts[1].strip() if len(parts) > 1 else ""
        else:
            toks = lok_clean.split(None, 1)
            kode_asal = toks[0].strip().upper() if toks else ""
            nama_asal = toks[1].strip() if len(toks) > 1 else ""

        if not kode_asal or kode_asal in ("-", "--"):
            return "", cab_clean, "", ""

        cabang_relasi = cab_clean if (cab_clean and cab_clean != kode_asal) else cab_clean
        prefix_lokasi = f"[{cabang_relasi}] →" if cabang_relasi else ""
        return cabang_relasi, kode_asal, nama_asal, prefix_lokasi

    def _tulis_config_ke_disk(self, payload_json):
        with CONFIG_LOCK:
            tmp_cfg = CONFIG_FILE + ".tmp"
            try:
                if os.path.isfile(CONFIG_FILE) and os.path.getsize(CONFIG_FILE) > 2:
                    shutil.copy2(CONFIG_FILE, CONFIG_BACKUP_FILE)
            except Exception as exc_bak:
                self.catat_error_log("SAVE_CONFIG_BAK", exc_bak)
            with open(tmp_cfg, 'w', encoding='utf-8') as f:
                f.write(payload_json)
                f.flush()
                try:
                    os.fsync(f.fileno())
                except Exception:
                    pass
            os.replace(tmp_cfg, CONFIG_FILE)

    def save_config(self, sync=False):
        with CONFIG_LOCK:
            safe_cfg = security_store.protect_config_secrets(self.config_data)
            payload_json = json.dumps(safe_cfg, indent=4, ensure_ascii=False)
        if sync:
            self._tulis_config_ke_disk(payload_json)
        else:
            threading.Thread(target=self._tulis_config_ke_disk, args=(payload_json,), daemon=True).start()

    def extract_viewstate(self, html_content):
        if not html_content: return ""
        
        m_input = re.search(r'name="javax\.faces\.ViewState"[^>]*value="([^"]+)"', html_content)
        if m_input: return m_input.group(1)
        
        m_cdata = re.search(r'id="[^"]*javax\.faces\.ViewState[^"]*"><!\[CDATA\[(.*?)\]\]>', html_content)
        if m_cdata: return m_cdata.group(1)
        
        if 'id="j_id1:javax.faces.ViewState:0"><![CDATA[' in html_content:
            try:
                return html_content.split('id="j_id1:javax.faces.ViewState:0"><![CDATA[')[1].split(']]>')[0]
            except Exception:
                pass
                
        return ""

    def ekstrak_konfigurasi_pf_ajax(self, soup, onclick_attr):
        teks_sumber = onclick_attr or ""
        fn_match = re.search(r'function\(event\)\{\s*(process\w+)\(\)', teks_sumber)
        if not fn_match: fn_match = re.search(r'(process\w+)\(\)', teks_sumber)

        if fn_match:
            nama_fungsi = fn_match.group(1)
            script_tag = soup.find('script', string=re.compile(re.escape(nama_fungsi) + r'\s*=\s*function'))
            if script_tag and script_tag.string:
                match_fungsi = re.search(re.escape(nama_fungsi) + r'\s*=\s*function\s*\([^)]*\)\s*\{(.*?)\};', script_tag.string, re.DOTALL)
                if match_fungsi: teks_sumber = match_fungsi.group(1)
                else: teks_sumber = script_tag.string

        s_match = re.search(r'\bs\s*:\s*["\']([^"\']+)["\']', teks_sumber)
        f_match = re.search(r'\bf\s*:\s*["\']([^"\']+)["\']', teks_sumber)
        p_match = re.search(r'\bp\s*:\s*["\']([^"\']+)["\']', teks_sumber)
        u_match = re.search(r'\bu\s*:\s*["\']([^"\']+)["\']', teks_sumber)

        pf_params = {}
        pa_match = re.search(r'\bpa\s*:\s*\[(.*?)\]', teks_sumber, re.DOTALL)
        if pa_match:
            for k_p, v_p in re.findall(
                r'name\s*:\s*["\']([^"\']+)["\']\s*,\s*value\s*:\s*["\']([^"\']*)["\']',
                pa_match.group(1),
                re.DOTALL
            ):
                pf_params[k_p] = v_p

        return {
            'source': s_match.group(1) if s_match else None,
            'form': f_match.group(1) if f_match else None,
            'execute': p_match.group(1) if p_match else None,
            'render': u_match.group(1) if u_match else None,
            'params': pf_params,
        }

    def ekstrak_field_tambahan_form(self, soup, form_id):
        extra = {}
        form_tag = soup.find('form', {'id': form_id}) or soup.find('form')
        if not form_tag: return extra

        for tag in form_tag.find_all(['input', 'textarea', 'select']):
            name = tag.get('name')
            if not name: continue
            if tag.name == 'input':
                tipe = (tag.get('type') or 'text').lower()
                if tipe in ('submit', 'button', 'file', 'image', 'reset'): continue
                if tipe in ('checkbox', 'radio'):
                    if tag.has_attr('checked'): extra[name] = tag.get('value', 'on')
                    continue
                extra[name] = tag.get('value', '')
            elif tag.name == 'textarea':
                extra[name] = tag.get_text()
            elif tag.name == 'select':
                opsi_terpilih = tag.find('option', selected=True)
                if opsi_terpilih: extra[name] = opsi_terpilih.get('value', opsi_terpilih.get_text())
        return extra

    def cari_dialog_yang_tampil(self, response_text):
        m = re.search(r"PF\('(\w+)'\)\.show\(\)", response_text)
        return m.group(1) if m else None

    def ambil_pesan_dialog(self, soup, dialog_id):
        if not dialog_id: return None
        div = soup.find('div', id=dialog_id)
        if not div: return None
        konten = div.find('div', class_='ui-dialog-content')
        if not konten: return None
        td_pertama = konten.find('td')
        return td_pertama.get_text(strip=True) if td_pertama else None

    def _ambil_profil_login(self):
        """Kembalikan list profil login tersimpan: [{'id': 'dwi', 'nik': '2015...', 'pass': '...'}]."""
        raw_p = self.config_data.get("saved_login_profiles", [])
        hasil = []
        seen = set()
        if isinstance(raw_p, list):
            for item in raw_p:
                if not isinstance(item, dict):
                    continue
                pid = str(item.get("id") or "").strip()
                pnik = str(item.get("nik") or "").strip()
                ppass = str(item.get("pass") or "")
                if not pid and pnik:
                    pid = pnik
                if pid and pnik and pid.lower() not in seen:
                    seen.add(pid.lower())
                    hasil.append({"id": pid, "nik": pnik, "pass": ppass})

        # Migrasi otomatis dari format lama saved_login_ids (jika ada)
        raw_old = self.config_data.get("saved_login_ids", [])
        if isinstance(raw_old, list):
            for old_id in raw_old:
                val = str(old_id or "").strip()
                if val and val.lower() not in seen:
                    seen.add(val.lower())
                    hasil.append({"id": val, "nik": val, "pass": ""})
        return hasil

    def _cari_profil_login(self, teks_input):
        """Cari profil HANYA berdasarkan ID singkat rahasia (case-insensitive) agar NIK tidak bisa auto-isi password."""
        key = str(teks_input or "").strip().lower()
        if not key:
            return None
        for prof in self._ambil_profil_login():
            if prof["id"].lower() == key:
                return prof
        return None

    def _kumpulkan_server_login_terdaftar(self):
        """Kumpulkan daftar unik (base_url, app_name, label_host) dari seluruh tab link yang terdaftar di config.json."""
        tab_keys = []
        for k in self.config_data.keys():
            if k.startswith("tab") and k[3:].isdigit():
                tab_keys.append((int(k[3:]), k))
        tab_keys.sort(key=lambda x: x[0])

        daftar = []
        seen = set()
        for _idx, k in tab_keys:
            url_val = str(self.config_data.get(k, "") or "").strip()
            if not url_val:
                continue
            base_u, app_n = self._parse_server_dari_url(url_val)
            if not base_u or not app_n:
                continue
            sig = (base_u.lower(), app_n.lower())
            if sig not in seen:
                seen.add(sig)
                host_lbl = urlparse(base_u).netloc or base_u
                daftar.append((base_u, app_n, f"{host_lbl}/{app_n}"))

        # Urutkan: WHITELIST paling depan, NORMAL tengah, BLACKLIST aktif paling belakang
        lh = getattr(self, "_link_health", None) or {}
        now_ts = time.time()
        def _prio_srv(item):
            rec = lh.get((item[0].lower(), item[1].lower()))
            if not rec:
                return (1, 99.0)
            st = rec.get("status", "NORMAL")
            if st == "WHITELIST":
                return (0, float(rec.get("last_latency", 5.0)))
            if st == "BLACKLIST" and float(rec.get("blacklist_until") or 0.0) > now_ts:
                return (2, 99.0)
            return (1, float(rec.get("last_latency", 5.0)))
        daftar.sort(key=_prio_srv)
        return daftar

    def tampilkan_jendela_login(self):
        self.login_window = ctk.CTkToplevel(self)
        self.login_window.title("Autentikasi Helpdesk")
        window_width, window_height = 420, 505
        self.login_window.resizable(False, False)

        screen_width = self.login_window.winfo_screenwidth()
        screen_height = self.login_window.winfo_screenheight()
        x_cordinate = int((screen_width / 2) - (window_width / 2))
        y_cordinate = int((screen_height / 2) - (window_height / 2))
        self.login_window.geometry(f"{window_width}x{window_height}+{x_cordinate}+{y_cordinate}")

        self.login_window.protocol("WM_DELETE_WINDOW", self._eksekusi_keluar_aplikasi)
        self.after(60, self._perbarui_info_hwnd_single_instance)
        self.login_window.attributes("-topmost", True)

        frame_login = ctk.CTkFrame(self.login_window, corner_radius=15)
        frame_login.pack(expand=True, fill="both", padx=30, pady=34)

        ctk.CTkLabel(frame_login, text="👋 Otorisasi Akses", font=ctk.CTkFont(size=22, weight="bold")).pack(pady=(22, 4))
        ctk.CTkLabel(frame_login, text="Sistem Monitoring Komplain V2", font=ctk.CTkFont(size=12), text_color="gray").pack(pady=(0, 22))

        def set_info_login(teks, warna="#a6adc8"):
            if hasattr(self, "lbl_status_login") and self.lbl_status_login.winfo_exists():
                self.lbl_status_login.configure(text=teks, text_color=warna)

        def set_ent_user(val):
            self.ent_user.delete(0, "end")
            if val:
                self.ent_user.insert(0, str(val))

        def terapkan_profil_ke_form(prof):
            if not isinstance(prof, dict):
                return False
            set_ent_user(prof["nik"])
            self.ent_pass.delete(0, "end")
            if prof.get("pass"):
                self.ent_pass.insert(0, prof["pass"])
            set_info_login(f"✓ NIK {prof['nik']} & password terisi otomatis", self.COLOR_SUCCESS)
            return True

        # --- BARIS ID / NIK ESS (TANPA DROPDOWN) + TOMBOL TAMBAH & HAPUS ID ---
        frame_user_container = ctk.CTkFrame(frame_login, fg_color="transparent", width=296, height=40)
        frame_user_container.pack(pady=(0, 14))
        frame_user_container.pack_propagate(False)

        self.ent_user = ctk.CTkEntry(
            frame_user_container,
            placeholder_text="ID Singkat / NIK ESS",
            width=216,
            height=40,
            font=ctk.CTkFont(size=13)
        )
        self.ent_user.pack(side="left", padx=(0, 4))

        def buka_tambah_id():
            dlg = ctk.CTkToplevel(self.login_window)
            dlg.title("Tambah ID Login")
            dw, dh = 340, 290
            self.login_window.update_idletasks()
            dx = self.login_window.winfo_x() + (window_width // 2) - (dw // 2)
            dy = self.login_window.winfo_y() + (window_height // 2) - (dh // 2)
            dlg.geometry(f"{dw}x{dh}+{dx}+{dy}")
            dlg.resizable(False, False)
            dlg.attributes("-topmost", True)
            dlg.grab_set()

            ctk.CTkLabel(dlg, text="➕ Tambah ID Login (Auto-Isi)", font=ctk.CTkFont(size=14, weight="bold"), text_color=self.COLOR_ACCENT).pack(pady=(14, 10))

            ctk.CTkLabel(dlg, text="ID Singkat / Kode Rahasia:", font=ctk.CTkFont(size=11, weight="bold"), anchor="w").pack(fill="x", padx=28)
            ent_alias = ctk.CTkEntry(dlg, placeholder_text="Contoh: dwi", width=284, height=34, font=ctk.CTkFont(size=12))
            ent_alias.pack(pady=(2, 8))

            ctk.CTkLabel(dlg, text="NIK ESS:", font=ctk.CTkFont(size=11, weight="bold"), anchor="w").pack(fill="x", padx=28)
            ent_nik_baru = ctk.CTkEntry(dlg, placeholder_text="Contoh: 2015205103", width=284, height=34, font=ctk.CTkFont(size=12))
            nik_awal = self.ent_user.get().strip()
            if nik_awal and nik_awal.isdigit():
                ent_nik_baru.insert(0, nik_awal)
            ent_nik_baru.pack(pady=(2, 8))

            ctk.CTkLabel(dlg, text="Password ESS:", font=ctk.CTkFont(size=11, weight="bold"), anchor="w").pack(fill="x", padx=28)
            row_pw_d = ctk.CTkFrame(dlg, fg_color="transparent", width=284, height=34)
            row_pw_d.pack(pady=(2, 14))
            row_pw_d.pack_propagate(False)

            ent_pw_baru = ctk.CTkEntry(row_pw_d, placeholder_text="Password...", show="•", width=242, height=34, font=ctk.CTkFont(size=12))
            pw_awal = self.ent_pass.get()
            if pw_awal:
                ent_pw_baru.insert(0, pw_awal)
            ent_pw_baru.pack(side="left", padx=(0, 4))

            st_pw = {"show": False}
            def toggle_pw_dlg():
                st_pw["show"] = not st_pw["show"]
                ent_pw_baru.configure(show="" if st_pw["show"] else "•")
                btn_eye_d.configure(text="🙈" if st_pw["show"] else "👁")

            btn_eye_d = ctk.CTkButton(row_pw_d, text="👁", width=38, height=34, fg_color="#2e3440", hover_color="#434c5e", command=toggle_pw_dlg)
            btn_eye_d.pack(side="left")

            ent_alias.focus()

            def ok_simpan_profil(_e=None):
                alias_v = ent_alias.get().strip()
                nik_v = ent_nik_baru.get().strip()
                pw_v = ent_pw_baru.get()
                if not alias_v:
                    messagebox.showwarning("Peringatan", "ID Singkat tidak boleh kosong!", parent=dlg)
                    return
                if not nik_v:
                    messagebox.showwarning("Peringatan", "NIK ESS tidak boleh kosong!", parent=dlg)
                    return

                profs = [p for p in self._ambil_profil_login() if p["id"].lower() != alias_v.lower()]
                baru = {"id": alias_v, "nik": nik_v, "pass": pw_v}
                profs.append(baru)
                self.config_data["saved_login_profiles"] = profs
                self.config_data.pop("saved_login_ids", None)
                self.config_data.pop("last_login_id", None)
                self.save_config()

                terapkan_profil_ke_form(baru)
                dlg.destroy()

            ent_pw_baru.bind("<Return>", ok_simpan_profil)
            row_d = ctk.CTkFrame(dlg, fg_color="transparent")
            row_d.pack(fill="x", padx=28)
            ctk.CTkButton(row_d, text="BATAL", width=95, height=34, fg_color="#313244", hover_color="#45475a", command=dlg.destroy).pack(side="left")
            ctk.CTkButton(row_d, text="💾 SIMPAN ID", width=175, height=34, fg_color=self.COLOR_SUCCESS, text_color="black", hover_color="#8be9fd", font=ctk.CTkFont(weight="bold"), command=ok_simpan_profil).pack(side="right")

        def hapus_id_terpilih():
            isi_skrg = self.ent_user.get().strip()
            prof = self._cari_profil_login(isi_skrg)
            if not prof:
                set_info_login("Ketik ID singkat yang ingin dihapus di kolom ID", self.COLOR_WARNING)
                return
            profs = [p for p in self._ambil_profil_login() if p["id"].lower() != prof["id"].lower()]
            self.config_data["saved_login_profiles"] = profs
            self.config_data.pop("saved_login_ids", None)
            self.config_data.pop("last_login_id", None)
            self.save_config()
            set_ent_user("")
            self.ent_pass.delete(0, "end")
            set_info_login(f"🗑 ID '{prof['id']}' dihapus dari daftar", self.COLOR_WARNING)

        ctk.CTkButton(
            frame_user_container, text="➕", width=36, height=40,
            fg_color="#244034", hover_color="#2f5746", text_color=self.COLOR_SUCCESS,
            font=ctk.CTkFont(size=14, weight="bold"), corner_radius=6,
            command=buka_tambah_id
        ).pack(side="left", padx=(0, 4))

        ctk.CTkButton(
            frame_user_container, text="🗑", width=36, height=40,
            fg_color="#451e28", hover_color="#5c2635", text_color=self.COLOR_DANGER,
            font=ctk.CTkFont(size=13, weight="bold"), corner_radius=6,
            command=hapus_id_terpilih
        ).pack(side="left")

        # --- BARIS PASSWORD ---
        frame_pass_container = ctk.CTkFrame(frame_login, fg_color="transparent", width=296, height=40)
        frame_pass_container.pack(pady=(0, 22))
        frame_pass_container.pack_propagate(False)

        self.ent_pass = ctk.CTkEntry(frame_pass_container, placeholder_text="KATA SANDI", show="•", width=251, height=40, font=ctk.CTkFont(size=13))
        self.ent_pass.pack(side="left", padx=(0, 5))

        self.pass_visible = False
        def toggle_lihat_password():
            self.pass_visible = not self.pass_visible
            if self.pass_visible:
                self.ent_pass.configure(show="")
                btn_eye.configure(text="🙈", fg_color="#3b4252")
            else:
                self.ent_pass.configure(show="•")
                btn_eye.configure(text="👁", fg_color="#2e3440")

        btn_eye = ctk.CTkButton(frame_pass_container, text="👁", width=40, height=40, fg_color="#2e3440", hover_color="#434c5e", font=ctk.CTkFont(size=14), corner_radius=6, command=toggle_lihat_password)
        btn_eye.pack(side="left")

        self.btn_login = ctk.CTkButton(frame_login, text="MULAI ENGINE", font=ctk.CTkFont(size=13, weight="bold"), height=45, width=296, command=self.proses_login)
        self.btn_login.pack(pady=(0, 12))

        self.lbl_status_login = ctk.CTkLabel(
            frame_login,
            text="Ketik ID singkat lalu tekan Enter untuk langsung masuk otomatis.",
            font=ctk.CTkFont(size=10),
            text_color="#a6adc8",
            wraplength=296,
            justify="center"
        )
        self.lbl_status_login.pack(pady=(0, 10))

        def on_enter_user(_e=None):
            isi_u = self.ent_user.get().strip()
            prof = self._cari_profil_login(isi_u)
            if prof:
                terapkan_profil_ke_form(prof)
                if prof.get("pass"):
                    self.proses_login()
                else:
                    self.ent_pass.focus()
                return
            if self.ent_pass.get():
                self.proses_login()
            else:
                self.ent_pass.focus()

        self.ent_user.bind("<Return>", on_enter_user)
        self.ent_user.bind("<KP_Enter>", on_enter_user)
        self.ent_pass.bind("<Return>", lambda e: self.proses_login())
        self.ent_pass.bind("<KP_Enter>", lambda e: self.proses_login())
        self.ent_user.focus()

    def proses_login(self):
        if hasattr(self, "btn_login") and self.btn_login.winfo_exists():
            if str(self.btn_login.cget("state")) == "disabled":
                return
        isi_u = self.ent_user.get().strip()
        isi_p = self.ent_pass.get()

        # Jika user mengetik ID singkat lalu langsung klik MULAI ENGINE -> selesaikan otomatis ke NIK & Password tersimpan
        prof = self._cari_profil_login(isi_u)
        if prof:
            isi_u = prof["nik"]
            self.ent_user.delete(0, "end")
            self.ent_user.insert(0, isi_u)
            if not isi_p and prof.get("pass"):
                isi_p = prof["pass"]
                self.ent_pass.delete(0, "end")
                self.ent_pass.insert(0, isi_p)

        self.kredensial["user"] = isi_u
        self.kredensial["pass"] = isi_p
        if not self.kredensial["user"] or not self.kredensial["pass"]:
            messagebox.showwarning("Peringatan", "NIK dan Password tidak boleh kosong!", parent=self.login_window)
            return

        self.btn_login.configure(text="MEMVERIFIKASI...", state="disabled")
        if hasattr(self, "lbl_status_login") and self.lbl_status_login.winfo_exists():
            self.lbl_status_login.configure(text="🌐 Menghubungi server komplain...", text_color=self.COLOR_ACCENT)
        threading.Thread(target=self._verifikasi_login_thread, daemon=True).start()

    def _lakukan_login_http(self, session_target, base_url, app_name, timeout_override=None):
        t_login = timeout_override if timeout_override is not None else self.get_http_timeout(min_read_sec=15)
        url_login = f"{base_url}/{app_name}/login_new.xhtml"
        res_get = session_target.get(url_login, timeout=t_login)
        vs = self.extract_viewstate(res_get.text)

        soup_login = BeautifulSoup(res_get.text, 'lxml')
        btn_login_name = 'loginForm:j_idt54'
        for btn in soup_login.find_all('button', {'type': 'submit'}):
            if btn.get('name'):
                btn_login_name = btn.get('name')
                break

        payload_login = {
            'loginForm': 'loginForm',
            'loginForm:nik': self.kredensial["user"],
            'loginForm:password': self.kredensial["pass"],
            'javax.faces.ViewState': vs,
            btn_login_name: btn_login_name
        }
        return session_target.post(url_login, data=payload_login, timeout=t_login)

    def _verifikasi_login_thread(self):
        daftar_server = self._kumpulkan_server_login_terdaftar()
        if not daftar_server:
            self.after(0, lambda: self._login_gagal("URL belum disetting di pengaturan!"))
            return

        total_srv = len(daftar_server)
        timeout_per_srv = (4, 8) if total_srv > 1 else self.get_http_timeout(min_read_sec=15)
        err_terakhir = ""

        def upd_status_ui(teks, warna=None, btn_txt=None):
            def _u():
                if hasattr(self, "lbl_status_login") and self.lbl_status_login.winfo_exists():
                    self.lbl_status_login.configure(text=teks, text_color=warna or self.COLOR_ACCENT)
                if btn_txt and hasattr(self, "btn_login") and self.btn_login.winfo_exists():
                    self.btn_login.configure(text=btn_txt)
            self.after(0, _u)

        for idx, (base_url, app_name, host_lbl) in enumerate(daftar_server, start=1):
            if idx == 1:
                upd_status_ui(f"🌐 Verifikasi ke {host_lbl} ({idx}/{total_srv})...", self.COLOR_ACCENT, f"VERIFIKASI ({idx}/{total_srv})...")
            else:
                upd_status_ui(f"⏳ Server sebelumnya lambat — pindah ke {host_lbl} ({idx}/{total_srv})...", self.COLOR_WARNING, f"SERVER {idx}/{total_srv}...")

            try:
                sesi_test = requests.Session()
                res_post = self._lakukan_login_http(sesi_test, base_url, app_name, timeout_override=timeout_per_srv)

                if res_post.status_code != 200:
                    err_terakhir = f"{host_lbl}: HTTP {res_post.status_code}"
                    continue

                # Jika kredensial salah / akun terblokir -> LANGSUNG STOP (jangan coba server lain agar tidak memakan jatah percobaan)
                if "login" in res_post.url.lower() or "tidak sesuai" in res_post.text.lower():
                    pesan_error = "Password Salah!\nSisa percobaan Anda aman, baru terpakai 1x."
                    if "menunggu" in res_post.text.lower():
                        pesan_error = "Akun sudah terblokir. Silakan tunggu 15 menit sesuai peringatan server."
                    self.after(0, lambda p=pesan_error: self._login_gagal(p))
                    return

                nama_user = "PENGGUNA"
                match_nama = re.search(r'User\s*:\s*[A-Za-z0-9]+\s*-\s*([^-]+?)\s*-', res_post.text)
                if match_nama:
                    nama_user = match_nama.group(1).strip()
                else:
                    nama_user = self.kredensial["user"]

                self.after(0, lambda n=nama_user: self._login_sukses(n))
                return

            except Exception as e:
                err_terakhir = f"{host_lbl}: {e}"
                continue

        self.after(0, lambda msg=err_terakhir, tot=total_srv: self._login_gagal(
            f"Seluruh {tot} link server komplain terdaftar lambat / gagal dihubungi.\nTerakhir: {msg}"
        ))

    def _login_gagal(self, pesan):
        if hasattr(self, "lbl_status_login") and self.lbl_status_login.winfo_exists():
            self.lbl_status_login.configure(text="❌ Verifikasi gagal — coba lagi.", text_color=self.COLOR_DANGER)
        messagebox.showerror("Login Gagal", pesan, parent=self.login_window)
        self.btn_login.configure(text="MULAI ENGINE", state="normal")

    def _login_sukses(self, nama):
        self.nama_user = nama
        self.login_window.destroy()
        self.deiconify()
        self.after(50, self._perbarui_info_hwnd_single_instance)
        
        self.splash_frame = ctk.CTkFrame(self, fg_color=self.BG_MAIN, corner_radius=0)
        self.splash_frame.pack(fill="both", expand=True)
        
        inner_frame = ctk.CTkFrame(self.splash_frame, fg_color="transparent")
        inner_frame.place(relx=0.5, rely=0.5, anchor="center")
        
        ctk.CTkLabel(inner_frame, text="WELCOME", font=ctk.CTkFont(size=55, weight="bold"), text_color=self.COLOR_ACCENT).pack(pady=(0, 10))
        ctk.CTkLabel(inner_frame, text=nama.upper(), font=ctk.CTkFont(size=35, weight="bold"), text_color="white").pack(pady=(0, 30))
        
        self.lbl_status_driver = ctk.CTkLabel(inner_frame, text="Inisialisasi sistem...", font=ctk.CTkFont(size=13, weight="bold"), text_color="gray")
        self.lbl_status_driver.pack(pady=(10, 5))
        
        self.progress_driver = ctk.CTkProgressBar(inner_frame, width=350, height=12, progress_color=self.COLOR_WARNING)
        self.progress_driver.pack(pady=(0, 5))
        self.progress_driver.set(0)

        self.lbl_persen = ctk.CTkLabel(inner_frame, text="0%", font=ctk.CTkFont(size=12), text_color="white")
        self.lbl_persen.pack()
        
        threading.Thread(target=self._proses_cek_driver, daemon=True).start()

    def _update_progress_ui(self, value, text, persen_teks, tipe="warning"):
        if hasattr(self, 'progress_driver') and self.progress_driver.winfo_exists():
            self.progress_driver.set(value)
            self.lbl_status_driver.configure(text=text)
            self.lbl_persen.configure(text=persen_teks)
            
            warna = self.COLOR_WARNING
            if tipe == "success": warna = self.COLOR_SUCCESS
            elif tipe == "error": warna = self.COLOR_DANGER
            elif tipe == "info": warna = self.COLOR_ACCENT
                
            self.lbl_status_driver.configure(text_color=warna)
            self.progress_driver.configure(progress_color=warna)

    def _proses_cek_driver(self):
        try:
            self.after(0, lambda: self._update_progress_ui(0.4, "⚙️ Memuat konfigurasi & modul...", "40%", "info"))
            time.sleep(0.35)
            self.after(0, lambda: self._update_progress_ui(1.0, "✅ Sistem siap digunakan!", "100%", "success"))
            time.sleep(0.45)
            self.after(0, self._mulai_sistem)
        except Exception as e:
            err_msg = str(e)
            self.after(0, lambda msg=err_msg: self._update_progress_ui(0, f"❌ Gagal memuat sistem: {msg}", "ERROR", "error"))
            time.sleep(1.5)
            self.after(0, self._mulai_sistem)

    def _mulai_sistem(self):
        if hasattr(self, 'splash_frame') and self.splash_frame.winfo_exists():
            self.splash_frame.destroy()

        # Muat riwayat HIS, RES & draft solusi (termasuk eks-Pending) khusus NIK yang login
        self._load_history_hari_ini()
        self._load_draft_solusi_user()
        self.buat_antarmuka()
        # Default langsung masuk Mode Ringkas begitu login berhasil
        self.set_mode_ringkas(True)
        self.after(60, self._aktifkan_frameless_window)
        self.mulai_semua_worker()

    def proses_logout(self):
        self._tampilkan_pengingat_backup_keluar(mode="logout")

    def mulai_semua_worker(self):
        self.sistem_berjalan = True
        self.sistem_pause = False
        
        # Cari node tertinggi dari config.json
        max_node = 20
        for k in self.config_data.keys():
            if k.startswith('tab') and self.config_data[k]:
                try: max_node = max(max_node, int(k.replace('tab', '')))
                except Exception: pass
        
        # Menghidupkan Node 1-9, 11-20, DAN seluruh Node Dinamis (>20) yang berstatus ON
        disabled_nodes = self.get_disabled_nodes()
        for i in [n for n in range(1, max_node + 1) if n != 10]:
            if i in disabled_nodes:
                self.worker_paused[i] = True
                self.worker_state[i] = "disabled"
                self.hasil_worker[i] = {"standby": "⏸ Node dinonaktifkan (OFF)."}
                continue
            self.worker_paused[i] = False
            url = self.config_data.get(f"tab{i}", "")
            if url:
                url_open = self._normalisasi_url_open_inbound(url)
                t = threading.Thread(target=self.tugas_worker_tap, args=(i, url_open), daemon=True)
                t.start()
            else:
                self.hasil_worker[i] = {"error": "URL Belum Disetting"}
                self.worker_state[i] = "orange"
                
        # Menghidupkan Node 10 (INPROGRESS & REOPEN) dan Radar Otomatis RESOLVED secara terpisah
        url_ref = self.config_data.get("tab10", self.config_data.get("tab1", ""))
        if url_ref:
            t_radar = threading.Thread(target=self._tugas_node_10_master_radar, args=(url_ref,), daemon=True)
            t_radar.start()
            t_resolved = threading.Thread(target=self._tugas_radar_resolved, args=(url_ref,), daemon=True)
            t_resolved.start()
        else:
            self.hasil_worker[10] = {"error": "URL Master Belum Disetting"}
            self.worker_state[10] = "orange"

        if getattr(self, '_reopen_blink_after_id', None):
            try:
                self.after_cancel(self._reopen_blink_after_id)
            except Exception:
                pass
            self._reopen_blink_after_id = None
        self._reopen_blink_after_id = self.after(500, self._loop_kelip_reopen)
        self._jadwalkan_housekeeping_memori(600000)
        self.update_layar_otomatis()

    def klik_relogin_node(self, tab_id):
        if hasattr(self, 'worker_rto_streak'):
            self.worker_rto_streak[tab_id] = 0
        if hasattr(self, 'worker_cooldown_until'):
            self.worker_cooldown_until[tab_id] = 0.0
        self.hasil_worker[tab_id] = {"standby": "Mencoba relogin ke server..."}
        self.worker_state[tab_id] = "orange"
        self.rendered_data[tab_id] = None
        
        url = self.config_data.get(f"tab{tab_id}", "")
        if not url:
            self.hasil_worker[tab_id] = {"error": "URL Belum Disetting"}
            return
            
        if tab_id == 10:
            t = threading.Thread(target=self._tugas_node_10_master_radar, args=(url,), daemon=True)
            t.start()
        else:
            url_open = self._normalisasi_url_open_inbound(url)
            t = threading.Thread(target=self.tugas_worker_tap, args=(tab_id, url_open), daemon=True)
            t.start()

    def _render_satu_kartu_inprogress_instan(self, no_komplain, highlight_baru=False):
        """Render langsung kartu INPROGRESS begitu selesai diambil tanpa menunggu loop 1 detik."""
        try:
            if not getattr(self, 'sistem_berjalan', False):
                return
            if not (hasattr(self, 'scroll_inprog') and self.scroll_inprog.winfo_exists()):
                return
            d_inp = self.tiket_inprogress_aktif.get(no_komplain)
            if not isinstance(d_inp, dict):
                return
            if no_komplain in self.card_inprog_widgets and self.card_inprog_widgets[no_komplain].winfo_exists():
                return
            card_inprog = ctk.CTkFrame(self.scroll_inprog, fg_color="transparent")
            card_inprog.pack(side="top", fill="x", pady=4)
            try:
                self.buat_kartu_ui_inprogress(no_komplain, d_inp, card_inprog, highlight_baru=highlight_baru)
            except Exception:
                if card_inprog.winfo_exists():
                    card_inprog.destroy()
                raise
            self.card_inprog_widgets[no_komplain] = card_inprog
            self._jadwalkan_urut_kartu_inprogress()
            jml_inprog = len(getattr(self, 'tiket_inprogress_aktif', {}))
            self._set_header_count_inprog(jml_inprog)
        except Exception as exc_ri:
            self.catat_error_log("RENDER_KARTU_INPROG", f"{no_komplain}: {exc_ri}")

    def _tugas_node_10_master_radar(self, url_basis):
        tab_id = 10
        parsed_url = urlparse(url_basis)
        app_name = parsed_url.path.split('/')[1] if len(parsed_url.path.split('/')) > 1 else "coweb2"
        base_url = f"{parsed_url.scheme}://{parsed_url.netloc}"

        def _buat_sess_n10():
            s = requests.Session()
            try:
                from requests.adapters import HTTPAdapter
                adapter = HTTPAdapter(pool_connections=6, pool_maxsize=6)
                s.mount('http://', adapter)
                s.mount('https://', adapter)
            except Exception:
                pass
            return s

        radar_sessions_map = {}
        session_radar = _buat_sess_n10()
        self.sessions[tab_id] = session_radar
        self.worker_state[tab_id] = "orange"
        self.hasil_worker[tab_id] = {"standby": "Mengaktifkan Node 10 Master Radar..."}

        def _coba_pindah_server_n10(exclude_sig=None):
            nonlocal base_url, app_name, session_radar, url_inbound_inprog, url_inbound_reopen
            if not self.is_link_auto_failover():
                return False
            daftar_srv = self.pilih_daftar_server_aksi(preferred_url=url_basis)
            for b_c, a_c, lbl_c, _st_c in daftar_srv:
                sig_c = (b_c.lower(), a_c.lower())
                if exclude_sig is not None and sig_c == exclude_sig:
                    continue
                s_c = radar_sessions_map.get(sig_c)
                if s_c is None:
                    s_tmp = _buat_sess_n10()
                    t0_lg = time.time()
                    try:
                        self.hasil_worker[tab_id] = {"standby": f"🔀 Master Radar pindah ke {lbl_c}..."}
                        r_lg = self._lakukan_login_http(s_tmp, b_c, a_c)
                        if "login" not in r_lg.url.lower():
                            radar_sessions_map[sig_c] = s_tmp
                            s_c = s_tmp
                            self._catat_kesehatan_link(b_c, a_c, sukses=True, latency=max(0.05, time.time() - t0_lg), is_ekstrak=False)
                        else:
                            self._catat_kesehatan_link(b_c, a_c, sukses=False, err_msg="Login Node 10 ditolak")
                    except Exception as exc_lg:
                        self._catat_kesehatan_link(b_c, a_c, sukses=False, err_msg=str(exc_lg))
                if s_c is not None:
                    base_url = b_c
                    app_name = a_c
                    session_radar = s_c
                    self.sessions[tab_id] = session_radar
                    url_inbound_inprog = f"{base_url}/{app_name}/complaint/info_complaint_inbound.xhtml?destination=0&status=2"
                    url_inbound_reopen = f"{base_url}/{app_name}/complaint/info_complaint_inbound.xhtml?destination=0&status=5"
                    return True
            return False

        url_inbound_inprog = f"{base_url}/{app_name}/complaint/info_complaint_inbound.xhtml?destination=0&status=2"
        url_inbound_reopen = f"{base_url}/{app_name}/complaint/info_complaint_inbound.xhtml?destination=0&status=5"

        login_sukses = False
        percobaan_login = 0
        while self.sistem_berjalan:
            percobaan_login += 1
            kandidat_awal = self.pilih_daftar_server_aksi(preferred_url=url_basis) if self.is_link_auto_failover() else []
            if not kandidat_awal:
                kandidat_awal = [(base_url, app_name, f"{urlparse(base_url).netloc}/{app_name}", "NORMAL")]
            for b_c, a_c, lbl_c, _st_c in kandidat_awal:
                if not self.sistem_berjalan:
                    break
                s_try = _buat_sess_n10()
                t0_lg = time.time()
                try:
                    self.hasil_worker[tab_id] = {"standby": f"⏳ Login Node 10 ke {lbl_c}..."}
                    res_post = self._lakukan_login_http(s_try, b_c, a_c)
                    if "login" not in res_post.url.lower():
                        base_url, app_name = b_c, a_c
                        session_radar = s_try
                        radar_sessions_map[(base_url.lower(), app_name.lower())] = session_radar
                        self.sessions[tab_id] = session_radar
                        url_inbound_inprog = f"{base_url}/{app_name}/complaint/info_complaint_inbound.xhtml?destination=0&status=2"
                        url_inbound_reopen = f"{base_url}/{app_name}/complaint/info_complaint_inbound.xhtml?destination=0&status=5"
                        self._catat_kesehatan_link(base_url, app_name, sukses=True, latency=max(0.05, time.time() - t0_lg), is_ekstrak=False)
                        login_sukses = True
                        break
                    else:
                        self._catat_kesehatan_link(b_c, a_c, sukses=False, err_msg="Login Node 10 ditolak")
                except Exception as exc_lg:
                    self._catat_kesehatan_link(b_c, a_c, sukses=False, err_msg=str(exc_lg))
            if login_sukses:
                break
            sabar_n10 = self.is_antre_per_ip() or self.get_timeout_ekstrak_detik() >= 30
            if (not sabar_n10) and percobaan_login >= 3:
                break
            self.worker_state[tab_id] = "orange"
            self.hasil_worker[tab_id] = {"standby": f"⏳ Login Node 10 (timeout {self.get_timeout_ekstrak_detik()}s), coba ulang..."}
            self._radar_wakeup_event.wait(timeout=5.0 if sabar_n10 else 2.0)
            self._radar_wakeup_event.clear()

        if not login_sukses:
            self.hasil_worker[tab_id] = {"error": "Node 10 Gagal Login"}
            self.worker_state[tab_id] = "orange"
            return

        self.worker_state[tab_id] = "green"
        self.hasil_worker[tab_id] = {"standby": "Master Radar Aktif (Monitoring Inp, Reopen & Relasi)"}

        last_detail_status_check = 0.0
        last_reopen_check = 0.0
        last_inp_tbody_hash = None
        last_inp_parsed_ids = None
        last_reop_tbody_hash = None
        last_reop_parsed_ids = None

        while self.sistem_berjalan:
            if self.sistem_pause:
                self._radar_wakeup_event.wait(timeout=2.0)
                self._radar_wakeup_event.clear()
                continue

            # Cek apakah server aktif Node 10 sedang BLACKLIST -> otomatis pindah ke server sehat lain
            if self.is_link_auto_failover():
                cur_sig_n10 = (base_url.lower(), app_name.lower())
                with self.lock_tiket:
                    rec_cur_n10 = (getattr(self, "_link_health", None) or {}).get(cur_sig_n10)
                    is_cur_bl = bool(rec_cur_n10 and rec_cur_n10.get("status") == "BLACKLIST" and float(rec_cur_n10.get("blacklist_until") or 0.0) > time.time())
                if is_cur_bl:
                    _coba_pindah_server_n10(exclude_sig=cur_sig_n10)

            try:
                # 1. Tarik daftar INPROGRESS (prioritas utama — tidak diblokir cek detail satu per satu)
                t0_n10 = time.time()
                res_inp = session_radar.get(url_inbound_inprog, timeout=self.get_http_timeout(min_read_sec=12))

                # Cek sesi habis: relogin tanpa menghapus kartu INPROGRESS yang sedang tampil
                if "login" in res_inp.url.lower() or "Password ESS" in res_inp.text:
                    self.worker_state[tab_id] = "orange"
                    try:
                        self._lakukan_login_http(session_radar, base_url, app_name)
                    except Exception:
                        pass
                    self._radar_wakeup_event.wait(timeout=1.5)
                    self._radar_wakeup_event.clear()
                    continue

                self.worker_state[tab_id] = "green"
                current_vs_inp = self.extract_viewstate(res_inp.text)
                if current_vs_inp:
                    self.view_states[tab_id] = current_vs_inp

                respons_inp_valid = False
                tiket_ditemukan_inprog = set()

                if res_inp.status_code == 200:
                    if "No records found" in res_inp.text:
                        respons_inp_valid = True
                        last_inp_tbody_hash = b"EMPTY"
                        last_inp_parsed_ids = frozenset()
                    else:
                        m_tb_inp = _RE_TBODY_DATA.search(res_inp.text)
                        raw_tb_inp = m_tb_inp.group(0) if m_tb_inp else ""
                        tb_inp_hash = hashlib.blake2b(raw_tb_inp.encode("utf-8", errors="ignore"), digest_size=8).digest() if raw_tb_inp else None
                        cur_active_inp_ids = frozenset(self.tiket_inprogress_aktif.keys())
                        if (
                            tb_inp_hash is not None
                            and tb_inp_hash == last_inp_tbody_hash
                            and last_inp_parsed_ids is not None
                            and last_inp_parsed_ids.issubset(cur_active_inp_ids)
                        ):
                            # Hash-Skip: isi tabel INPROGRESS sama persis dengan scan terakhir -> lewati BeautifulSoup 100%!
                            respons_inp_valid = True
                            tiket_ditemukan_inprog = set(last_inp_parsed_ids)
                            tbody_inp = None
                        else:
                            frag_inp = f"<table>{raw_tb_inp}</table>" if raw_tb_inp else res_inp.text
                            soup_inp = BeautifulSoup(frag_inp, 'lxml')
                            tbody_inp = soup_inp.find('tbody', class_='ui-datatable-data') or soup_inp.find('tbody')
                        if tbody_inp is not None:
                            respons_inp_valid = True
                            if "No records found" not in tbody_inp.get_text():
                                baris_inp = tbody_inp.find_all('tr', role='row')
                                for baris in baris_inp:
                                    kolom = baris.find_all('td')
                                    if len(kolom) <= 1:
                                        continue
                                    tag_a = kolom[1].find('a')
                                    no_k = tag_a.get_text(strip=True) if tag_a else kolom[1].get_text(strip=True)
                                    id_link = tag_a.get('id') if tag_a else None

                                    if (
                                        not no_k
                                        or no_k in self.tiket_resolved_blacklist
                                        or no_k in self.antrian_pending
                                        or no_k in getattr(self, 'tiket_sedang_eksekusi', set())
                                        or no_k in getattr(self, 'log_kirim_aktif', {})
                                    ):
                                        continue

                                    teks_seluruh_baris = baris.get_text(separator=" ", strip=True).upper()
                                    if "RESOLVED" in teks_seluruh_baris or "CLOSED" in teks_seluruh_baris:
                                        continue

                                    tiket_ditemukan_inprog.add(no_k)

                                    if no_k in self.tiket_inprogress_aktif:
                                        continue

                                    # Gunakan cache detail jika tiket ini sudah pernah ditarik (sangat cepat saat habis refresh!)
                                    cached_det = self._inprogress_detail_cache.get(no_k)
                                    if isinstance(cached_det, dict) and cached_det.get("deskripsi"):
                                        deskripsi_lengkap = cached_det["deskripsi"]
                                        detail_url = cached_det.get("detail_url")
                                        lokasi_relasi = cached_det.get("lokasi_relasi", "")
                                        pengambil = cached_det.get("pengambil", "")
                                        url_lampiran = cached_det.get("url_lampiran")
                                    else:
                                        deskripsi_lengkap, _, _, _, detail_url, lokasi_relasi, pengambil, url_lampiran, _ = self.masuk_ke_halaman_detail(
                                            session_radar, url_inbound_inprog, no_k, id_link, 10, base_url, app_name,
                                            skip_reset=True, vs_override=current_vs_inp,
                                            timeout_override=self.get_http_timeout(min_read_sec=15)
                                        )
                                        # Update ViewState jika berubah setelah klik detail
                                        current_vs_inp = self.view_states.get(tab_id) or current_vs_inp
                                        if deskripsi_lengkap and not str(deskripsi_lengkap).startswith("(Gagal memuat detail:"):
                                            self._inprogress_detail_cache[no_k] = {
                                                "deskripsi": deskripsi_lengkap,
                                                "detail_url": detail_url,
                                                "lokasi_relasi": lokasi_relasi,
                                                "pengambil": pengambil,
                                                "url_lampiran": url_lampiran,
                                            }
                                            if len(self._inprogress_detail_cache) > 150:
                                                # Jaga ukuran cache tetap ringan
                                                for k_old in list(self._inprogress_detail_cache.keys())[:50]:
                                                    if k_old not in self.tiket_inprogress_aktif:
                                                        self._inprogress_detail_cache.pop(k_old, None)

                                    lok_cabang = f"{kolom[7].get_text(strip=True)} - {kolom[6].get_text(strip=True)}" if len(kolom) > 7 else ""
                                    kode_cabang = lok_cabang.split('-')[0].strip() if '-' in lok_cabang else lok_cabang.split()[0].strip()
                                    umur_komplain = kolom[2].get_text(strip=True) if len(kolom) > 2 else ""
                                    masalah = kolom[10].get_text(strip=True) if len(kolom) > 10 else ""

                                    umur_detik, umur_valid_inp = self._parse_umur_komplain_detik(umur_komplain)

                                    pengambil_clean = re.sub(r'\s+dan\s+sedang.*', '', pengambil, flags=re.IGNORECASE).strip() if pengambil else self.nama_user

                                    if (
                                        no_k in self.tiket_resolved_blacklist
                                        or no_k in self.antrian_pending
                                        or no_k in getattr(self, 'tiket_sedang_eksekusi', set())
                                        or no_k in getattr(self, 'log_kirim_aktif', {})
                                    ):
                                        continue

                                    cab_rel_inp, kode_toko_inp, nama_toko_asal_inp, pref_lok_inp = self._parse_lokasi_relasi_asal(
                                        lokasi_relasi, kode_cabang
                                    )
                                    self.tiket_inprogress_aktif[no_k] = {
                                        "no_komplain": no_k,
                                        "prefix_lokasi": pref_lok_inp,
                                        "cabang_relasi": cab_rel_inp,
                                        "lokasi_relasi_asal": lokasi_relasi,
                                        "nama_toko_asal": nama_toko_asal_inp,
                                        "kode_toko": kode_toko_inp,
                                        "lokasi_asli": lok_cabang,
                                        "umur_str_asli": umur_komplain,
                                        "umur_detik_awal": umur_detik,
                                        "umur_valid": umur_valid_inp,
                                        "waktu_scrape": time.time(),
                                        "masalah": masalah,
                                        "pengambil": pengambil_clean,
                                        "deskripsi": deskripsi_lengkap,
                                        "detail_url": detail_url,
                                        "url_lampiran": url_lampiran
                                    }
                                    # Render kartu INPROGRESS langsung tanpa menunggu seluruh daftar selesai
                                    self.after(0, lambda k=no_k: self._render_satu_kartu_inprogress_instan(k))

                if respons_inp_valid and 'tb_inp_hash' in locals() and tb_inp_hash is not None:
                    last_inp_tbody_hash = tb_inp_hash
                    last_inp_parsed_ids = frozenset(tiket_ditemukan_inprog)

                # Hanya sinkronkan penghapusan kartu bila respons tabel status=2 benar-benar valid
                if respons_inp_valid:
                    now_sync_inp = time.time()
                    for no_k in list(self.tiket_inprogress_aktif.keys()):
                        if no_k not in tiket_ditemukan_inprog:
                            d_cur_inp = self.tiket_inprogress_aktif.get(no_k) or {}
                            # Beri jeda proteksi 8 detik untuk tiket yang baru saja diambil agar tidak terhapus sebelum server selesai update status=2
                            if (now_sync_inp - float(d_cur_inp.get("waktu_ambil_ts") or 0.0)) < 8.0:
                                continue
                            self.tiket_inprogress_aktif.pop(no_k, None)
                            self._inprogress_detail_cache.pop(no_k, None)
                            self.after(0, lambda k=no_k: self._hapus_kartu_inprogress(k))

                # 2. Pengecekan status RESOLVED pada detail_url cukup setiap 20 detik (dilewati saat Antre 1 Req/IP aktif agar hemat jalur)
                now_ts = time.time()
                if (not self.is_antre_per_ip()) and now_ts - last_detail_status_check >= 20.0 and self.tiket_inprogress_aktif:
                    last_detail_status_check = now_ts
                    for no_k, d_tiket in list(self.tiket_inprogress_aktif.items()):
                        if self._radar_wakeup_event.is_set():
                            break
                        detail_url = d_tiket.get('detail_url')
                        if detail_url:
                            try:
                                r_chk = session_radar.get(detail_url, timeout=self.get_http_timeout(min_read_sec=6))
                                if "RESOLVED" not in r_chk.text.upper():
                                    continue
                                soup_chk = BeautifulSoup(r_chk.text, 'lxml')
                                status_label = soup_chk.find(lambda tag: tag.name in ['td', 'span', 'label', 'div'] and tag.get_text(strip=True).upper() == 'STATUS')
                                is_resolved = False
                                if status_label:
                                    parent_status = status_label.find_parent(['tr', 'div'])
                                    if parent_status and "RESOLVED" in parent_status.get_text(separator=' ', strip=True).upper():
                                        is_resolved = True
                                if is_resolved:
                                    self.catat_history_resolved_inprogress(no_k, d_tiket, "(Diselesaikan / RESOLVED di server)")
                                    self.tiket_inprogress_aktif.pop(no_k, None)
                                    self._inprogress_detail_cache.pop(no_k, None)
                                    self.tiket_resolved_blacklist.add(no_k)
                                    self.after(0, lambda k=no_k: self._hapus_kartu_inprogress(k))
                                    self.after(0, lambda k=no_k: self.tampilkan_notif_melayang("Tiket Selesai", f"Tiket {k} telah RESOLVED."))
                            except Exception:
                                pass

                # 3. Tarik daftar REOPEN (mengikuti preset polling; saat Antre 1/IP atau timeout >= 45s pakai jeda hemat)
                poll_cfg = self.get_polling_intervals()
                hemat_reop = self.is_antre_per_ip() or self.get_timeout_ekstrak_detik() >= 45 or self.get_polling_preset() == "hemat"
                force_reop = bool(getattr(self, '_force_reopen_check', False))
                perlu_cek_reop = (not hemat_reop) or force_reop or (last_reopen_check == 0.0) or ((time.time() - last_reopen_check) >= poll_cfg["reopen_hemat"])
                if perlu_cek_reop and (not self._radar_wakeup_event.is_set() or force_reop):
                    self._force_reopen_check = False
                    last_reopen_check = time.time()
                    t_reop = self.get_http_timeout(min_read_sec=12)
                    res_reopen = session_radar.get(url_inbound_reopen, timeout=t_reop)
                    if "login" in res_reopen.url.lower() or "Password ESS" in res_reopen.text:
                        try:
                            self._lakukan_login_http(session_radar, base_url, app_name)
                            res_reopen = session_radar.get(url_inbound_reopen, timeout=t_reop)
                        except Exception:
                            pass
                    if res_reopen.status_code == 200 and "login" not in res_reopen.url.lower() and "Password ESS" not in res_reopen.text:
                        current_vs_reop = self.extract_viewstate(res_reopen.text)
                        if current_vs_reop:
                            self.view_states[tab_id] = current_vs_reop
                        tiket_ditemukan_reopen = set()
                        respons_reopen_valid = False

                        if "No records found" in res_reopen.text:
                            respons_reopen_valid = True
                            last_reop_tbody_hash = b"EMPTY"
                            last_reop_parsed_ids = frozenset()
                        else:
                            m_tb_reop = _RE_TBODY_DATA.search(res_reopen.text)
                            raw_tb_reop = m_tb_reop.group(0) if m_tb_reop else ""
                            tb_reop_hash = hashlib.blake2b(raw_tb_reop.encode("utf-8", errors="ignore"), digest_size=8).digest() if raw_tb_reop else None
                            cur_active_reop_ids = frozenset(self.tiket_reopen_aktif.keys())
                            if (
                                tb_reop_hash is not None
                                and tb_reop_hash == last_reop_tbody_hash
                                and last_reop_parsed_ids is not None
                                and last_reop_parsed_ids.issubset(cur_active_reop_ids)
                            ):
                                # Hash-Skip: isi tabel REOPEN tidak berubah -> lewati BeautifulSoup 100%!
                                respons_reopen_valid = True
                                tiket_ditemukan_reopen = set(last_reop_parsed_ids)
                                tbody_reopen = None
                            else:
                                frag_reop = f"<table>{raw_tb_reop}</table>" if raw_tb_reop else res_reopen.text
                                soup_reopen = BeautifulSoup(frag_reop, 'lxml')
                                tbody_reopen = soup_reopen.find('tbody', class_='ui-datatable-data') or soup_reopen.find('tbody')
                            if tbody_reopen is not None:
                                respons_reopen_valid = True
                                if "No records found" not in tbody_reopen.get_text():
                                    baris_reopen = tbody_reopen.find_all('tr', role='row')
                                    for baris in baris_reopen:
                                        kolom = baris.find_all('td')
                                        if len(kolom) <= 1:
                                            continue
                                        tag_a = kolom[1].find('a')
                                        no_k = tag_a.get_text(strip=True) if tag_a else kolom[1].get_text(strip=True)
                                        id_link = tag_a.get('id') if tag_a else None

                                        if not no_k:
                                            continue
                                        if (
                                            no_k in self.tiket_inprogress_aktif
                                            or no_k in getattr(self, 'tiket_sedang_eksekusi', set())
                                        ):
                                            continue
                                        self.tiket_resolved_blacklist.discard(no_k)
                                        tiket_ditemukan_reopen.add(no_k)

                                        if no_k in self.tiket_reopen_aktif:
                                            continue

                                        deskripsi_lengkap, dynamic_ambil_id, render_target, extra_fields, detail_url, lokasi_relasi_reop, pengambil_reopen, url_lamp_reop, riwayat_reop = self.masuk_ke_halaman_detail(
                                            session_radar, url_inbound_reopen, no_k, id_link, 10, base_url, app_name,
                                            skip_reset=True, vs_override=current_vs_reop,
                                            timeout_override=self.get_http_timeout(min_read_sec=15)
                                        )
                                        current_vs_reop = self.view_states.get(tab_id) or current_vs_reop
                                        if (not detail_url) or str(deskripsi_lengkap).startswith("(Gagal memuat detail:"):
                                            continue

                                        lok_cabang = f"{kolom[7].get_text(strip=True)} - {kolom[6].get_text(strip=True)}" if len(kolom) > 7 else ""
                                        kode_cabang = lok_cabang.split('-')[0].strip() if '-' in lok_cabang else (lok_cabang.split()[0].strip() if lok_cabang else "")
                                        sisa_waktu = kolom[2].get_text(strip=True) if len(kolom) > 2 else ""

                                        umur_detik_r, _ = self._parse_umur_komplain_detik(sisa_waktu)

                                        cab_rel_r, kode_toko_r, nama_toko_asal_r, pref_lok_r = self._parse_lokasi_relasi_asal(
                                            lokasi_relasi_reop, kode_cabang
                                        )

                                        data_reop = {
                                            "no_komplain": no_k,
                                            "is_reopen": True,
                                            "prefix_lokasi": pref_lok_r,
                                            "cabang_relasi": cab_rel_r,
                                            "lokasi_relasi_asal": lokasi_relasi_reop,
                                            "nama_toko_asal": nama_toko_asal_r,
                                            "kode_toko": kode_toko_r,
                                            "lokasi_asli": lok_cabang,
                                            "umur_str_asli": sisa_waktu,
                                            "umur_detik_awal": umur_detik_r,
                                            "waktu_scrape": time.time(),
                                            "masalah": kolom[10].get_text(strip=True) if len(kolom) > 10 else "",
                                            "deskripsi": deskripsi_lengkap,
                                            "pengambil": pengambil_reopen,
                                            "sisa_waktu": sisa_waktu,
                                            "tanggal": riwayat_reop.get('tanggal_buat', ''),
                                            "ambil_id": dynamic_ambil_id,
                                            "render_target": render_target,
                                            "extra_fields": extra_fields,
                                            "detail_url": detail_url,
                                            "url_lampiran": url_lamp_reop,
                                            "riwayat": riwayat_reop
                                        }
                                        self.tiket_reopen_aktif[no_k] = data_reop

                                        if no_k not in self.tiket_reopen_dinotif:
                                            self.tiket_reopen_dinotif.add(no_k)
                                            self.after(0, self.update_count_kanan)
                                            if getattr(self, 'notif_aktif', True):
                                                pesan_reop = f"Tiket Reopen: {no_k} ({kode_toko_r})\nKlik tombol REOPEN di panel kanan untuk membuka."
                                                self.after(0, lambda m=pesan_reop: self.tampilkan_notif_melayang("🔄 TIKET REOPEN MASUK", m))

                        if respons_reopen_valid and 'tb_reop_hash' in locals() and tb_reop_hash is not None:
                            last_reop_tbody_hash = tb_reop_hash
                            last_reop_parsed_ids = frozenset(tiket_ditemukan_reopen)

                        if respons_reopen_valid:
                            for no_k in list(self.tiket_reopen_aktif.keys()):
                                if no_k not in tiket_ditemukan_reopen:
                                    self.tiket_reopen_aktif.pop(no_k, None)
                                    self.tiket_reopen_dinotif.discard(no_k)
                                    self.after(0, lambda k=no_k: self._hapus_kartu_reopen(k))

                if res_inp.status_code == 200:
                    self._catat_kesehatan_link(base_url, app_name, sukses=True, latency=max(0.05, time.time() - t0_n10), is_ekstrak=False)
            except Exception as exc_n10:
                self.catat_error_log("NODE10_RADAR", f"{base_url}/{app_name}: {exc_n10}")
                self.worker_state[tab_id] = "orange"
                if self._is_error_jaringan_server(exc_n10):
                    self._catat_kesehatan_link(base_url, app_name, sukses=False, err_msg=str(exc_n10))
                    if _coba_pindah_server_n10(exclude_sig=(base_url.lower(), app_name.lower())):
                        self.worker_state[tab_id] = "green"
                        continue

            poll_cfg_end = self.get_polling_intervals()
            t_n10_wait = poll_cfg_end["node10_hemat"] if (self.is_antre_per_ip() or self.get_timeout_ekstrak_detik() >= 45) else poll_cfg_end["node10"]
            self._radar_wakeup_event.wait(timeout=t_n10_wait)
            self._radar_wakeup_event.clear()

    def _render_panel_resolved_auto(self, force=False):
        """Render isi panel RESOLVED dari self.tiket_resolved_aktif milik NIK/user login (mode auto)."""
        if getattr(self, '_resolved_view_mode', 'auto') != 'auto':
            return
        if not (hasattr(self, 'scroll_relasi') and self.scroll_relasi.winfo_exists()):
            return
        daftar = sorted(
            list(getattr(self, 'tiket_resolved_aktif', {}).values()),
            key=lambda x: (float(x.get('tgl_ts') or 0.0), str(x.get('no_komplain') or '')),
            reverse=True
        )
        sig = tuple(d.get('no_komplain') for d in daftar)
        if not force and getattr(self, '_resolved_render_sig', None) == sig:
            return
        self._resolved_render_sig = sig
        try:
            import relasi
            nama_lbl = getattr(self, 'nama_user', '') or self.kredensial.get('user', '')
            relasi.RelasiHandler(self).render_daftar_resolved(daftar, nama_lbl)
        except Exception:
            pass

    def _tugas_radar_resolved(self, url_basis):
        """Radar background khusus CO RESOLVED (outbound status=3) atas nama NIK/user login (dukungan Auto-Failover)."""
        res_sessions_map = {}

        def _ambil_session_resolved(b_u, a_n):
            sig = (str(b_u or "").lower(), str(a_n or "").lower())
            s = res_sessions_map.get(sig)
            if s is not None:
                return s
            s = requests.Session()
            try:
                from requests.adapters import HTTPAdapter
                adapter = HTTPAdapter(pool_connections=4, pool_maxsize=4)
                s.mount('http://', adapter)
                s.mount('https://', adapter)
            except Exception:
                pass
            res_post = self._lakukan_login_http(s, b_u, a_n)
            if "login" in res_post.url.lower():
                raise RuntimeError("Login Radar RESOLVED ditolak.")
            res_sessions_map[sig] = s
            return s

        # Beri jeda singkat 2.5 detik agar login worker awal & Node 10 selesai lebih dulu
        self._resolved_wakeup_event.wait(timeout=2.5)
        self._resolved_wakeup_event.clear()

        scan_pertama = True
        while self.sistem_berjalan:
            if self.sistem_pause:
                self._resolved_wakeup_event.wait(timeout=3.0)
                self._resolved_wakeup_event.clear()
                continue

            b_res_now, a_res_now = "", ""
            try:
                nama_target = getattr(self, 'nama_user', '') or self.kredensial.get('user', '')
                nik_target = self.kredensial.get('user', '')
                if nama_target:
                    import relasi
                    handler = relasi.RelasiHandler(self)
                    url_res_now, b_res_now, a_res_now = handler._dapatkan_url_resolved()
                    if not url_res_now or not b_res_now:
                        raise RuntimeError("URL server RESOLVED belum dikonfigurasi.")
                    session_res = _ambil_session_resolved(b_res_now, a_res_now)
                    t0_res = time.time()
                    hasil_list, ok, _ = handler.ambil_tiket_resolved_server(
                        nama_target,
                        nik_fallback=nik_target,
                        session_pakai=session_res,
                        cache_dict=self._resolved_outbound_cache,
                        blacklist_set=self.tiket_resolved_tutup_blacklist,
                        is_background_poll=True,
                    )
                    if ok:
                        self._catat_kesehatan_link(b_res_now, a_res_now, sukses=True, latency=max(0.05, time.time() - t0_res), is_ekstrak=False)
                        baru_map = {tk_d['no_komplain']: tk_d for tk_d in hasil_list}
                        old_keys = set(self.tiket_resolved_aktif.keys())
                        new_keys = set(baru_map.keys())
                        tiket_baru_masuk = new_keys - old_keys

                        # Bersihkan cache untuk tiket yang sudah ditutup / keluar dari status=3
                        for k_hilang in (old_keys - new_keys):
                            self._resolved_outbound_cache.pop(k_hilang, None)
                            self.tiket_resolved_dinotif.discard(k_hilang)

                        self.tiket_resolved_aktif = baru_map

                        def sync_ui_resolved(ada_perubahan=(old_keys != new_keys), baru_set=set(tiket_baru_masuk), awal=scan_pertama):
                            self.update_count_kanan()
                            if ada_perubahan or awal:
                                self._render_panel_resolved_auto(force=True)
                            if baru_set and not awal:
                                jml_skrg = len(self.tiket_resolved_aktif)
                                self.tampilkan_toast_kecil(
                                    f"CO Resolved masuk ({len(baru_set)} baru • Total {jml_skrg})",
                                    2600,
                                    "success"
                                )

                        self.after(0, sync_ui_resolved)
                        scan_pertama = False
            except Exception as exc_res:
                self.catat_error_log("RADAR_RESOLVED", f"{b_res_now}/{a_res_now}: {exc_res}")
                if b_res_now and a_res_now and self._is_error_jaringan_server(exc_res):
                    self._catat_kesehatan_link(b_res_now, a_res_now, sukses=False, err_msg=str(exc_res))

            # Poll ringan mengikuti Preset Polling di Pengaturan — bangun instan saat user buka panel/klik AUTO
            poll_cfg_res = self.get_polling_intervals()
            t_res_wait = poll_cfg_res["resolved_hemat"] if (self.is_antre_per_ip() or self.get_timeout_ekstrak_detik() >= 45) else poll_cfg_res["resolved"]
            self._resolved_wakeup_event.wait(timeout=t_res_wait)
            self._resolved_wakeup_event.clear()

    def _hapus_kartu_inprogress(self, no_komplain):
        self.tiket_inprogress_aktif.pop(no_komplain, None)
        self.ui_umur_labels.pop(f"INP_{no_komplain}", None)
        self._last_inprog_sort_order = None
        if no_komplain in self.card_inprog_widgets:
            widget = self.card_inprog_widgets.pop(no_komplain)
            if widget.winfo_exists():
                widget.destroy()
        jml_inprog = len(getattr(self, 'tiket_inprogress_aktif', {}))
        self._set_header_count_inprog(jml_inprog)
        
        # Mencegah memori bocor (memory leak)
        self.tiket_sla_diperingatkan.discard(no_komplain)

        if getattr(self, '_floating_sa_no_co', None) == no_komplain:
            self._tutup_floating_smart_assistant()

        # --- TAMBAHAN: Bersihkan Smart Assistant jika tiket yang dihapus sedang aktif ---
        if getattr(self, 'saran_aktif', None) == no_komplain:
            self.saran_aktif = None  # Reset tracking AI
            
            # Bersihkan isi frame Smart Assistant
            for widget in self.frame_list_saran.winfo_children():
                widget.destroy()
                
            # Kembalikan tulisan default abu-abu
            ctk.CTkLabel(
                self.frame_list_saran, 
                text="Klik kotak solusi tiket Inprogress\nuntuk menyinkronkan data AI.", 
                text_color="gray", 
                font=ctk.CTkFont(size=11)
            ).pack(pady=20)
        # -------------------------------------------------------------------------------

    def _hapus_kartu_reopen(self, no_komplain):
        self.tiket_reopen_aktif.pop(no_komplain, None)
        self.tiket_reopen_dinotif.discard(no_komplain)
        if no_komplain in self.card_reopen_widgets:
            widget = self.card_reopen_widgets.pop(no_komplain)
            if widget.winfo_exists():
                widget.destroy()
        self.update_count_kanan()

    def _sinkronkan_panel_relasi_reopen(self):
        """Tampilkan/sembunyikan kolom ke-3 (RELASI & REOPEN) pada Mode Penuh, atau sinkronkan tab pada Mode Ringkas."""
        if not hasattr(self, 'col_lain'):
            return
        if getattr(self, 'compact_mode', False):
            self._terapkan_tab_compact_aktif()
            self.update_count_kanan()
            if getattr(self, 'compact_tab_aktif', 'open') == 'relasi' and getattr(self, '_resolved_view_mode', 'auto') == 'auto':
                self._render_panel_resolved_auto(force=False)
            return

        rel_on = bool(getattr(self, 'relasi_panel_terbuka', False))
        reop_on = bool(getattr(self, 'reopen_panel_terbuka', False))

        self.box_relasi.pack_forget()
        self.box_reopen.pack_forget()

        if rel_on or reop_on:
            if not self.col_lain.winfo_manager():
                self.col_lain.pack(side="left", fill="both", expand=True, padx=5)
            if rel_on and reop_on:
                self.box_relasi.pack(side="top", fill="both", expand=True, pady=(0, 5))
                self.box_reopen.pack(side="bottom", fill="both", expand=True, pady=(5, 0))
            elif rel_on:
                self.box_relasi.pack(side="top", fill="both", expand=True, pady=0)
            else:
                self.box_reopen.pack(side="top", fill="both", expand=True, pady=0)
        else:
            if self.col_lain.winfo_manager():
                self.col_lain.pack_forget()

        self.update_count_kanan()
        if rel_on and getattr(self, '_resolved_view_mode', 'auto') == 'auto':
            self._render_panel_resolved_auto(force=False)

    def toggle_panel_relasi(self, force_state=None):
        if getattr(self, 'compact_mode', False):
            if force_state is False:
                self.pilih_tab_compact("open")
            else:
                self.pilih_tab_compact("relasi")
            return
        if force_state is None:
            self.relasi_panel_terbuka = not getattr(self, 'relasi_panel_terbuka', False)
        else:
            self.relasi_panel_terbuka = bool(force_state)
        self._sinkronkan_panel_relasi_reopen()
        if self.relasi_panel_terbuka and getattr(self, '_resolved_view_mode', 'auto') == 'auto':
            self._render_panel_resolved_auto(force=True)
            if hasattr(self, '_resolved_wakeup_event') and self._resolved_wakeup_event is not None:
                self._resolved_wakeup_event.set()

    def toggle_panel_reopen(self, force_state=None):
        if getattr(self, 'compact_mode', False):
            if force_state is False:
                self.pilih_tab_compact("open")
            else:
                self.pilih_tab_compact("reopen")
            return
        if force_state is None:
            self.reopen_panel_terbuka = not getattr(self, 'reopen_panel_terbuka', False)
        else:
            self.reopen_panel_terbuka = bool(force_state)
        self._sinkronkan_panel_relasi_reopen()
        if self.reopen_panel_terbuka:
            self._force_reopen_check = True
            if hasattr(self, '_radar_wakeup_event') and self._radar_wakeup_event is not None:
                self._radar_wakeup_event.set()

    def tugas_worker_tap(self, tab_id, url_queue):
        with self.lock_tiket:
            if not hasattr(self, "_worker_gen") or self._worker_gen is None:
                self._worker_gen = {}
            my_gen = int(self._worker_gen.get(tab_id, 0)) + 1
            self._worker_gen[tab_id] = my_gen
        url_queue = self._normalisasi_url_open_inbound(url_queue)
        url_asal = url_queue
        parsed_url = urlparse(url_queue)
        app_name = parsed_url.path.split('/')[1] if len(parsed_url.path.split('/')) > 1 else "coweb2"
        base_url = f"{parsed_url.scheme}://{parsed_url.netloc}"
        host_key = self._get_rage_host_key(base_url)
        queue_key = self._normalisasi_queue_key(url_queue)
        ev_wake = self._get_open_wakeup_event(tab_id)
        node_sessions_map = {}
        re_tbody_data = re.compile(r'<tbody\b[^>]*ui-datatable-data[^>]*>.*?</tbody>', re.IGNORECASE | re.DOTALL)
        re_tbody_any = re.compile(r'<tbody\b[^>]*>.*?</tbody>', re.IGNORECASE | re.DOTALL)
        
        session_pekerja = requests.Session()
        try:
            from requests.adapters import HTTPAdapter
            adapter = HTTPAdapter(pool_connections=4, pool_maxsize=4)
            session_pekerja.mount('http://', adapter)
            session_pekerja.mount('https://', adapter)
        except Exception:
            pass
        self.sessions[tab_id] = session_pekerja
        node_sessions_map[(base_url.lower(), app_name.lower())] = session_pekerja
        with self.lock_tiket:
            if not hasattr(self, "_worker_queue_keys") or self._worker_queue_keys is None:
                self._worker_queue_keys = {}
            if not hasattr(self, "_worker_logged_in") or self._worker_logged_in is None:
                self._worker_logged_in = set()
            self._worker_queue_keys[tab_id] = queue_key
            self._worker_logged_in.discard(tab_id)

        # Login loop: dukung Auto-Failover ke server cadangan jika link awal RTO/gagal saat startup
        gagal_login_sigs = set()
        while self.sistem_berjalan and self.worker_aktif.get(tab_id, True) and self._worker_gen.get(tab_id) == my_gen:
            if self.worker_paused.get(tab_id, False):
                self.worker_state[tab_id] = "disabled"
                self.hasil_worker[tab_id] = {"standby": "⏸ Node dinonaktifkan (OFF)."}
                ev_wake.wait(timeout=1.5)
                ev_wake.clear()
                continue
            antre_login = self.is_antre_per_ip()
            t_ek_lg = self.get_timeout_ekstrak_detik()
            t0_lg = time.time()
            try:
                self.worker_state[tab_id] = "orange"
                if antre_login:
                    sem_lg = self._get_rage_host_semaphore(host_key, max_conc=1)
                    self.hasil_worker[tab_id] = {"standby": f"⏸ Antre login {host_key} (1 req/IP)..."}
                    got_lg = False
                    while self.sistem_berjalan and self.worker_aktif.get(tab_id, True) and self._worker_gen.get(tab_id) == my_gen:
                        if sem_lg.acquire(timeout=0.5):
                            got_lg = True
                            break
                    if not got_lg:
                        return
                    try:
                        self.hasil_worker[tab_id] = {"standby": f"⏳ Login ke {host_key}/{app_name} (sabar s/d {t_ek_lg} dtk)..."}
                        res_post = self._lakukan_login_http(session_pekerja, base_url, app_name)
                    finally:
                        sem_lg.release()
                else:
                    self.hasil_worker[tab_id] = {"standby": f"Mencoba Login ke {host_key}/{app_name}..."}
                    res_post = self._lakukan_login_http(session_pekerja, base_url, app_name)

                if "login" in res_post.url.lower():
                    self.worker_state[tab_id] = "orange"
                    self.hasil_worker[tab_id] = {"error": f"Login {app_name} Gagal (Cek Kredensial)."}
                    return

                self._catat_kesehatan_link(url_queue, sukses=True, latency=max(0.05, time.time() - t0_lg), is_ekstrak=False)
                with self.lock_tiket:
                    self._worker_logged_in.add(tab_id)
                self.worker_state[tab_id] = "red"
                self.hasil_worker[tab_id] = {"standby": "Area bersih. Monitoring dilanjutkan..."}
                break
            except Exception as e:
                self.worker_state[tab_id] = "orange"
                self._catat_kesehatan_link(url_queue, sukses=False, err_msg=str(e), is_ekstrak=False)
                gagal_login_sigs.add((base_url.lower(), app_name.lower()))

                # Auto-Failover login awal: langsung coba server cadangan lain di pool bila tersedia
                pindah_awal = False
                if self.is_link_auto_failover():
                    for b_alt, a_alt, lbl_alt, _st_alt in self.pilih_daftar_server_aksi(preferred_url=url_asal):
                        sig_alt = (b_alt.lower(), a_alt.lower())
                        if sig_alt in gagal_login_sigs:
                            continue
                        url_alt = self._normalisasi_url_open_inbound(self.ganti_server_url(url_asal, b_alt, a_alt))
                        s_alt = requests.Session()
                        try:
                            from requests.adapters import HTTPAdapter
                            adp_a = HTTPAdapter(pool_connections=4, pool_maxsize=4)
                            s_alt.mount('http://', adp_a)
                            s_alt.mount('https://', adp_a)
                        except Exception:
                            pass
                        url_queue = url_alt
                        base_url = b_alt
                        app_name = a_alt
                        host_key = self._get_rage_host_key(base_url)
                        queue_key = self._normalisasi_queue_key(url_queue)
                        session_pekerja = s_alt
                        self.sessions[tab_id] = session_pekerja
                        node_sessions_map[sig_alt] = session_pekerja
                        with self.lock_tiket:
                            self._worker_queue_keys[tab_id] = queue_key
                        self.hasil_worker[tab_id] = {"standby": f"🔀 Login gagal — pindah ke {lbl_alt}..."}
                        pindah_awal = True
                        break
                if pindah_awal:
                    continue

                if antre_login or self.is_antre_per_ip() or t_ek_lg >= 30:
                    gagal_login_sigs.clear()
                    self.hasil_worker[tab_id] = {"standby": f"⏳ Login {host_key} lambat, coba ulang 5 dtk..."}
                    ev_wake.wait(timeout=5.0)
                    ev_wake.clear()
                    continue
                self.hasil_worker[tab_id] = {"error": f"Koneksi Login Gagal: {e}"}
                return

        # Stagger awal ringan agar seluruh node OPEN menyapu antrian bergantian (tidak menembak serentak lalu tidur bersama)
        if tab_id != 10:
            stagger_awal = ((tab_id - 1) % 10) * 0.10
            if stagger_awal > 0:
                ev_wake.wait(timeout=stagger_awal)
                ev_wake.clear()

        tick_idle = 0 

        while self.sistem_berjalan and self.worker_aktif.get(tab_id, True) and self._worker_gen.get(tab_id) == my_gen:
            if self.sistem_pause or self.worker_paused.get(tab_id, False):
                if self.worker_paused.get(tab_id, False) and self.tiket_terakhir_diambil.get(tab_id) is None:
                    self.worker_state[tab_id] = "disabled"
                    self.hasil_worker[tab_id] = {"standby": "⏸ Node dinonaktifkan (OFF)."}
                ev_wake.wait(timeout=1.5)
                ev_wake.clear()
                continue
                
            held_ticket = self.tiket_terakhir_diambil[tab_id]
            if held_ticket is not None:
                self.worker_state[tab_id] = "green"
                ev_wake.wait(timeout=1.0)
                ev_wake.clear()
                tick_idle += 1

                # Fallback self-check: jika semua node di queue_key ini sibuk (> 6 dtk),
                # WAJIB pakai sesi terisolasi (JANGAN pernah pakai session_pekerja milik kartu ini agar ViewState & bean detail_complaint tetap utuh!)
                held_str = str(held_ticket)
                hw_now = self.hasil_worker.get(tab_id)
                is_holding_open_card = (
                    (tab_id != 10)
                    and not held_str.startswith(("PENDING_", "REOPEN_"))
                    and held_str not in self.antrian_pending
                    and held_str not in self.tiket_sedang_eksekusi
                    and tab_id not in self.tap_sedang_proses
                    and isinstance(hw_now, dict)
                    and hw_now.get("no_komplain") == held_str
                )
                if is_holding_open_card and (not self.is_antre_per_ip()) and tick_idle >= 12:
                    boleh_self_chk = False
                    now_sc = time.time()
                    with self.lock_tiket:
                        last_q_ts = float(self._last_queue_scan_ts.get(queue_key, 0.0) or 0.0)
                        if (now_sc - last_q_ts) >= 12.0:
                            self._last_queue_scan_ts[queue_key] = now_sc
                            boleh_self_chk = True
                    tick_idle = 0
                    if boleh_self_chk:
                        try:
                            t_sc = self.get_http_timeout()
                            sesi_chk, lock_chk = self._dapatkan_sesi_terisolasi(base_url, app_name, force_relogin=False)
                            with lock_chk:
                                res_chk_q = sesi_chk.get(url_queue, timeout=t_sc)
                                if self._cek_halaman_login(res_chk_q):
                                    self._lakukan_login_http(sesi_chk, base_url, app_name)
                                    res_chk_q = sesi_chk.get(url_queue, timeout=t_sc)
                                if res_chk_q.status_code == 200 and not self._cek_halaman_login(res_chk_q):
                                    st_chk, brs_chk, live_ids_self = self._ekstrak_antrian_open_dari_html(res_chk_q.text)
                                    pg_st_chk, tot_rec_chk = self._ekstrak_info_halaman_open(res_chk_q.text)
                                    if st_chk == "ROWS":
                                        self._sinkronkan_tiket_open_hilang(
                                            queue_key, live_ids_self,
                                            total_baris_halaman=len(brs_chk),
                                            total_records=tot_rec_chk,
                                            page_start=pg_st_chk
                                        )
                                    elif st_chk == "EMPTY":
                                        self._sinkronkan_tiket_open_hilang(queue_key, set(), total_baris_halaman=0, total_records=0, page_start=1)
                        except Exception:
                            pass
                        continue

                # Keep-alive hanya untuk node yang tidak memegang kartu OPEN (mencegah reset ViewState detail_complaint)
                if (not is_holding_open_card) and tick_idle >= 30:
                    try:
                        session_pekerja.get(url_queue, timeout=8)
                    except Exception:
                        pass
                    tick_idle = 0
                continue

            # === HEALTH-BASED ROUTING: jika link asal BLACKLIST, pinjam link WHITELIST ===
            if tab_id != 10:
                target_url_now, is_failover_now, target_lbl_now = self._pilih_link_aktif_untuk_node(tab_id, url_asal)
                if target_url_now:
                    target_url_now = self._normalisasi_url_open_inbound(target_url_now)
                if target_url_now and target_url_now != url_queue:
                    p_new = urlparse(target_url_now)
                    new_app = p_new.path.split('/')[1] if len(p_new.path.split('/')) > 1 else "coweb2"
                    new_base = f"{p_new.scheme}://{p_new.netloc}"
                    new_sig = (new_base.lower(), new_app.lower())
                    sesi_baru = node_sessions_map.get(new_sig)
                    if sesi_baru is None:
                        try:
                            sesi_tmp = requests.Session()
                            try:
                                from requests.adapters import HTTPAdapter
                                adp_t = HTTPAdapter(pool_connections=4, pool_maxsize=4)
                                sesi_tmp.mount('http://', adp_t)
                                sesi_tmp.mount('https://', adp_t)
                            except Exception:
                                pass
                            self.hasil_worker[tab_id] = {"standby": f"🔀 Pindah ke link Whitelist {target_lbl_now}..."}
                            res_lg_fo = self._lakukan_login_http(sesi_tmp, new_base, new_app)
                            if "login" not in res_lg_fo.url.lower():
                                node_sessions_map[new_sig] = sesi_tmp
                                sesi_baru = sesi_tmp
                            else:
                                self._catat_kesehatan_link(target_url_now, sukses=False, err_msg="Login failover ditolak")
                        except Exception as exc_fo:
                            self._catat_kesehatan_link(target_url_now, sukses=False, err_msg=str(exc_fo))
                    if sesi_baru is not None:
                        url_queue = target_url_now
                        base_url = new_base
                        app_name = new_app
                        host_key = self._get_rage_host_key(base_url)
                        queue_key = self._normalisasi_queue_key(url_queue)
                        session_pekerja = sesi_baru
                        self.sessions[tab_id] = session_pekerja
                        with self.lock_tiket:
                            self._worker_queue_keys[tab_id] = queue_key

            tick_idle = 0 
            ada_aktivitas_antrian = False
            kena_rto_siklus = False
            pg_lock_held = None
            is_slow_now = self.is_antre_per_ip()
            t_ekstrak_sec = self.get_timeout_ekstrak_detik()
            http_to_open = self.get_http_timeout()

            # === OPSIONAL: ANTRE GANTIAN PER IP SERVER (1 REQ/IP) ===
            if is_slow_now:
                now_r = time.time()
                host_bo_until = float(getattr(self, "_rage_host_backoff_until", {}).get(host_key, 0.0) or 0.0)
                sisa_bo = host_bo_until - now_r
                if sisa_bo > 0:
                    self.hasil_worker[tab_id] = {"standby": f"⏸ Jeda napas {host_key} ({int(sisa_bo) + 1} dtk)..."}
                    ev_wake.wait(timeout=min(sisa_bo, 1.5))
                    ev_wake.clear()
                    continue

                last_hp = float(getattr(self, "_rage_host_last_poll_ts", {}).get(host_key, 0.0) or 0.0)
                has_more_host = bool(getattr(self, "_rage_host_has_more", {}).get(host_key, False))
                gap_target = 0.6 if has_more_host else 5.0
                sisa_gap = gap_target - (now_r - last_hp)
                if sisa_gap > 0:
                    self.hasil_worker[tab_id] = {"standby": f"⏸ Standby giliran {host_key} (1 req/IP)..."}
                    ev_wake.wait(timeout=min(sisa_gap, 1.5))
                    ev_wake.clear()
                    continue

            try:
                if int(self.worker_rto_streak.get(tab_id, 0) or 0) == 0:
                    self.worker_state[tab_id] = "red"

                if is_slow_now:
                    # Single-flight: HANYA 1 request polling aktif per IP server + timeout sesuai Pengaturan
                    sem_host = self._get_rage_host_semaphore(host_key, max_conc=1)
                    acquired_host = False
                    while self.sistem_berjalan and self.worker_aktif.get(tab_id, True) and self.is_antre_per_ip():
                        if self.tiket_terakhir_diambil.get(tab_id) is not None:
                            break
                        if sem_host.acquire(timeout=0.5):
                            acquired_host = True
                            break
                        self.hasil_worker[tab_id] = {"standby": f"⏸ Antre giliran server {host_key} (1 req/IP)..."}
                        if float(getattr(self, "_rage_host_backoff_until", {}).get(host_key, 0.0) or 0.0) > time.time():
                            break
                    if not acquired_host:
                        ev_wake.wait(timeout=0.5)
                        ev_wake.clear()
                        continue
                    try:
                        if self.tiket_terakhir_diambil.get(tab_id) is not None:
                            continue
                        last_hp2 = float(getattr(self, "_rage_host_last_poll_ts", {}).get(host_key, 0.0) or 0.0)
                        gap_target2 = 0.4 if bool(getattr(self, "_rage_host_has_more", {}).get(host_key, False)) else 4.5
                        if (time.time() - last_hp2) < gap_target2:
                            continue
                        self.hasil_worker[tab_id] = {"standby": f"⏳ Menunggu respon {host_key} (sabar s/d {t_ekstrak_sec} dtk)..."}
                        res_q = session_pekerja.get(url_queue, timeout=http_to_open)
                        self._rage_host_last_poll_ts[host_key] = time.time()
                    finally:
                        sem_host.release()
                else:
                    res_q = session_pekerja.get(url_queue, timeout=http_to_open)

                if res_q.status_code != 200:
                    raise RuntimeError(f"HTTP {res_q.status_code}")
                html_q = res_q.text
                
                if "login" in res_q.url.lower() or "Password ESS" in html_q:
                    self.worker_state[tab_id] = "orange"
                    self.hasil_worker[tab_id] = {"standby": "Sesi Habis. Melakukan Re-Link..."}
                    self._lakukan_login_http(session_pekerja, base_url, app_name)
                    ev_wake.wait(timeout=1.5)
                    ev_wake.clear()
                    continue 

                current_vs = self.extract_viewstate(html_q)
                if current_vs: self.view_states[tab_id] = current_vs

                # Koneksi polling berhasil -> reset catatan RTO untuk node (dan host pada Mode MIDDLE/RAGE)
                self.worker_rto_streak[tab_id] = 0
                self.worker_cooldown_until[tab_id] = 0.0
                if is_slow_now:
                    self._rage_host_rto_streak[host_key] = 0
                    self._rage_host_backoff_until[host_key] = 0.0

                # Validasi ketat: hanya baca <tbody ui-datatable-data> antrian utama (bukan tabel layout/dialog)
                status_q, baris_komplain, live_open_ids = self._ekstrak_antrian_open_dari_html(html_q)
                if status_q == "INVALID":
                    self.worker_state[tab_id] = "red"
                    self.hasil_worker[tab_id] = {"standby": "Area bersih. Monitoring dilanjutkan..."}
                    ev_wake.wait(timeout=1.0)
                    ev_wake.clear()
                    continue

                if status_q == "ROWS":
                    page_start_open, total_rec_open = self._ekstrak_info_halaman_open(html_q)
                    # Sinkronkan daftar CO OPEN live (Halaman 1) dengan seluruh node pemegang kartu di queue yang sama
                    self._sinkronkan_tiket_open_hilang(
                        queue_key, live_open_ids,
                        total_baris_halaman=len(baris_komplain),
                        total_records=total_rec_open,
                        page_start=page_start_open
                    )

                    ada_tiket_diproses = False
                    rpp_open = max(10, len(baris_komplain))
                    dt_meta_open = None
                    seen_page_sigs = {tuple(sorted(live_open_ids))}

                    lease_open_now = max(15.0, float(t_ekstrak_sec) + 5.0) if (is_slow_now or t_ekstrak_sec >= 30) else 4.0
                    unclaimed_hal1 = self._hitung_tiket_belum_terklaim(live_open_ids, exclude_tab_id=tab_id, lease_detik=lease_open_now)

                    if is_slow_now:
                        ada_lebih_banyak = (len(unclaimed_hal1) > 1) or bool(total_rec_open and total_rec_open > len(live_open_ids))
                        self._rage_host_has_more[host_key] = ada_lebih_banyak

                    # Hanya set sibuk & bangunkan node standby sejumlah tiket yang BENAR-BENAR belum terklaim (anti wake-up storm!)
                    if unclaimed_hal1:
                        ada_aktivitas_antrian = True
                        if len(unclaimed_hal1) > 1 and (not is_slow_now):
                            self._bangunkan_worker_open(exclude_tab_id=tab_id, maksimal=min(len(unclaimed_hal1) - 1, 6))

                    def _urutkan_baris_halaman(baris_src):
                        # Jika Filter Toko G aktif, dahulukan toko non-G agar tidak tertahan lama di cabang Gxxx
                        if not self.config_data.get('filter_toko_g', False):
                            return list(baris_src)
                        non_g, only_g = [], []
                        for b_item in baris_src:
                            kl = b_item.find_all('td')
                            lok_b = f"{kl[7].get_text(strip=True)} - {kl[6].get_text(strip=True)}" if len(kl) > 7 else ""
                            kd_b = lok_b.split('-')[0].strip() if '-' in lok_b else (lok_b.split()[0].strip() if lok_b else "")
                            if self.cek_toko_g(kd_b, lok_b):
                                only_g.append(b_item)
                            else:
                                non_g.append(b_item)
                        return non_g + only_g

                    baris_halaman_aktif = _urutkan_baris_halaman(baris_komplain)
                    jumlah_baris_raw_hal = len(baris_komplain)
                    page_idx_now = 0
                    page_first_now = 0
                    batas_pg_cfg = self.get_max_pages_open()
                    max_pages_open = min(batas_pg_cfg, (total_rec_open + rpp_open - 1) // rpp_open) if total_rec_open else min(batas_pg_cfg, 10)

                    while True:
                        for index, baris in enumerate(baris_halaman_aktif):
                            kolom = baris.find_all('td')
                            if len(kolom) > 1:
                                tag_a = kolom[1].find('a')
                                no_k = tag_a.get_text(strip=True) if tag_a else kolom[1].get_text(strip=True)
                                id_link_tiket = tag_a.get('id') if tag_a else None
                            
                                if not no_k: continue
                                ignore_key = f"OPN_{no_k}"

                                lok_cabang = f"{kolom[7].get_text(strip=True)} - {kolom[6].get_text(strip=True)}" if len(kolom) > 7 else ""
                                kode_cabang = lok_cabang.split('-')[0].strip() if '-' in lok_cabang else (lok_cabang.split()[0].strip() if lok_cabang else "")

                                # Klaim berjangka waktu (lease 2.8 detik): jika node pengklaim pertama macet/RTO >2.8 dtk,
                                # node sehat lain otomatis boleh mengambil alih (takeover) CO ini tanpa menunggu timeout penuh.
                                with self.lock_tiket:
                                    cd_until = float(getattr(self, '_open_release_cooldown', {}).get(no_k, 0.0) or 0.0)
                                    if cd_until > 0.0:
                                        if cd_until > time.time():
                                            continue
                                        self._open_release_cooldown.pop(no_k, None)
                                    if (
                                        ignore_key in self.tiket_diabaikan
                                        or no_k in self.antrian_pending
                                        or self._cek_tiket_open_sudah_ada(no_k, exclude_tab_id=tab_id, cek_sedang_proses=True, lease_detik=lease_open_now)
                                    ):
                                        continue
                                    self.tiket_open_sedang_proses[no_k] = {"tab_id": tab_id, "ts": time.time()}

                                umur_komplain = kolom[2].get_text(strip=True) if len(kolom) > 2 else ""
                                masalah = kolom[10].get_text(strip=True) if len(kolom) > 10 else ""

                                umur_detik, umur_valid = self._parse_umur_komplain_detik(umur_komplain)

                                ada_tiket_diproses = True
                                ada_aktivitas_antrian = True
                                waktu_awal_preview = time.time()
                                self.worker_state[tab_id] = "green"
                                self.waktu_tiket_masuk[tab_id] = waktu_awal_preview

                                # === TAHAP 1 (OPSI 2 - PROGRESSIVE CARD): Tampilkan kartu OPEN instan dari GET tabel ===
                                # User bisa langsung lihat No. CO, Lokasi, Nama Toko, Problem, Umur, serta klik PING/SQL/Antre Ambil
                                desk_loading_txt = (
                                    f"⏳ Memuat deskripsi & tombol ambil (sabar s/d {t_ekstrak_sec} dtk)..."
                                    if (is_slow_now or t_ekstrak_sec >= 30)
                                    else "⏳ Memuat deskripsi & tombol ambil dari server..."
                                )
                                self.hasil_worker[tab_id] = {
                                    "no_komplain": no_k,
                                    "detail_loading": True,
                                    "prefix_lokasi": "",
                                    "cabang_relasi": "",
                                    "lokasi_relasi_asal": "",
                                    "nama_toko_asal": "",
                                    "kode_toko": kode_cabang,
                                    "lokasi_asli": lok_cabang,
                                    "umur_str_asli": umur_komplain,
                                    "umur_detik_awal": umur_detik,
                                    "umur_valid": umur_valid,
                                    "waktu_scrape": waktu_awal_preview,
                                    "waktu_masuk": waktu_awal_preview,
                                    "masalah": masalah,
                                    "pengambil": "",
                                    "deskripsi": desk_loading_txt,
                                    "ambil_id": None,
                                    "render_target": None,
                                    "extra_fields": {},
                                    "detail_url": None,
                                    "url_lampiran": None,
                                    "queue_key": queue_key
                                }
                                self.after(0, lambda t=tab_id: self._render_satu_kartu_open_instan(t))

                                # === TAHAP 2: Tarik halaman detail untuk Deskripsi, Lokasi Asal, Lampiran & Tombol Ambil ===
                                gagal_koneksi_detail = False
                                err_detail_obj = None
                                try:
                                    if is_slow_now:
                                        # Antre 1 req/IP + timeout sesuai pengaturan
                                        sem_det = self._get_rage_host_semaphore(host_key, max_conc=1)
                                        got_det = False
                                        while self.sistem_berjalan and self.worker_aktif.get(tab_id, True):
                                            if sem_det.acquire(timeout=0.5):
                                                got_det = True
                                                break
                                        if not got_det:
                                            raise RuntimeError("Worker dihentikan saat antre detail.")
                                        try:
                                            deskripsi_lengkap, dynamic_ambil_id, render_target, extra_fields, detail_url, lokasi_relasi_asal, pengambil, url_lampiran, _ = self.masuk_ke_halaman_detail(
                                                session_pekerja, url_queue, no_k, id_link_tiket, tab_id, base_url, app_name,
                                                skip_reset=True, vs_override=current_vs, mode_cepat=True,
                                                timeout_override=http_to_open,
                                                page_first=page_first_now, page_rpp=rpp_open
                                            )
                                            self._rage_host_last_poll_ts[host_key] = time.time()
                                        finally:
                                            sem_det.release()
                                    else:
                                        deskripsi_lengkap, dynamic_ambil_id, render_target, extra_fields, detail_url, lokasi_relasi_asal, pengambil, url_lampiran, _ = self.masuk_ke_halaman_detail(
                                            session_pekerja, url_queue, no_k, id_link_tiket, tab_id, base_url, app_name,
                                            skip_reset=True, vs_override=current_vs, mode_cepat=True,
                                            timeout_override=http_to_open,
                                            page_first=page_first_now, page_rpp=rpp_open
                                        )
                                    if not detail_url or str(deskripsi_lengkap).startswith("(Gagal memuat detail:"):
                                        gagal_koneksi_detail = True
                                        err_detail_obj = deskripsi_lengkap
                                except Exception as exc_det:
                                    gagal_koneksi_detail = True
                                    err_detail_obj = exc_det
                                    dynamic_ambil_id = None
                                finally:
                                    with self.lock_tiket:
                                        self._lepas_klaim_tiket_open(no_k, tab_id)

                                def bersihkan_preview_stage1():
                                    self.waktu_tiket_masuk.pop(tab_id, None)
                                    self.rendered_data[tab_id] = None
                                    self.ui_timer_labels.pop(tab_id, None)
                                    self.ui_umur_labels.pop(f"OPN_{tab_id}", None)
                                    with self.lock_tiket:
                                        self._open_auto_ambil_user.discard(no_k)

                                if gagal_koneksi_detail:
                                    # Node ini RTO/gagal tarik detail: efek kartu pecah + catat RTO ke HIS
                                    self._catat_kesehatan_link(url_queue, sukses=False, err_msg=str(err_detail_obj or "Timeout ekstrak detail"), is_ekstrak=True)
                                    self.catat_history("RTO", f"N-{tab_id}", host_key, self._format_pesan_error_node(err_detail_obj or "Timeout", base_url))
                                    self.after(0, lambda t=tab_id: self._mainkan_animasi_kartu_inline(t, "shake", extra_text="RTO / Gagal Muat Detail"))
                                    kena_rto_siklus = True
                                    bersihkan_preview_stage1()
                                    streak_baru = int(self.worker_rto_streak.get(tab_id, 0) or 0) + 1
                                    self.worker_rto_streak[tab_id] = streak_baru
                                    if is_slow_now or self.is_antre_per_ip():
                                        host_streak = int(self._rage_host_rto_streak.get(host_key, 0) or 0) + 1
                                        self._rage_host_rto_streak[host_key] = host_streak
                                        jeda_bo_host = min(8.0, 4.0 + 1.5 * (host_streak - 1))
                                        self._rage_host_backoff_until[host_key] = time.time() + jeda_bo_host
                                        self.worker_cooldown_until[tab_id] = time.time() + jeda_bo_host
                                        self.worker_state[tab_id] = "orange"
                                        self.hasil_worker[tab_id] = {"error": self._format_pesan_error_node(err_detail_obj or "Timeout", base_url)}
                                    else:
                                        self.worker_cooldown_until[tab_id] = time.time() + min(5.0, 1.5 * streak_baru)
                                        self.worker_state[tab_id] = "orange"
                                        self.hasil_worker[tab_id] = {"error": self._format_pesan_error_node(err_detail_obj or "Timeout", base_url)}
                                        self._bangunkan_worker_open(exclude_tab_id=tab_id, maksimal=2)
                                    break

                                if not dynamic_ambil_id:
                                    # Pastikan benar-benar mendarat di detail_complaint (bukan salah redirect/halaman antrian)
                                    if "detail_complaint" not in str(detail_url or "").lower():
                                        kena_rto_siklus = True
                                        bersihkan_preview_stage1()
                                        self.worker_state[tab_id] = "orange"
                                        self.hasil_worker[tab_id] = {"standby": "Halaman detail tidak valid — dialihkan ke node lain"}
                                        if not (is_slow_now or self.is_antre_per_ip()):
                                            self._bangunkan_worker_open(exclude_tab_id=tab_id, maksimal=2)
                                        break

                                    # Halaman detail_complaint valid namun tidak ada tombol Ambil (sudah diambil PIC lain):
                                    # pakai cooldown singkat 15 detik (bukan blacklist permanen) agar aman dari glitch server
                                    bersihkan_preview_stage1()
                                    with self.lock_tiket:
                                        self._open_release_cooldown[no_k] = time.time() + 15.0
                                    self.worker_state[tab_id] = "red"
                                    self.hasil_worker[tab_id] = {"standby": "Area bersih. Monitoring dilanjutkan..."}
                                    continue

                                cabang_relasi, kode_toko_target, nama_toko_asal, prefix_lokasi = self._parse_lokasi_relasi_asal(
                                    lokasi_relasi_asal, kode_cabang
                                )

                                # 1. EVALUASI VIP
                                is_vip = False
                                if self.config_data.get('auto_vip', False):
                                    is_vip = self.cek_keyword_bot(
                                        deskripsi_lengkap, 
                                        self.config_data.get('vip_keywords', ''), 
                                        min_match=2, 
                                        negative_string=self.config_data.get('vip_negatives', '')
                                    )
                                
                                # 2. EVALUASI BIASA
                                is_target = False
                                if self.config_data.get('auto_biasa', False):
                                    is_target = self.cek_keyword_bot(
                                        deskripsi_lengkap, 
                                        self.config_data.get('target_keywords', ''), 
                                        min_match=1, 
                                        negative_string=self.config_data.get('target_negatives', '')
                                    )
                            
                                # 3. EVALUASI CUSTOM DYNAMIC TARGETS
                                is_custom = False
                                custom_target_matched = ""
                                custom_target_data = {}
                            
                                for ct in self.config_data.get("custom_targets", []):
                                    if ct.get("aktif", False):
                                        if self.cek_keyword_bot(deskripsi_lengkap, ct.get("keywords", ""), min_match=1, negative_string=ct.get("negatives", "")):
                                            is_custom = True
                                            custom_target_matched = ct.get("nama", "KUSTOM_BOT")
                                            custom_target_data = ct
                                            break
                            
                                # 4. EVALUASI PRODMAST
                                is_prodmast = self.config_data.get('auto_prodmast', False) and 'prodmast' in deskripsi_lengkap.lower()
                                is_toko_g = self.config_data.get('filter_toko_g', False) and self.cek_toko_g(kode_toko_target, lokasi_relasi_asal or lok_cabang)

                                if is_toko_g:
                                    bersihkan_preview_stage1()
                                    with self.lock_tiket:
                                        self.tiket_diabaikan.add(ignore_key)
                                        self.tiket_diabaikan.add(no_k)
                                    self.worker_state[tab_id] = "orange"
                                    self.hasil_worker[tab_id] = {"standby": f"Toko G ({kode_toko_target}) di-skip otomatis."}
                                    continue

                                user_antre_ambil = False
                                with self.lock_tiket:
                                    if ignore_key in self.tiket_diabaikan or self._cek_tiket_open_sudah_ada(no_k, exclude_tab_id=tab_id, cek_sedang_proses=False):
                                        self.waktu_tiket_masuk.pop(tab_id, None)
                                        self.rendered_data[tab_id] = None
                                        self.ui_timer_labels.pop(tab_id, None)
                                        self.ui_umur_labels.pop(f"OPN_{tab_id}", None)
                                        self._open_auto_ambil_user.discard(no_k)
                                        self.worker_state[tab_id] = "red"
                                        self.hasil_worker[tab_id] = {"standby": "Area bersih. Monitoring dilanjutkan..."}
                                        continue

                                    self.tiket_diabaikan.add(ignore_key)
                                    user_antre_ambil = no_k in self._open_auto_ambil_user
                                    self._open_auto_ambil_user.discard(no_k)
                                    waktu_siap_card = time.time()
                                    self.worker_state[tab_id] = "green"
                                    self.waktu_tiket_masuk[tab_id] = waktu_siap_card
                                    self.hasil_worker[tab_id] = {
                                        "no_komplain": no_k,
                                        "detail_loading": False,
                                        "page_first": page_first_now,
                                        "prefix_lokasi": prefix_lokasi,
                                        "cabang_relasi": cabang_relasi,
                                        "lokasi_relasi_asal": lokasi_relasi_asal,
                                        "nama_toko_asal": nama_toko_asal,
                                        "kode_toko": kode_toko_target,
                                        "lokasi_asli": lok_cabang,
                                        "umur_str_asli": umur_komplain,
                                        "umur_detik_awal": umur_detik,
                                        "umur_valid": umur_valid,
                                        "waktu_scrape": waktu_awal_preview,
                                        "waktu_masuk": waktu_siap_card,
                                        "masalah": masalah,
                                        "pengambil": pengambil,
                                        "deskripsi": deskripsi_lengkap,
                                        "ambil_id": dynamic_ambil_id,
                                        "render_target": render_target,
                                        "extra_fields": extra_fields,
                                        "detail_url": detail_url,
                                        "url_lampiran": url_lampiran,
                                        "queue_key": queue_key
                                    }
                                    self.tiket_terakhir_diambil[tab_id] = no_k
                                    self._open_miss_counts.pop(no_k, None)

                                # Ekstraksi CO berhasil -> masukkan link server ini ke WHITELIST
                                self._catat_kesehatan_link(url_queue, sukses=True, latency=max(0.05, time.time() - waktu_awal_preview), is_ekstrak=True)

                                # === FAST-PATH EKSEKUSI AMBIL (Prioritas 1: Zero Delay untuk Pre-Click & Bot Mata Elang) ===
                                auto_diambil_sekarang = False
                                if user_antre_ambil:
                                    self.klik_ambil(tab_id, no_k)
                                    auto_diambil_sekarang = True
                                elif is_vip or is_target or is_prodmast or is_custom:
                                    limit_kena = False
                                    if self.config_data.get("limit_bot_aktif", False):
                                        target_limit = int(self.config_data.get("limit_bot_target", 0))
                                        current_load = len(getattr(self, 'tiket_inprogress_aktif', {}))
                                        if current_load >= target_limit and target_limit > 0:
                                            limit_kena = True
                                            if not getattr(self, 'limit_notif_shown', False):
                                                self.after(0, lambda tl=target_limit: self.tampilkan_toast_kecil(
                                                    f"Limit Bot ({tl} INPROGRESS) tercapai — Bot dijeda sementara.", 3000, "warning"
                                                ))
                                                self.limit_notif_shown = True
                                        else:
                                            self.limit_notif_shown = False

                                    if not limit_kena:
                                        tipe_bot, trig_src, c_data_pick = self._pilih_pemicu_bot(
                                            is_vip, is_prodmast, is_target, is_custom, custom_target_matched, custom_target_data
                                        )
                                        self.hasil_worker[tab_id]["trigger_bot"] = tipe_bot
                                        self.hasil_worker[tab_id]["trigger_source"] = trig_src
                                        self.hasil_worker[tab_id]["custom_data"] = c_data_pick
                                        self.klik_ambil(tab_id, no_k)
                                        auto_diambil_sekarang = True
                                        if getattr(self, 'notif_aktif', True):
                                            self.after(0, lambda k=no_k, tb=tipe_bot: self.tampilkan_toast_kecil(
                                                f"🦅 Mata Elang ({tb}) mengamankan CO {k}", 3000, "warning", besar=True
                                            ))

                                if not auto_diambil_sekarang:
                                    # Update kartu OPEN Tahap 2 secara in-place (tanpa berkedip!)
                                    self.after(0, lambda t=tab_id: self._render_satu_kartu_open_instan(t))
                                    if getattr(self, 'notif_aktif', True):
                                        pesan_masuk = f"Tiket: {no_k}\nDari: {kode_toko_target} - {lok_cabang}"
                                        self.after(0, lambda m=pesan_masuk: self.tampilkan_notif_melayang("🚨 TIKET BARU MASUK", m))

                                if is_slow_now:
                                    self._rage_host_has_more[host_key] = True
                                    self._bangunkan_worker_open(exclude_tab_id=tab_id, maksimal=1)
                                break
                            
                        # === AUTO-PAGINATION HALAMAN 2, 3, ... JIKA HALAMAN INI SUDAH PENUH / SEMUA TER-SKIP ===
                        if kena_rto_siklus or (not self.sistem_berjalan) or (not self.worker_aktif.get(tab_id, True)):
                            break
                        if self.tiket_terakhir_diambil.get(tab_id) is not None:
                            break

                        # Cek apakah masih ada halaman berikutnya di server
                        ada_hal_berikut = (
                            (total_rec_open is not None and (page_first_now + jumlah_baris_raw_hal) < total_rec_open)
                            or (total_rec_open is None and jumlah_baris_raw_hal >= rpp_open)
                        )
                        if (not ada_hal_berikut) or (page_idx_now + 1 >= max_pages_open):
                            if is_slow_now:
                                self._rage_host_has_more[host_key] = False
                            if pg_lock_held is not None:
                                self._pagination_cooldown_until[queue_key] = time.time() + 2.0
                            break

                        # Single-Flight Pagination per server (queue_key): cegah 10+ node idle menyisir Hal 2..15 serentak
                        if pg_lock_held is None:
                            cd_pg_map = getattr(self, "_pagination_cooldown_until", None)
                            if cd_pg_map is None:
                                cd_pg_map = {}
                                self._pagination_cooldown_until = cd_pg_map
                            if float(cd_pg_map.get(queue_key, 0.0) or 0.0) > time.time():
                                break
                            lk_pg = self._get_pagination_lock(queue_key)
                            if not lk_pg.acquire(blocking=False):
                                break
                            pg_lock_held = lk_pg

                        if dt_meta_open is None:
                            dt_meta_open = self._ambil_dt_meta_open_cached(queue_key, html_q)
                        if not dt_meta_open or not dt_meta_open.get('dt_id'):
                            break

                        page_idx_now += 1
                        page_first_now = page_idx_now * rpp_open
                        vs_pg_in = self.view_states.get(tab_id) or current_vs

                        if is_slow_now:
                            sem_pg = self._get_rage_host_semaphore(host_key, max_conc=1)
                            got_pg = False
                            while self.sistem_berjalan and self.worker_aktif.get(tab_id, True):
                                if self.tiket_terakhir_diambil.get(tab_id) is not None:
                                    break
                                if sem_pg.acquire(timeout=0.5):
                                    got_pg = True
                                    break
                            if not got_pg:
                                break
                            try:
                                if self.tiket_terakhir_diambil.get(tab_id) is not None:
                                    break
                                self.hasil_worker[tab_id] = {"standby": f"⏳ Memindai Hal. {page_idx_now + 1} di {host_key}..."}
                                res_pg, vs_pg_out = self._kirim_page_open(
                                    session_pekerja, url_queue, dt_meta_open, vs_pg_in,
                                    first_idx=page_first_now, rows_per_page=rpp_open,
                                    http_timeout=http_to_open
                                )
                                self._rage_host_last_poll_ts[host_key] = time.time()
                            finally:
                                sem_pg.release()
                        else:
                            res_pg, vs_pg_out = self._kirim_page_open(
                                session_pekerja, url_queue, dt_meta_open, vs_pg_in,
                                first_idx=page_first_now, rows_per_page=rpp_open,
                                http_timeout=http_to_open
                            )

                        if res_pg.status_code != 200 or self._cek_halaman_login(res_pg):
                            break
                        current_vs = vs_pg_out or current_vs
                        if current_vs:
                            self.view_states[tab_id] = current_vs
                        tot_pg = self._ekstrak_total_records_open(res_pg.text)
                        if tot_pg is not None:
                            total_rec_open = tot_pg
                            max_pages_open = min(self.get_max_pages_open(), (total_rec_open + rpp_open - 1) // rpp_open)

                        baris_pg_raw, ids_pg = self._ekstrak_baris_open_dari_ajax_page(res_pg.text)
                        if not baris_pg_raw or not ids_pg:
                            if is_slow_now:
                                self._rage_host_has_more[host_key] = False
                            self._pagination_cooldown_until[queue_key] = time.time() + 2.0
                            break
                        unclaimed_pg = self._hitung_tiket_belum_terklaim(ids_pg, exclude_tab_id=tab_id, lease_detik=lease_open_now)
                        if unclaimed_pg:
                            ada_aktivitas_antrian = True
                            self._pagination_cooldown_until[queue_key] = 0.0
                        sig_pg = tuple(sorted(ids_pg))
                        if sig_pg in seen_page_sigs:
                            if is_slow_now:
                                self._rage_host_has_more[host_key] = False
                            break
                        seen_page_sigs.add(sig_pg)
                        jumlah_baris_raw_hal = len(baris_pg_raw)
                        baris_halaman_aktif = _urutkan_baris_halaman(baris_pg_raw)

                    if pg_lock_held is not None:
                        try:
                            pg_lock_held.release()
                        except Exception:
                            pass
                        pg_lock_held = None

                    if (not kena_rto_siklus) and self.tiket_terakhir_diambil.get(tab_id) is None:
                        hw_chk_end = self.hasil_worker.get(tab_id)
                        st_end_txt = str(hw_chk_end.get("standby", "")) if isinstance(hw_chk_end, dict) else ""
                        if (not ada_tiket_diproses) or (
                            isinstance(hw_chk_end, dict)
                            and "standby" in hw_chk_end
                            and ("Menunggu respon" in st_end_txt or "Memindai Hal." in st_end_txt)
                        ):
                            self.worker_state[tab_id] = "red"
                            self.hasil_worker[tab_id] = {"standby": "Area bersih. Monitoring dilanjutkan..."}
                else:
                    if status_q == "EMPTY":
                        self._sinkronkan_tiket_open_hilang(queue_key, set(), total_baris_halaman=0)
                        if is_slow_now:
                            self._rage_host_has_more[host_key] = False
                    self.worker_state[tab_id] = "red"
                    self.hasil_worker[tab_id] = {"standby": "Area bersih. Monitoring dilanjutkan..."}
            except Exception as e:
                self.catat_error_log(f"NODE{tab_id}_OPEN", f"{base_url}/{app_name}: {e}")
                self._catat_kesehatan_link(url_queue, sukses=False, err_msg=str(e), is_ekstrak=False)
                self.catat_history("RTO", f"N-{tab_id}", host_key, self._format_pesan_error_node(e, base_url))
                self.after(0, self._sinkronkan_badge_link_health)
                kena_rto_siklus = True
                streak_baru = int(self.worker_rto_streak.get(tab_id, 0) or 0) + 1
                self.worker_rto_streak[tab_id] = streak_baru
                if is_slow_now or self.is_antre_per_ip():
                    # Khusus Mode MIDDLE & RAGE: jeda napas per-IP server (4-8 dtk) & TANPA efek domino membangunkan node lain
                    host_streak = int(self._rage_host_rto_streak.get(host_key, 0) or 0) + 1
                    self._rage_host_rto_streak[host_key] = host_streak
                    jeda_bo_host = min(8.0, 4.0 + 1.5 * (host_streak - 1))
                    self._rage_host_backoff_until[host_key] = time.time() + jeda_bo_host
                    self.worker_cooldown_until[tab_id] = time.time() + jeda_bo_host
                    self.worker_state[tab_id] = "orange"
                    self.hasil_worker[tab_id] = {"error": self._format_pesan_error_node(e, base_url)}
                else:
                    self.worker_cooldown_until[tab_id] = time.time() + min(5.0, 1.5 * streak_baru)
                    self.worker_state[tab_id] = "orange"
                    self.hasil_worker[tab_id] = {"error": self._format_pesan_error_node(e, base_url)}
                    # Begitu node ini RTO, segera bangunkan node sehat lain agar langsung cek antrian OPEN
                    self._bangunkan_worker_open(exclude_tab_id=tab_id, maksimal=4)

            if pg_lock_held is not None:
                try:
                    pg_lock_held.release()
                except Exception:
                    pass
                pg_lock_held = None

            # Polling adaptif (Scout pengintai cepat + Standby Reserve hemat CPU/server)
            if is_slow_now or self.is_antre_per_ip():
                if kena_rto_siklus:
                    host_streak_now = int(self._rage_host_rto_streak.get(host_key, 1) or 1)
                    jeda_poll = min(15.0, 6.0 + 3.0 * (host_streak_now - 1))
                else:
                    jeda_poll = 5.0 if ada_aktivitas_antrian else 6.0
            else:
                if kena_rto_siklus:
                    jeda_poll = min(5.0, 1.5 * int(self.worker_rto_streak.get(tab_id, 1) or 1))
                else:
                    import random
                    poll_cfg_open = self.get_polling_intervals()
                    if ada_aktivitas_antrian:
                        base_jeda = poll_cfg_open["open_busy"]
                        jeda_poll = base_jeda + random.uniform(0.03, 0.15)
                    elif self._apakah_node_scout_open(tab_id, queue_key, max_scouts=2):
                        # Node Scout: tetap memantau secepat preset (0.5s - 1.0s) agar tidak kalah cepat ambil CO
                        base_jeda = poll_cfg_open["open_idle"]
                        jeda_poll = base_jeda + random.uniform(0.05, 0.22)
                    else:
                        # Node Standby Reserve: berjaga santai & langsung bangun 0 ms saat Scout melihat CO baru
                        base_jeda = max(3.0, float(poll_cfg_open["open_idle"]) * 3.0)
                        jeda_poll = base_jeda + random.uniform(0.15, 0.65)
            ev_wake.wait(timeout=jeda_poll)
            ev_wake.clear()

    def masuk_ke_halaman_detail(self, session_worker, url_queue, no_komplain, id_link_tiket, tab_id, base_url, app_name, skip_reset=False, vs_override=None, mode_cepat=False, timeout_override=None, page_first=0, page_rpp=10):
        try:
            http_timeout = timeout_override if timeout_override is not None else self.get_http_timeout(min_read_sec=10 if mode_cepat else 15)
            headers_ajax = {'Faces-Request': 'partial/ajax', 'X-Requested-With': 'XMLHttpRequest', 'Referer': url_queue}

            def cari_id_link_segar(html_list, target_no):
                if not html_list or not target_no:
                    return None
                raw_s = str(html_list)
                if "<partial-response" in raw_s.lower():
                    blocks = re.findall(r'<!\[CDATA\[(.*?)\]\]>', raw_s, re.DOTALL)
                    frag_cd = "\n".join(b for b in blocks if "<tr" in b.lower() or "<a" in b.lower())
                    frag = f"<table><tbody>{frag_cd}</tbody></table>" if frag_cd else raw_s
                else:
                    m_tb = (
                        re.search(r'<tbody\b[^>]*ui-datatable-data[^>]*>.*?</tbody>', raw_s, re.IGNORECASE | re.DOTALL)
                        or re.search(r'<tbody\b[^>]*>.*?</tbody>', raw_s, re.IGNORECASE | re.DOTALL)
                    )
                    frag = f"<table>{m_tb.group(0)}</table>" if m_tb else raw_s
                try:
                    s_list = BeautifulSoup(frag, 'lxml')
                except Exception:
                    s_list = BeautifulSoup(frag, 'html.parser')
                tgt_s = str(target_no).strip()
                for a_t in s_list.find_all('a'):
                    if a_t.get_text(strip=True) == tgt_s and a_t.get('id'):
                        return a_t.get('id')
                return None

            def kirim_klik_tiket(vs_pakai, link_id_pakai):
                form_id_p = link_id_pakai.split(':')[0] if link_id_pakai and ':' in link_id_pakai else 'form'
                payload_klik = {
                    'javax.faces.partial.ajax': 'true',
                    'javax.faces.source': link_id_pakai,
                    'javax.faces.partial.execute': '@all',
                    'javax.faces.partial.render': '@all',
                    form_id_p: form_id_p,
                    'javax.faces.ViewState': vs_pakai
                }
                if link_id_pakai:
                    payload_klik[link_id_pakai] = link_id_pakai
                return session_worker.post(url_queue, data=payload_klik, headers=headers_ajax, timeout=http_timeout)

            def ekstrak_url_redirect(resp_text):
                if resp_text and "redirect" in resp_text.lower():
                    m_r = re.search(r'<redirect\s+url=["\']([^"\']+)["\']', resp_text, re.IGNORECASE)
                    if m_r:
                        return m_r.group(1).replace('&amp;', '&')
                return None

            def reset_dan_klik_berdasarkan_no(vs_fallback):
                res_rst = session_worker.get(url_queue, timeout=http_timeout)
                if res_rst.status_code != 200 or self._cek_halaman_login(res_rst):
                    return None, None, vs_fallback
                vs_f = self.extract_viewstate(res_rst.text) or vs_fallback
                if vs_f:
                    self.view_states[tab_id] = vs_f
                link_f = cari_id_link_segar(res_rst.text, no_komplain)
                if (not link_f) and int(page_first or 0) > 0:
                    meta_rst = self._ekstrak_meta_tabel_open(res_rst.text)
                    if meta_rst and meta_rst.get('dt_id'):
                        rpp_use = max(10, int(page_rpp or 10))
                        pf_base = int(page_first)
                        kandidat_firsts = [pf_base]
                        if pf_base - rpp_use > 0:
                            kandidat_firsts.append(pf_base - rpp_use)
                        kandidat_firsts.append(pf_base + rpp_use)
                        for f_try in kandidat_firsts:
                            try:
                                r_pg_try, vs_pg_try = self._kirim_page_open(
                                    session_worker, url_queue, meta_rst, vs_f,
                                    first_idx=f_try, rows_per_page=rpp_use, http_timeout=http_timeout
                                )
                                vs_f = vs_pg_try or vs_f
                                if vs_f:
                                    self.view_states[tab_id] = vs_f
                                link_f = cari_id_link_segar(r_pg_try.text, no_komplain)
                                if link_f:
                                    break
                            except Exception:
                                break
                if not link_f:
                    return None, None, vs_f
                res_p2 = kirim_klik_tiket(vs_f, link_f)
                return res_p2, ekstrak_url_redirect(res_p2.text), vs_f

            # =========================================================
            # 1 & 2. KLIK AJAX TANPA DOUBLE-GET + RETRY CARI ULANG LINK BY NO_KOMPLAIN
            # =========================================================
            current_vs = vs_override or self.view_states.get(tab_id)
            url_detail = None
            if skip_reset and current_vs and id_link_tiket:
                res_post = kirim_klik_tiket(current_vs, id_link_tiket)
                url_detail = ekstrak_url_redirect(res_post.text)
                if not url_detail:
                    res_post, url_detail, current_vs = reset_dan_klik_berdasarkan_no(current_vs)
            else:
                res_post, url_detail, current_vs = reset_dan_klik_berdasarkan_no(current_vs)

            if not url_detail:
                return "(Gagal memuat detail: server tidak redirect ke halaman detail)", None, None, {}, None, "", "", None, {}

            # =========================================================
            # 3. GET HALAMAN DETAIL + VALIDASI BUKAN SALAH BARIS / LOGIN
            # =========================================================
            def ambil_dan_cek_detail(u_det):
                u_full = f"{base_url}{u_det}" if not u_det.startswith('http') else u_det
                r_det = session_worker.get(u_full, timeout=http_timeout)
                return r_det, r_det.text, r_det.url

            res_detail, html_detail, url_action_post = ambil_dan_cek_detail(url_detail)
            if res_detail.status_code != 200 or self._cek_halaman_login(res_detail):
                return "(Gagal memuat detail: sesi habis atau HTTP tidak valid)", None, None, {}, None, "", "", None, {}
            if ("detail_complaint" not in str(url_action_post).lower()) and ("deskripsi masalah" not in html_detail.lower()):
                return "(Gagal memuat detail: halaman detail tidak valid)", None, None, {}, None, "", "", None, {}

            # Jika indeks baris sempat bergeser sehingga terbuka CO lain, retry 1x berdasarkan no_komplain eksak
            no_k_str = str(no_komplain or "").strip().upper()
            if len(no_k_str) >= 6 and ("no. komplain" in html_detail.lower()) and (no_k_str not in html_detail.upper()):
                _, url_detail_retry, current_vs = reset_dan_klik_berdasarkan_no(current_vs)
                if not url_detail_retry:
                    return "(Gagal memuat detail: baris CO bergeser saat retry)", None, None, {}, None, "", "", None, {}
                res_detail, html_detail, url_action_post = ambil_dan_cek_detail(url_detail_retry)
                if (
                    res_detail.status_code != 200
                    or self._cek_halaman_login(res_detail)
                    or (("detail_complaint" not in str(url_action_post).lower()) and ("deskripsi masalah" not in html_detail.lower()))
                    or (("no. komplain" in html_detail.lower()) and (no_k_str not in html_detail.upper()))
                ):
                    return "(Gagal memuat detail: nomor CO di halaman detail tidak cocok)", None, None, {}, None, "", "", None, {}

            try:
                soup = BeautifulSoup(html_detail, 'lxml')
            except Exception:
                soup = BeautifulSoup(html_detail, 'html.parser')

            vs_baru = self.extract_viewstate(html_detail) or current_vs
            if vs_baru: self.view_states[tab_id] = vs_baru

            # =========================================================
            # --- EKSTRAK DESKRIPSI (METODE SUPER ROBUST / SAPU JAGAT) ---
            # =========================================================
            deskripsi = ""
            for title in soup.find_all(lambda t: t.name in ['span', 'div', 'td'] and 'deskripsi masalah' in t.get_text(strip=True).lower()):
                titlebar = title.find_parent('div', class_=re.compile('titlebar|header', re.I))
                if titlebar:
                    content = titlebar.find_next_sibling('div', class_=re.compile('content', re.I))
                    if content: deskripsi = content.get_text(separator=' ', strip=True); break
                tr = title.find_parent('tr')
                if tr:
                    next_tr = tr.find_next_sibling('tr')
                    if next_tr: deskripsi = next_tr.get_text(separator=' ', strip=True); break
                        
            # Jika struktur HTML diubah, libas dengan teks murni
            if not deskripsi or len(deskripsi) < 5:
                teks_halaman = soup.get_text(separator='||')
                match_plain = re.search(r'Deskripsi\s*Masalah\|+(.*?)\|+(?:Informasi\s*Komplain|Aktifitas|Status|Panjang\s*deskripsi)', teks_halaman, re.IGNORECASE | re.DOTALL)
                if match_plain: deskripsi = match_plain.group(1).replace('||', ' ').strip()
            
            if deskripsi: deskripsi = re.sub(r'\s+', ' ', deskripsi)
            if not deskripsi or len(deskripsi) < 3: deskripsi = "(Deskripsi tidak terdeteksi)"

            # =========================================================
            # --- EKSTRAK AKTIVITAS & RIWAYAT REOPEN (Lewati saat mode_cepat OPEN) ---
            # =========================================================
            pengambil = ""
            riwayat_reopen = {
                'pic_lama': '',
                'jawaban_lama': '(Tidak ada rekam jejak solusi)',
                'pembuka': '',
                'alasan_reopen': deskripsi,
                'tanggal_buat': ''
            }
            
            if not mode_cepat:
                hyphenates = soup.find_all('span', class_=re.compile('hyphenate', re.I))
                for hyp in hyphenates:
                    isi = re.sub(r'\s+', ' ', hyp.get_text(separator=" ", strip=True))
                    if not isi: continue
                    
                    if "diambil oleh" in isi.lower():
                        m = re.search(r'diambil oleh\s+(.+?)\s+dan', isi, re.IGNORECASE)
                        if m: pengambil = m.group(1).strip()
                    elif "diselesaikan oleh" in isi.lower():
                        m = re.search(r'diselesaikan oleh\s+([^.]+)', isi, re.IGNORECASE)
                        if m: 
                            pengambil = m.group(1).strip()
                            riwayat_reopen['pic_lama'] = pengambil
                    elif "dibuka kembali oleh" in isi.lower():
                        m = re.search(r'dibuka kembali oleh\s+([^.]+)', isi, re.IGNORECASE)
                        if m: riwayat_reopen['pembuka'] = m.group(1).strip()
                    elif "dibuka kembali karena" in isi.lower():
                        m = re.search(r'dibuka kembali karena\s*(.*)', isi, re.IGNORECASE)
                        if m: 
                            r = m.group(1).strip()
                            if r.endswith('.'): r = r[:-1].strip()
                            riwayat_reopen['alasan_reopen'] = r
                    elif not isi.lower().startswith('komplain'):
                        riwayat_reopen['jawaban_lama'] = isi

                if not pengambil:
                    match_report = re.search(r'id=["\'][^"\']*reportNameId["\'][^>]*>(.*?)<\/span>', html_detail, re.IGNORECASE | re.DOTALL)
                    if match_report: pengambil = match_report.group(1).strip()
                    
                if not riwayat_reopen['pembuka']:
                    m_reopen = re.search(r'Komplain dibuka kembali oleh\s+([^.]+)', html_detail, re.IGNORECASE)
                    if m_reopen: riwayat_reopen['pembuka'] = m_reopen.group(1).strip()
                    
                if riwayat_reopen['alasan_reopen'] == deskripsi or not riwayat_reopen['alasan_reopen']:
                    teks_halaman = soup.get_text(separator='\n')
                    match_alasan = re.search(r'dibuka kembali karena\s*([^\n]+)', teks_halaman, re.IGNORECASE)
                    if match_alasan:
                        alasan = match_alasan.group(1).strip()
                        if alasan.endswith('.'): alasan = alasan[:-1].strip()
                        riwayat_reopen['alasan_reopen'] = alasan

                match_tgl = re.search(r'Tanggal Buat.*?(\d{2}-[A-Za-z]{3}-\d{4}\s\d{2}:\d{2}:\d{2})', soup.get_text(separator=' '), re.IGNORECASE)
                if match_tgl:
                    riwayat_reopen['tanggal_buat'] = match_tgl.group(1)

            # =========================================================
            # --- EKSTRAKSI LAMPIRAN ---
            # =========================================================
            url_lampiran = self._ekstrak_info_lampiran_dari_soup(soup, url_action_post, base_url, tab_id)

            # =========================================================
            # --- EKSTRAK LOKASI RELASI ASAL ---
            # =========================================================
            lokasi_relasi_asal = self._ekstrak_lokasi_relasi_asal_dari_soup(soup, html_detail)

            # =========================================================
            # --- EKSTRAKSI TOMBOL ACTION (AMBIL/TUTUP) ---
            # =========================================================
            dynamic_ambil_id, render_target, extra_fields = self._ekstrak_tombol_ambil_dari_soup(soup)
                        
            return deskripsi, dynamic_ambil_id, render_target, extra_fields, url_action_post, lokasi_relasi_asal, pengambil, url_lampiran, riwayat_reopen
        except Exception as e:
            return f"(Gagal memuat detail: {str(e)})", None, None, {}, None, "", "", None, {}

    def klik_ambil(self, tab_id, no_komplain):
        with self.lock_tiket:
            data_now = self.hasil_worker.get(tab_id)
            if isinstance(data_now, dict) and data_now.get("no_komplain") == no_komplain and data_now.get("detail_loading"):
                # Pre-click saat Tahap 1 masih memuat detail: antrekan agar otomatis terambil begitu Tahap 2 selesai
                self._open_auto_ambil_user.add(no_komplain)
                frame_n = getattr(self, "card_frames", {}).get(tab_id)
                refs = getattr(frame_n, "_open_card_refs", None) if frame_n is not None else None
                if isinstance(refs, dict) and refs.get("no_komplain") == no_komplain:
                    btn_a = refs.get("btn_ambil")
                    if btn_a is not None and btn_a.winfo_exists():
                        btn_a.configure(text="⚡ ANTRE AMBIL", fg_color=self.COLOR_WARNING, text_color="black", hover_color="#ffe299")
                self.after(0, lambda k=no_komplain: self.tampilkan_toast_kecil(
                    f"CO {k} diantrekan — otomatis diambil begitu detail siap!", 2000, "warning"
                ))
                return
            if tab_id in self.tap_sedang_proses:
                return
            self.tap_sedang_proses.add(tab_id)
            self._open_auto_ambil_user.discard(no_komplain)

        data_tiket = dict(self.hasil_worker.get(tab_id, {}))
        # Tahan kartu tetap tampil dengan indikator "Mengambil..." agar animasi in-card (✓ / ✕ / shake) mulus
        self._animating_open_nodes[tab_id] = -1
        def _set_btn_taking(tid=tab_id):
            try:
                frm_t = getattr(self, "card_frames", {}).get(tid)
                refs_t = getattr(frm_t, "_open_card_refs", None) if frm_t is not None else None
                if isinstance(refs_t, dict):
                    b_a = refs_t.get("btn_ambil")
                    if b_a is not None and b_a.winfo_exists():
                        b_a.configure(text="Mengambil...", state="disabled", fg_color=theme.T["WARNING"], text_color=theme.T["TEXT_ON_SOLID"])
            except Exception:
                pass
        self.after(0, _set_btn_taking)

        t_ek_a = self.get_timeout_ekstrak_detik()
        if self.is_antre_per_ip() or t_ek_a >= 30:
            self.hasil_worker[tab_id] = {"standby": f"⏳ Mengambil CO {no_komplain} (sabar s/d {t_ek_a} dtk)..."}
        else:
            self.hasil_worker[tab_id] = {"standby": f"Eksekusi penguncian tiket {no_komplain}..."}

        t = threading.Thread(target=self._proses_ambil, args=(tab_id, no_komplain, data_tiket), daemon=True)
        t.start()

    def klik_ambil_reopen(self, no_komplain):
        with self.lock_tiket:
            if not hasattr(self, "_reopen_taking_set") or self._reopen_taking_set is None:
                self._reopen_taking_set = set()
            if no_komplain in self._reopen_taking_set:
                return
            self._reopen_taking_set.add(no_komplain)

        data_tiket = dict(self.tiket_reopen_aktif.get(no_komplain, {}))
        data_tiket['tab_id'] = 10
        data_tiket['is_reopen'] = True

        t = threading.Thread(target=self._proses_ambil, args=(None, no_komplain, data_tiket), daemon=True)
        t.start()

    def _proses_ambil(self, tab_id, no_komplain, data_tiket):
        is_reopen = bool(data_tiket.get('is_reopen'))
        try:
            detail_url = str(data_tiket.get('detail_url') or '').strip()

            # Tentukan server (base_url, app_name): prioritaskan detail_url agar REOPEN tidak gagal walau tab11 kosong/beda server
            base_url, app_name = self._parse_server_dari_url(detail_url)
            if not base_url:
                fallback_url = (
                    (self.config_data.get(f"tab{tab_id}", "") if tab_id is not None else "")
                    or self.config_data.get("tab10", "")
                    or self.config_data.get("tab1", "")
                )
                base_url, app_name = self._parse_server_dari_url(fallback_url)

            if not base_url or not app_name:
                self.after(0, lambda k=no_komplain: self.tampilkan_toast_kecil(f"URL server untuk CO {k} tidak ditemukan.", 3000, "error"))
                return

            ambil_id = data_tiket.get('ambil_id')
            render_target = data_tiket.get('render_target')
            extra_fields = dict(data_tiket.get('extra_fields') or {})
            url_action = detail_url if detail_url else f"{base_url}/{app_name}/complaint/detail_complaint.xhtml"

            log_sebelum = []
            session = None
            current_vs = None
            lock_srv = None
            anim_triggered = {"done": False}

            def lapor_keduluan(nama_pic="PIC lain"):
                nm_clean = str(nama_pic or "PIC lain").strip()
                kd_s = str(data_tiket.get("kode_toko") or "").strip()
                cab_s = str(data_tiket.get("cabang_relasi") or "").strip()
                sub_s = f"{kd_s} ({cab_s})" if (kd_s and cab_s and cab_s != kd_s) else (kd_s or "-")
                self.catat_history("DULUAN", no_komplain, sub_s, f"Sudah diambil oleh {nm_clean}")
                if (tab_id is not None) and (not is_reopen):
                    anim_triggered["done"] = True
                    self.after(0, lambda t=tab_id, nm=nm_clean: self._mainkan_animasi_kartu_inline(t, "stolen", extra_text=f"Diambil {nm}"))
                lj_s = "REOPEN" if is_reopen else "CO"
                self.after(0, lambda k=no_komplain, nm=nm_clean, lj=lj_s: self.tampilkan_toast_kecil(f"{lj} {k} keduluan diambil {nm}", 3500, "error", besar=True))

            def sukses_ambil_ke_inprogress(nama_pengambil_ok):
                data_tiket['pengambil'] = re.sub(r'\s+dan\s+sedang.*', '', str(nama_pengambil_ok or self.nama_user), flags=re.IGNORECASE).strip() or self.nama_user
                if data_tiket.get('detail_url'):
                    data_tiket['detail_url'] = re.sub(r'status=(?:1|5)\b', 'status=2', data_tiket['detail_url'])
                if isinstance(data_tiket.get('url_lampiran'), dict) and data_tiket['url_lampiran'].get('url'):
                    data_tiket['url_lampiran'] = dict(data_tiket['url_lampiran'])
                    data_tiket['url_lampiran']['url'] = re.sub(r'status=(?:1|5)\b', 'status=2', data_tiket['url_lampiran']['url'])

                # Pastikan CO yang di-REOPEN dilepas dari blacklist resolved agar tidak dihapus ulang oleh Node 10
                self.tiket_resolved_blacklist.discard(no_komplain)
                with self.lock_tiket:
                    self.tiket_diabaikan.discard(no_komplain)
                    self.tiket_diabaikan.discard(f"OPN_{no_komplain}")

                data_tiket["waktu_ambil_ts"] = time.time()
                self.tiket_inprogress_aktif[no_komplain] = data_tiket
                if data_tiket.get("deskripsi") and not str(data_tiket.get("deskripsi")).startswith("(Gagal memuat detail:"):
                    self._inprogress_detail_cache[no_komplain] = {
                        "deskripsi": data_tiket.get("deskripsi", ""),
                        "detail_url": data_tiket.get("detail_url"),
                        "lokasi_relasi": data_tiket.get("lokasi_relasi_asal", ""),
                        "pengambil": data_tiket.get("pengambil", ""),
                        "url_lampiran": data_tiket.get("url_lampiran"),
                    }
                self.after(0, lambda k=no_komplain: self._render_satu_kartu_inprogress_instan(k, highlight_baru=True))
                label_jenis = "REOPEN" if is_reopen else "CO"
                kd_a = str(data_tiket.get("kode_toko") or "").strip()
                cab_a = str(data_tiket.get("cabang_relasi") or "").strip()
                sub_a = f"{kd_a} ({cab_a})" if (kd_a and cab_a and cab_a != kd_a) else (kd_a or "-")
                bot_tag = f" [Bot {data_tiket.get('trigger_bot')}]" if data_tiket.get("trigger_bot") else ""
                node_tag = f" (N-{tab_id})" if tab_id is not None else " (REOPEN)"
                self.catat_history("AMBIL", no_komplain, sub_a, f"Berhasil diamankan ke INPROGRESS{bot_tag}{node_tag}")
                if (tab_id is not None) and (not is_reopen):
                    anim_triggered["done"] = True
                    self.after(0, lambda t=tab_id, k=no_komplain: self._mainkan_animasi_kartu_inline(t, "taken", extra_text=k))
                self.after(0, lambda k=no_komplain, lj=label_jenis: self.tampilkan_toast_kecil(f"{lj} {k} berhasil diamankan!", 3500, "success", besar=True))
                if is_reopen:
                    self.after(0, lambda k=no_komplain: self._hapus_kartu_reopen(k))
                    self._force_reopen_check = True
                    if hasattr(self, '_radar_wakeup_event') and self._radar_wakeup_event is not None:
                        self._radar_wakeup_event.set()

                trigger_bot = data_tiket.get("trigger_bot")
                trigger_source = str(data_tiket.get("trigger_source") or "").strip().lower()
                custom_data = data_tiket.get("custom_data") or {}
                ar_aktif = False
                template = ""
                m_val, d_val = "0", "0"

                if trigger_source == "custom" or (not trigger_source and isinstance(custom_data, dict) and custom_data):
                    ar_aktif = bool(custom_data.get("ar_aktif", False))
                    template = str(custom_data.get("template", "") or "").strip()
                    m_val = str(custom_data.get("menit", "0") or "0").strip()
                    d_val = str(custom_data.get("detik", "0") or "0").strip()
                elif trigger_source == "prodmast" or (not trigger_source and trigger_bot == "PRODMAST"):
                    ar_aktif = bool(self.config_data.get("ar_prodmast_aktif", False))
                    template = str(self.config_data.get("ar_prodmast_template", "") or "").strip()
                    m_val = str(self.config_data.get("ar_prodmast_menit", "0") or "0").strip()
                    d_val = str(self.config_data.get("ar_prodmast_detik", "0") or "0").strip()
                elif trigger_source == "vip" or (not trigger_source and trigger_bot == "VIP"):
                    ar_aktif = bool(self.config_data.get("ar_vip_aktif", False))
                    template = str(self.config_data.get("ar_vip_template", "") or "").strip()
                    m_val = str(self.config_data.get("ar_vip_menit", "0") or "0").strip()
                    d_val = str(self.config_data.get("ar_vip_detik", "0") or "0").strip()
                elif trigger_source == "target" or (not trigger_source and trigger_bot == "TARGET"):
                    ar_aktif = bool(self.config_data.get("ar_biasa_aktif", False))
                    template = str(self.config_data.get("ar_biasa_template", "") or "").strip()
                    m_val = str(self.config_data.get("ar_biasa_menit", "0") or "0").strip()
                    d_val = str(self.config_data.get("ar_biasa_detik", "0") or "0").strip()

                if trigger_bot:
                    limit_waktu = int(self.config_data.get("auto_skip_detik", 180))
                    waktu_masuk = data_tiket.get("waktu_masuk", time.time())
                    detik_berjalan = int(time.time() - waktu_masuk)
                    sisa_detik = max(0, limit_waktu - detik_berjalan)
                    m_sisa, s_sisa = divmod(sisa_detik, 60)

                    lok_asli = data_tiket.get('lokasi_asli', '')
                    parts = lok_asli.split('-')
                    kode = data_tiket.get('kode_toko', '')
                    cabang = parts[-1].strip() if len(parts) > 1 else 'UNKNOWN'
                    nama_toko = lok_asli.replace(kode, '').replace(cabang, '').replace('-', '').strip()
                    if not nama_toko:
                        nama_toko = "TIDAK DIKETAHUI"

                    data_log_baru = {
                        "no_komplain": no_komplain,
                        "waktu": time.strftime("%Y-%m-%d %H:%M:%S"),
                        "tipe_bot": trigger_bot,
                        "kode_toko": kode,
                        "nama_toko": nama_toko,
                        "cabang": cabang,
                        "deskripsi": data_tiket.get('deskripsi', ''),
                        "solusi": template if (ar_aktif and template) else "(Menunggu / Eksekusi Manual)",
                        "sisa_waktu": f"{m_sisa:02d}:{s_sisa:02d}"
                    }
                    self.after(0, lambda d=data_log_baru: self.simpan_log_bot(d))

                if ar_aktif and template:
                    def trigger_auto_res():
                        try:
                            import inprogres
                            handler = inprogres.InprogressHandler(self)
                            handler.atur_pending(no_komplain, template, data_tiket, m_val, d_val, is_auto_bot=True)
                        except Exception as e:
                            print("Gagal Auto Resolved Kategori:", e)
                    self.after(1500, trigger_auto_res)

            def muat_halaman_ambil_segar(sesi_pakai):
                """GET halaman detail segar untuk memperoleh ViewState, tombol Ambil, dan daftar log lama."""
                t_det = self.get_http_timeout(min_read_sec=15)
                r_det = sesi_pakai.get(url_action, timeout=t_det)
                if self._cek_halaman_login(r_det):
                    self._lakukan_login_http(sesi_pakai, base_url, app_name)
                    r_det = sesi_pakai.get(url_action, timeout=t_det)
                try:
                    s_det = BeautifulSoup(r_det.text, 'lxml')
                except Exception:
                    s_det = BeautifulSoup(r_det.text, 'html.parser')
                vs_f = self.extract_viewstate(r_det.text)
                a_id, r_tgt, ex_f = self._ekstrak_tombol_ambil_dari_soup(s_det)
                logs_prev = self._ekstrak_daftar_pengambil_log(r_det.text)
                return r_det.url, s_det, r_det.text, vs_f, a_id, r_tgt, ex_f, logs_prev

            def cari_pengambil_baru(logs_sesudah, logs_sebelum):
                """Bandingkan daftar log sebelum & sesudah POST untuk menangkap HANYA pengambil baru (bukan PIC lama REOPEN)."""
                if not logs_sesudah:
                    return []
                if not logs_sebelum:
                    return list(logs_sesudah)
                # Jika jumlah bertambah di depan (urutan terbaru di atas) atau di belakang (terbaru di bawah)
                if len(logs_sesudah) > len(logs_sebelum):
                    selisih = len(logs_sesudah) - len(logs_sebelum)
                    if logs_sesudah[selisih:] == logs_sebelum:
                        return logs_sesudah[:selisih]
                    if logs_sesudah[:len(logs_sebelum)] == logs_sebelum:
                        return logs_sesudah[len(logs_sebelum):]
                # Fallback multiset diff (pertahankan urutan kemunculan)
                sisa_lama = list(logs_sebelum)
                baru_list = []
                for nm in logs_sesudah:
                    if nm in sisa_lama:
                        sisa_lama.remove(nm)
                    else:
                        baru_list.append(nm)
                return baru_list

            try:
                if is_reopen:
                    # Untuk REOPEN wajib pakai sesi terisolasi + GET detail segar (karena sesi Node 11-15 belum pernah membuka detail_url & ViewState Node 10 sudah berubah)
                    session, lock_srv = self._dapatkan_sesi_terisolasi(base_url, app_name, force_relogin=False)
                else:
                    session = self.sessions.get(tab_id)
                    current_vs = self.view_states.get(tab_id)
                    if not ambil_id or not session:
                        self.klik_skip(tab_id, no_komplain)
                        return

                def jalankan_post_ambil():
                    nonlocal url_action, current_vs, ambil_id, render_target, extra_fields, log_sebelum

                    if is_reopen:
                        url_action, soup_fresh, html_fresh, vs_f, a_id_f, r_tgt_f, ex_f, log_sebelum = muat_halaman_ambil_segar(session)
                        if vs_f:
                            current_vs = vs_f
                        if a_id_f:
                            ambil_id = a_id_f
                            render_target = r_tgt_f
                            extra_fields = ex_f
                        else:
                            # Tombol Ambil sudah tidak ada di halaman segar -> cek apakah statusnya sudah INPROGRESS oleh kita atau orang lain
                            st_up = html_fresh.upper()
                            if "INPROGRESS" in st_up or "IN PROGRESS" in st_up:
                                if log_sebelum and self._nama_cocok_user_login(log_sebelum[0]):
                                    sukses_ambil_ke_inprogress(log_sebelum[0])
                                    return
                                if log_sebelum and self._nama_cocok_user_login(log_sebelum[-1]):
                                    sukses_ambil_ke_inprogress(log_sebelum[-1])
                                    return
                                nm_terakhir = log_sebelum[0] if log_sebelum else "PIC lain"
                                lapor_keduluan(nm_terakhir)
                                return
                            self.after(0, lambda k=no_komplain: self.tampilkan_toast_kecil(f"Tombol Ambil REOPEN {k} tidak ditemukan di server.", 3500, "error", besar=True))
                            return

                    if not ambil_id or not current_vs:
                        self.after(0, lambda k=no_komplain: self.tampilkan_toast_kecil(f"Gagal mengambil CO {k} (ViewState/Tombol tidak valid)", 3500, "error", besar=True))
                        return

                    def kirim_post_ambil_sekali(a_id_p, r_tgt_p, ex_p, vs_p, u_act_p):
                        f_id_p = a_id_p.split(':')[0] if ':' in a_id_p else 'form'
                        pl_p = {
                            'javax.faces.partial.ajax': 'true',
                            'javax.faces.source': a_id_p,
                            'javax.faces.partial.execute': '@all',
                            'javax.faces.partial.render': r_tgt_p or '@all',
                            a_id_p: a_id_p,
                            f_id_p: f_id_p,
                        }
                        pl_p.update(ex_p or {})
                        pl_p['javax.faces.ViewState'] = vs_p
                        hdr_p = {
                            'Faces-Request': 'partial/ajax',
                            'X-Requested-With': 'XMLHttpRequest',
                            'Referer': u_act_p
                        }
                        t_post_a = self.get_http_timeout(min_read_sec=15)
                        r_p = session.post(u_act_p, data=pl_p, headers=hdr_p, timeout=t_post_a)
                        dlg_p = self.cari_dialog_yang_tampil(r_p.text)
                        l_ses = self._ekstrak_daftar_pengambil_log(r_p.text)
                        l_bar = cari_pengambil_baru(l_ses, log_sebelum)
                        return r_p, dlg_p, l_ses, l_bar

                    def bebaskan_open_jika_transient():
                        if not is_reopen:
                            with self.lock_tiket:
                                self.tiket_diabaikan.discard(f"OPN_{no_komplain}")

                    res, dialog_tampil, logs_sesudah, logs_baru = kirim_post_ambil_sekali(
                        ambil_id, render_target, extra_fields, current_vs, url_action
                    )

                    # Jika POST pertama pada OPEN tidak mengembalikan dialog (mis. ViewState sempat basi / sesi ter-reset):
                    # Segera muat ulang detail_url 1x dan retry POST Ambil secara otomatis!
                    if (not is_reopen) and (not dialog_tampil) and ("detail_complaint" in str(url_action or "").lower()):
                        try:
                            url_action, _, html_ref, vs_ref, a_id_ref, r_tgt_ref, ex_ref, logs_ref = muat_halaman_ambil_segar(session)
                            if a_id_ref and vs_ref:
                                log_sebelum = list(logs_ref)
                                ambil_id, render_target, extra_fields, current_vs = a_id_ref, r_tgt_ref, ex_ref, vs_ref
                                res, dialog_tampil, logs_sesudah, logs_baru = kirim_post_ambil_sekali(
                                    ambil_id, render_target, extra_fields, current_vs, url_action
                                )
                            else:
                                # Tombol Ambil memang sudah hilang di halaman segar -> cek apakah kita atau PIC lain yang mengambilnya
                                if logs_ref and any(self._nama_cocok_user_login(nm) for nm in logs_ref[:2]):
                                    nm_ok = next(nm for nm in logs_ref[:2] if self._nama_cocok_user_login(nm))
                                    sukses_ambil_ke_inprogress(nm_ok)
                                    return
                                if logs_ref:
                                    nm_lain = logs_ref[0]
                                    lapor_keduluan(nm_lain)
                                    return
                                if "INPROGRESS" in html_ref.upper() or "IN PROGRESS" in html_ref.upper():
                                    lapor_keduluan("PIC lain")
                                    return
                        except Exception:
                            pass

                    # Ekstrak pesan dialog jika ada
                    pesan_dialog = ""
                    if dialog_tampil:
                        try:
                            soup_res = BeautifulSoup(res.text, 'lxml')
                            pesan_dialog = self.ambil_pesan_dialog(soup_res, dialog_tampil) or ""
                        except Exception:
                            pesan_dialog = ""

                    # 1. Jika ada dialog sukses (bukan failed)
                    if dialog_tampil and 'failed' not in dialog_tampil.lower():
                        # Cari nama pengambil baru yang cocok dengan user login (bukan PIC lama dari riwayat REOPEN/Relasi!)
                        kandidat_ok = [nm for nm in (logs_baru or logs_sesudah) if self._nama_cocok_user_login(nm)]
                        if kandidat_ok:
                            sukses_ambil_ke_inprogress(kandidat_ok[0])
                        elif (not logs_baru) or ('success' in dialog_tampil.lower()):
                            # Server eksplisit menampilkan successDialog (aman untuk REOPEN maupun CO Relasi yg punya log PIC lama)
                            sukses_ambil_ke_inprogress(self.nama_user)
                        elif logs_baru:
                            nm_lain = logs_baru[0]
                            lapor_keduluan(nm_lain)
                        else:
                            sukses_ambil_ke_inprogress(self.nama_user)

                        if not is_reopen:
                            new_vs = self.extract_viewstate(res.text)
                            if new_vs:
                                self.view_states[tab_id] = new_vs
                        return

                    # 2. Jika dialog secara eksplisit 'failed'
                    if dialog_tampil and 'failed' in dialog_tampil.lower():
                        if pesan_dialog:
                            self.after(0, lambda k=no_komplain, m=pesan_dialog: self.tampilkan_toast_kecil(f"CO {k}: {m[:75]}", 3700, "error", besar=True))
                        elif logs_baru:
                            nm_lain = logs_baru[0]
                            lapor_keduluan(nm_lain)
                        else:
                            bebaskan_open_jika_transient()
                            self.after(0, lambda k=no_komplain: self.tampilkan_toast_kecil(f"Gagal mengambil CO {k} (ditolak server)", 3500, "error", besar=True))
                        return

                    # 3. Khusus REOPEN: jika respons POST tidak menampilkan dialog, verifikasi 1x lewat GET detail segar
                    if is_reopen:
                        _, _, html_ver, _, a_id_ver, _, _, logs_ver = muat_halaman_ambil_segar(session)
                        logs_ver_baru = cari_pengambil_baru(logs_ver, log_sebelum)
                        kandidat_ver_ok = [nm for nm in logs_ver_baru if self._nama_cocok_user_login(nm)]
                        if kandidat_ver_ok:
                            sukses_ambil_ke_inprogress(kandidat_ver_ok[0])
                            return
                        if not a_id_ver and ("INPROGRESS" in html_ver.upper() or "IN PROGRESS" in html_ver.upper()):
                            if logs_ver_baru:
                                lapor_keduluan(logs_ver_baru[0])
                            else:
                                sukses_ambil_ke_inprogress(self.nama_user)
                            return

                    # 4. Fallback standar untuk OPEN
                    if logs_baru:
                        nm_lain = logs_baru[0]
                        if self._nama_cocok_user_login(nm_lain):
                            sukses_ambil_ke_inprogress(nm_lain)
                        else:
                            lapor_keduluan(nm_lain)
                    elif (not is_reopen) and logs_sesudah:
                        nm_lain = logs_sesudah[0]
                        if self._nama_cocok_user_login(nm_lain):
                            sukses_ambil_ke_inprogress(nm_lain)
                        else:
                            lapor_keduluan(nm_lain)
                    else:
                        bebaskan_open_jika_transient()
                        self.after(0, lambda k=no_komplain: self.tampilkan_toast_kecil(f"Gagal mengambil CO {k} (respon server tidak jelas — silakan coba lagi)", 3500, "warning", besar=True))

                if lock_srv is not None:
                    with lock_srv:
                        jalankan_post_ambil()
                else:
                    jalankan_post_ambil()

            except Exception as exc_ambil:
                if not is_reopen:
                    with self.lock_tiket:
                        self.tiket_diabaikan.discard(f"OPN_{no_komplain}")
                    if tab_id is not None:
                        anim_triggered["done"] = True
                        self.after(0, lambda t=tab_id: self._mainkan_animasi_kartu_inline(t, "shake", extra_text="Gagal Ambil / RTO"))
                err_s = str(exc_ambil)[:60]
                self.after(0, lambda k=no_komplain, e=err_s: self.tampilkan_toast_kecil(f"Gagal mengambil CO {k}: {e}", 3500, "error", besar=True))
        finally:
            if is_reopen or tab_id is None:
                with self.lock_tiket:
                    if hasattr(self, "_reopen_taking_set") and isinstance(self._reopen_taking_set, set):
                        self._reopen_taking_set.discard(no_komplain)
            else:
                self.tiket_terakhir_diambil[tab_id] = None
                if not anim_triggered["done"]:
                    self.after(0, lambda t=tab_id: self._batal_animasi_node(t, refresh_slot=True))
                self.rendered_data[tab_id] = None
                if self.worker_paused.get(tab_id, False) or self.is_node_disabled(tab_id):
                    self.worker_state[tab_id] = "disabled"
                    self.hasil_worker[tab_id] = {"standby": "⏸ Node dinonaktifkan (OFF)."}
                else:
                    self.worker_state[tab_id] = "red"
                    self.hasil_worker[tab_id] = {"standby": "Area bersih. Monitoring dilanjutkan..."}
                with self.lock_tiket:
                    self.tap_sedang_proses.discard(tab_id)
                if not (self.worker_paused.get(tab_id, False) or self.is_node_disabled(tab_id)):
                    self._bangunkan_worker_open(target_tab_id=tab_id)

    def klik_skip(self, tab_id, no_komplain, is_auto=False):
        d_sk = dict(self.hasil_worker.get(tab_id) or {}) if isinstance(self.hasil_worker.get(tab_id), dict) else {}
        self._mainkan_animasi_kartu_inline(tab_id, "skip", extra_text=str(no_komplain or ""))

        kd_sk = str(d_sk.get("kode_toko") or "").strip()
        cab_sk = str(d_sk.get("cabang_relasi") or "").strip()
        sub_sk = f"{kd_sk} ({cab_sk})" if (kd_sk and cab_sk and cab_sk != kd_sk) else (kd_sk or f"N-{tab_id}")
        ket_sk = f"Auto-Skip waktu habis (N-{tab_id})" if is_auto else f"Di-skip manual (N-{tab_id})"
        self.catat_history("SKIP", no_komplain, sub_sk, ket_sk)

        with self.lock_tiket:
            self.tiket_diabaikan.add(f"OPN_{no_komplain}") 
            self.tiket_diabaikan.add(no_komplain)
            self._open_auto_ambil_user.discard(no_komplain)
            
        self.tiket_sedang_diedit.pop(tab_id, None) 
        self.tiket_terakhir_diambil[tab_id] = None 
        self.waktu_tiket_masuk.pop(tab_id, None)
        self.rendered_data[tab_id] = None
        self.ui_timer_labels.pop(tab_id, None)
        self.ui_umur_labels.pop(f"OPN_{tab_id}", None)
        self.worker_state[tab_id] = "red"
        self.hasil_worker[tab_id] = {"standby": "Area bersih. Monitoring dilanjutkan..."}
        self._bangunkan_worker_open(target_tab_id=tab_id)

    def _set_header_count_open(self, count_val):
        txt_c = str(int(count_val or 0))
        if getattr(self, '_last_hdr_open_txt', None) == txt_c:
            return
        self._last_hdr_open_txt = txt_c
        lbl = getattr(self, 'lbl_count_open', None)
        if lbl is not None and lbl.winfo_exists():
            lbl.configure(text=txt_c)
        self._sinkronkan_label_tab_compact("open", f"Open ({txt_c})")
        if getattr(self, "_notepad_visible", False):
            self._perbarui_angka_notepad()

    def _set_header_count_inprog(self, count_val):
        txt_c = str(int(count_val or 0))
        if getattr(self, '_last_hdr_inprog_txt', None) == txt_c:
            return
        self._last_hdr_inprog_txt = txt_c
        lbl = getattr(self, 'lbl_count_inprog', None)
        if lbl is not None and lbl.winfo_exists():
            lbl.configure(text=txt_c)
        self._sinkronkan_label_tab_compact("inprog", f"Inprog ({txt_c})")
        if getattr(self, "_notepad_visible", False):
            self._perbarui_angka_notepad()

    def _update_kartu_open_tahap2(self, tab_id, data, frame_node):
        """Perbarui kartu OPEN dari Tahap 1 (loading) ke Tahap 2 (siap) secara in-place tanpa berkedip."""
        refs = getattr(frame_node, "_open_card_refs", None)
        if not isinstance(refs, dict) or refs.get("no_komplain") != data.get("no_komplain"):
            return False

        # Jika kode toko atau status relasi cabang berubah (mis. G005 -> [G005] → TFHI), rebuild kartu agar akurat
        if (
            str(refs.get("kode_toko") or "").strip().upper() != str(data.get("kode_toko") or "").strip().upper()
            or str(refs.get("cabang_relasi") or "").strip().upper() != str(data.get("cabang_relasi") or "").strip().upper()
        ):
            return False

        try:
            card_w = refs.get("card")
            if card_w is not None and card_w.winfo_exists():
                card_w.configure(border_color=theme.T["BORDER_DEFAULT"])

            desc_box = refs.get("desc_box")
            if desc_box is not None and desc_box.winfo_exists():
                desk_t2 = str(data.get('deskripsi', '') or '').strip()
                est_b2 = max(1, (len(desk_t2) + 44) // 46) + desk_t2.count("\n")
                baris_t2 = min(4, max(2, est_b2))
                desc_box._theme_fg_token = "TEXT_SECONDARY"
                desc_box.configure(state="normal", text_color=theme.c("TEXT_SECONDARY"))
                try:
                    if isinstance(desc_box, tk.Text):
                        # tk.Text.configure(height=...) memakai satuan BARIS teks (bukan piksel!)
                        desc_box.configure(height=baris_t2)
                    elif hasattr(desc_box, "_textbox") and isinstance(desc_box._textbox, tk.Text):
                        desc_box._textbox.configure(height=baris_t2)
                except Exception:
                    pass
                desc_box.delete("1.0", "end")
                desc_box.insert("1.0", desk_t2)
                desc_box.configure(state="disabled")

            btn_ambil = refs.get("btn_ambil")
            if btn_ambil is not None and btn_ambil.winfo_exists():
                btn_ambil.configure(
                    text="Ambil",
                    fg_color=theme.T["ACCENT"],
                    text_color=theme.T["TEXT_ON_SOLID"],
                    hover_color=theme.T["ACCENT_HOVER"]
                )

            url_lamp = data.get("url_lampiran")
            info_frame = refs.get("info_frame")
            if url_lamp and info_frame is not None and info_frame.winfo_exists() and not refs.get("btn_lamp"):
                row_l = int(refs.get("row_lampiran", 6))
                no_k_open = data.get("no_komplain", "")
                btn_lamp = ctk.CTkButton(
                    info_frame, text=self._label_tombol_lampiran(url_lamp), font=self._get_font(size=11, weight="bold"),
                    bg_color=theme.T["BG_CARD"], fg_color=theme.T["BG_ELEVATED"], hover_color=theme.T["BG_HOVER"],
                    text_color=theme.T["INFO_TEXT"], border_width=1, border_color=theme.T["BORDER_SUBTLE"],
                    height=24, command=lambda u=url_lamp, nk=no_k_open: self.buka_intip_lampiran(u, no_komplain=nk)
                )
                btn_lamp.grid(row=row_l, column=0, columnspan=2, sticky="w", pady=(2, 2))
                refs["btn_lamp"] = btn_lamp

            refs["detail_loading"] = False
            return True
        except Exception:
            return False

    def _render_satu_kartu_open_instan(self, tab_id):
        """Render langsung kartu OPEN (Tahap 1 preview instan & Tahap 2 upgrade in-place tanpa berkedip)."""
        try:
            if self.sistem_pause or not self.sistem_berjalan:
                return
            if not (hasattr(self, 'scroll_open') and self.scroll_open.winfo_exists()):
                return

            data = self.hasil_worker.get(tab_id)
            if not (isinstance(data, dict) and "no_komplain" in data):
                return

            no_k = data.get("no_komplain")
            new_loading = bool(data.get("detail_loading"))
            if (
                no_k in getattr(self, 'tiket_inprogress_aktif', {})
                or no_k in getattr(self, 'antrian_pending', {})
                or no_k in getattr(self, 'tiket_sedang_eksekusi', set())
                or no_k in getattr(self, 'tiket_resolved_blacklist', set())
            ):
                return

            # Pastikan belum tergambar di node lain (kartu Tahap 2 siap boleh menimpa preview Tahap 1 node lain)
            for tid_lain, r_data in list(getattr(self, 'rendered_data', {}).items()):
                if tid_lain != tab_id and isinstance(r_data, dict) and r_data.get("no_komplain") == no_k:
                    if new_loading or not r_data.get("detail_loading"):
                        return
                    self.rendered_data[tid_lain] = None

            if tab_id not in self.card_frames or not self.card_frames[tab_id].winfo_exists():
                self.card_frames[tab_id] = ctk.CTkFrame(self.scroll_open, fg_color="transparent")
                self.card_frames[tab_id].pack(fill="x", pady=2)
                self.rendered_data[tab_id] = None

            frame_node = self.card_frames[tab_id]
            if tab_id in getattr(self, "_animating_open_nodes", {}):
                self._batal_animasi_node(tab_id, refresh_slot=False)
            current_rendered = self.rendered_data.get(tab_id)
            if isinstance(current_rendered, dict) and current_rendered.get("no_komplain") == no_k:
                cur_loading = bool(current_rendered.get("detail_loading"))
                if cur_loading == new_loading:
                    return
                if cur_loading and (not new_loading):
                    if self._update_kartu_open_tahap2(tab_id, data, frame_node):
                        self.rendered_data[tab_id] = data.copy()
                        self._jadwalkan_urut_kartu_open()
                        return

            try:
                frame_node.pack_propagate(True)
                frame_node.configure(height=0)
            except Exception:
                pass
            for widget in frame_node.winfo_children():
                widget.destroy()

            frame_node.pack_forget()
            frame_node.pack(side="top", fill="x", pady=4)
            self.buat_kartu_ui_open(tab_id, data, frame_node)
            self.rendered_data[tab_id] = data.copy()
            self._jadwalkan_urut_kartu_open()

            # Perbarui indikator node & counter header secara instan + sinkronkan cache dirty-check
            btn_tab = self.tab_buttons.get(tab_id)
            if btn_tab and btn_tab.winfo_exists():
                btn_tab.configure(fg_color=self.COLOR_SUCCESS, text_color="black")
                tab_style_cache = getattr(self, '_last_tab_btn_style', None)
                if isinstance(tab_style_cache, dict):
                    tab_style_cache[tab_id] = (id(btn_tab), self.COLOR_SUCCESS, "black")

            daftar_open = [i for i in list(self.hasil_worker.keys()) if i != 10]
            unik_open = {
                self.hasil_worker[i].get("no_komplain")
                for i in daftar_open
                if isinstance(self.hasil_worker.get(i), dict) and self.hasil_worker[i].get("no_komplain")
            }
            self._set_header_count_open(len(unik_open))
        except Exception as exc_ro:
            self.rendered_data[tab_id] = None
            self.catat_error_log("RENDER_KARTU_OPEN", f"N-{tab_id}: {exc_ro}")

    def update_layar_otomatis(self):
        sekarang_loop = time.time()

        try:
            if getattr(self, 'antrian_pending', None):
                h_inp = getattr(self, '_inprog_handler_cache', None)
                if h_inp is None:
                    import inprogres
                    h_inp = inprogres.InprogressHandler(self)
                    self._inprog_handler_cache = h_inp
                h_inp.update_loop_pending(sekarang_loop)
        except Exception as exc_pend:
            self.catat_error_log("LOOP_PENDING", exc_pend)

        try:
            self._cek_lepas_node_nyangkut(sekarang_loop)
        except Exception as exc_wd:
            self.catat_error_log("WATCHDOG_NODE", exc_wd)

        self._set_header_count_inprog(len(getattr(self, 'tiket_inprogress_aktif', {})))

        umur_cache = getattr(self, '_last_umur_label_state', None)
        if umur_cache is None:
            umur_cache = {}
            self._last_umur_label_state = umur_cache

        for key_label, (lbl, lok, umur_awal, waktu_scrape) in list(getattr(self, 'ui_umur_labels', {}).items()):
            if lbl.winfo_exists():
                berjalan = int(sekarang_loop - waktu_scrape)
                umur_sekarang = int(umur_awal) - berjalan
                teks_umur_now, warna_umur, is_sla_minus, d, h, m, s = self._format_umur_co_tampil(umur_sekarang)
                st_u = (id(lbl), teks_umur_now, warna_umur)
                if umur_cache.get(key_label) != st_u:
                    umur_cache[key_label] = st_u
                    lbl.configure(text=teks_umur_now, text_color=warna_umur)

                lbl_sla_badge = getattr(lbl, "_sla_badge", None)
                if lbl_sla_badge is not None and lbl_sla_badge.winfo_exists():
                    if is_sla_minus:
                        if not lbl_sla_badge.winfo_manager():
                            lbl_sla_badge.pack(side="left", padx=(4, 0))
                    else:
                        if lbl_sla_badge.winfo_manager():
                            lbl_sla_badge.pack_forget()

                # --- TRIGGER BANNER SLA 15 MENIT INPROGRESS (NON-BLOCKING) ---
                if key_label.startswith("INP_"):
                    no_k = key_label.replace("INP_", "")
                    # 900 detik = 15 menit
                    if umur_sekarang < 900 and no_k not in getattr(self, 'tiket_sla_diperingatkan', set()):
                        if is_sla_minus:
                            pesan_sla_ringkas = f"Lewat SLA (-{d}d {h:02d}:{m:02d}:{s:02d})! Segera selesaikan."
                        else:
                            pesan_sla_ringkas = f"Sisa {m}m {s:02d}d! Segera selesaikan."
                        self._tampilkan_peringatan_sla_inprogress(no_k, pesan_sla_ringkas)
                        self.tiket_sla_diperingatkan.add(no_k)
                # -------------------------------------------------------------
            else:
                self.ui_umur_labels.pop(key_label, None)
                umur_cache.pop(key_label, None)

        # Membaca seluruh key worker yang aktif (DIRTY-CHECK: hanya redraw jika warna berubah)
        tab_style_cache = getattr(self, '_last_tab_btn_style', None)
        if tab_style_cache is None:
            tab_style_cache = {}
            self._last_tab_btn_style = tab_style_cache

        for i in list(getattr(self, 'worker_state', {}).keys()):
            btn_tb = self.tab_buttons.get(i)
            if btn_tb is None or not btn_tb.winfo_exists():
                tab_style_cache.pop(i, None)
                continue
            if self.worker_paused.get(i, False) or self.worker_state.get(i) == "disabled":
                fg_t, tc_t = theme.c("BG_INSET"), theme.c("TEXT_DISABLED")
            elif self.sistem_pause:
                fg_t, tc_t = theme.c("DANGER_BG"), theme.c("DANGER_TEXT")
            else:
                state = self.worker_state.get(i, "red")
                if state == "green":
                    fg_t, tc_t = theme.c("SUCCESS"), theme.c("TEXT_ON_SOLID")
                elif state == "orange":
                    fg_t, tc_t = theme.c("WARNING"), theme.c("TEXT_ON_SOLID")
                else:
                    fg_t, tc_t = theme.c("BG_ELEVATED"), theme.c("TEXT_MUTED")

            sig_tb = (id(btn_tb), fg_t, tc_t)
            if tab_style_cache.get(i) != sig_tb:
                tab_style_cache[i] = sig_tb
                btn_tb.configure(fg_color=fg_t, text_color=tc_t)



        if self.sistem_pause or not self.sistem_berjalan:
            self.after(1000, self.update_layar_otomatis)
            return

        limit_waktu = int(self.config_data.get("auto_skip_detik", 180))
        
        # --- PERBAIKAN: MENGGAMBAR NODE 1-9 DAN NODE DINAMIS (>20) DI KOLOM OPEN (ANTI-DUPLIKAT) ---
        # Urutan prioritas: (0) kartu siap Stage 2, (1) kartu Stage 1 yang sudah tampil di layar, (2) Stage 1 takeover baru
        def _prio_node_open(tid):
            d_hw = self.hasil_worker.get(tid)
            if not (isinstance(d_hw, dict) and d_hw.get("no_komplain")):
                return (3, tid)
            if not d_hw.get("detail_loading"):
                return (0, tid)
            r_cur = self.rendered_data.get(tid)
            if isinstance(r_cur, dict) and r_cur.get("no_komplain") == d_hw.get("no_komplain"):
                return (1, tid)
            return (2, tid)

        daftar_node_open = sorted(
            [i for i in list(self.hasil_worker.keys()) if i != 10],
            key=_prio_node_open
        )
        seen_open_nos = set()
        seen_ready_open_nos = set()
        skip_render_duplikat_loading = set()

        for tab_id in daftar_node_open:
            data_open = self.hasil_worker.get(tab_id)
            punya_tiket_open = isinstance(data_open, dict) and ("no_komplain" in data_open)
            is_node_off = bool(
                self.worker_paused.get(tab_id, False)
                or self.worker_state.get(tab_id) == "disabled"
                or self.is_node_disabled(tab_id)
            )
            if is_node_off and (not punya_tiket_open):
                frm_off = self.card_frames.get(tab_id)
                if frm_off is not None and frm_off.winfo_exists() and frm_off.winfo_manager():
                    frm_off.pack_forget()
                self.rendered_data[tab_id] = None
                continue
            if isinstance(data_open, dict) and "no_komplain" in data_open:
                no_k = data_open["no_komplain"]
                is_loading_open = bool(data_open.get("detail_loading"))
                sudah_selesai_lain = (
                    no_k in seen_ready_open_nos
                    or no_k in getattr(self, 'tiket_inprogress_aktif', {})
                    or no_k in getattr(self, 'antrian_pending', {})
                    or no_k in getattr(self, 'tiket_sedang_eksekusi', set())
                    or no_k in getattr(self, 'tiket_resolved_blacklist', set())
                )
                if sudah_selesai_lain:
                    self.tiket_terakhir_diambil[tab_id] = None
                    self.waktu_tiket_masuk.pop(tab_id, None)
                    self.rendered_data[tab_id] = None
                    self.ui_timer_labels.pop(tab_id, None)
                    self.ui_umur_labels.pop(f"OPN_{tab_id}", None)
                    self.worker_state[tab_id] = "red"
                    self.hasil_worker[tab_id] = {"standby": "Area bersih. Monitoring dilanjutkan..."}
                elif no_k in seen_open_nos:
                    # Kedua node masih di Tahap 1 (takeover sedang balapan): JANGAN hapus kartu yang sudah tampil!
                    # Biarkan worker pengganti menyelesaikan Tahap 2 di latar belakang tanpa menggambar kartu ganda.
                    skip_render_duplikat_loading.add(tab_id)
                else:
                    seen_open_nos.add(no_k)
                    if not is_loading_open:
                        seen_ready_open_nos.add(no_k)
                    waktu_masuk = data_open.get("waktu_masuk") or self.waktu_tiket_masuk.get(tab_id, sekarang_loop)
                    
                    detik_berjalan = int(sekarang_loop - waktu_masuk)
                    sisa_waktu = limit_waktu - detik_berjalan
                    
                    lbl = self.ui_timer_labels.get(tab_id)
                    if lbl and lbl.winfo_exists():
                        if sisa_waktu <= 0 and not is_loading_open:
                            lbl.configure(text="Skip (00:00)")
                            self.klik_skip(tab_id, no_k, is_auto=True)
                            seen_open_nos.discard(no_k)
                            seen_ready_open_nos.discard(no_k)
                        else:
                            m, s = divmod(max(0, sisa_waktu), 60)
                            txt_tmr = f"Skip ({m:02d}:{s:02d})"
                            tmr_cache = getattr(self, "_last_timer_label_text", None)
                            if tmr_cache is None:
                                tmr_cache = {}
                                self._last_timer_label_text = tmr_cache
                            sig_tmr = (id(lbl), txt_tmr)
                            if tmr_cache.get(tab_id) != sig_tmr:
                                tmr_cache[tab_id] = sig_tmr
                                lbl.configure(text=txt_tmr)

            if tab_id in skip_render_duplikat_loading:
                continue

            data = self.hasil_worker.get(tab_id)

            if tab_id not in self.card_frames or not self.card_frames[tab_id].winfo_exists():
                self.card_frames[tab_id] = ctk.CTkFrame(self.scroll_open, fg_color="transparent")
                self.card_frames[tab_id].pack(fill="x", pady=2)
                self.rendered_data[tab_id] = None

            frame_node = self.card_frames[tab_id]

            # Hormati animasi in-card yang sedang berjalan (~200-350ms); batalkan hanya jika tiket BARU masuk
            if tab_id in getattr(self, "_animating_open_nodes", {}):
                if isinstance(data, dict) and "no_komplain" in data:
                    refs_an = getattr(frame_node, "_open_card_refs", None)
                    no_an = refs_an.get("no_komplain") if isinstance(refs_an, dict) else None
                    if data.get("no_komplain") == no_an:
                        continue
                    self._batal_animasi_node(tab_id, refresh_slot=False)
                else:
                    continue

            if isinstance(data, dict) and "no_komplain" in data:
                current_rendered = self.rendered_data.get(tab_id)
                current_no = current_rendered.get("no_komplain") if isinstance(current_rendered, dict) else None
                new_no = data.get("no_komplain")

                if current_no == new_no and current_no is not None:
                    cur_loading = bool(current_rendered.get("detail_loading"))
                    new_loading = bool(data.get("detail_loading"))
                    if cur_loading == new_loading:
                        continue
                    if cur_loading and (not new_loading):
                        if self._update_kartu_open_tahap2(tab_id, data, frame_node):
                            self.rendered_data[tab_id] = data.copy()
                            continue

                self.rendered_data[tab_id] = data.copy()
                for widget in frame_node.winfo_children():
                    widget.destroy()

                frame_node.pack_forget()
                frame_node.pack(side="top", fill="x", pady=4)
                self.buat_kartu_ui_open(tab_id, data, frame_node)

            elif isinstance(data, dict) and "error" in data:
                if self.rendered_data.get(tab_id) != data.get("error"):
                    self.rendered_data[tab_id] = data.get("error")
                    for widget in frame_node.winfo_children():
                        widget.destroy()
                    
                    frame_node.pack_forget()
                    frame_node.pack(side="bottom", fill="x", pady=2)
                    
                    mini_card = ctk.CTkFrame(frame_node, fg_color=theme.T["DANGER_BG"], corner_radius=8, border_width=1, border_color=theme.T["DANGER_BORDER"])
                    mini_card.pack(fill="x", pady=2, padx=5)
                    ctk.CTkButton(mini_card, text="↻ Relogin", width=74, height=24, font=self._get_font(size=10, weight="bold"), fg_color=theme.T["BG_ELEVATED"], text_color=theme.T["DANGER_TEXT"], border_width=1, border_color=theme.T["DANGER_BORDER"], hover_color=theme.T["BG_HOVER"], command=lambda t=tab_id: self.klik_relogin_node(t)).pack(side="right", padx=(6, 8), pady=5)
                    ctk.CTkLabel(mini_card, text=f"N-{tab_id}", font=self._get_font(size=11, weight="bold"), text_color=theme.T["DANGER_TEXT"]).pack(side="left", padx=(10, 6), pady=6)
                    ctk.CTkLabel(mini_card, text=data['error'], font=self._get_font(size=11), text_color=theme.T["DANGER_TEXT"], anchor="w").pack(side="left", fill="x", expand=True, padx=(2, 4))

            elif isinstance(data, dict) and "standby" in data:
                teks_standby = data['standby']
                lbl_ref = getattr(frame_node, '_lbl_standby', None)

                if lbl_ref and lbl_ref.winfo_exists() and self.rendered_data.get(tab_id) == "standby":
                    if lbl_ref.cget("text") != teks_standby:
                        lbl_ref.configure(text=teks_standby)
                else:
                    self.rendered_data[tab_id] = "standby"
                    for widget in frame_node.winfo_children():
                        widget.destroy()
                    
                    frame_node.pack_forget()
                    frame_node.pack(side="bottom", fill="x", pady=2)
                    
                    mini_card = ctk.CTkFrame(frame_node, fg_color=theme.T["BG_CARD"], corner_radius=8, border_width=1, border_color=theme.T["BORDER_SUBTLE"])
                    mini_card.pack(fill="x", pady=2, padx=5)
                    ctk.CTkLabel(mini_card, text=f"N-{tab_id}", font=self._get_font(size=11, weight="bold"), text_color=theme.T["TEXT_MUTED"]).pack(side="left", padx=(12, 8), pady=6)
                    
                    lbl_text = ctk.CTkLabel(mini_card, text=teks_standby, font=self._get_font(size=11), text_color=theme.T["TEXT_SECONDARY"])
                    lbl_text.pack(side="left", padx=4)
                    frame_node._lbl_standby = lbl_text

        # Urutkan kartu OPEN berdasarkan umur CO terkecil di atas jika pengaturan aktif
        self._urutkan_kartu_open_ui(force=False)

        self._set_header_count_open(len(seen_open_nos))
        # ----------------------------------------------------------------------
        
        for no_k, d_inp in list(self.tiket_inprogress_aktif.items()):
            # ... (Sisa kode Inprogress & Reopen di bawahnya biarkan sama) ...
            if no_k not in self.card_inprog_widgets or not self.card_inprog_widgets[no_k].winfo_exists():
                card_inprog = ctk.CTkFrame(self.scroll_inprog, fg_color="transparent")
                card_inprog.pack(side="top", fill="x", pady=4)
                self.card_inprog_widgets[no_k] = card_inprog
                self.buat_kartu_ui_inprogress(no_k, d_inp, card_inprog)

        self._urutkan_kartu_inprogress_ui(force=False)

        for no_k, d_reop in list(self.tiket_reopen_aktif.items()):
            if no_k not in self.card_reopen_widgets or not self.card_reopen_widgets[no_k].winfo_exists():
                card_reop = ctk.CTkFrame(self.scroll_reopen, fg_color="transparent")
                card_reop.pack(side="top", fill="x", pady=4)
                self.card_reopen_widgets[no_k] = card_reop
                self.buat_kartu_ui_reopen(no_k, d_reop, card_reop)

        self.after(1000, self.update_layar_otomatis)

    def _ikat_wrap_dinamis_kartu(self, container_frame, labels_list, offset_kiri=84):
        """Perbarui wraplength label dengan debounce 60ms agar tidak memicu badai event <Configure>."""
        state_w = {"val": 0, "after_id": None}

        def apply_wrap(w_px):
            state_w["after_id"] = None
            try:
                if not container_frame.winfo_exists():
                    return
                scale_ui = self._ambil_skala_widget(container_frame)
                if scale_ui <= 0:
                    scale_ui = 1.0
                wrap_baru = max(180, int(w_px / scale_ui) - offset_kiri)
                for lbl in labels_list:
                    if lbl is not None and lbl.winfo_exists():
                        lbl.configure(wraplength=wrap_baru)
            except Exception:
                pass

        def on_resize(event):
            try:
                w_px = int(getattr(event, "width", 0) or 0)
                if w_px < 120 or abs(w_px - state_w["val"]) < 8:
                    return
                state_w["val"] = w_px
                if state_w["after_id"] is not None:
                    try:
                        container_frame.after_cancel(state_w["after_id"])
                    except Exception:
                        pass
                state_w["after_id"] = container_frame.after(60, lambda wp=w_px: apply_wrap(wp))
            except Exception:
                pass

        container_frame.bind("<Configure>", on_resize, add="+")

    def buat_kartu_ui_open(self, tab_id, data, parent_frame):
        is_detail_loading = bool(data.get("detail_loading"))
        ui_sc = self._ambil_skala_widget(parent_frame)
        f_11 = self._get_font(size=11)
        f_11b = self._get_font(size=11, weight="bold")
        f_12 = self._get_font(size=12)
        f_12b = self._get_font(size=12, weight="bold")
        f_13b = self._get_font(size=13, weight="bold")
        f_13bu = self._get_font(size=13, weight="bold", underline=True)
        f_15b = self._get_font(size=15, weight="bold")
        f_10b = self._get_font(size=10, weight="bold")

        card = ctk.CTkFrame(
            parent_frame,
            fg_color=theme.T["BG_CARD"],
            corner_radius=10,
            border_width=1,
            border_color=theme.T["WARNING_BORDER"] if is_detail_loading else theme.T["BORDER_DEFAULT"]
        )
        card.pack(fill="x", pady=3, padx=4)

        content_frame = theme.bind_tk_theme(tk.Frame(card, bg=theme.c("BG_CARD"), bd=0, highlightthickness=0), bg="BG_CARD")
        content_frame.pack(fill="both", expand=True, padx=10, pady=8)

        # Baris 1: [N-2] [26L0209382] ........................ [0d 00:25:48] [SLA]
        top_row = theme.bind_tk_theme(tk.Frame(content_frame, bg=theme.c("BG_CARD"), bd=0, highlightthickness=0), bg="BG_CARD")
        top_row.pack(fill="x", pady=(0, 4))
        top_row.columnconfigure(1, weight=1)

        ctk.CTkLabel(
            top_row, text=f"N-{tab_id}",
            bg_color=theme.T["BG_CARD"],
            fg_color=theme.T["BG_ELEVATED"], text_color=theme.T["TEXT_MUTED"],
            corner_radius=5, height=22, padx=7, font=f_11b
        ).grid(row=0, column=0, sticky="w")

        ctk.CTkButton(
            top_row,
            text=data["no_komplain"],
            font=f_15b,
            bg_color=theme.T["BG_CARD"],
            fg_color="transparent",
            hover_color=theme.T["BG_ELEVATED"],
            text_color=theme.T["TEXT_PRIMARY"],
            width=10,
            height=24,
            anchor="w",
            cursor="hand2",
            command=lambda n=data["no_komplain"]: self.salin_dengan_toast(n)
        ).grid(row=0, column=1, sticky="w", padx=6)

        prefix = data.get('prefix_lokasi', '')
        cabang_relasi = str(data.get('cabang_relasi') or '').strip().upper()
        nama_toko_asal = str(data.get('nama_toko_asal') or '').strip()
        kode_toko = data.get('kode_toko', '')
        umur_str = data.get('umur_str_asli', '')
        no_k_open = data.get("no_komplain", "")
        is_co_cabang, nama_cabang_lok = self._cek_info_co_cabang(kode_toko, data.get('lokasi_asli', ''), cabang_relasi)

        # Umur SLA di pojok kanan atas (terpisah tegas dari timer auto-skip)
        box_sla_top = theme.bind_tk_theme(tk.Frame(top_row, bg=theme.c("BG_CARD"), bd=0, highlightthickness=0), bg="BG_CARD")
        box_sla_top.grid(row=0, column=2, sticky="e")

        umur_awal_open = data.get('umur_detik_awal')
        umur_valid_open = bool(data.get('umur_valid', True)) and (umur_awal_open is not None) and (bool(str(umur_str).strip()) or int(umur_awal_open) != 0)
        if umur_valid_open:
            umur_now_open = int(umur_awal_open) - int(time.time() - float(data.get('waktu_scrape', time.time())))
            teks_u_open, warna_u_open, is_sla_open, _, _, _, _ = self._format_umur_co_tampil(umur_now_open)
        else:
            teks_u_open, warna_u_open, is_sla_open = str(umur_str or "-"), theme.c("TEXT_MUTED"), False

        lbl_umur = _FastLabel(
            box_sla_top, text=teks_u_open, text_color=warna_u_open,
            fg_color=theme.c("BG_CARD"), font=f_11b if is_sla_open else f_11,
            bg_token="BG_CARD", fg_token="DANGER_TEXT" if is_sla_open else "TEXT_MUTED",
            ui_scale=ui_sc
        )
        lbl_umur.pack(side="left")

        lbl_sla_badge_open = ctk.CTkLabel(
            box_sla_top, text="SLA",
            bg_color=theme.T["BG_CARD"],
            fg_color=theme.T["DANGER"], text_color=theme.T["TEXT_ON_SOLID"],
            corner_radius=4, height=18, padx=5, font=f_10b
        )
        lbl_umur._sla_badge = lbl_sla_badge_open
        if is_sla_open:
            lbl_sla_badge_open.pack(side="left", padx=(5, 0))

        if umur_valid_open:
            self.ui_umur_labels[f"OPN_{tab_id}"] = (lbl_umur, f"{prefix} {kode_toko}".strip(), int(umur_awal_open), data.get('waktu_scrape', time.time()))

        # Baris 2: Identitas Toko ringkas (TXWZ · G005 · NAMA TOKO) — tanpa tanda ": "
        def aksi_copy_kode():
            if kode_toko:
                self.buka_remote_toko_dengan_kode(kode_toko, salin=True)

        row_toko = theme.bind_tk_theme(tk.Frame(content_frame, bg=theme.c("BG_CARD"), bd=0, highlightthickness=0), bg="BG_CARD")
        row_toko.pack(fill="x", pady=(0, 4))

        if cabang_relasi and not is_co_cabang:
            ctk.CTkLabel(
                row_toko, text=cabang_relasi,
                bg_color=theme.T["BG_CARD"],
                fg_color=theme.T["WARNING_BG"], text_color=theme.T["WARNING_TEXT"],
                corner_radius=4, height=20, padx=6, font=f_10b
            ).pack(side="left", padx=(0, 4))
            _FastLabel(row_toko, text="→", text_color=theme.c("TEXT_MUTED"), fg_color=theme.c("BG_CARD"), font=f_11b, bg_token="BG_CARD", fg_token="TEXT_MUTED", ui_scale=ui_sc).pack(side="left", padx=(0, 4))

        btn_copy_kode = ctk.CTkButton(
            row_toko, text=kode_toko or "-", font=f_13bu,
            bg_color=theme.T["BG_CARD"],
            text_color=theme.T["LINK"], fg_color="transparent", hover_color=theme.T["LINK_HOVER"],
            width=24, height=22, cursor="hand2", command=aksi_copy_kode
        )
        btn_copy_kode._is_kode_toko_remote_btn = True
        btn_copy_kode.pack(side="left", padx=(0, 4))

        teks_cabang_awal = nama_cabang_lok if is_co_cabang else (f"({cabang_relasi})" if cabang_relasi else "")
        lbl_cabang_open = _FastLabel(
            row_toko, text=teks_cabang_awal,
            fg_color=theme.c("BG_CARD"), font=f_11b,
            text_color=theme.c("TEXT_SECONDARY") if is_co_cabang else theme.c("ACCENT_TEXT"),
            bg_token="BG_CARD", fg_token="TEXT_SECONDARY" if is_co_cabang else "ACCENT_TEXT",
            ui_scale=ui_sc
        )
        lbl_cabang_open.pack(side="left", padx=(0, 6))

        lbl_nama_toko_open = None
        if not is_co_cabang:
            nama_fallback_open = nama_toko_asal or self._ekstrak_nama_toko_fallback(data.get('lokasi_asli', ''), kode_toko)
            lbl_nama_toko_open = _FastLabel(
                row_toko, text=nama_fallback_open,
                fg_color=theme.c("BG_CARD"), font=f_12b, text_color=theme.c("TEXT_PRIMARY"),
                bg_token="BG_CARD", fg_token="TEXT_PRIMARY",
                anchor="w", justify="left", wraplength=240, ui_scale=ui_sc
            )
            lbl_nama_toko_open.pack(side="left", fill="x", expand=True)

        info_frame = theme.bind_tk_theme(tk.Frame(content_frame, bg=theme.c("BG_CARD"), bd=0, highlightthickness=0), bg="BG_CARD")
        info_frame.pack(fill="x")
        info_frame.columnconfigure(0, minsize=48)
        info_frame.columnconfigure(1, weight=1)
        row_o = 0

        if cabang_relasi and not is_co_cabang:
            _FastLabel(info_frame, text="Relasi", text_color=theme.c("TEXT_MUTED"), fg_color=theme.c("BG_CARD"), font=f_11, bg_token="BG_CARD", fg_token="TEXT_MUTED", anchor="w", ui_scale=ui_sc).grid(row=row_o, column=0, sticky="w", pady=2)
            ctk.CTkButton(
                info_frame,
                text=f"{no_k_open} ({cabang_relasi})",
                font=f_11b,
                bg_color=theme.T["BG_CARD"],
                text_color=theme.T["INFO_TEXT"], fg_color="transparent", hover_color=theme.T["BG_ELEVATED"],
                width=10, height=20, anchor="w", cursor="hand2",
                command=lambda n=no_k_open: self.salin_dengan_toast(n)
            ).grid(row=row_o, column=1, sticky="w", pady=2)
            row_o += 1

        open_store_state = {"record": None}

        def muat_info_toko_open():
            kode_u = str(kode_toko or "").strip().upper()
            if not kode_u:
                return
            cached = self._store_info_cache.get(kode_u)
            if cached and "versi" in cached:
                rec_info = cached
            else:
                rec_info = None
                try:
                    import remote_toko
                    rec_found, err_f = remote_toko.lookup_store_by_code(kode_u)
                    if rec_found and not err_f:
                        rec_info = rec_found
                        self._store_info_cache[kode_u] = rec_found
                except Exception:
                    pass
            if not rec_info:
                return
            open_store_state["record"] = rec_info
            if is_co_cabang:
                return
            kdcab_val = str(rec_info.get("kdcab") or "").strip().upper()
            nama_val = str(rec_info.get("nama") or "").strip()

            def apply_ui():
                if kdcab_val and kdcab_val != kode_u and lbl_cabang_open.winfo_exists():
                    lbl_cabang_open.configure(text=f"({kdcab_val})")
                if nama_val and lbl_nama_toko_open is not None and lbl_nama_toko_open.winfo_exists():
                    lbl_nama_toko_open.configure(text=nama_val)

            self.after(0, apply_ui)

        threading.Thread(target=muat_info_toko_open, daemon=True).start()

        # Problem (tanpa ": ", kontras lebih jelas)
        _FastLabel(info_frame, text="Problem", text_color=theme.c("TEXT_SECONDARY"), fg_color=theme.c("BG_CARD"), font=f_11, bg_token="BG_CARD", fg_token="TEXT_SECONDARY", anchor="w", ui_scale=ui_sc).grid(row=row_o, column=0, sticky="nw", pady=(1, 3))
        lbl_problem_open = _FastLabel(info_frame, text=str(data.get('masalah', '') or '').strip(), text_color=theme.c("TEXT_PRIMARY"), fg_color=theme.c("BG_CARD"), font=f_12b, bg_token="BG_CARD", fg_token="TEXT_PRIMARY", anchor="w", justify="left", wraplength=260, ui_scale=ui_sc)
        lbl_problem_open.grid(row=row_o, column=1, sticky="ew", pady=(1, 3))

        # Deskripsi dalam kotak inset halus — tinggi adaptif 2–4 baris agar kartu lebih ramping
        row_o += 1
        desc_wrap = ctk.CTkFrame(
            info_frame, bg_color=theme.T["BG_CARD"], fg_color=theme.T["BG_INSET"], corner_radius=6,
            border_width=1, border_color=theme.T["BORDER_SUBTLE"]
        )
        desc_wrap.grid(row=row_o, column=0, columnspan=2, sticky="ew", pady=(1, 3))

        desk_str_o = str(data.get('deskripsi', '') or '').strip()
        est_baris_o = max(1, (len(desk_str_o) + 44) // 46) + desk_str_o.count("\n")
        desc_h_o = 42 if est_baris_o <= 2 else (56 if est_baris_o == 3 else 66)

        desc_box = theme.FastTextBox(
            desc_wrap, height=desc_h_o, fg_color=theme.c("BG_INSET"),
            text_color=theme.c("TEXT_MUTED") if is_detail_loading else theme.c("TEXT_SECONDARY"),
            font=f_12, wrap="word", ui_scale=ui_sc, padx=8, pady=5,
            bg_token="BG_INSET", fg_token="TEXT_MUTED" if is_detail_loading else "TEXT_SECONDARY"
        )
        desc_box.pack(fill="both", expand=True, padx=2, pady=2)
        desc_box.insert("1.0", desk_str_o)
        desc_box.configure(state="disabled")

        wrap_open_lbls = [lbl_problem_open] if lbl_nama_toko_open is None else [lbl_nama_toko_open, lbl_problem_open]
        self._ikat_wrap_dinamis_kartu(info_frame, wrap_open_lbls)

        row_lampiran_slot = row_o + 1
        btn_lamp_ref = None
        url_lamp = data.get('url_lampiran')
        if url_lamp:
            row_o = row_lampiran_slot
            btn_lamp_ref = ctk.CTkButton(
                info_frame, text=self._label_tombol_lampiran(url_lamp), font=f_11b,
                bg_color=theme.T["BG_CARD"],
                fg_color=theme.T["BG_ELEVATED"], hover_color=theme.T["BG_HOVER"],
                text_color=theme.T["INFO_TEXT"], border_width=1, border_color=theme.T["BORDER_DEFAULT"],
                height=22, command=lambda u=url_lamp, nk=no_k_open: self.buka_intip_lampiran(u, no_komplain=nk)
            )
            btn_lamp_ref.grid(row=row_o, column=0, columnspan=2, sticky="w", pady=(2, 0))

        # Baris Aksi Bawah: Timer Auto-Skip menyatu di tombol Abort!
        limit_waktu = int(self.config_data.get("auto_skip_detik", 180))
        waktu_masuk = data.get("waktu_masuk") or self.waktu_tiket_masuk.get(tab_id, time.time())
        sisa_waktu = max(0, limit_waktu - int(time.time() - waktu_masuk))
        m_sk, s_sk = divmod(sisa_waktu, 60)

        action_frame = theme.bind_tk_theme(tk.Frame(content_frame, bg=theme.c("BG_CARD"), bd=0, highlightthickness=0), bg="BG_CARD")
        action_frame.pack(fill="x", pady=(6, 0))

        btn_skip = ctk.CTkButton(
            action_frame, text=f"Skip ({m_sk:02d}:{s_sk:02d})", width=1, height=28,
            bg_color=theme.T["BG_CARD"],
            fg_color="transparent", text_color=theme.T["DANGER_TEXT"], hover_color=theme.T["DANGER_BG"],
            border_width=1, border_color=theme.T["BORDER_SUBTLE"],
            font=f_11b,
            command=lambda t=tab_id, n=data["no_komplain"]: self.klik_skip(t, n)
        )
        btn_skip.grid(row=0, column=0, padx=(0, 4), sticky="ew")
        self.ui_timer_labels[tab_id] = btn_skip

        btn_sql_open = ctk.CTkButton(
            action_frame, text="SQL", width=1, height=28,
            bg_color=theme.T["BG_CARD"],
            fg_color=theme.T["BG_ELEVATED"], text_color=theme.T["TEXT_PRIMARY"], hover_color=theme.T["BG_HOVER"],
            border_width=1, border_color=theme.T["BORDER_DEFAULT"],
            font=f_11b,
            command=lambda k=kode_toko: self.jalankan_sql_toko(k, selected_record=open_store_state.get("record"))
        )

        btn_ping_open = ctk.CTkButton(
            action_frame, text="Ping", width=1, height=28,
            bg_color=theme.T["BG_CARD"],
            fg_color=theme.T["BG_ELEVATED"], text_color=theme.T["TEXT_PRIMARY"], hover_color=theme.T["BG_HOVER"],
            border_width=1, border_color=theme.T["BORDER_DEFAULT"],
            font=f_11b,
            command=lambda k=kode_toko, co=prefix: self.aksi_remote_toko_kartu(k, "ping", co, selected_record=open_store_state.get("record"))
        )

        sudah_antre_ambil = is_detail_loading and (no_k_open in getattr(self, "_open_auto_ambil_user", set()))
        if sudah_antre_ambil:
            ambil_txt, ambil_fg, ambil_tc, ambil_hov = "Antre Ambil", theme.T["WARNING"], theme.T["TEXT_ON_SOLID"], theme.T["WARNING_HOVER"]
        elif is_detail_loading:
            ambil_txt, ambil_fg, ambil_tc, ambil_hov = "Ambil...", theme.T["BG_ELEVATED"], theme.T["WARNING_TEXT"], theme.T["BG_HOVER"]
        else:
            ambil_txt, ambil_fg, ambil_tc, ambil_hov = "Ambil", theme.T["ACCENT"], theme.T["TEXT_ON_SOLID"], theme.T["ACCENT_HOVER"]

        btn_ambil = ctk.CTkButton(
            action_frame, text=ambil_txt, width=1, height=28,
            bg_color=theme.T["BG_CARD"],
            fg_color=ambil_fg, text_color=ambil_tc, hover_color=ambil_hov,
            font=f_12b,
            command=lambda t=tab_id, n=data["no_komplain"]: self.klik_ambil(t, n)
        )

        parent_frame._open_card_refs = {
            "no_komplain": no_k_open,
            "detail_loading": is_detail_loading,
            "kode_toko": kode_toko,
            "cabang_relasi": cabang_relasi,
            "card": card,
            "content_frame": content_frame,
            "desc_box": desc_box,
            "action_frame": action_frame,
            "btn_sql_open": btn_sql_open,
            "btn_ping_open": btn_ping_open,
            "btn_ambil": btn_ambil,
            "info_frame": info_frame,
            "row_lampiran": row_lampiran_slot,
            "btn_lamp": btn_lamp_ref,
        }
        self._terapkan_layout_aksi_open(parent_frame._open_card_refs)

    def buat_kartu_ui_inprogress(self, no_komplain, data, parent_frame, highlight_baru=False):
        ui_sc = self._ambil_skala_widget(parent_frame)
        f_10b = self._get_font(size=10, weight="bold")
        f_11 = self._get_font(size=11)
        f_11b = self._get_font(size=11, weight="bold")
        f_12 = self._get_font(size=12)
        f_12b = self._get_font(size=12, weight="bold")
        f_13bu = self._get_font(size=13, weight="bold", underline=True)
        f_15b = self._get_font(size=15, weight="bold")

        if highlight_baru:
            card = ctk.CTkFrame(
                parent_frame, fg_color=theme.T["BG_CARD"], corner_radius=10,
                border_width=2, border_color=theme.T["SUCCESS"]
            )
            self.after(
                2500,
                lambda c=card: c.configure(border_width=1, border_color=theme.T["BORDER_DEFAULT"]) if c.winfo_exists() else None
            )
        else:
            card = ctk.CTkFrame(
                parent_frame, fg_color=theme.T["BG_CARD"], corner_radius=10,
                border_width=1, border_color=theme.T["BORDER_DEFAULT"]
            )
        card.pack(fill="x", pady=4, padx=4)

        # Banner SLA Kritis non-blocking (tersembunyi hingga umur < 15 menit)
        sla_banner = ctk.CTkFrame(
            card, fg_color=theme.T["DANGER_BG"], corner_radius=6,
            border_width=1, border_color=theme.T["DANGER_BORDER"]
        )
        sla_lbl = _FastLabel(
            sla_banner, text="SLA KRITIS — Segera selesaikan!",
            text_color=theme.c("DANGER_TEXT"), fg_color=theme.c("DANGER_BG"),
            bg_token="DANGER_BG", fg_token="DANGER_TEXT",
            font=f_11b, anchor="w", ui_scale=ui_sc
        )
        sla_lbl.pack(fill="x", padx=8, pady=4)

        content_frame = theme.bind_tk_theme(tk.Frame(card, bg=theme.c("BG_CARD"), bd=0, highlightthickness=0), bg="BG_CARD")
        content_frame.pack(fill="both", expand=True, padx=12, pady=10)

        # Baris 1: [INP] [26L0209382] ........................ [0d 00:25:48] [SLA]
        top_row = theme.bind_tk_theme(tk.Frame(content_frame, bg=theme.c("BG_CARD"), bd=0, highlightthickness=0), bg="BG_CARD")
        top_row.pack(fill="x", pady=(0, 6))
        top_row.columnconfigure(1, weight=1)

        ctk.CTkLabel(
            top_row, text="INP",
            bg_color=theme.T["BG_CARD"],
            fg_color=theme.T["WARNING_BG"], text_color=theme.T["WARNING_TEXT"],
            corner_radius=5, height=22, padx=7, font=f_10b
        ).grid(row=0, column=0, sticky="w")

        ctk.CTkButton(
            top_row,
            text=no_komplain,
            font=f_15b,
            bg_color=theme.T["BG_CARD"],
            fg_color="transparent",
            hover_color=theme.T["BG_ELEVATED"],
            text_color=theme.T["TEXT_PRIMARY"],
            width=10,
            height=24,
            anchor="w",
            cursor="hand2",
            command=lambda n=no_komplain: self.salin_dengan_toast(n)
        ).grid(row=0, column=1, sticky="w", padx=6)

        kode_toko = data.get('kode_toko', '')
        kode_toko_u = str(kode_toko or '').strip().upper()
        prefix = data.get('prefix_lokasi', '')
        cabang_relasi = str(data.get('cabang_relasi') or '').strip().upper()
        nama_toko_asal = str(data.get('nama_toko_asal') or '').strip()
        umur_str = data.get('umur_str_asli', '')
        is_co_cabang, nama_cabang_lok = self._cek_info_co_cabang(kode_toko, data.get('lokasi_asli', ''), cabang_relasi)

        box_sla_inp = theme.bind_tk_theme(tk.Frame(top_row, bg=theme.c("BG_CARD"), bd=0, highlightthickness=0), bg="BG_CARD")
        box_sla_inp.grid(row=0, column=2, sticky="e")

        umur_awal_inp = data.get('umur_detik_awal')
        umur_valid_inp = bool(data.get('umur_valid', True)) and (umur_awal_inp is not None) and (bool(str(umur_str).strip()) or int(umur_awal_inp) != 0)
        if umur_valid_inp:
            umur_now_inp = int(umur_awal_inp) - int(time.time() - float(data.get('waktu_scrape', time.time())))
            teks_u_inp, warna_u_inp, is_sla_inp, _, _, _, _ = self._format_umur_co_tampil(umur_now_inp)
        else:
            teks_u_inp, warna_u_inp, is_sla_inp = str(umur_str or "-"), theme.c("TEXT_MUTED"), False

        lbl_umur = _FastLabel(
            box_sla_inp, text=teks_u_inp, text_color=warna_u_inp,
            fg_color=theme.c("BG_CARD"), font=f_11b if is_sla_inp else f_11,
            bg_token="BG_CARD", fg_token="DANGER_TEXT" if is_sla_inp else "TEXT_MUTED",
            ui_scale=ui_sc
        )
        lbl_umur.pack(side="left")

        lbl_sla_badge_inp = ctk.CTkLabel(
            box_sla_inp, text="SLA",
            bg_color=theme.T["BG_CARD"],
            fg_color=theme.T["DANGER"], text_color=theme.T["TEXT_ON_SOLID"],
            corner_radius=4, height=18, padx=5, font=f_10b
        )
        lbl_umur._sla_badge = lbl_sla_badge_inp
        if is_sla_inp:
            lbl_sla_badge_inp.pack(side="left", padx=(5, 0))

        if umur_valid_inp:
            self.ui_umur_labels[f"INP_{no_komplain}"] = (lbl_umur, f"{prefix} {kode_toko}".strip(), int(umur_awal_inp), data.get('waktu_scrape', time.time()))

        # Baris 2: Identitas Toko ringkas (tanpa ": ")
        def aksi_copy_kode_inp():
            if kode_toko:
                self.buka_remote_toko_dengan_kode(kode_toko, salin=True)

        row_toko_i = theme.bind_tk_theme(tk.Frame(content_frame, bg=theme.c("BG_CARD"), bd=0, highlightthickness=0), bg="BG_CARD")
        row_toko_i.pack(fill="x", pady=(0, 4))

        if cabang_relasi and not is_co_cabang:
            ctk.CTkLabel(
                row_toko_i, text=cabang_relasi,
                bg_color=theme.T["BG_CARD"],
                fg_color=theme.T["WARNING_BG"], text_color=theme.T["WARNING_TEXT"],
                corner_radius=4, height=20, padx=6, font=f_10b
            ).pack(side="left", padx=(0, 4))
            _FastLabel(row_toko_i, text="→", text_color=theme.c("TEXT_MUTED"), fg_color=theme.c("BG_CARD"), font=f_11b, bg_token="BG_CARD", fg_token="TEXT_MUTED", ui_scale=ui_sc).pack(side="left", padx=(0, 4))

        btn_copy_kode = ctk.CTkButton(
            row_toko_i, text=kode_toko or "-", font=f_13bu,
            bg_color=theme.T["BG_CARD"],
            text_color=theme.T["LINK"], fg_color="transparent", hover_color=theme.T["LINK_HOVER"],
            width=24, height=22, cursor="hand2", command=aksi_copy_kode_inp
        )
        btn_copy_kode._is_kode_toko_remote_btn = True
        btn_copy_kode.pack(side="left", padx=(0, 4))

        teks_cabang_inp_awal = nama_cabang_lok if is_co_cabang else (f"({cabang_relasi})" if cabang_relasi else "")
        lbl_cabang_inp = _FastLabel(
            row_toko_i, text=teks_cabang_inp_awal,
            fg_color=theme.c("BG_CARD"), font=f_11b,
            text_color=theme.c("TEXT_SECONDARY") if is_co_cabang else theme.c("ACCENT_TEXT"),
            bg_token="BG_CARD", fg_token="TEXT_SECONDARY" if is_co_cabang else "ACCENT_TEXT",
            ui_scale=ui_sc
        )
        lbl_cabang_inp.pack(side="left", padx=(0, 6))

        nama_fallback_inp = nama_toko_asal or self._ekstrak_nama_toko_fallback(data.get('lokasi_asli', ''), kode_toko)
        lbl_nama_toko_inp = None
        if not is_co_cabang:
            lbl_nama_toko_inp = _FastLabel(
                row_toko_i, text=nama_fallback_inp,
                fg_color=theme.c("BG_CARD"), font=f_12b, text_color=theme.c("TEXT_PRIMARY"),
                bg_token="BG_CARD", fg_token="TEXT_PRIMARY",
                anchor="w", justify="left", wraplength=240, ui_scale=ui_sc
            )
            lbl_nama_toko_inp.pack(side="left", fill="x", expand=True)

        info_frame = theme.bind_tk_theme(tk.Frame(content_frame, bg=theme.c("BG_CARD"), bd=0, highlightthickness=0), bg="BG_CARD")
        info_frame.pack(fill="x")
        info_frame.columnconfigure(0, minsize=48)
        info_frame.columnconfigure(1, weight=1)
        row_i = 0

        if cabang_relasi and not is_co_cabang:
            _FastLabel(info_frame, text="Relasi", text_color=theme.c("TEXT_MUTED"), fg_color=theme.c("BG_CARD"), font=f_11, bg_token="BG_CARD", fg_token="TEXT_MUTED", anchor="w", ui_scale=ui_sc).grid(row=row_i, column=0, sticky="w", pady=2)
            ctk.CTkButton(
                info_frame,
                text=f"{no_komplain} ({cabang_relasi})",
                font=f_11b,
                bg_color=theme.T["BG_CARD"],
                text_color=theme.T["INFO_TEXT"], fg_color="transparent", hover_color=theme.T["BG_ELEVATED"],
                width=10, height=20, anchor="w", cursor="hand2",
                command=lambda n=no_komplain: self.salin_dengan_toast(n)
            ).grid(row=row_i, column=1, sticky="w", pady=2)
            row_i += 1

        _FastLabel(info_frame, text="Problem", text_color=theme.c("TEXT_MUTED"), fg_color=theme.c("BG_CARD"), font=f_11, bg_token="BG_CARD", fg_token="TEXT_MUTED", anchor="w", ui_scale=ui_sc).grid(row=row_i, column=0, sticky="nw", pady=2)
        lbl_problem_inp = _FastLabel(info_frame, text=str(data.get('masalah', '') or '').strip(), text_color=theme.c("TEXT_PRIMARY"), fg_color=theme.c("BG_CARD"), font=f_12b, bg_token="BG_CARD", fg_token="TEXT_PRIMARY", anchor="w", justify="left", wraplength=250, ui_scale=ui_sc)
        lbl_problem_inp.grid(row=row_i, column=1, sticky="ew", pady=2)

        row_i += 1
        _FastLabel(info_frame, text="PIC", text_color=theme.c("TEXT_MUTED"), fg_color=theme.c("BG_CARD"), font=f_11, bg_token="BG_CARD", fg_token="TEXT_MUTED", anchor="w", ui_scale=ui_sc).grid(row=row_i, column=0, sticky="nw", pady=2)
        lbl_oleh_inp = _FastLabel(info_frame, text=str(data.get('pengambil', '') or '').strip(), text_color=theme.c("SUCCESS_TEXT"), fg_color=theme.c("BG_CARD"), font=f_11b, bg_token="BG_CARD", fg_token="SUCCESS_TEXT", anchor="w", justify="left", wraplength=250, ui_scale=ui_sc)
        lbl_oleh_inp.grid(row=row_i, column=1, sticky="ew", pady=2)

        row_i += 1
        desc_wrap_i = ctk.CTkFrame(
            info_frame, bg_color=theme.T["BG_CARD"], fg_color=theme.T["BG_INSET"], corner_radius=6,
            border_width=1, border_color=theme.T["BORDER_SUBTLE"]
        )
        desc_wrap_i.grid(row=row_i, column=0, columnspan=2, sticky="ew", pady=(4, 4))

        desc_box_inp = theme.FastTextBox(
            desc_wrap_i, height=62, fg_color=theme.c("BG_INSET"),
            text_color=theme.c("TEXT_SECONDARY"), font=f_12, wrap="word", ui_scale=ui_sc,
            padx=8, pady=6, bg_token="BG_INSET", fg_token="TEXT_SECONDARY"
        )
        desc_box_inp.pack(fill="both", expand=True, padx=2, pady=2)
        desc_box_inp.insert("1.0", str(data.get('deskripsi', '') or '').strip())
        desc_box_inp.configure(state="disabled")

        wrap_inp_lbls = [lbl_problem_inp, lbl_oleh_inp] if lbl_nama_toko_inp is None else [lbl_nama_toko_inp, lbl_problem_inp, lbl_oleh_inp]
        self._ikat_wrap_dinamis_kartu(info_frame, wrap_inp_lbls)

        url_lamp = data.get('url_lampiran')
        if url_lamp:
            row_i += 1
            btn_lamp = ctk.CTkButton(
                info_frame, text=self._label_tombol_lampiran(url_lamp), font=f_11b,
                bg_color=theme.T["BG_CARD"],
                fg_color=theme.T["BG_ELEVATED"], hover_color=theme.T["BG_HOVER"],
                text_color=theme.T["INFO_TEXT"], border_width=1, border_color=theme.T["BORDER_SUBTLE"],
                height=24, command=lambda u=url_lamp, nk=no_komplain: self.buka_intip_lampiran(u, no_komplain=nk)
            )
            btn_lamp.grid(row=row_i, column=0, columnspan=2, sticky="w", pady=(2, 2))

        # === AREA PILIH IP TOKO (DROPDOWN FULL-WIDTH) ===
        ip_records_map = {}
        card_store_meta = {
            "kdcab": kode_toko_u if is_co_cabang else "",
            "nama_toko": nama_cabang_lok if is_co_cabang else (nama_fallback_inp if nama_fallback_inp != "-" else "")
        }
        if kode_toko and not is_co_cabang:
            _rec_cached = self._store_info_cache.get(kode_toko_u)
            if isinstance(_rec_cached, dict):
                card_store_meta["kdcab"] = str(_rec_cached.get("kdcab") or "").strip().upper()
                if _rec_cached.get("nama"):
                    card_store_meta["nama_toko"] = str(_rec_cached.get("nama")).strip()

        var_ip_terpilih = ctk.StringVar(value="Memuat daftar IP...")

        dropdown_ip = ctk.CTkOptionMenu(
            content_frame,
            variable=var_ip_terpilih,
            values=["Memuat daftar IP..."],
            height=28,
            bg_color=theme.T["BG_CARD"],
            fg_color=theme.T["BG_INPUT"],
            button_color=theme.T["BG_ELEVATED"],
            button_hover_color=theme.T["BG_HOVER"],
            dropdown_fg_color=theme.T["BG_SURFACE"],
            dropdown_hover_color=theme.T["BG_HOVER"],
            text_color=theme.T["TEXT_PRIMARY"],
            dropdown_text_color=theme.T["TEXT_PRIMARY"],
            font=f_11b,
            state="disabled"
        )
        dropdown_ip.pack(fill="x", pady=(8, 5))

        def muat_daftar_ip_toko():
            if not kode_toko:
                self.after(0, lambda: (
                    dropdown_ip.configure(values=["Kode toko kosong"], state="disabled"),
                    var_ip_terpilih.set("Kode toko kosong")
                ) if dropdown_ip.winfo_exists() else None)
                return

            try:
                import remote_toko
                records = []
                error = None

                if hasattr(remote_toko, "lookup_all_ips_by_code"):
                    records, error = remote_toko.lookup_all_ips_by_code(kode_toko)
                else:
                    rec, error = remote_toko.lookup_store_by_code(kode_toko)
                    if rec:
                        records = [rec]

                if error or not records:
                    pesan_err = error or "IP tidak ditemukan"
                    self.after(0, lambda p=pesan_err: (
                        dropdown_ip.configure(values=[p], state="disabled"),
                        var_ip_terpilih.set(p)
                    ) if dropdown_ip.winfo_exists() else None)
                    return

                opsi_list, mapping_baru = self._format_ip_options(records)
                kdcab_inp = str(records[0].get("kdcab") or "").strip().upper()
                nama_inp = str(records[0].get("nama") or "").strip()
                if kode_toko:
                    if len(self._store_info_cache) >= 500:
                        for _k_ev in list(self._store_info_cache.keys())[:100]:
                            self._store_info_cache.pop(_k_ev, None)
                    self._store_info_cache[str(kode_toko).strip().upper()] = records[0]

                def terapkan_opsi():
                    if not is_co_cabang:
                        if kdcab_inp:
                            card_store_meta["kdcab"] = kdcab_inp
                        if nama_inp:
                            card_store_meta["nama_toko"] = nama_inp
                        if kdcab_inp and kdcab_inp != kode_toko_u and lbl_cabang_inp.winfo_exists():
                            lbl_cabang_inp.configure(text=f"({kdcab_inp})")
                        if nama_inp and lbl_nama_toko_inp is not None and lbl_nama_toko_inp.winfo_exists():
                            lbl_nama_toko_inp.configure(text=nama_inp)
                    if not dropdown_ip.winfo_exists():
                        return
                    ip_records_map.clear()
                    ip_records_map.update(mapping_baru)
                    dropdown_ip.configure(values=opsi_list, state="normal")
                    var_ip_terpilih.set(opsi_list[0])

                self.after(0, terapkan_opsi)
            except Exception:
                self.after(0, lambda: (
                    dropdown_ip.configure(values=["Gagal memuat IP"], state="disabled"),
                    var_ip_terpilih.set("Gagal memuat IP")
                ) if dropdown_ip.winfo_exists() else None)

        threading.Thread(target=muat_daftar_ip_toko, daemon=True).start()

        def ambil_record_terpilih():
            return ip_records_map.get(var_ip_terpilih.get())

        # === TOMBOL AKSI SEKUNDER: VNC | Ping | (SQL OPSIONAL) ===
        btn_box = theme.bind_tk_theme(tk.Frame(content_frame, bg=theme.c("BG_CARD"), bd=0, highlightthickness=0), bg="BG_CARD")
        btn_box.pack(fill="x", pady=(0, 6))

        btn_vnc = ctk.CTkButton(
            btn_box, text="VNC", width=1, height=27, font=f_11b,
            bg_color=theme.T["BG_CARD"],
            command=lambda k=kode_toko, co=prefix: self.aksi_remote_toko_kartu(k, "vnc", co, selected_record=ambil_record_terpilih()),
            **theme.BTN_SECONDARY
        )
        btn_vnc.grid(row=0, column=0, padx=(0, 3), pady=2, sticky="ew")

        btn_ping = ctk.CTkButton(
            btn_box, text="Ping", width=1, height=27, font=f_11b,
            bg_color=theme.T["BG_CARD"],
            command=lambda k=kode_toko, co=prefix: self.aksi_remote_toko_kartu(k, "ping", co, selected_record=ambil_record_terpilih()),
            **theme.BTN_SECONDARY
        )

        btn_sql = ctk.CTkButton(
            btn_box, text="SQL", width=1, height=27, font=f_11b,
            bg_color=theme.T["BG_CARD"],
            command=lambda k=kode_toko: self.jalankan_sql_toko(k, selected_record=ambil_record_terpilih()),
            **theme.BTN_SECONDARY
        )

        parent_frame._inprog_card_refs = {
            "card": card,
            "header_accent": None,
            "content_frame": content_frame,
            "sla_banner": sla_banner,
            "sla_lbl": sla_lbl,
            "btn_box": btn_box,
            "btn_vnc": btn_vnc,
            "btn_ping": btn_ping,
            "btn_sql": btn_sql,
        }
        self._terapkan_layout_aksi_inprogress(parent_frame._inprog_card_refs)

        hdr_sol_inp = theme.bind_tk_theme(tk.Frame(content_frame, bg=theme.c("BG_CARD"), bd=0, highlightthickness=0), bg="BG_CARD")
        hdr_sol_inp.pack(fill="x", pady=(4, 2))
        _FastLabel(hdr_sol_inp, text="Solusi Penyelesaian", text_color=theme.c("TEXT_MUTED"), fg_color=theme.c("BG_CARD"), font=f_11b, bg_token="BG_CARD", fg_token="TEXT_MUTED", ui_scale=ui_sc).pack(side="left")

        draft_sol_awal, draft_sumber = self.ambil_draft_solusi_co(no_komplain)
        lbl_draft_badge = None
        if draft_sol_awal:
            if draft_sumber == "gagal_close":
                b_txt, b_tok = "· Gagal tutup (solusi dipulihkan)", "WARNING_TEXT"
            elif draft_sumber in ("pending", "batal_pending"):
                b_txt, b_tok = "· Solusi Pending dipulihkan", "SUCCESS_TEXT"
            else:
                b_txt, b_tok = "· Draft tersimpan", "ACCENT_TEXT"
            lbl_draft_badge = _FastLabel(
                hdr_sol_inp, text=b_txt, text_color=theme.c(b_tok),
                fg_color=theme.c("BG_CARD"), font=f_10b,
                bg_token="BG_CARD", fg_token=b_tok, ui_scale=ui_sc
            )
            lbl_draft_badge.pack(side="left", padx=(6, 0))

        teks_solusi = ctk.CTkTextbox(
            content_frame, height=56, font=f_12,
            bg_color=theme.T["BG_CARD"],
            fg_color=theme.T["BG_INPUT"], text_color=theme.T["TEXT_PRIMARY"],
            border_width=1, border_color=theme.T["WARNING_BORDER"] if (draft_sol_awal and draft_sumber == "gagal_close") else theme.T["BORDER_DEFAULT"]
        )
        teks_solusi.pack(fill="x", pady=(0, 4))
        parent_frame._inprog_card_refs["teks_solusi"] = teks_solusi
        if draft_sol_awal:
            teks_solusi.insert("1.0", draft_sol_awal)

        _draft_save_state = {"after_id": None}
        def _simpan_draft_sekarang(_ev=None):
            _draft_save_state["after_id"] = None
            try:
                if teks_solusi.winfo_exists():
                    isi_d = teks_solusi.get("1.0", "end").strip()
                    self.simpan_draft_solusi_co(no_komplain, isi_d, sumber="draft", sync=False)
            except Exception:
                pass

        def _jadwalkan_simpan_draft(_ev=None):
            if _draft_save_state["after_id"] is not None:
                try:
                    self.after_cancel(_draft_save_state["after_id"])
                except Exception:
                    pass
            _draft_save_state["after_id"] = self.after(600, _simpan_draft_sekarang)

        teks_solusi.bind("<KeyRelease>", _jadwalkan_simpan_draft, add="+")
        teks_solusi.bind("<FocusOut>", _simpan_draft_sekarang, add="+")
        if hasattr(teks_solusi, "_textbox") and teks_solusi._textbox is not None:
            teks_solusi._textbox.bind("<KeyRelease>", _jadwalkan_simpan_draft, add="+")
            teks_solusi._textbox.bind("<FocusOut>", _simpan_draft_sekarang, add="+")

        def kunci_refresh(event=None):
            try:
                if teks_solusi.winfo_exists():
                    masalah = f"{data.get('masalah', '')} {data.get('deskripsi', '')}"
                    self._aktif_solusi_widget = teks_solusi
                    self._aktif_solusi_no_co = no_komplain
                    if getattr(self, 'compact_mode', False):
                        self._buka_floating_smart_assistant(no_komplain, masalah, teks_solusi)
                    elif getattr(self, 'saran_aktif', None) != no_komplain:
                        self.saran_aktif = no_komplain
                        threading.Thread(target=self.ambil_saran_api, args=(masalah, teks_solusi), daemon=True).start()
            except Exception:
                pass

        teks_solusi.bind("<Button-1>", kunci_refresh, add="+")
        teks_solusi.bind("<FocusIn>", kunci_refresh, add="+")
        if hasattr(teks_solusi, "_textbox") and teks_solusi._textbox is not None:
            teks_solusi._textbox.bind("<Button-1>", kunci_refresh, add="+")
            teks_solusi._textbox.bind("<FocusIn>", kunci_refresh, add="+")

        timer_frame = theme.bind_tk_theme(tk.Frame(content_frame, bg=theme.c("BG_CARD"), bd=0, highlightthickness=0), bg="BG_CARD")
        timer_frame.pack(fill="x", pady=2)

        _FastLabel(timer_frame, text="Tunda:", text_color=theme.c("TEXT_MUTED"), fg_color=theme.c("BG_CARD"), font=f_11b, bg_token="BG_CARD", fg_token="TEXT_MUTED", ui_scale=ui_sc).pack(side="left", padx=(0, 6))
        ent_menit = ctk.CTkEntry(timer_frame, width=38, height=25, placeholder_text="0", bg_color=theme.T["BG_CARD"], fg_color=theme.T["BG_INPUT"], border_color=theme.T["BORDER_DEFAULT"], text_color=theme.T["TEXT_PRIMARY"])
        ent_menit.pack(side="left", padx=2)
        _FastLabel(timer_frame, text="mnt", text_color=theme.c("TEXT_MUTED"), fg_color=theme.c("BG_CARD"), font=f_11, bg_token="BG_CARD", fg_token="TEXT_MUTED", ui_scale=ui_sc).pack(side="left", padx=(2, 8))

        ent_detik = ctk.CTkEntry(timer_frame, width=38, height=25, placeholder_text="0", bg_color=theme.T["BG_CARD"], fg_color=theme.T["BG_INPUT"], border_color=theme.T["BORDER_DEFAULT"], text_color=theme.T["TEXT_PRIMARY"])
        ent_detik.pack(side="left", padx=2)
        _FastLabel(timer_frame, text="dtk", text_color=theme.c("TEXT_MUTED"), fg_color=theme.c("BG_CARD"), font=f_11, bg_token="BG_CARD", fg_token="TEXT_MUTED", ui_scale=ui_sc).pack(side="left", padx=(2, 0))

        def tandai_solusi_kosong():
            teks_solusi.configure(border_color=theme.T["DANGER"])
            teks_solusi.focus_set()
            self.tampilkan_toast_kecil("Isi solusi penyelesaian terlebih dahulu", 2200, "warning")
            self.after(2000, lambda: teks_solusi.configure(border_color=theme.T["BORDER_DEFAULT"]) if teks_solusi.winfo_exists() else None)

        def eksekusi_langsung(n, dt):
            if n in self.tiket_sedang_eksekusi:
                return
            solusi_isi = teks_solusi.get("1.0", "end").strip()
            if not solusi_isi:
                tandai_solusi_kosong()
                return

            # Simpan solusi terlebih dulu agar bila gagal tutup ke RESOLVED, teks tidak hilang
            self.simpan_draft_solusi_co(n, solusi_isi, sumber="eksekusi", sync=False)
            self.waktu_eksekusi_terakhir = time.time()
            self.tiket_sedang_eksekusi.add(n)
            self.tiket_inprogress_aktif.pop(n, None)
            self._hapus_kartu_inprogress(n)

            dt_copy = dict(dt)
            dt_copy['tab_id'] = dt.get('tab_id', 10)
            self.eksekusi_inprogress(n, solusi_isi, dt_copy)

        def pending_langsung(n, dt):
            solusi_isi = teks_solusi.get("1.0", "end").strip()
            if not solusi_isi:
                tandai_solusi_kosong()
                return
            m_val = ent_menit.get()
            d_val = ent_detik.get()

            try:
                import inprogres
                handler = inprogres.InprogressHandler(self)
                handler.atur_pending(n, solusi_isi, dt, m_val, d_val)
                if n in self.antrian_pending or n in self.tiket_sedang_eksekusi:
                    self.tiket_inprogress_aktif.pop(n, None)
                    self._hapus_kartu_inprogress(n)
            except Exception as e:
                self.tampilkan_popup_modern("Error Pending", f"Gagal memproses pending:\n{e}", "error")

        btn_action_bottom = ctk.CTkFrame(content_frame, bg_color=theme.T["BG_CARD"], fg_color=theme.T["BG_CARD"])
        btn_action_bottom.pack(fill="x", pady=(6, 0))

        def hitung_total_tunda():
            m_str = ent_menit.get().strip()
            d_str = ent_detik.get().strip()
            if not m_str and not d_str:
                return 0, True
            try:
                m_int = int(m_str) if m_str else 0
                d_int = int(d_str) if d_str else 0
                if m_int < 0 or d_int < 0:
                    return 0, False
                return (m_int * 60) + d_int, True
            except ValueError:
                return 0, False

        def aksi_tombol_utama(n=no_komplain, dt=data):
            total_dtk, valid = hitung_total_tunda()
            if not valid:
                self.tampilkan_toast_kecil("Format waktu tunda harus angka valid", 2200, "warning")
                return
            if total_dtk > 0:
                pending_langsung(n, dt)
            else:
                eksekusi_langsung(n, dt)

        btn_aksi_utama = ctk.CTkButton(
            btn_action_bottom,
            text="Selesaikan",
            font=f_12b,
            height=32,
            command=aksi_tombol_utama,
            **theme.BTN_PRIMARY_SUCCESS
        )
        btn_aksi_utama.pack(fill="x", pady=2)

        def _pindah_tab_ke_selesaikan(_event=None):
            if btn_aksi_utama.winfo_exists():
                btn_aksi_utama.focus_set()
            return "break"

        def _on_focus_in_selesai(_event=None):
            if btn_aksi_utama.winfo_exists():
                btn_aksi_utama.configure(border_width=2, border_color=theme.T["TEXT_PRIMARY"])

        def _on_focus_out_selesai(_event=None):
            if btn_aksi_utama.winfo_exists():
                btn_aksi_utama.configure(border_width=0)

        def _on_enter_selesai(_event=None):
            aksi_tombol_utama()
            return "break"

        try:
            teks_solusi._textbox.bind("<Tab>", _pindah_tab_ke_selesaikan)
            btn_aksi_utama.bind("<FocusIn>", _on_focus_in_selesai)
            btn_aksi_utama.bind("<FocusOut>", _on_focus_out_selesai)
            btn_aksi_utama.bind("<Return>", _on_enter_selesai)
            btn_aksi_utama.bind("<KP_Enter>", _on_enter_selesai)
        except Exception:
            pass

        def _isi_solusi_otomatis_paralel(teks_sol):
            if not teks_sol or not teks_solusi.winfo_exists():
                return
            teks_solusi.delete("1.0", "end")
            teks_solusi.insert("1.0", teks_sol)
            self.simpan_draft_solusi_co(no_komplain, teks_sol, sumber="draft", sync=False)
            teks_solusi.focus_set()

        def buka_relasikan_tiket(n=no_komplain, dt=data):
            try:
                import relasi
                handler = relasi.RelasiHandler(self)
                dt_copy = dict(dt)
                dt_copy["tab_id"] = dt.get("tab_id", 10)
                dt_copy["_on_solusi_paralel"] = _isi_solusi_otomatis_paralel
                if card_store_meta.get("kdcab"):
                    dt_copy["kdcab"] = card_store_meta["kdcab"]
                if card_store_meta.get("nama_toko"):
                    dt_copy["nama_toko"] = card_store_meta["nama_toko"]
                handler.tampilkan_popup_buat_relasi(n, dt_copy)
            except Exception as exc:
                self.tampilkan_popup_modern("Error Relasi", f"Gagal membuka form Relasi / Paralel CO:\n{exc}", "error")

        def buka_web_reg_tiket(n=no_komplain, dt=data):
            dt_copy = dict(dt)
            dt_copy["tab_id"] = dt.get("tab_id", 10)
            if card_store_meta.get("kdcab"):
                dt_copy["kdcab"] = card_store_meta["kdcab"]
            if card_store_meta.get("nama_toko"):
                dt_copy["nama_toko"] = card_store_meta["nama_toko"]
            self.buka_input_web_reg(no_komplain=n, data_tiket=dt_copy)

        row_rel_reg = ctk.CTkFrame(btn_action_bottom, fg_color="transparent")
        row_rel_reg.pack(fill="x", pady=(4, 2))
        row_rel_reg.columnconfigure(0, weight=1, uniform="inp_bottom_pair")
        row_rel_reg.columnconfigure(1, weight=1, uniform="inp_bottom_pair")

        btn_relasikan = ctk.CTkButton(
            row_rel_reg,
            text="Relasi / Paralel",
            width=1,
            font=f_11b,
            height=28,
            command=buka_relasikan_tiket,
            **theme.BTN_SECONDARY
        )
        btn_relasikan.grid(row=0, column=0, padx=(0, 3), sticky="ew")

        btn_web_reg = ctk.CTkButton(
            row_rel_reg,
            text="Input Web REG",
            width=1,
            font=f_11b,
            height=28,
            command=buka_web_reg_tiket,
            **theme.BTN_SECONDARY
        )
        btn_web_reg.grid(row=0, column=1, padx=(3, 0), sticky="ew")

        def update_tombol_dinamis(event=None):
            if not btn_aksi_utama.winfo_exists():
                return
            total_dtk, valid = hitung_total_tunda()
            if valid and total_dtk > 0:
                mm, ss = divmod(total_dtk, 60)
                btn_aksi_utama.configure(
                    text=f"Pending ({mm:02d}:{ss:02d})",
                    fg_color=theme.T["WARNING"],
                    text_color=theme.T["TEXT_ON_SOLID"],
                    hover_color=theme.T["WARNING_HOVER"]
                )
            else:
                btn_aksi_utama.configure(
                    text="Selesaikan",
                    fg_color=theme.T["SUCCESS"],
                    text_color=theme.T["TEXT_ON_SOLID"],
                    hover_color=theme.T["SUCCESS_HOVER"]
                )

        ent_menit.bind("<KeyRelease>", update_tombol_dinamis)
        ent_menit.bind("<FocusOut>", update_tombol_dinamis)
        ent_detik.bind("<KeyRelease>", update_tombol_dinamis)
        ent_detik.bind("<FocusOut>", update_tombol_dinamis)

    def buat_kartu_ui_reopen(self, no_komplain, data, parent_frame):
        ui_sc = self._ambil_skala_widget(parent_frame)
        f_11 = self._get_font(size=11)
        f_11b = self._get_font(size=11, weight="bold")
        f_11i = self._get_font(size=11, slant="italic")
        f_12b = self._get_font(size=12, weight="bold")
        f_12bu = self._get_font(size=12, weight="bold", underline=True)
        f_13b = self._get_font(size=13, weight="bold")

        card = ctk.CTkFrame(parent_frame, fg_color=theme.T["BG_CARD"], corner_radius=10, border_width=1, border_color=theme.T["DANGER_BORDER"])
        card.pack(fill="x", pady=4, padx=4)

        content = theme.bind_tk_theme(tk.Frame(card, bg=theme.c("BG_CARD"), bd=0, highlightthickness=0), bg="BG_CARD")
        content.pack(fill="both", expand=True, padx=12, pady=10)

        top_row = theme.bind_tk_theme(tk.Frame(content, bg=theme.c("BG_CARD"), bd=0, highlightthickness=0), bg="BG_CARD")
        top_row.pack(fill="x", pady=(0, 4))
        
        kode_toko_reop = str(data.get('kode_toko', '') or '').strip()
        box_reop_id = theme.bind_tk_theme(tk.Frame(top_row, bg=theme.c("BG_CARD"), bd=0, highlightthickness=0), bg="BG_CARD")
        box_reop_id.pack(side="left")
        ctk.CTkLabel(box_reop_id, text="REOPEN", bg_color=theme.T["BG_CARD"], fg_color=theme.T["DANGER_BG"], text_color=theme.T["DANGER_TEXT"], corner_radius=4, height=20, padx=6, font=self._get_font(size=10, weight="bold")).pack(side="left", padx=(0, 4))
        ctk.CTkButton(
            box_reop_id,
            text=no_komplain,
            font=f_13b,
            bg_color=theme.T["BG_CARD"],
            fg_color="transparent",
            hover_color=theme.T["BG_ELEVATED"],
            text_color=theme.T["DANGER_TEXT"],
            width=10,
            height=22,
            anchor="w",
            cursor="hand2",
            command=lambda n=no_komplain: self.salin_dengan_toast(n)
        ).pack(side="left", padx=(2, 0))
        if kode_toko_reop:
            is_cab_reop, nama_cab_reop = self._cek_info_co_cabang(
                kode_toko_reop, data.get('lokasi_asli', ''), data.get('cabang_relasi', '')
            )
            _FastLabel(box_reop_id, text="(", font=f_12b, text_color=theme.c("TEXT_MUTED"), fg_color=theme.c("BG_CARD"), bg_token="BG_CARD", fg_token="TEXT_MUTED", ui_scale=ui_sc).pack(side="left")
            btn_reop_kode = ctk.CTkButton(
                box_reop_id,
                text=kode_toko_reop,
                font=f_12bu,
                bg_color=theme.T["BG_CARD"],
                fg_color="transparent",
                hover_color=theme.T["LINK_HOVER"],
                text_color=theme.T["LINK"],
                width=10,
                height=22,
                cursor="hand2",
                command=lambda k=kode_toko_reop: self.buka_remote_toko_dengan_kode(k, salin=True)
            )
            btn_reop_kode._is_kode_toko_remote_btn = True
            btn_reop_kode.pack(side="left")
            if is_cab_reop and nama_cab_reop:
                _FastLabel(
                    box_reop_id, text=f" {nama_cab_reop}",
                    font=f_11b, text_color=theme.c("TEXT_SECONDARY"), fg_color=theme.c("BG_CARD"), bg_token="BG_CARD", fg_token="TEXT_SECONDARY", ui_scale=ui_sc
                ).pack(side="left")
            _FastLabel(box_reop_id, text=")", font=f_12b, text_color=theme.c("TEXT_MUTED"), fg_color=theme.c("BG_CARD"), bg_token="BG_CARD", fg_token="TEXT_MUTED", ui_scale=ui_sc).pack(side="left")
        
        # WADAH SISA WAKTU & TANGGAL BUAT
        info_waktu = theme.bind_tk_theme(tk.Frame(top_row, bg=theme.c("BG_CARD"), bd=0, highlightthickness=0), bg="BG_CARD")
        info_waktu.pack(side="right")
        
        sisa_wkt = data.get('sisa_waktu', '')
        if sisa_wkt:
            _FastLabel(info_waktu, text=str(sisa_wkt), font=f_11b, text_color=theme.c("WARNING_TEXT"), fg_color=theme.c("BG_CARD"), bg_token="BG_CARD", fg_token="WARNING_TEXT", anchor="e", ui_scale=ui_sc).pack(side="top", anchor="e")
            
        tgl = data.get('tanggal', '')
        if tgl:
            _FastLabel(info_waktu, text=str(tgl), font=f_11i, text_color=theme.c("TEXT_MUTED"), fg_color=theme.c("BG_CARD"), bg_token="BG_CARD", fg_token="TEXT_MUTED", anchor="e", ui_scale=ui_sc).pack(side="top", anchor="e")

        riwayat = data.get('riwayat', {})
        pic_lama = riwayat.get('pic_lama', data.get('pengambil', ''))
        jawaban_lama = riwayat.get('jawaban_lama', '(Tidak ditemukan)')
        pembuka = riwayat.get('pembuka', '')
        alasan = riwayat.get('alasan_reopen', data.get('deskripsi', ''))
        masalah = f"{data.get('masalah', '')} / {data.get('deskripsi', '')}"

        desc_box_reop = theme.FastTextBox(content, height=175, fg_color=theme.BG_INPUT, wrap="word", font=f_11, ui_scale=ui_sc, padx=6, pady=5)
        desc_box_reop.pack(fill="x", pady=8)
        
        # ----------------------------------------------------
        # KONFIGURASI WARNA TEKS DENGAN TAGS
        # ----------------------------------------------------
        desc_box_reop.tag_config("warna_pic", foreground=self.COLOR_SUCCESS)     # Hijau (Success)
        desc_box_reop.tag_config("warna_jwb", foreground=self.COLOR_WARNING)     # Kuning
        desc_box_reop.tag_config("warna_pembuka", foreground=self.COLOR_DANGER)   # Merah (Danger)
        desc_box_reop.tag_config("warna_alasan", foreground=self.COLOR_ORANGE)   # Oranye
        desc_box_reop.tag_config("warna_masalah", foreground=self.COLOR_ACCENT)   # Biru (Accent)

        # MENYUNTIKKAN TEKS DENGAN WARNA SPESIFIK
        desc_box_reop.insert("end", f"👨‍💻 PIC Sebelumnya : {pic_lama}\n", "warna_pic")
        desc_box_reop.insert("end", f"📝 Jawaban Solusi :\n- {jawaban_lama}\n\n", "warna_jwb")
        desc_box_reop.insert("end", f"⚠️ Dibuka Kembali Oleh : {pembuka}\n", "warna_pembuka")
        desc_box_reop.insert("end", f"💬 Pesan Reopen :\n- {alasan}\n\n", "warna_alasan")
        desc_box_reop.insert("end", f"📌 Masalah Awal : {masalah}", "warna_masalah")
        
        desc_box_reop.configure(state="disabled")

        btn_box = ctk.CTkFrame(content, fg_color="transparent")
        btn_box.pack(fill="x", pady=(2, 0))

        url_lamp_reop = data.get('url_lampiran')
        if url_lamp_reop:
            ctk.CTkButton(
                btn_box, text=self._label_tombol_lampiran(url_lamp_reop), height=28,
                font=ctk.CTkFont(size=11, weight="bold"),
                fg_color="#313244", hover_color="#45475a", text_color="#89dceb",
                command=lambda u=url_lamp_reop, nk=no_komplain: self.buka_intip_lampiran(u, no_komplain=nk)
            ).pack(side="left")

        def ambil_reopen():
            self.klik_ambil_reopen(no_komplain)
            self._hapus_kartu_reopen(no_komplain)

        ctk.CTkButton(btn_box, text="📥 AMBIL REOPEN", height=28, font=ctk.CTkFont(size=11, weight="bold"), fg_color=self.COLOR_DANGER, text_color="white", hover_color="#e06c75", command=ambil_reopen).pack(side="right")

    def _get_smart_assistant_file(self):
        """Ambil path file smart_assistant.json aktif dengan cache cek folder V:\ agar UI tidak freeze."""
        try:
            custom_p = str(self.config_data.get("smart_assistant_path", "") or "").strip() if hasattr(self, "config_data") else ""
            if custom_p:
                if custom_p.lower().endswith(".json"):
                    return custom_p
                if os.path.isdir(custom_p):
                    return os.path.join(custom_p, "smart_assistant.json")
                return custom_p
        except Exception:
            pass
        now_ts = time.time()
        last_chk = float(getattr(self, "_sa_dir_check_ts", 0.0) or 0.0)
        if (now_ts - last_chk) < 15.0 and hasattr(self, "_sa_dir_exists_cache"):
            return SMART_ASSISTANT_CENTRAL_FILE if self._sa_dir_exists_cache else SMART_ASSISTANT_FILE
        try:
            ada_v = os.path.isdir(SMART_ASSISTANT_CENTRAL_DIR)
        except Exception:
            ada_v = False
        self._sa_dir_check_ts = now_ts
        self._sa_dir_exists_cache = ada_v
        return SMART_ASSISTANT_CENTRAL_FILE if ada_v else SMART_ASSISTANT_FILE

    def _info_sumber_smart_assistant(self, path_override=None):
        """Kembalikan (path_aktif, mode_label, file_ada) untuk indikator UI."""
        custom_p = str(self.config_data.get("smart_assistant_path", "") or "").strip() if hasattr(self, "config_data") else ""
        if path_override is not None:
            p_raw = str(path_override or "").strip()
            if p_raw:
                p_use = os.path.join(p_raw, "smart_assistant.json") if os.path.isdir(p_raw) else p_raw
                mode_lbl = "Kustom"
            else:
                p_use = SMART_ASSISTANT_CENTRAL_FILE if os.path.isdir(SMART_ASSISTANT_CENTRAL_DIR) else SMART_ASSISTANT_FILE
                mode_lbl = "Terpusat" if os.path.isdir(SMART_ASSISTANT_CENTRAL_DIR) else "Lokal"
        else:
            p_use = self._get_smart_assistant_file()
            if custom_p:
                mode_lbl = "Kustom"
            elif os.path.normcase(os.path.abspath(p_use)) == os.path.normcase(os.path.abspath(SMART_ASSISTANT_CENTRAL_FILE)):
                mode_lbl = "Terpusat"
            else:
                mode_lbl = "Lokal"
        return p_use, mode_lbl, os.path.isfile(p_use)

    def _load_smart_assistant_data(self, use_cache=False):
        """Baca database Smart Assistant (terpusat di V:\dana\bot\ bila tersedia) dengan cache mtime."""
        sa_path = self._get_smart_assistant_file()
        with SMART_ASSISTANT_LOCK:
            if not os.path.exists(sa_path):
                self._sa_cache_mtime = None
                self._sa_cache_data = []
                self._sa_cache_path = sa_path
                return []
            if use_cache:
                now_stat = time.time()
                if (
                    getattr(self, '_sa_cache_path', None) == sa_path
                    and getattr(self, '_sa_cache_data', None) is not None
                    and (now_stat - float(getattr(self, '_sa_stat_check_ts', 0.0) or 0.0)) < 2.0
                ):
                    return self._sa_cache_data
                try:
                    mtime = os.path.getmtime(sa_path)
                    self._sa_stat_check_ts = now_stat
                    if (
                        getattr(self, '_sa_cache_path', None) == sa_path
                        and getattr(self, '_sa_cache_mtime', None) == mtime
                        and getattr(self, '_sa_cache_data', None) is not None
                    ):
                        return self._sa_cache_data
                except OSError:
                    pass
            with open(sa_path, 'r', encoding='utf-8-sig') as f:
                data = json.load(f)
            if not isinstance(data, list):
                raise ValueError("Format database Smart Assistant harus berupa daftar JSON.")
            try:
                self._sa_cache_mtime = os.path.getmtime(sa_path)
                self._sa_cache_data = data
                self._sa_cache_path = sa_path
            except OSError:
                pass
            return data

    def _save_smart_assistant_data(self, data):
        """Simpan secara atomik ke V:\dana\bot\smart_assistant.json (atau lokal bila V: offline)."""
        sa_path = self._get_smart_assistant_file()
        with SMART_ASSISTANT_LOCK:
            parent_sa = os.path.dirname(sa_path)
            if parent_sa:
                os.makedirs(parent_sa, exist_ok=True)
            temp_path = sa_path + '.tmp'
            with open(temp_path, 'w', encoding='utf-8') as f:
                json.dump(data, f, indent=4, ensure_ascii=False)
            os.replace(temp_path, sa_path)
            try:
                self._sa_cache_mtime = os.path.getmtime(sa_path)
                self._sa_cache_data = data
                self._sa_cache_path = sa_path
            except OSError:
                self._sa_cache_mtime = None
                self._sa_cache_data = None

    def _mark_smart_assistant_used(self, source_index, item_snapshot):
        """Tambah statistik saat template benar-benar diterapkan/disalin."""
        try:
            with SMART_ASSISTANT_LOCK:
                data = self._load_smart_assistant_data()
                idx = source_index if isinstance(source_index, int) else -1

                def cocok(row):
                    keys = ('kategori', 'hint', 'deskripsi', 'detail_masalah')
                    return all(row.get(k, '') == item_snapshot.get(k, '') for k in keys)

                if not (0 <= idx < len(data)) or not cocok(data[idx]):
                    idx = next((i for i, row in enumerate(data) if cocok(row)), -1)
                if idx < 0:
                    return

                item = data[idx]
                try:
                    jumlah = int(item.get('usage_count', item.get('jumlah_digunakan', 0)) or 0)
                except (TypeError, ValueError):
                    jumlah = 0
                item['usage_count'] = jumlah + 1
                item['last_used'] = time.strftime('%d-%m-%Y %H:%M:%S')
                item['last_used_ts'] = time.time()
                self._save_smart_assistant_data(data)
        except Exception as e:
            # Gagal memperbarui statistik tidak boleh menghalangi pengisian solusi tiket.
            print(f"Gagal memperbarui statistik Smart Assistant: {e}")

    def _build_smart_assistant_form(self, popup, item_data=None, on_save=None, button_text="Simpan Data"):
        """Form tambah/edit Smart Assistant yang responsif agar tombol Simpan selalu terlihat saat non-fullscreen."""
        item_data = item_data or {}
        self.update_idletasks()
        scr_w = max(800, int(popup.winfo_screenwidth()))
        scr_h = max(600, int(popup.winfo_screenheight()))

        # Ukuran adaptif terhadap layar & jendela utama (tidak melampaui batas layar saat bukan full screen)
        w_w = min(740, max(540, int(scr_w * 0.48)))
        w_h = min(760, max(520, int(scr_h * 0.80)))

        if getattr(self, "compact_mode", False):
            self.posisikan_popup_samping_compact(popup, w_w, w_h)
        else:
            try:
                ref_w = self.winfo_width() if self.winfo_ismapped() else w_w
                ref_h = self.winfo_height() if self.winfo_ismapped() else w_h
                ref_x = self.winfo_x() if self.winfo_ismapped() else 40
                ref_y = self.winfo_y() if self.winfo_ismapped() else 40
                px = ref_x + max(10, (ref_w - w_w) // 2)
                py = ref_y + max(10, (ref_h - w_h) // 2)
            except Exception:
                px, py = 40, 40

            px = max(12, min(px, scr_w - w_w - 12))
            py = max(12, min(py, scr_h - w_h - 36))
            popup.geometry(f"{w_w}x{w_h}+{px}+{py}")
        popup.minsize(500, 460)
        popup.attributes("-topmost", True)
        popup.grab_set()

        # Pasang footer di side="bottom" TERLEBIH DAHULU agar tinggi tombol Simpan selalu terjamin di layar non-fullscreen
        footer = ctk.CTkFrame(popup, fg_color=theme.T["BG_CARD"], corner_radius=0)
        footer.pack(fill="x", side="bottom")

        info_box = ctk.CTkFrame(footer, fg_color=theme.T["WARNING_BG"], corner_radius=6, border_width=1, border_color=theme.T["WARNING_BORDER"])
        info_box.pack(fill="x", padx=14, pady=(8, 6))
        ctk.CTkLabel(
            info_box,
            text="ℹ️ Template mengisi kotak solusi; penutupan CO tetap melalui tombol eksekusi & validasi.",
            text_color=theme.T["WARNING_TEXT"], font=ctk.CTkFont(size=10, weight="bold"),
            anchor="w", justify="left", wraplength=max(420, w_w - 56)
        ).pack(fill="x", pady=6, padx=8)

        btn_save = ctk.CTkButton(
            footer, text=button_text, fg_color=theme.T["SUCCESS"], hover_color=theme.T["SUCCESS_HOVER"],
            text_color=theme.T["TEXT_PRIMARY"], font=ctk.CTkFont(weight="bold", size=12), height=36
        )
        btn_save.pack(fill="x", padx=14, pady=(0, 10))

        header = ctk.CTkFrame(popup, fg_color=theme.T["BG_CARD"], corner_radius=0, height=46)
        header.pack(fill="x", side="top")
        header.pack_propagate(False)
        ctk.CTkLabel(
            header, text="🧠 FORM DATABASE SMART ASSISTANT",
            font=ctk.CTkFont(size=14, weight="bold"), text_color=theme.T["ACCENT_TEXT"]
        ).pack(side="left", padx=16, pady=10)

        scroll = ctk.CTkScrollableFrame(popup, fg_color="transparent")
        scroll.pack(fill="both", expand=True, padx=14, pady=(8, 4))

        def section_title(text, note=None):
            row = ctk.CTkFrame(scroll, fg_color="transparent")
            row.pack(fill="x", pady=(8, 3))
            ctk.CTkLabel(row, text=text, font=ctk.CTkFont(size=12, weight="bold"), text_color=theme.T["ACCENT_TEXT"]).pack(side="left")
            if note:
                ctk.CTkLabel(row, text=note, font=ctk.CTkFont(size=10), text_color=theme.T["TEXT_MUTED"]).pack(side="left", padx=8)

        def add_entry(label, key, placeholder, default=""):
            ctk.CTkLabel(scroll, text=label, font=ctk.CTkFont(size=11, weight="bold"), anchor="w").pack(fill="x", pady=(4, 2))
            entry = ctk.CTkEntry(scroll, height=30, placeholder_text=placeholder, font=ctk.CTkFont(size=11))
            entry.pack(fill="x")
            if default:
                entry.insert(0, str(default))
            fields[key] = entry
            return entry

        def add_textbox(label, key, placeholder, height, default="", note=None):
            label_row = ctk.CTkFrame(scroll, fg_color="transparent")
            label_row.pack(fill="x", pady=(6, 2))
            ctk.CTkLabel(label_row, text=label, font=ctk.CTkFont(size=11, weight="bold")).pack(side="left")
            if note:
                ctk.CTkLabel(label_row, text=note, font=ctk.CTkFont(size=10), text_color=theme.T["TEXT_MUTED"]).pack(side="left", padx=8)
            box = ctk.CTkTextbox(scroll, height=height, font=ctk.CTkFont(size=11), wrap="word", border_width=1, border_color=theme.T["BORDER_DEFAULT"])
            box.pack(fill="x")
            box.insert("1.0", str(default or ""))
            fields[key] = box
            return box

        fields = {}
        section_title("1. IDENTITAS & PENCOCOKAN MASALAH")
        add_entry("Kategori Umum", "kategori", "Contoh: Hardware, BAP, Software", item_data.get('kategori', ''))
        add_entry("Hint Khusus (API)", "hint", "Contoh: posmain, anak, gagal koneksi, database", item_data.get('hint', ''))
        ctk.CTkLabel(scroll, text="Pisahkan kata kunci menggunakan koma (,). Hint dipakai untuk mencocokkan tiket INPROGRESS.", text_color=theme.T["TEXT_MUTED"], font=ctk.CTkFont(size=10), anchor="w").pack(fill="x", pady=(2, 2))
        add_textbox("Detail Masalah", "detail_masalah", "Jelaskan gejala atau penyebab masalah...", 68, item_data.get('detail_masalah', ''))

        section_title("2. SYNTAX CMD", "Opsional")
        add_textbox("Perintah Command Prompt", "syntax_cmd", "Masukkan satu atau beberapa baris perintah CMD...", 76, item_data.get('syntax_cmd', ''))

        section_title("3. QUERY SQL", "Opsional")
        add_textbox("Query untuk referensi / pengecekan", "query_sql", "Masukkan query SQL...", 76, item_data.get('query_sql', ''))
        ctk.CTkLabel(scroll, text="Query hanya disimpan sebagai referensi dan disalin saat digunakan; tidak dijalankan otomatis.", text_color=theme.T["WARNING_TEXT"], font=ctk.CTkFont(size=10), anchor="w").pack(fill="x", pady=(2, 2))

        section_title("4. TEMPLATE SOLUSI / JAWABAN")
        add_textbox("Jawaban untuk diterapkan ke tiket INPROGRESS", "deskripsi", "Tuliskan langkah penyelesaian yang akan diisikan ke kotak Solusi Penyelesaian...", 96, item_data.get('template_solusi', item_data.get('deskripsi', '')))

        def collect_payload():
            return {
                'kategori': fields['kategori'].get().strip(),
                'hint': fields['hint'].get().strip(),
                'detail_masalah': fields['detail_masalah'].get('1.0', 'end').strip(),
                'syntax_cmd': fields['syntax_cmd'].get('1.0', 'end').strip(),
                'query_sql': fields['query_sql'].get('1.0', 'end').strip(),
                # 'deskripsi' dipertahankan sebagai nama field lama agar Smart Assistant lama tetap kompatibel.
                'deskripsi': fields['deskripsi'].get('1.0', 'end').strip(),
                'template_solusi': fields['deskripsi'].get('1.0', 'end').strip(),
            }

        def save_click():
            payload = collect_payload()
            if not payload['kategori'] or not payload['deskripsi']:
                self.tampilkan_popup_modern("Peringatan", "Kategori dan Template Solusi wajib diisi!", "warning")
                return
            if on_save:
                btn_save.configure(state="disabled", text="Menyimpan...")
                on_save(payload, btn_save)

        btn_save.configure(command=save_click)
        return fields

    def tampilkan_popup_tambah_data(self):
        popup = ctk.CTkToplevel(self)
        popup.title("Tambah Database Smart Assistant")

        def simpan(payload, tombol):
            def worker():
                try:
                    with SMART_ASSISTANT_LOCK:
                        data_ai = self._load_smart_assistant_data()
                        payload['usage_count'] = 0
                        payload['last_used'] = ""
                        payload['last_used_ts'] = 0
                        payload['created_at'] = time.strftime('%d-%m-%Y %H:%M:%S')
                        payload['created_at_ts'] = time.time()
                        payload['added_by_nik'] = str(self.kredensial.get("user", "") or "").strip()
                        payload['added_by_name'] = str(self.nama_user or "").strip()
                        data_ai.append(payload)
                        self._save_smart_assistant_data(data_ai)
                    self.after(0, lambda: self.tampilkan_popup_modern("Sukses", "Database masalah dan template solusi berhasil disimpan.", "success"))
                    self.after(0, lambda: self._refresh_quick_ai_search())
                    self.after(0, popup.destroy)
                except Exception as e:
                    pesan = str(e)
                    self.after(0, lambda p=pesan: self.tampilkan_popup_modern("Gagal Menyimpan", f"Database tidak dapat disimpan:\n{p}", "error"))
                    self.after(0, lambda: tombol.configure(state="normal", text="Simpan Data") if popup.winfo_exists() else None)
            threading.Thread(target=worker, daemon=True).start()

        self._build_smart_assistant_form(popup, on_save=simpan, button_text="SIMPAN DATA")

    def _salin_ke_clipboard(self, teks, tombol=None, teks_awal=None):
        """Salin teks ke clipboard dengan feedback singkat pada tombol."""
        if not teks:
            return
        try:
            self.clipboard_clear()
            self.clipboard_append(teks)
            self.update_idletasks()
            if tombol is not None and tombol.winfo_exists():
                awal = teks_awal or tombol.cget("text")
                tombol.configure(text="✓ TERSALIN")
                self.after(1100, lambda b=tombol, t=awal: b.configure(text=t) if b.winfo_exists() else None)
        except Exception as e:
            self.tampilkan_popup_modern("Clipboard", f"Gagal menyalin teks:\n{e}", "error")

    def _clear_quick_ai_search(self, event=None):
        """Kosongkan kotak cari cepat; jika mode slide/maximize aktif, tutup jika sudah kosong."""
        if getattr(self, '_quick_ai_after_id', None):
            try:
                self.after_cancel(self._quick_ai_after_id)
            except Exception:
                pass
            self._quick_ai_after_id = None

        query_now = ""
        if hasattr(self, 'ent_quick_ai_search') and self.ent_quick_ai_search.winfo_exists():
            query_now = self.ent_quick_ai_search.get().strip()
            self.ent_quick_ai_search.delete(0, "end")

        self._quick_ai_last_query = ""
        self._quick_ai_render_sig = None

        if hasattr(self, 'btn_quick_ai_clear') and self.btn_quick_ai_clear.winfo_exists():
            self.btn_quick_ai_clear.pack_forget()

        # Jika ditekan Escape (event != None) dan panel maximize sedang terbuka, tutup panel slide sekalian
        if event is not None and getattr(self, 'ai_panel_maximized', False):
            self.toggle_panel_ai_maximize(False)
            return

        if getattr(self, 'ai_panel_maximized', False):
            # Jika klik tombol X di kotak cari saat sedang mode slide penuh, tampilkan ulang semua data
            self._refresh_quick_ai_search(force=True)
            return

        self._batal_batch_quick_ai()
        if hasattr(self, 'frame_quick_ai_result') and self.frame_quick_ai_result.winfo_exists():
            self.frame_quick_ai_result.pack_forget()

    def toggle_panel_ai_maximize(self, force_state=None):
        """Buka/tutup panel Smart Assistant penuh secara inline (slide di area tengah tanpa popup baru)."""
        if force_state is None:
            self.ai_panel_maximized = not getattr(self, 'ai_panel_maximized', False)
        else:
            self.ai_panel_maximized = bool(force_state)

        if hasattr(self, 'btn_quick_ai_maximize') and self.btn_quick_ai_maximize.winfo_exists():
            if self.ai_panel_maximized:
                self.btn_quick_ai_maximize.configure(
                    text="⤡",
                    fg_color=theme.T["ACCENT_BG"],
                    text_color=theme.T["ACCENT_TEXT"],
                    border_color=theme.T["ACCENT_BORDER"],
                    hover_color=theme.T["BG_HOVER"]
                )
            else:
                self.btn_quick_ai_maximize.configure(
                    text="⤢",
                    fg_color=theme.T["BG_ELEVATED"],
                    text_color=theme.T["TEXT_SECONDARY"],
                    border_color=theme.T["BORDER_DEFAULT"],
                    hover_color=theme.T["BG_HOVER"]
                )

        self._quick_ai_render_sig = None
        self._refresh_quick_ai_search(force=True)

    def _tutup_floating_db_window(self):
        """Tutup panel Database Smart Assistant melayang (Mode Ringkas)."""
        aid = getattr(self, "_floating_db_focus_after_id", None)
        if aid is not None:
            try:
                self.after_cancel(aid)
            except Exception:
                pass
            self._floating_db_focus_after_id = None
        win = getattr(self, "_floating_db_win", None)
        if win is not None:
            try:
                if win.winfo_exists():
                    win.destroy()
            except Exception:
                pass
        self._floating_db_win = None
        self._floating_db_shell = None
        w = getattr(self, "_quick_ai_widgets", None)
        if isinstance(w, dict) and w.get("is_floating"):
            self._quick_ai_widgets = None

    def _posisikan_floating_db(self, win=None):
        """Tempel panel Database Smart Assistant melayang di sisi KIRI jika aplikasi mepet kanan, atau di KANAN jika mepet kiri."""
        w_db = win if win is not None else getattr(self, "_floating_db_win", None)
        if w_db is None or not w_db.winfo_exists():
            return
        try:
            self.update_idletasks()
            sc = self._ambil_skala_widget(self) or 0.8
            win_x = self.winfo_rootx()
            win_y = self.winfo_rooty()
            win_w = self.winfo_width()
            win_h = self.winfo_height()
            screen_w = self.winfo_screenwidth()
            screen_h = self.winfo_screenheight()

            panel_w_phys = max(380, min(int(540 * sc), max(360, screen_w - win_w - 16)))
            panel_h_phys = min(max(360, int(620 * sc)), max(340, int(win_h * 0.78)))

            space_left = win_x
            space_right = screen_w - (win_x + win_w)

            if space_left >= space_right:
                px = max(4, win_x - panel_w_phys - 4)
            else:
                px = min(max(4, screen_w - panel_w_phys - 4), win_x + win_w + 4)

            py = max(4, min(win_y + int(52 * sc), max(4, screen_h - panel_h_phys - 48)))
            w_db.geometry(f"{panel_w_phys}x{panel_h_phys}+{px}+{py}")
            w_db.lift()
        except Exception:
            pass

    def _dapatkan_wadah_floating_db(self):
        """Pastikan tk.Toplevel melayang untuk Database Smart Assistant (Mode Ringkas) tersedia & terposisikan."""
        win = getattr(self, "_floating_db_win", None)
        shell = getattr(self, "_floating_db_shell", None)
        if win is not None and win.winfo_exists() and shell is not None and shell.winfo_exists():
            self._floating_db_opened_ts = time.monotonic()
            self._posisikan_floating_db(win)
            return shell

        self._tutup_floating_db_window()
        win = tk.Toplevel(self)
        win.withdraw()
        win.overrideredirect(True)
        win.configure(bg=theme.c("BG_SURFACE"))
        try:
            win.attributes("-topmost", True)
        except Exception:
            pass

        shell = ctk.CTkFrame(
            win, fg_color=theme.T["BG_SURFACE"], corner_radius=8,
            border_width=1, border_color=theme.T["BORDER_ACTIVE"]
        )
        shell.pack(fill="both", expand=True)

        self._floating_db_win = win
        self._floating_db_shell = shell
        self._floating_db_opened_ts = time.monotonic()

        self._posisikan_floating_db(win)
        win.deiconify()
        try:
            win.lift()
        except Exception:
            pass

        win.bind("<Escape>", lambda _e: self._tutup_panel_quick_ai(), add="+")
        return shell

    def _panel_quick_ai_terbuka(self):
        if getattr(self, 'ai_panel_maximized', False):
            return True
        f_db = getattr(self, '_floating_db_win', None)
        if f_db is not None and f_db.winfo_exists():
            return True
        frm_res = getattr(self, 'frame_quick_ai_result', None)
        if frm_res is not None and frm_res.winfo_exists():
            try:
                return bool(frm_res.winfo_manager())
            except Exception:
                return False
        return False

    def _tutup_panel_quick_ai(self):
        """Tutup panel Database Smart Assistant (inline maupun melayang Mode Ringkas) dan kembalikan kolom tiket."""
        self._quick_ai_pending_close = False
        if getattr(self, '_quick_ai_after_id', None):
            try:
                self.after_cancel(self._quick_ai_after_id)
            except Exception:
                pass
            self._quick_ai_after_id = None

        self._batal_batch_quick_ai()
        self.ai_panel_maximized = False
        self._quick_ai_render_sig = None

        self._tutup_floating_db_window()

        if hasattr(self, 'btn_quick_ai_maximize') and self.btn_quick_ai_maximize.winfo_exists():
            self.btn_quick_ai_maximize.configure(
                text="⤢",
                fg_color=theme.T["BG_ELEVATED"],
                text_color=theme.T["TEXT_SECONDARY"],
                border_color=theme.T["BORDER_DEFAULT"],
                hover_color=theme.T["BG_HOVER"]
            )
        if hasattr(self, 'frame_quick_ai_result') and self.frame_quick_ai_result.winfo_exists():
            if self.frame_quick_ai_result.winfo_manager():
                self.frame_quick_ai_result.pack_forget()
        if hasattr(self, 'frame_cols') and self.frame_cols.winfo_exists():
            if not self.frame_cols.winfo_manager():
                self.frame_cols.pack(fill="both", expand=True)

    def _buka_kembali_quick_ai_jika_isi(self, event=None):
        """Jika user klik kembali ke kotak pencarian AI saat hasil sempat tertutup, tampilkan ulang hasilnya."""
        if self._panel_quick_ai_terbuka():
            return
        if not (hasattr(self, 'ent_quick_ai_search') and self.ent_quick_ai_search.winfo_exists()):
            return
        q = self.ent_quick_ai_search.get().strip()
        f_mode = getattr(self, 'quick_ai_filter_val', "Filter: Semua")
        a_mode = str(getattr(self, 'quick_ai_author_val', "Semua") or "Semua").strip()
        filter_on = (f_mode not in ("Filter: Semua", "Semua", "")) or (a_mode not in ("Semua", "Semua Orang", ""))
        if q or filter_on:
            self._refresh_quick_ai_search(force=True)

    def _schedule_quick_ai_search(self, event=None):
        """Debounce pencarian cepat (180ms) agar tidak berkedip/blink tiap ketik huruf."""
        if not (hasattr(self, 'ent_quick_ai_search') and self.ent_quick_ai_search.winfo_exists()):
            return
        query = self.ent_quick_ai_search.get().strip()

        if not query:
            if getattr(self, '_quick_ai_after_id', None):
                try:
                    self.after_cancel(self._quick_ai_after_id)
                except Exception:
                    pass
                self._quick_ai_after_id = None
            self._quick_ai_last_query = ""
            self._quick_ai_render_sig = None
            if hasattr(self, 'btn_quick_ai_clear') and self.btn_quick_ai_clear.winfo_exists():
                self.btn_quick_ai_clear.pack_forget()
            if getattr(self, 'ai_panel_maximized', False):
                self._refresh_quick_ai_search(force=True)
            else:
                if hasattr(self, 'frame_quick_ai_result') and self.frame_quick_ai_result.winfo_exists():
                    self.frame_quick_ai_result.pack_forget()
            return

        # Abaikan event jika teks tidak berubah (misal tombol Shift/Arrow/Ctrl)
        if event is not None and query == getattr(self, '_quick_ai_last_query', None):
            return
        self._quick_ai_last_query = query

        if hasattr(self, 'btn_quick_ai_clear') and self.btn_quick_ai_clear.winfo_exists():
            if not self.btn_quick_ai_clear.winfo_manager():
                self.btn_quick_ai_clear.pack(side="left", padx=(4, 0), after=self.ent_quick_ai_search)

        if getattr(self, '_quick_ai_after_id', None):
            try:
                self.after_cancel(self._quick_ai_after_id)
            except Exception:
                pass
        self._quick_ai_after_id = self.after(180, self._refresh_quick_ai_search)

    def _batal_batch_quick_ai(self):
        """Batalkan proses render bertahap sebelumnya agar tidak menumpuk."""
        self._quick_ai_batch_token = getattr(self, '_quick_ai_batch_token', 0) + 1
        if getattr(self, '_quick_ai_batch_after_id', None):
            try:
                self.after_cancel(self._quick_ai_batch_after_id)
            except Exception:
                pass
            self._quick_ai_batch_after_id = None

    def _get_quick_ai_fonts(self):
        """Cache CTkFont sekali saja agar tidak membuat ratusan objek font baru tiap render."""
        fonts = getattr(self, '_quick_ai_fonts', None)
        if fonts is not None:
            return fonts
        fonts = {
            'kat': ctk.CTkFont(size=12, weight="bold"),
            'ringkas': ctk.CTkFont(size=11),
            'btn': ctk.CTkFont(size=10, weight="bold"),
            'hint': ctk.CTkFont(size=10, slant="italic"),
            'hdr': ctk.CTkFont(size=10, weight="bold"),
            'copy': ctk.CTkFont(size=9, weight="bold"),
            'tk_mono': ("Consolas", 9),
            'tk_sans': ("Segoe UI", 9),
        }
        self._quick_ai_fonts = fonts
        return fonts

    def _ensure_quick_ai_widgets(self, container=None, is_floating=False):
        """Bangun kerangka wadah hasil pencarian + fixed bottom dock tombol '+' (mendukung inline & melayang Mode Ringkas)."""
        root_box = container if container is not None else self.frame_quick_ai_result
        w = getattr(self, '_quick_ai_widgets', None)
        if w and w.get('root') is root_box and bool(w.get('is_floating')) == bool(is_floating) and w['msg_lbl'].winfo_exists():
            return w

        self._batal_batch_quick_ai()
        for child in root_box.winfo_children():
            child.destroy()

        # Header khusus saat panel diperluas atau melayang di Mode Ringkas
        max_header = ctk.CTkFrame(
            root_box, fg_color=theme.T["BG_ELEVATED"], corner_radius=6, height=32,
            border_width=1, border_color=theme.T["BORDER_SUBTLE"]
        )
        max_header.pack_propagate(False)

        lbl_max_title = ctk.CTkLabel(
            max_header, text="DATABASE SMART ASSISTANT",
            font=self._get_font(size=12, weight="bold"), text_color=theme.T["ACCENT_TEXT"]
        )
        lbl_max_title.pack(side="left", padx=10)

        lbl_max_count = ctk.CTkLabel(
            max_header, text="",
            font=self._get_font(size=10), text_color=theme.T["TEXT_SECONDARY"]
        )
        lbl_max_count.pack(side="left", padx=4)

        ctk.CTkButton(
            max_header, text="➖", width=28, height=24,
            fg_color=theme.T["BG_SURFACE"], text_color=theme.T["TEXT_PRIMARY"], hover_color=theme.T["BG_HOVER"],
            border_width=1, border_color=theme.T["BORDER_DEFAULT"],
            font=self._get_font(size=11, weight="bold"),
            command=lambda: self.toggle_panel_ai_maximize(False)
        ).pack(side="right", padx=(4, 6), pady=5)

        ctk.CTkButton(
            max_header, text="↻ Refresh", width=78, height=24,
            fg_color=theme.T["BG_SURFACE"], text_color=theme.T["TEXT_PRIMARY"], hover_color=theme.T["BG_HOVER"],
            border_width=1, border_color=theme.T["BORDER_DEFAULT"],
            font=self._get_font(size=10, weight="bold"),
            command=lambda: self._refresh_quick_ai_search(force=True)
        ).pack(side="right", padx=2, pady=5)

        # Fixed Bottom Dock: di-pack di side="bottom" SEBELUM scroll_wrap agar tidak pernah tertutup/terpotong
        bottom_dock = ctk.CTkFrame(
            root_box, fg_color=theme.T["BG_ELEVATED"], corner_radius=6,
            border_width=1, border_color=theme.T["BORDER_SUBTLE"]
        )

        row_plus = ctk.CTkFrame(bottom_dock, fg_color="transparent")
        row_plus.pack(fill="x", padx=8, pady=(5, 4))

        btn_plus_bawah = ctk.CTkButton(
            row_plus,
            text="+ Tambah Data",
            width=110,
            height=24,
            corner_radius=6,
            fg_color=theme.T["BG_SURFACE"],
            hover_color=theme.T["BG_HOVER"],
            border_width=1,
            border_color=theme.T["ACCENT_BORDER"],
            text_color=theme.T["ACCENT_TEXT"],
            font=self._get_font(size=10, weight="bold"),
            command=self.tampilkan_popup_tambah_data
        )
        btn_plus_bawah.pack(side="left")

        lbl_footer = ctk.CTkLabel(
            row_plus,
            text="",
            font=self._get_font(size=9), text_color=theme.T["TEXT_MUTED"],
            anchor="e"
        )
        lbl_footer.pack(side="right", fill="x", expand=True, padx=(8, 0))

        msg_lbl = ctk.CTkLabel(
            root_box,
            text="",
            text_color=theme.T["TEXT_MUTED"],
            font=self._get_font(size=11)
        )

        scroll_wrap = ctk.CTkScrollableFrame(
            root_box,
            fg_color="transparent",
            height=148
        )
        try:
            if hasattr(scroll_wrap, "_parent_canvas") and scroll_wrap._parent_canvas is not None:
                scroll_wrap._parent_canvas.configure(yscrollincrement=20)
                scroll_wrap._parent_canvas._fast_scroll_configured = True
                scroll_wrap._parent_canvas.bind("<MouseWheel>", lambda e, sw=scroll_wrap: self._scroll_quick_ai_canvas(sw, e))
            scroll_wrap.bind("<MouseWheel>", lambda e, sw=scroll_wrap: self._scroll_quick_ai_canvas(sw, e))
        except Exception:
            pass

        self._quick_ai_widgets = {
            'root': root_box,
            'is_floating': bool(is_floating),
            'max_header': max_header,
            'lbl_max_count': lbl_max_count,
            'msg_lbl': msg_lbl,
            'scroll_wrap': scroll_wrap,
            'bottom_dock': bottom_dock,
            'lbl_footer': lbl_footer,
        }
        return self._quick_ai_widgets

    def _scroll_quick_ai_canvas(self, parent_scroll, event):
        """Scroll responsif (~100px per notch roda mouse) untuk daftar Database Smart Assistant."""
        try:
            canvas = getattr(parent_scroll, '_parent_canvas', None)
            if canvas is None:
                return "break"
            if not getattr(canvas, '_fast_scroll_configured', False):
                try:
                    canvas.configure(yscrollincrement=20)
                except Exception:
                    pass
                canvas._fast_scroll_configured = True
            delta = getattr(event, 'delta', 0)
            if delta:
                units = int(round((-delta / 120.0) * 5))
                if units == 0:
                    units = -1 if delta > 0 else 1
                canvas.yview_scroll(units, "units")
            elif getattr(event, 'num', None) == 4:
                canvas.yview_scroll(-5, "units")
            elif getattr(event, 'num', None) == 5:
                canvas.yview_scroll(5, "units")
        except Exception:
            pass
        return "break"

    def _buat_kartu_quick_ai(self, parent_scroll, source_index, item, jml_pakai, is_maximized=False):
        """Render 1 kartu hasil Smart Assistant murni native Tkinter (dual-theme Dark/Light, header 3 baris rapi, adaptif Mode Penuh & Mode Ringkas)."""
        fonts = self._get_quick_ai_fonts()
        is_compact = bool(getattr(self, "compact_mode", False))

        kategori = str(item.get('kategori', 'Umum') or 'Umum').strip()
        hint_str = str(item.get('hint', '-') or '-').strip()
        author_str = str(item.get('added_by_name') or item.get('added_by_nik') or '').strip()
        cmd_text = str(item.get('syntax_cmd') or '').strip()
        sql_text = str(item.get('query_sql') or '').strip()
        solusi_text = str(item.get('template_solusi') or item.get('deskripsi') or '').strip()
        detail_m_raw = str(item.get('detail_masalah') or '').strip()
        # Tampilkan detail_masalah jika ada dan tidak duplikat persis dengan template_solusi
        if detail_m_raw and re.sub(r'\s+', ' ', detail_m_raw).lower() != re.sub(r'\s+', ' ', solusi_text).lower():
            ringkasan_detail = re.sub(r'\s+', ' ', detail_m_raw)
        else:
            ringkasan_detail = ""
        terakhir = str(item.get('last_used') or '').strip()

        # Token warna aktif (adaptif Dark & Light mode dari theme.py)
        card_bg = theme.c("BG_CARD")
        card_brd = theme.c("BORDER_DEFAULT")
        box_bg = theme.c("BG_INSET")
        box_hdr_bg = theme.c("BG_ELEVATED")
        box_brd = theme.c("BORDER_SUBTLE")
        txt_pri = theme.c("TEXT_PRIMARY")
        txt_sec = theme.c("TEXT_SECONDARY")
        txt_mut = theme.c("TEXT_MUTED")
        txt_dis = theme.c("TEXT_DISABLED")
        btn_surf = theme.c("BG_SURFACE")
        btn_hov = theme.c("BG_HOVER")
        acc_bg = theme.c("ACCENT")
        acc_hov = theme.c("ACCENT_HOVER")
        acc_txt = theme.c("ACCENT_TEXT")
        on_solid = theme.c("TEXT_ON_SOLID")
        suc_txt = theme.c("SUCCESS_TEXT")
        warn_txt = theme.c("WARNING_TEXT")
        info_txt = theme.c("INFO_TEXT")
        dng_bg = theme.c("DANGER_BG")
        dng_txt = theme.c("DANGER_TEXT")
        dng_brd = theme.c("DANGER_BORDER")

        card = tk.Frame(
            parent_scroll,
            bg=card_bg,
            highlightbackground=card_brd,
            highlightcolor=card_brd,
            highlightthickness=1,
            bd=0
        )
        card.pack(fill="x", padx=4, pady=(2, 6))

        def forward_scroll(event):
            return self._scroll_quick_ai_canvas(parent_scroll, event)

        # === BARIS 1 HEADER: PROGRAM + META (x pakai / author) + EDIT & HAPUS ===
        row_head = tk.Frame(card, bg=card_bg, bd=0, highlightthickness=0)
        row_head.pack(fill="x", padx=8, pady=(6, 2))

        lbl_kat = tk.Label(
            row_head, text=f"■ {kategori}",
            bg=card_bg, fg=suc_txt,
            font=("Segoe UI", 10, "bold"), anchor="w"
        )
        lbl_kat.pack(side="left")

        state_pakai = {'count': jml_pakai}
        teks_pakai = f"• {jml_pakai}x" if not (is_maximized and terakhir) else f"• {jml_pakai}x • {terakhir}"
        lbl_pakai = tk.Label(
            row_head, text=teks_pakai,
            bg=card_bg, fg=acc_txt,
            font=("Segoe UI", 8, "bold")
        )
        lbl_pakai.pack(side="left", padx=(6, 4))

        lbl_author = None
        if author_str:
            lbl_author = tk.Label(
                row_head, text=f"• {author_str}",
                bg=card_bg, fg=info_txt,
                font=("Segoe UI", 8, "bold")
            )
            lbl_author.pack(side="left", padx=(2, 4))

        def hapus_item(idx=source_index, kat=kategori):
            konfirmasi = messagebox.askyesno("Konfirmasi Hapus", f"Yakin ingin menghapus data '{kat}'?", parent=self)
            if not konfirmasi:
                return
            try:
                with SMART_ASSISTANT_LOCK:
                    data_now = self._load_smart_assistant_data(use_cache=False)
                    if 0 <= idx < len(data_now):
                        data_now.pop(idx)
                        self._save_smart_assistant_data(data_now)
                self._quick_ai_render_sig = None
                self._refresh_quick_ai_search(force=True)
            except Exception as e:
                self.tampilkan_popup_modern("Error", f"Gagal menghapus data:\n{e}", "error")

        def edit_item(idx=source_index, rec=item):
            win_edit = ctk.CTkToplevel(self)
            win_edit.title("Edit Database Smart Assistant")

            def simpan_perubahan(payload, tombol):
                try:
                    with SMART_ASSISTANT_LOCK:
                        data_now = self._load_smart_assistant_data(use_cache=False)
                        if not (0 <= idx < len(data_now)):
                            raise IndexError("Data tidak ditemukan atau sudah berubah.")
                        old = data_now[idx]
                        payload['usage_count'] = old.get('usage_count', old.get('jumlah_digunakan', 0))
                        payload['last_used'] = old.get('last_used', '')
                        payload['last_used_ts'] = old.get('last_used_ts', 0)
                        payload['created_at'] = old.get('created_at', '')
                        payload['created_at_ts'] = old.get('created_at_ts', 0)
                        payload['added_by_nik'] = old.get('added_by_nik', '')
                        payload['added_by_name'] = old.get('added_by_name', '')
                        data_now[idx] = payload
                        self._save_smart_assistant_data(data_now)
                    win_edit.destroy()
                    self._quick_ai_render_sig = None
                    self._refresh_quick_ai_search(force=True)
                    self.tampilkan_popup_modern("Tersimpan", "Perubahan database berhasil disimpan.", "success")
                except Exception as e:
                    tombol.configure(state="normal", text="SIMPAN PERUBAHAN")
                    self.tampilkan_popup_modern("Error", f"Gagal menyimpan perubahan:\n{e}", "error")

            self._build_smart_assistant_form(win_edit, item_data=rec, on_save=simpan_perubahan, button_text="SIMPAN PERUBAHAN")

        wrap_hapus = tk.Frame(
            row_head, bg=dng_brd, padx=1, pady=1, bd=0, highlightthickness=0
        )
        wrap_hapus.pack(side="right", padx=(4, 0))
        btn_hapus = tk.Button(
            wrap_hapus, text="🗑" if is_compact else "🗑 Hapus",
            bg=card_bg, activebackground=dng_bg,
            fg=dng_txt, activeforeground=dng_txt,
            font=("Segoe UI", 8, "bold"),
            bd=0, relief="flat", padx=6 if is_compact else 7, pady=1, cursor="hand2",
            command=hapus_item
        )
        btn_hapus.pack()
        btn_hapus.bind("<Enter>", lambda _e, b=btn_hapus, c=dng_bg: b.configure(bg=c))
        btn_hapus.bind("<Leave>", lambda _e, b=btn_hapus, c=card_bg: b.configure(bg=c))

        btn_edit = tk.Button(
            row_head, text="✏" if is_compact else "✏ Edit",
            bg=acc_bg, activebackground=acc_hov,
            fg=on_solid, activeforeground=on_solid,
            font=("Segoe UI", 8, "bold"),
            bd=0, relief="flat", padx=7 if is_compact else 9, pady=2, cursor="hand2",
            command=edit_item
        )
        btn_edit.pack(side="right", padx=(6, 0))
        btn_edit.bind("<Enter>", lambda _e, b=btn_edit, c=acc_hov: b.configure(bg=c))
        btn_edit.bind("<Leave>", lambda _e, b=btn_edit, c=acc_bg: b.configure(bg=c))

        # === BARIS 2 HEADER: DETAIL MASALAH (UTUH, TIDAK PERNAH TERPOTONG) ===
        wrap_w = 340 if is_compact else (960 if is_maximized else 760)
        lbl_detail = None
        if ringkasan_detail:
            lbl_detail = tk.Label(
                card, text=ringkasan_detail,
                bg=card_bg, fg=txt_pri,
                font=("Segoe UI", 9), anchor="w", justify="left", wraplength=wrap_w
            )
            lbl_detail.pack(fill="x", padx=8, pady=(0, 2))

        # === BARIS 3 HEADER: HINT (TEPAT DI ATAS SYNTAX, WARNA AMBER TENANG) ===
        lbl_hint = tk.Label(
            card, text=f"Hint: {hint_str}",
            bg=card_bg, fg=warn_txt,
            font=("Segoe UI", 8, "italic"), anchor="w", justify="left", wraplength=wrap_w
        )
        lbl_hint.pack(fill="x", padx=8, pady=(0, 5))

        for wg in [card, row_head, lbl_kat, lbl_pakai, lbl_hint, wrap_hapus, btn_hapus, btn_edit] + ([lbl_author] if lbl_author else []) + ([lbl_detail] if lbl_detail else []):
            wg.bind("<MouseWheel>", forward_scroll)

        # === AREA KONTEN: 3 KOLOM DI MODE PENUH | TUMPUK VERTIKAL + SEMBUNYIKAN KOSONG DI MODE RINGKAS ===
        grid_detail = tk.Frame(card, bg=card_bg, bd=0, highlightthickness=0)
        grid_detail.pack(fill="x", padx=8, pady=(0, 7))
        grid_detail.bind("<MouseWheel>", forward_scroll)

        items_kotak = [
            (">_ SYNTAX CMD", suc_txt, cmd_text, "(Tidak ada syntax CMD)", True, False, False),
            ("🗄 QUERY SQL", acc_txt, sql_text, "(Tidak ada query SQL)", True, False, True),
            ("💡 TEMPLATE SOLUSI", warn_txt, solusi_text, "(Belum ada template solusi)", False, True, False),
        ]

        if is_compact:
            # Mode Ringkas: hanya tampilkan kotak yang berisi agar hemat ruang & tombol Copy selalu terlihat utuh
            kotak_tampil = [it for it in items_kotak if it[2]]
            if not kotak_tampil:
                kotak_tampil = [items_kotak[2]]
        else:
            for col_idx in range(3):
                grid_detail.columnconfigure(col_idx, weight=1, uniform="quick_ai_cols")
            kotak_tampil = items_kotak

        def buat_kotak(idx_pos, judul, warna_judul, isi_teks, placeholder, is_mono=True, is_solusi=False, is_sql=False):
            box_card = tk.Frame(
                grid_detail, bg=box_bg,
                highlightbackground=box_brd, highlightcolor=box_brd,
                highlightthickness=1, bd=0
            )
            if is_compact:
                box_card.pack(fill="x", pady=(0, 5) if idx_pos < (len(kotak_tampil) - 1) else (0, 0))
            else:
                padx_cfg = (0, 4) if idx_pos == 0 else ((4, 0) if idx_pos == 2 else (4, 4))
                box_card.grid(row=0, column=idx_pos, padx=padx_cfg, sticky="nsew")

            hdr = tk.Frame(box_card, bg=box_hdr_bg, height=24, bd=0, highlightthickness=0)
            hdr.pack(fill="x", padx=1, pady=(1, 0))
            hdr.pack_propagate(False)

            lbl_hdr = tk.Label(
                hdr, text=judul, bg=box_hdr_bg, fg=warna_judul,
                font=("Segoe UI", 8, "bold"), anchor="w"
            )
            lbl_hdr.pack(side="left", padx=6)

            cp_bg = btn_surf if isi_teks else box_hdr_bg
            cp_fg = txt_pri if isi_teks else txt_dis
            btn_cp = tk.Button(
                hdr, text="📋 Copy",
                bg=cp_bg,
                activebackground=btn_hov,
                fg=cp_fg,
                activeforeground=txt_pri,
                disabledforeground=txt_dis,
                font=("Segoe UI", 8, "bold"),
                bd=0, relief="flat", padx=7, pady=0,
                cursor="hand2" if isi_teks else "arrow",
                state="normal" if isi_teks else "disabled"
            )
            btn_cp.pack(side="right", padx=4, pady=2)
            if isi_teks:
                btn_cp.bind("<Enter>", lambda _e, b=btn_cp, c=btn_hov: b.configure(bg=c))
                btn_cp.bind("<Leave>", lambda _e, b=btn_cp, c=cp_bg: b.configure(bg=c))

            def aksi_copy(t=isi_teks, b=btn_cp, idx_s=source_index, rec_s=item):
                if not t:
                    return
                self._salin_ke_clipboard(t, b, "📋 Copy")
                if is_solusi:
                    state_pakai['count'] += 1
                    waktu_now = time.strftime('%d-%m-%Y %H:%M:%S')
                    if lbl_pakai.winfo_exists():
                        lbl_pakai.configure(
                            text=f"• {state_pakai['count']}x • {waktu_now}" if is_maximized else f"• {state_pakai['count']}x"
                        )
                    threading.Thread(
                        target=self._mark_smart_assistant_used,
                        args=(idx_s, rec_s),
                        daemon=True
                    ).start()

            btn_cp.configure(command=aksi_copy)

            if is_compact:
                n_lines = max(2, min(4, len(isi_teks.splitlines()) + (len(isi_teks) // 58))) if isi_teks else 2
            else:
                n_lines = 4

            txt = tk.Text(
                box_card, height=n_lines, bg=box_bg,
                fg=txt_pri if isi_teks else txt_mut,
                font=fonts['tk_mono'] if is_mono else fonts['tk_sans'],
                wrap="word", bd=0, highlightthickness=0, relief="flat",
                padx=6, pady=4,
                selectbackground=acc_bg, selectforeground=on_solid,
                cursor="hand2" if (is_sql and isi_teks) else "xterm"
            )
            txt.pack(fill="both", expand=True, padx=2, pady=(2, 3))
            txt.insert("1.0", isi_teks if isi_teks else placeholder)
            txt.configure(state="disabled")

            def on_txt_wheel(event, tb=txt):
                try:
                    first, last = tb.yview()
                    delta = getattr(event, 'delta', 0)
                    if (first <= 0.001 and last >= 0.999) or (delta > 0 and first <= 0.001) or (delta < 0 and last >= 0.999):
                        return forward_scroll(event)
                    steps = int(round((-delta / 120.0) * 2))
                    if steps == 0:
                        steps = -1 if delta > 0 else 1
                    tb.yview_scroll(steps, "units")
                    return "break"
                except Exception:
                    return forward_scroll(event)
            txt.bind("<MouseWheel>", on_txt_wheel)

            if is_sql and isi_teks:
                txt.bind("<Button-1>", lambda _e, fn=aksi_copy: (fn(), "break")[1])

            for wg in (box_card, hdr, lbl_hdr, btn_cp):
                wg.bind("<MouseWheel>", forward_scroll)

        for idx_pos, (jdl, wrn, isi, ph, is_m, is_sol, is_sq) in enumerate(kotak_tampil):
            buat_kotak(idx_pos, jdl, wrn, isi, ph, is_mono=is_m, is_solusi=is_sol, is_sql=is_sq)

    def _cocok_filter_konten_ai(self, item, filter_mode):
        """Filter data Smart Assistant berdasarkan jenis isi konten (Semua, Syntax CMD, Query SQL, Template Solusi, CMD + SQL)."""
        fm = str(filter_mode or "Filter: Semua").strip()
        if fm in ("Filter: Semua", "Semua", ""):
            return True
        has_cmd = bool(str(item.get("syntax_cmd") or "").strip())
        has_sql = bool(str(item.get("query_sql") or "").strip())
        has_tpl = bool(str(item.get("template_solusi") or item.get("deskripsi") or "").strip())

        if fm == "Syntax CMD":
            return has_cmd
        if fm == "Query SQL":
            return has_sql
        if fm == "Template Solusi":
            return has_tpl
        if fm == "CMD + SQL":
            return has_cmd and has_sql
        return True

    def _refresh_quick_ai_search(self, event=None, force=False):
        """Render hasil Smart Assistant + filter jenis konten + fixed bottom dock tombol '+'."""
        self._quick_ai_after_id = None
        if not (hasattr(self, 'ent_quick_ai_search') and self.ent_quick_ai_search.winfo_exists()):
            return
        if not (hasattr(self, 'frame_quick_ai_result') and self.frame_quick_ai_result.winfo_exists()):
            return

        query = self.ent_quick_ai_search.get().strip()
        is_max = bool(getattr(self, 'ai_panel_maximized', False))
        filter_mode = getattr(self, 'quick_ai_filter_val', "Filter: Semua")
        author_mode = str(getattr(self, 'quick_ai_author_val', "Semua") or "Semua").strip()
        nik_login_ai = str(self.kredensial.get("user", "") or "").strip().lower()
        author_filter_on = author_mode not in ("Semua", "Semua Orang", "")
        filter_aktif = (filter_mode not in ("Filter: Semua", "Semua", "")) or author_filter_on

        # Kelola tombol X di kotak cari
        if hasattr(self, 'btn_quick_ai_clear') and self.btn_quick_ai_clear.winfo_exists():
            if query:
                if not self.btn_quick_ai_clear.winfo_manager():
                    self.btn_quick_ai_clear.pack(side="left", padx=(4, 0), after=self.ent_quick_ai_search)
            else:
                if self.btn_quick_ai_clear.winfo_manager():
                    self.btn_quick_ai_clear.pack_forget()

        is_compact_floating = bool(getattr(self, "compact_mode", False))

        # Jika tidak ada pencarian, tidak ada filter konten, DAN tidak dalam mode slide penuh -> tutup panel hasil
        if not query and not filter_aktif and not is_max:
            self._batal_batch_quick_ai()
            self._quick_ai_render_sig = None
            self._tutup_floating_db_window()
            if self.frame_quick_ai_result.winfo_manager():
                self.frame_quick_ai_result.pack_forget()
            if hasattr(self, 'frame_cols') and not self.frame_cols.winfo_manager():
                self.frame_cols.pack(fill="both", expand=True)
            return

        if is_compact_floating:
            # Mode Ringkas: tampilkan Database Smart Assistant melayang di samping kiri/kanan agar daftar tiket tidak terdorong!
            if self.frame_quick_ai_result.winfo_manager():
                self.frame_quick_ai_result.pack_forget()
            if hasattr(self, 'frame_cols') and not self.frame_cols.winfo_manager():
                self.frame_cols.pack(fill="both", expand=True)
            shell_db = self._dapatkan_wadah_floating_db()
            w = self._ensure_quick_ai_widgets(container=shell_db, is_floating=True)
            if not w['max_header'].winfo_manager():
                w['max_header'].pack(fill="x", padx=6, pady=(6, 4))
            # Jaga fokus tetap di kotak cari agar user bisa terus mengetik dengan mulus
            ent_q = getattr(self, "ent_quick_ai_search", None)
            if ent_q is not None and ent_q.winfo_exists():
                def _keep_search_focus():
                    try:
                        if ent_q.winfo_exists():
                            e_in = getattr(ent_q, "_entry", None)
                            if e_in is not None and e_in.winfo_exists():
                                e_in.focus_set()
                    except Exception:
                        pass
                self.after(15, _keep_search_focus)
        else:
            self._tutup_floating_db_window()
            w = self._ensure_quick_ai_widgets(container=self.frame_quick_ai_result, is_floating=False)

            # Atur posisi panel: mode slide penuh vs mode bar cepat di atas kolom
            if is_max:
                if hasattr(self, 'frame_cols') and self.frame_cols.winfo_manager():
                    self.frame_cols.pack_forget()
                if not self.frame_quick_ai_result.winfo_manager() or self.frame_quick_ai_result.pack_info().get('expand') != 1:
                    self.frame_quick_ai_result.pack_forget()
                    self.frame_quick_ai_result.pack(fill="both", expand=True, padx=5, pady=(0, 5))
                if not w['max_header'].winfo_manager():
                    w['max_header'].pack(fill="x", padx=6, pady=(6, 4))
            else:
                if hasattr(self, 'frame_cols') and not self.frame_cols.winfo_manager():
                    self.frame_cols.pack(fill="both", expand=True)
                if w['max_header'].winfo_manager():
                    w['max_header'].pack_forget()
                if not self.frame_quick_ai_result.winfo_manager() or self.frame_quick_ai_result.pack_info().get('expand') != 0:
                    self.frame_quick_ai_result.pack_forget()
                    self.frame_quick_ai_result.pack(fill="x", padx=5, pady=(0, 8), before=self.frame_cols)

        # Pasang fixed bottom dock di side="bottom" sebelum scroll_wrap agar tombol '+' tidak pernah tertutup
        if not w['bottom_dock'].winfo_manager():
            w['bottom_dock'].pack(fill="x", side="bottom", padx=6, pady=(2, 2))

        try:
            data_ai = self._load_smart_assistant_data(use_cache=not force)
        except Exception as e:
            self._batal_batch_quick_ai()
            if w['scroll_wrap'].winfo_manager():
                w['scroll_wrap'].pack_forget()
            w['lbl_footer'].configure(text=f"Total {0} data  |  Tekan Esc untuk tutup")
            w['msg_lbl'].configure(text=f"Gagal membaca database Smart Assistant: {e}", text_color=self.COLOR_DANGER)
            if not w['msg_lbl'].winfo_manager():
                w['msg_lbl'].pack(padx=12, pady=10, anchor="w")
            self._quick_ai_render_sig = ("ERR", is_max, filter_mode, str(e))
            return

        q_low = query.lower()
        indexed = list(enumerate(data_ai))

        def searchable(item):
            if not self._cocok_filter_konten_ai(item, filter_mode):
                return False
            if author_filter_on:
                item_name = str(item.get('added_by_name', '') or '').strip().lower()
                item_nik = str(item.get('added_by_nik', '') or '').strip().lower()
                if author_mode == "Hanya NIK Saya":
                    if nik_login_ai and item_nik != nik_login_ai:
                        return False
                else:
                    target_auth = author_mode.lower()
                    if target_auth != item_name and target_auth != item_nik:
                        return False
            if not query:
                return True
            parts = [
                item.get('kategori', ''), item.get('hint', ''), item.get('detail_masalah', ''),
                item.get('deskripsi', ''), item.get('template_solusi', ''),
                item.get('syntax_cmd', ''), item.get('query_sql', '')
            ]
            return q_low in " ".join(str(x or "") for x in parts).lower()

        cocok = [(i, item) for i, item in indexed if searchable(item)]
        mode = getattr(self, 'quick_ai_sort_val', "Paling sering digunakan")

        def usage(item):
            try:
                return int(item.get('usage_count', item.get('jumlah_digunakan', 0)) or 0)
            except (TypeError, ValueError):
                return 0

        def timestamp(item, key):
            try:
                return float(item.get(key, 0) or 0)
            except (TypeError, ValueError):
                return 0.0

        if mode == "Paling sering digunakan":
            cocok.sort(key=lambda pair: (usage(pair[1]), timestamp(pair[1], 'last_used_ts')), reverse=True)
        elif mode == "Terakhir digunakan":
            cocok.sort(key=lambda pair: timestamp(pair[1], 'last_used_ts'), reverse=True)
        elif mode == "Nama A-Z":
            cocok.sort(key=lambda pair: str(pair[1].get('kategori', '')).lower())
        else:
            cocok.sort(key=lambda pair: timestamp(pair[1], 'created_at_ts'), reverse=True)

        if is_max or is_compact_floating:
            w['lbl_max_count'].configure(text=f"({len(cocok)} dari {len(data_ai)} data)")

        if not cocok:
            sig = ("EMPTY", is_max, query, filter_mode, len(data_ai))
            if not force and getattr(self, '_quick_ai_render_sig', None) == sig:
                return
            self._batal_batch_quick_ai()
            self._quick_ai_render_sig = sig
            if w['scroll_wrap'].winfo_manager():
                w['scroll_wrap'].pack_forget()
            w['lbl_footer'].configure(text=f"0 hasil (Total {len(data_ai)} data)  |  Klik + di atas untuk tambah data")
            pesan_kosong = (
                f"Tidak ada data Smart Assistant yang cocok untuk filter '{filter_mode}'" + (f" & '{query}'." if query else ".")
            )
            w['msg_lbl'].configure(text=pesan_kosong, text_color="gray")
            if not w['msg_lbl'].winfo_manager():
                w['msg_lbl'].pack(padx=12, pady=12, anchor="w")
            return

        fingerprint = tuple(
            (idx, item.get('kategori', ''), item.get('detail_masalah', ''), item.get('hint', ''), usage(item), item.get('last_used', ''), item.get('syntax_cmd', ''), item.get('query_sql', ''), item.get('template_solusi', item.get('deskripsi', '')))
            for idx, item in cocok
        )
        sig = ("LIST", is_max, bool(getattr(self, "compact_mode", False)), theme.get_mode(), mode, filter_mode, len(data_ai), fingerprint)
        if not force and getattr(self, '_quick_ai_render_sig', None) == sig:
            return
        self._quick_ai_render_sig = sig

        # Batalkan batch render lama jika masih berjalan
        self._batal_batch_quick_ai()
        token_aktif = self._quick_ai_batch_token

        if w['msg_lbl'].winfo_manager():
            w['msg_lbl'].pack_forget()

        scroll_wrap = w['scroll_wrap']
        scroll_wrap.pack_forget()

        for child in scroll_wrap.winfo_children():
            child.destroy()

        if is_max or is_compact_floating:
            scroll_wrap.pack(fill="both", expand=True, padx=4, pady=(2, 2))
        else:
            tinggi_scroll = 164 if len(cocok) == 1 else 212
            scroll_wrap.configure(height=tinggi_scroll)
            scroll_wrap.pack(fill="x", expand=False, padx=4, pady=(2, 2))

        total_item = len(cocok)
        page_size = 20
        batch_size = 5
        page_state = {'rendered': 0, 'more_frame': None}

        def update_footer(tampil_count):
            if not w['lbl_footer'].winfo_exists():
                return
            if is_max:
                if tampil_count < total_item:
                    txt_f = f"{tampil_count}/{total_item} hasil (Total {len(data_ai)}) • Scroll muat lagi • Esc tutup"
                else:
                    txt_f = f"{total_item}/{len(data_ai)} data • Esc kembali"
            elif total_item == 1:
                txt_f = f"1 hasil (Total {len(data_ai)}) • ⤢ penuh • Esc tutup"
            elif tampil_count < total_item:
                txt_f = f"{tampil_count}/{total_item} cocok (Total {len(data_ai)}) • Scroll muat lagi"
            else:
                txt_f = f"{total_item} cocok (Total {len(data_ai)}) • Esc tutup"
            w['lbl_footer'].configure(text=txt_f)

        update_footer(min(page_size, total_item))

        try:
            scroll_wrap._parent_canvas.yview_moveto(0)
        except Exception:
            pass

        def forward_scroll_more(event):
            return self._scroll_quick_ai_canvas(scroll_wrap, event)

        def pasang_tombol_muat_lagi():
            if getattr(self, '_quick_ai_batch_token', 0) != token_aktif:
                return
            if not scroll_wrap.winfo_exists():
                return
            sisa = total_item - page_state['rendered']
            if sisa <= 0:
                return
            tambah_n = min(page_size, sisa)
            mf_bg = theme.c("BG_SURFACE")
            bm_bg = theme.c("BG_ELEVATED")
            bm_hov = theme.c("BG_HOVER")
            bm_fg = theme.c("ACCENT_TEXT")
            mf = tk.Frame(scroll_wrap, bg=mf_bg, bd=0, highlightthickness=0)
            mf.pack(fill="x", padx=4, pady=(4, 8))
            btn_more = tk.Button(
                mf,
                text=f"⬇  Muat {tambah_n} Data Lagi  (Sisa {sisa})",
                bg=bm_bg, activebackground=bm_hov,
                fg=bm_fg, activeforeground=theme.c("TEXT_PRIMARY"),
                font=("Segoe UI", 9, "bold"),
                bd=0, relief="flat", pady=6, cursor="hand2",
                command=lambda: muat_halaman_berikutnya()
            )
            btn_more.pack(fill="x")
            btn_more.bind("<Enter>", lambda _e, b=btn_more, c=bm_hov: b.configure(bg=c))
            btn_more.bind("<Leave>", lambda _e, b=btn_more, c=bm_bg: b.configure(bg=c))
            mf.bind("<MouseWheel>", forward_scroll_more)
            btn_more.bind("<MouseWheel>", forward_scroll_more)
            page_state['more_frame'] = mf

        def render_rentang(mulai_idx, batas_akhir):
            if getattr(self, '_quick_ai_batch_token', 0) != token_aktif:
                return
            if not scroll_wrap.winfo_exists():
                return
            akhir_batch = min(mulai_idx + batch_size, batas_akhir)
            for pos in range(mulai_idx, akhir_batch):
                s_idx, rec = cocok[pos]
                self._buat_kartu_quick_ai(scroll_wrap, s_idx, rec, usage(rec), is_maximized=is_max)
            page_state['rendered'] = akhir_batch
            update_footer(akhir_batch)
            if akhir_batch < batas_akhir:
                self._quick_ai_batch_after_id = self.after(15, lambda nxt=akhir_batch, lim=batas_akhir: render_rentang(nxt, lim))
            else:
                self._quick_ai_batch_after_id = None
                if akhir_batch < total_item:
                    pasang_tombol_muat_lagi()

        def muat_halaman_berikutnya():
            if getattr(self, '_quick_ai_batch_token', 0) != token_aktif:
                return
            mf = page_state.get('more_frame')
            if mf is not None and mf.winfo_exists():
                mf.destroy()
            page_state['more_frame'] = None
            mulai_baru = page_state['rendered']
            batas_baru = min(mulai_baru + page_size, total_item)
            if mulai_baru < batas_baru:
                render_rentang(mulai_baru, batas_baru)

        # Render 20 data teratas terlebih dahulu secara bertahap (5 kartu / 15ms)
        render_rentang(0, min(page_size, total_item))

    def tampilkan_kelola_data_ai(self, initial_query="", initial_sort=None, initial_filter=None):
        """Buka manajemen Smart Assistant sebagai panel slide inline di area tengah (tanpa jendela popup baru)."""
        if initial_query and hasattr(self, 'ent_quick_ai_search') and self.ent_quick_ai_search.winfo_exists():
            self.ent_quick_ai_search.delete(0, "end")
            self.ent_quick_ai_search.insert(0, str(initial_query))
        if initial_sort:
            self.quick_ai_sort_val = initial_sort
        if initial_filter:
            self.quick_ai_filter_val = initial_filter
        self._sinkronkan_tombol_filter_ai()
        self.toggle_panel_ai_maximize(True)

    def _kumpulkan_daftar_author_ai(self):
        """Ambil daftar unik nama penambah (added_by_name / fallback added_by_nik) dari smart_assistant.json."""
        seen_low = {}
        try:
            items = self._load_smart_assistant_data(use_cache=True) or []
        except Exception:
            items = []
        for it in items:
            if not isinstance(it, dict):
                continue
            nama_a = str(it.get("added_by_name") or "").strip()
            nik_a = str(it.get("added_by_nik") or "").strip()
            val = nama_a or nik_a
            if val:
                k_low = val.lower()
                if k_low not in seen_low:
                    seen_low[k_low] = val
        nama_login = str(getattr(self, "nama_user", "") or "").strip()
        if nama_login and nama_login.lower() not in seen_low:
            seen_low[nama_login.lower()] = nama_login
        return sorted(seen_low.values(), key=lambda s: s.lower())

    def _ada_filter_ai_non_default(self):
        s_val = str(getattr(self, "quick_ai_sort_val", "Paling sering digunakan") or "Paling sering digunakan").strip()
        f_val = str(getattr(self, "quick_ai_filter_val", "Filter: Semua") or "Filter: Semua").strip()
        a_val = str(getattr(self, "quick_ai_author_val", "Semua") or "Semua").strip()
        return (
            s_val != "Paling sering digunakan"
            or f_val not in ("Filter: Semua", "Semua", "")
            or a_val not in ("Semua", "Semua Orang", "")
        )

    def _sinkronkan_tombol_filter_ai(self):
        btn = getattr(self, "btn_quick_ai_filter_gear", None)
        if btn is None or not btn.winfo_exists():
            return
        if self._ada_filter_ai_non_default():
            btn.configure(
                text="Filter •",
                fg_color=theme.T["ACCENT_BG"],
                text_color=theme.T["ACCENT_TEXT"],
                hover_color=theme.T["BG_HOVER"],
                border_width=1,
                border_color=theme.T["ACCENT_BORDER"]
            )
        else:
            btn.configure(
                text="Filter",
                fg_color=theme.T["BG_ELEVATED"],
                text_color=theme.T["TEXT_SECONDARY"],
                hover_color=theme.T["BG_HOVER"],
                border_width=1,
                border_color=theme.T["BORDER_DEFAULT"]
            )

    def _tutup_filter_ai_popover(self):
        pop = getattr(self, "_filter_ai_popover", None)
        if pop is not None:
            try:
                if pop.winfo_exists():
                    pop.destroy()
            except Exception:
                pass
        self._filter_ai_popover = None

    def buka_pengaturan_filter_ai(self):
        """Anchored live-apply popover tepat di bawah tombol Filter (tanpa modal OS, tanpa tombol Terapkan/Batal)."""
        if getattr(self, "_filter_ai_popover", None) is not None and self._filter_ai_popover.winfo_exists():
            self._tutup_filter_ai_popover()
            return
        self._tutup_link_health_popover()

        pop = ctk.CTkFrame(
            self, width=300,
            fg_color=theme.T["BG_SURFACE"],
            corner_radius=10,
            border_width=1,
            border_color=theme.T["BORDER_ACTIVE"]
        )
        self._filter_ai_popover = pop

        # Header tipis + tautan Reset kondisional (hanya muncul saat ada filter aktif)
        hdr = ctk.CTkFrame(pop, fg_color="transparent")
        hdr.pack(fill="x", padx=14, pady=(10, 6))
        ctk.CTkLabel(
            hdr, text="Filter & Urutan",
            font=self._get_font(size=12, weight="bold"),
            text_color=theme.T["TEXT_PRIMARY"]
        ).pack(side="left")

        btn_reset_link = ctk.CTkButton(
            hdr, text="Reset", width=46, height=20,
            fg_color="transparent", hover_color=theme.T["BG_ELEVATED"],
            text_color=theme.T["ACCENT_TEXT"],
            font=self._get_font(size=11, weight="bold")
        )

        def sync_reset_vis():
            if not btn_reset_link.winfo_exists():
                return
            if self._ada_filter_ai_non_default():
                if not btn_reset_link.winfo_manager():
                    btn_reset_link.pack(side="right")
            else:
                if btn_reset_link.winfo_manager():
                    btn_reset_link.pack_forget()

        ctk.CTkFrame(pop, height=1, fg_color=theme.T["BORDER_SUBTLE"]).pack(fill="x", padx=12, pady=(0, 8))

        nama_login = str(getattr(self, "nama_user", "") or "").strip()
        nik_now = str(self.kredensial.get("user", "") or "").strip()

        def apply_live(_val=None):
            self.quick_ai_sort_val = opt_sort.get()
            raw_f = opt_flt.get()
            self.quick_ai_filter_val = "Filter: Semua" if raw_f == "Semua" else raw_f
            self.quick_ai_author_val = label_to_val.get(opt_auth.get(), "Semua")
            self._sinkronkan_tombol_filter_ai()
            sync_reset_vis()
            self._refresh_quick_ai_search(force=True)

        # 1. Urutkan
        ctk.CTkLabel(pop, text="Urutkan", font=self._get_font(size=11, weight="bold"), text_color=theme.T["TEXT_MUTED"], anchor="w").pack(fill="x", padx=14)
        opt_sort = ctk.CTkOptionMenu(
            pop, height=30,
            values=["Paling sering digunakan", "Terakhir digunakan", "Nama A-Z", "Terbaru ditambahkan"],
            fg_color=theme.T["BG_INPUT"], button_color=theme.T["BG_ELEVATED"], button_hover_color=theme.T["BG_HOVER"],
            dropdown_fg_color=theme.T["BG_SURFACE"], dropdown_hover_color=theme.T["BG_HOVER"],
            text_color=theme.T["TEXT_PRIMARY"], dropdown_text_color=theme.T["TEXT_PRIMARY"],
            font=self._get_font(size=11),
            command=apply_live
        )
        opt_sort.set(getattr(self, "quick_ai_sort_val", "Paling sering digunakan"))
        opt_sort.pack(fill="x", padx=14, pady=(2, 8))

        # 2. Konten (tanpa prefix duplikat "Filter:")
        ctk.CTkLabel(pop, text="Konten", font=self._get_font(size=11, weight="bold"), text_color=theme.T["TEXT_MUTED"], anchor="w").pack(fill="x", padx=14)
        cur_f_raw = str(getattr(self, "quick_ai_filter_val", "Filter: Semua") or "Filter: Semua").strip()
        cur_f_disp = "Semua" if cur_f_raw in ("Filter: Semua", "Semua", "") else cur_f_raw
        opt_flt = ctk.CTkOptionMenu(
            pop, height=30,
            values=["Semua", "Syntax CMD", "Query SQL", "Template Solusi", "CMD + SQL"],
            fg_color=theme.T["BG_INPUT"], button_color=theme.T["BG_ELEVATED"], button_hover_color=theme.T["BG_HOVER"],
            dropdown_fg_color=theme.T["BG_SURFACE"], dropdown_hover_color=theme.T["BG_HOVER"],
            text_color=theme.T["TEXT_PRIMARY"], dropdown_text_color=theme.T["TEXT_PRIMARY"],
            font=self._get_font(size=11),
            command=apply_live
        )
        opt_flt.set(cur_f_disp)
        opt_flt.pack(fill="x", padx=14, pady=(2, 8))

        # 3. Ditambahkan Oleh
        ctk.CTkLabel(pop, text="Ditambahkan Oleh", font=self._get_font(size=11, weight="bold"), text_color=theme.T["TEXT_MUTED"], anchor="w").pack(fill="x", padx=14)
        daftar_nama = self._kumpulkan_daftar_author_ai()
        opsi_author = ["Semua"]
        label_to_val = {"Semua": "Semua"}
        cur_auth_raw = str(getattr(self, "quick_ai_author_val", "Semua") or "Semua").strip()
        selected_label = "Semua"

        for nm in daftar_nama:
            is_saya = bool(
                (nama_login and nm.lower() == nama_login.lower())
                or (nik_now and nm.lower() == nik_now.lower())
            )
            lbl = f"{nm} (Saya)" if is_saya else nm
            opsi_author.append(lbl)
            label_to_val[lbl] = nm
            if cur_auth_raw.lower() == nm.lower():
                selected_label = lbl
            elif cur_auth_raw == "Hanya NIK Saya" and is_saya:
                selected_label = lbl

        opt_auth = ctk.CTkOptionMenu(
            pop, height=30,
            values=opsi_author,
            fg_color=theme.T["BG_INPUT"], button_color=theme.T["BG_ELEVATED"], button_hover_color=theme.T["BG_HOVER"],
            dropdown_fg_color=theme.T["BG_SURFACE"], dropdown_hover_color=theme.T["BG_HOVER"],
            text_color=theme.T["TEXT_PRIMARY"], dropdown_text_color=theme.T["TEXT_PRIMARY"],
            font=self._get_font(size=11),
            command=apply_live
        )
        opt_auth.set(selected_label)
        opt_auth.pack(fill="x", padx=14, pady=(2, 14))

        def do_reset():
            opt_sort.set("Paling sering digunakan")
            opt_flt.set("Semua")
            opt_auth.set("Semua")
            apply_live()

        btn_reset_link.configure(command=do_reset)
        sync_reset_vis()

        # Posisikan menempel tepat di bawah tombol Filter (rata kanan terhadap tombol Filter)
        try:
            self.update_idletasks()
            btn_f = self.btn_quick_ai_filter_gear
            sc = self._ambil_skala_widget(self) or 0.8
            right_edge = (btn_f.winfo_rootx() + btn_f.winfo_width() - self.winfo_rootx()) / sc
            top_y = (btn_f.winfo_rooty() + btn_f.winfo_height() - self.winfo_rooty()) / sc + 6
            px = max(12, right_edge - 300)
            pop.place(x=px, y=max(64, top_y))
            pop.tkraise()
        except Exception:
            pop.place(relx=0.55, y=108)
            pop.tkraise()

    def _tutup_floating_smart_assistant(self):
        """Tutup panel Smart Assistant melayang (Mode Ringkas)."""
        aid = getattr(self, "_floating_sa_focus_after_id", None)
        if aid is not None:
            try:
                self.after_cancel(aid)
            except Exception:
                pass
            self._floating_sa_focus_after_id = None

        win = getattr(self, "_floating_sa_win", None)
        if win is not None:
            try:
                if win.winfo_exists():
                    win.destroy()
            except Exception:
                pass
        self._floating_sa_win = None
        self._floating_sa_scroll = None
        self._floating_sa_no_co = None
        self._floating_sa_target_widget = None

    def _pointer_di_floating_sa(self):
        win = getattr(self, "_floating_sa_win", None)
        if win is None:
            return False
        try:
            if not win.winfo_exists():
                return False
            px, py = self.winfo_pointerxy()
            fx = win.winfo_rootx()
            fy = win.winfo_rooty()
            fw = win.winfo_width()
            fh = win.winfo_height()
            return (fx - 6 <= px <= fx + fw + 6) and (fy - 6 <= py <= fy + fh + 6)
        except Exception:
            return False

    def _jadwalkan_cek_focus_floating_sa(self, event=None):
        """Tutup panel melayang hanya jika jendela utama benar-benar kehilangan fokus OS ke aplikasi lain."""
        win = getattr(self, "_floating_sa_win", None)
        if win is None:
            return
        # Abaikan event <FocusOut> dari widget anak internal di dalam self
        if event is not None and getattr(event, "widget", None) not in (self, win):
            return
        aid = getattr(self, "_floating_sa_focus_after_id", None)
        if aid is not None:
            try:
                self.after_cancel(aid)
            except Exception:
                pass
        self._floating_sa_focus_after_id = self.after(140, self._cek_focus_floating_sa)

    def _cek_focus_floating_sa(self):
        self._floating_sa_focus_after_id = None
        win = getattr(self, "_floating_sa_win", None)
        if win is None:
            return
        try:
            if not win.winfo_exists():
                self._floating_sa_win = None
                return
            if (time.monotonic() - float(getattr(self, "_floating_sa_opened_ts", 0.0) or 0.0)) < 0.45:
                return
            if self._pointer_di_floating_sa():
                return
            focused = self.focus_get()
            if focused is None:
                # Fokus benar-benar pindah ke luar aplikasi (UltraVNC / desktop / app lain)
                self._tutup_floating_smart_assistant()
        except Exception:
            pass

    def _buka_floating_smart_assistant(self, no_komplain, teks_masalah, widget_teks_target):
        """Tampilkan panel Smart Assistant melayang menempel di sisi kiri/kanan jendela (khusus Mode Ringkas, tanpa tombol X)."""
        if not getattr(self, "compact_mode", False):
            return

        # Jika sudah terbuka untuk tiket & kotak solusi yang sama, cukup rapikan posisinya
        cur_win = getattr(self, "_floating_sa_win", None)
        if (
            cur_win is not None
            and cur_win.winfo_exists()
            and getattr(self, "_floating_sa_no_co", None) == no_komplain
            and getattr(self, "_floating_sa_target_widget", None) is widget_teks_target
        ):
            self._floating_sa_opened_ts = time.monotonic()
            self._posisikan_floating_sa(cur_win)
            return

        self._tutup_floating_smart_assistant()

        # Gunakan tk.Toplevel native + withdraw() sebelum overrideredirect(True) agar bebas bug focus-steal CTkToplevel di Windows
        win = tk.Toplevel(self)
        win.withdraw()
        win.overrideredirect(True)
        win.configure(bg=theme.c("BG_SURFACE"))
        try:
            win.attributes("-topmost", True)
        except Exception:
            pass

        shell = ctk.CTkFrame(
            win, fg_color=theme.T["BG_SURFACE"], corner_radius=8,
            border_width=1, border_color=theme.T["BORDER_ACTIVE"]
        )
        shell.pack(fill="both", expand=True)

        # Header ringkas tanpa tombol X (tutup otomatis saat klik area lain / Esc)
        hdr = ctk.CTkFrame(shell, fg_color=theme.T["BG_ELEVATED"], corner_radius=0, height=30)
        hdr.pack(fill="x", padx=1, pady=(1, 0))
        hdr.pack_propagate(False)

        ctk.CTkLabel(
            hdr, text="SMART ASSISTANT",
            font=self._get_font(size=10, weight="bold"), text_color=theme.T["ACCENT_TEXT"]
        ).pack(side="left", padx=10)

        ctk.CTkLabel(
            hdr, text=str(no_komplain or ""),
            font=self._get_font(size=10, weight="bold"), text_color=theme.T["TEXT_MUTED"]
        ).pack(side="right", padx=10)

        ctk.CTkFrame(shell, height=1, fg_color=theme.T["BORDER_SUBTLE"]).pack(fill="x")

        scroll_sa = ctk.CTkScrollableFrame(shell, fg_color="transparent")
        scroll_sa.pack(fill="both", expand=True, padx=5, pady=5)
        try:
            if hasattr(scroll_sa, "_parent_canvas") and scroll_sa._parent_canvas is not None:
                scroll_sa._parent_canvas.configure(yscrollincrement=20)
        except Exception:
            pass

        self._floating_sa_win = win
        self._floating_sa_scroll = scroll_sa
        self._floating_sa_no_co = no_komplain
        self._floating_sa_target_widget = widget_teks_target
        self._floating_sa_opened_ts = time.monotonic()

        self._posisikan_floating_sa(win)
        win.deiconify()
        try:
            win.lift()
        except Exception:
            pass

        # Kembalikan fokus kursor ke kotak solusi agar operator langsung bisa mengetik sambil melihat saran
        def _jaga_fokus_solusi():
            try:
                if widget_teks_target is not None and widget_teks_target.winfo_exists():
                    tb_in = getattr(widget_teks_target, "_textbox", None)
                    if tb_in is not None and tb_in.winfo_exists():
                        tb_in.focus_set()
                    else:
                        widget_teks_target.focus_set()
            except Exception:
                pass
        self.after(20, _jaga_fokus_solusi)

        win.bind("<Escape>", lambda _e: self._tutup_floating_smart_assistant(), add="+")

        threading.Thread(
            target=self.ambil_saran_api,
            args=(teks_masalah, widget_teks_target, scroll_sa, True, no_komplain),
            daemon=True
        ).start()

    def _posisikan_floating_sa(self, win):
        """Tempel panel Smart Assistant di sisi KIRI jika aplikasi mepet kanan layar, atau di sisi KANAN jika mepet kiri."""
        if win is None or not win.winfo_exists():
            return
        try:
            self.update_idletasks()
            sc = self._ambil_skala_widget(self) or 0.8
            win_x = self.winfo_rootx()
            win_y = self.winfo_rooty()
            win_w = self.winfo_width()
            win_h = self.winfo_height()
            screen_w = self.winfo_screenwidth()
            screen_h = self.winfo_screenheight()

            # tk.Toplevel.geometry() menggunakan piksel fisik langsung
            panel_w_phys = max(230, int(290 * sc))
            panel_h_phys = min(max(280, int(460 * sc)), max(280, int(win_h * 0.70)))

            space_left = win_x
            space_right = screen_w - (win_x + win_w)

            if space_left >= space_right:
                px = max(4, win_x - panel_w_phys - 4)
            else:
                px = min(max(4, screen_w - panel_w_phys - 4), win_x + win_w + 4)

            py = max(4, min(win_y + int(56 * sc), max(4, screen_h - panel_h_phys - 48)))
            win.geometry(f"{panel_w_phys}x{panel_h_phys}+{px}+{py}")
            win.lift()
        except Exception:
            pass

    def ambil_saran_api(self, teks_masalah, widget_teks_target, target_scroll=None, is_floating=False, no_komplain_ref=None):
        dest_scroll = target_scroll if target_scroll is not None else getattr(self, "frame_list_saran", None)

        def set_loading():
            if dest_scroll is None or not dest_scroll.winfo_exists():
                return
            for widget in dest_scroll.winfo_children():
                widget.destroy()
            ctk.CTkLabel(
                dest_scroll, text="Menganalisa tiket...",
                text_color=theme.T["ACCENT_TEXT"], font=self._get_font(size=11)
            ).pack(pady=20)

        self.after(0, set_loading)

        try:
            data_ai = self._load_smart_assistant_data()
            hasil_cocok = []
            teks_lower = str(teks_masalah or "").lower()

            for source_index, item in enumerate(data_ai):
                hints = [h.strip().lower() for h in str(item.get('hint', '')).split(',') if h.strip()]
                if any(h in teks_lower for h in hints):
                    hasil_cocok.append((source_index, item))

            def jumlah_pemakaian(item):
                try:
                    return int(item.get('usage_count', item.get('jumlah_digunakan', 0)) or 0)
                except (TypeError, ValueError):
                    return 0

            hasil_cocok.sort(key=lambda pair: jumlah_pemakaian(pair[1]), reverse=True)

            def render_hasil():
                if dest_scroll is None or not dest_scroll.winfo_exists():
                    return
                if is_floating and no_komplain_ref and getattr(self, "_floating_sa_no_co", None) != no_komplain_ref:
                    return

                for widget in dest_scroll.winfo_children():
                    widget.destroy()

                wrap_sa = 220 if is_floating else 210
                if hasil_cocok:
                    for source_index, item in hasil_cocok:
                        card = ctk.CTkFrame(
                            dest_scroll, fg_color=theme.T["BG_CARD"], corner_radius=8,
                            border_width=1, border_color=theme.T["BORDER_DEFAULT"]
                        )
                        card.pack(fill="x", pady=5, padx=4)

                        ctk.CTkLabel(
                            card, text=f"💡 Hint: {item.get('hint', '')}",
                            text_color=theme.T["WARNING_TEXT"], font=self._get_font(size=11, weight="bold"),
                            anchor="w", justify="left", wraplength=wrap_sa
                        ).pack(fill="x", padx=10, pady=(9, 0))

                        jawaban = str(item.get('template_solusi') or item.get('deskripsi') or '').strip()
                        ctk.CTkLabel(
                            card, text=jawaban,
                            text_color=theme.T["TEXT_PRIMARY"], font=self._get_font(size=12),
                            anchor="w", justify="left", wraplength=wrap_sa
                        ).pack(fill="x", padx=10, pady=6)

                        try:
                            jumlah_pakai = int(item.get('usage_count', item.get('jumlah_digunakan', 0)) or 0)
                        except (TypeError, ValueError):
                            jumlah_pakai = 0
                        ctk.CTkLabel(
                            card, text=f"Digunakan {jumlah_pakai} kali",
                            text_color=theme.T["TEXT_MUTED"], font=self._get_font(size=9), anchor="w"
                        ).pack(fill="x", padx=10, pady=(0, 5))

                        def isi_teks(jawaban=jawaban, target=widget_teks_target, idx=source_index, rec=item):
                            try:
                                if target and target.winfo_exists():
                                    target.delete("1.0", tk.END)
                                    target.insert("1.0", jawaban)
                                    nk_ref = no_komplain_ref or getattr(self, "_aktif_solusi_no_co", None) or getattr(self, "saran_aktif", None)
                                    if nk_ref:
                                        self.simpan_draft_solusi_co(nk_ref, jawaban, sumber="draft", sync=False)
                                    threading.Thread(target=self._mark_smart_assistant_used, args=(idx, rec), daemon=True).start()
                                    if is_floating:
                                        self._tutup_floating_smart_assistant()
                            except Exception as e:
                                print(f"Gagal menerapkan template Smart Assistant: {e}")

                        btn_use = ctk.CTkButton(
                            card, text="TERAPKAN",
                            fg_color=theme.T["SUCCESS"], text_color=theme.T["TEXT_ON_SOLID"], hover_color=theme.T["SUCCESS_HOVER"],
                            font=self._get_font(size=11, weight="bold"), height=26, command=isi_teks
                        )
                        btn_use.pack(fill="x", padx=10, pady=(0, 9))
                else:
                    ctk.CTkLabel(
                        dest_scroll, text="Tidak ada kecocokan\ndi database lokal.",
                        text_color=theme.T["TEXT_MUTED"], font=self._get_font(size=11)
                    ).pack(pady=20)

            self.after(0, render_hasil)
        except Exception as e:
            def render_error():
                if dest_scroll is None or not dest_scroll.winfo_exists():
                    return
                for widget in dest_scroll.winfo_children():
                    widget.destroy()
                ctk.CTkLabel(
                    dest_scroll, text=f"Error baca JSON:\n{e}",
                    text_color=theme.T["DANGER_TEXT"], font=self._get_font(size=11)
                ).pack(pady=20)
            self.after(0, render_error)

    # =========================================================================
    # 🪟 FRAMELESS WINDOW (TANPA TITLE BAR WINDOWS) + DRAG + TASKBAR + MINIMIZE
    # =========================================================================
    def _perbarui_info_hwnd_single_instance(self):
        """Catat HWND jendela utama / login ke state single-instance lokal."""
        guard = getattr(self, "_instance_guard", None)
        if guard is None:
            return
        try:
            main_hwnd = _get_root_hwnd_win32(self)
            login_hwnd = 0
            lw = getattr(self, "login_window", None)
            if lw is not None and lw.winfo_exists():
                login_hwnd = _get_root_hwnd_win32(lw)
            guard.update_window_info(hwnd=main_hwnd, login_hwnd=login_hwnd)
        except Exception:
            pass

    def _mulai_pantau_single_instance(self):
        """Mulai poller ringan (400 ms) untuk menangkap sinyal buka ulang & menjaga ikon Taskbar tetap muncul."""
        if getattr(self, "_single_inst_after_id", None):
            try:
                self.after_cancel(self._single_inst_after_id)
            except Exception:
                pass
            self._single_inst_after_id = None
        self._single_inst_after_id = self.after(400, self._pantau_single_instance_loop)

    def _pantau_single_instance_loop(self):
        self._single_inst_after_id = None
        try:
            if not self.winfo_exists():
                return
            guard = getattr(self, "_instance_guard", None)
            if guard is not None and guard.consume_wakeup_signal():
                self._pulihkan_jendela_dari_instance_baru()

            # Cek ringan setiap ~3.2 detik: jika jendela frameless sedang tampil normal namun ikon Taskbar terlepas, pulihkan otomatis
            self._taskbar_check_tick = int(getattr(self, "_taskbar_check_tick", 0)) + 1
            if self._taskbar_check_tick >= 8:
                self._taskbar_check_tick = 0
                if (
                    os.name == "nt"
                    and getattr(self, "_frameless_aktif", False)
                    and (not getattr(self, "_sedang_minimized", False))
                    and self.state() == "normal"
                    and self.winfo_viewable()
                ):
                    hwnd = _get_root_hwnd_win32(self)
                    if hwnd:
                        user32, _ = _get_win32_apis()
                        if user32 is not None:
                            st_now = int(user32.GetWindowLongW(hwnd, -20))
                            if (st_now & 0x00000080) or not (st_now & 0x00040000):
                                _ensure_taskbar_style_win32(hwnd, force_reregister=True)
        except Exception:
            pass
        try:
            if self.winfo_exists():
                self._single_inst_after_id = self.after(400, self._pantau_single_instance_loop)
        except Exception:
            pass

    def _pulihkan_jendela_dari_instance_baru(self):
        """Munculkan ulang jendela yang sudah berjalan + pastikan ikon Taskbar tampil kembali."""
        try:
            lw = getattr(self, "login_window", None)
            if lw is not None and lw.winfo_exists():
                try:
                    lw.deiconify()
                    lw.state("normal")
                    lw.lift()
                    lw.attributes("-topmost", True)
                    lw.focus_force()
                except Exception:
                    pass
                self._perbarui_info_hwnd_single_instance()
                return

            self._sembunyikan_overlay_notepad()
            self._sedang_minimized = False
            try:
                if self.state() != "normal":
                    self.overrideredirect(False)
                    self.deiconify()
                    self.state("normal")
                else:
                    self.deiconify()
            except Exception:
                try:
                    self.deiconify()
                except Exception:
                    pass

            if getattr(self, "_frameless_aktif", False) or getattr(self, "sistem_berjalan", False):
                self._aktifkan_frameless_window(force_taskbar=True)

            # Angkat jendela ke paling depan lalu kembalikan status Pin Always-on-Top sesuai preferensi user
            keep_top = bool(getattr(self, "compact_mode", False) and getattr(self, "compact_always_on_top", False))
            try:
                self.lift()
                self.attributes("-topmost", True)
                self.focus_force()
                if not keep_top:
                    self.after(220, lambda: self.attributes("-topmost", False) if self.winfo_exists() else None)
            except Exception:
                pass
            if os.name == "nt":
                hwnd = _get_root_hwnd_win32(self)
                user32, _ = _get_win32_apis()
                if hwnd and user32 is not None:
                    try:
                        user32.BringWindowToTop(hwnd)
                        user32.SetForegroundWindow(hwnd)
                    except Exception:
                        pass
            self._perbarui_info_hwnd_single_instance()
            self.tampilkan_toast_kecil("Aplikasi sudah berjalan — jendela ditampilkan kembali", 2200, "info")
        except Exception:
            pass

    def _aktifkan_frameless_window(self, force_taskbar=True):
        """Hilangkan title bar bawaan Windows sambil memastikan ikon Taskbar & Alt+Tab selalu tampil (Win 7 & 10)."""
        try:
            if not self.winfo_exists():
                return
            self.overrideredirect(True)
            self._frameless_aktif = True
            if os.name == "nt":
                hwnd = _get_root_hwnd_win32(self)
                if hwnd:
                    _ensure_taskbar_style_win32(hwnd, force_reregister=bool(force_taskbar))
                    self._perbarui_info_hwnd_single_instance()
            if not getattr(self, "_map_restore_bound", False):
                try:
                    self.bind("<Map>", self._on_restore_dari_minimize, add="+")
                    self._map_restore_bound = True
                except Exception:
                    pass
        except Exception:
            pass

    def _on_restore_dari_minimize(self, event=None):
        if event is not None and getattr(event, "widget", None) is not self:
            return
        if getattr(self, "_sedang_minimized", False):
            try:
                if self.state() == "normal":
                    self._sedang_minimized = False
                    self.after(30, lambda: self._aktifkan_frameless_window(force_taskbar=True))
            except Exception:
                pass

    def minimize_aplikasi(self):
        """Minimize jendela frameless dengan aman ke Taskbar Windows."""
        self._sembunyikan_overlay_notepad()
        self._tutup_semua_popover()
        self._tutup_panel_quick_ai()
        try:
            self._sedang_minimized = True
            self.overrideredirect(False)
            self.iconify()
        except Exception:
            pass

    def _ikat_drag_window(self, widget):
        """Pasang drag-to-move jendela pada area title bar kustom."""
        if widget is None:
            return
        def _mulai_drag(event):
            try:
                self._drag_win_offset = (event.x_root - self.winfo_rootx(), event.y_root - self.winfo_rooty())
            except Exception:
                self._drag_win_offset = None

        def _gerak_drag(event):
            off = getattr(self, "_drag_win_offset", None)
            if not off:
                return
            try:
                nx = int(event.x_root - off[0])
                ny = max(0, int(event.y_root - off[1]))
                self.geometry(f"+{nx}+{ny}")
                if getattr(self, "_floating_sa_win", None) is not None:
                    self._posisikan_floating_sa(self._floating_sa_win)
                if getattr(self, "_floating_db_win", None) is not None:
                    self._posisikan_floating_db(self._floating_db_win)
            except Exception:
                pass

        def _selesai_drag(_event):
            self._drag_win_offset = None

        widget.bind("<ButtonPress-1>", _mulai_drag, add="+")
        widget.bind("<B1-Motion>", _gerak_drag, add="+")
        widget.bind("<ButtonRelease-1>", _selesai_drag, add="+")

    def _dapatkan_work_area(self):
        """Ambil area kerja layar (left, top, right, bottom) tanpa menutupi Taskbar Windows."""
        sw = max(800, int(self.winfo_screenwidth()))
        sh = max(600, int(self.winfo_screenheight()))
        if os.name == "nt":
            try:
                import ctypes
                from ctypes import wintypes
                rect = wintypes.RECT()
                if ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rect), 0):
                    wa_l, wa_t, wa_r, wa_b = int(rect.left), int(rect.top), int(rect.right), int(rect.bottom)
                    if (wa_r - wa_l) >= 600 and (wa_b - wa_t) >= 400:
                        # Lindungi dari perbedaan skala DPI antara Tk dan Win32
                        if wa_r <= sw + 8 and wa_b <= sh + 8:
                            return wa_l, wa_t, wa_r, wa_b
            except Exception:
                pass
        return 0, 0, sw, max(480, sh - 48)

    def posisikan_popup_samping_compact(self, win, w_log, h_log):
        """Posisikan popup di sisi KIRI/KANAN jendela saat Mode Ringkas, atau di tengah layar saat Mode Penuh."""
        try:
            self.update_idletasks()
            is_ctk_win = isinstance(win, ctk.CTkToplevel)
            sc = (self._ambil_skala_widget(self) or 0.8) if is_ctk_win else 1.0
            wa_l, wa_t, wa_r, wa_b = self._dapatkan_work_area()
            wx = self.winfo_rootx()
            wy = self.winfo_rooty()
            ww = self.winfo_width()
            wh = self.winfo_height()
            w_phys = int(w_log * sc)
            h_phys = int(h_log * sc)

            if getattr(self, "compact_mode", False):
                space_left = wx - wa_l
                space_right = wa_r - (wx + ww)
                if space_left >= space_right:
                    px = max(wa_l + 6, min(wa_r - w_phys - 6, wx - w_phys - 6))
                else:
                    px = max(wa_l + 6, min(wa_r - w_phys - 6, wx + ww + 6))
                py = max(wa_t + 6, min(wy, max(wa_t + 6, wa_b - h_phys - 8)))
            else:
                px = max(wa_l + 20, min(wa_r - w_phys - 20, wx + (ww - w_phys) // 2))
                py = max(wa_t + 20, min(wa_b - h_phys - 12, wy + (wh - h_phys) // 2))

            win.geometry(f"{int(w_log)}x{int(h_log)}+{int(px)}+{int(py)}")
        except Exception:
            try:
                win.geometry(f"{int(w_log)}x{int(h_log)}+60+40")
            except Exception:
                pass

    def _angkat_resize_grips(self):
        """Pastikan tepi resize frameless selalu berada di lapisan paling atas & ikut warna tema aktif."""
        col_g = theme.c("BORDER_SUBTLE")
        col_c = theme.c("BORDER_DEFAULT")
        for g in list(getattr(self, "_resize_grips", []) or []):
            if g is not None and g.winfo_exists():
                try:
                    is_corner = bool(getattr(g, "_is_corner_grip", False))
                    g.configure(bg=col_c if is_corner else col_g)
                    g.tkraise()
                except Exception:
                    pass

    def _pasang_resize_grips_frameless(self):
        """Pasang pegangan tarik (resize grip) tipis di tepi kiri, kanan, bawah & sudut bawah untuk jendela frameless."""
        for old_g in list(getattr(self, "_resize_grips", []) or []):
            if old_g is not None and old_g.winfo_exists():
                try:
                    old_g.destroy()
                except Exception:
                    pass
        self._resize_grips = []

        edge_col = theme.c("BORDER_SUBTLE")
        corner_col = theme.c("BORDER_DEFAULT")

        def _buat_grip(mode, cursor_name, place_kw, is_corner=False):
            g = tk.Frame(self, bg=corner_col if is_corner else edge_col, cursor=cursor_name, bd=0, highlightthickness=0)
            g._is_corner_grip = is_corner
            g.place(**place_kw)
            state_r = {}

            def _start(ev):
                try:
                    state_r["mx0"] = ev.x_root
                    state_r["my0"] = ev.y_root
                    state_r["x0"] = self.winfo_rootx()
                    state_r["y0"] = self.winfo_rooty()
                    state_r["w0"] = self.winfo_width()
                    state_r["h0"] = self.winfo_height()
                    state_r["sc"] = self._ambil_skala_widget(self) or 0.8
                except Exception:
                    state_r.clear()

            def _drag(ev):
                if not state_r:
                    return
                try:
                    sc = state_r["sc"]
                    dx = ev.x_root - state_r["mx0"]
                    dy = ev.y_root - state_r["my0"]
                    is_cmp = bool(getattr(self, "compact_mode", False))
                    min_w_log, min_h_log = (380, 460) if is_cmp else (960, 580)
                    min_w_p, min_h_p = int(min_w_log * sc), int(min_h_log * sc)

                    nx, ny = state_r["x0"], state_r["y0"]
                    nw, nh = state_r["w0"], state_r["h0"]

                    if "e" in mode:
                        nw = max(min_w_p, state_r["w0"] + dx)
                    if "w" in mode:
                        nw_try = state_r["w0"] - dx
                        if nw_try >= min_w_p:
                            nw = nw_try
                            nx = state_r["x0"] + dx
                        else:
                            nw = min_w_p
                            nx = state_r["x0"] + (state_r["w0"] - min_w_p)
                    if "s" in mode:
                        nh = max(min_h_p, state_r["h0"] + dy)

                    nw_log = max(min_w_log, int(round(nw / sc)))
                    nh_log = max(min_h_log, int(round(nh / sc)))
                    self.geometry(f"{nw_log}x{nh_log}+{int(nx)}+{int(ny)}")
                    if getattr(self, "_floating_sa_win", None) is not None:
                        self._posisikan_floating_sa(self._floating_sa_win)
                    if getattr(self, "_floating_db_win", None) is not None:
                        self._posisikan_floating_db(self._floating_db_win)
                except Exception:
                    pass

            def _end(_ev):
                state_r.clear()

            g.bind("<ButtonPress-1>", _start, add="+")
            g.bind("<B1-Motion>", _drag, add="+")
            g.bind("<ButtonRelease-1>", _end, add="+")
            self._resize_grips.append(g)
            return g

        _buat_grip("w", "size_we", dict(relx=0.0, rely=0.0, relheight=1.0, width=4, anchor="nw"))
        _buat_grip("e", "size_we", dict(relx=1.0, rely=0.0, relheight=1.0, width=4, anchor="ne"))
        _buat_grip("s", "size_ns", dict(relx=0.0, rely=1.0, relwidth=1.0, height=4, anchor="sw"))
        _buat_grip("sw", "size_ne_sw", dict(relx=0.0, rely=1.0, width=12, height=12, anchor="sw"), is_corner=True)
        _buat_grip("se", "size_nw_se", dict(relx=1.0, rely=1.0, width=12, height=12, anchor="se"), is_corner=True)
        self._angkat_resize_grips()

    # =========================================================================
    # 📜 HISTORY AKTIVITAS HARIAN (.TXT) + PENGGABUNGAN TAB LOG KE HIS
    # =========================================================================
    def is_animasi_kartu_aktif(self):
        return bool(self.config_data.get("animasi_kartu_aktif", True)) if hasattr(self, "config_data") else True

    def is_mode_notepad_aktif(self):
        return bool(self.config_data.get("mode_notepad_aktif", False)) if hasattr(self, "config_data") else False

    def get_stealth_custom_text(self):
        return str(self.config_data.get("stealth_custom_text", "") or "") if hasattr(self, "config_data") else ""

    # =========================================================================
    # 📝 MODE STEALTH NOTEPAD (KHUSUS MODE RINGKAS — 2 DETIK MOUSE KELUAR)
    # =========================================================================
    def _ambil_ringkasan_angka_notepad(self):
        try:
            c_open = int(getattr(self, "_last_hdr_open_txt", None) or 0)
        except Exception:
            c_open = 0
        c_inprog = len(getattr(self, "tiket_inprogress_aktif", {}) or {})
        c_res = len(getattr(self, "tiket_resolved_aktif", {}) or {})
        c_reop = len(getattr(self, "tiket_reopen_aktif", {}) or {})
        return c_open, c_inprog, c_res, c_reop

    def _perbarui_angka_notepad(self, force=False):
        txt_w = getattr(self, "_notepad_text_lbl", None)
        if txt_w is None or not txt_w.winfo_exists():
            return
        counts = self._ambil_ringkasan_angka_notepad()
        custom_txt = self.get_stealth_custom_text().rstrip()
        sig = (counts, custom_txt)
        if (not force) and getattr(self, "_notepad_last_counts", None) == sig:
            return
        self._notepad_last_counts = sig
        c_o, c_i, c_r, c_re = counts
        teks = f"O:{c_o}\nI:{c_i}\n     R:{c_r}\n     RE:{c_re}"
        if custom_txt:
            teks += f"\n\n{custom_txt}"
        try:
            txt_w.configure(state="normal")
            txt_w.delete("1.0", "end")
            txt_w.insert("1.0", teks)
            txt_w.configure(state="disabled")
        except Exception:
            pass

    def _bangun_overlay_notepad(self):
        ov = getattr(self, "_notepad_overlay", None)
        if ov is not None and ov.winfo_exists():
            return ov

        ov = tk.Frame(self, bg="#ffffff", bd=1, relief="solid", highlightbackground="#c8c8c8", highlightthickness=1)

        # 1. Title Bar klasik Windows Notepad (*Untitled - Notepad)
        tb = tk.Frame(ov, bg="#ffffff", height=30, bd=0, highlightthickness=0)
        tb.pack(side="top", fill="x")
        tb.pack_propagate(False)

        ico_cv = tk.Canvas(tb, width=16, height=16, bg="#ffffff", bd=0, highlightthickness=0)
        ico_cv.pack(side="left", padx=(8, 6), pady=7)
        ico_cv.create_rectangle(2, 2, 13, 14, fill="#e8f4fd", outline="#3a86c8", width=1)
        ico_cv.create_rectangle(2, 2, 13, 5, fill="#3a86c8", outline="#3a86c8")
        ico_cv.create_line(4, 8, 11, 8, fill="#6c9cc9")
        ico_cv.create_line(4, 10, 11, 10, fill="#6c9cc9")
        ico_cv.create_line(4, 12, 9, 12, fill="#6c9cc9")

        tk.Label(
            tb, text="*Untitled - Notepad", bg="#ffffff", fg="#000000",
            font=("Segoe UI", 9), anchor="w"
        ).pack(side="left")

        for sym_w in ("×", "□", "—"):
            tk.Label(
                tb, text=sym_w, bg="#ffffff", fg="#555555",
                font=("Segoe UI", 10 if sym_w == "×" else 9), width=4
            ).pack(side="right", fill="y")

        # 2. Menu Bar (File Edit Format View Help)
        mb = tk.Frame(ov, bg="#ffffff", height=22, bd=0, highlightthickness=0)
        mb.pack(side="top", fill="x")
        mb.pack_propagate(False)
        for m_txt in ("File", "Edit", "Format", "View", "Help"):
            tk.Label(
                mb, text=m_txt, bg="#ffffff", fg="#000000",
                font=("Segoe UI", 9), padx=7, pady=1
            ).pack(side="left")
        tk.Frame(ov, bg="#f0f0f0", height=1, bd=0).pack(side="top", fill="x")

        # 3. Area Editor Utama Putih (Rata Kiri Atas seperti Notepad asli) + Vertical Scrollbar strip kanan
        body_np = tk.Frame(ov, bg="#ffffff", bd=0, highlightthickness=0)
        body_np.pack(side="top", fill="both", expand=True)

        vsb = tk.Frame(body_np, bg="#f0f0f0", width=15, bd=0, highlightthickness=0)
        vsb.pack(side="right", fill="y")
        vsb.pack_propagate(False)
        tk.Label(vsb, text="▴", bg="#f0f0f0", fg="#8a8a8a", font=("Segoe UI", 7)).pack(side="top", pady=1)
        tk.Label(vsb, text="▾", bg="#f0f0f0", fg="#8a8a8a", font=("Segoe UI", 7)).pack(side="bottom", pady=1)

        txt_np = tk.Text(
            body_np, bg="#ffffff", fg="#000000",
            font=("Consolas", 26), wrap="word",
            bd=0, highlightthickness=0, relief="flat",
            padx=10, pady=4, cursor="arrow"
        )
        txt_np.pack(side="left", fill="both", expand=True)
        txt_np.configure(state="disabled")

        self._notepad_overlay = ov
        self._notepad_text_lbl = txt_np

        def _pulihkan_instan(_event=None):
            self._sembunyikan_overlay_notepad()

        def _ikat_hover_rekursif(w):
            for ev_n in ("<Enter>", "<Motion>", "<Button-1>"):
                try:
                    w.bind(ev_n, _pulihkan_instan, add="+")
                except Exception:
                    pass
            for ch in w.winfo_children():
                _ikat_hover_rekursif(ch)

        _ikat_hover_rekursif(ov)
        return ov

    def _tampilkan_overlay_notepad(self):
        if not (getattr(self, "compact_mode", False) and self.is_mode_notepad_aktif()):
            return
        if getattr(self, "_notepad_visible", False):
            self._perbarui_angka_notepad()
            return
        try:
            self._tutup_semua_popover()
            if getattr(self, "menu_terbuka", False):
                self._animasi_tutup_menu()
            ov = self._bangun_overlay_notepad()
            self._perbarui_angka_notepad(force=True)
            ov.place(relx=0.0, rely=0.0, relwidth=1.0, relheight=1.0)
            ov.tkraise()
            self._notepad_visible = True
        except Exception:
            pass

    def _sembunyikan_overlay_notepad(self):
        self._notepad_outside_since = None
        if not getattr(self, "_notepad_visible", False):
            return
        self._notepad_visible = False
        ov = getattr(self, "_notepad_overlay", None)
        if ov is not None and ov.winfo_exists():
            try:
                ov.place_forget()
            except Exception:
                pass
        try:
            self._angkat_resize_grips()
        except Exception:
            pass

    def _pointer_di_area_aplikasi_compact(self):
        """Kembalikan True jika kursor berada di dalam jendela utama atau panel melayang miliknya."""
        try:
            px, py = self.winfo_pointerxy()
            windows_cek = [self]
            for attr_w in ("_floating_sa_win", "_floating_db_win"):
                w_f = getattr(self, attr_w, None)
                if w_f is not None and w_f.winfo_exists():
                    windows_cek.append(w_f)
            for ent_p in list(getattr(self, "_ping_popups", []) or []):
                w_p = ent_p.get("win") if isinstance(ent_p, dict) else None
                if w_p is not None and w_p.winfo_exists():
                    windows_cek.append(w_p)
            for w_chk in windows_cek:
                try:
                    if not w_chk.winfo_ismapped():
                        continue
                    wx = w_chk.winfo_rootx()
                    wy = w_chk.winfo_rooty()
                    ww = w_chk.winfo_width()
                    wh = w_chk.winfo_height()
                    if (wx <= px <= wx + ww) and (wy <= py <= wy + wh):
                        return True
                except Exception:
                    continue
        except Exception:
            return True
        return False

    def _henti_pantau_mode_notepad(self):
        aid = getattr(self, "_notepad_poll_after_id", None)
        if aid is not None:
            try:
                self.after_cancel(aid)
            except Exception:
                pass
            self._notepad_poll_after_id = None
        self._notepad_outside_since = None
        self._sembunyikan_overlay_notepad()

    def _mulai_pantau_mode_notepad(self):
        self._henti_pantau_mode_notepad()
        if not (getattr(self, "sistem_berjalan", False) and getattr(self, "compact_mode", False) and self.is_mode_notepad_aktif()):
            return
        self._notepad_poll_after_id = self.after(250, self._pantau_mouse_mode_notepad)

    def _pantau_mouse_mode_notepad(self):
        self._notepad_poll_after_id = None
        if not (getattr(self, "sistem_berjalan", False) and getattr(self, "compact_mode", False) and self.is_mode_notepad_aktif()):
            self._sembunyikan_overlay_notepad()
            return

        try:
            # Tahan saat jendela sedang minimize, drag/resize, atau ada dialog modal terbuka (Pengaturan/Buat CO/dll)
            if getattr(self, "_sedang_minimized", False) or self.state() == "iconic":
                self._notepad_outside_since = None
                self._sembunyikan_overlay_notepad()
                self._notepad_poll_after_id = self.after(350, self._pantau_mouse_mode_notepad)
                return

            ada_modal = False
            try:
                ada_modal = (self.grab_current() is not None)
            except Exception:
                ada_modal = False

            sedang_interaksi = bool(
                ada_modal
                or getattr(self, "_drag_win_offset", None) is not None
                or self._pointer_di_area_aplikasi_compact()
            )

            if sedang_interaksi:
                self._notepad_outside_since = None
                if getattr(self, "_notepad_visible", False):
                    self._sembunyikan_overlay_notepad()
            else:
                if getattr(self, "_notepad_visible", False):
                    self._perbarui_angka_notepad()
                else:
                    now_m = time.monotonic()
                    if self._notepad_outside_since is None:
                        self._notepad_outside_since = now_m
                    elif (now_m - self._notepad_outside_since) >= 1.0:
                        self._tampilkan_overlay_notepad()
        except Exception:
            pass

        self._notepad_poll_after_id = self.after(150, self._pantau_mouse_mode_notepad)

    # =========================================================================
    # 💾 PERSISTENSI DRAFT SOLUSI INPROGRESS & CO PENDING (PER NIK)
    # =========================================================================
    def _path_draft_solusi_user(self):
        nik = self._history_user_tag()
        return os.path.join(HISTORY_LOG_DIR, f"draft_solusi_{nik}.json")

    def _simpan_draft_solusi_disk(self, snapshot_dict):
        fp = self._path_draft_solusi_user()
        try:
            with HISTORY_LOG_LOCK:
                os.makedirs(HISTORY_LOG_DIR, exist_ok=True)
                tmp_p = fp + ".tmp"
                with open(tmp_p, "w", encoding="utf-8") as f_d:
                    json.dump(snapshot_dict, f_d, indent=2, ensure_ascii=False)
                os.replace(tmp_p, fp)
        except Exception:
            pass

    def _load_draft_solusi_user(self):
        """Muat draft solusi CO INPROGRESS & eks-Pending milik NIK aktif (maks 3 hari)."""
        fp = self._path_draft_solusi_user()
        now_ts = time.time()
        loaded_clean = {}
        if os.path.isfile(fp):
            try:
                with HISTORY_LOG_LOCK:
                    with open(fp, "r", encoding="utf-8", errors="ignore") as f_d:
                        raw = json.load(f_d)
                if isinstance(raw, dict):
                    for nk, val in raw.items():
                        nk_s = str(nk or "").strip()
                        if not nk_s or not isinstance(val, dict):
                            continue
                        sol_s = str(val.get("solusi") or "").strip()
                        upd_ts = float(val.get("updated_ts") or 0.0)
                        if sol_s and (upd_ts <= 0.0 or (now_ts - upd_ts) <= 259200.0):
                            loaded_clean[nk_s] = {
                                "solusi": sol_s,
                                "sumber": str(val.get("sumber") or "draft"),
                                "updated_ts": upd_ts or now_ts,
                            }
            except Exception:
                loaded_clean = {}
        lk = getattr(self, "_draft_solusi_lock", None)
        if lk is not None:
            with lk:
                self.draft_solusi_co = loaded_clean
        else:
            self.draft_solusi_co = loaded_clean

        # Beri info ringan bila ada solusi CO eks-Pending yang siap dipulihkan
        jml_pend_saved = sum(1 for v in loaded_clean.values() if v.get("sumber") in ("pending", "batal_pending"))
        if jml_pend_saved > 0:
            self.after(1800, lambda n=jml_pend_saved: self.tampilkan_toast_kecil(
                f"{n} solusi CO eks-Pending tersimpan & otomatis terisi saat CO tampil di INPROGRESS",
                3400, "info"
            ))

    def simpan_draft_solusi_co(self, no_komplain, solusi, sumber="draft", sync=False):
        """Simpan teks solusi per nomor CO ke memori & disk agar aman saat gagal tutup CO atau aplikasi tertutup."""
        nk = str(no_komplain or "").strip()
        if not nk:
            return
        sol_clean = str(solusi or "").strip()
        lk = getattr(self, "_draft_solusi_lock", None)
        if not hasattr(self, "draft_solusi_co") or self.draft_solusi_co is None:
            self.draft_solusi_co = {}

        def _mutate():
            prev = self.draft_solusi_co.get(nk)
            if not sol_clean:
                if nk in self.draft_solusi_co:
                    self.draft_solusi_co.pop(nk, None)
                    return dict(self.draft_solusi_co)
                return None
            if isinstance(prev, dict) and prev.get("solusi") == sol_clean and prev.get("sumber") == sumber:
                return None
            self.draft_solusi_co[nk] = {
                "solusi": sol_clean,
                "sumber": str(sumber or "draft"),
                "updated_ts": time.time(),
            }
            return dict(self.draft_solusi_co)

        snapshot = None
        if lk is not None:
            with lk:
                snapshot = _mutate()
        else:
            snapshot = _mutate()

        if snapshot is not None:
            if sync:
                self._simpan_draft_solusi_disk(snapshot)
            else:
                threading.Thread(target=self._simpan_draft_solusi_disk, args=(snapshot,), daemon=True).start()

    def ambil_draft_solusi_co(self, no_komplain):
        """Kembalikan tuple (solusi_teks, sumber) untuk no_komplain jika tersimpan."""
        nk = str(no_komplain or "").strip()
        if not nk:
            return "", ""
        lk = getattr(self, "_draft_solusi_lock", None)
        rec = None
        if lk is not None:
            with lk:
                rec = (getattr(self, "draft_solusi_co", None) or {}).get(nk)
        else:
            rec = (getattr(self, "draft_solusi_co", None) or {}).get(nk)
        if isinstance(rec, dict):
            return str(rec.get("solusi") or "").strip(), str(rec.get("sumber") or "draft")
        return "", ""

    def hapus_draft_solusi_co(self, no_komplain, sync=False):
        """Hapus draft solusi setelah CO terverifikasi RESOLVED."""
        nk = str(no_komplain or "").strip()
        if not nk:
            return
        lk = getattr(self, "_draft_solusi_lock", None)
        snapshot = None
        if lk is not None:
            with lk:
                if isinstance(getattr(self, "draft_solusi_co", None), dict) and nk in self.draft_solusi_co:
                    self.draft_solusi_co.pop(nk, None)
                    snapshot = dict(self.draft_solusi_co)
        else:
            if isinstance(getattr(self, "draft_solusi_co", None), dict) and nk in self.draft_solusi_co:
                self.draft_solusi_co.pop(nk, None)
                snapshot = dict(self.draft_solusi_co)
        if snapshot is not None:
            if sync:
                self._simpan_draft_solusi_disk(snapshot)
            else:
                threading.Thread(target=self._simpan_draft_solusi_disk, args=(snapshot,), daemon=True).start()

    def _flush_semua_draft_sebelum_tutup(self):
        """Simpan sinkron seluruh teks solusi kartu INPROGRESS aktif & antrian CO Pending sebelum keluar/logout."""
        try:
            changed = False
            if not hasattr(self, "draft_solusi_co") or self.draft_solusi_co is None:
                self.draft_solusi_co = {}
            now_ts = time.time()
            lk = getattr(self, "_draft_solusi_lock", None)

            def _kumpulkan():
                nonlocal changed
                # 1. Simpan teks solusi dari semua kartu INPROGRESS yang sedang terbuka di layar
                for nk, frm in list((getattr(self, "card_inprog_widgets", None) or {}).items()):
                    if frm is None or not frm.winfo_exists():
                        continue
                    refs = getattr(frm, "_inprog_card_refs", None)
                    tb = refs.get("teks_solusi") if isinstance(refs, dict) else None
                    if tb is not None and tb.winfo_exists():
                        try:
                            isi = tb.get("1.0", "end").strip()
                            if isi:
                                prev_s = (self.draft_solusi_co.get(nk) or {}).get("sumber", "draft")
                                self.draft_solusi_co[nk] = {"solusi": isi, "sumber": prev_s, "updated_ts": now_ts}
                                changed = True
                        except Exception:
                            pass
                # 2. Simpan teks solusi dari semua CO Pending agar tidak hilang bila aplikasi tertutup
                for nk, p_data in list((getattr(self, "antrian_pending", None) or {}).items()):
                    isi_p = str((p_data or {}).get("text") or "").strip()
                    if isi_p:
                        self.draft_solusi_co[nk] = {"solusi": isi_p, "sumber": "pending", "updated_ts": now_ts}
                        changed = True
                return dict(self.draft_solusi_co)

            if lk is not None:
                with lk:
                    snap = _kumpulkan()
            else:
                snap = _kumpulkan()

            if changed or snap:
                self._simpan_draft_solusi_disk(snap)
        except Exception:
            pass

    def _history_user_tag(self):
        """Tag aman berbasis NIK login agar data HIS & RES tidak tercampur antar shift/akun di PC yang sama."""
        raw_nik = str((getattr(self, "kredensial", None) or {}).get("user") or "").strip()
        clean = re.sub(r"[^A-Za-z0-9_-]", "", raw_nik)
        return clean if clean else "guest"

    def _path_history_hari_ini(self, tgl_override=None):
        tgl = str(tgl_override or time.strftime("%Y-%m-%d")).strip()
        nik = self._history_user_tag()
        return os.path.join(HISTORY_LOG_DIR, f"history_{nik}_{tgl}.txt"), tgl

    def _path_resolved_history_hari_ini(self, tgl_override=None):
        tgl = str(tgl_override or time.strftime("%Y-%m-%d")).strip()
        nik = self._history_user_tag()
        return os.path.join(HISTORY_LOG_DIR, f"resolved_{nik}_{tgl}.json"), tgl

    def _daftar_tanggal_history_tersedia(self):
        """Kembalikan daftar tanggal (terbaru di atas, maks 14 hari) yang memiliki file history/resolved milik NIK aktif."""
        today = time.strftime("%Y-%m-%d")
        nik = self._history_user_tag()
        dates_set = {today}
        try:
            if os.path.isdir(HISTORY_LOG_DIR):
                pat_h = re.compile(rf"^history_{re.escape(nik)}_(\d{{4}}-\d{{2}}-\d{{2}})\.txt$", re.IGNORECASE)
                pat_r = re.compile(rf"^resolved_{re.escape(nik)}_(\d{{4}}-\d{{2}}-\d{{2}})\.json$", re.IGNORECASE)
                for fn in os.listdir(HISTORY_LOG_DIR):
                    m = pat_h.match(fn) or pat_r.match(fn)
                    if m:
                        dates_set.add(m.group(1))
        except Exception:
            pass
        return sorted(dates_set, reverse=True)[:14]

    def _label_tanggal_history(self, tgl_str):
        today = time.strftime("%Y-%m-%d")
        if tgl_str == today:
            return f"Hari Ini ({tgl_str[5:]})"
        return tgl_str

    def _parse_label_tanggal_history(self, lbl_val):
        s = str(lbl_val or "").strip()
        if s.startswith("Hari Ini"):
            return time.strftime("%Y-%m-%d")
        m = re.search(r"(\d{4}-\d{2}-\d{2})", s)
        return m.group(1) if m else time.strftime("%Y-%m-%d")

    def _sinkronkan_dropdown_tanggal_history(self):
        opt = getattr(self, "opt_his_tanggal", None)
        if opt is None or not opt.winfo_exists():
            return
        daftar = self._daftar_tanggal_history_tersedia()
        labels = [self._label_tanggal_history(d) for d in daftar]
        cur_d = getattr(self, "_history_view_date", "") or time.strftime("%Y-%m-%d")
        cur_lbl = self._label_tanggal_history(cur_d)
        if cur_lbl not in labels:
            labels.insert(0, cur_lbl)
        try:
            opt.configure(values=labels)
            opt.set(cur_lbl)
        except Exception:
            pass

    def _pilih_tanggal_history_ui(self, pilihan_lbl):
        tgl_pilih = self._parse_label_tanggal_history(pilihan_lbl)
        self._load_history_hari_ini(tgl_override=tgl_pilih)
        self._history_render_sig = None
        self._render_panel_history(force=True)

    def _bersihkan_history_txt_lama(self, simpan_hari=14):
        """Hapus file history_*.txt & resolved_*.json yang lebih tua dari 14 hari agar folder tetap bersih."""
        try:
            if not os.path.isdir(HISTORY_LOG_DIR):
                return
            batas_ts = time.time() - (int(simpan_hari) * 86400)
            for fn in os.listdir(HISTORY_LOG_DIR):
                if (fn.startswith("history_") and fn.endswith(".txt")) or (fn.startswith("resolved_") and fn.endswith(".json")):
                    fp = os.path.join(HISTORY_LOG_DIR, fn)
                    try:
                        if os.path.isfile(fp) and os.path.getmtime(fp) < batas_ts:
                            os.remove(fp)
                    except OSError:
                        pass
        except Exception:
            pass

    def _load_history_hari_ini(self, tgl_override=None):
        """Muat riwayat aktivitas (.txt) & kartu RES (.json) khusus NIK aktif untuk tanggal tertentu (default Hari Ini)."""
        today = time.strftime("%Y-%m-%d")
        target_tgl = str(tgl_override or today).strip()
        fp, tgl = self._path_history_hari_ini(target_tgl)
        fp_res, _ = self._path_resolved_history_hari_ini(target_tgl)
        self._history_date_loaded = today
        self._history_view_date = tgl
        self._history_user_loaded = self._history_user_tag()
        self.history_items = []
        self.resolved_history_items = []
        threading.Thread(target=self._bersihkan_history_txt_lama, daemon=True).start()

        if os.path.isfile(fp):
            try:
                with HISTORY_LOG_LOCK:
                    with open(fp, "r", encoding="utf-8", errors="ignore") as f_h:
                        lines_raw = f_h.readlines()
                parsed = []
                for ln in lines_raw[-300:]:
                    ln_s = ln.strip()
                    if not ln_s:
                        continue
                    m = re.match(r"^\[(\d{2}:\d{2}:\d{2})\]\s*\[([A-Z0-9_]+)\]\s*\|\s*(.*?)\s*\|\s*(.*?)\s*\|\s*(.*)$", ln_s)
                    if m:
                        jam, kat, kode, sub, pesan = m.groups()
                        parsed.append({
                            "jam": jam, "kategori": kat.upper(), "kode": kode.strip(),
                            "sub": sub.strip(), "pesan": pesan.strip(), "count": 1, "ts": time.time()
                        })
                parsed.reverse()
                self.history_items = parsed[:300]
            except Exception:
                pass

        if os.path.isfile(fp_res):
            try:
                with HISTORY_LOG_LOCK:
                    with open(fp_res, "r", encoding="utf-8", errors="ignore") as f_r:
                        raw_res = json.load(f_r)
                if isinstance(raw_res, list):
                    nik_aktif = self._history_user_tag()
                    self.resolved_history_items = [
                        x for x in raw_res
                        if isinstance(x, dict) and (not x.get("nik") or str(x.get("nik")) == nik_aktif)
                    ][:150]
            except Exception:
                pass

        self._sinkronkan_dropdown_tanggal_history()

    def _simpan_resolved_history_json(self, snapshot_list, tgl_override=None):
        fp_res, _ = self._path_resolved_history_hari_ini(tgl_override)
        try:
            with HISTORY_LOG_LOCK:
                os.makedirs(HISTORY_LOG_DIR, exist_ok=True)
                tmp_r = fp_res + ".tmp"
                with open(tmp_r, "w", encoding="utf-8") as f_r:
                    json.dump(snapshot_list[:150], f_r, indent=2, ensure_ascii=False)
                os.replace(tmp_r, fp_res)
        except Exception:
            pass

    def catat_history_resolved_inprogress(self, no_komplain, data_tiket=None, solusi=""):
        """Catat perpindahan CO INPROGRESS -> RESOLVED lengkap dengan detail toko, problem, deskripsi & solusi."""
        try:
            nk = str(no_komplain or "").strip()
            if not nk:
                return
            dt = data_tiket if isinstance(data_tiket, dict) else {}
            kode_toko = str(dt.get("kode_toko") or "").strip().upper()
            kdcab = str(dt.get("kdcab") or dt.get("cabang_relasi") or "").strip().upper()
            nama_toko = str(dt.get("nama_toko") or dt.get("nama_toko_asal") or "").strip()

            if kode_toko and (not kdcab or not nama_toko):
                rec_c = (getattr(self, "_store_info_cache", None) or {}).get(kode_toko)
                if isinstance(rec_c, dict):
                    if not kdcab:
                        kdcab = str(rec_c.get("kdcab") or "").strip().upper()
                    if not nama_toko:
                        nama_toko = str(rec_c.get("nama") or "").strip()
            if not nama_toko:
                lok_asli = str(dt.get("lokasi_asli") or "").strip()
                if lok_asli:
                    nama_toko = self._ekstrak_nama_toko_fallback(lok_asli, kode_toko)
                    if nama_toko == "-":
                        nama_toko = ""

            masalah = str(dt.get("masalah") or "").strip()
            deskripsi = str(dt.get("deskripsi") or "").strip()
            solusi_s = str(solusi or "").strip()
            jam_s = time.strftime("%H:%M:%S")
            tgl_s = time.strftime("%Y-%m-%d")

            nik_now = self._history_user_tag()
            view_d = getattr(self, "_history_view_date", "") or tgl_s
            sedang_lihat_hari_ini = (view_d == tgl_s)

            if getattr(self, "_history_date_loaded", "") != tgl_s:
                self._history_date_loaded = tgl_s
                if sedang_lihat_hari_ini:
                    self.history_items = []
                    self.resolved_history_items = []
                    self._history_view_date = tgl_s

            rec_res = {
                "nik": nik_now,
                "no_komplain": nk,
                "kode_toko": kode_toko,
                "kdcab": kdcab,
                "nama_toko": nama_toko,
                "masalah": masalah,
                "deskripsi": deskripsi,
                "solusi": solusi_s,
                "jam": jam_s,
                "tanggal": tgl_s,
                "ts": time.time(),
            }

            if sedang_lihat_hari_ini:
                res_list = getattr(self, "resolved_history_items", None)
                if res_list is None:
                    res_list = []
                    self.resolved_history_items = res_list
                res_list[:] = [x for x in res_list if str(x.get("no_komplain") or "") != nk]
                res_list.insert(0, rec_res)
                if len(res_list) > 150:
                    del res_list[150:]
                snapshot_save = list(res_list)
                threading.Thread(target=self._simpan_resolved_history_json, args=(snapshot_save, tgl_s), daemon=True).start()
            else:
                def _append_today_res_bg(rec_new=dict(rec_res), t_today=tgl_s):
                    fp_t, _ = self._path_resolved_history_hari_ini(t_today)
                    cur_today = []
                    try:
                        if os.path.isfile(fp_t):
                            with HISTORY_LOG_LOCK:
                                with open(fp_t, "r", encoding="utf-8", errors="ignore") as fr:
                                    raw_t = json.load(fr)
                            if isinstance(raw_t, list):
                                cur_today = [x for x in raw_t if isinstance(x, dict)]
                    except Exception:
                        cur_today = []
                    cur_today = [x for x in cur_today if str(x.get("no_komplain") or "") != rec_new.get("no_komplain")]
                    cur_today.insert(0, rec_new)
                    self._simpan_resolved_history_json(cur_today[:150], t_today)
                threading.Thread(target=_append_today_res_bg, daemon=True).start()

            sub_s = f"{kode_toko} ({kdcab})" if (kode_toko and kdcab and kdcab != kode_toko) else (kode_toko or "-")
            pesan_txt = f"RESOLVED | Solusi: {solusi_s[:140]}" if solusi_s else "Tiket berstatus RESOLVED"
            self.catat_history("SELESAI", nk, sub_s, pesan_txt)
        except Exception:
            pass

    def catat_history(self, kategori, kode="", sub="", pesan=""):
        """Catat 1 peristiwa ke memori HIS (dengan anti-spam folding untuk RTO/Server) & tulis asinkron ke file .txt harian."""
        try:
            kat = str(kategori or "INFO").strip().upper()
            kode_s = str(kode or "-").strip()
            sub_s = str(sub or "-").strip()
            pesan_s = re.sub(r"[\r\n]+", " ", str(pesan or "").strip())
            jam_s = time.strftime("%H:%M:%S")
            now_ts = time.time()

            fp, tgl = self._path_history_hari_ini()
            view_d = getattr(self, "_history_view_date", "") or tgl
            sedang_lihat_hari_ini = (view_d == tgl)
            if getattr(self, "_history_date_loaded", "") != tgl:
                self._history_date_loaded = tgl
                if sedang_lihat_hari_ini:
                    self.history_items = []
                    self.resolved_history_items = []
                    self._history_view_date = tgl
                    self.after(0, self._sinkronkan_dropdown_tanggal_history)

            # Tulis ke file .txt harian milik NIK aktif secara non-blocking
            _ensure_history_txt_worker()
            baris_txt = f"[{jam_s}] [{kat:<9}] | {kode_s:<12} | {sub_s:<22} | {pesan_s}\n"
            try:
                _HISTORY_TXT_QUEUE.put_nowait((fp, baris_txt))
            except queue.Full:
                pass

            if not sedang_lihat_hari_ini:
                return

            # Anti-spam folding untuk RTO / BLACKLIST / WHITELIST berulang dalam 5 menit
            folded = False
            items = getattr(self, "history_items", None)
            if items is None:
                items = []
                self.history_items = items
            if kat in ("RTO", "BLACKLIST", "WHITELIST") and items:
                top_it = items[0]
                if (
                    top_it.get("kategori") == kat
                    and top_it.get("kode") == kode_s
                    and top_it.get("sub") == sub_s
                    and (now_ts - float(top_it.get("ts") or 0.0)) < 300.0
                ):
                    top_it["count"] = int(top_it.get("count", 1)) + 1
                    top_it["jam"] = jam_s
                    top_it["pesan"] = pesan_s
                    top_it["ts"] = now_ts
                    folded = True

            if not folded:
                items.insert(0, {
                    "jam": jam_s, "kategori": kat, "kode": kode_s,
                    "sub": sub_s, "pesan": pesan_s, "count": 1, "ts": now_ts
                })
                if len(items) > 300:
                    del items[300:]

            self._history_render_sig = None

            def _upd_his_ui():
                try:
                    self.update_count_kanan()
                    if hasattr(self, "frame_history_panel") and self.frame_history_panel.winfo_exists() and self.frame_history_panel.winfo_manager():
                        self._render_panel_history(force=True)
                except Exception:
                    pass
            self.after(0, _upd_his_ui)
        except Exception:
            pass

    def _pantau_perubahan_log_kirim_ke_history(self):
        """Pantau perubahan proses INPROGRESS berjalan (log_kirim_aktif) agar tab INP/All di HIS langsung segar."""
        cur_keys = set((getattr(self, "log_kirim_aktif", None) or {}).keys())
        prev_keys = getattr(self, "_prev_log_kirim_keys", None)
        if prev_keys is None:
            self._prev_log_kirim_keys = set(cur_keys)
            return
        if cur_keys != prev_keys:
            self._prev_log_kirim_keys = set(cur_keys)
            self._history_render_sig = None
            if hasattr(self, "frame_history_panel") and self.frame_history_panel.winfo_exists() and self.frame_history_panel.winfo_manager():
                self.after(0, lambda: self._render_panel_history(force=True))

    def buka_file_history_txt(self):
        """Buka file history .txt (sesuai tanggal yang sedang dipilih & NIK login) di Notepad."""
        tgl_aktif = getattr(self, "_history_view_date", "") or time.strftime("%Y-%m-%d")
        fp, _tgl = self._path_history_hari_ini(tgl_aktif)
        try:
            os.makedirs(HISTORY_LOG_DIR, exist_ok=True)
            if not os.path.isfile(fp):
                with open(fp, "w", encoding="utf-8") as f_h:
                    f_h.write(f"# History Dashboard Komplain Online - {_tgl}\n")
            import subprocess
            subprocess.Popen(["notepad.exe", fp], creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except Exception as exc:
            self.tampilkan_toast_kecil(f"Gagal membuka file .txt: {exc}", 2200, "error")

    def buka_panel_history_langsung(self, filter_mode=None):
        """Buka tab/sheet HIS secara instan (dipakai saat klik indikator status sistem di Baris 1 Header)."""
        if filter_mode:
            self.history_filter_val = filter_mode
            self._sinkronkan_tombol_filter_history()
        if getattr(self, "compact_mode", False):
            if getattr(self, "compact_sheet_aktif", None) != "log":
                self.toggle_sheet_kanan_compact("log")
            else:
                self._render_panel_history(force=True)
        else:
            self.switch_tab_kanan("log")

    def _sinkronkan_tombol_filter_history(self):
        cur_f = getattr(self, "history_filter_val", "Semua")
        btns = getattr(self, "_his_filter_btns", None) or {}
        for k, b in btns.items():
            if b is None or not b.winfo_exists():
                continue
            if k == cur_f:
                b.configure(fg_color=theme.T["ACCENT_BG"], text_color=theme.T["ACCENT_TEXT"], border_color=theme.T["ACCENT_BORDER"])
            else:
                b.configure(fg_color=theme.T["BG_ELEVATED"], text_color=theme.T["TEXT_MUTED"], border_color=theme.T["BORDER_SUBTLE"])

    def _render_panel_history(self, force=False):
        """Render isi panel HIS: All | INP (berjalan) | RES (kartu mirip INPROGRESS + solusi) | Skip | RTO | Bot."""
        box_items = getattr(self, "frame_history_items", None)
        if box_items is None or not box_items.winfo_exists():
            return

        flt = getattr(self, "history_filter_val", "Semua")
        frm_log_live = getattr(self, "frame_list_log", None)

        # Tampilkan daftar proses aktif (frame_list_log) hanya pada filter All & INP
        if frm_log_live is not None and frm_log_live.winfo_exists():
            if flt in ("Semua", "INP"):
                if not frm_log_live.winfo_manager():
                    frm_log_live.pack(fill="x", before=box_items)
            else:
                if frm_log_live.winfo_manager():
                    frm_log_live.pack_forget()

        # 1. Mode Filter "INP": khusus proses INPROGRESS yang sedang berjalan
        if flt == "INP":
            aktif_cnt = len(getattr(self, "log_kirim_aktif", {}) or {})
            sig_i = ("INP", theme.get_mode(), aktif_cnt)
            if (not force) and getattr(self, "_history_render_sig", None) == sig_i:
                return
            self._history_render_sig = sig_i
            for w in box_items.winfo_children():
                w.destroy()
            if aktif_cnt == 0:
                ctk.CTkLabel(
                    box_items,
                    text="Tidak ada proses Inprogress\nyang sedang berjalan.",
                    text_color=theme.T["TEXT_MUTED"], font=self._get_font(size=11), justify="center"
                ).pack(pady=28)
            return

        # 2. Mode Filter "RES": riwayat perpindahan INPROGRESS -> RESOLVED (kartu mirip INPROGRESS lengkap dengan Solusi)
        if flt == "RES":
            res_items = list(getattr(self, "resolved_history_items", []) or [])
            v_dt_r = getattr(self, "_history_view_date", "") or time.strftime("%Y-%m-%d")
            sig_r = ("RES", v_dt_r, theme.get_mode(), len(res_items), tuple((x.get("no_komplain"), x.get("jam"), len(x.get("solusi", ""))) for x in res_items[:15]))
            if (not force) and getattr(self, "_history_render_sig", None) == sig_r:
                return
            self._history_render_sig = sig_r

            for w in box_items.winfo_children():
                w.destroy()

            if not res_items:
                ctk.CTkLabel(
                    box_items,
                    text="Belum ada riwayat Inprogress\nyang selesai (Resolved) hari ini.",
                    text_color=theme.T["TEXT_MUTED"], font=self._get_font(size=11), justify="center"
                ).pack(pady=28)
                return

            card_bg = theme.c("BG_CARD")
            inset_bg = theme.c("BG_INSET")
            brd_col = theme.c("BORDER_DEFAULT")
            brd_sub = theme.c("BORDER_SUBTLE")
            txt_pri = theme.c("TEXT_PRIMARY")
            txt_sec = theme.c("TEXT_SECONDARY")
            txt_mut = theme.c("TEXT_MUTED")
            suc_bg = theme.c("SUCCESS_BG")
            suc_fg = theme.c("SUCCESS_TEXT")
            acc_fg = theme.c("ACCENT_TEXT")
            lnk_fg = theme.c("LINK") if "LINK" in theme.DARK else acc_fg

            for it_r in res_items[:50]:
                nk = str(it_r.get("no_komplain") or "-")
                kd = str(it_r.get("kode_toko") or "").strip()
                kc = str(it_r.get("kdcab") or "").strip()
                nm_t = str(it_r.get("nama_toko") or "").strip()
                prob = str(it_r.get("masalah") or "").strip()
                desk = str(it_r.get("deskripsi") or "").strip()
                sol = str(it_r.get("solusi") or "").strip()
                jam_r = str(it_r.get("jam") or "")

                card_r = tk.Frame(box_items, bg=card_bg, highlightbackground=brd_col, highlightthickness=1, bd=0)
                card_r.pack(fill="x", pady=4, padx=2)
                tk.Frame(card_r, width=3, bg=theme.c("SUCCESS"), bd=0).pack(side="left", fill="y")

                inner_r = tk.Frame(card_r, bg=card_bg, bd=0)
                inner_r.pack(side="left", fill="both", expand=True, padx=7, pady=6)

                # Baris 1: [RES] 26L0244850 .................. 15:12:09 (klik No. CO -> copy saja)
                top_r = tk.Frame(inner_r, bg=card_bg, bd=0)
                top_r.pack(fill="x", pady=(0, 3))
                tk.Label(top_r, text="RES", bg=suc_bg, fg=suc_fg, font=("Segoe UI", 8, "bold"), padx=5, pady=1).pack(side="left")
                lbl_co_r = tk.Label(top_r, text=f" {nk}", bg=card_bg, fg=txt_pri, font=("Segoe UI", 10, "bold"), anchor="w", cursor="hand2")
                lbl_co_r.pack(side="left", padx=(2, 4))
                lbl_co_r.bind("<Button-1>", lambda _e, k=nk: self.salin_dengan_toast(k, label="No. CO"))
                lbl_co_r.bind("<Enter>", lambda _e, w=lbl_co_r: w.configure(fg=lnk_fg, font=("Segoe UI", 10, "bold", "underline")))
                lbl_co_r.bind("<Leave>", lambda _e, w=lbl_co_r, c=txt_pri: w.configure(fg=c, font=("Segoe UI", 10, "bold")))
                tk.Label(top_r, text=jam_r, bg=card_bg, fg=txt_mut, font=("Consolas", 8)).pack(side="right")

                # Baris 2: Identitas Toko (TZLQ (G245) NAMA TOKO) — klik Kode Toko -> copy saja
                if kd or kc or nm_t:
                    toko_r = tk.Frame(inner_r, bg=card_bg, bd=0)
                    toko_r.pack(fill="x", pady=(0, 2))
                    if kd:
                        lbl_kd_r = tk.Label(toko_r, text=kd, bg=card_bg, fg=lnk_fg, font=("Segoe UI", 9, "bold", "underline"), cursor="hand2")
                        lbl_kd_r.pack(side="left", padx=(0, 4))
                        lbl_kd_r.bind("<Button-1>", lambda _e, k=kd: self.salin_dengan_toast(k, label="Kode Toko"))
                    if kc and kc != kd:
                        tk.Label(toko_r, text=f"({kc})", bg=card_bg, fg=acc_fg, font=("Segoe UI", 8, "bold")).pack(side="left", padx=(0, 4))
                    if nm_t:
                        tk.Label(toko_r, text=nm_t, bg=card_bg, fg=txt_pri, font=("Segoe UI", 8, "bold"), anchor="w", wraplength=180).pack(side="left", fill="x", expand=True)

                # Baris 3: Problem
                if prob:
                    prob_r = tk.Frame(inner_r, bg=card_bg, bd=0)
                    prob_r.pack(fill="x", pady=(0, 3))
                    tk.Label(prob_r, text="Problem ", bg=card_bg, fg=txt_mut, font=("Segoe UI", 8)).pack(side="left", anchor="nw")
                    tk.Label(prob_r, text=prob, bg=card_bg, fg=txt_pri, font=("Segoe UI", 8, "bold"), anchor="w", justify="left", wraplength=200).pack(side="left", fill="x", expand=True)

                # Baris 4: Deskripsi singkat
                if desk and desk != "(Deskripsi tidak terdeteksi)":
                    desk_box = tk.Frame(inner_r, bg=inset_bg, highlightbackground=brd_sub, highlightthickness=1, bd=0)
                    desk_box.pack(fill="x", pady=(0, 4))
                    desk_short = desk[:130] + ("…" if len(desk) > 130 else "")
                    tk.Label(desk_box, text=desk_short, bg=inset_bg, fg=txt_sec, font=("Segoe UI", 8), anchor="w", justify="left", wraplength=235, padx=6, pady=4).pack(fill="x")

                # Baris 5: Solusi Terkirim + tombol Copy
                sol_hdr = tk.Frame(inner_r, bg=card_bg, bd=0)
                sol_hdr.pack(fill="x", pady=(0, 2))
                tk.Label(sol_hdr, text="Solusi Terkirim:", bg=card_bg, fg=suc_fg, font=("Segoe UI", 8, "bold")).pack(side="left")
                if sol:
                    btn_cp_sol = tk.Button(
                        sol_hdr, text="Copy", bg=theme.c("BG_ELEVATED"), fg=txt_pri,
                        activebackground=theme.c("BG_HOVER"), activeforeground=txt_pri,
                        font=("Segoe UI", 7, "bold"), bd=0, padx=6, pady=1, cursor="hand2",
                        command=lambda s=sol: self.salin_dengan_toast(s, label="Solusi")
                    )
                    btn_cp_sol.pack(side="right")

                sol_box = tk.Frame(inner_r, bg=inset_bg, highlightbackground=theme.c("SUCCESS_BORDER") if "SUCCESS_BORDER" in theme.DARK else brd_sub, highlightthickness=1, bd=0)
                sol_box.pack(fill="x")
                tk.Label(
                    sol_box, text=sol or "-", bg=inset_bg, fg=txt_pri,
                    font=("Segoe UI", 8), anchor="w", justify="left", wraplength=235, padx=6, pady=4
                ).pack(fill="x")
            return

        # 3. Mode Filter "Bot": tangkapan Bot Mata Elang
        if flt == "Bot":
            bot_data = list(getattr(self, "log_bot_data", []))
            sig_b = ("Bot", theme.get_mode(), len(bot_data), tuple((b.get("waktu"), b.get("no_komplain")) for b in bot_data[:12]))
            if (not force) and getattr(self, "_history_render_sig", None) == sig_b:
                return
            self._history_render_sig = sig_b

            for w in box_items.winfo_children():
                w.destroy()

            bar_b = ctk.CTkFrame(box_items, fg_color=theme.T["BG_INSET"], corner_radius=6, border_width=1, border_color=theme.T["BORDER_SUBTLE"])
            bar_b.pack(fill="x", pady=(0, 4), padx=2)
            ctk.CTkLabel(
                bar_b, text=f"Bot Mata Elang ({len(bot_data)})",
                font=self._get_font(size=10, weight="bold"), text_color=theme.T["ACCENT_TEXT"]
            ).pack(side="left", padx=7, pady=3)

            def _reset_bot_inline():
                if not bot_data:
                    return
                if messagebox.askyesno("Reset Log Bot", "Hapus semua history log Mata Elang?", parent=self):
                    self.log_bot_data = []
                    try:
                        with open(LOG_BOT_FILE, "w", encoding="utf-8") as fb:
                            json.dump([], fb, indent=4)
                    except Exception:
                        pass
                    self._history_render_sig = None
                    self.update_count_kanan()
                    self._render_panel_history(force=True)

            ctk.CTkButton(
                bar_b, text="Reset", width=40, height=20,
                fg_color="transparent", hover_color=theme.T["DANGER_BG"],
                text_color=theme.T["DANGER_TEXT"], border_width=1, border_color=theme.T["DANGER_BORDER"],
                font=self._get_font(size=9, weight="bold"), command=_reset_bot_inline
            ).pack(side="right", padx=(2, 5), pady=3)

            ctk.CTkButton(
                bar_b, text="Detail", width=44, height=20,
                fg_color=theme.T["BG_ELEVATED"], hover_color=theme.T["BG_HOVER"],
                text_color=theme.T["TEXT_PRIMARY"], border_width=1, border_color=theme.T["BORDER_DEFAULT"],
                font=self._get_font(size=9, weight="bold"), command=self.tampilkan_jendela_log_bot
            ).pack(side="right", padx=2, pady=3)

            if not bot_data:
                ctk.CTkLabel(
                    box_items, text="Belum ada tiket yang ditangkap Bot.",
                    text_color=theme.T["TEXT_MUTED"], font=self._get_font(size=11)
                ).pack(pady=24)
                return

            card_bg = theme.c("BG_CARD")
            brd_col = theme.c("BORDER_SUBTLE")
            txt_pri = theme.c("TEXT_PRIMARY")
            txt_sec = theme.c("TEXT_SECONDARY")
            txt_mut = theme.c("TEXT_MUTED")
            bot_styles = {
                "VIP": ("DANGER", "DANGER_BG", "DANGER_TEXT"),
                "PRODMAST": ("SUCCESS", "SUCCESS_BG", "SUCCESS_TEXT"),
                "TARGET": ("ACCENT", "ACCENT_BG", "ACCENT_TEXT"),
            }
            for item_b in bot_data[:40]:
                tp = str(item_b.get("tipe_bot") or "BOT").upper()
                bar_t, bg_t, fg_t = bot_styles.get(tp, ("WARNING", "WARNING_BG", "WARNING_TEXT"))
                row_c = tk.Frame(box_items, bg=card_bg, highlightbackground=brd_col, highlightthickness=1, bd=0)
                row_c.pack(fill="x", pady=3, padx=2)
                tk.Frame(row_c, width=3, bg=theme.c(bar_t), bd=0).pack(side="left", fill="y")
                body_c = tk.Frame(row_c, bg=card_bg, bd=0)
                body_c.pack(side="left", fill="both", expand=True, padx=6, pady=4)
                top_l = tk.Frame(body_c, bg=card_bg, bd=0)
                top_l.pack(fill="x")
                tk.Label(top_l, text=tp, bg=theme.c(bg_t), fg=theme.c(fg_t), font=("Segoe UI", 8, "bold"), padx=4).pack(side="left")
                nk_b = str(item_b.get("no_komplain") or "-")
                kd_b = str(item_b.get("kode_toko") or "").strip().upper()
                lnk_b = theme.c("LINK") if "LINK" in theme.DARK else theme.c("ACCENT_TEXT")
                lbl_kb = tk.Label(
                    top_l, text=f" {nk_b}",
                    bg=card_bg, fg=txt_pri, font=("Segoe UI", 8, "bold"), anchor="w", cursor="hand2"
                )
                lbl_kb.pack(side="left", padx=(2, 2))
                lbl_kb.bind("<Button-1>", lambda _e, k=nk_b: self.salin_dengan_toast(k, label="No. CO"))
                lbl_kb.bind("<Enter>", lambda _e, w=lbl_kb, c=lnk_b: w.configure(fg=c, font=("Segoe UI", 8, "bold", "underline")))
                lbl_kb.bind("<Leave>", lambda _e, w=lbl_kb, c=txt_pri: w.configure(fg=c, font=("Segoe UI", 8, "bold")))
                if kd_b:
                    tk.Label(top_l, text="·", bg=card_bg, fg=txt_mut, font=("Segoe UI", 8)).pack(side="left", padx=2)
                    lbl_kdb = tk.Label(
                        top_l, text=kd_b, bg=card_bg, fg=lnk_b,
                        font=("Segoe UI", 8, "bold", "underline"), cursor="hand2"
                    )
                    lbl_kdb.pack(side="left", padx=(1, 4))
                    lbl_kdb.bind("<Button-1>", lambda _e, k=kd_b: self.salin_dengan_toast(k, label="Kode Toko"))
                wkt_b = str(item_b.get("waktu") or "")
                tk.Label(top_l, text=wkt_b.split()[-1] if wkt_b else "", bg=card_bg, fg=txt_mut, font=("Consolas", 8)).pack(side="right")
                desk_b = str(item_b.get("deskripsi") or "").strip().replace("\n", " ")
                sol_b = str(item_b.get("solusi") or "").strip().replace("\n", " ")
                if desk_b:
                    tk.Label(body_c, text=desk_b[:95] + ("…" if len(desk_b) > 95 else ""), bg=card_bg, fg=txt_sec, font=("Segoe UI", 8), anchor="w", justify="left", wraplength=240).pack(fill="x", pady=(2, 0))
                if sol_b:
                    tk.Label(body_c, text=f"→ {sol_b[:85]}" + ("…" if len(sol_b) > 85 else ""), bg=card_bg, fg=theme.c("SUCCESS_TEXT"), font=("Segoe UI", 8), anchor="w", justify="left", wraplength=240).pack(fill="x", pady=(1, 0))
            return

        # 4. Mode Filter "Semua", "Skip", "RTO"
        items = list(getattr(self, "history_items", []))

        def _cocok(it):
            kat = it.get("kategori", "")
            if flt == "Skip":
                return kat in ("DULUAN", "SKIP")
            if flt == "RTO":
                return kat in ("RTO", "BLACKLIST", "WHITELIST")
            return True

        filtered = [it for it in items if _cocok(it)][:60]
        v_dt_a = getattr(self, "_history_view_date", "") or time.strftime("%Y-%m-%d")
        sig = (flt, v_dt_a, theme.get_mode(), len(filtered), tuple((x.get("jam"), x.get("kategori"), x.get("kode"), x.get("count")) for x in filtered[:15]))
        if (not force) and getattr(self, "_history_render_sig", None) == sig:
            return
        self._history_render_sig = sig

        for w in box_items.winfo_children():
            w.destroy()

        if not filtered:
            if not (flt == "Semua" and len(getattr(self, "log_kirim_aktif", {}) or {}) > 0):
                ctk.CTkLabel(
                    box_items, text="Belum ada riwayat aktivitas hari ini.",
                    text_color=theme.T["TEXT_MUTED"], font=self._get_font(size=11)
                ).pack(pady=24)
            return

        style_map = {
            "AMBIL": ("✓ AMBIL", "SUCCESS", "SUCCESS_BG", "SUCCESS_TEXT"),
            "SELESAI": ("✓ RES", "SUCCESS", "SUCCESS_BG", "SUCCESS_TEXT"),
            "DULUAN": ("✕ DULUAN", "WARNING", "WARNING_BG", "WARNING_TEXT"),
            "SKIP": ("⏭ SKIP", "TEXT_MUTED", "BG_ELEVATED", "TEXT_SECONDARY"),
            "RTO": ("⚠ RTO", "DANGER", "DANGER_BG", "DANGER_TEXT"),
            "BLACKLIST": ("⛔ BL", "DANGER", "DANGER_BG", "DANGER_TEXT"),
            "WHITELIST": ("✓ WL", "SUCCESS", "SUCCESS_BG", "SUCCESS_TEXT"),
        }

        card_bg = theme.c("BG_CARD")
        brd_col = theme.c("BORDER_SUBTLE")
        txt_pri = theme.c("TEXT_PRIMARY")
        txt_sec = theme.c("TEXT_SECONDARY")
        txt_mut = theme.c("TEXT_MUTED")

        for it in filtered:
            kat = it.get("kategori", "INFO")
            lbl_b, bar_tok, b_bg_tok, b_fg_tok = style_map.get(kat, (kat, "ACCENT", "BG_ELEVATED", "TEXT_PRIMARY"))
            cnt = int(it.get("count", 1) or 1)
            if cnt > 1:
                lbl_b = f"{lbl_b} ×{cnt}"

            row_c = tk.Frame(box_items, bg=card_bg, highlightbackground=brd_col, highlightthickness=1, bd=0)
            row_c.pack(fill="x", pady=3, padx=2)

            tk.Frame(row_c, width=3, bg=theme.c(bar_tok), bd=0).pack(side="left", fill="y")
            body_c = tk.Frame(row_c, bg=card_bg, bd=0)
            body_c.pack(side="left", fill="both", expand=True, padx=6, pady=4)

            top_l = tk.Frame(body_c, bg=card_bg, bd=0)
            top_l.pack(fill="x")

            tk.Label(
                top_l, text=lbl_b, bg=theme.c(b_bg_tok), fg=theme.c(b_fg_tok),
                font=("Segoe UI", 8, "bold"), padx=4, pady=0
            ).pack(side="left")

            kode_v = str(it.get("kode", "") or "").strip()
            sub_v = str(it.get("sub", "") or "").strip()
            lnk_a = theme.c("LINK") if "LINK" in theme.DARK else theme.c("ACCENT_TEXT")
            is_co_k = bool(_RE_NO_CO.match(kode_v))
            lbl_k = tk.Label(
                top_l, text=f" {kode_v}",
                bg=card_bg, fg=txt_pri, font=("Segoe UI", 8, "bold"), anchor="w",
                cursor="hand2" if is_co_k else "arrow"
            )
            lbl_k.pack(side="left", padx=(2, 2))
            if is_co_k:
                lbl_k.bind("<Button-1>", lambda _e, k=kode_v: self.salin_dengan_toast(k, label="No. CO"))
                lbl_k.bind("<Enter>", lambda _e, w=lbl_k, c=lnk_a: w.configure(fg=c, font=("Segoe UI", 8, "bold", "underline")))
                lbl_k.bind("<Leave>", lambda _e, w=lbl_k, c=txt_pri: w.configure(fg=c, font=("Segoe UI", 8, "bold")))

            if sub_v and sub_v != "-":
                tk.Label(top_l, text="·", bg=card_bg, fg=txt_mut, font=("Segoe UI", 8)).pack(side="left", padx=1)
                m_tk = re.match(r"^([A-Za-z0-9]{4})\b(.*)$", sub_v)
                if m_tk and (not sub_v.upper().startswith("N-")) and ("." not in sub_v) and ("/" not in sub_v):
                    kd_toko_h = m_tk.group(1).upper()
                    sisa_sub_h = m_tk.group(2).strip()
                    lbl_kd_h = tk.Label(
                        top_l, text=kd_toko_h, bg=card_bg, fg=lnk_a,
                        font=("Segoe UI", 8, "bold", "underline"), cursor="hand2"
                    )
                    lbl_kd_h.pack(side="left", padx=(1, 2))
                    lbl_kd_h.bind("<Button-1>", lambda _e, k=kd_toko_h: self.salin_dengan_toast(k, label="Kode Toko"))
                    if sisa_sub_h:
                        tk.Label(top_l, text=sisa_sub_h, bg=card_bg, fg=txt_mut, font=("Segoe UI", 8)).pack(side="left")
                else:
                    tk.Label(top_l, text=sub_v, bg=card_bg, fg=txt_sec, font=("Segoe UI", 8, "bold"), anchor="w").pack(side="left", padx=(1, 2))

            tk.Label(
                top_l, text=it.get("jam", ""), bg=card_bg, fg=txt_mut, font=("Consolas", 8)
            ).pack(side="right")

            if it.get("pesan"):
                tk.Label(
                    body_c, text=it.get("pesan", ""), bg=card_bg, fg=txt_sec,
                    font=("Segoe UI", 8), anchor="w", justify="left", wraplength=245
                ).pack(fill="x", pady=(2, 0))

    # =========================================================================
    # ✨ ANIMASI KARTU CO OPSI 1 (IN-CARD MICRO-FEEDBACK + SMOOTH COLLAPSE / SHAKE)
    # =========================================================================
    def _bersihkan_semua_fly_canvas(self):
        """Hancurkan semua kanvas overlay animasi terbang agar tidak pernah tertinggal menutupi tab lain."""
        pool = getattr(self, "_active_fly_canvases", None)
        if not isinstance(pool, set):
            return
        for cv_f in list(pool):
            pool.discard(cv_f)
            try:
                if cv_f is not None and cv_f.winfo_exists():
                    cv_f.destroy()
            except Exception:
                pass

    def _batal_animasi_node(self, tab_id, refresh_slot=False):
        """Batalkan animasi in-card pada node tertentu dan pulihkan ukuran serta pack_propagate."""
        if hasattr(self, "_animating_open_nodes") and isinstance(self._animating_open_nodes, dict):
            self._animating_open_nodes.pop(tab_id, None)
        self._bersihkan_semua_fly_canvas()
        frm = getattr(self, "card_frames", {}).get(tab_id)
        if frm is not None and frm.winfo_exists():
            try:
                frm.pack_propagate(True)
                frm.configure(height=0)
            except Exception:
                pass
        if refresh_slot:
            self._segarkan_slot_node_open(tab_id)

    def _segarkan_slot_node_open(self, tab_id):
        """Segarkan tampilan slot node OPEN segera setelah animasi selesai agar tidak menunggu tick 1 detik."""
        try:
            if not getattr(self, "sistem_berjalan", False):
                return
            frame_node = getattr(self, "card_frames", {}).get(tab_id)
            if frame_node is None or not frame_node.winfo_exists():
                return
            frame_node.pack_propagate(True)
            try:
                frame_node.configure(height=0)
            except Exception:
                pass
            data = self.hasil_worker.get(tab_id)
            if isinstance(data, dict) and "no_komplain" in data:
                self.rendered_data[tab_id] = None
                self._render_satu_kartu_open_instan(tab_id)
                return
            for w in frame_node.winfo_children():
                w.destroy()
            if isinstance(data, dict) and "error" in data:
                self.rendered_data[tab_id] = data.get("error")
                frame_node.pack_forget()
                frame_node.pack(side="bottom", fill="x", pady=2)
                mini_card = ctk.CTkFrame(frame_node, fg_color=theme.T["DANGER_BG"], corner_radius=8, border_width=1, border_color=theme.T["DANGER_BORDER"])
                mini_card.pack(fill="x", pady=2, padx=5)
                ctk.CTkButton(mini_card, text="↻ Relogin", width=74, height=24, font=self._get_font(size=10, weight="bold"), fg_color=theme.T["BG_ELEVATED"], text_color=theme.T["DANGER_TEXT"], border_width=1, border_color=theme.T["DANGER_BORDER"], hover_color=theme.T["BG_HOVER"], command=lambda t=tab_id: self.klik_relogin_node(t)).pack(side="right", padx=(6, 8), pady=5)
                ctk.CTkLabel(mini_card, text=f"N-{tab_id}", font=self._get_font(size=11, weight="bold"), text_color=theme.T["DANGER_TEXT"]).pack(side="left", padx=(10, 6), pady=6)
                ctk.CTkLabel(mini_card, text=data['error'], font=self._get_font(size=11), text_color=theme.T["DANGER_TEXT"], anchor="w").pack(side="left", fill="x", expand=True, padx=(2, 4))
            elif isinstance(data, dict) and "standby" in data:
                self.rendered_data[tab_id] = "standby"
                frame_node.pack_forget()
                frame_node.pack(side="bottom", fill="x", pady=2)
                mini_card = ctk.CTkFrame(frame_node, fg_color=theme.T["BG_CARD"], corner_radius=8, border_width=1, border_color=theme.T["BORDER_SUBTLE"])
                mini_card.pack(fill="x", pady=2, padx=5)
                ctk.CTkLabel(mini_card, text=f"N-{tab_id}", font=self._get_font(size=11, weight="bold"), text_color=theme.T["TEXT_MUTED"]).pack(side="left", padx=(12, 8), pady=6)
                lbl_text = ctk.CTkLabel(mini_card, text=data['standby'], font=self._get_font(size=11), text_color=theme.T["TEXT_SECONDARY"])
                lbl_text.pack(side="left", padx=4)
                frame_node._lbl_standby = lbl_text
            else:
                self.rendered_data[tab_id] = None
        except Exception:
            pass

    def _mainkan_animasi_kartu_inline(self, tab_id, jenis, extra_text=""):
        """Animasi kartu interaktif berbasis tk.Canvas ringan:
        - taken  : terbungkus amplop/surat -> mengecil & meluncur menuju tab/kolom INPROGRESS
        - stolen : diremas tidak beraturan mengkerut mengecil ke tengah
        - shake  : retak lalu pecah berkeping-keping (RTO)
        - skip   : pita singkat + collapse cepat
        """
        if not self.is_animasi_kartu_aktif():
            self._batal_animasi_node(tab_id, refresh_slot=True)
            return

        frame_node = getattr(self, "card_frames", {}).get(tab_id)
        if frame_node is None or (not frame_node.winfo_exists()) or (not frame_node.winfo_ismapped()):
            self._batal_animasi_node(tab_id, refresh_slot=True)
            return

        refs = getattr(frame_node, "_open_card_refs", None)
        if not isinstance(refs, dict):
            self._batal_animasi_node(tab_id, refresh_slot=True)
            return

        card = refs.get("card")
        if card is None or not card.winfo_exists():
            self._batal_animasi_node(tab_id, refresh_slot=True)
            return

        self._anim_seq = int(getattr(self, "_anim_seq", 0)) + 1
        token = self._anim_seq
        self._animating_open_nodes[tab_id] = token

        try:
            self.update_idletasks()
            sc = self._ambil_skala_widget(frame_node) or 0.8
            w0_phys = max(180, int(frame_node.winfo_width() or 320))
            h0_phys = max(90, int(frame_node.winfo_height() or 150))
            h0_log = max(48, int(round(h0_phys / sc)))
            card_rx = frame_node.winfo_rootx() - self.winfo_rootx()
            card_ry = frame_node.winfo_rooty() - self.winfo_rooty()
        except Exception:
            self._batal_animasi_node(tab_id, refresh_slot=True)
            return

        no_co_lbl = str(refs.get("no_komplain") or extra_text or "").strip()

        def _masih_aktif():
            return (
                getattr(self, "_animating_open_nodes", {}).get(tab_id) == token
                and frame_node.winfo_exists()
            )

        def _siapkan_kanvas_slot():
            try:
                frame_node.pack_propagate(False)
                frame_node.configure(height=h0_log)
                for w in frame_node.winfo_children():
                    w.destroy()
                cv = tk.Canvas(
                    frame_node, width=w0_phys, height=h0_phys,
                    bg=theme.c("BG_WELL"), bd=0, highlightthickness=0
                )
                cv.pack(fill="both", expand=True)
                return cv
            except Exception:
                return None

        def _collapse_slot(steps=6, step_ms=16, on_done=None):
            if not _masih_aktif():
                return
            def _step_c(i=1):
                if not _masih_aktif():
                    return
                if i > steps:
                    if callable(on_done):
                        on_done()
                    else:
                        self._batal_animasi_node(tab_id, refresh_slot=True)
                    return
                t = i / float(steps)
                h_now = max(1, int(round(h0_log * (1.0 - (t ** 1.35)))))
                try:
                    frame_node.configure(height=h_now)
                except Exception:
                    self._batal_animasi_node(tab_id, refresh_slot=True)
                    return
                self.after(step_ms, lambda nxt=i + 1: _step_c(nxt))
            _step_c(1)

        def _flash_tab_inprog():
            try:
                if getattr(self, "compact_mode", False):
                    b_inp = (getattr(self, "compact_tab_btns", None) or {}).get("inprog")
                    if b_inp is not None and b_inp.winfo_exists():
                        b_inp.configure(fg_color=theme.T["SUCCESS_BG"], text_color=theme.T["SUCCESS_TEXT"])
                        self.after(260, self._sinkronkan_gaya_tab_compact)
            except Exception:
                pass

        # 1. TAKEN: TERBUNGKUS SURAT / AMPLOP -> MENGECIL DI DALAM SLOT -> AMPLOP KECIL TERBANG KE INPROGRESS
        if jenis == "taken":
            cv = _siapkan_kanvas_slot()
            if cv is None:
                self._batal_animasi_node(tab_id, refresh_slot=True)
                return

            env_fill = theme.c("BG_CARD")
            env_flap = theme.c("SUCCESS_BG")
            env_line = theme.c("SUCCESS")
            env_txt = theme.c("SUCCESS_TEXT")
            pad_x, pad_y = 8, 6
            fold_steps = 8

            def _step_fold(i=0):
                if not _masih_aktif() or not cv.winfo_exists():
                    return
                p = i / float(fold_steps)
                cv.delete("all")
                # Tahap 1a (0..0.55): lipat tutup amplop; Tahap 1b (0.55..1.0): mengecil jadi amplop mungil di slot
                sh_p = max(0.0, (p - 0.55) / 0.45)
                cur_w_s = max(72.0, (w0_phys - 2 * pad_x) * (1.0 - 0.76 * sh_p))
                cur_h_s = max(42.0, (h0_phys - 2 * pad_y) * (1.0 - 0.70 * sh_p))
                cx = w0_phys / 2.0
                cy = (h0_phys / 2.0) * (1.0 - 0.35 * sh_p) + (24.0 * sh_p)
                x1, y1 = cx - cur_w_s / 2.0, cy - cur_h_s / 2.0
                x2, y2 = cx + cur_w_s / 2.0, cy + cur_h_s / 2.0

                cv.create_rectangle(x1, y1, x2, y2, fill=env_fill, outline=env_line, width=2)
                cv.create_line(x1, y2, cx, cy + 3, x2, y2, fill=env_line, width=1)
                flap_p = min(1.0, p / 0.55)
                flap_tip_y = y1 + (cy - y1 + 8) * flap_p
                cv.create_polygon(x1, y1, x2, y1, cx, flap_tip_y, fill=env_flap, outline=env_line, width=2)
                if flap_p >= 0.45:
                    r_seal = 10 if sh_p < 0.5 else 7
                    cv.create_oval(cx - r_seal, flap_tip_y - r_seal, cx + r_seal, flap_tip_y + r_seal, fill=env_line, outline="")
                    cv.create_text(cx, flap_tip_y, text="✓", fill="#11111b", font=("Segoe UI", 9 if sh_p < 0.5 else 8, "bold"))
                if no_co_lbl and sh_p < 0.35:
                    cv.create_text(cx, y2 - 12, text=f"{no_co_lbl} → INPROG", fill=env_txt, font=("Segoe UI", 8, "bold"))

                if i < fold_steps:
                    self.after(20, lambda nxt=i + 1: _step_fold(nxt))
                else:
                    _mulai_terbang_surat()

            def _mulai_terbang_surat():
                if not _masih_aktif():
                    return

                # Jika di Mode Ringkas user sudah pindah dari tab Open, jangan buat overlay terbang sama sekali
                if getattr(self, "compact_mode", False) and (
                    getattr(self, "compact_tab_aktif", "open") != "open"
                    or getattr(self, "compact_sheet_aktif", None) is not None
                ):
                    _flash_tab_inprog()
                    _collapse_slot(steps=4, step_ms=14)
                    return

                fly_cv = None
                fly_destroyed = {"done": False}

                def _destroy_fly():
                    if fly_destroyed["done"]:
                        return
                    fly_destroyed["done"] = True
                    pool = getattr(self, "_active_fly_canvases", None)
                    if isinstance(pool, set) and fly_cv is not None:
                        pool.discard(fly_cv)
                    try:
                        if fly_cv is not None and fly_cv.winfo_exists():
                            fly_cv.destroy()
                    except Exception:
                        pass

                try:
                    target_w = None
                    if getattr(self, "compact_mode", False):
                        target_w = (getattr(self, "compact_tab_btns", None) or {}).get("inprog")
                    if target_w is None or (not target_w.winfo_exists()) or (not target_w.winfo_ismapped()):
                        target_w = getattr(self, "col_inprog", None)

                    if target_w is not None and target_w.winfo_exists() and target_w.winfo_ismapped():
                        tx_phys = (target_w.winfo_rootx() - self.winfo_rootx()) + (target_w.winfo_width() / 2.0)
                        ty_phys = (target_w.winfo_rooty() - self.winfo_rooty()) + min(18.0, target_w.winfo_height() / 2.0)
                    else:
                        tx_phys = card_rx + w0_phys * 0.45
                        ty_phys = 88.0

                    start_w, start_h = 74, 42
                    start_cx = card_rx + (w0_phys / 2.0)
                    start_cy = card_ry + min(h0_phys * 0.35, 56.0)

                    # Kanvas amplop mungil (74x42, tanpa latar kotak BG_WELL) & koordinat piksel fisik langsung
                    fly_cv = tk.Canvas(self, width=start_w, height=start_h, bg=env_line, bd=0, highlightthickness=0)
                    if not hasattr(self, "_active_fly_canvases") or self._active_fly_canvases is None:
                        self._active_fly_canvases = set()
                    self._active_fly_canvases.add(fly_cv)
                    fly_cv.place(x=int(round(start_cx - start_w / 2.0)), y=int(round(start_cy - start_h / 2.0)))
                    fly_cv.tkraise()
                    # Failsafe mutlak: pastikan kanvas terbang pasti terhapus maksimal 650ms
                    self.after(650, _destroy_fly)
                except Exception:
                    _destroy_fly()
                    _collapse_slot(steps=5, step_ms=16)
                    return

                _collapse_slot(steps=6, step_ms=20, on_done=lambda: None)

                fly_steps = 9
                def _step_fly(j=0):
                    try:
                        if fly_destroyed["done"] or fly_cv is None or not fly_cv.winfo_exists():
                            _destroy_fly()
                            self._batal_animasi_node(tab_id, refresh_slot=True)
                            return
                        if not _masih_aktif():
                            _destroy_fly()
                            return
                        if j > fly_steps:
                            _destroy_fly()
                            _flash_tab_inprog()
                            self._batal_animasi_node(tab_id, refresh_slot=True)
                            return

                        p = j / float(fly_steps)
                        ease = 1.0 - ((1.0 - p) ** 2.0)
                        cur_w = max(24, int(round(start_w * (1.0 - 0.68 * ease))))
                        cur_h = max(15, int(round(start_h * (1.0 - 0.65 * ease))))
                        cur_cx = start_cx + (tx_phys - start_cx) * ease
                        arc_x = 14.0 * (4.0 * p * (1.0 - p))
                        cur_cy = start_cy + (ty_phys - start_cy) * ease

                        px_phys = int(round(cur_cx + arc_x - cur_w / 2.0))
                        py_phys = int(round(cur_cy - cur_h / 2.0))
                        fly_cv.configure(width=cur_w, height=cur_h)
                        fly_cv.place(x=px_phys, y=py_phys)
                        fly_cv.delete("all")
                        fly_cv.create_rectangle(2, 2, cur_w - 2, cur_h - 2, fill=env_fill, outline=env_line, width=1)
                        fly_cv.create_polygon(2, 2, cur_w - 2, 2, cur_w / 2.0, cur_h * 0.6, fill=env_flap, outline=env_line, width=1)
                        if cur_h >= 22:
                            fly_cv.create_text(cur_w / 2.0, cur_h * 0.56, text="✓", fill=env_txt, font=("Segoe UI", 8, "bold"))
                        self.after(18, lambda nxt=j + 1: _step_fly(nxt))
                    except Exception:
                        _destroy_fly()
                        self._batal_animasi_node(tab_id, refresh_slot=True)

                _step_fly(0)

            _step_fold(0)

        # 2. STOLEN: DIREMAS TIDAK BERATURAN MENJADI KECIL (CRUMPLE PAPER)
        elif jenis == "stolen":
            cv = _siapkan_kanvas_slot()
            if cv is None:
                self._batal_animasi_node(tab_id, refresh_slot=True)
                return

            fill_c = theme.c("DANGER_BG")
            edge_c = theme.c("DANGER")
            txt_c = theme.c("DANGER_TEXT")
            crease_c = theme.c("DANGER_BORDER")
            lbl_st = str(extra_text or "Diambil PIC lain").strip()[:28]

            cx, cy = w0_phys / 2.0, h0_phys / 2.0
            rx0, ry0 = (w0_phys / 2.0) - 8, (h0_phys / 2.0) - 6
            base_pts = [
                (-rx0, -ry0), (0.0, -ry0), (rx0, -ry0), (rx0, 0.0),
                (rx0, ry0), (0.0, ry0), (-rx0, ry0), (-rx0, 0.0),
            ]
            crumple_bias = [
                (0.72, 0.55), (1.15, 0.35), (0.58, 0.80), (0.42, 1.12),
                (0.84, 0.60), (0.38, 0.45), (0.66, 0.88), (1.18, 0.48),
            ]
            total_f = 12

            def _step_crumple(i=0):
                if not _masih_aktif() or not cv.winfo_exists():
                    return
                if i > total_f:
                    _collapse_slot(steps=5, step_ms=14)
                    return
                p = i / float(total_f)
                scale = max(0.06, 1.0 - (0.92 * (p ** 1.25)))
                cv.delete("all")

                poly = []
                for idx_pt, ((bx, by), (fx, fy)) in enumerate(zip(base_pts, crumple_bias)):
                    inward_x = 1.0 - (p * 0.45 * (1.2 - fx))
                    inward_y = 1.0 - (p * 0.45 * (1.2 - fy))
                    jitter = (6.0 * p * (1.0 - p)) * (1 if idx_pt % 2 == 0 else -1)
                    px = cx + bx * scale * inward_x + jitter
                    py = cy + by * scale * inward_y - jitter * 0.7
                    poly.extend([px, py])

                cv.create_polygon(*poly, fill=fill_c, outline=edge_c, width=2)
                if p >= 0.15:
                    for k1, k2 in ((0, 4), (2, 6), (1, 5), (3, 7)):
                        cv.create_line(
                            poly[k1 * 2], poly[k1 * 2 + 1],
                            cx + (poly[k2 * 2] - cx) * 0.45, cy + (poly[k2 * 2 + 1] - cy) * 0.45,
                            fill=crease_c, width=1
                        )
                if p < 0.45:
                    cv.create_text(cx, cy, text=f"✕ {lbl_st}", fill=txt_c, font=("Segoe UI", 9, "bold"))

                self.after(24, lambda nxt=i + 1: _step_crumple(nxt))

            _step_crumple(0)

        # 3. SHAKE / RTO: RETAK LALU PECAH BERKEPING-KEPING (SHATTER)
        elif jenis == "shake":
            cv = _siapkan_kanvas_slot()
            if cv is None:
                self._batal_animasi_node(tab_id, refresh_slot=True)
                return

            fill_c = theme.c("BG_CARD")
            danger_bg = theme.c("DANGER_BG")
            edge_c = theme.c("DANGER")
            warn_c = theme.c("WARNING")
            txt_c = theme.c("DANGER_TEXT")
            lbl_er = str(extra_text or "Koneksi RTO").strip()[:28]

            x1, y1, x2, y2 = 8.0, 6.0, float(w0_phys - 8), float(h0_phys - 6)
            cx, cy = (x1 + x2) / 2.0, (y1 + y2) / 2.0
            top_m = (cx - 18.0, y1)
            top_r = (x2, cy - 12.0)
            bot_r = (cx + 22.0, y2)
            bot_l = (x1 + 36.0, y2)
            mid_l = (x1, cy + 8.0)

            shards = [
                {"pts": [(x1, y1), top_m, (cx, cy), mid_l], "vx": -6.5, "vy": -3.2},
                {"pts": [top_m, (x2, y1), top_r, (cx, cy)], "vx": 5.8, "vy": -3.8},
                {"pts": [(cx, cy), top_r, (x2, y2), bot_r], "vx": 7.2, "vy": 1.2},
                {"pts": [(cx, cy), bot_r, bot_l], "vx": 1.5, "vy": 4.2},
                {"pts": [mid_l, (cx, cy), bot_l, (x1, y2)], "vx": -6.2, "vy": 2.4},
                {"pts": [(cx - 12, cy - 8), (cx + 14, cy - 5), (cx + 6, cy + 12), (cx - 10, cy + 9)], "vx": -1.8, "vy": 5.0},
            ]

            crack_frames = 4
            shatter_frames = 10

            def _step_crack(i=0):
                if not _masih_aktif() or not cv.winfo_exists():
                    return
                cv.delete("all")
                jx = (5 if i % 2 == 0 else -5)
                cv.create_rectangle(x1 + jx, y1, x2 + jx, y2, fill=danger_bg, outline=edge_c, width=2)
                for (tx, ty) in (top_m, top_r, bot_r, bot_l, mid_l):
                    mx = (cx + tx) / 2.0 + jx
                    my = (cy + ty) / 2.0 + (4 if tx > cx else -4)
                    cv.create_line(cx + jx, cy, mx, my, tx + jx, ty, fill=warn_c, width=2)
                cv.create_text(cx + jx, cy, text=f"⚠ {lbl_er}", fill=txt_c, font=("Segoe UI", 9, "bold"))

                if i < crack_frames:
                    self.after(28, lambda nxt=i + 1: _step_crack(nxt))
                else:
                    _step_shatter(1)

            def _step_shatter(j=1):
                if not _masih_aktif() or not cv.winfo_exists():
                    return
                if j > shatter_frames:
                    _collapse_slot(steps=4, step_ms=14)
                    return
                p = j / float(shatter_frames)
                grav = 1.65 * (j ** 1.7)
                shrink = max(0.25, 1.0 - 0.65 * p)
                cv.delete("all")
                for idx_s, sh in enumerate(shards):
                    pts = sh["pts"]
                    sx = sum(q[0] for q in pts) / len(pts)
                    sy = sum(q[1] for q in pts) / len(pts)
                    dx = sh["vx"] * j
                    dy = sh["vy"] * j + grav
                    flat = []
                    for qx, qy in pts:
                        nx = sx + (qx - sx) * shrink + dx
                        ny = sy + (qy - sy) * shrink + dy
                        flat.extend([nx, ny])
                    col_fill = danger_bg if idx_s % 2 == 0 else fill_c
                    cv.create_polygon(*flat, fill=col_fill, outline=edge_c, width=1)
                self.after(24, lambda nxt=j + 1: _step_shatter(nxt))

            _step_crack(0)

        # 4. SKIP: COLLAPSE CEPAT & TENANG
        elif jenis == "skip":
            try:
                card.configure(border_width=2, border_color=theme.T["BORDER_ACTIVE"])
            except Exception:
                pass
            self.after(50, lambda: _collapse_slot(steps=5, step_ms=14))
        else:
            self._batal_animasi_node(tab_id, refresh_slot=True)

    # =========================================================================
    # 📡 MINI POPUP PING MENYATU TEMA APLIKASI (LIVE 5 PAKET, AUTO-CLOSE)
    # =========================================================================
    def _buka_mini_ping_popup(self, ip_target, kode_toko="", nama_toko="", count=5):
        """Mini popup Ping native menyatu dengan tema Dark/Light aplikasi (stream 5 paket live, tanpa jendela CMD besar)."""
        ip_clean = str(ip_target or "").strip()
        if not ip_clean:
            return
        kode_lbl = str(kode_toko or ip_clean).strip().upper()
        nama_lbl = str(nama_toko or "").strip()
        jml_pkt = max(1, min(int(count or 5), 10))

        aktif_pops = []
        reuse_cb = None
        for entry in list(getattr(self, "_ping_popups", []) or []):
            w_p = entry.get("win")
            if w_p is not None and w_p.winfo_exists():
                aktif_pops.append(entry)
                if entry.get("ip") == ip_clean:
                    reuse_cb = entry.get("rerun")
        self._ping_popups = aktif_pops

        if callable(reuse_cb):
            try:
                reuse_cb()
                return
            except Exception:
                pass

        win = tk.Toplevel(self)
        win.withdraw()
        win.overrideredirect(True)
        win.configure(bg=theme.c("BG_SURFACE"))
        try:
            win.attributes("-topmost", True)
        except Exception:
            pass

        shell = ctk.CTkFrame(
            win, fg_color=theme.T["BG_SURFACE"], corner_radius=8,
            border_width=1, border_color=theme.T["BORDER_ACTIVE"]
        )
        shell.pack(fill="both", expand=True)

        hdr = ctk.CTkFrame(shell, fg_color=theme.T["BG_ELEVATED"], corner_radius=0, height=28)
        hdr.pack(fill="x", padx=1, pady=(1, 0))
        hdr.pack_propagate(False)

        lbl_title = ctk.CTkLabel(
            hdr, text=f"PING · {kode_lbl} ({ip_clean})",
            font=self._get_font(size=10, weight="bold"), text_color=theme.T["ACCENT_TEXT"], anchor="w"
        )
        lbl_title.pack(side="left", padx=(8, 4))

        state_p = {"hover": False, "auto_id": None, "proc": None, "run_gen": 0, "finished": False}

        def _tutup_ping():
            aid = state_p.get("auto_id")
            if aid is not None:
                try:
                    win.after_cancel(aid)
                except Exception:
                    pass
                state_p["auto_id"] = None
            pr = state_p.get("proc")
            if pr is not None and pr.poll() is None:
                try:
                    pr.terminate()
                except Exception:
                    pass
            try:
                if win.winfo_exists():
                    win.destroy()
            except Exception:
                pass
            self._ping_popups = [e for e in getattr(self, "_ping_popups", []) if e.get("win") is not win]

        ctk.CTkButton(
            hdr, text="×", width=22, height=20, corner_radius=4,
            fg_color="transparent", text_color=theme.T["TEXT_SECONDARY"],
            hover_color=theme.T["DANGER"], font=self._get_font(size=12, weight="bold"),
            command=_tutup_ping
        ).pack(side="right", padx=(2, 5), pady=4)

        btn_ulang = ctk.CTkButton(
            hdr, text="↻", width=22, height=20, corner_radius=4,
            fg_color="transparent", text_color=theme.T["TEXT_SECONDARY"],
            hover_color=theme.T["BG_HOVER"], font=self._get_font(size=11, weight="bold")
        )
        btn_ulang.pack(side="right", padx=1, pady=4)

        lbl_badge = ctk.CTkLabel(
            hdr, text="...", fg_color=theme.T["BG_SURFACE"], text_color=theme.T["TEXT_MUTED"],
            corner_radius=4, padx=6, height=18, font=self._get_font(size=9, weight="bold")
        )
        lbl_badge.pack(side="right", padx=(4, 4), pady=5)

        if nama_lbl and nama_lbl.upper() != kode_lbl:
            ctk.CTkLabel(
                shell, text=nama_lbl, font=self._get_font(size=9),
                text_color=theme.T["TEXT_MUTED"], anchor="w", height=14
            ).pack(fill="x", padx=9, pady=(3, 0))

        box_txt_wrap = ctk.CTkFrame(
            shell, fg_color=theme.T["BG_INSET"], corner_radius=6,
            border_width=1, border_color=theme.T["BORDER_SUBTLE"]
        )
        box_txt_wrap.pack(fill="both", expand=True, padx=7, pady=(4, 7))

        txt_out = tk.Text(
            box_txt_wrap, bg=theme.c("BG_INSET"), fg=theme.c("TEXT_SECONDARY"),
            font=("Consolas", 9), wrap="none", bd=0, highlightthickness=0,
            relief="flat", padx=6, pady=4, height=6, cursor="arrow"
        )
        txt_out.pack(fill="both", expand=True, padx=2, pady=2)
        txt_out.tag_configure("ok", foreground=theme.c("SUCCESS_TEXT"))
        txt_out.tag_configure("err", foreground=theme.c("DANGER_TEXT"))
        txt_out.tag_configure("warn", foreground=theme.c("WARNING_TEXT"))
        txt_out.tag_configure("info", foreground=theme.c("TEXT_MUTED"))
        txt_out.configure(state="disabled")

        drag_st = {}
        def _p_down(ev):
            drag_st["dx"] = ev.x_root - win.winfo_rootx()
            drag_st["dy"] = ev.y_root - win.winfo_rooty()
        def _p_move(ev):
            if "dx" in drag_st:
                win.geometry(f"+{ev.x_root - drag_st['dx']}+{max(0, ev.y_root - drag_st['dy'])}")
        for wg_d in (hdr, lbl_title):
            wg_d.bind("<ButtonPress-1>", _p_down, add="+")
            wg_d.bind("<B1-Motion>", _p_move, add="+")

        win.bind("<Escape>", lambda _e: _tutup_ping(), add="+")

        def _jadwalkan_tutup(delay_ms=950):
            aid = state_p.get("auto_id")
            if aid is not None:
                try:
                    win.after_cancel(aid)
                except Exception:
                    pass
            def _cek():
                state_p["auto_id"] = None
                if win.winfo_exists():
                    _tutup_ping()
            state_p["auto_id"] = win.after(delay_ms, _cek)

        def _tambah_baris(teks, tag="info"):
            if not win.winfo_exists() or not txt_out.winfo_exists():
                return
            txt_out.configure(state="normal")
            txt_out.insert("end", teks + "\n", tag)
            txt_out.see("end")
            txt_out.configure(state="disabled")

        def _mulai_ping():
            state_p["run_gen"] += 1
            gen_now = state_p["run_gen"]
            state_p["finished"] = False
            aid = state_p.get("auto_id")
            if aid is not None:
                try:
                    win.after_cancel(aid)
                except Exception:
                    pass
                state_p["auto_id"] = None
            old_pr = state_p.get("proc")
            if old_pr is not None and old_pr.poll() is None:
                try:
                    old_pr.terminate()
                except Exception:
                    pass

            if txt_out.winfo_exists():
                txt_out.configure(state="normal")
                txt_out.delete("1.0", "end")
                txt_out.configure(state="disabled")
            if lbl_badge.winfo_exists():
                lbl_badge.configure(text=f"0/{jml_pkt}", fg_color=theme.T["BG_SURFACE"], text_color=theme.T["TEXT_MUTED"])
            win.lift()

            def _worker_ping():
                import subprocess
                ok_cnt = 0
                rto_cnt = 0
                ms_list = []
                cmd = ["ping", "-n", str(jml_pkt), "-w", "1000", ip_clean] if os.name == "nt" else ["ping", "-c", str(jml_pkt), "-W", "1", ip_clean]
                cflags = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000) if os.name == "nt" else 0
                try:
                    pr = subprocess.Popen(
                        cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                        text=True, encoding="utf-8", errors="replace",
                        bufsize=1, creationflags=cflags
                    )
                    state_p["proc"] = pr
                    for raw_line in iter(pr.stdout.readline, ""):
                        if state_p["run_gen"] != gen_now or not win.winfo_exists():
                            break
                        ln = raw_line.strip()
                        if not ln:
                            continue
                        low = ln.lower()
                        if "reply from" in low or "bytes from" in low:
                            is_unreach = "unreachable" in low or "expired" in low
                            if is_unreach:
                                rto_cnt += 1
                                self.after(0, lambda t=ln: _tambah_baris(t, "err"))
                            else:
                                ok_cnt += 1
                                m_ms = re.search(r"time[=<]\s*(\d+)\s*ms", low)
                                ms_v = int(m_ms.group(1)) if m_ms else 1
                                ms_list.append(ms_v)
                                self.after(0, lambda t=ln: _tambah_baris(t, "ok"))
                                tot_seen = ok_cnt + rto_cnt
                                self.after(0, lambda c=ok_cnt, tot=tot_seen, mv=ms_v: lbl_badge.configure(
                                    text=f"{c}/{tot} · {mv}ms", fg_color=theme.T["SUCCESS_BG"], text_color=theme.T["SUCCESS_TEXT"]
                                ) if lbl_badge.winfo_exists() else None)
                        elif "timed out" in low or "transmit failed" in low or "general failure" in low or "could not find host" in low:
                            rto_cnt += 1
                            self.after(0, lambda t=ln: _tambah_baris(t, "err"))
                            tot_seen = ok_cnt + rto_cnt
                            self.after(0, lambda c=ok_cnt, tot=tot_seen: lbl_badge.configure(
                                text=f"RTO ({c}/{tot})", fg_color=theme.T["DANGER_BG"], text_color=theme.T["DANGER_TEXT"]
                            ) if lbl_badge.winfo_exists() else None)
                        elif "pinging " in low:
                            self.after(0, lambda t=ln: _tambah_baris(t, "info"))
                    pr.wait(timeout=3)
                except Exception as exc_p:
                    self.after(0, lambda e=str(exc_p): _tambah_baris(f"Error ping: {e}", "err"))

                if state_p["run_gen"] != gen_now or not win.winfo_exists():
                    return

                def _selesai_ui():
                    if not win.winfo_exists():
                        return
                    state_p["finished"] = True
                    avg_ms = int(round(sum(ms_list) / len(ms_list))) if ms_list else 0
                    if ok_cnt == jml_pkt:
                        _tambah_baris(f"Selesai: {ok_cnt}/{jml_pkt} OK · Rata-rata {avg_ms}ms", "ok")
                        lbl_badge.configure(text=f"OK · {avg_ms}ms", fg_color=theme.T["SUCCESS_BG"], text_color=theme.T["SUCCESS_TEXT"])
                    elif ok_cnt > 0:
                        _tambah_baris(f"Selesai: {ok_cnt}/{jml_pkt} OK, {rto_cnt} RTO · Avg {avg_ms}ms", "warn")
                        lbl_badge.configure(text=f"{ok_cnt}/{jml_pkt} · {avg_ms}ms", fg_color=theme.T["WARNING_BG"], text_color=theme.T["WARNING_TEXT"])
                    else:
                        _tambah_baris(f"Selesai: 0/{jml_pkt} RTO (100% loss)", "err")
                        lbl_badge.configure(text="RTO 100%", fg_color=theme.T["DANGER_BG"], text_color=theme.T["DANGER_TEXT"])
                    _jadwalkan_tutup(950)

                self.after(0, _selesai_ui)

            threading.Thread(target=_worker_ping, daemon=True).start()

        btn_ulang.configure(command=_mulai_ping)

        try:
            self.update_idletasks()
            sc = self._ambil_skala_widget(self) or 0.8
            pw_phys = max(310, int(370 * sc))
            ph_phys = max(148, int((182 if (nama_lbl and nama_lbl.upper() != kode_lbl) else 166) * sc))
            wx, wy = self.winfo_rootx(), self.winfo_rooty()
            ww, wh = self.winfo_width(), self.winfo_height()
            sw, sh = self.winfo_screenwidth(), self.winfo_screenheight()
            slot_idx = len(self._ping_popups) % 4
            if wx >= (sw - (wx + ww)):
                px = max(6, wx - pw_phys - 8)
            else:
                px = min(max(6, sw - pw_phys - 6), wx + ww + 8)
            py = max(8, min(wy + int(40 * sc) + slot_idx * (ph_phys + 8), max(8, sh - ph_phys - 52)))
            win.geometry(f"{pw_phys}x{ph_phys}+{px}+{py}")
        except Exception:
            win.geometry("350x165+60+60")

        win.deiconify()
        win.lift()
        self._ping_popups.append({"ip": ip_clean, "win": win, "rerun": _mulai_ping})
        _mulai_ping()

    # =========================================================================
    # 🔑 PENGELOLA PASSWORD VNC PER GUDANG (vnc_password.json)
    # =========================================================================
    def buka_kelola_password_vnc(self, parent_win=None):
        """Buka jendela Tambah/Edit/Hapus Password VNC per gudang (vnc_password.json)."""
        self._tutup_semua_popover()
        try:
            import remote_toko

            def _on_pw_changed():
                cb_sync = getattr(self, "_sync_inline_vnc_pw_cb", None)
                if callable(cb_sync):
                    try:
                        cb_sync()
                    except Exception:
                        pass
                self.tampilkan_toast_kecil("vnc_password.json diperbarui", 1800, "success")

            remote_toko.open_vnc_password_manager(parent_win or self, on_changed=_on_pw_changed)
        except Exception as exc:
            self.tampilkan_popup_modern("Password VNC", f"Gagal membuka pengelola Password VNC:\n{exc}", "error")

    # =========================================================================
    # ◧ MODE RINGKAS (LAYOUT 1 A — DOCKED SIDEBAR MODE TANPA HILANG FITUR)
    # =========================================================================
    def _tutup_profil_popover(self):
        pop = getattr(self, "_profil_popover", None)
        if pop is not None:
            try:
                if pop.winfo_exists():
                    pop.destroy()
            except Exception:
                pass
        self._profil_popover = None

    def buka_popover_profil(self):
        """Anchored popover profil user & Logout (mencegah salah klik & clipping nama di Mode Ringkas)."""
        if getattr(self, "_profil_popover", None) is not None and self._profil_popover.winfo_exists():
            self._tutup_profil_popover()
            return
        self._tutup_filter_ai_popover()
        self._tutup_link_health_popover()

        pop = ctk.CTkFrame(
            self, width=220,
            fg_color=theme.T["BG_SURFACE"], corner_radius=10,
            border_width=1, border_color=theme.T["BORDER_ACTIVE"]
        )
        self._profil_popover = pop

        nama_penuh = str(getattr(self, "nama_user", "") or self.kredensial.get("user", "USER")).strip().upper()
        nik_u = str(self.kredensial.get("user", "") or "").strip()

        ctk.CTkLabel(
            pop, text=nama_penuh,
            font=self._get_font(size=11, weight="bold"), text_color=theme.T["TEXT_PRIMARY"],
            anchor="w", justify="left", wraplength=196
        ).pack(fill="x", padx=12, pady=(10, 2))

        if nik_u and nik_u.upper() != nama_penuh:
            ctk.CTkLabel(
                pop, text=f"NIK: {nik_u}",
                font=self._get_font(size=10), text_color=theme.T["TEXT_MUTED"], anchor="w"
            ).pack(fill="x", padx=12, pady=(0, 6))
        else:
            ctk.CTkFrame(pop, height=4, fg_color="transparent").pack(fill="x")

        ctk.CTkFrame(pop, height=1, fg_color=theme.T["BORDER_SUBTLE"]).pack(fill="x", padx=10, pady=(2, 6))
        ctk.CTkLabel(
            pop, text="Gunakan menu ☰ → Logout untuk keluar sesi.",
            font=self._get_font(size=9), text_color=theme.T["TEXT_MUTED"],
            anchor="w", justify="left", wraplength=196
        ).pack(fill="x", padx=12, pady=(0, 10))

        try:
            self.update_idletasks()
            sc = self._ambil_skala_widget(self) or 0.8
            win_w_log = self.winfo_width() / sc
            anchor_w = getattr(self, "btn_compact_profil", None)
            if anchor_w is not None and anchor_w.winfo_exists() and anchor_w.winfo_ismapped():
                ry = (anchor_w.winfo_rooty() + anchor_w.winfo_height() - self.winfo_rooty()) / sc + 4
            else:
                ry = 66
            px = max(8, win_w_log - 228)
            pop.place(x=px, y=max(36, ry))
            pop.tkraise()
        except Exception:
            pop.place(relx=1.0, x=-10, y=66, anchor="ne")
            pop.tkraise()

    def _tutup_semua_popover(self):
        self._bersihkan_semua_fly_canvas()
        self._tutup_profil_popover()
        self._tutup_filter_ai_popover()
        self._tutup_link_health_popover()
        self._tutup_floating_smart_assistant()
        self._tutup_floating_db_window()

    def _sinkronkan_tombol_pin_compact(self):
        btn_p = getattr(self, "btn_compact_pin", None)
        if btn_p is None or not btn_p.winfo_exists():
            return
        if getattr(self, "compact_always_on_top", False):
            btn_p.configure(
                text="Pin •",
                fg_color=theme.T["ACCENT_BG"],
                text_color=theme.T["ACCENT_TEXT"],
                border_color=theme.T["ACCENT_BORDER"]
            )
        else:
            btn_p.configure(
                text="Pin",
                fg_color=theme.T["BG_ELEVATED"],
                text_color=theme.T["TEXT_SECONDARY"],
                border_color=theme.T["BORDER_DEFAULT"]
            )

    def toggle_compact_always_on_top(self):
        self.compact_always_on_top = not bool(getattr(self, "compact_always_on_top", False))
        try:
            self.attributes("-topmost", self.compact_always_on_top)
        except Exception:
            pass
        self._sinkronkan_tombol_pin_compact()
        self.tampilkan_toast_kecil(
            "Always on Top aktif" if self.compact_always_on_top else "Always on Top dimatikan",
            1500, "info"
        )

    def _sinkronkan_label_tab_compact(self, tab_key, text, pulse=False, pulse_step=0, accent_tok=None):
        btns = getattr(self, "compact_tab_btns", None)
        if not isinstance(btns, dict):
            return
        btn = btns.get(tab_key)
        if btn is None or not btn.winfo_exists():
            return
        kw = {"text": text}
        is_active = (getattr(self, "compact_tab_aktif", "open") == tab_key) and (not getattr(self, "compact_sheet_aktif", None))
        if pulse and accent_tok and (not is_active):
            kw["text_color"] = theme.T[accent_tok] if (int(pulse_step) % 2 == 0) else theme.T["TEXT_PRIMARY"]
        elif is_active:
            active_txt_map = {
                "open": theme.T["ACCENT_TEXT"],
                "inprog": theme.T["WARNING_TEXT"],
                "relasi": theme.T["SUCCESS_TEXT"],
                "reopen": theme.T["DANGER_TEXT"],
            }
            kw["text_color"] = active_txt_map.get(tab_key, theme.T["ACCENT_TEXT"])
        else:
            kw["text_color"] = theme.T["TEXT_MUTED"]
        btn.configure(**kw)

    def _sinkronkan_gaya_tab_compact(self):
        btns = getattr(self, "compact_tab_btns", None)
        lines_m = getattr(self, "compact_tab_lines", None)
        if not isinstance(btns, dict) or not isinstance(lines_m, dict):
            return
        aktif = getattr(self, "compact_tab_aktif", "open")
        sheet = getattr(self, "compact_sheet_aktif", None)
        accent_map = {
            "open": (theme.T["ACCENT"], theme.T["ACCENT_TEXT"]),
            "inprog": (theme.T["WARNING"], theme.T["WARNING_TEXT"]),
            "relasi": (theme.T["SUCCESS"], theme.T["SUCCESS_TEXT"]),
            "reopen": (theme.T["DANGER"], theme.T["DANGER_TEXT"]),
        }
        for k, b in btns.items():
            if not b.winfo_exists():
                continue
            ln = lines_m.get(k)
            line_col, txt_col = accent_map.get(k, (theme.T["ACCENT"], theme.T["ACCENT_TEXT"]))
            if k == aktif and not sheet:
                b.configure(fg_color=theme.T["BG_ELEVATED"], text_color=txt_col)
                if ln is not None and ln.winfo_exists():
                    ln.configure(fg_color=line_col)
            else:
                b.configure(fg_color="transparent", text_color=theme.T["TEXT_MUTED"])
                if ln is not None and ln.winfo_exists():
                    ln.configure(fg_color="transparent")

        # Highlight tombol dock PND / HIS / LMP saat sheet aktif atau saat ada antrian (> 0)
        jml_pnd = len(getattr(self, "antrian_pending", {}))
        jml_his = len(getattr(self, "log_kirim_aktif", {}))
        jml_lmp = len(getattr(self, "lampiran_history", [])) + len(getattr(self, "_dl_active_tasks", {}) or {})
        dock_specs = [
            ("pending", getattr(self, "btn_dock_pnd", None), jml_pnd, theme.T["SUCCESS_BG"], theme.T["SUCCESS_TEXT"], theme.T["SUCCESS_BORDER"]),
            ("log", getattr(self, "btn_dock_log", None), jml_his, theme.T["ACCENT_BG"], theme.T["ACCENT_TEXT"], theme.T["ACCENT_BORDER"]),
            ("lampiran", getattr(self, "btn_dock_lmp", None), jml_lmp, theme.T["INFO_BG"], theme.T["INFO_TEXT"], theme.T["INFO_BORDER"]),
        ]
        for dk, db, cnt_d, bg_hi, tc_hi, brd_hi in dock_specs:
            if db is None or not db.winfo_exists():
                continue
            if sheet == dk:
                db.configure(
                    fg_color=theme.T["ACCENT_BG"],
                    text_color=theme.T["ACCENT_TEXT"],
                    border_color=theme.T["ACCENT_BORDER"]
                )
            elif cnt_d > 0:
                db.configure(
                    fg_color=bg_hi,
                    text_color=tc_hi,
                    border_color=brd_hi
                )
            else:
                db.configure(
                    fg_color=theme.T["BG_ELEVATED"],
                    text_color=theme.T["TEXT_SECONDARY"],
                    border_color=theme.T["BORDER_SUBTLE"]
                )

    def _terapkan_tab_compact_aktif(self):
        """Tampilkan HANYA 1 kolom aktif (Open / Inprog / Resolved / Reopen) dalam Mode Ringkas tanpa membuat ulang widget."""
        if not getattr(self, "compact_mode", False):
            return
        if not hasattr(self, "col_open"):
            return
        for col_w in (self.col_open, self.col_inprog, self.col_lain):
            if col_w is not None and col_w.winfo_exists() and col_w.winfo_manager():
                col_w.pack_forget()
        if hasattr(self, "box_relasi") and self.box_relasi.winfo_exists():
            self.box_relasi.pack_forget()
        if hasattr(self, "box_reopen") and self.box_reopen.winfo_exists():
            self.box_reopen.pack_forget()

        tab = getattr(self, "compact_tab_aktif", "open")
        if tab == "open":
            self.col_open.pack(fill="both", expand=True, padx=2, pady=(0, 2))
        elif tab == "inprog":
            self.col_inprog.pack(fill="both", expand=True, padx=2, pady=(0, 2))
        elif tab == "relasi":
            self.col_lain.pack(fill="both", expand=True, padx=2, pady=(0, 2))
            self.box_relasi.pack(fill="both", expand=True, pady=0)
            if getattr(self, "_resolved_view_mode", "auto") == "auto":
                self._render_panel_resolved_auto(force=True)
                if hasattr(self, "_resolved_wakeup_event") and self._resolved_wakeup_event is not None:
                    self._resolved_wakeup_event.set()
        elif tab == "reopen":
            self.col_lain.pack(fill="both", expand=True, padx=2, pady=(0, 2))
            self.box_reopen.pack(fill="both", expand=True, pady=0)
            self._force_reopen_check = True
            if hasattr(self, "_radar_wakeup_event") and self._radar_wakeup_event is not None:
                self._radar_wakeup_event.set()

        self._sinkronkan_gaya_tab_compact()

    def pilih_tab_compact(self, tab_name):
        """Pindah tab utama di Mode Ringkas (Open / Inprog / Resolved / Reopen)."""
        self._bersihkan_semua_fly_canvas()
        self._tutup_floating_smart_assistant()
        self.compact_tab_aktif = tab_name
        if getattr(self, "compact_sheet_aktif", None):
            self.tutup_sheet_kanan_compact()
        self._terapkan_tab_compact_aktif()

    def toggle_sheet_kanan_compact(self, tab_name):
        """Buka/tutup panel PND / LOG / LMP secara inline penuh di Mode Ringkas."""
        if not getattr(self, "compact_mode", False):
            self.switch_tab_kanan(tab_name)
            return
        if getattr(self, "compact_sheet_aktif", None) == tab_name:
            self.tutup_sheet_kanan_compact()
            return

        self._tutup_semua_popover()
        self.compact_sheet_aktif = tab_name
        lbl_map = {"pending": "PENDING", "log": "HISTORY", "history": "HISTORY", "lampiran": "LAMPIRAN"}
        if hasattr(self, "lbl_compact_sheet_title") and self.lbl_compact_sheet_title.winfo_exists():
            self.lbl_compact_sheet_title.configure(text=lbl_map.get(tab_name, tab_name.upper()))

        if hasattr(self, "frame_tengah") and self.frame_tengah.winfo_exists() and self.frame_tengah.winfo_manager():
            self.frame_tengah.pack_forget()

        if hasattr(self, "frame_kanan") and self.frame_kanan.winfo_exists():
            # Sembunyikan blok SMART ASSISTANT & tombol duplikat agar panel PND / HIS / LMP tampil penuh dari atas
            for attr_h in ("lbl_sa_title", "saran_shell", "sep_sa_kanan", "frame_btn_alat_kanan", "frame_btn_co_reg"):
                w_h = getattr(self, attr_h, None)
                if w_h is not None and w_h.winfo_exists() and w_h.winfo_manager():
                    w_h.pack_forget()
            if hasattr(self, "frame_compact_sheet_bar") and self.frame_compact_sheet_bar.winfo_exists():
                if not self.frame_compact_sheet_bar.winfo_manager():
                    self.frame_compact_sheet_bar.pack(fill="x", padx=10, pady=(10, 6), before=self.frame_tab_kanan)
            self.frame_kanan.pack_propagate(True)
            self.frame_kanan.pack(fill="both", expand=True)

        self.switch_tab_kanan(tab_name)
        self._sinkronkan_gaya_tab_compact()

    def tutup_sheet_kanan_compact(self):
        """Tutup panel PND/LOG/LMP inline di Mode Ringkas dan kembali ke daftar tiket."""
        self.compact_sheet_aktif = None
        if not getattr(self, "compact_mode", False):
            return
        if hasattr(self, "frame_kanan") and self.frame_kanan.winfo_exists() and self.frame_kanan.winfo_manager():
            self.frame_kanan.pack_forget()
        if hasattr(self, "frame_tengah") and self.frame_tengah.winfo_exists() and not self.frame_tengah.winfo_manager():
            self.frame_tengah.pack(side="left", fill="both", expand=True, padx=6, pady=(6, 4))
        self._sinkronkan_gaya_tab_compact()

    def _atur_layout_remote_bar(self, is_compact):
        """Atur bar Remote Toko menjadi 2 baris rapi di Mode Ringkas dan 1 baris di Mode Penuh."""
        r_main = getattr(self, "row_remote_main", None)
        r_act = getattr(self, "row_remote_actions", None)
        if r_main is None or r_act is None or (not r_main.winfo_exists()) or (not r_act.winfo_exists()):
            return
        r_main.pack_forget()
        r_act.pack_forget()
        if is_compact:
            r_main.pack(side="top", fill="x", pady=(0, 4))
            r_act.pack(side="top", fill="x")
            if hasattr(self, "cb_inline_ip") and self.cb_inline_ip.winfo_exists():
                self.cb_inline_ip.pack_configure(fill="x", expand=True)
        else:
            r_main.pack(side="left", fill="x")
            r_act.pack(side="left", padx=(4, 0))
            if hasattr(self, "cb_inline_ip") and self.cb_inline_ip.winfo_exists():
                self.cb_inline_ip.pack_configure(fill="none", expand=False)

    def set_mode_ringkas(self, aktif=True):
        """Ganti mulus antara Mode Penuh (Multi-Kolom) dan Mode Ringkas (Layout 1 A - Docked Sidebar)."""
        target = bool(aktif)
        if target == bool(getattr(self, "compact_mode", False)):
            return

        self._bersihkan_semua_fly_canvas()
        self._tutup_semua_popover()
        if getattr(self, "menu_terbuka", False):
            self._animasi_tutup_menu()

        self.compact_mode = target
        self.compact_sheet_aktif = None

        if target:
            # Simpan geometry & state jendela Mode Penuh agar bisa kembali persis seperti semula
            try:
                self._full_window_state = self.state()
                if self._full_window_state == "normal":
                    self._full_window_geometry = self.geometry()
                elif not self._full_window_geometry:
                    self._full_window_geometry = "1600x900"
                if self._full_window_state == "zoomed":
                    self.state("normal")
            except Exception:
                self._full_window_geometry = self._full_window_geometry or "1600x900"

            # Tukar header Penuh -> Header Ringkas
            if hasattr(self, "frame_header_full") and self.frame_header_full.winfo_manager():
                self.frame_header_full.pack_forget()
            if hasattr(self, "frame_header_compact") and not self.frame_header_compact.winfo_manager():
                self.frame_header_compact.pack(side="top", fill="x", before=self.frame_header_sep)

            # Tampilkan Dock Bawah Mode Ringkas (pack before=frame_body agar selalu terkunci 40px di bawah!)
            self._sembunyikan_bar_running_notif()
            if hasattr(self, "frame_compact_dock") and not self.frame_compact_dock.winfo_manager():
                self.frame_compact_dock.pack(side="bottom", fill="x", before=self.frame_body)
                self.frame_compact_dock_sep.pack(side="bottom", fill="x", before=self.frame_body)

            # Sembunyikan sidebar kanan (bisa dipanggil lewat Dock Bawah PND/LOG/LMP)
            if hasattr(self, "frame_kanan") and self.frame_kanan.winfo_manager():
                self.frame_kanan.pack_forget()

            # Rapikan padding tengah & tampilkan 4-Tab Bar di atas frame_cols
            if hasattr(self, "frame_tengah"):
                self.frame_tengah.pack_forget()
                self.frame_tengah.pack(side="left", fill="both", expand=True, padx=6, pady=(6, 4))
            if hasattr(self, "frame_quick_ai_bar"):
                self.frame_quick_ai_bar.pack_configure(padx=2, pady=(0, 6))
            if hasattr(self, "btn_quick_ai_maximize") and self.btn_quick_ai_maximize.winfo_manager():
                self.btn_quick_ai_maximize.pack_forget()
            if hasattr(self, "frame_compact_tabs") and not self.frame_compact_tabs.winfo_manager():
                self.frame_compact_tabs.pack(fill="x", padx=2, pady=(0, 6), before=self.frame_cols)
            if hasattr(self, "panel_menu") and self.panel_menu.winfo_exists():
                self.panel_menu.place_configure(y=65)

            self._atur_layout_remote_bar(True)
            self._terapkan_tab_compact_aktif()
            self._sinkronkan_tombol_pin_compact()
            self._sinkronkan_badge_link_health()

            if hasattr(self, "_panel_quick_ai_terbuka") and self._panel_quick_ai_terbuka():
                self._quick_ai_render_sig = None
                self.after(30, lambda: self._refresh_quick_ai_search(force=True))

            # Resize & auto-snap rapi ke sisi kanan area kerja layar (tepat di atas taskbar agar dock bawah utuh)
            try:
                win_sc = float(self._get_window_scaling()) if hasattr(self, "_get_window_scaling") else (self._ambil_skala_widget(self) or 0.8)
                if win_sc <= 0:
                    win_sc = 0.8
                wa_l, wa_t, wa_r, wa_b = self._dapatkan_work_area()
                wa_h = max(440, (wa_b - wa_t) - 6)
                w_log = 490
                h_log = max(480, int(wa_h / win_sc))
                w_phys = int(round(w_log * win_sc))
                x_pos = max(wa_l, wa_r - w_phys - 4)
                y_pos = max(0, wa_t)
                self.minsize(380, 460)
                self.geometry(f"{w_log}x{h_log}+{x_pos}+{y_pos}")
            except Exception:
                self.minsize(380, 460)
                self.geometry("490x820")
            self.after(30, self._angkat_resize_grips)
            self.after(80, self._perbarui_info_hwnd_single_instance)
            if self.is_mode_notepad_aktif():
                self._mulai_pantau_mode_notepad()
        else:
            self._henti_pantau_mode_notepad()
            # Matikan Always on Top saat kembali ke Mode Penuh
            if getattr(self, "compact_always_on_top", False):
                self.compact_always_on_top = False
                try:
                    self.attributes("-topmost", False)
                except Exception:
                    pass

            # Tukar Header Ringkas -> Header Penuh
            if hasattr(self, "frame_header_compact") and self.frame_header_compact.winfo_manager():
                self.frame_header_compact.pack_forget()
            if hasattr(self, "frame_header_full") and not self.frame_header_full.winfo_manager():
                self.frame_header_full.pack(side="top", fill="x", before=self.frame_header_sep)

            # Sembunyikan Dock Bawah & 4-Tab Bar Mode Ringkas
            self._sembunyikan_bar_running_notif()
            if hasattr(self, "frame_compact_dock_sep") and self.frame_compact_dock_sep.winfo_manager():
                self.frame_compact_dock_sep.pack_forget()
            if hasattr(self, "frame_compact_dock") and self.frame_compact_dock.winfo_manager():
                self.frame_compact_dock.pack_forget()
            if hasattr(self, "frame_compact_tabs") and self.frame_compact_tabs.winfo_manager():
                self.frame_compact_tabs.pack_forget()

            # Kembalikan sidebar kanan Mode Penuh secara utuh
            if hasattr(self, "frame_compact_sheet_bar") and self.frame_compact_sheet_bar.winfo_manager():
                self.frame_compact_sheet_bar.pack_forget()
            if hasattr(self, "frame_kanan"):
                self.frame_kanan.pack_forget()
                self.frame_kanan.configure(width=280)
                self.frame_kanan.pack_propagate(False)
                if hasattr(self, "lbl_sa_title") and not self.lbl_sa_title.winfo_manager():
                    self.lbl_sa_title.pack(anchor="w", padx=12, pady=(12, 4), before=self.frame_tab_kanan)
                if hasattr(self, "saran_shell") and not self.saran_shell.winfo_manager():
                    self.saran_shell.pack(fill="x", padx=10, pady=(0, 8), before=self.frame_tab_kanan)
                if hasattr(self, "sep_sa_kanan") and not self.sep_sa_kanan.winfo_manager():
                    self.sep_sa_kanan.pack(fill="x", padx=10, pady=(2, 8), before=self.frame_tab_kanan)
                if hasattr(self, "frame_btn_alat_kanan") and not self.frame_btn_alat_kanan.winfo_manager():
                    self.frame_btn_alat_kanan.pack(fill="x", padx=10, pady=(0, 6), before=self.frame_tab_kanan)
                if hasattr(self, "frame_btn_co_reg") and not self.frame_btn_co_reg.winfo_manager():
                    self.frame_btn_co_reg.pack(fill="x", padx=10, pady=(0, 8), before=self.frame_tab_kanan)
                self.frame_kanan.pack(side="right", fill="y")

            # Kembalikan area tengah & kolom berdampingan (OPEN | INPROGRESS | [RELASI/REOPEN])
            if hasattr(self, "frame_tengah"):
                self.frame_tengah.pack_forget()
                self.frame_tengah.pack(side="left", fill="both", expand=True, padx=15, pady=(8, 12))
            if hasattr(self, "frame_quick_ai_bar"):
                self.frame_quick_ai_bar.pack_configure(padx=5, pady=(2, 8))
            if hasattr(self, "btn_quick_ai_maximize") and not self.btn_quick_ai_maximize.winfo_manager():
                self.btn_quick_ai_maximize.pack(side="right", padx=(4, 8), pady=6, before=self.btn_quick_ai_filter_gear)
            if hasattr(self, "panel_menu") and self.panel_menu.winfo_exists():
                self.panel_menu.place_configure(y=65)

            self._atur_layout_remote_bar(False)

            for col_w in (self.col_open, self.col_inprog, self.col_lain):
                if col_w is not None and col_w.winfo_exists() and col_w.winfo_manager():
                    col_w.pack_forget()
            self.col_open.pack(side="left", fill="both", expand=True, padx=5)
            self.col_inprog.pack(side="left", fill="both", expand=True, padx=5)
            self._sinkronkan_panel_relasi_reopen()

            if hasattr(self, "_panel_quick_ai_terbuka") and self._panel_quick_ai_terbuka():
                self._quick_ai_render_sig = None
                self.after(30, lambda: self._refresh_quick_ai_search(force=True))

            # Kembalikan ukuran & state jendela Mode Penuh
            try:
                self.minsize(1100, 700)
                if self._full_window_geometry:
                    self.geometry(self._full_window_geometry)
                if self._full_window_state == "zoomed":
                    self.state("zoomed")
            except Exception:
                self.geometry("1600x900")
            self.after(30, self._angkat_resize_grips)

    def toggle_mode_ringkas(self):
        self.set_mode_ringkas(not bool(getattr(self, "compact_mode", False)))

    def buat_antarmuka(self):
        self.notif_aktif = bool(self.config_data.get("notif_popup_aktif", True))
        self.var_notif_popup = ctk.BooleanVar(value=self.notif_aktif)

        display_user = self.nama_user if self.nama_user else self.kredensial.get("user", "USER")
        display_short = display_user.upper()
        if len(display_short) > 18:
            display_short = display_short[:17].rstrip() + "…"
        ico_tema_awal = "☀" if theme.get_mode() == "dark" else "☾"

        # =====================================================================
        # HEADER MODE PENUH (FRAMELESS 2 BARIS: DRAG + [—][◧][×] | [☰][⚙] ... [☀] NAMA/LOGOUT)
        # =====================================================================
        frame_header = ctk.CTkFrame(self, height=64, fg_color=theme.T["BG_SURFACE"], corner_radius=0)
        frame_header.pack(side="top", fill="x")
        frame_header.pack_propagate(False)
        self.frame_header_full = frame_header

        f_row1 = ctk.CTkFrame(frame_header, height=24, fg_color=theme.T["BG_INSET"], corner_radius=0)
        f_row1.pack(side="top", fill="x")
        f_row1.pack_propagate(False)
        self._ikat_drag_window(f_row1)

        self.btn_sys_status_full = ctk.CTkButton(
            f_row1, text="● Sistem Normal", width=110, height=20, anchor="w",
            fg_color="transparent", hover_color=theme.T["BG_ELEVATED"],
            text_color=theme.T["SUCCESS_TEXT"], font=self._get_font(size=10, weight="bold"),
            command=lambda: self.buka_panel_history_langsung()
        )
        self.btn_sys_status_full.pack(side="left", padx=(8, 4), pady=2)

        f_drag_lbl = ctk.CTkLabel(
            f_row1, text="Dashboard Komplain Online",
            font=self._get_font(size=10), text_color=theme.T["TEXT_MUTED"]
        )
        f_drag_lbl.pack(side="left", padx=6)
        self._ikat_drag_window(f_drag_lbl)

        # Urutan kanan atas: [—] [◧] [×] (pack side="right" dari kanan ke kiri)
        ctk.CTkButton(
            f_row1, text="×", width=28, height=20, corner_radius=4,
            fg_color="transparent", text_color=theme.T["TEXT_SECONDARY"],
            hover_color=theme.T["DANGER"], font=self._get_font(size=13, weight="bold"),
            command=self._konfirmasi_keluar_aplikasi
        ).pack(side="right", padx=(2, 6), pady=2)

        self.btn_mode_ringkas = ctk.CTkButton(
            f_row1, text="◧", width=28, height=20, corner_radius=4,
            fg_color="transparent", text_color=theme.T["TEXT_SECONDARY"],
            hover_color=theme.T["BG_HOVER"], font=self._get_font(size=12, weight="bold"),
            command=lambda: self.set_mode_ringkas(True)
        )
        self.btn_mode_ringkas.pack(side="right", padx=2, pady=2)

        ctk.CTkButton(
            f_row1, text="—", width=28, height=20, corner_radius=4,
            fg_color="transparent", text_color=theme.T["TEXT_SECONDARY"],
            hover_color=theme.T["BG_HOVER"], font=self._get_font(size=11, weight="bold"),
            command=self.minimize_aplikasi
        ).pack(side="right", padx=2, pady=2)

        f_row2 = ctk.CTkFrame(frame_header, height=40, fg_color="transparent", corner_radius=0)
        f_row2.pack(side="top", fill="x")
        f_row2.pack_propagate(False)

        frame_kiri_header = ctk.CTkFrame(f_row2, fg_color="transparent")
        frame_kiri_header.pack(side="left", padx=(10, 6), fill="y")

        self.btn_menu = ctk.CTkButton(
            frame_kiri_header, text="☰ Menu", width=76, height=28,
            font=self._get_font(size=12, weight="bold"),
            fg_color=theme.T["BG_ELEVATED"], text_color=theme.T["TEXT_PRIMARY"],
            hover_color=theme.T["BG_HOVER"], border_width=1, border_color=theme.T["BORDER_DEFAULT"],
            command=self.toggle_menu_samping
        )
        self.btn_menu.pack(side="left", pady=6, padx=(0, 6))

        ctk.CTkButton(
            frame_kiri_header, text="⚙ Pengaturan", width=102, height=28,
            font=self._get_font(size=11, weight="bold"),
            fg_color="transparent", text_color=theme.T["TEXT_SECONDARY"],
            border_width=1, border_color=theme.T["BORDER_DEFAULT"], hover_color=theme.T["BG_ELEVATED"],
            command=self.buka_pengaturan
        ).pack(side="left", pady=6, padx=(0, 6))

        self.btn_badge_mode_rage = ctk.CTkButton(
            frame_kiri_header, text="1 Req/IP", width=96, height=26,
            font=self._get_font(size=10, weight="bold"),
            fg_color=theme.T["WARNING_BG"], text_color=theme.T["WARNING_TEXT"], hover_color=theme.T["BG_HOVER"],
            border_width=1, border_color=theme.T["WARNING_BORDER"],
            command=self.buka_pengaturan
        )
        self.frame_tabs_container = ctk.CTkFrame(frame_kiri_header, fg_color="transparent")

        frame_kanan_header = ctk.CTkFrame(f_row2, fg_color="transparent")
        frame_kanan_header.pack(side="right", padx=(6, 10), fill="y")

        # Identitas user rapi 1 baris di pojok kanan (Logout tersedia di menu kiri ☰ di bawah Synkronisasi)
        ctk.CTkLabel(
            frame_kanan_header, text=display_short, height=28,
            fg_color=theme.T["BG_ELEVATED"], corner_radius=6, padx=10,
            text_color=theme.T["TEXT_PRIMARY"], font=self._get_font(size=10, weight="bold"), anchor="center"
        ).pack(side="right", padx=(6, 0), pady=6)

        self.btn_toggle_tema = ctk.CTkButton(
            frame_kanan_header, text=ico_tema_awal, width=32, height=28,
            font=self._get_font(size=14, weight="bold"),
            fg_color=theme.T["BG_ELEVATED"], text_color=theme.T["WARNING_TEXT"],
            hover_color=theme.T["BG_HOVER"], border_width=1, border_color=theme.T["BORDER_DEFAULT"],
            command=self.toggle_tema_ui
        )
        self.btn_toggle_tema.pack(side="right", pady=6, padx=(4, 2))

        # =====================================================================
        # HEADER MODE RINGKAS (FRAMELESS 2 BARIS: DRAG + [—][⤢][×] | [☰][⚙] ... [Pin][☀] NAMA/LOGOUT)
        # =====================================================================
        self.frame_header_compact = ctk.CTkFrame(self, height=64, fg_color=theme.T["BG_SURFACE"], corner_radius=0)
        self.frame_header_compact.pack_propagate(False)

        c_row1 = ctk.CTkFrame(self.frame_header_compact, height=24, fg_color=theme.T["BG_INSET"], corner_radius=0)
        c_row1.pack(side="top", fill="x")
        c_row1.pack_propagate(False)
        self._ikat_drag_window(c_row1)

        self.btn_sys_status_compact = ctk.CTkButton(
            c_row1, text="● Sistem Normal", width=110, height=20, anchor="w",
            fg_color="transparent", hover_color=theme.T["BG_ELEVATED"],
            text_color=theme.T["SUCCESS_TEXT"], font=self._get_font(size=10, weight="bold"),
            command=lambda: self.buka_panel_history_langsung()
        )
        self.btn_sys_status_compact.pack(side="left", padx=(6, 4), pady=2)

        # Urutan kanan atas: [—] [⤢] [×] (margin aman 8px agar tidak terpotong tepi layar/resize grip)
        ctk.CTkButton(
            c_row1, text="×", width=26, height=20, corner_radius=4,
            fg_color="transparent", text_color=theme.T["TEXT_PRIMARY"],
            hover_color=theme.T["DANGER"], font=self._get_font(size=13, weight="bold"),
            command=self._konfirmasi_keluar_aplikasi
        ).pack(side="right", padx=(2, 8), pady=2)

        self.btn_compact_expand = ctk.CTkButton(
            c_row1, text="⤢", width=26, height=20, corner_radius=4,
            fg_color="transparent", text_color=theme.T["TEXT_PRIMARY"],
            hover_color=theme.T["BG_HOVER"], font=self._get_font(size=12, weight="bold"),
            command=lambda: self.set_mode_ringkas(False)
        )
        self.btn_compact_expand.pack(side="right", padx=2, pady=2)

        ctk.CTkButton(
            c_row1, text="—", width=26, height=20, corner_radius=4,
            fg_color="transparent", text_color=theme.T["TEXT_PRIMARY"],
            hover_color=theme.T["BG_HOVER"], font=self._get_font(size=11, weight="bold"),
            command=self.minimize_aplikasi
        ).pack(side="right", padx=2, pady=2)

        c_row2 = ctk.CTkFrame(self.frame_header_compact, height=40, fg_color="transparent", corner_radius=0)
        c_row2.pack(side="top", fill="x")
        c_row2.pack_propagate(False)

        c_hdr_left = ctk.CTkFrame(c_row2, fg_color="transparent")
        c_hdr_left.pack(side="left", padx=(8, 4), fill="y")

        self.btn_compact_menu = ctk.CTkButton(
            c_hdr_left, text="☰", width=32, height=28,
            font=self._get_font(size=13, weight="bold"),
            fg_color=theme.T["BG_ELEVATED"], text_color=theme.T["TEXT_PRIMARY"],
            hover_color=theme.T["BG_HOVER"], border_width=1, border_color=theme.T["BORDER_DEFAULT"],
            command=self.toggle_menu_samping
        )
        self.btn_compact_menu.pack(side="left", pady=6, padx=(0, 4))

        ctk.CTkButton(
            c_hdr_left, text="⚙", width=32, height=28,
            font=self._get_font(size=13, weight="bold"),
            fg_color="transparent", text_color=theme.T["TEXT_SECONDARY"],
            hover_color=theme.T["BG_ELEVATED"], border_width=1, border_color=theme.T["BORDER_DEFAULT"],
            command=self.buka_pengaturan
        ).pack(side="left", pady=6)

        c_hdr_right = ctk.CTkFrame(c_row2, fg_color="transparent")
        c_hdr_right.pack(side="right", padx=(4, 8), fill="y")

        first_name_cmp = (display_user.strip().split()[0].upper() if display_user.strip() else "USER")[:11]
        self.btn_compact_profil = ctk.CTkButton(
            c_hdr_right, text=f"{first_name_cmp} ▾", width=86, height=28, corner_radius=6,
            font=self._get_font(size=10, weight="bold"),
            fg_color=theme.T["BG_ELEVATED"], text_color=theme.T["TEXT_PRIMARY"],
            border_width=1, border_color=theme.T["BORDER_DEFAULT"],
            hover_color=theme.T["BG_HOVER"],
            command=self.buka_popover_profil
        )
        self.btn_compact_profil.pack(side="right", pady=6, padx=(4, 0))

        self.btn_compact_tema = ctk.CTkButton(
            c_hdr_right, text=ico_tema_awal, width=30, height=28,
            font=self._get_font(size=13, weight="bold"),
            fg_color=theme.T["BG_ELEVATED"], text_color=theme.T["WARNING_TEXT"],
            hover_color=theme.T["BG_HOVER"], border_width=1, border_color=theme.T["BORDER_DEFAULT"],
            command=self.toggle_tema_ui
        )
        self.btn_compact_tema.pack(side="right", pady=6, padx=(4, 0))

        self.btn_compact_pin = ctk.CTkButton(
            c_hdr_right, text="Pin", width=36, height=28,
            font=self._get_font(size=10, weight="bold"),
            fg_color=theme.T["BG_ELEVATED"], text_color=theme.T["TEXT_SECONDARY"],
            hover_color=theme.T["BG_HOVER"], border_width=1, border_color=theme.T["BORDER_DEFAULT"],
            command=self.toggle_compact_always_on_top
        )
        self.btn_compact_pin.pack(side="right", pady=6)

        self.frame_header_sep = ctk.CTkFrame(self, height=1, fg_color=theme.T["BORDER_SUBTLE"], corner_radius=0)
        self.frame_header_sep.pack(side="top", fill="x")

        self.bind("<Control-r>", self.reload_aplikasi_penuh)
        self.bind("<Control-R>", self.reload_aplikasi_penuh)
        self.bind("<F5>", self.reload_aplikasi_penuh)
        self.bind("<Control-f>", self._fokus_pencarian_smart_ai)
        self.bind("<Control-F>", self._fokus_pencarian_smart_ai)
        self.bind("<Control-l>", self._fokus_remote_toko_shortcut)
        self.bind("<Control-L>", self._fokus_remote_toko_shortcut)
        self.bind("<Control-Shift-M>", lambda _e: self.toggle_mode_ringkas())
        self.bind("<Control-Shift-m>", lambda _e: self.toggle_mode_ringkas())

        self._sinkronkan_badge_mode_rage()
        self._sinkronkan_badge_link_health()

        # === BAR NOTIFIKASI BERJALAN (KIRI -> KANAN, TEPAT DI ATAS + BUAT CO / WEB REG3) ===
        self.frame_running_notif = ctk.CTkFrame(self, height=24, fg_color=theme.T["BG_SURFACE"], corner_radius=0)
        self.frame_running_notif.pack_propagate(False)
        self._running_notif_canvas = tk.Canvas(
            self.frame_running_notif, height=24, bg=theme.c("BG_SURFACE"),
            bd=0, highlightthickness=0, cursor="hand2"
        )
        self._running_notif_canvas.pack(fill="both", expand=True)
        self._running_notif_canvas.bind("<Button-1>", self._lewati_running_notif_aktif)

        # === DOCK BAWAH MODE RINGKAS (LAYOUT 1 A — TERSEMBUNYI DI MODE PENUH) ===
        self.frame_compact_dock_sep = ctk.CTkFrame(self, height=1, fg_color=theme.T["BORDER_SUBTLE"], corner_radius=0)
        self.frame_compact_dock = ctk.CTkFrame(self, height=40, fg_color=theme.T["BG_SURFACE"], corner_radius=0)
        self.frame_compact_dock.pack_propagate(False)

        dock_left = ctk.CTkFrame(self.frame_compact_dock, fg_color="transparent")
        dock_left.pack(side="left", padx=(8, 4), fill="y")

        ctk.CTkButton(
            dock_left, text="+ Buat CO", width=74, height=26,
            font=self._get_font(size=10, weight="bold"),
            fg_color=theme.T["SUCCESS_BG"], text_color=theme.T["SUCCESS_TEXT"],
            hover_color=theme.T["BG_HOVER"], border_width=1, border_color=theme.T["SUCCESS_BORDER"],
            command=self.buka_buat_co_baru
        ).pack(side="left", pady=7, padx=(0, 4))

        ctk.CTkButton(
            dock_left, text="Web REG3", width=70, height=26,
            font=self._get_font(size=10, weight="bold"),
            fg_color=theme.T["INFO_BG"], text_color=theme.T["INFO_TEXT"],
            hover_color=theme.T["BG_HOVER"], border_width=1, border_color=theme.T["INFO_BORDER"],
            command=lambda: self.buka_input_web_reg()
        ).pack(side="left", pady=7, padx=(0, 6))

        ctk.CTkFrame(dock_left, width=1, height=20, fg_color=theme.T["BORDER_DEFAULT"]).pack(side="left", pady=10)

        dock_right = ctk.CTkFrame(self.frame_compact_dock, fg_color="transparent")
        dock_right.pack(side="right", padx=(4, 8), fill="y")

        self.btn_dock_lmp = ctk.CTkButton(
            dock_right, text="LMP 0", width=52, height=26,
            font=self._get_font(size=10, weight="bold"),
            fg_color=theme.T["BG_ELEVATED"], text_color=theme.T["TEXT_SECONDARY"],
            hover_color=theme.T["BG_HOVER"], border_width=1, border_color=theme.T["BORDER_SUBTLE"],
            command=lambda: self.toggle_sheet_kanan_compact("lampiran")
        )
        self.btn_dock_lmp.pack(side="right", pady=7, padx=(3, 0))

        self.btn_dock_log = ctk.CTkButton(
            dock_right, text="HIS 0", width=52, height=26,
            font=self._get_font(size=10, weight="bold"),
            fg_color=theme.T["BG_ELEVATED"], text_color=theme.T["TEXT_SECONDARY"],
            hover_color=theme.T["BG_HOVER"], border_width=1, border_color=theme.T["BORDER_SUBTLE"],
            command=lambda: self.toggle_sheet_kanan_compact("log")
        )
        self.btn_dock_log.pack(side="right", pady=7, padx=(3, 0))

        self.btn_dock_pnd = ctk.CTkButton(
            dock_right, text="PND 0", width=52, height=26,
            font=self._get_font(size=10, weight="bold"),
            fg_color=theme.T["BG_ELEVATED"], text_color=theme.T["TEXT_SECONDARY"],
            hover_color=theme.T["BG_HOVER"], border_width=1, border_color=theme.T["BORDER_SUBTLE"],
            command=lambda: self.toggle_sheet_kanan_compact("pending")
        )
        self.btn_dock_pnd.pack(side="right", pady=7)

        frame_body = ctk.CTkFrame(self, fg_color="transparent")
        frame_body.pack(side="top", fill="both", expand=True)
        self.frame_body = frame_body

        frame_kanan = ctk.CTkFrame(frame_body, width=280, fg_color=theme.T["BG_SURFACE"], corner_radius=0, border_width=1, border_color=theme.T["BORDER_SUBTLE"])
        frame_kanan.pack(side="right", fill="y")
        frame_kanan.pack_propagate(False)
        self.frame_kanan = frame_kanan

        # Bar kembali khusus saat panel kanan dibuka dari Dock Bawah di Mode Ringkas
        self.frame_compact_sheet_bar = ctk.CTkFrame(frame_kanan, fg_color=theme.T["BG_ELEVATED"], corner_radius=6, height=34)
        self.frame_compact_sheet_bar.pack_propagate(False)
        ctk.CTkButton(
            self.frame_compact_sheet_bar, text="← Kembali ke Tiket", width=130, height=26,
            font=self._get_font(size=11, weight="bold"),
            fg_color=theme.T["BG_SURFACE"], text_color=theme.T["TEXT_PRIMARY"],
            hover_color=theme.T["BG_HOVER"], border_width=1, border_color=theme.T["BORDER_DEFAULT"],
            command=self.tutup_sheet_kanan_compact
        ).pack(side="left", padx=6, pady=4)
        self.lbl_compact_sheet_title = ctk.CTkLabel(
            self.frame_compact_sheet_bar, text="PANEL",
            font=self._get_font(size=11, weight="bold"), text_color=theme.T["ACCENT_TEXT"]
        )
        self.lbl_compact_sheet_title.pack(side="right", padx=10)

        self.lbl_sa_title = ctk.CTkLabel(frame_kanan, text="SMART ASSISTANT", text_color=theme.T["TEXT_MUTED"], font=self._get_font(size=11, weight="bold"))
        self.lbl_sa_title.pack(anchor="w", padx=12, pady=(12, 4))

        saran_shell = ctk.CTkFrame(
            frame_kanan, fg_color=theme.T["BG_INSET"], corner_radius=8,
            border_width=1, border_color=theme.T["BORDER_SUBTLE"]
        )
        saran_shell.pack(fill="x", padx=10, pady=(0, 8))
        self.saran_shell = saran_shell
        self.frame_list_saran = ctk.CTkScrollableFrame(saran_shell, fg_color="transparent", height=230)
        self.frame_list_saran.pack(fill="both", expand=True, padx=4, pady=4)
        try:
            if hasattr(self.frame_list_saran, "_parent_canvas") and self.frame_list_saran._parent_canvas is not None:
                self.frame_list_saran._parent_canvas.configure(yscrollincrement=20)
                self.frame_list_saran._parent_canvas._fast_scroll_configured = True
                self.frame_list_saran._parent_canvas.bind("<MouseWheel>", lambda e, sw=self.frame_list_saran: self._scroll_quick_ai_canvas(sw, e))
            self.frame_list_saran.bind("<MouseWheel>", lambda e, sw=self.frame_list_saran: self._scroll_quick_ai_canvas(sw, e))
        except Exception:
            pass
        ctk.CTkLabel(
            self.frame_list_saran,
            text="Klik kotak solusi tiket Inprogress\nuntuk menampilkan saran solusi.",
            text_color=theme.T["TEXT_MUTED"], font=self._get_font(size=11), justify="center"
        ).pack(pady=28)

        self.sep_sa_kanan = ctk.CTkFrame(frame_kanan, height=1, fg_color=theme.T["BORDER_SUBTLE"])
        self.sep_sa_kanan.pack(fill="x", padx=10, pady=(2, 8))

        # --- 2 TOMBOL SEJAJAR 50:50: RESOLVED | REOPEN (Bot dipindah ke dalam HIS) ---
        self.frame_btn_alat_kanan = ctk.CTkFrame(frame_kanan, fg_color="transparent")
        self.frame_btn_alat_kanan.pack(fill="x", padx=10, pady=(0, 6))
        self.frame_btn_alat_kanan.columnconfigure(0, weight=1, uniform="res_reop_kanan")
        self.frame_btn_alat_kanan.columnconfigure(1, weight=1, uniform="res_reop_kanan")

        self.btn_toggle_relasi = ctk.CTkButton(
            self.frame_btn_alat_kanan, text="Resolved (0)", width=1, height=28,
            font=self._get_font(size=11, weight="bold"),
            fg_color=theme.T["BG_ELEVATED"], text_color=theme.T["TEXT_SECONDARY"],
            hover_color=theme.T["BG_HOVER"], border_width=1, border_color=theme.T["BORDER_SUBTLE"],
            command=self.toggle_panel_relasi
        )
        self.btn_toggle_relasi.grid(row=0, column=0, padx=(0, 3), sticky="ew")

        self.btn_toggle_reopen = ctk.CTkButton(
            self.frame_btn_alat_kanan, text="Reopen (0)", width=1, height=28,
            font=self._get_font(size=11, weight="bold"),
            fg_color=theme.T["BG_ELEVATED"], text_color=theme.T["TEXT_SECONDARY"],
            hover_color=theme.T["BG_HOVER"], border_width=1, border_color=theme.T["BORDER_SUBTLE"],
            command=self.toggle_panel_reopen
        )
        self.btn_toggle_reopen.grid(row=0, column=1, padx=(3, 0), sticky="ew")

        # --- 2 TOMBOL SEJAJAR 50:50: BUAT CO | WEB REG3 (Dual Theme, tanpa blok hitam) ---
        self.frame_btn_co_reg = ctk.CTkFrame(frame_kanan, fg_color="transparent")
        self.frame_btn_co_reg.pack(fill="x", padx=10, pady=(0, 8))
        self.frame_btn_co_reg.columnconfigure(0, weight=1, uniform="co_reg_kanan")
        self.frame_btn_co_reg.columnconfigure(1, weight=1, uniform="co_reg_kanan")

        self.btn_buat_co_baru = ctk.CTkButton(
            self.frame_btn_co_reg, text="+ Buat CO", width=1, height=28,
            font=self._get_font(size=11, weight="bold"),
            fg_color=theme.T["SUCCESS_BG"], text_color=theme.T["SUCCESS_TEXT"],
            hover_color=theme.T["BG_HOVER"], border_width=1, border_color=theme.T["SUCCESS_BORDER"],
            command=self.buka_buat_co_baru
        )
        self.btn_buat_co_baru.grid(row=0, column=0, padx=(0, 3), sticky="ew")

        self.btn_input_web_reg = ctk.CTkButton(
            self.frame_btn_co_reg, text="Web REG3", width=1, height=28,
            font=self._get_font(size=11, weight="bold"),
            fg_color=theme.T["INFO_BG"], text_color=theme.T["INFO_TEXT"],
            hover_color=theme.T["BG_HOVER"], border_width=1, border_color=theme.T["INFO_BORDER"],
            command=lambda: self.buka_input_web_reg()
        )
        self.btn_input_web_reg.grid(row=0, column=1, padx=(3, 0), sticky="ew")
        
        self.frame_tab_kanan = ctk.CTkFrame(frame_kanan, fg_color="transparent")
        self.frame_tab_kanan.pack(fill="x", padx=10, pady=(0, 5))
        for _ci in range(3):
            self.frame_tab_kanan.columnconfigure(_ci, weight=1, uniform="tab_kanan_3")

        self.btn_tab_pending = ctk.CTkButton(
            self.frame_tab_kanan, text="PND (0)", width=1, height=26,
            fg_color=theme.T["BG_ELEVATED"], text_color=theme.T["SUCCESS_TEXT"],
            border_width=1, border_color=theme.T["BORDER_DEFAULT"],
            font=self._get_font(size=10, weight="bold"),
            hover_color=theme.T["BG_HOVER"], command=lambda: self.switch_tab_kanan("pending")
        )
        self.btn_tab_pending.grid(row=0, column=0, padx=(0, 2), sticky="ew")

        self.btn_tab_log = ctk.CTkButton(
            self.frame_tab_kanan, text="HIS (0)", width=1, height=26,
            fg_color="transparent", text_color=theme.T["TEXT_MUTED"],
            font=self._get_font(size=10, weight="bold"),
            border_width=1, border_color=theme.T["BORDER_SUBTLE"],
            hover_color=theme.T["BG_ELEVATED"], command=lambda: self.switch_tab_kanan("log")
        )
        self.btn_tab_log.grid(row=0, column=1, padx=2, sticky="ew")

        self.btn_tab_lampiran = ctk.CTkButton(
            self.frame_tab_kanan, text="LMP (0)", width=1, height=26,
            fg_color="transparent", text_color=theme.T["TEXT_MUTED"],
            font=self._get_font(size=10, weight="bold"),
            border_width=1, border_color=theme.T["BORDER_SUBTLE"],
            hover_color=theme.T["BG_ELEVATED"], command=lambda: self.switch_tab_kanan("lampiran")
        )
        self.btn_tab_lampiran.grid(row=0, column=2, padx=(2, 0), sticky="ew")

        self.frame_list_pending = ctk.CTkScrollableFrame(frame_kanan, fg_color="transparent")
        self.frame_list_lampiran = ctk.CTkScrollableFrame(frame_kanan, fg_color="transparent")

        # === PANEL HISTORY (HIS): SERVER WL/BL + FILTER + .TXT HARIAN + LOG KIRIM ===
        self.frame_history_panel = ctk.CTkFrame(frame_kanan, fg_color="transparent")

        bar_srv_his = ctk.CTkFrame(
            self.frame_history_panel, fg_color=theme.T["BG_INSET"], corner_radius=6,
            border_width=1, border_color=theme.T["BORDER_SUBTLE"]
        )
        bar_srv_his.pack(fill="x", pady=(0, 4))

        self.lbl_his_server_summary = ctk.CTkLabel(
            bar_srv_his, text="Server: 0 WL · 0 BL",
            font=self._get_font(size=9, weight="bold"), text_color=theme.T["TEXT_MUTED"]
        )
        self.lbl_his_server_summary.pack(side="left", padx=6, pady=4)

        def _bersihkan_his_ui():
            self.history_items = []
            self.resolved_history_items = []
            self._history_render_sig = None
            self._render_panel_history(force=True)
            self.update_count_kanan()

        ctk.CTkButton(
            bar_srv_his, text="🗑", width=22, height=20,
            fg_color="transparent", hover_color=theme.T["DANGER_BG"],
            text_color=theme.T["DANGER_TEXT"], border_width=1, border_color=theme.T["BORDER_SUBTLE"],
            font=self._get_font(size=9, weight="bold"),
            command=_bersihkan_his_ui
        ).pack(side="right", padx=(1, 4), pady=3)

        ctk.CTkButton(
            bar_srv_his, text=".txt", width=28, height=20,
            fg_color=theme.T["BG_ELEVATED"], hover_color=theme.T["BG_HOVER"],
            text_color=theme.T["INFO_TEXT"], border_width=1, border_color=theme.T["BORDER_DEFAULT"],
            font=self._get_font(size=9, weight="bold"),
            command=self.buka_file_history_txt
        ).pack(side="right", padx=1, pady=3)

        ctk.CTkButton(
            bar_srv_his, text="Reset", width=36, height=20,
            fg_color="transparent", hover_color=theme.T["BG_ELEVATED"],
            text_color=theme.T["WARNING_TEXT"], border_width=1, border_color=theme.T["WARNING_BORDER"],
            font=self._get_font(size=9, weight="bold"),
            command=lambda: self.reset_blacklist_link(tampilkan_toast=True)
        ).pack(side="right", padx=1, pady=3)

        self.btn_his_lihat_server = ctk.CTkButton(
            bar_srv_his, text="Srv", width=32, height=20,
            fg_color=theme.T["BG_ELEVATED"], hover_color=theme.T["BG_HOVER"],
            text_color=theme.T["TEXT_PRIMARY"], border_width=1, border_color=theme.T["BORDER_DEFAULT"],
            font=self._get_font(size=9, weight="bold"),
            command=self.buka_popup_kesehatan_link
        )
        self.btn_his_lihat_server.pack(side="right", padx=1, pady=3)

        bar_tgl_his = ctk.CTkFrame(self.frame_history_panel, fg_color="transparent")
        bar_tgl_his.pack(fill="x", pady=(0, 4))

        daftar_tgl_init = self._daftar_tanggal_history_tersedia()
        lbl_tgl_init = [self._label_tanggal_history(d) for d in daftar_tgl_init]
        self.opt_his_tanggal = ctk.CTkOptionMenu(
            bar_tgl_his,
            values=lbl_tgl_init,
            width=138, height=22,
            fg_color=theme.T["BG_ELEVATED"],
            button_color=theme.T["BG_HOVER"],
            button_hover_color=theme.T["ACCENT_BG"],
            text_color=theme.T["TEXT_PRIMARY"],
            dropdown_fg_color=theme.T["BG_SURFACE"],
            dropdown_hover_color=theme.T["BG_HOVER"],
            dropdown_text_color=theme.T["TEXT_PRIMARY"],
            font=self._get_font(size=9, weight="bold"),
            dropdown_font=self._get_font(size=9),
            command=self._pilih_tanggal_history_ui
        )
        self.opt_his_tanggal.set(lbl_tgl_init[0])
        self.opt_his_tanggal.pack(side="left")

        ctk.CTkLabel(
            bar_tgl_his,
            text=f"NIK: {self._history_user_tag()}",
            font=self._get_font(size=9, weight="bold"),
            text_color=theme.T["TEXT_MUTED"]
        ).pack(side="right", padx=(4, 2))

        bar_flt_his = ctk.CTkFrame(self.frame_history_panel, fg_color="transparent")
        bar_flt_his.pack(fill="x", pady=(0, 4))
        self._his_filter_btns = {}

        def _set_his_filter(mode_f):
            self.history_filter_val = mode_f
            self._sinkronkan_tombol_filter_history()
            self._render_panel_history(force=True)

        his_tabs_def = [("Semua", "All"), ("INP", "INP"), ("RES", "RES"), ("Skip", "Skip"), ("RTO", "RTO"), ("Bot", "Bot")]
        for ci, (fk, flbl) in enumerate(his_tabs_def):
            bar_flt_his.columnconfigure(ci, weight=1, uniform="his_flt_6")
            bf = ctk.CTkButton(
                bar_flt_his, text=flbl, width=1, height=22,
                fg_color=theme.T["BG_ELEVATED"], hover_color=theme.T["BG_HOVER"],
                text_color=theme.T["TEXT_MUTED"], border_width=1, border_color=theme.T["BORDER_SUBTLE"],
                font=self._get_font(size=9, weight="bold"),
                command=lambda m=fk: _set_his_filter(m)
            )
            bf.grid(row=0, column=ci, padx=1, sticky="ew")
            self._his_filter_btns[fk] = bf
        self._sinkronkan_tombol_filter_history()

        self.scroll_history = ctk.CTkScrollableFrame(self.frame_history_panel, fg_color="transparent")
        self.scroll_history.pack(fill="both", expand=True)
        # Kompatibel 100% dengan inprogres.py: kartu status pengiriman aktif tetap tampil di bagian atas HIS
        self.frame_list_log = ctk.CTkFrame(self.scroll_history, fg_color="transparent")
        self.frame_list_log.pack(fill="x")
        self.frame_history_items = ctk.CTkFrame(self.scroll_history, fg_color="transparent")
        self.frame_history_items.pack(fill="x", expand=True)

        self.frame_list_pending.pack(fill="both", expand=True, padx=10, pady=(5, 20))
        self.after(150, lambda: (self.update_count_kanan(), self._sinkronkan_badge_link_health()))

        frame_tengah = ctk.CTkFrame(frame_body, fg_color="transparent")
        frame_tengah.pack(side="left", fill="both", expand=True, padx=15, pady=(8, 12))
        self.frame_tengah = frame_tengah

        # === BAR REMOTE TOKO HORIZONTAL ULTRA-COMPACT (HIDDEN DEFAULT, MUNCUL VIA TOMBOL MATA) ===
        self._remote_bar_visible = False
        self._remote_bar_pending_close = False
        self._eye_remote_hide_after_id = None
        self._eye_remote_last_motion_ts = 0.0

        self.frame_remote_top_bar = ctk.CTkFrame(
            frame_tengah, fg_color=theme.T["BG_SURFACE"], corner_radius=8,
            border_width=1, border_color=theme.T["BORDER_DEFAULT"]
        )

        inline_ip_map = {}
        inline_info_state = {"kode": "", "kdcab": "", "vncpos": "", "vncikios": ""}

        # Baris info toko di atas input (format pendek: KODETOKO - NAMA TOKO (CABANG/KONEKSI))
        lbl_inline_info = ctk.CTkLabel(
            self.frame_remote_top_bar, text="", height=14,
            font=self._get_font(size=10, weight="bold"), text_color=theme.T["WARNING_TEXT"],
            anchor="w", justify="left"
        )

        self.row_remote_top = ctk.CTkFrame(self.frame_remote_top_bar, fg_color="transparent")
        self.row_remote_top.pack(fill="x", padx=6, pady=(4, 4))

        row_remote_main = ctk.CTkFrame(self.row_remote_top, fg_color="transparent")
        row_remote_main.pack(side="left", fill="x")
        self.row_remote_main = row_remote_main

        self.row_remote_actions = ctk.CTkFrame(self.row_remote_top, fg_color="transparent")
        self.row_remote_actions.pack(side="left", padx=(4, 0))

        self.ent_inline_kode_toko = ctk.CTkEntry(
            row_remote_main, width=74, height=24, placeholder_text="Kode Toko",
            font=self._get_font(size=10, weight="bold"),
            fg_color=theme.T["BG_INPUT"], border_color=theme.T["BORDER_DEFAULT"], text_color=theme.T["TEXT_PRIMARY"]
        )
        self.ent_inline_kode_toko.pack(side="left", padx=(0, 3))

        btn_inline_cari = ctk.CTkButton(
            row_remote_main, text="Cari", width=36, height=24,
            fg_color=theme.T["ACCENT"], text_color=theme.T["TEXT_ON_SOLID"], hover_color=theme.T["ACCENT_HOVER"],
            font=self._get_font(size=10, weight="bold")
        )
        btn_inline_cari.pack(side="left", padx=(0, 4))

        IP_PLACEHOLDER_INLINE = "IP Toko (manual)..."
        cb_inline_ip = ctk.CTkComboBox(
            row_remote_main, values=[""], width=165, height=24,
            fg_color=theme.T["BG_INPUT"], border_color=theme.T["BORDER_DEFAULT"],
            button_color=theme.T["BG_ELEVATED"], button_hover_color=theme.T["BG_HOVER"],
            dropdown_fg_color=theme.T["BG_SURFACE"], dropdown_hover_color=theme.T["BG_HOVER"],
            text_color=theme.T["TEXT_PRIMARY"], dropdown_text_color=theme.T["TEXT_PRIMARY"],
            font=self._get_font(size=10, weight="bold")
        )
        cb_inline_ip.set(IP_PLACEHOLDER_INLINE)
        cb_inline_ip.pack(side="left", padx=(0, 4))
        self.cb_inline_ip = cb_inline_ip

        # Checklist + kolom password VNC (otomatis baca vnc_password.json per gudang; uncheck untuk manual)
        self.var_inline_vnc_auto = ctk.BooleanVar(value=True)
        chk_inline_vnc_auto = ctk.CTkCheckBox(
            self.row_remote_actions, text="", variable=self.var_inline_vnc_auto,
            width=16, height=24, checkbox_width=14, checkbox_height=14,
            corner_radius=3, border_width=2,
            fg_color=theme.T["ACCENT"], hover_color=theme.T["ACCENT_HOVER"], border_color=theme.T["BORDER_ACTIVE"]
        )
        chk_inline_vnc_auto.pack(side="left", padx=(0, 2))

        self.ent_inline_vnc_pw = ctk.CTkEntry(
            self.row_remote_actions, width=82, height=24, placeholder_text="Pass VNC",
            font=self._get_font(size=10, weight="bold"),
            fg_color=theme.T["BG_INSET"], border_color=theme.T["BORDER_SUBTLE"], text_color=theme.T["TEXT_MUTED"]
        )
        self.ent_inline_vnc_pw.insert(0, "Auto JSON")
        self.ent_inline_vnc_pw.configure(state="disabled")
        self.ent_inline_vnc_pw.pack(side="left", padx=(0, 4))

        def _sync_auto_vnc_pw_preview(rec_aktif=None):
            if not self.var_inline_vnc_auto.get():
                return
            if not (hasattr(self, "ent_inline_vnc_pw") and self.ent_inline_vnc_pw.winfo_exists()):
                return
            cab_r = ""
            role_r = "pos"
            if isinstance(rec_aktif, dict):
                cab_r = str(rec_aktif.get("kdcab") or rec_aktif.get("gudang") or "").strip().upper()
                role_r = str(rec_aktif.get("role") or "pos").strip().lower()
            if not cab_r:
                cab_r = str(inline_info_state.get("kdcab") or "").strip().upper()
            pw_show = ""
            if cab_r:
                try:
                    import remote_toko
                    pw_show = remote_toko.get_vnc_password_for_cabang(cab_r, role=role_r)
                    inline_info_state["vncpos"] = remote_toko.get_vnc_password_for_cabang(cab_r, role="pos")
                    inline_info_state["vncikios"] = remote_toko.get_vnc_password_for_cabang(cab_r, role="ikiosk")
                except Exception:
                    pw_show = ""
            if not pw_show:
                pw_show = "Belum diset" if cab_r else "Auto JSON"
            self.ent_inline_vnc_pw.configure(state="normal")
            self.ent_inline_vnc_pw.delete(0, "end")
            self.ent_inline_vnc_pw.insert(0, pw_show)
            self.ent_inline_vnc_pw.configure(
                state="disabled",
                fg_color=theme.T["BG_INSET"],
                border_color=theme.T["BORDER_SUBTLE"],
                text_color=theme.T["TEXT_MUTED"]
            )

        self._sync_inline_vnc_pw_cb = lambda: _sync_auto_vnc_pw_preview(inline_ip_map.get(cb_inline_ip.get().strip()))

        def _on_toggle_inline_vnc_auto():
            if not (hasattr(self, "ent_inline_vnc_pw") and self.ent_inline_vnc_pw.winfo_exists()):
                return
            if self.var_inline_vnc_auto.get():
                rec_cur = inline_ip_map.get(cb_inline_ip.get().strip())
                _sync_auto_vnc_pw_preview(rec_cur)
            else:
                self.ent_inline_vnc_pw.configure(
                    state="normal",
                    fg_color=theme.T["BG_INPUT"],
                    border_color=theme.T["WARNING"],
                    text_color=theme.T["TEXT_PRIMARY"]
                )
                cur_txt = self.ent_inline_vnc_pw.get().strip()
                if cur_txt in ("Auto JSON", "Auto DB", "Belum diset", inline_info_state.get("vncpos", ""), inline_info_state.get("vncikios", "")):
                    self.ent_inline_vnc_pw.delete(0, "end")
                self.ent_inline_vnc_pw.focus_set()

        chk_inline_vnc_auto.configure(command=_on_toggle_inline_vnc_auto)
        cb_inline_ip.configure(command=lambda val: _sync_auto_vnc_pw_preview(inline_ip_map.get(val)))

        def _on_ip_cb_focus_in(_e=None):
            if cb_inline_ip.get().strip() == IP_PLACEHOLDER_INLINE:
                cb_inline_ip.set("")

        if hasattr(cb_inline_ip, "_entry"):
            cb_inline_ip._entry.bind("<FocusIn>", _on_ip_cb_focus_in, add="+")

        def _set_info_bar_remote(teks, warna=None):
            if not lbl_inline_info.winfo_exists():
                return
            teks_s = str(teks or "").strip()
            if teks_s:
                lbl_inline_info.configure(text=teks_s, text_color=warna or self.COLOR_WARNING)
                if not lbl_inline_info.winfo_manager():
                    lbl_inline_info.pack(fill="x", padx=7, pady=(3, 0), before=self.row_remote_top)
                    self.row_remote_top.pack_configure(pady=(2, 4))
            else:
                if lbl_inline_info.winfo_manager():
                    lbl_inline_info.pack_forget()
                    self.row_remote_top.pack_configure(pady=(4, 4))

        cari_ip_req = {"seq": 0}

        def cari_ip_inline(event=None):
            self._sentuh_interaksi_remote_bar()
            kode = self.ent_inline_kode_toko.get().strip().upper()
            if not kode:
                self.tampilkan_popup_modern("Remote Toko", "Masukkan kode toko terlebih dahulu.", "warning")
                return
            cari_ip_req["seq"] += 1
            my_seq = cari_ip_req["seq"]
            _set_info_bar_remote(f"⏳ Mencari IP {kode}...", self.COLOR_ACCENT)
            cb_inline_ip.set("⏳ Memuat IP...")

            def worker():
                try:
                    import remote_toko
                    records, err = remote_toko.lookup_all_ips_by_code(kode)
                    if my_seq != cari_ip_req["seq"]:
                        return
                    if err or not records:
                        msg = err or f"IP {kode} tidak ditemukan."
                        self.after(0, lambda m=msg, sq=my_seq: (
                            _set_info_bar_remote(m, self.COLOR_DANGER),
                            cb_inline_ip.configure(values=[""]),
                            cb_inline_ip.set("")
                        ) if (sq == cari_ip_req["seq"] and cb_inline_ip.winfo_exists()) else None)
                        return

                    opsi_list, mapping_baru = self._format_ip_options(records)
                    cab_toko = str(records[0].get("kdcab") or "").strip().upper()
                    nama_toko = str(records[0].get("nama") or "").strip()
                    kon_toko = str(records[0].get("koneksi") or "").strip()
                    vncpos_t = remote_toko.get_vnc_password_for_cabang(cab_toko, role="pos") if hasattr(remote_toko, "get_vnc_password_for_cabang") else ""
                    vncikios_t = remote_toko.get_vnc_password_for_cabang(cab_toko, role="ikiosk") if hasattr(remote_toko, "get_vnc_password_for_cabang") else ""
                    if cab_toko and kon_toko:
                        info_kurung = f"({cab_toko}/{kon_toko})"
                    elif cab_toko:
                        info_kurung = f"({cab_toko})"
                    elif kon_toko:
                        info_kurung = f"({kon_toko})"
                    else:
                        info_kurung = ""
                    bag_nama = f"{kode} - {nama_toko}" if nama_toko else kode
                    ringkas = f"{bag_nama} {info_kurung}".strip()

                    def terapkan(sq=my_seq):
                        if sq != cari_ip_req["seq"] or not cb_inline_ip.winfo_exists():
                            return
                        inline_info_state["kode"] = kode
                        inline_info_state["kdcab"] = cab_toko
                        inline_info_state["vncpos"] = vncpos_t
                        inline_info_state["vncikios"] = vncikios_t
                        inline_ip_map.clear()
                        inline_ip_map.update(mapping_baru)
                        _set_info_bar_remote(ringkas, self.COLOR_WARNING)
                        cb_inline_ip.configure(values=opsi_list)
                        cb_inline_ip.set(opsi_list[0])
                        _sync_auto_vnc_pw_preview(mapping_baru.get(opsi_list[0]))

                    self.after(0, terapkan)
                except Exception as exc:
                    msg = f"Gagal cari IP: {exc}"
                    self.after(0, lambda m=msg, sq=my_seq: (
                        _set_info_bar_remote(m, self.COLOR_DANGER),
                        cb_inline_ip.configure(values=[""]),
                        cb_inline_ip.set("")
                    ) if (sq == cari_ip_req["seq"] and cb_inline_ip.winfo_exists()) else None)

            threading.Thread(target=worker, daemon=True).start()

        btn_inline_cari.configure(command=cari_ip_inline)
        self.ent_inline_kode_toko.bind("<Return>", cari_ip_inline)

        def ambil_inline_record(untuk_vnc=False):
            import ipaddress
            raw_val = cb_inline_ip.get().strip()
            rec_out = None
            if raw_val in inline_ip_map:
                rec_out = dict(inline_ip_map[raw_val])
            elif raw_val and raw_val not in (IP_PLACEHOLDER_INLINE, "⏳ Memuat IP..."):
                cand_ip = raw_val.split()[0].strip()
                try:
                    norm_ip = str(ipaddress.ip_address(cand_ip))
                    kode_ketik = self.ent_inline_kode_toko.get().strip().upper()
                    rec_out = {
                        "ip": norm_ip,
                        "iptoko": norm_ip,
                        "toko": kode_ketik or norm_ip,
                        "nama": "MANUAL IP",
                        "kdcab": inline_info_state["kdcab"] if (kode_ketik and kode_ketik == inline_info_state["kode"]) else "",
                        "manual_ip": True,
                    }
                except ValueError:
                    pass
            if rec_out is None:
                kode_ketik = self.ent_inline_kode_toko.get().strip().upper()
                if kode_ketik and kode_ketik == inline_info_state["kode"] and inline_ip_map:
                    rec_out = dict(next(iter(inline_ip_map.values())))

            # Jika checklist auto VNC di-uncheck, gunakan password manual dari ent_inline_vnc_pw
            if untuk_vnc and (not self.var_inline_vnc_auto.get()):
                pw_man = self.ent_inline_vnc_pw.get().strip() if (hasattr(self, "ent_inline_vnc_pw") and self.ent_inline_vnc_pw.winfo_exists()) else ""
                if not pw_man:
                    self.tampilkan_toast_kecil("Isi password VNC manual dulu (atau centang kembali untuk otomatis)", 2400, "warning")
                    if hasattr(self, "ent_inline_vnc_pw") and self.ent_inline_vnc_pw.winfo_exists():
                        self.ent_inline_vnc_pw.focus_set()
                    return "__ABORT_VNC__"
                if rec_out is None:
                    self.tampilkan_popup_modern("Remote Toko", "Masukkan IP atau cari Kode Toko terlebih dahulu.", "warning")
                    return "__ABORT_VNC__"
                rec_out["vncpos"] = pw_man
                rec_out["vncikios"] = pw_man
                rec_out["manual_vnc_pw"] = True
            return rec_out

        def klik_vnc_inline(_e=None):
            rec_v = ambil_inline_record(untuk_vnc=True)
            if rec_v == "__ABORT_VNC__":
                return
            self.aksi_remote_toko_kartu(
                self.ent_inline_kode_toko.get().strip().upper() or inline_info_state["kode"],
                "vnc",
                inline_info_state["kdcab"],
                selected_record=rec_v
            )

        self.ent_inline_vnc_pw.bind("<Return>", klik_vnc_inline)

        ctk.CTkButton(
            self.row_remote_actions, text="VNC", width=36, height=24,
            fg_color=theme.T["BG_ELEVATED"], text_color=theme.T["TEXT_PRIMARY"], hover_color=theme.T["BG_HOVER"],
            border_width=1, border_color=theme.T["BORDER_DEFAULT"],
            font=self._get_font(size=10, weight="bold"),
            command=klik_vnc_inline
        ).pack(side="left", padx=(0, 2))

        ctk.CTkButton(
            self.row_remote_actions, text="Ping", width=38, height=24,
            fg_color=theme.T["INFO_BG"], text_color=theme.T["INFO_TEXT"], hover_color=theme.T["BG_HOVER"],
            border_width=1, border_color=theme.T["INFO_BORDER"],
            font=self._get_font(size=10, weight="bold"),
            command=lambda: self.aksi_remote_toko_kartu(
                self.ent_inline_kode_toko.get().strip().upper() or inline_info_state["kode"],
                "ping",
                inline_info_state["kdcab"],
                selected_record=ambil_inline_record()
            )
        ).pack(side="left", padx=(0, 2))

        self.btn_inline_sql = ctk.CTkButton(
            self.row_remote_actions, text="SQL", width=34, height=24,
            fg_color=theme.T["ACCENT_BG"], text_color=theme.T["ACCENT_TEXT"], hover_color=theme.T["BG_HOVER"],
            border_width=1, border_color=theme.T["ACCENT_BORDER"],
            font=self._get_font(size=10, weight="bold"),
            command=lambda: self.jalankan_sql_toko(
                self.ent_inline_kode_toko.get().strip().upper() or inline_info_state["kode"],
                selected_record=ambil_inline_record()
            )
        )
        if self.is_sql_button_aktif():
            self.btn_inline_sql.pack(side="left", padx=(0, 3))

        self.btn_inline_backup = ctk.CTkButton(
            self.row_remote_actions, text="B", width=24, height=24,
            fg_color=theme.T["SUCCESS_BG"], text_color=theme.T["SUCCESS_TEXT"], hover_color=theme.T["BG_HOVER"],
            border_width=1, border_color=theme.T["SUCCESS_BORDER"],
            font=self._get_font(size=10, weight="bold"),
            command=lambda: self.buka_popup_backup_table(
                self.ent_inline_kode_toko.get().strip().upper() or inline_info_state["kode"],
                selected_record=ambil_inline_record()
            )
        )
        if self.is_sql_button_aktif():
            self.btn_inline_backup.pack(side="left", padx=(0, 2))

        self.btn_inline_restore = ctk.CTkButton(
            self.row_remote_actions, text="R", width=24, height=24,
            fg_color=theme.T["WARNING_BG"], text_color=theme.T["WARNING_TEXT"], hover_color=theme.T["BG_HOVER"],
            border_width=1, border_color=theme.T["WARNING_BORDER"],
            font=self._get_font(size=10, weight="bold"),
            command=lambda: self.buka_popup_restore_table(
                self.ent_inline_kode_toko.get().strip().upper() or inline_info_state["kode"],
                selected_record=ambil_inline_record()
            )
        )
        if self.is_sql_button_aktif():
            self.btn_inline_restore.pack(side="left", padx=(0, 3))

        self.btn_inline_tambah = ctk.CTkButton(
            self.row_remote_actions, text="+", width=24, height=24,
            fg_color=theme.T["BG_ELEVATED"], text_color=theme.T["SUCCESS_TEXT"], hover_color=theme.T["BG_HOVER"],
            border_width=1, border_color=theme.T["BORDER_DEFAULT"],
            font=self._get_font(size=11, weight="bold"),
            command=lambda: self.toggle_drawer_form_toko("", force_new=True)
        )
        self.btn_inline_tambah.pack(side="left", padx=(0, 2))

        self.btn_inline_update = ctk.CTkButton(
            self.row_remote_actions, text="✏", width=24, height=24,
            fg_color=theme.T["BG_ELEVATED"], text_color=theme.T["WARNING_TEXT"], hover_color=theme.T["BG_HOVER"],
            border_width=1, border_color=theme.T["BORDER_DEFAULT"],
            font=self._get_font(size=11, weight="bold"),
            command=lambda: self.toggle_drawer_form_toko(
                self.ent_inline_kode_toko.get().strip().upper(), force_new=False
            )
        )
        self.btn_inline_update.pack(side="left", padx=(0, 2))

        ctk.CTkButton(
            self.row_remote_actions, text="VPW", width=36, height=24,
            fg_color=theme.T["BG_ELEVATED"], text_color=theme.T["TEXT_SECONDARY"], hover_color=theme.T["BG_HOVER"],
            border_width=1, border_color=theme.T["BORDER_DEFAULT"],
            font=self._get_font(size=10, weight="bold"),
            command=self.buka_kelola_password_vnc
        ).pack(side="left")

        self._cari_ip_inline_cb = cari_ip_inline
        self._inline_info_state = inline_info_state
        self._remote_bar_auto_hide_after_id = None
        self._remote_bar_last_activity_ts = 0.0
        self._ikat_interaksi_remote_bar_rekursif(self.frame_remote_top_bar)

        # === TOOLBAR PENCARIAN & REMOTE TERPADU (SEJAJAR, TANPA FLOATING TERPOTONG) ===
        self.frame_quick_ai_bar = ctk.CTkFrame(
            frame_tengah, fg_color=theme.T["BG_SURFACE"], corner_radius=8,
            border_width=1, border_color=theme.T["BORDER_DEFAULT"], height=44
        )
        self.frame_quick_ai_bar.pack(fill="x", padx=5, pady=(2, 8))
        self.frame_quick_ai_bar.pack_propagate(False)

        # Tombol Remote duduk rapi di sisi kiri bar (1 klik toggle, atau Ctrl+L)
        self.btn_eye_remote = ctk.CTkButton(
            self.frame_quick_ai_bar, text="Remote", width=68, height=30, corner_radius=6,
            fg_color=theme.T["BG_ELEVATED"], text_color=theme.T["TEXT_SECONDARY"],
            hover_color=theme.T["BG_HOVER"], border_width=1, border_color=theme.T["BORDER_DEFAULT"],
            font=self._get_font(size=11, weight="bold"),
            command=self.toggle_panel_remote_toko_inline
        )
        self.btn_eye_remote.pack(side="left", padx=(8, 6), pady=6)

        self.ent_quick_ai_search = ctk.CTkEntry(
            self.frame_quick_ai_bar,
            height=30,
            placeholder_text="Cari program, masalah, hint, CMD, atau query... (Ctrl+F)",
            font=self._get_font(size=12),
            fg_color=theme.T["BG_INPUT"],
            border_color=theme.T["BORDER_DEFAULT"],
            text_color=theme.T["TEXT_PRIMARY"]
        )
        self.ent_quick_ai_search.pack(side="left", fill="x", expand=True, padx=(0, 4), pady=6)

        self.btn_quick_ai_clear = ctk.CTkButton(
            self.frame_quick_ai_bar, text="×", width=26, height=28,
            fg_color="transparent", hover_color=theme.T["BG_ELEVATED"], text_color=theme.T["TEXT_MUTED"],
            font=self._get_font(size=14, weight="bold"),
            command=self._clear_quick_ai_search
        )

        # Utilitas kanan: calm neutral (TIDAK bersaing warna dengan tombol primer AMBIL)
        self.btn_quick_ai_maximize = ctk.CTkButton(
            self.frame_quick_ai_bar, text="⤢", width=32, height=30,
            font=self._get_font(size=13, weight="bold"),
            command=self.toggle_panel_ai_maximize,
            **theme.BTN_SUBTLE_ICON
        )
        self.btn_quick_ai_maximize.pack(side="right", padx=(4, 8), pady=6)

        self.btn_quick_ai_filter_gear = ctk.CTkButton(
            self.frame_quick_ai_bar, text="Filter", width=62, height=30,
            font=self._get_font(size=11, weight="bold"),
            command=self.buka_pengaturan_filter_ai,
            **theme.BTN_SUBTLE_ICON
        )
        self.btn_quick_ai_filter_gear.pack(side="right", padx=(4, 0), pady=6)
        self._sinkronkan_tombol_filter_ai()

        # Panel hasil pencarian
        self.frame_quick_ai_result = ctk.CTkFrame(
            frame_tengah, fg_color=theme.T["BG_SURFACE"], corner_radius=8,
            border_width=1, border_color=theme.T["BORDER_ACTIVE"]
        )

        self.ent_quick_ai_search.bind("<KeyRelease>", self._schedule_quick_ai_search)
        self.ent_quick_ai_search.bind("<Escape>", self._clear_quick_ai_search)
        self.ent_quick_ai_search.bind("<Button-1>", self._buka_kembali_quick_ai_jika_isi, add="+")
        if hasattr(self.ent_quick_ai_search, "_entry"):
            self.ent_quick_ai_search._entry.bind("<Button-1>", self._buka_kembali_quick_ai_jika_isi, add="+")

        # === BAR 4-TAB UTAMA MODE RINGKAS (Open | Inprog | Res | Reop) ===
        self.frame_compact_tabs = ctk.CTkFrame(
            frame_tengah, fg_color=theme.T["BG_SURFACE"], corner_radius=8,
            border_width=1, border_color=theme.T["BORDER_SUBTLE"], height=38
        )
        self.frame_compact_tabs.pack_propagate(False)
        self.frame_compact_tabs.rowconfigure(0, weight=1)
        self.compact_tab_btns = {}
        self.compact_tab_lines = {}
        for idx_ct, (tk_key, tk_lbl) in enumerate([
            ("open", "Open (0)"),
            ("inprog", "Inprog (0)"),
            ("relasi", "Res (0)"),
            ("reopen", "Reop (0)"),
        ]):
            self.frame_compact_tabs.columnconfigure(idx_ct, weight=1, uniform="ctab4")
            cell = ctk.CTkFrame(self.frame_compact_tabs, fg_color="transparent")
            cell.grid(row=0, column=idx_ct, sticky="nsew", padx=2, pady=2)
            line_ct = ctk.CTkFrame(cell, height=2, fg_color="transparent", corner_radius=1)
            line_ct.pack(side="bottom", fill="x", padx=8, pady=(1, 0))
            btn_ct = ctk.CTkButton(
                cell, text=tk_lbl, height=26, corner_radius=5,
                fg_color="transparent", hover_color=theme.T["BG_ELEVATED"],
                text_color=theme.T["TEXT_SECONDARY"],
                font=self._get_font(size=11, weight="bold"),
                command=lambda k=tk_key: self.pilih_tab_compact(k)
            )
            btn_ct.pack(side="top", fill="both", expand=True)
            self.compact_tab_btns[tk_key] = btn_ct
            self.compact_tab_lines[tk_key] = line_ct

        self.frame_cols = ctk.CTkFrame(frame_tengah, fg_color="transparent")
        self.frame_cols.pack(fill="both", expand=True)
        self.frame_tengah_eksternal = ctk.CTkFrame(frame_tengah, fg_color="transparent")

        # === KOLOM OPEN (SUNKEN WELL BG_WELL agar kartu BG_CARD terangkat jelas) ===
        self.col_open = ctk.CTkFrame(
            self.frame_cols, fg_color=theme.T["BG_WELL"], corner_radius=10,
            border_width=1, border_color=theme.T["BORDER_SUBTLE"]
        )
        self.col_open.pack(side="left", fill="both", expand=True, padx=5)

        hdr_open_bar = ctk.CTkFrame(self.col_open, fg_color="transparent", height=38)
        hdr_open_bar.pack(fill="x", padx=10, pady=(6, 2))
        hdr_open_bar.pack_propagate(False)

        self.btn_header_open = ctk.CTkLabel(
            hdr_open_bar, text="TIKET OPEN",
            font=self._get_font(size=12, weight="bold"),
            text_color=theme.T["TEXT_PRIMARY"]
        )
        self.btn_header_open.pack(side="left", pady=6)

        self.lbl_count_open = ctk.CTkLabel(
            hdr_open_bar, text="0",
            fg_color=theme.T["BG_ELEVATED"], text_color=theme.T["TEXT_SECONDARY"],
            corner_radius=10, height=20, padx=8,
            font=self._get_font(size=11, weight="bold")
        )
        self.lbl_count_open.pack(side="left", padx=(8, 0), pady=8)

        ctk.CTkButton(
            hdr_open_bar, text="↻ Refresh", width=76, height=26,
            fg_color=theme.T["BG_ELEVATED"], hover_color=theme.T["BG_HOVER"],
            text_color=theme.T["TEXT_PRIMARY"], border_width=1, border_color=theme.T["BORDER_DEFAULT"],
            font=self._get_font(size=11, weight="bold"),
            command=self.refresh_semua_tiket_open
        ).pack(side="right", pady=6)

        self.btn_sort_umur_open = ctk.CTkButton(
            hdr_open_bar, text="↕ SLA", width=64, height=26,
            fg_color=theme.T["BG_ELEVATED"], text_color=theme.T["TEXT_SECONDARY"], hover_color=theme.T["BG_HOVER"],
            border_width=1, border_color=theme.T["BORDER_DEFAULT"],
            font=self._get_font(size=11, weight="bold"),
            command=self.toggle_sort_umur_open
        )
        self.btn_sort_umur_open.pack(side="right", padx=(0, 6), pady=6)
        self._sinkronkan_tombol_sort_umur()

        ctk.CTkFrame(self.col_open, height=1, fg_color=theme.T["BORDER_SUBTLE"]).pack(fill="x", padx=10, pady=(0, 4))
        self.scroll_open = ctk.CTkScrollableFrame(self.col_open, fg_color="transparent")
        self.scroll_open.pack(fill="both", expand=True, padx=4, pady=(2, 14))

        # === KOLOM INPROGRESS (SUNKEN WELL BG_WELL) ===
        self.col_inprog = ctk.CTkFrame(
            self.frame_cols, fg_color=theme.T["BG_WELL"], corner_radius=10,
            border_width=1, border_color=theme.T["BORDER_SUBTLE"]
        )
        self.col_inprog.pack(side="left", fill="both", expand=True, padx=5)

        hdr_inp_bar = ctk.CTkFrame(self.col_inprog, fg_color="transparent", height=38)
        hdr_inp_bar.pack(fill="x", padx=10, pady=(6, 2))
        hdr_inp_bar.pack_propagate(False)

        self.btn_header_inprog = ctk.CTkLabel(
            hdr_inp_bar, text="INPROGRESS",
            font=self._get_font(size=12, weight="bold"),
            text_color=theme.T["TEXT_PRIMARY"]
        )
        self.btn_header_inprog.pack(side="left", pady=6)

        self.lbl_count_inprog = ctk.CTkLabel(
            hdr_inp_bar, text="0",
            fg_color=theme.T["WARNING_BG"], text_color=theme.T["WARNING_TEXT"],
            corner_radius=10, height=20, padx=8,
            font=self._get_font(size=11, weight="bold")
        )
        self.lbl_count_inprog.pack(side="left", padx=(8, 0), pady=8)

        ctk.CTkButton(
            hdr_inp_bar, text="↻ Refresh", width=76, height=26,
            fg_color=theme.T["BG_ELEVATED"], hover_color=theme.T["BG_HOVER"],
            text_color=theme.T["TEXT_PRIMARY"], border_width=1, border_color=theme.T["BORDER_DEFAULT"],
            font=self._get_font(size=11, weight="bold"),
            command=self.refresh_semua_tiket_inprogress
        ).pack(side="right", pady=6)

        ctk.CTkFrame(self.col_inprog, height=1, fg_color=theme.T["BORDER_SUBTLE"]).pack(fill="x", padx=10, pady=(0, 4))
        self.scroll_inprog = ctk.CTkScrollableFrame(self.col_inprog, fg_color="transparent")
        self.scroll_inprog.pack(fill="both", expand=True, padx=4, pady=(2, 14))

        # Kolom RELASI & REOPEN: tersembunyi secara default, muncul saat tombol di panel kanan diklik
        self.col_lain = ctk.CTkFrame(self.frame_cols, fg_color="transparent")
        self.box_relasi = ctk.CTkFrame(self.col_lain, fg_color=theme.T["BG_WELL"], corner_radius=10, border_width=1, border_color=theme.T["BORDER_SUBTLE"])
        header_relasi = ctk.CTkFrame(self.box_relasi, fg_color=theme.T["BG_SURFACE"], corner_radius=8)
        header_relasi.pack(fill="x", padx=6, pady=6)
        self.lbl_header_resolved = ctk.CTkLabel(header_relasi, text="RESOLVED (0)", font=self._get_font(size=12, weight="bold"), text_color=theme.T["SUCCESS_TEXT"])
        self.lbl_header_resolved.pack(side="left", padx=10, pady=6)
        btn_rel_box = ctk.CTkFrame(header_relasi, fg_color="transparent")
        btn_rel_box.pack(side="right", padx=5)

        def aksi_relasi_auto():
            import relasi; handler = relasi.RelasiHandler(self); handler.cari_relasi_otomatis()
        def aksi_relasi_manual():
            import relasi; handler = relasi.RelasiHandler(self); handler.tampilkan_popup_relasi()

        ctk.CTkButton(btn_rel_box, text="⚡ AUTO", width=56, height=24, font=ctk.CTkFont(size=10, weight="bold"), fg_color=self.COLOR_SUCCESS, text_color="black", hover_color="#8be9fd", command=aksi_relasi_auto).pack(side="left", padx=2)
        ctk.CTkButton(btn_rel_box, text="✏️ INPUT", width=56, height=24, font=ctk.CTkFont(size=10, weight="bold"), fg_color=self.COLOR_ACCENT, text_color="black", hover_color="#b4cffa", command=aksi_relasi_manual).pack(side="left", padx=2)
        ctk.CTkButton(btn_rel_box, text="➖", width=26, height=24, font=ctk.CTkFont(size=10, weight="bold"), fg_color="#45475a", text_color="white", hover_color="#585b70", command=lambda: self.toggle_panel_relasi(False)).pack(side="left", padx=(4, 0))
        self.scroll_relasi = ctk.CTkScrollableFrame(self.box_relasi, fg_color="transparent")
        self.scroll_relasi.pack(fill="both", expand=True, padx=5, pady=(5, 20))

        self.box_reopen = ctk.CTkFrame(self.col_lain, fg_color=theme.T["BG_WELL"], corner_radius=10, border_width=1, border_color=theme.T["BORDER_SUBTLE"])
        header_reopen = ctk.CTkFrame(self.box_reopen, fg_color=theme.T["BG_SURFACE"], corner_radius=8)
        header_reopen.pack(fill="x", padx=6, pady=6)
        ctk.CTkLabel(header_reopen, text="REOPEN", font=self._get_font(size=12, weight="bold"), text_color=theme.T["DANGER_TEXT"]).pack(side="left", padx=10, pady=6)
        ctk.CTkButton(header_reopen, text="➖", width=26, height=24, font=ctk.CTkFont(size=10, weight="bold"), fg_color="#45475a", text_color="white", hover_color="#585b70", command=lambda: self.toggle_panel_reopen(False)).pack(side="right", padx=6, pady=4)
        self.scroll_reopen = ctk.CTkScrollableFrame(self.box_reopen, fg_color="transparent")
        self.scroll_reopen.pack(fill="both", expand=True, padx=5, pady=(5, 20))

        self.update_count_kanan()

        self.card_frames = {}
        self.menu_terbuka = False
        self.lebar_menu = 260
        self.posisi_x_menu = -self.lebar_menu 
        self.panel_menu = ctk.CTkFrame(self, width=self.lebar_menu, fg_color=theme.T["BG_SURFACE"], corner_radius=0, border_width=1, border_color=theme.T["BORDER_DEFAULT"])
        self.panel_menu.place(x=self.posisi_x_menu, y=58, relheight=1.0) 
        self.panel_menu.pack_propagate(False)

        ctk.CTkLabel(self.panel_menu, text="🛠️  TOOLKIT EDP", font=ctk.CTkFont(size=16, weight="bold"), text_color=self.COLOR_ACCENT).pack(pady=(18, 2))
        ctk.CTkLabel(self.panel_menu, text="Modul Eksternal Terintegrasi", font=ctk.CTkFont(size=11), text_color="gray").pack(pady=(0, 14))

        list_menu_trial = [
            ("📦  Cek NPB", "cek_npb.py"),
            ("📄  Cek NPA", "cek_npa.py"),
            ("🔣  Generate Barcode", "gen_barcd.py"),
            ("💻  Toolkit IT", "toolkit_edp.py"),
            ("🔧  SKRIP DT3", "SKRIP_DT3.py"),
        ]

        for teks, file_py in list_menu_trial:
            ctk.CTkButton(
                self.panel_menu, text=teks, fg_color="transparent", border_width=1,
                border_color=theme.T["BORDER_DEFAULT"], text_color=theme.T["TEXT_PRIMARY"], hover_color=theme.T["BG_ELEVATED"],
                font=self._get_font(size=12, weight="bold"), height=34, anchor="w",
                command=lambda f=file_py: self.buka_app_eksternal(f)
            ).pack(fill="x", padx=14, pady=4)

        self.btn_menu_remote_masal = ctk.CTkButton(
            self.panel_menu, text="📡  Remote Masal", fg_color="transparent", border_width=1,
            border_color=theme.T["BORDER_DEFAULT"], text_color=theme.T["TEXT_PRIMARY"], hover_color=theme.T["BG_ELEVATED"],
            font=self._get_font(size=12, weight="bold"), height=34, anchor="w",
            command=self.toggle_drawer_remote_masal
        )
        self.btn_menu_remote_masal.pack(fill="x", padx=14, pady=4)

        self.btn_menu_synkronisasi = ctk.CTkButton(
            self.panel_menu, text="🔄  Synkronisasi", fg_color=theme.T["BG_ELEVATED"], border_width=1,
            border_color=theme.T["BORDER_DEFAULT"], text_color=theme.T["SUCCESS_TEXT"], hover_color=theme.T["BG_HOVER"],
            font=self._get_font(size=12, weight="bold"), height=34, anchor="w",
            command=self.buka_popup_synkronisasi
        )
        self.btn_menu_synkronisasi.pack(fill="x", padx=14, pady=(4, 6))

        ctk.CTkFrame(self.panel_menu, height=1, fg_color=theme.T["BORDER_SUBTLE"]).pack(fill="x", padx=14, pady=(2, 6))

        def _klik_logout_dari_menu():
            if getattr(self, "menu_terbuka", False):
                self._animasi_tutup_menu()
            self.proses_logout()

        self.btn_menu_logout = ctk.CTkButton(
            self.panel_menu, text="🚪  Logout", fg_color=theme.T["DANGER_BG"], border_width=1,
            border_color=theme.T["DANGER_BORDER"], text_color=theme.T["DANGER_TEXT"], hover_color=theme.T["BG_HOVER"],
            font=self._get_font(size=12, weight="bold"), height=34, anchor="w",
            command=_klik_logout_dari_menu
        )
        self.btn_menu_logout.pack(fill="x", padx=14, pady=(2, 6))

        # === PANEL SLIDE DRAWER SAMPING SIDEBAR (REMOTE MASAL & FORM TAMBAH/UPDATE TOKO) ===
        self.drawer_aktif = None
        self.drawer_form_mode = None
        self.drawer_lebar = 640
        self.drawer_x = -640
        self._drawer_anim_token = 0
        self._panel_remote_masal = None
        self._panel_store_form = None
        self.panel_side_drawer = ctk.CTkFrame(
            self, width=self.drawer_lebar, fg_color=theme.T["BG_SURFACE"],
            corner_radius=0, border_width=2, border_color=self.COLOR_ACCENT
        )
        self.panel_side_drawer.pack_propagate(False)
        self._drawer_inner = ctk.CTkFrame(self.panel_side_drawer, fg_color="transparent")
        self._drawer_inner.pack(fill="both", expand=True, padx=2, pady=(2, 62))

        self.lebar_kanan = 400 
        self.offset_kanan = self.lebar_kanan + 20 
        self.kanan_terbuka = False
        self.current_modul = None 

        self.panel_kanan = ctk.CTkFrame(self, width=self.lebar_kanan, fg_color=theme.T["BG_SURFACE"], corner_radius=8, border_width=2, border_color=self.COLOR_ACCENT)
        self.panel_kanan.place(relx=1.0, x=self.offset_kanan, y=65, relheight=0.88, anchor="ne") 
        self.panel_kanan.pack_propagate(False)
        self.panel_kanan_konten = ctk.CTkFrame(self.panel_kanan, fg_color="transparent")
        self.panel_kanan_konten.pack(fill="both", expand=True, padx=5, pady=5)

        # Auto-close menu kiri, Remote Toko & Database Smart Assistant saat klik di luar area atau tekan Escape
        self.bind("<Button-1>", self._cek_klik_luar_menu, add="+")
        self.bind("<ButtonRelease-1>", self._selesaikan_tutup_quick_ai_tertunda, add="+")
        self.bind("<Escape>", self._tutup_menu_jika_terbuka, add="+")
        self.bind("<FocusOut>", self._jadwalkan_cek_focus_floating_sa, add="+")
        def _on_root_configure(e):
            if getattr(e, "widget", None) is not self:
                return
            if getattr(self, "_floating_sa_win", None) is not None:
                self._posisikan_floating_sa(self._floating_sa_win)
            if getattr(self, "_floating_db_win", None) is not None:
                self._posisikan_floating_db(self._floating_db_win)
        self.bind("<Configure>", _on_root_configure, add="+")
        self._pasang_resize_grips_frameless()

    def buka_pengaturan(self):
        top = ctk.CTkToplevel(self)
        top.title("Pengaturan Sistem")
        w_w, w_h = 980, 780
        self.posisikan_popup_samping_compact(top, w_w, w_h)
        top.minsize(880, 620)
        top.configure(fg_color=theme.T["BG_MAIN"])
        top.attributes("-topmost", True)
        top.grab_set()

        # === HEADER ATAS (TETAP) ===
        header_cfg = ctk.CTkFrame(top, fg_color=theme.T["BG_CARD"], corner_radius=0, height=52)
        header_cfg.pack(fill="x", side="top")
        header_cfg.pack_propagate(False)
        ctk.CTkLabel(
            header_cfg, text="⚙  KONFIGURASI SISTEM",
            font=ctk.CTkFont(size=15, weight="bold"), text_color=theme.T["ACCENT_TEXT"]
        ).pack(side="left", padx=18, pady=12)

        # === BAR TAB 2 MENU (RADAR & NODE | BOT MATA ELANG) ===
        tab_bar = ctk.CTkFrame(top, fg_color=theme.T["BG_SURFACE"], corner_radius=0, height=44)
        tab_bar.pack(fill="x", side="top")
        tab_bar.pack_propagate(False)

        tab_bar_inner = ctk.CTkFrame(tab_bar, fg_color="transparent")
        tab_bar_inner.pack(side="left", padx=16, pady=6)

        btn_tab_radar = ctk.CTkButton(
            tab_bar_inner, text="📡  RADAR & NODE", width=180, height=30,
            font=ctk.CTkFont(size=12, weight="bold"), corner_radius=6
        )
        btn_tab_radar.pack(side="left", padx=(0, 8))

        btn_tab_bot = ctk.CTkButton(
            tab_bar_inner, text="🦅  BOT MATA ELANG", width=185, height=30,
            font=ctk.CTkFont(size=12, weight="bold"), corner_radius=6
        )
        btn_tab_bot.pack(side="left")

        btn_cfg_sql_pw = ctk.CTkButton(
            tab_bar_inner, text="⚙", width=34, height=30,
            fg_color=theme.T["BG_ELEVATED"], text_color=theme.T["WARNING_TEXT"], hover_color=theme.T["BG_HOVER"],
            border_width=1, border_color=theme.T["BORDER_DEFAULT"],
            font=ctk.CTkFont(size=14, weight="bold"), corner_radius=6,
            command=lambda: self.buka_setting_password_sql(parent_win=top)
        )
        btn_cfg_sql_pw.pack(side="left", padx=(8, 0))


        # === FOOTER BAWAH (SELALU TERKUNCI DI BAWAH) ===
        footer_cfg = ctk.CTkFrame(top, fg_color=theme.T["BG_CARD"], corner_radius=0, height=56)
        footer_cfg.pack(fill="x", side="bottom")
        footer_cfg.pack_propagate(False)

        footer_inner = ctk.CTkFrame(footer_cfg, fg_color="transparent")
        footer_inner.pack(fill="both", expand=True, padx=16, pady=10)

        btn_reset_radar = ctk.CTkButton(
            footer_inner, text="↺ Reset Default Radar", width=156, height=34,
            fg_color=theme.T["BG_ELEVATED"], text_color=theme.T["WARNING_TEXT"], hover_color=theme.T["BG_HOVER"],
            border_width=1, border_color=theme.T["BORDER_DEFAULT"],
            font=ctk.CTkFont(size=11, weight="bold")
        )
        btn_reset_radar.pack(side="left")

        ctk.CTkButton(
            footer_inner, text="💾  TERAPKAN PERUBAHAN", width=190, height=34,
            fg_color=theme.T["SUCCESS"], text_color=theme.T["TEXT_ON_SOLID"], hover_color=theme.T["SUCCESS_HOVER"],
            font=ctk.CTkFont(size=12, weight="bold"),
            command=lambda: self.simpan_pengaturan(top)
        ).pack(side="right", padx=(8, 0))

        ctk.CTkButton(
            footer_inner, text="BATAL", width=96, height=34,
            fg_color="transparent", border_width=1, border_color=theme.T["BORDER_DEFAULT"],
            text_color=theme.T["TEXT_PRIMARY"], hover_color=theme.T["BG_HOVER"],
            font=ctk.CTkFont(size=11, weight="bold"),
            command=top.destroy
        ).pack(side="right")

        # === BODY CONTAINER UNTUK 2 TAB ===
        body_wrap = ctk.CTkFrame(top, fg_color="transparent")
        body_wrap.pack(fill="both", expand=True, padx=12, pady=8)

        tab_radar_scroll = ctk.CTkScrollableFrame(body_wrap, fg_color="transparent")
        tab_bot_scroll = ctk.CTkScrollableFrame(body_wrap, fg_color="transparent")

        def pilih_tab_cfg(nama_tab):
            tab_radar_scroll.pack_forget()
            tab_bot_scroll.pack_forget()
            if nama_tab == "bot":
                tab_bot_scroll.pack(fill="both", expand=True)
                btn_tab_radar.configure(fg_color="transparent", text_color=theme.T["TEXT_MUTED"], hover_color=theme.T["BG_HOVER"], border_width=1, border_color=theme.T["BORDER_DEFAULT"])
                btn_tab_bot.configure(fg_color=theme.T["WARNING"], text_color=theme.T["TEXT_ON_SOLID"], hover_color=theme.T["WARNING_HOVER"], border_width=0)
            else:
                tab_radar_scroll.pack(fill="both", expand=True)
                btn_tab_radar.configure(fg_color=theme.T["ACCENT"], text_color=theme.T["TEXT_ON_SOLID"], hover_color=theme.T["ACCENT_HOVER"], border_width=0)
                btn_tab_bot.configure(fg_color="transparent", text_color=theme.T["TEXT_MUTED"], hover_color=theme.T["BG_HOVER"], border_width=1, border_color=theme.T["BORDER_DEFAULT"])

        btn_tab_radar.configure(command=lambda: pilih_tab_cfg("radar"))
        btn_tab_bot.configure(command=lambda: pilih_tab_cfg("bot"))

        # =====================================================================
        # TAB 1: RADAR & NODE
        # =====================================================================
        top_grid = ctk.CTkFrame(tab_radar_scroll, fg_color="transparent")
        top_grid.pack(fill="x", pady=(0, 10))
        top_grid.columnconfigure(0, weight=1, uniform="cfg_top2")
        top_grid.columnconfigure(1, weight=1, uniform="cfg_top2")

        # --- BOX 1: PERFORMA & KONTROL RADAR ---
        box_perf = ctk.CTkFrame(top_grid, fg_color=theme.T["BG_SURFACE"], corner_radius=8, border_width=1, border_color=theme.T["BORDER_SUBTLE"])
        box_perf.grid(row=0, column=0, sticky="nsew", padx=(0, 6))

        ctk.CTkLabel(
            box_perf, text="1. PERFORMA & KONTROL RADAR",
            font=ctk.CTkFont(size=12, weight="bold"), text_color=theme.T["ACCENT_TEXT"]
        ).pack(anchor="w", padx=12, pady=(10, 6))

        r_tahan = ctk.CTkFrame(box_perf, fg_color="transparent")
        r_tahan.pack(fill="x", padx=12, pady=3)
        ctk.CTkLabel(r_tahan, text="Tahan Kartu OPEN:", width=140, anchor="w", font=ctk.CTkFont(size=11, weight="bold")).pack(side="left")
        self.entry_auto_skip = ctk.CTkEntry(r_tahan, width=70, height=28, justify="center")
        self.entry_auto_skip.insert(0, str(self.config_data.get("auto_skip_detik", 180)))
        self.entry_auto_skip.pack(side="left", padx=(4, 6))
        ctk.CTkLabel(r_tahan, text="dtk (sblm auto-skip)", font=ctk.CTkFont(size=10), text_color=theme.T["TEXT_MUTED"]).pack(side="left")

        r_to = ctk.CTkFrame(box_perf, fg_color="transparent")
        r_to.pack(fill="x", padx=12, pady=3)
        ctk.CTkLabel(r_to, text="Timeout Ekstrak CO:", width=140, anchor="w", font=ctk.CTkFont(size=11, weight="bold")).pack(side="left")
        self.entry_timeout_ekstrak = ctk.CTkEntry(r_to, width=70, height=28, justify="center")
        self.entry_timeout_ekstrak.insert(0, str(self.get_timeout_ekstrak_detik()))
        self.entry_timeout_ekstrak.pack(side="left", padx=(4, 6))
        ctk.CTkLabel(r_to, text="dtk (15 normal / 180 lemot)", font=ctk.CTkFont(size=10), text_color=theme.T["TEXT_MUTED"]).pack(side="left")

        r_pg = ctk.CTkFrame(box_perf, fg_color="transparent")
        r_pg.pack(fill="x", padx=12, pady=3)
        ctk.CTkLabel(r_pg, text="Maks. Pagination:", width=140, anchor="w", font=ctk.CTkFont(size=11, weight="bold")).pack(side="left")
        self.entry_max_pages = ctk.CTkEntry(r_pg, width=70, height=28, justify="center")
        self.entry_max_pages.insert(0, str(self.get_max_pages_open()))
        self.entry_max_pages.pack(side="left", padx=(4, 6))
        ctk.CTkLabel(r_pg, text="halaman OPEN (1–30)", font=ctk.CTkFont(size=10), text_color=theme.T["TEXT_MUTED"]).pack(side="left")

        r_poll = ctk.CTkFrame(box_perf, fg_color="transparent")
        r_poll.pack(fill="x", padx=12, pady=(6, 2))
        ctk.CTkLabel(r_poll, text="Preset Polling:", width=140, anchor="w", font=ctk.CTkFont(size=11, weight="bold")).pack(side="left")

        preset_map_ui = {"cepat": "Cepat", "seimbang": "Seimbang", "hemat": "Hemat"}
        self.var_polling_preset = ctk.StringVar(value=preset_map_ui.get(self.get_polling_preset(), "Seimbang"))
        lbl_poll_info = ctk.CTkLabel(
            box_perf, text=f"└─ {self.get_polling_intervals()['label']}",
            font=ctk.CTkFont(size=10), text_color=theme.T["INFO_TEXT"], anchor="w"
        )

        def on_preset_change(val_lbl):
            kode = str(val_lbl or "Seimbang").strip().lower()
            lbl_poll_info.configure(text=f"└─ {self.get_polling_intervals(kode)['label']}")

        seg_poll = ctk.CTkSegmentedButton(
            r_poll, values=["Cepat", "Seimbang", "Hemat"],
            variable=self.var_polling_preset, command=on_preset_change,
            height=28, selected_color=self.COLOR_ACCENT, selected_hover_color=theme.T["ACCENT_HOVER"],
            text_color=theme.T["TEXT_PRIMARY"], font=ctk.CTkFont(size=11, weight="bold")
        )
        seg_poll.pack(side="left", fill="x", expand=True, padx=(4, 0))
        lbl_poll_info.pack(fill="x", padx=(156, 12), pady=(0, 6))

        self.var_antre_per_ip = ctk.BooleanVar(value=self.is_antre_per_ip())
        ctk.CTkCheckBox(
            box_perf,
            text="Antre Gantian per IP Server (1 Req/IP, stabil saat lemot)",
            variable=self.var_antre_per_ip,
            text_color=theme.T["WARNING_TEXT"],
            font=ctk.CTkFont(size=11, weight="bold")
        ).pack(anchor="w", padx=12, pady=(2, 4))

        row_ui_opts = ctk.CTkFrame(box_perf, fg_color="transparent")
        row_ui_opts.pack(fill="x", padx=12, pady=(2, 10))

        self.var_cfg_notif_popup = ctk.BooleanVar(value=bool(getattr(self, "notif_aktif", True)))
        ctk.CTkCheckBox(
            row_ui_opts,
            text="Pop-up Notif",
            variable=self.var_cfg_notif_popup,
            text_color=theme.T["TEXT_SECONDARY"],
            checkbox_width=18, checkbox_height=18,
            font=ctk.CTkFont(size=11, weight="bold")
        ).pack(side="left", padx=(0, 10))

        self.var_cfg_animasi_kartu = ctk.BooleanVar(value=self.is_animasi_kartu_aktif())
        ctk.CTkCheckBox(
            row_ui_opts,
            text="Animasi Kartu",
            variable=self.var_cfg_animasi_kartu,
            text_color=theme.T["SUCCESS_TEXT"],
            checkbox_width=18, checkbox_height=18,
            font=ctk.CTkFont(size=11, weight="bold")
        ).pack(side="left", padx=(0, 10))

        self.var_cfg_mode_notepad = ctk.BooleanVar(value=self.is_mode_notepad_aktif())
        ctk.CTkCheckBox(
            row_ui_opts,
            text="Stealth",
            variable=self.var_cfg_mode_notepad,
            text_color=theme.T["ACCENT_TEXT"],
            checkbox_width=18, checkbox_height=18,
            font=ctk.CTkFont(size=11, weight="bold")
        ).pack(side="left")

        box_stealth_txt = ctk.CTkFrame(box_perf, fg_color="transparent")
        box_stealth_txt.pack(fill="x", padx=12, pady=(0, 8))
        ctk.CTkLabel(
            box_stealth_txt, text="Teks Bawah Stealth (opsional):",
            font=ctk.CTkFont(size=10, weight="bold"), text_color=theme.T["TEXT_MUTED"], anchor="w"
        ).pack(fill="x", pady=(0, 2))
        self.txt_cfg_stealth_text = ctk.CTkTextbox(
            box_stealth_txt, height=54, font=ctk.CTkFont(family="Consolas", size=11),
            fg_color=theme.T["BG_INPUT"], text_color=theme.T["TEXT_PRIMARY"], border_width=1, border_color=theme.T["BORDER_SUBTLE"]
        )
        self.txt_cfg_stealth_text.pack(fill="x")
        if self.get_stealth_custom_text():
            self.txt_cfg_stealth_text.insert("1.0", self.get_stealth_custom_text())

        # --- BOX 2: SERVER HEALTH (WL / BL) & AUTO-RELEASE ---
        box_health = ctk.CTkFrame(top_grid, fg_color=theme.T["BG_SURFACE"], corner_radius=8, border_width=1, border_color=theme.T["BORDER_SUBTLE"])
        box_health.grid(row=0, column=1, sticky="nsew", padx=(6, 0))

        ctk.CTkLabel(
            box_health, text="2. SERVER HEALTH (WL / BL) & AUTO-RELEASE",
            font=ctk.CTkFont(size=12, weight="bold"), text_color=theme.T["SUCCESS_TEXT"]
        ).pack(anchor="w", padx=12, pady=(10, 6))

        self.var_auto_failover = ctk.BooleanVar(value=self.is_link_auto_failover())
        ctk.CTkCheckBox(
            box_health,
            text="Auto-Failover ke Server Whitelist saat link Blacklist",
            variable=self.var_auto_failover,
            text_color=theme.T["TEXT_SECONDARY"],
            font=ctk.CTkFont(size=11, weight="bold")
        ).pack(anchor="w", padx=12, pady=(2, 6))

        r_bl1 = ctk.CTkFrame(box_health, fg_color="transparent")
        r_bl1.pack(fill="x", padx=12, pady=3)
        ctk.CTkLabel(r_bl1, text="Batas Gagal → BL:", width=140, anchor="w", font=ctk.CTkFont(size=11, weight="bold")).pack(side="left")
        self.entry_bl_fail = ctk.CTkEntry(r_bl1, width=65, height=28, justify="center")
        self.entry_bl_fail.insert(0, str(self.get_link_blacklist_fail_threshold()))
        self.entry_bl_fail.pack(side="left", padx=(4, 6))
        ctk.CTkLabel(r_bl1, text="kali gagal beruntun (1–10)", font=ctk.CTkFont(size=10), text_color=theme.T["TEXT_MUTED"]).pack(side="left")

        r_bl2 = ctk.CTkFrame(box_health, fg_color="transparent")
        r_bl2.pack(fill="x", padx=12, pady=3)
        ctk.CTkLabel(r_bl2, text="Durasi Blacklist:", width=140, anchor="w", font=ctk.CTkFont(size=11, weight="bold")).pack(side="left")
        self.entry_bl_ttl = ctk.CTkEntry(r_bl2, width=65, height=28, justify="center")
        self.entry_bl_ttl.insert(0, str(self.get_link_blacklist_ttl()))
        self.entry_bl_ttl.pack(side="left", padx=(4, 6))
        ctk.CTkLabel(r_bl2, text="detik sblm auto-uji ulang", font=ctk.CTkFont(size=10), text_color=theme.T["TEXT_MUTED"]).pack(side="left")

        ctk.CTkFrame(box_health, fg_color=theme.T["BG_ELEVATED"], height=1).pack(fill="x", padx=12, pady=(8, 6))

        self.var_auto_release = ctk.BooleanVar(value=self.is_auto_release_open())
        ctk.CTkCheckBox(
            box_health,
            text="Auto-Release Kartu OPEN (lepas jika sudah diambil PIC lain)",
            variable=self.var_auto_release,
            text_color=theme.T["TEXT_SECONDARY"],
            font=ctk.CTkFont(size=11, weight="bold")
        ).pack(anchor="w", padx=12, pady=(2, 4))

        r_ar_open = ctk.CTkFrame(box_health, fg_color="transparent")
        r_ar_open.pack(fill="x", padx=12, pady=(2, 10))
        ctk.CTkLabel(r_ar_open, text="└─ Lepas jika hilang:", font=ctk.CTkFont(size=10), text_color=theme.T["TEXT_MUTED"]).pack(side="left", padx=(18, 6))
        self.entry_rel_scans = ctk.CTkEntry(r_ar_open, width=48, height=26, justify="center")
        self.entry_rel_scans.insert(0, str(self.get_auto_release_scans()))
        self.entry_rel_scans.pack(side="left", padx=(0, 4))
        ctk.CTkLabel(r_ar_open, text="x scan  /", font=ctk.CTkFont(size=10), text_color=theme.T["TEXT_MUTED"]).pack(side="left", padx=(0, 6))
        self.entry_rel_detik = ctk.CTkEntry(r_ar_open, width=54, height=26, justify="center")
        self.entry_rel_detik.insert(0, str(self.get_auto_release_detik()))
        self.entry_rel_detik.pack(side="left", padx=(0, 4))
        ctk.CTkLabel(r_ar_open, text="detik", font=ctk.CTkFont(size=10), text_color=theme.T["TEXT_MUTED"]).pack(side="left")

        def aksi_reset_default_radar():
            self.entry_auto_skip.delete(0, "end"); self.entry_auto_skip.insert(0, "180")
            self.entry_timeout_ekstrak.delete(0, "end"); self.entry_timeout_ekstrak.insert(0, "15")
            self.entry_max_pages.delete(0, "end"); self.entry_max_pages.insert(0, "15")
            self.var_polling_preset.set("Seimbang")
            on_preset_change("Seimbang")
            self.var_antre_per_ip.set(False)
            self.var_auto_failover.set(True)
            self.entry_bl_fail.delete(0, "end"); self.entry_bl_fail.insert(0, "2")
            self.entry_bl_ttl.delete(0, "end"); self.entry_bl_ttl.insert(0, "150")
            self.var_auto_release.set(True)
            self.entry_rel_scans.delete(0, "end"); self.entry_rel_scans.insert(0, "3")
            self.entry_rel_detik.delete(0, "end"); self.entry_rel_detik.insert(0, "4.5")
            self.tampilkan_toast_kecil("Parameter radar dikembalikan ke default (klik Terapkan untuk simpan)", 2400, "info")

        btn_reset_radar.configure(command=aksi_reset_default_radar)

        # --- BOX 3: DAFTAR LINK NODE UTAMA (1 - 20) ---
        box_nodes = ctk.CTkFrame(tab_radar_scroll, fg_color=theme.T["BG_SURFACE"], corner_radius=8, border_width=1, border_color=theme.T["BORDER_SUBTLE"])
        box_nodes.pack(fill="x", pady=(0, 10))

        hdr_box3 = ctk.CTkFrame(box_nodes, fg_color="transparent")
        hdr_box3.pack(fill="x", padx=12, pady=(10, 6))
        ctk.CTkLabel(
            hdr_box3, text="3. DAFTAR LINK NODE UTAMA (1 – 20)",
            font=ctk.CTkFont(size=12, weight="bold"), text_color=theme.T["ACCENT_TEXT"]
        ).pack(side="left")
        ctk.CTkLabel(
            hdr_box3, text="⏸ Hijau = ON (Aktif)  •  ▶ Kuning = OFF (Mati / Tidak Login)  •  🔒 Node 10 Tetap Aktif",
            font=ctk.CTkFont(size=10), text_color=theme.T["TEXT_MUTED"]
        ).pack(side="right")

        grid_nodes = ctk.CTkFrame(box_nodes, fg_color="transparent")
        grid_nodes.pack(fill="x", padx=12, pady=(0, 10))
        grid_nodes.columnconfigure(1, weight=1)
        grid_nodes.columnconfigure(4, weight=1)

        ctk.CTkLabel(
            grid_nodes, text="KOLOM KIRI (NODE 1 – 10)",
            font=ctk.CTkFont(size=10, weight="bold"), text_color=theme.T["SUCCESS_TEXT"]
        ).grid(row=0, column=0, columnspan=3, sticky="w", pady=(0, 4))

        hdr_kanan_nodes = ctk.CTkFrame(grid_nodes, fg_color="transparent")
        hdr_kanan_nodes.grid(row=0, column=3, columnspan=3, sticky="ew", padx=(14, 0), pady=(0, 4))
        ctk.CTkLabel(
            hdr_kanan_nodes, text="KOLOM KANAN (NODE 11 – 20)",
            font=ctk.CTkFont(size=10, weight="bold"), text_color=theme.T["ACCENT_TEXT"]
        ).pack(side="left")

        btn_toggle_all_right = ctk.CTkButton(
            hdr_kanan_nodes, text="", width=116, height=22,
            font=ctk.CTkFont(size=9, weight="bold")
        )
        btn_toggle_all_right.pack(side="right")

        self.entry_links = {}
        node_toggle_btns = {}

        def _gaya_btn_node_toggle(btn_w, is_off):
            if not btn_w.winfo_exists():
                return
            if is_off:
                btn_w.configure(
                    text="▶",
                    fg_color=theme.T["WARNING"],
                    text_color=theme.T["TEXT_ON_SOLID"],
                    hover_color=theme.T["WARNING_HOVER"],
                    border_width=1,
                    border_color=theme.T["WARNING_BORDER"]
                )
            else:
                btn_w.configure(
                    text="⏸",
                    fg_color=theme.T["SUCCESS_BG"],
                    text_color=theme.T["SUCCESS_TEXT"],
                    hover_color=theme.T["BG_HOVER"],
                    border_width=1,
                    border_color=theme.T["SUCCESS_BORDER"]
                )

        def _sinkronkan_btn_massal_kanan():
            if not btn_toggle_all_right.winfo_exists():
                return
            disabled_now = self.get_disabled_nodes()
            ada_aktif_kanan = any(
                (n not in disabled_now) and (not self.worker_paused.get(n, False))
                for n in range(11, 21)
            )
            if ada_aktif_kanan:
                btn_toggle_all_right.configure(
                    text="⏸ OFF Semua (11–20)",
                    fg_color=theme.T["DANGER_BG"], text_color=theme.T["DANGER_TEXT"], hover_color=theme.T["DANGER_BG"],
                    border_width=1, border_color=theme.T["DANGER_BORDER"]
                )
            else:
                btn_toggle_all_right.configure(
                    text="▶ ON Semua (11–20)",
                    fg_color=theme.T["SUCCESS_BG"], text_color=theme.T["SUCCESS_TEXT"], hover_color=theme.T["BG_HOVER"],
                    border_width=1, border_color=theme.T["SUCCESS_BORDER"]
                )

        def _aksi_toggle_massal_kanan():
            disabled_now = self.get_disabled_nodes()
            ada_aktif_kanan = any(
                (n not in disabled_now) and (not self.worker_paused.get(n, False))
                for n in range(11, 21)
            )
            target_enable = not ada_aktif_kanan
            for n in range(11, 21):
                self.set_node_enabled(n, enabled=target_enable, save=False)
                b_n = node_toggle_btns.get(n)
                if b_n is not None:
                    _gaya_btn_node_toggle(b_n, not target_enable)
            self._simpan_disabled_nodes(self.get_disabled_nodes())
            _sinkronkan_btn_massal_kanan()
            lbl_st = "diaktifkan (ON)" if target_enable else "dimatikan (OFF)"
            self.tampilkan_toast_kecil(f"Node 11–20 {lbl_st}", 2000, "info")

        btn_toggle_all_right.configure(command=_aksi_toggle_massal_kanan)

        for i in range(1, 11):
            if i == 10:
                lbl_t = "⭐ Node 10 (Master):"
                col_t = self.COLOR_ACCENT
            else:
                lbl_t = f"Node {i}:"
                col_t = "#cdd6f4"
            ctk.CTkLabel(
                grid_nodes, text=lbl_t, width=120, anchor="w", text_color=col_t,
                font=ctk.CTkFont(size=11, weight="bold" if i == 10 else "normal")
            ).grid(row=i, column=0, sticky="w", pady=3, padx=(0, 4))

            ent = ctk.CTkEntry(grid_nodes, height=28)
            ent.insert(0, self.config_data.get(f"tab{i}", ""))
            if i == 10:
                ent.configure(border_color=theme.T["ACCENT_BORDER"])
            ent.grid(row=i, column=1, sticky="ew", pady=3, padx=(0, 4))
            self.entry_links[f"tab{i}"] = ent

            if i == 10:
                ctk.CTkButton(
                    grid_nodes, text="🔒", width=32, height=28,
                    fg_color=theme.T["ACCENT_BG"], text_color=theme.T["ACCENT_TEXT"],
                    border_width=1, border_color=theme.T["ACCENT_BORDER"],
                    font=ctk.CTkFont(size=11, weight="bold"), state="disabled"
                ).grid(row=i, column=2, pady=3, padx=(0, 4))
            else:
                is_off_i = bool(self.worker_paused.get(i, False) or self.is_node_disabled(i))
                btn_tg = ctk.CTkButton(
                    grid_nodes, text="▶" if is_off_i else "⏸",
                    width=32, height=28, font=ctk.CTkFont(size=11, weight="bold")
                )
                _gaya_btn_node_toggle(btn_tg, is_off_i)

                def _aksi_tg_kiri(t_id=i, b_ref=btn_tg):
                    paused_after = self.toggle_pause_worker_dinamis(t_id)
                    _gaya_btn_node_toggle(b_ref, paused_after)
                    self.tampilkan_toast_kecil(f"Node {t_id} {'OFF (dinonaktifkan)' if paused_after else 'ON (diaktifkan)'}", 1800, "info")

                btn_tg.configure(command=_aksi_tg_kiri)
                btn_tg.grid(row=i, column=2, pady=3, padx=(0, 4))
                node_toggle_btns[i] = btn_tg

        for i in range(11, 21):
            row_idx = i - 10
            lbl_t = f"Node {i}:"
            ctk.CTkLabel(
                grid_nodes, text=lbl_t, width=68, anchor="w", text_color=theme.T["TEXT_SECONDARY"],
                font=ctk.CTkFont(size=11)
            ).grid(row=row_idx, column=3, sticky="w", pady=3, padx=(14, 4))

            ent = ctk.CTkEntry(grid_nodes, height=28)
            ent.insert(0, self.config_data.get(f"tab{i}", ""))
            ent.grid(row=row_idx, column=4, sticky="ew", pady=3, padx=(0, 4))
            self.entry_links[f"tab{i}"] = ent

            is_off_i = bool(self.worker_paused.get(i, False) or self.is_node_disabled(i))
            btn_tg = ctk.CTkButton(
                grid_nodes, text="▶" if is_off_i else "⏸",
                width=32, height=28, font=ctk.CTkFont(size=11, weight="bold")
            )
            _gaya_btn_node_toggle(btn_tg, is_off_i)

            def _aksi_tg_kanan(t_id=i, b_ref=btn_tg):
                paused_after = self.toggle_pause_worker_dinamis(t_id)
                _gaya_btn_node_toggle(b_ref, paused_after)
                _sinkronkan_btn_massal_kanan()
                self.tampilkan_toast_kecil(f"Node {t_id} {'OFF (dinonaktifkan)' if paused_after else 'ON (diaktifkan)'}", 1800, "info")

            btn_tg.configure(command=_aksi_tg_kanan)
            btn_tg.grid(row=row_idx, column=5, pady=3)
            node_toggle_btns[i] = btn_tg

        _sinkronkan_btn_massal_kanan()

        # --- BOX 4: NODE DINAMIS TAMBAHAN (21+) ---
        box_dyn = ctk.CTkFrame(tab_radar_scroll, fg_color=theme.T["BG_SURFACE"], corner_radius=8, border_width=1, border_color=theme.T["BORDER_SUBTLE"])
        box_dyn.pack(fill="x", pady=(0, 8))

        hdr_dyn = ctk.CTkFrame(box_dyn, fg_color="transparent")
        hdr_dyn.pack(fill="x", padx=12, pady=(10, 6))
        ctk.CTkLabel(
            hdr_dyn, text="4. NODE DINAMIS TAMBAHAN (21+)",
            font=ctk.CTkFont(size=12, weight="bold"), text_color=theme.T["SUCCESS_TEXT"]
        ).pack(side="left")

        btn_add_dyn = ctk.CTkButton(
            hdr_dyn, text="➕ Tambah Node", width=118, height=26,
            fg_color=theme.T["SUCCESS"], text_color=theme.T["TEXT_ON_SOLID"], hover_color=theme.T["SUCCESS_HOVER"],
            font=ctk.CTkFont(size=10, weight="bold")
        )
        btn_add_dyn.pack(side="right")

        list_dyn_frame = ctk.CTkFrame(box_dyn, fg_color="transparent")
        list_dyn_frame.pack(fill="x", padx=12, pady=(0, 10))

        def render_dynamic_nodes_ui():
            if not list_dyn_frame.winfo_exists():
                return
            for w in list_dyn_frame.winfo_children():
                w.destroy()
            for k in list(self.entry_links.keys()):
                if k.startswith("tab") and k[3:].isdigit() and int(k[3:]) > 20:
                    self.entry_links.pop(k, None)

            dyn_ids = sorted({
                int(k[3:]) for k in self.config_data.keys()
                if k.startswith("tab") and k[3:].isdigit() and int(k[3:]) > 20 and str(self.config_data.get(k, "")).strip()
            } | {
                tid for tid in self.hasil_worker.keys() if tid > 20
            })

            if not dyn_ids:
                ctk.CTkLabel(
                    list_dyn_frame,
                    text="Belum ada node dinamis tambahan (21+). Klik '➕ Tambah Node' di kanan atas untuk menambah worker OPEN baru.",
                    font=ctk.CTkFont(size=10), text_color=theme.T["TEXT_MUTED"], anchor="w"
                ).pack(fill="x", pady=4)
                return

            for tid in dyn_ids:
                row_d = ctk.CTkFrame(list_dyn_frame, fg_color=theme.T["BG_INPUT"], corner_radius=6, border_width=1, border_color=theme.T["BORDER_SUBTLE"])
                row_d.pack(fill="x", pady=3)

                ctk.CTkLabel(
                    row_d, text=f"Node {tid}:", width=74, anchor="w",
                    font=ctk.CTkFont(size=11, weight="bold"), text_color=theme.T["SUCCESS_TEXT"]
                ).pack(side="left", padx=(8, 4), pady=6)

                ent_d = ctk.CTkEntry(row_d, height=28)
                ent_d.insert(0, str(self.config_data.get(f"tab{tid}", "") or ""))
                ent_d.pack(side="left", fill="x", expand=True, padx=(0, 6), pady=6)
                self.entry_links[f"tab{tid}"] = ent_d

                is_p = bool(self.worker_paused.get(tid, False) or self.is_node_disabled(tid))
                btn_p = ctk.CTkButton(
                    row_d,
                    text="▶" if is_p else "⏸",
                    width=32, height=28,
                    font=ctk.CTkFont(size=11, weight="bold")
                )
                _gaya_btn_node_toggle(btn_p, is_p)

                def aksi_pause_dyn(t_id=tid, b_ref=btn_p):
                    paused_after = self.toggle_pause_worker_dinamis(t_id)
                    _gaya_btn_node_toggle(b_ref, paused_after)
                    st_lbl = "OFF (dinonaktifkan)" if paused_after else "ON (diaktifkan)"
                    self.tampilkan_toast_kecil(f"Node {t_id} {st_lbl}", 1800, "info")

                btn_p.configure(command=aksi_pause_dyn)
                btn_p.pack(side="left", padx=(0, 4), pady=6)

                def aksi_hapus_dyn(t_id=tid):
                    if not messagebox.askyesno("Hapus Node Dinamis", f"Yakin ingin menghentikan dan menghapus Node {t_id} secara permanen?", parent=top):
                        return
                    self.hapus_worker_dinamis(t_id)
                    render_dynamic_nodes_ui()
                    self.tampilkan_toast_kecil(f"Node {t_id} dihapus", 2000, "warning")

                ctk.CTkButton(
                    row_d, text="🗑 Hapus", width=72, height=28,
                    fg_color=theme.T["DANGER_BG"], text_color=theme.T["DANGER_TEXT"], hover_color=theme.T["DANGER_BG"],
                    font=ctk.CTkFont(size=10, weight="bold"),
                    command=aksi_hapus_dyn
                ).pack(side="right", padx=(0, 8), pady=6)

        btn_add_dyn.configure(
            command=lambda: self.tampilkan_popup_tambah_node(parent_win=top, on_added=lambda _id, _u: render_dynamic_nodes_ui())
        )
        render_dynamic_nodes_ui()

        # =====================================================================
        # TAB 2: BOT MATA ELANG & AUTO RESOLVED
        # =====================================================================
        box_bot_global = ctk.CTkFrame(tab_bot_scroll, fg_color=theme.T["BG_SURFACE"], corner_radius=8, border_width=1, border_color=theme.T["BORDER_SUBTLE"])
        box_bot_global.pack(fill="x", pady=(0, 10))

        row_global_inner = ctk.CTkFrame(box_bot_global, fg_color="transparent")
        row_global_inner.pack(fill="x", padx=12, pady=10)

        self.var_toko_g = ctk.BooleanVar(value=self.config_data.get("filter_toko_g", True))
        ctk.CTkCheckBox(
            row_global_inner, text="Blokir Toko G (Abaikan)",
            variable=self.var_toko_g, text_color=theme.T["DANGER_TEXT"],
            font=ctk.CTkFont(size=12, weight="bold")
        ).pack(side="left")

        self.var_limit_aktif = ctk.BooleanVar(value=self.config_data.get("limit_bot_aktif", False))
        frame_limit = ctk.CTkFrame(row_global_inner, fg_color="transparent")
        frame_limit.pack(side="right")

        ctk.CTkCheckBox(
            frame_limit, text="Limit Bot:", variable=self.var_limit_aktif,
            text_color=theme.T["SUCCESS_TEXT"], font=ctk.CTkFont(size=12, weight="bold")
        ).pack(side="left", padx=(0, 8))

        def ubah_limit(val):
            try:
                curr = int(self.ent_limit.get())
                new_val = max(0, curr + val)
                self.ent_limit.delete(0, "end")
                self.ent_limit.insert(0, str(new_val))
            except Exception:
                self.ent_limit.delete(0, "end")
                self.ent_limit.insert(0, "0")

        ctk.CTkButton(frame_limit, text="▼", width=28, height=28, fg_color=theme.T["BG_ELEVATED"], hover_color=theme.T["BG_HOVER"], command=lambda: ubah_limit(-1)).pack(side="left", padx=(0, 2))
        self.ent_limit = ctk.CTkEntry(frame_limit, width=48, height=28, justify="center", font=ctk.CTkFont(weight="bold"))
        self.ent_limit.insert(0, str(self.config_data.get("limit_bot_target", 20)))
        self.ent_limit.pack(side="left")
        ctk.CTkButton(frame_limit, text="▲", width=28, height=28, fg_color=theme.T["BG_ELEVATED"], hover_color=theme.T["BG_HOVER"], command=lambda: ubah_limit(1)).pack(side="left", padx=(2, 10))
        ctk.CTkButton(
            frame_limit, text="🔄 Reset", width=66, height=28,
            fg_color=theme.T["DANGER"], text_color=theme.T["TEXT_ON_SOLID"], hover_color=theme.T["DANGER"],
            font=ctk.CTkFont(size=11, weight="bold"),
            command=lambda: (self.ent_limit.delete(0, "end"), self.ent_limit.insert(0, "0"))
        ).pack(side="left")

        # --- 1. PRODMAST ---
        self.var_prodmast = ctk.BooleanVar(value=self.config_data.get("auto_prodmast", False))
        self.var_ar_prodmast = ctk.BooleanVar(value=self.config_data.get("ar_prodmast_aktif", False))

        frame_prod = ctk.CTkFrame(tab_bot_scroll, fg_color=theme.T["BG_CARD"], corner_radius=8, border_width=1, border_color=theme.T["BORDER_SUBTLE"])
        frame_prod.pack(fill="x", pady=6)

        row1_prod = ctk.CTkFrame(frame_prod, fg_color="transparent")
        row1_prod.pack(fill="x", padx=12, pady=8)
        ctk.CTkCheckBox(row1_prod, text="Auto-Ambil Prodmast", variable=self.var_prodmast, text_color=theme.T["SUCCESS_TEXT"], font=ctk.CTkFont(weight="bold")).pack(side="left")
        ctk.CTkCheckBox(row1_prod, text="Auto Resolved", variable=self.var_ar_prodmast, text_color=theme.T["INFO_TEXT"]).pack(side="right")

        row2_prod = ctk.CTkFrame(frame_prod, fg_color="transparent")
        row2_prod.pack(fill="x", padx=12, pady=(0, 10))
        ctk.CTkLabel(row2_prod, text="Jeda:").pack(side="left")
        self.ent_prod_m = ctk.CTkEntry(row2_prod, width=42, height=26); self.ent_prod_m.insert(0, self.config_data.get("ar_prodmast_menit", "0")); self.ent_prod_m.pack(side="left", padx=3)
        ctk.CTkLabel(row2_prod, text="m").pack(side="left")
        self.ent_prod_d = ctk.CTkEntry(row2_prod, width=42, height=26); self.ent_prod_d.insert(0, self.config_data.get("ar_prodmast_detik", "0")); self.ent_prod_d.pack(side="left", padx=3)
        ctk.CTkLabel(row2_prod, text="s").pack(side="left", padx=(0, 12))
        self.txt_prod_tpl = ctk.CTkTextbox(row2_prod, height=46)
        self.txt_prod_tpl.insert("1.0", self.config_data.get("ar_prodmast_template", ""))
        self.txt_prod_tpl.pack(side="left", fill="x", expand=True)

        # --- 2. TARGET VIP ---
        self.var_vip = ctk.BooleanVar(value=self.config_data.get("auto_vip", False))
        self.var_ar_vip = ctk.BooleanVar(value=self.config_data.get("ar_vip_aktif", False))

        frame_vip = ctk.CTkFrame(tab_bot_scroll, fg_color=theme.T["BG_CARD"], corner_radius=8, border_width=1, border_color=theme.T["BORDER_SUBTLE"])
        frame_vip.pack(fill="x", pady=6)

        row1_vip = ctk.CTkFrame(frame_vip, fg_color="transparent")
        row1_vip.pack(fill="x", padx=12, pady=(8, 4))
        ctk.CTkCheckBox(row1_vip, text="Target VIP:", variable=self.var_vip, text_color=theme.T["DANGER_TEXT"], font=ctk.CTkFont(weight="bold")).pack(side="left", padx=(0, 10))
        self.ent_vip = ctk.CTkEntry(row1_vip, placeholder_text="anak, posmain, koneksi")
        self.ent_vip.insert(0, self.config_data.get("vip_keywords", ""))
        self.ent_vip.pack(side="left", fill="x", expand=True)
        ctk.CTkCheckBox(row1_vip, text="Auto Resolved", variable=self.var_ar_vip, text_color=theme.T["INFO_TEXT"]).pack(side="right", padx=(15, 0))

        row_exc_vip = ctk.CTkFrame(frame_vip, fg_color="transparent")
        row_exc_vip.pack(fill="x", padx=12, pady=(0, 8))
        ctk.CTkLabel(row_exc_vip, text="Pengecualian:", text_color=theme.T["TEXT_MUTED"], font=ctk.CTkFont(weight="bold")).pack(side="left", padx=(0, 10))
        self.ent_vip_neg = ctk.CTkEntry(row_exc_vip, placeholder_text="induk, pc, mati")
        self.ent_vip_neg.insert(0, self.config_data.get("vip_negatives", ""))
        self.ent_vip_neg.pack(side="left", fill="x", expand=True)
        ctk.CTkLabel(row_exc_vip, text="*VIP Butuh min. 2 kata target cocok", text_color=theme.T["DANGER_TEXT"], font=ctk.CTkFont(size=10, slant="italic")).pack(side="right", padx=(10, 0))

        row2_vip = ctk.CTkFrame(frame_vip, fg_color="transparent")
        row2_vip.pack(fill="x", padx=12, pady=(0, 10))
        ctk.CTkLabel(row2_vip, text="Jeda:").pack(side="left")
        self.ent_vip_m = ctk.CTkEntry(row2_vip, width=42, height=26); self.ent_vip_m.insert(0, self.config_data.get("ar_vip_menit", "0")); self.ent_vip_m.pack(side="left", padx=3)
        ctk.CTkLabel(row2_vip, text="m").pack(side="left")
        self.ent_vip_d = ctk.CTkEntry(row2_vip, width=42, height=26); self.ent_vip_d.insert(0, self.config_data.get("ar_vip_detik", "0")); self.ent_vip_d.pack(side="left", padx=3)
        ctk.CTkLabel(row2_vip, text="s").pack(side="left", padx=(0, 12))
        self.txt_vip_tpl = ctk.CTkTextbox(row2_vip, height=46)
        self.txt_vip_tpl.insert("1.0", self.config_data.get("ar_vip_template", ""))
        self.txt_vip_tpl.pack(side="left", fill="x", expand=True)

        # --- 3. TARGET BIASA ---
        self.var_biasa = ctk.BooleanVar(value=self.config_data.get("auto_biasa", False))
        self.var_ar_biasa = ctk.BooleanVar(value=self.config_data.get("ar_biasa_aktif", False))

        frame_biasa = ctk.CTkFrame(tab_bot_scroll, fg_color=theme.T["BG_CARD"], corner_radius=8, border_width=1, border_color=theme.T["BORDER_SUBTLE"])
        frame_biasa.pack(fill="x", pady=6)

        row1_biasa = ctk.CTkFrame(frame_biasa, fg_color="transparent")
        row1_biasa.pack(fill="x", padx=12, pady=(8, 4))
        ctk.CTkCheckBox(row1_biasa, text="Target Biasa:", variable=self.var_biasa, text_color=theme.T["ACCENT_TEXT"], font=ctk.CTkFont(weight="bold")).pack(side="left", padx=(0, 10))
        self.ent_target = ctk.CTkEntry(row1_biasa, placeholder_text="error, mati")
        self.ent_target.insert(0, self.config_data.get("target_keywords", ""))
        self.ent_target.pack(side="left", fill="x", expand=True)
        ctk.CTkCheckBox(row1_biasa, text="Auto Resolved", variable=self.var_ar_biasa, text_color=theme.T["INFO_TEXT"]).pack(side="right", padx=(15, 0))

        row_exc_biasa = ctk.CTkFrame(frame_biasa, fg_color="transparent")
        row_exc_biasa.pack(fill="x", padx=12, pady=(0, 8))
        ctk.CTkLabel(row_exc_biasa, text="Pengecualian:", text_color=theme.T["TEXT_MUTED"], font=ctk.CTkFont(weight="bold")).pack(side="left", padx=(0, 10))
        self.ent_biasa_neg = ctk.CTkEntry(row_exc_biasa, placeholder_text="kasir, induk")
        self.ent_biasa_neg.insert(0, self.config_data.get("target_negatives", ""))
        self.ent_biasa_neg.pack(side="left", fill="x", expand=True)

        row2_biasa = ctk.CTkFrame(frame_biasa, fg_color="transparent")
        row2_biasa.pack(fill="x", padx=12, pady=(0, 10))
        ctk.CTkLabel(row2_biasa, text="Jeda:").pack(side="left")
        self.ent_biasa_m = ctk.CTkEntry(row2_biasa, width=42, height=26); self.ent_biasa_m.insert(0, self.config_data.get("ar_biasa_menit", "0")); self.ent_biasa_m.pack(side="left", padx=3)
        ctk.CTkLabel(row2_biasa, text="m").pack(side="left")
        self.ent_biasa_d = ctk.CTkEntry(row2_biasa, width=42, height=26); self.ent_biasa_d.insert(0, self.config_data.get("ar_biasa_detik", "0")); self.ent_biasa_d.pack(side="left", padx=3)
        ctk.CTkLabel(row2_biasa, text="s").pack(side="left", padx=(0, 12))
        self.txt_biasa_tpl = ctk.CTkTextbox(row2_biasa, height=46)
        self.txt_biasa_tpl.insert("1.0", self.config_data.get("ar_biasa_template", ""))
        self.txt_biasa_tpl.pack(side="left", fill="x", expand=True)

        # --- 4. TARGET SPESIFIK KUSTOM ---
        hdr_custom = ctk.CTkFrame(tab_bot_scroll, fg_color="transparent")
        hdr_custom.pack(fill="x", pady=(10, 4))
        ctk.CTkLabel(
            hdr_custom, text="TARGET SPESIFIK KUSTOM",
            font=ctk.CTkFont(size=12, weight="bold"), text_color=theme.T["ACCENT_TEXT"]
        ).pack(side="left")
        self.btn_tambah_target = ctk.CTkButton(
            hdr_custom, text="➕ TAMBAH TARGET LAIN", height=28,
            fg_color=theme.T["BG_ELEVATED"], text_color=theme.T["ACCENT_TEXT"], hover_color=theme.T["BG_HOVER"],
            border_width=1, border_color=theme.T["ACCENT_BORDER"],
            font=ctk.CTkFont(size=11, weight="bold"),
            command=self.tambah_ui_target_kustom
        )
        self.btn_tambah_target.pack(side="right")

        self.frame_dynamic_targets = ctk.CTkFrame(tab_bot_scroll, fg_color="transparent")
        self.frame_dynamic_targets.pack(fill="x", pady=(0, 8))

        self.list_widget_custom_targets = []
        for t_data in self.config_data.get("custom_targets", []):
            self.tambah_ui_target_kustom(t_data)

        pilih_tab_cfg("radar")

    def tambah_ui_target_kustom(self, data=None):
        if data is None:
            data = {"aktif": True, "nama": "", "keywords": "", "negatives": "", "ar_aktif": False, "menit": "0", "detik": "0", "template": ""}

        frame_custom = ctk.CTkFrame(self.frame_dynamic_targets, fg_color="#2a2b3d", corner_radius=8, border_width=1, border_color="#cba6f7")
        frame_custom.pack(fill="x", pady=6)

        target_dict = {"frame": frame_custom}

        row1 = ctk.CTkFrame(frame_custom, fg_color="transparent")
        row1.pack(fill="x", padx=12, pady=(8, 4))

        target_dict["var_aktif"] = ctk.BooleanVar(value=data.get("aktif", True))
        ctk.CTkCheckBox(row1, text="Aktif", variable=target_dict["var_aktif"], text_color="#cba6f7", font=ctk.CTkFont(weight="bold")).pack(side="left", padx=(0, 10))

        target_dict["ent_nama"] = ctk.CTkEntry(row1, placeholder_text="Nama (Misal: Jaringan)", width=160)
        target_dict["ent_nama"].insert(0, data.get("nama", ""))
        target_dict["ent_nama"].pack(side="left", padx=(0, 10))

        target_dict["ent_kw"] = ctk.CTkEntry(row1, placeholder_text="Keywords (koma)")
        target_dict["ent_kw"].insert(0, data.get("keywords", ""))
        target_dict["ent_kw"].pack(side="left", fill="x", expand=True)

        target_dict["var_ar"] = ctk.BooleanVar(value=data.get("ar_aktif", False))
        ctk.CTkCheckBox(row1, text="Auto Resolved", variable=target_dict["var_ar"], text_color="#8be9fd").pack(side="right", padx=(15, 0))

        row_exc = ctk.CTkFrame(frame_custom, fg_color="transparent")
        row_exc.pack(fill="x", padx=12, pady=(0, 8))
        ctk.CTkLabel(row_exc, text="Pengecualian:", text_color="gray", font=ctk.CTkFont(weight="bold")).pack(side="left", padx=(0, 10))
        
        target_dict["ent_neg"] = ctk.CTkEntry(row_exc, placeholder_text="Pengecualian (koma)")
        target_dict["ent_neg"].insert(0, data.get("negatives", ""))
        target_dict["ent_neg"].pack(side="left", fill="x", expand=True)

        row2 = ctk.CTkFrame(frame_custom, fg_color="transparent")
        row2.pack(fill="x", padx=12, pady=(0, 10))
        
        ctk.CTkLabel(row2, text="Jeda:").pack(side="left")
        target_dict["ent_m"] = ctk.CTkEntry(row2, width=42, height=26); target_dict["ent_m"].insert(0, data.get("menit", "0")); target_dict["ent_m"].pack(side="left", padx=3)
        ctk.CTkLabel(row2, text="m").pack(side="left")
        target_dict["ent_d"] = ctk.CTkEntry(row2, width=42, height=26); target_dict["ent_d"].insert(0, data.get("detik", "0")); target_dict["ent_d"].pack(side="left", padx=3)
        ctk.CTkLabel(row2, text="s").pack(side="left", padx=(0, 12))

        target_dict["txt_tpl"] = ctk.CTkTextbox(row2, height=46)
        target_dict["txt_tpl"].insert("1.0", data.get("template", ""))
        target_dict["txt_tpl"].pack(side="left", fill="x", expand=True)

        def hapus_baris():
            frame_custom.destroy()
            if target_dict in self.list_widget_custom_targets:
                self.list_widget_custom_targets.remove(target_dict)

        btn_hapus = ctk.CTkButton(row1, text="✖ Hapus", width=62, fg_color="#f38ba8", text_color="black", hover_color="#e06c75", font=ctk.CTkFont(weight="bold"), command=hapus_baris)
        btn_hapus.pack(side="right", padx=(10, 0))

        self.list_widget_custom_targets.append(target_dict)

    def simpan_pengaturan(self, jendela_top):
        node_url_berubah = []
        for key, entry in self.entry_links.items():
            if not entry.winfo_exists():
                continue
            val_raw = entry.get().strip()
            val_baru = (
                self._normalisasi_url_open_inbound(val_raw)
                if (val_raw and key.startswith("tab") and key[3:].isdigit())
                else val_raw
            )
            val_lama = str(self.config_data.get(key, "") or "").strip()
            self.config_data[key] = val_baru
            if val_baru != val_lama and key.startswith("tab") and key[3:].isdigit():
                tid_chg = int(key[3:])
                if val_baru:
                    node_url_berubah.append(tid_chg)

        try:
            self.config_data["auto_skip_detik"] = max(10, min(3600, int(self.entry_auto_skip.get())))
        except Exception:
            self.config_data["auto_skip_detik"] = 180

        try:
            t_ek_baru = max(5, min(600, int(self.entry_timeout_ekstrak.get())))
        except Exception:
            t_ek_baru = 15
        self.config_data["timeout_ekstrak_detik"] = t_ek_baru

        try:
            self.config_data["max_pages_open"] = max(1, min(30, int(self.entry_max_pages.get())))
        except Exception:
            self.config_data["max_pages_open"] = 15

        preset_raw = str(self.var_polling_preset.get() if hasattr(self, "var_polling_preset") else "Seimbang").strip().lower()
        self.config_data["polling_preset"] = preset_raw if preset_raw in ("cepat", "seimbang", "hemat") else "seimbang"
        self.config_data["antre_per_ip"] = bool(self.var_antre_per_ip.get()) if hasattr(self, "var_antre_per_ip") else False
        notif_val = bool(self.var_cfg_notif_popup.get()) if hasattr(self, "var_cfg_notif_popup") else True
        self.config_data["notif_popup_aktif"] = notif_val
        self.notif_aktif = notif_val
        if hasattr(self, "var_notif_popup"):
            self.var_notif_popup.set(notif_val)
        self.config_data["animasi_kartu_aktif"] = bool(self.var_cfg_animasi_kartu.get()) if hasattr(self, "var_cfg_animasi_kartu") else True
        notepad_val = bool(self.var_cfg_mode_notepad.get()) if hasattr(self, "var_cfg_mode_notepad") else False
        self.config_data["mode_notepad_aktif"] = notepad_val
        if hasattr(self, "txt_cfg_stealth_text") and self.txt_cfg_stealth_text.winfo_exists():
            self.config_data["stealth_custom_text"] = self.txt_cfg_stealth_text.get("1.0", "end").rstrip("\r\n")
        self._notepad_last_counts = None

        # Server Health (WL / BL) & Auto-Release
        self.config_data["link_auto_failover"] = bool(self.var_auto_failover.get()) if hasattr(self, "var_auto_failover") else True
        try:
            self.config_data["link_blacklist_fail_threshold"] = max(1, min(10, int(self.entry_bl_fail.get())))
        except Exception:
            self.config_data["link_blacklist_fail_threshold"] = 2
        try:
            bl_ttl_baru = max(15, min(1800, int(self.entry_bl_ttl.get())))
        except Exception:
            bl_ttl_baru = 150
        self.config_data["link_blacklist_ttl"] = bl_ttl_baru
        self._link_blacklist_ttl = float(bl_ttl_baru)

        self.config_data["auto_release_open_aktif"] = bool(self.var_auto_release.get()) if hasattr(self, "var_auto_release") else True
        try:
            self.config_data["auto_release_scans"] = max(1, min(15, int(self.entry_rel_scans.get())))
        except Exception:
            self.config_data["auto_release_scans"] = 3
        try:
            self.config_data["auto_release_detik"] = max(1.0, min(60.0, float(str(self.entry_rel_detik.get()).replace(",", "."))))
        except Exception:
            self.config_data["auto_release_detik"] = 4.5

        # Bot Mata Elang
        self.config_data["limit_bot_aktif"] = self.var_limit_aktif.get()
        try:
            self.config_data["limit_bot_target"] = max(0, int(self.ent_limit.get()))
        except Exception:
            self.config_data["limit_bot_target"] = 0

        self.config_data["auto_prodmast"] = self.var_prodmast.get()
        self.config_data["filter_toko_g"] = self.var_toko_g.get()

        self.config_data["auto_vip"] = self.var_vip.get()
        self.config_data["auto_biasa"] = self.var_biasa.get()

        self.config_data["vip_keywords"] = self.ent_vip.get()
        self.config_data["vip_negatives"] = self.ent_vip_neg.get()
        self.config_data["target_keywords"] = self.ent_target.get()
        self.config_data["target_negatives"] = self.ent_biasa_neg.get()

        self.config_data["ar_prodmast_aktif"] = self.var_ar_prodmast.get()
        self.config_data["ar_prodmast_menit"] = self.ent_prod_m.get()
        self.config_data["ar_prodmast_detik"] = self.ent_prod_d.get()
        self.config_data["ar_prodmast_template"] = self.txt_prod_tpl.get("1.0", "end").strip()

        self.config_data["ar_vip_aktif"] = self.var_ar_vip.get()
        self.config_data["ar_vip_menit"] = self.ent_vip_m.get()
        self.config_data["ar_vip_detik"] = self.ent_vip_d.get()
        self.config_data["ar_vip_template"] = self.txt_vip_tpl.get("1.0", "end").strip()

        self.config_data["ar_biasa_aktif"] = self.var_ar_biasa.get()
        self.config_data["ar_biasa_menit"] = self.ent_biasa_m.get()
        self.config_data["ar_biasa_detik"] = self.ent_biasa_d.get()
        self.config_data["ar_biasa_template"] = self.txt_biasa_tpl.get("1.0", "end").strip()

        custom_targets_data = []
        for w_dict in getattr(self, 'list_widget_custom_targets', []):
            custom_targets_data.append({
                "aktif": w_dict["var_aktif"].get(),
                "nama": w_dict["ent_nama"].get(),
                "keywords": w_dict["ent_kw"].get(),
                "negatives": w_dict["ent_neg"].get(),
                "ar_aktif": w_dict["var_ar"].get(),
                "menit": w_dict["ent_m"].get(),
                "detik": w_dict["ent_d"].get(),
                "template": w_dict["txt_tpl"].get("1.0", "end").strip()
            })
        self.config_data["custom_targets"] = custom_targets_data
        self.config_data.pop("mode_operasi", None)

        self.save_config()
        jendela_top.destroy()

        # Jika ada URL node (selain Master 10) yang baru diubah & sedang ON, relogin otomatis node tersebut
        for tid_chg in node_url_berubah:
            if tid_chg != 10 and (not self.is_node_disabled(tid_chg)) and (not self.worker_paused.get(tid_chg, False)):
                self.klik_relogin_node(tid_chg)

        self._reset_rage_host_state()
        self._sinkronkan_badge_mode_rage()
        self._sinkronkan_badge_link_health()
        if getattr(self, "compact_mode", False) and self.is_mode_notepad_aktif():
            self._mulai_pantau_mode_notepad()
        else:
            self._henti_pantau_mode_notepad()
        self._urutkan_kartu_open_ui(force=True)
        self._urutkan_kartu_inprogress_ui(force=True)
        self._bangunkan_worker_open()
        if hasattr(self, "_radar_wakeup_event") and self._radar_wakeup_event is not None:
            self._radar_wakeup_event.set()
        if hasattr(self, "_resolved_wakeup_event") and self._resolved_wakeup_event is not None:
            self._resolved_wakeup_event.set()
        self.tampilkan_toast_kecil("Konfigurasi Radar & Bot Mata Elang tersimpan!", 2600, "success")

    def tampilkan_notif_melayang(self, judul, pesan):
        # Batasi maksimal 2 jendela notifikasi melayang aktif bersamaan agar burst tiket tidak membuat UI macet
        aktif_list = [w for w in getattr(self, "_notif_melayang_aktif", []) if w is not None and w.winfo_exists()]
        while len(aktif_list) >= 2:
            lama = aktif_list.pop(0)
            try:
                lama.destroy()
            except Exception:
                pass
        self._notif_melayang_aktif = aktif_list

        notif = ctk.CTkToplevel(self)
        self._notif_melayang_aktif.append(notif)
        notif.title(judul)
        
        window_width = 340
        window_height = 140
        
        sw_n = self.winfo_screenwidth()
        sh_n = self.winfo_screenheight()
        sc_n = self._ambil_skala_widget(self) or 0.8
        nw_phys = int(window_width * sc_n)
        if getattr(self, "compact_mode", False):
            wx_n = self.winfo_rootx()
            ww_n = self.winfo_width()
            if wx_n >= (sw_n - (wx_n + ww_n)):
                x = max(12, wx_n - nw_phys - 10)
            else:
                x = min(max(12, sw_n - nw_phys - 12), wx_n + ww_n + 10)
        else:
            x = max(12, sw_n - nw_phys - 30)
        slot_y = 65 if len(aktif_list) == 0 else 220
        y = max(20, sh_n - int(window_height * sc_n) - slot_y)
        
        notif.geometry(f"{window_width}x{window_height}+{x}+{y}")
        notif.attributes("-topmost", True)
        notif.resizable(False, False)
        
        bg_frame = ctk.CTkFrame(notif, fg_color=theme.T["BG_MAIN"], corner_radius=10, border_width=2, border_color=theme.T["ACCENT_BORDER"])
        bg_frame.pack(fill="both", expand=True, padx=5, pady=5)

        ctk.CTkLabel(bg_frame, text=f"🔔 {judul}", font=self._get_font(size=14, weight="bold"), text_color=theme.T["ACCENT_TEXT"]).pack(pady=(15, 2))
        ctk.CTkLabel(bg_frame, text=pesan, font=self._get_font(size=11), text_color=theme.T["TEXT_PRIMARY"], wraplength=300).pack(pady=(0, 10))
        
        btn_frame = ctk.CTkFrame(bg_frame, fg_color="transparent")
        btn_frame.pack(pady=(0, 10))

        def aksi_cek():
            self.deiconify() 
            self.attributes('-topmost', True) 
            self.after(100, lambda: self.attributes('-topmost', False))
            self.focus_force()
            notif.destroy()
            
        def aksi_mute():
            self.var_notif_popup.set(False)
            self.notif_aktif = False
            notif.destroy()

        btn_cek = ctk.CTkButton(
            btn_frame, text="🔍 CEK", width=85, height=28, 
            fg_color=theme.T["SUCCESS"], text_color=theme.T["TEXT_ON_SOLID"], hover_color=theme.T["SUCCESS_HOVER"], 
            font=ctk.CTkFont(weight="bold", size=11), command=aksi_cek
        )
        btn_cek.pack(side="left", padx=4)

        btn_mute = ctk.CTkButton(
            btn_frame, text="🔕 OFF", width=85, height=28, 
            fg_color=theme.T["WARNING"], text_color=theme.T["TEXT_ON_SOLID"], hover_color=theme.T["WARNING_HOVER"], 
            font=ctk.CTkFont(weight="bold", size=11), command=aksi_mute
        )
        btn_mute.pack(side="left", padx=4)

        btn_tutup = ctk.CTkButton(
            btn_frame, text="✖ TUTUP", width=85, height=28, 
            fg_color=theme.T["BG_ELEVATED"], text_color=theme.T["TEXT_PRIMARY"], hover_color=theme.T["BG_HOVER"], 
            font=ctk.CTkFont(weight="bold", size=11), command=notif.destroy
        )
        btn_tutup.pack(side="left", padx=4)
        
        self.after(5000, lambda: notif.destroy() if notif.winfo_exists() else None)

    def _widget_dalam_container(self, widget, container):
        w = widget
        while w is not None:
            if w == container:
                return True
            w = getattr(w, "master", None)
        return False

    def _widget_adalah_tombol_kode_toko(self, widget):
        w = widget
        while w is not None:
            if getattr(w, "_is_kode_toko_remote_btn", False):
                return True
            w = getattr(w, "master", None)
        return False

    def _selesaikan_tutup_quick_ai_tertunda(self, event=None):
        if getattr(self, "_quick_ai_pending_close", False):
            self._quick_ai_pending_close = False
            self.after_idle(self._tutup_panel_quick_ai)
        if getattr(self, "_remote_bar_pending_close", False):
            self._remote_bar_pending_close = False
            if time.monotonic() < float(getattr(self, "_remote_bar_keep_until", 0.0) or 0.0):
                return
            self.after_idle(self._sembunyikan_remote_top_bar)

    def _cek_klik_luar_menu(self, event):
        widget = getattr(event, "widget", None)
        if widget is None:
            return
        try:
            # Abaikan klik yang berasal dari Toplevel lain (termasuk popup Edit/Tambah/Filter/OptionMenu)
            if widget.winfo_toplevel() != self:
                return
        except Exception:
            return

        # -2. Auto-close Floating Smart Assistant (Mode Ringkas) saat klik area lain di luar kotak solusi aktif
        f_sa = getattr(self, "_floating_sa_win", None)
        if f_sa is not None and f_sa.winfo_exists():
            if (time.monotonic() - float(getattr(self, "_floating_sa_opened_ts", 0.0) or 0.0)) >= 0.15:
                t_sol = getattr(self, "_floating_sa_target_widget", None)
                di_sol = bool(
                    t_sol is not None
                    and t_sol.winfo_exists()
                    and (self._widget_dalam_container(widget, t_sol) or widget == getattr(t_sol, "_textbox", None))
                )
                if not di_sol:
                    self._tutup_floating_smart_assistant()

        # -1. Auto-close anchored popovers (Filter Smart Assistant & Status Server WL/BL) saat klik di luar
        pop_flt = getattr(self, "_filter_ai_popover", None)
        if pop_flt is not None and pop_flt.winfo_exists():
            di_pop_f = self._widget_dalam_container(widget, pop_flt)
            di_btn_f = hasattr(self, "btn_quick_ai_filter_gear") and self._widget_dalam_container(widget, self.btn_quick_ai_filter_gear)
            if not di_pop_f and not di_btn_f:
                self._tutup_filter_ai_popover()

        pop_pr = getattr(self, "_profil_popover", None)
        if pop_pr is not None and pop_pr.winfo_exists():
            di_pop_p = self._widget_dalam_container(widget, pop_pr)
            di_btn_p = hasattr(self, "btn_compact_profil") and self._widget_dalam_container(widget, self.btn_compact_profil)
            if not di_pop_p and not di_btn_p:
                self._tutup_profil_popover()

        pop_lh = getattr(self, "_link_health_popover", None)
        if pop_lh is not None and pop_lh.winfo_exists():
            di_pop_l = self._widget_dalam_container(widget, pop_lh)
            di_btn_l = (
                (hasattr(self, "btn_his_lihat_server") and self._widget_dalam_container(widget, self.btn_his_lihat_server))
                or (hasattr(self, "btn_sys_status_full") and self._widget_dalam_container(widget, self.btn_sys_status_full))
                or (hasattr(self, "btn_sys_status_compact") and self._widget_dalam_container(widget, self.btn_sys_status_compact))
            )
            if not di_pop_l and not di_btn_l:
                self._tutup_link_health_popover()

        # 0. Auto-hide bar Remote Toko saat klik di luar area Remote Toko
        if getattr(self, "_remote_bar_visible", False):
            di_remote = hasattr(self, "frame_remote_top_bar") and self._widget_dalam_container(widget, self.frame_remote_top_bar)
            di_eye = hasattr(self, "btn_eye_remote") and self._widget_dalam_container(widget, self.btn_eye_remote)
            di_kode_toko = self._widget_adalah_tombol_kode_toko(widget)
            di_drawer_toko = (
                getattr(self, "drawer_aktif", None) == "toko_form"
                and hasattr(self, "panel_side_drawer")
                and self._widget_dalam_container(widget, self.panel_side_drawer)
            )
            if not di_remote and not di_eye and not di_kode_toko and not di_drawer_toko:
                di_kolom_tiket = hasattr(self, "frame_cols") and self._widget_dalam_container(widget, self.frame_cols)
                if di_kolom_tiket:
                    # Tunda hingga mouse release agar tombol pada kartu tiket tidak bergeser sebelum tereksekusi
                    self._remote_bar_pending_close = True
                else:
                    self._sembunyikan_remote_top_bar()

        # 1. Auto-close Database Smart Assistant saat klik menu/bagian lain di luar bar, filter, & hasil Smart Assistant
        if self._panel_quick_ai_terbuka():
            di_bar_ai = hasattr(self, "frame_quick_ai_bar") and self._widget_dalam_container(widget, self.frame_quick_ai_bar)
            di_res_ai = hasattr(self, "frame_quick_ai_result") and self._widget_dalam_container(widget, self.frame_quick_ai_result)
            pop_f_cur = getattr(self, "_filter_ai_popover", None)
            di_flt_ai = bool(pop_f_cur is not None and pop_f_cur.winfo_exists() and self._widget_dalam_container(widget, pop_f_cur))
            if not di_bar_ai and not di_res_ai and not di_flt_ai:
                di_kolom_tiket = hasattr(self, "frame_cols") and self._widget_dalam_container(widget, self.frame_cols)
                if (not getattr(self, "ai_panel_maximized", False)) and di_kolom_tiket:
                    # Tunda hingga mouse release agar tombol di kolom tiket yang diklik tidak bergeser sebelum tereksekusi
                    self._quick_ai_pending_close = True
                else:
                    self._tutup_panel_quick_ai()

        # 2. Auto-close menu samping kiri saat klik di luar area panel_menu
        if not getattr(self, "menu_terbuka", False):
            return
        # Saat panel slide Remote Masal / Form Toko aktif, biarkan terbuka sampai ditutup manual (➖ / ☰ MENU / Esc)
        if getattr(self, "drawer_aktif", None):
            return
        if self._widget_dalam_container(widget, self.panel_menu):
            return
        if hasattr(self, "panel_side_drawer") and self._widget_dalam_container(widget, self.panel_side_drawer):
            return
        if hasattr(self, "btn_menu") and self._widget_dalam_container(widget, self.btn_menu):
            return
        if hasattr(self, "btn_compact_menu") and self._widget_dalam_container(widget, self.btn_compact_menu):
            return
        self._animasi_tutup_menu()

    def _tutup_menu_jika_terbuka(self, event=None):
        if getattr(self, "_floating_sa_win", None) is not None and self._floating_sa_win.winfo_exists():
            self._tutup_floating_smart_assistant()
        elif getattr(self, "_filter_ai_popover", None) is not None and self._filter_ai_popover.winfo_exists():
            self._tutup_filter_ai_popover()
        elif getattr(self, "_profil_popover", None) is not None and self._profil_popover.winfo_exists():
            self._tutup_profil_popover()
        elif getattr(self, "_link_health_popover", None) is not None and self._link_health_popover.winfo_exists():
            self._tutup_link_health_popover()

        elif getattr(self, "compact_mode", False) and getattr(self, "compact_sheet_aktif", None):
            self.tutup_sheet_kanan_compact()
        elif getattr(self, "drawer_aktif", None):
            self.tutup_drawer_samping()
        elif getattr(self, "menu_terbuka", False):
            self._animasi_tutup_menu()
        elif getattr(self, "_remote_bar_visible", False):
            self._sembunyikan_remote_top_bar()
        elif self._panel_quick_ai_terbuka():
            self._tutup_panel_quick_ai()

    def toggle_menu_samping(self):
        if not self.menu_terbuka:
            if self._panel_quick_ai_terbuka():
                self._tutup_panel_quick_ai()
            self.panel_menu.tkraise()
            self._animasi_buka_menu()
        else:
            if getattr(self, "drawer_aktif", None):
                self.tutup_drawer_samping(tutup_menu_juga=True)
            else:
                self._animasi_tutup_menu()

    def _sinkronkan_tombol_drawer(self):
        mode = getattr(self, "drawer_aktif", None)
        f_mode = getattr(self, "drawer_form_mode", None)
        if hasattr(self, "btn_menu_remote_masal") and self.btn_menu_remote_masal.winfo_exists():
            if mode == "masal":
                self.btn_menu_remote_masal.configure(fg_color=theme.T["ACCENT_BG"], border_color=theme.T["ACCENT_BORDER"], text_color=theme.T["ACCENT_TEXT"])
            else:
                self.btn_menu_remote_masal.configure(fg_color="transparent", border_color=theme.T["BORDER_DEFAULT"], text_color=theme.T["TEXT_PRIMARY"])
        if hasattr(self, "btn_inline_tambah") and self.btn_inline_tambah.winfo_exists():
            if mode == "toko_form" and f_mode == "baru":
                self.btn_inline_tambah.configure(fg_color=theme.T["SUCCESS"], text_color=theme.T["TEXT_ON_SOLID"])
            else:
                self.btn_inline_tambah.configure(fg_color=theme.T["BG_ELEVATED"], text_color=theme.T["SUCCESS_TEXT"])
        if hasattr(self, "btn_inline_update") and self.btn_inline_update.winfo_exists():
            if mode == "toko_form" and f_mode == "update":
                self.btn_inline_update.configure(fg_color=theme.T["WARNING"], text_color=theme.T["TEXT_ON_SOLID"])
            else:
                self.btn_inline_update.configure(fg_color=theme.T["BG_ELEVATED"], text_color=theme.T["WARNING_TEXT"])

    def _on_store_saved_from_drawer(self, kode, rec_summary):
        kode_u = str(kode or "").strip().upper()
        if kode_u and isinstance(rec_summary, dict):
            self._store_info_cache[kode_u] = rec_summary
        if hasattr(self, "tampilkan_toast_kecil"):
            self.tampilkan_toast_kecil(f"Data toko {kode_u} tersimpan ke MySQL", 2200)
        # Jika kotak Remote Toko inline sedang menampilkan kode yang sama, otomatis segarkan IP & tipe koneksinya
        try:
            if hasattr(self, "ent_inline_kode_toko") and self.ent_inline_kode_toko.winfo_exists():
                kode_inline = self.ent_inline_kode_toko.get().strip().upper()
                if kode_inline == kode_u and callable(getattr(self, "_cari_ip_inline_cb", None)):
                    self._cari_ip_inline_cb()
        except Exception:
            pass

    def toggle_drawer_remote_masal(self):
        if getattr(self, "drawer_aktif", None) == "masal":
            self.tutup_drawer_samping()
        else:
            self.buka_drawer_samping("masal")

    def toggle_drawer_form_toko(self, kode_toko="", force_new=False):
        kode_u = "" if force_new else str(kode_toko or "").strip().upper()
        target_fmode = "baru" if force_new else "update"

        if getattr(self, "drawer_aktif", None) == "toko_form":
            if force_new:
                if getattr(self, "drawer_form_mode", None) == "baru":
                    self.tutup_drawer_samping()
                    return
                self.drawer_form_mode = "baru"
                if self._panel_store_form and self._panel_store_form.winfo_exists():
                    self._panel_store_form.reset_form()
                self._sinkronkan_tombol_drawer()
                return

            # Mode Update
            if self._panel_store_form and self._panel_store_form.winfo_exists():
                kode_sekarang = self._panel_store_form.ent_kode.get().strip().upper()
                if getattr(self, "drawer_form_mode", None) != "update" or (kode_u and kode_sekarang != kode_u):
                    self.drawer_form_mode = "update"
                    self._panel_store_form.load_store(kode_u)
                    self._sinkronkan_tombol_drawer()
                    return
            self.tutup_drawer_samping()
        else:
            self.drawer_form_mode = target_fmode
            self.buka_drawer_samping("toko_form", kode_toko=kode_u, force_new=force_new)

    def _tutup_drawer_compact_win(self):
        win_c = getattr(self, "_compact_drawer_win", None)
        if win_c is not None:
            try:
                if win_c.winfo_exists():
                    win_c.destroy()
            except Exception:
                pass
        self._compact_drawer_win = None
        self._compact_drawer_mode = None
        self.drawer_aktif = None
        self.drawer_form_mode = None
        self._sinkronkan_tombol_drawer()

    def buka_drawer_samping(self, mode, kode_toko="", initial_codes=None, auto_start=False, auto_vnc=False, force_new=False):
        try:
            import remote_toko

            # Mode Ringkas: buka Remote Masal / Form Toko sebagai jendela samping kiri/kanan agar tidak terpotong!
            if getattr(self, "compact_mode", False):
                if self.menu_terbuka:
                    self._animasi_tutup_menu()
                self._tutup_drawer_compact_win()
                w_d, h_d = (660, 500) if mode == "masal" else (460, 620)
                win_d = tk.Toplevel(self)
                win_d.title("Remote Masal - Fast Edition" if mode == "masal" else "Tambah / Update Toko (masterip)")
                win_d.configure(bg=theme.c("BG_MAIN"))
                self.posisikan_popup_samping_compact(win_d, w_d, h_d)
                win_d.minsize(540 if mode == "masal" else 420, 420)
                win_d.transient(self)
                win_d.attributes("-topmost", True)
                win_d.protocol("WM_DELETE_WINDOW", self._tutup_drawer_compact_win)
                win_d.bind("<Escape>", lambda _e: self._tutup_drawer_compact_win())

                self._compact_drawer_win = win_d
                self._compact_drawer_mode = mode
                self.drawer_aktif = mode

                if mode == "masal":
                    pnl = remote_toko.RemoteMasalPanel(
                        win_d,
                        on_close=self._tutup_drawer_compact_win,
                        initial_codes=initial_codes,
                        auto_start=auto_start,
                        auto_vnc=auto_vnc
                    )
                    pnl.pack(fill="both", expand=True)
                else:
                    pnl = remote_toko.StoreFormPanel(
                        win_d,
                        on_close=self._tutup_drawer_compact_win,
                        on_saved=self._on_store_saved_from_drawer
                    )
                    pnl.pack(fill="both", expand=True)
                    if force_new:
                        self.drawer_form_mode = "baru"
                        pnl.reset_form()
                    else:
                        self.drawer_form_mode = "update"
                        pnl.load_store(kode_toko)

                self._sinkronkan_tombol_drawer()
                return

            # Pastikan sidebar kiri terbuka penuh agar slide menempel tepat di kanannya
            if not self.menu_terbuka or self.posisi_x_menu < 0:
                self.posisi_x_menu = 0
                self.menu_terbuka = True
                self.panel_menu.place(x=0, y=58, relheight=1.0)

            target_w = 640 if mode == "masal" else 440
            sudah_terbuka = getattr(self, "drawer_aktif", None) is not None
            self.drawer_aktif = mode
            self.drawer_lebar = target_w
            self.panel_side_drawer.configure(width=target_w)

            # Sembunyikan isi lama tanpa menghancurkan instance (state ping/log tetap tersimpan!)
            if self._panel_remote_masal and self._panel_remote_masal.winfo_exists():
                self._panel_remote_masal.pack_forget()
            if self._panel_store_form and self._panel_store_form.winfo_exists():
                self._panel_store_form.pack_forget()

            if mode == "masal":
                if not (self._panel_remote_masal and self._panel_remote_masal.winfo_exists()):
                    self._panel_remote_masal = remote_toko.RemoteMasalPanel(
                        self._drawer_inner,
                        on_close=self.tutup_drawer_samping,
                        initial_codes=initial_codes,
                        auto_start=auto_start,
                        auto_vnc=auto_vnc
                    )
                else:
                    if initial_codes:
                        self._panel_remote_masal.set_codes(initial_codes)
                    if auto_vnc:
                        self._panel_remote_masal.auto_vnc_after_ping = True
                    if auto_start:
                        self.after(150, self._panel_remote_masal.start_ping)
                self._panel_remote_masal.pack(fill="both", expand=True)
            else:
                if not (self._panel_store_form and self._panel_store_form.winfo_exists()):
                    self._panel_store_form = remote_toko.StoreFormPanel(
                        self._drawer_inner,
                        on_close=self.tutup_drawer_samping,
                        on_saved=self._on_store_saved_from_drawer
                    )
                self._panel_store_form.pack(fill="both", expand=True)
                if force_new:
                    self.drawer_form_mode = "baru"
                    self._panel_store_form.reset_form()
                else:
                    self.drawer_form_mode = "update"
                    self._panel_store_form.load_store(kode_toko)

            self._sinkronkan_tombol_drawer()

            # Z-order: drawer berada tepat di belakang sidebar kiri sehingga meluncur keluar dari balik sidebar
            self.panel_side_drawer.tkraise()
            self.panel_menu.tkraise()

            self._drawer_anim_token += 1
            token = self._drawer_anim_token

            if sudah_terbuka:
                self.drawer_x = self.lebar_menu
                self.panel_side_drawer.place(x=self.drawer_x, y=58, relheight=1.0)
                return

            self.drawer_x = self.lebar_menu - target_w
            self.panel_side_drawer.place(x=self.drawer_x, y=58, relheight=1.0)

            def step_buka():
                if self._drawer_anim_token != token:
                    return
                if self.drawer_x < self.lebar_menu:
                    self.drawer_x = min(self.lebar_menu, self.drawer_x + 75)
                    self.panel_side_drawer.place(x=self.drawer_x, y=58, relheight=1.0)
                    self.after(12, step_buka)

            step_buka()
        except Exception as e:
            self.tampilkan_popup_modern("Error Panel Slide", f"Gagal membuka panel {mode}:\n{e}", "error")

    def tutup_drawer_samping(self, tutup_menu_juga=False):
        if getattr(self, "_compact_drawer_win", None) is not None:
            self._tutup_drawer_compact_win()
            if tutup_menu_juga:
                self._animasi_tutup_menu()
            return
        if not hasattr(self, "panel_side_drawer"):
            if tutup_menu_juga:
                self._animasi_tutup_menu()
            return

        self.drawer_aktif = None
        self.drawer_form_mode = None
        self._sinkronkan_tombol_drawer()
        self._drawer_anim_token += 1
        token = self._drawer_anim_token
        batas_sembunyi = self.lebar_menu - getattr(self, "drawer_lebar", 640)

        def step_tutup():
            if self._drawer_anim_token != token:
                return
            if self.drawer_x > batas_sembunyi:
                self.drawer_x = max(batas_sembunyi, self.drawer_x - 85)
                self.panel_side_drawer.place(x=self.drawer_x, y=58, relheight=1.0)
                self.after(12, step_tutup)
            else:
                self.panel_side_drawer.place_forget()
                if tutup_menu_juga:
                    self._animasi_tutup_menu()

        step_tutup()

    def _animasi_buka_menu(self):
        if self.posisi_x_menu < 0:
            self.posisi_x_menu += 40 
            if self.posisi_x_menu > 0:
                self.posisi_x_menu = 0
            self.panel_menu.place(x=self.posisi_x_menu, y=58, relheight=1.0)
            self.after(15, self._animasi_buka_menu) 
        else:
            self.menu_terbuka = True

    def _animasi_tutup_menu(self):
        if self.posisi_x_menu > -self.lebar_menu:
            self.posisi_x_menu -= 40
            if self.posisi_x_menu < -self.lebar_menu:
                self.posisi_x_menu = -self.lebar_menu
            self.panel_menu.place(x=self.posisi_x_menu, y=58, relheight=1.0)
            self.after(15, self._animasi_tutup_menu)
        else:
            self.menu_terbuka = False

    def aksi_remote_toko_kartu(self, kode_toko, aksi, co_tiket="", selected_record=None):
        """Aksi VNC/PING langsung untuk IP yang dipilih pada kartu INPROGRESS."""
        kode = str(kode_toko or "").strip().upper()
        if not kode and not selected_record:
            self.tampilkan_popup_modern("Remote Toko", "Kode toko pada tiket tidak ditemukan.", "warning")
            return

        def proses_di_background():
            try:
                import remote_toko
                record = selected_record
                if not record:
                    record, error = remote_toko.lookup_store_by_code(kode)
                    if error:
                        self.after(0, lambda msg=error: self.tampilkan_popup_modern("Remote Toko", msg, "error"))
                        return

                if aksi == "vnc":
                    # Jika IP diketik manual tanpa password (dan bukan mode password manual), coba cari data IP di masterip dulu
                    if isinstance(record, dict) and record.get("manual_ip") and (not record.get("manual_vnc_pw")) and not record.get("vncpos"):
                        ip_man = str(record.get("ip") or "").strip()
                        if hasattr(remote_toko, "lookup_store_by_ip"):
                            rec_by_ip, _err_ip = remote_toko.lookup_store_by_ip(ip_man)
                            if rec_by_ip:
                                record = rec_by_ip
                            else:
                                pw_opts = remote_toko.fetch_vncpos_options() if hasattr(remote_toko, "fetch_vncpos_options") else []
                                self.after(0, lambda ip_t=ip_man, opts=pw_opts: self._buka_popup_vnc_manual(ip_t, opts))
                                return
                    # Jalankan remote langsung; tidak menampilkan popup sukses agar operator tidak terganggu.
                    try:
                        remote_toko.launch_vnc_for_store(record, co_code=co_tiket, role=record.get("role") if isinstance(record, dict) else None)
                    except Exception as exc:
                        self.after(0, lambda msg=str(exc): self.tampilkan_popup_modern("VNC Gagal", msg, "error"))
                    return

                if aksi == "ping":
                    # Tampilkan Mini Popup Ping menyatu tema aplikasi (5 paket live, auto-close)
                    import ipaddress
                    ip_target = str(record.get("ip", "")).strip()
                    ipaddress.ip_address(ip_target)
                    nama_toko = re.sub(r"[^A-Za-z0-9 _.-]", "", str(record.get("nama", "")))[:34]
                    kode_lbl = kode or ip_target
                    self.after(0, lambda ip_t=ip_target, kd=kode_lbl, nm=nama_toko: self._buka_mini_ping_popup(ip_t, kd, nm, count=5))
                    return

            except Exception as exc:
                msg = str(exc)
                self.after(0, lambda: self.tampilkan_popup_modern("Remote Toko", msg, "error"))

        threading.Thread(target=proses_di_background, daemon=True).start()

    def _buka_popup_vnc_manual(self, ip_target, vnc_pw_options=None):
        """Popup singkat untuk memasukkan/memilih password VNC saat meremote IP manual yang belum ada di masterip."""
        win = ctk.CTkToplevel(self)
        win.title(f"VNC Manual - {ip_target}")
        w_w, w_h = 370, 215
        self.posisikan_popup_samping_compact(win, w_w, w_h)
        win.resizable(False, False)
        win.attributes("-topmost", True)
        win.grab_set()

        box = ctk.CTkFrame(win, fg_color=theme.T["BG_MAIN"], corner_radius=10)
        box.pack(fill="both", expand=True, padx=10, pady=10)

        ctk.CTkLabel(
            box, text=f"🖥️  VNC MANUAL — {ip_target}",
            font=ctk.CTkFont(size=13, weight="bold"), text_color=theme.T["ACCENT_TEXT"]
        ).pack(pady=(12, 8))

        ctk.CTkLabel(box, text="Password VNC (pilih atau ketik manual):", font=ctk.CTkFont(size=11, weight="bold"), anchor="w").pack(fill="x", padx=16)
        opts = list(vnc_pw_options or []) or ["3dp@Yog", "5mgH3bat", "123"]
        cb_pw = ctk.CTkComboBox(
            box, values=opts, height=30,
            fg_color=theme.T["BG_INPUT"], border_color=theme.T["BORDER_DEFAULT"],
            button_color=theme.T["BG_ELEVATED"], button_hover_color=theme.T["BG_HOVER"],
            font=ctk.CTkFont(size=11, weight="bold")
        )
        cb_pw.set(opts[0])
        cb_pw.pack(fill="x", padx=16, pady=(2, 8))

        var_vsat = ctk.BooleanVar(value=False)
        ctk.CTkCheckBox(
            box, text="Gunakan profil VSAT (hemat bandwidth)", variable=var_vsat,
            font=ctk.CTkFont(size=10, weight="bold"), text_color=theme.T["WARNING_TEXT"],
            checkbox_width=16, checkbox_height=16
        ).pack(anchor="w", padx=16, pady=(0, 12))

        row_b = ctk.CTkFrame(box, fg_color="transparent")
        row_b.pack(fill="x", padx=16, pady=(0, 10))
        row_b.columnconfigure(0, weight=1)
        row_b.columnconfigure(1, weight=2)

        def hubungkan(_e=None):
            pw_v = cb_pw.get().strip()
            if not pw_v:
                self.tampilkan_popup_modern("VNC Manual", "Password VNC tidak boleh kosong.", "warning")
                return
            kon_v = "VSAT" if var_vsat.get() else "ASTINET"
            win.destroy()
            try:
                import remote_toko
                remote_toko.launch_vnc_for_store({
                    "ip": ip_target,
                    "iptoko": ip_target,
                    "vncpos": pw_v,
                    "vncikios": pw_v,
                    "manual_vnc_pw": True,
                    "koneksi": kon_v,
                    "role": "induk",
                }, role="induk")
            except Exception as exc:
                self.tampilkan_popup_modern("VNC Gagal", str(exc), "error")

        if hasattr(cb_pw, "_entry"):
            cb_pw._entry.bind("<Return>", hubungkan)

        ctk.CTkButton(row_b, text="BATAL", height=32, fg_color=theme.T["BG_ELEVATED"], hover_color=theme.T["BG_HOVER"], font=ctk.CTkFont(size=11, weight="bold"), command=win.destroy).grid(row=0, column=0, padx=(0, 5), sticky="ew")
        ctk.CTkButton(row_b, text="🖥️  HUBUNGKAN", height=32, fg_color=theme.T["SUCCESS"], text_color=theme.T["TEXT_ON_SOLID"], hover_color=theme.T["SUCCESS_HOVER"], font=ctk.CTkFont(size=11, weight="bold"), command=hubungkan).grid(row=0, column=1, padx=(5, 0), sticky="ew")

    def tampilkan_hasil_ping_toko(self, kode_toko, record, online, reply_lines):
        """Tampilkan hasil ping secara ringkas dan non-blocking (tanpa memunculkan jendela popup baru)."""
        ip_t = str((record or {}).get("ip") or "-").strip()
        kdcab_t = str((record or {}).get("kdcab") or "").strip()
        lat_str = ""
        for ln in (reply_lines or []):
            m_ms = re.search(r"time[=<]\s*(\d+\s*ms)", str(ln), re.IGNORECASE)
            if m_ms:
                lat_str = f" · {m_ms.group(1)}"
                break
        cab_tag = f" ({kdcab_t})" if kdcab_t else ""
        if online:
            self.tampilkan_toast_kecil(f"PING {kode_toko}{cab_tag} [{ip_t}] ONLINE{lat_str}", 3000, "success")
        else:
            self.tampilkan_toast_kecil(f"PING {kode_toko}{cab_tag} [{ip_t}] RTO / OFFLINE", 3400, "error")

    def buka_remote_toko(self, kode_toko=None, aksi=None):
        """Buka Remote Masal sebagai panel slide di samping sidebar (tanpa popup baru)."""
        try:
            auto_start = aksi in ("ping", "vnc")
            auto_vnc = aksi == "vnc"
            kode_awal = [str(kode_toko).strip().upper()] if kode_toko else None
            self.buka_drawer_samping(
                "masal",
                initial_codes=kode_awal,
                auto_start=auto_start,
                auto_vnc=auto_vnc
            )
        except Exception as e:
            self.tampilkan_popup_modern("Error Remote Masal", f"Gagal membuka Remote Masal:\n{e}", "error")

    def buka_app_eksternal(self, nama_file):
        if getattr(self, 'drawer_aktif', None):
            self.tutup_drawer_samping(tutup_menu_juga=True)
        else:
            self.toggle_menu_samping()
        nama_modul = nama_file.replace(".py", "") 

        try:
            import importlib
            modul = importlib.import_module(nama_modul)
            importlib.reload(modul)

            jendela_baru = ctk.CTkToplevel(self)
            jendela_baru.title(f"🛠️ {nama_modul.replace('_', ' ').upper()} - Toolkit EDP")
            
            if "cek_npb" in nama_modul:
                lebar, tinggi = 950, 650
            elif "cek_npa" in nama_modul:
                lebar, tinggi = 1000, 700
            elif "gen_barcd" in nama_modul:
                lebar, tinggi = 400, 500
            else:
                lebar, tinggi = 700, 600
                
            self.posisikan_popup_samping_compact(jendela_baru, lebar, tinggi)

            jendela_baru.attributes("-topmost", True)
            self.after(500, lambda: jendela_baru.attributes("-topmost", False) if jendela_baru.winfo_exists() else None)

            frame_wadah = ctk.CTkFrame(jendela_baru, fg_color="transparent")
            frame_wadah.pack(fill="both", expand=True, padx=10, pady=10)
            
            modul.tampilkan_ui(frame_wadah)

        except ModuleNotFoundError:
            self.tampilkan_popup_modern("Coming Soon! 🚀", f"Modul '{nama_modul}' belum tersedia.", "warning")
        except Exception as e:
            self.tampilkan_popup_modern("Error Modul", f"Gagal memuat UI dari {nama_modul}:\n{e}", "error")

if __name__ == "__main__":
    _guard = _SingleInstanceGuard(APP_DIR)
    if not _guard.acquire():
        _guard.signal_existing_instance()
        sys.exit(0)
    try:
        app = AplikasiKomplain(instance_guard=_guard)
        app.mainloop()
    finally:
        _guard.release()
