#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
Agen Sinkron Dapodik -> MySchool
================================

Berjalan di komputer yang terpasang aplikasi Dapodik. Menarik data
lewat WebService Dapodik (port 5774), lalu mendorongnya ke API
MySchool. Meniru pola agen sinkron ARKAS yang sudah dipakai untuk
Kelola BOS.

Perintah:
  py sinkron_dapodik.py tes              tes koneksi Dapodik + MySchool
  py sinkron_dapodik.py tarik            tarik data Dapodik, simpan JSON
  py sinkron_dapodik.py sinkron          tarik lalu kirim ke MySchool
  py sinkron_dapodik.py sinkron --kering tarik saja (sama seperti tarik)
  py sinkron_dapodik.py sinkron --pratinjau
                                         kirim untuk DIHITUNG saja:
                                         MySchool membalas rekap
                                         (baru/berubah/tetap) TANPA
                                         menyimpan apa pun
  py sinkron_dapodik.py kirim-nilai      kirim nilai rapor FINAL dari
                                         MySchool ke Dapodik
                                         (postMatevRapor + postNilai)
  py sinkron_dapodik.py cek-nilai        diagnosis: isi matev_rapor &
                                         nilai_rapor menurut Dapodik
  py sinkron_dapodik.py kirim-nilai --kering
                                         tampilkan paket nilai saja,
                                         TIDAK mengirim ke Dapodik
  py sinkron_dapodik.py kirim-nilai --rombel "Kelas 1"
                                         batasi satu rombel (uji coba)

Konfigurasi lewat file .env di folder yang sama (lihat .env.contoh):
  DAPODIK_HOST, DAPODIK_PORT, DAPODIK_TOKEN, DAPODIK_NPSN,
  SEMESTER_DAPODIK, MYSCHOOL_URL, MYSCHOOL_TOKEN
  KKM_KOGNITIF (pilihan, bawaan 70) - KKM untuk kirim nilai.

Hanya memakai pustaka standar Python (3.10+), tanpa pip install.
"""

import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime

BATAS_HALAMAN = 200  # pengaman pagination


# ────────────────────────────────────────────────────────────────
# Konfigurasi
# ────────────────────────────────────────────────────────────────
def muat_konfigurasi():
    folder = os.path.dirname(os.path.abspath(__file__))
    env_path = os.path.join(folder, ".env")
    konfigurasi = {}
    if os.path.exists(env_path):
        with open(env_path, encoding="utf-8") as f:
            for baris in f:
                baris = baris.strip()
                if not baris or baris.startswith("#") or "=" not in baris:
                    continue
                kunci, _, nilai = baris.partition("=")
                konfigurasi[kunci.strip()] = nilai.strip()
    # Variabel lingkungan menimpa file .env
    for kunci in (
        "DAPODIK_HOST", "DAPODIK_PORT", "DAPODIK_TOKEN", "DAPODIK_NPSN",
        "SEMESTER_DAPODIK", "MYSCHOOL_URL", "MYSCHOOL_TOKEN",
    ):
        if os.environ.get(kunci):
            konfigurasi[kunci] = os.environ[kunci]
    konfigurasi.setdefault("DAPODIK_HOST", "127.0.0.1")
    konfigurasi.setdefault("DAPODIK_PORT", "5774")
    konfigurasi.setdefault("DAPODIK_BASE", "/WebService")
    return konfigurasi


def wajib(konfigurasi, kunci):
    nilai = konfigurasi.get(kunci, "").strip()
    if not nilai:
        print(f"Kesalahan: {kunci} belum diisi di file .env")
        sys.exit(2)
    return nilai


# ────────────────────────────────────────────────────────────────
# HTTP sederhana
# ────────────────────────────────────────────────────────────────
def http_json(url, token=None, data=None, timeout=120):
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    body = None
    if data is not None:
        body = json.dumps(data).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=body, headers=headers,
                                 method="POST" if data is not None else "GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            teks = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        teks = e.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {e.code} dari {url} -> {teks[:300]}")
    except urllib.error.URLError as e:
        raise RuntimeError(f"Tidak bisa menghubungi {url} -> {e.reason}")
    try:
        return json.loads(teks)
    except json.JSONDecodeError:
        raise RuntimeError(f"Balasan bukan JSON dari {url} -> {teks[:300]}")


def http_form(url, token=None, data=None, timeout=120):
    """POST form-urlencoded (gaya WebService Dapodik untuk post*).

    Balasan diuraikan sebagai JSON bila bisa; bila bukan JSON,
    teks mentahnya dikembalikan sebagai {'raw': ...} supaya
    pemanggil tetap dapat menampilkannya untuk diagnosis.
    """
    headers = {"Accept": "application/json"}
    if token:
        headers["Authorization"] = "Bearer " + token
    body = urllib.parse.urlencode(data or {}).encode("utf-8")
    headers["Content-Type"] = "application/x-www-form-urlencoded"
    req = urllib.request.Request(url, data=body, headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            teks = resp.read().decode("utf-8", errors="replace")
    except urllib.error.HTTPError as e:
        teks = e.read().decode("utf-8", errors="replace")
        raise RuntimeError(f"HTTP {e.code} dari {url} -> {teks[:300]}")
    except urllib.error.URLError as e:
        raise RuntimeError(f"Tidak bisa menghubungi {url} -> {e.reason}")
    try:
        return json.loads(teks)
    except json.JSONDecodeError:
        return {"raw": teks}


def balasan_sukses(hasil):
    """Nilai sukses dari balasan WebService Dapodik yang bentuknya
    bisa berbeda antar versi: kunci 'success' bila ada; balasan
    teks gaya PHP (kurung kurawal + kutip tunggal, seperti
    postNilai) diuraikan dari pola 'success': true/false; selain
    itu dianggap sukses selama tidak ada kunci 'error' terisi."""
    if isinstance(hasil, dict):
        if "success" in hasil:
            return bool(hasil["success"])
        if hasil.get("error"):
            return False
        mentah = hasil.get("raw")
        if isinstance(mentah, str):
            m = re.search(r"'success'\s*:\s*(true|false)", mentah)
            if m:
                return m.group(1) == "true"
            return False
    return True


def ambil_baris(hasil):
    """WebService Dapodik membungkus data dalam 'rows' (kadang 'data').

    Sebagian versi mengirim satu objek (bukan daftar) untuk data tunggal
    seperti sekolah - dibungkus menjadi daftar satu baris.
    """
    if isinstance(hasil, list):
        return hasil
    if isinstance(hasil, dict):
        for kunci in ("rows", "data", "result"):
            nilai = hasil.get(kunci)
            if isinstance(nilai, list):
                return nilai
            if isinstance(nilai, dict) and nilai:
                return [nilai]
    return []


# ────────────────────────────────────────────────────────────────
# Klien WebService Dapodik
# ────────────────────────────────────────────────────────────────
class Dapodik:
    def __init__(self, konfigurasi):
        self.host = konfigurasi["DAPODIK_HOST"]
        self.port = konfigurasi["DAPODIK_PORT"]
        self.base = konfigurasi.get("DAPODIK_BASE", "/WebService").rstrip("/")
        self.token = wajib(konfigurasi, "DAPODIK_TOKEN")
        self.npsn = wajib(konfigurasi, "DAPODIK_NPSN")

    def get(self, endpoint, **params):
        params.setdefault("npsn", self.npsn)
        query = urllib.parse.urlencode(params)
        url = f"http://{self.host}:{self.port}{self.base}/{endpoint}?{query}"
        return http_json(url, token=self.token)

    def post(self, endpoint, **params):
        """POST form-urlencoded (gaya awal; ternyata tidak dibaca
        WebService untuk postMatevRapor - lihat post_json)."""
        params.setdefault("npsn", self.npsn)
        url = f"http://{self.host}:{self.port}{self.base}/{endpoint}"
        return http_form(url, token=self.token, data=params)

    def post_json(self, endpoint, objek):
        """POST dengan badan JSON; npsn di query string seperti GET.
        objek boleh dict (npsn ikut disisipkan) atau list apa adanya."""
        query = urllib.parse.urlencode({"npsn": self.npsn})
        url = f"http://{self.host}:{self.port}{self.base}/{endpoint}?{query}"
        if isinstance(objek, dict):
            badan = dict(objek)
            badan.setdefault("npsn", self.npsn)
        else:
            badan = objek
        return http_json(url, token=self.token, data=badan)

    def post_query(self, endpoint, **params):
        """POST tanpa badan berarti; semua parameter di query string."""
        params.setdefault("npsn", self.npsn)
        query = urllib.parse.urlencode(params)
        url = f"http://{self.host}:{self.port}{self.base}/{endpoint}?{query}"
        return http_form(url, token=self.token, data={})

    def post_table(self, baris):
        """postNilai membaca parameter 'table' (bukan badan JSON):
        kirim sebagai field form berisi JSON string baris nilai.
        Balasannya teks gaya PHP, ditampung http_form sebagai raw."""
        query = urllib.parse.urlencode({"npsn": self.npsn})
        url = f"http://{self.host}:{self.port}{self.base}/postNilai?{query}"
        return http_form(url, token=self.token,
                         data={"table": json.dumps(baris), "npsn": self.npsn})

    def post_nilai_baru(self, baris, satu=False):
        """Kontrak asli postNilai (dari SDK Dapodik komunitas):
        parameter query 'table' adalah NAMA tabel tujuan ('rapor'),
        sedangkan baris-baris nilai dikirim sebagai badan JSON -
        daftar baris sekaligus, atau satu objek per panggilan."""
        query = urllib.parse.urlencode({"npsn": self.npsn, "table": "rapor"})
        url = f"http://{self.host}:{self.port}{self.base}/postNilai?{query}"
        return http_json(url, token=self.token, data=baris)

    def post_table_query(self, baris):
        """Varian: 'table' (JSON daftar baris) di QUERY string, POST
        berbadan kosong - penangan nilai mungkin membaca $_GET."""
        query = urllib.parse.urlencode(
            {"npsn": self.npsn, "table": json.dumps(baris)})
        url = f"http://{self.host}:{self.port}{self.base}/postNilai?{query}"
        return http_form(url, token=self.token, data={})

    def post_nilai_lapangan(self, baris_satu):
        """Varian: kolom-kolom nilai sebagai parameter form tingkat
        atas (satu baris per panggilan) + parameter table pengiring."""
        data = {k: ("" if v is None else v) for k, v in baris_satu.items()}
        data["table"] = json.dumps(baris_satu)
        data["npsn"] = self.npsn
        query = urllib.parse.urlencode({"npsn": self.npsn})
        url = f"http://{self.host}:{self.port}{self.base}/postNilai?{query}"
        return http_form(url, token=self.token, data=data)

    def post_table_bungkus(self, baris):
        """Varian: 'table' berisi JSON dari objek {'table': [baris]}
        (bungkus ganda, jaga-jaga penangannya membongkar dua lapis)."""
        query = urllib.parse.urlencode({"npsn": self.npsn})
        url = f"http://{self.host}:{self.port}{self.base}/postNilai?{query}"
        return http_form(url, token=self.token,
                         data={"table": json.dumps({"table": baris}),
                               "npsn": self.npsn})

    def post_table_satu(self, baris_satu):
        """Varian satu baris: 'table' berisi JSON satu objek nilai."""
        query = urllib.parse.urlencode({"npsn": self.npsn})
        url = f"http://{self.host}:{self.port}{self.base}/postNilai?{query}"
        return http_form(url, token=self.token,
                         data={"table": json.dumps(baris_satu), "npsn": self.npsn})

    def post_table_larik(self, baris):
        """Varian PHP-array: table[0][kolom]=nilai, table[1][kolom]=...
        sehingga parameter 'table' terbaca sebagai larik baris."""
        pasangan = []
        for i, b in enumerate(baris):
            for k, v in b.items():
                pasangan.append((f"table[{i}][{k}]", "" if v is None else v))
        pasangan.append(("npsn", self.npsn))
        query = urllib.parse.urlencode({"npsn": self.npsn})
        url = f"http://{self.host}:{self.port}{self.base}/postNilai?{query}"
        return http_form(url, token=self.token, data=pasangan)

    def sekolah(self):
        return ambil_baris(self.get("getSekolah"))

    def semua_halaman(self, endpoint, kunci_unik, limit=100):
        """Tarik semua halaman dengan dedupe berdasar kunci_unik.

        Sebagian versi Dapodik MENGABAIKAN parameter page/limit dan
        selalu mengembalikan seluruh data di setiap halaman. Dedupe +
        berhenti saat halaman tidak memberi baris baru mencegah data
        yang sama terkumpul berulang kali.
        """
        hasil = []
        terlihat = set()
        for page in range(1, BATAS_HALAMAN + 1):
            baris = ambil_baris(self.get(endpoint, page=page, limit=limit))
            baru = 0
            for b in baris:
                k = b.get(kunci_unik) if isinstance(b, dict) else None
                if k:
                    if k in terlihat:
                        continue
                    terlihat.add(k)
                hasil.append(b)
                baru += 1
            print(f"  {endpoint} halaman {page}: {len(baris)} baris ({baru} baru)")
            if not baris or len(baris) < limit or baru == 0:
                break
        return hasil

    def peserta_didik(self):
        return self.semua_halaman("getPesertaDidik", "peserta_didik_id")

    def gtk(self):
        return self.semua_halaman("getGtk", "ptk_id")

    def mata_pelajaran(self):
        return self.semua_halaman("getMataPelajaran", "mata_pelajaran_id")

    def rombel(self, semester_id):
        return ambil_baris(self.get("getRombonganBelajar", semester_id=semester_id))


# ────────────────────────────────────────────────────────────────
# Perintah-perintah
# ────────────────────────────────────────────────────────────────
def perintah_tes(konfigurasi):
    dapodik = Dapodik(konfigurasi)
    print("Menghubungi WebService Dapodik...")
    sekolah = dapodik.sekolah()
    if sekolah:
        s = sekolah[0]
        print(f"  OK - {s.get('nama')} (NPSN {s.get('npsn')})")
    else:
        print("  Terhubung, tetapi data sekolah kosong.")

    url = wajib(konfigurasi, "MYSCHOOL_URL").rstrip("/")
    token = wajib(konfigurasi, "MYSCHOOL_TOKEN")
    print("Menghubungi MySchool...")
    hasil = http_json(url + "/api/dapodik/sinkron/cek", token=token)
    print(f"  OK - {hasil.get('nama')} (NPSN {hasil.get('npsn')}), layanan: {hasil.get('layanan')}")
    print("Tes koneksi BERHASIL di kedua sisi.")


def tarik_semua(konfigurasi):
    dapodik = Dapodik(konfigurasi)
    semester = wajib(konfigurasi, "SEMESTER_DAPODIK")
    print(f"Menarik peserta didik...")
    pd = dapodik.peserta_didik()
    print(f"Menarik GTK...")
    gtk = dapodik.gtk()
    print(f"Menarik rombongan belajar semester {semester}...")
    rombel = dapodik.rombel(semester)
    print("Menarik mata pelajaran...")
    mapel = dapodik.mata_pelajaran()
    print(f"Selesai: {len(pd)} peserta didik, {len(gtk)} GTK, {len(rombel)} rombel, "
          f"{len(mapel)} mata pelajaran.")
    return {"semester_dapodik": semester, "gtk": gtk,
            "peserta_didik": pd, "rombel": rombel, "mapel": mapel}


def simpan_json(konfigurasi, paket):
    folder = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data")
    os.makedirs(folder, exist_ok=True)
    cap = datetime.now().strftime("%Y%m%d-%H%M%S")
    for kunci in ("gtk", "peserta_didik", "rombel", "mapel"):
        path = os.path.join(folder, f"{kunci}-{cap}.json")
        with open(path, "w", encoding="utf-8") as f:
            json.dump(paket[kunci], f, ensure_ascii=False, indent=1)
        print(f"  tersimpan: {path} ({len(paket[kunci])} baris)")


def perintah_sinkron(konfigurasi, kering, pratinjau=False):
    paket = tarik_semua(konfigurasi)
    if kering:
        print("Mode --kering: data hanya disimpan sebagai JSON, tidak dikirim.")
        simpan_json(konfigurasi, paket)
        return
    if pratinjau:
        paket["pratinjau"] = True
    url = wajib(konfigurasi, "MYSCHOOL_URL").rstrip("/")
    token = wajib(konfigurasi, "MYSCHOOL_TOKEN")
    print("Mengirim ke MySchool (mode pratinjau - tidak ada yang disimpan)..."
          if pratinjau else "Mengirim ke MySchool...")
    hasil = http_json(url + "/api/dapodik/sinkron", token=token, data=paket, timeout=600)
    if not hasil.get("ok"):
        print("MySchool menolak kiriman:", hasil)
        sys.exit(1)
    print("PRATINJAU selesai - TIDAK ADA data yang disimpan. Rekap seandainya diterapkan:"
          if pratinjau else "Sinkronisasi BERHASIL. Rekap dari MySchool:")
    for kunci, nilai in (hasil.get("rekap") or {}).items():
        if kunci == "catatan":
            for catatan in nilai:
                print(f"  catatan: {catatan}")
        else:
            print(f"  {kunci}: {nilai}")


def perintah_cek_nilai(konfigurasi):
    """Diagnosis: tanya balik ke WebService apa isi matev_rapor
    semester ini menurut Dapodik sendiri, lalu terjemahkan GUID
    rombel/pembelajaran menjadi nama dari data rombel."""
    dapodik = Dapodik(konfigurasi)
    semester = wajib(konfigurasi, "SEMESTER_DAPODIK")
    try:
        baris = ambil_baris(dapodik.get("getMatevNilai", semester_id=semester))
    except RuntimeError as e:
        print(f"getMatevNilai: GAGAL - {e}")
        return
    print(f"getMatevNilai: {len(baris)} baris")
    for b in baris[:5]:
        print("  ", json.dumps(b, ensure_ascii=False)[:900])

    peta_rombel, peta_pb = {}, {}
    try:
        for rb in ambil_baris(dapodik.get("getRombonganBelajar",
                                          semester_id=semester)):
            rid = rb.get("rombongan_belajar_id")
            if rid:
                peta_rombel[rid] = rb.get("nama") or rb.get("nama_rombel") or "?"
            for pb in rb.get("pembelajaran") or []:
                pid = pb.get("pembelajaran_id")
                if pid:
                    peta_pb[pid] = (pb.get("nama_mata_pelajaran") or "?"
                                    ) + f" @ {peta_rombel.get(rid, '?')}"
    except RuntimeError as e:
        print(f"(peta rombel gagal dimuat: {e})")
        return
    for b in baris[:5]:
        rid = b.get("rombongan_belajar_id")
        pid = b.get("pembelajaran_id")
        print(f"  -> matev {b.get('nm_mata_evaluasi')}: rombel "
              f"{peta_rombel.get(rid, 'GUID TAK DIKENAL ' + str(rid))}; "
              f"pembelajaran {peta_pb.get(pid, 'kosong/tak dikenal')}")


def perintah_kirim_nilai(konfigurasi, kering, rombel_saring=None):
    """Kirim nilai rapor FINAL dari MySchool ke Dapodik.

    Alur: ambil paket dari MySchool -> per pengampu POST
    postMatevRapor lalu postNilai ke WebService Dapodik ->
    laporkan hasil per pengampu kembali ke MySchool.
    """
    url = wajib(konfigurasi, "MYSCHOOL_URL").rstrip("/")
    token = wajib(konfigurasi, "MYSCHOOL_TOKEN")
    semester = wajib(konfigurasi, "SEMESTER_DAPODIK")
    kkm = konfigurasi.get("KKM_KOGNITIF") or "70"
    print(f"Mengambil paket nilai semester {semester} dari MySchool (KKM {kkm})...")
    hasil = http_json(
        url + f"/api/dapodik/nilai?semester_dapodik={semester}&kkm={kkm}",
        token=token, timeout=300)
    if not hasil.get("ok"):
        print("MySchool menolak permintaan paket:", hasil)
        sys.exit(1)
    ringkasan = hasil.get("ringkasan") or {}
    print(f"Paket: {ringkasan.get('pengampu_siap', 0)} pengampu siap, "
          f"{ringkasan.get('total_nilai', 0)} nilai.")
    for b in hasil.get("belum_siap") or []:
        print(f"  BELUM SIAP: {b.get('rombel')} - {b.get('mapel')} "
              f"({b.get('guru')}): kurang {', '.join(b.get('kurang') or [])}")

    paket = hasil.get("paket") or []
    if rombel_saring:
        saring = rombel_saring.lower()
        paket = [p for p in paket if saring in (p.get("rombel") or "").lower()]
        print(f"Saringan rombel '{rombel_saring}': {len(paket)} pengampu terpilih.")
    if not paket:
        print("Tidak ada pengampu yang dikirim.")
        return

    if kering:
        print("Mode --kering: TIDAK ada yang dikirim ke Dapodik. Isi paket:")
        for p in paket:
            print(f"  {p.get('rombel')} - {p.get('mapel')} ({p.get('guru')}): "
                  f"{len(p.get('nilai') or [])} nilai, evaluasi {p.get('id_evaluasi')}")
            for n in (p.get("nilai") or [])[:2]:
                ket = (n.get("ket_kognitif") or "")[:60]
                print(f"    contoh: {n.get('nama_siswa')}: angka "
                      f"{n.get('nilai_kognitif_angka')} huruf {n.get('nilai_kognitif_huruf')} "
                      f"ket '{ket}'")
            if p.get("siswa_dilewati"):
                print(f"    ({p['siswa_dilewati']} siswa dilewati: belum ada GUID anggota)")
        return

    dapodik = Dapodik(konfigurasi)
    laporan = []
    gaya = None  # gaya kirim yang diterima WebService; dicari pada pengampu pertama
    gaya_nilai = None  # gaya postNilai yang diterima: json_list/json_table/larik/perbaris
    for p in paket:
        label = f"{p.get('rombel')} - {p.get('mapel')}"
        print(f"Mengirim {label} ({len(p.get('nilai') or [])} nilai)...")
        sekarang = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        updater = p.get("updater_id") or "00000000-0000-4000-8000-000000000001"
        audit = {
            "create_date": sekarang,
            "last_update": sekarang,
            "last_sync": sekarang,
            "soft_delete": 0,
            "updater_id": updater,
        }
        matev = {
            "id_evaluasi": p["id_evaluasi"],
            "nm_mata_evaluasi": p["nm_mata_evaluasi"],
            "a_dari_template": 0,
            "no_urut": 1,
            "kkm_kognitif": p["kkm_kognitif"],
            "rombongan_belajar_id": p["rombongan_belajar_id"],
            "mata_pelajaran_id": p["mata_pelajaran_id"],
            # Mapel wali kelas: pembelajaran_id dikosongkan - di
            # Dapodik pembelajaran Guru Kelas berpasangan dengan
            # mapel Guru Kelas itu sendiri, jadi matev bermapel
            # lain yang menunjuknya tersembunyi dari daftar aplikasi.
            "pembelajaran_id": (None if p.get("pembelajaran_guru_kelas")
                                else p["pembelajaran_id"]),
            "semester_id": p["semester_id"],
            "semester": p["semester_ke"],
            **audit,
        }
        balas_matev = None
        balasan_terakhir = ""
        for calon in ([gaya] if gaya else ["json", "query", "form"]):
            try:
                if calon == "json":
                    calon_balas = dapodik.post_json("postMatevRapor", matev)
                elif calon == "query":
                    calon_balas = dapodik.post_query("postMatevRapor", **matev)
                else:
                    calon_balas = dapodik.post("postMatevRapor", **matev)
            except RuntimeError as e:
                print(f"  postMatevRapor gaya {calon} GAGAL: {e}")
                balasan_terakhir = str(e)
                continue
            balasan_terakhir = json.dumps(calon_balas, ensure_ascii=False)
            print(f"  postMatevRapor gaya {calon} -> {balasan_terakhir[:200]}")
            if balasan_sukses(calon_balas):
                balas_matev = calon_balas
                if gaya is None:
                    gaya = calon
                    print(f"  (gaya kirim yang diterima Dapodik: {gaya})")
                break
        if balas_matev is None and "23505" in balasan_terakhir:
            # Kode 23505 = unique violation: mata evaluasi dengan
            # id_evaluasi ini sudah tersimpan dari kiriman sebelumnya.
            print("  (matev sudah ada di Dapodik - lanjut kirim nilai)")
            balas_matev = {"success": True, "duplikat": True}
        if balas_matev is None:
            laporan.append({"pengampu_id": p["pengampu_id"], "sukses": False,
                            "jumlah": 0,
                            "pesan": ("Dapodik menolak matev: " + balasan_terakhir)[:900]})
            continue
        baris = []
        for n in p.get("nilai") or []:
            baris.append({
                "nilai_id": n["nilai_id"],
                "id_evaluasi": n["id_evaluasi"],
                "anggota_rombel_id": n["anggota_rombel_id"],
                "nilai_kognitif_angka": n["nilai_kognitif_angka"],
                "nilai_kognitif_huruf": n["nilai_kognitif_huruf"],
                "ket_kognitif": n.get("ket_kognitif"),
                "a_beku": n.get("a_beku", 1),
                "rapor_ke": n.get("rapor_ke", 1),
                "semester_id": p["semester_id"],
                "semester": p["semester_ke"],
                # Tabel staging nilai Dapodik (nilai_temp_nilai_rapor)
                # mewajibkan pembelajaran_id di setiap baris.
                "pembelajaran_id": p["pembelajaran_id"],
                **audit,
            })
        sukses = False
        pesan_nilai = ""
        for calon in ([gaya_nilai] if gaya_nilai else ["json_rapor_list", "json_rapor_satu", "lapangan", "larik", "perbaris"]):
            try:
                if calon == "json_rapor_list":
                    balas_nilai = dapodik.post_nilai_baru(baris)
                    pesan_nilai = json.dumps(balas_nilai, ensure_ascii=False)
                    print(f"  postNilai gaya json_rapor_list -> {pesan_nilai[:200]}")
                    sukses = balasan_sukses(balas_nilai)
                elif calon == "json_rapor_satu":
                    sukses = True
                    for b in baris:
                        balas_satu = dapodik.post_nilai_baru(b, satu=True)
                        if not balasan_sukses(balas_satu):
                            sukses = False
                            pesan_nilai = json.dumps(balas_satu, ensure_ascii=False)
                            print(f"  postNilai json_rapor_satu gagal: {pesan_nilai[:200]}")
                            break
                    if sukses:
                        print(f"  postNilai gaya json_rapor_satu -> {len(baris)} baris terkirim")
                elif calon == "query_table":
                    balas_nilai = dapodik.post_table_query(baris)
                    pesan_nilai = json.dumps(balas_nilai, ensure_ascii=False)
                    print(f"  postNilai gaya query_table -> {pesan_nilai[:200]}")
                    sukses = balasan_sukses(balas_nilai)
                elif calon == "lapangan":
                    sukses = True
                    for b in baris:
                        balas_satu = dapodik.post_nilai_lapangan(b)
                        if not balasan_sukses(balas_satu):
                            sukses = False
                            pesan_nilai = json.dumps(balas_satu, ensure_ascii=False)
                            print(f"  postNilai lapangan gagal: {pesan_nilai[:200]}")
                            break
                    if sukses:
                        print(f"  postNilai gaya lapangan -> {len(baris)} baris terkirim")
                elif calon == "bungkus":
                    balas_nilai = dapodik.post_table_bungkus(baris)
                    pesan_nilai = json.dumps(balas_nilai, ensure_ascii=False)
                    print(f"  postNilai gaya bungkus -> {pesan_nilai[:200]}")
                    sukses = balasan_sukses(balas_nilai)
                elif calon == "larik":
                    balas_nilai = dapodik.post_table_larik(baris)
                    pesan_nilai = json.dumps(balas_nilai, ensure_ascii=False)
                    print(f"  postNilai gaya larik -> {pesan_nilai[:200]}")
                    sukses = balasan_sukses(balas_nilai)
                else:
                    sukses = True
                    for b in baris:
                        balas_satu = dapodik.post_table_satu(b)
                        if not balasan_sukses(balas_satu):
                            sukses = False
                            pesan_nilai = json.dumps(balas_satu, ensure_ascii=False)
                            print(f"  postNilai perbaris gagal: {pesan_nilai[:200]}")
                            break
                    if sukses:
                        print(f"  postNilai gaya perbaris -> {len(baris)} baris terkirim")
            except RuntimeError as e:
                print(f"  postNilai gaya {calon} GAGAL: {e}")
                sukses = False
                pesan_nilai = str(e)
            if sukses:
                if gaya_nilai is None:
                    gaya_nilai = calon
                    print(f"  (gaya postNilai yang diterima Dapodik: {gaya_nilai})")
                break
        laporan.append({"pengampu_id": p["pengampu_id"], "sukses": sukses,
                        "jumlah": len(baris) if sukses else 0,
                        "pesan": ("Terkirim via agen kirim-nilai."
                                  if sukses else
                                  "Dapodik menolak nilai: " + pesan_nilai)[:900]})

    print("Melaporkan hasil ke MySchool...")
    balas = http_json(url + "/api/dapodik/nilai/lapor", token=token,
                      data={"semester_dapodik": semester, "hasil": laporan},
                      timeout=300)
    berhasil = sum(1 for l in laporan if l["sukses"])
    print(f"Selesai: {berhasil} dari {len(laporan)} pengampu terkirim. "
          f"Laporan tercatat di MySchool: {balas.get('tercatat')}")


def main():
    konfigurasi = muat_konfigurasi()
    args = sys.argv[1:]
    perintah = args[0] if args else ""
    try:
        if perintah == "tes":
            perintah_tes(konfigurasi)
        elif perintah == "tarik":
            simpan_json(konfigurasi, tarik_semua(konfigurasi))
        elif perintah == "sinkron":
            perintah_sinkron(konfigurasi, kering="--kering" in args,
                             pratinjau="--pratinjau" in args)
        elif perintah == "cek-nilai":
            perintah_cek_nilai(konfigurasi)
        elif perintah == "kirim-nilai":
            rombel = None
            if "--rombel" in args:
                i = args.index("--rombel")
                if i + 1 < len(args):
                    rombel = args[i + 1]
            perintah_kirim_nilai(konfigurasi, kering="--kering" in args,
                                 rombel_saring=rombel)
        else:
            print(__doc__)
            sys.exit(2 if perintah else 0)
    except RuntimeError as e:
        print("Gagal:", e)
        sys.exit(1)


if __name__ == "__main__":
    main()
