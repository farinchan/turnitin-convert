import io
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import web
from pypdf import PdfReader
from reportlab.pdfgen import canvas


def pdf_fixture():
    data = io.BytesIO()
    c = canvas.Canvas(data)
    lines = ['oid:11:222 Similarity Report ID:', 'PAPER NAME', 'Web Test',
             'WORD COUNT', '10 Words', 'CHARACTER COUNT', '50 Characters',
             'PAGE COUNT', '1 Pages', 'FILE SIZE', '1KB',
             'SUBMISSION DATE', 'Jan 1, 2025', 'REPORT DATE', 'Jan 1, 2025',
             '0% Overall Similarity', '0% Internet database',
             '0% Publications database', '0% Submitted Works database']
    for i, line in enumerate(lines):
        c.drawString(36, 800 - i * 22, line)
    c.showPage()
    c.drawString(85, 720, 'Original manuscript from web upload.')
    c.showPage()
    c.save()
    return data.getvalue()


def multipart(filename, data, author='Penulis Web', description='Deskripsi uji'):
    boundary = '----PDFConverterTestBoundary'
    parts = []
    for key, value in [('author', author), ('description', description)]:
        parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{key}"\r\n\r\n{value}\r\n'.encode('utf-8'))
    parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{filename}"\r\nContent-Type: application/pdf\r\n\r\n'.encode('utf-8'))
    parts.extend([data, f'\r\n--{boundary}--\r\n'.encode('ascii')])
    return f'multipart/form-data; boundary={boundary}', b''.join(parts)


class WebTests(unittest.TestCase):
    def test_upload_preserves_pdf_bytes_and_form_fields(self):
        data = pdf_fixture()
        args = web.parse_form(*multipart('laporan baru.pdf', data))
        self.assertEqual(args, ('laporan baru.pdf', data, 'Penulis Web', 'Deskripsi uji'))

    def test_upload_runs_real_converter_and_keeps_metadata_empty(self):
        args = web.parse_form(*multipart('laporan baru.pdf', pdf_fixture()))
        pdf, name = web.convert_upload(*args)
        reader = PdfReader(io.BytesIO(pdf))
        self.assertEqual(name, 'laporan baru_converted.pdf')
        self.assertEqual(len(reader.pages), 3)
        cover = ''.join(reader.pages[0].extract_text().split())
        self.assertIn('PenulisWeb', cover)
        self.assertIn('Deskripsiuji', cover)
        self.assertEqual(reader.metadata.get('/Title'), '')
        self.assertEqual(reader.metadata.get('/Subject'), '')
        self.assertIn('Original manuscript', reader.pages[-1].extract_text())

    def test_invalid_and_empty_files_are_rejected(self):
        for filename, data in [('test.txt', b'%PDF-1.7'), ('test.pdf', b'not PDF'), ('', b''), ('test.pdf', b'')]:
            with self.subTest(filename=filename, data=data), self.assertRaises(web.FormError):
                web.parse_form(*multipart(filename, data))

    def test_filename_is_separated_from_server_path(self):
        args = web.parse_form(*multipart('../secret.pdf', b'%PDF-1.7'))
        self.assertEqual(args[0], 'secret.pdf')

    def test_missing_boundary_and_overlong_fields_are_rejected(self):
        with self.assertRaises(web.FormError):
            web.parse_form('multipart/form-data;', b'broken')
        with self.assertRaises(web.FormError):
            web.parse_form(*multipart('test.pdf', b'%PDF-1.7', author='a' * 151))

    def test_form_renders_with_escaped_errors(self):
        page = web.form_page('<script>bad()</script>').decode('utf-8')
        self.assertIn('&lt;script&gt;bad()&lt;/script&gt;', page)
        for field in ['author', 'description', 'file']:
            self.assertIn(f'name="{field}"', page)


if __name__ == '__main__':
    unittest.main()
