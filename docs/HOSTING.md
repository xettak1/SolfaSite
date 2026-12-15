# Putting SolfaSite online

## What you need

- A Linux server (VPS) with Docker, 2 or more processors, 4 GB of memory at the
  least (8 GB is comfortable: reading staff sheets is the heavy part) and 40 GB of disk.
  Shared web hosting will not do; it cannot run the score reader.
- A domain name, with A records for it and for its www. name pointing at the server
  (www. sends visitors to the plain name).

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
2. Open only ports 22, 80 and 443 in the server's firewall.
3. Start it:

   ```
   docker compose -f docker-compose.prod.yml --env-file .env.prod up -d --build
   ```

   HTTPS is set up by itself once the domain points at the server.
4. Check that `https://your-domain.com/ready` answers, then make an account and convert a score.

To update: get the new code and run the same command again. The database is
brought up to date on its own.

## Backups

Run this daily and copy both files to another machine. Try restoring once before
you have customers.

```
docker compose -f docker-compose.prod.yml --env-file .env.prod exec -T postgres pg_dump -U solfa solfa | gzip > db.sql.gz
docker run --rm -v solfasite-prod_uploads:/u -v "$PWD":/out ubuntu:24.04 tar czf /out/uploads.tgz -C /u .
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
