"""Reformat an iThenticate PDF using the layout of the supplied reference.

Usage: python main.py nama_filenya.pdf
Output: nama_filenya_converted.pdf (beside the input file).
The similarity results and manuscript are preserved, not recalculated.
"""

import argparse
import io
import json
import os
import re
import sys
import tempfile
from pathlib import Path

try:
    from pypdf import PdfReader, PdfWriter, Transformation
    from pypdf.annotations import Link
    from pypdf.errors import PdfReadError
    from pypdf.generic import ArrayObject, ContentStream, Fit, NameObject
    from reportlab.lib.colors import HexColor
    from reportlab.lib.utils import ImageReader
    from reportlab.pdfgen import canvas
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from replace_pdf_logo import draw_svg_logo
except ModuleNotFoundError as exc:
    raise SystemExit(
        f'Dependency belum tersedia: {exc.name}.\n'
        'Jalankan sekali: python -m pip install -r requirements.txt'
    ) from None


WIDTH, HEIGHT = 612, 792
ASSETS = Path(__file__).with_name('assets')
FONT_GROUPS = {}
VECTORS = {}


def load_assets():
    if FONT_GROUPS:
        return
    entries = json.loads((ASSETS / 'fonts.json').read_text(encoding='utf-8'))
    vectors = json.loads((ASSETS / 'vectors.json').read_text(encoding='utf-8'))
    groups = {}
    for entry in entries:
        name = entry['name']
        font = TTFont(name, str(ASSETS / entry['file']))
        # Each embedded subset needs its own PDF font identity.
        font.face.name = f'Reference-{name}'.encode('ascii')
        pdfmetrics.registerFont(font)
        groups.setdefault(entry['group'], []).append(name)
    if not {'regular', 'bold', 'heading', 'display'} <= groups.keys():
        raise ValueError('Aset font tidak lengkap. Pulihkan folder assets dari paket aplikasi.')
    if not {'logo', 'internet', 'publication', 'student', 'description'} <= vectors.keys():
        raise ValueError('Aset ikon tidak lengkap. Pulihkan folder assets dari paket aplikasi.')
    FONT_GROUPS.update(groups)
    VECTORS.update(vectors)


def font_runs(content, group='regular'):
    candidates = FONT_GROUPS[group]
    if group == 'display':
        candidates = candidates + FONT_GROUPS['heading']
    if group in ('display', 'heading'):
        candidates = candidates + FONT_GROUPS['bold']
    candidates = candidates + FONT_GROUPS['regular']
    for name in FONT_GROUPS[group]:
        if all(ord(char) in pdfmetrics.getFont(name).face.charToGlyph for char in str(content)):
            return [(name, str(content))]
    runs = []
    for char in str(content):
        name = next((n for n in candidates if ord(char) in pdfmetrics.getFont(n).face.charToGlyph),
                    FONT_GROUPS['regular'][0])
        if runs and runs[-1][0] == name:
            runs[-1] = (name, runs[-1][1] + char)
        else:
            runs.append((name, char))
    return runs


def text_width(content, size, group='regular'):
    return sum(pdfmetrics.stringWidth(run, name, size) for name, run in font_runs(content, group))


def label(c, x, baseline_top, content, size=7.5, group='regular', color='#181818', align='left', max_width=None):
    """Place text by baseline measured from the top edge of the reference."""
    content = str(content)
    width = text_width(content, size, group)
    if max_width and width > max_width:
        size *= max_width / width
        width = max_width
    x -= width if align == 'right' else width / 2 if align == 'center' else 0
    c.setFillColor(HexColor(color))
    obj = c.beginText(x, HEIGHT - baseline_top)
    for name, run in font_runs(content, group):
        obj.setFont(name, size)
        obj.textOut(run)
    c.drawText(obj)


def vector(c, name, x, top, width=None, height=None):
    art = VECTORS[name]
    sx = (width or art['width']) / art['width']
    sy = (height or art['height']) / art['height']
    c.saveState()
    c.translate(x, HEIGHT - top)
    c.scale(sx, sy)
    for shape in art['shapes']:
        color = shape['color']
        if color is not None:
            c.setFillColorRGB(*color) if isinstance(color, list) else c.setFillGray(color)
        color = shape['line_color']
        if color is not None:
            c.setStrokeColorRGB(*color) if isinstance(color, list) else c.setStrokeGray(color)
        c.setLineWidth(shape['line_width'])
        p = c.beginPath()
        for command, *points in shape['path']:
            if command == 'm':
                p.moveTo(points[0][0], -points[0][1])
            elif command == 'l':
                p.lineTo(points[0][0], -points[0][1])
            elif command == 'c':
                p.curveTo(*[v for px, py in points for v in (px, -py)])
            elif command == 'h':
                p.close()
            else:
                raise ValueError(f'Unsupported vector command: {command}')
        c.drawPath(p, stroke=int(shape['stroke']), fill=int(shape['fill']),
                   fillMode=0 if shape['evenodd'] else 1)
    c.restoreState()


def divider(c, top, right=576):
    c.setFillColor(HexColor('#E5E7EB'))
    c.rect(36, HEIGHT - top - .75, right - 36, .75, stroke=0, fill=1)
# Source number and category colors sampled from the reference PDF.
SOURCE_COLORS = (
    ("#C2185B", "#FACEDD"),
    ("#1D4ED8", "#D4E4FD"),
    ("#047857", "#CBEFE3"),
    ("#6D28D9", "#E5DBFD"),
)


SOURCE_KINDS = {
    'internet': 'Internet', 'publication': 'Publication',
    'publications': 'Publication', 'submitted works': 'Student papers',
    'student papers': 'Student papers', 'crossref': 'Crossref',
    'crossref posted content': 'Crossref Posted Content',
    'crossref posted content database': 'Crossref Posted Content',
}


def parse_sources(page_texts):
    """Read numbered records without allowing an unrecognized type to swallow a row."""
    sources = []
    for page_number, text in page_texts:
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        expected = len(sources) + 1
        try:
            index = lines.index(str(expected))
        except ValueError:
            raise ValueError(f'Halaman {page_number}: awal sumber nomor {expected} tidak ditemukan.') from None
        while index < len(lines) and re.fullmatch(r'[0-9]+', lines[index]):
            number = int(lines[index])
            if number != len(sources) + 1:
                raise ValueError(f'Halaman {page_number}: urutan sumber {number} tidak sesuai, seharusnya {len(sources)+1}.')
            index += 1
            title = []
            while index < len(lines) and not re.fullmatch(r'<?\s*\d+(?:\.\d+)?\s*%', lines[index]):
                if re.fullmatch(r'Sources overview', lines[index], re.I):
                    break
                title.append(lines[index])
                index += 1
            if not title or index + 1 >= len(lines) or not re.fullmatch(r'<?\s*\d+(?:\.\d+)?\s*%', lines[index]):
                raise ValueError(f'Halaman {page_number}: judul atau persentase sumber {number} tidak lengkap.')
            score = re.sub(r'\s+', '', lines[index])
            index += 1
            raw_kind = lines[index]
            kind = SOURCE_KINDS.get(raw_kind.lower())
            # Some exporters wrap this database name across two lines.
            if index + 1 < len(lines) and SOURCE_KINDS.get(f'{raw_kind} {lines[index+1]}'.lower()):
                index += 1
                kind = SOURCE_KINDS[f'{raw_kind} {lines[index]}'.lower()]
            if not kind:
                raise ValueError(f'Halaman {page_number}: jenis sumber {number} belum didukung: {raw_kind}.')
            sources.append((number, ' '.join(title), score, kind))
            index += 1
        if index < len(lines) and not re.fullmatch(r'Sources overview', lines[index], re.I):
            raise ValueError(f'Halaman {page_number}: entri setelah sumber {sources[-1][0]} tidak dikenali: {lines[index]}.')
    return sources


def read_report(reader):
    if not reader.pages:
        raise ValueError('PDF tidak berisi halaman.')
    texts = [page.extract_text() or "" for page in reader.pages]
    summary = texts[0]

    def value(label):
        match = re.search(rf"{label}\s*\n([^\n]+)", summary, re.I)
        if not match:
            raise ValueError(f"Metadata tidak ditemukan: {label}")
        return match.group(1).strip()

    report_id = re.search(r"(?:trn:)?oid:+\d+:\d+", summary, re.I)
    overall = re.search(r"(\d+(?:\.\d+)?%)\s+Overall Similarity", summary, re.I)
    if not report_id or not overall:
        raise ValueError("Input bukan laporan iThenticate yang didukung.")
    starts = [i for i, text in enumerate(texts) if re.search(r'\bSources overview\b', text, re.I)]
    if not starts and float(overall.group(1).rstrip('%')) == 0:
        starts = [len(texts)]
    if not starts or (starts[0] != len(texts) and starts != list(range(starts[0], len(texts)))):
        raise ValueError("Bagian Sources overview tidak ditemukan atau tidak berurutan.")
    sources = parse_sources((i + 1, texts[i]) for i in range(starts[0], len(texts)))
    if (not sources and float(overall.group(1).rstrip('%')) != 0) or [s[0] for s in sources] != list(range(1, len(sources) + 1)):
        raise ValueError("Daftar sumber tidak dapat dibaca lengkap.")
    databases = {}
    for label in ("Internet database", "Publications database", "Submitted Works database"):
        match = re.search(rf"(\d+(?:\.\d+)?%)\s+{label}", summary, re.I)
        if not match:
            raise ValueError(f"Persentase database tidak ditemukan: {label}")
        databases[label] = match.group(1)
    manuscript = list(range(1, starts[0]))
    if not manuscript:
        raise ValueError('Halaman naskah tidak ditemukan pada laporan.')
    filter_section = re.search(r'Excluded from Similarity Report\s*\n(.*?)(?=\nSummary\s*$|\Z)',
                               summary, re.I | re.S)
    filter_text = filter_section.group(1) if filter_section else ''
    return dict(
        title=value("PAPER NAME"), words=value("WORD COUNT"),
        characters=value("CHARACTER COUNT"), pages=value("PAGE COUNT"),
        file_size=value("FILE SIZE"), submitted=value("SUBMISSION DATE"),
        reported=value("REPORT DATE"), report_id=report_id.group(),
        overall=overall.group(1), databases=databases, sources=sources,
        manuscript=manuscript,
        exclusions=[label for needle, label in [
            ("Bibliographic material", "Bibliography"),
            ("Quoted material", "Quoted Text"),
            ("Cited material", "Cited Text"),
            ("Abstract", "Abstract"),
            ("Methods and Materials", "Methods and Materials"),
        ] if re.search(rf'\b{re.escape(needle)}\b', filter_text, re.I)],
        small_matches=re.search(r"Small Matches \(([^)]+)\)", filter_text, re.I),
    )


def submission_id(report):
    return re.sub(r'^(?:trn:)?oid:+', 'trn:oid:::', report['report_id'], flags=re.I)


def chrome(c, number, total, section, report, logo, footer_top=759):
    body = section == 'Integrity Submission'
    for baseline_top in ((27, 773) if body else (38.25, footer_top)):
        if body:
            if logo.suffix.lower() == '.svg':
                draw_svg_logo(c, logo, 44, HEIGHT - baseline_top - 5, 63.4535948, 18.67)
            else:
                image = ImageReader(str(logo))
                c.drawImage(image, 44, HEIGHT - baseline_top - 5, width=63.4535948,
                            height=18.67, mask='auto')
            x, right, size = 117.4535948, 568, 7.5
        else:
            if logo.suffix.lower() == '.svg':
                draw_svg_logo(c, logo, 36, HEIGHT - baseline_top - 6.75, 60, 18)
            elif logo == Path(__file__).with_name('logo.jpg'):
                vector(c, 'logo', 36, baseline_top - 11.25)
            else:
                c.drawImage(ImageReader(str(logo)), 36, HEIGHT - baseline_top - 6.75,
                            width=60, height=18, mask='auto')
            x, right, size = 114, 576, 6.9975
        label(c, x, baseline_top, f'Page {number} of {total} - {section}', size)
        label(c, right, baseline_top, f"Submission ID   {submission_id(report)}", size,
              align='right', max_width=right - 365)


def make_page(number, total, section, report, logo, draw=None, footer_top=759):
    buffer = io.BytesIO()
    c = canvas.Canvas(buffer, pagesize=(WIDTH, HEIGHT))
    chrome(c, number, total, section, report, logo, footer_top)
    if draw:
        draw(c)
    c.showPage()
    c.save()
    buffer.seek(0)
    return PdfReader(buffer).pages[0]


def cover(c, report):
    author = (report.get('author') or '').strip()
    if author:
        label(c, 36, 363.75, author, 19.995, 'display', max_width=540)
    label(c, 36, 390, report['title'], 13.995, 'heading', max_width=540)
    vector(c, 'description', 36, 403)
    label(c, 51.75, 411, report.get('description') or 'Nagastra Publisher',
          8.4975, color='#626262', max_width=524.25)
    divider(c, 434.25)
    label(c, 36, 457.5, 'Document Details', 9.495, 'bold')
    fields = [("Submission ID", submission_id(report)),
              ("Submission Date", report['submitted']),
              ("Report Date", report['reported']),
              ("File Name", report['title'] if report['title'].lower().endswith('.pdf') else report['title'] + '.pdf'),
              ("File Size", report['file_size'].replace('KB', ' KB'))]
    for i, (field_label, value) in enumerate(fields):
        baseline = 481.5 + i * 34.5
        # Keep labels muted while retaining the reference's bold metadata font.
        label(c, 36, baseline, field_label, 7.5, 'bold', '#626262')
        label(c, 36, baseline + 12, value, 7.5, 'bold', max_width=325)
    c.setFillColor(HexColor('#F7F8F9'))
    c.roundRect(377.25, HEIGHT - 548.25, 105, 66.75, 2.25, fill=1, stroke=0)
    for i, value in enumerate([report['pages'], report['words'], report['characters']]):
        value = re.sub(r'^\d+', lambda m: f'{int(m.group()):,}', value)
        label(c, 389.25, 498 + i * 19.5, value, 7.5, 'bold')


def database_summary(c, report, baseline_top):
    label(c, 36, baseline_top, 'Top Sources', 10.5, 'bold')
    labels = ["Internet sources", "Publications", "Submitted works (Student Papers)"]
    for i, ((_, score), title) in enumerate(zip(report['databases'].items(), labels)):
        row = baseline_top + 17.25 + i * 14.25
        label(c, 36, row, score, 7.245, 'bold')
        vector(c, ('internet', 'publication', 'student')[i], 60, row - 7.25)
        label(c, 75, row, title, 7.245)


def overview(c, report):
    label(c, 36, 78, f"{report['overall']} Overall Similarity", 18, 'heading')
    label(c, 36, 91.5, 'The combined total of all matches, including overlapping sources, for each database.',
          7.245, color='#626262')
    exclusions = report['exclusions'][:]
    if report['small_matches']:
        exclusions.append(f"Small Matches ({report['small_matches'].group(1).replace('Less then', 'Less than')})")
    if exclusions:
        label(c, 36, 115.5, 'Filtered from the Report', 8.4975, 'bold')
    summary_top = 115.5
    for i, title in enumerate(exclusions):
        baseline = 131.25 + i * 14.25 - (0.75 if i >= 2 else 0)
        c.setFillColor(HexColor('#181818'))
        p = c.beginPath()
        p.moveTo(36, HEIGHT - baseline + 4)
        p.lineTo(38.5, HEIGHT - baseline + 2)
        p.lineTo(36, HEIGHT - baseline)
        p.close()
        c.drawPath(p, fill=1, stroke=0)
        label(c, 43.5, baseline, title, 7.245)
    if exclusions:
        separator_top = baseline + 17.25
        divider(c, separator_top)
        summary_top = separator_top + 23.25
    database_summary(c, report, summary_top)
    divider(c, summary_top + 63)


def source_list(c, report, sources, first):
    if first:
        database_summary(c, report, 81)
        divider(c, 150)
        label(c, 36, 176.25, 'Top Sources', 10.5, 'heading')
        label(c, 36, 189, 'The sources with the highest number of matches within the submission. Overlapping sources will not be displayed.',
              7.5, color='#626262')
        top = 206.25
    else:
        top = 68.25
    for number, title, score, kind in sources:
        foreground, background = SOURCE_COLORS[(number - 1) % len(SOURCE_COLORS)]
        c.setFillColor(HexColor(foreground))
        c.roundRect(36, HEIGHT - top - 13.5, 22.5, 13.5, 6.75, fill=1, stroke=0)
        label(c, 47.25, top + 9, number, 6.795, 'bold', '#FFFFFF', 'center')
        c.setFillColor(HexColor(background))
        c.roundRect(64.5, HEIGHT - top - 13.5, 73.5, 13.5, 6.75, fill=1, stroke=0)
        label(c, 101.25, top + 9, kind, 6.795, 'bold', align='center', max_width=67.5)
        # The reference uses a single source-title line in a 399.75 pt column.
        # Reduce only exceptionally long titles to retain all supplied text.
        size = min(8.1975, 372 / max(text_width(title, 1, 'bold'), 1))
        label(c, 36, top + 25.5, title, size, 'bold')
        label(c, 435.75, top + 27, score, 9.495, 'bold', align='right')
        divider(c, top + 37.5, 435.75)
        top += 45.75


def relocate_match_indicators(source, reader, scale, dy):
    """Remove only the original marker artwork, retaining every highlight path.

    iThenticate's overlay consists of balanced graphics groups: first highlight,
    marker capsule, white number, then any remaining highlight rectangles.
    The manuscript's original graphics group is left intact.
    """
    decoded = {}

    def visitor(value, cm, tm, font, size):
        if re.fullmatch(r'[0-9]+', value.strip()):
            decoded[(round(tm[4], 4), round(tm[5], 4))] = int(value.strip())

    source.extract_text(visitor_text=visitor)
    if not decoded:
        return []
    stream = ContentStream(source.get_contents(), reader)
    ops = stream.operations
    groups, depth, start = [], 0, None
    for i, (_, operator) in enumerate(ops):
        if operator == b'q':
            if depth == 0:
                start = i
            depth += 1
        elif operator == b'Q':
            depth -= 1
            if depth == 0 and start is not None:
                groups.append((start, i + 1))
    removed, markers = set(), []

    def path_bounds(group):
        points = []
        for args, op in group:
            if op in (b'm', b'l', b'c'):
                points.extend(zip(map(float, args[::2]), map(float, args[1::2])))
        if not points:
            raise ValueError('Geometri penanda similarity tidak dikenali.')
        return (min(x for x, _ in points), min(y for _, y in points),
                max(x for x, _ in points), max(y for _, y in points))

    for j, (start, end) in enumerate(groups):
        group = ops[start:end]
        # Identify the overlay structurally, independent of generated font names.
        if (sum(op == b'Tm' for _, op in group) != 1
                or sum(op == b'Tf' for _, op in group) != 1
                or not any(op == b'rg' and tuple(map(float, args)) == (1, 1, 1) for args, op in group)):
            continue
        tm = next(args for args, op in group if op == b'Tm')
        number = decoded.get((round(float(tm[4]), 4), round(float(tm[5]), 4)))
        if number is None:
            continue
        if j < 2:
            raise ValueError('Nomor penanda similarity tidak dapat dipetakan.')
        shape_start, shape_end = groups[j - 1]
        shape = ops[shape_start:shape_end]
        highlight = ops[slice(*groups[j - 2])]
        if not any(op == b'c' for _, op in shape) or any(op == b'gs' for _, op in shape):
            raise ValueError('Bentuk penanda similarity tidak dikenali.')
        if not any(op == b'gs' for _, op in highlight):
            raise ValueError('Highlight untuk penanda similarity tidak ditemukan.')
        old_rect = path_bounds(shape)
        bounds = path_bounds(highlight)
        matrix = next(args for args, op in highlight if op == b'cm')
        anchor_y = float(matrix[5]) + (bounds[1] + bounds[3]) / 2
        color = next(tuple(map(float, args)) for args, op in shape if op == b'rg')
        markers.append({'number': number, 'top': HEIGHT - (anchor_y * scale + dy) - 5.8,
                        'old_rect': old_rect, 'color': color})
        removed.update(range(shape_start, shape_end))
        removed.update(range(start, end))
    stream.operations = [op for i, op in enumerate(ops) if i not in removed]
    source[NameObject('/Contents')] = stream
    # Remove the old marker link hitboxes; new links use the generated source pages.
    if '/Annots' in source:
        kept = []
        for ref in source['/Annots']:
            rect = ref.get_object().get('/Rect')
            matches = rect is not None and any(
                max(abs(float(a) - b) for a, b in zip(rect, m['old_rect'])) < .1 for m in markers)
            if not matches:
                kept.append(ref)
        source[NameObject('/Annots')] = ArrayObject(kept)
    # Keep closely spaced markers legible, preserving their vertical order.
    previous_bottom = -float('inf')
    for marker in sorted(markers, key=lambda m: m['top']):
        marker['top'] = max(40, marker['top'], previous_bottom + .6)
        previous_bottom = marker['top'] + 11.6
    if previous_bottom > 744:
        next_top = 744.6
        for marker in sorted(markers, key=lambda m: m['top'], reverse=True):
            marker['top'] = min(marker['top'], next_top - 12.2)
            next_top = marker['top']
        if min(m['top'] for m in markers) < 40:
            raise ValueError('Terlalu banyak penanda pada satu halaman untuk ditata tanpa tumpang tindih.')
    return markers


def draw_match_indicators(c, markers):
    for marker in markers:
        top = marker['top']
        c.setFillColorRGB(*marker['color'])
        c.roundRect(55.75, HEIGHT - top - 11.6, 15.692, 11.6, 5.8, fill=1, stroke=0)
        number = marker['number']
        label(c, 63.596, top + 8.1, number, 6.994 if number < 10 else 6.482,
              color='#FFFFFF', align='center')


def default_output_path(input_path, force=False):
    base = input_path.with_name(f'{input_path.stem}_converted.pdf')
    if force or not base.exists():
        return base
    number = 2
    while True:
        candidate = base.with_name(f'{input_path.stem}_converted_{number}.pdf')
        if not candidate.exists():
            return candidate
        number += 1


def write_verified_pdf(writer, output_path, total, report, force=False):
    """Validate a temporary file before publishing the finished PDF."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    handle, temporary = tempfile.mkstemp(prefix='.pdf-convert-', suffix='.tmp', dir=output_path.parent)
    temporary = Path(temporary)
    try:
        with os.fdopen(handle, 'wb') as stream:
            writer.write(stream)
        check = PdfReader(temporary)
        if len(check.pages) != total or f"{report['overall']}OverallSimilarity" not in ''.join(check.pages[1].extract_text().split()):
            raise ValueError('Validasi hasil PDF gagal; hasil tidak disimpan.')
        if output_path.exists() and not force:
            raise FileExistsError(f'Output sudah ada: {output_path}. Pilih nama baru atau gunakan --force.')
        os.replace(temporary, output_path)
    finally:
        temporary.unlink(missing_ok=True)


def convert(input_path, output_path=None, logo=None, author=None, description=None, force=False):
    input_path = Path(input_path).expanduser().resolve()
    if not input_path.is_file():
        raise FileNotFoundError(f'File input tidak ditemukan: {input_path}')
    if input_path.suffix.lower() != '.pdf':
        raise ValueError('File input harus berekstensi .pdf.')
    output_path = Path(output_path).expanduser().resolve() if output_path else default_output_path(input_path, force)
    if output_path.suffix.lower() != '.pdf':
        raise ValueError('File output harus berekstensi .pdf.')
    if input_path.resolve() == output_path.resolve():
        raise ValueError("Path output harus berbeda dari input.")
    if output_path.exists() and not force:
        raise FileExistsError(f"Output sudah ada: {output_path}. Pilih nama baru.")
    load_assets()
    logo = Path(logo).expanduser().resolve() if logo else Path(__file__).with_name('logo-turnitin.svg')
    if not logo.is_file():
        raise FileNotFoundError(f'Logo tidak ditemukan: {logo}')
    reader = PdfReader(input_path)
    if reader.is_encrypted and not reader.decrypt(''):
        raise ValueError('PDF dilindungi password. Gunakan salinan PDF yang sudah dibuka proteksinya.')
    report = read_report(reader)
    report.update(author=author, description=description)
    # pypdf 7 requires pages to belong to a writer before transforming them.
    # Keep source pages in a separate writer so only converted pages enter output.
    source_document = PdfWriter(clone_from=reader)
    chunks = [report['sources'][:12]] if report['sources'] else []
    chunks.extend(report['sources'][i:i + 15] for i in range(12, len(report['sources']), 15))
    total = 2 + len(chunks) + len(report['manuscript'])
    writer = PdfWriter()
    writer.add_page(make_page(1, total, "Cover Page", report, logo, lambda c: cover(c, report)))
    writer.add_page(make_page(2, total, "Integrity Overview", report, logo, lambda c: overview(c, report)))
    for i, chunk in enumerate(chunks):
        last_rule_top = (206.25 if i == 0 else 68.25) + (len(chunk) - 1) * 45.75 + 37.5
        writer.add_page(make_page(i + 3, total, "Integrity Overview", report, logo,
                                  lambda c, s=chunk, first=i == 0: source_list(c, report, s, first),
                                  footer_top=max(759, last_rule_top + 16.5)))
    for index in report['manuscript']:
        source = source_document.pages[index]
        if source.rotation:
            source.transfer_rotation_to_content()
        # Scale the complete page, including its existing similarity highlights.
        # Exact reference transform: 718 pt page height, centered horizontally,
        # with its bottom at 36 pt (top at 38 pt on a Letter page).
        scale = min(540 / float(source.mediabox.width), 718 / float(source.mediabox.height))
        dy = 36 - float(source.mediabox.bottom) * scale
        markers = relocate_match_indicators(source, source_document, scale, dy)
        if any(m['number'] < 1 or m['number'] > len(report['sources']) for m in markers):
            raise ValueError(f'Halaman {index+1}: nomor penanda tidak ada di daftar sumber.')
        source.scale_by(scale)
        dx = (WIDTH - float(source.mediabox.width)) / 2 - float(source.mediabox.left)
        dy = 36 - float(source.mediabox.bottom)
        page = writer.add_page(make_page(len(writer.pages) + 1, total, "Integrity Submission", report, logo))
        page.merge_transformed_page(source, Transformation().translate(dx, dy))
        if markers:
            buffer = io.BytesIO()
            overlay = canvas.Canvas(buffer, pagesize=(WIDTH, HEIGHT))
            draw_match_indicators(overlay, markers)
            overlay.showPage()
            overlay.save()
            buffer.seek(0)
            page.merge_page(PdfReader(buffer).pages[0])
            for marker in markers:
                number, top = marker['number'], marker['top']
                source_page = 2 if number <= 12 else 3 + (number - 13) // 15
                source_row = number - 1 if number <= 12 else (number - 13) % 15
                row_top = (206.25 if number <= 12 else 68.25) + source_row * 45.75
                writer.add_annotation(len(writer.pages) - 1, Link(
                    rect=(55.75, HEIGHT - top - 11.6, 71.442, HEIGHT - top),
                    target_page_index=source_page, fit=Fit.xyz(left=36, top=HEIGHT - row_top + 12)))
    writer.add_metadata({"/Title": "",
                         "/Subject": "",
                         "/Producer": "Python / pypdf / ReportLab"})
    write_verified_pdf(writer, output_path, total, report, force)
    print(f"Berhasil: {output_path} ({total} halaman, similarity {report['overall']}, {len(report['sources'])} sumber)")
    return output_path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input', help='Path laporan iThenticate PDF')
    parser.add_argument('output', nargs='?', help='Opsional; default: <nama_input>_converted.pdf')
    parser.add_argument("--logo", type=Path, default=Path(__file__).with_name("logo-turnitin.svg"))
    parser.add_argument('--author', help='Nama penulis untuk judul sampul (opsional)')
    parser.add_argument('--description', help='Keterangan di bawah nama dokumen (opsional)')
    parser.add_argument('--force', action='store_true', help='Timpa file hasil yang sudah ada')
    args = parser.parse_args()
    if not args.logo.is_file():
        parser.error(f"Logo tidak ditemukan: {args.logo}")
    try:
        convert(args.input, args.output, args.logo, args.author, args.description, args.force)
    except PermissionError as exc:
        parser.exit(1, f'Gagal: file atau folder tidak dapat ditulis. Tutup PDF hasil jika sedang terbuka, atau pilih folder lain.\n{exc}\n')
    except (ValueError, OSError, PdfReadError) as exc:
        parser.exit(1, f"Gagal: {exc}\n")
    except KeyboardInterrupt:
        parser.exit(130, 'Konversi dibatalkan.\n')


if __name__ == "__main__":
    main()
