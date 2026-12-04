"""Signal Room routes, configuration, and form validation."""
import csv
import hmac
import io
import os
import re
import secrets
import sqlite3
from pathlib import Path
from threading import Lock
from time import monotonic

from dotenv import load_dotenv
from flask import (
    Flask, Response, abort, flash, jsonify, redirect, render_template,
    request, session, url_for,
)

from integrations import INSUFFICIENT, ask_gemini, knowledge, notify, retrieve
from storage import close_database, database, find_leads, init_database, log_activity, save_lead

INTERESTS = ("AI & Automation Foundations", "Team training", "General enquiry")
FIELDS = ("name", "email", "phone", "interest", "message")


def validate_lead(form):
    lead = {key: form.get(key, "").strip() for key in FIELDS}
    errors = {}
    if not 2 <= len(lead["name"]) <= 100:
        errors["name"] = "Enter a name between 2 and 100 characters."
    if len(lead["email"]) > 254 or not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", lead["email"]):
        errors["email"] = "Enter an email address like name@example.com."
    phone = lead["phone"]
    if phone and (not re.fullmatch(r"\+?[\d ().-]{7,24}", phone)
                  or not 7 <= sum(char.isdecimal() for char in phone) <= 15):
        errors["phone"] = "Enter a phone number with 7–15 digits, or leave it blank."
    if lead["interest"] not in INTERESTS:
        errors["interest"] = "Choose an interest from the list."
    if not 5 <= len(lead["message"]) <= 1000:
        errors["message"] = "Enter a message between 5 and 1,000 characters."
    return lead, errors


def spreadsheet_value(value):
    # Quoting CSV fields alone does not stop evaluation by spreadsheets.
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def create_app(test_config=None):
    load_dotenv(Path(__file__).with_name(".env"))
    app = Flask(__name__)
    app.config.from_mapping(
        SECRET_KEY=os.getenv("SECRET_KEY"),
        ADMIN_PASSCODE=os.getenv("ADMIN_PASSCODE", "").strip(),
        GEMINI_API_KEY=os.getenv("GEMINI_API_KEY", "").strip(),
        GEMINI_MODEL=os.getenv("GEMINI_MODEL", "").strip() or "gemini-3.1-flash-lite",
        RESEND_API_KEY=os.getenv("RESEND_API_KEY", "").strip(),
        MAIL_FROM=os.getenv("MAIL_FROM", "").strip(),
        MAIL_TO=os.getenv("MAIL_TO", "").strip(),
        DATABASE_PATH=os.getenv("DATABASE_PATH") or Path(app.instance_path) / "signal-room.sqlite3",
        SESSION_COOKIE_SECURE=os.getenv("COOKIE_SECURE") == "1",
        SESSION_COOKIE_SAMESITE="Lax",
        MAX_CONTENT_LENGTH=16_384,
    )
    if test_config:
        app.config.update(test_config)
    if not app.secret_key:
        raise RuntimeError("Set SECRET_KEY in .env before starting. See the README.")
    app.teardown_appcontext(close_database)
    with app.app_context():
        init_database()
    status_lock = Lock()
    gemini_status = {"active": False, "expires": 0.0}

    @app.context_processor
    def template_values():
        if "csrf" not in session:
            session["csrf"] = secrets.token_urlsafe(24)
        return {"csrf_token": session["csrf"]}

    @app.before_request
    def protect_forms():
        if request.method == "POST":
            expected = session.get("csrf")
            supplied = request.headers.get("X-CSRF-Token") or request.form.get("csrf", "")
            if not expected or not hmac.compare_digest(expected.encode(), supplied.encode()):
                abort(400, "This form expired. Reload the page and try again.")

    @app.after_request
    def protect_admin_cache(response):
        if request.path.startswith("/admin"):
            response.headers["Cache-Control"] = "no-store"
        return response

    def home(values=None, errors=None):
        return render_template(
            "index.html", passages=knowledge(), interests=INTERESTS,
            values=values or {}, errors=errors or {},
            gemini_ready=bool(app.config["GEMINI_API_KEY"]),
        )

    @app.get("/")
    def index():
        return home()

    @app.get("/chat/status")
    def chat_status():
        if not app.config["GEMINI_API_KEY"]:
            return jsonify(active=False, message="Gemini setup required.")

        # Share one real generation check across page loads in this process.
        with status_lock:
            if monotonic() >= gemini_status["expires"]:
                question = "What are the fees?"
                _, status = ask_gemini(question, retrieve(question))
                active = status == 200
                gemini_status.update(active=active, expires=monotonic() + (300 if active else 60))
            active = gemini_status["active"]
        message = "Gemini is active" if active else "Gemini is unavailable. Check the key, model, and quota."
        return jsonify(active=active, message=message)

    @app.post("/chat")
    def chat():
        data = request.get_json(silent=True)
        question = data.get("question") if isinstance(data, dict) else None
        if not isinstance(question, str) or not 1 <= len(question.strip()) <= 500:
            return jsonify(answer="Enter a question between 1 and 500 characters.", sources=[]), 400
        if not app.config["GEMINI_API_KEY"]:
            return jsonify(answer="Chat setup required. Set GEMINI_API_KEY in .env and restart.", sources=[]), 503
        passages = retrieve(question)
        if not passages:
            return jsonify(answer=INSUFFICIENT, sources=[])
        answer, status = ask_gemini(question.strip(), passages)
        sources = [p["title"] for p in passages] if status == 200 and answer != INSUFFICIENT else []
        return jsonify(answer=answer, sources=sources), status

    @app.post("/enquiry")
    def enquiry():
        lead, errors = validate_lead(request.form)
        if errors:
            return home(lead, errors), 422
        lead_id = save_lead(lead)
        kind, detail = notify(lead_id)
        connection = database()
        try:
            with connection:
                log_activity(connection, lead_id, kind, detail)
        except sqlite3.Error:
            app.logger.exception("Could not persist email outcome for lead %s", lead_id)
            kind = "Email outcome unavailable"
        flash(f"Sample enquiry #{lead_id} saved. {kind}.", "receipt")
        return redirect(url_for("index", _anchor="enquiry"), code=303)

    @app.route("/admin/login", methods=["GET", "POST"])
    def login():
        passcode = app.config["ADMIN_PASSCODE"]
        if not passcode:
            return render_template("login.html", configured=False), 503
        if request.method == "POST":
            submitted = request.form.get("passcode", "")
            if hmac.compare_digest(passcode.encode(), submitted.encode()):
                session.clear()
                session["admin"] = True
                return redirect(url_for("dashboard"), code=303)
            return render_template("login.html", configured=True, error="Incorrect passcode."), 401
        return render_template("login.html", configured=True)

    @app.post("/admin/logout")
    def logout():
        session.clear()
        return redirect(url_for("login"), code=303)

    @app.get("/admin")
    def dashboard():
        if not app.config["ADMIN_PASSCODE"] or not session.get("admin"):
            return redirect(url_for("login"))
        query = request.args.get("q", "").strip()[:200]
        connection = database()
        counts = connection.execute("""
            SELECT (SELECT count(*) FROM leads) AS leads,
                   (SELECT count(*) FROM activity WHERE kind = 'Email accepted') AS accepted,
                   (SELECT count(*) FROM activity WHERE kind LIKE 'Email %'
                    AND kind <> 'Email accepted') AS other
        """).fetchone()
        activity = connection.execute("SELECT * FROM activity ORDER BY id DESC LIMIT 15").fetchall()
        return render_template(
            "dashboard.html", leads=find_leads(query), activity=activity, counts=counts, query=query,
        )

    @app.get("/admin/leads.csv")
    def export():
        if not app.config["ADMIN_PASSCODE"] or not session.get("admin"):
            return redirect(url_for("login"))
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(("id", *FIELDS, "created_at"))
        for lead in find_leads(request.args.get("q", "").strip()[:200]):
            writer.writerow(spreadsheet_value(value) for value in lead)
        return Response(output.getvalue(), mimetype="text/csv",
                        headers={"Content-Disposition": "attachment; filename=sample-leads.csv"})

    return app
