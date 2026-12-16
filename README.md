# GST Saathi

[Prototype presentation](docs/GST-Saathi-Prototype.pdf) and [narrated demo](https://jhenkar-hn.github.io/HackCulture/GST-Saathi-Demo.mp4)

The walkthrough follows one invoice (₹2,700). The video shows seven sample images with two missing invoices (₹4,140). The later match for INV-7 leaves ₹1,440 open in that larger run.

A chat assistant that helps small businesses find purchase invoices missing from GSTR-2B and track input tax credit (ITC) discrepancies.
Tech4Bharat (GAVS 2026) · Theme 3, Problem Statement 3.1 · Team Notorious

[Open the guided demo](https://jhenkar-hn.github.io/HackCulture/) or [run the full simulator and private Telegram bot](Whatsapp/README.md).
The public site replays a synthetic case exported by `Whatsapp/build_walkthrough.py`. It needs no login or API key.
Telegram worked through owner approval in a private test. Twilio delivered an incoming WhatsApp message. Custom live WhatsApp replies remain unavailable.

The owner sends a photo of a purchase bill and confirms it with one tap. When the month's GSTR-2B
JSON arrives, GST Saathi shows how much credit is safe, at risk, or needs checking, reads it out in
Kannada, and works on each missing bill until it is resolved or escalated.

## How the agent works

| Step | What happens |
| --- | --- |
| Read | A Gemini model reads the bill. Code checks the GSTIN check digit and the tax arithmetic. |
| Confirm | Nothing enters the register until the owner taps Yes. |
| Reconcile | Five statuses: matched, missing in 2B, value mismatch, duplicate, not in books. |
| Check IMS | Before blaming a supplier, asks whether the bill is waiting in IMS. Quarterly filers wait. |
| Follow up | Drafts a message. The owner approves it and sends it from their own WhatsApp (wa.me link). |
| Re-check | Every newer GSTR-2B is searched. The bill is resolved, flagged, or escalated after two misses. |
| Explain | Money meter in text and as a Kannada voice note. `activity` lists what was done. |

The model only reads bills. Money totals and state changes are fixed rules, so they can be tested.

## Try it without WhatsApp or API keys

```powershell
cd Whatsapp
python -m venv .venv
.\.venv\Scripts\python -m pip install -r requirements.txt
.\.venv\Scripts\python demo.py
```

Open http://127.0.0.1:8010, choose the seven sample bills in order and tap Yes on each, send **GSTR-2B 2026-10**,
type `report 2026-10`, work through a missing bill, send **2B 2026-11**, and type `report 2026-10` again.

The simulator defaults to bundled bills. Optional extraction requires both `DEMO_ENABLE_GEMINI=1` and
`GEMINI_API_KEY` and may incur charges. Generating report voice notes needs internet access.

## Checks

```powershell
.\.venv\Scripts\python -m unittest discover -s tests
.\.venv\Scripts\python evaluate.py recon
```

`recon` reports 6 of 6 planted errors caught with no false alarms. This is **constructed data**.
To measure bill reading on real photos: `python evaluate.py reading <folder>`.

## Status

Built and tested offline: confirmation flow, GSTR-2B upload, reconciliation, follow-ups, re-checks,
reminders, Kannada summary, webhook security and retries.

Checked with a live Gemini key: 56 of 56 fields read correctly on the 7 sample bills, which are clean
computer-drawn images.

Stress test on one sample bill made worse on purpose (constructed, not real photos): mild blur, dark,
tilted on a table, noisy and heavily compressed copies were read correctly. Strong blur and a non-bill were
refused with a request for a clearer photo. A wrong GSTIN and an altered total were flagged to the owner.
The Docker image builds, boots, serves `/health`, keeps its database across a restart and refuses unsigned
webhooks.

Not yet verified: reading real shop bills, a real downloaded GSTR-2B file, and a deployed server on a
WhatsApp number.

Not built: e-way bills, sales register, CA dashboard, Hindi voice, live GSTN access, GSTR-2B
amendments and credit/debit notes.

## Data and privacy

Bill photos are not stored, only a fingerprint to catch repeats. Photos are sent to Google's Gemini
API for reading, and the summary text to Google's text-to-speech. Free API tiers may use what you send
to improve their models, so use a paid key before handling real shop data. Ask the owner's permission
first and keep `.env` and real bills out of Git.

Setup for the live WhatsApp number is in [Whatsapp/README.md](Whatsapp/README.md).
