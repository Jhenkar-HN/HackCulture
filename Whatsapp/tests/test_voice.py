import io
import math
import struct
import unittest
import wave
from unittest.mock import patch

from app import integration
from app.voice import summary_text, text_to_voice, to_ogg_opus


def tone_wav(seconds=1.0, rate=22050):
    out = io.BytesIO()
    with wave.open(out, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(b"".join(struct.pack("<h", int(8000 * math.sin(2 * math.pi * 440 * i / rate)))
                               for i in range(int(seconds * rate))))
    return out.getvalue()


ROWS = [
    {"status": "matched", "itc_amount": 180},
    {"status": "matched", "itc_amount": "90.50"},
    {"status": "missing_in_2b", "itc_amount": 1180},
    {"status": "value_mismatch", "itc_amount": 45},
    {"status": "duplicate", "itc_amount": 10},
]


class SummaryTextTest(unittest.TestCase):
    def test_money_meter_in_kannada(self):
        words = summary_text(ROWS, "kn")
        self.assertIn("ಸುರಕ್ಷಿತ ಕ್ರೆಡಿಟ್: 271 ರೂಪಾಯಿ", words)
        self.assertIn("ಅಪಾಯದಲ್ಲಿರುವ ಕ್ರೆಡಿಟ್: 1,180 ರೂಪಾಯಿ", words)
        self.assertIn("ಪರಿಶೀಲಿಸಬೇಕಾದ ಮೊತ್ತ: 55 ರೂಪಾಯಿ", words)
        self.assertIn("ಒಂದು ಬಿಲ್", words)

    def test_english_and_edge_cases(self):
        self.assertEqual(summary_text([], "en"), "Your GST report. There are no bills for this month.")
        self.assertIn("All your credit is safe.", summary_text(ROWS[:2], "en"))
        self.assertIn("2 bills are not in GSTR-2B.", summary_text(ROWS[2:3] * 2, "en"))
        with self.assertRaises(ValueError):
            summary_text(ROWS, "xx")


class VoiceTest(unittest.TestCase):
    def assertVoiceNote(self, audio):
        # The same check flow.report applies before sending a voice note.
        self.assertTrue(audio.startswith(b"OggS"))
        self.assertIn(b"OpusHead", audio[:128])

    def test_conversion_to_ogg_opus(self):
        self.assertVoiceNote(to_ogg_opus(tone_wav()))

    def test_text_to_voice_uses_tts_output(self):
        class FakeTTS:
            def __init__(self, words, lang, timeout):
                self.lang = lang

            def write_to_fp(self, fp):
                fp.write(tone_wav(0.3))

        with patch("gtts.gTTS", FakeTTS):
            self.assertVoiceNote(text_to_voice("ನಮಸ್ಕಾರ", "kn"))

    def test_failure_becomes_runtime_error_for_text_fallback(self):
        with patch("gtts.gTTS", side_effect=OSError("offline")), self.assertRaises(RuntimeError):
            text_to_voice("ನಮಸ್ಕಾರ", "kn")

    def test_adapter_exports_hooks(self):
        for name in ("reconcile", "match_key", "summary_text", "text_to_voice"):
            self.assertTrue(callable(getattr(integration, name)))


if __name__ == "__main__":
    unittest.main()
