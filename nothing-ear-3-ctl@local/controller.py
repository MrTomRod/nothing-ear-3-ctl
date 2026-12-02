#!/usr/bin/env python3
"""
Nothing Ear (3) (model B173) Bluetooth RFCOMM controller and CLI.

Communicates over the Nothing control RFCOMM service
(UUID aeac4a03-dff5-498f-843a-34487cf133eb) using the standard
0x55 0x60 0x01 framed protocol with CRC-16/MODBUS.
"""

from __future__ import annotations

import argparse
import errno
import json
import os
import select
import socket
import subprocess
import sys
import time
from dataclasses import dataclass, field
from typing import Any

CONTROL_UUID = "aeac4a03-dff5-498f-843a-34487cf133eb"
FAST_PAIR_UUID = "df21fe2c-2515-4fdb-8886-f12c4d67927c"
AUDIODO_UUID = "0000fdb3-eab4-772b-b8f3-96ac4ce2b080"
DEFAULT_RFCOMM_CHANNEL = 15

FRAME_START = 0x55
HEADER_LEN = 8

# Read command IDs (little-endian on wire)
CMD_BATTERY_READ = 0xC007
CMD_IN_EAR_READ = 0xC00E
CMD_ANC_READ = 0xC01E
CMD_EQ_READ = 0xC01F
CMD_LATENCY_READ = 0xC041
CMD_FIRMWARE_READ = 0xC042
CMD_ADVANCED_EQ_VALUE_READ = 0xC04D
CMD_BASS_READ = 0xC04E
CMD_SPATIAL_READ = 0xC04F
CMD_PERSONAL_SOUND_READ = 0xC05A
CMD_SUPER_MIC_READ = 0xC05E
CMD_CALL_TRANSPARENCY_READ = 0xC05F
CMD_WALKIE_TALKIE_READ = 0xC060
CMD_MIC_MODE_READ = 0xC064

# Write command IDs (safe settings only)
CMD_IN_EAR_SET = 0xF004
CMD_ANC_SET = 0xF00F
CMD_EQ_SET = 0xF010
CMD_LATENCY_SET = 0xF040
CMD_ADVANCED_EQ_SET = 0xF04F
CMD_BASS_SET = 0xF051
CMD_SPATIAL_SET = 0xF052
CMD_PERSONAL_SOUND_SET = 0xF05C
CMD_SUPER_MIC_SET = 0xF05F
CMD_CALL_TRANSPARENCY_SET = 0xF060
CMD_WALKIE_TALKIE_SET = 0xF061
CMD_MIC_MODE_SET = 0xF065

# Reply / push command IDs
REPLY_BATTERY = 0x4007
PUSH_BATTERY = 0xE001
REPLY_IN_EAR = 0x400E
REPLY_ANC = 0x401E
PUSH_ANC = 0xE003
PUSH_ANC_ALT = 0x6003
REPLY_EQ = 0x401F
REPLY_LATENCY = 0x4041
REPLY_FIRMWARE = 0x4042
REPLY_BASS = 0x404E
REPLY_SPATIAL = 0x404F
REPLY_PERSONAL_SOUND = 0x405A
PUSH_PERSONAL_SOUND = 0xE019
PUSH_PERSONAL_SOUND_ALT = 0x6019
REPLY_SUPER_MIC = 0x405E
REPLY_CALL_TRANSPARENCY = 0x405F
REPLY_WALKIE_TALKIE = 0x4060
REPLY_MIC_MODE = 0x4064

ANC_MODES = {
    "high": 0x01,
    "mid": 0x02,
    "low": 0x03,
    "adaptive": 0x04,
    "off": 0x05,
    "transparency": 0x07,
}
ANC_CODE_TO_NAME = {v: k for k, v in ANC_MODES.items()}

EQ_PRESETS = {
    "balanced": 0x00,
    "voice": 0x01,
    "treble": 0x02,
    "bass": 0x03,
    "custom": 0x05,
    "advanced": 0x06,
}
EQ_CODE_TO_NAME = {v: k for k, v in EQ_PRESETS.items()}

SPATIAL_MODES = {
    "off": bytes([0x00, 0x00]),
    "fixed": bytes([0x01, 0x00]),
}

MIC_MODES = {
    "natural": 0x00,
    "voice-focus": 0x01,
}
MIC_CODE_TO_NAME = {v: k for k, v in MIC_MODES.items()}

BATTERY_IDS = {
    0x02: "left",
    0x03: "right",
    0x04: "case",
    0x06: "single",
}


def crc16_modbus(data: bytes) -> int:
    crc = 0xFFFF
    for b in data:
        crc ^= b
        for _ in range(8):
            crc = ((crc >> 1) ^ 0xA001) if (crc & 1) else (crc >> 1)
    return crc


def encode_frame(cmd_id: int, op_id: int, payload: bytes = b"") -> bytes:
    header = bytes([
        FRAME_START,
        0x60,
        0x01,
        cmd_id & 0xFF,
        (cmd_id >> 8) & 0xFF,
        len(payload),
        0x00,
        op_id & 0xFF,
    ])
    body = header + payload
    crc = crc16_modbus(body)
    return body + bytes([crc & 0xFF, (crc >> 8) & 0xFF])


class FrameParser:
    """Streaming frame parser matching Nothing's RFCOMM framing."""

    def __init__(self) -> None:
        self._buf = bytearray()
        self._expect_crc = bytearray()

    def push(self, chunk: bytes) -> list[tuple[int, bytes]]:
        self._buf.extend(chunk)
        frames: list[tuple[int, bytes]] = []
        while True:
            self._strip_crc()
            if not self._buf:
                break
            idx = self._buf.find(FRAME_START)
            if idx < 0:
                self._buf.clear()
                break
            if idx > 0:
                del self._buf[:idx]
            if len(self._buf) < HEADER_LEN:
                break
            plen = self._buf[5]
            body_len = HEADER_LEN + plen
            if len(self._buf) < body_len:
                if len(self._buf) > 4096:
                    del self._buf[:1]
                    continue
                break
            raw = bytes(self._buf[:body_len])
            del self._buf[:body_len]
            crc = crc16_modbus(raw)
            self._expect_crc = bytearray([crc & 0xFF, (crc >> 8) & 0xFF])
            cmd_id = raw[3] | (raw[4] << 8)
            frames.append((cmd_id, raw))
        return frames

    def _strip_crc(self) -> None:
        if not self._expect_crc or not self._buf:
            return
        n = min(len(self._expect_crc), len(self._buf))
        if self._buf[:n] == self._expect_crc[:n]:
            del self._buf[:n]
            del self._expect_crc[:n]
        else:
            self._expect_crc.clear()


@dataclass
class DeviceInfo:
    address: str
    name: str
    path: str
    connected: bool
    paired: bool


@dataclass
class Ear3State:
    connected: bool = False
    address: str | None = None
    name: str | None = None
    firmware: str | None = None
    battery: dict[str, dict[str, Any]] = field(default_factory=dict)
    anc: str | None = None
    eq: str | None = None
    spatial: str | None = None
    bass_enabled: bool | None = None
    bass_level: int | None = None
    in_ear: bool | None = None
    low_latency: bool | None = None
    personal_sound: bool | None = None
    super_mic: bool | None = None
    mic_mode: str | None = None
    call_transparency: bool | None = None
    walkie_talkie: bool | None = None
    error: str | None = None

    def apply_frame(self, cmd_id: int, raw: bytes) -> None:
        payload = raw[HEADER_LEN:]
        if cmd_id in (REPLY_BATTERY, PUSH_BATTERY) and len(payload) >= 1:
            count = payload[0]
            for i in range(count):
                off = 1 + 2 * i
                if off + 1 >= len(payload):
                    break
                bid = BATTERY_IDS.get(payload[off])
                if not bid:
                    continue
                val = payload[off + 1]
                level = val & 0x7F
                charging = bool(val & 0x80)
                if level <= 100:
                    self.battery[bid] = {"level": level, "charging": charging}
        elif cmd_id == REPLY_FIRMWARE and payload:
            fw = payload.decode("utf-8", errors="ignore").strip("\x00").strip()
            if fw:
                self.firmware = fw
        elif cmd_id in (REPLY_ANC, PUSH_ANC, PUSH_ANC_ALT) and len(raw) >= 10:
            name = ANC_CODE_TO_NAME.get(raw[9])
            if name:
                self.anc = name
        elif cmd_id == REPLY_EQ and len(raw) >= 9:
            name = EQ_CODE_TO_NAME.get(raw[8])
            if name:
                self.eq = name
        elif cmd_id == REPLY_SPATIAL and len(raw) >= 10:
            self.spatial = "fixed" if raw[8] == 0x01 else "off"
        elif cmd_id == REPLY_BASS and len(raw) >= 10:
            self.bass_enabled = raw[8] == 0x01
            self.bass_level = max(1, min(5, raw[9] // 2)) if raw[9] > 0 else 1
        elif cmd_id == REPLY_IN_EAR and len(raw) >= 11:
            self.in_ear = raw[10] == 0x01
        elif cmd_id == REPLY_LATENCY and len(raw) >= 9:
            if raw[8] == 0x01:
                self.low_latency = True
            elif raw[8] == 0x02:
                self.low_latency = False
        elif cmd_id in (REPLY_PERSONAL_SOUND, PUSH_PERSONAL_SOUND, PUSH_PERSONAL_SOUND_ALT) and len(raw) >= 9:
            self.personal_sound = raw[8] == 0x01
        elif cmd_id == REPLY_SUPER_MIC and len(raw) >= 9:
            self.super_mic = raw[8] == 0x01
        elif cmd_id == REPLY_MIC_MODE and len(raw) >= 9:
            name = MIC_CODE_TO_NAME.get(raw[8])
            if name:
                self.mic_mode = name
        elif cmd_id == REPLY_CALL_TRANSPARENCY and len(raw) >= 9:
            self.call_transparency = raw[8] == 0x01
        elif cmd_id == REPLY_WALKIE_TALKIE and len(raw) >= 9:
            self.walkie_talkie = raw[8] == 0x01

    def to_dict(self) -> dict[str, Any]:
        return {
            "connected": self.connected,
            "address": self.address,
            "name": self.name,
            "firmware": self.firmware,
            "battery": self.battery,
            "anc": self.anc,
            "eq": self.eq,
            "spatial": self.spatial,
            "bass": {
                "enabled": self.bass_enabled,
                "level": self.bass_level,
            }
            if self.bass_enabled is not None
            else None,
            "inEar": self.in_ear,
            "lowLatency": self.low_latency,
            "personalSound": self.personal_sound,
            "superMic": self.super_mic,
            "micMode": self.mic_mode,
            "callTransparency": self.call_transparency,
            "walkieTalkie": self.walkie_talkie,
            "error": self.error,
        }


def discover_bluez_devices() -> list[DeviceInfo]:
    """Find paired BlueZ devices for Nothing Ear (3) / Nothing audio devices.

    Matches devices advertising Nothing's RFCOMM control UUID, and also falls back
    to Nothing/CMF name + Fast Pair / Audiodo UUIDs because BlueZ can omit the
    BR/EDR control UUID from its cache after a BLE-first re-pair.
    """
    candidates: list[tuple[bool, DeviceInfo]] = []
    try:
        from gi.repository import Gio, GLib  # type: ignore

        bus = Gio.bus_get_sync(Gio.BusType.SYSTEM, None)
        res = bus.call_sync(
            "org.bluez",
            "/",
            "org.freedesktop.DBus.ObjectManager",
            "GetManagedObjects",
            None,
            GLib.VariantType("(a{oa{sa{sv}}})"),
            Gio.DBusCallFlags.NONE,
            3000,
            None,
        )
        objects = res.unpack()[0]
        for path, ifaces in objects.items():
            dev = ifaces.get("org.bluez.Device1")
            if not dev:
                continue
            if not dev.get("Paired", False):
                continue
            uuids = {u.lower() for u in dev.get("UUIDs", [])}
            name = str(dev.get("Alias") or dev.get("Name") or "Nothing Ear (3)")
            name_lower = name.lower()
            has_control = CONTROL_UUID in uuids
            is_nothing_name = (
                "nothing ear" in name_lower
                or "nothing headphone" in name_lower
                or (
                    ("nothing" in name_lower or "cmf" in name_lower)
                    and (FAST_PAIR_UUID in uuids or AUDIODO_UUID in uuids)
                )
            )
            if not (has_control or is_nothing_name):
                continue
            candidates.append(
                (
                    has_control,
                    DeviceInfo(
                        address=str(dev.get("Address", "")).upper(),
                        name=name,
                        path=str(path),
                        connected=bool(dev.get("Connected", False)),
                        paired=True,
                    ),
                )
            )
    except Exception:
        pass

    # Prefer connected Nothing Ear (3), then devices with CONTROL_UUID, then paired
    def sort_key(entry: tuple[bool, DeviceInfo]) -> tuple[int, int, int, str]:
        has_control, d = entry
        is_ear3 = 0 if "ear (3)" in d.name.lower() or "ear 3" in d.name.lower() else 1
        return (0 if d.connected else 1, is_ear3, 0 if has_control else 1, d.address)

    candidates.sort(key=sort_key)
    return [d for _, d in candidates]


def resolve_device(address: str | None) -> DeviceInfo | None:
    devices = discover_bluez_devices()
    if address:
        norm = address.strip().upper()
        for d in devices:
            if d.address == norm:
                return d
        mac_path = norm.replace(":", "_")
        return DeviceInfo(
            address=norm,
            name="Nothing Ear (3)",
            path=f"/org/bluez/hci0/dev_{mac_path}",
            connected=True,
            paired=True,
        )
    return devices[0] if devices else None


def _connect_via_bluez_profile(device_path: str, timeout: float = 6.0) -> tuple[socket.socket, Any]:
    """Open RFCOMM socket using BlueZ ProfileManager1 SDP resolution."""
    import dbus  # type: ignore
    import dbus.mainloop.glib  # type: ignore
    import dbus.service  # type: ignore
    from gi.repository import GLib  # type: ignore

    dbus.mainloop.glib.DBusGMainLoop(set_as_default=True)
    bus = dbus.SystemBus()
    loop = GLib.MainLoop()
    result: dict[str, Any] = {"fd": None, "err": None}

    class _ClientProfile(dbus.service.Object):
        @dbus.service.method("org.bluez.Profile1", in_signature="", out_signature="")
        def Release(self) -> None:
            pass

        @dbus.service.method("org.bluez.Profile1", in_signature="oha{sv}", out_signature="")
        def NewConnection(self, path: str, fd: Any, properties: Any) -> None:
            result["fd"] = fd.take()
            loop.quit()

        @dbus.service.method("org.bluez.Profile1", in_signature="o", out_signature="")
        def RequestDisconnection(self, path: str) -> None:
            pass

    profile_path = f"/org/nothing_ear3_ctl/p_{os.getpid()}_{int(time.time() * 1000) % 100000}"
    profile = _ClientProfile(bus, profile_path)
    mgr = dbus.Interface(bus.get_object("org.bluez", "/org/bluez"), "org.bluez.ProfileManager1")
    mgr.RegisterProfile(profile_path, CONTROL_UUID, {"Role": "client", "AutoConnect": False})

    dev = dbus.Interface(bus.get_object("org.bluez", device_path), "org.bluez.Device1")

    def _start() -> bool:
        dev.ConnectProfile(
            CONTROL_UUID,
            reply_handler=lambda: None,
            error_handler=lambda e: (result.__setitem__("err", str(e)), loop.quit()),
        )
        return False

    GLib.idle_add(_start)
    timeout_id = GLib.timeout_add(int(timeout * 1000), lambda: (result.__setitem__("err", "Timed out"), loop.quit(), False)[-1])
    loop.run()
    GLib.source_remove(timeout_id)

    def _cleanup() -> None:
        try:
            mgr.UnregisterProfile(profile_path)
        except Exception:
            pass
        try:
            profile.remove_from_connection()
        except Exception:
            pass

    if result["fd"] is None:
        _cleanup()
        raise OSError(result["err"] or "Failed to connect BlueZ profile")

    raw_fd = result["fd"]
    sock = socket.fromfd(raw_fd, socket.AF_BLUETOOTH, socket.SOCK_STREAM, socket.BTPROTO_RFCOMM)
    os.close(raw_fd)
    return sock, _cleanup


class NothingEar3Client:
    def __init__(self, device: DeviceInfo, channel: int = DEFAULT_RFCOMM_CHANNEL, timeout: float = 3.0) -> None:
        self.device = device
        self.channel = channel
        self.timeout = timeout
        self._sock: socket.socket | None = None
        self._cleanup: Any = None
        self._op = 0
        self._parser = FrameParser()

    def _next_op(self) -> int:
        self._op += 1
        if self._op >= 250:
            self._op = 1
        return self._op

    def connect(self) -> None:
        if self.channel > 0:
            sock = socket.socket(socket.AF_BLUETOOTH, socket.SOCK_STREAM, socket.BTPROTO_RFCOMM)
            sock.settimeout(self.timeout)
            try:
                sock.connect((self.device.address, self.channel))
                self._sock = sock
                return
            except OSError as e:
                sock.close()
                if e.errno == errno.EBUSY:
                    raise OSError(
                        errno.EBUSY,
                        "Control channel busy (close earweb or other Nothing app first)",
                    ) from e
        self._sock, self._cleanup = _connect_via_bluez_profile(self.device.path, timeout=max(self.timeout, 5.0))

    def close(self) -> None:
        if self._sock is not None:
            try:
                self._sock.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None
        if self._cleanup is not None:
            self._cleanup()
            self._cleanup = None

    def __enter__(self) -> "NothingEar3Client":
        self.connect()
        return self

    def __exit__(self, *args: Any) -> None:
        self.close()

    def send(self, cmd_id: int, payload: bytes = b"") -> None:
        assert self._sock is not None
        frame = encode_frame(cmd_id, self._next_op(), payload)
        self._sock.sendall(frame)

    def recv_frames(self, expected_cmds: set[int], timeout: float = 1.0) -> list[tuple[int, bytes]]:
        assert self._sock is not None
        self._sock.setblocking(False)
        received: list[tuple[int, bytes]] = []
        seen: set[int] = set()
        deadline = time.monotonic() + timeout
        idle_deadline = deadline
        while time.monotonic() < min(deadline, idle_deadline):
            remaining = max(0.01, min(deadline, idle_deadline) - time.monotonic())
            r, _, _ = select.select([self._sock], [], [], min(0.08, remaining))
            if r:
                try:
                    chunk = self._sock.recv(4096)
                except OSError:
                    break
                if not chunk:
                    break
                for cmd_id, raw in self._parser.push(chunk):
                    received.append((cmd_id, raw))
                    seen.add(cmd_id)
                if expected_cmds and expected_cmds.issubset(seen):
                    break
                idle_deadline = time.monotonic() + 0.25
        return received

    def read_status(self, state: Ear3State | None = None) -> Ear3State:
        st = state or Ear3State()
        st.connected = True
        st.address = self.device.address
        st.name = self.device.name

        reads = [
            (CMD_BATTERY_READ, REPLY_BATTERY),
            (CMD_ANC_READ, REPLY_ANC),
            (CMD_EQ_READ, REPLY_EQ),
            (CMD_FIRMWARE_READ, REPLY_FIRMWARE),
            (CMD_BASS_READ, REPLY_BASS),
            (CMD_SPATIAL_READ, REPLY_SPATIAL),
            (CMD_IN_EAR_READ, REPLY_IN_EAR),
            (CMD_LATENCY_READ, REPLY_LATENCY),
            (CMD_PERSONAL_SOUND_READ, REPLY_PERSONAL_SOUND),
            (CMD_SUPER_MIC_READ, REPLY_SUPER_MIC),
            (CMD_MIC_MODE_READ, REPLY_MIC_MODE),
            (CMD_CALL_TRANSPARENCY_READ, REPLY_CALL_TRANSPARENCY),
            (CMD_WALKIE_TALKIE_READ, REPLY_WALKIE_TALKIE),
        ]
        expected = {reply for _, reply in reads}
        for cmd, _ in reads:
            self.send(cmd)
            time.sleep(0.015)

        for cmd_id, raw in self.recv_frames(expected, timeout=1.2):
            st.apply_frame(cmd_id, raw)

        if not st.battery:
            upower_pct = get_upower_battery(self.device.address)
            if upower_pct is not None:
                st.battery["single"] = {"level": upower_pct, "charging": False}

        return st

    def set_anc(self, mode: str) -> None:
        code = ANC_MODES[mode.lower()]
        self.send(CMD_ANC_SET, bytes([0x01, code, 0x00]))

    def set_eq(self, preset: str) -> None:
        name = preset.lower()
        code = EQ_PRESETS[name]
        if name == "advanced":
            self.send(CMD_ADVANCED_EQ_SET, bytes([0x01, 0x00]))
            time.sleep(0.03)
            self.send(CMD_ADVANCED_EQ_VALUE_READ, bytes([0xFF]))
        else:
            self.send(CMD_ADVANCED_EQ_SET, bytes([0x00, 0x00]))
            time.sleep(0.03)
            self.send(CMD_EQ_SET, bytes([code, 0x00]))

    def set_spatial(self, mode: str) -> None:
        self.send(CMD_SPATIAL_SET, SPATIAL_MODES[mode.lower()])

    def set_bass(self, value: str, current_level: int | None = None) -> None:
        val = value.lower()
        if val == "off":
            lvl = current_level if current_level is not None else 3
            lvl = max(1, min(5, lvl))
            self.send(CMD_BASS_SET, bytes([0x00, lvl * 2]))
        elif val == "on":
            lvl = current_level if current_level is not None else 3
            lvl = max(1, min(5, lvl))
            self.send(CMD_BASS_SET, bytes([0x01, lvl * 2]))
        else:
            lvl = int(val)
            if not 1 <= lvl <= 5:
                raise ValueError("Bass level must be 1..5, on, or off")
            self.send(CMD_BASS_SET, bytes([0x01, lvl * 2]))

    def set_in_ear(self, enabled: bool) -> None:
        self.send(CMD_IN_EAR_SET, bytes([0x01, 0x01, 0x01 if enabled else 0x00]))

    def set_low_latency(self, enabled: bool) -> None:
        self.send(CMD_LATENCY_SET, bytes([0x01 if enabled else 0x02, 0x00]))

    def set_personal_sound(self, enabled: bool) -> None:
        self.send(CMD_PERSONAL_SOUND_SET, bytes([0x01 if enabled else 0x00]))

    def set_super_mic(self, enabled: bool) -> None:
        self.send(CMD_SUPER_MIC_SET, bytes([0x01 if enabled else 0x00]))

    def set_mic_mode(self, mode: str) -> None:
        self.send(CMD_MIC_MODE_SET, bytes([MIC_MODES[mode.lower()]]))

    def set_call_transparency(self, enabled: bool) -> None:
        self.send(CMD_CALL_TRANSPARENCY_SET, bytes([0x01 if enabled else 0x00]))

    def set_walkie_talkie(self, enabled: bool) -> None:
        self.send(CMD_WALKIE_TALKIE_SET, bytes([0x01 if enabled else 0x00]))


def get_upower_battery(address: str) -> int | None:
    try:
        mac_underscore = address.replace(":", "_")
        path = f"/org/freedesktop/UPower/devices/headset_dev_{mac_underscore}"
        res = subprocess.run(["upower", "-i", path], capture_output=True, text=True, timeout=3)
        if res.returncode == 0:
            for line in res.stdout.splitlines():
                if "percentage:" in line:
                    raw = line.split(":", 1)[1].strip().rstrip("%")
                    return int(float(raw))
    except Exception:
        pass
    return None


def _parse_bool(v: str) -> bool:
    return v.lower() in ("on", "true", "1", "yes")


def _format_human(st: Ear3State) -> str:
    if not st.connected:
        return f"Disconnected ({st.error or 'device not connected'})"
    lines = [f"{st.name or 'Nothing Ear (3)'} ({st.address})"]
    if st.firmware:
        lines.append(f"  Firmware:          {st.firmware}")
    if st.battery:
        parts = []
        for k, label in (("left", "L"), ("right", "R"), ("case", "Case"), ("single", "Battery")):
            if k in st.battery:
                info = st.battery[k]
                chg = "⚡" if info["charging"] else ""
                parts.append(f"{label} {info['level']}%{chg}")
        lines.append(f"  Battery:           {', '.join(parts)}")
    if st.anc:
        lines.append(f"  ANC:               {st.anc}")
    if st.eq:
        lines.append(f"  EQ Preset:         {st.eq}")
    if st.spatial:
        lines.append(f"  Spatial Audio:     {st.spatial}")
    if st.bass_enabled is not None:
        bass_str = f"on (level {st.bass_level})" if st.bass_enabled else f"off (level {st.bass_level})"
        lines.append(f"  Bass Enhance:      {bass_str}")
    if st.in_ear is not None:
        lines.append(f"  In-Ear Detection:  {'on' if st.in_ear else 'off'}")
    if st.low_latency is not None:
        lines.append(f"  Low Latency:       {'on' if st.low_latency else 'off'}")
    if st.personal_sound is not None:
        lines.append(f"  Personal Sound:    {'on' if st.personal_sound else 'off'}")
    if st.super_mic is not None:
        lines.append(f"  Super Mic:         {'on' if st.super_mic else 'off'}")
    if st.mic_mode is not None:
        lines.append(f"  Mic Mode:          {st.mic_mode}")
    if st.call_transparency is not None:
        lines.append(f"  Call Transparency: {'on' if st.call_transparency else 'off'}")
    if st.walkie_talkie is not None:
        lines.append(f"  Walkie-Talkie:     {'on' if st.walkie_talkie else 'off'}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Control Nothing Ear (3) over Bluetooth RFCOMM")
    parser.add_argument("-a", "--address", help="Bluetooth MAC address (auto-detected if omitted)")
    parser.add_argument("-c", "--channel", type=int, default=DEFAULT_RFCOMM_CHANNEL, help="RFCOMM channel (0 for SDP)")
    parser.add_argument("--json", action="store_true", help="Output status as JSON")
    parser.add_argument("--list-devices", action="store_true", help="List paired Nothing audio devices")
    parser.add_argument("--status", action="store_true", help="Read full device status")

    # Compatibility flags with nothing-ear-controller
    parser.add_argument("--get", action="store_true", help="Print current ANC mode")
    parser.add_argument("--battery", action="store_true", help="Print battery level")
    parser.add_argument("--set", "--anc", dest="anc", choices=list(ANC_MODES.keys()), type=str.lower, help="Set ANC mode")

    # Extended Nothing Ear (3) controls
    parser.add_argument("--eq", choices=list(EQ_PRESETS.keys()), type=str.lower, help="Set EQ preset")
    parser.add_argument("--spatial", choices=list(SPATIAL_MODES.keys()), type=str.lower, help="Set Spatial Audio")
    parser.add_argument("--bass", choices=["off", "on", "1", "2", "3", "4", "5"], type=str.lower, help="Set Bass Enhance")
    parser.add_argument("--in-ear", choices=["on", "off"], type=str.lower, help="Toggle In-Ear Detection")
    parser.add_argument("--low-latency", choices=["on", "off"], type=str.lower, help="Toggle Low Latency Mode")
    parser.add_argument("--personal-sound", choices=["on", "off"], type=str.lower, help="Toggle Personal Sound (Audiodo)")
    parser.add_argument("--super-mic", choices=["on", "off"], type=str.lower, help="Toggle Super Mic")
    parser.add_argument("--mic-mode", choices=list(MIC_MODES.keys()), type=str.lower, help="Set Super Mic mode")
    parser.add_argument("--call-transparency", choices=["on", "off"], type=str.lower, help="Toggle Auto-Transparency on calls")
    parser.add_argument("--walkie-talkie", choices=["on", "off"], type=str.lower, help="Toggle Walkie-Talkie mode")

    args = parser.parse_args(argv)

    if args.list_devices:
        devs = discover_bluez_devices()
        if args.json:
            print(json.dumps([d.__dict__ for d in devs]))
        else:
            if not devs:
                print("No paired Nothing audio devices found.")
            for d in devs:
                status = "connected" if d.connected else "paired"
                print(f"{d.address}  {d.name}  [{status}]")
        return 0

    device = resolve_device(args.address)
    if device is None:
        st = Ear3State(connected=False, error="No paired Nothing Ear (3) found")
        if args.json:
            print(json.dumps(st.to_dict()))
        elif args.get or args.battery:
            print("UNKNOWN")
        else:
            print(st.error, file=sys.stderr)
        return 1

    if not device.connected:
        st = Ear3State(connected=False, address=device.address, name=device.name, error="Device not connected")
        if args.json:
            print(json.dumps(st.to_dict()))
        elif args.get or args.battery:
            print("UNKNOWN")
        else:
            print(_format_human(st))
        return 1

    has_write = any([
        args.anc,
        args.eq,
        args.spatial,
        args.bass,
        args.in_ear,
        args.low_latency,
        args.personal_sound,
        args.super_mic,
        args.mic_mode,
        args.call_transparency,
        args.walkie_talkie,
    ])

    try:
        with NothingEar3Client(device, channel=args.channel) as client:
            if has_write:
                if args.anc:
                    client.set_anc(args.anc)
                    time.sleep(0.05)
                if args.eq:
                    client.set_eq(args.eq)
                    time.sleep(0.05)
                if args.spatial:
                    client.set_spatial(args.spatial)
                    time.sleep(0.05)
                if args.bass:
                    current_lvl = None
                    if args.bass in ("on", "off"):
                        client.send(CMD_BASS_READ)
                        tmp = Ear3State()
                        for cid, raw in client.recv_frames({REPLY_BASS}, timeout=0.4):
                            tmp.apply_frame(cid, raw)
                        current_lvl = tmp.bass_level
                    client.set_bass(args.bass, current_level=current_lvl)
                    time.sleep(0.05)
                if args.in_ear:
                    client.set_in_ear(_parse_bool(args.in_ear))
                    time.sleep(0.05)
                if args.low_latency:
                    client.set_low_latency(_parse_bool(args.low_latency))
                    time.sleep(0.05)
                if args.personal_sound:
                    client.set_personal_sound(_parse_bool(args.personal_sound))
                    time.sleep(0.05)
                if args.super_mic:
                    client.set_super_mic(_parse_bool(args.super_mic))
                    time.sleep(0.05)
                if args.mic_mode:
                    client.set_mic_mode(args.mic_mode)
                    time.sleep(0.05)
                if args.call_transparency:
                    client.set_call_transparency(_parse_bool(args.call_transparency))
                    time.sleep(0.05)
                if args.walkie_talkie:
                    client.set_walkie_talkie(_parse_bool(args.walkie_talkie))
                    time.sleep(0.05)
                time.sleep(0.12)

            st = client.read_status()
    except OSError as e:
        is_busy = e.errno == errno.EBUSY
        st = Ear3State(
            connected=is_busy,
            address=device.address,
            name=device.name,
            error="Channel busy (another app connected)" if is_busy else str(e),
        )
        if is_busy:
            upower_pct = get_upower_battery(device.address)
            if upower_pct is not None:
                st.battery["single"] = {"level": upower_pct, "charging": False}
        if args.json:
            print(json.dumps(st.to_dict()))
        elif args.get:
            print("UNKNOWN")
        elif args.battery:
            levels = [st.battery[k]["level"] for k in ("left", "right", "single") if k in st.battery]
            print(min(levels) if levels else "UNKNOWN")
        else:
            print(f"Bluetooth error: {st.error}", file=sys.stderr)
        return 1

    if args.json:
        print(json.dumps(st.to_dict()))
    elif args.get:
        print((st.anc or "UNKNOWN").upper())
    elif args.battery:
        levels = [st.battery[k]["level"] for k in ("left", "right", "single") if k in st.battery]
        print(min(levels) if levels else "UNKNOWN")
    else:
        print(_format_human(st))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
