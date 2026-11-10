# Free deployment guide (Oracle free VM + Cloudflare free + a cheap domain)

Replace `yourdomain.com` everywhere with your real domain. Three addresses are used:

- `app.yourdomain.com` the web app (Cloudflare Pages)
- `api.yourdomain.com` the backend (your Oracle VM)
- `cdn.yourdomain.com` the exercise GIFs (your Oracle VM, cached by Cloudflare)

Screens change over time. If a button name differs, look for the closest one.

## Phase 1. Domain and Cloudflare

1. Buy the domain at Hostinger. Buy only the domain, not a hosting plan. Check the renewal price before paying.
2. Create a free account at cloudflare.com. Choose Add a site, enter the domain, pick the Free plan.
3. Cloudflare shows two nameservers. In Hostinger open the domain, find Nameservers, choose custom, paste both.
4. Wait until Cloudflare shows the site as Active (minutes to a day).
5. In Cloudflare SSL/TLS: set the mode to Full (strict).
6. In Cloudflare SSL/TLS, Origin Server, Create Certificate. Use hostnames `*.yourdomain.com` and `yourdomain.com`, validity 15 years. Keep the two texts it shows (certificate and private key). You paste them on the VM in Phase 3.

## Phase 2. The Oracle VM

1. Create an Always Free VM (Ubuntu 22.04 or 24.04). Download the SSH key. Note the public IP.
2. In the Oracle console open the VM's subnet security list and add ingress rules for TCP ports 80 and 443 from 0.0.0.0/0.
3. Connect from PowerShell: `ssh -i path\to\key ubuntu@VM_IP`
4. On the VM:
```
sudo apt update && sudo apt -y upgrade
sudo iptables -I INPUT 6 -m state --state NEW -p tcp --dport 80 -j ACCEPT
sudo iptables -I INPUT 6 -m state --state NEW -p tcp --dport 443 -j ACCEPT
sudo apt -y install netfilter-persistent nginx postgresql redis-server build-essential libpq-dev git software-properties-common
sudo netfilter-persistent save
sudo add-apt-repository -y ppa:deadsnakes/ppa
sudo apt update && sudo apt -y install python3.11 python3.11-venv python3.11-dev
```
5. Cloudflare DNS records (DNS, Add record), all type A, target the VM IP, Proxied (orange cloud) ON:
   - `api`
   - `cdn`

## Phase 3. Nginx certificate

On the VM create the two files from Phase 1 step 6:
```
sudo nano /etc/ssl/cf-origin.pem
sudo nano /etc/ssl/cf-origin.key
sudo chmod 600 /etc/ssl/cf-origin.key
```
Paste the certificate into the first and the private key into the second.

## Phase 4. Database and Redis

Postgres (choose your own strong password and keep it):
```
sudo -u postgres psql -c "CREATE USER gymapp WITH PASSWORD 'CHOOSE_A_STRONG_PASSWORD';"
sudo -u postgres psql -c "CREATE DATABASE gym_app OWNER gymapp;"
```
Postgres listens only on the VM itself by default. Leave it that way.

Redis needs two separate instances: a durable one (keeps data) and a cache (may evict).
```
sudo sed -i 's/^appendonly no/appendonly yes/' /etc/redis/redis.conf
sudo systemctl enable --now redis-server
sudo tee /etc/systemd/system/redis-cache.service >/dev/null <<'EOF'
[Unit]
Description=Redis cache
After=network.target
[Service]
ExecStart=/usr/bin/redis-server --port 6380 --bind 127.0.0.1 --maxmemory 256mb --maxmemory-policy allkeys-lru --save ""
Restart=always
User=redis
[Install]
WantedBy=multi-user.target
EOF
sudo systemctl enable --now redis-cache
redis-cli -p 6379 ping
redis-cli -p 6380 ping
```
Both should answer PONG.

## Phase 5. The code on the VM

After you have pushed the code to GitHub (private repo), on the VM:
```
sudo mkdir -p /opt/gymapp && sudo chown ubuntu:ubuntu /opt/gymapp
git clone https://github.com/YOU/YOUR-REPO.git /opt/gymapp
cd /opt/gymapp
python3.11 -m venv .venv
.venv/bin/pip install -r requirements.txt
```
For a private repo, GitHub asks for a username and a personal access token as the password (GitHub, Settings, Developer settings, Tokens, read-only access to this repo).

Until you push, you can copy the folder from your PC instead: `scp -r` the project (without `frontend/node_modules`, `.venv` and `.env*`).

## Phase 6. Settings file

Make secrets (run three times, one for each value):
```
python3.11 -c "import secrets; print(secrets.token_urlsafe(48))"
```
Create `/etc/gymapp.env` (`sudo nano /etc/gymapp.env`):
```
FLASK_ENV=production
SECRET_KEY=PASTE_SECRET_1
JWT_CURRENT_KID=prod-1
JWT_KEY_CURRENT=PASTE_SECRET_2
DATABASE_URL=postgresql+psycopg://gymapp:YOUR_DB_PASSWORD@localhost:5432/gym_app
REDIS_DURABLE_URL=redis://localhost:6379/0
REDIS_CACHE_URL=redis://localhost:6380/0
GOOGLE_CLIENT_ID=FILL_IN_PHASE_9
CORS_ORIGINS=https://app.yourdomain.com
ALERT_CAUSE_ANALYSIS_ENABLED=false
SLACK_ALERTS_ENABLED=false
SLACK_WEBHOOK_URL=
```
Then `sudo chmod 600 /etc/gymapp.env`. Never put this file in git.

## Phase 7. Create the tables and load the exercises

```
cd /opt/gymapp
set -a; . /etc/gymapp.env; set +a
.venv/bin/alembic upgrade head
.venv/bin/python -m app.gym.loader
```
The second command prints `gym exercises 1275`.

## Phase 8. Run the backend all the time

```
sudo tee /etc/systemd/system/gymapp.service >/dev/null <<'EOF'
[Unit]
Description=Gym app API
After=network.target postgresql.service redis-server.service redis-cache.service
[Service]
User=ubuntu
WorkingDirectory=/opt/gymapp
EnvironmentFile=/etc/gymapp.env
ExecStart=/opt/gymapp/.venv/bin/gunicorn wsgi:app --worker-class gthread --workers 2 --threads 8 --max-requests 500 --max-requests-jitter 50 --timeout 120 --bind 127.0.0.1:8000
Restart=always
[Install]
WantedBy=multi-user.target
EOF
sudo systemctl daemon-reload
sudo systemctl enable --now gymapp
curl http://127.0.0.1:8000/healthz
```
The last command should show status ok.

Nginx for the API and the GIFs. Create `/etc/nginx/sites-available/gymapp`:
```
server {
    listen 443 ssl;
    server_name api.yourdomain.com;
    ssl_certificate /etc/ssl/cf-origin.pem;
    ssl_certificate_key /etc/ssl/cf-origin.key;
    client_max_body_size 1m;
    location / {
        proxy_pass http://127.0.0.1:8000;
        proxy_set_header Host $host;
        proxy_set_header X-Forwarded-For $http_cf_connecting_ip;
        proxy_set_header X-Forwarded-Proto https;
    }
}
server {
    listen 443 ssl;
    server_name cdn.yourdomain.com;
    ssl_certificate /etc/ssl/cf-origin.pem;
    ssl_certificate_key /etc/ssl/cf-origin.key;
    root /var/www/cdn;
    location /static/exercisedb_gifs/ {
        add_header Cache-Control "public, max-age=2592000";
        add_header Access-Control-Allow-Origin "*";
        try_files $uri =404;
    }
    location / { return 404; }
}
```
The line `X-Forwarded-For $http_cf_connecting_ip` matters: the app reads the last address in that header as the user's IP for rate limits. Without it every user would look like the same Cloudflare address and get blocked together.

Upload the GIFs. On your PC in PowerShell, in the project folder:
```
tar -czf gifs.tgz -C app\static exercisedb_gifs
scp -i path\to\key gifs.tgz ubuntu@VM_IP:~
```
On the VM:
```
sudo mkdir -p /var/www/cdn/static
sudo tar -xzf ~/gifs.tgz -C /var/www/cdn/static
sudo ln -s /etc/nginx/sites-available/gymapp /etc/nginx/sites-enabled/
sudo rm -f /etc/nginx/sites-enabled/default
sudo nginx -t && sudo systemctl reload nginx
```
Test from your PC:
```
curl https://api.yourdomain.com/healthz
curl -I https://cdn.yourdomain.com/static/exercisedb_gifs/0001.gif
```
Run the second one twice. The second answer should show `cf-cache-status: HIT`.

In Cloudflare Caching, Cache Rules, add a rule for host `cdn.yourdomain.com`: eligible for cache, edge TTL 1 month.

## Phase 9. Google sign-in

1. Go to console.cloud.google.com and create a project (free, no billing needed).
2. APIs and Services, OAuth consent screen: User type External. Fill app name, your email, and the links `https://app.yourdomain.com/privacy.html` and `https://app.yourdomain.com/terms.html`. Add your friends' Gmail addresses as Test users (up to 100). Publish later for the public.
3. Credentials, Create credentials, OAuth client ID, Web application. Under Authorized JavaScript origins add `https://app.yourdomain.com` (and `http://localhost:5174` for local work). Leave redirect URIs empty.
4. Copy the Client ID into `GOOGLE_CLIENT_ID` in `/etc/gymapp.env`, then `sudo systemctl restart gymapp`.

## Phase 10. The web app on Cloudflare Pages

1. Push the code to GitHub. In Cloudflare, Workers and Pages, Create, Pages, connect the repo.
2. Settings: root directory `frontend`, build command `npm run build`, output directory `dist`.
3. Environment variables (build time):
   - `VITE_API_URL` = `https://api.yourdomain.com`
   - `VITE_ASSET_URL` = `https://cdn.yourdomain.com`
4. Deploy. Then in the Pages project add the custom domain `app.yourdomain.com`.
5. The file `frontend/public/_headers` is picked up automatically (CSP, HSTS and the other headers).
6. Open the site, open the browser console (F12), click Google sign-in. If the console says "Refused to load", the CSP needs that address added to `_headers`.

## Phase 11. Backups

On the VM:
```
cd /opt/gymapp && chmod +x scripts/backup_db.sh
set -a; . /etc/gymapp.env; set +a
BACKUP_DIR=/var/backups/gymapp scripts/backup_db.sh
```
(create the folder first with `sudo mkdir -p /var/backups/gymapp && sudo chown ubuntu /var/backups/gymapp`). Then daily at 3 am with `crontab -e`:
```
0 3 * * * . /etc/gymapp.env; export DATABASE_URL; BACKUP_DIR=/var/backups/gymapp /opt/gymapp/scripts/backup_db.sh >> /var/log/gymapp_backup.log 2>&1
0 4 * * 0 cd /opt/gymapp && set -a && . /etc/gymapp.env && set +a && .venv/bin/python scripts/cleanup_expired_refresh_tokens.py
```
Copy backups off the VM, free: install `rclone` and connect Google Drive (`rclone config`, then `rclone copy /var/backups/gymapp gdrive:gymapp-backups` in a daily cron). The privacy page promises that backups are kept for at most 30 days, so also delete old ones in the same cron: `rclone delete gdrive:gymapp-backups --min-age 30d`, and keep `BACKUP_KEEP=30` for the copies on the VM. Do this, because a backup on the same VM is lost if the VM is lost.

Test a restore once into an empty database:
```
sudo -u postgres createdb gym_restore_test
gunzip -c /var/backups/gymapp/FILE.sql.gz | sudo -u postgres psql gym_restore_test
sudo -u postgres psql gym_restore_test -c "select count(*) from gym_exercises;"
sudo -u postgres dropdb gym_restore_test
```

## Phase 12. Alerts

1. Uptime: create a free UptimeRobot account. Add two HTTPS monitors: `https://api.yourdomain.com/healthz` and `https://app.yourdomain.com`. Send alerts to your email.
2. Errors to Slack: create a free Slack workspace, create an app with an Incoming Webhook (api.slack.com/apps), copy the webhook URL. In `/etc/gymapp.env` set `SLACK_ALERTS_ENABLED=true` and `SLACK_WEBHOOK_URL=...`, restart `gymapp`.

## Phase 13. Final checks

1. Open `https://app.yourdomain.com` on your phone, sign in with a test-user Gmail, finish onboarding, log a workout, add water, refresh the page, close the workout midway and reopen it.
2. Check the exercise pictures load from `cdn.yourdomain.com` (browser Network tab).
3. Run securityheaders.com on the app and the API.
4. Stop the API on purpose (`sudo systemctl stop gymapp`) and confirm UptimeRobot alerts you, then start it again.

## Updating later

```
cd /opt/gymapp && git pull
.venv/bin/pip install -r requirements.txt
set -a; . /etc/gymapp.env; set +a
.venv/bin/alembic upgrade head && .venv/bin/python -m app.gym.loader
sudo systemctl restart gymapp
```
Cloudflare Pages rebuilds the web app by itself when you push.

## Extra safety, optional

- Only let Cloudflare reach the VM: in the Oracle security list, change the source of ports 80 and 443 from `0.0.0.0/0` to the Cloudflare address list at cloudflare.com/ips. This stops anyone from skipping Cloudflare.
- Oracle may reclaim a free VM that stays almost idle for a long time. Keep the off-VM backup current.

## Phase 14. Automatic updates from GitHub

Pushing to `main` runs the tests (`.github/workflows/ci.yml`). When they pass, `.github/workflows/deploy.yml` updates the server by running `scripts/deploy.sh` over SSH. The web app on Cloudflare Pages rebuilds by itself.

One-time setup:

1. On your PC make a key only for deploying: `ssh-keygen -t ed25519 -f deploy_key -N ""`
2. On the VM add the public key (`deploy_key.pub`) as a new line in `~/.ssh/authorized_keys`.
3. In the GitHub repo open Settings, Secrets and variables, Actions, and add three secrets:
   - `VM_HOST` the VM's public IP
   - `VM_USER` `ubuntu`
   - `VM_SSH_KEY` the full text of the private file `deploy_key`
4. Delete the private `deploy_key` file from your PC after you have stored it in GitHub.
5. On the VM make the script runnable: `chmod +x /opt/gymapp/scripts/*.sh`

What a deploy does: it takes a database backup, checks out the new code, installs packages, runs the migrations and reloads the exercises, restarts the app, and waits for `/healthz` to answer. If any step fails it returns to the previous code and restarts. A database migration that already ran is not undone by that, so keep migrations safe to run while the old code is still serving (add columns, do not drop them) and use the pre-deploy backup if you ever need to go back.

## Phase 15. The admin portal

The admin page (`frontend/admin.html`) is built with the same project. It is a second Cloudflare Pages site so it can have its own lock.

1. In `/etc/gymapp.env` on the VM add `ADMIN_EMAILS=you@gmail.com` (one or more Google accounts you control, comma separated, no spaces). Restart: `sudo systemctl restart gymapp`.
2. In Cloudflare, Workers and Pages, create a second Pages project from the same repo with root directory `frontend`, build command `npm run build`, output directory `dist`, and the same two build variables (`VITE_API_URL`, `VITE_ASSET_URL`).
3. Add the custom domain `admin.yourdomain.com` to that project. The admin screen is at `https://admin.yourdomain.com/admin.html`.
4. In the Google Cloud console add `https://admin.yourdomain.com` to the Authorized JavaScript origins of the same OAuth client.
5. Add `https://admin.yourdomain.com` to `CORS_ORIGINS` in `/etc/gymapp.env` (comma separated with the app origin) and restart.
6. Put a second lock in front: Cloudflare Zero Trust, Access, Applications, add a self-hosted application for `admin.yourdomain.com` with a policy that allows only your email. It is free for up to 50 people.
7. Check: signed in with an allowed account the portal opens; with any other Google account it says "not authorised"; every Reveal click appears in the `admin_audit` table.

## Phase 16. Server load history

The admin portal has a Server load screen. It shows the live numbers on its own, but it needs one small job to record a sample every minute so it can draw history and judge whether the server is under strain.

On the VM run `crontab -e` and add:
```
* * * * * cd /opt/gymapp && set -a && . /etc/gymapp.env && set +a && .venv/bin/python scripts/collect_server_metrics.py >> /var/log/gymapp_metrics.log 2>&1
```
It also deletes samples older than 14 days. After a few minutes the Server load screen shows "Recording every minute". Its verdict says "Upgrade recommended" when the server is busy for more than a quarter of the day, or in danger for 10 minutes or more.

If the server has only 1 GB of memory, add a 2 GB swap file first so the system does not kill programs when memory is short:
```
sudo fallocate -l 2G /swapfile && sudo chmod 600 /swapfile && sudo mkswap /swapfile && sudo swapon /swapfile
echo '/swapfile none swap sw 0 0' | sudo tee -a /etc/fstab
```

