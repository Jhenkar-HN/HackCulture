PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS invoices (
 id INTEGER PRIMARY KEY, business_phone TEXT NOT NULL, direction TEXT DEFAULT 'purchase',
 supplier_gstin TEXT NOT NULL, supplier_name TEXT, invoice_no TEXT NOT NULL, invoice_date TEXT NOT NULL,
 taxable_value NUMERIC NOT NULL, cgst NUMERIC NOT NULL, sgst NUMERIC NOT NULL, igst NUMERIC NOT NULL,
 total NUMERIC NOT NULL, image_hash TEXT NOT NULL, status TEXT NOT NULL, UNIQUE(business_phone,image_hash)
);
CREATE TABLE IF NOT EXISTS suppliers (
 business_phone TEXT NOT NULL, gstin TEXT NOT NULL, name TEXT, phone TEXT,
 filing_frequency TEXT DEFAULT 'unknown', PRIMARY KEY(business_phone,gstin)
);
CREATE TABLE IF NOT EXISTS gstr2b_entries (
 id INTEGER PRIMARY KEY, business_phone TEXT NOT NULL, period TEXT NOT NULL, supplier_gstin TEXT NOT NULL,
 invoice_no TEXT NOT NULL, invoice_date TEXT NOT NULL, taxable_value NUMERIC, cgst NUMERIC, sgst NUMERIC, igst NUMERIC
);
CREATE TABLE IF NOT EXISTS recon_results (
 id INTEGER PRIMARY KEY, business_phone TEXT NOT NULL, period TEXT NOT NULL, invoice_id INTEGER REFERENCES invoices,
 gstr2b_id INTEGER REFERENCES gstr2b_entries, status TEXT NOT NULL, itc_amount NUMERIC NOT NULL
);
CREATE TABLE IF NOT EXISTS followups (
 id INTEGER PRIMARY KEY, business_phone TEXT NOT NULL, invoice_id INTEGER NOT NULL REFERENCES invoices,
 period TEXT NOT NULL, supplier_gstin TEXT NOT NULL, message TEXT NOT NULL, state TEXT NOT NULL,
 recheck_count INTEGER DEFAULT 0, sent_at TEXT, next_check TEXT, UNIQUE(business_phone, invoice_id)
);
CREATE TABLE IF NOT EXISTS events (
 id INTEGER PRIMARY KEY, followup_id INTEGER NOT NULL REFERENCES followups, time TEXT DEFAULT CURRENT_TIMESTAMP,
 actor TEXT NOT NULL, action TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS statement_periods (
 business_phone TEXT NOT NULL, period TEXT NOT NULL, PRIMARY KEY(business_phone,period)
);
CREATE TABLE IF NOT EXISTS inbox (
 id TEXT PRIMARY KEY, business_phone TEXT NOT NULL, body TEXT,
 attempts INTEGER DEFAULT 0, retry_at INTEGER DEFAULT 0
);
CREATE TABLE IF NOT EXISTS outbox (
 id INTEGER PRIMARY KEY, source TEXT NOT NULL, business_phone TEXT NOT NULL, payload TEXT NOT NULL,
 audio BLOB, delivered INTEGER DEFAULT 0, attempts INTEGER DEFAULT 0, retry_at INTEGER DEFAULT 0
);
CREATE INDEX IF NOT EXISTS pending_messages ON outbox(source,delivered,id);
CREATE TABLE IF NOT EXISTS reminder_dispatch (key TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS reminder_optins (business_phone TEXT PRIMARY KEY);
CREATE TABLE IF NOT EXISTS owner_updates (
 id INTEGER PRIMARY KEY, business_phone TEXT NOT NULL, body TEXT NOT NULL
);
