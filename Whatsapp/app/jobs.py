import os
from decimal import Decimal

from .team import match_key


def log_event(db, case, actor, action):
    db.execute("INSERT INTO events(followup_id,actor,action) VALUES (?,?,?)", (case, actor, action))


def transition(db, case, state, actor="owner"):
    db.execute("UPDATE followups SET state=? WHERE id=?", (state, case))
    log_event(db, case, actor, state)


def recheck(db, owner):
    cases = db.execute("""SELECT f.*, i.invoice_no,i.invoice_date,i.cgst,i.sgst,i.igst FROM followups f
        JOIN invoices i ON i.id=f.invoice_id WHERE f.business_phone=? AND f.state != 'resolved'""",
        (owner,)).fetchall()
    for case in cases:
        key = match_key(case["supplier_gstin"], case["invoice_no"], case["invoice_date"])
        periods = db.execute("""SELECT period FROM statement_periods WHERE business_phone=? AND period>?
                             ORDER BY period""", (owner, case["period"])).fetchall()
        count = 0
        state = case["state"]
        for (period,) in periods:
            count += 1
            candidates = db.execute("""SELECT * FROM gstr2b_entries WHERE business_phone=? AND period=?
                                    AND supplier_gstin=?""", (owner, period, case["supplier_gstin"]))
            found = [r for r in candidates if match_key(r["supplier_gstin"], r["invoice_no"], r["invoice_date"]) == key]
            if found:
                def tax(row):
                    return sum(Decimal(str(row[k] or 0)) for k in ("cgst", "sgst", "igst"))
                if len(found) == 1 and abs(tax(case) - tax(found[0])) <= 1:
                    state = "resolved"
                    break
                state = "value_mismatch"
        if not periods:
            continue
        if state not in ("resolved", "value_mismatch") and count >= 2:
            state = "escalated"
        if count != case["recheck_count"]:
            db.execute("UPDATE followups SET recheck_count=? WHERE id=?", (count, case["id"]))
            log_event(db, case["id"], "agent", f"checked {count} newer statement(s)")
        if state != case["state"]:
            transition(db, case["id"], state, "agent")
            yield f"Bill {case['invoice_no']}: {state.replace('_',' ')}."


def reminders(db, team, today, enqueue):
    if not hasattr(team, "due_reminders") or not os.getenv("REMINDER_TEMPLATE"):
        return
    for item in team.due_reminders(today, db):
        owner = item["business_phone"]
        key = f"reminder:{today}:{owner}:{item['key']}"
        if not item.get("opted_in"):
            continue
        if db.execute("INSERT OR IGNORE INTO reminder_dispatch VALUES (?)", (key,)).rowcount:
            enqueue(db, key, owner, {"type": "template", "template": {
                "name": os.environ["REMINDER_TEMPLATE"], "language": {"code": os.getenv("REMINDER_LANGUAGE","en_US")},
                "components": [{"type":"body","parameters":[{"type":"text","text":item["body"]}]}]}})
