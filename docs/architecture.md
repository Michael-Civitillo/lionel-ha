# Architecture and code map

Read this before changing code. It explains how the pieces fit together, which rules must never
be broken, and gives step-by-step recipes for the most common changes.

## The big picture

```
 Lionel locomotive          Home Assistant host (or VM)                          Home Assistant
 (BLE peripheral)           ┌────────────────────────────┐                        ┌────────────────────────────┐
                            │ bluetooth integration      │   BLEDevice,           │ custom_components/lionchief│
   advertises  ───────────▶ │ (USB adapter or ESPHome    │ ──advertisements──▶    │  coordinator.py            │──▶ entities
   "LC-0-1-..."             │  proxy, HA picks the best) │                        │  (availability, events)    │    (number, select, ...)
                            └────────────────────────────┘                        │                            │
   GATT connection ◀──────────────── bleak / bleak-retry-connector ───────────── │  lionchief_ble/client.py   │◀── entity commands,
   write 00 45 10 AB  (speed 16)                                                  │  (connection lifecycle)    │    services
   notify 00 81 02 ...(status)                                                    │  lionchief_ble/protocol.py │
                                                                                  └────────────────────────────┘
```

Two layers, kept strictly apart:

| Layer | Directory | Knows about |
|---|---|---|
| **Protocol + BLE client** | `custom_components/lionchief/lionchief_ble/` | bytes, UUIDs, bleak. **Never imports Home Assistant.** Reusable from the command line tool and other projects. |
| **Home Assistant integration** | `custom_components/lionchief/` (everything else) | config entries, entities, services, translations. Talks to the locomotive only through `LionChiefClient`. |

A test (`tests/test_consistency.py`) fails if the protocol layer ever imports Home Assistant.

## Directory map

| File | Responsibility | Touch it when |
|---|---|---|
| `lionchief_ble/const.py` | UUIDs, value ranges, defaults | a range or UUID changes |
| `lionchief_ble/commands.py` | **Registry of commands** (opcode, arguments, confidence level) | adding or confirming a command |
| `lionchief_ble/protocol.py` | Builds frames (`speed_frame`, …) and questions, checksum conventions, parses the answers, hex helpers | adding a command or decoding a new frame |
| `lionchief_ble/models.py` | `TrainState`, `DeviceIdentity`, `StatusUpdate`, enums | the locomotive gains a new piece of state |
| `lionchief_ble/client.py` | `LionChiefClient`: connect on demand, locks, idle release, reconnect, state queries, notifications, identity read, one `set_*` method per command | adding a command, changing connection behaviour |
| `lionchief_ble/exceptions.py` | error types | rarely |
| `__init__.py` | `async_setup_entry`/`async_unload_entry`: wires client, coordinator and platforms. `client_settings` and `entity_settings` read the options; the update listener applies changed options | setup/teardown changes, adding an option |
| `const.py` | domain, option keys and defaults, service and event names | adding an option, service or event |
| `models.py` | `LionChiefRuntimeData` stored on the config entry, `LionChiefConfigEntry` type | adding something every platform needs |
| `profiles.py` | **Capability profiles** per locomotive family (which entities exist, ranges, experimental features) | supporting a new family |
| `coordinator.py` | bridges client callbacks to entities, tracks availability (advertisements and a periodic presence check), fires `lionchief_frame` events, persists identity, raises repair issues, reloads the entry once that is safe | changing how state or availability reaches entities |
| `entity.py` | `LionChiefEntity` base class: unique id, device info, availability. `async_run_client_command` (used by entities and services) runs a command with a timeout, tells the coordinator it is running and turns failures into translated errors | something every entity needs |
| `number.py` `select.py` `switch.py` `light.py` `button.py` `binary_sensor.py` `sensor.py` | one file per Home Assistant platform, description based | adding or changing an entity |
| `config_flow.py` | discovery flow, picker, the *not listed* menu (search again, every device in range, manual address), the listen-only notice, options flow with a collapsed advanced section | onboarding or options changes |
| `services.py` + `services.yaml` | `lionchief.horn`, `lionchief.announce`, `lionchief.send_command` | adding a service |
| `diagnostics.py` | diagnostics download | exposing more debug data |
| `strings.json` + `translations/en.json` | all user visible text (keep both identical) | any new entity, option, service, error |
| `icons.json` | icons per entity and service | any new entity or service |
| `manifest.json`, `../../hacs.json` | integration metadata, HACS metadata | version bumps, discovery matchers |
| `scripts/lionchief_cli.py` | command line tool using only the protocol layer | bench testing features |
| `tests/` | pytest suite with a fake BLE layer (`tests/fake_ble.py`) and helpers (`tests/helpers.py`) | every change |
| `requirements_test*.txt` | test dependencies for the oldest supported, the development and the newest Home Assistant release | Home Assistant upgrades |

## How data flows

### Discovery and setup

1. The locomotive advertises service `e20a39f4-…` and a name like `LC-0-1-0429-754D`.
2. Home Assistant matches the `bluetooth` matchers in `manifest.json` and calls
   `LionChiefConfigFlow.async_step_bluetooth`, which sets the unique id (the address), shows a
   confirmation form and stores `{address, local_name}` in the config entry.
   *Add integration* runs `async_step_user` instead: a list of locomotives heard by adapters that
   can connect. When the user's locomotive is not in it, `async_step_not_listed` offers to search
   again, `async_step_pick_device` (every connectable device in range) or `async_step_manual`
   (type the address, `normalize_address`). `async_step_listen_only` explains a locomotive that
   only listen-only adapters hear.
3. `async_setup_entry` looks the address up (`bluetooth.async_ble_device_from_address`). The
   entry loads even when no adapter hears the locomotive (a placeholder `BLEDevice` stands in
   until the first advertisement; entities are unavailable until then). It creates a
   `LionChiefClient` with `client_settings(entry.options)`, resolves the capability `Profile`,
   builds the `LionChiefCoordinator`, stores everything in `entry.runtime_data`, forwards the
   entity platforms and starts the coordinator's subscriptions.
4. Each platform's `async_setup_entry` reads `entry.runtime_data`, filters its entity
   descriptions through the profile and creates entities.

### Commands (Home Assistant → locomotive)

```
service call → entity method → LionChiefEntity.async_run_command(lambda: client.set_speed(12))
  → client._send(frame, then=commit) → _operation_lock → _run_locked (up to 3 tries)
      → _ensure_connected() → _write → write_gatt_char
  → client._commit(speed=12) updates TrainState optimistically → fires state callbacks
  → coordinator.async_set_updated_data(state) → every entity writes its new state
```

`async_run_command` (entities) and `async_run_client_command` (services) convert every BLE
failure into a `HomeAssistantError` with a translated message, so entity code never needs
try/except. They also tell the coordinator that a command is running, so a reload never cuts
one off, and refuse new commands once a reload has been scheduled (see *Options and reloads*).

### Status (locomotive → Home Assistant)

The locomotive only reports its state when asked. With `sync_state` the client asks after
connecting (`query_state`: status and sound settings). The answers arrive as notifications on the
status characteristic and go to `client._notification_handler`, which stores the raw frame,
decodes known frames with `protocol.parse_notification`, copies them into `TrainState`
(`_adopt_status`: direction, lights, bell; `_adopt_sound_settings`: volumes, pitches) and fires
both state and frame callbacks. Two rules apply: an answer never overrides a value that was
commanded after the question was sent (`_is_news`), and the reported speed is never taken over,
because a wrong "moving" would keep the connection open for ever. The coordinator turns every
frame into a `lionchief_frame` event for automations and protocol discovery.

### Availability

A locomotive is *available* while an adapter that can connect hears it (*seen*) or while we hold
its connection (a connected locomotive does not advertise). Entities inherit this through
`LionChiefEntity.available`; the `Connected` binary sensor is always available so it can show
"off". The details live in the docstring of `coordinator.py`; in short:

- Home Assistant only reports an advertisement when its content changed, so the coordinator
  combines three sources: reported advertisements (mark it seen, hand the fresh `BLEDevice` to
  the client), `bluetooth.async_track_unavailable` (mark it unseen) and a presence check every
  `PRESENCE_INTERVAL` that reads when the locomotive was last heard (Home Assistant records that
  time even for advertisements it does not report).
- When a connection ends, the locomotive counts as seen for `RELEASE_GRACE` seconds; if it is
  not heard again by then (power cut) it becomes unavailable.
- With *always connected* the presence check also asks the client to reconnect. Only a
  locomotive that just came back lifts the client's pause after failed attempts, so a device
  that refuses connections is not hammered.

### Repair issues

The coordinator raises two repair issues, with the id `<key>_<entry id>`:
`unsupported_device` (connected, but the LionChief command characteristic is missing) and
`no_connectable_adapter` (for `LISTEN_ONLY_GRACE` seconds only listen-only adapters, such as
Shelly devices, heard the locomotive). Both disappear by themselves once the cause is gone and
are deleted when the entry is removed.

### Options and reloads

Changing the options does not reload the entry. `_async_update_listener` in `__init__.py` passes
`client_settings(options)` to `client.configure`, which applies them to the running client, so a
moving train keeps moving. Only the options in `entity_settings` (locomotive type and number of
announcement buttons: they decide which entities exist) need a reload, and so does Device
Information that reveals another locomotive family.

Both go through `LionChiefCoordinator.async_reload_when_safe`. A reload closes the connection and
the train stops, so the reload waits while the train moves, while a speed waits to be resumed
after a dropped link (`client.resume_pending`) and while a command runs. The state callback, the
end of every command and the presence check try again. Once the reload is scheduled, new
commands are refused with the `reloading` error, so nothing can set the train moving at the
last moment. Nothing is reloaded while the entry unloads or Home Assistant stops.

### Connection lifecycle (`client.py`)

| Situation | Behaviour |
|---|---|
| First command | connect, resolve characteristics, subscribe to notifications, send the command. State queries and the Device Information read follow in a background task (`_post_connect`) |
| Command while connected | reuse connection; the idle timer restarts when the command is done |
| Idle timer fires, train stopped | send the disconnect notice `4B 00 00`, close the link (remote/app can take over) |
| Idle timer fires, train moving | stay connected, re-arm the timer (**a released locomotive stops**) |
| `always_connected` option | never idle out, reconnect whenever the locomotive is seen and on every presence check, with a growing pause after failed attempts (`async_request_connect`) |
| User presses Disconnect | close and suspend automatic reconnects until the next command |
| The link ends, for any reason | state: speed 0, horn off, not connected (`_mark_released`); the train stops by itself |
| Unexpected drop while moving | one reconnect attempt, optionally resend the speed (`resume_speed`) unless a speed was commanded meanwhile. `resume_pending` is true from the drop until the speed was sent or the attempt failed |
| Write fails, link still up | retry on the **same** link, up to 3 tries. Closing it would stop a moving train |
| Write fails, link gone or silent | clean up, reconnect, retry |
| Locomotive not reachable | fail after one connection attempt; `establish_connection` has already retried |
| Unload / Home Assistant stop | `client.stop()` sends the disconnect notice and closes |

Two flags drive this: `_user_disconnected` (Disconnect button; suspends reconnects) and `_stopped`
(client is dead). A connection is only closed in `_teardown`, which clears `self._client` *before*
closing the link, so the disconnect callback recognises an unexpected drop by
`client is self._client`. Two locks, always taken in this order: `_operation_lock` (one GATT
operation at a time: commands, queries, identity reads, idle release) and then `_connect_lock`
(opening and closing connections). Teardown runs in its own shielded task, so a caller that gives
up (a timeout) cannot leave a link half closed.

## Rules that must not be broken

1. **Never release a moving locomotive.** The idle timer and reloads must keep a train at
   speed > 0 connected; reloads go through `async_reload_when_safe`. Unloading and shutting down
   are the exception: the train stops, which is the safe outcome.
2. **The protocol layer never imports Home Assistant.** Tested.
3. **Unverified commands are `Confidence.EXPERIMENTAL`** and their entities are disabled by default
   and gated by a profile. Only mark a command `CONFIRMED` with evidence from a real locomotive.
4. **Every entity has a translation and an icon**, every service has a description, every option
   has a label and a help text. Tested.
5. **Optimistic state.** The locomotive only reports state when asked; entities show the last
   command and set `assumed_state = True`. Answers fill in what the locomotive remembers, but
   never override a newer command and never the speed.
6. **The Bluetooth address is the unique id** of the config entry and the prefix of every entity
   unique id (`<address>_<key>`). Never change existing keys; it would orphan users' entities.
7. **Options apply without a reload** (see *Options and reloads*). An option that decides which
   entities exist goes into `entity_settings` and reloads, but only through
   `async_reload_when_safe`. Document every option in `strings.json` `data_description`.
8. **No extra PyPI requirements** in `manifest.json` unless unavoidable; bleak and
   bleak-retry-connector come from Home Assistant's bluetooth integration.
9. **Tests and lint must pass** (`scripts/lint`): ruff format, ruff check, mypy, pytest with the
   coverage floor.

## Recipes

### Add a new command (new opcode or argument)

1. `lionchief_ble/commands.py`: add an `OPCODE_*` constant and a `CommandSpec` with the right
   `Confidence` and a comment on where the bytes came from.
2. `lionchief_ble/protocol.py`: add a `<name>_frame(...)` builder that validates ranges with
   `_ranged`/`_byte` and returns `build_frame(opcode, *args)`.
3. `lionchief_ble/models.py`: add a field to `TrainState` if the locomotive remembers the value.
4. `lionchief_ble/client.py`: add `async def set_<name>(...)` in the *Commands* section that calls
   `await self._send(<name>_frame(...), then=lambda: self._commit(<field>=<value>))`. Do not
   write to `self._state` yourself: `_commit` records the value, does the bookkeeping that keeps
   a late answer from overriding it, and fires the state callbacks.
5. Expose it: an entity (next recipe) and/or a service (recipe below).
6. Tests: byte example in `tests/test_protocol.py` (`test_frames`), client call in
   `tests/test_client.py::test_all_commands_encode_expected_frames`.
7. `docs/protocol.md`: add the row to the command table.

### Add a new entity

1. Pick the platform file. Each has a `DESCRIPTIONS` tuple (or a small class) and an
   `async_setup_entry` that filters by profile.
2. Add a description with a unique `key` (becomes `<address>_<key>`), `translation_key` (same as
   key), `value_fn` (reads `TrainState`), `set_fn`/`press_fn` (calls a client method) and, if
   needed, `supported_fn` (reads `Profile`) and `entity_category`.
3. `strings.json` **and** `translations/en.json`: add `entity.<platform>.<translation_key>.name`
   (and `state` translations for select options). Keep the two files identical.
4. `icons.json`: add `entity.<platform>.<translation_key>.default`.
5. If the feature is not confirmed on hardware: `entity_registry_enabled_default=False` and gate
   it with a profile flag.
6. Tests: add the tuple to `EXPECTED` in `tests/test_entities.py` and a behaviour test that
   checks the exact bytes written (`connector.client.writes`).
7. README: add a row to the *Your train's controls* table; mark it *hidden* when it is
   disabled by default.

### Support a new locomotive family

1. `profiles.py`: add a `LocomotiveType` value, a `Profile` entry (announcement count, smoke,
   pitch, ranges) and a `_MODEL_HINTS` entry so it is recognised from the Device Information
   strings when possible.
2. `strings.json`/`translations/en.json`: add the option label under
   `selector.locomotive_type.options`.
3. Gate family specific entities with `supported_fn=lambda profile: profile.<flag>`.
4. Tests: `tests/test_profiles.py`.
5. `docs/compatibility.md`: add the family and the engines that were tested.

### Add an option

1. `const.py`: `CONF_<NAME>` key and `DEFAULT_<NAME>`.
2. `config_flow.py`: add the field with a selector and the stored value as default, to
   `_options_schema` (everyday options) or `_advanced_schema` (compatibility switches, shown in
   the collapsed *Advanced Bluetooth settings* section). The flow flattens the section, so the
   value is stored as `entry.options[CONF_<NAME>]` either way.
3. Use it. A connection setting: add a keyword argument to `LionChiefClient.configure` and a line
   to `client_settings` in `__init__.py`; it then applies live, without a reload. An option that
   decides which entities exist: read it in the platform's `async_setup_entry` and add it to
   `entity_settings`, so changing it reloads (safely).
4. `strings.json`/`translations/en.json`: `options.step.init.data.<key>` and
   `data_description.<key>`, or the same under `options.step.init.sections.advanced`.
5. Tests: `tests/test_config_flow.py` (the options flow), `tests/test_init.py` (applied live or
   reloaded); `test_options_are_documented` fails until the strings exist.
6. README: add a row to the *Options* table, or to the *Advanced Bluetooth settings* table for a
   compatibility switch.

### Add a service

1. `const.py`: `SERVICE_<NAME>` and `ATTR_*` field names.
2. `services.py`: a schema (`cv.ENTITY_SERVICE_FIELDS` plus fields), a handler that resolves
   targets with `_async_targets(call)` and runs `async_run_client_command(...)` per locomotive,
   and a `hass.services.async_register` line in `async_setup_services`.
3. `services.yaml`: target `entity: integration: lionchief` plus field selectors.
4. `strings.json`/`translations/en.json`: `services.<name>` with name, description and fields.
5. `icons.json`: `services.<name>.service`.
6. Tests: `tests/test_services.py`.
7. README: add an example under *For tinkerers → Actions*.

### Decode a new status frame

1. Collect examples (diagnostics download, `Last status frame` sensor, `lionchief_frame` events or
   the CLI `--dump` option) and note what the locomotive was doing.
2. `lionchief_ble/protocol.py` `parse_notification`: return a new dataclass (add it to
   `models.py`) when the opcode matches.
3. `lionchief_ble/client.py`: add an `_adopt_<name>` method next to `_adopt_status` that copies
   the decoded values into `TrainState` (check `_is_news` per field so a newer command wins) and
   call it from `_notification_handler`. If the frame answers a question, send the question with
   `self._send(frame, expect=<answer opcode>)`.
4. Tests in `tests/test_protocol.py` with the captured bytes; `docs/protocol.md`.

## Testing

- `scripts/lint` runs everything CI runs: `ruff format`, `ruff check`, `mypy`, `pytest`.
- No hardware is needed. `tests/fake_ble.py` provides `FakeConnector` (stands in for
  `establish_connection`) and `FakeBleakClient` (records writes, simulates notifications and
  disconnects). The `connector` fixture patches it in; `connector.client.writes` holds the frames
  that would have reached the locomotive. Both fakes have switches for the things that go wrong
  with real radios (failing or hanging connects, writes, reads and disconnects, links that drop);
  use them to test the failure path of any connection change.
- `tests/bluetooth.py` holds helpers copied from Home Assistant core to inject advertisements.
- `tests/helpers.py`: `entity_id(hass, platform, key)` finds an entity by its key,
  `device_entry(hass, entry)` the locomotive's device, and `wait_for(condition)` waits for the
  client's own background tasks (reconnects, the post-connect housekeeping), which
  `hass.async_block_till_done()` does not wait for.
- `tests/conftest.py`: the `setup_entry` fixture loads a locomotive with `TEST_OPTIONS` (no idle
  release, a short horn blast, no state questions after connecting, so tests see only the frames
  they send); the autouse `fast_timers` fixture shortens every client delay.
- `tests/test_consistency.py` enforces the rules above (translations, icons, HA-free protocol
  layer, version numbers). If it fails, fix the inconsistency; do not weaken the test.
- Coverage must stay at or above the floor configured in `pyproject.toml`.
- CI runs the tests against the oldest supported Home Assistant (`requirements_test_min.txt`,
  must match `hacs.json`), the development version (`requirements_test.txt`) and the newest
  release (`requirements_test_latest.txt`, run with `-p no:respx`). Code that differs between
  releases checks for the feature (see `_EXTRACT_TAKES_HASS` in `services.py`), never the
  version number.
