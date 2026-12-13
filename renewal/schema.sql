PRAGMA foreign_keys = ON;

CREATE TABLE staff (
    org TEXT NOT NULL, id TEXT NOT NULL, name TEXT, email TEXT, role TEXT, active INTEGER,
    PRIMARY KEY (org, id)
);
CREATE TABLE tasks (
    org TEXT NOT NULL, id TEXT NOT NULL, room TEXT NOT NULL, at INTEGER NOT NULL,
    source TEXT, origin TEXT, owner TEXT, due INTEGER, title TEXT, summary TEXT,
    PRIMARY KEY (org, id)
);
CREATE TABLE questions (
    org TEXT NOT NULL, id TEXT NOT NULL, viewer TEXT, task TEXT, at INTEGER NOT NULL, text TEXT,
    PRIMARY KEY (org, id)
);
CREATE TABLE access (
    org TEXT NOT NULL, id TEXT NOT NULL, room TEXT NOT NULL, at INTEGER NOT NULL,
    viewer TEXT, state TEXT,
    PRIMARY KEY (org, id)
);
CREATE TABLE documents (
    org TEXT NOT NULL, id TEXT NOT NULL, room TEXT NOT NULL, at INTEGER NOT NULL,
    kind TEXT, title TEXT, author TEXT, docket TEXT, parent TEXT, status TEXT,
    effective INTEGER, text TEXT, revision INTEGER, lot TEXT, series TEXT, access_ends INTEGER,
    PRIMARY KEY (org, id)
);
CREATE TABLE mail (
    org TEXT NOT NULL, id TEXT NOT NULL, room TEXT NOT NULL, at INTEGER NOT NULL,
    thread TEXT, sender TEXT, "to" TEXT, subject TEXT, body TEXT, delivery TEXT,
    PRIMARY KEY (org, id)
);
CREATE TABLE mail_attachments (
    org TEXT NOT NULL, mail_id TEXT NOT NULL, position INTEGER NOT NULL, document_id TEXT NOT NULL,
    PRIMARY KEY (org, mail_id, position),
    FOREIGN KEY (org, mail_id) REFERENCES mail (org, id)
);
CREATE TABLE policy (
    org TEXT NOT NULL, id TEXT NOT NULL, room TEXT NOT NULL, at INTEGER NOT NULL,
    vp TEXT, finance TEXT, max_bps INTEGER, year_one_limit INTEGER, note TEXT,
    PRIMARY KEY (org, id)
);
CREATE TABLE signoffs (
    org TEXT NOT NULL, id TEXT NOT NULL, room TEXT NOT NULL, at INTEGER NOT NULL,
    quote TEXT, "by" TEXT, decision TEXT,
    PRIMARY KEY (org, id)
);
CREATE TABLE chat (
    org TEXT NOT NULL, id TEXT NOT NULL, room TEXT NOT NULL, at INTEGER NOT NULL,
    writer TEXT, text TEXT, link TEXT,
    PRIMARY KEY (org, id)
);
CREATE TABLE handoffs (
    org TEXT NOT NULL, id TEXT NOT NULL, room TEXT NOT NULL, at INTEGER NOT NULL,
    task TEXT, "to" TEXT, status TEXT,
    PRIMARY KEY (org, id)
);
CREATE TABLE reminders (
    org TEXT NOT NULL, id TEXT NOT NULL, room TEXT NOT NULL, at INTEGER NOT NULL,
    task TEXT, owner TEXT, due INTEGER, status TEXT,
    PRIMARY KEY (org, id)
);
