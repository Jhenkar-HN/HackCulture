"""Measure the two numbers the judges will ask about.

python evaluate.py recon             planted errors caught, on the constructed sample month
python evaluate.py reading FOLDER    fields read correctly, on your own bill photos (needs GEMINI_API_KEY)

For 'reading', FOLDER holds the photos and an expected.json shaped like samples/invoices/expected.json,
typed in by hand from the paper bills.
"""
import csv
import json
import sys
import tempfile
import time
from decimal import Decimal
from pathlib import Path

from dotenv import load_dotenv

from app.db import database, transaction
from app.extraction import AMOUNTS, FIELDS, extract_invoice
from app.reconciliation import load_gstr2b, reconcile

HERE = Path(__file__).resolve().parent
OWNER = "910000000001"


def recon():
    sys.path.insert(0, str(HERE / "samples"))
    from make_samples import BOOKS, PLANTED

    with tempfile.TemporaryDirectory() as folder:
        engine = database(Path(folder) / "eval.db")
        with transaction(engine) as db:
            for name, item in BOOKS.items():
                columns = [k for k in FIELDS]
                db.execute(f"""INSERT INTO invoices(business_phone,image_hash,status,{','.join(columns)})
                           VALUES (?,?,'confirmed',{','.join('?' * len(columns))})""",
                           (OWNER, name, *(str(item[k]) for k in columns)))
            load_gstr2b(db, OWNER, (HERE / "samples" / "gstr2b_2026-10.json").read_bytes())
            found = {r["number"]: r["status"] for r in reconcile(db, OWNER, "2026-10")}
        engine.dispose()
    caught = sum(found.get(number) == status for number, status in PLANTED.items())
    false_alarms = [n for n, s in found.items() if s != "matched" and n not in PLANTED]
    print(f"Planted errors caught: {caught} of {len(PLANTED)} (constructed data)")
    print(f"False alarms: {len(false_alarms)}")
    return 0 if caught == len(PLANTED) and not false_alarms else 1


def same(field, want, got):
    if field in AMOUNTS:
        return got is not None and abs(Decimal(str(want)) - Decimal(str(got))) < Decimal("0.01")
    return str(want).strip().upper() == str(got or "").strip().upper()


def reading(folder):
    load_dotenv()
    folder = Path(folder)
    expected = json.loads((folder / "expected.json").read_text(encoding="utf-8"))
    fields = [f for f in FIELDS if f != "supplier_name"]
    right = total = 0
    with open(folder / "accuracy.csv", "w", newline="", encoding="utf-8") as handle:
        sheet = csv.writer(handle)
        sheet.writerow(["file", *fields, "correct"])
        for name, want in expected.items():
            for attempt in range(1, 4):
                try:
                    got = extract_invoice((folder / name).read_bytes())
                    break
                except RuntimeError as error:
                    if attempt == 3:
                        print(f"Stopped at {name}: {error}. No accuracy figure was produced.")
                        return 1
                    print(f"{name}: {error}. Trying again.")
                    time.sleep(10 * attempt)
            marks = [same(f, want[f], got.get(f)) for f in fields]
            right += sum(marks)
            total += len(marks)
            sheet.writerow([name, *("ok" if m else f"got {got.get(f)}" for f, m in zip(fields, marks)), sum(marks)])
    if not total:
        print("expected.json is empty.")
        return 1
    print(f"Fields read correctly: {right} of {total} ({100 * right / total:.1f}%) across {len(expected)} bills")
    print(f"Details: {folder / 'accuracy.csv'}")
    return 0


if __name__ == "__main__":
    if sys.argv[1:] == ["recon"]:
        sys.exit(recon())
    if len(sys.argv) == 3 and sys.argv[1] == "reading":
        sys.exit(reading(sys.argv[2]))
    sys.exit(__doc__)
