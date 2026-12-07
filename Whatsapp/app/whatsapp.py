import os
import re

import httpx


def text(body):
    return {"type": "text", "text": {"body": body}}


def buttons(body, choices):
    return {"type": "interactive", "interactive": {"type": "button", "body": {"text": body},
            "action": {"buttons": [{"type": "reply", "reply": {"id": key, "title": title}}
                                   for key, title in choices]}}}


class WhatsApp:
    def __init__(self):
        version = os.environ["WA_GRAPH_VERSION"]
        if not re.fullmatch(r"v\d+\.\d+", version):
            raise ValueError("Set WA_GRAPH_VERSION to the version in your Meta app.")
        self.base = f"https://graph.facebook.com/{version}"
        self.phone_id = os.environ["WA_PHONE_NUMBER_ID"]
        self.client = httpx.Client(headers={"Authorization": "Bearer " + os.environ["WA_ACCESS_TOKEN"]},
                                   timeout=15)

    def download(self, media_id):
        if not str(media_id).isdigit():
            raise ValueError("Invalid WhatsApp media ID")
        metadata = self.client.get(f"{self.base}/{media_id}", params={"phone_number_id": self.phone_id})
        metadata.raise_for_status()
        url = httpx.URL(metadata.json()["url"])
        if url.scheme != "https" or url.host != "lookaside.fbsbx.com":
            raise ValueError("Unexpected WhatsApp media host")
        media = self.client.get(url)
        media.raise_for_status()
        return media.content

    def send(self, owner, payload, audio=None):
        if audio is not None:
            upload = self.client.post(f"{self.base}/{self.phone_id}/media",
                data={"messaging_product": "whatsapp"},
                files={"file": ("summary.ogg", audio, "audio/ogg")})
            upload.raise_for_status()
            payload = {"type": "audio", "audio": {"id": upload.json()["id"], "voice": True}}
        response = self.client.post(f"{self.base}/{self.phone_id}/messages",
            json={"messaging_product": "whatsapp", "to": owner, **payload})
        response.raise_for_status()
