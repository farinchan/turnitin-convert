"""Local web interface for the PDF converter. Run: python web.py."""

import argparse
import html
import json
import logging
import threading
from email import policy
from email.parser import BytesParser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from string import Template
from urllib.parse import quote, urlsplit

from conversion import (MAX_CONCURRENT_CONVERSIONS, MAX_UPLOAD_BYTES, ROOT,
                        ConversionError as FormError, convert_upload, replace_logo_upload, validate_upload)

MAX_REQUEST_BYTES = MAX_UPLOAD_BYTES + 64 * 1024
CONVERSION_SLOTS = threading.BoundedSemaphore(MAX_CONCURRENT_CONVERSIONS)
TURNITIN_FALLBACK = 'hasil_turnitin.pdf'
ITHENTICATE_FALLBACK = 'hasil_ithenticate.pdf'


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
                fields[name] = payload.decode('utf-8')
            except UnicodeDecodeError as exc:
                raise FormError('Teks author atau description tidak valid.') from exc
    if not upload:
        raise FormError('Pilih file PDF terlebih dahulu.')
    result = validate_upload(*upload, **fields)
    return result if include_context else result[:4]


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
