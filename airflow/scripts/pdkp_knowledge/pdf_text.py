"""Private PDF parser entry point. PDF bytes arrive on a seekable stdin."""

import json
import logging
import resource
import sys

PARSER_VERSION = "6.21.4"
MAX_TEXT_BYTES = 4 * 1024 * 1024
MAX_RESULT_BYTES = 8 * 1024 * 1024


def main(max_pages: int, memory_mib: int, seconds: int) -> None:
    for kind, limit in (
        (resource.RLIMIT_CORE, 0), (resource.RLIMIT_FSIZE, MAX_RESULT_BYTES),
        (resource.RLIMIT_AS, memory_mib * 1024 * 1024), (resource.RLIMIT_CPU, seconds),
    ):
        resource.setrlimit(kind, (limit, limit))
    logging.disable(logging.CRITICAL)
    from pypdf import PdfReader, __version__

    if __version__ != PARSER_VERSION:
        raise ValueError("PDF parser revision is unavailable")
    reader = PdfReader(sys.stdin.buffer, strict=True)
    if reader.is_encrypted or not 1 <= len(reader.pages) <= max_pages:
        raise ValueError("PDF is encrypted or outside the page limit")
    pages = []
    size = 0
    for page in reader.pages:
        page_text = page.extract_text() or ""
        size += len(page_text.encode())
        if size > MAX_TEXT_BYTES:
            raise ValueError("PDF text limit exceeded")
        pages.append(page_text)
    json.dump(pages, sys.stdout, ensure_ascii=False)


if __name__ == "__main__":
    try:
        main(*map(int, sys.argv[1:]))
    except Exception:
        sys.exit(1)
