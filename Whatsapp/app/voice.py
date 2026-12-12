"""Stephen's hooks: Kannada money-meter summary and the WhatsApp voice note."""
import io
from decimal import ROUND_HALF_UP, Decimal

SAFE, RISK = "matched", "missing_in_2b"  # every other status counts as "needs checking", as in flow.report

PHRASES = {
    "kn": {
        "intro": "ನಿಮ್ಮ ಜಿಎಸ್‌ಟಿ ವರದಿ.",
        "safe": "ಸುರಕ್ಷಿತ ಕ್ರೆಡಿಟ್: {} ರೂಪಾಯಿ.",
        "risk": "ಅಪಾಯದಲ್ಲಿರುವ ಕ್ರೆಡಿಟ್: {} ರೂಪಾಯಿ.",
        "check": "ಪರಿಶೀಲಿಸಬೇಕಾದ ಮೊತ್ತ: {} ರೂಪಾಯಿ.",
        "missing_one": "ಒಂದು ಬಿಲ್ ಜಿಎಸ್‌ಟಿಆರ್ ಟು ಬಿ ಯಲ್ಲಿ ಇಲ್ಲ.",
        "missing_many": "{} ಬಿಲ್‌ಗಳು ಜಿಎಸ್‌ಟಿಆರ್ ಟು ಬಿ ಯಲ್ಲಿ ಇಲ್ಲ.",
        "next": "ಮುಂದಿನ ಹೆಜ್ಜೆಗಾಗಿ ಮೇಲಿನ ಸಂದೇಶ ನೋಡಿ.",
        "all_safe": "ಎಲ್ಲಾ ಕ್ರೆಡಿಟ್ ಸುರಕ್ಷಿತವಾಗಿದೆ.",
        "empty": "ಈ ತಿಂಗಳಿಗೆ ಯಾವುದೇ ಬಿಲ್ ಇಲ್ಲ.",
    },
    "en": {
        "intro": "Your GST report.",
        "safe": "Safe credit: {} rupees.",
        "risk": "Credit at risk: {} rupees.",
        "check": "Needs checking: {} rupees.",
        "missing_one": "One bill is not in GSTR-2B.",
        "missing_many": "{} bills are not in GSTR-2B.",
        "next": "See the message above for the next step.",
        "all_safe": "All your credit is safe.",
        "empty": "There are no bills for this month.",
    },
}


def _rupees(amount):
    return f"{amount.quantize(Decimal(1), rounding=ROUND_HALF_UP):,}"


def money_meter(rows):
    """Totals per bucket; each row is already one match key, so duplicates count once."""
    totals = dict.fromkeys(("safe", "risk", "check"), Decimal(0))
    missing = 0
    for row in rows:
        amount = Decimal(str(row.get("itc_amount") or 0))
        status = row.get("status")
        bucket = "safe" if status == SAFE else "risk" if status == RISK else "check"
        totals[bucket] += amount
        missing += status == RISK
    return totals, missing


def summary_text(rows, lang="kn"):
    if lang not in PHRASES:
        raise ValueError(f"Unsupported summary language: {lang}")
    say = PHRASES[lang]
    if not rows:
        return " ".join((say["intro"], say["empty"]))
    totals, missing = money_meter(rows)
    parts = [say["intro"], say["safe"].format(_rupees(totals["safe"])),
             say["risk"].format(_rupees(totals["risk"])), say["check"].format(_rupees(totals["check"]))]
    if missing:
        parts.append(say["missing_one"] if missing == 1 else say["missing_many"].format(missing))
    if missing or totals["check"]:
        parts.append(say["next"])
    else:
        parts.append(say["all_safe"])
    return " ".join(parts)


def to_ogg_opus(audio_bytes):
    """Convert any audio FFmpeg can read (MP3, WAV...) to mono 48 kHz Ogg/Opus for a WhatsApp voice note."""
    import av

    out = io.BytesIO()
    with av.open(io.BytesIO(audio_bytes)) as source, av.open(out, "w", format="ogg") as target:
        stream = target.add_stream("libopus", rate=48000, layout="mono")
        stream.bit_rate = 32000
        resampler = av.AudioResampler(format="s16", layout="mono", rate=48000)
        fifo = av.AudioFifo()
        for frame in source.decode(audio=0):
            for chunk in resampler.resample(frame):
                fifo.write(chunk)
            while (chunk := fifo.read(960)) is not None:
                target.mux(stream.encode(chunk))
        for chunk in resampler.resample(None):
            fifo.write(chunk)
        while (chunk := fifo.read(960, partial=True)) is not None:
            target.mux(stream.encode(chunk))
        target.mux(stream.encode(None))
    return out.getvalue()


def text_to_voice(words, lang="kn"):
    """Speak the summary with Google Translate's TTS. Any failure raises RuntimeError so the bot sends text instead."""
    try:
        from gtts import gTTS

        mp3 = io.BytesIO()
        gTTS(words, lang=lang, timeout=15).write_to_fp(mp3)
        return to_ogg_opus(mp3.getvalue())
    except Exception as error:  # network, quota, unsupported language or decode failure
        raise RuntimeError(f"Voice note failed: {error}") from error
