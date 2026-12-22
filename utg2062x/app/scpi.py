"""Small, stateful SCPI model for the UTG2062X initial emulator release."""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
import ipaddress
import re


@dataclass
class Channel:
    output: bool = False
    mode: str = "CONT"
    function: str = "SIN"
    frequency_hz: float = 1_000.0
    amplitude_vpp: float = 1.0
    offset_v: float = 0.0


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

        match = re.fullmatch(r"CHAN(?:NEL)?([12]):(OUTP(?:UT)?|MODE|BASE:FUNC(?:TION)?|BASE:FREQ(?:UENCY)?|BASE:AMPL(?:ITUDE)?|BASE:OFFS(?:ET)?)(\?)?", header)
        if match:
            channel = self.channels[int(match.group(1))]
            key, query = match.group(2), match.group(3)
            return self._channel_command(channel, key, bool(query), value, command)

        return self._unknown(command)

    def _channel_command(self, channel: Channel, key: str, query: bool, value: str, command: str) -> str | None:
        attributes = {
            "OUTP": ("output", lambda x: "1" if x else "0"),
            "OUTPUT": ("output", lambda x: "1" if x else "0"),
            "MODE": ("mode", str),
            "BASE:FUNC": ("function", str),
            "BASE:FUNCTION": ("function", str),
            "BASE:FREQ": ("frequency_hz", self._format_real),
            "BASE:FREQUENCY": ("frequency_hz", self._format_real),
            "BASE:AMPL": ("amplitude_vpp", self._format_real),
            "BASE:AMPLITUDE": ("amplitude_vpp", self._format_real),
            "BASE:OFFS": ("offset_v", self._format_real),
            "BASE:OFFSET": ("offset_v", self._format_real),
        }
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
        elif attr == "function":
            functions = {"SIN", "SINE", "SQU", "SQUARE", "RAMP", "PULSE", "NOISE", "ARB"}
            if value not in functions:
                return self._invalid_parameter(command)
            channel.function = {"SINE": "SIN", "SQUARE": "SQU"}.get(value, value)
        else:
            try:
                numeric = float(value.rstrip("HZV"))
            except ValueError:
                return self._invalid_parameter(command)
            if not self._in_range(attr, numeric):
                self.errors.append((-222, "Data out of range"))
                return None
            setattr(channel, attr, numeric)
        return None

    @staticmethod
    def _in_range(attr: str, value: float) -> bool:
        ranges = {
            "frequency_hz": (1e-6, 60e6),
            "amplitude_vpp": (0.002, 20.0),
            "offset_v": (-10.0, 10.0),
        }
        low, high = ranges[attr]
        return low <= value <= high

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
