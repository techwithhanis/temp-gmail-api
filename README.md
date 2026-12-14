# Temp Mail Gmail API — disposable gmail.com addresses with automatic OTP reading

**Unlimited temporary email addresses that are real gmail.com aliases, with an API that reads the
verification code for you.** Self-hosted, Docker ready, with a dark-mode dashboard, a temp-mail
page for visitors, signed webhooks, a CLI and an MCP server for AI agents.

A self-hosted alternative to temp-mail sites and paid Gmail OTP APIs — the mailbox is yours, so
nothing you receive sits on someone else's server.

[![Python](https://img.shields.io/badge/python-3.10%2B-blue)](https://www.python.org/)
[![Flask](https://img.shields.io/badge/flask-3.x-black)](https://flask.palletsprojects.com/)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)
[![PRs Welcome](https://img.shields.io/badge/PRs-welcome-brightgreen)](https://github.com/techwithhanis/temp-gmail-api/pulls)
[![Docker](https://img.shields.io/badge/docker-compose%20ready-2496ED)](Dockerfile)
[![Stars](https://img.shields.io/github/stars/techwithhanis/temp-gmail-api?style=social)](https://github.com/techwithhanis/temp-gmail-api/stargazers)

Sign-up forms, trials, newsletters — every one of them wants an email. Instead of a throwaway service you can't read, this generates **aliases of your own Gmail** (`j.o.h.n@gmail.com`, `john+netflix@gmail.com`) that deliver straight to your real inbox, and gives you an API to read and delete those mails programmatically.

Self-hosted. No third-party server ever sees your mail.

```bash
curl "http://127.0.0.1:5000/api/aliases?email=john@gmail.com&count=3"
```
```json
{
  "base_email": "john@gmail.com",
  "mode": "dot",
  "aliases": ["j.ohn@gmail.com", "jo.hn@gmail.com", "joh.n@gmail.com"]
}
```

## The two features nothing else has

**1. Signup automation that actually finishes — `GET /api/otp`**

Submit a signup form, then ask for the code. The API polls your inbox and hands you the OTP or magic link.

```bash
curl "http://127.0.0.1:5000/api/otp?to=john+netflix@gmail.com&wait=60"
```
```json
{
  "code": "492018",
  "magic_link": null,
  "from": "info@account.netflix.com",
  "subject": "Your sign-in code",
  "attempts": 4
}
```

No regex in your script, no scraping, no waiting loop — one call that blocks until the mail lands.

**2. Find out who sold your email — `GET /api/leaks`**

Register each alias against the service you gave it to. Later, anything that arrives at that alias from an unrelated sender is flagged.

```bash
curl -X POST localhost:5000/api/aliases/register \
  -H "Content-Type: application/json" \
  -d '{"alias":"john+netflix@gmail.com","service":"netflix.com"}'

curl localhost:5000/api/leaks
```
```json
{
  "scanned": 100,
  "count": 1,
  "leaks": [{
    "alias": "john+netflix@gmail.com",
    "registered_to": "netflix.com",
    "sender_domain": "spamcasino.biz",
    "subject": "You won a prize!"
  }]
}
```

That is hard proof of which company leaked, sold or lost your address.

**3. Your AI agent can sign itself up — MCP server included**

`mcp_server.py` speaks the Model Context Protocol over stdio with zero extra dependencies, so Claude, Cursor or any MCP client gets `create_alias`, `wait_for_otp`, `list_messages`, `check_leaks` and `alias_stats` as tools. The agent makes its own alias, submits the form, waits for the code, and finishes the verification by itself.

```json
{
  "mcpServers": {
    "temp-gmail": {
      "command": "python",
      "args": ["/path/to/temp-gmail-api/mcp_server.py"],
      "env": { "TGMAIL_URL": "http://127.0.0.1:5000" }
    }
  }
}
```

**4. Push, not poll — signed webhooks**

```bash
curl -X POST localhost:5000/api/webhooks \
  -H "Content-Type: application/json" \
  -d '{"url":"https://your.app/hook","alias":"john+netflix@gmail.com"}'
curl -X POST localhost:5000/api/watcher/start
```

The background watcher delivers each new mail — with the OTP already extracted — to your URL, signed with `X-Signature: sha256=...` so you can verify it came from your own instance.

**5. Which alias has gone bad — `GET /api/aliases/stats`**

Per-alias volume, unique senders, leak count and a `healthy` / `watch` / `retire` verdict.

## Temp-mail mode — an address and its OTP from one API call

Turn on `PUBLIC_MODE=true` and `/temp` becomes a temp-mail site: one click gives a visitor a
**real gmail.com address**, and any verification code that arrives is shown on the page by itself.
Everything is API-first, so your own app or script can do the same:

```bash
# 1. get a fresh address (this is also how you "change" the address)
curl -X POST localhost:5000/api/public/inbox
# {"alias":"john.doe+bluebkl6h@gmail.com","token":"…","expires_at":"…"}

# 2. read mail, with the OTP already pulled out
curl localhost:5000/api/public/inbox/$TOKEN
# {"alias":"…","code":"492018","messages":[…]}

# 3. or just block until the code lands
curl "localhost:5000/api/public/otp/$TOKEN?wait=60"
```

The token scopes a visitor to their own address. `?style=dot` gives a plain
`jo.hn.doe@gmail.com` with no plus sign, for sites that reject `+` addresses.

**Account pool.** Set `GMAIL_ACCOUNTS=a@gmail.com:pass,b@gmail.com:pass` and guests are spread
across every mailbox, least-loaded first — so one account never carries all the traffic.

> **What this is not.** Nobody can receive mail for an arbitrary `@gmail.com` address — Google
> owns those. Every address here is an alias of a Gmail account *you* configure, which is why
> sites accept it as a normal gmail.com address. Run public mode on a throwaway account only:
> whoever owns it can read every guest's mail.

## Developer utility APIs

The checks a signup flow usually needs, bundled in — all computed locally, so there is no
third-party key, no credits and no per-request charge.

| Endpoint | What it does |
|---|---|
| `GET /api/verify/email?email=` | Syntax, MX records, deliverability, role account, free provider, Gravatar |
| `GET /api/verify/disposable?domain=` | Disposable score 0-100, with the reasons |
| `GET /api/verify/phone?number=&country=` | Validity, E.164 formatting, region, line type |
| `GET /api/verify/bin?bin=` | Card network from the IIN range, plus a Luhn check on a full number |
| `GET /api/seo/audit?url=` | On-page SEO report: title, meta, headings, images, links, 17 checks and a score |
| `GET /api/seo/robots?url=` | robots.txt rules and the sitemaps it declares |

```bash
curl "localhost:5000/api/verify/email?email=support@acme.com"
curl "localhost:5000/api/seo/audit?url=https://example.com"
```

Two honest limits: the issuing **bank** for a BIN needs a licensed database, so that field stays
`null` rather than guessed; and backlink or domain-authority metrics would need a paid Moz/Ahrefs
key, so they are not faked here.

## Other mailbox providers

Gmail is the default, but the IMAP layer is provider-agnostic. Add Outlook, Yahoo, iCloud, Zoho or
any custom IMAP server to the pool — the host is filled in for known providers:

```bash
GMAIL_ACCOUNTS=a@gmail.com:app-pass,b@outlook.com:app-pass,c@company.com:pass:imap.company.com
```

Only Gmail ignores dots, so non-Gmail accounts automatically use `+tag` aliases.

## Command line

```bash
python cli.py alias netflix.com          # create + register an alias, prints it
python cli.py otp john+netflix@gmail.com --wait 60   # prints just the code
python cli.py inbox --unread
python cli.py leaks
python cli.py stats
```

Pipe it straight into scripts: `CODE=$(python cli.py otp "$ALIAS" --wait 90)`

## Why this exists

| Normal temp-mail sites | This |
|---|---|
| Mail lives on someone else's server | Mail stays in **your** Gmail |
| Address dies in 10 minutes | Alias works forever |
| No API, or a paid one | Free REST API + dashboard |
| Can't filter or automate | Filter by `to`, `from`, `unread` — perfect for signup/OTP automation |

## Features

- **Dot-trick aliases** — `GET /api/aliases?mode=dot` — unique dot variations of any `gmail.com` / `googlemail.com` address (sequential or randomized)
- **Plus-tag aliases** — `GET /api/aliases?mode=plus` — clean `username+tag@gmail.com`
- **IMAP inbox reader** — `GET /api/messages` — filter by `to`, `from`, `unread`, `limit`
- **Read & delete single mail** — `GET` / `DELETE /api/messages/<uid>`
- **Web dashboard** — dark-mode UI for one-click generate, copy, and inbox management
- **OTP / magic-link extraction** — `GET /api/otp?to=...&wait=60` — blocking poll that returns the code
- **Alias registry** — `POST /api/aliases/register` — remember which alias went to which service (SQLite, no server needed)
- **Leak detection** — `GET /api/leaks` — flags mail reaching an alias from an unrelated sender
- **Signed webhooks + IMAP watcher** — `POST /api/webhooks` — push delivery with the OTP pre-extracted
- **MCP server** — `mcp_server.py` — AI agents get alias + OTP tools over stdio, no dependencies
- **CLI** — `python cli.py otp <alias> --wait 60` prints just the code, script-friendly
- **Per-alias analytics** — `GET /api/aliases/stats` — healthy / watch / retire verdict
- **Developer utilities** — email verification, disposable-domain scoring, phone validation, card BIN lookup, on-page SEO audit — all local, no paid API
- **Any IMAP provider** — Gmail, Outlook, Yahoo, iCloud, Zoho or your own server
- **Interactive API docs** — Swagger UI at `/api/docs`, OpenAPI spec at `/openapi.yaml`
- **Rate limiting + optional API key** — `Flask-Limiter` and `X-API-Key` header auth

## Quick start (60 seconds)

```bash
git clone https://github.com/techwithhanis/temp-gmail-api.git
cd temp-gmail-api

python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\Activate.ps1
pip install -r requirements.txt

cp .env.example .env             # add your Gmail + App Password
python main.py
```

Open <http://127.0.0.1:5000> — done.

> `.env` needs a [Google App Password](https://myaccount.google.com/apppasswords) (2-Step Verification must be on). Your normal Gmail password will not work, and the app never sends your credentials anywhere except Google's IMAP server.

## Docker (10 seconds)

```bash
cp .env.example .env     # add your Gmail + App Password
docker compose up -d
```

App runs on <http://localhost:5000> behind gunicorn, as a non-root user, with a built-in healthcheck.

## API reference

| Method | Endpoint | Description |
| --- | --- | --- |
| `GET` | `/api/health` | Service status and IMAP readiness |
| `GET` | `/api/aliases?email=&count=&mode=dot\|plus` | Generate aliases |
| `GET` | `/api/messages?to=&from=&unread=&limit=` | List inbox messages |
| `GET` | `/api/messages/<uid>` | Read a full message |
| `DELETE` | `/api/messages/<uid>` | Delete a message |
| `GET` | `/api/otp?to=&wait=&since=` | Wait for and extract an OTP code / magic link |
| `POST` | `/api/aliases/register` | Record alias → service |
| `GET` | `/api/aliases/registered` | List registered aliases |
| `DELETE` | `/api/aliases/registered/<alias>` | Forget an alias |
| `GET` | `/api/leaks` | Report aliases receiving mail from unrelated senders |
| `POST` | `/api/public/inbox` | Issue a throwaway gmail.com address (public mode) |
| `GET` | `/api/public/inbox/<token>` | That address's mail, OTP already extracted |
| `GET` | `/api/public/otp/<token>?wait=60` | Block until the code arrives |
| `POST` | `/api/public/inbox/<token>/extend` | Keep the address alive longer |
| `DELETE` | `/api/public/inbox/<token>` | Release the address |
| `GET` | `/api/aliases/stats` | Per-alias health report and verdict |
| `POST` | `/api/webhooks` | Subscribe a URL to new mail (signed delivery) |
| `GET` | `/api/webhooks` | List subscriptions |
| `DELETE` | `/api/webhooks/<id>` | Remove a subscription |
| `GET` | `/api/watcher` | Watcher status |
| `POST` | `/api/watcher/start\|stop` | Control the background watcher |
| `GET` | `/api/docs` | Interactive Swagger UI |

Full interactive reference: run the app and open <http://127.0.0.1:5000/api/docs>

Example — grab the latest OTP sent to one alias:

```bash
curl "http://127.0.0.1:5000/api/messages?to=john%2Bnetflix@gmail.com&limit=1&unread=true" \
  -H "X-API-Key: $API_KEY"
```

## Tests

```bash
pytest -v
```

## Disclaimer

This tool connects only to **your own** Gmail account over official IMAP with an App Password, and generates aliases that deliver to that same inbox. Use it responsibly and in line with Google's Terms of Service.

## Contributing

Issues and PRs are welcome — bug reports, new alias strategies, Docker support, anything.

## License

MIT © [TechWithHanish](https://github.com/techwithhanis)

---

⭐ If this saved you from another throwaway inbox, consider starring the repo.


## FAQ

**Can this give me any random @gmail.com address?**
No, and neither can anything else — Google owns those mailboxes. Every address here is an alias of
a Gmail account you configure, which is exactly why websites accept it as a normal gmail.com address.

**How do I read the OTP automatically?**
`GET /api/otp?to=<alias>&wait=60` blocks until the mail lands and returns the code and any magic
link. The CLI prints just the code: `python cli.py otp <alias> --wait 60`.

**Does it work like a temp-mail website?**
Yes. Set `PUBLIC_MODE=true` and `/temp` hands any visitor a throwaway gmail.com address and shows
the verification code on the page by itself.

**Can an AI agent use it?**
Yes — `mcp_server.py` exposes `create_alias`, `wait_for_otp`, `list_messages`, `check_leaks` and
`alias_stats` over the Model Context Protocol, with no extra dependencies.

**How does leak detection work?**
Register which alias you gave to which service, then `GET /api/leaks` flags any mail that reaches
that alias from an unrelated sender — proof of who sold or lost your address.

**Is it free?**
Yes, MIT licensed and self-hosted. No credits, no per-request pricing.

---

**Keywords:** temp mail, email verification API, disposable email checker, phone number validation, BIN lookup, SEO audit API, temp outlook, temporary email, disposable email, temp gmail, gmail alias generator,
gmail dot trick, plus addressing, OTP API, read OTP from email, email verification API, IMAP API,
self-hosted temp mail, MCP server, signup automation, Flask REST API, Docker.
