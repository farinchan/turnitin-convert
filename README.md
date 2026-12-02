# PDF Report Converter

Konverter laporan iThenticate menjadi layout yang sudah disesuaikan: sampul,
ringkasan, daftar sumber, header/footer dan penanda pada margin kiri.

## Persiapan sekali saja

Python 3.10 atau lebih baru. Buka terminal di folder aplikasi:

```powershell
python -m pip install -r requirements.txt
```

## Penggunaan sehari-hari

```powershell
python main.py nama_filenya.pdf
```

Hasil otomatis berada di folder input: `nama_filenya_turnitin.pdf`.
Jika sudah ada, nama hasil berikutnya menjadi `nama_filenya_turnitin_2.pdf`,
kemudian `_3.pdf`, dan seterusnya. Input tidak diubah.

Untuk path dengan spasi:

```powershell
python main.py "D:\Dokumen\Laporan Penelitian.pdf"
```

Judul, ID, tanggal, skor, jumlah kata/karakter, halaman, sumber, highlight,
dan penanda dibaca dari PDF yang dimasukkan. Jumlah halaman hasil, pembagian
sumber dan penomoran dihitung otomatis. Konversi tidak menghitung ulang skor
similarity dan tidak memerlukan PDF contoh atau internet.

Hasil otomatis dikompresi tanpa menurunkan kualitas: perintah gambar halaman
dikompresi dan aset identik (misalnya font/ikon) disimpan bersama. Teks tetap
bisa dipilih, gambar tidak diturunkan resolusinya, dan highlight dipertahankan.
Ukuran akhir tetap bergantung pada jumlah halaman dan gambar pada input.

## Menjalankan web dengan Docker Compose

Pastikan Docker dengan Compose tersedia dan engine-nya sudah berjalan.
Di folder project, jalankan:

```powershell
docker compose up --build -d
```

Buka **http://localhost:8000**. Kedua menu konversi tersedia, termasuk
semua font, ikon, dan logo. Python/dependency tidak perlu dipasang di host.

```powershell
# Lihat status dan log.
docker compose ps
docker compose logs -f web

# Hentikan aplikasi.
docker compose down
```

Jika port 8000 sudah dipakai, tentukan port lain melalui environment:

```powershell
$env:WEB_PORT = "8080"
docker compose up --build -d
```

Kemudian buka **http://localhost:8080**. Konfigurasi default membuka port
hanya di komputer lokal. PDF input/hasil tidak dimasukkan ke image;
upload dan hasil sementara berada di `/tmp` container dan tidak disimpan
sebagai arsip permanen. Semua hasil diunduh melalui browser.
Setelah mengubah kode atau aset, jalankan kembali perintah dengan `--build`.

Referensi konfigurasi: [Docker Compose services](https://docs.docker.com/reference/compose-file/services/).

## Menjalankan web tanpa Docker

```powershell
python web.py
```

Buka **http://127.0.0.1:8000**. Isi author dan description bila diperlukan,
pilih PDF, lalu klik **Konversi dan unduh**. Hasil diunduh dengan nama
`nama_input_turnitin.pdf`; metadata Title dan Subject tetap kosong.
Fitur **ithenticate to Turnitin** menggunakan `logo-turnitin.svg` sebagai
logo header dan footer di seluruh halaman hasil, termasuk sampul dan naskah.
Issue dan Journal juga tersedia sebagai kolom opsional pada sampul. Baris
yang tidak diisi tidak ditampilkan; author kosong tetap tidak memakai default.
Download Date menunjukkan waktu konversi, bukan tanggal yang disalin dari contoh.

Layout mengikuti referensi terbaru: ukuran Letter, margin luar 36 pt,
font Lexend Deca/Noto Sans, header/footer 6 pt, kolom sumber 364 pt,
jarak sumber 48 pt, 11 sumber di halaman pertama dan 14 pada halaman berikutnya.
Penanda similarity berada di margin kiri dan memakai warna yang sama dengan
daftar sumber; penanda yang bertemu pada satu baris ditata berdampingan.
Halaman naskah Letter mempertahankan posisi asli; ukuran lain diskalakan
proporsional ke area yang tersedia. Isi naskah tidak ditulis ulang.

Menu **Turnitin AI to iThenticate AI** membuka **http://127.0.0.1:8000/ganti-logo**.
Upload PDF laporan cek AI, lalu klik **Ganti logo dan unduh**. Logo Turnitin
di header/footer diganti dengan `logo-ithenticate.svg`, dengan isi dan highlight
tetap dipertahankan. Hasil diunduh sebagai `nama_input_ithenticate.pdf`.
Halaman ini tidak memerlukan author atau description. Mendukung logo raster
Turnitin pada laporan seperti contoh `cek ai (1).pdf`.

Versi web memakai dependency konverter yang sama, tanpa paket web tambahan.
Pertahankan `web.py` dan folder `templates/` di sebelah `main.py`.
Untuk fitur ganti logo, sertakan juga `replace_pdf_logo.py` dan
`logo-ithenticate.svg` di folder aplikasi.
Upload maksimal 50 MB, waktu konversi maksimal 5 menit, dan maksimal dua
konversi bersamaan. Upload dan hasil sementara dihapus sesudah respons dibuat.

Untuk mengganti port:

```powershell
python web.py --port 8080
```

Server bawaan ini untuk pemakaian lokal. Untuk menyediakan layanan publik,
gunakan hosting/server aplikasi dengan pengaturan akses yang sesuai.

## Opsi konversi melalui terminal

```powershell
python main.py input.pdf "D:\Hasil\laporan.pdf"
python main.py input.pdf --force
python main.py input.pdf --author "Nama Penulis" --description "Keterangan dokumen"
python main.py input.pdf --author "Nama Penulis" --issue "Issue 3" --journal "Nama Jurnal" --description "Nama Institusi"
python main.py --help
```

`--force` mengizinkan penggantian hasil lama. Tutup PDF hasil terlebih dahulu.
Output ditulis dan diperiksa pada file sementara sebelum dipindahkan ke nama
hasil. Kegagalan tidak mengganti hasil lama dengan PDF setengah jadi.
Kesalahan input memakai exit code 1; argumen tidak lengkap memakai code 2.

## File aplikasi

Pertahankan `main.py`, `replace_pdf_logo.py`, `logo-turnitin.svg`, `logo-ithenticate.svg`,
`requirements.txt`, `logo.jpg`, `README.md`, dan folder
`assets/` beserta isinya. Semua aset dicari relatif terhadap lokasi script.
Paket `pdf-converter-production.zip` hanya memuat file aplikasi tersebut.
File contoh, folder tmp, tests, dan inspect_reference.py tidak diperlukan
untuk menjalankan aplikasi.

## Format yang didukung

Struktur laporan iThenticate berbasis teks seperti input proyek ini:
halaman metadata berbahasa Inggris, naskah, kemudian Sources overview di akhir.
Jumlah sumber/halaman boleh berbeda. Laporan 0% tanpa sumber juga didukung.
Ekspor similarity seperti `Kasus_PPG_Similarity.pdf` juga bisa ditata ulang
melalui CLI atau web. Format ini menggunakan sampul, Integrity Overview,
dan halaman naskah Letter dengan konten tertanam.
Parser penanda tidak bergantung pada nama font acak dalam PDF.
Jenis sumber Internet, Publication, Student papers, Crossref, dan Crossref
Posted Content didukung. Judul sumber dapat terdiri dari beberapa baris.
Angka subskrip/superskrip dalam naskah tidak dianggap sebagai nomor penanda.

PDF scan, PDF biasa tanpa laporan similarity, ekspor dengan struktur berbeda,
dan PDF berpassword memerlukan penanganan lain. Dukungan semua format PDF
belum diklaim. Judul sumber yang terpotong di input tidak dapat dipulihkan.

## Pengujian pengembangan

```powershell
python -m unittest discover -s tests -v
```

inspect_reference.py hanya untuk membangun aset referensi dan membutuhkan
pdfplumber tambahan; utilitas tersebut tidak dimasukkan ke paket produksi.
