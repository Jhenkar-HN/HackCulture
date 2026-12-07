import hashlib
import hmac
import json
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import httpx

from app.db import database, transaction
from app.flow import button_reply
from app.jobs import recheck
from app.main import create_app, work
from app.team import reconcile

OWNER = "910000000001"
GSTIN = "29ABCDE1234F1Z5"
PERIOD = "2026-10"


class FakeMeta:
    def __init__(self):
        self.sent = []

    def download(self, media_id):
        return b"constructed invoice fixture"

    def send(self, owner, payload, audio=None):
        self.sent.append((owner, payload, audio))


class BackendTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        settings = patch.dict(os.environ, {"META_APP_SECRET":"test-secret", "WA_VERIFY_TOKEN":"verify",
                                           "WA_PHONE_NUMBER_ID":"123"})
        settings.start()
        self.addCleanup(settings.stop)
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.engine = database(Path(folder.name) / "test.db")
        self.addCleanup(self.engine.dispose)
        self.api = FakeMeta()
        self.seq = 0
        self.team = SimpleNamespace(extract_invoice=lambda _: dict(supplier_gstin=GSTIN, supplier_name="Test shop",
            invoice_no="INV-7", invoice_date="2026-10-06", taxable_value=1000, cgst=90, sgst=90, igst=0, total=1180),
            reconcile=reconcile)
        app = create_app(self.engine, self.api, self.team, False)
        await self.enterAsyncContext(app.router.lifespan_context(app))
        self.http = await self.enterAsyncContext(httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                                                   base_url="http://local"))

    async def send(self, kind, value, message_id=None, valid=True):
        self.seq += 1
        msg = {"id": message_id or str(self.seq), "from": OWNER, "type":kind, kind:value}
        data = {"object":"whatsapp_business_account", "entry":[{"changes":[{"value":{
            "metadata":{"phone_number_id":"123"}, "messages":[msg]}}]}]}
        raw = json.dumps(data).encode()
        signature = hmac.new(b"test-secret", raw, hashlib.sha256).hexdigest() if valid else "bad"
        result = await self.http.post("/webhook", content=raw, headers={"X-Hub-Signature-256":"sha256="+signature})
        if valid:
            self.assertEqual(result.status_code, 200)
            while work(self.engine, self.api, self.team, 1800000000):
                pass
            with transaction(self.engine) as db:
                self.assertEqual(db.execute("SELECT count(*) FROM inbox WHERE body IS NOT NULL").fetchone()[0], 0)
        return result

    async def tap(self, key):
        await self.send("interactive", {"button_reply":{"id":key}})

    async def setup_bill(self):
        await self.send("image", {"id":"22"}, "image-event")
        await self.tap("save.1")
        with transaction(self.engine) as db:
            db.execute("""INSERT INTO recon_results(business_phone,period,invoice_id,status,itc_amount)
                       VALUES (?,?,1,'missing_in_2b',180)""", (OWNER, PERIOD))
        await self.send("text", {"body": "report "+PERIOD})

    async def test_owner_flow_and_later_statement(self):
        await self.setup_bill()
        self.assertIn("IMS", self.api.sent[-1][1]["interactive"]["body"]["text"])
        await self.tap("ims_no.1")
        await self.tap("approve.1")
        await self.send("text", {"body": f"supplier {GSTIN} 919999999999 monthly"})
        await self.send("text", {"body": "report "+PERIOD})
        self.assertIn("https://wa.me/919999999999?text=", self.api.sent[-1][1]["interactive"]["body"]["text"])
        await self.tap("later.1")
        await self.tap("sent.1")
        await self.tap("sent.1")
        with transaction(self.engine) as db:
            self.assertEqual(db.execute("SELECT state FROM followups").fetchone()[0], "sent")
            self.assertEqual(db.execute("SELECT COUNT(*) FROM events WHERE action='sent'").fetchone()[0], 1)
            db.execute("INSERT INTO statement_periods VALUES (?, '2026-11')", (OWNER,))
            db.execute("""INSERT INTO gstr2b_entries(business_phone,period,supplier_gstin,invoice_no,
                       invoice_date,cgst,sgst,igst) VALUES (?,'2026-11',?,'INV/7','2026-10-06',90,91,0)""",
                       (OWNER, GSTIN))
        await self.send("text", {"body":"report "+PERIOD})
        self.assertTrue(any("₹180.00" in p.get("text",{}).get("body","").split("\n")[0]
                            for _,p,_ in self.api.sent))
        with transaction(self.engine) as db:
            self.assertEqual(db.execute("SELECT state FROM followups").fetchone()[0],"resolved")
        self.assertEqual({dst for dst,_,_ in self.api.sent}, {OWNER})

    async def test_signature_challenge_and_redelivery(self):
        q = {"hub.mode":"subscribe","hub.verify_token":"verify","hub.challenge":"456"}
        self.assertEqual((await self.http.get("/webhook",params=q)).text, "456")
        self.assertEqual((await self.http.get("/webhook")).status_code, 403)
        self.assertEqual((await self.send("image",{"id":"22"},valid=False)).status_code, 403)
        await self.send("image", {"id":"22"}, "one")
        await self.send("image", {"id":"22"}, "one")
        self.assertEqual(len(self.api.sent),1)
        await self.tap("retake.1")
        with transaction(self.engine) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM invoices").fetchone()[0],0)

    async def test_quarterly_and_escalation(self):
        await self.setup_bill()
        await self.send("text", {"body":f"supplier {GSTIN} 919999999999 quarterly"})
        with transaction(self.engine) as db:
            self.assertEqual(db.execute("SELECT state FROM followups").fetchone()[0],"waiting")
            for period in ("2026-11","2026-12"):
                db.execute("INSERT INTO statement_periods VALUES (?,?)",(OWNER,period))
            list(recheck(db,OWNER))
            list(recheck(db,OWNER))
            self.assertEqual(tuple(db.execute("SELECT state,recheck_count FROM followups").fetchone()),("escalated",2))

    async def test_ims_and_owner_isolation(self):
        await self.setup_bill()
        with transaction(self.engine) as db:
            button_reply(db, "910000000002", "ims_no.1")
            self.assertEqual(db.execute("SELECT state FROM followups").fetchone()[0],"ims_check")
        await self.tap("ims_yes.1")
        await self.tap("approve.1")
        with transaction(self.engine) as db:
            self.assertEqual(db.execute("SELECT state FROM followups").fetchone()[0],"ims_review")

    async def test_failed_delivery_retries_without_repeating_approval(self):
        await self.setup_bill()
        with patch.object(self.api, "send", side_effect=TimeoutError):
            await self.tap("ims_no.1")
        with transaction(self.engine) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM outbox WHERE delivered=0").fetchone()[0], 1)
        work(self.engine, self.api, self.team, 1800000005)
        with transaction(self.engine) as db:
            self.assertEqual(db.execute("SELECT count(*) FROM outbox WHERE delivered=0").fetchone()[0], 0)
            self.assertEqual(db.execute("SELECT count(*) FROM events WHERE action='drafted'").fetchone()[0], 1)

    async def test_late_amount_mismatch_and_daily_notification(self):
        from app.main import daily

        await self.setup_bill()
        with transaction(self.engine) as db:
            db.execute("INSERT INTO statement_periods VALUES (?, '2026-12')", (OWNER,))
            db.execute("""INSERT INTO gstr2b_entries(business_phone,period,supplier_gstin,invoice_no,
                       invoice_date,cgst,sgst,igst) VALUES (?,'2026-12',?,'INV-7','2026-10-06',90,92,0)""",
                       (OWNER,GSTIN))
        daily(self.engine,self.team,1800000000)
        daily(self.engine,self.team,1800000000)
        with transaction(self.engine) as db:
            self.assertEqual(db.execute("SELECT state FROM followups").fetchone()[0],"value_mismatch")
            self.assertEqual(db.execute("SELECT count(*) FROM owner_updates").fetchone()[0],1)
        await self.send("text", {"body":"activity"})
        self.assertIn("value mismatch", self.api.sent[-2][1]["text"]["body"])
