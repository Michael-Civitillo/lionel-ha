# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added

- Architecture guide with recipes (`docs/architecture.md`), contributor rulebook (`AGENTS.md`),
  consistency tests and a coverage floor to keep the code base uniform as it grows.
- Quick start section in the README.
- The client library can ask the locomotive for its status and sound settings (queries `01`
  and `04`) and decodes the sound settings answer, so direction, headlight, bell, volumes and
  pitches can show what the locomotive remembers.
- Compatibility switches in the client library: three checksum conventions and writes with or
  without response.
- *Advanced Bluetooth settings* in the options: read the locomotive's state after connecting,
  tell it before disconnecting, command write mode and command checksum.
- Setup for a locomotive that is not discovered: pick it from every Bluetooth device in range or
  enter its Bluetooth address (it may be switched off at the time).
- Repairs that explain what is wrong: a locomotive heard only by radios that cannot connect
  (Shelly devices, SMLIGHT coordinators), and a device that does not accept LionChief commands.
  Setup explains the same when no radio that can connect hears the locomotive.
- *Connect* button, *Speech pitch* and *Engine pitch* selects and a *Bluetooth adapter* sensor
  that shows which adapter or proxy hears the locomotive.
- Diagnostics list every adapter and proxy that hears the locomotive, and also work for a
  locomotive that failed to load.
- Command line tool: `status` command, `--checksum` and `--write-mode` switches.
- CI runs the tests against the oldest supported and the newest Home Assistant release.

### Fixed

- A locomotive that comes back with exactly the same advertisement as before is noticed again,
  and one whose power was cut right after a connection ended no longer stays available.
- The integration loads when the locomotive is switched off at startup instead of failing and
  retrying; its entities become available when it advertises.
- Changing the options no longer reloads the integration, which stopped a moving train. The two
  options that add or remove entities reload once the train has stopped, no speed is waiting to
  be resumed and no command is running; commands sent during that reload are refused with a
  clear message.
- Services skip locomotives that are switched off and fail at once, naming them, when no target
  is available. Service calls time out instead of hanging.
- Errors say what to do: every adapter busy, locomotive not reachable, connection interrupted,
  device not supported.
- `lionchief.send_command` explains values that YAML read as numbers (unquoted `0x52`) instead
  of sending the wrong byte.
- The signal strength sensor now follows the signal (Home Assistant does not report
  advertisements that only differ in strength) and keeps its last value while connected.
- *Always stay connected* keeps trying while the locomotive is seen, with a growing pause, and
  no longer retries a device that refuses connections on every advertisement.
- No error is logged when the integration unloads after Home Assistant started shutting down.

- A command that failed while the connection was still up no longer closes the connection, which
  used to stop a moving train. The command is retried on the same connection instead.
- Speed and horn are shown as off as soon as the connection ends, for whatever reason, because
  the locomotive stops when its controller goes away.
- The idle period now starts when a command has finished, so a slow connection can no longer be
  released the moment it is established, and never while a command is being written.
- Pressing Stop while the connection is being restored is no longer overridden by the speed that
  was waiting to be resumed, and that speed is forgotten when reconnecting fails.
- A connection that drops while it is being set up is retried cleanly; a caller that gives up
  (a timeout) can no longer leave a half open connection behind.
- Commands to a locomotive that is switched off fail after one connection attempt instead of
  three, and writes on a link that went silent time out instead of blocking later commands.
- Reading the model and firmware no longer delays the first command, and an incomplete answer is
  read again on a later connection instead of being stored for good.
- A pitch change no longer undoes a volume change that was sent just before it.
- Errors in background reconnects are logged instead of silently ending the reconnect.

### Changed

- Friendlier README: a quick tour, one-click setup buttons, a table of the train's controls,
  ready-to-copy automations in the current YAML syntax and plain-language troubleshooting.
- The speed reported in a status frame is no longer copied into the speed entity. It is not
  established what it measures, and a wrong value would keep the connection open for ever. The
  value is still shown on the *Last status frame* sensor.
- A status frame that the locomotive repeats within a second fires one `lionchief_frame` event.

## [0.1.0] - 2026-11-08

### Added

- Home Assistant integration for Lionel LionChief Bluetooth locomotives using Home Assistant's
  Bluetooth stack (local adapters and ESPHome proxies), with automatic discovery and a manual
  picker.
- Entities: speed, direction, stop, headlight, bell, horn, horn blast, announcements, master
  and per-channel volumes, horn/bell pitch, experimental smoke (LionChief Plus 2.0 / Legacy
  profiles), disconnect, connected, signal strength and last status frame.
- Connection management that connects on demand, never releases a moving locomotive, frees the
  engine for the hand-held remote after an idle period, and optionally stays connected.
- Device Information (model, firmware, hardware, serial) shown on the device page and used to
  pick a capability profile; manual locomotive type override.
- Services `lionchief.horn`, `lionchief.announce`, `lionchief.send_command`; `lionchief_frame`
  events; diagnostics with recent status frames.
- Standalone command line tool for bench testing without Home Assistant.
- Documentation: hardware guide (USB adapters, VM passthrough, ESPHome proxy), protocol notes,
  compatibility table.
