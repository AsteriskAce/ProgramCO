"""Modul SQL Tools (Setting Password setup.ini, CMD MySQL, Backup & Restore Table)."""

import configparser
import os
import re
import threading
import time
from tkinter import messagebox

import customtkinter as ctk
import remote_toko

from constants import APP_DIR, SETUP_FILE


class SqlToolsMixin:
    """Mixin utilitas MySQL toko untuk AplikasiKomplain."""

    def _baca_sql_dari_setup_ini(self):
        """Baca dbuser, dbname, dbpass1..N, dan dbver1..N dari setup.ini di folder aplikasi."""
        hasil = {
            "dbuser": "root",
            "dbname": "pos",
            "passwords": [],
            "versions": [],
            "path": SETUP_FILE,
        }
        if not os.path.isfile(SETUP_FILE):
            return hasil

        cfg = configparser.ConfigParser(interpolation=None)
        cfg.optionxform = str
        try:
            cfg.read(SETUP_FILE, encoding="utf-8")
        except Exception:
            cfg.read(SETUP_FILE, encoding="latin-1")

        if "DATABASE" not in cfg:
            return hasil

        db_sec = cfg["DATABASE"]
        dbuser = str(db_sec.get("dbuser", "") or "").strip()
        dbname = str(db_sec.get("dbname", "") or "").strip()
        if dbuser:
            hasil["dbuser"] = dbuser
        if dbname:
            hasil["dbname"] = dbname

        pass_items = []
        ver_by_idx = {}
        ver_unindexed = []
        for k, v in db_sec.items():
            kn = k.strip()
            val = str(v or "").strip()
            m_p = re.match(r"^dbpass(\d*)$", kn, re.IGNORECASE)
            if m_p:
                if val:
                    urutan = int(m_p.group(1)) if m_p.group(1) else 0
                    pass_items.append((urutan, kn.lower(), val))
                continue
            m_v = re.match(r"^dbver(\d*)$", kn, re.IGNORECASE)
            if m_v:
                if m_v.group(1):
                    ver_by_idx[int(m_v.group(1))] = val
                elif val:
                    ver_unindexed.append(val)

        pass_items.sort(key=lambda x: (x[0], x[1]))
        passwords = []
        versions = []
        for pos_i, (urutan, _kl, p_val) in enumerate(pass_items, start=1):
            passwords.append(p_val)
            if urutan in ver_by_idx:
                versions.append(ver_by_idx[urutan])
            elif pos_i in ver_by_idx:
                versions.append(ver_by_idx[pos_i])
            elif pos_i - 1 < len(ver_unindexed):
                versions.append(ver_unindexed[pos_i - 1])
            else:
                versions.append("")

        hasil["passwords"] = passwords
        hasil["versions"] = versions
        return hasil


    def _simpan_sql_ke_setup_ini(self, dbuser, dbname, passwords, versions=None):
        """Simpan dbuser, dbname, dbpass1..N, dan dbver1..N ke [DATABASE] di setup.ini."""
        cfg = configparser.ConfigParser(interpolation=None)
        cfg.optionxform = str
        if os.path.isfile(SETUP_FILE):
            try:
                cfg.read(SETUP_FILE, encoding="utf-8")
            except Exception:
                cfg.read(SETUP_FILE, encoding="latin-1")

        existing_other = []
        if "DATABASE" in cfg:
            for k, v in cfg["DATABASE"].items():
                k_low = k.strip().lower()
                if (
                    k_low in ("dbuser", "dbname")
                    or re.match(r"^dbpass\d*$", k_low)
                    or re.match(r"^dbver\d*$", k_low)
                ):
                    continue
                existing_other.append((k, v))
            cfg.remove_section("DATABASE")

        other_sections = [(sec, list(cfg.items(sec))) for sec in cfg.sections()]
        cfg_baru = configparser.ConfigParser(interpolation=None)
        cfg_baru.optionxform = str
        cfg_baru.add_section("DATABASE")
        cfg_baru.set("DATABASE", "dbuser", str(dbuser or "root").strip() or "root")

        ver_list = list(versions or [])
        clean_pairs = []
        for idx_p, pwd in enumerate(passwords or []):
            p_clean = str(pwd or "").strip()
            if p_clean:
                v_raw = str(ver_list[idx_p] if idx_p < len(ver_list) else "").strip()
                clean_pairs.append((p_clean, self._format_versi_tgl(v_raw)))

        for idx, (pwd, v_tgl) in enumerate(clean_pairs, start=1):
            cfg_baru.set("DATABASE", f"dbpass{idx}", pwd)
            if v_tgl:
                cfg_baru.set("DATABASE", f"dbver{idx}", v_tgl)

        cfg_baru.set("DATABASE", "dbname", str(dbname or "pos").strip() or "pos")
        for k, v in existing_other:
            cfg_baru.set("DATABASE", k, v)

        for sec, items in other_sections:
            cfg_baru.add_section(sec)
            for k, v in items:
                cfg_baru.set(sec, k, v)

        with open(SETUP_FILE, "w", encoding="utf-8") as f:
            cfg_baru.write(f)
        return len(clean_pairs)


    def _cari_mysql_exe(self):
        """Cari mysql.exe di dalam folder aplikasi terlebih dahulu, lalu fallback ke perintah 'mysql' di PATH."""
        kandidat_lokal = [
            os.path.join(APP_DIR, "mysql.exe"),
            os.path.join(APP_DIR, "bin", "mysql.exe"),
            os.path.join(APP_DIR, "mysql", "mysql.exe"),
            os.path.join(APP_DIR, "mysql", "bin", "mysql.exe"),
        ]
        for path_c in kandidat_lokal:
            if os.path.isfile(path_c):
                return path_c
        return "mysql"


    def _cari_mysqldump_exe(self):
        """Cari mysqldump.exe di folder aplikasi (atau satu folder dengan mysql.exe), lalu fallback ke PATH."""
        mysql_p = self._cari_mysql_exe()
        kandidat_lokal = []
        if os.path.isfile(mysql_p):
            kandidat_lokal.append(os.path.join(os.path.dirname(mysql_p), "mysqldump.exe"))
        kandidat_lokal.extend([
            os.path.join(APP_DIR, "mysqldump.exe"),
            os.path.join(APP_DIR, "bin", "mysqldump.exe"),
            os.path.join(APP_DIR, "mysql", "mysqldump.exe"),
            os.path.join(APP_DIR, "mysql", "bin", "mysqldump.exe"),
        ])
        for path_c in kandidat_lokal:
            if os.path.isfile(path_c):
                return path_c
        return "mysqldump"


    def _cari_password_sql_cocok(self, ip_target, sql_port, sql_user, sql_db, passwords, mysql_exe, versions=None):
        """Uji dbpass1, dbpass2, ... secara berurutan dan kembalikan (password, label_key, error, versi_tgl)."""
        ver_list = list(versions or [])

        def ver_at(zero_idx):
            raw_v = ver_list[zero_idx] if zero_idx < len(ver_list) else ""
            return self._format_versi_tgl(raw_v)

        if not passwords:
            return "", "kosong", None, ""
        if len(passwords) == 1:
            return passwords[0], "dbpass1", None, ver_at(0)

        try:
            import pymysql
        except ImportError:
            pymysql = None

        if pymysql:
            all_denied = True
            last_err = ""
            fallback_cli = False
            for idx, pwd in enumerate(passwords, start=1):
                terhubung = False
                lanjut_pwd = False
                for cs in ("utf8", "latin1"):
                    try:
                        conn = pymysql.connect(
                            host=ip_target,
                            port=int(sql_port),
                            user=sql_user,
                            password=pwd,
                            database=sql_db or None,
                            charset=cs,
                            connect_timeout=4
                        )
                        conn.close()
                        terhubung = True
                        break
                    except pymysql.err.OperationalError as oe:
                        code = oe.args[0] if oe.args else 0
                        if code == 1115 and cs == "utf8":
                            continue
                        if code == 1045:
                            last_err = str(oe)
                            lanjut_pwd = True
                            break
                        if code == 1049:
                            terhubung = True
                            break
                        if code in (1115, 2049):
                            fallback_cli = True
                            break
                        all_denied = False
                        return None, "", f"Tidak dapat terhubung ke {ip_target}:{sql_port} ({oe})", ""
                    except pymysql.err.NotSupportedError:
                        fallback_cli = True
                        break
                    except Exception as exc:
                        all_denied = False
                        return None, "", f"Gagal tes koneksi SQL ke {ip_target}: {exc}", ""
                if terhubung:
                    return pwd, f"dbpass{idx}", None, ver_at(idx - 1)
                if fallback_cli:
                    all_denied = False
                    break
                if lanjut_pwd:
                    continue
            if all_denied:
                return None, "all_denied", last_err, ""

        import subprocess
        no_win = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        for idx, pwd in enumerate(passwords, start=1):
            env = os.environ.copy()
            env["MYSQL_PWD"] = pwd
            cmd = [mysql_exe, "-h", ip_target, "-P", str(sql_port), "-u", sql_user, "--connect-timeout=4", "-e", "SELECT 1;"]
            try:
                proc = subprocess.run(cmd, env=env, capture_output=True, text=True, timeout=7, creationflags=no_win)
                if proc.returncode == 0:
                    return pwd, f"dbpass{idx}", None, ver_at(idx - 1)
                err_txt = (proc.stderr or proc.stdout or "").lower()
                if "access denied" in err_txt or "1045" in err_txt:
                    continue
                return passwords[0], "dbpass1", None, ver_at(0)
            except Exception:
                return passwords[0], "dbpass1", None, ver_at(0)

        return None, "all_denied", "Access denied untuk semua dbpass di setup.ini.", ""


    def buka_setting_password_sql(self, parent_win=None):
        """Popup pengaturan & daftar password SQL (dbpass1..N + dbver1..N) langsung ke setup.ini."""
        win = ctk.CTkToplevel(parent_win or self)
        win.title("Setting Password SQL (setup.ini)")
        w_w, w_h = 620, 530
        self.update_idletasks()
        px = max(20, self.winfo_x() + (self.winfo_width() // 2) - (w_w // 2))
        py = max(20, self.winfo_y() + (self.winfo_height() // 2) - (w_h // 2))
        win.geometry(f"{w_w}x{w_h}+{px}+{py}")
        win.minsize(560, 475)
        if parent_win is not None:
            try:
                win.transient(parent_win)
            except Exception:
                pass
        win.attributes("-topmost", True)
        win.grab_set()

        ini_data = self._baca_sql_dari_setup_ini()
        tgl_default_baru = f"TGL{time.strftime('%d%m%Y')}"

        # Header
        hdr = ctk.CTkFrame(win, fg_color=self.BG_CARD, corner_radius=0, height=50)
        hdr.pack(fill="x", side="top")
        hdr.pack_propagate(False)
        ctk.CTkLabel(
            hdr, text="🔑  SETTING PASSWORD SQL (setup.ini)",
            font=ctk.CTkFont(size=14, weight="bold"), text_color=self.COLOR_ACCENT
        ).pack(side="left", padx=16, pady=12)

        def buka_setup_ini_notepad():
            import subprocess
            try:
                if not os.path.isfile(SETUP_FILE):
                    self._simpan_sql_ke_setup_ini(
                        ini_data["dbuser"], ini_data["dbname"],
                        ini_data["passwords"], ini_data.get("versions", [])
                    )
                subprocess.Popen(["notepad.exe", SETUP_FILE])
            except Exception as exc:
                self.tampilkan_popup_modern("Error", f"Gagal membuka setup.ini:\n{exc}", "error")

        ctk.CTkButton(
            hdr, text="📄 Buka setup.ini", width=116, height=28,
            fg_color="#313244", text_color=self.COLOR_WARNING, hover_color="#45475a",
            font=ctk.CTkFont(size=10, weight="bold"),
            command=buka_setup_ini_notepad
        ).pack(side="right", padx=14, pady=11)

        # Footer di-pack duluan di side="bottom" agar tombol BATAL & SIMPAN selalu terlihat utuh
        footer = ctk.CTkFrame(win, fg_color=self.BG_CARD, corner_radius=0)
        footer.pack(fill="x", side="bottom")
        row_btn = ctk.CTkFrame(footer, fg_color="transparent")
        row_btn.pack(fill="x", padx=16, pady=10)
        row_btn.columnconfigure(0, weight=1)
        row_btn.columnconfigure(1, weight=2)

        btn_batal_sql = ctk.CTkButton(
            row_btn, text="BATAL", height=36,
            fg_color="transparent", border_width=1, border_color="gray",
            text_color="white", hover_color="#45475a",
            font=ctk.CTkFont(size=11, weight="bold"),
            command=win.destroy
        )
        btn_batal_sql.grid(row=0, column=0, padx=(0, 6), sticky="ew")

        btn_simpan_sql = ctk.CTkButton(
            row_btn, text="💾  SIMPAN KE setup.ini", height=36,
            fg_color=self.COLOR_SUCCESS, text_color="black", hover_color="#8be9fd",
            font=ctk.CTkFont(size=11, weight="bold")
        )
        btn_simpan_sql.grid(row=0, column=1, padx=(6, 0), sticky="ew")

        # Body utama
        body = ctk.CTkFrame(win, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=16, pady=(10, 6))

        # Baris Sakelar Aktif/Nonaktif Tombol SQL (Remote Toko, CO OPEN & INPROGRESS)
        bar_sql_toggle = ctk.CTkFrame(
            body, fg_color="#181825", corner_radius=8,
            border_width=1, border_color="#313244"
        )
        bar_sql_toggle.pack(fill="x", pady=(0, 10))

        ctk.CTkLabel(
            bar_sql_toggle,
            text="Tampilkan Tombol SQL, B & R (Remote Toko, OPEN & INPROGRESS)",
            font=ctk.CTkFont(size=11, weight="bold"),
            text_color="white",
            anchor="w"
        ).pack(side="left", padx=12, pady=9)

        var_sql_btn_aktif = ctk.BooleanVar(value=self.is_sql_button_aktif())

        lbl_sql_btn_state = ctk.CTkLabel(
            bar_sql_toggle,
            text="AKTIF" if var_sql_btn_aktif.get() else "NONAKTIF",
            font=ctk.CTkFont(size=10, weight="bold"),
            text_color=self.COLOR_SUCCESS if var_sql_btn_aktif.get() else self.COLOR_DANGER,
            width=66,
            anchor="e"
        )
        lbl_sql_btn_state.pack(side="right", padx=(4, 12), pady=9)

        def on_toggle_sql_btn():
            st_on = bool(var_sql_btn_aktif.get())
            if lbl_sql_btn_state.winfo_exists():
                lbl_sql_btn_state.configure(
                    text="AKTIF" if st_on else "NONAKTIF",
                    text_color=self.COLOR_SUCCESS if st_on else self.COLOR_DANGER
                )
            self.config_data["sql_button_aktif"] = st_on
            self._terapkan_visibilitas_tombol_sql()

        sw_sql_btn = ctk.CTkSwitch(
            bar_sql_toggle,
            text="",
            width=44,
            variable=var_sql_btn_aktif,
            onvalue=True,
            offvalue=False,
            progress_color=self.COLOR_SUCCESS,
            button_color="#11111b",
            button_hover_color="#313244",
            command=on_toggle_sql_btn
        )
        sw_sql_btn.pack(side="right", padx=(6, 2), pady=9)

        # Baris User, Database, Port
        row_u = ctk.CTkFrame(body, fg_color="transparent")
        row_u.pack(fill="x", pady=(0, 8))
        row_u.columnconfigure(0, weight=2)
        row_u.columnconfigure(1, weight=2)
        row_u.columnconfigure(2, weight=1)

        f_user = ctk.CTkFrame(row_u, fg_color="transparent")
        f_user.grid(row=0, column=0, sticky="ew", padx=(0, 6))
        ctk.CTkLabel(f_user, text="dbuser (setup.ini):", font=ctk.CTkFont(size=11, weight="bold"), anchor="w").pack(fill="x")
        ent_user = ctk.CTkEntry(f_user, height=30, placeholder_text="root")
        ent_user.insert(0, ini_data["dbuser"])
        ent_user.pack(fill="x", pady=(2, 0))

        f_db = ctk.CTkFrame(row_u, fg_color="transparent")
        f_db.grid(row=0, column=1, sticky="ew", padx=(0, 6))
        ctk.CTkLabel(f_db, text="dbname (setup.ini):", font=ctk.CTkFont(size=11, weight="bold"), anchor="w").pack(fill="x")
        ent_db = ctk.CTkEntry(f_db, height=30, placeholder_text="pos")
        ent_db.insert(0, ini_data["dbname"])
        ent_db.pack(fill="x", pady=(2, 0))

        f_port = ctk.CTkFrame(row_u, fg_color="transparent")
        f_port.grid(row=0, column=2, sticky="ew")
        ctk.CTkLabel(f_port, text="Port:", font=ctk.CTkFont(size=11, weight="bold"), anchor="w").pack(fill="x")
        ent_port = ctk.CTkEntry(f_port, height=30, placeholder_text="3306")
        ent_port.insert(0, str(self.config_data.get("sql_port", "3306") or "3306"))
        ent_port.pack(fill="x", pady=(2, 0))

        # Header daftar password + tombol Tambah
        row_pw_hdr = ctk.CTkFrame(body, fg_color="transparent")
        row_pw_hdr.pack(fill="x", pady=(2, 4))
        ctk.CTkLabel(
            row_pw_hdr, text="Daftar Password SQL Toko (dbpass1, dbpass2, ...):",
            font=ctk.CTkFont(size=11, weight="bold"), text_color=self.COLOR_SUCCESS
        ).pack(side="left")

        pw_rows = []
        scroll_pw = ctk.CTkScrollableFrame(body, fg_color="#181825", corner_radius=8, border_width=1, border_color="#313244")
        scroll_pw.pack(fill="both", expand=True, pady=(0, 6))

        # Header kolom Key | Password SQL | Versi / Tgl di dalam area daftar
        col_hdr = ctk.CTkFrame(scroll_pw, fg_color="transparent")
        col_hdr.pack(fill="x", padx=6, pady=(2, 0))
        ctk.CTkLabel(col_hdr, text="Key", width=62, anchor="w", font=ctk.CTkFont(size=10, weight="bold"), text_color="#a6adc8").pack(side="left", padx=(2, 4))
        ctk.CTkLabel(col_hdr, text="Password SQL", anchor="w", font=ctk.CTkFont(size=10, weight="bold"), text_color="#a6adc8").pack(side="left", fill="x", expand=True, padx=(0, 4))
        ctk.CTkLabel(col_hdr, text="Versi / Tgl", width=116, anchor="w", font=ctk.CTkFont(size=10, weight="bold"), text_color=self.COLOR_WARNING).pack(side="left", padx=(0, 72))

        def renumber_rows():
            for idx_r, r_info in enumerate(pw_rows, start=1):
                if r_info["lbl"].winfo_exists():
                    r_info["lbl"].configure(text=f"dbpass{idx_r}")

        def tambah_baris_password(nilai_awal="", versi_awal="", fokus=False):
            idx_now = len(pw_rows) + 1
            row_f = ctk.CTkFrame(scroll_pw, fg_color="transparent")
            row_f.pack(fill="x", padx=6, pady=4)

            lbl = ctk.CTkLabel(
                row_f, text=f"dbpass{idx_now}", width=62, anchor="w",
                font=ctk.CTkFont(size=11, weight="bold"), text_color=self.COLOR_ACCENT
            )
            lbl.pack(side="left", padx=(2, 4))

            ent = ctk.CTkEntry(row_f, height=30, show="•", placeholder_text="Password SQL...")
            if nilai_awal:
                ent.insert(0, nilai_awal)
            ent.pack(side="left", fill="x", expand=True, padx=(0, 4))

            ent_ver = ctk.CTkEntry(
                row_f, height=30, width=116,
                placeholder_text=tgl_default_baru,
                font=ctk.CTkFont(size=10, weight="bold"),
                text_color=self.COLOR_WARNING
            )
            if versi_awal:
                ent_ver.insert(0, versi_awal)
            ent_ver.pack(side="left", padx=(0, 4))

            st = {"show": False}
            def toggle_row_pw(e=ent, s=st):
                s["show"] = not s["show"]
                e.configure(show="" if s["show"] else "•")
                btn_eye.configure(text="🙈" if s["show"] else "👁")

            btn_eye = ctk.CTkButton(row_f, text="👁", width=32, height=30, fg_color="#313244", hover_color="#45475a", command=toggle_row_pw)
            btn_eye.pack(side="left", padx=(0, 4))

            info_obj = {"frame": row_f, "lbl": lbl, "entry": ent, "ver_entry": ent_ver}

            def hapus_baris(obj=info_obj):
                if len(pw_rows) <= 1:
                    obj["entry"].delete(0, "end")
                    obj["ver_entry"].delete(0, "end")
                    return
                if obj in pw_rows:
                    pw_rows.remove(obj)
                if obj["frame"].winfo_exists():
                    obj["frame"].destroy()
                renumber_rows()

            ctk.CTkButton(
                row_f, text="🗑", width=32, height=30,
                fg_color="#451e28", text_color=self.COLOR_DANGER, hover_color="#5c2635",
                command=hapus_baris
            ).pack(side="left")

            pw_rows.append(info_obj)
            if fokus:
                ent.focus_set()

        pw_list_ini = ini_data.get("passwords", [])
        ver_list_ini = ini_data.get("versions", [])
        if pw_list_ini:
            for idx_i, p_val in enumerate(pw_list_ini):
                v_val = ver_list_ini[idx_i] if idx_i < len(ver_list_ini) else ""
                tambah_baris_password(p_val, versi_awal=v_val, fokus=False)
        else:
            tambah_baris_password("", versi_awal=tgl_default_baru, fokus=False)

        ctk.CTkButton(
            row_pw_hdr, text="➕ Tambah Password", width=128, height=26,
            fg_color="#313244", text_color=self.COLOR_SUCCESS, hover_color="#45475a",
            border_width=1, border_color=self.COLOR_SUCCESS,
            font=ctk.CTkFont(size=10, weight="bold"),
            command=lambda: tambah_baris_password("", versi_awal=tgl_default_baru, fokus=True)
        ).pack(side="right")

        ctk.CTkLabel(
            body,
            text=f"📁 {SETUP_FILE} — Menyimpan dbpass1..N & dbver1..N secara berurutan (key lain tetap aman).",
            font=ctk.CTkFont(size=10), text_color="#a6adc8", anchor="w", justify="left", wraplength=580
        ).pack(fill="x", pady=(0, 2))

        def simpan_sql():
            user_val = ent_user.get().strip() or "root"
            db_val = ent_db.get().strip() or "pos"
            port_val = ent_port.get().strip() or "3306"
            list_pass = []
            list_ver = []
            for r in pw_rows:
                if r["entry"].winfo_exists():
                    p_txt = r["entry"].get().strip()
                    if p_txt:
                        list_pass.append(p_txt)
                        v_txt = r["ver_entry"].get().strip() if r.get("ver_entry") and r["ver_entry"].winfo_exists() else ""
                        list_ver.append(v_txt)

            if not port_val.isdigit():
                self.tampilkan_popup_modern("Peringatan", "Port SQL harus berupa angka (contoh: 3306).", "warning")
                return

            try:
                jml = self._simpan_sql_ke_setup_ini(user_val, db_val, list_pass, versions=list_ver)
            except Exception as exc:
                self.tampilkan_popup_modern("Gagal Simpan setup.ini", f"Tidak dapat menyimpan setup.ini:\n{exc}", "error")
                return

            self.config_data["sql_port"] = port_val
            self.config_data["sql_button_aktif"] = bool(var_sql_btn_aktif.get())
            self.save_config()
            self._terapkan_visibilitas_tombol_sql()
            win.destroy()
            st_sql_lbl = "Aktif" if self.config_data["sql_button_aktif"] else "Nonaktif"
            self.tampilkan_toast_kecil(f"setup.ini tersimpan ({jml} password SQL • Tombol SQL: {st_sql_lbl})", 2500)

        btn_simpan_sql.configure(command=simpan_sql)


    def _format_versi_tgl(self, versi_val):
        """Normalisasi kolom versi dari database IP (ipreg) menjadi label TGL... yang rapi."""
        v = re.sub(r"[^A-Za-z0-9_./ -]", "", str(versi_val or "").strip())
        if not v or v.upper() in ("NULL", "NONE", "-"):
            return ""
        if v.upper().startswith("TGL"):
            return v.upper()
        m_ymd = re.match(r"^(\d{4})[-/](\d{1,2})[-/](\d{1,2})(?:\s+.*)?$", v)
        if m_ymd:
            y, mo, d = m_ymd.groups()
            return f"TGL{int(d):02d}{int(mo):02d}{y}"
        m_dmy = re.match(r"^(\d{1,2})[-/](\d{1,2})[-/](\d{4})(?:\s+.*)?$", v)
        if m_dmy:
            d, mo, y = m_dmy.groups()
            return f"TGL{int(d):02d}{int(mo):02d}{y}"
        if v.isdigit():
            return f"TGL{v}"
        return v


    def jalankan_sql_toko(self, kode_toko, selected_record=None):
        kode = str(kode_toko or "").strip().upper()
        if not kode and not selected_record:
            self.tampilkan_popup_modern("SQL Toko", "Kode toko tidak boleh kosong.", "warning")
            return

        ini_data = self._baca_sql_dari_setup_ini()
        sql_user = ini_data["dbuser"]
        sql_db = ini_data["dbname"]
        passwords = ini_data["passwords"]
        sql_port = str(self.config_data.get("sql_port", "3306") or "3306").strip()
        mysql_exe = self._cari_mysql_exe()

        def worker_sql():
            import ipaddress
            import subprocess
            try:
                record = dict(selected_record) if isinstance(selected_record, dict) else None
                if not (isinstance(record, dict) and str(record.get("ip", "")).strip()):
                    import remote_toko
                    rec_db, err = remote_toko.lookup_store_by_code(kode)
                    if err or not rec_db:
                        msg = err or f"IP toko {kode} tidak ditemukan di database."
                        self.after(0, lambda m=msg: self.tampilkan_popup_modern("SQL Gagal", m, "error"))
                        return
                    record = dict(rec_db)
                elif ("versi" not in record or not str(record.get("kdcab") or "").strip()) and kode:
                    # Lengkapi kolom versi / kdcab / koneksi dari cache atau database IP bila belum ada
                    cached_rec = self._store_info_cache.get(kode)
                    if isinstance(cached_rec, dict) and "versi" in cached_rec:
                        for k_f in ("versi", "kdcab", "koneksi", "nama"):
                            if not str(record.get(k_f) or "").strip() and str(cached_rec.get(k_f) or "").strip():
                                record[k_f] = cached_rec[k_f]
                    else:
                        try:
                            import remote_toko
                            rec_db, err_db = remote_toko.lookup_store_by_code(kode)
                            if rec_db and not err_db:
                                self._store_info_cache[kode] = rec_db
                                for k_f in ("versi", "kdcab", "koneksi", "nama"):
                                    if not str(record.get(k_f) or "").strip() and str(rec_db.get(k_f) or "").strip():
                                        record[k_f] = rec_db[k_f]
                        except Exception:
                            pass

                kode_tampil = kode or str(record.get("toko") or "").strip().upper()
                ip_target = str(record.get("ip", "")).strip()
                ipaddress.ip_address(ip_target)
                nama_toko = re.sub(r"[^A-Za-z0-9 _.-]", "", str(record.get("nama", "TOKO"))).strip()[:32] or "TOKO"
                kdcab = re.sub(r"[^A-Za-z0-9]", "", str(record.get("kdcab") or "").strip().upper())
                koneksi = re.sub(r"[^A-Za-z0-9_-]", "", str(record.get("koneksi") or "").strip().upper())
                versi_tgl = self._format_versi_tgl(record.get("versi", ""))

                versions = ini_data.get("versions", [])
                matched_pwd, pass_label, err_cek, ver_pass_tgl = self._cari_password_sql_cocok(
                    ip_target, sql_port, sql_user, sql_db, passwords, mysql_exe, versions=versions
                )
                if ver_pass_tgl:
                    versi_tgl = ver_pass_tgl
                if matched_pwd is None:
                    if pass_label == "all_denied":
                        msg = (
                            f"Semua password SQL ({len(passwords)} password di setup.ini) ditolak oleh {kode_tampil} ({ip_target}).\n\n"
                            f"Tambahkan password baru (dbpass{len(passwords) + 1}) lewat menu Setting Password SQL atau edit setup.ini."
                        )
                    else:
                        msg = err_cek or f"Gagal menghubungkan ke SQL {kode_tampil} ({ip_target})."
                    self.after(0, lambda m=msg: self.tampilkan_popup_modern("SQL Gagal", m, "error"))
                    return

                if kdcab and koneksi:
                    cab_kon = f" ({kdcab}/{koneksi})"
                elif kdcab:
                    cab_kon = f" ({kdcab})"
                elif koneksi:
                    cab_kon = f" ({koneksi})"
                else:
                    cab_kon = ""

                tag_pw = f" [{pass_label}]" if pass_label and pass_label != "kosong" else ""
                tag_tgl = f"  {versi_tgl}" if versi_tgl else ""
                judul_raw = f"QUERY {kode_tampil} - {nama_toko}{cab_kon} IP : {ip_target}{tag_pw}{tag_tgl}"
                judul_safe = re.sub(r'["&|<>%^!]', "", judul_raw).strip()

                env = os.environ.copy()
                if matched_pwd:
                    env["MYSQL_PWD"] = matched_pwd
                else:
                    env.pop("MYSQL_PWD", None)

                # Set layout permanen per-judul di Registry Windows (HKCU\Console\<Title>)
                # agar Screen Buffer Size selalu Width=9999, Height=9999 dan Wrap text output OFF.
                try:
                    import winreg
                    subkey_title = judul_safe.replace("\\", "_")
                    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, f"Console\\{subkey_title}") as k_con:
                        winreg.SetValueEx(k_con, "ScreenBufferSize", 0, winreg.REG_DWORD, (9999 << 16) | 9999)
                        winreg.SetValueEx(k_con, "WindowSize", 0, winreg.REG_DWORD, (30 << 16) | 120)
                        winreg.SetValueEx(k_con, "LineWrap", 0, winreg.REG_DWORD, 0)
                except Exception:
                    pass

                # Jalankan mysql langsung melalui `cmd /c start "TITLE" mysql ...` dengan CREATE_NO_WINDOW
                # agar Windows membuka jendela mysql langsung bertitel bersih TANPA akhiran `- mysql -h ...`.
                exe_part = f'"{mysql_exe}"' if (" " in mysql_exe or "\\" in mysql_exe or "/" in mysql_exe) else mysql_exe
                db_part = f" {sql_db}" if sql_db else ""
                cmd_start = f'cmd.exe /c start "{judul_safe}" {exe_part} -h {ip_target} -P {sql_port} -u {sql_user}{db_part}'
                no_win = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
                subprocess.Popen(
                    cmd_start,
                    env=env,
                    creationflags=no_win
                )
            except Exception as exc:
                msg = str(exc)
                self.after(0, lambda m=msg: self.tampilkan_popup_modern("SQL Gagal", f"Gagal membuka CMD SQL:\n{m}", "error"))

        threading.Thread(target=worker_sql, daemon=True).start()


    def _resolve_ip_awal_sql_tool(self, kode_toko="", selected_record=None):
        """Ambil IP awal dari record terpilih di Remote Toko (atau cache kode toko jika tersedia)."""
        if isinstance(selected_record, dict):
            ip_r = str(selected_record.get("ip") or "").strip()
            if ip_r:
                return ip_r
        kode_u = str(kode_toko or "").strip().upper()
        if kode_u:
            cached = getattr(self, "_store_info_cache", {}).get(kode_u)
            if isinstance(cached, dict) and str(cached.get("ip") or "").strip():
                return str(cached.get("ip")).strip()
        return ""


    def buka_popup_backup_table(self, kode_toko="", selected_record=None):
        """Popup Backup Table MySQL per tabel/schema (simpan ke D:\BCKMYSQL) dengan auto-detect password dari setup.ini."""
        import ipaddress
        import subprocess

        ini_data = self._baca_sql_dari_setup_ini()
        default_schema = str(ini_data.get("dbname") or "pos").strip() or "pos"
        default_port = str(self.config_data.get("sql_port", "3306") or "3306").strip() or "3306"
        ip_awal = self._resolve_ip_awal_sql_tool(kode_toko, selected_record)
        kode_u = str(kode_toko or "").strip().upper()
        default_dir = r"D:\BCKMYSQL"

        win = ctk.CTkToplevel(self)
        win.title("Backup Table" + (f" - {kode_u}" if kode_u else ""))
        w_w, w_h = 460, 505
        self.update_idletasks()
        px = max(20, self.winfo_x() + (self.winfo_width() // 2) - (w_w // 2))
        py = max(20, self.winfo_y() + (self.winfo_height() // 2) - (w_h // 2))
        win.geometry(f"{w_w}x{w_h}+{px}+{py}")
        win.minsize(430, 470)
        win.configure(fg_color=self.BG_MAIN)
        win.attributes("-topmost", True)

        state = {"busy": False, "proc": None, "cancelled": False}

        def on_close():
            state["cancelled"] = True
            proc = state.get("proc")
            if proc is not None and proc.poll() is None:
                try:
                    proc.terminate()
                except Exception:
                    pass
            if win.winfo_exists():
                win.destroy()

        win.protocol("WM_DELETE_WINDOW", on_close)

        # Header
        hdr = ctk.CTkFrame(win, fg_color=self.BG_CARD, corner_radius=0, height=46)
        hdr.pack(fill="x", side="top")
        hdr.pack_propagate(False)
        ctk.CTkLabel(
            hdr, text="💾  Backup Table" + (f"  ({kode_u})" if kode_u else ""),
            font=ctk.CTkFont(size=14, weight="bold"), text_color=self.COLOR_ACCENT
        ).pack(side="left", padx=14, pady=10)

        def buka_folder_backup():
            try:
                os.makedirs(default_dir, exist_ok=True)
                os.startfile(default_dir)
            except Exception as exc:
                self.tampilkan_popup_modern("Folder Backup", f"Gagal membuka {default_dir}:\n{exc}", "error")

        ctk.CTkButton(
            hdr, text=r"📂 D:\BCKMYSQL", width=116, height=26,
            fg_color="#313244", text_color=self.COLOR_WARNING, hover_color="#45475a",
            font=ctk.CTkFont(size=10, weight="bold"), command=buka_folder_backup
        ).pack(side="right", padx=12, pady=10)

        body = ctk.CTkFrame(win, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=14, pady=(10, 12))

        # Grid atas: IP Toko + File Backup + tombol Proses (span 2 baris seperti referensi)
        top_grid = ctk.CTkFrame(body, fg_color="transparent")
        top_grid.pack(fill="x", pady=(0, 8))
        top_grid.columnconfigure(1, weight=1)

        ctk.CTkLabel(top_grid, text="IP Toko", width=82, anchor="w", font=ctk.CTkFont(size=12, weight="bold")).grid(row=0, column=0, sticky="w", pady=(0, 6))
        ent_ip = ctk.CTkEntry(top_grid, height=30, placeholder_text="192.168.xx.xx", font=ctk.CTkFont(size=12))
        if ip_awal:
            ent_ip.insert(0, ip_awal)
        ent_ip.grid(row=0, column=1, sticky="ew", padx=(4, 8), pady=(0, 6))

        ctk.CTkLabel(top_grid, text="File Backup", width=82, anchor="w", font=ctk.CTkFont(size=12, weight="bold")).grid(row=1, column=0, sticky="w")
        ent_file = ctk.CTkEntry(top_grid, height=30, placeholder_text="nama_file.sql", font=ctk.CTkFont(size=12))
        ent_file.grid(row=1, column=1, sticky="ew", padx=(4, 8))

        btn_proses = ctk.CTkButton(
            top_grid, text="▶ Proses", width=96, height=66,
            fg_color=self.COLOR_SUCCESS, text_color="black", hover_color="#8be9fd",
            font=ctk.CTkFont(size=13, weight="bold"), corner_radius=8
        )
        btn_proses.grid(row=0, column=2, rowspan=2, sticky="ns")

        # Baris Schema & Port
        row_sp = ctk.CTkFrame(body, fg_color="transparent")
        row_sp.pack(fill="x", pady=(0, 8))
        row_sp.columnconfigure(1, weight=1)

        ctk.CTkLabel(row_sp, text="Schema", width=82, anchor="w", font=ctk.CTkFont(size=12, weight="bold")).grid(row=0, column=0, sticky="w")
        schema_vals = ["POS", "DBL", "SOPPAGENT"]
        schema_awal = default_schema.upper() if default_schema.upper() in schema_vals else "POS"
        cb_schema = ctk.CTkComboBox(
            row_sp, values=schema_vals, height=30, state="readonly",
            fg_color="#181825", button_color="#313244", button_hover_color="#45475a",
            border_color="#45475a", font=ctk.CTkFont(size=12)
        )
        cb_schema.set(schema_awal)
        cb_schema.grid(row=0, column=1, sticky="ew", padx=(4, 12))

        ctk.CTkLabel(row_sp, text="Port", width=36, anchor="w", font=ctk.CTkFont(size=12, weight="bold")).grid(row=0, column=2, sticky="w")
        port_vals = ["3306", "3307", "3399"]
        port_awal = default_port if default_port in port_vals else "3306"
        cb_port = ctk.CTkComboBox(
            row_sp, values=port_vals, width=96, height=30, state="readonly",
            fg_color="#181825", button_color="#313244", button_hover_color="#45475a",
            border_color="#45475a", font=ctk.CTkFont(size=12)
        )
        cb_port.set(port_awal)
        cb_port.grid(row=0, column=3, sticky="e", padx=(4, 0))

        # Baris Tabel Backup + Checkbox Ignore & No-data
        row_tbl_hdr = ctk.CTkFrame(body, fg_color="transparent")
        row_tbl_hdr.pack(fill="x", pady=(2, 4))
        ctk.CTkLabel(row_tbl_hdr, text="Tabel Backup", font=ctk.CTkFont(size=12, weight="bold")).pack(side="left", padx=(0, 14))

        var_ignore = ctk.BooleanVar(value=False)
        ctk.CTkCheckBox(
            row_tbl_hdr, text="Ignore", variable=var_ignore,
            font=ctk.CTkFont(size=11, weight="bold"), text_color=self.COLOR_WARNING,
            checkbox_width=18, checkbox_height=18
        ).pack(side="left", padx=(0, 12))

        var_nodata = ctk.BooleanVar(value=False)
        ctk.CTkCheckBox(
            row_tbl_hdr, text="No-data", variable=var_nodata,
            font=ctk.CTkFont(size=11, weight="bold"), text_color="#89dceb",
            checkbox_width=18, checkbox_height=18
        ).pack(side="left")

        txt_tables = ctk.CTkTextbox(
            body, height=110, fg_color="#181825", text_color="white",
            border_width=1, border_color="#45475a",
            font=ctk.CTkFont(family="Consolas", size=12), wrap="word"
        )
        txt_tables.pack(fill="both", expand=True, pady=(0, 6))

        # Baris status + progress
        lbl_status = ctk.CTkLabel(
            body, text=r"Siap backup ke D:\BCKMYSQL",
            font=ctk.CTkFont(size=11, weight="bold"), text_color="#a6adc8",
            anchor="w", justify="left", wraplength=425
        )
        lbl_status.pack(fill="x", pady=(0, 3))

        prog_bck = ctk.CTkProgressBar(body, height=8, progress_color=self.COLOR_SUCCESS)
        prog_bck.pack(fill="x", pady=(0, 8))
        prog_bck.set(0)

        # Box catatan seperti referensi
        box_note = ctk.CTkFrame(body, fg_color="#181825", corner_radius=8, border_width=1, border_color="#313244")
        box_note.pack(fill="x")
        note_txt = (
            "- Rubah IP toko jika ditujukan ke IP lain\n"
            "- File tampung backup disimpan di Folder D:\\BCKMYSQL\n"
            "- Ganti Schema DB jika diperlukan, Default POS\n"
            "- Jika akan Backup lebih dari 1 table, gunakan spasi, jangan ada enter\n"
            "  Contoh : vir_bacaprod(spasi)program_setting\n"
            "- Ignore: backup schema kecuali tabel di atas | No-data: struktur saja"
        )
        ctk.CTkLabel(
            box_note, text=note_txt, font=ctk.CTkFont(size=10),
            text_color="#a6adc8", anchor="w", justify="left", wraplength=420
        ).pack(fill="x", padx=10, pady=8)

        # Jika IP kosong tapi kode_toko sudah diisi, lookup IP otomatis di background
        if (not ip_awal) and kode_u:
            lbl_status.configure(text=f"⏳ Mencari IP toko {kode_u}...", text_color=self.COLOR_ACCENT)
            def _lookup_ip_bck():
                try:
                    import remote_toko
                    rec_db, err_db = remote_toko.lookup_store_by_code(kode_u)
                    if rec_db and not err_db and str(rec_db.get("ip") or "").strip():
                        ip_f = str(rec_db["ip"]).strip()
                        self._store_info_cache[kode_u] = rec_db
                        self.after(0, lambda v=ip_f: (
                            (ent_ip.insert(0, v) if ent_ip.winfo_exists() and not ent_ip.get().strip() else None),
                            (lbl_status.configure(text=f"✓ IP {kode_u} terisi: {v}", text_color=self.COLOR_SUCCESS) if lbl_status.winfo_exists() else None)
                        ))
                    else:
                        self.after(0, lambda: lbl_status.configure(text="Masukkan IP toko secara manual.", text_color="#a6adc8") if lbl_status.winfo_exists() else None)
                except Exception:
                    pass
            threading.Thread(target=_lookup_ip_bck, daemon=True).start()

        def set_status(teks, warna="#a6adc8"):
            self.after(0, lambda t=teks, c=warna: lbl_status.configure(text=t, text_color=c) if lbl_status.winfo_exists() else None)

        def mulai_backup():
            if state["busy"]:
                return
            ip_val = ent_ip.get().strip()
            file_raw = ent_file.get().strip()
            schema_val = cb_schema.get().strip() or "POS"
            port_val = cb_port.get().strip() or "3306"
            tables_raw = txt_tables.get("1.0", "end").strip()
            pakai_ignore = bool(var_ignore.get())
            pakai_nodata = bool(var_nodata.get())

            try:
                ipaddress.ip_address(ip_val)
            except Exception:
                self.tampilkan_popup_modern("IP Tidak Valid", "Masukkan IP Toko yang valid (contoh: 192.168.26.15).", "warning")
                return
            if not port_val.isdigit():
                self.tampilkan_popup_modern("Port Tidak Valid", "Port harus berupa angka (contoh: 3306).", "warning")
                return
            if not file_raw:
                self.tampilkan_popup_modern("File Backup Kosong", "Masukkan nama File Backup terlebih dahulu.", "warning")
                ent_file.focus_set()
                return

            if os.path.isabs(file_raw) or ("\\" in file_raw) or ("/" in file_raw):
                out_path = file_raw
            else:
                out_path = os.path.join(default_dir, file_raw)
            if not os.path.splitext(out_path)[1]:
                out_path += ".sql"

            # Bersihkan daftar tabel (mendukung spasi maupun enter jika tidak sengaja terpencet)
            table_list = [t.strip() for t in re.split(r"[\s,;]+", tables_raw) if t.strip()]
            table_list = [re.sub(r"[^A-Za-z0-9_$-]", "", t) for t in table_list]
            table_list = [t for t in table_list if t]

            if pakai_ignore and not table_list:
                self.tampilkan_popup_modern("Ignore Tabel", "Centang 'Ignore' membutuhkan minimal 1 nama tabel di kotak Tabel Backup.", "warning")
                return

            state["busy"] = True
            state["cancelled"] = False
            btn_proses.configure(state="disabled", text="⏳ Proses...")
            prog_bck.configure(mode="indeterminate")
            prog_bck.start()
            set_status(f"🔑 Menguji koneksi & password SQL ke {ip_val}:{port_val}...", self.COLOR_ACCENT)

            def worker_backup():
                t0 = time.time()
                try:
                    out_dir = os.path.dirname(out_path)
                    if out_dir:
                        os.makedirs(out_dir, exist_ok=True)

                    ini_now = self._baca_sql_dari_setup_ini()
                    sql_user = ini_now["dbuser"]
                    passwords = ini_now["passwords"]
                    versions = ini_now.get("versions", [])
                    mysql_exe = self._cari_mysql_exe()
                    dump_exe = self._cari_mysqldump_exe()

                    matched_pwd, pass_label, err_cek, _ = self._cari_password_sql_cocok(
                        ip_val, port_val, sql_user, schema_val, passwords, mysql_exe, versions=versions
                    )
                    if state["cancelled"]:
                        return
                    if matched_pwd is None:
                        if pass_label == "all_denied":
                            raise RuntimeError(f"Semua password SQL ({len(passwords)} di setup.ini) ditolak oleh {ip_val}.")
                        raise RuntimeError(err_cek or f"Gagal terhubung ke MySQL {ip_val}:{port_val}.")

                    cmd = [
                        dump_exe,
                        "-h", ip_val,
                        "-P", str(port_val),
                        "-u", sql_user,
                        "--quick",
                        "--skip-lock-tables",
                    ]
                    if pakai_nodata:
                        cmd.append("--no-data")

                    if pakai_ignore:
                        for tb in table_list:
                            cmd.append(f"--ignore-table={schema_val}.{tb}")
                        cmd.append(schema_val)
                        ket_tbl = f"schema {schema_val} (ignore {len(table_list)} tabel)"
                    elif table_list:
                        cmd.append(schema_val)
                        cmd.extend(table_list)
                        ket_tbl = f"{len(table_list)} tabel dari {schema_val}"
                    else:
                        cmd.append(schema_val)
                        ket_tbl = f"seluruh schema {schema_val}"

                    set_status(f"💾 Membackup {ket_tbl} → {os.path.basename(out_path)}...", self.COLOR_WARNING)

                    env = os.environ.copy()
                    if matched_pwd:
                        env["MYSQL_PWD"] = matched_pwd
                    else:
                        env.pop("MYSQL_PWD", None)

                    no_win = getattr(subprocess, "CREATE_NO_WINDOW", 0)
                    proc = subprocess.Popen(
                        cmd,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE,
                        env=env,
                        creationflags=no_win
                    )
                    state["proc"] = proc

                    total_written = 0
                    last_ui = 0.0
                    with open(out_path, "wb") as f_out:
                        while True:
                            chunk = proc.stdout.read(65536)
                            if not chunk:
                                break
                            if state["cancelled"]:
                                proc.terminate()
                                break
                            f_out.write(chunk)
                            total_written += len(chunk)
                            now_t = time.time()
                            if (now_t - last_ui) >= 0.15:
                                last_ui = now_t
                                set_status(
                                    f"💾 Membackup {ket_tbl}... ({self._format_ukuran_bytes(total_written)})",
                                    self.COLOR_WARNING
                                )

                    err_bytes = proc.stderr.read() if proc.stderr else b""
                    rc = proc.wait()
                    state["proc"] = None

                    if state["cancelled"]:
                        return

                    err_msg = err_bytes.decode("utf-8", errors="ignore").strip()
                    if rc != 0:
                        if total_written == 0 and os.path.isfile(out_path):
                            try:
                                os.remove(out_path)
                            except Exception:
                                pass
                        raise RuntimeError(err_msg or f"mysqldump gagal dengan kode keluar {rc}.")

                    dur = time.time() - t0
                    sz_str = self._format_ukuran_bytes(total_written)
                    def selesai_ok():
                        state["busy"] = False
                        if win.winfo_exists():
                            prog_bck.stop()
                            prog_bck.configure(mode="determinate")
                            prog_bck.set(1.0)
                            btn_proses.configure(state="normal", text="▶ Proses")
                            lbl_status.configure(
                                text=f"✅ Backup selesai ({sz_str}, {dur:.1f}s) → {out_path}",
                                text_color=self.COLOR_SUCCESS
                            )
                        self.tampilkan_toast_kecil(f"Backup selesai: {os.path.basename(out_path)} ({sz_str})", 2800, "success")
                    self.after(0, selesai_ok)

                except FileNotFoundError:
                    def err_notfound():
                        state["busy"] = False
                        if win.winfo_exists():
                            prog_bck.stop()
                            prog_bck.configure(mode="determinate")
                            prog_bck.set(0)
                            btn_proses.configure(state="normal", text="▶ Proses")
                            lbl_status.configure(text="❌ mysqldump.exe tidak ditemukan di folder aplikasi / PATH.", text_color=self.COLOR_DANGER)
                        self.tampilkan_popup_modern("Backup Gagal", "File mysqldump.exe tidak ditemukan di folder aplikasi maupun PATH Windows.", "error")
                    self.after(0, err_notfound)
                except Exception as exc:
                    msg_e = str(exc)
                    def err_umum(m=msg_e):
                        state["busy"] = False
                        if win.winfo_exists():
                            prog_bck.stop()
                            prog_bck.configure(mode="determinate")
                            prog_bck.set(0)
                            btn_proses.configure(state="normal", text="▶ Proses")
                            lbl_status.configure(text=f"❌ Gagal: {m[:90]}", text_color=self.COLOR_DANGER)
                        self.tampilkan_popup_modern("Backup Gagal", f"Gagal membackup tabel:\n{m}", "error")
                    self.after(0, err_umum)

            threading.Thread(target=worker_backup, daemon=True).start()

        btn_proses.configure(command=mulai_backup)
        ent_file.focus_set() if ip_awal else ent_ip.focus_set()


    def buka_popup_restore_table(self, kode_toko="", selected_record=None):
        """Popup Restore Table MySQL dari file .sql (default folder D:\BCKMYSQL) dengan auto-detect password dari setup.ini."""
        import ipaddress
        import subprocess
        from tkinter import filedialog

        ini_data = self._baca_sql_dari_setup_ini()
        default_schema = str(ini_data.get("dbname") or "pos").strip() or "pos"
        default_port = str(self.config_data.get("sql_port", "3306") or "3306").strip() or "3306"
        ip_awal = self._resolve_ip_awal_sql_tool(kode_toko, selected_record)
        kode_u = str(kode_toko or "").strip().upper()
        default_dir = r"D:\BCKMYSQL"

        win = ctk.CTkToplevel(self)
        win.title("Restore Table" + (f" - {kode_u}" if kode_u else ""))
        w_w, w_h = 460, 325
        self.update_idletasks()
        px = max(20, self.winfo_x() + (self.winfo_width() // 2) - (w_w // 2))
        py = max(20, self.winfo_y() + (self.winfo_height() // 2) - (w_h // 2))
        win.geometry(f"{w_w}x{w_h}+{px}+{py}")
        win.minsize(430, 310)
        win.configure(fg_color=self.BG_MAIN)
        win.attributes("-topmost", True)

        state = {"busy": False, "proc": None, "cancelled": False}

        def on_close():
            state["cancelled"] = True
            proc = state.get("proc")
            if proc is not None and proc.poll() is None:
                try:
                    proc.terminate()
                except Exception:
                    pass
            if win.winfo_exists():
                win.destroy()

        win.protocol("WM_DELETE_WINDOW", on_close)

        # Header
        hdr = ctk.CTkFrame(win, fg_color=self.BG_CARD, corner_radius=0, height=46)
        hdr.pack(fill="x", side="top")
        hdr.pack_propagate(False)
        ctk.CTkLabel(
            hdr, text="♻  Restore Table" + (f"  ({kode_u})" if kode_u else ""),
            font=ctk.CTkFont(size=14, weight="bold"), text_color=self.COLOR_WARNING
        ).pack(side="left", padx=14, pady=10)

        body = ctk.CTkFrame(win, fg_color="transparent")
        body.pack(fill="both", expand=True, padx=14, pady=(10, 12))

        # Grid atas: IP Toko + File Backup (+ tombol browse) + tombol Proses (span 2 baris seperti referensi)
        top_grid = ctk.CTkFrame(body, fg_color="transparent")
        top_grid.pack(fill="x", pady=(0, 8))
        top_grid.columnconfigure(1, weight=1)

        ctk.CTkLabel(top_grid, text="IP Toko", width=82, anchor="w", font=ctk.CTkFont(size=12, weight="bold")).grid(row=0, column=0, sticky="w", pady=(0, 6))
        ent_ip = ctk.CTkEntry(top_grid, height=30, placeholder_text="192.168.xx.xx", font=ctk.CTkFont(size=12))
        if ip_awal:
            ent_ip.insert(0, ip_awal)
        ent_ip.grid(row=0, column=1, sticky="ew", padx=(4, 8), pady=(0, 6))

        ctk.CTkLabel(top_grid, text="File Backup", width=82, anchor="w", font=ctk.CTkFont(size=12, weight="bold")).grid(row=1, column=0, sticky="w")

        row_file = ctk.CTkFrame(top_grid, fg_color="transparent")
        row_file.grid(row=1, column=1, sticky="ew", padx=(4, 8))
        ent_file = ctk.CTkEntry(row_file, height=30, placeholder_text="Pilih file .sql...", font=ctk.CTkFont(size=11))
        ent_file.pack(side="left", fill="x", expand=True, padx=(0, 4))

        def pilih_file_sql():
            init_dir = default_dir if os.path.isdir(default_dir) else APP_DIR
            fp = filedialog.askopenfilename(
                parent=win,
                title="Pilih File Backup SQL",
                initialdir=init_dir,
                filetypes=[("SQL Backup", "*.sql"), ("All Files", "*.*")]
            )
            if fp:
                ent_file.delete(0, "end")
                ent_file.insert(0, fp)

        ctk.CTkButton(
            row_file, text="📂", width=32, height=30,
            fg_color="#313244", text_color=self.COLOR_WARNING, hover_color="#45475a",
            font=ctk.CTkFont(size=12, weight="bold"), command=pilih_file_sql
        ).pack(side="right")

        btn_proses = ctk.CTkButton(
            top_grid, text="▶ Proses", width=96, height=66,
            fg_color=self.COLOR_WARNING, text_color="black", hover_color="#ffe299",
            font=ctk.CTkFont(size=13, weight="bold"), corner_radius=8
        )
        btn_proses.grid(row=0, column=2, rowspan=2, sticky="ns")

        # Baris Schema & Port
        row_sp = ctk.CTkFrame(body, fg_color="transparent")
        row_sp.pack(fill="x", pady=(0, 10))
        row_sp.columnconfigure(1, weight=1)

        ctk.CTkLabel(row_sp, text="Schema", width=82, anchor="w", font=ctk.CTkFont(size=12, weight="bold")).grid(row=0, column=0, sticky="w")
        schema_vals = ["POS", "DBL", "SOPPAGENT"]
        schema_awal = default_schema.upper() if default_schema.upper() in schema_vals else "POS"
        cb_schema = ctk.CTkComboBox(
            row_sp, values=schema_vals, height=30, state="readonly",
            fg_color="#181825", button_color="#313244", button_hover_color="#45475a",
            border_color="#45475a", font=ctk.CTkFont(size=12)
        )
        cb_schema.set(schema_awal)
        cb_schema.grid(row=0, column=1, sticky="ew", padx=(4, 12))

        ctk.CTkLabel(row_sp, text="Port", width=36, anchor="w", font=ctk.CTkFont(size=12, weight="bold")).grid(row=0, column=2, sticky="w")
        port_vals = ["3306", "3307", "3399"]
        port_awal = default_port if default_port in port_vals else "3306"
        cb_port = ctk.CTkComboBox(
            row_sp, values=port_vals, width=96, height=30, state="readonly",
            fg_color="#181825", button_color="#313244", button_hover_color="#45475a",
            border_color="#45475a", font=ctk.CTkFont(size=12)
        )
        cb_port.set(port_awal)
        cb_port.grid(row=0, column=3, sticky="e", padx=(4, 0))

        # Status & progress bar
        lbl_status = ctk.CTkLabel(
            body, text="Pilih file .sql lalu klik Proses untuk restore",
            font=ctk.CTkFont(size=11, weight="bold"), text_color="#a6adc8",
            anchor="w", justify="left", wraplength=425
        )
        lbl_status.pack(fill="x", pady=(0, 3))

        prog_rst = ctk.CTkProgressBar(body, height=8, progress_color=self.COLOR_WARNING)
        prog_rst.pack(fill="x", pady=(0, 10))
        prog_rst.set(0)

        # Box catatan seperti referensi
        box_note = ctk.CTkFrame(body, fg_color="#181825", corner_radius=8, border_width=1, border_color="#313244")
        box_note.pack(fill="x")
        note_txt = (
            "- Rubah IP toko jika ditujukan ke IP lain\n"
            "- Ganti Schema DB jika diperlukan, Default POS\n"
            "- Klik tombol 📂 untuk memilih file backup (default D:\\BCKMYSQL)"
        )
        ctk.CTkLabel(
            box_note, text=note_txt, font=ctk.CTkFont(size=10),
            text_color="#a6adc8", anchor="w", justify="left", wraplength=420
        ).pack(fill="x", padx=10, pady=8)

        if (not ip_awal) and kode_u:
            lbl_status.configure(text=f"⏳ Mencari IP toko {kode_u}...", text_color=self.COLOR_ACCENT)
            def _lookup_ip_rst():
                try:
                    import remote_toko
                    rec_db, err_db = remote_toko.lookup_store_by_code(kode_u)
                    if rec_db and not err_db and str(rec_db.get("ip") or "").strip():
                        ip_f = str(rec_db["ip"]).strip()
                        self._store_info_cache[kode_u] = rec_db
                        self.after(0, lambda v=ip_f: (
                            (ent_ip.insert(0, v) if ent_ip.winfo_exists() and not ent_ip.get().strip() else None),
                            (lbl_status.configure(text=f"✓ IP {kode_u} terisi: {v}", text_color=self.COLOR_SUCCESS) if lbl_status.winfo_exists() else None)
                        ))
                    else:
                        self.after(0, lambda: lbl_status.configure(text="Masukkan IP toko secara manual.", text_color="#a6adc8") if lbl_status.winfo_exists() else None)
                except Exception:
                    pass
            threading.Thread(target=_lookup_ip_rst, daemon=True).start()

        def set_status(teks, warna="#a6adc8", ratio=None):
            def _u():
                if lbl_status.winfo_exists():
                    lbl_status.configure(text=teks, text_color=warna)
                if ratio is not None and prog_rst.winfo_exists():
                    prog_rst.set(max(0.0, min(1.0, float(ratio))))
            self.after(0, _u)

        def mulai_restore():
            if state["busy"]:
                return
            ip_val = ent_ip.get().strip()
            file_raw = ent_file.get().strip()
            schema_val = cb_schema.get().strip() or "POS"
            port_val = cb_port.get().strip() or "3306"

            try:
                ipaddress.ip_address(ip_val)
            except Exception:
                self.tampilkan_popup_modern("IP Tidak Valid", "Masukkan IP Toko yang valid (contoh: 192.168.26.15).", "warning")
                return
            if not port_val.isdigit():
                self.tampilkan_popup_modern("Port Tidak Valid", "Port harus berupa angka (contoh: 3306).", "warning")
                return
            if not file_raw:
                self.tampilkan_popup_modern("File Backup Kosong", "Pilih file backup .sql terlebih dahulu.", "warning")
                return

            if os.path.isabs(file_raw) or ("\\" in file_raw) or ("/" in file_raw):
                in_path = file_raw
            else:
                in_path = os.path.join(default_dir, file_raw)
            if (not os.path.isfile(in_path)) and (not os.path.splitext(in_path)[1]) and os.path.isfile(in_path + ".sql"):
                in_path = in_path + ".sql"
            if not os.path.isfile(in_path):
                self.tampilkan_popup_modern("File Tidak Ditemukan", f"File backup tidak ditemukan:\n{in_path}", "error")
                return

            file_sz = os.path.getsize(in_path)
            if not messagebox.askyesno(
                "Konfirmasi Restore Table",
                f"Restore file:\n{os.path.basename(in_path)} ({self._format_ukuran_bytes(file_sz)})\n\nKe Server: {ip_val}:{port_val}\nSchema: {schema_val}\n\nLanjutkan proses restore?",
                parent=win
            ):
                return

            state["busy"] = True
            state["cancelled"] = False
            btn_proses.configure(state="disabled", text="⏳ Proses...")
            set_status(f"🔑 Menguji koneksi & password SQL ke {ip_val}:{port_val}...", self.COLOR_ACCENT, 0.0)

            def worker_restore():
                t0 = time.time()
                try:
                    ini_now = self._baca_sql_dari_setup_ini()
                    sql_user = ini_now["dbuser"]
                    passwords = ini_now["passwords"]
                    versions = ini_now.get("versions", [])
                    mysql_exe = self._cari_mysql_exe()

                    matched_pwd, pass_label, err_cek, _ = self._cari_password_sql_cocok(
                        ip_val, port_val, sql_user, schema_val, passwords, mysql_exe, versions=versions
                    )
                    if state["cancelled"]:
                        return
                    if matched_pwd is None:
                        if pass_label == "all_denied":
                            raise RuntimeError(f"Semua password SQL ({len(passwords)} di setup.ini) ditolak oleh {ip_val}.")
                        raise RuntimeError(err_cek or f"Gagal terhubung ke MySQL {ip_val}:{port_val}.")

                    cmd = [
                        mysql_exe,
                        "-h", ip_val,
                        "-P", str(port_val),
                        "-u", sql_user,
                        schema_val,
                    ]
                    env = os.environ.copy()
                    if matched_pwd:
                        env["MYSQL_PWD"] = matched_pwd
                    else:
                        env.pop("MYSQL_PWD", None)

                    no_win = getattr(subprocess, "CREATE_NO_WINDOW", 0)
                    proc = subprocess.Popen(
                        cmd,
                        stdin=subprocess.PIPE,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.PIPE,
                        env=env,
                        creationflags=no_win
                    )
                    state["proc"] = proc

                    sent_bytes = 0
                    last_ui = 0.0
                    nama_f = os.path.basename(in_path)
                    set_status(f"♻ Merestore {nama_f} → {ip_val}/{schema_val}...", self.COLOR_WARNING, 0.02)

                    try:
                        with open(in_path, "rb") as f_in:
                            while True:
                                chunk = f_in.read(65536)
                                if not chunk:
                                    break
                                if state["cancelled"]:
                                    proc.terminate()
                                    break
                                proc.stdin.write(chunk)
                                sent_bytes += len(chunk)
                                now_t = time.time()
                                if (now_t - last_ui) >= 0.15:
                                    last_ui = now_t
                                    pct = (sent_bytes / file_sz) if file_sz > 0 else 0.5
                                    set_status(
                                        f"♻ Merestore {nama_f}... {int(pct * 100)}% ({self._format_ukuran_bytes(sent_bytes)} / {self._format_ukuran_bytes(file_sz)})",
                                        self.COLOR_WARNING,
                                        min(0.96, pct)
                                    )
                    except BrokenPipeError:
                        pass
                    finally:
                        try:
                            if proc.stdin:
                                proc.stdin.close()
                        except Exception:
                            pass

                    _, err_bytes = proc.communicate()
                    rc = proc.returncode
                    state["proc"] = None

                    if state["cancelled"]:
                        return

                    err_msg = (err_bytes or b"").decode("utf-8", errors="ignore").strip()
                    if rc != 0:
                        raise RuntimeError(err_msg or f"mysql restore gagal dengan kode keluar {rc}.")

                    dur = time.time() - t0
                    def selesai_ok():
                        state["busy"] = False
                        if win.winfo_exists():
                            prog_rst.set(1.0)
                            btn_proses.configure(state="normal", text="▶ Proses")
                            lbl_status.configure(
                                text=f"✅ Restore selesai ({dur:.1f}s) → {ip_val}/{schema_val}",
                                text_color=self.COLOR_SUCCESS
                            )
                        self.tampilkan_toast_kecil(f"Restore {nama_f} ke {ip_val} selesai!", 2800, "success")
                    self.after(0, selesai_ok)

                except FileNotFoundError:
                    def err_notfound():
                        state["busy"] = False
                        if win.winfo_exists():
                            prog_rst.set(0)
                            btn_proses.configure(state="normal", text="▶ Proses")
                            lbl_status.configure(text="❌ mysql.exe tidak ditemukan di folder aplikasi / PATH.", text_color=self.COLOR_DANGER)
                        self.tampilkan_popup_modern("Restore Gagal", "File mysql.exe tidak ditemukan di folder aplikasi maupun PATH Windows.", "error")
                    self.after(0, err_notfound)
                except Exception as exc:
                    msg_e = str(exc)
                    def err_umum(m=msg_e):
                        state["busy"] = False
                        if win.winfo_exists():
                            prog_rst.set(0)
                            btn_proses.configure(state="normal", text="▶ Proses")
                            lbl_status.configure(text=f"❌ Gagal: {m[:90]}", text_color=self.COLOR_DANGER)
                        self.tampilkan_popup_modern("Restore Gagal", f"Gagal merestore file SQL:\n{m}", "error")
                    self.after(0, err_umum)

            threading.Thread(target=worker_restore, daemon=True).start()

        btn_proses.configure(command=mulai_restore)
        ent_file.focus_set() if ip_awal else ent_ip.focus_set()

