"""Extract only fonts and icons from the supplied layout reference.

Repairs the minimal TrueType subsets embedded by pdf-lib without changing
glyph IDs. No person, submission, source-list or similarity data is extracted.
"""
import hashlib
import io
import json
import math
import re
import struct
from pathlib import Path

from pypdf import PdfReader
from reportlab.pdfbase.ttfonts import TTFont

ROOT = Path(__file__).resolve().parents[1]
REFERENCE = ROOT / 'Jawaban UTS SRI ASTUTI EKA PUTRI 25151013.pdf'


def checksum(data):
    data += b'\0' * (-len(data) % 4)
    return sum(struct.unpack(f'>{len(data)//4}I', data)) & 0xffffffff


def repair_font(data, font, name):
    count = struct.unpack_from('>H', data, 4)[0]
    tables = {}
    for i in range(count):
        tag, _, start, length = struct.unpack_from('>4sIII', data, 12 + i*16)
        tables[tag] = data[start:start+length]
    cmap = {}
    for block in re.findall(r'beginbfchar(.*?)endbfchar', font['/ToUnicode'].get_data().decode(), re.S):
        for src, dst in re.findall(r'<([0-9A-Fa-f]+)>\s*<([0-9A-Fa-f]+)>', block):
            text = bytes.fromhex(dst).decode('utf-16-be')
            if len(text) == 1 and ord(text) < 0xffff:
                cmap[ord(text)] = int(src, 16)
    codes = sorted(cmap) + [0xffff]
    n = len(codes)
    search = 2 * 2**int(math.log2(n))
    sub = struct.pack('>7H', 4, 16 + 8*n, 0, 2*n, search, int(math.log2(n)), 2*n-search)
    sub += struct.pack(f'>{n}H', *codes) + b'\0\0' + struct.pack(f'>{n}H', *codes)
    sub += struct.pack(f'>{n}H', *[(cmap[c]-c) & 0xffff if c != 0xffff else 1 for c in codes])
    sub += b'\0\0' * n
    tables[b'cmap'] = struct.pack('>HHHHI', 0, 1, 3, 1, 12) + sub
    names = [(1, name), (2, 'Regular'), (3, name), (4, name), (6, name)]
    records, strings = b'', b''
    for number, value in names:
        encoded = value.encode('utf-16-be')
        records += struct.pack('>6H', 3, 1, 0x409, number, len(encoded), len(strings))
        strings += encoded
    tables[b'name'] = struct.pack('>3H', 0, len(names), 6 + len(records)) + records + strings
    tables[b'post'] = struct.pack('>IihhIIIII', 0x00030000, 0, -100, 50, 0, 0, 0, 0, 0)
    head = bytearray(tables[b'head']);head[8:12] = b'\0'*4;tables[b'head'] = bytes(head)
    tags = sorted(tables)
    power = 2**int(math.log2(len(tags)))
    header = data[:4] + struct.pack('>4H', len(tags), 16*power, int(math.log2(len(tags))), 16*(len(tags)-power))
    directory, body, offset, head_offset = b'', b'', 12+16*len(tags), 0
    for tag in tags:
        value = tables[tag]
        if tag == b'head':head_offset = offset
        directory += struct.pack('>4sIII', tag, checksum(value), offset, len(value))
        value += b'\0' * (-len(value) % 4)
        body += value;offset += len(value)
    result = bytearray(header + directory + body)
    struct.pack_into('>I', result, head_offset+8, (0xb1b0afba-checksum(bytes(result))) & 0xffffffff)
    TTFont(name, io.BytesIO(result))
    return bytes(result)


def main():
    reader = PdfReader(REFERENCE)
    folder = ROOT / 'assets' / 'reference-icons';folder.mkdir(exist_ok=True)
    icon_names = [(0, 'Image-7098480789', 'institution'), (0, 'Image-2000805986', 'journal'),
                  (0, 'Image-7572533686', 'issue'), (1, 'Image-8450180107', 'filter'),
                  (2, 'Image-4824990222', 'internet'),
                  (2, 'Image-578830786', 'publication'), (2, 'Image-6235467693', 'student')]
    for page, key, name in icon_names:
        item = next(im for im in reader.pages[page].images if im.name.rsplit('.', 1)[0] == key)
        item.image.save(folder / f'{name}.png')
    manifest_path = ROOT / 'assets' / 'fonts.json'
    old = [entry for entry in json.loads(manifest_path.read_text()) if not entry['name'].startswith('uts-')]
    entries, seen = [], set()
    for page in reader.pages[:4]:
        for ref in page['/Resources']['/Font'].values():
            font = ref.get_object()
            if '/DescendantFonts' not in font:continue
            desc = font['/DescendantFonts'][0].get_object()['/FontDescriptor']
            if '/FontFile2' not in desc:continue
            data = desc['/FontFile2'].get_data()
            digest = hashlib.sha256(data).hexdigest()
            if digest in seen:continue
            seen.add(digest)
            base = str(font['/BaseFont'])
            if 'LexendDeca-SemiBold' in base:group='display'
            elif 'LexendDeca-Medium' in base:group='heading'
            elif 'NotoSans-SemiBold' in base:group='bold'
            elif 'NotoSans-Regular' in base:group='regular'
            else:continue
            name = f'uts-{group}-{len(entries)}'
            relative = f'fonts/{name}.ttf'
            (ROOT/'assets'/relative).write_bytes(repair_font(data, font, name))
            entries.append({'name':name,'file':relative,'group':group,
                            'ascent':float(desc['/Ascent']),'descent':float(desc['/Descent']),
                            'cap_height':float(desc['/CapHeight'])})
    manifest_path.write_text(json.dumps(entries+old, indent=2), encoding='utf-8')
    print(f'Extracted {len(entries)} repaired fonts and {len(icon_names)} icons.')


if __name__ == '__main__':main()
