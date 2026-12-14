"""Team adapter loaded with TEAM_MODULE=app.integration. Each teammate's hooks are exported here."""
from app.extraction import extract_invoice, validate_gstin  # Chethan: read and check a bill
from app.reconciliation import due_reminders, load_gstr2b, reconcile  # Rohith: GSTR-2B and reminders
from app.team import match_key
from app.voice import summary_text, text_to_voice  # Stephen: Kannada money meter and voice note
