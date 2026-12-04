# Signal Room

Signal Room is a local business assistant for **AI & Automation Foundations**, a fictional six-week training program. The program, fees, schedules, policies, and submitted leads are sample data. Use fictional contact information.

## Round 1 requirements

The three-page Codenixia brief requires six working modules.

| Module | Signal Room |
| --- | --- |
| AI assistant / chatbot | Keyword retrieval from the editable guide, then a server-side Gemini answer with source titles |
| Lead capture | Server-validated enquiry form and numbered receipt |
| Data storage | SQLite database initialized on startup |
| Automation workflow | Automatic lead activity and a separate optional Resend outcome |
| Dashboard / admin view | Passcode sign-in, counts, search, activity, and CSV |
| Deployment | Render instructions below for a public URL and persistent SQLite. Deployment is pending authorization. |

The five submission artifacts are listed at the end. The PDF lists a submission deadline of **December 3, 2026 at 6:00 PM** without an explicit time zone and says late submissions may not be considered.

## Start locally in Ubuntu WSL

Run these commands in the VS Code terminal from the project directory. If Ubuntu is missing the venv package, install it with `sudo apt update && sudo apt install -y python3-venv`.

```bash
cd /home/melon/codenixia
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
if [ ! -f .env ]; then
  (umask 077; cp .env.example .env)
  python - <<'PY'
from pathlib import Path
from secrets import token_urlsafe

path = Path(".env")
settings = path.read_text()
for key in ("ADMIN_PASSCODE", "SECRET_KEY"):
    settings = settings.replace(f"\n{key}=\n", f"\n{key}={token_urlsafe(32)}\n")
path.write_text(settings)
PY
fi
code .env
```

Open `.env` in VS Code and copy the generated `ADMIN_PASSCODE` for sign-in. Keep the generated `SECRET_KEY`. Save any provider settings you want to use, then run the following.

```bash
python -m unittest discover -s tests -v
python -m flask --app app run --host 127.0.0.1 --port 5050
```

Open **http://localhost:5050/** in your Windows browser and **http://localhost:5050/admin** for the dashboard. Press Ctrl+C in the Flask terminal to stop the server. Restart Flask after editing environment values. SQLite starts at `instance/signal-room.sqlite3` unless you set a different path.

## Configuration

| Variable | Purpose |
| --- | --- |
| `SECRET_KEY` | Random secret used to sign Flask cookies. Required at startup |
| `ADMIN_PASSCODE` | Shared passcode for admin sign-in. When blank, the dashboard is unavailable |
| `GEMINI_API_KEY` | Google AI Studio Gemini Developer API key. When blank, the assistant displays setup instructions |
| `GEMINI_MODEL` | Defaults to `gemini-3.1-flash-lite`. Google lists free-tier text input and output for this model, subject to project access and quota |
| `RESEND_API_KEY` | Resend key with email sending access |
| `MAIL_FROM` | Sender approved for your Resend account, such as `Signal Room <leads@your-verified-domain.com>` |
| `MAIL_TO` | One destination address you control for notifications |
| `DATABASE_PATH` | Optional SQLite file path. Use an absolute path on a persistent volume for deployment |
| `COOKIE_SECURE` | Set to `1` for HTTPS hosting. Leave at `0` for HTTP localhost |

Google documents the default model and the REST API used here. For a real test, create a key in AI Studio, enter it locally, and ask “What are the fees?” [Get a Gemini API key](https://aistudio.google.com/app/apikey) · [Google pricing](https://aistudio.google.com/docs/pricing#gemini-3.1-flash-lite) · [GenerateContent API](https://aistudio.google.com/api-reference/generate-content)

For Resend, use a sender your account can send from and a recipient you control. The restricted test sender can only send to the address on your Resend account. [Resend send email](https://resend.com/docs/api-reference/emails/send-email) · [Resend domain setup](https://resend.com/docs/dashboard/domains/introduction)

## Usage

1. Ask “What are the fees?” or “Are beginners eligible?” The server scores overlaps between question words and each passage's keywords, then sends up to three passages to Gemini. The source titles identify the passages Gemini received. When no passage matches, the server responds without calling Gemini. Gemini can also indicate that the retrieved text is insufficient.
2. Submit an enquiry such as Demo Learner, `learner@example.com`, General enquiry, and “Is there a weekend cohort?” Phone is optional. Invalid input returns field-specific errors and retains the entered values.
3. Check the numbered receipt. The lead and its initial activity entry are committed together before the notification request. The receipt and activity distinguish email unconfigured, rejected, and accepted. A timeout or response without an ID has an unknown outcome. “Accepted” means Resend returned a message ID. Inbox delivery is a separate event.
4. Sign in at `/admin`. Search by contact, interest, or message, review the activity log, and export the current search as CSV.
5. Edit titles, keywords, and text in `knowledge.json`. The guide and retrieval read the updated file on the next request.

The app uses Flask, Jinja, vanilla HTML/CSS/JavaScript, SQLite, and Python Requests. A separate ML model would add training data and evaluation work without improving the maintenance of this small guide.

## Architecture

```mermaid
flowchart LR
    U["Visitor or admin browser"] <-->|"HTML, JSON, signed session"| F["Flask + Jinja"]
    K["Editable knowledge.json"] -->|"Keyword matches"| F
    F <-->|"Question and passages / answer"| G["Gemini API"]
    F <-->|"Leads and activity"| D[("SQLite")]
    F <-->|"After commit / notification outcome"| R["Resend API · optional"]
```

[Architecture SVG](docs/architecture.svg) · [6-minute demo script](docs/demo-script.md)

## Code guide

| File | What to explain |
| --- | --- |
| `app.py` | Loads settings, validates forms, checks CSRF and the signed admin session, and serves chat, enquiries, search, and CSV |
| `storage.py` | Opens a SQLite connection per request, creates tables as needed, writes the lead plus its first activity in one transaction, and queries using SQL parameters |
| `integrations.py` | Scores keyword matches, calls Gemini with up to two retries for 429, 503, and timeouts, and maps the Resend response to a separate activity outcome |
| `knowledge.json` | Editable entries with a title, keywords, and sample passage |
| `templates/base.html` | Shared layout, navigation, and stylesheet |
| `templates/index.html` | Chat, enquiry form, receipts, and source guide |
| `templates/login.html` | Admin passcode form and configuration message |
| `templates/dashboard.html` | Counts, search, lead table, export link, and recent activity |
| `static/chat.js` | Sends chat requests and renders replies and sources as text |
| `static/style.css` | Light-mode styling, keyboard focus, narrow-screen layout, and horizontal scrolling for wide tables |
| `tests/test_signal_room.py` | Uses temporary databases and mocked provider HTTP responses |
| `requirements.txt`, `.env.example`, `.gitignore` | Python dependencies, settings template, and local-file exclusions |

## Deploy on Render after authorization

1. Push the source to the GitHub repository you intend to submit. The ignore rules exclude `.env`, the local SQLite database, virtual environment, and assessment attachment. Commit the guide, docs, and `.env.example`.
2. In Render, select **New → Web Service** and connect the repository and branch. Use the **Python 3** runtime with the repository root as the root directory.
3. Select a paid web service and attach a persistent disk mounted at **`/var/data`**. Keep the service at one instance. Render's free web tier cannot attach a persistent disk. [Render persistent disks](https://render.com/docs/disks)
4. Set the build command to `pip install -r requirements.txt`. Set the start command to the following. [Render Flask guide](https://render.com/docs/deploy-flask)

   ```bash
   gunicorn --bind "0.0.0.0:$PORT" --workers 1 --threads 4 --timeout 60 'app:create_app()'
   ```

5. In **Environment**, set `DATABASE_PATH=/var/data/signal-room.sqlite3` and `COOKIE_SECURE=1`. Generate a fresh `SECRET_KEY` and strong `ADMIN_PASSCODE` using `python -c 'import secrets; print(secrets.token_urlsafe(32))'` for each. Enter the Gemini settings and, if you want notifications, all three Resend settings. Set the health check path to `/`. The application initializes SQLite at runtime when the disk is mounted.
6. Deploy and open the generated HTTPS URL. Submit a fictional lead, verify the receipt and admin activity, restart the service, and confirm the lead persists. Verify Gemini and any configured Resend notification using real credentials. Share the reviewer passcode privately if needed.

## Submission checklist

- [ ] GitHub repository link
- [ ] Public live project URL
- [ ] Recorded 5–7 minute demo video using the included [script](docs/demo-script.md)
- [x] Project architecture diagram with [SVG export](docs/architecture.svg)
- [x] README with local setup, stack, configuration, usage, and deployment
