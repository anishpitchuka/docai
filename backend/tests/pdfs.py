"""Builds the test PDFs. The scanned one is a picture of the normal one, so we know exactly
what OCR should read."""

import subprocess
from io import BytesIO

from fpdf import FPDF

PAGES = [
    "Leave policy. Every employee receives twenty four days of paid leave each year. "
    "Unused leave expires in March.",
    "Travel policy. Bookings above five hundred dollars need approval from a manager. "
    "Receipts are due within thirty days.",
]


def normal(pages=PAGES, password=None) -> bytes:
    pdf = FPDF()
    pdf.set_font("Helvetica", size=14)
    for text in pages:
        pdf.add_page()
        pdf.multi_cell(0, 8, text)
    if password is not None:
        pdf.set_encryption(owner_password="owner-only", user_password=password)
    return bytes(pdf.output())


def scanned(pages=PAGES, native_first_page=None) -> bytes:
    """Pages that are only images. Optionally put one page of real text in front."""
    pdf = FPDF()
    if native_first_page:
        pdf.add_page()
        pdf.set_font("Helvetica", size=14)
        pdf.multi_cell(0, 8, native_first_page)
    for text in pages:
        image = subprocess.run(
            ["pdftoppm", "-r", "200", "-gray", "-png", "-singlefile", "-"],
            input=normal([text]),
            capture_output=True,
            check=True,
        ).stdout
        pdf.add_page()
        pdf.image(BytesIO(image), x=0, y=0, w=pdf.w)
    return bytes(pdf.output())


def broken() -> bytes:
    """A real PDF cut off halfway, like an interrupted download."""
    whole = normal()
    return whole[: len(whole) // 2]
