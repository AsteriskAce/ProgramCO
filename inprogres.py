import threading
import time
import os
import sys
import re
import html as html_lib
import requests
from urllib.parse import urlparse, urljoin
from bs4 import BeautifulSoup
import customtkinter as ctk
import theme

APP_DIR = os.path.dirname(os.path.abspath(sys.executable if getattr(sys, "frozen", False) else __file__))


class InprogressHandler:
    def __init__(self, main_app):
        self.main_app = main_app

    # =========================================================================
    # ⚙️ HELPER TIMEOUT EKSTRAK & ANTRE PER IP (DARI PENGATURAN SISTEM)
    # =========================================================================
    def _is_antre_per_ip(self):
        try:
            if hasattr(self.main_app, "is_antre_per_ip"):
                return bool(self.main_app.is_antre_per_ip())
            return bool(self.main_app.config_data.get("antre_per_ip", False))
        except Exception:
            return False

    def _timeout_ekstrak_detik(self):
        try:
            if hasattr(self.main_app, "get_timeout_ekstrak_detik"):
                return int(self.main_app.get_timeout_ekstrak_detik())
            return max(5, min(300, int(self.main_app.config_data.get("timeout_ekstrak_detik", 15))))
        except Exception:
            return 15

    def _http_timeout(self, default_normal=20):
        """Ikuti Timeout Ekstrak CO (Detik) dari Pengaturan (minimal default_normal)."""
        if hasattr(self.main_app, "get_http_timeout"):
            return self.main_app.get_http_timeout(min_read=default_normal)
        t_r = max(int(default_normal), self._timeout_ekstrak_detik())
        t_c = 15 if t_r >= 45 else 10
        return (t_c, t_r)

    def _get_rage_close_host_key(self, base_url):
        if hasattr(self.main_app, "_get_rage_host_key"):
            return self.main_app._get_rage_host_key(base_url)
        p = urlparse(str(base_url or "").strip())
        return (p.netloc or str(base_url or "default")).lower()

    def _get_rage_close_semaphore(self, base_url):
        """Batasi maks. 1 proses tutup CO aktif per IP server HANYA saat opsi 1 Req/IP diaktifkan di Pengaturan."""
        host_key = self._get_rage_close_host_key(base_url)
        lock_obj = getattr(self.main_app, "lock_tiket", None)
        if lock_obj is not None:
            with lock_obj:
                sem_map = getattr(self.main_app, "_rage_close_semaphores", None)
                if not isinstance(sem_map, dict):
                    sem_map = {}
                    self.main_app._rage_close_semaphores = sem_map
                sem = sem_map.get(host_key)
                if sem is None:
                    sem = threading.BoundedSemaphore(1)
                    sem_map[host_key] = sem
                return sem, host_key
        sem_map = getattr(self.main_app, "_rage_close_semaphores", None)
        if not isinstance(sem_map, dict):
            sem_map = {}
            self.main_app._rage_close_semaphores = sem_map
        sem = sem_map.get(host_key)
        if sem is None:
            sem = threading.BoundedSemaphore(1)
            sem_map[host_key] = sem
        return sem, host_key

    # =========================================================================
    # ⏳ MANAJEMEN PENDING TIKET
    # =========================================================================
    def atur_pending(self, no_komplain, text, data, menit_str, detik_str, is_auto_bot=False):
        if not text:
            self.main_app.tampilkan_popup_modern("Peringatan", "Solusi penyelesaian tidak boleh kosong untuk ditunda!", "warning")
            return

        try:
            m = int(menit_str) if str(menit_str).strip() else 0
            d = int(detik_str) if str(detik_str).strip() else 0
            total_detik = (m * 60) + d
        except ValueError:
            self.main_app.tampilkan_popup_modern("Peringatan", "Format waktu tunda harus berupa angka yang valid!", "warning")
            return

        data_simpan = dict(data) if isinstance(data, dict) else {}
        tab_asal = data_simpan.get('tab_id', 10)
        data_simpan['tab_id'] = tab_asal

        if total_detik <= 0:
            if hasattr(self.main_app, "simpan_draft_solusi_co"):
                self.main_app.simpan_draft_solusi_co(no_komplain, text, sumber="eksekusi", sync=False)
            self.main_app.waktu_eksekusi_terakhir = time.time()
            self.main_app.tiket_inprogress_aktif.pop(no_komplain, None)
            self.main_app._hapus_kartu_inprogress(no_komplain)
            self.eksekusi_penyelesaian_inline(no_komplain, text, data_simpan, False)
            return

        self.main_app.antrian_pending[no_komplain] = {
            "target_time": time.time() + total_detik,
            "text": text,
            "data": data_simpan,
            "tab_id": tab_asal,
            "ui_lbl": None
        }
        if hasattr(self.main_app, "simpan_draft_solusi_co"):
            self.main_app.simpan_draft_solusi_co(no_komplain, text, sumber="pending", sync=False)

        self.main_app.tiket_inprogress_aktif.pop(no_komplain, None)
        self.main_app._hapus_kartu_inprogress(no_komplain)
        self.render_ui_pending()

    def render_ui_pending(self):
        self.main_app.update_count_kanan()

        for w in self.main_app.frame_list_pending.winfo_children():
            w.destroy()

        antrian_sorted = sorted(self.main_app.antrian_pending.items(), key=lambda x: x[1]['target_time'])

        for no_k, p_data in antrian_sorted:
            card = ctk.CTkFrame(
                self.main_app.frame_list_pending,
                fg_color=theme.T["BG_CARD"], corner_radius=8,
                border_width=1, border_color=theme.T["BORDER_DEFAULT"]
            )
            card.pack(fill="x", pady=4, padx=2)

            ctk.CTkLabel(card, text=no_k, font=ctk.CTkFont(size=12, weight="bold"), text_color=theme.T["TEXT_PRIMARY"]).pack(anchor="w", padx=10, pady=(8, 0))

            lbl_time = ctk.CTkLabel(card, text="Menghitung...", font=ctk.CTkFont(size=11), text_color=theme.T["WARNING_TEXT"])
            lbl_time.pack(anchor="w", padx=10, pady=(0, 5))

            btn_frame = ctk.CTkFrame(card, fg_color="transparent")
            btn_frame.pack(fill="x", padx=6, pady=(0, 8))
            for col_i in range(3):
                btn_frame.columnconfigure(col_i, weight=1, uniform="pending_btns")

            btn_kirim = ctk.CTkButton(
                btn_frame, text="🚀 Kirim", height=24, width=1,
                font=ctk.CTkFont(size=10, weight="bold"),
                fg_color=theme.T["SUCCESS"],
                text_color=theme.T["TEXT_ON_SOLID"], hover_color=theme.T["SUCCESS_HOVER"],
                command=lambda k=no_k: self.paksa_kirim_pending(k)
            )
            btn_kirim.grid(row=0, column=0, padx=(0, 2), sticky="ew")

            btn_detail = ctk.CTkButton(
                btn_frame, text="ℹ️ Detail", height=24, width=1,
                font=ctk.CTkFont(size=10, weight="bold"),
                fg_color=theme.T["ACCENT"],
                text_color=theme.T["TEXT_ON_SOLID"], hover_color=theme.T["ACCENT_HOVER"],
                command=lambda d=p_data, k=no_k: self.tampilkan_detail_pending(k, d)
            )
            btn_detail.grid(row=0, column=1, padx=2, sticky="ew")

            confirm_state = {"armed": False, "after_id": None}

            btn_batal = ctk.CTkButton(
                btn_frame, text="✖ Batal", height=24, width=1,
                font=ctk.CTkFont(size=10, weight="bold"),
                fg_color=theme.T["DANGER_BG"], text_color=theme.T["DANGER_TEXT"],
                border_width=1, border_color=theme.T["DANGER_BORDER"],
                hover_color=theme.T["BG_HOVER"]
            )

            def klik_batal_inline(k=no_k, btn=btn_batal, st=confirm_state):
                if not st["armed"]:
                    st["armed"] = True
                    if btn.winfo_exists():
                        btn.configure(
                            text="✔ Yakin?",
                            fg_color=theme.T["DANGER"],
                            text_color=theme.T["TEXT_ON_SOLID"],
                            hover_color=theme.T["DANGER"],
                            border_width=0
                        )

                    def reset_konfirm():
                        st["armed"] = False
                        st["after_id"] = None
                        if btn.winfo_exists():
                            btn.configure(
                                text="✖ Batal",
                                fg_color=theme.T["DANGER_BG"],
                                text_color=theme.T["DANGER_TEXT"],
                                border_width=1,
                                border_color=theme.T["DANGER_BORDER"],
                                hover_color=theme.T["BG_HOVER"]
                            )

                    st["after_id"] = self.main_app.after(3000, reset_konfirm)
                else:
                    if st["after_id"]:
                        try:
                            self.main_app.after_cancel(st["after_id"])
                        except Exception:
                            pass
                        st["after_id"] = None
                    st["armed"] = False
                    self.batal_pending(k)

            btn_batal.configure(command=klik_batal_inline)
            btn_batal.grid(row=0, column=2, padx=(2, 0), sticky="ew")

            p_data["ui_lbl"] = lbl_time

    def tampilkan_detail_pending(self, no_komplain, p_data):
        tiket_data = p_data.get("data", {})
        kode_toko = tiket_data.get("kode_toko", "-")
        nama_toko = tiket_data.get("lokasi_asli", "-")
        masalah = tiket_data.get("masalah", "-")
        deskripsi = tiket_data.get("deskripsi", "-")
        solusi = p_data.get("text", "-")

        popup = ctk.CTkToplevel(self.main_app)
        popup.title(f"Detail Tiket - {no_komplain}")
        popup.configure(fg_color=theme.T["BG_MAIN"])
        if hasattr(self.main_app, "posisikan_popup_samping_compact"):
            self.main_app.posisikan_popup_samping_compact(popup, 600, 580)
        else:
            popup.geometry("600x580")
        popup.attributes("-topmost", True)
        popup.grab_set()

        ctk.CTkLabel(popup, text=f"📋 Detail Pending: {no_komplain}", font=ctk.CTkFont(size=16, weight="bold"), text_color=theme.T["ACCENT_TEXT"]).pack(pady=(15, 5))
        ctk.CTkFrame(popup, height=1, fg_color=theme.T["BORDER_SUBTLE"]).pack(fill="x", padx=20, pady=5)

        frame_konten = ctk.CTkScrollableFrame(popup, fg_color="transparent")
        frame_konten.pack(fill="both", expand=True, padx=15, pady=5)

        f_kode = ctk.CTkFrame(frame_konten, fg_color="transparent")
        f_kode.pack(fill="x", pady=6)
        ctk.CTkLabel(f_kode, text="Kode Toko", width=100, anchor="w", text_color="gray", font=ctk.CTkFont(weight="bold")).pack(side="left", anchor="nw")

        def aksi_copy_kode():
            if hasattr(self.main_app, "salin_dengan_toast"):
                self.main_app.salin_dengan_toast(kode_toko)
            else:
                self.main_app.clipboard_clear()
                self.main_app.clipboard_append(kode_toko)
                self.main_app.update_idletasks()

        btn_kode = ctk.CTkButton(
            f_kode, text=kode_toko, fg_color="transparent", text_color="#4dabf7",
            hover_color="#1e293b", font=ctk.CTkFont(weight="bold", underline=True),
            anchor="w", cursor="hand2", command=aksi_copy_kode
        )
        btn_kode.pack(side="left", anchor="nw")

        f_nama = ctk.CTkFrame(frame_konten, fg_color="transparent")
        f_nama.pack(fill="x", pady=6)
        ctk.CTkLabel(f_nama, text="Nama Toko", width=100, anchor="w", text_color="gray", font=ctk.CTkFont(weight="bold")).pack(side="left", anchor="nw")
        ctk.CTkLabel(f_nama, text=f": {nama_toko}", justify="left", wraplength=400).pack(side="left", anchor="nw")

        f_prob = ctk.CTkFrame(frame_konten, fg_color="transparent")
        f_prob.pack(fill="x", pady=6)
        ctk.CTkLabel(f_prob, text="Problem", width=100, anchor="w", text_color="gray", font=ctk.CTkFont(weight="bold")).pack(side="left", anchor="nw")
        ctk.CTkLabel(f_prob, text=f": {masalah}", justify="left", wraplength=400).pack(side="left", anchor="nw")

        f_desc = ctk.CTkFrame(frame_konten, fg_color="transparent")
        f_desc.pack(fill="x", pady=6)
        ctk.CTkLabel(f_desc, text="Deskripsi", width=100, anchor="w", text_color="gray", font=ctk.CTkFont(weight="bold")).pack(side="left", anchor="nw")
        txt_desc = ctk.CTkTextbox(f_desc, height=80, fg_color=theme.T["BG_INPUT"], text_color=theme.T["TEXT_PRIMARY"], wrap="word", border_width=1, border_color=theme.T["BORDER_DEFAULT"])
        txt_desc.pack(side="left", fill="x", expand=True)
        txt_desc.insert("1.0", deskripsi)

        f_sol = ctk.CTkFrame(frame_konten, fg_color="transparent")
        f_sol.pack(fill="x", pady=6)
        ctk.CTkLabel(f_sol, text="Saran Solusi", width=100, anchor="w", text_color=theme.T["TEXT_MUTED"], font=ctk.CTkFont(weight="bold")).pack(side="left", anchor="nw")
        txt_sol = ctk.CTkTextbox(f_sol, height=80, fg_color=theme.T["BG_INPUT"], text_color=theme.T["TEXT_PRIMARY"], wrap="word", border_width=1, border_color=theme.T["WARNING_BORDER"])
        txt_sol.pack(side="left", fill="x", expand=True)
        txt_sol.insert("1.0", solusi)

        def simpan_dan_tutup():
            if no_komplain in self.main_app.antrian_pending:
                teks_baru = txt_sol.get("1.0", "end").strip()
                if teks_baru:
                    self.main_app.antrian_pending[no_komplain]["text"] = teks_baru
                    if hasattr(self.main_app, "simpan_draft_solusi_co"):
                        self.main_app.simpan_draft_solusi_co(no_komplain, teks_baru, sumber="pending", sync=False)
            popup.destroy()

        btn_ok = ctk.CTkButton(
            popup, text="💾 SIMPAN PERUBAHAN & TUTUP",
            fg_color=self.main_app.COLOR_SUCCESS, text_color="black",
            font=ctk.CTkFont(weight="bold"), hover_color="#8be9fd",
            command=simpan_dan_tutup
        )
        btn_ok.pack(pady=15)

    def paksa_kirim_pending(self, no_komplain):
        """Kirim tiket Pending seketika secara paralel tanpa blokir cooldown 60 detik (antre hanya jika opsi 1 Req/IP aktif)."""
        if no_komplain in getattr(self.main_app, "log_kirim_aktif", {}):
            return
        if no_komplain in self.main_app.antrian_pending:
            p_data = self.main_app.antrian_pending.pop(no_komplain)
            self.render_ui_pending()

            data_exec = dict(p_data.get("data") or {})
            data_exec['tab_id'] = p_data.get("tab_id", 10)

            self.main_app.waktu_eksekusi_terakhir = time.time()
            self.eksekusi_penyelesaian_inline(no_komplain, p_data["text"], data_exec, is_pending=True)

    def batal_pending(self, no_komplain):
        """Batalkan 1 tiket dari antrian PENDING dan kembalikan langsung ke kolom INPROGRESS."""
        no_k = str(no_komplain or "").strip()
        if not no_k or no_k not in self.main_app.antrian_pending:
            return False

        p_data = self.main_app.antrian_pending.pop(no_k)

        if hasattr(self.main_app, "tiket_sedang_eksekusi"):
            self.main_app.tiket_sedang_eksekusi.discard(no_k)
        if hasattr(self.main_app, "tiket_resolved_blacklist"):
            self.main_app.tiket_resolved_blacklist.discard(no_k)
        if hasattr(self.main_app, "tiket_sla_diperingatkan"):
            self.main_app.tiket_sla_diperingatkan.discard(no_k)

        sol_pend_lama = str(p_data.get("text") or "").strip()
        if sol_pend_lama and hasattr(self.main_app, "simpan_draft_solusi_co"):
            self.main_app.simpan_draft_solusi_co(no_k, sol_pend_lama, sumber="batal_pending", sync=False)

        data_tiket = p_data.get("data")
        if isinstance(data_tiket, dict):
            data_restore = dict(data_tiket)
            data_restore.setdefault("no_komplain", no_k)
            self.main_app.tiket_inprogress_aktif[no_k] = data_restore
            if hasattr(self.main_app, "_render_satu_kartu_inprogress_instan"):
                self.main_app.after(0, lambda k=no_k: self.main_app._render_satu_kartu_inprogress_instan(k))

        self.render_ui_pending()
        if hasattr(self.main_app, "tampilkan_toast_kecil"):
            self.main_app.tampilkan_toast_kecil(f"Pending {no_k} dibatalkan (kembali ke INPROGRESS)", 2200)
        return True

    def update_loop_pending(self, sekarang_loop):
        tiket_selesai = []
        antre_mode = self._is_antre_per_ip()
        antrian_sorted = sorted(self.main_app.antrian_pending.items(), key=lambda x: x[1]['target_time'])

        for no_k, p_data in antrian_sorted:
            sisa = int(p_data["target_time"] - sekarang_loop)
            if sisa <= 0:
                if (not antre_mode) or (not tiket_selesai):
                    if p_data["ui_lbl"] and p_data["ui_lbl"].winfo_exists():
                        p_data["ui_lbl"].configure(text="Mengeksekusi...", text_color=self.main_app.COLOR_SUCCESS)

                    data_exec = dict(p_data.get("data") or {})
                    data_exec['tab_id'] = p_data.get("tab_id", 10)

                    self.eksekusi_penyelesaian_inline(no_k, p_data["text"], data_exec, is_pending=True)
                    tiket_selesai.append(no_k)
                    self.main_app.waktu_eksekusi_terakhir = time.time()
                else:
                    if p_data["ui_lbl"] and p_data["ui_lbl"].winfo_exists():
                        p_data["ui_lbl"].configure(text="Antre kirim (1 req/IP)...", text_color=self.main_app.COLOR_ACCENT)
            else:
                if p_data["ui_lbl"] and p_data["ui_lbl"].winfo_exists():
                    m, s = divmod(max(0, sisa), 60)
                    p_data["ui_lbl"].configure(text=f"Eksekusi dlm {m:02d}:{s:02d}", text_color=self.main_app.COLOR_WARNING)

        if tiket_selesai:
            for no_k in tiket_selesai:
                self.main_app.antrian_pending.pop(no_k, None)
            self.render_ui_pending()

    # =========================================================================
    # ⚙️ TAMPILAN LOG PROSES REAL-TIME
    # =========================================================================
    def tampilkan_log_proses(self, no_komplain, data_tiket=None, solusi=""):
        dt = data_tiket if isinstance(data_tiket, dict) else {}
        kd_t = str(dt.get("kode_toko") or "").strip().upper()
        cab_t = str(dt.get("kdcab") or dt.get("cabang_relasi") or "").strip().upper()
        sub_lbl = f" · {kd_t}" + (f" ({cab_t})" if (cab_t and cab_t != kd_t) else "") if kd_t else ""

        card_log = ctk.CTkFrame(
            self.main_app.frame_list_log,
            fg_color=theme.T["BG_CARD"], corner_radius=8,
            border_width=1, border_color=theme.T["ACCENT_BORDER"]
        )
        card_log.pack(fill="x", pady=4, padx=2)

        ctk.CTkLabel(
            card_log, text=f"⏳ {no_komplain}{sub_lbl}",
            font=ctk.CTkFont(size=11, weight="bold"), text_color=theme.T["ACCENT_TEXT"], anchor="w"
        ).pack(fill="x", padx=9, pady=(7, 0))

        lbl_status = ctk.CTkLabel(
            card_log, text="Menyiapkan koneksi HTTP...",
            font=ctk.CTkFont(size=10), text_color=theme.T["WARNING_TEXT"], anchor="w"
        )
        lbl_status.pack(fill="x", padx=9, pady=(2, 3))

        sol_prev = re.sub(r"\s+", " ", str(solusi or "").strip())
        if sol_prev:
            ctk.CTkLabel(
                card_log, text=f"Solusi: {sol_prev[:85]}" + ("…" if len(sol_prev) > 85 else ""),
                font=ctk.CTkFont(size=9), text_color=theme.T["TEXT_SECONDARY"],
                anchor="w", justify="left", wraplength=240
            ).pack(fill="x", padx=9, pady=(0, 4))

        progress = ctk.CTkProgressBar(card_log, height=7, progress_color=theme.T["SUCCESS"])
        progress.pack(fill="x", padx=9, pady=(0, 8))
        progress.set(0)

        self.main_app.log_kirim_aktif[no_komplain] = card_log
        self.main_app.update_count_kanan()

        if not getattr(self.main_app, "compact_mode", False):
            self.main_app.after(0, lambda: self.main_app.switch_tab_kanan("log"))

        return card_log, lbl_status, progress

    # =========================================================================
    # ⚙️ EKSEKUSI PENYELESAIAN TIKET (THREADING UTAMA - MURNI HTTP REQUESTS)
    # =========================================================================
    def eksekusi_penyelesaian_inline(self, *args, **kwargs):
        is_pending = False
        if len(args) == 4:
            no_komplain, solusi, data_tiket, is_pending = args
            tab_id = data_tiket.get('tab_id', 10) if isinstance(data_tiket, dict) else 10
        elif len(args) >= 5:
            tab_id, no_komplain, solusi, data_tiket, is_pending = args[:5]
        elif len(args) == 3:
            no_komplain, solusi, data_tiket = args
            tab_id = data_tiket.get('tab_id', 10) if isinstance(data_tiket, dict) else 10
            is_pending = kwargs.get('is_pending', True)
        else:
            return

        if not solusi:
            self.main_app.after(0, lambda: self.main_app.tampilkan_popup_modern("Peringatan", "Solusi penyelesaian tidak boleh kosong!", "warning"))
            return

        if no_komplain in getattr(self.main_app, "log_kirim_aktif", {}):
            return

        if hasattr(self.main_app, "simpan_draft_solusi_co"):
            self.main_app.simpan_draft_solusi_co(no_komplain, solusi, sumber="pending" if is_pending else "eksekusi", sync=False)
        if hasattr(self.main_app, "tiket_sedang_eksekusi"):
            self.main_app.tiket_sedang_eksekusi.add(no_komplain)
        card_log, lbl_status, progress = self.tampilkan_log_proses(no_komplain, data_tiket=data_tiket, solusi=solusi)

        t = threading.Thread(
            target=self._worker_http_auto,
            args=(tab_id, no_komplain, solusi, data_tiket, is_pending, card_log, lbl_status, progress),
            daemon=True
        )
        t.start()

    # =========================================================================
    # 🌐 HELPER HTTP JSF / PRIMEFACES (TANPA BROWSER CHROME / NODE.JS)
    # =========================================================================
    def _buat_session_baru(self, base_url, app_name):
        """Buat Session HTTP baru khusus tutup CO agar JSESSIONID tidak bentrok dengan radar Node 10."""
        sess = requests.Session()
        sess.headers.update({
            'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/120.0.0.0 Safari/537.36'
        })
        res_login = self.main_app._lakukan_login_http(sess, base_url, app_name)
        if "login" in res_login.url.lower() and "Password ESS" in res_login.text:
            raise Exception("Gagal login sesi khusus untuk menutup CO.")
        return sess

    def _cek_status_resolved(self, html_text):
        """Cek apakah halaman detail tiket sudah berstatus RESOLVED / CLOSED."""
        if not html_text:
            return False
        try:
            soup = BeautifulSoup(html_text, 'lxml')
            status_label = soup.find(
                lambda tag: tag.name in ['td', 'span', 'label', 'div'] and tag.get_text(strip=True).upper() == 'STATUS'
            )
            if status_label:
                parent_status = status_label.find_parent(['tr', 'div'])
                if parent_status:
                    teks_st = parent_status.get_text(separator=' ', strip=True).upper()
                    if "RESOLVED" in teks_st or "CLOSED" in teks_st:
                        return True
        except Exception:
            pass
        return False

    def _buka_detail_dari_antrian(self, sess, base_url, app_name, no_komplain):
        """Buka daftar INPROGRESS (status=2) lalu klik link no_komplain agar bean JSF server terinisialisasi penuh."""
        t_req = self._http_timeout(20)
        url_inprog = f"{base_url}/{app_name}/complaint/info_complaint_inbound.xhtml?destination=0&status=2"
        res_list = sess.get(url_inprog, timeout=t_req)
        if "login" in res_list.url.lower() or "Password ESS" in res_list.text:
            self.main_app._lakukan_login_http(sess, base_url, app_name)
            res_list = sess.get(url_inprog, timeout=t_req)

        soup = BeautifulSoup(res_list.text, 'lxml')
        vs = self.main_app.extract_viewstate(res_list.text)
        tag_a = soup.find('a', string=re.compile(re.escape(str(no_komplain)), re.IGNORECASE))
        if not tag_a:
            for a in soup.find_all('a'):
                if str(no_komplain).strip() in a.get_text(strip=True):
                    tag_a = a
                    break

        if not tag_a or not tag_a.get('id'):
            return None, None

        id_link = tag_a.get('id')
        form_id = id_link.split(':')[0] if ':' in id_link else 'form'
        payload_klik = {
            'javax.faces.partial.ajax': 'true',
            'javax.faces.source': id_link,
            'javax.faces.partial.execute': '@all',
            'javax.faces.partial.render': '@all',
            form_id: form_id,
            id_link: id_link,
            'javax.faces.ViewState': vs,
        }
        headers_ajax = {
            'Faces-Request': 'partial/ajax',
            'X-Requested-With': 'XMLHttpRequest',
            'Referer': url_inprog,
        }
        res_post = sess.post(url_inprog, data=payload_klik, headers=headers_ajax, timeout=t_req)
        match_redir = re.search(r'<redirect\s+url=["\']([^"\']+)["\']', res_post.text, re.IGNORECASE)
        if match_redir:
            url_detail = html_lib.unescape(match_redir.group(1))
            if not url_detail.startswith('http'):
                url_detail = urljoin(base_url + '/', url_detail.lstrip('/'))
            res_detail = sess.get(url_detail, timeout=t_req)
            return res_detail.url, res_detail.text
        return res_post.url, res_post.text

    def _ekstrak_pf_ab(self, soup, onclick_attr):
        """Ekstrak parameter PrimeFaces.ab / pf.ab ({s,f,u,p}) mendukung kutip tunggal & ganda."""
        teks_sumber = onclick_attr or ""
        fn_match = re.search(r'function\(event\)\{\s*(process\w+)\(\)', teks_sumber)
        if not fn_match:
            fn_match = re.search(r'(process\w+)\(\)', teks_sumber)

        if fn_match and soup is not None:
            nama_fungsi = fn_match.group(1)
            script_tag = soup.find('script', string=re.compile(re.escape(nama_fungsi) + r'\s*=\s*function'))
            if script_tag and script_tag.string:
                match_fungsi = re.search(
                    re.escape(nama_fungsi) + r'\s*=\s*function\s*\([^)]*\)\s*\{(.*?)\};',
                    script_tag.string,
                    re.DOTALL
                )
                teks_sumber = match_fungsi.group(1) if match_fungsi else script_tag.string

        def ambil(kunci):
            m = re.search(rf'(?<![A-Za-z0-9_]){kunci}\s*:\s*["\']([^"\']+)["\']', teks_sumber)
            return m.group(1) if m else None

        return {
            'source': ambil('s'),
            'form': ambil('f'),
            'render': ambil('u'),
            'execute': ambil('p'),
        }

    def _ekstrak_semua_script(self, soup):
        """Gabungkan seluruh isi tag <script> dari halaman untuk menelusuri remoteCommand & fungsi JS."""
        if soup is None:
            return ""
        bagian = []
        for sc in soup.find_all('script'):
            isi = sc.string if sc.string is not None else sc.get_text()
            if isi:
                bagian.append(isi)
        return "\n".join(bagian)

    def _ekstrak_remote_commands(self, js_text):
        """Peta seluruh PrimeFaces <p:remoteCommand> pada halaman: {nama_fn: {source, form, render, execute}}."""
        rc_map = {}
        if not js_text:
            return rc_map

        # Pola standar PrimeFaces: nama = function() { PrimeFaces.ab({...}); } atau pf.ab({...})
        pola_rc = re.compile(
            r'(?:var\s+|window\.)?([A-Za-z_$][\w$]*)\s*=\s*function\s*\([^)]*\)\s*\{([^{}]*(?:PrimeFaces|pf)\.ab\s*\(\s*\{[^}]*\}[^}]*)\}',
            re.DOTALL
        )
        for m in pola_rc.finditer(js_text):
            nama = m.group(1)
            blok = m.group(2)
            cfg = self._ekstrak_pf_ab(None, blok)
            if cfg.get('source'):
                rc_map[nama] = cfg

        return rc_map

    def _ambil_body_fungsi_js(self, js_text, nama_fn):
        """Ambil blok body {...} dari `function nama_fn(...) { ... }` atau `nama_fn = function(...) { ... }`."""
        if not js_text or not nama_fn:
            return ""
        pola_list = [
            rf'function\s+{re.escape(nama_fn)}\s*\([^)]*\)\s*\{{',
            rf'(?:var\s+|window\.)?{re.escape(nama_fn)}\s*=\s*function\s*\([^)]*\)\s*\{{',
        ]
        for pola in pola_list:
            m = re.search(pola, js_text)
            if m:
                start = m.end()
                depth = 1
                pos = start
                n = len(js_text)
                while pos < n and depth > 0:
                    ch = js_text[pos]
                    if ch == '{':
                        depth += 1
                    elif ch == '}':
                        depth -= 1
                    pos += 1
                return js_text[start:pos - 1]
        return ""

    def _resolve_onclick_remote_command(self, soup, onclick_attr):
        """Telusuri fungsi JS di onclick (mis. save()) hingga menemukan <p:remoteCommand> PrimeFaces.ab."""
        js_text = self._ekstrak_semua_script(soup)
        rc_map = self._ekstrak_remote_commands(js_text)
        if not onclick_attr:
            return None, rc_map

        # Cari pemanggilan fungsi custom di onclick (mis. save(), onSave(), processResolve())
        abaikan = {'function', 'if', 'for', 'while', 'return', 'ab', 'bcn', 'cw', 'onPost', 'PF'}
        dipanggil = []
        for m in re.finditer(r'(?<![.\w$])([A-Za-z_$][\w$]*)\s*\(', onclick_attr):
            fn = m.group(1)
            if fn not in abaikan and fn not in dipanggil:
                dipanggil.append(fn)

        # 1. Cek langsung apakah fungsi di onclick adalah remoteCommand
        for fn in dipanggil:
            if fn in rc_map:
                return rc_map[fn], rc_map

        # 2. Telusuri body fungsi JS (mis. function save() { ... processSave(); ... })
        for fn in dipanggil:
            body = self._ambil_body_fungsi_js(js_text, fn)
            if not body:
                continue
            # 2a. Apakah langsung memanggil PrimeFaces.ab / pf.ab di dalam body?
            m_ab = re.search(r'(?:PrimeFaces|pf)\.ab\s*\(\s*\{([^}]*)\}', body, re.DOTALL)
            if m_ab:
                cfg = self._ekstrak_pf_ab(None, m_ab.group(1))
                if cfg.get('source'):
                    return cfg, rc_map
            # 2b. Apakah memanggil salah satu remoteCommand yang terdaftar di halaman?
            for rc_name, rc_cfg in rc_map.items():
                if re.search(rf'(?<![.\w$]){re.escape(rc_name)}\s*\(', body):
                    return rc_cfg, rc_map

        # 3. Fallback: cari remoteCommand di dialog yang namanya terkait simpan/resolve
        for rc_name, rc_cfg in rc_map.items():
            low = rc_name.lower()
            if any(k in low for k in ('cancel', 'batal', 'close', 'tutup')):
                continue
            if any(k in low for k in ('save', 'simpan', 'resolve', 'selesai', 'submit', 'process')):
                return rc_cfg, rc_map

        return None, rc_map

    def _cari_tombol_selesaikan(self, soup):
        """Cari tombol 'Selesaikan' / 'Resolve' pada halaman detail_complaint.xhtml."""
        kandidat_utama = []
        kandidat_cadangan = []

        for btn in soup.find_all(['button', 'input', 'a']):
            dialog_parent = btn.find_parent('div', class_=re.compile(r'ui-dialog', re.I))
            if dialog_parent:
                continue

            teks = (btn.get_text(separator=' ', strip=True) or btn.get('value', '') or '').lower()
            onclick_asli = btn.get('onclick', '') or ''
            onclick_low = onclick_asli.lower()
            id_btn = (btn.get('id', '') or '').lower()

            if 'selesaikan' in teks or teks.strip() == 'resolve':
                kandidat_utama.append(btn)
            elif 'resolve' in teks or 'resolve' in onclick_low or 'resolve' in id_btn or 'selesai' in id_btn:
                kandidat_cadangan.append(btn)

        btn_target = (kandidat_utama or kandidat_cadangan or [None])[0]
        if not btn_target:
            return None

        onclick_asli = btn_target.get('onclick', '') or ''
        konfig = self._ekstrak_pf_ab(soup, onclick_asli)
        source_id = konfig.get('source') or btn_target.get('id') or btn_target.get('name')
        form_parent = btn_target.find_parent('form')
        form_id = (
            konfig.get('form')
            or (form_parent.get('id') or form_parent.get('name') if form_parent else None)
            or (source_id.split(':')[0] if source_id and ':' in source_id else 'form')
        )
        return {
            'source': source_id,
            'form': form_id,
            'render': konfig.get('render'),
        }

    def _ekstrak_open_dialog_info(self, xml_text):
        """Ekstrak URL dialog PrimeFaces, pfdlgcid, dan sourceComponentId dari XML AJAX."""
        if not xml_text:
            return None

        teks = xml_text.replace('\\/', '/')
        url_dlg = None
        pfdlgcid = None
        source_comp = None

        m_block = re.search(
            r'(?:(?:PrimeFaces|pf)(?:\.dialog\.DialogHandler)?\.)?openDialog\s*\((.*?)\)\s*;?',
            teks,
            re.DOTALL
        )
        sumber = m_block.group(1) if m_block else teks

        m_url = re.search(r'url\s*:\s*["\']([^"\']+)["\']', sumber)
        if m_url:
            url_dlg = html_lib.unescape(m_url.group(1))
        else:
            m_res = re.search(r'["\']([^"\']*resolve_dialog\.xhtml[^"\']*)["\']', teks, re.IGNORECASE)
            if m_res:
                url_dlg = html_lib.unescape(m_res.group(1))

        m_cid = (
            re.search(r'pfdlgcid\s*:\s*["\']([^"\']+)["\']', sumber)
            or re.search(r'pfdlgcid\s*:\s*["\']([^"\']+)["\']', teks)
        )
        if m_cid:
            pfdlgcid = m_cid.group(1)
        elif url_dlg:
            m_cid_url = re.search(r'pfdlgcid=([^&"\']+)', url_dlg)
            if m_cid_url:
                pfdlgcid = m_cid_url.group(1)

        m_src = (
            re.search(r'sourceComponentId\s*:\s*["\']([^"\']+)["\']', sumber)
            or re.search(r'sourceComponentId\s*:\s*["\']([^"\']+)["\']', teks)
        )
        if m_src:
            source_comp = m_src.group(1)

        if not url_dlg:
            return None
        return {
            'url': url_dlg,
            'pfdlgcid': pfdlgcid,
            'sourceComponentId': source_comp,
        }

    def _ekstrak_dialog_return_cfg(self, html_detail, source_comp):
        """Cari konfigurasi pf.ab / PrimeFaces.ab untuk behavior dialogReturn pada halaman induk."""
        if not html_detail:
            return {}
        pola = r'["\']?dialogReturn["\']?\s*:\s*function[^{]*\{.*?(?:PrimeFaces|pf)\.ab\s*\(\s*\{(.*?)\}'
        kandidat = []
        for m in re.finditer(pola, html_detail, re.DOTALL):
            blok = m.group(1)
            cfg = self._ekstrak_pf_ab(None, blok)
            if cfg.get('source') or cfg.get('render') or cfg.get('execute'):
                kandidat.append((blok, cfg))
                if source_comp and (source_comp == cfg.get('source') or source_comp in blok):
                    return cfg
        return kandidat[0][1] if kandidat else {}

    def _ekstrak_close_dialog_pfdlgcid(self, xml_text):
        """Ambil pfdlgcid dari panggilan PrimeFaces.closeDialog(...) jika ada."""
        if not xml_text:
            return None
        m = re.search(r'closeDialog\s*\([^)]*pfdlgcid\s*:\s*["\']([^"\']+)["\']', xml_text, re.DOTALL | re.IGNORECASE)
        return m.group(1) if m else None

    def _ekstrak_form_resolve_dialog(self, html_dlg):
        """Baca form, textarea solusi, tombol Simpan, remoteCommand JS (mis. save()), dan ViewState."""
        soup = BeautifulSoup(html_dlg, 'lxml')
        vs_dlg = self.main_app.extract_viewstate(html_dlg)

        ta_target = None
        for ta in soup.find_all('textarea'):
            if ta.has_attr('disabled') or ta.has_attr('readonly'):
                continue
            nama_ta = ta.get('name') or ta.get('id') or ''
            if 'resolvedesc' in nama_ta.lower() or 'desc' in nama_ta.lower() or 'solusi' in nama_ta.lower():
                ta_target = ta
                break
        if not ta_target:
            for ta in soup.find_all('textarea'):
                if not ta.has_attr('disabled') and not ta.has_attr('readonly') and (ta.get('name') or ta.get('id')):
                    ta_target = ta
                    break

        if not ta_target:
            return None

        ta_name = ta_target.get('name') or ta_target.get('id')
        form_tag = ta_target.find_parent('form') or soup.find('form')
        form_id = (
            (form_tag.get('id') or form_tag.get('name') if form_tag else None)
            or (ta_name.split(':')[0] if ':' in ta_name else 'j_idt6')
        )
        form_action = form_tag.get('action') if form_tag else None

        wadah_btn = form_tag or soup
        btn_simpan = None
        btn_cadangan = None
        for btn in wadah_btn.find_all(['button', 'input', 'a']):
            if btn.has_attr('disabled'):
                continue
            teks = (btn.get_text(separator=' ', strip=True) or btn.get('value', '') or '').lower()
            tipe = (btn.get('type') or '').lower()
            if any(k in teks for k in ('batal', 'cancel', 'tutup', 'close', 'kembali')):
                continue
            if any(k in teks for k in ('simpan', 'save', 'kirim', 'selesai', 'ok')):
                btn_simpan = btn
                break
            if tipe == 'submit' or 'ui-button' in ' '.join(btn.get('class', [])):
                btn_cadangan = btn_cadangan or btn

        btn_target = btn_simpan or btn_cadangan
        if not btn_target:
            return None

        onclick_asli = btn_target.get('onclick', '') or ''
        konfig_btn = self._ekstrak_pf_ab(soup, onclick_asli)
        rc_cfg, rc_map = self._resolve_onclick_remote_command(soup, onclick_asli)

        btn_id = konfig_btn.get('source') or btn_target.get('id') or btn_target.get('name')
        extra_fields = self.main_app.ekstrak_field_tambahan_form(soup, form_id)

        return {
            'viewstate': vs_dlg,
            'form_id': konfig_btn.get('form') or form_id,
            'form_action': form_action,
            'textarea_name': ta_name,
            'button_id': btn_id,
            'render': konfig_btn.get('render'),
            'execute': konfig_btn.get('execute'),
            'remote_cmd': rc_cfg,
            'all_remote_cmds': rc_map,
            'extra_fields': extra_fields,
        }

    def _ekstrak_error_primefaces(self, xml_text):
        """Deteksi pesan error validasi dari respons XML PrimeFaces."""
        if not xml_text:
            return None
        low = xml_text.lower()
        if 'ui-messages-error' in low or 'ui-message-error' in low or 'severity="error"' in low or '"validationfailed":true' in low:
            soup = BeautifulSoup(xml_text, 'lxml')
            err_tag = soup.find(class_=re.compile(r'ui-messages-error-summary|ui-messages-error-detail|ui-message-error-detail', re.I))
            if err_tag:
                teks = err_tag.get_text(strip=True)
                if teks:
                    return teks
            return "Validasi server menolak form penyelesaian."
        return None

    def _cek_tiket_hilang_dari_inprogress(self, sess, base_url, app_name, no_komplain):
        """Cek langsung ke daftar INPROGRESS (status=2): return True jika tiket sudah tidak ada di sana."""
        try:
            url_inprog = f"{base_url}/{app_name}/complaint/info_complaint_inbound.xhtml?destination=0&status=2"
            res = sess.get(url_inprog, timeout=self._http_timeout(15))
            if "login" in res.url.lower() or "Password ESS" in res.text:
                return False
            return str(no_komplain).strip() not in res.text
        except Exception:
            return False

    def _ringkas_viewstate_log(self, teks):
        """Pendekkan nilai ViewState super panjang di log agar <script> dan <eval> tidak terpotong."""
        if not teks:
            return ""
        s = str(teks)
        s = re.sub(
            r'(name="javax\.faces\.ViewState"[^>]*value=")[^"]+(")',
            r'\1[VIEWSTATE_TRIMMED]\2',
            s
        )
        s = re.sub(
            r'(<update id="[^"]*javax\.faces\.ViewState[^"]*"><!\[CDATA\[).*?(\]\]></update>)',
            r'\1[VIEWSTATE_TRIMMED]\2',
            s,
            flags=re.DOTALL
        )
        return s

    def _simpan_debug_log(self, no_komplain, info_dict):
        """Simpan jejak respons HTTP (tanpa password/cookie & tanpa ViewState bengkak) di APP_DIR."""
        log_path = os.path.join(APP_DIR, "debug_close_co.log")
        try:
            with open(log_path, "w", encoding="utf-8") as f:
                f.write(f"=== DEBUG CLOSE CO {no_komplain} ({time.strftime('%Y-%m-%d %H:%M:%S')}) ===\n")
                for k, v in info_dict.items():
                    teks = self._ringkas_viewstate_log(v)
                    if len(teks) > 6000:
                        teks = teks[:6000] + "... [dipotong]"
                    f.write(f"\n--- {k} ---\n{teks}\n")
        except Exception:
            pass
        return log_path

    # =========================================================================
    # 🚀 WORKER AUTO (100% HTTP REQUESTS MURNI - SESI TERISOLASI TANPA BROWSER)
    # =========================================================================
    def _worker_http_auto(self, tab_id, no_komplain, solusi, data_tiket, is_pending, card_log=None, lbl_status=None, progress=None):

        def update_log(pesan, persen, warna=None):
            if warna is None or warna == "white":
                warna = theme.T["TEXT_PRIMARY"]
            def set_ui():
                if card_log and card_log.winfo_exists():
                    lbl_status.configure(text=pesan, text_color=warna)
                    progress.set(persen)
            self.main_app.after(0, set_ui)

        def hapus_log():
            if card_log and card_log.winfo_exists():
                card_log.destroy()
            self.main_app.log_kirim_aktif.pop(no_komplain, None)
            if hasattr(self.main_app, "tiket_sedang_eksekusi"):
                self.main_app.tiket_sedang_eksekusi.discard(no_komplain)
            self.main_app.update_count_kanan()

        detail_url = data_tiket.get('detail_url') if isinstance(data_tiket, dict) else None
        ref_url = (
            detail_url
            or self.main_app.config_data.get(f"tab{tab_id}")
            or self.main_app.config_data.get("tab10")
            or self.main_app.config_data.get("tab1", "")
        )

        # Pilih daftar kandidat server terurut: WHITELIST (tercepat) -> NORMAL -> BLACKLIST
        kandidat_srv = []
        if hasattr(self.main_app, "pilih_daftar_server_aksi"):
            kandidat_srv = self.main_app.pilih_daftar_server_aksi(preferred_url=ref_url)
        if not kandidat_srv and ref_url:
            parsed_ref = urlparse(ref_url)
            if parsed_ref.scheme and parsed_ref.netloc:
                b_fb = f"{parsed_ref.scheme}://{parsed_ref.netloc}"
                p_fb = [p for p in parsed_ref.path.split('/') if p]
                a_fb = p_fb[0] if p_fb else "coweb1"
                kandidat_srv = [(b_fb, a_fb, f"{parsed_ref.netloc}/{a_fb}", "NORMAL")]

        max_retries = max(3, min(5, len(kandidat_srv))) if kandidat_srv else 3
        percobaan = 0
        srv_idx = 0
        berhasil = False
        err_terakhir = ""

        while percobaan < max_retries and not berhasil:
            percobaan += 1
            if kandidat_srv:
                base_url, app_name, host_lbl, srv_status = kandidat_srv[srv_idx % len(kandidat_srv)]
            else:
                base_url, app_name, host_lbl, srv_status = "", "coweb1", "", "NORMAL"

            t_eks_now = self._timeout_ekstrak_detik()
            antre_now = self._is_antre_per_ip()
            suf_rage = f" (batas {t_eks_now} dtk)" if t_eks_now >= 30 else ""
            tag_srv = f" [{host_lbl}]" if host_lbl else ""
            t_mulai_coba = time.time()
            debug_trace = {
                "solusi_len": len(str(solusi or "")),
                "timeout_ekstrak_detik": t_eks_now,
                "antre_per_ip": antre_now,
                "server_aktif": host_lbl,
                "server_status": srv_status,
            }

            rage_sem = None
            rage_sem_acquired = False
            try:
                if not base_url:
                    raise Exception("URL server komplain belum dikonfigurasi.")

                # Mode normal: tutup CO paralel langsung (tanpa antre) agar cepat saat komplain masal.
                # Antre 1 proses/IP hanya aktif bila user mencentang 'Antre Gantian per IP Server (1 Req/IP)' di Pengaturan.
                if antre_now:
                    rage_sem, rage_host_lbl = self._get_rage_close_semaphore(base_url)
                    if not rage_sem.acquire(blocking=False):
                        update_log(f"⏸ Antre tutup CO di {rage_host_lbl} (1 req/IP)...", 0.06, self.main_app.COLOR_WARNING)
                        while getattr(self.main_app, "sistem_berjalan", True):
                            if rage_sem.acquire(timeout=0.4):
                                rage_sem_acquired = True
                                break
                            if not self._is_antre_per_ip():
                                break
                    else:
                        rage_sem_acquired = True

                # 1. Buat sesi login mandiri agar JSESSIONID tidak terganggu polling Node 10
                update_log(f"[{percobaan}/{max_retries}] Login{tag_srv} & buka CO{suf_rage}...", 0.15, self.main_app.COLOR_WARNING)
                sess = self._buat_session_baru(base_url, app_name)

                url_detail_aktif, html_detail = self._buka_detail_dari_antrian(sess, base_url, app_name, no_komplain)

                if not html_detail and detail_url and "detail_complaint" in detail_url:
                    url_try = re.sub(r'status=1\b', 'status=2', detail_url)
                    if hasattr(self.main_app, "ganti_server_url"):
                        url_try = self.main_app.ganti_server_url(url_try, base_url, app_name)
                    res_detail = sess.get(url_try, timeout=self._http_timeout(20))
                    url_detail_aktif = res_detail.url
                    html_detail = res_detail.text

                if not html_detail:
                    raise Exception(f"Tiket {no_komplain} tidak ditemukan di antrian INPROGRESS.")

                debug_trace["url_detail_aktif"] = url_detail_aktif

                if self._cek_status_resolved(html_detail):
                    berhasil = True
                    break

                soup_detail = BeautifulSoup(html_detail, 'lxml')
                btn_selesai = self._cari_tombol_selesaikan(soup_detail)
                if not btn_selesai or not btn_selesai.get('source'):
                    raise Exception("Tombol 'Selesaikan' tidak ditemukan pada halaman detail tiket.")

                debug_trace["btn_selesai"] = btn_selesai

                m_dr_snip = re.search(r'.{0,120}dialogReturn.{0,300}', html_detail, re.IGNORECASE | re.DOTALL)
                if m_dr_snip:
                    debug_trace["html_dialogReturn_snippet"] = m_dr_snip.group(0)

                # 2. POST AJAX klik tombol 'Selesaikan' (memicu PrimeFaces.openDialog)
                update_log(f"[{percobaan}/{max_retries}] Membuka dialog Selesaikan{suf_rage}...", 0.35, self.main_app.COLOR_ACCENT)
                vs_detail = self.main_app.extract_viewstate(html_detail)
                extra_detail = self.main_app.ekstrak_field_tambahan_form(soup_detail, btn_selesai['form'])

                payload_open = {}
                payload_open.update(extra_detail)
                payload_open['javax.faces.partial.ajax'] = 'true'
                payload_open['javax.faces.source'] = btn_selesai['source']
                payload_open['javax.faces.partial.execute'] = '@all'
                if btn_selesai.get('render'):
                    payload_open['javax.faces.partial.render'] = btn_selesai['render']
                payload_open[btn_selesai['source']] = btn_selesai['source']
                payload_open[btn_selesai['form']] = btn_selesai['form']
                payload_open['javax.faces.ViewState'] = vs_detail

                headers_ajax = {
                    'Faces-Request': 'partial/ajax',
                    'X-Requested-With': 'XMLHttpRequest',
                    'Accept': 'application/xml, text/xml, */*; q=0.01',
                    'Content-Type': 'application/x-www-form-urlencoded; charset=UTF-8',
                    'Referer': url_detail_aktif,
                }
                res_open = sess.post(url_detail_aktif, data=payload_open, headers=headers_ajax, timeout=self._http_timeout(20))
                debug_trace["res_open"] = res_open.text
                vs_parent_latest = self.main_app.extract_viewstate(res_open.text) or vs_detail

                dlg_info = self._ekstrak_open_dialog_info(res_open.text)
                debug_trace["dlg_info"] = dlg_info
                if not dlg_info:
                    err_pf = self._ekstrak_error_primefaces(res_open.text)
                    if err_pf:
                        raise Exception(err_pf)
                    raise Exception("Server tidak mengembalikan URL resolve_dialog.xhtml.")

                # 3. GET resolve_dialog.xhtml?pfdlgcid=... (dengan retry jika server membalas kosong/glitch)
                update_log(f"[{percobaan}/{max_retries}] Memuat form solusi{suf_rage}...", 0.50, "white")
                dialog_url = urljoin(url_detail_aktif, dlg_info['url'])
                if dlg_info.get('pfdlgcid') and 'pfdlgcid=' not in dialog_url:
                    sep = '&' if '?' in dialog_url else '?'
                    dialog_url = f"{dialog_url}{sep}pfdlgcid={dlg_info['pfdlgcid']}"

                debug_trace["dialog_url"] = dialog_url
                headers_html = {
                    'Referer': url_detail_aktif,
                    'Accept': 'text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8',
                    'Accept-Language': 'id-ID,id;q=0.9,en-US;q=0.8,en;q=0.7',
                }
                res_dlg = None
                for coba_dlg in range(1, 4):
                    res_dlg = sess.get(dialog_url, headers=headers_html, timeout=self._http_timeout(20))
                    if res_dlg.status_code == 200 and res_dlg.text.strip():
                        break
                    time.sleep(0.6)

                debug_trace["res_dlg_meta"] = {
                    "status_code": res_dlg.status_code,
                    "final_url": res_dlg.url,
                    "len": len(res_dlg.text or ""),
                    "content_type": res_dlg.headers.get("Content-Type", ""),
                    "history": [(r.status_code, r.url) for r in (res_dlg.history or [])],
                }
                if "login" in res_dlg.url.lower():
                    raise Exception("Sesi terputus saat membuka dialog solusi.")

                debug_trace["res_dlg_html"] = res_dlg.text
                if not (res_dlg.text or "").strip():
                    raise Exception(f"Server mengembalikan halaman dialog kosong (HTTP {res_dlg.status_code}).")

                form_dlg = self._ekstrak_form_resolve_dialog(res_dlg.text)
                debug_trace["form_dlg_keys"] = {
                    k: v for k, v in (form_dlg or {}).items() if k not in ('viewstate', 'extra_fields')
                }
                if not form_dlg:
                    raise Exception("Field textarea/tombol Simpan pada resolve_dialog.xhtml tidak ditemukan.")

                dialog_url_post = urljoin(res_dlg.url or dialog_url, form_dlg['form_action']) if form_dlg.get('form_action') else (res_dlg.url or dialog_url)
                if dlg_info.get('pfdlgcid') and 'pfdlgcid=' not in dialog_url_post:
                    sep = '&' if '?' in dialog_url_post else '?'
                    dialog_url_post = f"{dialog_url_post}{sep}pfdlgcid={dlg_info['pfdlgcid']}"
                debug_trace["dialog_url_post"] = dialog_url_post

                # 4. POST Simpan solusi ke resolve_dialog.xhtml?pfdlgcid=...
                #    Server JSF/PrimeFaces CO membutuhkan submit ulang dengan ViewState baru jika
                #    submit pertama hanya mengembalikan ViewState tanpa PrimeFaces.closeDialog(...).
                update_log(f"[{percobaan}/{max_retries}] Mengirim solusi ke server{suf_rage}...", 0.68, self.main_app.COLOR_ACCENT)
                headers_dlg = {
                    'Faces-Request': 'partial/ajax',
                    'X-Requested-With': 'XMLHttpRequest',
                    'Accept': 'application/xml, text/xml, */*; q=0.01',
                    'Content-Type': 'application/x-www-form-urlencoded; charset=UTF-8',
                    'Referer': dialog_url_post,
                }

                kandidat_submit = []
                rc = form_dlg.get('remote_cmd')
                if rc and rc.get('source'):
                    kandidat_submit.append(("remote_cmd", rc))
                btn_cfg = {
                    'source': form_dlg['button_id'],
                    'form': form_dlg['form_id'],
                    'render': form_dlg.get('render'),
                    'execute': form_dlg.get('execute'),
                }
                if not rc or rc.get('source') != btn_cfg['source']:
                    kandidat_submit.append(("btn_simpan_1", btn_cfg))
                    kandidat_submit.append(("btn_simpan_2", btn_cfg))
                    kandidat_submit.append(("btn_simpan_3", btn_cfg))

                vs_dlg_curr = form_dlg['viewstate']
                res_save_text = ""
                pfdlgcid_close = None
                dialog_closed = False

                for tag_step, cfg_step in kandidat_submit:
                    src_id = cfg_step['source']
                    frm_id = cfg_step.get('form') or form_dlg['form_id']
                    payload_save = {}
                    payload_save.update(form_dlg['extra_fields'])
                    payload_save[form_dlg['textarea_name']] = solusi
                    payload_save['javax.faces.partial.ajax'] = 'true'
                    payload_save['javax.faces.source'] = src_id
                    payload_save['javax.faces.partial.execute'] = cfg_step.get('execute') or '@all'
                    if cfg_step.get('render'):
                        payload_save['javax.faces.partial.render'] = cfg_step['render']
                    payload_save[src_id] = src_id
                    payload_save[frm_id] = frm_id
                    payload_save['javax.faces.ViewState'] = vs_dlg_curr

                    debug_trace[f"payload_save_{tag_step}"] = {k: v for k, v in payload_save.items() if k != 'javax.faces.ViewState'}
                    res_step = sess.post(dialog_url_post, data=payload_save, headers=headers_dlg, timeout=self._http_timeout(25))
                    res_save_text = res_step.text
                    debug_trace[f"res_save_{tag_step}"] = res_save_text

                    err_save = self._ekstrak_error_primefaces(res_save_text)
                    if err_save:
                        raise Exception(err_save)

                    vs_dlg_curr = self.main_app.extract_viewstate(res_save_text) or vs_dlg_curr
                    pfdlgcid_close = self._ekstrak_close_dialog_pfdlgcid(res_save_text)
                    if pfdlgcid_close or 'closedialog' in res_save_text.lower():
                        dialog_closed = True
                        break
                    time.sleep(0.25)

                if not dialog_closed:
                    raise Exception("Dialog solusi tidak merespons closeDialog setelah submit solusi.")

                # 5. Picu event PrimeFaces dialogReturn pada detail_complaint.xhtml
                #    PENTING: hanya kirim <source>_pfdlgcid (persis seperti Firefox)
                pfdlgcid_final = pfdlgcid_close or dlg_info.get('pfdlgcid')
                src_comp = dlg_info.get('sourceComponentId') or btn_selesai['source']
                ret_cfg = self._ekstrak_dialog_return_cfg(html_detail, src_comp)
                debug_trace["ret_cfg"] = ret_cfg
                sukses_dari_ret = False

                if pfdlgcid_final and src_comp:
                    update_log(f"[{percobaan}/{max_retries}] Konfirmasi simpan ke server{suf_rage}...", 0.84, self.main_app.COLOR_ACCENT)
                    src_tag = soup_detail.find(id=src_comp)
                    src_form_tag = src_tag.find_parent('form') if src_tag else None
                    form_induk = (
                        ret_cfg.get('form')
                        or (src_form_tag.get('id') or src_form_tag.get('name') if src_form_tag else None)
                        or btn_selesai['form']
                    )
                    src_send = ret_cfg.get('source') or src_comp
                    payload_ret = {
                        'javax.faces.partial.ajax': 'true',
                        'javax.faces.source': src_send,
                        'javax.faces.partial.execute': ret_cfg.get('execute') or src_send,
                        'javax.faces.behavior.event': 'dialogReturn',
                        'javax.faces.partial.event': 'dialogReturn',
                        f'{src_send}_pfdlgcid': pfdlgcid_final,
                        form_induk: form_induk,
                        'javax.faces.ViewState': vs_parent_latest,
                    }
                    if ret_cfg.get('render'):
                        payload_ret['javax.faces.partial.render'] = ret_cfg['render']

                    debug_trace["payload_ret"] = {k: v for k, v in payload_ret.items() if k != 'javax.faces.ViewState'}
                    res_ret = sess.post(url_detail_aktif, data=payload_ret, headers=headers_ajax, timeout=self._http_timeout(20))
                    debug_trace["res_dialogReturn"] = res_ret.text

                    err_ret = self._ekstrak_error_primefaces(res_ret.text)
                    if err_ret:
                        raise Exception(err_ret)

                    low_ret = res_ret.text.lower()
                    if "pf('faileddialogresolve').show()" in low_ret or 'pf("faileddialogresolve").show()' in low_ret:
                        raise Exception("Server menampilkan failedDialogResolve saat menutup CO.")
                    if (
                        "berhasil disimpan" in low_ret
                        or "pf('successdialogresolve').show()" in low_ret
                        or 'pf("successdialogresolve").show()' in low_ret
                    ):
                        sukses_dari_ret = True

                # 6. VERIFIKASI KETAT: cek konfirmasi successDialogResolve atau status asli di server
                update_log(f"[{percobaan}/{max_retries}] Memverifikasi status di server{suf_rage}...", 0.94, "white")
                terverifikasi = sukses_dari_ret
                if not terverifikasi:
                    res_verify = sess.get(url_detail_aktif, timeout=self._http_timeout(15))
                    if self._cek_status_resolved(res_verify.text):
                        terverifikasi = True
                    elif self._cek_tiket_hilang_dari_inprogress(sess, base_url, app_name, no_komplain):
                        terverifikasi = True

                if not terverifikasi:
                    debug_trace["verify_status_snippet"] = "Tiket masih berstatus INPROGRESS di server setelah submit."
                    log_path = self._simpan_debug_log(no_komplain, debug_trace)
                    raise Exception(f"Tiket masih INPROGRESS di server.\nDetail disimpan di: {log_path}")

                berhasil = True
                if hasattr(self.main_app, "_catat_kesehatan_link") and base_url:
                    self.main_app._catat_kesehatan_link(
                        base_url, app_name, sukses=True,
                        latency=max(0.05, time.time() - t_mulai_coba),
                        is_ekstrak=True
                    )

            except Exception as e:
                err_terakhir = str(e)
                self._simpan_debug_log(no_komplain, debug_trace)
                if hasattr(self.main_app, "catat_error_log"):
                    self.main_app.catat_error_log(
                        "INPROGRESS_CLOSE",
                        f"[{percobaan}/{max_retries}] CO {no_komplain}{tag_srv}: {err_terakhir}"
                    )
                print(f"[HTTP RETRY {percobaan}/{max_retries}] Gagal close tiket {no_komplain}{tag_srv}: {err_terakhir}")
                is_net_err = (
                    self.main_app._is_error_jaringan_server(e)
                    if hasattr(self.main_app, "_is_error_jaringan_server")
                    else isinstance(e, (requests.exceptions.Timeout, requests.exceptions.ConnectionError))
                )
                if is_net_err and base_url and hasattr(self.main_app, "_catat_kesehatan_link"):
                    self.main_app._catat_kesehatan_link(base_url, app_name, sukses=False, err_msg=err_terakhir)
                if len(kandidat_srv) > 1:
                    srv_idx += 1
                if percobaan < max_retries:
                    next_lbl = kandidat_srv[srv_idx % len(kandidat_srv)][2] if kandidat_srv else ""
                    if is_net_err and next_lbl and next_lbl != host_lbl:
                        update_log(f"🔀 Timeout/RTO — pindah ke {next_lbl} ({percobaan + 1}/{max_retries})...", 0.1, self.main_app.COLOR_WARNING)
                        time.sleep(0.6)
                    else:
                        update_log(f"⚠️ Gagal ({percobaan}/{max_retries}), mencoba ulang...", 0.1, self.main_app.COLOR_DANGER)
                        time.sleep(5 if (self._is_antre_per_ip() or self._timeout_ekstrak_detik() >= 45) else 2)
            finally:
                if rage_sem_acquired and rage_sem is not None:
                    try:
                        rage_sem.release()
                    except Exception:
                        pass

        if berhasil:
            self.main_app.tiket_resolved_blacklist.add(no_komplain)
            if hasattr(self.main_app, "tiket_sedang_eksekusi"):
                self.main_app.tiket_sedang_eksekusi.discard(no_komplain)
            if hasattr(self.main_app, "hapus_draft_solusi_co"):
                self.main_app.hapus_draft_solusi_co(no_komplain, sync=False)
            if hasattr(self.main_app, "catat_history_resolved_inprogress"):
                self.main_app.catat_history_resolved_inprogress(no_komplain, data_tiket, solusi)
            update_log("✅ Selesai! Tiket terverifikasi RESOLVED.", 1.0, theme.T["SUCCESS_TEXT"])
            if hasattr(self.main_app, "tampilkan_toast_kecil"):
                self.main_app.after(0, lambda k=no_komplain: self.main_app.tampilkan_toast_kecil(f"CO {k} berhasil RESOLVED", 2200))
            else:
                self.main_app.after(0, lambda: self.main_app.tampilkan_popup_modern("Sukses", f"Komplain {no_komplain} berhasil RESOLVED!", "info"))
            self.main_app.after(2500, hapus_log)
        else:
            # Simpan teks solusi & kembalikan kartu langsung ke INPROGRESS dengan solusi terisi utuh
            if hasattr(self.main_app, "simpan_draft_solusi_co"):
                self.main_app.simpan_draft_solusi_co(no_komplain, solusi, sumber="gagal_close", sync=False)
            if hasattr(self.main_app, "tiket_sedang_eksekusi"):
                self.main_app.tiket_sedang_eksekusi.discard(no_komplain)
            if hasattr(self.main_app, "tiket_resolved_blacklist"):
                self.main_app.tiket_resolved_blacklist.discard(no_komplain)

            def _kembalikan_ke_inprogress_dengan_solusi():
                try:
                    if isinstance(data_tiket, dict):
                        data_restore = dict(data_tiket)
                        data_restore.setdefault("no_komplain", no_komplain)
                        self.main_app.tiket_inprogress_aktif[no_komplain] = data_restore
                        if hasattr(self.main_app, "_render_satu_kartu_inprogress_instan"):
                            self.main_app._render_satu_kartu_inprogress_instan(no_komplain)
                except Exception:
                    pass

            self.main_app.after(0, _kembalikan_ke_inprogress_dengan_solusi)
            update_log("❌ Belum RESOLVED! Solusi disimpan kembali ke INPROGRESS.", 0.0, self.main_app.COLOR_DANGER)
            if hasattr(self.main_app, "tampilkan_toast_kecil"):
                self.main_app.after(0, lambda k=no_komplain: self.main_app.tampilkan_toast_kecil(
                    f"Gagal tutup CO {k} — kembali ke INPROGRESS (solusi tersimpan)", 3600, "error"
                ))
            self.main_app.after(
                0,
                lambda m=err_terakhir: self.main_app.tampilkan_popup_modern(
                    "Gagal Auto Execute",
                    f"Gagal menyelesaikan {no_komplain} setelah {max_retries}x percobaan!\n"
                    f"Tiket dikembalikan ke INPROGRESS dengan teks solusi tetap tersimpan.\n\nError: {m}",
                    "error"
                )
            )
            self.main_app.after(4000, hapus_log)
