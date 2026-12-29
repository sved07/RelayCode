# RelayCode v0.50.1 · Experimental Preview

RelayCode is a Python terminal assistant for planning, editing and testing code with cloud-hosted models. It can switch routes after a rate limit and resume a checkpoint in the same project directory.

## Changes since 0.50.0

- Offline HTTP fixtures bind directly to the numeric loopback address and keep real ephemeral ports. This removes a hostname lookup that could stall server startup.
- Integration timeouts stop acceptance with a short error. HTTP timeouts identify the last observed stage. The 25-second subprocess limit remains in place.
- Updated CI actions for Node 24. The Ubuntu and macOS matrix still covers Python 3.10, 3.12 and 3.14.

## Upgrade

Download the wheel and run these commands in your RelayCode environment.

```sh
python -m pip install --upgrade ~/Downloads/relaycode_local-0.50.1-py3-none-any.whl
relaycode --version
relaycode --self-test
```

Alternatively, run `python3 RelayCode-v0.50.1.zip --demo` from the download directory. Remove --google-free from shell aliases or launch scripts. Existing project directories and local checkpoints need no conversion.

## Known limitations

- Provider catalogs can list unavailable endpoints. Probe results only confirm a short text response at the time of the check.
- Account billing and free allowances vary by provider. Probes consume quota. Token counts include only reported usage.
- Automated tests use scripted provider responses. Autonomous performance on a new project is unverified.
- Generated programs run with your permissions. Review SECURITY.md and start with a disposable project.

## License

RelayCode is distributed under Apache-2.0. See LICENSE in the source archive.
