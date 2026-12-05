"""Reformat a similarity report using the layout of the supplied reference.

Usage: python main.py nama_filenya.pdf
Output: nama_filenya_turnitin.pdf (beside the input file).
The similarity results and manuscript are preserved, not recalculated.
"""

import argparse
import io
import json
import os
import re
import sys
import tempfile
from datetime import datetime
from pathlib import Path

from conversion import DOCUMENT_EXTENSION, clean_report_name, similarity_output_name

try:
    from pypdf import PdfReader, PdfWriter, Transformation
    from pypdf.annotations import Link
    from pypdf.errors import PdfReadError
    from pypdf.generic import ArrayObject, ContentStream, Fit, NameObject, DictionaryObject, FloatObject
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
FIRST_SOURCE_COUNT, NEXT_SOURCE_COUNT = 11, 14
SOURCE_ROW_HEIGHT = 48
ASSETS = Path(__file__).with_name('assets')
DEFAULT_LOGO = ASSETS / 'logo-turnitin.png'
DEFAULT_DESCRIPTION = 'Konsorsium Turnitin Relawan Jurnal Indonesia'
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
        if 'ascent' in entry:
            font.face.ascent=entry['ascent']
            font.face.descent=entry['descent']
            font.face.capHeight=entry['cap_height']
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
    candidates = candidates + FONT_GROUPS['regular'] + FONT_GROUPS.get('fallback', [])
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


def label(c, x, baseline_top, content, size=7.5, group='regular', color='#191919', align='left', max_width=None):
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
    c.setStrokeColorRGB(.80078125, .80078125, .80078125)
    c.setLineWidth(.5)
    c.line(36, HEIGHT - top, right, HEIGHT - top)
# Source number and category colors sampled from the reference PDF.
SOURCE_COLORS = (
    ((.796875, .078125, .4609375), (.99609375, .86328125, .90625)),
    ((.1328125, .3671875, .77734375), (.83984375, .8984375, .984375)),
    ((0, .45703125, .2734375), (.7578125, .92578125, .875)),
    ((.45703125, .19921875, .90625), (.92578125, .875, .99609375)),
)


def source_position(number):
    if number <= FIRST_SOURCE_COUNT:
        return 2, 198 + (number - 1) * SOURCE_ROW_HEIGHT
    index = number - FIRST_SOURCE_COUNT - 1
    return 3 + index // NEXT_SOURCE_COUNT, 75 + index % NEXT_SOURCE_COUNT * SOURCE_ROW_HEIGHT


def reference_icon(c, name, x, top, width, height):
    c.drawImage(str(ASSETS / 'reference-icons' / f'{name}.png'), x, HEIGHT - top - height,
                width=width, height=height, mask='auto')


SOURCE_KINDS = {
    'internet': 'Internet', 'publication': 'Publication',
    'publications': 'Publication', 'submitted works': 'Student papers',
    'student papers': 'Student papers', 'crossref': 'Crossref',
    'crossref posted content': 'Crossref Posted Content',
    'crossref posted content database': 'Crossref Posted Content',
}
TURNITIN_DATABASES = ('Internet sources', 'Publications', 'Submitted works (Student Papers)')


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


def read_cover_title(page, summary):
    """Read the display title separately from the file name."""
    rows = {}

    def collect(text, cm, tm, _font, size):
        if not text.strip():
            return
        x = tm[4] * cm[0] + tm[5] * cm[2] + cm[4]
        top = HEIGHT - (tm[4] * cm[1] + tm[5] * cm[3] + cm[5])
        size = abs(size * (tm[2] * cm[1] + tm[3] * cm[3]))
        title_position = any(abs(top - baseline) < .1 for baseline in (354, 370, 386))
        if x >= 32 and size < 19 and (title_position or (330 <= top <= 397 and size >= 13)):
            rows.setdefault(round(top, 1), []).append(text)

    page.extract_text(visitor_text=collect)
    if not rows:
        return ''
    # The full text also includes spacing inferred across adjacent font runs.
    words = ''.join(rows[max(rows)]).split()
    joined = ''.join(words)
    return next((' '.join(line.split()) for line in summary.splitlines()
                 if ''.join(line.split()) == joined), ' '.join(words))


def read_formatted_report(texts, cover_page):
    summary, overview = texts[:2]

    def field(*names):
        labels = '|'.join(map(re.escape, names))
        match = re.search(rf'(?mi)^(?:{labels})[ \t]*\n([^\n]+)', summary)
        if not match:
            raise ValueError(f'Metadata tidak ditemukan: {names[0]}')
        return match[1].strip()

    def score(text, name):
        match = re.search(rf'(\d+(?:\.\d+)?%)\s+{re.escape(name)}', text, re.I)
        if not match:
            raise ValueError(f'Persentase tidak ditemukan: {name}')
        return match[1]

    report_id = field('Submission ID')
    if not re.fullmatch(r'(?:trn:)?oid:+\d+:\d+', report_id, re.I):
        raise ValueError('Submission ID tidak valid.')
    overall = score(overview, 'Overall Similarity')
    section = re.compile(r'(?m)^Page \d+ of \d+ - Integrity (Overview|Submission)\b')
    if not re.search(r'(?m)^Page 2 of \d+ - Integrity Overview\b', overview):
        raise ValueError('Halaman Integrity Overview tidak ditemukan.')
    sources, manuscript = [], []
    row = re.compile(r'(?m)^(\d+)[ \t]+([^\n]+)\n')
    chrome = re.compile(r'(?m)^Page \d+ of \d+ - Integrity Overview\b[^\n]*')
    for index, text in enumerate(texts[2:], 2):
        header = section.search(text)
        if not header:
            raise ValueError(f'Halaman {index + 1}: bagian laporan tidak dikenali.')
        if header[1] == 'Submission':
            manuscript.append(index)
            continue
        if manuscript:
            raise ValueError('Halaman daftar sumber muncul setelah naskah.')
        content = chrome.sub('', text).replace('\ufffd', '\u2026')
        rows = list(row.finditer(content))
        if not rows:
            raise ValueError(f'Halaman {index + 1}: daftar sumber tidak ditemukan.')
        for position, match in enumerate(rows):
            number = int(match[1])
            kind = SOURCE_KINDS.get(match[2].strip().lower())
            end = rows[position + 1].start() if position + 1 < len(rows) else len(content)
            details = ' '.join(content[match.end():end].split())
            item = re.fullmatch(r'(.+?)\s+(<?\s*\d+(?:\.\d+)?\s*%)', details)
            if number != len(sources) + 1 or not kind or not item:
                raise ValueError(f'Halaman {index + 1}: entri sumber {number} tidak lengkap.')
            sources.append((number, item[1], re.sub(r'\s+', '', item[2]), kind))

    if not manuscript or (not sources and float(overall.rstrip('%')) != 0):
        raise ValueError('Naskah atau daftar sumber laporan tidak lengkap.')
    counts = {}
    for name in ('Pages', 'Words', 'Characters'):
        match = re.search(rf'(?mi)^([\d,]+\s+{name})[ \t]*$', summary)
        if not match:
            raise ValueError(f'Metadata tidak ditemukan: {name}')
        counts[name.lower()] = match[1]
    filtered = re.search(r'(?ms)^Filtered from the Report[ \t]*\n(.*?)^Top Sources\b', overview)
    exclusions = [line.strip() for line in filtered[1].splitlines() if line.strip()] if filtered else []
    file_name = field('File Name')
    return dict(
        title=read_cover_title(cover_page, summary) or file_name, file_name=file_name,
        file_size=re.sub(r'\s+KB$', 'KB', field('File Size')),
        submitted=field('Submission Date'), reported=field('Download Date', 'Report Date'), report_id=report_id,
        overall=overall, databases={name: score(overview, name) for name in TURNITIN_DATABASES},
        exclusions=exclusions, small_matches=None, sources=sources, manuscript=manuscript,
        formatted=True, **counts,
    )


def read_report(reader):
    if not reader.pages:
        raise ValueError('PDF tidak berisi halaman.')
    texts = [page.extract_text() or "" for page in reader.pages]
    summary = texts[0]
    if re.search(r'(?m)^Page 1 of \d+ - Cover Page\b', summary) and 'Document Details' in summary:
        if len(texts) < 3:
            raise ValueError('Halaman laporan similarity tidak lengkap.')
        return read_formatted_report(texts, reader.pages[0])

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


def chrome(c, number, total, section, report, logo, footer_top=758):
    for baseline_top in (34, footer_top):
        if logo.suffix.lower() == '.svg':
            draw_svg_logo(c, logo, 36, HEIGHT - baseline_top - 6.5, 55, 16.5)
        else:
            c.drawImage(ImageReader(str(logo)), 36, HEIGHT - baseline_top - 6.5,
                        width=55, height=16.5, mask='auto')
        label(c, 107, baseline_top, f'Page {number} of {total} - {section}', 6)
        label(c, 576, baseline_top, f"Submission ID   {submission_id(report)}", 6,
              align='right', max_width=211)


def make_page(number, total, section, report, logo, draw=None, footer_top=758):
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
    description = (report.get('description') or '').strip()
    rows = [(name, (report.get(name) or '').strip()) for name in ('issue', 'journal')]
    rows = [(name, value) for name, value in rows if value]
    rows.append(('institution', description or DEFAULT_DESCRIPTION))
    title_baseline = 386 - 16 * (len(rows) - 1)
    author = (report.get('author') or '').strip()
    if author:
        label(c, 36, title_baseline - 30, author, 20, 'display', max_width=540)
    label(c, 36, title_baseline, report['title'], 17, 'heading', max_width=540)
    for index, (name, value) in enumerate(rows):
        baseline = title_baseline + 20 + index * 16
        reference_icon(c, name, 36, baseline - 9, 12, 12)
        label(c, 56, baseline, value, 8, color='#636363', max_width=520)
    divider(c, 425)
    label(c, 36, 454, 'Document Details', 10, 'bold')
    fields = [("Submission ID", submission_id(report)),
              ("Submission Date", report['submitted']),
              ("Download Date", report.get('downloaded') or report['reported']),
              ("File Name", report.get('file_name') or (report['title'] if DOCUMENT_EXTENSION.search(report['title']) else report['title'] + '.pdf')),
              ("File Size", report['file_size'].replace('KB', ' KB'))]
    for i, (field_label, value) in enumerate(fields):
        baseline = 480 + i * 36
        # Keep labels muted while retaining the reference's bold metadata font.
        label(c, 36, baseline, field_label, 7, 'bold', '#636363')
        label(c, 36, baseline + 14, value, 7, 'bold', max_width=350)
    c.setFillColorRGB(.97265625, .97265625, .97265625)
    c.rect(403, HEIGHT - 548, 89, 78, fill=1, stroke=0)
    for i, value in enumerate([report['pages'], report['words'], report['characters']]):
        value = re.sub(r'^\d+', lambda m: f'{int(m.group()):,}', value)
        label(c, 415, 492 + i * 22, value, 7, 'bold')


def database_summary(c, report, baseline_top):
    label(c, 36.5, baseline_top, 'Top Sources', 10, 'bold')
    for i, (score, title) in enumerate(zip(report['databases'].values(), TURNITIN_DATABASES)):
        row = baseline_top + 20 + i * 14
        label(c, 36.5, row, score, 7)
        name, x, offset, w, h = [('internet',60,6.5,8.5,8.5),
                                ('publication',60,6,9,6.5),('student',61,6,6.5,6.5)][i]
        reference_icon(c, name, x, row-offset, w, h)
        label(c, 74, row, title, 7)


def overview(c, report):
    score = report['overall']
    label(c, 36, 72, score, 17, 'heading')
    label(c, 46 + text_width(score, 17, 'heading'), 72, 'Overall Similarity', 17, 'heading')
    label(c, 36, 87.5, 'The combined total of all matches, including overlapping sources, for each database.',
          7, color='#636363')
    exclusions = report['exclusions'][:]
    if report['small_matches']:
        exclusions.append(f"Small Matches ({report['small_matches'].group(1).replace('Less then', 'Less than')})")
    if exclusions:
        label(c, 36, 111.5, 'Filtered from the Report', 10, 'bold')
    summary_top = 111.5
    for i, title in enumerate(exclusions):
        baseline = 129.5 + i * 14
        c.setFillColor(HexColor('#191919'))
        p = c.beginPath()
        p.moveTo(39, HEIGHT - baseline + 4)
        p.lineTo(41.5, HEIGHT - baseline + 2)
        p.lineTo(39, HEIGHT - baseline)
        p.close()
        c.drawPath(p, fill=1, stroke=0)
        label(c, 48, baseline, title, 7)
    if exclusions:
        separator_top = baseline + 19
        divider(c, separator_top)
        summary_top = separator_top + 24
    database_summary(c, report, summary_top)
    divider(c, summary_top + 76)


def source_list(c, report, sources, first):
    if first:
        database_summary(c, report, 64)
        divider(c, 140)
        label(c, 36, 169, 'Top Sources', 10, 'bold')
        label(c, 36, 184, 'The sources with the highest number of matches within the submission. Overlapping sources will not be displayed.',
              7, color='#636363')
        top = 198
    else:
        top = 75
    for number, title, score, kind in sources:
        foreground, background = SOURCE_COLORS[(number - 1) % len(SOURCE_COLORS)]
        c.setFillColorRGB(*foreground)
        c.roundRect(36, HEIGHT - top - 15, 24.5, 15, 7, fill=1, stroke=0)
        label(c, 48.25, top + 10, number, 7, 'bold', '#FEFEFE', 'center')
        c.setFillColorRGB(*background)
        c.roundRect(66, HEIGHT - top - 15, 70, 15, 7.5, fill=1, stroke=0)
        label(c, 101, top + 10, kind, 7, 'bold', align='center', max_width=64)
        displayed = title
        if text_width(displayed, 8, 'bold') > 342:
            while displayed and text_width(displayed + '\u2026', 8, 'bold') > 342:
                displayed = displayed[:-1]
            displayed = displayed.rstrip() + '\u2026'
        label(c, 36, top + 28, displayed, 8, 'bold')
        label(c, 386, top + 28, score, 8, 'bold')
        if number != report['sources'][-1][0]:
            divider(c, top + 38, 400)
        top += SOURCE_ROW_HEIGHT


def graphics_groups(operations, group_depth=0):
    depth = 0
    start = None
    for index, (_, operator) in enumerate(operations):
        if operator == b'q':
            if depth == group_depth:
                start = index
            depth += 1
        elif operator == b'Q':
            depth -= 1
            if depth == group_depth and start is not None:
                yield start, index + 1


def highlight_state(resources):
    name = NameObject('/MatchHighlight')
    states = resources['/ExtGState'] if '/ExtGState' in resources else DictionaryObject()
    resources[NameObject('/ExtGState')] = states
    states[name] = DictionaryObject({
        NameObject('/Type'): NameObject('/ExtGState'), NameObject('/ca'): FloatObject(.8),
        NameObject('/BM'): NameObject('/Multiply'),
    })
    return name


def make_match_indicator(number, anchor_y):
    return {'number': number, 'top': HEIGHT - anchor_y - 7.753846,
            'color': SOURCE_COLORS[(number - 1) % len(SOURCE_COLORS)][0]}


def place_match_indicators(markers):
    # Place simultaneous matches side by side in the margin, as in the sample.
    occupied = [[] for _ in range(3)]
    for marker in sorted(markers, key=lambda m: m['top']):
        top = max(48, min(marker['top'], 728))
        for column, intervals in enumerate(occupied):
            if all(top + 15.507692 + .5 <= a or top >= b + .5 for a, b in intervals):
                break
        else:
            column = min(range(3), key=lambda n: occupied[n][-1][1])
            top = max(top, occupied[column][-1][1] + .5)
        if top + 15.507692 > 744:
            raise ValueError('Terlalu banyak penanda pada satu halaman untuk ditata tanpa tumpang tindih.')
        marker.update(top=top, x=7.481183 + column * 20.723077)
        occupied[column].append((top, top + 15.507692))
    return markers


def path_bounds(operations):
    points = []
    for args, op in operations:
        if op in (b'm', b'l', b'c'):
            points.extend(zip(map(float, args[::2]), map(float, args[1::2])))
        elif op == b're':
            x, y, w, h = map(float, args)
            points.extend([(x, y), (x+w, y+h)])
    if not points:
        raise ValueError('Geometri penanda similarity tidak dikenali.')
    return (min(x for x, _ in points), min(y for _, y in points),
            max(x for x, _ in points), max(y for _, y in points))


def remove_marker_links(source, rectangles):
    if '/Annots' not in source:
        return
    kept = ArrayObject()
    for ref in source['/Annots']:
        annotation = ref.get_object()
        rect = annotation.get('/Rect')
        if (annotation.get('/Subtype') == '/Link' and rect is not None and len(rect) == 4
                and any(all(abs(float(a) - b) < .1 for a, b in zip(rect, old)) for old in rectangles)):
            continue
        kept.append(ref)
    source[NameObject('/Annots')] = kept


def prepare_exported_manuscript(source, stream, groups):
    """Remove separately painted report chrome and badges from a converter export."""
    operations = stream.operations
    chrome = None
    for start, end in [*graphics_groups(operations, group_depth=1), *groups]:
        labels = [str(args[0]) for args, op in operations[start:end] if op == b'Tj']
        if (len(labels) == 4 and labels[:2] == labels[2:]
                and re.fullmatch(r'Page \d+ of \d+ - Integrity Submission', labels[0])
                and re.fullmatch(r'Submission ID\s+trn:oid:+\d+:\d+', labels[1])):
            chrome = (start, end)
            break
    if chrome is None:
        raise ValueError('Struktur halaman naskah tidak didukung untuk format laporan ini.')

    markers, rectangles = [], []
    removed = [chrome]
    if groups and groups[-1][0] >= chrome[1]:
        start, end = groups[-1]
        overlay = operations[start:end]
        preamble = [b'q', b're', b'W', b'n', b'cm', b'BT', b'Tf', b'TL', b'ET']
        badge = [b'rg', b'n', b'm', b'l', b'c', b'l', b'c', b'l', b'c', b'l', b'c',
                 b'h', b'f*', b'rg', b'BT', b'Tm', b'Tf', b'TL', b'Tj', b'ET']
        if [op for _, op in overlay[:len(preamble)]] == preamble:
            badges = overlay[len(preamble):-1]
            for index in range(0, len(badges), len(badge)):
                shape = badges[index:index + len(badge)]
                if [op for _, op in shape] != badge or not re.fullmatch(r'\d+', str(shape[-2][0][0])):
                    raise ValueError('Penanda similarity pada hasil konverter lama tidak dikenali.')
                rect = path_bounds(shape)
                rectangles.append(rect)
                markers.append(make_match_indicator(int(shape[-2][0][0]), (rect[1] + rect[3]) / 2))
            if markers:
                removed.append((start, end))
    for start, end in sorted(removed, reverse=True):
        del operations[start:end]
    stream.operations = operations
    source[NameObject('/Contents')] = stream
    if rectangles:
        remove_marker_links(source, rectangles)
    return place_match_indicators(markers)


def prepare_formatted_manuscript(source, document):
    """Separate the embedded manuscript from the outer header and footer."""
    stream = source.get_contents()
    if stream is None:
        raise ValueError('Naskah tertanam tidak ditemukan.')
    operations = stream.operations
    groups = list(graphics_groups(operations))
    _, end = groups[0] if groups else (0, 0)
    placement = operations[:end]
    if [op for _, op in placement] != [b'q', b'cm', b'cm', b'cm', b'cm', b'Do', b'Q']:
        return prepare_exported_manuscript(source, stream, groups)
    name = placement[5][0][0]
    resources = source['/Resources'] if '/Resources' in source else {}
    xobjects = resources['/XObject'] if '/XObject' in resources else {}
    if name not in xobjects or xobjects[name].get('/Subtype') != '/Form':
        raise ValueError('Naskah tertanam tidak ditemukan.')
    form = xobjects[name]

    scale, offset = 1, 0
    for matrix, _ in placement[1:5]:
        if matrix[1] != 0 or matrix[2] != 0 or matrix[3] <= 0:
            raise ValueError('Transformasi naskah tertanam tidak didukung.')
        offset += scale * float(matrix[5])
        scale *= float(matrix[3])

    # A manuscript can contain several independent text groups. The export's
    # margin badges use white text drawn after a filled connector and two caps.
    body = ContentStream(form, document)
    ops = body.operations
    # Unmarked pages can draw all of their content directly in the outer state.
    if list(graphics_groups(ops)) != [(0, len(ops))]:
        raise ValueError('Struktur naskah tertanam tidak didukung.')
    groups = list(graphics_groups(ops, group_depth=1))
    markers, removed = [], set()
    for index, (start, stop) in enumerate(groups[1:], 1):
        group = ops[start:stop]
        if index < 4 or not any(op == b'rg' and tuple(args) == (1, 1, 1) for args, op in group):
            continue
        parts = groups[index-3:index]
        shapes = [ops[a:b] for a, b in parts]
        if ([sum(op == b'c' for _, op in shape) for shape in shapes] != [0, 4, 4]
                or not all(any(op in (b'f', b'f*') for _, op in shape) for shape in shapes)):
            continue
        digits = [args[0] for args, op in group if op == b'Tj']
        if len(digits) != 1 or not re.fullmatch(r'\d+', str(digits[0])):
            raise ValueError('Nomor penanda naskah tertanam tidak dikenali.')
        anchors = [float(args[1]) for args, op in shapes[1] if op == b'm']
        if len(anchors) != 1:
            raise ValueError('Bentuk penanda naskah tertanam tidak dikenali.')
        markers.append(make_match_indicator(int(digits[0]), anchors[0] * scale + offset))
        removed.update(range(index - 3, index + 1))

    # Match the report export's highlight hues to the shared converter palette.
    hues = {(.914, .118, .388): 0, (.761, .094, .357): 0,
            (.231, .510, .965): 1, (.114, .306, .847): 1,
            (.063, .725, .506): 2, (.016, .471, .341): 2,
            (.545, .361, .965): 3, (.427, .157, .851): 3}
    if markers:
        if '/Resources' not in form:
            raise ValueError('Resource naskah tertanam tidak ditemukan.')
        paint = highlight_state(form['/Resources'])
        for index in range(len(groups) - 1, 0, -1):
            start, stop = groups[index]
            if index in removed:
                del ops[start:stop]
                continue
            group = ops[start:stop]
            path = [op for _, op in group if op in (b'm', b'l', b'c', b'h', b're', b'f', b'f*')]
            if path not in ([b'm', b'l', b'l', b'l', b'h', b'f'], [b're', b'f']):
                continue
            palette = next((hues.get(tuple(round(float(v), 3) for v in args))
                            for args, op in group if op == b'rg'), None)
            if palette is not None:
                for position in range(start, stop):
                    _, op = ops[position]
                    if op == b'rg':
                        ops[position] = ([FloatObject(v) for v in SOURCE_COLORS[palette][1]], op)
                    elif op == b'gs':
                        ops[position] = ([paint], op)
        body.operations = ops
        form.set_data(body.get_data())
    stream.operations = placement
    source[NameObject('/Contents')] = stream
    source[NameObject('/Resources')] = DictionaryObject({NameObject('/XObject'): DictionaryObject({
        name: xobjects.raw_get(name),
    })})
    return place_match_indicators(markers)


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
    groups = list(graphics_groups(ops))
    removed, markers = set(), []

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
        if not any(op in (b'f',b'f*') for _, op in highlight):
            raise ValueError('Highlight untuk penanda similarity tidak ditemukan.')
        old_rect = path_bounds(shape)
        bounds = path_bounds(highlight)
        matrix = next((args for args, op in highlight if op == b'cm'),[1,0,0,1,0,0])
        anchor_y = float(matrix[5]) + (bounds[1] + bounds[3]) / 2
        if old_rect[0] < 30:
            anchor_y = (old_rect[1]+old_rect[3])/2
        marker = make_match_indicator(number, anchor_y * scale + dy)
        marker.update(old_rect=old_rect, highlight_group=j-2)
        markers.append(marker)
        removed.update(range(shape_start, shape_end))
        removed.update(range(start, end))
    # Paint highlight backgrounds at the reference opacity and preserve the
    # manuscript glyphs beneath the rectangles with Multiply blending.
    insert_gs = set()
    if markers:
        paint = highlight_state(source['/Resources'])
        for index,marker in enumerate(markers):
            end_group=markers[index+1]['highlight_group'] if index+1<len(markers) else len(groups)
            background=SOURCE_COLORS[(marker['number']-1)%4][1]
            for group_index in range(marker['highlight_group'],end_group):
                begin,end=groups[group_index];segment=ops[begin:end]
                if (any(op in (b'BT',b'Do',b'c') for _,op in segment)
                        or not any(op in (b'f',b'f*') for _,op in segment)):
                    continue
                for op_index in range(begin,end):
                    args,op=ops[op_index]
                    if op==b'rg':ops[op_index]=([FloatObject(v) for v in background],op)
                    if op in (b'f',b'f*'):insert_gs.add(op_index)
    updated=[]
    for i,op in enumerate(ops):
        if i in removed:continue
        if i in insert_gs:updated.append(([paint],b'gs'))
        updated.append(op)
    stream.operations = updated
    source[NameObject('/Contents')] = stream
    # Remove the old marker link hitboxes; new links use the generated source pages.
    if markers:
        remove_marker_links(source, [marker['old_rect'] for marker in markers])
    return place_match_indicators(markers)


def draw_match_indicators(c, markers):
    for marker in markers:
        top = marker['top']
        c.setFillColorRGB(*marker['color'])
        x=marker['x']
        c.roundRect(x, HEIGHT - top - 15.507692, 17.723077, 15.507692, 7.753846, fill=1, stroke=0)
        number = marker['number']
        label(c, x+8.8615385, top+10.523077, number, 7.753846, 'bold', '#FEFEFE', 'center')


def default_output_path(input_path, force=False):
    base = input_path.with_name(similarity_output_name(input_path.name))
    if force or not base.exists():
        return base
    number = 2
    while True:
        candidate = base.with_name(f'{base.stem}_{number}.pdf')
        if not candidate.exists():
            return candidate
        number += 1


def write_verified_pdf(writer, output_path, total, report, force=False):
    """Validate a temporary file before publishing the finished PDF."""
    # Merging pages expands their content streams and embeds repeated assets.
    # Recompress drawing commands and share identical fonts/images losslessly.
    for page in writer.pages:
        page.compress_content_streams(level=9)
    # Some exports copy the same large graphics state dictionary into every
    # manuscript form. Indirect objects let pypdf share those dictionaries.
    for obj in tuple(writer._objects):
        if not isinstance(obj, DictionaryObject) or '/Resources' not in obj:
            continue
        resources = obj['/Resources']
        states = resources.get('/ExtGState') if isinstance(resources, DictionaryObject) else None
        if isinstance(states, DictionaryObject):
            resources[NameObject('/ExtGState')] = writer._add_object(states)
    # Deduplicating a mask or font stream can make its parent object identical
    # to another one. The second pass compares the updated references.
    writer.compress_identical_objects(remove_unreferenced=False)
    writer.compress_identical_objects()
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


def convert(input_path, output_path=None, logo=None, author=None, description=None, force=False, issue=None, journal=None):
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
    logo = Path(logo).expanduser().resolve() if logo else DEFAULT_LOGO
    if not logo.is_file():
        raise FileNotFoundError(f'Logo tidak ditemukan: {logo}')
    reader = PdfReader(input_path)
    if reader.is_encrypted and not reader.decrypt(''):
        raise ValueError('PDF dilindungi password. Gunakan salinan PDF yang sudah dibuka proteksinya.')
    report = read_report(reader)
    report['title'] = clean_report_name(report['title'])
    if 'file_name' in report:
        report['file_name'] = clean_report_name(report['file_name'])
    formatted = report.get('formatted', False)
    now = datetime.now().astimezone()
    offset = int(now.utcoffset().total_seconds() // 60)
    zone = f'GMT{offset//60:+d}' if offset % 60 == 0 else now.strftime('GMT%z')
    downloaded = f'{now:%b} {now.day}, {now.year}, {now.hour%12 or 12}:{now:%M %p} {zone}'
    report.update(author=author, description=description, issue=issue, journal=journal, downloaded=downloaded)
    # pypdf 7 requires pages to belong to a writer before transforming them.
    # Keep source pages in a separate writer so only converted pages enter output.
    if formatted:
        source_document = PdfWriter()
        manuscript = [(i, source_document.add_page(reader.pages[i])) for i in report['manuscript']]
    else:
        source_document = PdfWriter(clone_from=reader)
        manuscript = [(i, source_document.pages[i]) for i in report['manuscript']]
    chunks = [report['sources'][:FIRST_SOURCE_COUNT]] if report['sources'] else []
    chunks.extend(report['sources'][i:i + NEXT_SOURCE_COUNT]
                  for i in range(FIRST_SOURCE_COUNT, len(report['sources']), NEXT_SOURCE_COUNT))
    total = 2 + len(chunks) + len(report['manuscript'])
    writer = PdfWriter()
    writer.add_page(make_page(1, total, "Cover Page", report, logo, lambda c: cover(c, report)))
    writer.add_page(make_page(2, total, "Integrity Overview", report, logo, lambda c: overview(c, report)))
    for i, chunk in enumerate(chunks):
        writer.add_page(make_page(i + 3, total, "Integrity Overview", report, logo,
                                  lambda c, s=chunk, first=i == 0: source_list(c, report, s, first)))
    for index, source in manuscript:
        if source.rotation:
            source.transfer_rotation_to_content()
        # Scale the complete page, including its existing similarity highlights.
        # Exact reference transform: 718 pt page height, centered horizontally,
        # with its bottom at 36 pt (top at 38 pt on a Letter page).
        is_letter = abs(float(source.mediabox.width)-WIDTH)<1 and abs(float(source.mediabox.height)-HEIGHT)<1
        scale = 1 if is_letter else min(540 / float(source.mediabox.width), 718 / float(source.mediabox.height))
        dy = -float(source.mediabox.bottom) if is_letter else 36 - float(source.mediabox.bottom) * scale
        if formatted:
            if not is_letter or abs(dy) > .01 or abs(float(source.mediabox.left)) > .01:
                raise ValueError(f'Halaman {index + 1}: ukuran naskah tertanam tidak didukung.')
            markers = prepare_formatted_manuscript(source, source_document)
        else:
            markers = relocate_match_indicators(source, source_document, scale, dy)
        if any(m['number'] < 1 or m['number'] > len(report['sources']) for m in markers):
            raise ValueError(f'Halaman {index+1}: nomor penanda tidak ada di daftar sumber.')
        source.scale_by(scale)
        dx = (WIDTH - float(source.mediabox.width)) / 2 - float(source.mediabox.left)
        dy = -float(source.mediabox.bottom) if is_letter else 36 - float(source.mediabox.bottom)
        page = writer.add_blank_page(WIDTH, HEIGHT)
        page.merge_transformed_page(source, Transformation().translate(dx, dy))
        page.merge_page(make_page(len(writer.pages), total, "Integrity Submission", report, logo))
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
                source_page, row_top = source_position(number)
                writer.add_annotation(len(writer.pages) - 1, Link(
                    rect=(marker['x'], HEIGHT - top - 15.507692, marker['x']+17.723077, HEIGHT - top),
                    target_page_index=source_page, fit=Fit.xyz(left=36, top=HEIGHT - row_top + 12)))
    writer.add_metadata({"/Title": "",
                         "/Subject": "",
                         "/Producer": ""})
    write_verified_pdf(writer, output_path, total, report, force)
    print(f"Berhasil: {output_path} ({total} halaman, similarity {report['overall']}, {len(report['sources'])} sumber)")
    return output_path


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('input', help='Path laporan similarity PDF')
    parser.add_argument('output', nargs='?', help='Opsional; default: <nama_input>_turnitin.pdf')
    parser.add_argument('--logo', type=Path, default=DEFAULT_LOGO)
    parser.add_argument('--author', help='Nama penulis untuk judul sampul (opsional)')
    parser.add_argument('--description', help='Keterangan di bawah nama dokumen (opsional)')
    parser.add_argument('--issue', help='Keterangan issue di sampul (opsional)')
    parser.add_argument('--journal', help='Nama jurnal di sampul (opsional)')
    parser.add_argument('--force', action='store_true', help='Timpa file hasil yang sudah ada')
    args = parser.parse_args()
    if not args.logo.is_file():
        parser.error(f"Logo tidak ditemukan: {args.logo}")
    try:
        convert(args.input, args.output, args.logo, args.author, args.description, args.force, args.issue, args.journal)
    except PermissionError as exc:
        parser.exit(1, f'Gagal: file atau folder tidak dapat ditulis. Tutup PDF hasil jika sedang terbuka, atau pilih folder lain.\n{exc}\n')
    except (ValueError, OSError, PdfReadError) as exc:
        parser.exit(1, f"Gagal: {exc}\n")
    except KeyboardInterrupt:
        parser.exit(130, 'Konversi dibatalkan.\n')


if __name__ == "__main__":
    main()
