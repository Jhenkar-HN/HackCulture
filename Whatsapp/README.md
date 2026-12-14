# GST Saathi · WhatsApp backend

Jhenkar’s prototype service receives Meta webhooks, confirms purchase bills with the owner, delivers reconciliation reports and Kannada voice summaries, and records each supplier follow-up. It uses FastAPI, a SQLAlchemy-managed SQLite database, and one background worker. The offline tests exercise the same webhook and router as the live service.

## Run the local checks

From the Whatsapp folder in PowerShell, using Python 3.12:

```powershell
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\.venv\Scripts\python -m unittest discover -s tests -v
```

Tests use temporary databases, constructed invoice data, and a simulated Meta transport. They require no credentials or test recipients.

## Connect your test number

1. Copy `.env.example` to `.env`. Fill in your own random webhook verification token, Meta app secret, WhatsApp phone number ID, access token, and Graph API version from the Meta app dashboard. Use a system-user token with access to the WhatsApp account for deployment. Check its permissions and expiry in Meta.
2. Add and verify each team phone as a recipient of the Meta test number. Start the service from this directory with the command below. For a local phone test, expose port 8000 through an HTTPS tunnel.
3. Set the Meta webhook callback to `https://YOUR-HOST/webhook`, enter the same verification token, and subscribe the WhatsApp Business Account to the **messages** field. Send a text from a team phone and check for the help reply.
4. Add `GEMINI_API_KEY` to `.env`. For a demo, send a bill photo, confirm it, send that month's GSTR-2B JSON file, then type `report 2026-10`. A bare `report` uses the current month in India.

```powershell
Copy-Item .env.example .env
# Fill in .env before starting the server.
.\.venv\Scripts\python -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --workers 1
```

## What the owner sees

- A bill photo produces a confirmation with the supplier GSTIN, bill number, date, taxable value, three taxes, and total. **No, retake** discards the pending bill. Sending the same confirmed photo again leaves the register unchanged.
- A report shows matched credit, credit at risk, and amounts to check. Rows with the same financial-year match key count once. Missing bills open an IMS question. **Yes** routes the bill to IMS review, **Not sure** flags it for the CA, and **No** opens a draft for approval. Known quarterly suppliers enter a waiting state.
- To register a supplier, send `supplier GSTIN INTERNATIONAL_NUMBER monthly` with the actual values. Use `quarterly` or `unknown` as appropriate. The contact belongs to the owner who entered it.
- Approving the draft opens a WhatsApp link. The owner presses Send in the supplier chat, returns to the bot, and taps **Yes, sent**. **Skip** and **Not yet** leave the item open. All Cloud API replies go to the owner.
- Newer imported statements trigger a re-check on a report or during the daily job. A tax difference up to ₹1 resolves the bill. A larger difference leaves it open for review. Two distinct newer statements without a match escalate the bill. The daily job saves status changes for the owner’s next interaction. Send `activity` for the latest 12 actions.

## Modules

`TEAM_MODULE=app.integration` (the default) loads:

| Module | What it provides |
| --- | --- |
| `app/extraction.py` | `extract_invoice(image_bytes)` using Gemini (`GEMINI_API_KEY`), `validate_gstin` |
| `app/reconciliation.py` | `load_gstr2b`, `reconcile`, `due_reminders` |
| `app/voice.py` | `summary_text`, `text_to_voice` (Kannada, Ogg/Opus) |
| `app/flow.py` | Conversation, approvals and follow-up states |

Owners load a month by sending the GSTR-2B JSON file in the chat. It can also be loaded on the server:

```powershell
.\.venv\Scripts\python -m app.reconciliation 91XXXXXXXXXX path\to\gstr2b.json
```

`remind on` opts an owner into GSTR-1 (11th) and GSTR-3B (20th) reminders.

## Reminders and hosting

In WhatsApp Manager, submit a utility template for review with a single body parameter, for example **Your requested GST reminder for {{1}} is ready. Open GST Saathi to review your records.** Supply an example value such as **November GSTR-1**. After approval, set `REMINDER_TEMPLATE` and its exact `REMINDER_LANGUAGE`. The scheduler queues opted-in reminders once per owner, reminder key and day, using the approved template.

Deploy the included Dockerfile as one always-on instance. Set the environment variables as host secrets and mount a persistent volume at `/data`. Run one worker. Use `/health` as the HTTP health check. Restart once and confirm the same phone can still see its activity. A sleeping instance delays daily work until it wakes.

Webhook signatures are checked before intake. Accepted messages and outgoing replies are stored durably. Replayed webhook IDs do not repeat business actions. Failed sends retry with backoff. An interrupted connection after Meta accepts a send can produce a duplicate reply. Logs report the queue and retry count without including bill contents. Upload real shop data only with permission.

[Meta WhatsApp Cloud API collection](https://www.postman.com/meta/whatsapp-business-platform/documentation/wlk6lh4/whatsapp-cloud-api)
