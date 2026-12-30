"""Modul Manajemen Lampiran (Ekstraksi, Pool Unduhan Paralel, Riwayat LMP, & Preview Zoom)."""

import io
import json
import os
import queue
import re
import tempfile
import threading
import time
import tkinter as tk
from tkinter import messagebox
from urllib.parse import urljoin

import customtkinter as ctk
import requests
from bs4 import BeautifulSoup
from PIL import Image, ImageTk

from constants import LAMPIRAN_DIR, LAMPIRAN_HISTORY_FILE, LAMPIRAN_LOCK


class LampiranManagerMixin:
    """Mixin lampiran & preview gambar untuk AplikasiKomplain."""

    def _load_lampiran_history(self):
        with LAMPIRAN_LOCK:
            if not os.path.isfile(LAMPIRAN_HISTORY_FILE):
                return []
            try:
                with open(LAMPIRAN_HISTORY_FILE, "r", encoding="utf-8") as f:
                    data = json.load(f)
                return data if isinstance(data, list) else []
            except Exception:
                return []


    def _save_lampiran_history(self):
        with LAMPIRAN_LOCK:
            try:
                tmp_p = LAMPIRAN_HISTORY_FILE + ".tmp"
                with open(tmp_p, "w", encoding="utf-8") as f:
                    json.dump(self.lampiran_history[:150], f, indent=2, ensure_ascii=False)
                os.replace(tmp_p, LAMPIRAN_HISTORY_FILE)
            except Exception:
                pass


    def _catat_history_lampiran(self, no_komplain, nama_file, file_path, ukuran_bytes, ext):
        entry = {
            "id": f"LMP_{int(time.time() * 1000)}",
            "no_komplain": str(no_komplain or "-").strip() or "-",
            "nama_file": str(nama_file or os.path.basename(file_path)),
            "path": str(file_path),
            "size": int(ukuran_bytes or 0),
            "ext": str(ext or "").lower(),
            "waktu": time.strftime("%d-%m %H:%M:%S"),
        }
        with LAMPIRAN_LOCK:
            if not hasattr(self, "lampiran_history") or not isinstance(self.lampiran_history, list):
                self.lampiran_history = []
            self.lampiran_history.insert(0, entry)
            self.lampiran_history = self.lampiran_history[:150]
        self._save_lampiran_history()
        self.after(0, self.update_count_kanan)
        self.after(0, self._render_panel_lampiran)


    def _buka_file_history_lampiran(self, entry):
        path = str(entry.get("path") or "").strip()
        if not path or not os.path.isfile(path):
            self.tampilkan_toast_kecil("File lampiran sudah tidak ada di disk", 2200, "warning")
            return
        ext = str(entry.get("ext") or os.path.splitext(path)[1]).lower()
        nama = entry.get("nama_file") or os.path.basename(path)
        co_t = entry.get("no_komplain") or ""
        if ext in (".jpg", ".jpeg", ".png", ".webp", ".bmp"):
            try:
                with Image.open(path) as img:
                    img.load()
                    pil_img = img.convert("RGB")
                MAX_DIM = 1920
                resample_bi = getattr(getattr(Image, "Resampling", Image), "BILINEAR", Image.BILINEAR)
                if pil_img.size[0] > MAX_DIM or pil_img.size[1] > MAX_DIM:
                    pil_img.thumbnail((MAX_DIM, MAX_DIM), resample_bi)
                judul_p = f"{co_t} - {nama}" if co_t and co_t != "-" else nama
                self._tampilkan_popup_gambar(pil_img, judul_file=judul_p, default_filename=nama)
                return
            except Exception:
                pass
        try:
            os.startfile(path)
        except Exception:
            import subprocess
            subprocess.call(["start", "", path], shell=True)


    def _hapus_satu_history_lampiran(self, entry_id):
        target_path = ""
        with LAMPIRAN_LOCK:
            baru = []
            for it in getattr(self, "lampiran_history", []):
                if it.get("id") == entry_id:
                    target_path = str(it.get("path") or "")
                else:
                    baru.append(it)
            self.lampiran_history = baru
        if target_path and os.path.isfile(target_path):
            try:
                os.remove(target_path)
            except Exception:
                pass
        self._save_lampiran_history()
        self.update_count_kanan()
        self._render_panel_lampiran()
        self.tampilkan_toast_kecil("History & file sumber lampiran dihapus", 1800, "info")


    def _hapus_semua_history_lampiran(self):
        hist = list(getattr(self, "lampiran_history", []))
        if not hist:
            return
        if not messagebox.askyesno(
            "Hapus Semua History Lampiran",
            f"Yakin ingin menghapus {len(hist)} riwayat lampiran beserta file sumbernya (foto/PDF/dll) dari disk?",
            parent=self
        ):
            return
        terhapus_file = 0
        for it in hist:
            p = str(it.get("path") or "")
            if p and os.path.isfile(p):
                try:
                    os.remove(p)
                    terhapus_file += 1
                except Exception:
                    pass
        with LAMPIRAN_LOCK:
            self.lampiran_history = []
        self._save_lampiran_history()
        self.update_count_kanan()
        self._render_panel_lampiran()
        self.tampilkan_toast_kecil(f"Semua history & {terhapus_file} file lampiran dihapus", 2200, "success")


    def _render_panel_lampiran(self):
        frm = getattr(self, "frame_list_lampiran", None)
        if frm is None or not frm.winfo_exists():
            return
        for w in frm.winfo_children():
            w.destroy()

        hdr = ctk.CTkFrame(frm, fg_color="transparent")
        hdr.pack(fill="x", pady=(0, 6))
        ctk.CTkLabel(
            hdr, text="📎 RIWAYAT & UNDUHAN",
            font=ctk.CTkFont(size=10, weight="bold"), text_color="#89dceb"
        ).pack(side="left")

        hist = list(getattr(self, "lampiran_history", []))
        if hist:
            ctk.CTkButton(
                hdr, text="🗑 Hapus Semua", width=92, height=22,
                fg_color="#451e28", text_color=self.COLOR_DANGER, hover_color="#5c2635",
                font=ctk.CTkFont(size=9, weight="bold"),
                command=self._hapus_semua_history_lampiran
            ).pack(side="right")

        active_tasks = getattr(self, "_dl_active_tasks", None) or {}
        if active_tasks:
            box_act = ctk.CTkFrame(frm, fg_color="#181825", corner_radius=8, border_width=1, border_color=self.COLOR_ACCENT)
            box_act.pack(fill="x", pady=(0, 6))

            hdr_act = ctk.CTkFrame(box_act, fg_color="transparent")
            hdr_act.pack(fill="x", padx=8, pady=(6, 4))
            antre_n = sum(1 for st in active_tasks.values() if st.get("queued"))
            jalan_n = max(0, len(active_tasks) - antre_n)
            lbl_act_txt = f"⏳ UNDUHAN ({jalan_n} jalan • {antre_n} antre)" if antre_n > 0 else f"⏳ UNDUHAN AKTIF ({len(active_tasks)})"
            ctk.CTkLabel(
                hdr_act, text=lbl_act_txt,
                font=ctk.CTkFont(size=9, weight="bold"), text_color=self.COLOR_WARNING
            ).pack(side="left")
            ctk.CTkButton(
                hdr_act, text="✕ Batal Semua", width=76, height=20,
                fg_color="#451e28", hover_color="#5c2635", text_color=self.COLOR_DANGER,
                font=ctk.CTkFont(size=9, weight="bold"),
                command=self._batal_semua_dl_tasks
            ).pack(side="right")

            for tid_dl, st in list(active_tasks.items()):
                row_c = ctk.CTkFrame(box_act, fg_color="#222337", corner_radius=6, border_width=1, border_color="#313244")
                row_c.pack(fill="x", padx=6, pady=(0, 6))

                top_r = ctk.CTkFrame(row_c, fg_color="transparent")
                top_r.pack(fill="x", padx=6, pady=(5, 2))

                lbl_f = ctk.CTkLabel(
                    top_r, text=str(st.get("file_txt") or "Menyiapkan lampiran..."),
                    font=ctk.CTkFont(size=9, weight="bold"), text_color="white",
                    anchor="w"
                )
                lbl_f.pack(side="left", fill="x", expand=True, padx=(0, 4))

                el_s = max(0, int(time.time() - float(st.get("start_ts") or time.time())))
                mm_s, ss_s = divmod(el_s, 60)
                lbl_t = ctk.CTkLabel(
                    top_r, text=f"⏱ {mm_s:02d}:{ss_s:02d}",
                    font=ctk.CTkFont(size=9, weight="bold"), text_color=self.COLOR_WARNING
                )
                lbl_t.pack(side="left", padx=(0, 4))

                ctk.CTkButton(
                    top_r, text="✕", width=20, height=18,
                    fg_color="#451e28", hover_color="#5c2635", text_color=self.COLOR_DANGER,
                    font=ctk.CTkFont(size=9, weight="bold"),
                    command=lambda _tid=tid_dl: self._batal_satu_dl_task(_tid)
                ).pack(side="right")

                row_p = ctk.CTkFrame(row_c, fg_color="transparent")
                row_p.pack(fill="x", padx=6, pady=(0, 2))

                is_indet = bool(st.get("mode_indet", True))
                pb = ctk.CTkProgressBar(
                    row_p, height=6, progress_color=self.COLOR_ACCENT,
                    fg_color="#313244", mode="indeterminate" if is_indet else "determinate"
                )
                pb.pack(side="left", fill="x", expand=True, padx=(0, 6))
                if is_indet:
                    pb.start()
                    pct_txt = "..."
                else:
                    r_val = max(0.0, min(1.0, float(st.get("ratio") or 0.0)))
                    pb.set(r_val)
                    pct_txt = f"{int(round(r_val * 100))}%"

                lbl_pct = ctk.CTkLabel(
                    row_p, text=pct_txt, width=28, anchor="e",
                    font=ctk.CTkFont(size=9, weight="bold"), text_color=self.COLOR_SUCCESS
                )
                lbl_pct.pack(side="right")

                row_m = ctk.CTkFrame(row_c, fg_color="transparent")
                row_m.pack(fill="x", padx=6, pady=(0, 5))
                lbl_sz = ctk.CTkLabel(
                    row_m, text=str(st.get("size_txt") or "Menghubungi server..."),
                    font=ctk.CTkFont(size=8), text_color="#a6adc8", anchor="w"
                )
                lbl_sz.pack(side="left")
                lbl_spd = ctk.CTkLabel(
                    row_m, text=str(st.get("speed_txt") or ""),
                    font=ctk.CTkFont(size=8, weight="bold"), text_color="#89dceb", anchor="e"
                )
                lbl_spd.pack(side="right")

                st["ui_refs"] = {
                    "card": row_c,
                    "lbl_file": lbl_f,
                    "lbl_timer": lbl_t,
                    "prog_bar": pb,
                    "lbl_pct": lbl_pct,
                    "lbl_size": lbl_sz,
                    "lbl_speed": lbl_spd,
                    "pb_indet": is_indet,
                }

        if not hist:
            ctk.CTkLabel(
                frm,
                text="Belum ada riwayat lampiran terunduh.\nKlik tombol Lampiran pada kartu CO untuk mengunduh.",
                text_color="gray", font=ctk.CTkFont(size=10), justify="center", wraplength=240
            ).pack(pady=24)
            return

        for it in hist[:40]:
            card = ctk.CTkFrame(frm, fg_color="#242538", corner_radius=8, border_width=1, border_color="#313244")
            card.pack(fill="x", pady=3)
            top = ctk.CTkFrame(card, fg_color="transparent")
            top.pack(fill="x", padx=8, pady=(6, 2))

            co_lbl = str(it.get("no_komplain") or "-")
            ctk.CTkLabel(
                top, text=co_lbl, font=ctk.CTkFont(size=10, weight="bold"), text_color=self.COLOR_ACCENT
            ).pack(side="left")
            ctk.CTkLabel(
                top, text=str(it.get("waktu") or ""), font=ctk.CTkFont(size=9), text_color="gray"
            ).pack(side="right")

            nm_f = str(it.get("nama_file") or "lampiran")
            sz_txt = self._format_ukuran_bytes(it.get("size", 0))
            ada_file = os.path.isfile(str(it.get("path") or ""))
            ctk.CTkLabel(
                card,
                text=f"{nm_f} ({sz_txt})" + ("" if ada_file else " [File hilang]"),
                font=ctk.CTkFont(size=10), text_color="white" if ada_file else "#6c7086",
                anchor="w", justify="left", wraplength=235
            ).pack(fill="x", padx=8, pady=(0, 4))

            row_b = ctk.CTkFrame(card, fg_color="transparent")
            row_b.pack(fill="x", padx=8, pady=(0, 6))
            ctk.CTkButton(
                row_b, text="📂 Buka", width=70, height=22,
                fg_color="#315b78" if ada_file else "#313244",
                text_color="white" if ada_file else "gray",
                hover_color="#3d7295", font=ctk.CTkFont(size=9, weight="bold"),
                state="normal" if ada_file else "disabled",
                command=lambda e=it: self._buka_file_history_lampiran(e)
            ).pack(side="left", padx=(0, 4))
            ctk.CTkButton(
                row_b, text="🗑 Hapus", width=68, height=22,
                fg_color="#451e28", text_color=self.COLOR_DANGER, hover_color="#5c2635",
                font=ctk.CTkFont(size=9, weight="bold"),
                command=lambda eid=it.get("id"): self._hapus_satu_history_lampiran(eid)
            ).pack(side="right")


    def _label_tombol_lampiran(self, lampiran_info):
        """Format teks tombol lampiran pada kartu tiket berdasarkan jumlah lampiran terdeteksi."""
        if isinstance(lampiran_info, dict):
            cnt = int(lampiran_info.get('count') or 0)
            if cnt > 0:
                return f"📎 {cnt} Lampiran"
        return "📎 Lihat Lampiran"


    def _bangun_entri_aksi_lampiran(self, tag, soup_ref, url_action_post, base_url, tab_id, label_override="", count_val=0):
        """Konversi 1 elemen HTML (<a>/<button>/<input>) menjadi objek aksi download/buka dialog."""
        href = str(tag.get('href', '') or '').strip()
        onclick = str(tag.get('onclick', '') or '').strip()
        link_id = str(tag.get('id', '') or tag.get('name', '') or '').strip()

        form_parent = tag.find_parent('form')
        form_id_parent = form_parent.get('id') if form_parent and form_parent.get('id') else ''
        action_raw = form_parent.get('action', '') if form_parent else ''

        form_js, submit_params = self._parse_submit_params_js(onclick)
        pf_cfg = self.ekstrak_konfigurasi_pf_ajax(soup_ref, onclick) if soup_ref is not None else {}

        source_id = pf_cfg.get('source') or link_id
        form_id_lamp = (
            form_js
            or pf_cfg.get('form')
            or form_id_parent
            or (source_id.split(':')[0] if source_id and ':' in source_id else 'form')
        )

        # Jika fragmen update tidak memuat tag <form>, cari form di halaman penuh untuk action & hidden fields
        if (not action_raw) and soup_ref is not None and form_id_lamp:
            frm_global = soup_ref.find('form', {'id': form_id_lamp}) or soup_ref.find('form')
            if frm_global and frm_global.get('action'):
                action_raw = frm_global.get('action', '')

        action_url = urljoin(url_action_post, action_raw) if action_raw else url_action_post

        # Deteksi direct window.open / location.href di onclick
        if (not href or href == '#' or href.lower().startswith('javascript:')) and onclick:
            m_wo = re.search(r"(?:window\.open|location\.href\s*=)\s*\(?\s*['\"]([^'\"]+)['\"]", onclick, re.IGNORECASE)
            if m_wo:
                cand_u = m_wo.group(1).strip()
                if cand_u and not cand_u.lower().startswith('javascript:'):
                    href = cand_u

        is_ajax = bool(
            (
                ("PrimeFaces.ab" in onclick)
                or ("mojarra.ab" in onclick)
                or ("jsf.ajax.request" in onclick)
                or bool(pf_cfg.get('source') or pf_cfg.get('render'))
            )
            and ("addSubmitParam" not in onclick)
            and ("jsfcljs" not in onclick)
        )

        is_post_jsf = bool(
            is_ajax
            or (onclick and ("PrimeFaces" in onclick or "jsfcljs" in onclick or "submit(" in onclick))
            or (tag.name in ('button', 'input') and link_id)
            or (link_id and (not href or href == '#' or href.lower().startswith('javascript:')))
        )

        teks_el = re.sub(r'\s+', ' ', (tag.get_text(" ", strip=True) or tag.get('value', '') or tag.get('title', ''))).strip()
        label_final = str(label_override or teks_el or "Lampiran").strip()

        if is_post_jsf and (source_id or link_id):
            extra_fields = self.ekstrak_field_tambahan_form(soup_ref, form_id_lamp) if soup_ref is not None else {}
            return {
                'type': 'post',
                'url': url_action_post,
                'action_url': action_url,
                'source_id': source_id or link_id,
                'form_id': form_id_lamp,
                'submit_params': submit_params,
                'pf_params': pf_cfg.get('params') or {},
                'extra_fields': extra_fields,
                'execute_target': pf_cfg.get('execute'),
                'render_target': pf_cfg.get('render'),
                'is_ajax': is_ajax,
                'onclick': onclick,
                'label': label_final,
                'count': int(count_val or 0),
                'tab_id': tab_id
            }

        if href and href != '#' and not href.lower().startswith('javascript:'):
            full_href = urljoin(url_action_post or base_url, href) if not href.startswith('http') else href
            return {
                'type': 'get',
                'url': full_href,
                'detail_url': url_action_post,
                'label': label_final,
                'count': int(count_val or 0),
                'tab_id': tab_id
            }
        return None


    def _ekstrak_info_lampiran_dari_soup(self, soup, url_action_post, base_url, tab_id):
        """Ekstrak link lampiran tiket (mis. '1 lampiran' pada Aktifitas), abaikan tombol upload '+ Lampiran' & User Manual."""
        kata_blacklist = (
            'manual', 'usermanual', 'user_manual', 'user-manual',
            'panduan', 'pedoman', 'pmo_idm', 'coweb_v',
            'tutorial', 'guide', 'bantuan', 'helpdoc',
            'export', 'excel', 'csv', 'logout', 'keluar',
            'fileupload', 'upload'
        )
        kelas_menu_blokir = (
            'ui-menu', 'ui-menubar', 'ui-menuitem', 'ui-slidemenu',
            'ui-tieredmenu', 'navbar', 'topbar', 'sidebar', 'main-header', 'nav-item',
            'ui-fileupload', 'ui-fileupload-choose', 'ui-fileupload-buttonbar'
        )
        id_menu_blokir = ('menu', 'navbar', 'topbar', 'header', 'footer', 'sidebar', 'upload')

        def berada_di_area_diblokir(tag):
            cls_self = " ".join(tag.get('class', []) or []).lower()
            if any(k in cls_self for k in kelas_menu_blokir):
                return True
            for anc in tag.parents:
                if anc is None or not getattr(anc, 'name', None):
                    continue
                if anc.name in ('nav', 'header', 'footer'):
                    return True
                cls_str = " ".join(anc.get('class', []) or []).lower()
                if any(k in cls_str for k in kelas_menu_blokir):
                    return True
                anc_id = str(anc.get('id', '') or '').lower()
                if anc_id and any(k in anc_id for k in id_menu_blokir):
                    if 'detail' not in anc_id and 'complaint' not in anc_id and 'komplain' not in anc_id and 'lampiran' not in anc_id:
                        return True
            return False

        def apakah_diblokir(tag):
            if tag.name == 'input' and (tag.get('type') or '').lower() == 'file':
                return True
            if tag.has_attr('disabled'):
                return True
            cls_tag = " ".join(tag.get('class', []) or []).lower()
            if 'ui-state-disabled' in cls_tag or 'ui-menuitem-link' in cls_tag:
                return True
            style_t = str(tag.get('style', '') or '').replace(' ', '').lower()
            if 'display:none' in style_t or 'visibility:hidden' in style_t:
                return True
            if berada_di_area_diblokir(tag):
                return True

            teks_raw = re.sub(r'\s+', ' ', (tag.get_text(" ", strip=True) or tag.get('value', '') or '')).strip()
            teks_low = teks_raw.lower()
            # Abaikan tombol tambah lampiran upload ("+ Lampiran", "Tambah Lampiran", "Pilih Lampiran")
            if teks_raw.startswith('+') or teks_low in ('lampiran', 'tambah lampiran', 'pilih lampiran', 'upload lampiran'):
                return True

            gabung = " ".join([
                teks_raw,
                str(tag.get('title', '') or ""),
                str(tag.get('href', '') or ""),
                str(tag.get('onclick', '') or ""),
                str(tag.get('id', '') or ""),
                str(tag.get('name', '') or ""),
            ]).lower()
            if any(b in gabung for b in kata_blacklist):
                return True
            return False

        # Scope utama form detail komplain (abaikan form menu/header)
        scope_detail = None
        for frm in soup.find_all('form'):
            frm_id = str(frm.get('id', '') or '').lower()
            if any(k in frm_id for k in ('menu', 'header', 'nav', 'login')):
                continue
            txt_frm = frm.get_text(" ", strip=True).lower()
            if any(k in txt_frm for k in ('deskripsi masalah', 'informasi komplain', 'aktifitas', 'no. komplain')):
                scope_detail = frm
                break
        if scope_detail is None:
            scope_detail = soup

        # === PRIORITAS 1: Link counter "N lampiran" pada riwayat Aktifitas (contoh: "1 lampiran", "2 lampiran") ===
        entri_n_lampiran = []
        total_cnt = 0
        for cand in scope_detail.find_all(['a', 'button']):
            if apakah_diblokir(cand):
                continue
            teks_c = re.sub(r'\s+', ' ', cand.get_text(" ", strip=True)).strip()
            m_cnt = re.search(r'\b(\d+)\s*lampiran\b', teks_c, re.IGNORECASE)
            if not m_cnt:
                continue
            jml_i = int(m_cnt.group(1))
            if jml_i <= 0:
                continue
            ent = self._bangun_entri_aksi_lampiran(
                cand, soup, url_action_post, base_url, tab_id,
                label_override=teks_c, count_val=jml_i
            )
            if ent:
                entri_n_lampiran.append(ent)
                total_cnt += jml_i

        if entri_n_lampiran:
            utama = dict(entri_n_lampiran[0])
            utama['count'] = total_cnt
            utama['label'] = f"{total_cnt} Lampiran"
            utama['items'] = entri_n_lampiran
            return utama

        # === PRIORITAS 2 (Fallback): Link file berekstensi nyata di dalam form detail (bukan upload/manual) ===
        re_ext_file = re.compile(r'\.(?:jpg|jpeg|png|gif|bmp|webp|pdf|zip|rar|7z|xls|xlsx|doc|docx|csv|txt)\b', re.IGNORECASE)
        for cand in scope_detail.find_all(['a', 'button', 'input']):
            if apakah_diblokir(cand):
                continue
            teks_c = re.sub(r'\s+', ' ', (cand.get_text(" ", strip=True) or cand.get('value', '') or cand.get('title', ''))).strip()
            href_c = str(cand.get('href', '') or '').strip()
            onclick_c = str(cand.get('onclick', '') or '').strip()
            if re_ext_file.search(teks_c) or re_ext_file.search(href_c) or ('downloadlampiran' in onclick_c.lower()):
                ent = self._bangun_entri_aksi_lampiran(
                    cand, soup, url_action_post, base_url, tab_id,
                    label_override=teks_c or "Lampiran", count_val=1
                )
                if ent:
                    ent['items'] = [dict(ent)]
                    return ent

        return None


    def _ekstrak_update_html_dari_partial(self, xml_or_html):
        """Ekstrak daftar fragmen HTML dari <update id='...'> pada respons PrimeFaces AJAX."""
        teks = str(xml_or_html or "")
        fragmen = []
        if "<partial-response" in teks.lower() or "<update" in teks.lower():
            for upd_id, body in re.findall(
                r'<update\s+id=["\']([^"\']+)["\']\s*><!\[CDATA\[(.*?)\]\]></update>',
                teks,
                re.IGNORECASE | re.DOTALL
            ):
                if "viewstate" in upd_id.lower():
                    continue
                if body and body.strip():
                    fragmen.append((upd_id, body))
        if not fragmen and teks.strip():
            fragmen.append(("full", teks))
        return fragmen


    def _ekstrak_file_dari_dialog_lampiran(self, resp_text, soup_halaman_awal, post_url, base_url, tab_id):
        """Ekstrak daftar file yang dapat diunduh dari dialog hasil klik '1 lampiran' (AJAX partial-response / HTML)."""
        fragmen_list = self._ekstrak_update_html_dari_partial(resp_text)
        hasil_files = []
        seen_keys = set()

        kata_tolak_teks = (
            'tutup', 'close', 'batal', 'cancel', 'kembali', 'kirim', 'reset',
            'ambil', 'selesaikan', 'buat relasi', 'ganti masalah', 'manual',
            'next', 'prev', 'first', 'last', 'tambah', '+ lampiran'
        )
        kelas_tolak = (
            'ui-dialog-titlebar-close', 'ui-paginator', 'ui-fileupload',
            'ui-menuitem', 'ui-menubar', 'ui-state-disabled'
        )

        def bersih_nama_baris(tr_tag, teks_btn):
            if tr_tag is not None:
                tds = [re.sub(r'\s+', ' ', td.get_text(" ", strip=True)).strip() for td in tr_tag.find_all('td')]
                for td_t in tds:
                    if not td_t or td_t.isdigit():
                        continue
                    if td_t.lower() in ('download', 'unduh', 'lihat', 'view', 'aksi', 'action'):
                        continue
                    if re.search(r'\.(?:jpg|jpeg|png|gif|bmp|webp|pdf|zip|rar|7z|xls|xlsx|doc|docx|csv|txt)\b', td_t, re.IGNORECASE):
                        return td_t
                for td_t in tds:
                    if td_t and (not td_t.isdigit()) and td_t.lower() not in ('download', 'unduh', 'lihat', 'view', 'aksi', 'action'):
                        return td_t
            return teks_btn

        for upd_id, html_frag in fragmen_list:
            try:
                s_frag = BeautifulSoup(html_frag, 'lxml')
            except Exception:
                s_frag = BeautifulSoup(html_frag, 'html.parser')

            # Jika respons penuh HTML (bukan partial-response), fokus ke div ui-dialog jika ada
            scopes = [s_frag]
            if upd_id == "full":
                dialogs = s_frag.find_all('div', class_=re.compile(r'ui-dialog\b', re.I))
                if dialogs:
                    scopes = dialogs

            for sc in scopes:
                # 1. Cari tombol/link download file di dalam dialog
                for cand in sc.find_all(['a', 'button', 'input']):
                    if cand.name == 'input' and (cand.get('type') or '').lower() in ('hidden', 'file', 'text', 'checkbox', 'radio'):
                        continue
                    if cand.has_attr('disabled'):
                        continue
                    cls_c = " ".join(cand.get('class', []) or []).lower()
                    if any(kt in cls_c for kt in kelas_tolak):
                        continue
                    if any(
                        any(kt in " ".join(anc.get('class', []) or []).lower() for kt in ('ui-paginator', 'ui-fileupload', 'ui-menubar'))
                        for anc in cand.parents if getattr(anc, 'name', None)
                    ):
                        continue

                    teks_c = re.sub(r'\s+', ' ', (cand.get_text(" ", strip=True) or cand.get('value', '') or cand.get('title', ''))).strip()
                    teks_low = teks_c.lower()
                    if teks_low and any(teks_low == kt or teks_low.startswith(kt + " ") for kt in kata_tolak_teks):
                        continue
                    if re.search(r'\b\d+\s*lampiran\b', teks_low):
                        continue

                    href_c = str(cand.get('href', '') or '').strip()
                    onclick_c = str(cand.get('onclick', '') or '').strip()
                    id_c = str(cand.get('id', '') or cand.get('name', '') or '').strip()
                    if (not href_c or href_c == '#') and not onclick_c and not id_c:
                        continue

                    # Pastikan elemen benar-benar merupakan aksi file/download (bukan tombol acak)
                    tr_p = cand.find_parent('tr')
                    nama_file = bersih_nama_baris(tr_p, teks_c)
                    is_file_like = bool(
                        re.search(r'\.(?:jpg|jpeg|png|gif|bmp|webp|pdf|zip|rar|7z|xls|xlsx|doc|docx|csv|txt)\b', f"{nama_file} {href_c} {onclick_c}", re.IGNORECASE)
                        or any(k in f"{teks_low} {id_c.lower()} {onclick_c.lower()} {href_c.lower()} {cls_c}" for k in (
                            'download', 'unduh', 'lampiran', 'attach', 'file', 'arrowthick-1-s', 'fa-download', 'addsubmitparam', 'jsfcljs', 'open('
                        ))
                        or (tr_p is not None and (onclick_c or (href_c and href_c != '#')))
                    )
                    if not is_file_like:
                        continue

                    # Gabungkan lookup form dari fragmen + halaman penuh
                    ent = self._bangun_entri_aksi_lampiran(
                        cand, soup_halaman_awal or s_frag, post_url, base_url, tab_id,
                        label_override=nama_file or f"Lampiran {len(hasil_files) + 1}",
                        count_val=1
                    )
                    if not ent:
                        continue
                    # Perbarui extra_fields bila fragmen dialog punya input hidden baru
                    if ent.get('type') == 'post':
                        ex_frag = self.ekstrak_field_tambahan_form(s_frag, ent.get('form_id', ''))
                        if ex_frag:
                            merged_ex = dict(ent.get('extra_fields') or {})
                            merged_ex.update(ex_frag)
                            ent['extra_fields'] = merged_ex

                    key_u = (ent.get('type'), ent.get('source_id'), ent.get('url'), tuple(sorted((ent.get('submit_params') or {}).items())))
                    if key_u not in seen_keys:
                        seen_keys.add(key_u)
                        hasil_files.append(ent)

                # 2. Fallback bila dialog langsung merender gambar via <img src="...">
                if not hasil_files:
                    for img_t in sc.find_all('img'):
                        src_img = str(img_t.get('src', '') or '').strip()
                        if not src_img:
                            continue
                        s_low = src_img.lower()
                        if any(k in s_low for k in ('spacer.gif', '/primefaces/', 'ui-icons', 'loading', 'spinner', 'logo', '.svg')):
                            continue
                        if ('dynamiccontent' in s_low or 'lampiran' in s_low or 'attach' in s_low or 'download' in s_low or 'stream' in s_low or s_low.startswith('data:image/')):
                            full_img = src_img if (src_img.startswith('http') or s_low.startswith('data:')) else urljoin(post_url or base_url, src_img)
                            key_i = ('img', full_img)
                            if key_i not in seen_keys:
                                seen_keys.add(key_i)
                                hasil_files.append({
                                    'type': 'get',
                                    'url': full_img,
                                    'detail_url': post_url,
                                    'label': str(img_t.get('alt') or img_t.get('title') or f"Gambar Lampiran {len(hasil_files) + 1}").strip(),
                                    'count': 1,
                                    'tab_id': tab_id
                                })

        return hasil_files


    def _tampilkan_popup_pilih_lampiran(self, daftar_files, callback_unduh, no_komplain=""):
        """Popup daftar file lampiran (non-modal, tetap terbuka saat pilih file, + tombol Unduh Semua paralel)."""
        win = ctk.CTkToplevel(self)
        judul_co = f" • {no_komplain}" if no_komplain else ""
        win.title(f"Daftar Lampiran{judul_co} ({len(daftar_files)} File)")
        w_w, w_h = 520, min(460, 155 + len(daftar_files) * 50)
        self.update_idletasks()
        px = max(20, self.winfo_x() + (self.winfo_width() // 2) - (w_w // 2))
        py = max(20, self.winfo_y() + (self.winfo_height() // 2) - (w_h // 2))
        win.geometry(f"{w_w}x{w_h}+{px}+{py}")
        win.configure(fg_color=self.BG_MAIN)
        win.attributes("-topmost", True)

        hdr = ctk.CTkFrame(win, fg_color=self.BG_CARD, corner_radius=0, height=44)
        hdr.pack(fill="x", side="top")
        hdr.pack_propagate(False)
        ctk.CTkLabel(
            hdr,
            text=f"📎  DAFTAR LAMPIRAN{judul_co} ({len(daftar_files)} FILE)",
            font=ctk.CTkFont(size=12, weight="bold"),
            text_color="#89dceb"
        ).pack(side="left", padx=14, pady=10)

        footer = ctk.CTkFrame(win, fg_color=self.BG_CARD, corner_radius=0)
        footer.pack(fill="x", side="bottom")
        row_ftr = ctk.CTkFrame(footer, fg_color="transparent")
        row_ftr.pack(fill="x", padx=14, pady=8)

        scroll_f = ctk.CTkScrollableFrame(win, fg_color="transparent")
        scroll_f.pack(fill="both", expand=True, padx=12, pady=8)

        tombol_baris = []

        for idx_f, item_f in enumerate(daftar_files, start=1):
            row_f = ctk.CTkFrame(scroll_f, fg_color=self.BG_CARD, corner_radius=8, border_width=1, border_color="#313244")
            row_f.pack(fill="x", pady=4)
            lbl_nm = str(item_f.get('label') or f"Lampiran {idx_f}").strip()
            ctk.CTkLabel(
                row_f, text=f"{idx_f}. {lbl_nm}",
                font=ctk.CTkFont(size=11, weight="bold"), text_color="white",
                anchor="w", justify="left", wraplength=330
            ).pack(side="left", fill="x", expand=True, padx=(10, 6), pady=8)

            btn_one = ctk.CTkButton(
                row_f, text="⬇ Unduh", width=96, height=26,
                fg_color=self.COLOR_ACCENT, text_color="black", hover_color="#b4cffa",
                font=ctk.CTkFont(size=10, weight="bold")
            )
            btn_one.pack(side="right", padx=8, pady=6)
            tombol_baris.append((item_f, btn_one))

            def pilih_item(it=item_f, b=btn_one):
                if b.winfo_exists():
                    b.configure(text="⏳ Dimulai...", fg_color=self.COLOR_SUCCESS, text_color="black")
                    self.after(
                        1800,
                        lambda btn=b: btn.configure(text="⬇ Unduh Lagi", fg_color="#313244", text_color="white")
                        if btn.winfo_exists() else None
                    )
                callback_unduh(it, no_komplain=no_komplain)

            btn_one.configure(command=pilih_item)

        def unduh_semua():
            for it, b in tombol_baris:
                if b.winfo_exists():
                    b.configure(text="⏳ Dimulai...", fg_color=self.COLOR_SUCCESS, text_color="black")
                    self.after(
                        1800,
                        lambda btn=b: btn.configure(text="⬇ Unduh Lagi", fg_color="#313244", text_color="white")
                        if btn.winfo_exists() else None
                    )
                callback_unduh(it, no_komplain=no_komplain)
            self.tampilkan_toast_kecil(f"Memulai unduhan {len(daftar_files)} lampiran secara paralel...", 2400, "info")

        ctk.CTkButton(
            row_ftr,
            text=f"⬇  UNDUH SEMUA ({len(daftar_files)} FILE)",
            height=34,
            fg_color=self.COLOR_SUCCESS,
            text_color="black",
            hover_color="#8be9fd",
            font=ctk.CTkFont(size=11, weight="bold"),
            command=unduh_semua
        ).pack(side="left", fill="x", expand=True, padx=(0, 8))

        ctk.CTkButton(
            row_ftr,
            text="TUTUP",
            width=95,
            height=34,
            fg_color="#313244",
            hover_color="#45475a",
            font=ctk.CTkFont(size=11, weight="bold"),
            command=win.destroy
        ).pack(side="right")


    def _akuisisi_sesi_download(self, base_url, app_name, cek_batal_cb=None, on_antre_cb=None, max_paralel=3):
        """Ambil 1 sesi download terisolasi dari pool (maks. 3 paralel per server); antre otomatis jika penuh."""
        if not hasattr(self, '_dl_session_pools') or self._dl_session_pools is None:
            self._dl_session_pools = {}
        if not hasattr(self, '_dl_pool_semaphores') or self._dl_pool_semaphores is None:
            self._dl_pool_semaphores = {}

        key = (str(base_url).rstrip('/'), str(app_name).strip('/'))
        with self.lock_tiket:
            sem = self._dl_pool_semaphores.get(key)
            if sem is None:
                sem = threading.BoundedSemaphore(max(1, int(max_paralel)))
                self._dl_pool_semaphores[key] = sem
            pool_q = self._dl_session_pools.get(key)
            if pool_q is None:
                pool_q = queue.Queue()
                self._dl_session_pools[key] = pool_q

        acquired = sem.acquire(blocking=False)
        if not acquired:
            if callable(on_antre_cb):
                on_antre_cb()
            while not acquired:
                if callable(cek_batal_cb):
                    cek_batal_cb()
                acquired = sem.acquire(timeout=0.25)

        try:
            if callable(cek_batal_cb):
                cek_batal_cb()
            try:
                sesi = pool_q.get_nowait()
            except queue.Empty:
                sesi = requests.Session()
                try:
                    from requests.adapters import HTTPAdapter
                    adapter = HTTPAdapter(pool_connections=4, pool_maxsize=4)
                    sesi.mount('http://', adapter)
                    sesi.mount('https://', adapter)
                except Exception:
                    pass
                res_login = self._lakukan_login_http(sesi, key[0], key[1])
                if "login" in res_login.url.lower() and "Password ESS" in res_login.text:
                    raise RuntimeError("Login otomatis ke server komplain ditolak.")
            return sesi, sem, pool_q
        except Exception:
            try:
                sem.release()
            except Exception:
                pass
            raise


    def _lepas_sesi_download(self, sesi, sem, pool_q):
        """Kembalikan sesi ke pool dan lepaskan slot semaphore."""
        if sesi is not None and pool_q is not None:
            try:
                pool_q.put_nowait(sesi)
            except Exception:
                pass
        if sem is not None:
            try:
                sem.release()
            except Exception:
                pass


    def _ensure_dl_manager_ui(self):
        """Floating Download Manager dihapus; progres unduhan ditampilkan langsung di tab kanan LMP."""
        return None


    def _sinkronkan_dl_manager_ui(self):
        """Sinkronkan counter tab LMP dan render ulang daftar unduhan aktif di panel kanan."""
        try:
            self.update_count_kanan()
            self._render_panel_lampiran()
        except Exception:
            pass


    def _batal_satu_dl_task(self, task_id):
        """Batalkan 1 unduhan lampiran aktif dari panel LMP."""
        tasks = getattr(self, "_dl_active_tasks", None)
        if not isinstance(tasks, dict):
            return
        st = tasks.get(task_id)
        if not isinstance(st, dict):
            return
        co_tag = str(st.get("co_tag") or "").strip()
        st["cancelled"] = True
        st["done"] = True
        resp_now = st.get("resp")
        if resp_now is not None:
            try:
                resp_now.close()
            except Exception:
                pass
        self._hapus_baris_dl_task(task_id)
        lbl_b = f" {co_tag}" if co_tag else ""
        self.tampilkan_toast_kecil(f"Unduhan lampiran{lbl_b} dibatalkan", 2000, "warning")


    def _hapus_baris_dl_task(self, task_id):
        """Hapus 1 tugas download dari daftar aktif dan segarkan panel LMP."""
        tasks = getattr(self, "_dl_active_tasks", None)
        if not isinstance(tasks, dict):
            return
        st = tasks.pop(task_id, None)
        if isinstance(st, dict):
            st["done"] = True
            refs = st.get("ui_refs") or {}
            pb = refs.get("prog_bar")
            if pb is not None:
                try:
                    if pb.winfo_exists() and refs.get("pb_indet"):
                        pb.stop()
                except Exception:
                    pass
        self._sinkronkan_dl_manager_ui()


    def _batal_semua_dl_tasks(self):
        """Batalkan seluruh unduhan lampiran yang sedang berjalan maupun mengantre."""
        tasks = getattr(self, "_dl_active_tasks", None)
        if not isinstance(tasks, dict) or not tasks:
            self._sinkronkan_dl_manager_ui()
            return
        jml = len(tasks)
        for tid in list(tasks.keys()):
            st = tasks.get(tid)
            if isinstance(st, dict):
                st["cancelled"] = True
                st["done"] = True
                resp_now = st.get("resp")
                if resp_now is not None:
                    try:
                        resp_now.close()
                    except Exception:
                        pass
            tasks.pop(tid, None)
        self._sinkronkan_dl_manager_ui()
        self.tampilkan_toast_kecil(f"{jml} unduhan lampiran dibatalkan", 2200, "warning")


    def _tutup_kartu_download_lampiran(self, card_ref=None):
        """Kompatibilitas pemanggil lama."""
        if card_ref is None:
            self._batal_semua_dl_tasks()


    def buka_intip_lampiran(self, lampiran_info, no_komplain=""):
        if not lampiran_info:
            self.tampilkan_popup_modern("Lampiran", "Tidak ada file lampiran yang tersedia.", "info")
            return

        if not hasattr(self, "_dl_active_tasks") or self._dl_active_tasks is None:
            self._dl_active_tasks = {}

        info_preview = dict(lampiran_info) if isinstance(lampiran_info, dict) else {'type': 'get', 'url': str(lampiran_info)}
        co_tag = str(no_komplain or info_preview.get('no_komplain') or '').strip()
        label_awal = str(info_preview.get('label') or '').strip()

        # Cegah double-click identik pada file yang persis sama saat sedang berjalan
        dedup_key = (
            co_tag,
            str(info_preview.get('url') or ''),
            str(info_preview.get('source_id') or ''),
            str(info_preview.get('_origin_file_idx', '')),
            label_awal,
        )
        for st_eks in list(self._dl_active_tasks.values()):
            if (not st_eks.get("done")) and st_eks.get("dedup_key") == dedup_key:
                nm_info = f"{co_tag} • {label_awal}".strip(" •") or "lampiran ini"
                self.tampilkan_toast_kecil(f"Unduhan {nm_info} sudah sedang berjalan", 1800, "info")
                return

        self._dl_task_seq = int(getattr(self, "_dl_task_seq", 0)) + 1
        task_id = self._dl_task_seq

        prefix_co = f"[{co_tag}] " if co_tag else ""

        def format_judul_baris(teks_inti):
            gab = f"{prefix_co}{teks_inti}" if (prefix_co and not str(teks_inti).startswith(prefix_co)) else str(teks_inti)
            return gab[:28] + "..." if len(gab) > 31 else gab

        dl_state = {
            "task_id": task_id,
            "dedup_key": dedup_key,
            "co_tag": co_tag,
            "cancelled": False,
            "done": False,
            "queued": False,
            "resp": None,
            "start_ts": time.time(),
            "mode_indet": True,
            "ratio": 0.0,
            "file_txt": format_judul_baris(label_awal or "Menyiapkan lampiran..."),
            "size_txt": "Menghubungi server komplain...",
            "speed_txt": "",
            "ui_refs": {},
        }

        self._dl_active_tasks[task_id] = dl_state
        self._sinkronkan_dl_manager_ui()
        self.tampilkan_toast_kecil(f"📎 Mengunduh lampiran {co_tag or ''} — cek tab LMP di kanan".strip(), 2000, "info")

        def tick_timer_dl():
            if dl_state["done"] or task_id not in self._dl_active_tasks:
                return
            el = max(0, int(time.time() - dl_state["start_ts"]))
            mm, ss = divmod(el, 60)
            refs = dl_state.get("ui_refs") or {}
            lbl_t = refs.get("lbl_timer")
            if lbl_t is not None and lbl_t.winfo_exists():
                try:
                    lbl_t.configure(text=f"⏱ {mm:02d}:{ss:02d}")
                except Exception:
                    pass
            self.after(500, tick_timer_dl)

        self.after(500, tick_timer_dl)

        def update_ui_dl(file_txt=None, size_txt=None, speed_txt=None, ratio=None, indeterminate=None, queued_flag=None):
            if dl_state["done"] or dl_state["cancelled"]:
                return

            def _apply():
                if dl_state["done"] or dl_state["cancelled"]:
                    return
                perlu_rerender = False
                if queued_flag is not None and dl_state["queued"] != bool(queued_flag):
                    dl_state["queued"] = bool(queued_flag)
                    perlu_rerender = True
                if file_txt is not None:
                    dl_state["file_txt"] = format_judul_baris(file_txt)
                if size_txt is not None:
                    dl_state["size_txt"] = size_txt
                if speed_txt is not None:
                    dl_state["speed_txt"] = speed_txt
                if indeterminate is True:
                    dl_state["mode_indet"] = True
                elif indeterminate is False:
                    dl_state["mode_indet"] = False
                if ratio is not None:
                    dl_state["ratio"] = max(0.0, min(1.0, float(ratio)))
                    dl_state["mode_indet"] = False

                if perlu_rerender:
                    self._sinkronkan_dl_manager_ui()
                    return

                refs = dl_state.get("ui_refs") or {}
                card_w = refs.get("card")
                if card_w is None or not card_w.winfo_exists():
                    return
                try:
                    if file_txt is not None and refs.get("lbl_file") and refs["lbl_file"].winfo_exists():
                        refs["lbl_file"].configure(text=dl_state["file_txt"])
                    if size_txt is not None and refs.get("lbl_size") and refs["lbl_size"].winfo_exists():
                        refs["lbl_size"].configure(text=dl_state["size_txt"])
                    if speed_txt is not None and refs.get("lbl_speed") and refs["lbl_speed"].winfo_exists():
                        refs["lbl_speed"].configure(text=dl_state["speed_txt"])
                    pb = refs.get("prog_bar")
                    lbl_pct = refs.get("lbl_pct")
                    if pb is not None and pb.winfo_exists():
                        if dl_state["mode_indet"]:
                            if not refs.get("pb_indet"):
                                pb.configure(mode="indeterminate")
                                pb.start()
                                refs["pb_indet"] = True
                            if lbl_pct and lbl_pct.winfo_exists():
                                lbl_pct.configure(text="...")
                        else:
                            if refs.get("pb_indet"):
                                pb.stop()
                                pb.configure(mode="determinate")
                                refs["pb_indet"] = False
                            pb.set(dl_state["ratio"])
                            if lbl_pct and lbl_pct.winfo_exists():
                                lbl_pct.configure(text=f"{int(round(dl_state['ratio'] * 100))}%")
                except Exception:
                    pass

            self.after(0, _apply)

        def tutup_loading():
            self._hapus_baris_dl_task(task_id)

        def lapor_error_unduh(judul_err, pesan_err, tipe_err="error"):
            ada_lain = any(
                tid != task_id and not st.get("done")
                for tid, st in list(self._dl_active_tasks.items())
            )
            tutup_loading()
            if ada_lain:
                tag_p = f"[{co_tag}] " if co_tag else ""
                self.tampilkan_toast_kecil(f"{tag_p}{pesan_err}", 3500, tipe_err)
            else:
                self.tampilkan_popup_modern(judul_err, pesan_err, tipe_err)

        class _DownloadCancelled(Exception):
            pass

        def cek_batal():
            if dl_state["cancelled"]:
                raise _DownloadCancelled()

        def is_html_atau_xml(content_bytes):
            fc = (content_bytes or b"").lstrip()
            if not fc:
                return True
            low = fc[:200].lower()
            return (
                low.startswith(b"<html")
                or low.startswith(b"<!doc")
                or low.startswith(b"<?xml")
                or low.startswith(b"<partial-response")
            )

        def baca_stream_respons(resp_obj, fallback_label="lampiran"):
            """Baca response secara streaming dengan update progress real-time dan cek batal."""
            dl_state["resp"] = resp_obj
            cek_batal()

            cd_hdr = resp_obj.headers.get('Content-Disposition', '')
            m_cd = re.search(r'filename\*?=(?:UTF-8\'\')?["\']?([^";\n]+)["\']?', cd_hdr, re.IGNORECASE)
            nama_tampil = os.path.basename(m_cd.group(1).strip()) if m_cd else fallback_label

            cl_raw = str(resp_obj.headers.get('Content-Length', '') or '').strip()
            total_bytes = int(cl_raw) if cl_raw.isdigit() and int(cl_raw) > 0 else 0
            has_attachment = 'attachment' in cd_hdr.lower() or bool(m_cd)

            if total_bytes > 0:
                update_ui_dl(
                    file_txt=f"📥 {nama_tampil}",
                    size_txt=f"0 B / {self._format_ukuran_bytes(total_bytes)}",
                    speed_txt="",
                    ratio=0.0,
                    indeterminate=False
                )
            else:
                update_ui_dl(
                    file_txt=f"📥 {nama_tampil}",
                    size_txt="Menarik data dari server...",
                    speed_txt="",
                    indeterminate=True
                )

            buf = bytearray()
            dl_start = time.time()
            last_ui_ts = 0.0
            first_chunk = True

            try:
                for chunk in resp_obj.iter_content(chunk_size=16384):
                    cek_batal()
                    if not chunk:
                        continue
                    buf.extend(chunk)
                    now_t = time.time()

                    if first_chunk:
                        first_chunk = False
                        if (not has_attachment) and is_html_atau_xml(bytes(buf)):
                            update_ui_dl(
                                file_txt="🔄 Memeriksa respons server...",
                                size_txt="Mengecek redirect / dialog...",
                                speed_txt="",
                                indeterminate=True
                            )
                            continue

                    if (now_t - last_ui_ts) >= 0.12:
                        last_ui_ts = now_t
                        elapsed = max(0.05, now_t - dl_start)
                        speed_bps = len(buf) / elapsed
                        spd_str = f"{self._format_ukuran_bytes(speed_bps)}/s"
                        if total_bytes > 0:
                            ratio_now = min(1.0, len(buf) / total_bytes)
                            update_ui_dl(
                                size_txt=f"{self._format_ukuran_bytes(len(buf))} / {self._format_ukuran_bytes(total_bytes)}",
                                speed_txt=spd_str,
                                ratio=ratio_now,
                                indeterminate=False
                            )
                        else:
                            update_ui_dl(
                                size_txt=f"{self._format_ukuran_bytes(len(buf))} terunduh (aktif...)",
                                speed_txt=spd_str,
                                indeterminate=True
                            )
            finally:
                try:
                    resp_obj.close()
                except Exception:
                    pass
                if dl_state.get("resp") is resp_obj:
                    dl_state["resp"] = None

            cek_batal()
            raw_bytes_out = bytes(buf)
            if not is_html_atau_xml(raw_bytes_out):
                elapsed_end = max(0.05, time.time() - dl_start)
                spd_end = f"{self._format_ukuran_bytes(len(raw_bytes_out) / elapsed_end)}/s"
                size_final = (
                    f"{self._format_ukuran_bytes(len(raw_bytes_out))} / {self._format_ukuran_bytes(total_bytes)}"
                    if total_bytes > 0
                    else f"{self._format_ukuran_bytes(len(raw_bytes_out))} selesai"
                )
                update_ui_dl(size_txt=size_final, speed_txt=spd_end, ratio=1.0, indeterminate=False)
            return raw_bytes_out, resp_obj.headers, resp_obj.url

        def fetch_lampiran():
            sesi_pool = None
            sem_pool = None
            q_pool = None
            try:
                info = dict(info_preview)
                tipe = info.get('type', 'get')
                url_awal = str(info.get('url', '') or '').strip()
                tab_id = info.get('tab_id', 10)
                if not url_awal:
                    self.after(0, lambda: lapor_error_unduh("Lampiran", "URL lampiran kosong.", "warning"))
                    return

                base_url, app_name = self._parse_server_dari_url(url_awal)
                if not base_url:
                    ref_url = self.config_data.get(f"tab{tab_id}") or self.config_data.get("tab10") or self.config_data.get("tab1", "")
                    base_url, app_name = self._parse_server_dari_url(ref_url)

                headers = {
                    'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)'
                }

                t_teks_dl = self.get_http_timeout(min_read_sec=15)
                t_stream_dl = self.get_http_timeout(min_read_sec=20)

                # Akuisisi 1 slot sesi dari pool paralel (maks. 3 sesi serentak per server)
                cek_batal()
                if base_url and app_name:
                    sesi_pool, sem_pool, q_pool = self._akuisisi_sesi_download(
                        base_url,
                        app_name,
                        cek_batal_cb=cek_batal,
                        on_antre_cb=lambda: update_ui_dl(
                            file_txt=f"⏳ Antre: {label_awal or 'Lampiran'}",
                            size_txt="Menunggu slot paralel (maks. 3 aktif)...",
                            speed_txt="ANTRE",
                            indeterminate=True,
                            queued_flag=True
                        ),
                        max_paralel=3
                    )
                    session = sesi_pool
                    update_ui_dl(queued_flag=False, speed_txt="")
                else:
                    session = self.sessions.get(tab_id) or self.sessions.get(10) or self.sessions.get(1)

                if not session:
                    self.after(0, lambda: lapor_error_unduh("Lampiran Gagal", "Sesi server belum tersedia.", "error"))
                    return

                def get_teks_auto_login(target_u, timeout_pair=None):
                    cek_batal()
                    tp = t_teks_dl
                    r = session.get(target_u, headers=headers, timeout=tp)
                    if self._cek_halaman_login(r) and base_url and app_name:
                        update_ui_dl(file_txt="🔑 Login ulang ke server komplain...", size_txt="Memperbarui sesi...", indeterminate=True)
                        self._lakukan_login_http(session, base_url, app_name)
                        cek_batal()
                        r = session.get(target_u, headers=headers, timeout=tp)
                    return r

                def get_stream_auto_login(target_u, timeout_pair=None):
                    cek_batal()
                    tp = t_stream_dl
                    r = session.get(target_u, headers=headers, timeout=tp, stream=True)
                    raw_b, hdrs, fin_url = baca_stream_respons(r, fallback_label=label_awal or "lampiran")
                    if is_html_atau_xml(raw_b):
                        txt_c = raw_b.decode('utf-8', errors='ignore')
                        if ("login" in str(fin_url).lower() or "Password ESS" in txt_c or 'id="loginForm"' in txt_c) and base_url and app_name:
                            update_ui_dl(file_txt="🔑 Login ulang ke server komplain...", size_txt="Memperbarui sesi...", indeterminate=True)
                            self._lakukan_login_http(session, base_url, app_name)
                            cek_batal()
                            r2 = session.get(target_u, headers=headers, timeout=tp, stream=True)
                            return baca_stream_respons(r2, fallback_label=label_awal or "lampiran")
                    return raw_b, hdrs, fin_url

                def eksekusi_satu_entri_download(entri_dl, vs_aktif, referer_url, mode_ajax_paksa=None):
                    """Eksekusi 1 entri (GET atau POST AJAX / non-AJAX) dan kembalikan (raw_bytes, headers, final_url)."""
                    cek_batal()
                    t_ent = entri_dl.get('type', 'post')
                    lbl_ent = entri_dl.get('label') or label_awal or 'lampiran'

                    if t_ent == 'get':
                        u_get = str(entri_dl.get('url') or '').strip()
                        if u_get.lower().startswith('data:image/'):
                            import base64
                            m_b64 = re.match(r'^data:(image/[a-zA-Z0-9.+-]+);base64,(.*)$', u_get, re.DOTALL)
                            if m_b64:
                                return base64.b64decode(m_b64.group(2)), {'Content-Type': m_b64.group(1)}, referer_url
                        return get_stream_auto_login(u_get, timeout_pair=(10, 20))

                    source_id = entri_dl.get('source_id') or ''
                    form_id = entri_dl.get('form_id') or (source_id.split(':')[0] if ':' in source_id else 'form')
                    post_url = entri_dl.get('action_url') or entri_dl.get('url') or referer_url

                    payload = {}
                    if isinstance(entri_dl.get('extra_fields'), dict):
                        payload.update(entri_dl['extra_fields'])
                    payload[form_id] = form_id
                    if source_id:
                        payload[source_id] = source_id
                    if isinstance(entri_dl.get('submit_params'), dict):
                        payload.update(entri_dl['submit_params'])
                    if isinstance(entri_dl.get('pf_params'), dict):
                        payload.update(entri_dl['pf_params'])
                    if vs_aktif:
                        payload['javax.faces.ViewState'] = vs_aktif

                    pakai_ajax = bool(entri_dl.get('is_ajax')) if mode_ajax_paksa is None else bool(mode_ajax_paksa)
                    h_post = dict(headers)
                    h_post['Referer'] = referer_url or post_url
                    h_post['Content-Type'] = 'application/x-www-form-urlencoded'

                    if pakai_ajax and source_id:
                        payload['javax.faces.partial.ajax'] = 'true'
                        payload['javax.faces.source'] = source_id
                        payload['javax.faces.partial.execute'] = entri_dl.get('execute_target') or source_id
                        payload['javax.faces.partial.render'] = entri_dl.get('render_target') or '@all'
                        h_post['Faces-Request'] = 'partial/ajax'
                        h_post['X-Requested-With'] = 'XMLHttpRequest'

                    update_ui_dl(
                        file_txt=f"📡 Membuka {lbl_ent}...",
                        size_txt="Menunggu respons server...",
                        speed_txt="",
                        indeterminate=True
                    )
                    r_p = session.post(post_url, data=payload, headers=h_post, timeout=t_stream_dl, stream=True)
                    return baca_stream_respons(r_p, fallback_label=lbl_ent)

                def unduh_file_step2_dengan_fallback(target_file, vs_pakai, ref_pakai):
                    """Jalankan Step 2 unduh file dengan fallback redirect & kebalikan mode AJAX."""
                    raw_2, hdrs_2, url_2 = eksekusi_satu_entri_download(target_file, vs_pakai, ref_pakai)
                    if not is_html_atau_xml(raw_2):
                        return raw_2, hdrs_2, url_2

                    txt_2 = raw_2.decode('utf-8', errors='ignore')
                    m_red2 = re.search(r'<redirect\s+url=["\']([^"\']+)["\']', txt_2, re.IGNORECASE)
                    if m_red2:
                        u_red2 = urljoin(url_2, m_red2.group(1).replace('&amp;', '&'))
                        return get_stream_auto_login(u_red2, timeout_pair=(10, 20))

                    if target_file.get('type') == 'post':
                        vs_2 = self.extract_viewstate(txt_2) or vs_pakai
                        raw_2b, hdrs_2b, url_2b = eksekusi_satu_entri_download(
                            target_file, vs_2, url_2, mode_ajax_paksa=not bool(target_file.get('is_ajax'))
                        )
                        if not is_html_atau_xml(raw_2b):
                            return raw_2b, hdrs_2b, url_2b
                        txt_2b = raw_2b.decode('utf-8', errors='ignore')
                        m_red2b = re.search(r'<redirect\s+url=["\']([^"\']+)["\']', txt_2b, re.IGNORECASE)
                        if m_red2b:
                            u_red2b = urljoin(url_2b, m_red2b.group(1).replace('&amp;', '&'))
                            return get_stream_auto_login(u_red2b, timeout_pair=(10, 20))
                        return raw_2b, hdrs_2b, url_2b

                    return raw_2, hdrs_2, url_2

                def buka_detail_dan_dialog_di_sesi_ini(detail_url_coba, trigger_idx_target=None):
                    """Buka halaman detail di sesi milik worker ini lalu klik trigger 'N lampiran'."""
                    kandidat_urls = [detail_url_coba]
                    if re.search(r'status=1\b', detail_url_coba):
                        kandidat_urls.append(re.sub(r'status=1\b', 'status=2', detail_url_coba))
                        kandidat_urls.append(re.sub(r'status=1\b', 'status=5', detail_url_coba))
                    elif re.search(r'status=5\b', detail_url_coba):
                        kandidat_urls.append(re.sub(r'status=5\b', 'status=2', detail_url_coba))
                        kandidat_urls.append(re.sub(r'status=5\b', 'status=1', detail_url_coba))

                    res_prep = None
                    soup_prep = None
                    fresh_info = None
                    for u_coba in kandidat_urls:
                        r_p = get_teks_auto_login(u_coba, timeout_pair=(10, 15))
                        try:
                            s_p = BeautifulSoup(r_p.text, 'lxml')
                        except Exception:
                            s_p = BeautifulSoup(r_p.text, 'html.parser')
                        f_inf = self._ekstrak_info_lampiran_dari_soup(s_p, r_p.url, base_url or '', tab_id)
                        if res_prep is None:
                            res_prep, soup_prep = r_p, s_p
                        if f_inf:
                            res_prep, soup_prep, fresh_info = r_p, s_p, f_inf
                            break

                    if not fresh_info:
                        return None, None, None, []

                    if fresh_info.get('type') == 'get' and fresh_info.get('url'):
                        return "DIRECT_GET", fresh_info['url'], None, []

                    vs_fresh = self.extract_viewstate(res_prep.text if res_prep is not None else "") or self.view_states.get(tab_id) or ""
                    ref_url = res_prep.url if res_prep is not None else detail_url_coba
                    daftar_trigger = fresh_info.get('items') if isinstance(fresh_info.get('items'), list) and fresh_info.get('items') else [fresh_info]

                    if trigger_idx_target is not None and 0 <= trigger_idx_target < len(daftar_trigger):
                        enum_triggers = [(trigger_idx_target, daftar_trigger[trigger_idx_target])]
                    else:
                        enum_triggers = list(enumerate(daftar_trigger))

                    semua_file_dialog = []
                    vs_cursor = vs_fresh
                    last_raw_step1 = b""
                    last_hdrs_step1 = {}
                    last_url_step1 = ref_url

                    for idx_tr, ent_tr in enum_triggers:
                        cek_batal()
                        raw_1, hdrs_1, url_1 = eksekusi_satu_entri_download(ent_tr, vs_cursor, ref_url)
                        last_raw_step1, last_hdrs_step1, last_url_step1 = raw_1, hdrs_1, url_1

                        if not is_html_atau_xml(raw_1):
                            return "DIRECT_BYTES", (raw_1, hdrs_1, url_1), None, []

                        txt_1 = raw_1.decode('utf-8', errors='ignore')
                        vs_cursor = self.extract_viewstate(txt_1) or vs_cursor

                        m_red1 = re.search(r'<redirect\s+url=["\']([^"\']+)["\']', txt_1, re.IGNORECASE)
                        if m_red1:
                            u_red1 = urljoin(url_1, m_red1.group(1).replace('&amp;', '&'))
                            return "DIRECT_GET", u_red1, None, []

                        files_dlg = self._ekstrak_file_dari_dialog_lampiran(txt_1, soup_prep, url_1, base_url or '', tab_id)
                        if not files_dlg and ent_tr.get('type') == 'post':
                            raw_alt, hdrs_alt, url_alt = eksekusi_satu_entri_download(
                                ent_tr, vs_cursor, ref_url, mode_ajax_paksa=not bool(ent_tr.get('is_ajax'))
                            )
                            if not is_html_atau_xml(raw_alt):
                                return "DIRECT_BYTES", (raw_alt, hdrs_alt, url_alt), None, []
                            txt_alt = raw_alt.decode('utf-8', errors='ignore')
                            vs_cursor = self.extract_viewstate(txt_alt) or vs_cursor
                            m_red_alt = re.search(r'<redirect\s+url=["\']([^"\']+)["\']', txt_alt, re.IGNORECASE)
                            if m_red_alt:
                                u_red_alt = urljoin(url_alt, m_red_alt.group(1).replace('&amp;', '&'))
                                return "DIRECT_GET", u_red_alt, None, []
                            files_dlg = self._ekstrak_file_dari_dialog_lampiran(txt_alt, soup_prep, url_alt, base_url or '', tab_id)
                            if files_dlg:
                                last_raw_step1, last_hdrs_step1, last_url_step1 = raw_alt, hdrs_alt, url_alt

                        session._last_dialog_sig = (ref_url, idx_tr)
                        for idx_f_dlg, f_item in enumerate(files_dlg):
                            f_copy = dict(f_item)
                            f_copy['_direct_file_ready'] = True
                            f_copy['_vs_ready'] = vs_cursor
                            f_copy['_referer_ready'] = last_url_step1
                            f_copy['_origin_session_id'] = id(session)
                            f_copy['_origin_detail_url'] = ref_url
                            f_copy['_origin_trigger_idx'] = idx_tr
                            f_copy['_origin_file_idx'] = idx_f_dlg
                            f_copy['no_komplain'] = co_tag
                            semua_file_dialog.append(f_copy)

                    return "DIALOG_FILES", (last_raw_step1, last_hdrs_step1, last_url_step1), ref_url, semua_file_dialog

                def jalankan_alur_unduh(detail_url_coba, info_fallback):
                    """Alur lengkap 2-tahap yang aman berjalan paralel pada beberapa sesi sekaligus."""
                    cek_batal()
                    update_ui_dl(
                        file_txt=f"🔐 Menyiapkan {label_awal or 'detail lampiran'}...",
                        size_txt="Mengambil ViewState terbaru...",
                        speed_txt="",
                        indeterminate=True
                    )

                    # Mode file spesifik dari Popup Daftar Lampiran (aman untuk paralel lintas sesi!)
                    if info_fallback.get('_direct_file_ready'):
                        if info_fallback.get('type') == 'get':
                            return unduh_file_step2_dengan_fallback(
                                info_fallback,
                                info_fallback.get('_vs_ready', ''),
                                info_fallback.get('_referer_ready') or detail_url_coba
                            ), None

                        # Fast path: sesi ini sama persis dengan sesi yang barusan membuka dialog tersebut
                        same_sess = (
                            id(session) == info_fallback.get('_origin_session_id')
                            and getattr(session, '_last_dialog_sig', None) == (
                                info_fallback.get('_origin_detail_url'),
                                info_fallback.get('_origin_trigger_idx')
                            )
                        )
                        if same_sess and info_fallback.get('_vs_ready'):
                            raw_fast, hdrs_fast, url_fast = unduh_file_step2_dengan_fallback(
                                info_fallback,
                                info_fallback['_vs_ready'],
                                info_fallback.get('_referer_ready') or detail_url_coba
                            )
                            session._last_dialog_sig = None
                            if not is_html_atau_xml(raw_fast):
                                return (raw_fast, hdrs_fast, url_fast), None

                        # Sesi paralel baru (atau sesi lain): buka ulang dialog di sesi ini lalu cocokkan file target
                        orig_det_u = info_fallback.get('_origin_detail_url') or detail_url_coba
                        orig_tr_idx = info_fallback.get('_origin_trigger_idx')
                        status_d, payload_d, _ref_d, files_fresh = buka_detail_dan_dialog_di_sesi_ini(
                            orig_det_u, trigger_idx_target=orig_tr_idx
                        )
                        if status_d == "DIRECT_GET":
                            return get_stream_auto_login(payload_d, timeout_pair=(10, 20)), None
                        if status_d == "DIRECT_BYTES":
                            return payload_d, None
                        if files_fresh:
                            tgt_src = info_fallback.get('source_id')
                            tgt_lbl = info_fallback.get('label')
                            tgt_idx = info_fallback.get('_origin_file_idx')
                            cocok_f = None
                            for ff in files_fresh:
                                if tgt_src and ff.get('source_id') == tgt_src:
                                    cocok_f = ff
                                    break
                            if cocok_f is None and tgt_lbl:
                                for ff in files_fresh:
                                    if ff.get('label') == tgt_lbl:
                                        cocok_f = ff
                                        break
                            if cocok_f is None and isinstance(tgt_idx, int) and 0 <= tgt_idx < len(files_fresh):
                                cocok_f = files_fresh[tgt_idx]
                            if cocok_f is None:
                                cocok_f = files_fresh[0]
                            session._last_dialog_sig = None
                            return unduh_file_step2_dengan_fallback(
                                cocok_f, cocok_f['_vs_ready'], cocok_f['_referer_ready']
                            ), None
                        return (b"<html><body>Lampiran tidak ditemukan pada tiket ini.</body></html>", {}, orig_det_u), None

                    # Mode klik tombol kartu tiket ("📎 N Lampiran")
                    status_s1, payload_s1, _ref_s1, semua_file_dialog = buka_detail_dan_dialog_di_sesi_ini(detail_url_coba)
                    if status_s1 is None:
                        return (b"<html><body>Lampiran tidak ditemukan pada tiket ini.</body></html>", {}, detail_url_coba), None
                    if status_s1 == "DIRECT_GET":
                        return get_stream_auto_login(payload_s1, timeout_pair=(10, 20)), None
                    if status_s1 == "DIRECT_BYTES":
                        return payload_s1, None

                    # Jika ditemukan lebih dari 1 file -> tampilkan popup pilihan file (dengan tombol Unduh Semua)
                    if len(semua_file_dialog) > 1:
                        return None, semua_file_dialog

                    # Jika tepat 1 file di dalam dialog -> langsung unduh otomatis (Step 2)
                    if len(semua_file_dialog) == 1:
                        target_file = semua_file_dialog[0]
                        session._last_dialog_sig = None
                        return unduh_file_step2_dengan_fallback(
                            target_file, target_file['_vs_ready'], target_file['_referer_ready']
                        ), None

                    return payload_s1, None

                file_content = b""
                res_headers = {}
                res_final_url = url_awal
                daftar_pilih_multi = None

                if tipe == 'get' and not info.get('_direct_file_ready'):
                    file_content, res_headers, res_final_url = get_stream_auto_login(url_awal, timeout_pair=(10, 20))
                    if is_html_atau_xml(file_content) and info.get('detail_url'):
                        res_pack, daftar_pilih_multi = jalankan_alur_unduh(info['detail_url'], info)
                        if res_pack is not None:
                            file_content, res_headers, res_final_url = res_pack
                else:
                    res_pack, daftar_pilih_multi = jalankan_alur_unduh(url_awal, info)
                    if res_pack is not None:
                        file_content, res_headers, res_final_url = res_pack
                        if is_html_atau_xml(file_content):
                            txt_chk = file_content.decode('utf-8', errors='ignore')
                            if ("login" in str(res_final_url).lower() or "Password ESS" in txt_chk or 'id="loginForm"' in txt_chk) and base_url and app_name:
                                update_ui_dl(file_txt="🔑 Sesi habis, login ulang...", size_txt="Mengulang unduhan...", indeterminate=True)
                                self._lakukan_login_http(session, base_url, app_name)
                                res_pack2, daftar_pilih_multi = jalankan_alur_unduh(url_awal, info)
                                if res_pack2 is not None:
                                    file_content, res_headers, res_final_url = res_pack2

                cek_batal()

                # Jika ada >1 file lampiran di dalam dialog, tampilkan daftar pilihan file ke user
                if daftar_pilih_multi:
                    self.after(0, tutup_loading)
                    self.after(0, lambda df=daftar_pilih_multi, nk=co_tag: self._tampilkan_popup_pilih_lampiran(df, self.buka_intip_lampiran, no_komplain=nk))
                    return

                # Cek apakah server masih mengembalikan HTML/XML (bukan file biner)
                if is_html_atau_xml(file_content):
                    txt_err = file_content.decode('utf-8', errors='ignore')
                    try:
                        dbg_path = os.path.join(tempfile.gettempdir(), "coweb_lampiran_debug.html")
                        with open(dbg_path, "w", encoding="utf-8", errors="ignore") as f_dbg:
                            f_dbg.write(txt_err[:200000])
                    except Exception:
                        pass
                    pesan_detail = "Server mengembalikan halaman HTML, bukan file lampiran."
                    if "login" in str(res_final_url).lower() or "Password ESS" in txt_err or 'id="loginForm"' in txt_err:
                        pesan_detail = "Sesi login ditolak oleh server komplain. Cek kembali koneksi/akun login."
                    elif "tidak ditemukan" in txt_err.lower():
                        pesan_detail = "Lampiran tidak ditemukan pada tiket ini."
                    self.after(0, lambda m=pesan_detail: lapor_error_unduh("Gagal Unduh Lampiran", m, "error"))
                    return

                # Baca nama file & ekstensi dari header Content-Disposition
                ext = ""
                orig_name = ""
                content_disp = res_headers.get('Content-Disposition', '')
                match_disp = re.search(r'filename\*?=(?:UTF-8\'\')?["\']?([^";\n]+)["\']?', content_disp, re.IGNORECASE)
                if match_disp:
                    orig_name = os.path.basename(match_disp.group(1).strip())
                    orig_name = re.sub(r'[\\/:*?"<>|]+', '_', orig_name)
                    ext = os.path.splitext(orig_name)[1].lower()

                # Fallback ekstensi dari Content-Type
                if not ext:
                    c_type = res_headers.get('Content-Type', '').lower()
                    if 'jpeg' in c_type or 'jpg' in c_type: ext = '.jpg'
                    elif 'png' in c_type: ext = '.png'
                    elif 'pdf' in c_type: ext = '.pdf'
                    elif 'zip' in c_type: ext = '.zip'
                    elif 'rar' in c_type: ext = '.rar'
                    elif 'spreadsheet' in c_type or 'excel' in c_type or 'xls' in c_type: ext = '.xlsx'
                    elif 'text/plain' in c_type: ext = '.txt'

                # Verifikasi Magic Bytes agar file gambar/PDF/ZIP tidak salah ekstensi
                idx_jpg = file_content.find(b'\xff\xd8\xff', 0, 2000)
                idx_png = file_content.find(b'\x89PNG', 0, 2000)
                idx_pdf = file_content.find(b'%PDF', 0, 2000)
                idx_zip = file_content.find(b'PK\x03\x04', 0, 2000)
                idx_rar = file_content.find(b'Rar!\x1a\x07', 0, 2000)
                idx_xls = file_content.find(b'\xd0\xcf\x11\xe0', 0, 2000)

                if idx_jpg != -1:
                    file_content = file_content[idx_jpg:]
                    ext = '.jpg'
                elif idx_png != -1:
                    file_content = file_content[idx_png:]
                    ext = '.png'
                elif idx_pdf != -1:
                    file_content = file_content[idx_pdf:]
                    ext = '.pdf'
                elif not ext:
                    if idx_zip != -1: ext = '.zip'
                    elif idx_rar != -1: ext = '.rar'
                    elif idx_xls != -1: ext = '.xls'

                if not ext:
                    ext = '.bin'

                ts_unik = int(time.time() * 1000) % 1000000
                if orig_name:
                    stem, _ = os.path.splitext(orig_name)
                    filename = f"{stem[:45]}_{ts_unik}{ext}"
                else:
                    filename = f"lampiran_tiket_{ts_unik}{ext}"

                nama_preview = orig_name or label_awal or filename
                judul_preview = f"{co_tag} - {nama_preview}" if co_tag else nama_preview

                # Simpan file sumber ke folder LAMPIRAN_DIR agar masuk History & bisa dihapus bersih
                cek_batal()
                os.makedirs(LAMPIRAN_DIR, exist_ok=True)
                saved_path = os.path.join(LAMPIRAN_DIR, filename)
                with open(saved_path, 'wb') as f:
                    f.write(file_content)

                self._catat_history_lampiran(co_tag, nama_preview, saved_path, len(file_content), ext)
                self.after(0, lambda nm=nama_preview: self.tampilkan_toast_kecil(f"📎 Lampiran berhasil terdownload: {nm}", 2600, "success"))

                # Preview untuk Gambar (JPG, PNG, WEBP, BMP)
                if ext in ['.jpg', '.jpeg', '.png', '.webp', '.bmp']:
                    update_ui_dl(file_txt=f"🖼 Membuka preview {nama_preview}...", ratio=1.0, indeterminate=False)
                    try:
                        raw_bytes = io.BytesIO(file_content)
                        with Image.open(raw_bytes) as img:
                            img.load()
                            pil_img = img.convert("RGB")

                        MAX_DIM = 1920
                        resample_bi = getattr(getattr(Image, "Resampling", Image), "BILINEAR", Image.BILINEAR)
                        if pil_img.size[0] > MAX_DIM or pil_img.size[1] > MAX_DIM:
                            pil_img.thumbnail((MAX_DIM, MAX_DIM), resample_bi)

                        cek_batal()
                        self.after(0, tutup_loading)
                        self.after(0, lambda img_obj=pil_img, jp=judul_preview, nm=nama_preview: self._tampilkan_popup_gambar(img_obj, judul_file=jp, default_filename=nm))
                        return
                    except _DownloadCancelled:
                        raise
                    except Exception:
                        pass

                update_ui_dl(file_txt=f"📂 Membuka {nama_preview}...", ratio=1.0, indeterminate=False)
                self.after(0, tutup_loading)
                try:
                    os.startfile(saved_path)
                except Exception:
                    import subprocess
                    subprocess.call(['start', '', saved_path], shell=True)

            except _DownloadCancelled:
                self.after(0, tutup_loading)
            except requests.exceptions.Timeout:
                if not dl_state["cancelled"]:
                    batas_txt = f">{max(20, self.get_timeout_ekstrak_detik())} detik"
                    self.after(0, lambda bt=batas_txt: lapor_error_unduh("Timeout Lampiran", f"Server tidak merespons {bt} saat mengunduh lampiran.\nSilakan coba klik lampiran lagi.", "warning"))
            except Exception as e:
                if not dl_state["cancelled"]:
                    err_s = str(e)
                    self.after(0, lambda err=err_s: lapor_error_unduh("Koneksi Terputus", f"Gagal mengunduh lampiran:\n{err}", "error"))
            finally:
                if sem_pool is not None:
                    self._lepas_sesi_download(sesi_pool, sem_pool, q_pool)

        threading.Thread(target=fetch_lampiran, daemon=True).start()


    def _tampilkan_popup_gambar(self, pil_image, judul_file="", default_filename="lampiran_komplain.jpg"):
        win_img = ctk.CTkToplevel(self)
        judul_bar = f"Preview: {judul_file} (Scroll: Zoom | Drag: Geser)" if judul_file else "Preview Lampiran (Scroll: Zoom | Drag: Geser)"
        win_img.title(judul_bar)

        # Geser posisi jendela sedikit bertingkat bila beberapa preview gambar dibuka bersamaan
        off_idx = int(getattr(self, "_dl_preview_offset", 0)) % 5
        self._dl_preview_offset = off_idx + 1
        self.update_idletasks()
        base_x = max(20, self.winfo_x() + 90 + off_idx * 32)
        base_y = max(20, self.winfo_y() + 60 + off_idx * 28)
        win_img.geometry(f"850x700+{base_x}+{base_y}")
        win_img.attributes("-topmost", True)

        frame_wadah = ctk.CTkFrame(win_img, fg_color=self.BG_MAIN, corner_radius=10)
        frame_wadah.pack(fill="both", expand=True, padx=10, pady=10)

        canvas = tk.Canvas(frame_wadah, bg="#1e1e2e", highlightthickness=0)
        canvas.pack(fill="both", expand=True, pady=(0, 10))

        state = {"zoom": 1.0, "img_x": 0, "img_y": 0, "drag_x": 0, "drag_y": 0, "tk_img": None}
        orig_w, orig_h = pil_image.size
        ratio = min(800 / orig_w, 600 / orig_h)
        state["zoom"] = ratio
        resample_bi = getattr(getattr(Image, "Resampling", Image), "BILINEAR", Image.BILINEAR)

        def render_image():
            new_w = max(10, int(orig_w * state["zoom"]))
            new_h = max(10, int(orig_h * state["zoom"]))
            resized = pil_image.resize((new_w, new_h), resample_bi)
            state["tk_img"] = ImageTk.PhotoImage(resized)
            canvas.delete("all")
            canvas.create_image(state["img_x"], state["img_y"], image=state["tk_img"], anchor="center")

        def on_mousewheel(event):
            state["zoom"] *= (1.15 if event.delta > 0 else 0.85)
            render_image()

        def on_button_press(event):
            state["drag_x"], state["drag_y"] = event.x, event.y

        def on_mouse_drag(event):
            dx = event.x - state["drag_x"]
            dy = event.y - state["drag_y"]
            state["img_x"] += dx
            state["img_y"] += dy
            state["drag_x"], state["drag_y"] = event.x, event.y
            render_image()

        def reset_view():
            state["zoom"] = ratio
            win_img.update_idletasks()
            state["img_x"] = canvas.winfo_width() / 2
            state["img_y"] = canvas.winfo_height() / 2
            render_image()

        canvas.bind("<MouseWheel>", on_mousewheel)
        canvas.bind("<ButtonPress-1>", on_button_press)
        canvas.bind("<B1-Motion>", on_mouse_drag)
        win_img.after(50, reset_view)

        nama_simpan_awal = str(default_filename or "lampiran_komplain.jpg").strip()
        if not nama_simpan_awal.lower().endswith((".jpg", ".jpeg", ".png")):
            nama_simpan_awal = os.path.splitext(nama_simpan_awal)[0] + ".jpg"

        def simpan_ke_disk():
            import tkinter.filedialog as fd
            filepath = fd.asksaveasfilename(
                parent=win_img,
                title="Simpan Lampiran",
                initialfile=nama_simpan_awal,
                defaultextension=".jpg",
                filetypes=[("JPEG Image", "*.jpg"), ("PNG Image", "*.png")]
            )
            if filepath:
                try:
                    fmt = "PNG" if filepath.lower().endswith(".png") else "JPEG"
                    if fmt == "PNG":
                        pil_image.save(filepath, "PNG")
                    else:
                        pil_image.save(filepath, "JPEG", quality=90)
                    self.tampilkan_popup_modern("Tersimpan!", f"Lampiran sukses diamankan di:\n{filepath}", "info")
                except Exception as e:
                    self.tampilkan_popup_modern("Gagal Menyimpan", f"Terjadi kesalahan:\n{e}", "error")

        btn_frame = ctk.CTkFrame(frame_wadah, fg_color="transparent")
        btn_frame.pack(fill="x")

        ctk.CTkButton(btn_frame, text="🔄 RESET", width=90, height=32, fg_color="#313244", hover_color="#45475a", font=ctk.CTkFont(weight="bold"), command=reset_view).pack(side="left")
        ctk.CTkButton(btn_frame, text="💾 SIMPAN JPG", width=120, height=32, fg_color=self.COLOR_SUCCESS, text_color="black", hover_color="#8be9fd", font=ctk.CTkFont(weight="bold"), command=simpan_ke_disk).pack(side="left", padx=10)
        ctk.CTkButton(btn_frame, text="TUTUP PREVIEW", width=120, height=32, fg_color=self.COLOR_ACCENT, text_color="black", font=ctk.CTkFont(weight="bold"), command=win_img.destroy).pack(side="right")

