-- Only pending authorizations are stored here. Google access tokens are never saved.
CREATE TABLE IF NOT EXISTS calendar_intents (
    state TEXT PRIMARY KEY,
    browser TEXT NOT NULL,
    verifier TEXT NOT NULL,
    visit INTEGER NOT NULL,
    finding INTEGER NOT NULL,
    starts TEXT NOT NULL,
    expires INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS calendar_expiry ON calendar_intents(expires);
