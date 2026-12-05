"""Upload validation and isolated conversion shared by the HTTP and gRPC services."""

import logging
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent
MAX_UPLOAD_BYTES = 50 * 1024 * 1024
CONVERSION_TIMEOUT = 300
MAX_CONCURRENT_CONVERSIONS = 2
DOCUMENT_EXTENSION = re.compile(r'\.(?:pdf|docx?|txt|rtf|odt)$', re.I)
TRAILING_GZ = re.compile(r'(?:_Gz)+(?=(?:_Report)?$)', re.I)


class ConversionError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def clean_report_name(name):
    extension = DOCUMENT_EXTENSION.search(name)
    suffix = extension[0] if extension else ''
    return TRAILING_GZ.sub('', name.removesuffix(suffix)) + suffix


def similarity_output_name(filename):
    stem = TRAILING_GZ.sub('', Path(filename).stem)
    return f'{stem}_turnitin.pdf'


def validate_upload(filename, data, author='', description='', issue='', journal=''):
    if not filename or not data:
        raise ConversionError('Pilih file PDF terlebih dahulu.')
    filename = filename.replace('\\', '/').rsplit('/', 1)[-1]
    if not filename.lower().endswith('.pdf') or '\x00' in filename or b'%PDF-' not in data[:1024]:
        raise ConversionError('File yang diunggah harus berupa PDF.')
    if len(data) > MAX_UPLOAD_BYTES:
        raise ConversionError('Ukuran file maksimal 50 MB.', 413)
    author, description, issue, journal = (value.strip() for value in (author, description, issue, journal))
    if len(author) > 150 or len(description) > 1000:
        raise ConversionError('Author maksimal 150 karakter dan description maksimal 1.000 karakter.')
    if len(issue) > 150 or len(journal) > 150:
        raise ConversionError('Issue dan journal maksimal 150 karakter.')
    if any('\x00' in value for value in (author, description, issue, journal)):
        raise ConversionError('Teks author atau description tidak valid.')
    return filename, data, author, description, issue, journal


def run_pdf_command(command, output_path, failure_message, timeout):
    try:
        result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True,
                                encoding='utf-8', errors='replace', timeout=timeout,
                                env={**os.environ, 'PYTHONIOENCODING': 'utf-8'})
    except subprocess.TimeoutExpired as exc:
        raise ConversionError('Proses melewati batas waktu konversi.', 504) from exc
    if result.returncode or not output_path.is_file():
        logging.error('PDF processing failed: %s', result.stderr.strip())
        detail = next((line.removeprefix('Gagal:').strip()
                       for line in reversed(result.stderr.splitlines()) if line.startswith('Gagal:')), '')
        raise ConversionError(detail or failure_message, 422)
    return output_path.read_bytes()


def convert_upload(filename, data, author='', description='', issue='', journal='', *, timeout=CONVERSION_TIMEOUT):
    # Each conversion has its own process and temporary files, including its PDF/font state.
    with tempfile.TemporaryDirectory(prefix='pdf-converter-') as directory:
        input_path = Path(directory) / 'input.pdf'
        output_path = Path(directory) / 'output.pdf'
        input_path.write_bytes(data)
        command = [sys.executable, str(ROOT / 'main.py'), str(input_path), str(output_path)]
        for flag, value in (('author', author), ('description', description), ('issue', issue), ('journal', journal)):
            if value:
                command.append(f'--{flag}={value}')
        pdf = run_pdf_command(command, output_path,
                              'Konversi gagal. Pastikan PDF merupakan laporan similarity yang didukung.', timeout)
        return pdf, similarity_output_name(filename)


def replace_logo_upload(filename, data, *, timeout=CONVERSION_TIMEOUT):
    with tempfile.TemporaryDirectory(prefix='pdf-logo-') as directory:
        input_path = Path(directory) / 'input.pdf'
        output_path = Path(directory) / 'output.pdf'
        input_path.write_bytes(data)
        command = [sys.executable, str(ROOT / 'replace_pdf_logo.py'), str(input_path),
                   str(ROOT / 'logo-ithenticate.svg'), str(output_path)]
        pdf = run_pdf_command(command, output_path,
                              'Gagal mengganti logo. Gunakan laporan cek AI dengan logo Turnitin pada header/footer.',
                              timeout)
        return pdf, f'{Path(filename).stem}_ithenticate.pdf'
