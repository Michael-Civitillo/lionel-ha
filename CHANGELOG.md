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

### Fixed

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

- The speed reported in a status frame is no longer copied into the speed entity. It is not
  established what it measures, and a wrong value would keep the connection open for ever. The
  value is still shown on the *Last status frame* sensor.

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
