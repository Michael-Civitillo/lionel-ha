# Guide for contributors and coding assistants

This file is for anyone, human or automated, who changes code in this repository. It is short on
purpose; the details live in [docs/architecture.md](docs/architecture.md).

## Before you change anything

1. Read `docs/architecture.md`: the code map, the data flows, the rules and the recipes.
2. Find the recipe that matches your task (add a command, entity, locomotive family, option,
   service, or decode a frame) and follow it step by step. Every recipe lists the files to
   touch and the tests to update.
3. Set up the environment once: `scripts/setup`.

## While you work

- Keep the two layers apart: `custom_components/lionchief/lionchief_ble/` must never import
  Home Assistant. Home Assistant code talks to the locomotive only through `LionChiefClient`.
- Follow the existing patterns instead of inventing new ones. Entities are description based
  (`DESCRIPTIONS` tuples), commands are registered in `commands.py` and built in `protocol.py`,
  client methods are one per command.
- Keep unique ids and entity keys stable. Renaming a key orphans users' entities and history.
- Anything not verified on a real locomotive is experimental: `Confidence.EXPERIMENTAL`, entity
  disabled by default, gated by a profile flag, and documented as such.
- Never let the client release a connection while the locomotive is moving; the train stops.
- All user visible text goes through `strings.json` and `translations/en.json` (identical files);
  every entity and service gets an icon in `icons.json`.
- Do not add PyPI requirements to `manifest.json` unless there is no other way.
- Write small functions with docstrings; explain *why* in comments when the reason is not obvious
  (locks, timers, protocol quirks).
- Add or update tests for every behaviour change. Use the fake BLE layer; never require hardware
  or network access in tests.

## Before you finish

Run `scripts/lint`. It must pass completely:

```
ruff format .            formatting
ruff check .             lint rules, including docstrings
mypy                     types (strict for the protocol layer)
pytest                   tests, including the consistency checks and the coverage floor
```

Then:

- Update `docs/protocol.md`, `docs/compatibility.md` or the README when behaviour, commands or
  supported hardware changed.
- Add a line to `CHANGELOG.md` under *Unreleased*.
- Use a conventional commit message (`feat:`, `fix:`, `docs:`, `test:`, `chore:`), written in
  plain language about the change. Commit messages, comments and documentation must not
  contain tool or model identifiers.

## Definition of done

- [ ] Followed the matching recipe in `docs/architecture.md`
- [ ] Tests added or updated, `scripts/lint` green
- [ ] Strings, translations and icons updated for anything user visible
- [ ] Experimental features disabled by default and labelled
- [ ] Docs and changelog updated
