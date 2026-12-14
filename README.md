# Temp-Gmail Alias & Inbox API

**Unlimited disposable email addresses that all land in your own Gmail inbox — with a REST API and a dark-mode dashboard.**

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
