import unittest
from unittest.mock import Mock, patch

import httpx

from demo import Chat, create_demo
from telegram_bot import Bot


class TelegramTests(unittest.TestCase):
    def setUp(self):
        self.chat = Chat(sample_only=True)
        self.addCleanup(self.chat.folder.cleanup)
        self.addCleanup(self.chat.engine.dispose)
        self.api = Mock()
        self.bot = Bot(self.api, self.chat, "demo")

    def message(self, text, sender=7, kind="private"):
        self.bot.handle({"message": {"chat": {"type": kind, "id": sender},
                                     "from": {"id": sender}, "text": text}})

    def click(self, data, sender=7):
        self.bot.handle({"callback_query": {"id": "test", "from": {"id": sender},
                         "message": {"chat": {"type": "private", "id": sender}}, "data": data}})

    def test_pairing_and_isolation(self):
        self.message("/start demo", kind="group")
        self.message("/start")
        self.message("/start wrong")
        self.api.call.assert_not_called()
        self.message("/start demo")
        self.assertEqual(self.bot.owner, 7)
        self.api.call.reset_mock()
        self.message("/start demo", sender=8)
        self.click(self.bot.session + ":/bill2", sender=8)
        self.api.call.assert_not_called()
        self.click("expired:/bill2")
        self.assertEqual(self.api.call.call_count, 1)
        self.assertEqual(self.chat.seq, 0)

    def test_bill_callback_report_and_audio(self):
        self.message("/start demo")
        self.message("/bill2")
        buttons = self.api.call.call_args.kwargs["reply_markup"]["inline_keyboard"]
        self.click(buttons[0][0]["callback_data"])
        self.assertIn("Saved", self.api.call.call_args.kwargs["text"])
        self.message("/oct")
        with patch.object(self.chat.team, "text_to_voice", side_effect=RuntimeError):
            self.message("/report")
        self.assertTrue(any("2700.00" in c.kwargs.get("text", "") for c in self.api.call.call_args_list))
        self.message("/voice")
        self.assertEqual(self.api.call.call_args.args[0], "sendVoice")
        self.assertTrue(self.api.call.call_args.kwargs["audio"].startswith(b"OggS"))

    def test_rejects_big_documents(self):
        self.message("/start demo")
        self.bot.handle({"message": {"chat": {"type": "private", "id": 7}, "from": {"id": 7},
                                     "document": {"file_name": "oversize.json", "file_size": 8000001}}})
        self.api.download.assert_not_called()


class SimulatorTests(unittest.IsolatedAsyncioTestCase):
    @patch.dict("os.environ", {"GEMINI_API_KEY": "unused", "DEMO_ENABLE_GEMINI": "0"})
    async def test_sample_mode(self):
        chat = Chat()
        self.addCleanup(chat.folder.cleanup)
        self.addCleanup(chat.engine.dispose)
        transport = httpx.ASGITransport(app=create_demo(chat))
        async with httpx.AsyncClient(transport=transport, base_url="http://localhost") as client:
            info = (await client.get("/info")).json()
            self.assertTrue(info["sample_mode"])
            self.assertEqual(len(info["samples"]), 9)
            self.assertIn("chat.js", (await client.get("/")).text)
            self.assertEqual((await client.get("/ui/welcome.ogg")).content[:4], b"OggS")
            res = await client.post("/upload?name=bill.png", content=b"unknown")
            self.assertIn("Sample mode", res.json()["replies"][-1]["text"]["body"])
            self.assertEqual((await client.post("/reset", content=b"")).status_code, 415)
            self.assertEqual((await client.post("/upload", content=b"x",
                              headers={"origin": "https://other.example"})).status_code, 403)
