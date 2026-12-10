"""Minimal PACE BMS simulator over a POSIX pseudo-terminal."""

from __future__ import annotations

import os
import select
import threading
import time
from dataclasses import dataclass, field

from . import protocol


@dataclass
class SimState:
    """Editable battery state served by the simulator."""

    pack: int = 1
    cell_mv: list[int] = field(default_factory=lambda: [3300 + i for i in range(16)])
    temp_c: list[float] = field(default_factory=lambda: [25.0, 25.5, 26.0, 26.5])
    current_a: float = 10.0
    cycle: int = 12
    full_cap_mah: int = 100_000
    remain_cap_mah: int = 100_000
    design_cap_mah: int = 100_000
    cell_voltage_alarms: list[int] = field(default_factory=list)
    temp_alarms: list[int] = field(default_factory=list)
    charge_current_state: int = 0
    total_voltage_state: int = 0
    discharge_current_state: int = 0
    # Index 0..8, see protocol.STATUS_BITS.
    status: list[int] = field(default_factory=lambda: [0x00, 0x00, 0x02, 0x00, 0x00, 0x00, 0x00, 0x00, 0x00])

    @property
    def total_voltage_mv(self) -> int:
        return sum(self.cell_mv)


def _u16(value: int) -> bytes:
    return int(value).to_bytes(2, "big", signed=False)


def _s16(value: int) -> bytes:
    return int(value).to_bytes(2, "big", signed=True)


def build_analog_payload(state: SimState, adr: int | None = None) -> bytes:
    adr = state.pack if adr is None else adr
    out = bytearray([0x00, adr, len(state.cell_mv)])
    for mv in state.cell_mv:
        out += _u16(mv)
    out.append(len(state.temp_c))
    for celsius in state.temp_c:
        out += _u16(round((celsius + 273.15) * 10))
    out += _s16(round(state.current_a * 100))
    out += _u16(state.total_voltage_mv)
    out += _u16(state.remain_cap_mah // 10)
    out.append(0x00)  # vendor-specific byte
    out += _u16(state.full_cap_mah // 10)
    out += _u16(state.cycle)
    out += _u16(state.design_cap_mah // 10)
    return bytes(out)


def build_alarm_payload(state: SimState, adr: int | None = None) -> bytes:
    adr = state.pack if adr is None else adr
    cells = (state.cell_voltage_alarms + [0] * len(state.cell_mv))[: len(state.cell_mv)]
    temps = (state.temp_alarms + [0] * len(state.temp_c))[: len(state.temp_c)]
    out = bytearray([0x00, adr, len(state.cell_mv)])
    out += bytes(cells)
    out.append(len(state.temp_c))
    out += bytes(temps)
    out += bytes([state.charge_current_state, state.total_voltage_state, state.discharge_current_state])
    out += bytes((state.status + [0] * 9)[:9])
    return bytes(out)


def handle_request(frame: protocol.Frame, state: SimState) -> bytes:
    """Build the response frame for one request frame."""

    if frame.code == protocol.CMD_VERSION:
        data = b"SIM-PACE 0.1".ljust(20, b"\x00")
        return protocol.encode_response(frame.adr, 0, data)
    if frame.code == protocol.CMD_ANALOG:
        return protocol.encode_response(frame.adr, 0, build_analog_payload(state, frame.adr))
    if frame.code == protocol.CMD_ALARM:
        return protocol.encode_response(frame.adr, 0, build_alarm_payload(state, frame.adr))
    return protocol.encode_response(frame.adr, 1, b"")


def _reader(master_fd: int, state: SimState, stop: threading.Event) -> None:
    buffer = bytearray()
    while not stop.is_set():
        ready, _, _ = select.select([master_fd], [], [], 0.2)
        if not ready:
            continue
        try:
            chunk = os.read(master_fd, 1024)
        except OSError:
            break
        if not chunk:
            continue
        buffer += chunk
        while protocol.END in buffer:
            end = buffer.index(protocol.END)
            raw = bytes(buffer[: end + 1])
            del buffer[: end + 1]
            try:
                frame = protocol.decode(raw)
            except protocol.PaceFrameError:
                continue
            os.write(master_fd, handle_request(frame, state))


def serve_pty(state: SimState | None = None) -> tuple[str, threading.Event]:
    """Open a PTY pair, serve PACE requests and return (slave_path, stop_event).

    The caller owns the stop event; set it to end the reader thread.
    """

    if os.name != "posix":
        raise RuntimeError(
            "PTY simulation requires Linux/macOS/WSL. On Windows use com0com "
            "or run this tool inside WSL."
        )

    state = state or SimState()
    master_fd, slave_fd = os.openpty()
    slave_name = os.ttyname(slave_fd)
    stop = threading.Event()
    thread = threading.Thread(target=_reader, args=(master_fd, state, stop), daemon=True)
    thread.start()
    return slave_name, stop


def run(state: SimState | None = None) -> None:
    """Serve until Ctrl+C, printing the PTY path for downstream tools."""

    slave_name, stop = serve_pty(state)
    print(f"PACE simulator listening on {slave_name}", flush=True)
    print("Press Ctrl+C to stop.", flush=True)
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()