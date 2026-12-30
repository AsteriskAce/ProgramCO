import sys
import pymysql
import json
import os
from pymysql.constants import CLIENT
import tkinter as tk
from tkinter import ttk, messagebox
import customtkinter as ctk

# ==========================================
# KONFIGURASI DATABASE
# ==========================================
DBUSER = "root"
DBPASS = "tdUlgx7+RRlCOcjnu8GrjFNIqrl68DHEE=fOD5mdDlQ5"
DBPASSnew = "FYx/4y1rhCPe/wEL9Bov9O4QHpablCFzU=MT/IzZwqx5"
DBNAME = "pos"

SERVER_PUSAT = "192.168.26.26"
PUSAT_DBUSER = "root"
PUSAT_DBPASS = "o8hz+tWOpAX9euH9ZAZR6oobF9XYpAqGg=aiCtc1lS+l"
PUSAT_DBNAME = "ip"

MENU_FILE = "menus_config.json"

# ==========================================
# DIALOG HASIL QUERY (POPUP UNTUK SELECT)
# ==========================================
class QueryResultDialog(ctk.CTkToplevel):
    def __init__(self, master=None):
        super().__init__(master)
        self.title("Hasil Eksekusi Data")
        self.geometry("800x500")
        self.transient(master)  # Keep on top of main window
        
        # Setup Tabview
        self.tabview = ctk.CTkTabview(self)
        self.tabview.pack(fill="both", expand=True, padx=10, pady=10)
        
        self.btn_tutup = ctk.CTkButton(self, text="Tutup", command=self.destroy, fg_color="#f44336", hover_color="#d32f2f")
        self.btn_tutup.pack(pady=(0, 10))

        # Styling ttk.Treeview untuk Dark Mode
        style = ttk.Style(self)
        style.theme_use("default")
        style.configure("Treeview", 
                        background="#2b2b2b", 
                        foreground="white", 
                        rowheight=25, 
                        fieldbackground="#2b2b2b",
                        borderwidth=0)
        style.map('Treeview', background=[('selected', '#1f538d')])
        style.configure("Treeview.Heading", 
                        background="#1f538d", 
                        foreground="white", 
                        relief="flat")
        style.map("Treeview.Heading", background=[('active', '#14375e')])

    def add_result_tab(self, data, title):
        self.tabview.add(title)
        tab_frame = self.tabview.tab(title)
        
        if not data:
            lbl = ctk.CTkLabel(tab_frame, text="Tidak ada data.")
            lbl.pack(pady=20)
            return

        headers = list(data[0].keys())
        
        # Setup Treeview & Scrollbars
        tree_frame = ctk.CTkFrame(tab_frame, fg_color="transparent")
        tree_frame.pack(fill="both", expand=True)
        
        tree = ttk.Treeview(tree_frame, columns=headers, show="headings")
        vsb = ttk.Scrollbar(tree_frame, orient="vertical", command=tree.yview)
        hsb = ttk.Scrollbar(tree_frame, orient="horizontal", command=tree.xview)
        tree.configure(yscrollcommand=vsb.set, xscrollcommand=hsb.set)
        
        tree.grid(column=0, row=0, sticky='nsew')
        vsb.grid(column=1, row=0, sticky='ns')
        hsb.grid(column=0, row=1, sticky='ew')
        
        tree_frame.grid_columnconfigure(0, weight=1)
        tree_frame.grid_rowconfigure(0, weight=1)
        
        for col in headers:
            tree.heading(col, text=col)
            tree.column(col, width=100, anchor="w")
            
        for row_data in data:
            values = [str(row_data[col]) for col in headers]
            tree.insert("", "end", values=values)

# ==========================================
# DIALOG TAMBAH DATA IP
# ==========================================
class AddIpDialog(ctk.CTkToplevel):
    def __init__(self, master=None):
        super().__init__(master)
        self.title("Tambah Data IP Toko")
        self.geometry("400x450")
        self.transient(master)
        self.grab_set()

        form_frame = ctk.CTkFrame(self, fg_color="transparent")
        form_frame.pack(fill="both", expand=True, padx=20, pady=20)

        def add_row(label_text, widget):
            row = ctk.CTkFrame(form_frame, fg_color="transparent")
            row.pack(fill="x", pady=5)
            lbl = ctk.CTkLabel(row, text=label_text, width=100, anchor="w", font=("Arial", 12, "bold"))
            lbl.pack(side="left")
            widget.pack(side="left", fill="x", expand=True)

        self.input_kdcab = ctk.CTkEntry(form_frame)
        self.input_toko = ctk.CTkEntry(form_frame) # Max length handled logically
        self.input_nama = ctk.CTkEntry(form_frame)
        self.input_station = ctk.CTkEntry(form_frame)
        self.input_ip = ctk.CTkEntry(form_frame)
        self.input_koneksi = ctk.CTkEntry(form_frame)
        
        self.combo_induk = ctk.CTkComboBox(form_frame, values=["1", "0"])

        add_row("KDCAB:", self.input_kdcab)
        add_row("KODE TOKO:", self.input_toko)
        add_row("NAMA TOKO:", self.input_nama)
        add_row("STATION:", self.input_station)
        add_row("IP ADDRESS:", self.input_ip)
        add_row("KONEKSI:", self.input_koneksi)
        add_row("IS INDUK:", self.combo_induk)

        self.btn_simpan = ctk.CTkButton(self, text="SIMPAN DATA", fg_color="#4CAF50", hover_color="#45a049", command=self.simpan_ip)
        self.btn_simpan.pack(pady=15)

    def simpan_ip(self):
        val_kdcab = self.input_kdcab.get().strip().upper()
        val_toko = self.input_toko.get().strip().upper()[:4]
        val_nama = self.input_nama.get().strip()
        val_station = self.input_station.get().strip()
        val_ip = self.input_ip.get().strip()
        val_koneksi = self.input_koneksi.get().strip().upper()
        val_induk = self.combo_induk.get()

        if not val_toko or not val_ip:
            messagebox.showwarning("Peringatan", "KODE TOKO dan IP ADDRESS wajib diisi!", parent=self)
            return

        try:
            conn_pusat = pymysql.connect(
                host=SERVER_PUSAT, user=PUSAT_DBUSER, password=PUSAT_DBPASS, 
                database=PUSAT_DBNAME, charset='latin1'
            )
            with conn_pusat.cursor() as cursor:
                cursor.execute("SELECT ip FROM ipreg WHERE toko=%s LIMIT 1", (val_toko,))
                if cursor.fetchone():
                    messagebox.showerror("Error", f"Toko {val_toko} sudah terdaftar di database server!", parent=self)
                    conn_pusat.close()
                    return
                
                cursor.execute("SELECT MAX(id) FROM ipreg")
                max_id_result = cursor.fetchone()
                max_id = max_id_result[0] if max_id_result[0] is not None else 0
                new_id = max_id + 1
                
                query_insert = """
                    INSERT INTO ipreg (id, KDCAB, TOKO, NAMA, STATION, IP, KONEKSI, IS_INDUK) 
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s)
                """
                cursor.execute(query_insert, (new_id, val_kdcab, val_toko, val_nama, val_station, val_ip, val_koneksi, val_induk))
                conn_pusat.commit()
                
            conn_pusat.close()
            messagebox.showinfo("Sukses", f"Data Toko {val_toko} berhasil ditambahkan!", parent=self)
            self.destroy()
            
        except pymysql.Error as err:
            messagebox.showerror("Database Error", f"Terjadi kesalahan:\n{str(err)}", parent=self)

# ==========================================
# DIALOG TAMBAH / EDIT MENU
# ==========================================
class AddMenuDialog(ctk.CTkToplevel):
    def __init__(self, master=None, edit_nama="", edit_syntax="", callback=None):
        super().__init__(master)
        judul = "Edit Menu Eksekusi" if edit_nama else "Tambah Menu Eksekusi"
        self.title(judul)
        self.geometry("500x400")
        self.transient(master)
        self.grab_set()
        self.callback = callback

        self.lbl_nama = ctk.CTkLabel(self, text="Nama Tombol:", font=("Arial", 12, "bold"))
        self.lbl_nama.pack(anchor="w", padx=20, pady=(20, 0))
        self.input_nama = ctk.CTkEntry(self, placeholder_text="Contoh: Cek Prod/Ptag")
        self.input_nama.pack(fill="x", padx=20, pady=5)
        self.input_nama.insert(0, edit_nama)
        
        self.lbl_syntax = ctk.CTkLabel(self, text="Syntax MySQL:", font=("Arial", 12, "bold"))
        self.lbl_syntax.pack(anchor="w", padx=20, pady=(10, 0))
        self.input_syntax = ctk.CTkTextbox(self, height=150)
        self.input_syntax.pack(fill="x", padx=20, pady=5)
        self.input_syntax.insert("0.0", edit_syntax)
        
        btn_frame = ctk.CTkFrame(self, fg_color="transparent")
        btn_frame.pack(fill="x", padx=20, pady=20)
        
        self.btn_simpan = ctk.CTkButton(btn_frame, text="Simpan", command=self.on_simpan)
        self.btn_simpan.pack(side="left", expand=True, padx=5)
        
        self.btn_batal = ctk.CTkButton(btn_frame, text="Batal", fg_color="gray", hover_color="darkgray", command=self.destroy)
        self.btn_batal.pack(side="left", expand=True, padx=5)

    def on_simpan(self):
        nama = self.input_nama.get().strip()
        syntax = self.input_syntax.get("0.0", "end").strip()
        if self.callback:
            self.callback(nama, syntax)
        self.destroy()


# ==========================================
# MAIN FRAME (Disematkan ke App.py utama)
# ==========================================
class DatabaseUtilityFrame(ctk.CTkFrame):
    def __init__(self, master, **kwargs):
        super().__init__(master, **kwargs)
        
        self.target_ip = None
        self.init_ui()
        self.load_saved_menus()

    def init_ui(self):
        # --- 1. PENCARIAN TOKO ---
        search_frame = ctk.CTkFrame(self)
        search_frame.pack(fill="x", padx=10, pady=(10, 5))
        
        ctk.CTkLabel(search_frame, text="Cari Toko:", font=("Arial", 12, "bold")).pack(side="left", padx=10, pady=10)
        
        self.input_kode_toko = ctk.CTkEntry(search_frame, placeholder_text="4 Digit (Enter)", width=120)
        self.input_kode_toko.pack(side="left", padx=5)
        self.input_kode_toko.bind("<Return>", lambda e: self.fetch_toko_data())
        
        self.btn_cari = ctk.CTkButton(search_frame, text="Cari", width=60, command=self.fetch_toko_data)
        self.btn_cari.pack(side="left", padx=5)
        
        self.btn_tambah_ip = ctk.CTkButton(search_frame, text="+ IP", width=60, fg_color="#1f538d", hover_color="#14375e", command=self.buka_jendela_tambah_ip)
        self.btn_tambah_ip.pack(side="right", padx=10)

        # --- 2. DETAIL TOKO (VERTIKAL) ---
        detail_frame = ctk.CTkFrame(self)
        detail_frame.pack(fill="x", padx=10, pady=5)
        
        def create_info_row(parent, label_text):
            row = ctk.CTkFrame(parent, fg_color="transparent")
            row.pack(fill="x", padx=10, pady=2)
            ctk.CTkLabel(row, text=label_text, width=70, anchor="w", font=("Arial", 11, "bold")).pack(side="left")
            entry = ctk.CTkEntry(row, state="disabled", height=24)
            entry.pack(side="left", fill="x", expand=True)
            return entry

        self.res_toko = create_info_row(detail_frame, "Toko:")
        self.res_nama = create_info_row(detail_frame, "Nama:")
        self.res_ip = create_info_row(detail_frame, "IP:")
        self.res_koneksi = create_info_row(detail_frame, "Koneksi:")
        self.res_dbl = create_info_row(detail_frame, "DBL:")

        # --- 3. MENU DINAMIS (MEMANJANG KE BAWAH) ---
        menu_group = ctk.CTkFrame(self)
        menu_group.pack(fill="both", expand=True, padx=10, pady=5)
        
        menu_header = ctk.CTkFrame(menu_group, fg_color="transparent")
        menu_header.pack(fill="x", padx=5, pady=5)
        
        ctk.CTkLabel(menu_header, text="Menu Eksekusi", font=("Arial", 12, "bold")).pack(side="left", padx=5)
        
        self.btn_tambah_menu = ctk.CTkButton(menu_header, text="+ Tambah", width=80, fg_color="#4CAF50", hover_color="#45a049", command=self.add_new_menu)
        self.btn_tambah_menu.pack(side="right", padx=5)
        
        # Scrollable Frame untuk daftar tombol (Vertikal)
        self.scroll_menus = ctk.CTkScrollableFrame(menu_group)
        self.scroll_menus.pack(fill="both", expand=True, padx=5, pady=(0, 5))

        # --- 4. LOG AKTIVITAS ---
        log_frame = ctk.CTkFrame(self)
        log_frame.pack(fill="x", padx=10, pady=(5, 10))
        
        ctk.CTkLabel(log_frame, text="Log Aktivitas", font=("Arial", 11, "bold")).pack(anchor="w", padx=5, pady=(5,0))
        self.log_area = ctk.CTkTextbox(log_frame, height=120, font=("Consolas", 11))
        self.log_area.pack(fill="x", padx=5, pady=5)
        self.log_area.configure(state="disabled")

    # ==========================================
    # CORE FUNCTIONS
    # ==========================================
    def buka_jendela_tambah_ip(self):
        AddIpDialog(self)

    def set_entry_text(self, entry_widget, text):
        entry_widget.configure(state="normal")
        entry_widget.delete(0, "end")
        entry_widget.insert(0, str(text))
        entry_widget.configure(state="disabled")

    def fetch_toko_data(self):
        kode = self.input_kode_toko.get().strip()[:4]
        if len(kode) != 4:
            self.write_log("⚠️ Error: Kode toko harus 4 digit.")
            return

        self.write_log(f"Mencari data toko {kode}...")
        try:
            conn = pymysql.connect(host=SERVER_PUSAT, user=PUSAT_DBUSER, password=PUSAT_DBPASS, 
                                   database=PUSAT_DBNAME, charset='latin1', cursorclass=pymysql.cursors.DictCursor)
            with conn.cursor() as cursor:
                cursor.execute("SELECT toko, kdcab, nama, ip, koneksi FROM ipreg WHERE toko=%s AND is_induk=1", (kode,))
                result = cursor.fetchone()
                if result:
                    self.set_entry_text(self.res_toko, f"{result['toko']} - {result['kdcab']}")
                    self.set_entry_text(self.res_nama, result['nama'])
                    self.set_entry_text(self.res_ip, result['ip'])
                    self.set_entry_text(self.res_koneksi, result.get('koneksi', ''))
                    
                    self.target_ip = str(result['ip'])
                    self.write_log(f"✅ Ditemukan. IP Target: {self.target_ip}")
                    
                    self.fetch_dbl_data(self.target_ip)
                else:
                    self.clear_result_fields()
                    self.target_ip = None
                    self.write_log(f"❌ Tidak ditemukan / is_induk != 1.")
            conn.close()
        except Exception as e:
            self.target_ip = None
            self.write_log(f"🚨 Gagal: {str(e)}")

    def fetch_dbl_data(self, target_ip):
        try:
            try:
                conn_dbl = pymysql.connect(
                    host=target_ip, user=DBUSER, password=DBPASS,
                    database='dbl', charset='latin1', cursorclass=pymysql.cursors.DictCursor,
                    connect_timeout=3
                )
            except pymysql.MySQLError:
                self.write_log("Mencoba mengambil data DBL dengan DBPASSnew...")
                conn_dbl = pymysql.connect(
                    host=target_ip, user=DBUSER, password=DBPASSnew,
                    database='dbl', charset='latin1', cursorclass=pymysql.cursors.DictCursor,
                    connect_timeout=3
                )
            
            with conn_dbl.cursor() as cursor_dbl:
                cursor_dbl.execute("SELECT `desc` FROM dbl.const WHERE rkey='TG1'")
                dbl_result = cursor_dbl.fetchone()
                if dbl_result:
                    self.set_entry_text(self.res_dbl, dbl_result['desc'])
                else:
                    self.set_entry_text(self.res_dbl, "Tidak Ditemukan")
            conn_dbl.close()
        except Exception as e:
            self.set_entry_text(self.res_dbl, "Offline / Error")
            self.write_log(f"⚠️ Gagal mengambil DBL: {str(e)}")

    def clear_result_fields(self):
        for widget in [self.res_toko, self.res_nama, self.res_ip, self.res_koneksi, self.res_dbl]:
            self.set_entry_text(widget, "")

    # ==========================================
    # MENU MANAGEMENT
    # ==========================================
    def load_saved_menus(self):
        for widget in self.scroll_menus.winfo_children():
            widget.destroy()
            
        if os.path.exists(MENU_FILE):
            try:
                with open(MENU_FILE, 'r') as file:
                    menus = json.load(file)
                    for menu in menus:
                        self.create_dynamic_button(menu['nama'], menu['syntax'])
            except Exception as e:
                self.write_log(f"⚠️ Gagal memuat file menu: {e}")

    def _write_menu_json(self, data):
        try:
            with open(MENU_FILE, 'w') as file: json.dump(data, file, indent=4)
        except Exception as e: 
            self.write_log(f"⚠️ Gagal operasi JSON: {e}")

    def save_menu_to_file(self, nama, syntax):
        menus = []
        if os.path.exists(MENU_FILE):
            try:
                with open(MENU_FILE, 'r') as file: menus = json.load(file)
            except: pass
        menus.append({"nama": nama, "syntax": syntax})
        self._write_menu_json(menus)

    def update_menu_in_file(self, old_nama, new_nama, new_syntax):
        if os.path.exists(MENU_FILE):
            try:
                with open(MENU_FILE, 'r') as file: menus = json.load(file)
                for m in menus:
                    if m['nama'] == old_nama:
                        m['nama'] = new_nama
                        m['syntax'] = new_syntax
                        break
                self._write_menu_json(menus)
            except Exception as e: 
                self.write_log(f"⚠️ Gagal update menu: {e}")

    def remove_menu_from_file(self, nama):
        if os.path.exists(MENU_FILE):
            try:
                with open(MENU_FILE, 'r') as file: menus = json.load(file)
                menus = [m for m in menus if m['nama'] != nama]
                self._write_menu_json(menus)
            except Exception as e: 
                self.write_log(f"⚠️ Gagal menghapus menu: {e}")

    def add_new_menu(self):
        def on_save(nama, syntax):
            if nama and syntax:
                self.save_menu_to_file(nama, syntax)
                self.load_saved_menus()
                self.write_log(f"⚙️ Menu '{nama}' ditambahkan.")
            else:
                messagebox.showwarning("Peringatan", "Data tidak boleh kosong!")
        
        AddMenuDialog(self, callback=on_save)

    def edit_menu_action(self, old_nama, old_syntax):
        def on_save(new_nama, new_syntax):
            if new_nama and new_syntax:
                self.update_menu_in_file(old_nama, new_nama, new_syntax)
                self.load_saved_menus()
                self.write_log(f"⚙️ Menu '{new_nama}' berhasil diperbarui.")
            else:
                messagebox.showwarning("Peringatan", "Data tidak boleh kosong!")
                
        AddMenuDialog(self, edit_nama=old_nama, edit_syntax=old_syntax, callback=on_save)

    def delete_menu_action(self, nama):
        konfirmasi = messagebox.askyesno('Hapus', f"Hapus menu '{nama}'?")
        if konfirmasi:
            self.remove_menu_from_file(nama)
            self.load_saved_menus()
            self.write_log(f"🗑️ Menu '{nama}' dihapus.")

    def create_dynamic_button(self, nama, syntax):
        # Frame container memanjang ke bawah (fill='x')
        container = ctk.CTkFrame(self.scroll_menus, fg_color="transparent")
        container.pack(fill="x", pady=2)
        
        btn_exec = ctk.CTkButton(container, text=nama, command=lambda n=nama, s=syntax: self.execute_local_syntax(n, s))
        btn_exec.pack(side="left", fill="x", expand=True, padx=(0, 2))
        
        btn_edit = ctk.CTkButton(container, text="✎", width=30, fg_color="#FFC107", text_color="black", hover_color="#ffa000",
                                 command=lambda n=nama, s=syntax: self.edit_menu_action(n, s))
        btn_edit.pack(side="left", padx=2)
        
        btn_del = ctk.CTkButton(container, text="X", width=30, fg_color="#f44336", hover_color="#d32f2f",
                                command=lambda n=nama: self.delete_menu_action(n))
        btn_del.pack(side="left", padx=(2, 0))

    # ==========================================
    # EXECUTION
    # ==========================================
    def execute_local_syntax(self, nama_menu, syntax):
        if not self.target_ip:
            self.write_log(f"⚠️ Gagal: Masukkan kode toko terlebih dahulu!")
            return

        modifying_keywords = ["UPDATE", "DELETE", "TRUNCATE", "DROP", "ALTER", "INSERT"]
        syntax_upper = syntax.upper()
        if any(keyword in syntax_upper for keyword in modifying_keywords):
            reply = messagebox.askyesno('Konfirmasi', f"Syntax '{nama_menu}' akan mengubah/menghapus data.\nLanjutkan?")
            if not reply:
                self.write_log(f"🛑 Eksekusi '{nama_menu}' dibatalkan.")
                return

        self.write_log(f"Menjalankan '{nama_menu}' di {self.target_ip}...")

        try:
            try:
                conn = pymysql.connect(
                    host=self.target_ip, user=DBUSER, password=DBPASS,
                    database=DBNAME, charset='latin1', cursorclass=pymysql.cursors.DictCursor,
                    client_flag=CLIENT.MULTI_STATEMENTS
                )
            except pymysql.MySQLError:
                self.write_log(f"Mencoba menyambung dengan DBPASSnew...")
                conn = pymysql.connect(
                    host=self.target_ip, user=DBUSER, password=DBPASSnew,
                    database=DBNAME, charset='latin1', cursorclass=pymysql.cursors.DictCursor,
                    client_flag=CLIENT.MULTI_STATEMENTS
                )
            
            with conn.cursor() as cursor:
                cursor.execute(syntax)
                result_count = 0
                dialog_hasil = None
                
                while True:
                    result = cursor.fetchall()
                    if result:
                        result_count += 1
                        if dialog_hasil is None:
                            dialog_hasil = QueryResultDialog(self)
                        dialog_hasil.add_result_tab(result, f"Result {result_count}")
                    
                    if not cursor.nextset():
                        break
                        
                conn.commit() 
                
                if result_count > 0:
                    self.write_log(f"✅ {result_count} hasil query diambil. Menampilkan popup...\n" + "-"*40)
                    # Tidak memblokir thread agar UI tidak freeze jika query berat, biarkan window pop-up mandiri
                else:
                    self.write_log(f"✅ Eksekusi selesai (Sukses).\n" + "-"*40)
                    
            conn.close()
            
        except Exception as e:
            self.write_log(f"🚨 ERROR saat menjalankan '{nama_menu}':\n{str(e)}\n" + "-"*40)

    def write_log(self, message):
        self.log_area.configure(state="normal")
        self.log_area.insert("end", message + "\n")
        self.log_area.see("end")
        self.log_area.configure(state="disabled")
# ==========================================
# FUNGSI PEMANGGIL UNTUK APP UTAMA
# ==========================================
def tampilkan_ui(parent_frame):
    # Bersihkan frame parent jika sebelumnya ada isinya (opsional tapi disarankan)
    for widget in parent_frame.winfo_children():
        widget.destroy()
        
    # Instansiasi class DatabaseUtilityFrame dan tempelkan ke parent_frame
    app_ui = DatabaseUtilityFrame(parent_frame, fg_color="transparent")
    app_ui.pack(fill="both", expand=True)
    
    return app_ui