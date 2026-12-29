# RelayCode v0.50.2 — First-run setup and saved providers

Install with `pipx install relaycode-local` or upgrade with `pipx upgrade relaycode-local`. Run `relaycode setup` once, then run `relaycode` in a project folder. Existing checkpoints are unchanged.

- Save and manage credentials in a supported native OS credential store through Python keyring. No plaintext credential file is created by RelayCode.
- Manage providers with `relaycode config` or `/keys`. Remove saved credentials with `relaycode logout all`.
- Confirm Groq and NVIDIA free access per saved key. Environment variables take priority. Use `--no-keyring` to bypass saved keys.
- If the OS store is unavailable, use environment variables. Standalone ZIP users need keyring installed separately for persistence.

Experimental preview. Provider quotas and fees depend on account configuration. Generated commands run unsandboxed. Logout removes local entries and does not revoke provider tokens. See SECURITY.md before enabling automation.
