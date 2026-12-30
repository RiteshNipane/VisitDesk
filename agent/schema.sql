CREATE TABLE IF NOT EXISTS campaigns (
    id TEXT PRIMARY KEY, visit_date TEXT NOT NULL, revision INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS customers (
    campaign TEXT REFERENCES campaigns(id), id TEXT, name TEXT NOT NULL,
    do_not_call BOOLEAN NOT NULL DEFAULT FALSE, PRIMARY KEY(campaign,id)
);
CREATE TABLE IF NOT EXISTS technicians (
    campaign TEXT REFERENCES campaigns(id), id TEXT, name TEXT NOT NULL, PRIMARY KEY(campaign,id)
);
CREATE TABLE IF NOT EXISTS visits (
    campaign TEXT, customer TEXT, status TEXT NOT NULL, reason TEXT NOT NULL,
    version INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY(campaign,customer), FOREIGN KEY(campaign,customer) REFERENCES customers(campaign,id)
);
CREATE TABLE IF NOT EXISTS schedule (
    campaign TEXT, customer TEXT, technician TEXT NOT NULL,
    slot TEXT NOT NULL CHECK(slot IN ('09:00','11:00','14:00','17:00')),
    PRIMARY KEY(campaign,customer), UNIQUE(campaign,technician,slot),
    FOREIGN KEY(campaign,customer) REFERENCES visits(campaign,customer),
    FOREIGN KEY(campaign,technician) REFERENCES technicians(campaign,id)
);
CREATE TABLE IF NOT EXISTS waiting_list (
    campaign TEXT, customer TEXT, position INTEGER NOT NULL,
    PRIMARY KEY(campaign,customer), UNIQUE(campaign,position),
    FOREIGN KEY(campaign,customer) REFERENCES customers(campaign,id)
);
CREATE TABLE IF NOT EXISTS responses (
    campaign TEXT, event_id TEXT, customer TEXT, keypad TEXT NOT NULL,
    reply_text TEXT NOT NULL, outcome TEXT NOT NULL, revision INTEGER NOT NULL,
    PRIMARY KEY(campaign,event_id),
    FOREIGN KEY(campaign,customer) REFERENCES visits(campaign,customer)
);
CREATE TABLE IF NOT EXISTS outbox (
    campaign TEXT, event_id TEXT, payload TEXT NOT NULL, delivered BOOLEAN NOT NULL DEFAULT FALSE,
    PRIMARY KEY(campaign,event_id),
    FOREIGN KEY(campaign,event_id) REFERENCES responses(campaign,event_id)
);
