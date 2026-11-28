# Changelog

## 1.0.0 – first public release

- Panel and Smart Router merged into one project with one installer and shared login.
- All settings moved to `/etc/zivoip/zivoip.env`; no hard-coded domains, numbers or passwords.
- Every account's Asterisk configuration is generated from the panel (no hand-written per-line contexts).
- Inbound DID catch-all for `0…`, `98…`, `+98…` and `To`-header-only calls.
- Smart Router: per-line contexts for every enabled panel account, fallback to the account's IVR, per-account data scoping, local-only transcription API.
- Security: CSRF protection, secure cookies, no default admin password, services run as `asterisk`, Asterisk HTTP bound to localhost, optional SIP firewall.
- Fixes: panel failed to initialise with no accounts; user settings reset the storage limit to 50 MB; Smart Router basic-auth crash.
- Browser phone accepts numbers typed as +98… / +….
- Installer keeps an existing source-built Asterisk; res_resolver_unbound disabled (it broke trunk DNS).
- Bilingual documentation (English + Persian).
