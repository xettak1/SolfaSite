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

## Backups

Run this daily and copy both files to another machine. Try restoring once before
you have customers.

```
sudo docker compose -f docker-compose.prod.yml --env-file .env.prod exec -T postgres pg_dump -U solfa solfa | gzip > db.sql.gz
sudo docker run --rm -v solfasite-prod_uploads:/u -v "$PWD":/out ubuntu:24.04 tar czf /out/uploads.tgz -C /u .
```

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
