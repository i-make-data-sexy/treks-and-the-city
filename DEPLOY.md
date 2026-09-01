# DEPLOY.md — Annielytics App Deployment Guide

> This file lives in every new app repo. Before deploying, fill in the **App Variables** section below.
> Claude Code: Read this entire file before taking any deployment action. Never proceed past a ⚠️ CRITICAL step without explicit confirmation. And NEVER develop on main. ALWAYS create a new branch to add or modify code.
>
> ⚠️ **Before starting a new branch:** if the current feature branch has unmerged commits ahead of main, merge it to main FIRST (push main, switch local + staging back to main, restart staging). THEN branch the new work off an up-to-date main. Branching from a stale main strands unmerged work and causes it to disappear from staging when the new branch is checked out there.

---

## App Variables
> **Fill these in before starting deployment. Claude Code: ask Annie to confirm these before proceeding.**

```
APP_NAME=           treks-and-the-city       
APP_DISPLAY_NAME=   Treks & the City
STAGING_PORT=       8027 (reserved, unused)
PROD_PORT=          8028 (reserved, unused)
APP_PATH_SEGMENT=   tools/treks-and-the-city
BASE_URL_PROD=      https://www.annielytics.com/tools/treks-and-the-city/
BASE_URL_STAGING=   https://staging.annielytics.com/tools/treks-and-the-city/
HAS_DATABASE=       yes
DB_NAME=           
```

> ⚠️ **Models Gone Wild is a static app and does NOT follow this guide.** It is one self-contained HTML page served directly by Nginx, with no Flask, gunicorn, systemd service, venv, or port. Its ports are reserved only so nothing else claims them. Follow `DEPLOY.md` in that app's own repo instead. Come back to this guide only if the app is ever rebuilt on Flask.

---

## ⚠️ CRITICAL: Port Registry
> **Never assign a port already in use. Claude Code: always show Annie this full list and ask her to confirm the new ports before writing any config.**

| Port | App | Environment |
|------|-----|-------------|
| 8000 | AI Strategy | production |
| 8001 | AI Timeline | production |
| 8002 | AI Strategy | staging |
| 8003 | AI Timeline | staging |
| 8004 | ML Model Picker | production |
| 8005 | ML Model Picker | staging |
| 8006 | Daybell Case | production |
| 8007 | Daybell Case | staging |
| 8008 | STEM Activities | production |
| 8009 | Under Armour Redirect | production |
| 8010 | Under Armour Redirect | staging |
| 8011 | XGBoost Demo | production |
| 8012 | Crawl Canvas | staging |
| 8013 | Crawl Canvas | production |
| 8014 | Cloud Kingdom | staging |
| 8015 | Cloud Kingdom | production |
| 8016 | Auditmaton for Analytics Audits | staging |
| 8017 | Auditmaton for Analytics Audits | production |
| 8018 | Auditmaton for Tag Audits | staging |
| 8019 | Auditmaton for Tag Audits | production |
| 8020 | Vinspire App | staging |
| 8021 | Vinspire App | production |
| 8022 | Auditmaton Ads | staging |
| 8023 | Auditmaton Ads | production |
| 8024 | Model Safety | production |
| 8025 | Models Gone Wild | production (reserved, static app binds no port) |
| 8026 | Models Gone Wild | staging (reserved, static app binds no port) |
| 8027 | Treks & the City | staging |
| 8028 | Treks & the City | production |

> **After deploying a new app, update this table in both this file and the repo's CLAUDE.md.**

---

## Server Paths & Config Files

```
Production apps:  /home/anniecushing/apps/{APP_NAME}/
Staging apps:     /home/anniecushing/apps/staging/{APP_NAME}/
Python 3.11:      /usr/bin/python3.11

Nginx configs (edit these):
  Production:     /etc/nginx/sites-available/annielytics.conf
  Staging:        /etc/nginx/sites-available/staging.annielytics.conf

After any Nginx edit, always run:
  sudo nginx -t && sudo systemctl reload nginx
```

---

## Pre-Flight Checklist (Local)
> Complete these before touching the server.

- [ ] `requirements.txt` is generated from an active venv: `pip freeze > requirements.txt`
- [ ] `.gitignore` includes: `__pycache__/`, `venv/`, `archive/`, `server/`, `.env`, `.env.*`, `.secrets/`, `_taxonomy_drafts/`
- [ ] `wsgi.py` exists in project root (see template below)
- [ ] All routes in `app.py` have both a root version and a prefixed version (see Route Pattern). **Skip this check if the app uses the factory pattern (`create_app()`) with blueprints** — blueprint registration already handles the URL prefix, and the `SCRIPT_NAME` env var (set in the systemd service) tells Flask the prefix at runtime. The dual-route pattern below is only for legacy `app = Flask(__name__)` apps with all routes defined directly on `app`.
- [ ] Footer links use plain HTML `href` paths, not Jinja2 `url_for` with full prefixes
- [ ] Git repo is up to date: `git status` is clean

### ⚠️ CRITICAL: URL Prefix Audit
> Apps are served behind Nginx at `/{APP_PATH_SEGMENT}/`, not at `/`. Every hardcoded absolute path will break on the server. Claude Code: run this audit before deploying.

> **The meta-tag + APP_PREFIX pattern (steps 1 and 2 below) is optional.** It's only needed if the app's JS code constructs URLs itself (e.g., `fetch('/api/...')`). If templates exclusively use `{{ url_for(...) }}` and a context-processor-injected `{{ app_root }}` for all hrefs, JS-readable prefix isn't required and these steps can be skipped. Steps 3–5 still apply: any hardcoded absolute path will break, no matter where it lives.

**1. Add the prefix meta tag to `base.html`:**
```html
<meta name="app-prefix" content="{{ request.script_root }}">
```

**2. Every JS file that makes fetch calls or builds URLs must read the prefix:**
```javascript
var APP_PREFIX = (document.querySelector('meta[name="app-prefix"]') || {}).content || '';
```

**3. Search for and fix every hardcoded path:**
```bash
# Find all fetch() calls with absolute paths in JS
grep -rn "fetch('/\|fetch(\"/" static/js/

# Find all hardcoded href assignments in JS
grep -rn "\.href\s*=\s*'/\|\.href\s*=\s*\"/" static/js/

# Find all hardcoded URLs built in JS strings
grep -rn "href=\"/\|href='/" static/js/

# Find all hardcoded /static/ paths in CSS
grep -rn "url('/static/\|url(\"/static/" static/css/

# Find all hardcoded /static/ paths in JSON data files
grep -rn "src='/static/\|src=\"/static/" data/
```

Every match must be prefixed. In JS, prepend `APP_PREFIX`. In CSS, use relative paths (e.g., `../img/icons/foo.svg`). For paths embedded in JSON data, add a helper in the Python layer to rewrite them using `request.script_root`.

**4. Fix login/auth redirects.** Any `redirect('/')` or `next='/'` in auth code must use `url_for()` instead, so Flask resolves the prefix automatically.

**5. Fix path parsing in JS.** Any code that parses `window.location.pathname` or `element.href` to extract route segments must strip `APP_PREFIX` first, or the segments will be wrong.

### wsgi.py template

> **The `ProxyFix` + `DispatcherMiddleware` wrappers below are optional.** Flask reads the `SCRIPT_NAME` env var (set by the systemd service) natively and resolves the URL prefix without any middleware help. A minimal `wsgi.py` that just imports the app works for both factory-pattern (`create_app()`) and direct-instantiation apps — see Crawl Canvas's `wsgi.py` and Auditmaton for Analytics Audits's `wsgi.py` for the minimal version. Use the middlewares below only if you specifically need ProxyFix's IP/proto rewriting beyond what Nginx already provides.

For apps using `app = Flask(__name__)` directly:
```python
from app import app
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.middleware.dispatcher import DispatcherMiddleware

app.wsgi_app = ProxyFix(
    app.wsgi_app,
    x_for=1, x_proto=1, x_host=1, x_prefix=1, x_port=1
)

app.wsgi_app = DispatcherMiddleware(app.wsgi_app, {
    '/{APP_PATH_SEGMENT}': app.wsgi_app
})

if __name__ == "__main__":
    app.run()
```

For apps using a `create_app()` factory:
```python
from app import create_app
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.middleware.dispatcher import DispatcherMiddleware

app = create_app()

app.wsgi_app = ProxyFix(
    app.wsgi_app,
    x_for=1, x_proto=1, x_host=1, x_prefix=1, x_port=1
)

app.wsgi_app = DispatcherMiddleware(app.wsgi_app, {
    '/{APP_PATH_SEGMENT}': app.wsgi_app
})

if __name__ == "__main__":
    app.run()
```

### Route Pattern (app.py)
```python
@app.route('/')
@app.route('/{APP_PATH_SEGMENT}/')
def index():
    return render_template('index.html')

@app.route('/some-page')
@app.route('/{APP_PATH_SEGMENT}/some-page')
def some_page():
    return render_template('some_page.html')
```

---

## Part 1: Staging Deployment

### Step 1 — Transfer files via SSH
```bash
# Connect to server, then navigate to staging dir
cd ~/apps/staging/

# ⚠️ CRITICAL: Verify the directory does NOT already exist before creating it
ls -la ~/apps/staging/
```
> Claude Code: If `{APP_NAME}` already exists in staging, stop and ask Annie how to proceed. Do not overwrite.

Transfer files via VS Code SSH drag-and-drop.
**Do not transfer:** `__pycache__/`, `venv/`, `archive/`, `.env`, `.secrets/`, `_taxonomy_drafts/`, `specs/`, `uploads/`, `queue/`, `scripts/`, `Icon`, `.DS_Store`, `logs/`

> The drafts/specs/scripts directories carry editorial-team working files and ops tools that don't belong on the server. `.secrets/` is rebuilt fresh on the server (see Step 4.5 below). `uploads/` and `queue/` are runtime data — recreated empty on the server.

### Step 2 — Create venv and install dependencies
```bash
cd ~/apps/staging/{APP_NAME}

# ⚠️ CRITICAL: Must use Python 3.11 explicitly
/usr/bin/python3.11 -m venv venv
source venv/bin/activate

# Verify version before installing
python --version  # Must show Python 3.11.x

pip install -r requirements.txt
pip install gunicorn
```

### Step 3 — Create logs directory
```bash
mkdir -p ~/apps/staging/{APP_NAME}/logs
```

### Step 4 — Database setup (skip if HAS_DATABASE=no)
> ⚠️ Run BEFORE the gunicorn test — without a DB, the app will crash on boot. The `anniecushing` Postgres role already exists from earlier Canvas apps; CREATE USER will fail if you run it again. Only create the database and grant access.

```bash
sudo -u postgres psql

# In psql (CREATE USER only on the first-ever Canvas app — skip otherwise):
CREATE DATABASE {DB_NAME};
GRANT ALL PRIVILEGES ON DATABASE {DB_NAME} TO anniecushing;
\c {DB_NAME}
GRANT ALL ON SCHEMA public TO anniecushing;
\q
```

Create the `.env` file (mirrors Crawl Canvas's pattern — see `~/apps/staging/crawl-canvas/.env` for the canonical variable set):

```bash
cd ~/apps/staging/{APP_NAME}
cat > .env << 'EOL'
# Flask
FLASK_ENV=production
SECRET_KEY=<generate with: python3 -c "import secrets; print(secrets.token_hex(32))">

# Database
DATABASE_URL=postgresql://anniecushing:[use the usual]@localhost:5432/{DB_NAME}

# Firebase client config (from Firebase Console > Project Settings > Web App)
FIREBASE_API_KEY=
FIREBASE_AUTH_DOMAIN=
FIREBASE_PROJECT_ID=

# Firebase Admin SDK (server-side) — see Step 4.5
GOOGLE_APPLICATION_CREDENTIALS=/home/anniecushing/apps/staging/{APP_NAME}/.secrets/{APP_NAME}-firebase.json

# Email (Gmail SMTP — Gmail App Password, NOT the account password)
MAIL_USERNAME=
MAIL_PASSWORD=
MAIL_DEFAULT_SENDER=

# Authorize.net (sandbox creds for staging; production keys for prod)
AUTHORIZE_NET_API_LOGIN_ID=
AUTHORIZE_NET_TRANSACTION_KEY=
AUTHORIZE_NET_PUBLIC_CLIENT_KEY=
AUTHORIZE_NET_SANDBOX=true
EOL

chmod 600 .env
```

### Step 4.5 — Provision Firebase Admin SDK service account
> Only applies if the app uses Firebase Authentication. The server-side `.secrets/<app>-firebase.json` is separate from the client-side `FIREBASE_*` env vars.

```bash
# Create the secrets directory with restricted perms
mkdir -p ~/apps/staging/{APP_NAME}/.secrets
chmod 700 ~/apps/staging/{APP_NAME}/.secrets
```

From your local machine, scp the service account JSON file you downloaded from Firebase Console > Project Settings > Service Accounts > Generate New Private Key:

```bash
scp ~/Downloads/<downloaded-firebase-key>.json \
    anniecushing@208.109.215.51:~/apps/staging/{APP_NAME}/.secrets/{APP_NAME}-firebase.json
```

On the server, lock it down:

```bash
chmod 600 ~/apps/staging/{APP_NAME}/.secrets/{APP_NAME}-firebase.json
```

### Step 4.75 — Apply schema migrations
```bash
cd ~/apps/staging/{APP_NAME}
source venv/bin/activate
export FLASK_APP=app.py
flask db upgrade
```
> If migrations fail with `Target database is not up to date` or `Can't locate revision`, stop and ask Annie before proceeding.

### Step 5 — Test with gunicorn
```bash
cd ~/apps/staging/{APP_NAME}
source venv/bin/activate
export $(grep -v '^#' .env | xargs)   # Load .env into shell so DATABASE_URL etc. are visible to gunicorn
gunicorn --bind 127.0.0.1:{STAGING_PORT} --timeout 300 wsgi:app
```
> Confirm the gunicorn process binds the port and shuts down cleanly with Ctrl-C before touching Nginx. The systemd service (Step 7) will then run it persistently.

### Step 6 — Update Nginx staging config
```bash
# ⚠️ CRITICAL: View the CURRENT file first before editing
sudo cat /etc/nginx/sites-available/staging.annielytics.conf
```
> Claude Code: Show Annie the current config and ask her to confirm the new block before writing anything.

Add **both** blocks to `staging.annielytics.conf` (mirrors Crawl Canvas's working pattern — the static-files block is required for assets to load efficiently):

```nginx
location /{APP_PATH_SEGMENT}/ {
    proxy_set_header Host $http_host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_set_header X-Forwarded-Host $host;
    proxy_set_header X-Forwarded-Prefix /{APP_PATH_SEGMENT};
    proxy_set_header X-Script-Name /{APP_PATH_SEGMENT};
    proxy_redirect off;
    proxy_pass http://127.0.0.1:{STAGING_PORT}$request_uri;
    proxy_read_timeout 300;
    proxy_connect_timeout 300;
}

location /{APP_PATH_SEGMENT}/static/ {
    alias /home/anniecushing/apps/staging/{APP_NAME}/static/;
    expires -1;
    add_header Cache-Control "no-cache, no-store, must-revalidate";
    add_header Pragma "no-cache";
}
```

```bash
# Test and reload
sudo nginx -t && sudo systemctl reload nginx
```

### Step 7 — Create systemd service file
```bash
sudo nano /etc/systemd/system/{APP_NAME}-staging.service
```

```ini
[Unit]
Description={APP_DISPLAY_NAME} Staging Gunicorn Daemon
After=network.target

[Service]
User=anniecushing
Group=www-data
WorkingDirectory=/home/anniecushing/apps/staging/{APP_NAME}
Environment="PATH=/home/anniecushing/apps/staging/{APP_NAME}/venv/bin"
Environment="FLASK_ENV=production"
Environment="PYTHONUNBUFFERED=1"
Environment="SCRIPT_NAME=/{APP_PATH_SEGMENT}"
ExecStart=/home/anniecushing/apps/staging/{APP_NAME}/venv/bin/gunicorn \
    --workers 3 \
    --bind 127.0.0.1:{STAGING_PORT} \
    --timeout 300 \
    --error-logfile /home/anniecushing/apps/staging/{APP_NAME}/logs/error.log \
    --access-logfile /home/anniecushing/apps/staging/{APP_NAME}/logs/access.log \
    wsgi:app
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
```

> `SCRIPT_NAME` is what Flask + werkzeug actually read to resolve the URL prefix (don't use `APPLICATION_ROOT` env var — config.py's hardcoded default may not match, so this is the override). The `.env` file in the WorkingDirectory is loaded automatically by python-dotenv at app startup, so DATABASE_URL, SECRET_KEY, etc. don't need to be repeated here.

```bash
sudo systemctl daemon-reload
sudo systemctl start {APP_NAME}-staging
sudo systemctl enable {APP_NAME}-staging

# Verify it's running
sudo systemctl status {APP_NAME}-staging
```

### ✅ Staging sign-off
> Confirm the app works at `{BASE_URL_STAGING}` before proceeding to production.

---

## Part 2: Production Deployment

### Step 1 — Transfer files
```bash
# ⚠️ CRITICAL: Verify the directory does NOT already exist
ls -la ~/apps/
```
> Claude Code: If `{APP_NAME}` already exists in production, stop and ask Annie how to proceed. Do not overwrite.

### Step 2 — Create venv and install dependencies
```bash
cd ~/apps/{APP_NAME}
/usr/bin/python3.11 -m venv venv
source venv/bin/activate
python --version  # Must show Python 3.11.x
pip install -r requirements.txt
pip install gunicorn
```
> Claude Code: Do not ever use `python -m venv venv` to create a virtual environment. The server’s python3 defaults to 3.10, but the apps use 3.11. Have Annie run `python --version` to verify the server returns `Python 3.11.Orc1` (as of March 2026). 

### Step 3 — Create logs directory
```bash
mkdir -p ~/apps/{APP_NAME}/logs
```

> Claude Code: Do not store logs in the root. Always use the logs/ directory.

### Step 4 — Test with gunicorn
```bash
gunicorn --bind 127.0.0.1:{PROD_PORT} --timeout 120 wsgi:app
```

### Step 5 — Database setup (skip if HAS_DATABASE=no)
> Same as staging but using production credentials and DB name.

### Step 6 — Update Nginx production config
```bash
# ⚠️ CRITICAL: View the CURRENT file first
sudo cat /etc/nginx/sites-available/annielytics.conf
```
> Claude Code: Show Annie the current config and confirm the new block before writing.

Add **both** blocks to `annielytics.conf` (same pattern as staging, with prod port and prod path):
```nginx
location /{APP_PATH_SEGMENT}/ {
    proxy_set_header Host $http_host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_set_header X-Forwarded-Host $host;
    proxy_set_header X-Forwarded-Prefix /{APP_PATH_SEGMENT};
    proxy_set_header X-Script-Name /{APP_PATH_SEGMENT};
    proxy_redirect off;
    proxy_pass http://127.0.0.1:{PROD_PORT}$request_uri;
    proxy_read_timeout 300;
    proxy_connect_timeout 300;
}

location /{APP_PATH_SEGMENT}/static/ {
    alias /home/anniecushing/apps/{APP_NAME}/static/;
    expires -1;
    add_header Cache-Control "no-cache, no-store, must-revalidate";
    add_header Pragma "no-cache";
}
```

```bash
sudo nginx -t && sudo systemctl reload nginx
```

### Step 7 — Create systemd service file
```bash
sudo nano /etc/systemd/system/{APP_NAME}.service
```

```ini
[Unit]
Description={APP_DISPLAY_NAME} Gunicorn Daemon
After=network.target

[Service]
User=anniecushing
Group=www-data
WorkingDirectory=/home/anniecushing/apps/{APP_NAME}
Environment="PATH=/home/anniecushing/apps/{APP_NAME}/venv/bin"
Environment="FLASK_ENV=production"
Environment="PYTHONUNBUFFERED=1"
Environment="SCRIPT_NAME=/{APP_PATH_SEGMENT}"
ExecStart=/home/anniecushing/apps/{APP_NAME}/venv/bin/gunicorn \
    --workers 3 \
    --bind 127.0.0.1:{PROD_PORT} \
    --timeout 300 \
    --error-logfile /home/anniecushing/apps/{APP_NAME}/logs/error.log \
    --access-logfile /home/anniecushing/apps/{APP_NAME}/logs/access.log \
    wsgi:app
Restart=always
RestartSec=5

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl daemon-reload
sudo systemctl start {APP_NAME}
sudo systemctl enable {APP_NAME}
sudo systemctl status {APP_NAME}
```

### ✅ Production sign-off
> Confirm the app works at `{BASE_URL_PROD}`.
> ⚠️ Update the port registry in this file and in CLAUDE.md before closing out.

---

## Git Workflow

```bash
# Standard deploy flow from local
git add .
git commit -m "deploy: {APP_NAME} ready for server"
git push origin main

# On server (pull instead of drag-and-drop for updates)
cd ~/apps/{APP_NAME}
git pull origin main

# After a git pull, always restart the service
sudo systemctl restart {APP_NAME}
sudo systemctl status {APP_NAME}
```

> For the initial deploy, drag-and-drop via VS Code SSH is fine.
> For all subsequent updates, use `git pull` on the server — never drag-and-drop over an existing app.

### Branch discipline: always merge to main before starting a new branch

Before creating any new feature or fix branch, the current branch MUST be merged to main so the new branch starts from up-to-date main. Skipping this step strands unmerged work and breaks staging when the new branch is checked out there.

```bash
# Step 1: Merge current feature branch to main (only after Annie confirms)
git checkout main
git pull origin main
git merge <current-feature-branch> --no-edit
git push origin main

# Step 2: Sync staging to main
ssh anniecushing@208.109.215.51 "cd ~/apps/staging/{APP_NAME} && git checkout main && git pull origin main && sudo systemctl restart {APP_NAME}-staging"

# Step 3: Only now create the new branch off current main
git checkout -b <new-branch-name>
```

If the current branch has unmerged work Annie has not yet signed off on, STOP. Do not branch the new work from a stale main. Ask Annie how to proceed.

---

## Troubleshooting

```bash
# Check service logs
sudo journalctl -u {APP_NAME} -n 50

# Check app logs
tail -f ~/apps/{APP_NAME}/logs/error.log
tail -f ~/apps/{APP_NAME}/logs/access.log

# Check Nginx logs
sudo tail -f /var/log/nginx/error.log

# Restart a service
sudo systemctl restart {APP_NAME}

# Verify port is in use (confirms app is running)
sudo ss -tlnp | grep {PROD_PORT}
```