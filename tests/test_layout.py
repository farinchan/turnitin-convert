import io
import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path
import sys

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import main
from pypdf import PdfReader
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
    def test_lossless_compression_reduces_size_and_preserves_page_contents(self):
        with tempfile.TemporaryDirectory() as folder:
            source = Path(folder) / 'source.pdf'
            baseline = Path(folder) / 'uncompressed.pdf'
            legacy_fixture(source)
            write_verified = main.write_verified_pdf

            def capture_baseline(writer, *args, **kwargs):
                writer.write(baseline)
                return write_verified(writer, *args, **kwargs)

            with patch.object(main, 'write_verified_pdf', side_effect=capture_baseline):
                output = main.convert(source)
            self.assertLess(output.stat().st_size, baseline.stat().st_size * 0.75)
            before, after = PdfReader(baseline), PdfReader(output)
            self.assertEqual(len(before.pages), len(after.pages))
            for original, compressed in zip(before.pages, after.pages):
                self.assertEqual(original.extract_text(), compressed.extract_text())
                self.assertEqual(original.get_contents().get_data(), compressed.get_contents().get_data())
                self.assertEqual(original.mediabox, compressed.mediabox)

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
