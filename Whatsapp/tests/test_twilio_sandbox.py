import sqlite3
import tempfile
import unittest
from pathlib import Path

import httpx
from twilio.request_validator import RequestValidator

from app.twilio_sandbox import create_app


class SandboxTests(unittest.IsolatedAsyncioTestCase):
    async def test_signed_inbound_only(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        url = "https://example.org/twilio/whatsapp"
        env = folder / ".env"
        env.write_text(f"TWILIO_WEBHOOK_URL={url}\nTWILIO_ACCOUNT_SID=ACtest\n"
                       "TWILIO_TESTER=whatsapp:+1\nTWILIO_SANDBOX=whatsapp:+2\n")
        path = folder / "sandbox.db"
        app = create_app(path, env)
        self.addCleanup(app.state.engine.dispose)
        form = dict(From="whatsapp:+1", To="whatsapp:+2", AccountSid="ACtest",
                    MessageSid="SMtest", Body="hi")
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app)) as client:
            async def send(data):
                sig = RequestValidator("test").compute_signature(url, form)
                return (await client.post(url, data=data, headers={"X-Twilio-Signature": sig})).status_code

            self.assertEqual(await send(form), 503)
            env.write_text(env.read_text() + "TWILIO_AUTH_TOKEN=test\n")
            self.assertEqual(await send(dict(form, Body="changed")), 403)
            for _ in range(2):
                self.assertEqual(await send(form), 204)
            form.update(From="whatsapp:+3")
            self.assertEqual(await send(form), 403)
        db = sqlite3.connect(path)
        try:
            rows = db.execute("SELECT preview FROM receipts").fetchall()
            self.assertEqual(len(rows), 1)
            self.assertIn("purchase bill", rows[0][0])
        finally:
            db.close()
