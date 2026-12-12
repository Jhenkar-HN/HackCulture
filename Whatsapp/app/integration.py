"""Team adapter loaded with TEAM_MODULE=app.integration. Each teammate adds their hooks here (see README)."""
from app.team import match_key, reconcile  # Rohith: replace with the live reconciliation when ready
from app.voice import summary_text, text_to_voice  # Stephen: Kannada money meter and voice note

# Chethan: from app.extraction import extract_invoice, validate_gstin
