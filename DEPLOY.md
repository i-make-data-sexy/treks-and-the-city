# DEPLOY.md: Treks and the City

> Claude Code: read this whole file before taking any deployment action.
> Never develop on `main`. Always branch off an up-to-date `main` first.
> Every deploy, staging or production, goes through `scripts/deploy.py`
> (see "Deploying" below). Never construct the SSH, `git`, or
> `systemctl` steps by hand, even for a one-line change. See
> `CLAUDE.md`'s "Deploying" section for why.

---

## App Variables

```
APP_NAME          = treks-and-the-city
APP_DISPLAY_NAME  = Treks & the City
STAGING_PORT      = 8027 (in use)
PROD_PORT         = 8028 (in use)
APP_PATH_SEGMENT  = tools/treks-and-the-city
BASE_URL_PROD     = https://www.annielytics.com/tools/treks-and-the-city/
BASE_URL_STAGING  = https://staging.annielytics.com/tools/treks-and-the-city/
HAS_DATABASE      = yes, SQLite (no Postgres, no migrations)
AUTH              = Authlib (Google Sign-In), no Firebase
```

---

## Port Registry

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

---

## Server Paths

```
Staging:     /home/anniecushing/apps/staging/treks-and-the-city/
Production:  /home/anniecushing/apps/treks-and-the-city/
Shared data: /home/anniecushing/apps/shared/treks-and-the-city/
Python:      /usr/bin/python3.11 on the server, 3.11.5 locally

Nginx configs:
  Production:  /etc/nginx/sites-available/annielytics.conf
  Staging:     /etc/nginx/sites-available/staging.annielytics.conf
```

---

## The shared database

Staging and production point at the **same** SQLite file,
`~/apps/shared/treks-and-the-city/places.db`, set via `DATABASE_PATH`
in each app's `.env`. There is nothing to sync between those two
environments; they cannot drift apart because they are the same file.
A schema change or a data operation tried on staging reaches production
data immediately, so treat staging exactly as carefully as production
for anything that writes. The shared folder also holds the live,
writable copies of `taxonomy.json` and `list_selections.json`, each
seeded from the tracked file in the git checkout the first time it is
missing, and the chat usage ledger (`chat_usage.db`, named by
`CHAT_DB_PATH` in `.env`).

Local development is a genuinely separate SQLite file
(`data/places.db` in the checkout), reconciled with the shared file by
`scripts/sync_library.py`, which `scripts/deploy.py` runs automatically
as its last step. See `services/library_sync.py`'s module docstring for
the full history.

---

## Environment file (`.env`)

Each environment (local, staging, production) has its own `.env` at
its app root, loaded by `python-dotenv` from `services/config.py`, not
by systemd. The variable names:

```
FLASK_ENV=production
SECRET_KEY=<a real generated value, never the dev-only default in production>
GOOGLE_MAPS_API_KEY=
ANTHROPIC_API_KEY=
ANTHROPIC_MODEL=
HOME_LAT=
HOME_LNG=
CHAT_DB_PATH=        # explicit path to the shared chat_usage.db on the servers
APP_ENV=
GOOGLE_CLIENT_ID=
GOOGLE_CLIENT_SECRET=
DATABASE_PATH=       # the shared places.db on the servers
```

Generate a `SECRET_KEY` with:
```bash
python3 -c "import secrets; print(secrets.token_hex(32))"
```

`services/config.py` refuses to resolve to production with no
`SECRET_KEY` set, or with it left at the development default.

---

## Deploying, always through `scripts/deploy.py`

```bash
python3 scripts/deploy.py staging
python3 scripts/deploy.py production
python3 scripts/deploy.py both
python3 scripts/deploy.py staging --branch feat/something
python3 scripts/deploy.py both --no-sync
```

Production always deploys `main`; the script refuses a branch other
than `main` for production. Each run: `git fetch` / `checkout` / `pull`
on the target, backs up the database into `data/backups/`, restarts
the systemd service, waits for it to report active, and smoke-tests the
home page over the app's own URL prefix. It then runs
`scripts/sync_library.py` to reconcile the three libraries, unless
`--no-sync` is passed (only on Annie's explicit say-so for that one
deploy).

`scripts/deploy.py` does not install Python packages. After a
`requirements.txt` or `constraints.txt` change, install into the
target's existing venv by hand before or after the deploy:
```bash
ssh -i ~/.ssh/id_ed25519_imds anniecushing@208.109.215.51 \
  "cd ~/apps/staging/treks-and-the-city && venv/bin/python3 -m pip install -r requirements.txt -c constraints.txt"
```

---

## systemd units

Staging (`/etc/systemd/system/treks-and-the-city-staging.service`):
```ini
[Service]
User=anniecushing
Group=www-data
WorkingDirectory=/home/anniecushing/apps/staging/treks-and-the-city
Environment="PATH=/home/anniecushing/apps/staging/treks-and-the-city/venv/bin"
Environment="FLASK_ENV=production"
Environment="PYTHONUNBUFFERED=1"
Environment="SCRIPT_NAME=/tools/treks-and-the-city"
ExecStart=/home/anniecushing/apps/staging/treks-and-the-city/venv/bin/gunicorn \
    --workers 3 --bind 127.0.0.1:8027 --timeout 300 \
    --error-logfile .../logs/error.log --access-logfile .../logs/access.log \
    wsgi:app
Restart=always
RestartSec=5
```

Production is the same shape, with its own `WorkingDirectory`, port
`8028`, and no `-staging` suffix on the service name.

`SCRIPT_NAME` is what Flask and Werkzeug read to resolve the URL
prefix; nginx's `X-Forwarded-Prefix` and `X-Script-Name` headers
(below) are not read by anything in this app. `.env` is loaded by
python-dotenv at app start, not by systemd, so it is not repeated as
`Environment=` lines here.

Read the service log after any restart:
```bash
ssh -i ~/.ssh/id_ed25519_imds anniecushing@208.109.215.51 \
  "sudo journalctl -u treks-and-the-city-staging -n 20 --no-pager"
```

---

## Nginx

Both configs carry the same two blocks, pointed at the matching port
and checkout:
```nginx
location /tools/treks-and-the-city/ {
    proxy_set_header Host $http_host;
    proxy_set_header X-Real-IP $remote_addr;
    proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
    proxy_set_header X-Forwarded-Proto $scheme;
    proxy_set_header X-Forwarded-Host $host;
    proxy_redirect off;
    proxy_pass http://127.0.0.1:8027$request_uri;  # 8028 in production
    proxy_read_timeout 300;
    proxy_connect_timeout 300;
}

location /tools/treks-and-the-city/static/ {
    alias /home/anniecushing/apps/staging/treks-and-the-city/static/;  # no "staging/" in production
    expires -1;
    add_header Cache-Control "no-cache, no-store, must-revalidate";
    add_header Pragma "no-cache";
}
```

After any edit:
```bash
sudo nginx -t && sudo systemctl reload nginx
```
Back up the file in `/etc/nginx/backup/` before editing, per
`~/.claude/rules/security/server-security.md`, and log the change in
the PCI Network Security Change Log.

Staging sits behind a password; Cloudflare returns 403 to a direct
`curl`, so every health check hits gunicorn directly on its loopback
port from the server, with the production `Host` header.

---

## Health checks

```bash
ssh -i ~/.ssh/id_ed25519_imds anniecushing@208.109.215.51 \
  "for p in '' map/ listing/125-carder-rd/ auth/login/ sitemap.xml manifest.webmanifest sw.js no-such-page/ manage/quick-add/ tags/; do curl -s -o /dev/null -H 'Host: www.annielytics.com' -w \"%{http_code} /\$p\n\" http://127.0.0.1:8027/tools/treks-and-the-city/\$p; done"
```
(Use `8028` for production.) Healthy output is six 200s, a 301 for
`map/`, a 404 for `no-such-page/`, and a 302 to the login for
`manage/quick-add/` and `tags/`.

---

## Troubleshooting

```bash
sudo journalctl -u treks-and-the-city -n 50        # production service log
sudo journalctl -u treks-and-the-city-staging -n 50 # staging service log
tail -f ~/apps/treks-and-the-city/logs/error.log
tail -f ~/apps/treks-and-the-city/logs/access.log
sudo tail -f /var/log/nginx/error.log
sudo ss -tlnp | grep 8028
```

---

## Branch discipline

Every change goes on its own branch off an up-to-date `main`:
```bash
git checkout main && git pull && git checkout -b <type>/<name>
```
Never branch off another feature branch, and never merge one feature
branch into another. Merge each approved branch into `main` on its
own, then deploy `main`. See `CLAUDE.md`'s "Branching" section for the
2026-10-04 incident this guards against.

Merging to `main` and deploying to production both need Annie's
explicit go-ahead, every time; pushing a branch after committing to it
does not.