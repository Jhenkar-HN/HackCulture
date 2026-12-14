"""Local chat simulator. The real message router and database, with the browser standing in for WhatsApp.

    python demo.py            then open http://127.0.0.1:8010

With GEMINI_API_KEY set, bills are read by the model. Without it the simulator runs in sample mode:
only the bundled sample bills are recognised, using their known values. No AI reading happens.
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

    def __init__(self):
        self.media, self.sent, self.seq = {}, [], 0
        self.folder = tempfile.TemporaryDirectory()
        self.engine = database(Path(self.folder.name) / "demo.db")
        self.sample_mode = not os.getenv("GEMINI_API_KEY")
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
        media_id = str(len(self.media) + 1)
        self.media[media_id] = data
        lower = name.lower()
        if lower.endswith((".json", ".pdf")):
            mime = "application/json" if lower.endswith(".json") else "application/pdf"
            return self.message("document", {"id": media_id, "filename": name, "mime_type": mime})
        return self.message("image", {"id": media_id})


PAGE = """<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>GST Saathi simulator</title>
<style>
body{margin:0;font:15px/1.4 system-ui,sans-serif;background:#0F2E2A;display:flex;justify-content:center}
main{width:min(440px,100%);height:100vh;display:flex;flex-direction:column;background:#EDE8DC}
header{background:#0F2E2A;color:#fff;padding:10px 14px}header small{display:block;color:#F2A65A}
#log{flex:1;overflow-y:auto;padding:12px;display:flex;flex-direction:column;gap:8px}
.m{max-width:85%;padding:8px 11px;border-radius:10px;background:#fff;white-space:pre-wrap;overflow-wrap:anywhere}
.me{align-self:flex-end;background:#d9fdd3}.m img{max-width:220px;display:block}
.m button{display:block;width:100%;margin-top:6px;border:0;border-top:1px solid #ddd;background:none;
color:#B4581A;font-weight:600;padding:7px;cursor:pointer}
footer{padding:8px;background:#F7F5EF;display:flex;flex-direction:column;gap:6px}
.row{display:flex;gap:6px;flex-wrap:wrap}.row button,label{border:1px solid #cbb;background:#fff;border-radius:14px;
padding:5px 10px;cursor:pointer;font:13px system-ui}
form{display:flex;gap:6px}input[type=text]{flex:1;padding:9px;border-radius:18px;border:1px solid #ccc}
form button{border:0;background:#0F2E2A;color:#fff;border-radius:18px;padding:0 16px}
</style>
<main><header><b>GST Saathi</b><small id="mode"></small></header><div id="log"></div>
<footer><div class="row" id="samples"></div>
<div class="row"><label>Attach file<input id="file" type="file" hidden accept="image/*,.pdf,.json"></label></div>
<form id="form"><input id="text" type="text" placeholder="report 2026-10" autocomplete="off"><button>Send</button></form>
</footer></main>
<script>
const log = document.getElementById('log');
function bubble(cls){const d=document.createElement('div');d.className='m '+cls;log.append(d);return d}
function linked(node,text){text.split(/(https:\\/\\/wa\\.me\\/\\S+)/).forEach(part=>{
  if(part.startsWith('https://wa.me/')){const a=document.createElement('a');a.href=part;a.target='_blank';
    a.textContent='Open supplier chat (wa.me link)';node.append(a)}else node.append(part)})}
function show(replies){for(const r of replies){const d=bubble('');
  if(r.audio){const a=document.createElement('audio');a.controls=true;a.src='data:audio/ogg;base64,'+r.audio;
    d.append('Voice note',document.createElement('br'),a)}
  else if(r.type==='interactive'){linked(d,r.interactive.body.text);
    for(const b of r.interactive.action.buttons){const x=document.createElement('button');x.textContent=b.reply.title;
      x.onclick=()=>say(b.reply.title,'/button',{id:b.reply.id});d.append(x)}}
  else linked(d,r.text?r.text.body:JSON.stringify(r))}
  log.scrollTop=log.scrollHeight}
async function post(url,options){const res=await fetch(url,{method:'POST',...options});
  if(!res.ok){bubble('').textContent='Simulator error '+res.status;return}show((await res.json()).replies)}
function say(label,url,body){bubble('me').textContent=label;log.scrollTop=log.scrollHeight;
  return post(url,{headers:{'Content-Type':'application/json'},body:JSON.stringify(body)})}
function sendBlob(name,blob){const d=bubble('me');
  if(blob.type.startsWith('image/')){const i=new Image();i.src=URL.createObjectURL(blob);
    i.onload=()=>log.scrollTop=log.scrollHeight;d.append(i)}else d.textContent='File: '+name;
  return post('/upload?name='+encodeURIComponent(name),{body:blob})}
async function sample(path){const res=await fetch('/sample/'+path);return sendBlob(path.split('/').pop(),await res.blob())}
document.getElementById('file').onchange=e=>{const f=e.target.files[0];if(f)sendBlob(f.name,f);e.target.value=''};
document.getElementById('form').onsubmit=e=>{e.preventDefault();const box=document.getElementById('text');
  const value=box.value.trim();if(!value)return;box.value='';say(value,'/text',{body:value})};
fetch('/info').then(r=>r.json()).then(info=>{
  document.getElementById('mode').textContent='Local simulator · '+(info.sample_mode?
    'sample mode: constructed bills, no AI reading':'bills read by Gemini');
  for(const name of info.samples){const b=document.createElement('button');b.textContent=name.label;
    b.onclick=()=>sample(name.path);document.getElementById('samples').append(b)}});
</script>"""


def create_demo(chat=None):
    chat = chat or Chat()
    app = FastAPI(title="GST Saathi simulator")

    def samples():
        bills = [{"label": f"Bill {path.stem[:2]}", "path": f"invoices/{path.name}"}
                 for path in sorted((SAMPLES / "invoices").glob("*.png"))]
        statements = [{"label": f"2B {path.stem[-7:]}", "path": path.name}
                      for path in sorted(SAMPLES.glob("gstr2b_*.json"))]
        return bills + statements

    # Handlers are async so that uploads and the database are only ever touched one message at a time.
    @app.get("/", response_class=HTMLResponse)
    async def page():
        return PAGE

    @app.get("/info")
    async def info():
        return {"sample_mode": chat.sample_mode, "samples": samples()}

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
