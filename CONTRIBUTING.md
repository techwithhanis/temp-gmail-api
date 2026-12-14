# Contributing

Thanks for taking the time — issues and pull requests are both welcome.

## Setup

```bash
git clone https://github.com/techwithhanis/temp-gmail-api.git
cd temp-gmail-api
python -m venv .venv
source .venv/bin/activate      # Windows: .venv\Scripts\Activate.ps1
pip install -r requirements.txt
cp .env.example .env
pytest -v
```

No Gmail account is needed to run the tests — the alias generator, OTP extractor
and registry are all tested without touching IMAP.

## Guidelines

- Keep pull requests focused on one change.
- Add a test for anything that changes behaviour; `pytest` must pass.
- Match the existing style: type hints, docstrings, no new dependencies unless necessary.
- Update `README.md` and `openapi.yaml` when you add or change an endpoint.

## Good first issues

- More OTP formats (space/dash-separated codes, non-English mail)
- Attachment download endpoint
- Webhook or SSE push when mail arrives at an alias
- A small Python/JS client library for the API

## Reporting bugs

Open an issue with what you did, what you expected, what happened, and your
Python version. Never paste your Gmail address or App Password into an issue.
