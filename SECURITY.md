# Security policy

## Reporting a vulnerability
Please **do not open a public issue**. Use GitHub's private reporting:
**Security → Report a vulnerability** on this repository. You will get a reply as soon as possible.

## Supported versions
Only the latest release on `main` receives security fixes.

## Deployment hardening
- Keep `API_KEY` secret (never commit `.env`); use limited-permission keys for apps and browsers.
- Run behind HTTPS and set `CORS_ORIGINS` to your real origins.
- Leave `CALLBACK_ALLOW_PRIVATE=0` unless you trust everyone holding a `print` key.
