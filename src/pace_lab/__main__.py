"""Command line entry point: ``python -m pace_lab``."""

from __future__ import annotations

import argparse
import shlex
import subprocess
import sys

from . import protocol, simulator


def _hex(value: str) -> bytes:
    text = value.replace(" ", "").replace("\n", "").replace("0x", "").replace("0X", "")
    return bytes.fromhex(text)


def cmd_decode(args: argparse.Namespace) -> int:
    frame = protocol.decode(_hex(args.frame))
    print(frame)
    print(f"data[{len(frame.data)}] = {frame.data.hex(' ').upper()}")
    if args.parse == "analog":
        for key, value in protocol.parse_analog(frame.data).items():
            print(f"{key} = {value}")
    elif args.parse == "alarm":
        parsed = protocol.parse_alarm(frame.data)
        for key in ("cell_count", "cell_voltage_alarms", "temp_count", "temp_alarms", "status_bytes"):
            print(f"{key} = {parsed[key]}")
        print("flags =")
        for name, active in parsed["flags"].items():
            if active:
                print(f"  {name}")
    return 0


def cmd_encode(args: argparse.Namespace) -> int:
    data = _hex(args.data) if args.data else b""
    raw = protocol.encode(args.adr, args.code, data)
    print(raw.hex(" ").upper())
    return 0


def cmd_selftest(_: argparse.Namespace) -> int:
    state = simulator.SimState()
    for adr in (1, 2, 15):
        request = protocol.encode_request(adr, protocol.CMD_ANALOG, bytes([adr]))
        decoded = protocol.decode(request)
        response = protocol.decode(simulator.handle_request(decoded, state))
        parsed = protocol.parse_analog(response.data)
        assert parsed["cell_count"] == len(state.cell_mv)
        assert parsed["cell_mv"][0] == state.cell_mv[0]
        assert parsed["current_a"] == state.current_a
        print(f"analog adr={adr}: {parsed['cell_count']} cells, {parsed['current_a']} A, OK")
    alarm = protocol.decode(
        simulator.handle_request(protocol.decode(protocol.encode_request(1, protocol.CMD_ALARM)), state)
    )
    parsed = protocol.parse_alarm(alarm.data)
    assert parsed["cell_count"] == len(state.cell_mv)
    print(f"alarm: {parsed['cell_count']} cells, status={parsed['status_bytes']}, OK")
    print("selftest passed")
    return 0


def cmd_sim(args: argparse.Namespace) -> int:
    state = simulator.SimState(
        pack=args.pack,
        cell_mv=[args.cell_base + i for i in range(args.cells)],
        temp_c=[25.0, 25.5, 26.0, 26.5],
        current_a=args.current,
        cycle=args.cycle,
    )
    slave_name, stop = simulator.serve_pty(state)
    print(f"PACE simulator listening on {slave_name}", flush=True)
    try:
        if args.exec:
            command = [part.replace("{pty}", slave_name) for part in shlex.split(args.exec)]
            print(f"$ {' '.join(command)}", flush=True)
            result = subprocess.run(command, capture_output=True, text=True, timeout=args.timeout)
            print(result.stdout, end="")
            if result.stderr:
                print(result.stderr, end="", file=sys.stderr)
            return result.returncode
        print("Press Ctrl+C to stop.", flush=True)
        while True:
            try:
                import time

                time.sleep(1)
            except KeyboardInterrupt:
                break
    finally:
        stop.set()
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="pace-lab", description="PACE (沛城) BMS protocol toolkit")
    sub = parser.add_subparsers(dest="command", required=True)

    decode_parser = sub.add_parser("decode", help="decode a hex frame")
    decode_parser.add_argument("frame", help="frame bytes, e.g. \"7E 00 01 ... 0D\"")
    decode_parser.add_argument("--parse", choices=["analog", "alarm"], help="parse a known payload type")
    decode_parser.set_defaults(func=cmd_decode)

    encode_parser = sub.add_parser("encode", help="encode a frame")
    encode_parser.add_argument("--adr", type=lambda value: int(value, 0), default=1)
    encode_parser.add_argument("--code", type=lambda value: int(value, 0), required=True)
    encode_parser.add_argument("--data", default="", help="payload bytes as hex")
    encode_parser.set_defaults(func=cmd_encode)

    sim_parser = sub.add_parser("sim", help="run a PTY-based BMS simulator (POSIX)")
    sim_parser.add_argument("--pack", type=int, default=1)
    sim_parser.add_argument("--cells", type=int, default=16)
    sim_parser.add_argument("--cell-base", type=int, default=3300, help="first cell voltage in mV")
    sim_parser.add_argument("--current", type=float, default=10.0)
    sim_parser.add_argument("--cycle", type=int, default=12)
    sim_parser.add_argument("--exec", help="command to run against {pty}, then exit")
    sim_parser.add_argument("--timeout", type=float, default=30.0)
    sim_parser.set_defaults(func=cmd_sim)

    selftest_parser = sub.add_parser("selftest", help="run an in-process round-trip test")
    selftest_parser.set_defaults(func=cmd_selftest)

    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())