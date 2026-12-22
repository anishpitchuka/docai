"""Turn PDF pages into text: the PDF's own text first, OCR only for pages with none."""

import logging
import signal
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from pypdf import PdfReader

from app.config import settings

log = logging.getLogger(__name__)

# Must stay well below the 5 minutes after which claim_document() presumes a worker dead.
PAGE_SECONDS = 120


class ExtractionError(Exception):
    """The file cannot be processed. The message is shown to the user."""


class _TimeUp(BaseException):
    """Not an Exception, so that a library's `except Exception` cannot swallow it."""


@contextmanager
def time_limit(seconds: int, message: str) -> Iterator[None]:
    """Stop a hostile or odd PDF from blocking the queue. Uses SIGALRM, so Linux only."""

    def stop(*_):
        raise _TimeUp

    signal.signal(signal.SIGALRM, stop)
    signal.alarm(seconds)
    try:
        yield
    except _TimeUp:
        raise ExtractionError(message) from None
    finally:
        signal.alarm(0)


def open_pdf(path: Path) -> PdfReader:
    """Open the file and check that it is readable and not too long."""
    with time_limit(PAGE_SECONDS, "This file took too long to open"):
        try:
            reader = PdfReader(path)
            # A PDF locked only against editing opens with an empty password.
            locked = reader.is_encrypted and not reader.decrypt("")
            page_count = 0 if locked else len(reader.pages)
        except Exception as error:  # pypdf raises many types on damaged files
            log.info("cannot open %s: %r", path.name, error)
            raise ExtractionError("This file is damaged or is not a valid PDF") from error
    if locked:
        raise ExtractionError("This PDF is password-protected")
    if page_count == 0:
        raise ExtractionError("This PDF has no pages")
    if page_count > settings.max_pages:
        raise ExtractionError(f"This PDF has more than {settings.max_pages} pages")
    return reader


def read_page(reader: PdfReader, path: Path, number: int) -> tuple[str, bool]:
    """Return (text, whether OCR was used) for a page. Pages are numbered from 1."""
    with time_limit(PAGE_SECONDS, f"Page {number} took too long to read"):
        try:
            text = clean(reader.pages[number - 1].extract_text())
            if text:
                return text, False
            return clean(ocr(path, number)), True
        except Exception as error:
            # Fail the document. Skipping the page would leave a gap nobody knows about.
            log.warning("cannot read page %s of %s: %r", number, path.name, error)
            raise ExtractionError(f"Page {number} could not be read") from error


def ocr(path: Path, number: int) -> str:
    """Draw the page as an image with poppler, then read it with Tesseract."""
    page = str(number)
    # A longest side of 3500 pixels is 300 dpi on A4. Fixing pixels rather than dpi means a
    # poster-sized page cannot use up the memory.
    image = subprocess.run(
        ["pdftoppm", "-f", page, "-l", page, "-scale-to", "3500", "-gray", "-png", str(path)],
        capture_output=True,
        check=True,
    ).stdout
    text = subprocess.run(
        ["tesseract", "stdin", "stdout", "-l", "eng"], input=image, capture_output=True, check=True
    ).stdout
    return text.decode("utf-8", "ignore")


def clean(text: str) -> str:
    """Drop what Postgres cannot store: NUL characters and broken unicode."""
    return text.replace("\x00", "").encode("utf-8", "ignore").decode().strip()
