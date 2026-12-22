import unittest

from app.scpi import Utg2062x


class ScpiTests(unittest.TestCase):
    def test_identity_and_reset(self) -> None:
        instrument = Utg2062x()
        self.assertEqual(
            instrument.handle("*IDN?"),
            ["UNI-T Technologies,UTG2062X,000000001,00.00.01"],
        )
        instrument.handle("CHAN1:OUTP ON")
        self.assertEqual(instrument.handle("CHAN1:OUTP?"), ["1"])
        instrument.handle("*RST")
        self.assertEqual(instrument.handle("CHAN1:OUTP?"), ["0"])

    def test_channel_state_and_error_queue(self) -> None:
        instrument = Utg2062x()
        instrument.handle("CHAN2:BASE:FREQ 1000000")
        self.assertEqual(instrument.handle("CHAN2:BASE:FREQ?"), ["1.000E+06"])
        instrument.handle("CHAN2:BASE:FREQ 100000000")
        self.assertEqual(instrument.handle("SYST:ERR?"), ['-222,"Data out of range"'])
        self.assertEqual(instrument.handle("SYST:ERR?"), ['0,"No error"'])

    def test_network_state(self) -> None:
        instrument = Utg2062x()
        instrument.handle('SYST:COMM:LAN:IPAD "10.77.101.21"')
        self.assertEqual(instrument.handle("SYST:COMM:LAN:IPAD?"), ["10.77.101.21"])

    def test_manual_step_sweep_uses_vrms_and_load(self) -> None:
        instrument = Utg2062x()
        instrument.handle("CHAN1:LOAD 50")
        instrument.handle("CHAN1:AMPL:UNIT VRMS")
        instrument.handle("CHAN1:BASE:AMPL 1")
        instrument.handle("CHAN1:SWE:TYPE STEP")
        instrument.handle("CHAN1:SWE:FREQ:STAR 1000000")
        instrument.handle("CHAN1:SWE:FREQ:STOP 3000000")
        instrument.handle("CHAN1:SWE:STEPS 3")
        instrument.handle("CHAN1:MODE SWE")
        frequencies = []
        for _ in range(3):
            instrument.handle("CHAN1:SWE:TRIG")
            frequencies.append(instrument.handle("CHAN1:BASE:FREQ?")[0])
            self.assertEqual(instrument.handle("CHAN1:BASE:AMPL?"), ["1.000E+00"])
        self.assertEqual(frequencies, ["1.000E+06", "2.000E+06", "3.000E+06"])


if __name__ == "__main__":
    unittest.main()
