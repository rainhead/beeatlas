# Notes Write Layer — Go-Live Runbook + WRITE-04 Launch Gate

> **RETIRED 2026-10-24; the write layer itself was removed on 2026-12-21** ([ADR 0051](../adr/0051-beeatlas-is-a-static-site.md)). This is how the write API went live on maderas, behind Apache, in 2026-07. BeeAtlas moved to the Fly app on 2026-10-23 ([ADR 0042](../adr/0042-beeatlas-moves-to-fly-as-one-stateful-machine.md)), where Caddy proxies the API (`fly/Caddyfile`) and `fly.toml` sets the write switches. Kept for the history; operate production with [fly-machine.md](fly-machine.md).

**Covers:** WRITE-01 (served on real infra via Waitress + Apache `mod_proxy_http`) +
WRITE-04 (public writes gated on the proven restore)
**Phase:** 178 (Thin Write Layer + iNat OAuth)
**Related:** [Notes Store DR Runbook](./notes-store-dr.md) (the 177-07 restore Drill Log this
gate references), `api/config.py`, `api/serve.py`, `api/secrets.example.toml`

**Serving pivot (D-17/D-18):** the vhost reverse-proxies a persistent Waitress loopback
process via `mod_proxy_http`. The previously-considered FastCGI-bridge deployment shape
(a decade-stale, unmaintained CGI bridge package + a wrapper script) was rejected
2026-07-03 — see CONTEXT.md D-17 for the rationale. Do not reintroduce it.

---

## Part A — Apache go-live (mod_proxy_http vhost)

Run on maderas. Requires interactive `sudo` (maderas has no passwordless sudo).

### A1. Enable the required Apache modules

```bash
sudo a2enmod proxy proxy_http headers
sudo systemctl restart apache2   # or: sudo apachectl graceful
```

### A2. Obtain the TLS certificate (certbot)

```bash
sudo certbot certonly --apache -d api.beeatlas.net
```

Confirms the `api.beeatlas.net` A-record (added by this plan's CDK change, `ApiA` →
`45.79.96.48`) resolves before issuing.

### A3. Create the `api.beeatlas.net` vhost

The Waitress loopback port is `api.config.SERVE_PORT` (default `8080`; overridable via
`[serve] port` in `api/secrets.toml` or a `SERVE_PORT` env var — confirm the actual value
in use before writing the vhost).

```apache
<VirtualHost *:443>
    ServerName api.beeatlas.net

    SSLEngine on
    SSLCertificateFile      /etc/letsencrypt/live/api.beeatlas.net/fullchain.pem
    SSLCertificateKeyFile   /etc/letsencrypt/live/api.beeatlas.net/privkey.pem

    ProxyPreserveHost On
    # retry=0: without it, one refused connection (e.g. Waitress restarting) puts the
    # proxy worker in an error state and Apache serves 503 for retry=60s (default)
    # WITHOUT re-trying the backend — even after Waitress is back. For a single
    # loopback backend the error-state cache is pure downside.
    ProxyPass        / http://127.0.0.1:8080/ retry=0
    ProxyPassReverse / http://127.0.0.1:8080/

    # Waitress/Flask trusts exactly one Apache hop via ProxyFix (api/main.py).
    # Without this header, ProxyFix cannot tell Flask the original request was HTTPS,
    # breaking Secure-cookie and redirect-URI logic (T-178-22/T-178-25).
    RequestHeader set X-Forwarded-Proto "https"
</VirtualHost>

<VirtualHost *:80>
    ServerName api.beeatlas.net
    RewriteEngine On
    RewriteRule ^ https://%{HTTP_HOST}%{REQUEST_URI} [L,R=301]
</VirtualHost>
```

Replace the port in both `ProxyPass`/`ProxyPassReverse` lines if `SERVE_PORT` differs
from the `8080` default.

Save this block to `/etc/apache2/sites-available/api.beeatlas.net.conf` (maderas runs the
Debian/Ubuntu Apache layout — same as the `a2enmod` calls above), then enable the site
(symlinks it into `sites-enabled/`) and reload. `certbot certonly --apache` only issues the
cert; it does **not** write this vhost, so A3 is manual — and it must run **after** A2 (the
vhost references `/etc/letsencrypt/live/api.beeatlas.net/…`, which A2 creates).

```bash
sudo nano /etc/apache2/sites-available/api.beeatlas.net.conf   # paste the <VirtualHost> block above
sudo a2ensite api.beeatlas.net
sudo apachectl configtest
sudo systemctl reload apache2
```

### A4. Deploy the `api/` tree + set the store path

```bash
cd ~/dev/beeatlas
git pull
export NOTES_DB_PATH=$HOME/beeatlas-store/notes.db   # matches notes-store-dr.md §2
```

Confirm `api/secrets.toml` exists (copy from `api/secrets.example.toml` if this is the
first deploy) and fill in the real `client_secret` (iNat → Account → Applications → the
registered BeeAtlas app) and `signing_key`
(`python -c "import secrets; print(secrets.token_urlsafe(64))"`). Leave
`[launch] writes_enabled = false` for now — Part C below governs when that flips.

---

## Part B — Waitress supervisor (D-18)

Waitress (`api/serve.py`) is a **persistent** process — it needs a supervisor to start on
boot and restart on crash. **First confirm whether maderas has systemd** (the "no
systemd" assumption behind the original, now-superseded deployment plan was never
verified):

```bash
systemctl --version   # present -> use Branch B1
pidof systemd          # PID 1 is systemd -> use Branch B1; otherwise -> Branch B2
```

Record which branch was used in the plan's SUMMARY.

### B1. systemd present — `--user` unit

Launch through `uv run` (not the venv python directly) so the environment is synced
against the committed `uv.lock` before every start — a `git pull` that adds dependencies
can never crash-loop the service on `ModuleNotFoundError`. `--frozen` asserts the
lockfile instead of re-resolving, so boot-time starts are deterministic. systemd user
units don't inherit your shell PATH: use the absolute `uv` path (`which uv`; shown here
as `%h/.local/bin/uv` — adjust if yours differs).

```ini
# ~/.config/systemd/user/beeatlas-api.service
[Unit]
Description=BeeAtlas auth+write API (Waitress)
After=network.target

[Service]
WorkingDirectory=%h/dev/beeatlas
Environment=NOTES_DB_PATH=%h/beeatlas-store/notes.db
ExecStart=%h/.local/bin/uv run --frozen --project %h/dev/beeatlas/data python -m api.serve
Restart=on-failure
RestartSec=5

[Install]
WantedBy=default.target
```

```bash
loginctl enable-linger $USER        # keeps the user unit running without an active login session
systemctl --user daemon-reload
systemctl --user enable --now beeatlas-api
systemctl --user status beeatlas-api
```

Restart to pick up code/secrets changes:

```bash
systemctl --user restart beeatlas-api
```

### B2. No systemd — cron `@reboot` (+ optional keepalive)

Same `uv run --frozen` rationale as B1 (cron's PATH is minimal too — absolute `uv` path):

```cron
# crontab -e
@reboot NOTES_DB_PATH=$HOME/beeatlas-store/notes.db $HOME/.local/bin/uv run --frozen --project $HOME/dev/beeatlas/data python -m api.serve >> $HOME/beeatlas-api.log 2>&1

# Optional: per-minute keepalive so a crashed process restarts without a full reboot.
# flock prevents overlapping launches if the process is already running.
* * * * * flock -n $HOME/.beeatlas-api.lock -c 'pgrep -f "api.serve" > /dev/null || (NOTES_DB_PATH=$HOME/beeatlas-store/notes.db $HOME/.local/bin/uv run --frozen --project $HOME/dev/beeatlas/data python -m api.serve >> $HOME/beeatlas-api.log 2>&1 &)'
```

Restart to pick up code/secrets changes (no service manager to ask, so kill and let the
keepalive/next reboot relaunch it — or manually re-run the serve command in the
background after killing the old PID):

```bash
pkill -f "api.serve"
# then either wait for the keepalive cron (<=1 min) or relaunch manually:
NOTES_DB_PATH=$HOME/beeatlas-store/notes.db $HOME/.local/bin/uv run --frozen --project $HOME/dev/beeatlas/data python -m api.serve >> $HOME/beeatlas-api.log 2>&1 &
```

### B3. Confirm loopback binding + apply migration

```bash
# Must be listening on 127.0.0.1 only, never 0.0.0.0 (T-178-25)
ss -tlnp | grep 8080

cd ~/dev/beeatlas/data
NOTES_DB_PATH=$HOME/beeatlas-store/notes.db \
  uv run alembic -c notes_store/migrations/alembic.ini upgrade head
uv run alembic -c notes_store/migrations/alembic.ini current   # expect 0002
```

### B4. Smoke test

```bash
curl https://api.beeatlas.net/health
# expect: {"status": "ok"} over TLS

# Forced error must NOT leak a traceback (app.debug=False + generic handler;
# the debug-traceback footgun of the rejected deployment shape is gone under
# Waitress) — T-178-15
curl -i https://api.beeatlas.net/auth/callback   # malformed request, no code param

# Simulate a crash and confirm the supervisor restarts it.
# Two timing effects can make the follow-up curl 503 even when the restart worked:
#   - systemd waits RestartSec=5 before respawning, so sleep past that; and
#   - without retry=0 on ProxyPass, Apache serves 503 from the worker's error
#     state for up to 60s without re-trying the backend.
# The authoritative check is the service status + a direct loopback curl:
pkill -f "api.serve"; sleep 10
systemctl --user status beeatlas-api    # expect: active (running)
curl -s http://127.0.0.1:8080/health    # expect: {"status": "ok"} (Waitress restarted)
curl https://api.beeatlas.net/health    # via Apache; immediate with retry=0
```

---

## Part C — WRITE-04 launch checklist (public-writes gate)

Writes are **never truly "public"** — the allowlist (`data/roles_allowlist.toml`) gates
every write regardless of the flag below. WRITE-04's gate is: the allowlist +
the demonstrated restore + the `writes_enabled` flag, in this order:

1. **Confirm the 177-07 restore Drill Log shows PASS** —
   [`notes-store-dr.md` § Drill Log](./notes-store-dr.md#drill-log). As of 2026-07-03 the
   log shows `PASS ✅` (note count 3==3, schema version 0001==0001). Do not proceed past
   this step without a PASS row.
2. **`writes_enabled` defaults false** in `api/secrets.toml` `[launch]` and MUST stay
   false until step 1 is confirmed on *this* deployment. While false, `POST
   /api/write-check` (and any real write route) returns `503`.
3. **Go-live order:**
   1. Fill `api/secrets.toml` real secrets (Part A4).
   2. Deploy the vhost + start Waitress under the chosen supervisor (Parts A/B).
   3. Apply migration `0002` (Part B3) — the `users` table (D-08) must exist before
      login can mint the first internal user id.
   4. Flip `writes_enabled = true` in `api/secrets.toml [launch]` (or set the
      `WRITES_ENABLED` env var, which always overrides the toml value) and restart/reload
      the Waitress process (Part B1/B2 restart commands) so the new value takes effect.
   5. Add the first real author's iNat login to `data/roles_allowlist.toml` and commit —
      git history is the audit trail (D-07).
4. **The gate, restated:** writes are gated by three independent layers — the committed
   allowlist (who), the demonstrated restore (recoverability), and the `writes_enabled`
   flag (a kill switch). All three must be satisfied; flipping the flag alone does not
   make writes "public" because no one outside the allowlist can ever write.

Record the `503` → `200` transition and the restore confirmation in the plan's SUMMARY
when this checklist is executed (178-08 Task 3).

---

## Security UAT results — 2026-07-04 (178-09)

Run live against the deployed api.beeatlas.net (Waitress behind Apache `mod_proxy_http`)
in a real Chrome session (Claude-driven, operator-verified). Verdict: **PASS, all 7 items.**

| # | Check | Result | Evidence |
|---|-------|--------|----------|
| 1 | Sign-in E2E from beeatlas.net | PASS ✅ | Full OAuth round trip; header shows `rainhead (Author)` — exercised from the MAP page header (178-07 gap-fix wiring verified live) |
| 2 | No secret/token leak; session cookie flags | PASS ✅ | `document.cookie` empty + 0 JS-visible cookies (CookieStore API) while the session works ⇒ HttpOnly live-proven; no token/secret keys in local/sessionStorage; no `client_secret` in bundle/network/URLs; operator confirmed HttpOnly ✓ Secure ✓ SameSite=Strict on `beeatlas_session` in DevTools; site origin `beeatlas.net` carries zero cookies |
| 3 | Forged-author POST rejected | PASS ✅ | `POST /api/write-check` with `{"author_id": 999999}` → 200 with server-derived `{login: rainhead, role, uid}`; `999999` nowhere in the response. Anonymous same POST → 401 |
| 4 | Cross-origin POST blocked | PASS ✅ | Same POST from `https://example.com` console with `credentials:'include'` → CORS preflight failure (`TypeError: Failed to fetch`), request never sent; server-side Origin 403 gate is the second layer (unit-tested) |
| 5 | redirect_uri exact-match pin | PASS ✅ | Positive: live authorize URL carries exactly `https://api.beeatlas.net/auth/callback`. Negative: tampered `redirect_uri=https://api.beeatlas.net/evil` → iNat/Doorkeeper error page "The redirect uri included is not valid." |
| 6 | PKCE used (no plain fallback) | PASS ✅ | Live authorize URL carries `code_challenge` + `code_challenge_method=S256`; exchange succeeded with the verifier |
| 7 | Traceback guard under Waitress | PASS ✅ | `GET /auth/callback` (no params) → generic "Bad Request" page, no traceback markers in the HTML (`app.debug=False` + generic handler) |

Context: the flow cookie is `Secure; HttpOnly; SameSite=Lax` by design (Lax is load-bearing —
see the 2026-07-04 SameSite fix `b4ba0005`; the callback is a cross-site top-level navigation
from inaturalist.org). The long-lived `beeatlas_session` cookie is `Strict`.
