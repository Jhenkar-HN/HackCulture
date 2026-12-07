import os
import unittest
from unittest.mock import patch

import httpx

from app.whatsapp import WhatsApp


class TransportTest(unittest.TestCase):
    def test_media_download_and_voice_upload(self):
        calls = []

        def respond(request):
            calls.append(request)
            if request.url.path.endswith("/messages"):
                self.assertIn(b'"voice":true', request.content.replace(b" ", b""))
                return httpx.Response(200, json={"messages":[{"id":"wamid.1"}]})
            if request.url.path.endswith("/media"):
                self.assertIn(b"audio/ogg",request.content)
                return httpx.Response(200, json={"id":"123"})
            if request.url.host == "lookaside.fbsbx.com":
                return httpx.Response(200, content=b"photo")
            return httpx.Response(200, json={"url":"https://lookaside.fbsbx.com/test"})

        with patch.dict(os.environ, WA_GRAPH_VERSION="v23.0", WA_ACCESS_TOKEN="test", WA_PHONE_NUMBER_ID="42"):
            api = WhatsApp()
        api.client.close()
        with httpx.Client(transport=httpx.MockTransport(respond)) as api.client:
            self.assertEqual(api.download("123"), b"photo")
            api.send("910000000001", {}, b"OggS-fixture")
        self.assertEqual(len(calls),4)
