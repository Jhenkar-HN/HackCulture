"""Local chat simulator. The real message router and database, with the browser standing in for WhatsApp.

    python demo.py            then open http://127.0.0.1:8010

Sample mode is the default. Set DEMO_ENABLE_GEMINI=1 and a key to opt in.
The database is temporary and every start is a clean slate.
"""
import base64
import hashlib
import json
import os
import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

import uvicorn
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse
from fastapi.staticfiles import StaticFiles
from uuid import uuid4

from app import integration
from app.db import database, transaction
from app.main import work

HERE = Path(__file__).resolve().parent
SAMPLES = HERE / "samples"
OWNER = "910000000001"


def sample_reader():
    expected = json.loads((SAMPLES / "invoices" / "expected.json").read_text(encoding="utf-8"))
    by_hash = {hashlib.sha256((SAMPLES / "invoices" / name).read_bytes()).hexdigest(): fields
               for name, fields in expected.items()}
    return lambda data: dict(by_hash.get(hashlib.sha256(data).hexdigest(), {}))


class Chat:
    """Stands in for Meta: holds uploads and collects what the bot sends."""

    def __init__(self, sample_only=False):
        self.media, self.sent, self.seq = {}, [], 0
        self.folder = tempfile.TemporaryDirectory()
        self.engine = database(Path(self.folder.name) / "demo.db")
        self.session = uuid4().hex
        self.sample_mode = sample_only or not (os.getenv("DEMO_ENABLE_GEMINI") == "1" and os.getenv("GEMINI_API_KEY"))
        hooks = {name: getattr(integration, name) for name in dir(integration) if not name.startswith("_")}
        if self.sample_mode:
            hooks["extract_invoice"] = sample_reader()
        self.team = SimpleNamespace(**hooks)

    def download(self, media_id):
        return self.media[media_id]

    def send(self, owner, payload, audio=None):
        self.sent.append({"audio": base64.b64encode(audio).decode()} if audio else payload)

    def message(self, kind, value):
        self.seq += 1
        body = {"id": str(self.seq), "from": OWNER, "type": kind, kind: value}
        self.sent = []
        with transaction(self.engine) as db:
            db.execute("INSERT INTO inbox(id,business_phone,body) VALUES (?,?,?)",
                       (body["id"], OWNER, json.dumps(body)))
        while work(self.engine, self, self.team, int(time.time())):
            pass
        return self.sent

    def upload(self, name, data):
        media_id = str(self.seq + 1)
        self.media.clear()
        self.media[media_id] = data
        lower = name.lower()
        if lower.endswith((".json", ".pdf")):
            mime = "application/json" if lower.endswith(".json") else "application/pdf"
            replies = self.message("document", {"id": media_id, "filename": name, "mime_type": mime})
        else:
            replies = self.message("image", {"id": media_id})
        if self.sample_mode and not lower.endswith(".json") and not self.team.extract_invoice(data):
            replies.append({"type": "text", "text": {"body": "Sample mode recognises only original demo bills. Choose a bundled bill or send a GSTR-2B JSON file."}})
        return replies


UI = HERE / "simulator"


def create_demo(chat=None):
    chat = chat or Chat()
    app = FastAPI(title="GST Saathi simulator")

    app.mount("/ui", StaticFiles(directory=UI), name="ui")
    expected = json.loads((SAMPLES / "invoices" / "expected.json").read_text(encoding="utf-8"))

    def samples():
        bills = [{"label": expected[path.name]["supplier_name"].removesuffix(" (sample)"),
                  "number": expected[path.name]["invoice_no"], "total": expected[path.name]["total"], "path": f"invoices/{path.name}"}
                 for path in sorted((SAMPLES / "invoices").glob("*.png"))]
        statements = [{"label": f"2B {path.stem[-7:]}", "path": path.name}
                      for path in sorted(SAMPLES.glob("gstr2b_*.json"))]
        return bills + statements

    # Handlers are async so that uploads and the database are only ever touched one message at a time.
    @app.get("/", response_class=HTMLResponse)
    async def page():
        return (UI / "index.html").read_text(encoding="utf-8")

    @app.get("/info")
    async def info():
        return {"session": chat.session, "sample_mode": chat.sample_mode, "samples": samples()}

    @app.get("/sample/{path:path}")
    async def sample(path: str):
        from fastapi.responses import FileResponse

        if path not in {item["path"] for item in samples()}:
            raise HTTPException(404)
        return FileResponse(SAMPLES / path)

    def json_only(request):
        # Stops another website from posting into the simulator without a CORS preflight.
        if request.headers.get("content-type", "").split(";")[0] != "application/json":
            raise HTTPException(415)

    @app.post("/reset")
    async def reset(request: Request):
        nonlocal chat
        json_only(request)
        previous, chat = chat, Chat()
        previous.engine.dispose()
        previous.folder.cleanup()
        return await info()

    @app.post("/text")
    async def text(request: Request):
        json_only(request)
        body = str((await request.json()).get("body", ""))[:500]
        return {"replies": chat.message("text", {"body": body})}

    @app.post("/button")
    async def button(request: Request):
        json_only(request)
        key = str((await request.json()).get("id", ""))[:40]
        return {"replies": chat.message("interactive", {"button_reply": {"id": key}})}

    @app.post("/upload")
    async def upload(request: Request, name: str = "bill.jpg"):
        origin = request.headers.get("origin")
        if origin and origin.split("//")[-1] != request.headers.get("host"):
            raise HTTPException(403)
        data = await request.body()
        if not data or len(data) > 8_000_000:
            raise HTTPException(413)
        return {"replies": chat.upload(name, data)}

    return app


if __name__ == "__main__":
    load_dotenv()
    chat = Chat()
    try:
        uvicorn.run(create_demo(chat), host="127.0.0.1", port=int(os.getenv("DEMO_PORT") or 8010))
    finally:
        chat.engine.dispose()  # Windows cannot delete the temporary database while it is open
        chat.folder.cleanup()
