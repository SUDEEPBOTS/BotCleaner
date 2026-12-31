# Security Policy

## Reporting a Vulnerability

If you discover a security vulnerability in **BotCleaner** (for example, an RBAC bypass, token/credential leak, or ReDoS issue), please **do not** open a public issue.

Instead, report it privately via GitHub Security Advisories on this repository:
- https://github.com/SUDEEPBOTS/BotCleaner/security/advisories/new

Please include:
1. A concise description of the issue and potential impact.
2. Minimal steps to reproduce (without live bot tokens or user data).
3. Any suggested fix, if available.

## Security Practices

- Never commit `.env` files, `BOT_TOKEN`, `API_ID`, `API_HASH`, or SQLite databases (`*.db`).
- Keep `httpx` and `httpcore` loggers at `WARNING` or above so request URLs containing tokens are never logged.
- Enable **Bot-to-Bot Communication Mode** only for the intended bot account in `@BotFather`.
- Restrict staff commands to trusted numeric `OWNER_IDS` and `STAFF_IDS`.
