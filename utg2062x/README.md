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
- 50 ohm/high-impedance load selection, Vpp/Vrms/dBm amplitude units, and manual step sweeps.
- SCPI and connection activity logged to `logs/utg2062x.log` with rotation.
- Read-only virtual front panel at `http://172.24.128.21:8080/`, updated once per second from the same SCPI state.

This is a foundation, not yet a complete model of the physical instrument. We will expand it from captured UTG2062X exchanges and test-stand requirements.

## Start in Docker

```bash
docker compose up --build -d
docker compose logs -f
```

The service receives the stable virtual-instrument IP `172.24.128.21`. Route the workstation to `172.24.128.0/25` through the Linux host at `192.168.32.197`. Do not publish only port 5025: the VISA `::inst0::INSTR` resource uses VXI-11 and requires TCP RPC port mapper port `111` plus the VXI-11 service port `11111`.

The Linux host owns the `/32` virtual-instrument IP and the container uses host networking. This is intentional: it allows every emulator to bind its own address and VXI-11 RPC port `111`, while retaining the address for a future physical replacement. Do not expose or remap the ports.

Open `http://172.24.128.21:8080/` from the workstation while the emulator is running. The panel reflects SCPI writes immediately: in the CW step-sweep test the displayed frequency advances at each step. A failed status poll changes the display to `OFFLINE`; it does not affect VXI-11.

## PyVISA smoke test

Run this from a Windows workstation with NI-VISA installed:

```python
import pyvisa

rm = pyvisa.ResourceManager(r"C:\Windows\System32\nivisa64.dll")
generator = rm.open_resource("TCPIP0::172.24.128.21::inst0::INSTR")
print(generator.query("*IDN?"))
generator.write("CHAN1:OUTP ON")
print(generator.query("CHAN1:OUTP?"))
generator.close()
```

The project-local Windows environment has PyVISA installed at `.venv`. Use the ready-made smoke test once the emulator is deployed:

```powershell
.\.venv\Scripts\python.exe .\tools\visa_smoke_test.py
```

## Run tests

```bash
python -m unittest discover -s tests -v
```

## CW step-sweep test

Edit [cw_step_sweep_test.conf](tools/cw_step_sweep_test.conf) to set the usual sweep parameters. Set `level` and `level_unit` to a constant `VPP`, `VRMS`, or (with a 50 Ohm load only) `DBM` level. The tool manually advances the UTG step sweep and prints CSV frequency/level rows as it runs:

```powershell
.\.venv\Scripts\python.exe .\tools\cw_step_sweep_test.py `
  --config .\tools\cw_step_sweep_test.conf
```

Use command-line options such as `--level 0.5 --level-unit VPP` to override a configuration value for one run. `--level-vrms` remains available as a compatibility alias. Set `load = highz` to simulate the instrument's 1 Mohm high-impedance setting; with HighZ, select only `VPP` or `VRMS`.

## Project layout

```text
app/scpi.py       UTG state model and SCPI dispatcher
app/rpc.py        ONC RPC, rpcbind, and VXI-11 transport
app/main.py       service configuration and logging
docker-compose.yml stable instrument IP/network assignment
```
