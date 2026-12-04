"""SQLite schema and request-scoped connections."""
import sqlite3
from pathlib import Path

from flask import current_app, g


def database():
    if "database" not in g:
        g.database = sqlite3.connect(current_app.config["DATABASE_PATH"])
        g.database.row_factory = sqlite3.Row
        g.database.execute("PRAGMA foreign_keys = ON")
    return g.database


def close_database(_error):
    connection = g.pop("database", None)
    if connection is not None:
        connection.close()


def init_database():
    Path(current_app.config["DATABASE_PATH"]).parent.mkdir(parents=True, exist_ok=True)
    database().executescript("""
        CREATE TABLE IF NOT EXISTS leads (
            id INTEGER PRIMARY KEY,
            name TEXT NOT NULL,
            email TEXT NOT NULL,
            phone TEXT NOT NULL,
            interest TEXT NOT NULL,
            message TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
        CREATE TABLE IF NOT EXISTS activity (
            id INTEGER PRIMARY KEY,
            lead_id INTEGER NOT NULL REFERENCES leads(id),
            kind TEXT NOT NULL,
            detail TEXT NOT NULL,
            created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        );
    """)


def log_activity(connection, lead_id, kind, detail):
    connection.execute(
        "INSERT INTO activity (lead_id, kind, detail) VALUES (?, ?, ?)",
        (lead_id, kind, detail),
    )


def save_lead(lead):
    connection = database()
    with connection:
        result = connection.execute("""
            INSERT INTO leads (name, email, phone, interest, message)
            VALUES (:name, :email, :phone, :interest, :message)
        """, lead)
        lead_id = result.lastrowid
        log_activity(connection, lead_id, "Lead saved", "Sample enquiry recorded in SQLite.")
    return lead_id


def find_leads(query):
    return database().execute("""
        SELECT * FROM leads
        WHERE ? = '' OR instr(lower(name || ' ' || email || ' ' || phone
            || ' ' || interest || ' ' || message), lower(?)) > 0
        ORDER BY id DESC
    """, (query, query)).fetchall()
