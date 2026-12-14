import asyncio
import hashlib
import hmac
import importlib
import json
import logging
import os
import time
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import PlainTextResponse

from .db import database, transaction
from .flow import REPORT_WORDS, route
from .jobs import recheck, reminders
from .whatsapp import WhatsApp, text

IST = timezone(timedelta(hours=5, minutes=30))
logger = logging.getLogger(__name__)


def enqueue(db, source, owner, reply):
    audio = isinstance(reply, bytes)
    db.execute("INSERT INTO outbox(source,business_phone,payload,audio) VALUES (?,?,?,?)",
               (source, owner, json.dumps({} if audio else reply), reply if audio else None))


def work(engine, api, team, now):
    today = datetime.fromtimestamp(now, IST).date()
    with transaction(engine) as db:
        item = db.execute("""SELECT * FROM inbox WHERE body IS NOT NULL AND retry_at<=?
                             ORDER BY rowid LIMIT 1""", (now,)).fetchone()
        if item:
            db.execute("SAVEPOINT route")
            try:
                owner = item["business_phone"]
                message = json.loads(item["body"])
                for row in db.execute("SELECT body FROM owner_updates WHERE business_phone=? ORDER BY id", (owner,)):
                    enqueue(db, item["id"], owner, text(row[0]))
                db.execute("DELETE FROM owner_updates WHERE business_phone=?", (owner,))
                if message["type"] == "text" and message["text"]["body"].strip().lower().startswith(REPORT_WORDS):
                    for update in recheck(db, owner):
                        enqueue(db, item["id"], owner, text(update))
                for reply in route(db, owner, message, api, team, today):
                    enqueue(db, item["id"], owner, reply)
                db.execute("UPDATE inbox SET body=NULL WHERE id=?", (item["id"],))
            except Exception as err:
                db.execute("ROLLBACK TO route")
                retry(db, "inbox", item, now, err)
    with transaction(engine) as db:
        item = db.execute("""SELECT * FROM outbox AS o WHERE delivered=0 AND retry_at<=? AND NOT EXISTS
             (SELECT 1 FROM outbox p WHERE p.source=o.source AND p.id<o.id AND p.delivered=0)
             ORDER BY id LIMIT 1""", (now,)).fetchone()
        if item:
            try:
                api.send(item["business_phone"], json.loads(item["payload"]), item["audio"])
                db.execute("UPDATE outbox SET delivered=1,audio=NULL,payload='{}' WHERE id=?", (item["id"],))
            except Exception as err:
                retry(db, "outbox", item, now, err)
    return bool(item)


def retry(db, table, item, now, err):
    # Avoid logging message contents, phone numbers, media URLs or credentials.
    logger.warning("%s processing failed (%s), attempt %d", table, type(err).__name__, item["attempts"] + 1)
    delay = min(3600, 2 ** min(item["attempts"] + 1, 12))
    db.execute(f"UPDATE {table} SET attempts=attempts+1,retry_at=? WHERE id=?", (now + delay, item["id"]))


def daily(engine, team, now):
    today = datetime.fromtimestamp(now, IST).date()
    with transaction(engine) as db:
        for (owner,) in db.execute("SELECT DISTINCT business_phone FROM followups").fetchall():
            for update in recheck(db, owner):
                db.execute("INSERT INTO owner_updates(business_phone,body) VALUES (?,?)", (owner, update))
        reminders(db, team, today, enqueue)


def create_app(engine=None, api=None, team=None, run_worker=True):
    @asynccontextmanager
    async def lifespan(app):
        nonlocal engine, api, team
        load_dotenv()
        for name in ("META_APP_SECRET", "WA_VERIFY_TOKEN", "WA_PHONE_NUMBER_ID"):
            if not os.getenv(name):
                raise RuntimeError(f"Set {name} before starting the webhook")
        engine = engine or database(os.getenv("DATABASE_PATH", "data/gst-saathi.sqlite3"))
        api = api or WhatsApp()
        team = team or importlib.import_module(os.getenv("TEAM_MODULE") or "app.integration")
        stop = asyncio.Event()

        async def worker():
            last_day = None
            while not stop.is_set():
                now = int(time.time())
                today = datetime.fromtimestamp(now, IST).date()
                try:
                    active = await asyncio.to_thread(work, engine, api, team, now)
                    if last_day != today:
                        await asyncio.to_thread(daily, engine, team, now)
                        last_day = today
                    if active:
                        continue
                except Exception as err:
                    logger.error("Worker failed (%s)", type(err).__name__)
                try:
                    await asyncio.wait_for(stop.wait(), timeout=1)
                except TimeoutError:
                    pass

        task = asyncio.create_task(worker()) if run_worker else None
        try:
            yield
        finally:
            stop.set()
            if task:
                await task
            if isinstance(api, WhatsApp):
                api.client.close()

    app = FastAPI(title="GST Saathi WhatsApp", lifespan=lifespan)

    @app.get("/health")
    def health():
        with engine.connect() as conn:
            conn.exec_driver_sql("SELECT 1")
        return {"status": "ok"}

    @app.get("/webhook", response_class=PlainTextResponse)
    def verify(request: Request):
        q = request.query_params
        if q.get("hub.mode") != "subscribe" or not hmac.compare_digest(
                q.get("hub.verify_token","").encode(), os.environ["WA_VERIFY_TOKEN"].encode()):
            raise HTTPException(403)
        return q.get("hub.challenge", "")

    @app.post("/webhook")
    async def webhook(request: Request):
        raw = await request.body()
        signature = hmac.new(os.environ["META_APP_SECRET"].encode(), raw, hashlib.sha256).hexdigest()
        if not hmac.compare_digest(request.headers.get("X-Hub-Signature-256","").encode(),
                                   ("sha256=" + signature).encode()):
            raise HTTPException(403)
        try:
            body = json.loads(raw)
        except ValueError:
            raise HTTPException(400, "Invalid JSON")
        def accept():
            with transaction(engine) as db:
                for entry in body.get("entry", []):
                    for change in entry.get("changes", []):
                        value = change.get("value", {})
                        if value.get("metadata", {}).get("phone_number_id") != os.environ["WA_PHONE_NUMBER_ID"]:
                            continue
                        for message in value.get("messages", []):
                            db.execute("INSERT OR IGNORE INTO inbox(id,business_phone,body) VALUES (?,?,?)",
                                       (message["id"], message["from"], json.dumps(message)))
        if body.get("object") == "whatsapp_business_account":
            await asyncio.to_thread(accept)
        return {"status": "ok"}

    return app


app = create_app()
