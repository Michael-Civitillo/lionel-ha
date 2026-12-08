<p align="center">
  <img src="brand/logo.png" alt="" width="144">
</p>

<h1 align="center">Lionel LionChief for Home Assistant</h1>

<p align="center">
  <strong>Let Home Assistant drive your Lionel LionChief train.</strong><br>
  The tree lights come on, the whistle blows, and the train starts rolling. 🚂🎄
</p>

<p align="center">
  <a href="https://github.com/Michael-Civitillo/lionel-ha/actions/workflows/tests.yml"><img alt="Tests" src="https://github.com/Michael-Civitillo/lionel-ha/actions/workflows/tests.yml/badge.svg"></a>
  <a href="https://github.com/Michael-Civitillo/lionel-ha/actions/workflows/validate.yml"><img alt="Validate" src="https://github.com/Michael-Civitillo/lionel-ha/actions/workflows/validate.yml/badge.svg"></a>
  <a href="https://hacs.xyz"><img alt="HACS custom repository" src="https://img.shields.io/badge/HACS-custom%20repository-41BDF5.svg"></a>
  <a href="LICENSE"><img alt="License: MIT" src="https://img.shields.io/badge/License-MIT-yellow.svg"></a>
</p>

<p align="center">
  <a href="#-all-aboard-getting-started">Get started</a> ·
  <a href="#-your-trains-controls">Controls</a> ·
  <a href="#-automations-to-steal">Automations</a> ·
  <a href="#-help">Help</a> ·
  <a href="#-join-the-crew">Contribute</a>
</p>

## 🎄 Why this exists

Every Christmas I set up Lionel trains around the tree for my kids, and every evening somebody
had to go and find the remote. So I taught Home Assistant to drive the train. Now it's just part
of the decorations: when the tree lights come on at dusk, the headlight flicks on, the whistle
blows and the train starts its laps. At bedtime it stops, says goodnight and powers down with
the rest of the house.

This integration turns a LionChief locomotive into a regular Home Assistant device. Speed,
direction, horn, bell, headlight, announcements and volumes become controls you can put on a
dashboard, use in automations or hand to a voice assistant. It talks to the train through Home
Assistant's own Bluetooth support, so there's no extra app, no hub and no custom firmware.

It's not just for the holidays, either. If you run Lionel trains, I'd love to see the
automations you build, and with your help this can support many more locomotives. It's fully
open source (MIT), and feedback, issues and pull requests are all welcome.

> [!NOTE]
> **Early days!** The protocol comes from the community's research on first generation
> LionChief engines, and my own engine is a 2025 Thomas & Friends set. LionChief Plus 2.0, the
> 2023+ "Bluetooth 5.0" sets and Legacy engines with Bluetooth should handle the basics, and the
> integration has tools built in to discover what else they can do. Whether your engine works or
> not, a [compatibility report](https://github.com/Michael-Civitillo/lionel-ha/issues/new?template=compatibility_report.yml)
> helps everyone.

## ✨ What it can do

- 🚦 **Drive**: speed, direction and a big Stop button.
- 📯 **Make some noise**: horn (the whistle, on steam engines), bell and the locomotive's own
  announcements.
- 💡 **Light the way**: headlight on and off.
- 🔊 **Tune the sound**: volume and pitch for the horn, bell, speech and engine.
- 🔎 **Finds your train by itself**: power the track and Home Assistant offers to add it.
- 🤝 **Shares with the remote**: lets go of the train two minutes after it stops, so the remote
  and the Lionel app work again.
- 🚂🚂 **More than one train**: every locomotive becomes its own device.
- 🩺 **Explains problems**: Repairs tell you in plain words what is wrong, for example when your
  Bluetooth radio can hear the train but can't drive it.
- 🧪 **Toys for tinkerers**: raw commands, live status messages, diagnostics and a command line
  tool.

## 🧰 What you need

1. 🚂 **A Lionel locomotive with Bluetooth.** LionChief, LionChief Plus 2.0, the newer
   "Bluetooth 5.0" sets or a Legacy engine with Bluetooth. If it works with Lionel's LionChief
   app, it's worth a try.
2. 🏠 **Home Assistant 2025.8 or newer**, with [HACS](https://hacs.xyz) installed.
3. 📡 **A Bluetooth radio in the same room as the track.** Either a USB Bluetooth adapter on the
   Home Assistant machine (passed through to the VM if Home Assistant runs in one), or an
   [ESPHome Bluetooth proxy](https://esphome.io/projects/) such as an M5Stack ATOM Lite, flashed
   from your browser and plugged in next to the layout. The [hardware guide](docs/hardware.md)
   has recommended adapters and step by step instructions.

> [!IMPORTANT]
> The radio has to be able to **connect** to the train, not just listen. Shelly devices and
> SMLIGHT coordinators (for example the SLZB-MRW10) can hear that a locomotive is there but
> cannot drive it. No need to guess: the integration tells you when that is the case.

## 🚉 All aboard: getting started

1. **Install the integration.** Click the button to open this repository in HACS, then
   download **Lionel LionChief** and restart Home Assistant.

   [![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=Michael-Civitillo&repository=lionel-ha&category=integration)

   <details>
   <summary>No button? Add it by hand</summary>

   In HACS open the three-dot menu → **Custom repositories**, add
   `https://github.com/Michael-Civitillo/lionel-ha` with the type **Integration**, then search for
   **Lionel LionChief**, download it and restart Home Assistant.

   Not using HACS? Copy the `custom_components/lionchief` folder into your Home Assistant
   `config/custom_components/` folder and restart.

   </details>

2. **Wake up the train.** Put the locomotive on the track, turn on the track power and switch
   the remote off (or close the Lionel app). A locomotive talks to one controller at a time, so
   the remote has to let go first.
3. **Add it.** Within a minute *Settings → Devices & services* shows **Discovered: Lionel
   LionChief**. Click **Add**. Nothing there? Start the setup yourself and pick your train from
   the list:

   [![Open your Home Assistant instance and start setting up a new integration.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=lionchief)

4. **Give it a name.** The device starts out with its Bluetooth name, something like
   `LC-0-1-0429-754D`. Rename it on the device page to something friendlier, like *Thomas*.
5. **Full steam ahead!** Open the device, slide **Speed** up, press **Horn blast** and switch on
   the **Headlight**. 🎉

> [!TIP]
> When you rename the device, let Home Assistant rename the entity IDs too. A train named
> *Thomas* gets `number.thomas_speed`, `button.thomas_stop` and so on, exactly like the
> examples below.

Stuck? Jump to [Help!](#-help) below.

## 🎮 Your train's controls

| Control | Kind | What it does |
|---|---|---|
| **Speed** | slider, 0–31 | The throttle. 0 stops the train. |
| **Direction** | Forward / Reverse | Which way to roll. |
| **Stop** | button | Brings the train to a stop. |
| **Headlight** | light | On and off. |
| **Horn**, **Bell** | switches | Keep the horn or bell going until you switch it off. |
| **Horn blast** | button | A quick toot, 1 second by default. |
| **Random announcement** | button | The locomotive says one of its phrases. |
| **Announcement 1** … **6** | buttons, hidden | One specific phrase each. Turn on the ones your engine knows. |
| **Master volume** | slider, 0–7 | Overall sound level. |
| **Horn**, **Bell**, **Speech**, **Engine volume** | sliders, 0–15 | The level of each sound. |
| **Horn**, **Bell**, **Speech**, **Engine pitch** | Lowest … Highest, hidden | A deeper whistle or a higher bell. |
| **Connect** | button | Grabs the train now, so the next command responds instantly. |
| **Disconnect** | button | Hands the train back to the remote or the Lionel app. |
| **Connected** | sensor | Whether Home Assistant holds the train right now. |
| **Signal strength**, **Bluetooth adapter** | sensors, hidden | How well, and through which radio, Home Assistant hears the train. Handy for finding a good spot for a proxy. |
| **Last status frame** | sensor, hidden | The raw status message the train last sent, for protocol detectives. |
| **Smoke (experimental)** | switch, hidden | LionChief Plus 2.0 and Legacy engines only. Not yet confirmed on a real engine. |

Controls marked *hidden* start out disabled to keep the device page tidy. To use one, click
*+N entities not shown* on the device page, pick the control and switch on *Enabled* in its
settings (⚙️). Volumes, pitches and the connection buttons live in the device page's
*Configuration* section; the sensors are under *Diagnostic*.

## 🤝 Sharing the train with the remote

A locomotive listens to one controller at a time. While Home Assistant is connected, the remote
and the Lionel app can't drive it. That's why the integration lets go of the train two minutes
after it stops, and the remote works again.

- Need the remote right now? Press **Disconnect**.
- Never use the remote and want every command to respond instantly? Turn on **Always stay
  connected** in the options.
- Why wait until the train stops? A LionChief engine stops as soon as it loses its controller,
  so Home Assistant never lets go on its own while the train is moving.

## 🎅 Automations to steal

The examples assume the train's transformer is plugged into a smart plug
(`switch.train_transformer`) and the locomotive is named *Thomas*. Copy one into a new
automation (*Settings → Automations & scenes → Create automation → ⋮ → Edit in YAML*) and
change the entity IDs to match your house.

<details>
<summary><b>🎄 The train runs with the tree</b>: tree lights on, power up, toot, roll</summary>

```yaml
alias: Train runs with the tree
triggers:
  - trigger: state
    entity_id: switch.christmas_tree_lights
    to: "on"
actions:
  - action: switch.turn_on
    target:
      entity_id: switch.train_transformer
  # Give the locomotive up to two minutes to power up and show up.
  - wait_template: "{{ not is_state('number.thomas_speed', 'unavailable') }}"
    timeout: "00:02:00"
    continue_on_timeout: false
  - action: light.turn_on
    target:
      entity_id: light.thomas_headlight
  - action: lionchief.horn
    target:
      entity_id: number.thomas_speed
    data:
      duration: 1.5
  - action: number.set_value
    target:
      entity_id: number.thomas_speed
    data:
      value: 8
```

</details>

<details>
<summary><b>🌙 Goodnight, train</b>: tree lights off, stop, say goodnight, power down</summary>

```yaml
alias: Train says goodnight
triggers:
  - trigger: state
    entity_id: switch.christmas_tree_lights
    to: "off"
actions:
  - action: button.press
    target:
      entity_id: button.thomas_stop
  - action: lionchief.announce
    target:
      entity_id: number.thomas_speed
    # Power down even if the train is already out of reach.
    continue_on_error: true
  - delay: "00:00:10"
  - action: switch.turn_off
    target:
      entity_id: switch.train_transformer
```

</details>

<details>
<summary><b>🔔 Toot for visitors</b>: the doorbell blows the whistle</summary>

```yaml
alias: Toot for visitors
triggers:
  - trigger: state
    entity_id: binary_sensor.doorbell
    to: "on"
conditions:
  # Only when the train is powered and in range.
  - condition: template
    value_template: "{{ not is_state('number.thomas_speed', 'unavailable') }}"
actions:
  - action: lionchief.horn
    target:
      entity_id: number.thomas_speed
    data:
      duration: 2
```

</details>

<details>
<summary><b>🚉 Station stop</b>: every ten minutes, stop, announce, then carry on</summary>

```yaml
alias: Station stop
triggers:
  - trigger: time_pattern
    minutes: "/10"
conditions:
  # Only while the train is running.
  - condition: numeric_state
    entity_id: number.thomas_speed
    above: 0
actions:
  - variables:
      cruising_speed: "{{ states('number.thomas_speed') | int }}"
  - action: button.press
    target:
      entity_id: button.thomas_stop
  - action: lionchief.announce
    target:
      entity_id: number.thomas_speed
  - delay: "00:00:20"
  - action: lionchief.horn
    target:
      entity_id: number.thomas_speed
  - action: number.set_value
    target:
      entity_id: number.thomas_speed
    data:
      value: "{{ cruising_speed }}"
```

</details>

More ideas: a motion sensor that starts the train when the kids walk in, a bedtime scene that
dims the room and slows the train down, or an "all aboard" voice command. Built something fun?
Share it in an issue or a pull request; the best ones get added here. 🎁

## 🔧 Options

Open the device page and click **Configure**. Changes apply right away, even while the train
is running.

| Option | Default | What it does |
|---|---|---|
| Release the connection after | 120 s | How long the train may sit still before Home Assistant hands it back to the remote. 0 keeps it until you press **Disconnect**. Never happens while the train is moving. |
| Always stay connected | off | Keep the connection open for instant response. The remote can't drive the train meanwhile. |
| Horn blast duration | 1 s | How long the **Horn blast** button toots. |
| Locomotive type | Automatic | LionChief, LionChief Plus 2.0 or Legacy, to switch on the matching features. Automatic goes by what the locomotive reports. |
| Number of announcement buttons | 6 | How many numbered **Announcement** buttons to create. |
| Resume speed after an unexpected disconnect | off | If the connection drops while the train runs, it stops. With this on, it gets its speed back once Home Assistant reconnects. |

<details>
<summary><b>Advanced Bluetooth settings</b>: for locomotives that don't respond as expected</summary>

These sit in a collapsed section of the options. Keep the defaults unless a compatibility report
suggests otherwise.

| Option | Default | What it does |
|---|---|---|
| Read the locomotive's state after connecting | on | Ask for lights, bell, volumes and pitches after every connection, so Home Assistant shows what the locomotive is really doing. |
| Tell the locomotive before disconnecting | on | Send the goodbye command the Lionel app sends before letting go. |
| Command write mode | Automatic | Whether to wait for the locomotive to confirm each command. |
| Command checksum | Standard | How the last byte of each command is calculated ([protocol notes](docs/protocol.md#frames)). Only change it if the locomotive ignores every command. |

</details>

Changing *Locomotive type* or *Number of announcement buttons* adds or removes controls, so the
integration reloads. A reload drops the Bluetooth connection, and a train that loses its
connection stops, so the reload waits until the train is standing still. While it runs, commands
are refused for a moment with a message saying so.

## 🆘 Help!

**🙈 The train shows as unavailable.** Home Assistant can't hear it: the track power is off, it's
out of range, or the remote or the Lionel app is connected to it. Switch the remote off and the
train comes back within a minute or so. If *Settings → Repairs* says the train *cannot be
controlled*, only a listen-only radio hears it; add a USB adapter or an ESPHome Bluetooth proxy
near the track.

**🔍 My train wasn't discovered.** Start the setup yourself (*Settings → Devices & services → Add
integration → Lionel LionChief*). Not in the list? Choose *My locomotive is not in this list* to
search again, pick it from every Bluetooth device in range (LionChief names usually start with
`LC-`), or type its Bluetooth address. A train added by address can even be switched off at the
time. The Bluetooth integration's advertisement monitor shows everything Home Assistant hears.

**🎮 My remote stopped working.** Home Assistant is holding the train. Press **Disconnect**, wait
two minutes after the train stops, or turn off *Always stay connected*.

**🛑 The train stopped by itself.** A LionChief engine stops when it loses its controller. Look for
"Unexpectedly disconnected" in the Home Assistant log; the usual causes are distance and
interference. Move the adapter or proxy closer to the track (see the
[hardware guide](docs/hardware.md#placement-and-interference)). If you want the train to carry on
after a hiccup, turn on *Resume speed after an unexpected disconnect*.

**🤐 Announcement 3 does nothing.** Which phrases there are, and how many, depends on the model.
Keep the buttons that work, and tell us in a compatibility report.

**📡 Can I use my ESP32 as the radio?** Yes! Flash it as an ESPHome Bluetooth proxy. Home
Assistant uses whichever radio hears the train best and switches over by itself.

**Still stuck?** Open a
[bug report](https://github.com/Michael-Civitillo/lionel-ha/issues/new?template=bug_report.yml)
and attach the diagnostics download from the device page (⋮ → *Download diagnostics*). The
[hardware guide](docs/hardware.md#troubleshooting) has more fixes.

## 🧪 For tinkerers

### Actions

Use them in automations and scripts. Point them at any control of the locomotive, or at the
device.

```yaml
# Sound the horn for two seconds
- action: lionchief.horn
  target:
    entity_id: number.thomas_speed
  data:
    duration: 2

# Play announcement 3 (0 picks one at random)
- action: lionchief.announce
  target:
    entity_id: number.thomas_speed
  data:
    index: 3

# Send a raw command; the header and checksum are added for you (this one tries smoke on)
- action: lionchief.send_command
  target:
    entity_id: number.thomas_speed
  data:
    command: "52"
    data: "01"
```

### Peeking under the hood

- Every status message the locomotive sends fires a `lionchief_frame` event, so you can watch
  them live in *Developer tools → Events*.
- The diagnostics download contains the last 20 status messages and every adapter and proxy that
  hears the locomotive, so undocumented behaviour can be captured and shared.
- The locomotive's model, firmware, hardware revision and serial number show up on its device
  page.

### Command line tool

Test a locomotive from a laptop without Home Assistant (Linux, macOS and Windows):

```bash
pip install bleak bleak-retry-connector
python scripts/lionchief_cli.py scan
python scripts/lionchief_cli.py drive  LC-0-1-0429-754D    # interactive throttle
python scripts/lionchief_cli.py status LC-0-1-0429-754D    # what the locomotive reports
python scripts/lionchief_cli.py info   LC-0-1-0429-754D    # GATT table + identity
python scripts/lionchief_cli.py --dump frames.log monitor LC-0-1-0429-754D
```

`--checksum` and `--write-mode` (placed before the command) are the same switches as the
advanced Bluetooth settings, so you can find the right setting for a stubborn locomotive on the
bench.

### Documentation

- [Hardware guide](docs/hardware.md): radios, recommended USB adapters, VM passthrough (Mac mini,
  Proxmox), ESPHome proxies and troubleshooting.
- [Compatibility](docs/compatibility.md): locomotives tested by the community.
- [Protocol](docs/protocol.md): the LionChief Bluetooth protocol as currently understood, and how
  to capture commands from newer engines.
- [Architecture](docs/architecture.md): how the code is organised, the rules it follows and step
  by step recipes for adding commands, controls, locomotive families, options and actions.
- [AGENTS.md](AGENTS.md): the short rulebook for contributors and coding assistants.

## 🙌 Join the crew

Every kind of help is welcome: test reports, protocol captures, bug reports, documentation,
translations, automations and code. The easiest place to start is a
[compatibility report](https://github.com/Michael-Civitillo/lionel-ha/issues/new?template=compatibility_report.yml)
telling us which features work on your engine. LionChief Plus 2.0, the newer "Bluetooth 5.0" sets
and Legacy engines all speak dialects of the same protocol that nobody has fully mapped yet, so
every report helps.

Want to write code? [CONTRIBUTING.md](CONTRIBUTING.md) explains the development setup and how to
add support for a locomotive family:

```bash
scripts/setup      # virtualenv with Home Assistant and the test tooling
scripts/lint       # ruff, mypy, pytest
scripts/develop    # local Home Assistant instance with the integration loaded
```

The protocol code lives in `custom_components/lionchief/lionchief_ble/` and has no Home
Assistant dependencies, so other projects can reuse it.

## 🙏 Credits

The protocol knowledge comes from the open source community:
[Property404/lionchief-controller](https://github.com/Property404/lionchief-controller) (MIT),
[pedasmith/BluetoothDeviceController](https://github.com/pedasmith/BluetoothDeviceController),
[thetestgame/pyLionChief](https://github.com/thetestgame/pyLionChief) (MIT),
[jasper-186/lionchief](https://github.com/jasper-186/lionchief) (Apache-2.0) and
[iamjoshk/lionel_controller](https://github.com/iamjoshk/lionel_controller).
This project is an independent, clean-room implementation and is not affiliated with Lionel LLC.
LionChief is a trademark of Lionel LLC.
