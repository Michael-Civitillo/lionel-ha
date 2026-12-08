# Contributing

Thanks for helping make Lionel trains part of the smart home. This project is MIT licensed and
maintained in the open; every kind of contribution is welcome.

## Ways to help

- **Test your locomotive.** Install the integration, try each entity and file a
  [compatibility report](https://github.com/Michael-Civitillo/lionel-ha/issues/new?template=compatibility_report.yml)
  with the model number and firmware shown on the device page. Reports for engines that do
  *not* work are just as valuable.
- **Decode newer engines.** LionChief Plus 2.0, the 2023+ "Bluetooth 5.0" sets and Legacy
  engines with Bluetooth have functions (smoke, momentum, speed limit, couplers, crew talk) whose
  bytes are not public. [docs/protocol.md](docs/protocol.md) explains how to capture them with
  the `lionchief.send_command` service, the command line tool, or a Bluetooth packet capture of
  the Lionel app.
- **Report bugs** with the diagnostics download from the device page and a debug log.
- **Share automations.** Open an issue or pull request with what you built; good ones go into
  the README.
- **Improve the docs or add a translation** under `custom_components/lionchief/translations/`.

## Start here

- [docs/architecture.md](docs/architecture.md) is the code map: how data flows, the rules that
  must not be broken and a recipe for every common change (new command, entity, locomotive
  family, option, service, status frame).
- [AGENTS.md](AGENTS.md) is the short rulebook. If you work with a coding assistant, point it at
  that file first; the recipes, the consistency tests and `scripts/lint` are there so that
  changes stay consistent no matter who or what writes them.
- The code is deliberately uniform: entities are description based, commands are registered in
  one table and built by one function each, and every file starts with a docstring that says
  what it is for and how to extend it. Please keep it that way.

## Development setup

```bash
git clone https://github.com/Michael-Civitillo/lionel-ha
cd lionel-ha
scripts/setup       # creates .venv with Home Assistant and the test tooling
scripts/lint        # ruff format + check, mypy, pytest
scripts/develop     # starts a local Home Assistant with the integration loaded
```

Tests use a fake Bluetooth layer (`tests/fake_ble.py`), so no locomotive or adapter is needed to
run them. Please add tests for new behaviour and keep `scripts/lint` green.

CI also runs the tests against the oldest Home Assistant release the integration supports and
the newest one. To do the same locally, create a second virtual environment and install
`requirements_test_min.txt` (Python 3.13) or `requirements_test_latest.txt` (Python 3.14; run
`pytest -p no:respx`, see the comment in that file).

## Adding support for a locomotive family

1. Put protocol facts in `custom_components/lionchief/lionchief_ble/commands.py` with the right
   `Confidence` level and a comment on where the bytes came from. Anything not confirmed on
   hardware is `EXPERIMENTAL` and must stay disabled by default.
2. Describe the family's capabilities in `custom_components/lionchief/profiles.py`, including
   how to recognise it from the Device Information strings or advertised name.
3. Add entities only when a profile supports them; follow the existing description based
   pattern in `number.py`, `switch.py`, `select.py` and `button.py`.
4. Update `docs/compatibility.md` and `docs/protocol.md`.

## Pull requests

- Keep commits focused and use conventional commit messages (`feat:`, `fix:`, `docs:`, `chore:`).
- Run `scripts/lint` before pushing; CI runs ruff, mypy, pytest (with a coverage floor and the
  consistency checks in `tests/test_consistency.py`), hassfest and the HACS action.
- Add a line to `CHANGELOG.md` under *Unreleased*.
- Describe what you tested and on which locomotive.
- By contributing you agree that your work is released under the MIT license.
