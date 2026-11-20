"""The GameSir Tarantula 8K, read natively from its vendor HID report.

After the host writes an init packet (output report 0xA2) to the pad's hidraw node it streams its whole state in
report 0x43 (~1000/s) and stops sending the ordinary gamepad report, so the kernel's evdev node goes silent. This
module therefore decodes *everything* from 0x43: every button (including C1-C4, T1-T3, L4/R4 and Capture), the
D-pad, both sticks and both triggers. Layout, measured on a real pad:

    byte 3  A 01, B 02, X 08, Y 10, LB 40, RB 80
    byte 4  LT 01, RT 02, View 04, Menu 08, Home 10, L3 20, R3 40, Capture 80
    byte 5  low nibble = D-pad (0 none, 1 up, 3 right, 5 down, 7 left, even = diagonals); L4 40, R4 80
    byte 6  T1 01, T2 02, C1 04, C4 08, C2 10, C3 20, T3 40
    7-8 / 9-10     left stick X / Y   (signed 16-bit big endian, Y up is positive)
    11-12 / 13-14  right stick X / Y
    15 / 16        LT / RT analog 0-255
    17-28          motion sensor (ignored)
"""
from __future__ import annotations

import asyncio
import glob
import logging
import os

log = logging.getLogger(__name__)

VENDOR = "00003537"
REPORT_ID = 0x43
INIT_PACKET = bytes([0xA2, 0x01]) + bytes(62)
KEEPALIVE = 3.0

# (byte index, bit mask) -> button name
BUTTON_BITS = (
    (3, 0x01, "BTN_SOUTH"), (3, 0x02, "BTN_EAST"), (3, 0x08, "BTN_WEST"), (3, 0x10, "BTN_NORTH"),
    (3, 0x40, "BTN_TL"), (3, 0x80, "BTN_TR"),
    (4, 0x01, "BTN_TL2"), (4, 0x02, "BTN_TR2"), (4, 0x04, "BTN_SELECT"), (4, 0x08, "BTN_START"),
    (4, 0x10, "BTN_MODE"), (4, 0x20, "BTN_THUMBL"), (4, 0x40, "BTN_THUMBR"), (4, 0x80, "BTN_CAPTURE"),
    (5, 0x40, "BTN_L4"), (5, 0x80, "BTN_R4"),
    (6, 0x01, "BTN_T1"), (6, 0x02, "BTN_T2"), (6, 0x04, "BTN_C1"), (6, 0x08, "BTN_C4"),
    (6, 0x10, "BTN_C2"), (6, 0x20, "BTN_C3"), (6, 0x40, "BTN_T3"),
)
# Physical order of the four front macro keys, left to right. The single source of truth: every consumer
# (overlay art, settings) must take names and order from here, never re-derive them from the bit layout.
MACRO_ORDER = ("C1", "C2", "C3", "C4")

# Names the evdev path does not know; they only exist on this pad.
EXTRA_BUTTONS = {"BTN_CAPTURE": 0, "BTN_L4": 0, "BTN_R4": 0, "BTN_T1": 0, "BTN_T2": 0, "BTN_T3": 0,
                 "BTN_C1": 0, "BTN_C2": 0, "BTN_C3": 0, "BTN_C4": 0}
HAT = {1: ("BTN_DPAD_UP",), 2: ("BTN_DPAD_UP", "BTN_DPAD_RIGHT"), 3: ("BTN_DPAD_RIGHT",),
       4: ("BTN_DPAD_DOWN", "BTN_DPAD_RIGHT"), 5: ("BTN_DPAD_DOWN",), 6: ("BTN_DPAD_DOWN", "BTN_DPAD_LEFT"),
       7: ("BTN_DPAD_LEFT",), 8: ("BTN_DPAD_UP", "BTN_DPAD_LEFT")}
DEADZONE = .08


def _axis(report, index) -> float:
    value = int.from_bytes(report[index:index + 2], "big", signed=True) / 32768
    return 0.0 if abs(value) < DEADZONE else max(-1.0, min(1.0, value))


def decode_state(report: bytes):
    """-> (pressed button names, {'ls': (x, y), 'rs': (x, y), 'lt': 0..1, 'rt': 0..1}); y is down-positive."""
    if len(report) < 17 or report[0] != REPORT_ID:
        return None
    pressed = {name for index, mask, name in BUTTON_BITS if report[index] & mask}
    pressed.update(HAT.get(report[5] & 0x0F, ()))
    axes = {"ls": (round(_axis(report, 7), 2), round(-_axis(report, 9), 2)),
            "rs": (round(_axis(report, 11), 2), round(-_axis(report, 13), 2)),
            "lt": round(report[15] / 255, 2), "rt": round(report[16] / 255, 2)}
    return pressed, axes


RULE_PATH = "/etc/udev/rules.d/71-gloaming-tarantula.rules"
RULE = 'KERNEL=="hidraw*", SUBSYSTEM=="hidraw", ATTRS{idVendor}=="3537", TAG+="uaccess"\n'


async def install_access_rule() -> bool:
    """hidraw nodes are root-only. Ask once (polkit password prompt) for a udev rule that gives the logged-in user
    the pad's node, and apply it right away without replugging. Returns True if it was installed."""
    script = (f"printf '%s' '{RULE}' > {RULE_PATH} && udevadm control --reload "
              "&& udevadm trigger --subsystem-match=hidraw --action=change")
    try:
        # An AppImage/PyInstaller launcher leaks its private libraries; polkit and udevadm must use the host's.
        env = {k: v for k, v in os.environ.items()
               if k not in ("LD_LIBRARY_PATH", "LD_PRELOAD", "PYTHONPATH", "PYTHONHOME")}
        proc = await asyncio.create_subprocess_exec(
            "pkexec", "sh", "-c", script, env=env,
            stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL)
        return await proc.wait() == 0
    except OSError:
        return False


def find_node() -> str | None:
    for uevent in sorted(glob.glob("/sys/class/hidraw/hidraw*/device/uevent")):
        try:
            if VENDOR not in open(uevent).read().upper():
                continue
            descriptor = open(os.path.join(os.path.dirname(uevent), "report_descriptor"), "rb").read()
        except OSError:
            continue
        if bytes([0x85, REPORT_ID]) in descriptor:
            return "/dev/" + uevent.split("/")[4]
    return None


def _grab_keyboards() -> list:
    """The pad also types its firmware-stored keys; swallow them while we own the extra buttons."""
    grabbed = []
    try:
        import evdev
    except ImportError:
        return grabbed
    for path in evdev.list_devices():
        try:
            dev = evdev.InputDevice(path)
            if "gamesir" in (dev.name or "").lower() and evdev.ecodes.EV_KEY in dev.capabilities() \
                    and evdev.ecodes.KEY_A in dev.capabilities()[evdev.ecodes.EV_KEY]:
                dev.grab()
                grabbed.append(dev)
            else:
                dev.close()
        except OSError:
            continue
    return grabbed


async def run(on_state, on_active=lambda active: None) -> None:
    """Forever: find the pad, switch it to the 0x43 stream, report its state as on_state(buttons, axes)."""
    loop = asyncio.get_running_loop()
    last = None
    warned = False
    while True:
        node = find_node()
        if not node:
            await asyncio.sleep(2)
            continue
        try:
            fd = os.open(node, os.O_RDWR | os.O_NONBLOCK)
        except OSError as error:
            if not warned:
                warned = True
                log.warning("Cannot open %s for the Tarantula extra buttons (%s); asking for access.", node, error)
                if await install_access_rule():
                    log.info("Installed %s", RULE_PATH)
                    await asyncio.sleep(1)
                    continue
                log.warning("Could not install the access rule. Run once: echo '%s' | sudo tee %s && "
                            "sudo udevadm control --reload && sudo udevadm trigger --subsystem-match=hidraw",
                            RULE.strip(), RULE_PATH)
            await asyncio.sleep(5)
            continue
        grabbed: list = []
        lost = asyncio.Event()

        def readable() -> None:
            nonlocal last
            while True:
                try:
                    report = os.read(fd, 128)
                except BlockingIOError:
                    return
                except OSError:
                    lost.set()
                    return
                state = decode_state(report) if report else None
                if state is None:
                    continue
                key = (frozenset(state[0]), tuple(sorted(state[1].items())))
                if key != last:
                    last = key
                    on_state(*state)

        try:
            os.write(fd, INIT_PACKET)
            grabbed = _grab_keyboards()
            loop.add_reader(fd, readable)
            on_active(True)
            log.info("Tarantula extra buttons on %s", node)
            while not lost.is_set():
                try:
                    await asyncio.wait_for(lost.wait(), KEEPALIVE)
                except asyncio.TimeoutError:
                    os.write(fd, INIT_PACKET)
        except OSError:
            pass
        finally:
            loop.remove_reader(fd)
            on_active(False)
            on_state(set(), {"ls": (0.0, 0.0), "rs": (0.0, 0.0), "lt": 0.0, "rt": 0.0})
            last = None
            for dev in grabbed:
                try:
                    dev.ungrab()
                    dev.close()
                except OSError:
                    pass
            try:
                os.close(fd)
            except OSError:
                pass
        await asyncio.sleep(1)
