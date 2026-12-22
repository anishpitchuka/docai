"""Turn PDF pages into text: the PDF's own text first, OCR only for pages with none."""

import logging
import re
import signal
import subprocess
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pdfplumber
from pypdf import PdfReader

from app.config import settings

log = logging.getLogger(__name__)

# Must stay well below the 5 minutes after which claim_document() presumes a worker dead.
PAGE_SECONDS = 120

# No ordinary English word is this long, so it is a line whose spaces were lost. A long name
# in code can match too, which only means that page is read the slower way.
MISSING_SPACES = re.compile(r"[A-Za-z]{24,}")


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
                return (respace(text, path, number) if MISSING_SPACES.search(text) else text), False
            return clean(ocr(path, number)), True
        except Exception as error:
            # Fail the document. Skipping the page would leave a gap nobody knows about.
            log.warning("cannot read page %s of %s: %r", number, path.name, error)
            raise ExtractionError(f"Page {number} could not be read") from error


def respace(text: str, path: Path, number: int) -> str:
    """Read the page again with pdfplumber, which finds spaces by measuring the gaps between
    letters. Not used on every page: it is slower, and reads straight across table columns."""
    try:
        with pdfplumber.open(path, pages=[number]) as pdf:
            # A gap wider than 15% of the letter size is a space. The default is a fixed
            # width, which joined nearly every word in our test manual.
            return clean(pdf.pages[0].extract_text(x_tolerance_ratio=0.15)) or text
    except Exception as error:
        # Text with some spaces missing is still better than failing the document.
        log.warning("cannot respace page %s of %s: %r", number, path.name, error)
        return text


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


def draw_page(path: Path, number: int) -> bytes:
    """The page as a PNG, for showing where a quote came from. A picture works on phones too,
    which cannot open a PDF at a given page inside a web page."""
    page = str(number)
    try:
        return subprocess.run(
            ["pdftoppm", "-f", page, "-l", page, "-scale-to", "1700", "-png", str(path)],
            capture_output=True,
            check=True,
            timeout=30,
        ).stdout
    except (subprocess.CalledProcessError, subprocess.TimeoutExpired) as error:
        log.warning("cannot draw page %s of %s: %r", number, path.name, error)
        raise ExtractionError(f"Page {number} could not be drawn") from error


def clean(text: str) -> str:
    """Drop what Postgres cannot store: NUL characters and broken unicode."""
    return text.replace("\x00", "").encode("utf-8", "ignore").decode().strip()
