"""Single-tester GST Saathi demo. Long polling requires no public server."""
import base64
import re
import secrets
import time
from pathlib import Path

import httpx
from dotenv import dotenv_values

from demo import Chat, HERE, SAMPLES, UI


class Telegram:
    def __init__(self, token):
        self.client = httpx.Client(timeout=40, trust_env=False)
        self.base = f"https://api.telegram.org/bot{token}/"
        self.files = f"https://api.telegram.org/file/bot{token}/"

    def call(self, method, **params):
        audio = params.pop("audio", None)
        if audio:
            response = self.client.post(self.base + method, data=params,
                                        files={"voice": ("note.ogg", audio, "audio/ogg")})
        else:
            response = self.client.post(self.base + method, json=params)
        if not response.is_success:
            raise RuntimeError(f"{method} HTTP {response.status_code}")
        return response.json()["result"]

    def download(self, file_id):
        path = self.call("getFile", file_id=file_id)["file_path"]
        data = bytearray()
        with self.client.stream("GET", self.files + path) as response:
            response.raise_for_status()
            for chunk in response.iter_bytes():
                data.extend(chunk)
                if len(data) > 8_000_000:
                    raise ValueError("File too large")
        return bytes(data)


class Bot:
    def __init__(self, api, chat, code):
        self.api, self.chat, self.code = api, chat, code
        self.owner = None
        self.session = secrets.token_hex(4)
        self.files = {"/bill" + str(i): path for i, path in
                      enumerate(sorted((SAMPLES / "invoices").glob("*.png")), 1)}
        self.files.update({"/oct": SAMPLES / "gstr2b_2026-10.json",
                           "/nov": SAMPLES / "gstr2b_2026-11.json"})

    def send(self, text, buttons=()):
        params = {"chat_id": self.owner, "link_preview_options": {"is_disabled": True}}
        while len(text) > 2000:
            self.api.call("sendMessage", text=text[:2000], **params)
            text = text[2000:]
        if buttons:
            params["reply_markup"] = {"inline_keyboard": [
                [{"text": title, "callback_data": self.session + ":" + key}] for title, key in buttons]}
        self.api.call("sendMessage", text=text, **params)

    def respond(self, replies):
        for reply in replies:
            if "audio" in reply:
                self.api.call("sendVoice", chat_id=self.owner, audio=base64.b64decode(reply["audio"]))
            elif reply["type"] == "interactive":
                obj = reply["interactive"]
                self.send(obj["body"]["text"], [(b["reply"]["title"], b["reply"]["id"])
                                                for b in obj["action"]["buttons"]])
            else:
                self.send(reply["text"]["body"])

    def handle(self, update):
        query = update.get("callback_query")
        msg = query.get("message", {}) if query else update.get("message", {})
        sender = (query or msg).get("from", {}).get("id")
        if not sender or msg.get("chat", {}).get("type") != "private" or msg["chat"]["id"] != sender:
            return
        text = msg.get("text", "").strip()
        if self.owner is None:
            if query or text != "/start " + self.code:
                return
            self.owner = sender
            self.code = ""
        if sender != self.owner:
            return
        if query:
            prefix, _, key = query.get("data", "").partition(":")
            current = prefix == self.session
            self.api.call("answerCallbackQuery", callback_query_id=query["id"],
                          text="Received" if current else "Old session. Send /start.")
            if not current:
                return
            if not key.startswith("/"):
                return self.respond(self.chat.message("interactive", {"button_reply": {"id": key}}))
            text = key
        if text.split(" ")[0] in ("/start", "/help"):
            self.send("Namaskara! GST Saathi · Private demo\n\nTry /bill2 and confirm it, then /oct and /report. "
                      "Use /nov to check for later matches.\n\n/bill1 to /bill7 · Sample purchases\n"
                      "/activity · Follow-ups\n/voice · Kannada greeting\n\n"
                      "Use sample files only. Send original PNGs as files. No live GST filing or reminders.",
                      [("Try a purchase bill", "/bill2"), ("Load October GSTR-2B", "/oct"),
                       ("October report", "/report"), ("Kannada voice note", "/voice")])
            return
        if text == "/voice":
            return self.api.call("sendVoice", chat_id=sender, audio=(UI / "welcome.ogg").read_bytes())
        if text in self.files:
            path = self.files[text]
            replies = self.chat.upload(path.name, path.read_bytes())
        elif "document" in msg:
            doc = msg["document"]
            name = doc.get("file_name", "")
            if doc.get("file_size", 0) > 8_000_000 or Path(name).suffix.lower() not in (".png", ".json"):
                return self.send("Use an original demo PNG or sample GSTR-2B JSON under 8 MB.")
            replies = self.chat.upload(name, self.api.download(doc["file_id"]))
        elif text:
            command = {"/report": "report 2026-10", "/activity": "activity"}.get(text, text)
            if command.lower().startswith("remind "):
                return self.send("Scheduled reminders are off in this demo.")
            replies = self.chat.message("text", {"body": command[:500]})
        else:
            return self.send("Use /bill2 or attach an original sample PNG as a file. Photos may be compressed.")
        self.respond(replies)


def main():
    token = dotenv_values(HERE / ".env", interpolate=False).get("TELEGRAM_BOT_TOKEN") or ""
    if not re.fullmatch(r"[0-9]+:[\w-]+", token):
        raise SystemExit("Set TELEGRAM_BOT_TOKEN in Whatsapp/.env.")
    api = Telegram(token)
    chat = Chat(sample_only=True)
    try:
        username = api.call("getMe")["username"]
        if api.call("getWebhookInfo")["url"]:
            raise SystemExit("An existing webhook is active. No changes made.")
        bot = Bot(api, chat, secrets.token_urlsafe(18))
        print(f"https://t.me/{username}?start={bot.code}", flush=True)
        offset = 0
        while True:
            try:
                updates = api.call("getUpdates", timeout=25, offset=offset,
                                   allowed_updates=["message", "callback_query"])
                for item in updates:
                    offset = item["update_id"] + 1
                    bot.handle(item)
                    print("Processed" if bot.owner else "Waiting for pairing", flush=True)
            except (httpx.HTTPError, RuntimeError, ValueError, KeyError) as exc:
                print(str(exc) if type(exc) is RuntimeError else type(exc).__name__, flush=True)
                time.sleep(4)
    finally:
        api.client.close()
        chat.engine.dispose()
        chat.folder.cleanup()


if __name__ == "__main__":
    try:
        main()
    except httpx.HTTPError:
        raise SystemExit("Telegram unavailable. Check your internet connection.") from None
