"""Small, stateful SCPI model for the UTG2062X initial emulator release."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
import ipaddress
import math
import re
from typing import Any


@dataclass
class Channel:
    output: bool = False
    mode: str = "CONT"
    function: str = "SIN"
    frequency_hz: float = 1_000.0
    amplitude_vpp: float = 1.0
    amplitude_unit: str = "VPP"
    load_ohms: float = 50.0
    offset_v: float = 0.0
    sweep_type: str = "STEP"
    sweep_start_hz: float = 1_000.0
    sweep_stop_hz: float = 2_000.0
    sweep_steps: int = 2
    sweep_hold_s: float = 1.0
    sweep_index: int = 0


@dataclass
class Utg2062x:
    """The device state shared by all VXI-11 sessions."""

    serial_number: str = "000000001"
    firmware_version: str = "00.00.01"
    ip_address: str = "10.77.101.21"
    gateway: str = "10.77.101.1"
    subnet_mask: str = "255.255.255.0"
    dhcp: bool = False
    mac_address: str = "00-2A-A0-AA-E0-56"
    locked: bool = False
    channels: dict[int, Channel] = field(
        default_factory=lambda: {1: Channel(), 2: Channel()}
    )
    errors: deque[tuple[int, str]] = field(default_factory=deque)

    def reset(self) -> None:
        self.locked = False
        self.channels = {1: Channel(), 2: Channel()}
        self.errors.clear()

    def status(self) -> dict[str, Any]:
        """Return the live state needed by the read-only virtual front panel."""
        return {
            "model": "UTG2062X",
            "ip_address": self.ip_address,
            "channels": {
                str(number): {
                    "output": channel.output,
                    "mode": channel.mode,
                    "waveform": channel.function,
                    "frequency_hz": channel.frequency_hz,
                    "amplitude": self._status_amplitude(channel),
                    "amplitude_unit": self._status_amplitude_unit(channel),
                    "load_ohms": channel.load_ohms,
                }
                for number, channel in self.channels.items()
            },
        }

    @staticmethod
    def _status_amplitude_unit(channel: Channel) -> str:
        """dBm is a 50 ohm-only front-panel representation."""
        return "VPP" if channel.load_ohms >= 1_000_000.0 and channel.amplitude_unit == "DBM" else channel.amplitude_unit

    @classmethod
    def _status_amplitude(cls, channel: Channel) -> float:
        unit = cls._status_amplitude_unit(channel)
        if unit == "VPP":
            return channel.amplitude_vpp
        if unit == "VRMS":
            return channel.amplitude_vpp / (2.0 * math.sqrt(2.0))
        watts = (channel.amplitude_vpp / (2.0 * math.sqrt(2.0))) ** 2 / channel.load_ohms
        return 10.0 * math.log10(watts / 0.001)

    def handle(self, message: str) -> list[str]:
        """Process one newline-delimited SCPI program message.

        The emulator deliberately accepts long and documented abbreviated headers.
        Unsupported commands are queued as SCPI errors instead of disconnecting clients.
        """
        responses: list[str] = []
        for command in filter(None, (part.strip() for part in message.strip().split(";"))):
            response = self._handle_command(command)
            if response is not None:
                responses.append(response)
        return responses

    def _handle_command(self, command: str) -> str | None:
        upper = command.upper().lstrip(":")
        header, _, value = upper.partition(" ")
        value = value.strip()

        common = {
            "*IDN?": lambda: f"UNI-T Technologies,UTG2062X,{self.serial_number},{self.firmware_version}",
            "*OPC?": lambda: "1",
            "*ESR?": lambda: "0",
            "*STB?": lambda: "0",
        }
        if header in common:
            return common[header]()
        if header == "*RST":
            self.reset()
            return None
        if header == "*CLS":
            self.errors.clear()
            return None
        if header in {"SYST:ERR?", "SYSTEM:ERROR?"}:
            return self._pop_error()

        if header in {"SYST:LOCK?", "SYSTEM:LOCK?"}:
            return "1" if self.locked else "0"
        if header in {"SYST:LOCK", "SYSTEM:LOCK"}:
            parsed = self._parse_boolean(value)
            if parsed is None:
                return self._invalid_parameter(command)
            self.locked = parsed
            return None

        network = {
            "SYST:COMM:LAN:IPAD?": lambda: self.ip_address,
            "SYSTEM:COMMUNICATE:LAN:IPADDRESS?": lambda: self.ip_address,
            "SYST:COMM:LAN:GATE?": lambda: self.gateway,
            "SYSTEM:COMMUNICATE:LAN:GATEWAY?": lambda: self.gateway,
            "SYST:COMM:LAN:SMASK?": lambda: self.subnet_mask,
            "SYSTEM:COMMUNICATE:LAN:SMASK?": lambda: self.subnet_mask,
            "SYST:COMM:LAN:DHCP?": lambda: "1" if self.dhcp else "0",
            "SYSTEM:COMMUNICATE:LAN:DHCP?": lambda: "1" if self.dhcp else "0",
            "SYST:COMM:LAN:MAC?": lambda: self.mac_address,
            "SYSTEM:COMMUNICATE:LAN:MAC?": lambda: self.mac_address,
        }
        if header in network:
            return network[header]()
        setters = {
            "SYST:COMM:LAN:IPAD": "ip_address",
            "SYSTEM:COMMUNICATE:LAN:IPADDRESS": "ip_address",
            "SYST:COMM:LAN:GATE": "gateway",
            "SYSTEM:COMMUNICATE:LAN:GATEWAY": "gateway",
            "SYST:COMM:LAN:SMASK": "subnet_mask",
            "SYSTEM:COMMUNICATE:LAN:SMASK": "subnet_mask",
        }
        if header in setters:
            return self._set_ip(setters[header], value, command)
        if header in {"SYST:COMM:LAN:DHCP", "SYSTEM:COMMUNICATE:LAN:DHCP"}:
            parsed = self._parse_boolean(value)
            if parsed is None:
                return self._invalid_parameter(command)
            self.dhcp = parsed
            return None
        if header in {"SYST:COMM:LAN:APPL", "SYSTEM:COMMUNICATE:LAN:APPLY"}:
            return None

        match = re.fullmatch(r"CHAN(?:NEL)?([12]):(.+?)(\?)?", header)
        if match:
            channel = self.channels[int(match.group(1))]
            key, query = match.group(2), match.group(3)
            return self._channel_command(channel, key, bool(query), value, command)

        return self._unknown(command)

    def _channel_command(self, channel: Channel, key: str, query: bool, value: str, command: str) -> str | None:
        if key in {"AMPL:UNIT", "AMPLITUDE:UNIT"}:
            if query:
                return channel.amplitude_unit
            if value not in {"VPP", "VRMS", "DBM"}:
                return self._invalid_parameter(command)
            channel.amplitude_unit = value
            return None
        if key == "LOAD":
            if query:
                return self._format_real(channel.load_ohms)
            load = self._parse_load(value)
            if load is None:
                return self._invalid_parameter(command)
            channel.load_ohms = load
            return None
        if key in {"SWE:TYPE", "SWEEP:TYPE"}:
            if query:
                return channel.sweep_type
            if value not in {"LIN", "LINE", "LOG", "STEP"}:
                return self._invalid_parameter(command)
            channel.sweep_type = {"LINE": "LIN"}.get(value, value)
            channel.sweep_index = 0
            return None
        if key in {"SWE:FREQ:STAR", "SWEEP:FREQUENCY:START"}:
            return self._set_sweep_real(channel, "sweep_start_hz", query, value, command, 1e-6, 60e6)
        if key in {"SWE:FREQ:STOP", "SWEEP:FREQUENCY:STOP"}:
            return self._set_sweep_real(channel, "sweep_stop_hz", query, value, command, 1e-6, 60e6)
        if key in {"SWE:STEPS", "SWEEP:STEPS"}:
            if query:
                return str(channel.sweep_steps)
            try:
                steps = int(value)
            except ValueError:
                return self._invalid_parameter(command)
            if not 1 <= steps <= 100_000:
                self.errors.append((-222, "Data out of range"))
                return None
            channel.sweep_steps = steps
            channel.sweep_index = 0
            return None
        if key in {"SWE:HOLD", "SWEEP:HOLD"}:
            return self._set_sweep_real(channel, "sweep_hold_s", query, value, command, 0.0, 500.0)
        if key in {"SWE:TRIG", "SWEEP:TRIGGER"}:
            if query:
                return self._unknown(command)
            return self._trigger_step_sweep(channel, command)

        attributes = {
            "OUTP": ("output", lambda x: "1" if x else "0"),
            "OUTPUT": ("output", lambda x: "1" if x else "0"),
            "MODE": ("mode", str),
            "BASE:FUNC": ("function", str),
            "BASE:FUNCTION": ("function", str),
            "BASE:WAV": ("function", str),
            "BASE:WAVE": ("function", str),
            "BASE:FREQ": ("frequency_hz", self._format_real),
            "BASE:FREQUENCY": ("frequency_hz", self._format_real),
            "BASE:AMPL": ("amplitude_vpp", lambda _: self._format_amplitude(channel)),
            "BASE:AMPLITUDE": ("amplitude_vpp", lambda _: self._format_amplitude(channel)),
            "BASE:OFFS": ("offset_v", self._format_real),
            "BASE:OFFSET": ("offset_v", self._format_real),
        }
        if key not in attributes:
            return self._unknown(command)
        attr, format_value = attributes[key]
        if query:
            return format_value(getattr(channel, attr))
        if attr == "output":
            parsed = self._parse_boolean(value)
            if parsed is None:
                return self._invalid_parameter(command)
            channel.output = parsed
        elif attr == "mode":
            modes = {"CONT", "CONTINUE", "MOD", "MODULATION", "SWE", "SWEEP", "BURS", "BURST"}
            if value not in modes:
                return self._invalid_parameter(command)
            channel.mode = {"CONTINUE": "CONT", "MODULATION": "MOD", "SWEEP": "SWE", "BURST": "BURS"}.get(value, value)
            if channel.mode == "SWE":
                channel.sweep_index = 0
        elif attr == "function":
            functions = {"SIN", "SINE", "SQU", "SQUARE", "RAMP", "PULSE", "NOISE", "ARB"}
            if value not in functions:
                return self._invalid_parameter(command)
            channel.function = {"SINE": "SIN", "SQUARE": "SQU"}.get(value, value)
        else:
            numeric = self._parse_real(value)
            if numeric is None:
                return self._invalid_parameter(command)
            if attr == "amplitude_vpp":
                numeric = self._amplitude_to_vpp(channel, numeric)
            if not (self._amplitude_in_range(channel, numeric) if attr == "amplitude_vpp" else self._in_range(attr, numeric)):
                self.errors.append((-222, "Data out of range"))
                return None
            setattr(channel, attr, numeric)
        return None

    @staticmethod
    def _in_range(attr: str, value: float) -> bool:
        ranges = {
            "frequency_hz": (1e-6, 60e6),
            "offset_v": (-10.0, 10.0),
        }
        low, high = ranges[attr]
        return low <= value <= high

    @staticmethod
    def _parse_real(value: str) -> float | None:
        try:
            return float(value.upper().replace("HZ", "").replace("V", "").strip())
        except ValueError:
            return None

    @staticmethod
    def _parse_load(value: str) -> float | None:
        if value in {"HIGHZ", "HIGH", "INF", "INFINITE"}:
            return 1_000_000.0
        load = Utg2062x._parse_real(value)
        return load if load is not None and 1.0 <= load <= 1_000_000.0 else None

    @staticmethod
    def _amplitude_in_range(channel: Channel, value_vpp: float) -> bool:
        maximum_vpp = min(20.0, channel.load_ohms * 20.0 / (50.0 + channel.load_ohms))
        return 0.002 <= value_vpp <= maximum_vpp

    @staticmethod
    def _amplitude_to_vpp(channel: Channel, value: float) -> float:
        if channel.amplitude_unit == "VPP":
            return value
        if channel.amplitude_unit == "VRMS":
            return value * 2.0 * math.sqrt(2.0)
        return math.sqrt(0.001 * 10.0 ** (value / 10.0) * channel.load_ohms) * 2.0 * math.sqrt(2.0)

    @staticmethod
    def _format_amplitude(channel: Channel) -> str:
        if channel.amplitude_unit == "VPP":
            value = channel.amplitude_vpp
        elif channel.amplitude_unit == "VRMS":
            value = channel.amplitude_vpp / (2.0 * math.sqrt(2.0))
        else:
            watts = (channel.amplitude_vpp / (2.0 * math.sqrt(2.0))) ** 2 / channel.load_ohms
            value = 10.0 * math.log10(watts / 0.001)
        return Utg2062x._format_real(value)

    def _set_sweep_real(self, channel: Channel, attribute: str, query: bool, value: str, command: str, minimum: float, maximum: float) -> str | None:
        if query:
            return self._format_real(getattr(channel, attribute))
        numeric = self._parse_real(value)
        if numeric is None:
            return self._invalid_parameter(command)
        if not minimum <= numeric <= maximum:
            self.errors.append((-222, "Data out of range"))
            return None
        setattr(channel, attribute, numeric)
        channel.sweep_index = 0
        return None

    def _trigger_step_sweep(self, channel: Channel, command: str) -> None:
        if channel.mode != "SWE" or channel.sweep_type != "STEP":
            self.errors.append((-221, f"Settings conflict; {command}"))
            return None
        if channel.sweep_steps == 1:
            channel.frequency_hz = channel.sweep_start_hz
        else:
            step_hz = (channel.sweep_stop_hz - channel.sweep_start_hz) / (channel.sweep_steps - 1)
            channel.frequency_hz = channel.sweep_start_hz + step_hz * channel.sweep_index
        channel.sweep_index = (channel.sweep_index + 1) % channel.sweep_steps
        return None

    def _set_ip(self, attribute: str, value: str, command: str) -> None:
        try:
            setattr(self, attribute, str(ipaddress.IPv4Address(value.strip('"'))))
        except ipaddress.AddressValueError:
            self._invalid_parameter(command)
        return None

    @staticmethod
    def _parse_boolean(value: str) -> bool | None:
        if value in {"1", "ON"}:
            return True
        if value in {"0", "OFF"}:
            return False
        return None

    @staticmethod
    def _format_real(value: float) -> str:
        return f"{value:.3E}"

    def _unknown(self, command: str) -> None:
        self.errors.append((-113, f'Undefined header; {command}'))
        return None

    def _invalid_parameter(self, command: str) -> None:
        self.errors.append((-224, f'Illegal parameter value; {command}'))
        return None

    def _pop_error(self) -> str:
        code, text = self.errors.popleft() if self.errors else (0, "No error")
        return f'{code},"{text}"'
