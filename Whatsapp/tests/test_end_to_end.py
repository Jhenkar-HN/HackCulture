"""The full loop on the constructed sample month, through the same router as the live bot."""
import json
import os
import unittest
from datetime import date
from unittest.mock import patch

import httpx

import demo
from app.db import transaction
from app.extraction import clean, extract_invoice, validate_gstin
from app.reconciliation import due_reminders, parse_gstr2b


class LoopTest(unittest.TestCase):
    def setUp(self):
        settings = patch.dict(os.environ, {"GEMINI_API_KEY": ""})
        settings.start()
        self.addCleanup(settings.stop)
        offline = patch("gtts.gTTS", side_effect=OSError("offline"))
        offline.start()
        self.addCleanup(offline.stop)
        self.chat = demo.Chat()
        self.addCleanup(self.chat.folder.cleanup)
        self.addCleanup(self.chat.engine.dispose)

    def words(self, replies):
        return "\n".join(r["text"]["body"] if r["type"] == "text" else r["interactive"]["body"]["text"]
                         for r in replies)

    def file(self, path):
        return self.words(self.chat.upload(path.name, path.read_bytes()))

    def type(self, body):
        return self.words(self.chat.message("text", {"body": body}))

    def tap(self, key):
        return self.words(self.chat.message("interactive", {"button_reply": {"id": key}}))

    def add_bills(self):
        for number, path in enumerate(sorted((demo.SAMPLES / "invoices").glob("*.png")), 1):
            self.assertIn("Please check bill", self.file(path))
            self.assertIn("Saved", self.tap(f"save.{number}"))

    def state(self, number):
        with transaction(self.chat.engine) as db:
            return db.execute("""SELECT f.state FROM followups f JOIN invoices i ON i.id=f.invoice_id
                              WHERE i.invoice_no=?""", (number,)).fetchone()[0]

    def test_bill_to_resolved_credit(self):
        self.add_bills()
        self.assertIn("not loaded", self.type("report 2026-10"))
        self.assertIn("Loaded GSTR-2B for 2026-10", self.file(demo.SAMPLES / "gstr2b_2026-10.json"))
        report = self.type("report 2026-10")
        self.assertIn("Safe (matched): ₹2250.00", report)
        self.assertIn("At risk: ₹4140.00", report)
        self.assertIn("Needs checking: ₹6030.00", report)
        self.assertIn("₹3600.00 on your bill but ₹3240.00 in GSTR-2B", report)
        self.assertIn("HE-309", report)
        self.assertIn("entered more than once", report)
        self.assertIn("INV-7 is missing", report)
        with transaction(self.chat.engine) as db:
            case = db.execute("""SELECT f.id FROM followups f JOIN invoices i ON i.id=f.invoice_id
                              WHERE i.invoice_no='INV-7'""").fetchone()[0]
        self.assertIn("Proposed supplier message", self.tap(f"ims_no.{case}"))
        self.assertIn("Set the supplier number", self.tap(f"approve.{case}"))
        with transaction(self.chat.engine) as db:
            gstin = db.execute("SELECT supplier_gstin FROM invoices WHERE invoice_no='INV-7'").fetchone()[0]
        self.type(f"supplier {gstin} 919999999999 monthly")
        self.assertIn("https://wa.me/919999999999?text=", self.type("report 2026-10"))
        self.assertIn("Recorded as sent", self.tap(f"sent.{case}"))
        later = self.file(demo.SAMPLES / "gstr2b_2026-11.json")
        self.assertIn("Bill INV-7: resolved", later)
        self.assertEqual(self.state("INV-7"), "resolved")
        self.assertIn("Safe (matched): ₹4950.00", self.type("report 2026-10"))
        activity = self.type("activity")
        for step in ("asked about IMS", "message drafted", "owner approved", "owner sent it", "resolved"):
            self.assertIn(step, activity)

    def test_late_filing_with_a_different_amount(self):
        self.add_bills()
        self.file(demo.SAMPLES / "gstr2b_2026-10.json")
        self.type("report 2026-10")
        late = json.loads((demo.SAMPLES / "gstr2b_2026-11.json").read_text(encoding="utf-8"))
        late["data"]["docdata"]["b2b"][0]["inv"][0]["cgst"] = 1000
        changed = self.words(self.chat.upload("late.json", json.dumps(late).encode()))
        self.assertIn("Bill INV-7: value mismatch", changed)
        report = self.type("report 2026-10")
        self.assertIn("At risk: ₹1440.00", report)
        self.assertIn("Bill INV-7: a newer GSTR-2B shows a different tax amount", report)

    def test_newer_statement_can_be_sent_again(self):
        for path in sorted((demo.SAMPLES / "invoices").glob("02_*.png")):
            self.file(path)
            self.tap("save.1")
        for name in ("gstr2b_2026-11.json", "gstr2b_2026-10.json"):
            self.file(demo.SAMPLES / name)
        self.assertIn("Safe (matched): ₹2700.00", self.type("report 2026-10"))
        self.assertIn("Loaded GSTR-2B for 2026-11", self.file(demo.SAMPLES / "gstr2b_2026-11.json"))
        self.assertIn("Safe (matched): ₹2700.00", self.type("report 2026-10"))

    def test_repeated_photo_and_unknown_picture(self):
        path = demo.SAMPLES / "invoices" / "01_lakshmi.png"
        self.file(path)
        self.tap("save.1")
        self.assertIn("already in your register", self.file(path))
        self.assertIn("clearer photo", self.words(self.chat.upload("selfie.jpg", b"\xff\xd8\xffnot-a-bill")))
        self.assertIn("could not read that file", self.words(self.chat.upload("bad.json", b"[1, 2]")))

    def test_kannada_report_word_and_reminders(self):
        self.assertIn("not loaded", self.type("ವರದಿ 2026-10"))
        self.assertIn("reminders are on", self.type("remind on"))
        with transaction(self.chat.engine) as db:
            self.assertEqual([i["body"] for i in due_reminders(date(2026, 12, 8), db)], ["November GSTR-1 (due 11 Dec)"])
            self.assertEqual(len(due_reminders(date(2026, 12, 20), db)), 1)
            self.assertEqual(due_reminders(date(2026, 12, 15), db), [])


class ReadingTest(unittest.TestCase):
    BILL = {"is_invoice": True, "supplier_gstin": "27AAPFU0939F1ZV", "invoice_no": "A-1",
            "invoice_date": "2026-10-03", "taxable_value": "1,000", "cgst": 90, "sgst": 90, "igst": None,
            "total": 1180, "low_confidence": ["total"]}

    def test_gstin_check_digit(self):
        self.assertTrue(validate_gstin("27AAPFU0939F1ZV"))
        self.assertFalse(validate_gstin("27AAPFU0939F1ZW"))
        self.assertFalse(validate_gstin("hello"))

    def test_cleaning_and_warnings(self):
        fields = clean(self.BILL)
        self.assertEqual((fields["taxable_value"], fields["igst"], fields["warnings"]), ("1000", "0", []))
        self.assertEqual(fields["low_confidence"], ["total"])
        self.assertIn("does not equal", clean({**self.BILL, "total": 5000})["warnings"][0])
        self.assertEqual(clean({**self.BILL, "is_invoice": False}), {})
        self.assertEqual(clean({**self.BILL, "is_readable": False}), {})
        self.assertEqual(clean({**self.BILL, "total": None}), {})
        self.assertEqual(clean({**self.BILL, "invoice_date": "03/10/2026"}), {})

    def test_model_call(self):
        def answer(request):
            self.assertEqual(request.headers["x-goog-api-key"], "test-key")
            return httpx.Response(200, json={"candidates": [{"content": {"parts": [
                {"text": json.dumps(self.BILL)}]}}]})

        with patch.dict(os.environ, {"GEMINI_API_KEY": "test-key"}), \
                httpx.Client(transport=httpx.MockTransport(answer)) as client:
            self.assertEqual(extract_invoice(b"\xff\xd8\xffphoto", client)["invoice_no"], "A-1")
        with patch.dict(os.environ, {"GEMINI_API_KEY": ""}), self.assertRaises(RuntimeError):
            extract_invoice(b"\xff\xd8\xffphoto")

    def test_busy_model_falls_back_to_the_second(self):
        tried = []

        def answer(request):
            tried.append(request.url.path.rsplit("/", 1)[-1])
            if len(tried) == 1:
                return httpx.Response(503)
            return httpx.Response(200, json={"candidates": [{"content": {"parts": [
                {"text": json.dumps(self.BILL)}]}}]})

        with patch.dict(os.environ, {"GEMINI_API_KEY": "test-key", "GEMINI_MODEL": "first"}), \
                httpx.Client(transport=httpx.MockTransport(answer)) as client:
            self.assertEqual(extract_invoice(b"\xff\xd8\xffphoto", client)["invoice_no"], "A-1")
        self.assertEqual(tried, ["first:generateContent", "gemini-3.5-flash-lite:generateContent"])

    def test_statement_with_rate_lines(self):
        period, entries = parse_gstr2b({"data": {"rtnprd": "102026", "docdata": {"b2b": [{"ctin": "x", "inv": [
            {"inum": "1", "dt": "03-10-2026", "items": [{"txval": 100, "cgst": 9, "sgst": 9},
                                                        {"txval": 100, "cgst": 2.5, "sgst": 2.5}]}]}]}}})
        self.assertEqual((period, entries[0]["cgst"], entries[0]["taxable_value"]), ("2026-10", "11.5", "200"))


if __name__ == "__main__":
    unittest.main()
