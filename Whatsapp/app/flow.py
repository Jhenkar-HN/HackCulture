import hashlib
import re
from collections import Counter
from datetime import date
from decimal import Decimal, InvalidOperation
from urllib.parse import quote

from .whatsapp import buttons, text


def log_event(db, case, actor, action):
    db.execute("INSERT INTO events(followup_id,actor,action) VALUES (?,?,?)", (case, actor, action))


def transition(db, case, state, actor="owner"):
    db.execute("UPDATE followups SET state=? WHERE id=?", (state, case))
    log_event(db, case, actor, state)


def choices(case, body, labels):
    return buttons(body, [(f"{action}.{case}", title) for action, title in labels])


def invoice_photo(db, owner, image, team):
    digest = hashlib.sha256(image).hexdigest()
    row = db.execute("SELECT * FROM invoices WHERE business_phone=? AND image_hash=?", (owner, digest)).fetchone()
    if not row:
        if not hasattr(team, "extract_invoice"):
            return text("Invoice reading is not connected yet. Please try again after setup.")
        fields = team.extract_invoice(image)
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
    if row["status"] == "confirmed":
        return text("This photo is already in your register.")
    return choices(row["id"], f"Please check bill {row['invoice_no']} dated {row['invoice_date']}\n"
                   f"Supplier {row['supplier_gstin']}\nTaxable ₹{row['taxable_value']}, CGST ₹{row['cgst']}, "
                   f"SGST ₹{row['sgst']}, IGST ₹{row['igst']}, total ₹{row['total']}. Save these details?",
                   [("save", "Yes, save"), ("retake", "No, retake")])


def prompt(db, owner, case):
    state, number, case_id = case["state"], case["invoice_no"], case["id"]
    if state == "ims_check":
        return choices(case_id, f"Bill {number} is missing from GSTR-2B. Can you or your CA see it in IMS?",
                       [("ims_yes", "Yes"), ("ims_no", "No"), ("unsure", "Not sure")])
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


def route(db, owner, message, api, team, today):
    kind = message["type"]
    if kind == "image":
        yield invoice_photo(db, owner, api.download(message["image"]["id"]), team)
    elif kind == "interactive":
        yield button_reply(db, owner, message["interactive"].get("button_reply", {}).get("id", ""))
    elif kind == "text":
        command = message["text"]["body"].strip()
        contact = re.fullmatch(r"supplier\s+([a-z0-9]{15})\s+\+?([1-9]\d{7,14})\s+(monthly|quarterly|unknown)",
                               command, re.I)
        period = re.fullmatch(r"report(?:\s+(\d{4}-(?:0[1-9]|1[0-2])))?", command, re.I)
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
        elif command.lower() == "activity":
            events = db.execute("""SELECT i.invoice_no,e.action FROM events e JOIN followups f ON f.id=e.followup_id
                                JOIN invoices i ON i.id=f.invoice_id WHERE f.business_phone=?
                                ORDER BY e.id DESC LIMIT 12""", (owner,)).fetchall()
            yield text("\n".join(f"{r[0]} • {r[1]}" for r in reversed(events)) or "No follow-up activity yet.")
        else:
            yield text("Send a bill photo, report YYYY-MM for a month, or activity for recent follow-ups.")
    else:
        yield text("Please send an invoice photo or type report.")
