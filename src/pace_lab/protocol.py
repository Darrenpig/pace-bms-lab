"""PACE (沛城) BMS ASCII frame codec.

Frame layout (all fields are ASCII unless noted):

    0x7E | "00" | ADR(2) | "46" | CODE(2) | LEN(4) | DATA(hex pairs) | CHK(4) | 0x0D

* ADR   pack address 1..15 (0 = broadcast for settings)
* CODE  command byte on requests; RTN byte on responses
* LEN   12-bit payload length in ASCII characters, plus a 4-bit nibble checksum
* DATA  payload bytes, each byte encoded as two uppercase hex digits
* CHK   16-bit two's complement of the ASCII bytes between 0x7E and CHK

The implementation is a clean-room rewrite based on frame captures and the
public description in the PbmsToolsLinux project. It contains no vendor code.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable

START = 0x7E
END = 0x0D
LITERAL = 0x46  # ASCII "F"

# Request command bytes (responses carry RTN 0x00 on success).
CMD_VERSION = 0xC1
CMD_ANALOG = 0x42
CMD_ALARM = 0x44

CMD_NAMES = {
    CMD_VERSION: "version",
    CMD_ANALOG: "analog",
    CMD_ALARM: "alarm",
    0xB6: "balance_read",
    0xB5: "balance_write",
    0xD1: "cell_ovp_read",
    0xD0: "cell_ovp_write",
    0xD5: "pack_ovp_read",
    0xD4: "pack_ovp_write",
    0xD3: "charge_ocp_read",
    0xD2: "charge_ocp_write",
    0xD7: "discharge_ocp_read",
    0xD6: "discharge_ocp_write",
    0xD9: "short_circuit_read",
    0xD8: "short_circuit_write",
    0xDB: "cell_charge_otp_read",
    0xDA: "cell_charge_otp_write",
    0xE3: "mosfet_otp_read",
    0xE2: "mosfet_otp_write",
    0xE5: "under_temp_read",
    0xE4: "under_temp_write",
    0xA0: "pack_b_read",
    0xA8: "pack_b_write",
    0xAF: "equalization_read",
    0xAE: "equalization_write",
    0xDD: "charge_temp_prot_read",
    0xDC: "charge_temp_prot_write",
    0xDF: "discharge_temp_prot_read",
    0xDE: "discharge_temp_prot_write",
    0xE1: "mos_charge_temp_read",
    0xE0: "mos_charge_temp_write",
    0xE7: "mos_discharge_temp_read",
    0xE6: "mos_discharge_temp_write",
}


class PaceFrameError(ValueError):
    """Raised when a frame cannot be encoded or decoded."""


@dataclass
class Frame:
    adr: int
    code: int
    data: bytes = b""
    raw: bytes = field(default=b"", repr=False)

    @property
    def is_response(self) -> bool:
        # Requests use odd command bytes, responses echo command+1 (even).
        return self.code % 2 == 0

    def __str__(self) -> str:
        name = CMD_NAMES.get(self.code, "unknown")
        return f"adr={self.adr} code=0x{self.code:02X} ({name}) len={len(self.data)}"


def _length_checksum(length_chars: int) -> int:
    if not 0 <= length_chars <= 0x0FFF:
        raise PaceFrameError("payload is too long for the 12-bit length field")
    nibble_sum = (length_chars & 0xF) + ((length_chars >> 4) & 0xF) + ((length_chars >> 8) & 0xF)
    return (~(nibble_sum % 16) + 1) & 0xF


def _frame_checksum(payload: bytes) -> int:
    return (-sum(payload)) & 0xFFFF


def encode(adr: int, code: int, data: bytes = b"") -> bytes:
    """Encode one PACE frame (request or response)."""

    if not 0 <= adr <= 0xFF:
        raise PaceFrameError("address must fit in one byte")
    if not 0 <= code <= 0xFF:
        raise PaceFrameError("code must fit in one byte")

    length_chars = len(data) * 2
    length_word = length_chars | (_length_checksum(length_chars) << 12)
    payload = (
        b"00"
        + f"{adr:02X}".encode("ascii")
        + f"{LITERAL:02X}".encode("ascii")
        + f"{code:02X}".encode("ascii")
        + f"{length_word:04X}".encode("ascii")
        + data.hex().upper().encode("ascii")
    )
    return bytes([START]) + payload + f"{_frame_checksum(payload):04X}".encode("ascii") + bytes([END])


def encode_request(adr: int, code: int, data: bytes = b"") -> bytes:
    return encode(adr, code, data)


def encode_response(adr: int, rtn: int, data: bytes = b"") -> bytes:
    return encode(adr, rtn, data)


def decode(raw: bytes) -> Frame:
    """Decode and validate one complete frame."""

    raw = bytes(raw)
    if len(raw) < 18 or raw[0] != START or raw[-1] != END:
        raise PaceFrameError("invalid frame boundaries")

    expected = _frame_checksum(raw[1:-5])
    actual_text = raw[-5:-1].decode("ascii", errors="replace")
    if actual_text.upper() != f"{expected:04X}":
        raise PaceFrameError(f"checksum mismatch: frame says {actual_text}, computed {expected:04X}")

    try:
        adr = int(raw[3:5], 16)
        code = int(raw[7:9], 16)
        length_word = int(raw[9:13], 16)
    except ValueError as exc:
        raise PaceFrameError(f"invalid numeric field: {exc}") from exc

    data_text = raw[13:-5]
    if len(data_text) % 2:
        raise PaceFrameError("odd number of data characters")
    if length_word & 0x0FFF != len(data_text):
        raise PaceFrameError(
            f"length field mismatch: header says {length_word & 0x0FFF}, payload has {len(data_text)}"
        )
    if _length_checksum(len(data_text)) != (length_word >> 12) & 0xF:
        raise PaceFrameError("length checksum mismatch")

    return Frame(adr=adr, code=code, data=bytes.fromhex(data_text.decode("ascii")), raw=raw)


def _u16(data: bytes, offset: int) -> int:
    return (data[offset] << 8) | data[offset + 1]


def _s16(data: bytes, offset: int) -> int:
    value = _u16(data, offset)
    return value - 0x10000 if value & 0x8000 else value


def parse_analog(data: bytes) -> dict:
    """Parse the response payload of CMD_ANALOG (0x42).

    Layout: DATAFLAG, ADR, CELL_N, cell mV * N, TEMP_N, temp K*10 * N,
    current (10 mA/LSB, signed), total mV, remain raw (*10 mAh), custom byte,
    full raw (*10 mAh), cycle, design raw (*10 mAh).
    """

    data = bytes(data)
    if len(data) < 7:
        raise PaceFrameError("analog payload too short")

    i = 2
    cell_count = data[i]
    i += 1
    if cell_count > 32:
        raise PaceFrameError("unreasonable cell count")
    if len(data) < i + cell_count * 2 + 1:
        raise PaceFrameError("analog payload truncated (cells)")

    cells = [_u16(data, i + 2 * k) for k in range(cell_count)]
    i += cell_count * 2

    temp_count = data[i]
    i += 1
    if temp_count > 32:
        raise PaceFrameError("unreasonable temperature count")
    if len(data) < i + temp_count * 2 + 11:
        raise PaceFrameError("analog payload truncated (temperatures)")

    temps_raw = [_u16(data, i + 2 * k) for k in range(temp_count)]
    i += temp_count * 2

    current_10ma = _s16(data, i)
    total_mv = _u16(data, i + 2)
    remain_mah = _u16(data, i + 4) * 10
    # i + 6 is a vendor-specific byte between remain and full capacity.
    full_mah = _u16(data, i + 7) * 10
    cycle = _u16(data, i + 9)
    design_mah = _u16(data, i + 11) * 10 if len(data) >= i + 13 else None

    return {
        "cell_count": cell_count,
        "cell_mv": cells,
        "temp_count": temp_count,
        "temp_raw": temps_raw,
        "temp_c": [round(raw / 10.0 - 273.15, 1) for raw in temps_raw],
        "current_a": round(current_10ma / 100.0, 2),
        "total_voltage_mv": total_mv,
        "remain_cap_mah": remain_mah,
        "full_cap_mah": full_mah,
        "design_cap_mah": design_mah,
        "cycle": cycle,
    }


STATUS_BITS = {
    0: {
        0x01: "protect_cell_overvolt",
        0x02: "protect_cell_undervolt",
        0x04: "protect_pack_overvolt",
        0x08: "protect_pack_undervolt",
        0x10: "protect_charge_overcurrent",
        0x20: "protect_discharge_overcurrent",
        0x40: "protect_short_circuit",
        0x80: "protect_charge_overvolt",
    },
    1: {
        0x01: "protect_charge_temp_high",
        0x02: "protect_charge_temp_low",
        0x04: "protect_discharge_temp_high",
        0x08: "protect_discharge_temp_low",
        0x10: "protect_env_temp_high",
        0x20: "protect_env_temp_low",
        0x40: "protect_mosfet_temp_high",
        0x80: "fully_charged",
    },
    2: {
        0x01: "current_limit_active",
        0x02: "charge_mos_on",
        0x04: "discharge_mos_on",
        0x10: "reverse_connection",
        0x20: "ac_input_present",
        0x80: "heater_active",
    },
    3: {
        0x01: "buzzer_off",
        0x10: "current_limit_enabled",
        0x20: "light_alarm_active",
    },
    4: {
        0x01: "fault_charge_mos",
        0x02: "fault_discharge_mos",
        0x04: "fault_temp_sensor",
        0x10: "fault_cell",
        0x20: "fault_sampling",
        0x40: "fault_eeprom",
        0x80: "fault_rtc",
    },
    7: {
        0x01: "alarm_cell_overvolt",
        0x02: "alarm_cell_undervolt",
        0x04: "alarm_pack_overvolt",
        0x08: "alarm_pack_undervolt",
        0x10: "alarm_charge_overcurrent",
        0x20: "alarm_discharge_overcurrent",
    },
    8: {
        0x01: "alarm_charge_temp_high",
        0x02: "alarm_charge_temp_low",
        0x04: "alarm_discharge_temp_high",
        0x08: "alarm_discharge_temp_low",
        0x10: "alarm_env_temp_high",
        0x20: "alarm_env_temp_low",
        0x40: "alarm_mosfet_temp_high",
        0x80: "alarm_mosfet_temp_protection",
    },
}


def parse_alarm(data: bytes) -> dict:
    """Parse the response payload of CMD_ALARM (0x44)."""

    data = bytes(data)
    if len(data) < 3:
        raise PaceFrameError("alarm payload too short")

    i = 2
    cell_count = data[i]
    i += 1
    if len(data) < i + cell_count + 1:
        raise PaceFrameError("alarm payload truncated (cells)")
    cell_alarms = list(data[i : i + cell_count])
    i += cell_count

    temp_count = data[i]
    i += 1
    if len(data) < i + temp_count + 12:
        raise PaceFrameError("alarm payload truncated (temperatures/status)")
    temp_alarms = list(data[i : i + temp_count])
    i += temp_count

    states = {
        "charge_current_state": data[i],
        "total_voltage_state": data[i + 1],
        "discharge_current_state": data[i + 2],
    }
    status = list(data[i + 3 : i + 3 + 9])

    flags: dict[str, bool] = {}
    for byte_index, bits in STATUS_BITS.items():
        if byte_index >= len(status):
            continue
        for mask, name in bits.items():
            flags[name] = bool(status[byte_index] & mask)

    balancing = []
    for cell in range(cell_count):
        byte_index = 5 if cell < 8 else 6
        balancing.append(bool(status[byte_index] & (1 << (cell % 8))) if byte_index < len(status) else False)

    return {
        "cell_count": cell_count,
        "cell_voltage_alarms": cell_alarms,
        "temp_count": temp_count,
        "temp_alarms": temp_alarms,
        **states,
        "status_bytes": status,
        "cell_balancing": balancing,
        "flags": flags,
    }


def set_address_byte(payload: bytes, adr: int) -> bytes:
    """Return a copy of an analog/alarm payload with byte 1 set to the pack address."""

    if len(payload) < 2:
        raise PaceFrameError("payload too short to patch address")
    return payload[:1] + bytes([adr]) + payload[2:]


def iter_frames(stream: Iterable[int]) -> Iterable[Frame]:
    """Incrementally decode frames from a byte stream (e.g. a serial read loop)."""

    buffer = bytearray()
    for byte in stream:
        buffer.append(byte)
        while True:
            if not buffer:
                break
            if buffer[0] != START:
                buffer.pop(0)
                continue
            end = buffer.find(END)
            if end < 0:
                break
            raw = bytes(buffer[: end + 1])
            del buffer[: end + 1]
            yield decode(raw)