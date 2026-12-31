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
2. Run syntax and plugin smoke checks:
   ```bash
   python3 -m compileall -q config.py server.py botcleaner
   python3 -c "import config, server, botcleaner; from botcleaner.core.plugin_loader import PluginRegistry; r = PluginRegistry(); r.load_package_plugins(); assert not r.failed_plugins"
   ```
3. Never commit `.env`, bot tokens, API credentials, or database files.
4. Ensure new user-facing copy stays concise and escapes untrusted values with `esc()`.

## Reporting Bugs or Suggesting Features

Use the GitHub issue templates under `.github/ISSUE_TEMPLATE/` so we have the exact mode, Bot API behavior, and reproduction steps.
