# RelayCode

[![PyPI](https://img.shields.io/pypi/v/relaycode-local)](https://pypi.org/project/relaycode-local/)
[![Offline checks](https://github.com/sved07/RelayCode/actions/workflows/checks.yml/badge.svg)](https://github.com/sved07/RelayCode/actions/workflows/checks.yml)
[![Python](https://img.shields.io/badge/Python-3.10%2B-blue)](https://pypi.org/project/relaycode-local/)
[![License](https://img.shields.io/badge/License-Apache%202.0-blue.svg)](LICENSE)
[![Release](https://img.shields.io/badge/release-v0.50.2-orange)](https://github.com/sved07/RelayCode/releases/tag/v0.50.2)

**An open-source terminal coding agent built around free-tier cloud inference, automatic model failover and resumable workflows.**

RelayCode brings planning, coding, multi-agent orchestration and automated debugging into a single terminal interface. Bring your own provider API keys, select a model or let the router switch between eligible routes when requests fail or quotas are exhausted.

**Experimental preview · v0.50.2** — designed for experimentation, not unattended production use. Free-tier availability and account charges depend on your providers.

[Install from PyPI](https://pypi.org/project/relaycode-local/) · [Download release](https://github.com/sved07/RelayCode/releases/tag/v0.50.2) · [Report an issue](https://github.com/sved07/RelayCode/issues)

## Features

- **Multi-provider inference:** Groq, OpenRouter, NVIDIA and Hugging Face, with eligible model discovery and manual model selection.
- **Automatic failover:** model and provider cooldowns, quota-aware routing and resumable checkpoints.
- **Planning and coding modes:** read-only planning followed by implementation with configurable approvals.
- **Multi-agent orchestration:** dependency-aware task splitting, staged edits and coordinated validation.
- **Automated debugging:** transactional repair attempts, test execution and regression detection.
- **Persistent project context:** SQLite checkpoints, `agents.md` handoffs and reusable skills.
- **Secure onboarding:** native OS credential storage through Python keyring, hidden key entry and saved provider preferences.
- **Offline verification:** scripted demonstrations, packaged self-tests and benchmark diagnostics.

## Install once

Use Python 3.10+ and [pipx](https://pipx.pypa.io/) for an isolated CLI. On macOS with Homebrew, run `brew install pipx` and `pipx ensurepath`, then open a new terminal.

```sh
pipx install relaycode-local
relaycode setup
mkdir -p "$HOME/relay-playground"
cd "$HOME/relay-playground"
relaycode
```

Already installed with pipx? Use `pipx upgrade relaycode-local`. If upgrading a virtual environment, activate it and run `python -m pip install --upgrade relaycode-local`. Remove any old shell function named relaycode that shadows the installed program. Use `type -a relaycode` to check your shell.

## Connect providers

Run `relaycode setup` from any directory or accept setup during your first interactive session without keys. Select one or more providers by name or number. Enter keys at the hidden prompt. You can also explicitly import an existing environment variable. Setup does not contact inference providers. Use `/probe all` to test live access after opening a project.

| Command | Purpose |
| --- | --- |
| `relaycode setup groq` | Add or replace one key |
| `relaycode config` | See sources and manage saved providers without displaying keys |
| `relaycode logout nvidia` | Confirm removal of one saved key |
| `relaycode logout all` | Confirm removal of all saved keys on this device |
| `/keys` | Manage credentials in a running session and refresh catalogs |
| `relaycode --no-keyring .` | Ignore saved keys and use environment variables only |

Settings apply across projects for this OS user. Credential storage requires a working native backend through Python keyring. RelayCode uses macOS Keychain, Windows Credential Manager or Linux Secret Service with a KWallet fallback when available. Linux may require a desktop session, an unlocked keyring and D-Bus bindings. Without secure storage, use the environment. The standalone ZIP requires keyring installed in its interpreter for saving keys. Demo and offline tests work without it.

**Environment variables take priority**, even when a saved key is disabled or removed. Unset old variables and restart if they override your selection. Groq and NVIDIA require explicit confirmation of unbilled access for each saved key. A different environment key requires its own flag. Only confirm after checking your account. RelayCode cannot enforce a spending cap or guarantee free quota.

| Setup name | Environment variable | Access |
| --- | --- | --- |
| groq | GROQ_API_KEY | Saved confirmation or `--groq-free` |
| nvidia | NVIDIA_API_KEY | Saved confirmation or `--nvidia-free` |
| openrouter | OPENROUTER_API_KEY | Selected free endpoints with zero listed prices |
| hf | HF_TOKEN | Selected explicitly free live endpoints with zero listed prices |

For an environment-only Groq session in macOS zsh, use a hidden prompt.

```zsh
read -rs 'GROQ_API_KEY?Groq key> '
echo
export GROQ_API_KEY
relaycode --no-keyring --groq-free .
```

Run `relaycode` from your project directory or supply an existing folder. Use `./setup`, `./config` or `./logout` for folders with command names. Start in a disposable workspace. **Generated programs and tests run unsandboxed with your account's privileges.** See [SECURITY.md](https://github.com/sved07/RelayCode/blob/main/SECURITY.md). Enabled providers may receive prompts, code, notes, command output and skills.

## Try it offline

From the download directory on macOS or Linux, run the ZIP directly with Python. No installation or provider key is required for the scripted demo.

```sh
python3 RelayCode-v0.50.2.zip --version
python3 RelayCode-v0.50.2.zip --demo
python3 RelayCode-v0.50.2.zip --self-test
```

The demo simulates a rate limit, switches providers and writes a file in a temporary directory. The self-test includes local loopback servers and subprocesses.

### Verify a provider

Direct Google AI Studio support has been removed. Drop `--google-free` from launch scripts. Gemma routes on OpenRouter remain eligible when they meet the free model filters.

Use `/probe nvidia`, `/probe 3` or `/probe all` to check catalog entries. Each attempted route receives only a fixed OK prompt with no fallback. Probes use real quota. Success verifies a short reply only. For standalone diagnostics, run `relaycode --nvidia-free --probe nvidia`. A nonzero exit means the check was incomplete or unsuccessful.

Route numbers stay assigned for the session. Select by number with `/model 3` or `/models 3`, by exact model ID, or by `/model PROVIDER MODEL`. Use `/ask Explain binary search in three sentences.` for a text answer without agent tools.

Use `/doctor` for catalog counts and `/models` for exact names. Select a preference with `/model N`. The catalog is not a guarantee of successful generation. Availability, quotas and data terms depend on the provider. Each enabled provider may receive project data on handoff.

### Route selection

- NVIDIA uses buffered requests. The catalog can include Nemotron, Qwen Coder, Kimi and GPT-OSS.
- OpenRouter requires a reviewed model identity or recognized upstream weights, a matching vendor for aliases, a `:free` suffix and zero listed prices including input and output. Unrecognized models stay disabled. A recognized model identity does not imply a universal license. Check model terms before redistribution or commercial use.
- Use the Groq and NVIDIA flags only with free accounts. RelayCode excludes NVIDIA entries with positive listed prices. Flags cannot impose an account spending cap.
- Separate model and provider cooldowns apply to interactive sessions, benchmark workers and debuggers. Multiple models on a provider can share quota.

## First session

Enter these at the RelayCode prompt. Review the plan before entering the final command.

```text
/models
/plan Write a Python function that reverses a linked list and cover it with unittest.
/code
```

| Command | Purpose |
| --- | --- |
| `/settings all` | Ask before tool steps. Default for a new interactive project |
| `/settings shell` | Automatically share and edit files. Ask before commands and tests |
| `/settings none` | Automatically run permitted actions, including commands |
| `/model N`, `/auto` | Prefer an eligible route for the current mode or clear the preference |
| `/doctor`, `/refresh`, `/usage` | Inspect provider availability, refresh catalogs and review usage |
| `/swarm TASK` | Split work among file owners and validate staged changes |
| `/status`, `/resume` | Inspect and continue a saved task |
| `/memory`, `/skills`, `/learn` | Inspect project notes, list skills or propose a reusable workflow |
| `/test`, `/diff`, `/undo` | Run unittest discovery, review a diff or undo a recorded edit |
| `/help all`, `/exit` | Browse commands or end the session |

Approvals persist per project path. A resumed task can repeat checks or regenerate rejected drafts. Undo cannot reverse arbitrary command effects. Skills are saved instructions, not changes to model weights.

Use `/usage` to inspect failed attempts for each route during this session. A failed probe or a failed request before a successful retry still counts. Catalog checks and skipped routes do not. Use `/failures` for saved project errors.

## Architecture

```mermaid
flowchart TD
    CLI[Terminal] --> Plan[Read-only planner]
    CLI --> Code[Coding agent]
    CLI --> Team[Swarm coordinator]
    Plan --> Routes[Route selection and cooldowns]
    Code --> Routes
    Team --> Routes
    Routes --> Cloud[Eligible cloud providers]
    Code --> Policy[Tool checks and approvals]
    Team --> Policy
    Policy --> Files[Workspace and test execution]
    Files --> State[Local session and agents.md]
    State --> CLI
```

The router consults model preferences and cooldowns before each attempt. If every route is unavailable, check `/usage` and use `/resume` once a route recovers. See [RELEASE.md](RELEASE.md) for upgrade notes.

The session database under `~/.relaycode` holds detailed checkpoints. The project's `agents.md` contains a shorter handoff. Copying project files alone does not transfer a resumable session.

## Verification and limitations

Release v0.50.2 verification:

| Check | Result |
| --- | --- |
| Development regression suite | 477/477 passed |
| Packaged offline self-tests | 331/331 passed |
| GitHub Actions | 6/6 jobs passed (Ubuntu and macOS; Python 3.10, 3.12 and 3.14) |
| Public PyPI installation | pipx installation verified on macOS with Python 3.15.3 |
| Installed self-test runtime | 14.159 seconds on the author's MacBook Air |
| Native credential persistence | All four provider keys retrieved on macOS after clearing the corresponding environment variables |
| Live inference smoke tests | Four routes verified across Groq and NVIDIA |

The live smoke test discovered ten routes: four passed, two failed (HTTP 429 and HTTP 404), and four were skipped during provider cooldown. Hugging Face returned no eligible free models. These are observations from the release validation, not a guarantee of current availability. Native Windows and Linux credential stores have not yet been verified live. Offline tests and short inference probes do not establish end-to-end autonomous coding performance or zero billing.

### Historical autonomous coding evaluation

In the earlier mixed v0.46–v0.47 diagnostic run, two of five projects completed. The job queue and limiter each passed eight generated tests and eight independent checks. Additional testing exposed queue ordering and migration defects. Three projects paused. Across 65 attempts, 44 supplied usage and 21 were rate-limited. The run qualified **0/5** under the scoring rules. These are historical results. No live v0.50 score is claimed.

Generated assertions can disagree with the task. Static review can miss defects or flag valid code. The five benchmark tasks are public regression fixtures. Passing scripted tests does not establish autonomous coding reliability.

Inspect existing results offline with `relaycode --benchmark diagnose DIRECTORY`. A new live evaluation uses `relaycode --benchmark fresh --approvals all DIRECTORY` in an empty directory. Add the Groq flag only if appropriate. Benchmarks default to shell approvals when no approval option is specified. They can run generated code and consume provider requests.

## Contributing

Bug reports, reproducible test cases and focused pull requests are welcome. Include the RelayCode version, OS, Python version, reproduction steps and sanitized diagnostics. Never include API keys, private source code or confidential session logs. See [SECURITY.md](SECURITY.md) for security reporting and operational limitations.

## Development

```sh
python3 -m unittest discover -s relaycode/_checks
python3 tools/package.py
python3 dist/RelayCode-v0.50.2.zip --self-test
```

The source ZIP includes the build script, packaged tests and CI workflow. See [CHANGELOG.md](CHANGELOG.md) for changes. RelayCode is licensed under [Apache-2.0](LICENSE). Model weights and provider services have separate terms.
