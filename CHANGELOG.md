# Changelog

## 0.50.2 · Provider onboarding

- Added first-run setup, config, logout and /keys.
- Added OS credential storage and per-key free access confirmation with an environment-only mode.
- Documented pipx installation and upgrades.

## 0.50.1 · HTTP fixture compatibility

- Offline HTTP fixtures bind directly to the numeric loopback address and keep real ephemeral ports. This removes a hostname lookup that could stall server startup.
- Integration timeouts stop acceptance with a short error. HTTP timeouts identify the last observed stage. The 25-second subprocess limit remains in place.
- Updated CI actions for Node 24. The Ubuntu and macOS matrix still covers Python 3.10, 3.12 and 3.14.

## 0.50.0 · Experimental Preview

- Adopted Apache-2.0 for RelayCode.
- Removed direct Google routing while retaining eligible OpenRouter Gemma routes.
- Separated session failure totals from transient model ranking penalties.
- Added release and migration instructions.

## 0.49.2 · Route diagnostics

- Require a successful direct probe before routing tasks to Google.
- Add /probe, stable session numbers, exact model selection and /ask.
- Pause missing routes for at least 15 minutes and back off on temporary server errors.

## 0.49.1 · Provider expansion

- Add opt-in NVIDIA NIM and Google AI Studio Gemma routes with separate credentials.
- Expand Groq and OpenRouter discovery. Keep text, price and identity filters.
- Share provider opt-ins with swarm workers and debuggers. Redact both new key types.
- Test discovery and handoffs offline with simulated responses. No live account verification.

## 0.49.0 · Experimental preview preparation

- Package the terminal entry point and offline tests together. Add `--version`.
- Filter recognized credentials in provider message text, tool output and direct edits.
- Reject additional protected paths, hard-linked project files, linked session databases and selected dangerous direct commands.
- Add a reproducible packaging command, a GitHub Actions workflow, installation instructions and a security guide.
- Retain existing approval modes, provider selection and benchmark qualification rules. Cross-version benchmark resumes remain diagnostic.

## 0.48.1

- Resolve aliased temporary directories consistently during local planning and rollback verification.

## 0.48

- Add assertion review, local planning recovery and offline benchmark diagnosis.
