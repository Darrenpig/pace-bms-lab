"""PACE (沛城) BMS protocol toolkit."""

from .protocol import (
    CMD_ALARM,
    CMD_ANALOG,
    CMD_VERSION,
    Frame,
    PaceFrameError,
    decode,
    encode,
    encode_request,
    encode_response,
    iter_frames,
    parse_alarm,
    parse_analog,
)

__all__ = [
    "CMD_ALARM",
    "CMD_ANALOG",
    "CMD_VERSION",
    "Frame",
    "PaceFrameError",
    "decode",
    "encode",
    "encode_request",
    "encode_response",
    "iter_frames",
    "parse_alarm",
    "parse_analog",
]

__version__ = "0.1.0"