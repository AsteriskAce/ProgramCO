import customtkinter as ctk
import tkinter as tk
from tkinter import ttk, messagebox, simpledialog
import pymysql
import datetime

# ================= KONFIGURASI DATABASE =================
DBUSER = "root"
DBPASS = "tdUlgx7+RRlCOcjnu8GrjFNIqrl68DHEE=fOD5mdDlQ5"
DBPASSnew = "FYx/4y1rhCPe/wEL9Bov9O4QHpablCFzU=MT/IzZwqx5"
DBNAME = "pos"

SERVER_PUSAT = "192.168.26.26"
PUSAT_DBUSER = "root"
PUSAT_DBPASS = "o8hz+tWOpAX9euH9ZAZR6oobF9XYpAqGg=aiCtc1lS+l"
PUSAT_DBNAME = "ip"

store_cache = {} # Cache IP Toko

# ================= LOGIKA MURNI =================
def caesar_encrypt_all_numeric(plain_text: str) -> str:
    try:
        dt = datetime.datetime.now()
        text_ref = "4702583691"
        text2 = ""
        num = dt.month + dt.day
        if num % 10 == 0: num = 5
            
        for char in plain_text:
            if char not in text_ref: continue 
            num3 = text_ref.index(char)
            num4 = num % len(text_ref)
            if num3 + num4 > len(text_ref) - 1:
                index = num4 - (len(text_ref) - 1 - num3) - 1
            else:
                index = num3 + num4
            text2 += text_ref[index]
            
        text3 = text2 + str(num).zfill(2)
        num5 = 0
        for j, char in enumerate(text3):
            num5 += (j + 1) * int(char)
            
        text4 = str(num5 % 13) if len(text3) == 10 else str(num5 % 23)
        if float(text4) == 0.0: text4 = "9"
            
        return text4.zfill(2) + text2 + str(dt.day).zfill(2)
    except Exception:
        return "ERROR_GENERATE"

def get_ip_toko(kode_toko):
    if kode_toko in store_cache: return store_cache[kode_toko]
    try:
        conn = pymysql.connect(host=SERVER_PUSAT, user=PUSAT_DBUSER, password=PUSAT_DBPASS, database=PUSAT_DBNAME, charset='latin1', connect_timeout=5)
        cursor = conn.cursor()
        cursor.execute("SELECT ip, nama FROM ipreg WHERE toko=%s AND is_induk=1 LIMIT 1", (kode_toko,))
        result = cursor.fetchone()
        conn.close()
        if result: store_cache[kode_toko] = result
        return result
    except pymysql.Error as e:
        messagebox.showerror("Error", f"Gagal koneksi Server Pusat:\n{e}")
        return None

# ====================================================================
# FUNGSI PELUNCUR UTAMA
# ====================================================================
def tampilkan_ui(parent):
    top = ctk.CTkFrame(parent, fg_color="transparent")
    top.pack(fill="both", expand=True)

    # --- FUNGSI-FUNGSI LOGIKA APP ---
    def tutup_panel():
        if hasattr(parent.winfo_toplevel(), "toggle_panel_kanan"):
            parent.winfo_toplevel().toggle_panel_kanan(buka=False)
            parent.winfo_toplevel().current_modul = None

    def proses_cek():
        # Bersihkan tabel
        for item in tree.get_children(): tree.delete(item)
        
        kdtk = entry_toko.get().strip().upper()
        jenis_input = combo_jenis.get()
        nodok_input = entry_dok.get().strip()
        tgl_input = entry_tgl.get().strip()
        limit_target = int(combo_limit.get())
        fetch_limit = limit_target * 3 

        if not kdtk:
            messagebox.showwarning("Peringatan", "Kode Toko harus diisi!")
            return

        toko_data = get_ip_toko(kdtk)
        if not toko_data:
            messagebox.showerror("Error", f"IP Toko '{kdtk}' tidak ditemukan/bukan induk.")
            return
        
        ip_induk, nama_toko = toko_data
        
        try:
            try:
                conn = pymysql.connect(host=ip_induk, user=DBUSER, password=DBPASS, database=DBNAME, charset='latin1', connect_timeout=5)
            except pymysql.MySQLError:
                conn = pymysql.connect(host=ip_induk, user=DBUSER, password=DBPASSnew, database=DBNAME, charset='latin1', connect_timeout=5)
            
            cursor = conn.cursor()
            list_dokumen = []
            seen_docnos = set()

            if nodok_input:
                cursor.execute("SELECT docno, pictgl, jenis, KIRIM, item FROM dc_npbtoko_log WHERE docno=%s ORDER BY addtime DESC LIMIT 1", (nodok_input,))
                rows = cursor.fetchall()
                if not rows: list_dokumen.append((nodok_input, "-", jenis_input, "-", 0))
                else:
                    for r in rows:
                        list_dokumen.append((r[0], str(r[1]) or "-", str(r[2]).upper() or jenis_input, str(r[3]) or "-", int(r[4]) if r[4] else 0))
            else:
                query = f"SELECT docno, pictgl, jenis, KIRIM, item FROM dc_npbtoko_log {'WHERE pictgl LIKE %s' if tgl_input else ''} ORDER BY addtime DESC LIMIT {fetch_limit}"
                args = (f"{tgl_input}%",) if tgl_input else ()
                cursor.execute(query, args)
                rows = cursor.fetchall()
                
                if not rows:
                    messagebox.showinfo("Info", "Tidak ada data ditemukan.")
                    conn.close()
                    return
                    
                for r in rows:
                    if r[0] in seen_docnos: continue
                    seen_docnos.add(r[0])
                    list_dokumen.append((r[0], str(r[1]) or "-", str(r[2]).upper() or jenis_input, str(r[3]) or "-", int(r[4]) if r[4] else 0))
                    if len(list_dokumen) == limit_target: break

            for nodok, pictgl, jenis_dok, kirim_val, item_log in list_dokumen:
                cursor.execute("SELECT bukti_no, bukti_tgl FROM mstran WHERE rtype='BPB' AND invno=%s LIMIT 1", (nodok,))
                mstran_res = cursor.fetchone()

                status, info, tag_warna = "", "", ""

                if mstran_res:
                    status, info, tag_warna = "SUDAH DIPROSES", f"BPB: {mstran_res[0]}", "hijau"
                else:
                    cursor.execute("SELECT COUNT(*) FROM dc_npbtoko_file WHERE docno=%s", (nodok,))
                    count_file = cursor.fetchone()[0]

                    if count_file == 0:
                        status, info, tag_warna = "TIDAK ADA DI TOKO", "Perlu Koordinasi / Push Ulang", "merah"
                    elif count_file < item_log:
                        status, info, tag_warna = "SELISIH ITEM", f"Log ({item_log}) vs File ({count_file})", "merah"
                    else:
                        status = "INTRANSIT (BELUM PROSES)"
                        info = f"Siap Reset (Log: {item_log}, File: {count_file} +Krat)" if count_file > item_log else "Data ada di Log. Siap di-Reset"
                        tag_warna = "kuning"
                        
                tree.insert("", "end", values=(kdtk, nama_toko, jenis_dok, nodok, pictgl, kirim_val, status, info), tags=(tag_warna,))
                
            conn.close()
        except pymysql.Error as e:
            messagebox.showerror("Error Toko", f"Gagal koneksi ke DB Toko {kdtk} ({ip_induk}):\n{e}")

    def reset_dokumen():
        selected = tree.selection()
        if not selected:
            messagebox.showwarning("Pilih Data", "Pilih baris dokumen pada tabel!")
            return
            
        item = tree.item(selected[0])['values']
        kdtk, nama_toko, jenis, nodok, tgl, kirim_val, status, info = item
        
        if status not in ["INTRANSIT (BELUM PROSES)", "SELISIH ITEM"]:
            messagebox.showerror("Gagal", "Hanya dokumen INTRANSIT/SELISIH ITEM yang bisa di-reset!")
            return
            
        if not messagebox.askyesno("Konfirmasi", f"Yakin reset {jenis} {nodok} di {kdtk}?"): return

        ip_induk = get_ip_toko(kdtk)[0]
        try:
            try:
                conn = pymysql.connect(host=ip_induk, user=DBUSER, password=DBPASS, database=DBNAME, autocommit=True, charset='latin1')
            except:
                conn = pymysql.connect(host=ip_induk, user=DBUSER, password=DBPASSnew, database=DBNAME, autocommit=True, charset='latin1')
                
            cursor = conn.cursor()
            cursor.execute("SELECT COUNT(*) FROM dc_npbtoko_log WHERE docno=%s", (nodok,))
            jml_log = cursor.fetchone()[0]
            if jml_log > 1:
                cursor.execute(f"DELETE FROM dc_npbtoko_log WHERE docno=%s ORDER BY addtime ASC LIMIT {jml_log - 1}", (nodok,))

            cursor.execute("UPDATE dc_npbtoko_file SET recid='*' WHERE docno=%s", (nodok,))
            cursor.execute("UPDATE dc_npbtoko_log SET namafile = REPLACE(namafile,'*','') WHERE docno=%s", (nodok,))

            if jenis == "NPD":
                cursor.execute("DELETE FROM npd_d WHERE docno=%s", (nodok,))
                cursor.execute("DELETE FROM npd_h WHERE docno=%s", (nodok,))
            else:
                for tbl in ['npb_d', 'npb_h', 'npb_k']: cursor.execute(f"DELETE FROM {tbl} WHERE docno=%s", (nodok,))
            conn.close()
            
            tree.set(selected[0], column="Status", value="RESET BERHASIL")
            tree.set(selected[0], column="Keterangan", value="Siap di-barcode ulang")
            tree.item(selected[0], tags=("hijau",))
            
            if jenis == "NPD":
                format_npd = f"{nodok}{kirim_val if kirim_val != '-' else ''}#"
                # Simple dialog input box for copying
                simpledialog.askstring("Copy Barcode", "Silakan copy teks berikut:", initialvalue=format_npd)
            elif jenis in ["NPB", "NPX", "NPR"]:
                nodok_pad = str(nodok).zfill(6)
                plain = "0" + nodok_pad + "9999" if jenis == "NPB" else (nodok_pad + "9997" if jenis == "NPX" else nodok_pad + "9998")
                hasil = caesar_encrypt_all_numeric(plain)
                simpledialog.askstring("Copy Barcode", "Silakan copy teks berikut:", initialvalue=hasil)
                
        except pymysql.Error as e:
            messagebox.showerror("Error", f"Gagal reset:\n{e}")

    def salin_pesan():
        selected = tree.selection()
        if not selected: return
        
        item = tree.item(selected[0])['values']
        kdtk, nama_toko, jenis, nodok, tgl, kirim_val, status, info = item
        
        if status not in ["TIDAK ADA DI TOKO", "SELISIH ITEM"]:
            messagebox.showinfo("Info", "Hanya untuk status TIDAK ADA DI TOKO / SELISIH ITEM.")
            return
            
        pesan = ""
        if status == "SELISIH ITEM":
            pesan = f"Mohon dibantu tim DC untuk push ulang {jenis}, toko '{kdtk}' - '{nama_toko}'. Keterangan: {jenis} docno {nodok} selisih, silakan diinfokan ke DC untuk dipush ulang. Terima kasih."
        else:
            if jenis in ["NPB", "NPX", "NPR"]:
                tgl_input = simpledialog.askstring("Input", "Masukkan TGL KIRIM:", initialvalue=tgl if tgl != "-" else "")
                if not tgl_input: return
                pesan = f"Mohon dibantu tim support PB untuk kirim/push ulang {jenis}, toko '{kdtk}' - '{nama_toko}' nomor {jenis} '{nodok}', TGL KIRIM '{tgl_input}', karena {jenis} belum ada di toko. Terima kasih."
            else:
                pesan = f"NPD '{nodok}' belum masuk ke toko '{kdtk}'. Silakan koordinasikan ke tim toko untuk proses dengan QR header dan QR detail di SJ."
                
        parent.clipboard_clear()
        parent.clipboard_append(pesan)
        messagebox.showinfo("Sukses", "Pesan disalin ke Clipboard! (Ctrl+V)")


    # ================= DESAIN UI (MENYESUAIKAN LACI LEBAR) =================
    header_frame = ctk.CTkFrame(top, fg_color="#313244", corner_radius=8)
    header_frame.pack(fill="x", padx=10, pady=(10, 0))
    ctk.CTkLabel(header_frame, text="🛡️ PENGECEKAN & RESET NPB/NPD (Toleransi Krat)", font=ctk.CTkFont(weight="bold", size=15), text_color="#8be9fd").pack(side="left", padx=15, pady=8)
    ctk.CTkButton(header_frame, text="✖", width=30, height=30, fg_color="#ff5555", hover_color="#ff79c6", text_color="white", font=ctk.CTkFont(weight="bold", size=14), command=tutup_panel).pack(side="right", padx=5, pady=5)

    frame_input = ctk.CTkFrame(top, fg_color="#1e1e2e")
    frame_input.pack(fill="x", padx=10, pady=10)

    # Baris 1
    ctk.CTkLabel(frame_input, text="Kode Toko:", font=ctk.CTkFont(weight="bold")).grid(row=0, column=0, padx=10, pady=10)
    entry_toko = ctk.CTkEntry(frame_input, width=80)
    entry_toko.grid(row=0, column=1, padx=5)

    ctk.CTkLabel(frame_input, text="Jenis:", font=ctk.CTkFont(weight="bold")).grid(row=0, column=2, padx=10)
    combo_jenis = ctk.CTkOptionMenu(frame_input, width=80, values=["NPB", "NPD", "NPX", "NPR"])
    combo_jenis.grid(row=0, column=3, padx=5)

    ctk.CTkLabel(frame_input, text="No Dokumen:", font=ctk.CTkFont(weight="bold")).grid(row=0, column=4, padx=10)
    entry_dok = ctk.CTkEntry(frame_input, width=180, placeholder_text="Kosongkan jika via Tgl")
    entry_dok.grid(row=0, column=5, padx=5)

    # Baris 2
    ctk.CTkLabel(frame_input, text="Tgl Kirim:", font=ctk.CTkFont(weight="bold")).grid(row=1, column=0, padx=10, pady=(0,10))
    entry_tgl = ctk.CTkEntry(frame_input, width=120, placeholder_text="DD-MM-YYYY")
    entry_tgl.grid(row=1, column=1, columnspan=2, sticky="w", padx=5, pady=(0,10))

    ctk.CTkLabel(frame_input, text="Limit:", font=ctk.CTkFont(weight="bold")).grid(row=1, column=3, padx=10, pady=(0,10))
    combo_limit = ctk.CTkOptionMenu(frame_input, width=70, values=["20", "50", "100"])
    combo_limit.grid(row=1, column=4, sticky="w", padx=5, pady=(0,10))

    btn_cek = ctk.CTkButton(frame_input, text="🔍 CEK / MUAT DATA", fg_color="#8be9fd", text_color="black", hover_color="#6ad4e5", font=ctk.CTkFont(weight="bold"), command=proses_cek)
    btn_cek.grid(row=1, column=5, sticky="w", padx=5, pady=(0,10))

    # --- TABEL TREEVIEW ---
    frame_tabel = ctk.CTkFrame(top)
    frame_tabel.pack(fill="both", expand=True, padx=10)

    # Styling modern dark theme untuk Treeview
    style = ttk.Style()
    style.theme_use("default")
    style.configure("Treeview", background="#2b2b36", foreground="white", rowheight=28, fieldbackground="#2b2b36", borderwidth=0)
    style.configure("Treeview.Heading", background="#313244", foreground="#8be9fd", font=('Arial', 10, 'bold'))
    style.map('Treeview', background=[('selected', '#44475a')])

    cols = ("Toko", "Nama", "Jenis", "No. Dok", "Tgl Kirim", "Kirim", "Status", "Keterangan")
    tree = ttk.Treeview(frame_tabel, columns=cols, show="headings")
    
    for c in cols: tree.heading(c, text=c)
    tree.column("Toko", width=60, anchor="center")
    tree.column("Jenis", width=60, anchor="center")
    tree.column("No. Dok", width=120, anchor="center")
    tree.column("Tgl Kirim", width=100, anchor="center")
    tree.column("Kirim", width=50, anchor="center")
    tree.column("Status", width=180, anchor="center")
    
    # Tag Warna Neon
    tree.tag_configure("hijau", background="#50fa7b", foreground="black")
    tree.tag_configure("merah", background="#ff5555", foreground="black")
    tree.tag_configure("kuning", background="#f1fa8c", foreground="black")

    scrollbar = ttk.Scrollbar(frame_tabel, orient="vertical", command=tree.yview)
    tree.configure(yscrollcommand=scrollbar.set)
    tree.pack(side="left", fill="both", expand=True)
    scrollbar.pack(side="right", fill="y")

    # --- TOMBOL AKSI BAWAH ---
    frame_aksi = ctk.CTkFrame(top, fg_color="transparent")
    frame_aksi.pack(fill="x", padx=10, pady=10)

    ctk.CTkButton(frame_aksi, text="🔥 RESET DOKUMEN", fg_color="#ff5555", hover_color="#ff79c6", font=ctk.CTkFont(weight="bold"), command=reset_dokumen).pack(side="left", padx=5)
    ctk.CTkButton(frame_aksi, text="💬 SALIN PESAN KOORDINASI", fg_color="#bd93f9", hover_color="#d6b4fc", text_color="black", font=ctk.CTkFont(weight="bold"), command=salin_pesan).pack(side="left", padx=5)
    ctk.CTkButton(frame_aksi, text="🧹 BERSIHKAN TABEL", fg_color="#6272a4", font=ctk.CTkFont(weight="bold"), command=lambda: [tree.delete(i) for i in tree.get_children()]).pack(side="right", padx=5)