# Changelog

All notable changes to this project are documented here. The format follows
[Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and the project uses
[Semantic Versioning](https://semver.org/).

## [Unreleased]

### Added

- Architecture guide with recipes (`docs/architecture.md`), contributor rulebook (`AGENTS.md`),
  consistency tests and a coverage floor to keep the code base uniform as it grows.
- Quick start section in the README.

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
