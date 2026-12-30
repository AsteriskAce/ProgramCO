"""Modul Synkronisasi Folder (Multi-Threaded D:\ <-> V:\) & Pengingat Backup Keluar/Logout."""

import concurrent.futures
import json
import os
import shutil
import threading
from tkinter import messagebox

import customtkinter as ctk

from constants import APP_DIR, SMART_ASSISTANT_CENTRAL_DIR


class SyncToolsMixin:
    """Mixin synkronisasi folder dan pengingat backup untuk AplikasiKomplain."""

    def _deteksi_folder_sync_otomatis(self):
        """Deteksi pasangan (folder_d, folder_v) otomatis dari lokasi folder APP_DIR aktif (mis. V:\ardan\bot atau V:\ardan -> D:\ardan & V:\ardan)."""
        app_abs = os.path.abspath(APP_DIR)
        base_app = os.path.basename(app_abs).strip()
        parent_dir = os.path.dirname(app_abs)
        nama_parent = os.path.basename(parent_dir).strip()

        if nama_parent and ":" not in nama_parent:
            nama_folder = nama_parent
        elif base_app and ":" not in base_app:
            nama_folder = base_app
        else:
            nama_folder = "dana"

        return f"D:\\{nama_folder}", f"V:\\{nama_folder}"


    def _pindai_diff_folder_sync(self, src_dir, dst_dir):
        """Pindai file baru/lebih baru (>2 dtk) dari src_dir ke dst_dir (sama seperti sync.bat)."""
        src_clean = os.path.abspath(src_dir)
        dst_clean = os.path.abspath(dst_dir)
        if not os.path.isdir(src_clean):
            return None, f"Folder sumber tidak ditemukan: {src_clean}"
        daftar = []
        for root, _dirs, files in os.walk(src_clean):
            for fname in files:
                src_p = os.path.join(root, fname)
                rel = os.path.relpath(src_p, src_clean)
                dst_p = os.path.join(dst_clean, rel)
                try:
                    st_src = os.stat(src_p)
                except OSError:
                    continue
                status = ""
                if not os.path.exists(dst_p):
                    status = "BARU"
                else:
                    try:
                        st_dst = os.stat(dst_p)
                        if (st_src.st_mtime - st_dst.st_mtime) > 2.0:
                            status = "UPDATE"
                    except OSError:
                        status = "UPDATE"
                if status:
                    daftar.append({
                        "src": src_p,
                        "dst": dst_p,
                        "rel": rel,
                        "name": fname,
                        "mtime": st_src.st_mtime,
                        "status": status,
                    })
        return daftar, ""


    def _pindai_cleanup_folder_sync(self, ref_dir, target_dir):
        """Pindai file/folder yatim piatu di target_dir yang tidak ada di ref_dir."""
        ref_clean = os.path.abspath(ref_dir)
        tgt_clean = os.path.abspath(target_dir)
        if not os.path.isdir(tgt_clean):
            return None, f"Folder target tidak ditemukan: {tgt_clean}"
        if not os.path.isdir(ref_clean):
            return None, f"Folder acuan tidak ditemukan: {ref_clean}"
        daftar = []
        for root, dirs, files in os.walk(tgt_clean, topdown=True):
            rel_root = os.path.relpath(root, tgt_clean)
            keep_dirs = []
            for dname in list(dirs):
                rel_d = dname if rel_root == "." else os.path.join(rel_root, dname)
                if not os.path.exists(os.path.join(ref_clean, rel_d)):
                    daftar.append({"path": os.path.join(root, dname), "rel": rel_d + "\\", "name": dname, "is_dir": True})
                else:
                    keep_dirs.append(dname)
            dirs[:] = keep_dirs
            for fname in files:
                rel_f = fname if rel_root == "." else os.path.join(rel_root, fname)
                if not os.path.exists(os.path.join(ref_clean, rel_f)):
                    daftar.append({"path": os.path.join(root, fname), "rel": rel_f, "name": fname, "is_dir": False})
        return daftar, ""


    def _tampilkan_pengingat_backup_keluar(self, mode="close"):
        """Popup pengingat backup data (V -> D) sebelum menutup aplikasi (X) atau logout."""
        if getattr(self, "_exit_backup_dialog_open", False):
            return
        self._exit_backup_dialog_open = True

        is_logout = (mode == "logout")
        aksi_lbl = "logout" if is_logout else "menutup aplikasi"
        judul_hdr = "💾  BACKUP DATA SEBELUM LOGOUT" if is_logout else "💾  BACKUP DATA SEBELUM KELUAR"
        teks_lewati = "Logout Saja" if is_logout else "Keluar Saja"

        folder_d, folder_v = self._deteksi_folder_sync_otomatis()

        win = ctk.CTkToplevel(self)
        win.title("Pengingat Backup Data" + (" - Logout" if is_logout else " - Keluar"))
        w_w, w_h = 500, 240
        self.update_idletasks()
        px = max(20, self.winfo_x() + (self.winfo_width() // 2) - (w_w // 2))
        py = max(20, self.winfo_y() + (self.winfo_height() // 2) - (w_h // 2))
        win.geometry(f"{w_w}x{w_h}+{px}+{py}")
        win.attributes("-topmost", True)
        win.resizable(False, False)
        win.grab_set()

        def tutup_batal(_e=None):
            self._exit_backup_dialog_open = False
            if win.winfo_exists():
                win.destroy()

        win.protocol("WM_DELETE_WINDOW", tutup_batal)
        win.bind("<Escape>", tutup_batal)

        box = ctk.CTkFrame(win, fg_color=self.BG_MAIN, corner_radius=12, border_width=2, border_color=self.COLOR_ACCENT)
        box.pack(fill="both", expand=True, padx=8, pady=8)

        ctk.CTkLabel(
            box, text=judul_hdr,
            font=ctk.CTkFont(size=15, weight="bold"), text_color=self.COLOR_ACCENT
        ).pack(pady=(16, 8))

        lbl_pesan = ctk.CTkLabel(
            box,
            text=f"⏳ Memeriksa perubahan file di {folder_v} → {folder_d}...",
            font=ctk.CTkFont(size=12), text_color="#cdd6f4",
            justify="center", wraplength=445
        )
        lbl_pesan.pack(pady=(0, 18), padx=16, expand=True)

        row_b = ctk.CTkFrame(box, fg_color="transparent")
        row_b.pack(fill="x", padx=16, pady=(0, 14))
        row_b.columnconfigure(0, weight=1)
        row_b.columnconfigure(1, weight=1)
        row_b.columnconfigure(2, weight=2)

        ctk.CTkButton(
            row_b, text="Batal", height=36,
            fg_color="#313244", hover_color="#45475a", text_color="white",
            font=ctk.CTkFont(size=11, weight="bold"),
            command=tutup_batal
        ).grid(row=0, column=0, padx=(0, 5), sticky="ew")

        def lanjut_tanpa_backup():
            self._exit_backup_dialog_open = False
            if win.winfo_exists():
                win.destroy()
            if is_logout:
                self._eksekusi_logout()
            else:
                self._eksekusi_keluar_aplikasi()

        ctk.CTkButton(
            row_b, text=teks_lewati, height=36,
            fg_color="#451e28", hover_color="#5c2635", text_color=self.COLOR_DANGER,
            border_width=1, border_color=self.COLOR_DANGER,
            font=ctk.CTkFont(size=11, weight="bold"),
            command=lanjut_tanpa_backup
        ).grid(row=0, column=1, padx=5, sticky="ew")

        def buka_backup():
            self._exit_backup_dialog_open = False
            if win.winfo_exists():
                win.destroy()
            self.buka_popup_synkronisasi(auto_mode="V_TO_D", after_action=mode)

        ctk.CTkButton(
            row_b, text="💾 Backup Dulu (V → D)", height=36,
            fg_color=self.COLOR_SUCCESS, text_color="black", hover_color="#8be9fd",
            font=ctk.CTkFont(size=11, weight="bold"),
            command=buka_backup
        ).grid(row=0, column=2, padx=(5, 0), sticky="ew")

        def worker_scan_keluar():
            try:
                if not os.path.isdir(folder_v):
                    teks_h = f"⚠️ Folder {folder_v} tidak terdeteksi.\nYakin ingin {aksi_lbl} tanpa backup?"
                    warna_h = self.COLOR_ORANGE
                else:
                    daftar, err = self._pindai_diff_folder_sync(folder_v, folder_d)
                    if err or daftar is None:
                        teks_h = f"⚠️ Gagal memeriksa {folder_v}: {err}\nTetap ingin {aksi_lbl}?"
                        warna_h = self.COLOR_ORANGE
                    elif len(daftar) > 0:
                        teks_h = (
                            f"Ditemukan {len(daftar)} file baru/lebih baru di {folder_v}\n"
                            f"yang belum tersimpan di {folder_d}.\n"
                            f"Ingin backup dulu sebelum {aksi_lbl}?"
                        )
                        warna_h = self.COLOR_WARNING
                    else:
                        teks_h = (
                            f"✅ Folder {folder_d} sudah up-to-date dengan {folder_v}.\n"
                            f"Yakin ingin {aksi_lbl} sekarang?"
                        )
                        warna_h = self.COLOR_SUCCESS
            except Exception as exc:
                teks_h = f"⚠️ Gagal memeriksa folder backup ({exc}).\nYakin ingin {aksi_lbl}?"
                warna_h = self.COLOR_ORANGE

            def apply_res():
                if win.winfo_exists() and lbl_pesan.winfo_exists():
                    lbl_pesan.configure(text=teks_h, text_color=warna_h)
            self.after(0, apply_res)

        threading.Thread(target=worker_scan_keluar, daemon=True).start()


    def buka_popup_synkronisasi(self, auto_mode=None, after_action=None):
        """Panel Synkronisasi Folder (Python native multi-threaded pengganti sync.bat)."""
        if getattr(self, "menu_terbuka", False):
            self.toggle_menu_samping()

        from tkinter import filedialog

        win = ctk.CTkToplevel(self)
        win.title("Synkronisasi Folder (Multi-Threaded)")
        w_w, w_h = 720, 665
        self.update_idletasks()
        px = max(20, self.winfo_x() + (self.winfo_width() // 2) - (w_w // 2))
        py = max(20, self.winfo_y() + (self.winfo_height() // 2) - (w_h // 2))
        win.geometry(f"{w_w}x{w_h}+{px}+{py}")
        win.minsize(640, 575)
        win.attributes("-topmost", True)

        folder_d_def, folder_v_def = self._deteksi_folder_sync_otomatis()

        hdr = ctk.CTkFrame(win, fg_color=self.BG_CARD, corner_radius=0, height=50)
        hdr.pack(fill="x", side="top")
        hdr.pack_propagate(False)
        ctk.CTkLabel(
            hdr, text="🔄  SYNKRONISASI FOLDER (MULTI-THREADED)",
            font=ctk.CTkFont(size=14, weight="bold"), text_color=self.COLOR_ACCENT
        ).pack(side="left", padx=16, pady=12)

        body = ctk.CTkFrame(win, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=14, pady=10)

        # === BOX SUMBER FILE SMART ASSISTANT JSON (DI ATAS FOLDER D / FOLDER V) ===
        box_sa = ctk.CTkFrame(body, fg_color=self.BG_CARD, corner_radius=8, border_width=1, border_color="#313244")
        box_sa.pack(fill="x", pady=(0, 8))

        row_sa_hdr = ctk.CTkFrame(box_sa, fg_color="transparent")
        row_sa_hdr.pack(fill="x", padx=10, pady=(7, 3))
        ctk.CTkLabel(
            row_sa_hdr, text="🧠  Smart Assistant JSON",
            font=ctk.CTkFont(size=11, weight="bold"), text_color=self.COLOR_ACCENT
        ).pack(side="left")

        lbl_sa_status = ctk.CTkLabel(
            row_sa_hdr, text="",
            font=ctk.CTkFont(size=10, weight="bold"), text_color=self.COLOR_SUCCESS
        )
        lbl_sa_status.pack(side="right")

        row_sa_inp = ctk.CTkFrame(box_sa, fg_color="transparent")
        row_sa_inp.pack(fill="x", padx=10, pady=(0, 8))

        ent_sa_path = ctk.CTkEntry(row_sa_inp, height=28, placeholder_text=r"V:\dana\bot\smart_assistant.json")
        ent_sa_path.pack(side="left", fill="x", expand=True, padx=(0, 5))

        def _update_sa_status_ui(path_cek=None):
            if not lbl_sa_status.winfo_exists():
                return
            p_akt, mode_l, ada_f = self._info_sumber_smart_assistant(path_override=path_cek)
            if ada_f:
                lbl_sa_status.configure(
                    text=f"● {mode_l} • File ditemukan",
                    text_color=self.COLOR_SUCCESS
                )
            else:
                lbl_sa_status.configure(
                    text=f"● {mode_l} • Belum ada (dibuat saat simpan)",
                    text_color=self.COLOR_WARNING
                )

        def _segarkan_cache_dan_ui_sa():
            self._sa_cache_mtime = None
            self._sa_cache_data = None
            self._sa_cache_path = None
            self._quick_ai_render_sig = None
            try:
                if hasattr(self, "frame_quick_ai_result") and self.frame_quick_ai_result.winfo_exists() and self.frame_quick_ai_result.winfo_manager():
                    self._refresh_quick_ai_search(force=True)
            except Exception:
                pass

        def pilih_file_sa():
            sa_cur = ent_sa_path.get().strip() or self._get_smart_assistant_file()
            init_dir = os.path.dirname(sa_cur) if sa_cur and os.path.isdir(os.path.dirname(sa_cur)) else (
                SMART_ASSISTANT_CENTRAL_DIR if os.path.isdir(SMART_ASSISTANT_CENTRAL_DIR) else APP_DIR
            )
            fp = filedialog.askopenfilename(
                parent=win,
                title="Pilih File smart_assistant.json",
                initialdir=init_dir,
                filetypes=[("JSON Database", "*.json"), ("All Files", "*.*")]
            )
            if fp:
                ent_sa_path.delete(0, "end")
                ent_sa_path.insert(0, os.path.normpath(fp))
                _update_sa_status_ui(path_cek=fp)

        def simpan_file_sa():
            raw_p = ent_sa_path.get().strip()
            if not raw_p:
                reset_auto_sa()
                return
            norm_p = os.path.normpath(raw_p)
            if os.path.isdir(norm_p):
                norm_p = os.path.join(norm_p, "smart_assistant.json")
            elif not norm_p.lower().endswith(".json"):
                norm_p = norm_p + ".json"

            # Validasi format JSON jika file sudah ada
            if os.path.isfile(norm_p):
                try:
                    with open(norm_p, "r", encoding="utf-8-sig") as f_chk:
                        parsed_chk = json.load(f_chk)
                    if not isinstance(parsed_chk, list):
                        self.tampilkan_popup_modern("Format JSON Tidak Valid", "File smart_assistant.json harus berisi daftar (array JSON `[...]`).", "error")
                        return
                except Exception as exc_j:
                    self.tampilkan_popup_modern("Gagal Membaca JSON", f"File tidak dapat dibaca sebagai JSON:\n{exc_j}", "error")
                    return

            self.config_data["smart_assistant_path"] = norm_p
            self.save_config()
            ent_sa_path.delete(0, "end")
            ent_sa_path.insert(0, norm_p)
            _update_sa_status_ui()
            _segarkan_cache_dan_ui_sa()
            self.tampilkan_toast_kecil(f"Smart Assistant diubah ke: {os.path.basename(norm_p)}", 2400, "success")

        def reset_auto_sa():
            self.config_data["smart_assistant_path"] = ""
            self.save_config()
            p_auto = self._get_smart_assistant_file()
            ent_sa_path.delete(0, "end")
            ent_sa_path.insert(0, p_auto)
            _update_sa_status_ui()
            _segarkan_cache_dan_ui_sa()
            self.tampilkan_toast_kecil(f"Smart Assistant kembali ke Auto ({p_auto})", 2400, "info")

        ctk.CTkButton(
            row_sa_inp, text="📂 Pilih", width=68, height=28,
            fg_color="#313244", text_color=self.COLOR_WARNING, hover_color="#45475a",
            font=ctk.CTkFont(size=10, weight="bold"), command=pilih_file_sa
        ).pack(side="left", padx=(0, 4))

        ctk.CTkButton(
            row_sa_inp, text="💾", width=34, height=28,
            fg_color="#244034", text_color=self.COLOR_SUCCESS, hover_color="#2f5746",
            border_width=1, border_color=self.COLOR_SUCCESS,
            font=ctk.CTkFont(size=11, weight="bold"), command=simpan_file_sa
        ).pack(side="left", padx=(0, 4))

        ctk.CTkButton(
            row_sa_inp, text="↺", width=34, height=28,
            fg_color="#313244", text_color=self.COLOR_ACCENT, hover_color="#45475a",
            font=ctk.CTkFont(size=12, weight="bold"), command=reset_auto_sa
        ).pack(side="left")

        ent_sa_path.insert(0, self._get_smart_assistant_file())
        ent_sa_path.bind("<Return>", lambda _e: simpan_file_sa())
        _update_sa_status_ui()

        box_path = ctk.CTkFrame(body, fg_color=self.BG_CARD, corner_radius=8, border_width=1, border_color="#313244")
        box_path.pack(fill="x", pady=(0, 8))
        box_path.columnconfigure(1, weight=1)
        box_path.columnconfigure(3, weight=1)

        ctk.CTkLabel(box_path, text="Folder D:", font=ctk.CTkFont(size=11, weight="bold"), text_color="#cba6f7").grid(row=0, column=0, padx=(10, 4), pady=8, sticky="w")
        ent_d = ctk.CTkEntry(box_path, height=28)
        ent_d.insert(0, folder_d_def)
        ent_d.grid(row=0, column=1, padx=(0, 10), pady=8, sticky="ew")

        ctk.CTkLabel(box_path, text="Folder V:", font=ctk.CTkFont(size=11, weight="bold"), text_color="#cba6f7").grid(row=0, column=2, padx=(4, 4), pady=8, sticky="w")
        ent_v = ctk.CTkEntry(box_path, height=28)
        ent_v.insert(0, folder_v_def)
        ent_v.grid(row=0, column=3, padx=(0, 10), pady=8, sticky="ew")

        row_aksi = ctk.CTkFrame(body, fg_color="transparent")
        row_aksi.pack(fill="x", pady=(0, 8))
        for ci in range(4):
            row_aksi.columnconfigure(ci, weight=1, uniform="sync_btns")

        sync_state = {"busy": False, "cancel": False, "pending_mode": None, "pending_items": [], "completed_ok": False}

        btn_d2v = ctk.CTkButton(row_aksi, text="⬆ Update V (D→V)", height=32, fg_color="#2a3b4d", hover_color="#3b536b", font=ctk.CTkFont(size=11, weight="bold"))
        btn_d2v.grid(row=0, column=0, padx=(0, 4), sticky="ew")

        btn_v2d = ctk.CTkButton(row_aksi, text="⬇ Update D (V→D)", height=32, fg_color="#244034", hover_color="#2f5746", text_color=self.COLOR_SUCCESS, font=ctk.CTkFont(size=11, weight="bold"))
        btn_v2d.grid(row=0, column=1, padx=4, sticky="ew")

        btn_2way = ctk.CTkButton(row_aksi, text="⇄ Sync 2 Arah", height=32, fg_color="#313244", hover_color="#45475a", text_color=self.COLOR_ACCENT, font=ctk.CTkFont(size=11, weight="bold"))
        btn_2way.grid(row=0, column=2, padx=4, sticky="ew")

        btn_clean = ctk.CTkButton(row_aksi, text="🗑 Bersihkan D", height=32, fg_color="#451e28", hover_color="#5c2635", text_color=self.COLOR_DANGER, font=ctk.CTkFont(size=11, weight="bold"))
        btn_clean.grid(row=0, column=3, padx=(4, 0), sticky="ew")

        lbl_status = ctk.CTkLabel(body, text="Pilih salah satu aksi di atas untuk memindai preview file.", font=ctk.CTkFont(size=11, weight="bold"), text_color=self.COLOR_WARNING, anchor="w")
        lbl_status.pack(fill="x", pady=(0, 4))

        prog = ctk.CTkProgressBar(body, height=10, progress_color=self.COLOR_SUCCESS)
        prog.pack(fill="x", pady=(0, 8))
        prog.set(0)

        txt_log = ctk.CTkTextbox(body, font=ctk.CTkFont(family="Consolas", size=11), fg_color="#181825", text_color="#cdd6f4", wrap="none")
        txt_log.pack(fill="both", expand=True, pady=(0, 8))

        row_exec = ctk.CTkFrame(body, fg_color="transparent")
        row_exec.pack(fill="x")

        btn_jalankan = ctk.CTkButton(
            row_exec, text="▶  KONFIRMASI & JALANKAN", height=36,
            fg_color=self.COLOR_SUCCESS, text_color="black", hover_color="#8be9fd",
            font=ctk.CTkFont(size=12, weight="bold"), state="disabled"
        )
        btn_jalankan.pack(side="left", fill="x", expand=True, padx=(0, 6))

        btn_lanjut_keluar = None
        if after_action in ("close", "logout"):
            lbl_lanjut = "🚪 Lanjut Logout" if after_action == "logout" else "🚪 Lanjut Keluar"

            def eksekusi_lanjut_aksi():
                if sync_state["busy"]:
                    return
                if win.winfo_exists():
                    win.destroy()
                if after_action == "logout":
                    self._eksekusi_logout()
                else:
                    self._eksekusi_keluar_aplikasi()

            btn_lanjut_keluar = ctk.CTkButton(
                row_exec, text=lbl_lanjut, width=132, height=36,
                fg_color="#451e28", text_color=self.COLOR_DANGER, hover_color="#5c2635",
                border_width=1, border_color=self.COLOR_DANGER,
                font=ctk.CTkFont(size=11, weight="bold"),
                command=eksekusi_lanjut_aksi
            )
            btn_lanjut_keluar.pack(side="right", padx=(6, 0))

            def on_close_sync_win():
                if sync_state["busy"]:
                    sync_state["cancel"] = True
                    return
                lanjut_auto = bool(sync_state.get("completed_ok", False))
                if win.winfo_exists():
                    win.destroy()
                if lanjut_auto:
                    if after_action == "logout":
                        self._eksekusi_logout()
                    else:
                        self._eksekusi_keluar_aplikasi()

            win.protocol("WM_DELETE_WINDOW", on_close_sync_win)

        btn_stop = ctk.CTkButton(
            row_exec, text="⏹ BATAL", width=100, height=36,
            fg_color="#451e28", text_color=self.COLOR_DANGER, hover_color="#5c2635",
            font=ctk.CTkFont(size=11, weight="bold"), state="disabled"
        )
        btn_stop.pack(side="right")

        def tulis_log(teks, clear=False):
            def _u():
                if not txt_log.winfo_exists():
                    return
                txt_log.configure(state="normal")
                if clear:
                    txt_log.delete("1.0", "end")
                txt_log.insert("end", teks + "\n")
                txt_log.see("end")
                txt_log.configure(state="disabled")
            self.after(0, _u)

        def set_busy(flag):
            sync_state["busy"] = flag
            st_aksi = "disabled" if flag else "normal"
            for b in (btn_d2v, btn_v2d, btn_2way, btn_clean):
                if b.winfo_exists():
                    b.configure(state=st_aksi)
            if btn_stop.winfo_exists():
                btn_stop.configure(state="normal" if flag else "disabled")
            if btn_lanjut_keluar is not None and btn_lanjut_keluar.winfo_exists():
                btn_lanjut_keluar.configure(state="disabled" if flag else "normal")

        def simpan_path_sync():
            fd = ent_d.get().strip()
            fv = ent_v.get().strip()
            if fd and fv:
                self.config_data["sync_folder_d"] = fd
                self.config_data["sync_folder_v"] = fv
                self.save_config()
            return fd, fv

        def mulai_preview(mode_kode):
            if sync_state["busy"]:
                return
            fd, fv = simpan_path_sync()
            sync_state["cancel"] = False
            sync_state["pending_mode"] = None
            sync_state["pending_items"] = []
            btn_jalankan.configure(state="disabled")
            prog.set(0)
            set_busy(True)
            lbl_status.configure(text="⏳ Memindai file secara kilat...", text_color=self.COLOR_ACCENT)
            tulis_log(f"=== MEMINDAI ({mode_kode}) ===\nFolder D: {fd}\nFolder V: {fv}", clear=True)

            def worker_scan():
                try:
                    items_all = []
                    if mode_kode == "D_TO_V":
                        lst, err = self._pindai_diff_folder_sync(fd, fv)
                        if err:
                            raise RuntimeError(err)
                        items_all = [("COPY", x) for x in lst]
                    elif mode_kode == "V_TO_D":
                        lst, err = self._pindai_diff_folder_sync(fv, fd)
                        if err:
                            raise RuntimeError(err)
                        items_all = [("COPY", x) for x in lst]
                    elif mode_kode == "TWO_WAY":
                        lst1, err1 = self._pindai_diff_folder_sync(fd, fv)
                        if err1:
                            raise RuntimeError(err1)
                        lst2, err2 = self._pindai_diff_folder_sync(fv, fd)
                        if err2:
                            raise RuntimeError(err2)
                        items_all = [("COPY", x) for x in lst1] + [("COPY", x) for x in lst2]
                    elif mode_kode == "CLEAN_D":
                        lst, err = self._pindai_cleanup_folder_sync(fv, fd)
                        if err:
                            raise RuntimeError(err)
                        items_all = [("DEL", x) for x in lst]

                    def selesai_scan():
                        set_busy(False)
                        if not items_all:
                            lbl_status.configure(text="✅ [AMAN] 100% — Tidak ada file baru/sampah (up-to-date).", text_color=self.COLOR_SUCCESS)
                            prog.set(1.0)
                            tulis_log("Tidak ada file yang perlu diproses.")
                            return
                        sync_state["pending_mode"] = mode_kode
                        sync_state["pending_items"] = items_all
                        for kind, it in items_all[:300]:
                            if kind == "DEL":
                                tag = "[FOLDER]" if it["is_dir"] else "[FILE]  "
                                tulis_log(f"  {tag} {it['rel']}")
                            else:
                                tag = f"[{it['status']:<6}]"
                                arah = "D→V" if it["src"].lower().startswith(fd.lower()) else "V→D"
                                tulis_log(f"  {tag} ({arah}) {it['rel']}")
                        if len(items_all) > 300:
                            tulis_log(f"  ... dan {len(items_all) - 300} item lainnya.")
                        lbl_status.configure(
                            text=f"Ditemukan {len(items_all)} item siap diproses. Klik KONFIRMASI & JALANKAN.",
                            text_color=self.COLOR_WARNING
                        )
                        btn_jalankan.configure(state="normal")

                    self.after(0, selesai_scan)
                except Exception as exc:
                    err_s = str(exc)
                    self.after(0, lambda m=err_s: (
                        set_busy(False),
                        lbl_status.configure(text=f"❌ {m}", text_color=self.COLOR_DANGER),
                        tulis_log(f"[ERROR] {m}")
                    ))

            threading.Thread(target=worker_scan, daemon=True).start()

        def eksekusi_terkonfirmasi():
            items_run = list(sync_state.get("pending_items") or [])
            mode_run = sync_state.get("pending_mode")
            if not items_run or sync_state["busy"]:
                return
            if mode_run == "CLEAN_D":
                if not messagebox.askyesno(
                    "Konfirmasi Hapus Permanen",
                    f"Yakin ingin MENGHAPUS {len(items_run)} file/folder di Drive D secara permanen?",
                    parent=win
                ):
                    return

            sync_state["cancel"] = False
            btn_jalankan.configure(state="disabled")
            set_busy(True)
            prog.set(0)
            tulis_log(f"\n--- MEMULAI EKSEKUSI ({len(items_run)} item, 8 thread) ---")

            def copy_satu(it):
                if sync_state["cancel"]:
                    return ("CANCEL", it["name"], "")
                try:
                    parent = os.path.dirname(it["dst"])
                    os.makedirs(parent, exist_ok=True)
                    if os.path.exists(it["dst"]):
                        try:
                            os.chmod(it["dst"], 0o666)
                        except Exception:
                            pass
                    shutil.copy2(it["src"], it["dst"])
                    return ("OK", it["name"], "")
                except Exception as exc:
                    return ("ERR", it["rel"], str(exc))

            def worker_exec():
                total = len(items_run)
                ok_cnt = 0
                err_list = []
                done_cnt = 0

                if mode_run == "CLEAN_D":
                    for _k, it in items_run:
                        if sync_state["cancel"]:
                            break
                        try:
                            if it["is_dir"]:
                                shutil.rmtree(it["path"], ignore_errors=False)
                            else:
                                try:
                                    os.chmod(it["path"], 0o666)
                                except Exception:
                                    pass
                                os.remove(it["path"])
                            ok_cnt += 1
                        except Exception as exc:
                            err_list.append((it["rel"], str(exc)))
                        done_cnt += 1
                        pct = done_cnt / max(1, total)
                        self.after(0, lambda p=pct, d=done_cnt, t=total, nm=it["name"]: (
                            prog.set(p) if prog.winfo_exists() else None,
                            lbl_status.configure(text=f"🗑 [{int(p*100)}% | {d}/{t}] Menghapus: {nm}", text_color=self.COLOR_DANGER) if lbl_status.winfo_exists() else None
                        ))
                else:
                    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as ex:
                        futs = [ex.submit(copy_satu, it) for _k, it in items_run]
                        for fut in concurrent.futures.as_completed(futs):
                            st, nm, msg = fut.result()
                            if st == "OK":
                                ok_cnt += 1
                            elif st == "ERR":
                                err_list.append((nm, msg))
                            done_cnt += 1
                            pct = done_cnt / max(1, total)
                            self.after(0, lambda p=pct, d=done_cnt, t=total, n=nm: (
                                prog.set(p) if prog.winfo_exists() else None,
                                lbl_status.configure(text=f"⚡ [{int(p*100)}% | {d}/{t}] {n}", text_color=self.COLOR_WARNING) if lbl_status.winfo_exists() else None
                            ))

                def selesai_exec():
                    set_busy(False)
                    sync_state["pending_items"] = []
                    if sync_state["cancel"]:
                        lbl_status.configure(text=f"⏹ Dibatalkan ({ok_cnt}/{total} selesai).", text_color=self.COLOR_WARNING)
                        tulis_log(f"[BATAL] {ok_cnt} berhasil sebelum dibatalkan.")
                    elif err_list:
                        lbl_status.configure(text=f"⚠️ Selesai: {ok_cnt} berhasil, {len(err_list)} gagal/terkunci.", text_color=self.COLOR_WARNING)
                        tulis_log(f"[SELESAI DENGAN CATATAN] Berhasil: {ok_cnt}, Gagal/Terkunci: {len(err_list)}")
                        for fn, em in err_list[:30]:
                            tulis_log(f"  [GAGAL] {fn} -> {em}")
                    else:
                        sync_state["completed_ok"] = True
                        if after_action in ("close", "logout"):
                            aksi_txt = "Logout" if after_action == "logout" else "Keluar"
                            lbl_status.configure(
                                text=f"✅ [SELESAI] 100% ({ok_cnt}/{total} item). Klik 'Lanjut {aksi_txt}' atau tutup jendela ini.",
                                text_color=self.COLOR_SUCCESS
                            )
                            if btn_lanjut_keluar is not None and btn_lanjut_keluar.winfo_exists():
                                btn_lanjut_keluar.configure(
                                    fg_color=self.COLOR_SUCCESS, text_color="black",
                                    hover_color="#8be9fd", border_color=self.COLOR_SUCCESS
                                )
                        else:
                            lbl_status.configure(text=f"✅ [SELESAI] 100% ({ok_cnt}/{total} item berhasil diproses).", text_color=self.COLOR_SUCCESS)
                        tulis_log(f"[SELESAI] 100% ({ok_cnt}/{total} item berhasil).")
                        self.tampilkan_toast_kecil(f"Synkronisasi selesai ({ok_cnt} item)", 2400, "success")

                self.after(0, selesai_exec)

            threading.Thread(target=worker_exec, daemon=True).start()

        def aksi_stop():
            sync_state["cancel"] = True
            lbl_status.configure(text="⏹ Menghentikan proses...", text_color=self.COLOR_DANGER)

        btn_d2v.configure(command=lambda: mulai_preview("D_TO_V"))
        btn_v2d.configure(command=lambda: mulai_preview("V_TO_D"))
        btn_2way.configure(command=lambda: mulai_preview("TWO_WAY"))
        btn_clean.configure(command=lambda: mulai_preview("CLEAN_D"))
        btn_jalankan.configure(command=eksekusi_terkonfirmasi)
        btn_stop.configure(command=aksi_stop)

        if auto_mode:
            win.after(150, lambda: mulai_preview(auto_mode))

