import pathlib
import sys
import tempfile
import unittest

sys.path.insert(0, str(pathlib.Path(__file__).parent.parent / "tools"))
import dax2conf  # noqa: E402
from host import neutral, process, FREQ  # noqa: E402
import numpy as np  # noqa: E402

ROW = ",".join(["16"] * 20)

def make_xml(right=ROW):
    """Same structure as Dolby's files, with invented values."""
    zeros = ",".join("0" * 20)
    return f"""<device_data><constant>
<band_20_freq fs_48000="{','.join(map(str, FREQ))}"/>
<ieq_balanced target="{ROW}"/><array_20_zero target="{zeros}"/></constant>
<endpoint type="internal_speaker"><profile type="music">
<tuning-cp><ieq-enable value="1"/><ieq-amount value="8"/>
<ieq-bands-set preset="ieq_balanced"/><regulator-enable value="1"/>
<volmax-boost value="96"/></tuning-cp>
<tuning-vlldp><audio-optimizer-enable value="1"/>
<audio-optimizer-bands><ch_00 value="{ROW}"/><ch_01 value="{right}"/>
</audio-optimizer-bands>
<mb-compressor-enable value="1"/><mb-compressor-tuning><group_count value="3"/>
<band_group_0 value="5,-320,16384,10,20,0"/>
<band_group_1 value="11,-320,16384,10,20,0"/>
<band_group_2 value="20,-320,16384,10,20,0"/></mb-compressor-tuning>
<regulator-tuning><threshold_high preset="array_20_zero"/>
<isolated_band preset="array_20_zero"/></regulator-tuning>
</tuning-vlldp></profile></endpoint></device_data>"""


class Dax2Conf(unittest.TestCase):
    def read(self, text, **kw):
        with tempfile.NamedTemporaryFile("w", suffix=".xml") as fh:
            fh.write(text)
            fh.flush()
            return dax2conf.read_tuning(fh.name, **kw)

    def test_units(self):
        t = self.read(make_xml())
        self.assertEqual(t["eq"], [1.0] * 20)
        self.assertEqual(t["pregain"], 6)
        self.assertEqual(t["ieq_amount"], 0.5)
        self.assertEqual(t["mb_threshold"], [-20] * 3)
        self.assertAlmostEqual(t["mb_slope"][0], 0.5, places=3)

    def test_missing_profile(self):
        with self.assertRaises(dax2conf.TuningError):
            self.read(make_xml(), profile="nope")

    def test_wrong_band_count(self):
        with self.assertRaises(dax2conf.TuningError):
            self.read(make_xml(right="1,2,3"))

    def test_every_control_exists_in_the_plugin(self):
        # PipeWire only warns about unknown names, so a typo would be silent.
        ctl = dax2conf.controls(self.read(make_xml()))
        self.assertEqual(set(neutral()) - set(ctl), set())
        process(np.zeros((512, 2)), ctl)

    def test_render_targets_sink(self):
        text = dax2conf.render(self.read(make_xml()), "alsa_output.x")
        self.assertIn('filter.smart.target = { node.name = "alsa_output.x" }', text)
        self.assertEqual(text.count("{"), text.count("}"))


if __name__ == "__main__":
    unittest.main()
