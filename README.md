# Agen Sinkron Dapodik → MySchool

Menarik data dari **WebService Dapodik** di komputer sekolah dan
mendorongnya ke **MySchool**, meniru pola agen sinkron ARKAS.
Satu arah: Dapodik → MySchool. Yang disinkronkan: GTK (adopsi
identitas), peserta didik (adopsi + pembaruan aman), rombel
reguler + anggotanya per semester.

## Persiapan

1. **Token WebService Dapodik** — buka aplikasi Dapodik →
   menu **Pengaturan → Web Service** → tambah aplikasi baru
   (nama bebas, misalnya "MySchool") → salin tokennya.
2. **Token agen MySchool** — di instalasi MySchool tujuan, admin
   menjalankan `php artisan bos:token <id-sekolah>` (token yang
   sama dengan agen Kelola BOS; sekolah ditentukan token).
3. Salin `.env.contoh` menjadi `.env`, isi semua nilainya.
   File `.env` berisi token rahasia — jangan dibagikan.

Butuh Python 3.10+ saja, tanpa `pip install` apa pun.

## Pemakaian

```
py sinkron_dapodik.py tes               # tes koneksi dua sisi
py sinkron_dapodik.py tarik             # tarik & simpan JSON di folder data/
py sinkron_dapodik.py sinkron --kering  # sama seperti tarik (uji aman)
py sinkron_dapodik.py sinkron           # tarik + kirim ke MySchool
py sinkron_dapodik.py kirim-nilai --kering   # lihat paket nilai FINAL, tanpa mengirim
py sinkron_dapodik.py kirim-nilai --rombel "Kelas 1"  # kirim satu rombel (uji pertama)
py sinkron_dapodik.py kirim-nilai       # kirim nilai FINAL ke Dapodik
```

Urutan uji yang disarankan pertama kali: `tes` → `sinkron --kering`
(periksa isi JSON-nya) → `sinkron`. Hasil sinkron dicetak sebagai
rekap: berapa PTK teradopsi, siswa baru/diadopsi/diperbarui,
rombel dan anggota yang terbentuk, plus catatan baris yang dilewati.

Untuk `kirim-nilai` (eRapor Fase 2): agen mengambil paket nilai
berstatus FINAL dari MySchool, lalu per pengampu mengirim
`postMatevRapor` dan `postNilai` ke WebService Dapodik, dan
melaporkan hasilnya kembali ke MySchool (terlihat di menu
eRapor → Kirim ke Dapodik). KKM kognitif diatur lewat
`KKM_KOGNITIF` di `.env` (bawaan 70). Urutan uji: `--kering`
dulu, lalu `--rombel` untuk SATU rombel dan periksa hasilnya
di aplikasi Dapodik, baru kirim semuanya. Kirim ulang aman:
id_evaluasi per pengampu disimpan MySchool sehingga evaluasi
yang sama diperbarui, bukan diduplikasi.

## Catatan perilaku

- Sinkron **tidak pernah menghapus** data MySchool. Siswa yang
  tidak ada di kiriman tidak disentuh.
- Kolom kosong dari Dapodik tidak menimpa kolom terisi; foto,
  status, akun login, dan NIS siswa dilindungi seperti impor Excel.
- Kecocokan memakai GUID Dapodik: tarikan pertama memasangkan
  siswa lama lewat NISN/NIK lalu mengisi `dapodik_id`; tarikan
  berikutnya langsung cocok via GUID.
- Hanya rombel **reguler** yang diambil; ekskul dan rombel
  non-reguler lain dilewati.
- Pembelajaran/pengampu belum termasuk (fase berikutnya).
