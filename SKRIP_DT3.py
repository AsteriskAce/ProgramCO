import customtkinter as ctk
import tkinter as tk
from tkinter import messagebox
from tkcalendar import DateEntry
import pymysql
import threading

# ================= KONFIGURASI DATABASE =================
SERVER_PUSAT = "192.168.26.26"
PUSAT_DBUSER = "root"
PUSAT_DBPASS = "o8hz+tWOpAX9euH9ZAZR6oobF9XYpAqGg=aiCtc1lS+l"
PUSAT_DBNAME = "ip"

DBUSER = "root"
DBPASS = "tdUlgx7+RRlCOcjnu8GrjFNIqrl68DHEE=fOD5mdDlQ5"
DBPASSnew = "FYx/4y1rhCPe/wEL9Bov9O4QHpablCFzU=MT/IzZwqx5"
DBNAME = "pos"
# =========================================================

# --- LOGIKA MURNI ---
def get_month_char(month_int):
    if 1 <= month_int <= 9: return str(month_int)
    elif month_int == 10: return 'A'
    elif month_int == 11: return 'B'
    elif month_int == 12: return 'C'
    return ''

def generate_filename(date_obj, kode_toko):
    tahun = str(date_obj.year)[-1]                 
    bulan = get_month_char(date_obj.month)         
    tanggal = f"{date_obj.day:02d}"                
    char_toko = kode_toko[0]                       
    ext_toko = kode_toko[1:]                       
    return f"DT3{tahun}{bulan}{tanggal}{char_toko}.{ext_toko}"


# ====================================================================
# FUNGSI PELUNCUR UTAMA
# ====================================================================
def tampilkan_ui(parent):
    tampilkan_ui_generator(parent)

def tampilkan_ui_generator(parent):
    # Menggunakan CTkFrame karena dirender di dalam laci kanan app.py
    top = ctk.CTkFrame(parent, fg_color="transparent")
    top.pack(fill="both", expand=True)

    # ================= LOGIKA PROGRAM (Wajib di atas UI) =================
    def fetch_kode_dc(kode_toko, status_label):
        kode_dc = ""
        try:
            status_label.configure(text="Status: Cek IP di server pusat...", text_color="#8be9fd")
            conn_pusat = pymysql.connect(
                host=SERVER_PUSAT, user=PUSAT_DBUSER, password=PUSAT_DBPASS, 
                database=PUSAT_DBNAME, charset='latin1', connect_timeout=5
            )
            cursor = conn_pusat.cursor()
            cursor.execute("SELECT ip FROM ipreg WHERE TOKO=%s AND is_induk='1' LIMIT 1", (kode_toko,))
            res = cursor.fetchone()
            conn_pusat.close()

            if not res:
                messagebox.showerror("Error", f"Toko {kode_toko} tidak ditemukan / bukan induk.")
                status_label.configure(text="Status: Gagal.", text_color="#ff5555")
                return None
            
            toko_ip = res[0]
            status_label.configure(text=f"Status: Konek ke Toko ({toko_ip})...", text_color="#8be9fd")
            
            try:
                conn_toko = pymysql.connect(host=toko_ip, user=DBUSER, password=DBPASS, database=DBNAME, charset='latin1', connect_timeout=5)
            except:
                conn_toko = pymysql.connect(host=toko_ip, user=DBUSER, password=DBPASSnew, database=DBNAME, charset='latin1', connect_timeout=5)
                
            cursor_toko = conn_toko.cursor()
            cursor_toko.execute("SELECT kode_dc FROM dcmast WHERE type_dc='DCI' LIMIT 1")
            res_dc = cursor_toko.fetchone()
            conn_toko.close()

            if not res_dc:
                messagebox.showerror("Error", "kode_dc (type_dc='DCI') tidak ditemukan di toko.")
                status_label.configure(text="Status: Gagal.", text_color="#ff5555")
                return None
                
            status_label.configure(text="Status: Berhasil mendapatkan Data!", text_color="#50fa7b")
            return res_dc[0]

        except Exception as e:
            messagebox.showerror("Database Error", str(e))
            status_label.configure(text="Status: Gagal (Error DB).", text_color="#ff5555")
            return None

    def tampilkan_hasil(script):
        text_result.configure(state="normal")
        text_result.delete("1.0", tk.END)
        text_result.insert(tk.END, script)
        text_result.configure(state="disabled")

    def process_generation():
        kode_toko = entry_toko.get().strip().upper()
        if len(kode_toko) != 4:
            messagebox.showwarning("Peringatan", "Kode toko harus 4 karakter! (contoh: DRZ1)")
            return
            
        date_obj = cal.get_date()
        jenis = var_jenis.get()
        filename = generate_filename(date_obj, kode_toko)
        
        if jenis == "PROMO":
            script_result = (
                "d:\ncd\\\n"
                f'd:\\backoff\\wget.exe ftp://172.20.14.26/"{filename}" --ftp-user=dt3opr --ftp-password=dt3opr\n'
                "copy d:\\dt*.* d:\\idm\\\n"
                f"dir d:\\idm\\{filename}"
            )
            tampilkan_hasil(script_result)
            
        elif jenis == "TEMP":
            btn_generate.configure(state="disabled")
            def run_db_fetch():
                kode_dc = fetch_kode_dc(kode_toko, lbl_status)
                if kode_dc:
                    script_result = (
                        "d:\ncd\\idm\nDEL DT3*.*\n"
                        f'd:\\backoff\\wget.exe ftp://172.20.14.26/{kode_dc}/"{filename}" --ftp-user=dt3temp --ftp-password=dt3temp123\n'
                        f"dir d:\\idm\\{filename}"
                    )
                    top.after(0, tampilkan_hasil, script_result)
                top.after(0, lambda: btn_generate.configure(state="normal"))
            threading.Thread(target=run_db_fetch, daemon=True).start()

    def copy_to_clipboard():
        script = text_result.get("1.0", tk.END).strip()
        if script:
            top.clipboard_clear()
            top.clipboard_append(script)
            messagebox.showinfo("Sukses", "Script berhasil di-copy ke clipboard!")

    # Fungsi gaib untuk mencari app.py dan menyuruhnya menutup laci
    def tutup_panel():
        if hasattr(parent.winfo_toplevel(), "toggle_panel_kanan"):
            parent.winfo_toplevel().toggle_panel_kanan(buka=False)
            parent.winfo_toplevel().current_modul = None


    # ================= DESAIN UI (Wajib di bawah Logika) =================
    
    # --- HEADER DENGAN TOMBOL TUTUP ---
    header_frame = ctk.CTkFrame(top, fg_color="#313244", corner_radius=8)
    header_frame.pack(fill="x", padx=10, pady=(10, 0))
    
    ctk.CTkLabel(header_frame, text="💻 GENERATOR SCRIPT DT3", font=ctk.CTkFont(weight="bold", size=14), text_color="#8be9fd").pack(side="left", padx=15, pady=8)
    
    btn_close = ctk.CTkButton(header_frame, text="✖", width=30, height=30, fg_color="#ff5555", hover_color="#ff79c6", text_color="white", font=ctk.CTkFont(weight="bold", size=14), command=tutup_panel)
    btn_close.pack(side="right", padx=5, pady=5)

    # --- INPUT FORM ---
    frame_input = ctk.CTkFrame(top, fg_color="transparent")
    frame_input.pack(fill="x", padx=10, pady=5)

    ctk.CTkLabel(frame_input, text="Jenis Script:", font=ctk.CTkFont(weight="bold", size=12)).grid(row=0, column=0, sticky="w", pady=2)
    var_jenis = tk.StringVar(value="PROMO")
    ctk.CTkRadioButton(frame_input, text="PROMO CABANG", variable=var_jenis, value="PROMO").grid(row=0, column=1, sticky="w", padx=5)
    ctk.CTkRadioButton(frame_input, text="DT3 TEMP", variable=var_jenis, value="TEMP").grid(row=1, column=1, sticky="w", padx=5, pady=(2, 5))

    ctk.CTkLabel(frame_input, text="Pilih Tanggal:", font=ctk.CTkFont(weight="bold", size=12)).grid(row=2, column=0, sticky="w", pady=2)
    cal = DateEntry(frame_input, width=15, background='#313244', foreground='white', borderwidth=2, date_pattern='dd/mm/yyyy')
    cal.grid(row=2, column=1, sticky="w", padx=5, pady=2)

    ctk.CTkLabel(frame_input, text="Kode Toko:", font=ctk.CTkFont(weight="bold", size=12)).grid(row=3, column=0, sticky="w", pady=2)
    entry_toko = ctk.CTkEntry(frame_input, width=100, height=25, placeholder_text="T5JM")
    entry_toko.grid(row=3, column=1, sticky="w", padx=5, pady=2)

    lbl_status = ctk.CTkLabel(frame_input, text="Status: Ready.", text_color="gray", font=ctk.CTkFont(slant="italic", size=11))
    lbl_status.grid(row=4, column=1, sticky="w", padx=5, pady=(0,5))

    btn_generate = ctk.CTkButton(frame_input, text="⚡ GENERATE", height=32, font=ctk.CTkFont(weight="bold", size=12), fg_color="#50fa7b", text_color="black", hover_color="#40c863", command=process_generation)
    btn_generate.grid(row=5, column=0, columnspan=2, pady=5, sticky="we")

    # --- HASIL TEXTBOX & COPY ---
    frame_result = ctk.CTkFrame(top, fg_color="transparent")
    frame_result.pack(fill="both", expand=True, padx=10, pady=(0, 10))

    ctk.CTkLabel(frame_result, text="Hasil Script:", font=ctk.CTkFont(weight="bold", size=12)).pack(anchor="w")
    text_result = ctk.CTkTextbox(frame_result, height=100, font=ctk.CTkFont(family="Courier", size=12))
    text_result.pack(fill="both", expand=True, pady=2)
    text_result.configure(state="disabled")

    btn_copy = ctk.CTkButton(frame_result, text="📋 COPY SCRIPT", height=35, font=ctk.CTkFont(weight="bold", size=13), fg_color="#8be9fd", text_color="black", hover_color="#6ad4e5", command=copy_to_clipboard)
    btn_copy.pack(pady=(5,0))