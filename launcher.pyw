import sys
import os
import importlib
import subprocess
import atexit

# =======================================================
# 1. BUNDLE DEPENDENCIES UNTUK PYINSTALLER
# =======================================================
import tkinter
from tkinter import ttk, messagebox, Toplevel
import customtkinter
import bs4
import requests
import json
import re
import threading
import time
import urllib.parse
import PIL
from PIL import Image, ImageTk

# =======================================================
# 2. ATUR PATH DINAMIS (100% PORTABLE DALAM FOLDER BOT)
# =======================================================
if getattr(sys, 'frozen', False):
    base_dir = os.path.dirname(sys.executable)
else:
    base_dir = os.path.dirname(os.path.abspath(__file__))

os.chdir(base_dir)
sys.path.insert(0, base_dir)

# =======================================================
# 3. MANAJEMEN BACKGROUND NODE.JS
# =======================================================
node_process = None

def jalankan_server_node():
    global node_process

    # Sesuaikan dengan nama file javascript kamu!
    # (Misal: server.js atau browser_api.js)
    js_file_path = os.path.join(base_dir, "server.js")

    if os.path.exists(js_file_path):
        try:
            # 0x08000000 (CREATE_NO_WINDOW) adalah flag Windows agar
            # CMD Node.js berjalan diam-diam tanpa memunculkan layar hitam.
            node_process = subprocess.Popen(
                ["node", js_file_path],
                cwd=base_dir,
                creationflags=0x08000000,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL
            )
        except Exception:
            # Jika Node.js belum terinstall di komputer, proses ini diabaikan
            pass

def matikan_server_node():
    global node_process
    if node_process:
        # Hentikan server Node.js saat aplikasi Python ditutup
        node_process.terminate()

# Daftarkan fungsi pembersih ke sistem Python
atexit.register(matikan_server_node)


# =======================================================
# 4. MULAI APLIKASI UTAMA
# =======================================================
def mulai_aplikasi():
    try:
        # Pancing Node.js hidup sebelum GUI CustomTkinter muncul
        jalankan_server_node()

        import app
        importlib.reload(app)

        aplikasi = app.AplikasiKomplain()
        aplikasi.mainloop()

    except Exception as e:
        import tkinter as tk
        from tkinter import messagebox
        root = tk.Tk()
        root.withdraw()
        messagebox.showerror(
            "Fatal Error",
            f"Gagal memuat sistem utama:\n{str(e)}\n\nPastikan file app.py dkk berada di folder yang sama dengan .exe"
        )

if __name__ == "__main__":
    mulai_aplikasi()
