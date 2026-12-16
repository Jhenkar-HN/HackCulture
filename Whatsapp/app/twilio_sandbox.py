"""Inbound-only Twilio trial. Run separately from the Meta worker."""
import json
from datetime import date
from urllib.parse import parse_qsl

from dotenv import dotenv_values
from fastapi import FastAPI, HTTPException, Request, Response
from twilio.request_validator import RequestValidator

from .db import database, transaction
from .flow import route


def create_app(path="data/twilio-sandbox.sqlite3", env=".env"):
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    engine = database(path)
    app.state.engine = engine
    with transaction(engine) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS receipts(
            sid TEXT PRIMARY KEY, received TEXT DEFAULT CURRENT_TIMESTAMP,
            kind TEXT, preview TEXT)""")

    @app.get("/health")
    def health():
        return {"status": "ok"}

    @app.post("/twilio/whatsapp")
    async def receive(request: Request):
        signature = request.headers.get("X-Twilio-Signature")
        if not signature or request.url.query:
            raise HTTPException(403)
        if request.headers.get("content-type", "").split(";")[0] != "application/x-www-form-urlencoded":
            raise HTTPException(415)
        body = bytearray()
        async for chunk in request.stream():
            if len(body) + len(chunk) > 65536:
                raise HTTPException(413)
            body.extend(chunk)
        try:
            pairs = parse_qsl(body.decode(), keep_blank_values=True, max_num_fields=128)
        except ValueError:
            raise HTTPException(400) from None
        form = dict(pairs)
        if len(form) != len(pairs) or not form.get("MessageSid"):
            raise HTTPException(400)
        cfg = dotenv_values(env, interpolate=False)
        token = cfg.get("TWILIO_AUTH_TOKEN")
        url = cfg.get("TWILIO_WEBHOOK_URL")
        if not token or not url:
            raise HTTPException(503)
        if not RequestValidator(token).validate(url, form, signature):
            raise HTTPException(403)
        for field, key in (("AccountSid", "TWILIO_ACCOUNT_SID"), ("From", "TWILIO_TESTER"),
                           ("To", "TWILIO_SANDBOX")):
            if not cfg.get(key) or form.get(field) != cfg[key]:
                raise HTTPException(403)
        with transaction(engine) as db:
            sid = form["MessageSid"]
            if db.execute("SELECT 1 FROM receipts WHERE sid=?", (sid,)).fetchone():
                return Response(status_code=204)
            media = form.get("NumMedia", "0") != "0"
            preview = []
            if not media:
                msg = {"type": "text", "text": {"body": form.get("Body", "")}}
                owner = form["From"].removeprefix("whatsapp:+")
                preview = list(route(db, owner, msg, None, None, date.today()))
            db.execute("INSERT INTO receipts(sid,kind,preview) VALUES(?,?,?)",
                       (sid, "media" if media else "text", json.dumps(preview, ensure_ascii=False)))
        return Response(status_code=204)

    return app
