"""Centralized Dual-Theme Design System (Dark & Light) & Lightweight Native Widgets.

Calibrated neutral palettes built for long operational shifts:
- Dark Mode : Soft Graphite / Slate (low glare, clear surface elevation)
- Light Mode: Soft Daylight (off-white chrome, crisp white cards only — zero clinical glare)

Supports instant, glitch-free Dark <-> Light switching across BOTH CustomTkinter
widgets (via dual tuples) and native tkinter widgets (_FastLabel, FastTextBox,
tk.Frame) including CTk children nested inside tk.Frame containers.
"""

import tkinter as tk
import customtkinter as ctk

# =============================================================================
# 1. SOFT GRAPHITE DARK & SOFT DAYLIGHT LIGHT PALETTES
# =============================================================================
DARK = {
    "BG_BASE": "#0d0f13",
    "BG_MAIN": "#111318",          # Window canvas
    "BG_WELL": "#161920",          # Sunken column container (darker than cards)
    "BG_SURFACE": "#1a1e26",       # Header, right panel, search bar, popovers
    "BG_CARD": "#212632",          # Elevated ticket cards
    "BG_INSET": "#171b24",         # Inset description box & assistant well
    "BG_INPUT": "#14171f",         # Text entries & input fields
    "BG_ELEVATED": "#29303f",      # Quiet secondary buttons & chips
    "BG_HOVER": "#333c4e",         # Hover on dark surfaces
    "BG_HOVER_STRONG": "#3f4a60",

    "BORDER_SUBTLE": "#252b38",
    "BORDER_DEFAULT": "#323a4b",   # Crisp 1px card & bar border
    "BORDER_ACTIVE": "#48536a",

    "TEXT_PRIMARY": "#f1f5f9",
    "TEXT_SECONDARY": "#cbd5e1",
    "TEXT_MUTED": "#8c96a9",
    "TEXT_DISABLED": "#5b6475",
    "TEXT_INVERSE": "#ffffff",
    "TEXT_ON_SOLID": "#ffffff",
    "TEXT_ON_WARN": "#111827",

    "ACCENT": "#3b82f6",           # Cobalt 500 — primary OPEN CTA
    "ACCENT_HOVER": "#2563eb",
    "ACCENT_TEXT": "#60a5fa",
    "ACCENT_BG": "#192842",
    "ACCENT_BORDER": "#2d4d82",

    "INFO": "#0ea5e9",
    "INFO_HOVER": "#0284c7",
    "INFO_TEXT": "#38bdf8",
    "INFO_BG": "#152a38",
    "INFO_BORDER": "#244c66",

    "SUCCESS": "#16a34a",          # Emerald 600 — primary INPROGRESS CTA
    "SUCCESS_HOVER": "#15803d",
    "SUCCESS_TEXT": "#4ade80",
    "SUCCESS_BG": "#142a1f",
    "SUCCESS_BORDER": "#23543a",

    "WARNING": "#d97706",
    "WARNING_HOVER": "#b45309",
    "WARNING_TEXT": "#fbbf24",
    "WARNING_BG": "#2c2212",
    "WARNING_BORDER": "#5c441c",

    "ORANGE": "#ea580c",
    "ORANGE_HOVER": "#c2410c",
    "ORANGE_TEXT": "#fb923c",
    "ORANGE_BG": "#2f1f14",

    "DANGER": "#dc2626",
    "DANGER_HOVER": "#b91c1c",
    "DANGER_TEXT": "#f87171",
    "DANGER_BG": "#2d171c",
    "DANGER_BORDER": "#642833",
    "DANGER_STRONG": "#dc2626",

    "PURPLE": "#a855f7",
    "PURPLE_TEXT": "#c084fc",
    "PURPLE_BG": "#251a33",
    "PURPLE_BORDER": "#4a3166",

    "LINK": "#60a5fa",
    "LINK_HOVER": "#1e2e4a",
}

LIGHT = {
    "BG_BASE": "#ffffff",
    "BG_MAIN": "#f0f2f6",          # Soft neutral canvas (anti-glare)
    "BG_WELL": "#e6eaf0",          # Calm sunken column container
    "BG_SURFACE": "#f7f8fa",       # Soft off-white header, sidebar & toolbar
    "BG_CARD": "#ffffff",          # Crisp pure white ONLY for ticket cards
    "BG_INSET": "#f3f5f8",         # Soft inset description & assistant well
    "BG_INPUT": "#ffffff",         # Clean input field
    "BG_ELEVATED": "#eaeff5",      # Quiet secondary buttons & chips
    "BG_HOVER": "#dde4ee",         # Hover on light surfaces
    "BG_HOVER_STRONG": "#cbd5e1",

    "BORDER_SUBTLE": "#dfe4ec",
    "BORDER_DEFAULT": "#cbd3df",   # Crisp 1px card & bar border
    "BORDER_ACTIVE": "#94a3b8",

    "TEXT_PRIMARY": "#0f172a",
    "TEXT_SECONDARY": "#334155",
    "TEXT_MUTED": "#64748b",
    "TEXT_DISABLED": "#94a3b8",
    "TEXT_INVERSE": "#ffffff",
    "TEXT_ON_SOLID": "#ffffff",
    "TEXT_ON_WARN": "#111827",

    "ACCENT": "#2563eb",
    "ACCENT_HOVER": "#1d4ed8",
    "ACCENT_TEXT": "#1d4ed8",
    "ACCENT_BG": "#e0ecff",
    "ACCENT_BORDER": "#93c5fd",

    "INFO": "#0284c7",
    "INFO_HOVER": "#0369a1",
    "INFO_TEXT": "#0369a1",
    "INFO_BG": "#e0f2fe",
    "INFO_BORDER": "#7dd3fc",

    "SUCCESS": "#16a34a",
    "SUCCESS_HOVER": "#15803d",
    "SUCCESS_TEXT": "#15803d",
    "SUCCESS_BG": "#e2f7ea",
    "SUCCESS_BORDER": "#86efac",

    "WARNING": "#d97706",
    "WARNING_HOVER": "#b45309",
    "WARNING_TEXT": "#b45309",
    "WARNING_BG": "#fef3c7",
    "WARNING_BORDER": "#fcd34d",

    "ORANGE": "#ea580c",
    "ORANGE_HOVER": "#c2410c",
    "ORANGE_TEXT": "#c2410c",
    "ORANGE_BG": "#ffedd5",

    "DANGER": "#dc2626",
    "DANGER_HOVER": "#b91c1c",
    "DANGER_TEXT": "#dc2626",
    "DANGER_BG": "#fee2e2",
    "DANGER_BORDER": "#fca5a5",
    "DANGER_STRONG": "#dc2626",

    "PURPLE": "#7c3aed",
    "PURPLE_TEXT": "#6d28d9",
    "PURPLE_BG": "#f3e8ff",
    "PURPLE_BORDER": "#d8b4fe",

    "LINK": "#2563eb",
    "LINK_HOVER": "#e0ecff",
}

# Dual (light, dark) tuples for CustomTkinter widgets — auto-adapt on appearance switch!
T = {k: (LIGHT[k], DARK[k]) for k in DARK}

CURRENT_MODE = "dark"

# =============================================================================
# 2. TYPOGRAPHY SCALE (Adjusted for 0.8 widget scaling -> legible >= 11px)
# =============================================================================
FONT_CAPTION = 11
FONT_BODY = 12
FONT_SUBTITLE = 13
FONT_TITLE = 14
FONT_HEADER = 15

# =============================================================================
# 3. SUBTLE 2-COLOR BREATHING PULSE PALETTES (800ms interval — eye-friendly)
# =============================================================================
PULSE_INTERVAL_MS = 800


def get_mode():
    return CURRENT_MODE


def palette(mode=None):
    m = str(mode or CURRENT_MODE).strip().lower()
    return LIGHT if m == "light" else DARK


def c(token, mode=None):
    """Resolve a single hex color string for the active (or given) theme mode."""
    pal = palette(mode)
    return pal.get(token, token)


def dual(token):
    """Return CustomTkinter (light_hex, dark_hex) tuple for automatic live switching."""
    return T.get(token, (token, token))


def _sync_module_globals():
    """Keep legacy module attributes (theme.BG_CARD, theme.BTN_SECONDARY, etc.) in sync."""
    g = globals()
    pal = palette()
    for k, v in pal.items():
        g[k] = v

    # Subtle 2-step pulse tuples (fg_color, text_color, hover_color, border_color)
    g["PULSE_REOPEN"] = (
        (pal["DANGER"], pal["TEXT_ON_SOLID"], pal["DANGER_HOVER"], pal["DANGER"]),
        (pal["DANGER_BG"], pal["DANGER_TEXT"], pal["DANGER_BG"], pal["DANGER_BORDER"]),
    )
    g["PULSE_RESOLVED"] = (
        (pal["SUCCESS"], pal["TEXT_ON_SOLID"], pal["SUCCESS_HOVER"], pal["SUCCESS"]),
        (pal["SUCCESS_BG"], pal["SUCCESS_TEXT"], pal["SUCCESS_BG"], pal["SUCCESS_BORDER"]),
    )
    g["PULSE_WARN"] = (
        (pal["DANGER"], pal["TEXT_ON_SOLID"], pal["DANGER_HOVER"], pal["WARNING"]),
        (pal["WARNING_BG"], pal["WARNING_TEXT"], pal["WARNING_BG"], pal["DANGER_BORDER"]),
    )

    # 3-Tier Button Hierarchy Presets (Dual tuples for CTkButton so they auto-switch!)
    g["BTN_PRIMARY"] = {
        "fg_color": T["ACCENT"],
        "text_color": T["TEXT_ON_SOLID"],
        "hover_color": T["ACCENT_HOVER"],
        "border_width": 0,
    }
    g["BTN_PRIMARY_SUCCESS"] = {
        "fg_color": T["SUCCESS"],
        "text_color": T["TEXT_ON_SOLID"],
        "hover_color": T["SUCCESS_HOVER"],
        "border_width": 0,
    }
    g["BTN_SECONDARY"] = {
        "fg_color": T["BG_ELEVATED"],
        "text_color": T["TEXT_SECONDARY"],
        "hover_color": T["BG_HOVER"],
        "border_width": 1,
        "border_color": T["BORDER_DEFAULT"],
    }
    g["BTN_SECONDARY_INFO"] = {
        "fg_color": T["BG_ELEVATED"],
        "text_color": T["TEXT_PRIMARY"],
        "hover_color": T["BG_HOVER"],
        "border_width": 1,
        "border_color": T["BORDER_DEFAULT"],
    }
    g["BTN_SECONDARY_ACCENT"] = {
        "fg_color": T["BG_ELEVATED"],
        "text_color": T["ACCENT_TEXT"],
        "hover_color": T["ACCENT_BG"],
        "border_width": 1,
        "border_color": T["BORDER_DEFAULT"],
    }
    g["BTN_GHOST_DANGER"] = {
        "fg_color": "transparent",
        "text_color": T["DANGER_TEXT"],
        "hover_color": T["DANGER_BG"],
        "border_width": 1,
        "border_color": T["DANGER_BORDER"],
    }
    g["BTN_SUBTLE_ICON"] = {
        "fg_color": T["BG_ELEVATED"],
        "text_color": T["TEXT_SECONDARY"],
        "hover_color": T["BG_HOVER"],
        "border_width": 1,
        "border_color": T["BORDER_DEFAULT"],
    }


def set_mode(mode="dark", apply_ctk=True):
    """Switch active theme between 'dark' and 'light'."""
    global CURRENT_MODE
    m = "light" if str(mode or "").strip().lower() == "light" else "dark"
    CURRENT_MODE = m
    _sync_module_globals()
    if apply_ctk:
        try:
            ctk.set_appearance_mode("Light" if m == "light" else "Dark")
        except Exception:
            pass
    return m


# Initialize defaults on module import
_sync_module_globals()

# =============================================================================
# 4. NATIVE TK & NESTED CTK LIVE THEME BINDING & TREE REFRESH
# =============================================================================
def bind_tk_theme(widget, bg=None, fg=None):
    """Tag a native tk widget with theme token names so live theme toggle re-colors it."""
    if bg is not None:
        widget._theme_bg_token = bg
    if fg is not None:
        widget._theme_fg_token = fg
    return widget


def refresh_tk_tree(root):
    """Walk widget tree and update all tagged native tk widgets AND any CTk children nested inside them.

    Crucially fixes CustomTkinter's bug where CTkButton/CTkLabel/CTkFrame placed inside a raw
    tk.Frame freezes its bg_color to the single hex string active at creation time.
    """
    if root is None:
        return
    ctk_base = getattr(ctk, "CTkBaseClass", None)
    stack = [root]
    while stack:
        w = stack.pop()
        try:
            if not w.winfo_exists():
                continue
        except Exception:
            continue

        bg_tok = getattr(w, "_theme_bg_token", None)
        fg_tok = getattr(w, "_theme_fg_token", None)
        if bg_tok or fg_tok:
            kw = {}
            if bg_tok:
                kw["bg"] = c(bg_tok)
            if fg_tok:
                kw["fg"] = c(fg_tok)
            if kw:
                try:
                    tk.Widget.configure(w, **kw)
                except Exception:
                    try:
                        w.configure(**kw)
                    except Exception:
                        pass
            if isinstance(w, tk.Text):
                try:
                    w.configure(
                        insertbackground=c("TEXT_PRIMARY"),
                        selectbackground=c("ACCENT"),
                        selectforeground="#ffffff",
                    )
                except Exception:
                    pass

        # If this widget is a CTk widget sitting directly inside a themed native tk.Frame,
        # keep its bg_color synchronized to the dual tuple of its parent tk.Frame!
        parent_w = getattr(w, "master", None)
        parent_bg_tok = getattr(parent_w, "_theme_bg_token", None) if parent_w is not None else None
        if parent_bg_tok and parent_bg_tok in T:
            is_ctk_child = (ctk_base is not None and isinstance(w, ctk_base)) or hasattr(w, "_bg_color")
            if is_ctk_child:
                try:
                    w.configure(bg_color=T[parent_bg_tok])
                except Exception:
                    pass

        try:
            children = w.winfo_children()
            if children:
                stack.extend(children)
        except Exception:
            pass


# =============================================================================
# 5. SHARED FONT CACHE HELPER
# =============================================================================
_LOCAL_FONT_CACHE = {}


def get_font(app=None, size=FONT_BODY, weight="normal", slant="roman", underline=False, family=None):
    """Ambil CTkFont ter-cache dari app._get_font() atau cache modul lokal."""
    if app is not None and hasattr(app, "_get_font"):
        try:
            return app._get_font(size=size, weight=weight, slant=slant, underline=underline, family=family)
        except Exception:
            pass
    key = (family, int(size), str(weight), str(slant), bool(underline))
    fnt = _LOCAL_FONT_CACHE.get(key)
    if fnt is None:
        kw = {"size": int(size), "weight": str(weight), "slant": str(slant), "underline": bool(underline)}
        if family:
            kw["family"] = family
        fnt = ctk.CTkFont(**kw)
        _LOCAL_FONT_CACHE[key] = fnt
    return fnt


# =============================================================================
# 6. LIGHTWEIGHT NATIVE READ-ONLY TEXTBOX (NO CTK CANVAS / NO EXTRA SCROLLBARS)
# =============================================================================
class FastTextBox(tk.Text):
    """Pengganti CTkTextbox read-only berbasis tk.Text native untuk kartu tiket.

    Memangkas 1 tk.Canvas + 2 CTkScrollbar per kartu sambil tetap mendukung
    seleksi/copy teks, tag warna, word wrap, dan live Dark/Light switching.
    """

    def __init__(
        self,
        master,
        height=65,
        fg_color=None,
        text_color=None,
        font=None,
        wrap="word",
        ui_scale=0.8,
        padx=8,
        pady=6,
        bg_token="BG_INSET",
        fg_token="TEXT_SECONDARY",
        **_kwargs,
    ):
        self._ui_scale = float(ui_scale) if ui_scale and ui_scale > 0 else 1.0
        self._theme_bg_token = bg_token
        self._theme_fg_token = fg_token

        if fg_color and fg_color != "transparent":
            bg_val = fg_color[0 if CURRENT_MODE == "light" else 1] if isinstance(fg_color, (tuple, list)) else fg_color
        else:
            bg_val = c(bg_token)

        if text_color:
            fg_val = text_color[0 if CURRENT_MODE == "light" else 1] if isinstance(text_color, (tuple, list)) else text_color
        else:
            fg_val = c(fg_token)

        est_lines = max(2, min(14, int(round(float(height or 60) / 16.0))))

        tk_kw = {
            "height": est_lines,
            "width": 10,
            "bg": bg_val,
            "fg": fg_val,
            "insertbackground": c("TEXT_PRIMARY"),
            "selectbackground": c("ACCENT"),
            "selectforeground": "#ffffff",
            "wrap": wrap or "word",
            "bd": 0,
            "highlightthickness": 0,
            "relief": "flat",
            "padx": padx,
            "pady": pady,
            "exportselection": True,
            "cursor": "xterm",
        }
        if font is not None:
            if hasattr(font, "create_scaled_tuple"):
                try:
                    tk_kw["font"] = font.create_scaled_tuple(self._ui_scale)
                except Exception:
                    tk_kw["font"] = font
            else:
                tk_kw["font"] = font

        super().__init__(master, **tk_kw)
        self.bind("<MouseWheel>", self._on_mousewheel, add="+")

    def _on_mousewheel(self, event):
        """Teruskan scroll roda mouse ke CTkScrollableFrame induk jika teks tidak overflow."""
        try:
            top_v, bot_v = self.yview()
            if (top_v <= 0.0 and event.delta > 0) or (bot_v >= 1.0 and event.delta < 0) or (top_v <= 0.0 and bot_v >= 1.0):
                p = self.master
                while p is not None:
                    canvas = getattr(p, "_parent_canvas", None)
                    if canvas is not None:
                        canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")
                        return "break"
                    p = getattr(p, "master", None)
        except Exception:
            pass
        return None

    def configure(self, cnf=None, **kwargs):
        if "text_color" in kwargs:
            tc = kwargs.pop("text_color")
            kwargs["fg"] = tc[0 if CURRENT_MODE == "light" else 1] if isinstance(tc, (tuple, list)) else tc
        if "fg_color" in kwargs:
            fgc = kwargs.pop("fg_color")
            if fgc and fgc != "transparent":
                kwargs["bg"] = fgc[0 if CURRENT_MODE == "light" else 1] if isinstance(fgc, (tuple, list)) else fgc
            else:
                kwargs["bg"] = c(getattr(self, "_theme_bg_token", "BG_INSET"))
        kwargs.pop("border_spacing", None)
        kwargs.pop("corner_radius", None)
        return super().configure(cnf, **kwargs)
