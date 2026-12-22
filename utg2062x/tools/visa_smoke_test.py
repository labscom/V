"""Connect to the virtual UTG2062X with the NI-VISA runtime installed on Windows."""

from __future__ import annotations

import argparse
from pathlib import Path

import pyvisa


DEFAULT_NI_VISA_LIBRARY = Path(r"C:\Windows\System32\nivisa64.dll")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--host", default="172.24.128.21")
    parser.add_argument("--visa-library", type=Path, default=DEFAULT_NI_VISA_LIBRARY)
    args = parser.parse_args()

    if not args.visa_library.is_file():
        raise SystemExit(f"NI-VISA library not found: {args.visa_library}")

    resource_name = f"TCPIP0::{args.host}::inst0::INSTR"
    rm = pyvisa.ResourceManager(str(args.visa_library))
    try:
        instrument = rm.open_resource(resource_name)
        instrument.timeout = 5_000
        print(f"Resource: {resource_name}")
        print(f"Identity: {instrument.query('*IDN?').strip()}")
        instrument.write("CHAN1:OUTP ON")
        print(f"CH1 output: {instrument.query('CHAN1:OUTP?').strip()}")
        instrument.close()
    finally:
        rm.close()


if __name__ == "__main__":
    main()
