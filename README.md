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

Hasil otomatis berada di folder input: `nama_filenya_converted.pdf`.
Jika sudah ada, nama hasil berikutnya menjadi `nama_filenya_converted_2.pdf`,
kemudian `_3.pdf`, dan seterusnya. Input tidak diubah.

Untuk path dengan spasi:

```powershell
python main.py "D:\Dokumen\Laporan Penelitian.pdf"
```

Judul, ID, tanggal, skor, jumlah kata/karakter, halaman, sumber, highlight,
dan penanda dibaca dari PDF yang dimasukkan. Jumlah halaman hasil, pembagian
sumber dan penomoran dihitung otomatis. Konversi tidak menghitung ulang skor
similarity dan tidak memerlukan PDF contoh atau internet.

## Opsi tambahan

```powershell
python main.py input.pdf "D:\Hasil\laporan.pdf"
python main.py input.pdf --force
python main.py input.pdf --author "Nama Penulis" --description "Keterangan dokumen"
python main.py --help
```

`--force` mengizinkan penggantian hasil lama. Tutup PDF hasil terlebih dahulu.
Output ditulis dan diperiksa pada file sementara sebelum dipindahkan ke nama
hasil. Kegagalan tidak mengganti hasil lama dengan PDF setengah jadi.
Kesalahan input memakai exit code 1; argumen tidak lengkap memakai code 2.

## File aplikasi

Pertahankan `main.py`, `requirements.txt`, `logo.jpg`, `README.md`, dan folder
`assets/` beserta isinya. Semua aset dicari relatif terhadap lokasi script.
Paket `pdf-converter-production.zip` hanya memuat file aplikasi tersebut.
File contoh, folder tmp, tests, dan inspect_reference.py tidak diperlukan
untuk menjalankan aplikasi.

## Format yang didukung

Struktur laporan iThenticate berbasis teks seperti input proyek ini:
halaman metadata berbahasa Inggris, naskah, kemudian Sources overview di akhir.
Jumlah sumber/halaman boleh berbeda. Laporan 0% tanpa sumber juga didukung.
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
