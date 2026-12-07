"""Default bridge for a teammate who publishes results to the shared database."""
import re
from datetime import date


def match_key(gstin, number, iso_date):
    day = date.fromisoformat(iso_date)
    number = re.sub(r"[\s/-]+", "", number.upper()).lstrip("0") or "0"
    return f"{gstin.upper()}:{number}:{day.year - (day.month < 4)}"


def reconcile(db, owner, period):
    rows = db.execute("""SELECT r.*, COALESCE(i.supplier_gstin,g.supplier_gstin) AS gstin,
        COALESCE(i.invoice_no,g.invoice_no) AS number, COALESCE(i.invoice_date,g.invoice_date) AS day
        FROM recon_results r LEFT JOIN invoices i ON i.id=r.invoice_id AND i.business_phone=r.business_phone
        LEFT JOIN gstr2b_entries g ON g.id=r.gstr2b_id AND g.business_phone=r.business_phone
        WHERE r.business_phone=? AND r.period=? AND (i.status='confirmed' OR
        (r.invoice_id IS NULL AND g.id IS NOT NULL)) ORDER BY r.id""", (owner, period))
    return [{**dict(row), "match_key": match_key(row["gstin"], row["number"], row["day"])} for row in rows]
