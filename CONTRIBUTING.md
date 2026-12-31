# Contributing to BotCleaner

Thanks for helping improve **BotCleaner**!

## Development Setup

```bash
git clone https://github.com/SUDEEPBOTS/BotCleaner.git
cd BotCleaner
python3 -m pip install -r requirements.txt
cp .env.example .env
```

## Before Opening a Pull Request

1. Keep changes focused and minimal.
2. Run syntax checks and the full test suite:
   ```bash
   python3 -m compileall -q server.py botcleaner tests
   python3 -m unittest discover -s tests -v
   ```
3. Add regression tests for any bug fix or new rule/command.
4. Never commit `.env`, bot tokens, API credentials, or database files.
5. Ensure new user-facing copy stays concise and escapes untrusted values with `esc()`.

## Reporting Bugs or Suggesting Features

Use the GitHub issue templates under `.github/ISSUE_TEMPLATE/` so we have the exact mode, Bot API behavior, and reproduction steps.
