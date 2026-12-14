"""Rohith's hooks: load a GSTR-2B JSON file, match it with the confirmed bills, and time the reminders."""
import json
import re
import sys
from collections import Counter
from datetime import date, datetime, timedelta
from decimal import Decimal

from .team import match_key

TAXES = ("cgst", "sgst", "igst")


def _money(value):
    return Decimal(str(value or 0))


def _tax(row):
    return sum(_money(row[k]) for k in TAXES)


def parse_gstr2b(data):
    """Return (period 'YYYY-MM', entries) from the GSTR-2B JSON downloaded from the GST portal.

    Only B2B invoices are read. Amendments and credit/debit notes are not handled yet.
    """
    try:
        root = data.get("data", data)
        returned = str(root["rtnprd"])
        if not re.fullmatch(r"(0[1-9]|1[0-2])\d{4}", returned):
            raise ValueError("rtnprd must be MMYYYY")
        period = f"{returned[2:]}-{returned[:2]}"
        entries = []
        for supplier in root["docdata"].get("b2b", []):
            gstin = str(supplier["ctin"]).strip().upper()
            for invoice in supplier.get("inv", []):
                # Some files carry the amounts on the invoice, others on each rate line.
                lines = invoice.get("items") or []
                if not any("txval" in line for line in lines):
                    lines = [invoice]
                amounts = {k: str(sum(_money(line.get(k)) for line in lines)) for k in ("txval", *TAXES)}
                entries.append({"supplier_gstin": gstin, "invoice_no": str(invoice["inum"]).strip(),
                                "invoice_date": datetime.strptime(invoice["dt"], "%d-%m-%Y").date().isoformat(),
                                "taxable_value": amounts.pop("txval"), **amounts})
        return period, entries
    except (AttributeError, KeyError, TypeError, ArithmeticError) as error:
        raise ValueError(f"This is not a GSTR-2B file ({type(error).__name__})") from error


def load_gstr2b(db, owner, content):
    """Replace this owner's statement for the file's period. Returns (period, number of invoices)."""
    if isinstance(content, (bytes, str)):
        content = json.loads(content.decode("utf-8-sig") if isinstance(content, bytes) else content)
    period, entries = parse_gstr2b(content)
    # Another month's results may point at entries from this file (a late filing), so drop those too.
    db.execute("""DELETE FROM recon_results WHERE business_phone=? AND (period=? OR gstr2b_id IN
               (SELECT id FROM gstr2b_entries WHERE business_phone=? AND period=?))""", (owner, period, owner, period))
    db.execute("DELETE FROM gstr2b_entries WHERE business_phone=? AND period=?", (owner, period))
    db.executemany("""INSERT INTO gstr2b_entries(business_phone,period,supplier_gstin,invoice_no,invoice_date,
                   taxable_value,cgst,sgst,igst) VALUES (:owner,:period,:supplier_gstin,:invoice_no,:invoice_date,
                   :taxable_value,:cgst,:sgst,:igst)""",
                   [{**entry, "owner": owner, "period": period} for entry in entries])
    db.execute("INSERT OR IGNORE INTO statement_periods VALUES (?,?)", (owner, period))
    return period, len(entries)


def reconcile(db, owner, period):
    """Match one month and publish the results. Returns [] until that month's statement is loaded."""
    if not db.execute("SELECT 1 FROM statement_periods WHERE business_phone=? AND period=?",
                      (owner, period)).fetchone():
        return []
    books = [dict(r) for r in db.execute("""SELECT * FROM invoices WHERE business_phone=? AND status='confirmed'
                                         AND direction='purchase' ORDER BY id""", (owner,))]
    statements = [dict(r) for r in db.execute("SELECT * FROM gstr2b_entries WHERE business_phone=? ORDER BY period,id",
                                              (owner,))]
    for row in (*books, *statements):
        row["key"] = match_key(row["supplier_gstin"], row["invoice_no"], row["invoice_date"])
    copies = Counter(row["key"] for row in books)
    booked = {}
    for bill in books:
        booked.setdefault(bill["key"], []).append(bill)

    matches = []  # (bill or None, statement entry or None, status)

    def compare(bill, entry):
        if copies[bill["key"]] > 1:
            return "duplicate"
        return "matched" if abs(_tax(bill) - _tax(entry)) <= 1 else "value_mismatch"

    current = [e for e in statements if e["period"] == period]
    seen = set()
    for entry in current:
        bills = booked.get(entry["key"])
        if not bills:
            matches.append((None, entry, "not_in_books"))
            continue
        if entry["key"] not in seen:
            seen.add(entry["key"])
            matches.extend((bill, entry, compare(bill, entry)) for bill in bills)

    for bill in books:
        if bill["key"] in seen or bill["invoice_date"][:7] != period:
            continue
        chased = db.execute("SELECT 1 FROM followups WHERE business_phone=? AND invoice_id=?",
                            (owner, bill["id"])).fetchone()
        others = [e for e in statements if e["key"] == bill["key"]]
        earlier = [e for e in others if e["period"] < period]
        # A bill that was already being chased stays 'missing' here; its follow-up holds the latest state.
        found = earlier or ([] if chased else others)
        if found:
            matches.append((bill, found[0], compare(bill, found[0])))
        else:
            matches.append((bill, None, "duplicate" if copies[bill["key"]] > 1 else "missing_in_2b"))

    db.execute("DELETE FROM recon_results WHERE business_phone=? AND period=?", (owner, period))
    results = []
    for bill, entry, status in matches:
        row = bill or entry
        amount = _tax(row)
        db.execute("""INSERT INTO recon_results(business_phone,period,invoice_id,gstr2b_id,status,itc_amount)
                   VALUES (?,?,?,?,?,?)""",
                   (owner, period, bill and bill["id"], entry and entry["id"], status, str(amount)))
        results.append({"status": status, "itc_amount": str(amount), "match_key": row["key"],
                        "invoice_id": bill and bill["id"], "gstin": row["supplier_gstin"],
                        "number": row["invoice_no"], "book_tax": bill and str(_tax(bill)),
                        "statement_tax": entry and str(_tax(entry))})
    return results


def due_reminders(today, db=None):
    """GSTR-1 (11th) and GSTR-3B (20th) reminders for monthly filers, three days ahead and on the day.

    Only owners who sent 'remind on' are returned. Dates can be extended by government notification.
    """
    if db is None:
        return []
    owners = [r[0] for r in db.execute("SELECT business_phone FROM reminder_optins")]
    items = []
    for name, day in (("GSTR-1", 11), ("GSTR-3B", 20)):
        due = date(today.year, today.month, day)
        if today not in (due, due - timedelta(days=3)):
            continue
        filing_month = (today.replace(day=1) - timedelta(days=1)).strftime("%B")
        items += [{"business_phone": owner, "key": f"{name}:{due}:{(due - today).days}", "opted_in": True,
                   "body": f"{filing_month} {name} (due {due.day} {due:%b})"} for owner in owners]
    return items


if __name__ == "__main__":
    # python -m app.reconciliation <owner phone> <gstr2b.json>
    import os

    from .db import database, transaction

    owner, path = sys.argv[1], sys.argv[2]
    with open(path, "rb") as handle, transaction(database(os.getenv("DATABASE_PATH", "data/gst-saathi.sqlite3"))) as db:
        period, count = load_gstr2b(db, owner, handle.read())
    print(f"Loaded {count} invoices for {period}.")
