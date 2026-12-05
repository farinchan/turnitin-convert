import io
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import main
from pypdf import PdfReader, PdfWriter
from pypdf.generic import ArrayObject, ContentStream, DecodedStreamObject, DictionaryObject, NameObject, NumberObject
from reportlab.pdfgen import canvas


def legacy_fixture(path, count=28):
    c=canvas.Canvas(str(path),pagesize=(612,792))
    lines=['oid:12:345 Similarity Report ID:','PAPER NAME','Dynamic Report.docx',
           'WORD COUNT','1200 Words','CHARACTER COUNT','7000 Characters','PAGE COUNT','1 Pages',
           'FILE SIZE','10KB','SUBMISSION DATE','Nov 1, 2026 9:00 AM GMT+7',
           'REPORT DATE','Nov 1, 2026 9:01 AM GMT+7','8% Overall Similarity',
           '7% Internet database','3% Publications database','0% Submitted Works database']
    for i,line in enumerate(lines):c.drawString(36,760-i*20,line)
    c.showPage()
    c.setFont('Times-Roman',12);c.drawString(100,607,'Original manuscript words stay in their original positions.')
    for number,x,y in [(1,100,600),(2,250,598)]:
        c.saveState();c.setFillAlpha(.25);c.setFillColorRGB(.05,.47,.8)
        c.translate(x,y);c.rect(0,0,180,14,fill=1,stroke=0);c.restoreState()
        c.saveState();c.setFillColorRGB(.05,.47,.8);c.circle(x,y+14,7.2,fill=1,stroke=0);c.restoreState()
        c.saveState();c.setFillColorRGB(1,1,1)
        obj=c.beginText(x-2,y+11.6);obj.setFont('Helvetica',7.2);obj.textOut(str(number));c.drawText(obj);c.restoreState()
    c.showPage()
    for start in range(1,count+1,10):
        c.setFont('Helvetica',9);y=750
        c.drawString(36,770,'TOP SOURCES')
        for number in range(start,min(start+10,count+1)):
            for line in [str(number),f'source-{number}.example.org','<1%','Internet']:
                c.drawString(36,y,line);y-=13
        c.drawString(36,20,'Sources overview');c.showPage()
    c.save()


class LayoutTests(unittest.TestCase):
    def test_reformats_converter_export_with_adjacent_header_and_footer_text(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / 'legacy_Gz.pdf'
            legacy_fixture(source)
            export = main.convert(source)
            self.assertEqual(export.name, 'legacy_turnitin.pdf')
            result = PdfReader(main.convert(export))
            overview = result.pages[1].extract_text()
            body = result.pages[-1]
            self.assertEqual(len(result.pages), 6)
            self.assertRegex(overview, r'8%\s+Overall Similarity')
            self.assertIn('source-1.example.org', result.pages[2].extract_text())
            self.assertIn('source-28.example.org', result.pages[4].extract_text())
            self.assertIn('Original manuscript words', body.extract_text())
            self.assertEqual(body.extract_text().count('Page 6 of 6 - Integrity Submission'), 2)
            self.assertEqual(len(body['/Annots']), 2)
            for ref in body['/Annots']:
                self.assertEqual(ref.get_object()['/Dest'][0], result.pages[2].indirect_reference)

    def test_reformats_embedded_manuscript_and_rebuilds_marker_links(self):
        buffer = io.BytesIO()
        c = canvas.Canvas(buffer, pagesize=(612, 792))
        pages = [
            ['Page 1 of 4 - Cover Page', 'Document Details',
             'Submission ID', 'trn:oid:::12:987', 'Submission Date', 'Jan 1, 2026',
             'Report Date', 'Jan 2, 2026', 'File Name', 'Embedded_Gz.pdf', 'File Size', '10 KB',
             '1 Pages', '14 Words', '104 Characters'],
            ['Page 2 of 4 - Integrity Overview', '12% Overall Similarity',
             'Filtered from the Report', 'Bibliography', 'Top Sources', '12% Internet sources',
             '0% Publications', '0% Submitted works (Student Papers)'],
            ['Page 3 of 4 - Integrity Overview', 'Top Sources', '1 Internet', 'dynamic.example 12%',
             'Page 3 of 4 - Integrity Overview'],
            ['Page 4 of 4 - Integrity Submission', 'Old footer positioning'],
        ]
        for lines in pages:
            if lines is pages[0]:
                c.setFont('Helvetica', 15)
                c.drawString(36, 432, 'Author on original cover')
                c.setFont('Helvetica', 14)
                c.drawString(36, 405, 'Original display title_Gz')
                c.setFont('Helvetica', 8)
                c.drawString(52, 384, 'Original description')
                c.setFont('Helvetica', 12)
            for index, line in enumerate(lines):
                c.drawString(36, 760 - index * 20, line)
            c.showPage()
        c.save()
        fixture = PdfWriter(clone_from=PdfReader(buffer))
        manuscript = fixture.pages[-1]
        resources = manuscript['/Resources']
        form = DecodedStreamObject()
        form.update({NameObject('/Subtype'): NameObject('/Form'), NameObject('/Resources'): DictionaryObject({
            NameObject('/Font'): resources.raw_get('/Font'),
        }), NameObject('/BBox'): ArrayObject(map(NumberObject, (0, 0, 505, 718)))})
        cap = b'q 4 605 m 4 601 7 598 11 598 c 15 598 18 601 18 605 c ' \
              b'18 609 15 612 11 612 c 7 612 4 609 4 605 c f Q\n'
        form.set_data(
            b'q\nq Q\nq BT /F1 12 Tf 1 0 0 1 60 608 Tm (Original embedded manuscript.) Tj ET Q\n'
            b'q BT /F1 12 Tf 1 0 0 1 60 580 Tm (2) Tj ET Q\n'
            b'q .91372549 .11764706 .38823529 rg 60 605 160 15 re f Q\n'
            b'q .76078431 .094117647 .35686275 rg 11 598 4 14 re f Q\n'
            + cap + cap + b'q BT 1 1 1 rg /F1 8 Tf 1 0 0 1 11 601 Tm (1) Tj ET Q\n'
            b'0 0 1 rg 60 580 160 .8 re f*\nQ\n'
        )
        resources[NameObject('/XObject')] = DictionaryObject({NameObject('/Body'): fixture._add_object(form)})
        content = DecodedStreamObject()
        content.set_data(
            b'q 1 0 0 1 52 36 cm 1 0 0 1 0 0 cm 1 0 0 1 0 0 cm 1 0 0 1 0 0 cm /Body Do Q\n'
            + manuscript.get_contents().get_data()
        )
        manuscript.replace_contents(content)
        with tempfile.TemporaryDirectory() as folder:
            input_pdf = Path(folder) / 'embedded.pdf'
            fixture.write(input_pdf)
            result = PdfReader(main.convert(input_pdf))
            self.assertEqual(len(result.pages), 4)
            cover_text = result.pages[0].extract_text()
            for text in ('Original display title', 'Konsorsium Turnitin Relawan Jurnal Indonesia', 'Embedded.pdf'):
                self.assertIn(text, cover_text)
            self.assertNotIn('Author on original cover', cover_text)
            self.assertNotIn('Original description', cover_text)
            self.assertNotIn('_Gz', cover_text)
            self.assertIn('Bibliography', result.pages[1].extract_text())
            self.assertIn('dynamic.example', result.pages[2].extract_text())
            body = result.pages[3]
            self.assertIn('Original embedded manuscript.', body.extract_text())
            self.assertIn('2', body.extract_text().splitlines())
            self.assertNotIn('Old footer positioning', body.extract_text())
            self.assertEqual(len(body['/Annots']), 1)
            link = body['/Annots'][0].get_object()
            self.assertEqual(link['/Dest'][0], result.pages[2].indirect_reference)
            self.assertAlmostEqual(float(link['/Rect'][0]), 7.481183, places=4)
            embedded = body['/Resources']['/XObject']['/Body']
            self.assertEqual(ContentStream(embedded, result).operations[-4:], [
                ([0, 0, 1], b'rg'), ([60, 580, 160, .8], b're'), ([], b'f*'), ([], b'Q'),
            ])

            for name, data in (
                ('blank', b'q 0 g 0 G Q'),
                ('direct_text', b'q 0 g BT /F1 12 Tf 60 608 Td [(Direct manuscript text.)] TJ ET Q'),
            ):
                with self.subTest(manuscript=name):
                    form.set_data(data)
                    input_pdf = Path(folder) / f'{name}.pdf'
                    fixture.write(input_pdf)
                    body = PdfReader(main.convert(input_pdf)).pages[-1]
                    self.assertEqual(body['/Resources']['/XObject']['/Body'].get_data(), data)
                    self.assertNotIn('Old footer positioning', body.extract_text())
                    self.assertFalse(body.get('/Annots'))

    def test_cover_compacts_optional_rows(self):
        main.load_assets()
        report = {'title': 'Report Title', 'report_id': 'oid:1:2', 'submitted': 'Jan 1, 2026',
                  'reported': 'Jan 2, 2026', 'file_size': '1 KB', 'pages': '1 Pages',
                  'words': '10 Words', 'characters': '50 Characters', 'author': '  ', 'description': '  '}
        for issue, journal, expected in (
            ('', ' ', {'Report Title': 386}),
            ('Issue QA', '', {'Report Title': 370, 'Issue QA': 390}),
            (' ', 'Journal QA', {'Report Title': 370, 'Journal QA': 390}),
            ('Issue QA', 'Journal QA', {'Report Title': 354, 'Issue QA': 374, 'Journal QA': 390}),
        ):
            with self.subTest(issue=issue, journal=journal):
                report.update(issue=issue, journal=journal)
                page = main.make_page(1, 1, 'Cover Page', report, main.DEFAULT_LOGO,
                                      lambda canvas: main.cover(canvas, report))
                positions = {}

                def visit(text, _cm, tm, _font, _size):
                    if text.strip() and 300 <= main.HEIGHT - tm[5] <= 406:
                        positions[text.strip()] = main.HEIGHT - tm[5]

                page.extract_text(visitor_text=visit)
                self.assertEqual(positions, {**expected, main.DEFAULT_DESCRIPTION: 406})

    def test_lossless_compression_reduces_size_and_preserves_page_contents(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / 'source.pdf'
            baseline = Path(folder) / 'uncompressed.pdf'
            legacy_fixture(source)
            write_verified = main.write_verified_pdf

            def capture_baseline(writer, *args, **kwargs):
                for index, page in enumerate(writer.pages[:2]):
                    form = DecodedStreamObject()
                    form.set_data(f'q /GS0 gs {index} 0 1 1 re f Q'.encode('ascii'))
                    form.update({
                        NameObject('/Subtype'): NameObject('/Form'),
                        NameObject('/BBox'): ArrayObject(map(NumberObject, (0, 0, 2, 1))),
                        NameObject('/Resources'): DictionaryObject({
                            NameObject('/ExtGState'): DictionaryObject({
                                NameObject('/GS0'): DictionaryObject({NameObject('/ca'): NumberObject(1)}),
                            }),
                        }),
                    })
                    page['/Resources']['/XObject'][NameObject('/TestForm')] = writer._add_object(form)
                writer.write(baseline)
                return write_verified(writer, *args, **kwargs)

            with patch.object(main, 'write_verified_pdf', side_effect=capture_baseline):
                output = main.convert(source)
            self.assertLess(output.stat().st_size, baseline.stat().st_size * 0.75)
            before, after = PdfReader(baseline), PdfReader(output)
            self.assertEqual(len(before.pages), len(after.pages))
            states = [page['/Resources']['/XObject']['/TestForm']['/Resources'].raw_get('/ExtGState')
                      for page in after.pages[:2]]
            self.assertEqual(states[0].idnum, states[1].idnum)
            logo_ids = set()
            for original, compressed in zip(before.pages, after.pages):
                self.assertEqual(original.extract_text(), compressed.extract_text())
                self.assertEqual(original.get_contents().get_data(), compressed.get_contents().get_data())
                self.assertEqual(original.mediabox, compressed.mediabox)
                logo = next(ref for ref in compressed['/Resources']['/XObject'].values()
                            if ref.get_object().get('/Width') == 1392)
                logo_ids.add(logo.idnum)
            self.assertEqual(len(logo_ids), 1)

    def test_actual_conversion_paginates_sources_and_keeps_margin_links(self):
        with tempfile.TemporaryDirectory() as folder:
            source=Path(folder)/'source.pdf';legacy_fixture(source)
            output=main.convert(source,issue='Issue QA',journal='Journal QA',description='Institution QA')
            pdf=PdfReader(output)
            self.assertEqual(len(pdf.pages),6) # 2 front + 3 source + 1 manuscript
            for page,first,last in [(2,1,11),(3,12,25),(4,26,28)]:
                text=pdf.pages[page].extract_text()
                self.assertIn(f'source-{first}.example.org',text)
                self.assertIn(f'source-{last}.example.org',text)
            links=[ref.get_object() for ref in pdf.pages[-1].get('/Annots',[])]
            self.assertEqual(len(links),2)
            self.assertAlmostEqual(float(links[0]['/Rect'][0]),7.481183,places=4)
            self.assertGreater(float(links[1]['/Rect'][0]),25)
            self.assertAlmostEqual(float(links[0]['/Rect'][3])-float(links[0]['/Rect'][1]),15.507692,places=4)
            self.assertTrue(all(link['/Dest'][0].get_object()==pdf.pages[2] for link in links))
            self.assertIn('Original manuscript words',pdf.pages[-1].extract_text())
            cover=''.join(pdf.pages[0].extract_text().split())
            for text in ['IssueQA','JournalQA','InstitutionQA','DownloadDate','DynamicReport.docx']:
                self.assertIn(text,cover)
            self.assertNotIn('SimilarityReport',cover)
            self.assertEqual(pdf.metadata.get('/Title'),'')
            self.assertEqual(pdf.metadata.get('/Subject'),'')

    def test_filter_block_is_removed_or_follows_the_real_last_row(self):
        main.load_assets()
        report={'overall':'8%','report_id':'oid:1:2','small_matches':None,
                'databases':{'Internet database':'7%','Publications database':'3%','Submitted Works database':'0%'}}
        tops=[]
        for filters in [[],['Bibliography'],['Bibliography','Quoted Text','Cited Text']]:
            report['exclusions']=filters
            page=main.make_page(2,3,'Integrity Overview',report,Path(main.__file__).with_name('logo-turnitin.svg'),lambda c:main.overview(c,report))
            self.assertEqual('Filtered from the Report' in page.extract_text(),bool(filters))
            filter_icons = {key for key, ref in page['/Resources']['/XObject'].items()
                            if (ref.get_object().get('/Width'), ref.get_object().get('/Height')) == (16, 24)}
            operations = page.get_contents().operations
            placements = [operations[index - 1][0] for index, (args, op) in enumerate(operations)
                          if op == b'Do' and args[0] in filter_icons]
            self.assertEqual(placements, [[2, 0, 0, 3, 39, 663.5 - 14 * index]
                                          for index in range(len(filters))])
            coords=[]
            def visit(text,cm,tm,font,size):
                if text.strip()=='Top Sources':coords.append(main.HEIGHT-tm[5])
            page.extract_text(visitor_text=visit)
            tops.append(coords[0])
        self.assertEqual(tops,[111.5,172.5,200.5])

    def test_source_link_boundaries_follow_reference_row_capacity(self):
        self.assertEqual(main.source_position(11),(2,678))
        self.assertEqual(main.source_position(12),(3,75))
        self.assertEqual(main.source_position(25),(3,699))
        self.assertEqual(main.source_position(26),(4,75))


if __name__=='__main__':unittest.main()
