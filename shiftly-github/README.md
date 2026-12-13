# Shiftly

Shift swaps, leave and expense claims for shift workers.

## Run

On Windows you can just double-click `START.bat`.

Windows (VS Code terminal):

    .\run.bat                 # then open http://localhost:8000
    .\run.bat phone           # also open from a phone on the same Wi-Fi

macOS or Linux:

    ./run.sh                  # then open http://localhost:8000
    HOST=0.0.0.0 ./run.sh     # also open from a phone: http://<your-mac-ip>:8000

No Docker needed: it uses SQLite, an in-memory cache and local files.

## MongoDB and Kafka (Windows)

Run `START.bat` once, close it, then double-click `INSTALL_SERVICES.bat`. It lists what it will
download (Java, Apache Kafka, MongoDB), asks first, checks each file against its published
checksum and unpacks into `tools/`. No admin rights. Delete `tools/` to remove them.
`START.bat` then starts both with the app. Their logs are in `backend/data/logs/`.
If either does not start, the app uses its fallback and the health page shows which is in use.
Sign in with the usernames and passwords in `DEMO_PASSWORDS.txt`. The app creates that file on first run; it is not in the repository.
Remember that phone mode sends them over plain HTTP.

With Docker instead (Postgres, Redis, MongoDB, Redpanda):

    docker compose up -d && source env.infra.example && ./run.sh

## Test

    cd backend && ../.venv/bin/python -m pytest -q
    cd backend; ..\.venv\Scripts\python -m pytest -q     # Windows

Reset demo data: stop the app and delete `backend/data/`.

## Checks, phone install and change capture

- `CHECK.bat` runs the tests, flake8, bandit, pip-audit and npm audit. Results are in `reports/`
  and on the manager's System health page. They also run in the background on each start.
- On the laptop, the browser offers "Install app". On a phone, start with `run.bat phone` and use
  "Add to Home screen". Android's full install prompt needs HTTPS.
- With the app open, `CDC_DEMO.bat` edits a shift straight in the database. Screens update by themselves.

## Demo script

Keep the manager and a staff member signed in in two windows side by side.

1. `rahul`: claim Sreeraj's offered shift. Blocked for overtime.
2. `bisni`: claim the same shift. The manager's screen updates on its own.
3. `meera`: see the uncovered-shift alert, Find cover, approve Bisni's swap. Bisni gets a notice.
4. `sreeraj` and `bisni`: request the same leave day. `meera` sees the coverage warning.
5. `sreeraj`: upload a receipt. `meera` approves, then `pranav` approves and downloads the payroll file.
6. Double-click `CDC_DEMO.bat`, then open System health.

## Layout

    backend/app/rules.py    overtime, certification, rest and overlap rules
    backend/app/main.py     API
    backend/app/events.py   outbox + change capture -> Kafka -> live updates
    backend/app/monitor.py  logs, live numbers, service checks, alerts
    backend/app/legacy.py   SOAP payroll adapter
    web/shell               host app (installable)
    web/shifts|leave|expenses   micro-frontends (Module Federation)
    scripts/                start, service installer, checks, CDC demo

## Not built yet

- LLM agent for finding cover (the rules and ranking it would call are ready)
- Native app store builds, phone push notifications, single sign-on, HTTPS
- A build server, and any cloud deployment (design only, see the slides)
- Change capture for Postgres (the triggers are written for SQLite)
