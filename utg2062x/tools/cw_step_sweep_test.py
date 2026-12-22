"""Run a manual-step CW sweep and print frequency / constant-level pairs."""

from __future__ import annotations

import argparse
import configparser
import math
import time
from pathlib import Path

import pyvisa


DEFAULT_NI_VISA_LIBRARY = Path(r"C:\Windows\System32\nivisa64.dll")
DEFAULT_CONFIG_FILE = Path(__file__).with_suffix(".conf")


def parse_load(value: str) -> float:
    if value.lower() in {"highz", "high-z", "hi-z", "inf"}:
        return 1_000_000.0
    load = float(value)
    if not 1.0 <= load <= 1_000_000.0:
        raise argparse.ArgumentTypeError("load must be from 1 to 1000000 ohms, or highz")
    return load


def frequencies(start_hz: float, stop_hz: float, step_hz: float) -> list[float]:
    if step_hz <= 0:
        raise ValueError("step size must be positive")
    if stop_hz < start_hz:
        raise ValueError("stop frequency must be greater than or equal to start frequency")
    count = math.floor((stop_hz - start_hz) / step_hz + 1e-12) + 1
    values = [start_hz + step_hz * index for index in range(count)]
    if not math.isclose(values[-1], stop_hz, rel_tol=0.0, abs_tol=max(1e-9, step_hz * 1e-9)):
        values.append(stop_hz)
    return values


def load_config(path: Path) -> configparser.SectionProxy:
    parser = configparser.ConfigParser()
    if not path.is_file():
        raise SystemExit(f"Sweep configuration file not found: {path}")
    parser.read(path, encoding="utf-8")
    if "sweep" not in parser:
        raise SystemExit(f"Missing [sweep] section in: {path}")
    return parser["sweep"]


def main() -> None:
    pre_parser = argparse.ArgumentParser(add_help=False)
    pre_parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG_FILE)
    known_args, _ = pre_parser.parse_known_args()
    config = load_config(known_args.config)
    configured_level = config.getfloat("level", fallback=None)
    if configured_level is None:
        configured_level = config.getfloat("level_vrms")

    parser = argparse.ArgumentParser(description="UTG2062X CW manual-step sweep")
    parser.add_argument("--config", type=Path, default=known_args.config)
    parser.add_argument("--host", default=config.get("host"))
    parser.add_argument("--channel", type=int, choices=(1, 2), default=config.getint("channel"))
    parser.add_argument("--load", type=parse_load, default=parse_load(config.get("load")), help="ohms or highz")
    parser.add_argument("--start-hz", type=float, default=config.getfloat("start_hz"))
    parser.add_argument("--stop-hz", type=float, default=config.getfloat("stop_hz"))
    parser.add_argument("--step-hz", type=float, default=config.getfloat("step_hz"))
    parser.add_argument("--dwell-s", type=float, default=config.getfloat("dwell_s"))
    parser.add_argument("--level", type=float, default=configured_level, help="constant output level in --level-unit")
    parser.add_argument("--level-unit", type=str.upper, choices=("VPP", "VRMS", "DBM"), default=config.get("level_unit", fallback="VRMS").upper())
    parser.add_argument("--level-vrms", type=float, help="deprecated alias for --level with --level-unit VRMS")
    parser.add_argument("--leave-output-on", action="store_true", default=config.getboolean("leave_output_on"))
    parser.add_argument("--visa-library", type=Path, default=DEFAULT_NI_VISA_LIBRARY)
    args = parser.parse_args()

    if args.dwell_s < 0:
        parser.error("--dwell-s must be non-negative")
    if args.level_vrms is not None:
        args.level = args.level_vrms
        args.level_unit = "VRMS"
    if args.level_unit in {"VPP", "VRMS"} and args.level <= 0:
        parser.error("--level must be positive for VPP and VRMS")
    if args.level_unit == "DBM" and not math.isclose(args.load, 50.0):
        parser.error("dBm is available only with a 50 Ohm load; use VPP or VRMS with highz")
    if not args.visa_library.is_file():
        parser.error(f"NI-VISA library not found: {args.visa_library}")

    points = frequencies(args.start_hz, args.stop_hz, args.step_hz)
    channel = f"CHAN{args.channel}"
    resource_name = f"TCPIP0::{args.host}::inst0::INSTR"
    rm = pyvisa.ResourceManager(str(args.visa_library))
    instrument = None
    try:
        instrument = rm.open_resource(resource_name)
        instrument.timeout = 5_000
        print(f"Configuration: {args.config}")
        instrument.write(f"{channel}:OUTP OFF")
        instrument.write(f"{channel}:LOAD {args.load:g}")
        instrument.write(f"{channel}:AMPL:UNIT {args.level_unit}")
        instrument.write(f"{channel}:BASE:WAV SIN")
        instrument.write(f"{channel}:BASE:AMPL {args.level:g}")
        instrument.write(f"{channel}:SWE:TYPE STEP")
        instrument.write(f"{channel}:SWE:FREQ:STAR {args.start_hz:g}")
        instrument.write(f"{channel}:SWE:FREQ:STOP {args.stop_hz:g}")
        instrument.write(f"{channel}:SWE:STEPS {len(points)}")
        instrument.write(f"{channel}:SWE:HOLD {args.dwell_s:g}")
        instrument.write(f"{channel}:MODE SWE")
        instrument.write(f"{channel}:OUTP ON")

        print(f"Resource: {resource_name}")
        print(f"Load: {args.load:g} ohm | Level: {args.level:g} {args.level_unit} | Dwell: {args.dwell_s:g} s")
        print(f"frequency_hz,level_{args.level_unit.lower()}")
        for _ in points:
            instrument.write(f"{channel}:SWE:TRIG")
            frequency_hz = float(instrument.query(f"{channel}:BASE:FREQ?"))
            level = float(instrument.query(f"{channel}:BASE:AMPL?"))
            print(f"{frequency_hz:.6f},{level:.6f}", flush=True)
            time.sleep(args.dwell_s)
    finally:
        if instrument is not None:
            if not args.leave_output_on:
                instrument.write(f"{channel}:OUTP OFF")
            instrument.close()
        rm.close()


if __name__ == "__main__":
    main()
