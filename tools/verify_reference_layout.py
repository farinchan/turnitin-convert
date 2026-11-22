"""Build a local QA input from the supplied reference's actual data and pages.

The fixture is temporary and is never used as production default data.
"""
import io
import json
import re
import sys
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
import main
from pypdf import PdfReader,PdfWriter
from pypdf.generic import ContentStream,NameObject
from reportlab.pdfgen import canvas


def build_fixture():
    reference=PdfReader(ROOT/'Jawaban UTS SRI ASTUTI EKA PUTRI 25151013.pdf')
    lines=reference.pages[0].extract_text().splitlines()
    def value(key):return lines[lines.index(key)+1]
    sources=[]
    for page in reference.pages[2:4]:
        items=[line.strip() for line in page.extract_text().splitlines() if line.strip()]
        i=0
        while i<len(items):
            if items[i]==str(len(sources)+1):
                sources.append((int(items[i]),items[i+2].replace('\ufffd','\u2026'),items[i+3],items[i+1]));i+=4
            else:i+=1
    overview=reference.pages[1].extract_text()
    cover='\n'.join(lines)
    report={'title':lines[3],'author':lines[4],'description':lines[0],'journal':lines[1],'issue':lines[2],
            'report_id':value('Submission ID'),'submitted':value('Submission Date'),
            'reported':value('Download Date'),'file_size':value('File Size'),
            'pages':re.search(r'([\d,]+ Pages)',cover).group(),
            'words':re.search(r'([\d,]+ Words)',cover).group().replace(',',''),
            'characters':re.search(r'([\d,]+ Characters)',cover).group().replace(',',''),
            'overall':re.search(r'(\d+%)\s+Overall Similarity',overview).group(1),
            'databases':dict(zip(['Internet database','Publications database','Submitted Works database'],
                                re.findall(r'(\d+%)\s*(?:Internet sources|Publications|Submitted works)',overview))),
            'sources':sources}
    (ROOT/'tmp/pdfs').mkdir(parents=True,exist_ok=True)
    writer=PdfWriter()
    buffer=io.BytesIO();c=canvas.Canvas(buffer,pagesize=(612,792))
    lines=[f"Similarity Report ID: {report['report_id']}"]
    for key,value in [('PAPER NAME',report['title']),('WORD COUNT',report['words']),
                      ('CHARACTER COUNT',report['characters']),('PAGE COUNT',report['pages']),
                      ('FILE SIZE',report['file_size']),('SUBMISSION DATE',report['submitted']),
                      ('REPORT DATE',report['reported'])]:lines.extend([key,value])
    lines += [report['overall']+' Overall Similarity']
    lines += [score+' '+key for key,score in report['databases'].items()]
    lines += ['Excluded from Similarity Report','Bibliographic material','Quoted material','Cited material','Summary']
    for i,line in enumerate(lines):c.drawString(36,770-i*22,line)
    c.showPage();c.save();buffer.seek(0);writer.add_page(PdfReader(buffer).pages[0])
    source=PdfWriter(clone_from=reference)
    for original in source.pages[4:]:
        stream=ContentStream(original.get_contents(),source)
        ops=stream.operations;groups=[];depth=0;start=0
        for i,(_,op) in enumerate(ops):
            if op==b'q':
                if depth==0:start=i
                depth+=1
            elif op==b'Q':
                depth-=1
                if depth==0:groups.append((start,i+1))
        fonts=original['/Resources']['/Font']
        headers={name for name,ref in fonts.items() if 'NotoSans-Regular-9001' in str(ref.get_object().get('/BaseFont',''))}
        objects=original['/Resources'].get('/XObject')
        objects=objects.get_object() if objects else {}
        logos={name for name,ref in objects.items() if ref.get_object().get('/Width')==1392 and ref.get_object().get('/Height')==417}
        removed=set()
        for begin,end in groups:
            segment=ops[begin:end]
            if any((op==b'Tf' and args[0] in headers) or (op==b'Do' and args[0] in logos) for args,op in segment):
                removed.update(range(begin,end))
        stream.operations=[op for i,op in enumerate(ops) if i not in removed]
        original[NameObject('/Contents')]=stream
        for name in logos:del objects[name]
        writer.add_page(original)
    buffer=io.BytesIO();c=canvas.Canvas(buffer,pagesize=(612,792))
    for offset in range(0,len(report['sources']),12):
        c.drawString(36,770,'TOP SOURCES');y=750
        for number,title,score,kind in report['sources'][offset:offset+12]:
            for line in [str(number),title,score,kind]:c.drawString(36,y,line);y-=12
        c.drawString(36,20,'Sources overview');c.showPage()
    c.save();buffer.seek(0)
    for page in PdfReader(buffer).pages:writer.add_page(page)
    path=ROOT/'tmp/pdfs/reference-qa-input.pdf';writer.write(path)
    return path,report


if __name__=='__main__':
    path,report=build_fixture()
    main.convert(path,ROOT/'output/pdf/preview-layout-turnitin.pdf',author=report['author'],
                 description=report['description'],issue=report['issue'],journal=report['journal'],force=True)
