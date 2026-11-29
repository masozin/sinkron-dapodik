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

Konfigurasi lewat file .env di folder yang sama (lihat .env.contoh):
  DAPODIK_HOST, DAPODIK_PORT, DAPODIK_TOKEN, DAPODIK_NPSN,
  SEMESTER_DAPODIK, MYSCHOOL_URL, MYSCHOOL_TOKEN

Hanya memakai pustaka standar Python (3.10+), tanpa pip install.
"""

import json
import os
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
        else:
            print(__doc__)
            sys.exit(2 if perintah else 0)
    except RuntimeError as e:
        print("Gagal:", e)
        sys.exit(1)


if __name__ == "__main__":
    main()
