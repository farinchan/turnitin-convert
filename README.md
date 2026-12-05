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
Akhiran `_Gz` dihapus dari judul sampul, kolom File Name, dan nama hasil
otomatis. Untuk ekspor `nama_Gz_Report.pdf`, hasilnya `nama_Report_turnitin.pdf`.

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

## Menjalankan web dan gRPC dengan Docker Compose

Pastikan Docker dengan Compose tersedia dan engine-nya sudah berjalan.
Di folder project, jalankan:

```powershell
docker compose up -d --build
```

Compose membangun satu image dan menjalankan layanan web serta gRPC dari
image yang sama. Web tersedia di **http://localhost:8000** dan layanan gRPC
di `127.0.0.1:50051`. Python dan dependensi sudah tersedia di image.

```powershell
# Lihat status dan log.
docker compose ps
docker compose logs -f web grpc

# Hentikan aplikasi.
docker compose down
```

Jika port 8000 sudah dipakai, tentukan port lain melalui environment:

```powershell
$env:WEB_PORT = "8080"
docker compose up -d --build
```

Kemudian buka **http://localhost:8080**. Konfigurasi default membuka port
hanya di komputer lokal. PDF input/hasil tidak dimasukkan ke image;
upload dan hasil sementara berada di `/tmp` container dan tidak disimpan
sebagai arsip permanen.
Setelah mengubah kode atau aset, jalankan kembali perintah dengan `--build`.

Referensi konfigurasi: [Docker Compose services](https://docs.docker.com/reference/compose-file/services/).

## Menjalankan web tanpa Docker

```powershell
python web.py
```

Buka **http://127.0.0.1:8000**. Isi author dan description bila diperlukan,
pilih PDF, lalu klik **Konversi dan unduh**. Hasil diunduh dengan nama
`nama_input_turnitin.pdf`; metadata Title, Subject, dan Producer dikosongkan.
Fitur **ithenticate to Turnitin** menggunakan `assets/logo-turnitin.png`,
yaitu gambar transparan yang diekstrak langsung dari PDF referensi
`Jawaban UTS SRI ASTUTI EKA PUTRI 25151013.pdf`. Logo tampil pada header dan
footer di seluruh halaman hasil, termasuk sampul dan naskah.
Author pada sampul hanya muncul saat diisi. Baris Issue dan Journal mengikuti
isian pengguna dan dirapatkan ketika salah satunya kosong. Description bawaan
adalah `Konsorsium Turnitin Relawan Jurnal Indonesia` dan dapat diganti saat
konversi. Judul tampilan dari sampul ekspor yang terbaca tetap digunakan.
Download Date menunjukkan waktu konversi, bukan tanggal yang disalin dari contoh.

Layout mengikuti ukuran referensi: Letter, margin luar 36 pt, nama author
20 pt, judul 17 pt, informasi sampul 8 pt, header/footer 6 pt, kolom sumber 364 pt,
jarak sumber 48 pt, 11 sumber di halaman pertama dan 14 pada halaman berikutnya.
Font yang dipakai adalah Lexend Deca dan Noto Sans dengan fallback Hangul.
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
Pertahankan `web.py`, `conversion.py`, dan folder `templates/` di sebelah `main.py`.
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

## Mengakses konverter lewat gRPC

Layanan gRPC langsung berjalan bersama web setelah `docker compose up -d --build`.
Gunakan alamat `127.0.0.1:50051` dari host atau `grpc:50051` dari backend di
jaringan Compose yang sama. Ubah `GRPC_PORT` untuk memilih port host lain.

Untuk akses langsung lewat IP host, tambahkan pengaturan berikut ke `.env`
di sebelah `compose.yaml`.

```dotenv
GRPC_BIND_IP=0.0.0.0
```

Jalankan `docker compose up -d --build`, lalu gunakan `<IP_HOST>:50051`
dari backend. Untuk menerima koneksi dari semua alamat IPv4, izinkan inbound
TCP `50051` dari `0.0.0.0/0` di firewall host atau VPS. Mode ini memakai
gRPC tanpa TLS dan autentikasi.

Kontrak API ada di [`proto/pdf_converter.proto`](proto/pdf_converter.proto).
Generate stub dari file ini sesuai bahasa backend. Untuk Python, jalankan dari
folder proyek. Docker menjalankan langkah ini otomatis ketika membangun image.

```powershell
python -m pip install -r requirements-grpc.txt
python -m grpc_tools.protoc -I proto --python_out=. --grpc_python_out=. proto/pdf_converter.proto
```

Untuk menjalankan layanan secara lokal, gunakan `python grpc_server.py`.
Contoh pemanggilan dari backend Python berikut menggunakan stub hasil generate.

```python
from pathlib import Path

import grpc
from pdf_converter_pb2 import ConvertSimilarityRequest
from pdf_converter_pb2_grpc import PdfConverterStub

source = Path("laporan.pdf")
with grpc.insecure_channel("127.0.0.1:50051", options=(
    ("grpc.max_send_message_length", 51 * 1024 * 1024),
    ("grpc.max_receive_message_length", 101 * 1024 * 1024),
)) as channel:
    response = PdfConverterStub(channel).ConvertSimilarity(
        ConvertSimilarityRequest(filename=source.name, pdf=source.read_bytes()),
        timeout=300,
    )
Path(response.filename).write_bytes(response.pdf)
```

- `ConvertSimilarity` menerima `filename`, `pdf`, serta `author`, `description`,
  `issue`, dan `journal` yang opsional. Hasilnya bernama `nama_input_turnitin.pdf`.
- `ReplaceAiLogo` menerima `PdfFile` dengan `filename` dan `pdf`. Hasilnya
  bernama `nama_input_ithenticate.pdf`.
- Kedua operasi mengembalikan `PdfFile` dengan data PDF biner. Batas PDF input
  50 MiB dan hasil 100 MiB. Layanan menjalankan maksimal dua konversi sekaligus.
  Input tidak valid menghasilkan `INVALID_ARGUMENT`, batas ukuran atau
  kapasitas menghasilkan `RESOURCE_EXHAUSTED`, dan batas waktu menghasilkan
  `DEADLINE_EXCEEDED`. Atur batas pesan dan deadline di sisi client.

Panduan pembuatan stub untuk Python tersedia di [dokumentasi gRPC](https://grpc.io/docs/languages/python/basics/).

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

Pertahankan `main.py`, `conversion.py`, `replace_pdf_logo.py`, `logo-ithenticate.svg`,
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
