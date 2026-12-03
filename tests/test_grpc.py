from io import BytesIO
from importlib.util import find_spec
import unittest
from unittest.mock import patch

from pypdf import PdfReader

from test_web import ai_pdf_fixture, pdf_fixture


if any(find_spec(name) is None for name in ('grpc', 'pdf_converter_pb2', 'pdf_converter_pb2_grpc')):
    raise unittest.SkipTest('Install requirements-grpc.txt and generate the protobuf bindings.')

import grpc

from grpc_server import start_server
from pdf_converter_pb2 import ConvertSimilarityRequest, PdfFile
from pdf_converter_pb2_grpc import PdfConverterStub


class GrpcTests(unittest.TestCase):
    def setUp(self):
        server, port = start_server('127.0.0.1:0')
        self.addCleanup(lambda: server.stop(0).wait())
        channel = grpc.insecure_channel(f'127.0.0.1:{port}')
        self.addCleanup(channel.close)
        self.client = PdfConverterStub(channel)

    def test_similarity_uses_shared_converter_and_cover_fields(self):
        result = self.client.ConvertSimilarity(ConvertSimilarityRequest(
            filename='laporan baru.pdf', pdf=pdf_fixture(), author='Penulis gRPC',
            description='- Keterangan gRPC', issue='Issue 9', journal='Jurnal gRPC',
        ), timeout=20)
        self.assertEqual(result.filename, 'laporan baru_turnitin.pdf')
        reader = PdfReader(BytesIO(result.pdf))
        self.assertEqual(len(reader.pages), 3)
        cover = reader.pages[0].extract_text()
        for field in ('Penulis gRPC', '- Keterangan gRPC', 'Issue 9', 'Jurnal gRPC'):
            self.assertIn(field, cover)
        self.assertIn('Original manuscript', reader.pages[-1].extract_text())

    def test_ai_logo_replacement_preserves_text(self):
        result = self.client.ReplaceAiLogo(PdfFile(filename='cek ai.pdf', pdf=ai_pdf_fixture()), timeout=20)
        self.assertEqual(result.filename, 'cek ai_ithenticate.pdf')
        page = PdfReader(BytesIO(result.pdf)).pages[0]
        self.assertIn('55% detected as AI', page.extract_text())
        self.assertTrue(all(ref.get_object()['/Subtype'] == '/Form'
                            for ref in page['/Resources']['/XObject'].values()))

    def test_reports_invalid_pdf_and_size_limit(self):
        request = PdfFile(filename='input.pdf', pdf=b'not a PDF')
        with self.assertRaises(grpc.RpcError) as exc:
            self.client.ReplaceAiLogo(request, timeout=5)
        self.assertEqual(exc.exception.code(), grpc.StatusCode.INVALID_ARGUMENT)

        with patch('conversion.MAX_UPLOAD_BYTES', 32):
            with self.assertRaises(grpc.RpcError) as exc:
                self.client.ConvertSimilarity(ConvertSimilarityRequest(filename='large.pdf', pdf=pdf_fixture()),
                                              timeout=5)
        self.assertEqual(exc.exception.code(), grpc.StatusCode.RESOURCE_EXHAUSTED)
