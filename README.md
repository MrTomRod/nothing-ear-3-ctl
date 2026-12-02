# Nothing Ear (3) Controller for GNOME (45–51)

<img src="media/screenshot.png" alt="Nothing Ear (3) Controller in GNOME Quick Settings" align="right" width="260" />

A native GNOME Shell Quick Settings extension and Python CLI for controlling **Nothing Ear (3)** (model `B173`) over Bluetooth RFCOMM.

## Features

- **Auto-detection via BlueZ** — no need to hardcode MAC addresses (manual override available in Preferences), including after BLE-first re-pairing
- **Non-blocking async UI** — never freezes GNOME Shell when refreshing or toggling settings
- **Per-bud & Case battery readout** (`L`, `R`, `Case` + charging indicator ⚡) via Nothing RFCOMM `0xC007` (with UPower fallback)
- **Active Noise Cancellation** — High, Mid, Low, Adaptive, Transparency, Off (plus one-click Quick Settings toggle)
- **Equalizer presets** — Balanced, Voice, More Treble, More Bass, Custom, Advanced
- **Sound & Bass** — Spatial Audio (Off / Fixed), Ultra Bass (Off / Levels 1–5), Personal Sound
- **Ear (3) Features** — In-Ear Detection, Low Latency Mode, Auto-Transparency (Calls), Super Mic, Mic Mode (Natural / Voice Focus), Walkie-Talkie Mode
- **Live BlueZ connection watcher** — refreshes automatically when your earbuds connect or disconnect
- **GNOME 45 through 51 support** (`shell-version: ["45", "46", "47", "48", "49", "50", "51"]`)

<br clear="right" />

## Installation

```bash
git clone https://github.com/MrTomRod/nothing-ear-3-ctl.git
cd nothing-ear-3-ctl
./install.sh
```

Then enable the extension:

```bash
gnome-extensions enable nothing-ear-3-ctl@local
```

> **Note (Wayland):** On GNOME Wayland, newly added extensions are discovered after logging out and back in once. After that, toggling/enabling works immediately via `gnome-extensions` or the Extensions app.

> **Tip:** Bluetooth RFCOMM only allows one control client at a time. Close browser tabs connected to `earweb.bttl.xyz` (Web Serial) so the GNOME extension can talk to the earbuds without getting a "Channel busy" status.

## CLI Usage

`nothing-ear-3-ctl@local/controller.py` also works as a standalone CLI:

```bash
# Show full status (battery, firmware, ANC, EQ, Ear 3 features)
./nothing-ear-3-ctl@local/controller.py --status

# Machine-readable JSON output
./nothing-ear-3-ctl@local/controller.py --status --json

# Switch ANC mode
./nothing-ear-3-ctl@local/controller.py --anc adaptive
./nothing-ear-3-ctl@local/controller.py --anc transparency
./nothing-ear-3-ctl@local/controller.py --anc off

# Change EQ, Spatial Audio, Bass, or Ear (3) features
./nothing-ear-3-ctl@local/controller.py --eq balanced
./nothing-ear-3-ctl@local/controller.py --spatial fixed
./nothing-ear-3-ctl@local/controller.py --bass 3
./nothing-ear-3-ctl@local/controller.py --super-mic on --mic-mode voice-focus
./nothing-ear-3-ctl@local/controller.py --low-latency on
./nothing-ear-3-ctl@local/controller.py --in-ear on
```

## Credits

- **Made by Gemini Neon** with minimal supervision.
- Inspired by [`nothing-ear-controller`](https://github.com/LuanAdemi/nothing-ear-controller) by Luan Ademi.
- Protocol facts for Nothing Ear (3) (`B173`) informed by [`nothingctl`](https://github.com/FormalSnake/nothingctl) and [`ear-web`](https://github.com/radiance-project/ear-web).

## License

MIT — see [LICENSE](LICENSE).
