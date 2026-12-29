# RelayCode

**Experimental Preview · v0.50.0 · Python 3.10+**

RelayCode saves work between model calls. If a provider rate-limits a request, the router tries another eligible route. If no route is ready, the user can return to the same directory and resume from the last checkpoint. Planning and coding use different model preferences. Inference runs in the cloud.

## Try it offline

From the download directory on macOS or Linux, run the ZIP directly with Python. No installation or provider key is required for the scripted demo.

```sh
python3 RelayCode-v0.50.0.zip --version
python3 RelayCode-v0.50.0.zip --demo
python3 RelayCode-v0.50.0.zip --self-test
```

The demo simulates a rate limit, switches providers and writes a file in a temporary directory. The self-test includes local loopback servers and subprocesses.

## Install the terminal command

Use a dedicated environment to keep RelayCode separate from the project it edits. The runtime uses the Python standard library. Installation may download Python build tools.

```sh
python3 -m venv "$HOME/.venvs/relaycode"
source "$HOME/.venvs/relaycode/bin/activate"
python -m pip install --upgrade "$HOME/Downloads/relaycode_local-0.50.0-py3-none-any.whl"
relaycode --version
```

In a new terminal, repeat the activation line or use the absolute path to the installed command. To build from the source ZIP, run `python -m pip install ./RelayCode-v0.50.0.zip`.

## Connect a provider

Start in a disposable workspace. **Generated programs and tests run unsandboxed with your account's privileges.** Read [SECURITY.md](SECURITY.md) before enabling automation. Enabled providers may receive task text, code excerpts, project notes, command output and skills.

Use one or more keys from your local environment. Keep keys out of prompts, source files, shell history and screenshots.

| Variable | Eligibility |
| --- | --- |
| `OPENROUTER_API_KEY` | Selected free model IDs with zero reported pricing |
| `GROQ_API_KEY` | Selected GPT-OSS and Qwen models with explicit `--groq-free` confirmation |
| `NVIDIA_API_KEY` | Selected NIM developer endpoints with `--nvidia-free` |
| `HF_TOKEN` | Selected models with an explicitly free, live provider and zero reported prices |

The provider catalog can yield no eligible models. RelayCode cannot verify account billing, guarantee a free quota or determine a model's license from price. Check your provider account and model terms. Only pass `--groq-free` for an unbilled free organization.

For macOS zsh, this example reads a Groq key without echoing it or putting its value in the command history.

```zsh
read -rs 'GROQ_API_KEY?Groq key> '
echo
export GROQ_API_KEY
mkdir -p "$HOME/relay-playground"
relaycode --approvals all --groq-free "$HOME/relay-playground"
```

### Verify a provider

Direct Google AI Studio support has been removed. Drop `--google-free` from launch scripts. Gemma routes on OpenRouter remain eligible when they meet the free model filters.

Use `/probe nvidia`, `/probe 3` or `/probe all` to check catalog entries. Each attempted route receives only a fixed OK prompt with no fallback. Probes use real quota. Success verifies a short reply only. For standalone diagnostics, run `relaycode --nvidia-free --probe nvidia`. A nonzero exit means the check was incomplete or unsuccessful.

Route numbers stay assigned for the session. Select by number with `/model 3` or `/models 3`, by exact model ID, or by `/model PROVIDER MODEL`. Use `/ask Explain binary search in three sentences.` for a text answer without agent tools.

### NVIDIA

Confirm free developer access and data terms with [NVIDIA Build](https://build.nvidia.com/) before enabling NVIDIA.

Enter the key at the hidden zsh prompt.

```zsh
read -rs 'NVIDIA_API_KEY?NVIDIA key> '
echo
export NVIDIA_API_KEY
mkdir -p "$HOME/relay-playground"
relaycode --approvals all --nvidia-free "$HOME/relay-playground"
```

Add `--groq-free` to include a free Groq organization. OpenRouter and Hugging Face use their existing variables. The new flags are per launch. Omit the flag to disable its provider, including catalog requests. Keys are read from the environment. Restart after setting them.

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

## Evidence and limitations

In the earlier mixed v0.46–v0.47 diagnostic run, two of five projects completed. The job queue and limiter each passed eight generated tests and eight independent checks. Additional testing exposed queue ordering and migration defects. Three projects paused. Across 65 attempts, 44 supplied usage and 21 were rate-limited. The run qualified **0/5** under the scoring rules. These are historical results. No live v0.50 score is claimed.

Generated assertions can disagree with the task. Static review can miss defects or flag valid code. The five benchmark tasks are public regression fixtures. Passing scripted tests does not establish autonomous coding reliability.

Inspect existing results offline with `relaycode --benchmark diagnose DIRECTORY`. A new live evaluation uses `relaycode --benchmark fresh --approvals all DIRECTORY` in an empty directory. Add the Groq flag only if appropriate. Benchmarks default to shell approvals when no approval option is specified. They can run generated code and consume provider requests.

## Development

```sh
python3 -m unittest discover -s relaycode/_checks
python3 tools/package.py
python3 dist/RelayCode-v0.50.0.zip --self-test
```

The source ZIP includes the build script, packaged tests and CI workflow. See [CHANGELOG.md](CHANGELOG.md) for changes. RelayCode is licensed under [Apache-2.0](LICENSE). Model weights and provider services have separate terms.
