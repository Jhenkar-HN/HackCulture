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
4. Connect the team adapter below. For a demo, send a bill photo, confirm it, then request the month that contains the test statement, for example `report 2026-10`. A bare `report` uses the current month in India.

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

## Connect the team’s modules

Set `TEAM_MODULE` to an importable Python module, for example `app.integration`. Put the adapter inside `app/` so it ships in the image. Export the following hooks from the adapter. The database argument is the current SQLite connection. Use it for shared writes without committing or opening a second writer.

| Hook | Contract |
| --- | --- |
| Chethan · `extract_invoice(image_bytes)` | Return supplier_gstin, supplier_name, invoice_no, invoice_date (ISO), taxable_value, cgst, sgst, igst, and total. Return an empty result for an unreadable bill. Export `validate_gstin(gstin)` to apply the extractor’s validation. |
| Rohith · `reconcile(db, owner, period)` | Return a list of dicts with status, itc_amount, match_key and invoice_id for book entries. Use `app.team.match_key` for GSTIN, normalized invoice number and financial year. Persist/import separately or wrap the team’s reconciliation function here. The supplied `app.team.reconcile` reads published rows from `recon_results`. Re-export it when using that approach. |
| Rohith · statement imports | In one transaction, replace the owner/period’s `gstr2b_entries` and record the completed import in `statement_periods`, even for an empty statement. Use ISO invoice dates, uppercase GSTIN and YYYY-MM periods. Publish results for confirmed invoices only. Report publication should replace prior results for that owner/period. |
| Stephen · `summary_text(rows, "kn")`, `text_to_voice(words, "kn")` | The input has one row per match key with its current status. Return Kannada text and Ogg/Opus bytes respectively. Text is the fallback when no usable voice is available. Test playback on a real phone. |
| Rohith · `due_reminders(today)` | Return items with business_phone, a stable reminder key in `key`, short display text in `body`, and `opted_in=True` for owners who requested reminders. The scheduler uses the India calendar date. |

The default adapter reads stored reconciliation results. Live OCR, GSTR-2B parsing, due dates, and speech synthesis come from the respective teammates. The tests show how a missing invoice moves through the integration.

## Reminders and hosting

In WhatsApp Manager, submit a utility template for review with a single body parameter, for example **Your requested GST reminder for {{1}} is ready. Open GST Saathi to review your records.** Supply an example value such as **November GSTR-1**. After approval, set `REMINDER_TEMPLATE` and its exact `REMINDER_LANGUAGE`. The scheduler queues opted-in reminders once per owner, reminder key and day, using the approved template.

Deploy the included Dockerfile as one always-on instance. Set the environment variables as host secrets and mount a persistent volume at `/data`. Run one worker. Use `/health` as the HTTP health check. Restart once and confirm the same phone can still see its activity. A sleeping instance delays daily work until it wakes.

Webhook signatures are checked before intake. Accepted messages and outgoing replies are stored durably. Replayed webhook IDs do not repeat business actions. Failed sends retry with backoff. An interrupted connection after Meta accepts a send can produce a duplicate reply. Logs report the queue and retry count without including bill contents. Upload real shop data only with permission.

[Meta WhatsApp Cloud API collection](https://www.postman.com/meta/whatsapp-business-platform/documentation/wlk6lh4/whatsapp-cloud-api)
