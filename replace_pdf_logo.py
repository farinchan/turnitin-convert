"""Replace the raster header/footer logos in the supplied AI report with SVG.

python replace_pdf_logo.py "cek ai (1).pdf" logo-ithenticate.svg
"""

import argparse
import hashlib
import io
import xml.etree.ElementTree as ET
from functools import lru_cache
from pathlib import Path

from pypdf import PdfReader, PdfWriter
from pypdf.errors import PdfReadError
from pypdf.generic import ArrayObject, DecodedStreamObject, NameObject, NumberObject
from reportlab.graphics import renderPDF
from reportlab.graphics.shapes import Drawing, Group
from reportlab.graphics.svgpath import SvgPath
from reportlab.lib.colors import HexColor
from reportlab.pdfgen import canvas


@lru_cache(maxsize=8)
def svg_logo_drawing(path):
    root = ET.parse(path).getroot()
    x, y, w, h = map(float, root.attrib['viewBox'].split())
    drawing = Drawing(w, h)
    group = Group()
    group.translate(-x, h + y)
    group.scale(1, -1)

    def visit(node, fill='black', fill_rule='nonzero'):
        fill = node.get('fill', fill)
        fill_rule = node.get('fill-rule', fill_rule)
        tag = node.tag.rsplit('}', 1)[-1]
        if node.get('transform'):
            raise ValueError('SVG dengan transform belum didukung oleh pengganti logo ini.')
        if tag == 'path':
            group.add(SvgPath(node.attrib['d'], fillColor=None if fill == 'none' else HexColor(fill),
                              strokeColor=None, fillMode=0 if fill_rule == 'evenodd' else 1))
        elif tag not in ('svg', 'g', 'title', 'desc', 'metadata'):
            raise ValueError(f'Elemen SVG belum didukung: {tag}')
        for child in node:
            visit(child, fill, fill_rule)

    visit(root)
    drawing.add(group)
    return drawing


def draw_svg_logo(c, path, x, y, width, height):
    drawing = svg_logo_drawing(str(Path(path).resolve()))
    left, bottom, right, top = drawing.getBounds()
    scale = min(width / (right - left), height / (top - bottom))
    c.saveState()
    c.translate(x + (width - (right - left) * scale) / 2 - left * scale,
                y + (height - (top - bottom) * scale) / 2 - bottom * scale)
    c.scale(scale, scale)
    renderPDF.draw(drawing, c, 0, 0)
    c.restoreState()


def svg_logo_page(path, width=55, height=16.5):
    buffer = io.BytesIO()
    c = canvas.Canvas(buffer, pagesize=(width, height))
    draw_svg_logo(c, path, 0, 0, width, height)
    c.showPage()
    c.save()
    buffer.seek(0)
    return PdfReader(buffer).pages[0]


def replace_logos(input_path, svg_path, output_path):
    input_path, output_path = Path(input_path), Path(output_path)
    if input_path.resolve() == output_path.resolve():
        raise ValueError('Output harus berbeda dari input.')
    if output_path.exists():
        raise FileExistsError(f'Output sudah ada: {output_path}')
    reader = PdfReader(input_path)
    if not reader.pages:
        raise ValueError('PDF tidak berisi halaman.')
    writer = PdfWriter(clone_from=reader)
    logo_page = svg_logo_page(svg_path)
    form = DecodedStreamObject()
    form.set_data(b'q\n0.01818181818181818 0 0 0.06060606060606061 0 0 cm\n'
                  + logo_page.get_contents().get_data() + b'\nQ\n')
    form.update({NameObject('/Type'): NameObject('/XObject'),
                 NameObject('/Subtype'): NameObject('/Form'),
                 NameObject('/FormType'): NumberObject(1),
                 NameObject('/BBox'): ArrayObject([NumberObject(0), NumberObject(0), NumberObject(1), NumberObject(1)]),
                 NameObject('/Resources'): logo_page['/Resources'].clone(writer)})
    replacement = writer._add_object(form)
    # Identify the exact same logo pixels across the report. Other images,
    # including the description icon and manuscript figures, stay untouched.
    first_resources = reader.pages[0]['/Resources']
    first_images = first_resources['/XObject'] if '/XObject' in first_resources else {}
    old_logo = next((ref.get_object() for ref in first_images.values()
                    if ref.get_object().get('/Subtype') == '/Image'
                    and ref.get_object().get('/Width') == 1392
                    and ref.get_object().get('/Height') == 417), None)
    if old_logo is None:
        raise ValueError('Logo header/footer tidak ditemukan. Gunakan laporan cek AI dengan logo Turnitin berbentuk gambar.')
    digest = hashlib.sha256(old_logo.get_data()).digest()
    replaced = 0
    for number, page in enumerate(writer.pages, 1):
        resources = page['/Resources']['/XObject'] if '/XObject' in page['/Resources'] else {}
        count = 0
        for key in list(resources):
            image = resources[key].get_object()
            if (image.get('/Subtype') == '/Image' and image.get('/Width') == 1392
                    and image.get('/Height') == 417 and hashlib.sha256(image.get_data()).digest() == digest):
                resources[key] = replacement
                count += 1
        if not count:
            raise ValueError(f'Logo header/footer tidak ditemukan pada halaman {number}.')
        replaced += count
    output_path.parent.mkdir(parents=True, exist_ok=True)
    writer.write(output_path)
    result = PdfReader(output_path)
    assert len(result.pages) == len(reader.pages)
    for before, after in zip(reader.pages, result.pages):
        assert before.get_contents().get_data() == after.get_contents().get_data()
        assert before.extract_text() == after.extract_text()
        assert len(before.get('/Annots', [])) == len(after.get('/Annots', []))
    print(f'Berhasil: {output_path} ({len(result.pages)} halaman; {replaced} resource logo diganti).')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input', type=Path)
    parser.add_argument('svg', type=Path)
    parser.add_argument('output', nargs='?', type=Path)
    args = parser.parse_args()
    output = args.output or args.input.with_name(f'{args.input.stem}_ithenticate.pdf')
    try:
        replace_logos(args.input, args.svg, output)
    except (ValueError, OSError, PdfReadError, ET.ParseError) as exc:
        parser.exit(1, f'Gagal: {exc}\n')
