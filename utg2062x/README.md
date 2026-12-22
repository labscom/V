# UTG2062X virtual emulator

Headless initial emulator for the UNI-T UTG2062X waveform generator. It implements a small, stateful SCPI subset behind a VXI-11 LAN endpoint, so NI-VISA and PyVISA can open the conventional VISA resource:

```python
TCPIP0::10.77.101.21::inst0::INSTR
```

## Current scope

- TCP ONC RPC port mapper and VXI-11 core service.
- `*IDN?`, `*RST`, `*CLS`, `*OPC?`, `*ESR?`, `*STB?`, `SYST:ERR?`.
- Instrument LAN identity/configuration queries and setters.
- Channel 1/2 output, mode, base waveform function, frequency, amplitude, and offset.
- SCPI and connection activity logged to `logs/utg2062x.log` with rotation.

This is a foundation, not yet a complete model of the physical instrument. We will expand it from captured UTG2062X exchanges and test-stand requirements.

## Start in Docker

```bash
docker compose up --build -d
docker compose logs -f
```

The service receives the stable container IP `10.77.101.21`. Route the workstation to `10.77.101.0/24` through the Linux Docker host. Do not publish only port 5025: the VISA `::inst0::INSTR` resource uses VXI-11 and requires TCP RPC port mapper port `111` plus the VXI-11 service port `11111`.

The container binds port `111` internally, so start it normally; do not configure Docker port publishing or host networking.

## PyVISA smoke test

Run this from a Windows workstation with NI-VISA installed:

```python
import pyvisa

rm = pyvisa.ResourceManager()
generator = rm.open_resource("TCPIP0::10.77.101.21::inst0::INSTR")
print(generator.query("*IDN?"))
generator.write("CHAN1:OUTP ON")
print(generator.query("CHAN1:OUTP?"))
generator.close()
```

## Run tests

```bash
python -m unittest discover -s tests -v
```

## Project layout

```text
app/scpi.py       UTG state model and SCPI dispatcher
app/rpc.py        ONC RPC, rpcbind, and VXI-11 transport
app/main.py       service configuration and logging
docker-compose.yml stable instrument IP/network assignment
```
