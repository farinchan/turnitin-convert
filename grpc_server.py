"""Serve the PDF converters over gRPC."""

import argparse
import logging
import signal
from concurrent.futures import ThreadPoolExecutor

import grpc

import pdf_converter_pb2
import pdf_converter_pb2_grpc
from conversion import (CONVERSION_TIMEOUT, MAX_CONCURRENT_CONVERSIONS, MAX_UPLOAD_BYTES,
                        ConversionError, convert_upload, replace_logo_upload, validate_upload)

MAX_RESPONSE_BYTES = 100 * 1024 * 1024
MESSAGE_OVERHEAD = 64 * 1024
ERROR_CODES = {
    400: grpc.StatusCode.INVALID_ARGUMENT,
    413: grpc.StatusCode.RESOURCE_EXHAUSTED,
    422: grpc.StatusCode.INVALID_ARGUMENT,
    504: grpc.StatusCode.DEADLINE_EXCEEDED,
}


class PdfConverter(pdf_converter_pb2_grpc.PdfConverterServicer):
    def ConvertSimilarity(self, request, context):
        return self.convert(context, convert_upload, request.filename, request.pdf,
                            request.author, request.description, request.issue, request.journal)

    def ReplaceAiLogo(self, request, context):
        return self.convert(context, replace_logo_upload, request.filename, request.pdf)

    def convert(self, context, converter, filename, pdf, *fields):
        try:
            upload = validate_upload(filename, pdf, *fields)
            remaining = context.time_remaining()
            timeout = min(CONVERSION_TIMEOUT, remaining) if remaining is not None else CONVERSION_TIMEOUT
            if timeout <= 0:
                raise ConversionError('Proses melewati batas waktu konversi.', 504)
            args = upload if fields else upload[:2]
            result, name = converter(*args, timeout=timeout)
            if len(result) > MAX_RESPONSE_BYTES:
                raise ConversionError('Ukuran PDF hasil maksimal 100 MB.', 413)
            return pdf_converter_pb2.PdfFile(filename=name, pdf=result)
        except ConversionError as exc:
            context.abort(ERROR_CODES[exc.status], str(exc))
        except Exception:
            logging.exception('gRPC conversion failed')
            context.abort(grpc.StatusCode.INTERNAL, 'Terjadi kesalahan pada server.')


def start_server(address):
    server = grpc.server(
        ThreadPoolExecutor(max_workers=MAX_CONCURRENT_CONVERSIONS),
        maximum_concurrent_rpcs=MAX_CONCURRENT_CONVERSIONS,
        options=(('grpc.max_receive_message_length', MAX_UPLOAD_BYTES + MESSAGE_OVERHEAD),
                 ('grpc.max_send_message_length', MAX_RESPONSE_BYTES + MESSAGE_OVERHEAD),
                 ('grpc.so_reuseport', 0)),
    )
    pdf_converter_pb2_grpc.add_PdfConverterServicer_to_server(PdfConverter(), server)
    port = server.add_insecure_port(address)
    server.start()
    return server, port


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--host', default='127.0.0.1')
    parser.add_argument('--port', type=int, default=50051)
    args = parser.parse_args()
    host = f'[{args.host}]' if ':' in args.host and not args.host.startswith('[') else args.host
    try:
        server, port = start_server(f'{host}:{args.port}')
    except (ValueError, RuntimeError) as exc:
        parser.exit(1, f'Gagal menjalankan server gRPC: {exc}\n')
    signal.signal(signal.SIGTERM, lambda *_: server.stop(5))
    print(f'PDF Converter gRPC: {host}:{port}', flush=True)
    try:
        server.wait_for_termination()
    except KeyboardInterrupt:
        server.stop(5).wait()


if __name__ == '__main__':
    main()
