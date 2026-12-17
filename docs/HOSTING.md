# Putting SolfaSite online

## What you need

- A Linux server (VPS) with Docker Engine and the Docker Compose v2 plugin, 2 or
  more processors, 4 GB of memory at the least (8 GB is comfortable: reading
  staff sheets is the heavy part) and 40 GB of disk. The Podman Docker-CLI
  emulation and legacy `docker-compose` v1 provider are not supported. See the
  [Docker Engine installation guide](https://docs.docker.com/engine/install/) and
  [Compose plugin installation guide](https://docs.docker.com/compose/install/linux/).
  Shared web hosting will not do; it cannot run the score reader.
- A domain name, with A records for it and for its www. name pointing at the server
  (www. sends visitors to the plain name).

## Install on the VM

Ubuntu Server 24.04 LTS is a suitable choice. After configuring Docker's official
APT repository using the [Docker Engine installation guide](https://docs.docker.com/engine/install/ubuntu/),
install Git, OpenSSL, and Docker Engine with its Compose v2 plugin:

```
sudo apt-get update
sudo apt-get install -y git openssl ca-certificates curl
sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
sudo systemctl enable --now docker
sudo docker compose version
```

The last command must report Docker Compose v2, not `Emulate Docker CLI using
podman`. Do not install `podman-docker` or legacy `docker-compose` v1 for this
deployment. Run Docker commands with `sudo` unless you deliberately grant your
account membership in the `docker` group, which gives root-equivalent access.
Do not make `/var/run/docker.sock` world-writable.

No host Python, Node.js, Audiveris, Tesseract, PostgreSQL, Redis, or Caddy
installation is needed. The image and Compose stack provide those components.
Also configure DNS for the domain, permit inbound ports 22, 80 and 443 in the
VM/cloud firewall, and arrange SMTP credentials for password-reset email.

## Steps

1. On the server, get the code and make `.env.prod` beside `docker-compose.prod.yml`:

   ```
   DOMAIN=your-domain.com
   SECRET_KEY=<output of: openssl rand -hex 32>
   POSTGRES_PASSWORD=<output of: openssl rand -hex 24>
   SMTP_HOST=<from your email service>
   SMTP_PORT=587
   SMTP_USER=<from your email service>
   SMTP_PASSWORD=<from your email service>
   MAIL_FROM=SolfaSite <no-reply@your-domain.com>
   ```

   The email service sends the password reset links. Any service that gives SMTP
   details works. Verify your domain with it, or the emails land in spam.

   Never commit this file. Keep a copy somewhere safe.
2. Verify that `sudo docker compose version` reports Docker Compose v2. If the
   command prints `Emulate Docker CLI using podman`, it is still using Podman's
   compatibility wrapper; install and use Docker Engine with the Compose v2
   plugin before continuing.
3. Open only ports 22, 80 and 443 in the server's firewall.
4. Start it:

   ```
   sudo docker compose -f docker-compose.prod.yml --env-file .env.prod up -d --build
   ```

   HTTPS is set up by itself once the domain points at the server.
5. Check that `https://your-domain.com/ready` answers, then make an account and convert a score.

To update: get the new code and run the same command again. The database is
brought up to date on its own.

## Optional email MFA

Email-based multi-factor authentication is optional and can be enabled from
Account Settings after signing in. Enabling it sends a one-time code to the
account's email address; entering the six-digit code verifies the address and
turns MFA on. New sign-ins then require a fresh emailed code. Users can turn
MFA off from Account Settings after confirming their password. Configure working
SMTP settings in `.env.prod` before enabling it. After changing those settings,
rebuild the shared app image and recreate the API container so it receives the
updated environment:

```
sudo docker compose -f docker-compose.prod.yml --env-file .env.prod build migrate
sudo docker compose -f docker-compose.prod.yml --env-file .env.prod up -d --force-recreate api
```

If delivery fails, the API returns an email-unavailable error. Check
`sudo docker compose -f docker-compose.prod.yml --env-file .env.prod logs --tail=100 api`
for the SMTP provider's error response. The log does not include verification
codes or email contents.

## Troubleshooting startup

If Compose cannot connect to `/var/run/docker.sock`, check whether Docker is
running:

```
sudo systemctl enable --now docker
sudo systemctl status docker --no-pager
```

Use `sudo` for Docker commands, including the startup command above. If you want
to run them without `sudo`, add your account to the `docker` group and start a
new SSH session:

```
sudo usermod -aG docker "$USER"
```

Membership in the `docker` group grants root-equivalent access. Do not make the
Docker socket world-writable. If `docker.service` is not found, install Docker
Engine and the Compose plugin using the official installation instructions
above.

If the containers start but HTTPS is not ready, `DOMAIN` in `.env.prod` must be
the bare apex hostname, such as `solfasite.example.com` (no `https://` and no
`www.`). Caddy obtains a certificate for that hostname and `www.` plus the
`www`-to-apex redirect is then served by Caddy. If the logs show a request for
`www.www...`, remove `www.` from `DOMAIN`.

Both the apex and `www.` DNS records must point to this VM. If an AAAA record
exists, it must point to a working IPv6 address on this VM or be removed. Allow
inbound TCP ports 80 and 443 in the cloud firewall/security group and the
server firewall. A Let's Encrypt connection timeout means its validation server
cannot reach the VM on those ports; an HTTP response from another server (for
example Apache) means the hostname is not reaching this Caddy instance. Test
with your actual hostname, not the `your-domain.com` example:

```
getent ahosts solfasite.example.com www.solfasite.example.com
curl -I http://solfasite.example.com/ready
curl -I https://solfasite.example.com/ready
sudo docker compose -f docker-compose.prod.yml --env-file .env.prod logs caddy
```

Caddy is included in the Compose stack and retries certificate issuance
automatically once DNS and network access are correct.

## Import local SQLite data

The production app uses PostgreSQL. Do not copy `data/local.db` into the
PostgreSQL volume or point production at it; use the importer to transfer rows.
The source SQLite database is currently at migration `0005`, while the importer
maps its existing columns into the migrated production schema.

From the project root on Windows, create a consistent SQLite snapshot:

```
python -c "import sqlite3; source=sqlite3.connect(r'data\local.db'); target=sqlite3.connect(r'data\local-export.db'); source.backup(target); target.close(); source.close()"
```

Copy it to the server over SSH:

```
scp data/local-export.db azureuser@<VM-IP>:~/.hosting/SolfaSite/local-export.db
```

After the importer is available on the server, run this from its project
directory. The app stack must be up, and the importer refuses to write if the
production database already contains application rows:

```
sudo docker compose -f docker-compose.prod.yml --env-file .env.prod run --rm --no-deps \
  -v "$PWD/local-export.db:/tmp/local-export.db:ro" \
  api python scripts/import_local_sqlite.py /tmp/local-export.db
```

This imports database records only. The local Compose stack stores uploaded
objects in the MinIO bucket `solfa-uploads`, not in `data/uploads`. Export the
bucket with MinIO Client (`mc`) from the MinIO container, preserving the object
keys that the imported database refers to.

From PowerShell on Windows, in the local project directory:

```
$minio = docker compose ps -q minio
if (-not $minio) { throw "The local MinIO container is not running." }
docker compose exec -T minio mc alias set local http://127.0.0.1:9000 minioadmin minioadmin
if ($LASTEXITCODE -ne 0) { throw "Could not connect to local MinIO." }
docker compose exec -T minio mc cp --recursive local/solfa-uploads/ /tmp/solfasite-uploads-export/
if ($LASTEXITCODE -ne 0) { throw "Could not export the MinIO bucket." }
New-Item -ItemType Directory -Force .\uploads-export | Out-Null
docker cp "${minio}:/tmp/solfasite-uploads-export/." .\uploads-export
if ($LASTEXITCODE -ne 0) { throw "Could not copy exported objects from MinIO." }
tar -czf .\uploads-export.tgz -C .\uploads-export .
pscp .\uploads-export.tgz azureuser@<VM-IP>:~/.hosting/SolfaSite/uploads-export.tgz
```

The local Compose file uses `minioadmin` credentials. If you changed them,
replace those values with your MinIO credentials. If your bucket name differs,
use the configured bucket instead of `solfa-uploads`.

On the Azure VM, extract the archive into the production uploads volume. This
preserves the object-key directory structure:

```
sudo docker run --rm -i -v solfasite-prod_uploads:/u ubuntu:24.04 \
  sh -c 'tar xzf - -C /u && chown -R 10001:0 /u' < uploads-export.tgz
```

The upload files are separate from the database. After copying and extracting
the uploads archive into the production volume, verify the paths and file
contents against the imported database:

```
sudo docker compose -f docker-compose.prod.yml --env-file .env.prod exec -T \
  -e PYTHONPATH=/app/services/api api python /app/scripts/verify_uploads.py
```

The command reports missing files and SHA-256 mismatches. It exits with an
error if any referenced file is missing, changed, or outside the upload
directory. A plain file count is a useful quick check, but this verifies that
the database and file volume match.

## Backups

Here, a **full application-data backup** means a dump of the complete PostgreSQL
database plus an archive of the entire production uploads volume. Together
these cover SolfaSite's stored records and uploaded files. A restore also needs
the app code and `.env.prod`, which are not app data: restore the code from Git
and keep `.env.prod` separately in encrypted storage. Redis queues and Caddy's
renewable certificate state are runtime state, not included in this data
backup; jobs that were in progress may need to be run again.

On your Windows computer, run the backup script every two days:

```
.\scripts\backup_production.ps1 -Server azureuser@<VM-IP>
```

If your SSH key is a PuTTY `.ppk` file, pass its path to `-PuTTYKey`:

```
.\scripts\backup_production.ps1 -Server azureuser@<VM-IP> -PuTTYKey "C:\path\to\solfasite_key.ppk"
```

It uses SSH to create a compressed PostgreSQL dump and a tar archive of the
uploads volume, copies both to `C:\Users\<you>\SolfaSiteBackups`, then removes
the temporary copies from the VM. It requires SSH key authentication and
non-interactive Docker access on the VM. For unattended runs, add the SSH user
to the `docker` group (root-equivalent access), then configure Windows Task
Scheduler to run the script every two days under the same Windows account. The
computer must be awake and connected, and the encrypted vault must be unlocked
when the task runs. This creates a full application-data backup: one PostgreSQL
dump and one archive of the complete uploads volume.

The script can save into any local folder. To sync backups to OneDrive or Google
Drive, first create a client-side encrypted vault inside that provider's synced
folder and unlock it. Point the script at the vault's mounted folder (for
example, if it is mounted as `X:`):

```
.\scripts\backup_production.ps1 -Server azureuser@<VM-IP> -DestinationDirectory "X:\SolfaSiteBackups"
```

The encrypted vault itself should live under the OneDrive or Google Drive sync
folder. Do not point the script directly at the provider's plain sync folder:
the `.dump` and `.tgz` contain private account data and scores. Keep several
dated copies and protect `.env.prod` separately in encrypted storage.

Protect `.env.prod` separately in encrypted storage; it contains the database
password, session signing key and SMTP credentials. Test a restore on a separate
VM before relying on these backups.

### Automatic Google Drive backups from the VM

The VM can upload this full application-data backup—a PostgreSQL dump and the
complete uploads archive—to Google Drive every 48 hours using rclone. The
Google Drive remote must be wrapped in an rclone `crypt` remote: the script
refuses to upload if the configured destination is not encrypted. Backup
contents and names are encrypted before upload, though Google can still observe
that encrypted files exist and how much storage and transfer they use. This
VM-side job runs without your computer being on. It keeps dated backups and
does not automatically delete older copies, so monitor Drive storage and
remove old backups when appropriate.

Install rclone and configure two remotes as root:

```
sudo apt-get update
sudo apt-get install -y rclone
sudo rclone config
```

In the interactive setup, create a Google Drive remote (for example, `gdrive`).
If the VM has no browser, answer **No** to automatic configuration and follow
rclone's instructions to authorize the account from a trusted computer. Then
create a `crypt` remote (for example, `solfasite-crypt`) whose underlying path
is `gdrive:SolfaSiteBackups`; choose and securely keep its encryption password.
Do not configure the backup job to use the plain `gdrive` remote. Restrict
rclone's token/config file to root:

```
sudo chmod 700 /root/.config/rclone
sudo chmod 600 /root/.config/rclone/rclone.conf
sudo rclone lsd solfasite-crypt:
```

Set the project directory in a root-only systemd environment file. Replace the
example path and rclone remote as needed:

```
sudo install -m 600 /dev/null /etc/solfasite-backup.env
sudoedit /etc/solfasite-backup.env
```

Put these entries in the file:

```
PROJECT_DIR=/home/azureuser/.hosting/SolfaSite
RCLONE_REMOTE=solfasite-crypt:
UPLOADS_VOLUME=solfasite-prod_uploads
```

Install and enable the provided systemd service and timer from the project root:

```
sudo install -m 755 scripts/backup_to_google_drive.sh /usr/local/sbin/solfasite-backup-to-drive
sudo install -m 644 scripts/systemd/solfasite-backup.service /etc/systemd/system/
sudo install -m 644 scripts/systemd/solfasite-backup.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now solfasite-backup.timer
```

Run a first backup now and check its log and timer status:

```
sudo systemctl start solfasite-backup.service
sudo journalctl -u solfasite-backup.service --no-pager
sudo systemctl list-timers solfasite-backup.timer
```

The service needs Docker, the rclone config created as root, and working Google
Drive authorization. Protect the crypt password and OAuth token as carefully
as `.env.prod`; anyone with the crypt password and token can read the backups.
Test downloading and restoring a dated backup before relying on it.

### Restore on a replacement VM

Install the stack on the new VM and restore the same `.env.prod` (update
`DOMAIN` if needed). Copy the chosen `.dump` and `.tgz` files from
`C:\Users\<you>\SolfaSiteBackups` to the new VM, then, from the Compose project
directory, start only PostgreSQL and Redis and restore the database and files:

```
sudo docker compose -f docker-compose.prod.yml --env-file .env.prod up -d postgres redis
sudo docker compose -f docker-compose.prod.yml --env-file .env.prod exec -T postgres pg_restore --clean --if-exists --no-owner -U solfa -d solfa < ~/solfa-<STAMP>.dump
sudo docker compose -f docker-compose.prod.yml --env-file .env.prod run --rm migrate
sudo docker run --rm -i -v solfasite-prod_uploads:/u ubuntu:24.04 tar xzf - -C /u < ~/uploads-<STAMP>.tgz
sudo docker compose -f docker-compose.prod.yml --env-file .env.prod up -d
```

The restore commands assume a fresh VM and an empty database/volume. Do not use
`--clean` against a live database whose contents you need to keep.

## Before charging money

| Must do | Why |
|---|---|
| Confirm the email address of new accounts | Someone who mistypes their email can't reset their password |
| Serve the styles and fonts from our own server | Pages load `cdn.tailwindcss.com` and Google Fonts; on a weak connection they hang or look broken |
| Legal advice on Audiveris | The staff reader is AGPL software, which has conditions for online services |
| Terms, privacy notice, refund rule, and a way to report a shared score | Shared scores may belong to someone else; the sharer only ticks a box today |

## Charging

Recommended: **credits**. One credit converts one page. People buy a bundle, and
the same credits pay for other things.

| What | Suggested rule | Where it fits in the code |
|---|---|---|
| Converting | 1 credit a page, taken only when the conversion succeeds | `Upload.page_count` already holds the pages; charge at the end of the job in `workers/tasks.py` |
| Downloading from the Library | A small fixed number of credits a score | `may_download()` in `services/api/app/library.py` is the one gate |
| Composer | A monthly pass, or credits for each exported song | Exports of songs in `services/api/app/main.py` |
| Editing and viewing | Free | |

Payment goes through Paystack (cards and mobile money). Credits must be added
only when Paystack's signed message to the server confirms the payment, never
because the browser says so, and each payment must count once.

Owner decisions: the price of a credit, how many free pages a new account gets,
what a library download costs, and whether the person who shared a score gets a share.
