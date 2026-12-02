"""Local web interface for the PDF converter. Run: python web.py."""

import argparse
import html
import json
import logging
import os
import subprocess
import sys
import tempfile
import threading
from email import policy
from email.parser import BytesParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from string import Template
from urllib.parse import quote, urlsplit

ROOT = Path(__file__).resolve().parent
MAX_UPLOAD_BYTES = 50 * 1024 * 1024
MAX_REQUEST_BYTES = MAX_UPLOAD_BYTES + 64 * 1024
CONVERSION_TIMEOUT = 300
CONVERSION_SLOTS = threading.BoundedSemaphore(2)
TURNITIN_FALLBACK = 'hasil_turnitin.pdf'
ITHENTICATE_FALLBACK = 'hasil_ithenticate.pdf'


class FormError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def parse_form(content_type, body, include_context=False):
    if not content_type or not content_type.lower().startswith('multipart/form-data;'):
        raise FormError('Kirim file PDF melalui form upload.')
    try:
        envelope = f'Content-Type: {content_type}\r\nMIME-Version: 1.0\r\n\r\n'.encode('ascii')
        message = BytesParser(policy=policy.default).parsebytes(envelope + body)
    except (UnicodeError, ValueError) as exc:
        raise FormError('Data upload tidak valid.') from exc
    if not message.is_multipart() or message.defects:
        raise FormError('Data upload tidak lengkap. Pilih file dan coba lagi.')
    fields, upload = {}, None
    for part in message.iter_parts():
        if part.get_content_disposition() != 'form-data':
            continue
        name = part.get_param('name', header='content-disposition')
        payload = part.get_payload(decode=True)
        if payload is None:
            raise FormError('Data upload tidak valid.')
        if name == 'file':
            if upload is not None:
                raise FormError('Upload satu file PDF saja.')
            upload = (part.get_filename() or '', payload)
        elif name in ('author', 'description', 'issue', 'journal'):
            if name in fields:
                raise FormError('Data form tidak valid.')
            try:
                fields[name] = payload.decode('utf-8').strip()
            except UnicodeDecodeError as exc:
                raise FormError('Teks author atau description tidak valid.') from exc
    if not upload or not upload[0] or not upload[1]:
        raise FormError('Pilih file PDF terlebih dahulu.')
    filename = upload[0].replace('\\', '/').rsplit('/', 1)[-1]
    if not filename.lower().endswith('.pdf') or b'%PDF-' not in upload[1][:1024]:
        raise FormError('File yang diunggah harus berupa PDF.')
    if len(upload[1]) > MAX_UPLOAD_BYTES:
        raise FormError('Ukuran file maksimal 50 MB.', 413)
    if len(fields.get('author', '')) > 150 or len(fields.get('description', '')) > 1000:
        raise FormError('Author maksimal 150 karakter dan description maksimal 1.000 karakter.')
    if any(len(fields.get(key, '')) > 150 for key in ('issue', 'journal')):
        raise FormError('Issue dan journal maksimal 150 karakter.')
    if any('\x00' in value for value in fields.values()):
        raise FormError('Teks author atau description tidak valid.')
    result = (filename, upload[1], fields.get('author', ''), fields.get('description', ''))
    return result + (fields.get('issue',''),fields.get('journal','')) if include_context else result


def run_pdf_command(command, output_path, failure_message):
    try:
        result = subprocess.run(command, cwd=ROOT, capture_output=True, text=True,
                                encoding='utf-8', errors='replace', timeout=CONVERSION_TIMEOUT,
                                env={**os.environ, 'PYTHONIOENCODING': 'utf-8'})
    except subprocess.TimeoutExpired as exc:
        raise FormError('Proses melewati batas 5 menit. Coba file yang lebih kecil.', 504) from exc
    if result.returncode or not output_path.is_file():
        logging.error('PDF processing failed: %s', result.stderr.strip())
        detail = next((line.removeprefix('Gagal:').strip()
                       for line in reversed(result.stderr.splitlines()) if line.startswith('Gagal:')), '')
        raise FormError(detail or failure_message, 422)
    return output_path.read_bytes()


def convert_upload(filename, data, author='', description='', issue='', journal=''):
    # Each request gets its own files and Python process. PDF/font state cannot
    # leak across simultaneous conversions, and temporary uploads are removed.
    with tempfile.TemporaryDirectory(prefix='pdf-converter-web-') as directory:
        input_path = Path(directory) / 'input.pdf'
        output_path = Path(directory) / 'output.pdf'
        input_path.write_bytes(data)
        command = [sys.executable, str(ROOT / 'main.py'), str(input_path), str(output_path)]
        if author:
            command.extend(['--author', author])
        if description:
            command.extend(['--description', description])
        if issue:
            command.extend(['--issue', issue])
        if journal:
            command.extend(['--journal', journal])
        pdf = run_pdf_command(command, output_path,
                              'Konversi gagal. Pastikan PDF merupakan laporan similarity yang didukung.')
        return pdf, f'{Path(filename).stem}_turnitin.pdf'


def replace_logo_upload(filename, data):
    with tempfile.TemporaryDirectory(prefix='pdf-logo-web-') as directory:
        input_path = Path(directory) / 'input.pdf'
        output_path = Path(directory) / 'output.pdf'
        input_path.write_bytes(data)
        command = [sys.executable, str(ROOT / 'replace_pdf_logo.py'), str(input_path),
                   str(ROOT / 'logo-ithenticate.svg'), str(output_path)]
        pdf = run_pdf_command(command, output_path,
                              'Gagal mengganti logo. Gunakan laporan cek AI dengan logo Turnitin pada header/footer.')
        return pdf, f'{Path(filename).stem}_ithenticate.pdf'


def form_page(error='', mode='similarity'):
    is_logo = mode == 'logo'
    template = Template((ROOT / 'templates' / 'index.html').read_text(encoding='utf-8'))
    return template.substitute(
        error=html.escape(error),
        title='Turnitin AI to iThenticate AI' if is_logo else 'PDF Converter',
        intro=('Upload PDF cek AI untuk mengganti logo header dan footer menjadi iThenticate.'
               if is_logo else 'Upload laporan similarity, lalu unduh hasil konversinya.'),
        action='/replace-logo' if is_logo else '/convert',
        download_fallback=ITHENTICATE_FALLBACK if is_logo else TURNITIN_FALLBACK,
        author_fields='' if is_logo else (ROOT / 'templates' / 'author_fields.html').read_text(encoding='utf-8'),
        button='Ganti logo dan unduh' if is_logo else 'Konversi dan unduh',
        processing='Sedang mengganti logo PDF. Mohon tunggu.' if is_logo else 'Sedang mengonversi PDF. Mohon tunggu.',
        similarity_current='' if is_logo else 'aria-current="page"',
        logo_current='aria-current="page"' if is_logo else '',
    ).encode('utf-8')


class RequestHandler(BaseHTTPRequestHandler):
    def reply(self, status, body, content_type, extra_headers=None):
        self.send_response(status)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-store')
        self.send_header('X-Content-Type-Options', 'nosniff')
        self.send_header('Connection', 'close')
        for key, value in (extra_headers or {}).items():
            self.send_header(key, value)
        self.end_headers()
        self.close_connection = True
        try:
            self.wfile.write(body)
        except (BrokenPipeError, ConnectionResetError):
            pass  # A closed browser tab must not interrupt another request.

    def form_error(self, error):
        if 'application/json' in self.headers.get('Accept', ''):
            self.reply(error.status, json.dumps({'error': str(error)}).encode('utf-8'), 'application/json; charset=utf-8')
        else:
            mode = 'logo' if urlsplit(self.path).path.rstrip('/') == '/replace-logo' else 'similarity'
            self.reply(error.status, form_page(str(error), mode), 'text/html; charset=utf-8')

    def do_GET(self):
        path = urlsplit(self.path).path.rstrip('/') or '/'
        if path in ('/', '/ganti-logo'):
            self.reply(200, form_page(mode='logo' if path == '/ganti-logo' else 'similarity'), 'text/html; charset=utf-8')
        else:
            self.reply(404, b'Halaman tidak ditemukan.', 'text/plain; charset=utf-8')

    def do_POST(self):
        path = urlsplit(self.path).path.rstrip('/')
        if path not in ('/convert', '/replace-logo'):
            self.reply(404, b'Halaman tidak ditemukan.', 'text/plain; charset=utf-8')
            return
        acquired = False
        try:
            try:
                length = int(self.headers.get('Content-Length', '0'))
            except ValueError as exc:
                raise FormError('Ukuran upload tidak valid.') from exc
            if self.headers.get('Transfer-Encoding') or length <= 0:
                raise FormError('Data upload tidak valid.')
            if length > MAX_REQUEST_BYTES:
                raise FormError('Ukuran file maksimal 50 MB.', 413)
            acquired = CONVERSION_SLOTS.acquire(blocking=False)
            if not acquired:
                raise FormError('Server sedang mengonversi file lain. Coba lagi sebentar.', 503)
            self.connection.settimeout(60)
            body = self.rfile.read(length)
            if len(body) != length:
                raise FormError('Upload tidak lengkap. Coba lagi.')
            filename, data, author, description, issue, journal = parse_form(self.headers.get('Content-Type'), body, include_context=True)
            if path == '/replace-logo':
                pdf, download_name = replace_logo_upload(filename, data)
                fallback_name = ITHENTICATE_FALLBACK
            else:
                pdf, download_name = convert_upload(filename, data, author, description, issue, journal)
                fallback_name = TURNITIN_FALLBACK
            self.reply(200, pdf, 'application/pdf', {
                'Content-Disposition': f'attachment; filename="{fallback_name}"; filename*=UTF-8\'\'{quote(download_name, safe="")}',
            })
        except FormError as exc:
            self.form_error(exc)
        except (TimeoutError, ConnectionError):
            self.form_error(FormError('Upload terputus atau terlalu lama. Coba lagi.', 408))
        except Exception:
            logging.exception('Web conversion error')
            self.form_error(FormError('Terjadi kesalahan pada server. Coba lagi.', 500))
        finally:
            if acquired:
                CONVERSION_SLOTS.release()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--port', type=int, default=8000)
    args = parser.parse_args()
    try:
        server = ThreadingHTTPServer((args.host, args.port), RequestHandler)
    except OSError as exc:
        parser.exit(1, f'Gagal menjalankan server: {exc}\n')
    print(f'PDF Converter: http://{args.host}:{args.port}', flush=True)
    print('Tekan Ctrl+C untuk berhenti.', flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()


if __name__ == '__main__':
    main()
