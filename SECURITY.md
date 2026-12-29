# RelayCode security notes

RelayCode is an experimental local tool. Run it as an unprivileged user in a disposable environment with a copy of the project. Keep unrelated files, tokens, SSH agents and deployment credentials outside that environment.

## Execution and permissions

- Start with `--approvals all`. Saved settings persist by project path. Inspect them when returning to an existing directory.
- Direct file tools reject traversal, hidden paths, symlinks, hard-linked files and selected sensitive names. Changes are rechecked after approval. These are best-effort checks and cannot protect against every concurrent filesystem change.
- Direct command checks reject selected destructive utilities, shell launchers, absolute path arguments and non-inspection Git subcommands. They do not interpret programs, scripts or every command option.
- Python, tests and other allowed programs can still read and write files, spawn other processes and access the network. Temporary copies and minimal child environments are not isolation boundaries. A repository can execute code during import or test discovery.
- Keep a separate backup or commit before running a swarm. A rollback covers certain tracked edits only.

## Data

Project text, excerpts, tool results, memory and skill instructions can reach any enabled provider. Only configure providers you trust with the whole task. Redaction covers configured provider tokens and selected recognizable credential formats. It can miss split, encoded or unfamiliar secrets. Never rely on redaction alone.

Local history, undo data, drafts and backups may contain sensitive source. Protect `~/.relaycode` and inspect `agents.md` before committing. Avoid uploading session databases. Review debug archives before sharing. Rotate exposed credentials at their provider and remove obsolete values from your environment.

## Reporting

Share a minimal reproduction privately with the maintainer. Include the version, operating system, approval mode and expected behavior. Remove credentials, private code and personal paths. No public reporting contact has been designated yet.

## Preview verification

Use `--self-test` for local scripted checks. A live `/probe` sends a fixed prompt to the selected routes and consumes quota. A passing probe does not verify code quality, tool use or account billing. Old Google environment variables are ignored for routing. Remove unused credentials from the launch environment.
