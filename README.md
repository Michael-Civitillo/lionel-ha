# Lionel LionChief for Home Assistant

[![Tests](https://github.com/Michael-Civitillo/lionel-ha/actions/workflows/tests.yml/badge.svg)](https://github.com/Michael-Civitillo/lionel-ha/actions/workflows/tests.yml)
[![Validate](https://github.com/Michael-Civitillo/lionel-ha/actions/workflows/validate.yml/badge.svg)](https://github.com/Michael-Civitillo/lionel-ha/actions/workflows/validate.yml)
[![HACS](https://img.shields.io/badge/HACS-custom%20repository-41BDF5.svg)](https://hacs.xyz)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

Every December a Lionel train circles our Christmas tree, and every evening somebody has to go
find the remote. I built this integration so the train is just another part of the decorations:
when the tree lights come on at dusk the train starts rolling, the whistle blows at bedtime, and
everything shuts down together with the rest of the house.

It turns Lionel **LionChief** Bluetooth locomotives into native Home Assistant devices: speed,
direction, horn, bell, headlight, announcements and volumes become entities you can use in
automations, dashboards and voice assistants. It speaks the LionChief Bluetooth LE protocol
through Home Assistant's own Bluetooth stack, so it works with **any radio Home Assistant
supports**: a USB Bluetooth adapter on the Home Assistant host, or an
[ESPHome Bluetooth proxy](https://esphome.io/projects/) such as an M5Stack ATOM Lite placed next
to the layout. No custom firmware required.

The project is fully open source (MIT). If you run Lionel trains too, I would love to see what
you build with it, and I need your help to support more locomotives: LionChief Plus 2.0, the
newer "Bluetooth 5.0" sets and Legacy engines with Bluetooth all speak dialects of the same
protocol that nobody has completely mapped yet. Feedback, issues and pull requests are very
welcome; see [Contributing](#contributing).

> **Status:** early release. The protocol comes from community captures of first generation
> LionChief engines; my own test engine is a 2025 Thomas & Friends set. LionChief Plus 2.0, the
> 2023+ "Bluetooth 5.0" sets and Legacy engines with Bluetooth are expected to work for the core
> functions and have tooling built in to discover what else they can do. Please file a
> [compatibility report](https://github.com/Michael-Civitillo/lionel-ha/issues/new?template=compatibility_report.yml)
> for your engine, whether it works or not.

## Quick start

1. **Give Home Assistant a Bluetooth radio** within a few metres of the track: a USB adapter on
   the Home Assistant machine (passed through to the VM if you run one) or an ESPHome Bluetooth
   proxy. Recommended adapters and setup steps: [docs/hardware.md](docs/hardware.md).
2. **Install the integration** with HACS: three-dot menu → *Custom repositories* → add
   `https://github.com/Michael-Civitillo/lionel-ha` as *Integration* → download → restart.
3. **Power the track and switch the remote off.** The locomotive appears under
   *Settings → Devices & services* as *Discovered: Lionel LionChief*. Click **Add**.
4. **Drive.** Open the new device, move the **Speed** slider, press **Horn blast**, toggle the
   **Headlight**. Every control is an entity you can put in a dashboard or automation.

Something not working? See the [FAQ](#faq) and [docs/hardware.md](docs/hardware.md), then open an
issue with the diagnostics download from the device page.

## Features

| Entity | What it does |
|---|---|
| **Speed** (number, 0–31) | Throttle in the locomotive's own speed steps. 0 stops. |
| **Direction** (select) | Forward / Reverse. |
| **Stop** (button) | Sets speed 0. |
| **Headlight** (light) | On/off. |
| **Bell**, **Horn** (switch) | Hold the bell or horn on. |
| **Horn blast** (button) | Sounds the horn for a configurable duration (default 1 s). |
| **Random announcement** (button) | Plays one of the locomotive's phrases. |
| **Announcement 1…6** (buttons, disabled by default) | Play a specific phrase. Enable the ones your engine responds to. |
| **Master volume** (number, 0–7) and **Horn / Bell / Speech / Engine volume** (number, 0–15) | Sound levels (Configuration section). |
| **Horn / Bell / Speech / Engine pitch** (select, disabled by default) | Lowest … Highest (Configuration section). |
| **Smoke** (switch, experimental, LionChief Plus 2.0 / Legacy profiles only) | Unverified command, disabled by default. |
| **Connect** (button) | Opens the connection now, so the next command responds instantly. |
| **Disconnect** (button) | Releases the locomotive so the physical remote or the Lionel app can take over. |
| **Connected** (binary sensor) | Whether Home Assistant currently holds the Bluetooth connection. |
| **Signal strength**, **Bluetooth adapter** (sensors, disabled by default) | How well, and through which adapter or proxy, Home Assistant hears the locomotive. Handy for placing proxies. |
| **Last status frame** (sensor, disabled by default) | The raw status the locomotive last reported, for protocol discovery. |

Also included:

- **Automatic discovery.** A powered locomotive shows up under *Settings → Devices & services*.
  Not discovered? Pick it from every Bluetooth device in range, or type its address (it can even
  be switched off at the time).
- **Repairs that say what is wrong**, for example when the only radio that hears the locomotive
  cannot connect to devices (Shelly devices, some Zigbee coordinators), or when a device does not
  accept LionChief commands.
- **Multiple locomotives**, each its own device.
- **Services** `lionchief.horn`, `lionchief.announce` and `lionchief.send_command` (raw command
  bytes for experimenting with newer engines).
- **`lionchief_frame` events** for every status frame the locomotive sends, plus a diagnostics
  download with the last 20 frames and every adapter that hears the locomotive, so undocumented
  behaviour can be captured and shared.
- **Device identity.** Model, firmware, hardware revision and serial number are read from the
  locomotive and shown on its device page.
- Ships its own brand icon (shown by Home Assistant 2026.3 and newer without a brands-repository
  entry).
- A standalone **command line tool** (`scripts/lionchief_cli.py`) that runs on a laptop,
  including macOS, to test a locomotive without Home Assistant.

## Hardware you need

1. A LionChief / LionChief Plus 2.0 / Bluetooth-equipped Lionel locomotive on powered track.
2. A Bluetooth radio reachable from Home Assistant, **one of**:
   - a USB Bluetooth adapter on the Home Assistant machine (for VMs it must be passed through to
     the VM), or
   - an ESPHome Bluetooth proxy (for example an M5Stack ATOM Lite flashed from your browser).

The radio must be able to **connect** to devices. Some radios only listen: Shelly devices and
SMLIGHT coordinators (for example the SLZB-MRW10) can report that a locomotive is there but
cannot drive it. The integration tells you when that is the case.

See [docs/hardware.md](docs/hardware.md) for recommended adapters, VM passthrough notes
(Mac mini, Proxmox) and proxy setup.

**Important:** a locomotive accepts one controller at a time. While Home Assistant is connected,
the hand-held remote and the Lionel app cannot drive it. By default the integration releases the
connection two minutes after the train stops, so the remote keeps working; press **Disconnect**
to release it immediately, or turn on *Always stay connected* in the options for instant
response at the cost of locking the remote out.

## Installation

### HACS (recommended)

1. In HACS open the three-dot menu → **Custom repositories**.
2. Add `https://github.com/Michael-Civitillo/lionel-ha` with category **Integration**.
3. Search for **Lionel LionChief**, download it and restart Home Assistant.

### Manual

Copy `custom_components/lionchief` into your `config/custom_components/` folder and restart.

## Setup

1. Put the locomotive on powered track and **switch its remote off** (or close the Lionel app),
   so the engine is available.
2. Home Assistant shows *Discovered: Lionel LionChief* under *Settings → Devices & services*.
   Click **Add**. If nothing is discovered, use **Add integration → Lionel LionChief** to pick the
   engine from a list of locomotives currently in range. If yours is not in the list, tick
   *My locomotive is not in this list* to search again, pick it from every Bluetooth device in
   range, or enter its Bluetooth address. A locomotive added by address may be switched off; it
   becomes available as soon as it advertises.
3. Open the device page: the default name is the advertised Bluetooth name (for example
   `LC-0-1-0429-754D`); rename it to taste.

### Options

Device page → **Configure**:

| Option | Default | Meaning |
|---|---|---|
| Release the connection after | 120 s | Idle time after the train stops before Home Assistant disconnects so the remote/app can take over. 0 keeps the connection until you press Disconnect. The connection is never released while the train is moving. |
| Always stay connected | off | Hold the connection permanently for instant response (locks out the remote). |
| Horn blast duration | 1 s | Length of the Horn blast button. |
| Locomotive type | Automatic | Pick LionChief / LionChief Plus 2.0 / Legacy to enable the matching features; Automatic uses what the engine reports. |
| Number of announcement buttons | 6 | How many numbered announcement buttons exist. |
| Resume speed after an unexpected disconnect | off | A locomotive stops when its controller disappears. With this on, the last speed is sent again once reconnected. |

The collapsed **Advanced Bluetooth settings** section holds compatibility switches. Keep the
defaults unless a compatibility report suggests otherwise:

| Option | Default | Meaning |
|---|---|---|
| Read the locomotive's state after connecting | on | Ask for lights, bell, volumes and pitches after every connection, so Home Assistant shows what the locomotive is really doing. |
| Tell the locomotive before disconnecting | on | Send the goodbye command the Lionel app sends before releasing the locomotive. |
| Command write mode | Automatic | Whether to wait for the locomotive to confirm each command. |
| Command checksum | Standard | How the last byte of each command is calculated ([protocol notes](docs/protocol.md#frames)). Only change it if the locomotive ignores every command. |

Changes apply right away, even while the train runs. Only *Locomotive type* and *Number of
announcement buttons* add or remove entities; for those the integration reloads, which releases
the Bluetooth connection, so the reload waits until the train has stopped (a moving locomotive
stops when its controller disconnects). While the reload runs, commands are refused for a
moment with a message saying so.

## Services

```yaml
# Sound the horn for two seconds
service: lionchief.horn
target:
  device_id: <your locomotive>
data:
  duration: 2

# Play announcement 3 (0 = random)
service: lionchief.announce
target:
  device_id: <your locomotive>
data:
  index: 3

# Send a raw command: header and checksum are added for you (this example tries smoke on)
service: lionchief.send_command
target:
  device_id: <your locomotive>
data:
  command: "52"
  data: "01"
```

## Example automations

**Run with the Christmas lights.** The transformer sits on a smart plug. When the tree lights come
on, power the track, wait for the engine to appear, then roll:

```yaml
alias: Train runs with the tree
trigger:
  - platform: state
    entity_id: switch.christmas_tree_lights
    to: "on"
action:
  - service: switch.turn_on
    target:
      entity_id: switch.train_transformer
  - wait_template: "{{ not is_state('number.thomas_speed', 'unavailable') }}"
    timeout: "00:02:00"
  - service: light.turn_on
    target:
      entity_id: light.thomas_headlight
  - service: lionchief.horn
    target:
      entity_id: number.thomas_speed
    data:
      duration: 1.5
  - service: number.set_value
    target:
      entity_id: number.thomas_speed
    data:
      value: 8
```

**Bedtime.** When the decorations go off, stop the train first, say goodnight, then cut power:

```yaml
alias: Train stops with the decorations
trigger:
  - platform: state
    entity_id: switch.christmas_tree_lights
    to: "off"
action:
  - service: button.press
    target:
      entity_id: button.thomas_stop
  - service: lionchief.announce
    target:
      entity_id: number.thomas_speed
  - delay: "00:00:10"
  - service: switch.turn_off
    target:
      entity_id: switch.train_transformer
```

Other ideas: a motion sensor that starts the train when the kids walk into the room, a doorbell
that blows the whistle, a bedtime scene that dims the room and slows the train, or a voice
command for "all aboard". If you build something fun, open an issue or a pull request and share
it; the best ones will end up in the documentation.

## Command line tool

For bench testing without Home Assistant (works on Linux, macOS and Windows):

```bash
pip install bleak bleak-retry-connector
python scripts/lionchief_cli.py scan
python scripts/lionchief_cli.py drive  LC-0-1-0429-754D    # interactive throttle
python scripts/lionchief_cli.py status LC-0-1-0429-754D    # what the locomotive reports
python scripts/lionchief_cli.py info   LC-0-1-0429-754D    # GATT table + identity
python scripts/lionchief_cli.py --dump frames.log monitor LC-0-1-0429-754D
```

`--checksum` and `--write-mode` (before the command) are the same compatibility switches as the
advanced options, so you can find the right setting for a stubborn locomotive on the bench.

## FAQ

**The locomotive shows as unavailable.** It is not advertising: track power is off, it is out of
range, or another controller (the remote or the Lionel app) is connected to it. Switch the remote
off and it reappears within a minute or so. If *Settings → Repairs* says it *cannot be
controlled*, the only radio that hears it cannot connect to devices; add a USB adapter or an
ESPHome Bluetooth proxy near the track.

**The locomotive is not discovered.** Use **Add integration → Lionel LionChief**, tick *My
locomotive is not in this list* and pick it from every Bluetooth device in range or enter its
address. The *Bluetooth* integration's advertisement monitor shows the devices Home Assistant
hears.

**My remote stopped working.** Home Assistant is connected. Press **Disconnect**, wait for the
idle release, or turn off *Always stay connected*.

**The train stopped by itself.** LionChief engines stop when their controller disconnects. Check
the Home Assistant log for "Unexpectedly disconnected": usually range or interference. Move the
adapter or proxy closer to the track; see [docs/hardware.md](docs/hardware.md).

**Announcement 3 does nothing.** The phrases and their count depend on the model. Enable only the
numbered buttons that work and tell us in a compatibility report.

**Can I use my ESP32 as the radio?** Yes. Flash it as an ESPHome Bluetooth proxy; the integration
uses whichever adapter hears the train best and fails over between them.

## Documentation

- [docs/hardware.md](docs/hardware.md): radios, recommended USB adapters, VM passthrough, ESPHome
  proxies and troubleshooting.
- [docs/compatibility.md](docs/compatibility.md): locomotives tested by the community.
- [docs/protocol.md](docs/protocol.md): the LionChief Bluetooth protocol as currently understood,
  and how to capture commands from newer engines.
- [docs/architecture.md](docs/architecture.md): how the code is organised, the rules it follows
  and step-by-step recipes for adding commands, entities, locomotive families, options and
  services.
- [AGENTS.md](AGENTS.md): the short rulebook for contributors and coding assistants.

## Contributing

Contributions of every kind are welcome: locomotive test reports, protocol captures, bug
reports, documentation, translations, automations and code. See
[CONTRIBUTING.md](CONTRIBUTING.md) for how to set up a development environment and how to add
support for a locomotive family. The quickest way to help is to
[report which features work on your engine](https://github.com/Michael-Civitillo/lionel-ha/issues/new?template=compatibility_report.yml).

```bash
scripts/setup      # virtualenv with Home Assistant and the test tooling
scripts/lint       # ruff, mypy, pytest
scripts/develop    # local Home Assistant instance with the integration loaded
```

The protocol implementation lives in `custom_components/lionchief/lionchief_ble/` and has no
Home Assistant dependencies, so it can be reused by other projects.

## Credits

The protocol knowledge comes from the open source community:
[Property404/lionchief-controller](https://github.com/Property404/lionchief-controller) (MIT),
[pedasmith/BluetoothDeviceController](https://github.com/pedasmith/BluetoothDeviceController),
[thetestgame/pyLionChief](https://github.com/thetestgame/pyLionChief) (MIT),
[jasper-186/lionchief](https://github.com/jasper-186/lionchief) (Apache-2.0) and
[iamjoshk/lionel_controller](https://github.com/iamjoshk/lionel_controller).
This project is an independent, clean-room implementation and is not affiliated with Lionel LLC.
LionChief is a trademark of Lionel LLC.
