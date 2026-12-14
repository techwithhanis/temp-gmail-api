# Temp-Gmail Alias & Inbox API — TechWithHanish

A clean, self-hosted Flask REST API and dark-mode Web Dashboard by **TechWithHanish** (`techwithhanish`) for generating Gmail dot-trick / `+tag` aliases and reading or managing emails from your own Gmail inbox over IMAP.

> **Disclaimer:** This tool connects only to your own Gmail account (using an official Gmail App Password over IMAP) and generates routing aliases that deliver directly to your own inbox. Use responsibly and in compliance with Google's Terms of Service.

## Features

- **Dot-Trick Alias Generator** (`GET /api/aliases?mode=dot`) — Generates unique dot-variation aliases for any `gmail.com` / `googlemail.com` address (sequential or randomized).
- **Plus-Tag Alias Generator** (`GET /api/aliases?mode=plus`) — Generates clean `username+tag@gmail.com` aliases.
- **IMAP Inbox Reader** (`GET /api/messages`) — Fetches emails from your Gmail inbox with filtering by `to`, `from`, `unread`, and `limit`.
- **Single Message & Delete API** (`GET /api/messages/<uid>`, `DELETE /api/messages/<uid>`).
- **Web Dashboard** (`GET /`) — Dark-mode UI for one-click alias generation, copying, and inbox management.
- **API Rate Limiting & Optional Key Auth** — Powered by `Flask-Limiter` and optional `X-API-Key` header protection.

## Quick Start

1. **Clone & enter the repository**
   ```bash
   git clone https://github.com/<your-github-username>/temp-gmail-api.git
   cd temp-gmail-api
   ```

2. **Create a virtual environment & install dependencies**
   ```bash
   python -m venv .venv
   # Windows PowerShell:
   .venv\Scripts\Activate.ps1
   # Linux/macOS:
   # source .venv/bin/activate

   pip install -r requirements.txt
   ```

3. **Configure environment variables**
   Copy `.env.example` to `.env` and add your Gmail address and a [Google App Password](https://myaccount.google.com/apppasswords) (requires 2-Step Verification enabled on your Google Account):
   ```bash
   cp .env.example .env
   ```

4. **Run the server**
   ```bash
   python main.py
   ```
   Open `http://127.0.0.1:5000` in your browser.

## API Endpoints

| Method | Endpoint | Description |
| --- | --- | --- |
| `GET` | `/api/health` | Service status and IMAP configuration readiness |
| `GET` | `/api/aliases?email=user@gmail.com&count=10&mode=dot` | Generate dot or plus aliases |
| `GET` | `/api/messages?to=...&limit=20&unread=true` | List inbox messages |
| `GET` | `/api/messages/<uid>` | Read full message by UID |
| `DELETE` | `/api/messages/<uid>` | Delete message by UID |

## Running Tests

```bash
pytest -v
```

## Author & License

Created by **TechWithHanish** (`techwithhanish`). Licensed under the [MIT License](LICENSE).
