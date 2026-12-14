import hashlib
import re
from collections import Counter
from datetime import date
from decimal import Decimal, InvalidOperation
from urllib.parse import quote

from .jobs import log_event, recheck, transition
from .whatsapp import buttons, text

REPORT_WORDS = ("report", "ವರದಿ", "रिपोर्ट")
ACTIONS = {"ims_check": "found missing, asked about IMS", "drafted": "message drafted",
           "approved": "owner approved", "sent": "owner sent it", "resolved": "resolved",
           "escalated": "escalated to owner and CA", "waiting": "waiting for quarterly filing",
           "ims_review": "to be reviewed in IMS", "ca_review": "flagged for the CA",
           "skip": "owner skipped", "later": "not sent yet"}
HELP = ("Send a photo of a purchase bill.\nSend your GSTR-2B JSON file to load a month.\n"
        "Type report YYYY-MM (or ವರದಿ) for the money meter.\nType activity to see what was done.\n"
        "Type remind on for GST due date reminders.")


def choices(case, body, labels):
    return buttons(body, [(f"{action}.{case}", title) for action, title in labels])


def invoice_photo(db, owner, image, team):
    digest = hashlib.sha256(image).hexdigest()
    row = db.execute("SELECT * FROM invoices WHERE business_phone=? AND image_hash=?", (owner, digest)).fetchone()
    if not row:
        if not hasattr(team, "extract_invoice"):
            return text("Invoice reading is not connected yet. Please try again after setup.")
        try:
            fields = team.extract_invoice(image)
        except RuntimeError:
            return text("I cannot read bills right now. Please send this photo again in a few minutes.")
        try:
            if not fields or not fields["invoice_no"] or not fields["supplier_gstin"]:
                raise ValueError()
            date.fromisoformat(fields["invoice_date"])
            for key in ("taxable_value", "cgst", "sgst", "igst", "total"):
                if not Decimal(str(fields[key])).is_finite():
                    raise ValueError()
        except (KeyError, TypeError, ValueError, InvalidOperation):
            return text("I could not read all the required details. Please send a clearer photo of the whole bill.")
        if hasattr(team, "validate_gstin") and not team.validate_gstin(fields["supplier_gstin"]):
            return text("Please check the supplier GSTIN and send a clearer bill.")
        columns = ("supplier_gstin", "supplier_name", "invoice_no", "invoice_date", "taxable_value",
                   "cgst", "sgst", "igst", "total")
        values = [str(fields.get(k) or "") if k == "supplier_name" else str(fields[k]) for k in columns]
        row = db.execute(f"""INSERT INTO invoices(business_phone,image_hash,status,{','.join(columns)})
                    VALUES (?,?,'pending_confirm',?,?,?,?,?,?,?,?,?) RETURNING *""", (owner, digest, *values)).fetchone()
        notes = list(fields.get("warnings") or [])
        if fields.get("low_confidence"):
            notes.append("Not sure about: " + ", ".join(k.replace("_", " ") for k in fields["low_confidence"]) + ".")
    else:
        notes = []
    if row["status"] == "confirmed":
        return text("This photo is already in your register.")
    check = "".join(f"⚠ {note}\n" for note in notes)[:400]
    return choices(row["id"], check + f"Please check bill {row['invoice_no']} dated {row['invoice_date']}\n"
                   f"Supplier {row['supplier_gstin']}\nTaxable ₹{row['taxable_value']}, CGST ₹{row['cgst']}, "
                   f"SGST ₹{row['sgst']}, IGST ₹{row['igst']}, total ₹{row['total']}. Save these details?",
                   [("save", "Yes, save · ಹೌದು"), ("retake", "No, retake · ಇಲ್ಲ")])


def prompt(db, owner, case):
    state, number, case_id = case["state"], case["invoice_no"], case["id"]
    if state == "ims_check":
        history = supplier_history(db, owner, case["supplier_gstin"])
        return choices(case_id, f"Bill {number} is missing from GSTR-2B.{history} Can you or your CA see it in IMS?",
                       [("ims_yes", "Yes · ಹೌದು"), ("ims_no", "No · ಇಲ್ಲ"), ("unsure", "Not sure")])
    if state == "drafted":
        return choices(case_id, f"Proposed supplier message:\n{case['message']}",
                       [("approve", "Approve"), ("skip", "Skip")])
    if state == "approved":
        supplier = db.execute("SELECT phone FROM suppliers WHERE business_phone=? AND gstin=?",
                              (owner, case["supplier_gstin"])).fetchone()
        if not supplier or not supplier["phone"]:
            return text(f"Set the supplier number with: supplier {case['supplier_gstin']} 91XXXXXXXXXX monthly"
                        "\nUse quarterly or unknown if appropriate. Then request the report again.")
        link = f"https://wa.me/{supplier['phone']}?text={quote(case['message'], safe='')}"
        return choices(case_id, f"Open the link and press Send from your WhatsApp.\n{link}\nDid you send it?",
                       [("sent", "Yes, sent"), ("later", "Not yet")])
    return text(f"Bill {number}: {state.replace('_', ' ')}.")


def supplier_history(db, owner, gstin):
    """'Late 2 of 3' style count over the months reconciled so far."""
    late, months = db.execute("""SELECT COUNT(DISTINCT CASE WHEN r.status='missing_in_2b' THEN r.period END),
        COUNT(DISTINCT r.period) FROM recon_results r JOIN invoices i ON i.id=r.invoice_id
        WHERE r.business_phone=? AND i.supplier_gstin=?""", (owner, gstin)).fetchone()
    return f" This supplier was missing in {late} of {months} months checked." if months > 1 and late else ""


def detail(row):
    """One line telling the owner why a bill needs checking."""
    number = row.get("number")
    if not number:
        return None
    status = row["status"]
    if status == "value_mismatch" and not row.get("statement_tax"):
        return f"Bill {number}: a newer GSTR-2B shows a different tax amount. Please check it with your CA."
    if status == "value_mismatch":
        return f"Bill {number}: tax is ₹{Decimal(row['book_tax']):.2f} on your bill but ₹{Decimal(row['statement_tax']):.2f} in GSTR-2B."
    if status == "not_in_books":
        return (f"Bill {number} ({row['gstin']}) is in GSTR-2B with ₹{Decimal(str(row['itc_amount'])):.2f} tax, "
                "but you have not sent it. Please send its photo.")
    if status == "duplicate":
        return f"Bill {number} was entered more than once. Claim it only once."
    return None


def button_reply(db, owner, key):
    action, _, raw_id = key.partition(".")
    if not raw_id.isdecimal() or len(raw_id) > 15:
        return text("Please use a button from your current report.")
    case_id = int(raw_id)
    if action in ("save", "retake"):
        row = db.execute("SELECT * FROM invoices WHERE id=? AND business_phone=? AND status='pending_confirm'",
                         (case_id, owner)).fetchone()
        if not row:
            return text("That invoice confirmation is no longer open.")
        if action == "retake":
            db.execute("DELETE FROM invoices WHERE id=?", (case_id,))
            return text("Please send a clearer photo. The bill was not added to the register.")
        db.execute("UPDATE invoices SET status='confirmed' WHERE id=?", (case_id,))
        return text("Saved. Send report to check your invoices.")
    case = db.execute("""SELECT f.*, i.invoice_no FROM followups f JOIN invoices i ON i.id=f.invoice_id
                         WHERE f.id=? AND f.business_phone=?""", (case_id, owner)).fetchone()
    transitions = {"ims_yes": ("ims_check", "ims_review"), "unsure": ("ims_check", "ca_review"),
                   "ims_no": ("ims_check", "drafted"), "approve": ("drafted", "approved"),
                   "sent": ("approved", "sent")}
    if case and (action, case["state"]) in (("skip", "drafted"), ("later", "approved")):
        log_event(db, case_id, "owner", action)
        return text("Kept open. Send report to return to it.")
    if not case or action not in transitions or case["state"] != transitions[action][0]:
        return text("This step is no longer open. Send report for the latest status.")
    state = transitions[action][1]
    if state in ("drafted", "approved", "sent"):
        supplier = db.execute("SELECT phone,filing_frequency FROM suppliers WHERE business_phone=? AND gstin=?",
                              (owner, case["supplier_gstin"])).fetchone()
        if supplier and supplier["filing_frequency"] == "quarterly":
            state = "waiting"
        elif state == "sent" and (not supplier or not supplier["phone"]):
            return text("Add the supplier number and open the approved draft first.")
    transition(db, case_id, state)
    if state == "sent":
        db.execute("UPDATE followups SET sent_at=CURRENT_TIMESTAMP WHERE id=?", (case_id,))
        return text("Recorded as sent. We will re-check when a newer GSTR-2B is available.")
    if state in ("ims_review", "ca_review"):
        return text("Kept open for you or your CA to review in IMS.")
    return prompt(db, owner, {**dict(case), "state": state})


def report(db, owner, period, team):
    if not hasattr(team, "reconcile"):
        yield text("Reconciliation is not connected yet.")
        return
    # The adapter reads confirmed invoices and this owner's imported statements.
    results = team.reconcile(db, owner, period)
    loaded = db.execute("SELECT 1 FROM statement_periods WHERE business_phone=? AND period=?",
                        (owner, period)).fetchone()
    if not results and not loaded and hasattr(team, "load_gstr2b"):
        yield text(f"GSTR-2B for {period} is not loaded yet. Download the JSON from the GST portal "
                   "(or ask your CA) and send the file here.")
        return
    if not results:
        yield text(f"No reconciliation results for {period}. Check the statement and confirmed bills.")
        return
    totals = dict.fromkeys(("matched", "missing_in_2b", "checking"), Decimal(0))
    groups = {}
    cases = []
    counts = Counter()
    for result in results:
        key = result["match_key"]  # supplier GSTIN + normalized invoice number + financial year
        groups.setdefault(key, []).append(result)
    summary_rows = []
    for group in groups.values():
        row = group[0]
        bucket = row["status"] if len(group) == 1 and row["status"] in totals else "checking"
        amount = Decimal(str(row["itc_amount"]))
        if bucket != "missing_in_2b":
            counts["duplicate" if len(group) > 1 else row["status"]] += 1
            totals[bucket] += amount
            summary_rows.append({**row, "status": "duplicate" if len(group) > 1 else row["status"]})
            continue
        invoice = db.execute("SELECT * FROM invoices WHERE id=? AND business_phone=? AND status='confirmed'",
                             (row["invoice_id"], owner)).fetchone()
        if invoice is None:
            raise ValueError("Reconciliation referenced an unknown confirmed invoice")
        gstin = invoice["supplier_gstin"]
        supplier = db.execute("SELECT filing_frequency FROM suppliers WHERE business_phone=? AND gstin=?",
                              (owner, gstin)).fetchone()
        initial = "waiting" if supplier and supplier[0] == "quarterly" else "ims_check"
        message = (f"Hello, could you check the filing and buyer GSTIN for invoice {invoice['invoice_no']} "
                   f"dated {invoice['invoice_date']}? We could not find it in our GSTR-2B. Thank you.")
        created = db.execute("""INSERT OR IGNORE INTO followups
             (business_phone,invoice_id,period,supplier_gstin,message,state) VALUES (?,?,?,?,?,?)""",
             (owner, invoice["id"], period, gstin, message, initial))
        case = db.execute("SELECT * FROM followups WHERE business_phone=? AND invoice_id=?",
                          (owner, invoice["id"])).fetchone()
        if created.rowcount:
            log_event(db, case["id"], "agent", initial)
        if case["state"] == "resolved":
            bucket = "matched"
        elif case["state"] == "value_mismatch":
            bucket = "checking"
        counts[case["state"] if bucket != "missing_in_2b" else "missing_in_2b"] += 1
        totals[bucket] += amount
        summary_rows.append({**row, "status": {"checking": "value_mismatch"}.get(bucket, bucket)})
        cases.append({**dict(case), "invoice_no": invoice["invoice_no"]})
    yield text(f"{period} • Safe (matched): ₹{totals['matched']:.2f}\nAt risk: ₹{totals['missing_in_2b']:.2f}"
               f"\nNeeds checking: ₹{totals['checking']:.2f}\n" +
               ", ".join(f"{status.replace('_',' ')}: {n}" for status,n in counts.items()))
    details = [line for line in map(detail, summary_rows) if line]
    if details:
        yield text("\n".join(details[:10]))
    for case in cases:
        yield prompt(db, owner, case)
    if hasattr(team, "summary_text"):
        words = team.summary_text(summary_rows, "kn")
        if hasattr(team, "text_to_voice"):
            try:
                audio = team.text_to_voice(words, "kn")
                if audio.startswith(b"OggS") and b"OpusHead" in audio[:128]:
                    yield audio
                    return
            except (OSError, RuntimeError, ValueError):
                pass
        yield text(words)


def statement_file(db, owner, content, team):
    try:
        period, count = team.load_gstr2b(db, owner, content)
    except (ValueError, UnicodeDecodeError):
        yield text("I could not read that file. Please send the GSTR-2B JSON file from the GST portal.")
        return
    yield text(f"Loaded GSTR-2B for {period} with {count} invoices. Type report {period}.")
    for update in recheck(db, owner):
        yield text(update)


def route(db, owner, message, api, team, today):
    kind = message["type"]
    if kind == "image":
        yield invoice_photo(db, owner, api.download(message["image"]["id"]), team)
    elif kind == "document":
        document = message["document"]
        mime = document.get("mime_type", "")
        if document.get("filename", "").lower().endswith(".json") or mime == "application/json":
            if not hasattr(team, "load_gstr2b"):
                yield text("GSTR-2B loading is not connected yet.")
            else:
                yield from statement_file(db, owner, api.download(document["id"]), team)
        elif mime == "application/pdf" or mime.startswith("image/"):
            yield invoice_photo(db, owner, api.download(document["id"]), team)
        else:
            yield text("Please send a bill (photo or PDF) or your GSTR-2B JSON file.")
    elif kind == "interactive":
        yield button_reply(db, owner, message["interactive"].get("button_reply", {}).get("id", ""))
    elif kind == "text":
        command = message["text"]["body"].strip()
        contact = re.fullmatch(r"supplier\s+([a-z0-9]{15})\s+\+?([1-9]\d{7,14})\s+(monthly|quarterly|unknown)",
                               command, re.I)
        period = re.fullmatch(rf"(?:{'|'.join(REPORT_WORDS)})(?:\s+(\d{{4}}-(?:0[1-9]|1[0-2])))?", command, re.I)
        remind = re.fullmatch(r"remind\s+(on|off)", command, re.I)
        if period:
            yield from report(db, owner, period[1] or today.strftime("%Y-%m"), team)
        elif contact:
            gstin, phone, frequency = contact[1].upper(), contact[2], contact[3].lower()
            db.execute("""INSERT INTO suppliers(business_phone,gstin,phone,filing_frequency) VALUES (?,?,?,?)
                       ON CONFLICT(business_phone,gstin) DO UPDATE SET phone=excluded.phone,
                       filing_frequency=excluded.filing_frequency""", (owner, gstin, phone, frequency))
            if frequency == "quarterly":
                for row in db.execute("""SELECT id FROM followups WHERE business_phone=? AND supplier_gstin=?
                                     AND state IN ('ims_check','drafted','approved')""", (owner, gstin)).fetchall():
                    transition(db, row[0], "waiting")
            yield text("Supplier updated. Send report to continue.")
        elif remind:
            if remind[1].lower() == "on":
                db.execute("INSERT OR IGNORE INTO reminder_optins VALUES (?)", (owner,))
                yield text("Due date reminders are on. Send remind off to stop them.")
            else:
                db.execute("DELETE FROM reminder_optins WHERE business_phone=?", (owner,))
                yield text("Due date reminders are off.")
        elif command.lower() == "activity":
            events = db.execute("""SELECT i.invoice_no,e.action FROM events e JOIN followups f ON f.id=e.followup_id
                                JOIN invoices i ON i.id=f.invoice_id WHERE f.business_phone=?
                                ORDER BY e.id DESC LIMIT 12""", (owner,)).fetchall()
            lines = [f"{r[0]} • {ACTIONS.get(r[1], r[1].replace('_', ' '))}" for r in reversed(events)]
            yield text("\n".join(lines) or "No follow-up activity yet.")
        else:
            yield text(HELP)
    else:
        yield text("Please send an invoice photo or type report.")
