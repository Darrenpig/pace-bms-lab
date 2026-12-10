from __future__ import annotations

import pathlib
import sys
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1] / "src"))

from pace_lab import protocol, simulator  # noqa: E402


class FrameTests(unittest.TestCase):
    def test_roundtrip(self) -> None:
        for adr in (0, 1, 7, 15):
            for code in (protocol.CMD_VERSION, protocol.CMD_ANALOG, protocol.CMD_ALARM):
                payload = bytes(range(0, 40))
                raw = protocol.encode(adr, code, payload)
                frame = protocol.decode(raw)
                self.assertEqual(frame.adr, adr)
                self.assertEqual(frame.code, code)
                self.assertEqual(frame.data, payload)
                self.assertEqual(frame.raw, raw)

    def test_empty_payload(self) -> None:
        raw = protocol.encode_request(1, protocol.CMD_VERSION)
        self.assertEqual(protocol.decode(raw).data, b"")

    def test_checksum_rejected(self) -> None:
        raw = bytearray(protocol.encode(1, protocol.CMD_ANALOG, b"\x01\x02"))
        raw[-2] = ord("0") if raw[-2] != ord("0") else ord("1")
        with self.assertRaises(protocol.PaceFrameError):
            protocol.decode(bytes(raw))

    def test_length_field_rejected(self) -> None:
        raw = bytearray(protocol.encode(1, protocol.CMD_ANALOG, b"\x01\x02\x03"))
        # Corrupt the low nibble of the length word, then fix the frame checksum
        # so only the length check can fail.
        raw[12] = ord("0") if raw[12] != ord("0") else ord("1")
        payload = bytes(raw[1:-5])
        raw[-5:-1] = f"{(-sum(payload)) & 0xFFFF:04X}".encode("ascii")
        with self.assertRaises(protocol.PaceFrameError):
            protocol.decode(bytes(raw))

    def test_iter_frames(self) -> None:
        stream = b"\x00\xff" + protocol.encode(1, 0x42, b"\xaa") + protocol.encode(2, 0x44, b"\xbb\xcc")
        frames = list(protocol.iter_frames(stream))
        self.assertEqual([(f.adr, f.code) for f in frames], [(1, 0x42), (2, 0x44)])


class PayloadTests(unittest.TestCase):
    def setUp(self) -> None:
        self.state = simulator.SimState()

    def test_analog_roundtrip(self) -> None:
        payload = simulator.build_analog_payload(self.state, adr=3)
        parsed = protocol.parse_analog(payload)
        self.assertEqual(parsed["cell_count"], 16)
        self.assertEqual(parsed["cell_mv"], self.state.cell_mv)
        self.assertEqual(parsed["current_a"], 10.0)
        self.assertEqual(parsed["total_voltage_mv"], sum(self.state.cell_mv))
        self.assertEqual(parsed["remain_cap_mah"], 100_000)
        self.assertEqual(parsed["cycle"], 12)
        self.assertAlmostEqual(parsed["temp_c"][0], 25.0, delta=0.2)

    def test_alarm_flags(self) -> None:
        self.state.cell_voltage_alarms = [1] + [0] * 15
        self.state.status[0] = 0x01
        self.state.status[7] = 0x02
        payload = simulator.build_alarm_payload(self.state)
        parsed = protocol.parse_alarm(payload)
        self.assertEqual(parsed["cell_voltage_alarms"][0], 1)
        self.assertTrue(parsed["flags"]["protect_cell_overvolt"])
        self.assertTrue(parsed["flags"]["alarm_cell_undervolt"])
        self.assertFalse(parsed["flags"]["protect_short_circuit"])

    def test_response_frame(self) -> None:
        request = protocol.decode(protocol.encode_request(2, protocol.CMD_ALARM))
        response = protocol.decode(simulator.handle_request(request, self.state))
        self.assertEqual(response.adr, 2)
        self.assertEqual(response.code, 0)
        self.assertEqual(protocol.parse_alarm(response.data)["cell_count"], 16)


if __name__ == "__main__":
    unittest.main()