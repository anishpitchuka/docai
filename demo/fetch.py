"""Download the RBI circulars used as demo data. Run with: python demo/fetch.py

Each file's checksum is fixed, because the eval expects its answers on exact pages.
"""

import hashlib
import urllib.request
from pathlib import Path

RBI = "https://rbidocs.rbi.org.in/rdocs/notification/PDFs/"
FILES = {
    "failed-transactions-2019.pdf": (
        "CIRCULAR677EC931A7A65E4D99AA957D8E85BC0A2A.PDF",
        "666fe280ed11486cea4e36f905318e75322ed9343a6b188008d0936f800f88f6",
    ),
    "unauthorised-transactions-2017.pdf": (
        "NOTI15D620D2C4D2CA4A33AABC928CA6204B19.PDF",
        "a669bd4f2271963ff7703eed6ac8725ac58e4b5f95ce8f09bfa6a826c09a33e1",
    ),
    "card-directions-2022.pdf": (
        "92MDCREDITDEBITCARDC423AFFB5E7945149C95CDD2F71E9158.PDF",
        "a409ce642141f869a9876f6d8a96f9003f2fa331c6a66ab086abc14336ec19e7",
    ),
    "card-amendment-2024.pdf": (
        "CIRCULARAMENDMENTTOMDA5CCCE00D45C4B6E8990BCEEE5810A87.PDF",
        "8fe52ba6bf1ddee5e0f720703132b8d33944ce8f36193705a408c0b202c46e46",
    ),
    "digital-lending-2022.pdf": (
        "GUIDELINESDIGITALLENDINGD5C35A71D8124A0E92AEB940A7D25BB3.PDF",
        "2bb30a786e1b9898d80cdf1953a7543fd56fce2b5ef30550a4f4bb231f45af38",
    ),
    "digital-lending-2025.pdf": (
        "36NT8C402BE7C2A349E0BFFF3C526668CD7A.PDF",
        "2dd838cf9bcb58f27bec0c0f5485cf1c764ad238454dea8c9041516375d2321b",
    ),
}


def main() -> None:
    folder = Path(__file__).parent / "pdfs"
    folder.mkdir(exist_ok=True)
    for name, (source, checksum) in FILES.items():
        path = folder / name
        if not path.exists():
            with urllib.request.urlopen(RBI + source, timeout=60) as response:
                path.write_bytes(response.read())
        actual = hashlib.sha256(path.read_bytes()).hexdigest()
        if actual != checksum:
            path.unlink()
            raise SystemExit(f"{name} is not the file the eval was written for ({actual})")
        print("ok", name)


if __name__ == "__main__":
    main()
