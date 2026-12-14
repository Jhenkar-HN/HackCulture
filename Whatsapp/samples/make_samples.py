"""Build constructed sample bills and GSTR-2B files with planted errors. None of this is real shop data.

Run from the Whatsapp folder:  python samples/make_samples.py
"""
import json
import sys
from pathlib import Path


HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from app.extraction import check_digit  # noqa: E402


def gstin(first14):
    return first14 + check_digit(first14)


BUYER = gstin("29AAAPS0001A1Z")
SUPPLIERS = {
    "lakshmi": ("Sri Lakshmi Traders (sample)", gstin("29AAAFL1111K1Z")),
    "ganesh": ("Ganesh Hardware (sample)", gstin("29AAAFG2222L1Z")),
    "maruthi": ("Maruthi Agencies (sample)", gstin("29AAAFM3333M1Z")),
    "nandi": ("Nandi Distributors (sample)", gstin("29AAAFN4444N1Z")),
    "kaveri": ("Kaveri Packaging (sample)", gstin("29AAAFK5555P1Z")),
    "hampi": ("Hampi Electricals (sample)", gstin("29AAAFH6666Q1Z")),
    "tunga": ("Tunga Paints (sample)", gstin("29AAAFT7777R1Z")),
}


def bill(supplier, number, day, taxable, rate=18):
    half = round(taxable * rate / 200, 2)
    name, number_gst = SUPPLIERS[supplier]
    return {"supplier_gstin": number_gst, "supplier_name": name, "invoice_no": number,
            "invoice_date": f"2026-10-{day:02d}", "taxable_value": taxable, "cgst": half, "sgst": half,
            "igst": 0, "total": round(taxable + 2 * half, 2)}


BOOKS = {
    "01_lakshmi": bill("lakshmi", "INV-101", 3, 10000),
    "02_ganesh": bill("ganesh", "INV-7", 6, 15000),
    "03_maruthi": bill("maruthi", "KA/0045", 9, 8000),
    "04_nandi": bill("nandi", "B-2231", 12, 20000),
    "05_lakshmi": bill("lakshmi", "512", 15, 4000),
    "06_kaveri": bill("kaveri", "INV-88", 19, 2500),
    "07_lakshmi_again": bill("lakshmi", "512", 15, 4000),
}


def entry(item, **change):
    item = {**item, **change}
    day = item["invoice_date"]
    return item["supplier_gstin"], {
        "inum": item["invoice_no"], "typ": "R", "dt": f"{day[8:]}-{day[5:7]}-{day[:4]}", "val": item["total"],
        "txval": item["taxable_value"], "cgst": item["cgst"], "sgst": item["sgst"], "igst": item["igst"]}


def statement(period, entries):
    grouped = {}
    for supplier_gstin, invoice in entries:
        grouped.setdefault(supplier_gstin, []).append(invoice)
    return {"data": {"gstin": BUYER, "rtnprd": period, "docdata": {
        "b2b": [{"ctin": key, "inv": value} for key, value in grouped.items()]}}}


OCTOBER = [
    entry(BOOKS["01_lakshmi"]),                                   # matched
    entry(BOOKS["04_nandi"], cgst=1620, sgst=1620, total=23240),  # planted: value mismatch
    entry(BOOKS["05_lakshmi"]),                                   # planted: entered twice in books
    entry(BOOKS["06_kaveri"]),                                    # matched
    entry(bill("hampi", "HE-309", 21, 6000)),                     # planted: not in books
    entry(bill("tunga", "TP/77", 24, 3500)),                      # planted: not in books
]                                                                 # planted: 02 and 03 missing
NOVEMBER = [entry(BOOKS["02_ganesh"])]                            # Ganesh files late

PLANTED = {"INV-7": "missing_in_2b", "KA/0045": "missing_in_2b", "B-2231": "value_mismatch",
           "512": "duplicate", "HE-309": "not_in_books", "TP/77": "not_in_books"}


def font(size, bold=False):
    from PIL import ImageFont  # only needed to redraw the bills: pip install pillow

    for name in (("arialbd.ttf" if bold else "arial.ttf"), "DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    return ImageFont.load_default(size)


def draw(item, path, shade="white"):
    from PIL import Image, ImageDraw

    image = Image.new("RGB", (800, 620), shade)
    pen = ImageDraw.Draw(image)
    pen.text((40, 30), "TAX INVOICE", font=font(34, True), fill="black")
    pen.text((470, 38), "SAMPLE - NOT A REAL BILL", font=font(20, True), fill="red")
    pen.text((40, 95), item["supplier_name"], font=font(28, True), fill="black")
    pen.text((40, 135), f"GSTIN: {item['supplier_gstin']}", font=font(22), fill="black")
    year, month, day = item["invoice_date"].split("-")
    pen.text((40, 190), f"Invoice No: {item['invoice_no']}", font=font(24), fill="black")
    pen.text((470, 190), f"Date: {day}/{month}/{year}", font=font(24), fill="black")
    pen.text((40, 235), f"Billed to: Sample Kirana Store, GSTIN {BUYER}", font=font(18), fill="black")
    pen.line((40, 280, 760, 280), fill="black", width=2)
    rows = [("Taxable value", item["taxable_value"]), ("CGST 9%", item["cgst"]), ("SGST 9%", item["sgst"]),
            ("IGST", item["igst"]), ("TOTAL", item["total"])]
    for index, (label, amount) in enumerate(rows):
        top, bold = 300 + index * 52, label == "TOTAL"
        pen.text((40, top), label, font=font(26, bold), fill="black")
        pen.text((560, top), f"{amount:,.2f}", font=font(26, bold), fill="black")
    image.save(path)


def main():
    folder = HERE / "invoices"
    folder.mkdir(exist_ok=True)
    expected = {}
    for name, item in BOOKS.items():
        # The repeat of bill 512 is a second photo of the same bill, so its bytes differ.
        draw(item, folder / f"{name}.png", "#f4f0e4" if name.endswith("again") else "white")
        expected[f"{name}.png"] = item
    (folder / "expected.json").write_text(json.dumps(expected, indent=1), encoding="utf-8")
    for period, rows in (("102026", OCTOBER), ("112026", NOVEMBER)):
        (HERE / f"gstr2b_{period[2:]}-{period[:2]}.json").write_text(
            json.dumps(statement(period, rows), indent=1), encoding="utf-8")


if __name__ == "__main__":
    main()
