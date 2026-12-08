# Hardware guide: giving Home Assistant a Bluetooth radio for the layout

The integration talks to locomotives through Home Assistant's Bluetooth integration, which
accepts two kinds of radios. You can use either, or both at once: Home Assistant picks the
adapter that hears the locomotive best and fails over automatically.

| | USB adapter on the Home Assistant host | ESPHome Bluetooth proxy |
|---|---|---|
| Latency | lowest | a little higher (Wi-Fi hop) |
| Simultaneous connections | 5–7 per adapter | 3 per proxy by default |
| Placement | where the Home Assistant machine is | anywhere with Wi-Fi and power |
| Virtual machines | needs USB passthrough | no passthrough needed |
| Extra hardware | one dongle | one ESP32 board (M5Stack ATOM Lite, etc.) |

Bluetooth LE range to a moving locomotive is roughly 5–10 m indoors. Put the radio in the same
room as the layout.

## Option A: USB Bluetooth adapter

### Which adapter

Home Assistant's [Bluetooth integration documentation](https://www.home-assistant.io/integrations/bluetooth/)
maintains the authoritative list. In short:

- **Best:** adapters based on the **CSR8510A10** chip, for example Feasycom FSC-BP119, Sena
  UD100-G03, Panda PBU40, UGREEN CM109, TRENDnet TBW-106UB, Avantree BTDG-40S, Sabrent BT-UB40.
  They connect in about a second and hold five connections.
- **Works, slower:** Realtek **RTL8761BU** adapters (ASUS USB-BT500, Plugable USB-BT5, UGREEN
  CM390). Connections can take up to 30 s and the adapter has no reset pin.
- **Avoid:** TP-Link UB400/UB500, unbranded "CSR 4.0" clones (USB ID `0a12:0001`), and
  Broadcom BCM20702 sticks on Home Assistant OS (they need firmware files HA OS cannot load).

### Placement and interference

- Use a **USB 2.0 port**, or a powered USB 2.0 hub if the machine only has USB 3 ports. USB 3
  ports and cables radiate in the 2.4 GHz band and will cripple reception.
- Use a shielded USB extension cable to move the dongle away from the computer, Wi-Fi access
  points and metal.

### Home Assistant in a virtual machine (for example on a Mac mini)

The Mac's built-in Bluetooth cannot be handed to a VM (macOS owns it, and on Apple Silicon it is
not even a USB device), so use a dedicated USB dongle and pass it through to the VM:

- **Parallels:** VM configuration → Hardware → USB & Bluetooth → tick *Share Bluetooth devices
  with Linux*, or add the dongle as a USB device that connects to the VM automatically.
- **VMware Fusion:** Virtual Machine → USB & Bluetooth → connect the dongle to the VM and choose
  *Connect automatically when plugged in*.
- **UTM:** enable USB sharing and select the dongle for the VM.
- **VirtualBox:** not recommended; Bluetooth is known to be broken on Home Assistant OS 8 and
  newer inside VirtualBox.
- **Proxmox / ESXi:** pass the USB device (by vendor/product ID) to the VM.

The dongle must be dedicated to the VM; if the host grabs it as its own Bluetooth adapter it is
not available to Home Assistant. Expect to replug it or restart the VM once or twice before Home
Assistant OS sees it. Home Assistant's own documentation notes that USB passthrough "may cause
additional problems" in virtualised installs; if it misbehaves, use a proxy (Option B).

### Verify

Settings → System → Hardware → *All hardware* should list the adapter, and
Settings → Devices & services shows the **Bluetooth** integration configured for it. Power the
locomotive with its remote switched off: *Discovered: Lionel LionChief* appears within a minute.

## Option B: ESPHome Bluetooth proxy (for example M5Stack ATOM Lite)

1. Plug the board into a computer with USB and open <https://esphome.io/projects/> in Chrome or
   Edge. Choose **Bluetooth Proxy** and your board (the ATOM Lite is on the list).
2. Click **Install**, pick the serial port, wait for the flash, then enter your Wi-Fi details
   when asked.
3. Home Assistant discovers the new ESPHome device; click **Add**. It appears as a remote
   adapter in the Bluetooth integration. Updates arrive over the air through its firmware update
   entity.
4. Place it near the track, at least 3 m from your Wi-Fi router. It supports three active
   connections (that is three locomotives connected at the same time) by default.

## Radios that can only listen

Driving a locomotive needs an active Bluetooth connection. Some radios that Home Assistant
accepts as Bluetooth scanners only relay advertisements and can never connect:

- Shelly devices acting as Bluetooth proxies;
- SMLIGHT coordinators with Bluetooth, for example the SLZB-MRW10, with their stock firmware.

They still help Home Assistant notice that a locomotive is there, but you need at least one
adapter from Option A or an ESPHome proxy from Option B in range of the track. The integration
says so instead of failing silently:

- setup aborts with *no Bluetooth adapter that can connect* when Home Assistant has none at all;
- the setup list explains it when a locomotive is only heard by a listen-only radio;
- for a configured locomotive, *Settings → Repairs* shows *… cannot be controlled* after about
  a minute in which only listen-only radios heard it. It disappears by itself once a radio that
  can connect hears the locomotive.

## Finding the best place for a proxy

Enable the diagnostic sensors **Signal strength** and **Bluetooth adapter** on the locomotive's
device page. They show how strongly, and through which adapter or proxy, Home Assistant hears
the locomotive (values closer to 0 dBm are better; below about −85 dBm connections become
unreliable). The diagnostics download lists every adapter and proxy that hears it, with signal
strength and whether it can connect.

## Troubleshooting

- **No discovery:** the locomotive only advertises while it is *available*, meaning powered and
  not connected to a remote or the app. Switch the remote off. If it still does not appear, add
  it with *Add integration → Lionel LionChief → My locomotive is not in this list* and pick it
  from every device in range or type its address.
- **"Every Bluetooth adapter in range is busy":** each adapter holds a handful of connections
  (see the table above), shared with every other Bluetooth integration. Free one or add an
  ESPHome proxy near the track.
- **Unexpected disconnects while running:** range or interference. The train stops itself when it
  loses its controller; move the radio closer, use USB 2.0, or add a proxy next to the track.
- **"Unavailable" while the remote is in use:** expected. A connected locomotive does not
  advertise, so Home Assistant cannot see it until the remote releases it.
- **Slow first command:** the integration connects on demand. Turn on *Always stay connected*
  in the options if you prefer instant response and do not use the remote.
