import ast
import contextlib
import io
import json
import pathlib
import re
import sys
import tempfile
import unittest
from types import SimpleNamespace

import numpy as np

ROOT = pathlib.Path(__file__).parent.parent
sys.path.insert(0, str(ROOT))
from host import FREQ, neutral, process  # noqa: E402
from vivobook_sound import engine, hearing, i18n, surround_test, tuning  # noqa: E402

ROW = ",".join(["16"] * 20)


def make_xml(right=ROW, skip=None):
    """Same structure as Dolby's files, with invented values."""
    profile = f"""
<tuning-cp><ieq-enable value="1"/><ieq-amount value="8"/>
<ieq-bands-set preset="ieq_balanced"/><regulator-enable value="1"/>
<volmax-boost value="96"/><surround-boost value="96"/>
<surround-decoder-enable value="1"/><virtualizer-front-speaker-angle value="10"/>
<dialog-enhancer-enable value="1"/><dialog-enhancer-amount value="8"/>
<volume-leveler-enable value="1"/><volume-leveler-amount value="5"/>
<volume-leveler-out-target value="-320"/></tuning-cp>
<tuning-vlldp><audio-optimizer-enable value="1"/>
<audio-optimizer-bands><ch_00 value="{ROW}"/><ch_01 value="{right}"/>
</audio-optimizer-bands>
<mb-compressor-enable value="1"/><mb-compressor-tuning><group_count value="3"/>
<band_group_0 value="5,-320,16384,10,20,0"/>
<band_group_1 value="11,-320,16384,10,20,0"/>
<band_group_2 value="20,-320,16384,10,20,0"/></mb-compressor-tuning>
<regulator-tuning><threshold_high preset="array_20_zero"/>
<isolated_band preset="array_20_zero"/></regulator-tuning></tuning-vlldp>"""
    profiles = "".join(f'<profile type="{p}">{profile}</profile>'
                       for p in tuning.PROFILES.values() if p != skip)
    return f"""<device_data><constant>
<band_20_freq fs_48000="{','.join(map(str, FREQ))}"/>
<ieq_detailed target="{ROW}"/><ieq_balanced target="{ROW}"/>
<ieq_warm target="{ROW}"/><array_20_zero target="{','.join('0' * 20)}"/></constant>
<endpoint type="internal_speaker">{profiles}</endpoint></device_data>"""


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = pathlib.Path(tmp.name)
        self.state = self.dir / "state.json"

    def read(self, text):
        path = self.dir / "tuning.xml"
        path.write_text(text)
        return tuning.read(path)

    def settings(self):
        return engine.Settings(self.read(make_xml()), self.state)


class Tuning(Base):
    def test_units(self):
        p = self.read(make_xml())["profiles"]["movie"]
        self.assertEqual(p["eq"], [1.0] * 20)
        self.assertEqual((p["pregain"], p["surround_boost"]), (6, 6))
        self.assertEqual(p["level_target"], -20)
        self.assertEqual(p["mb_threshold"], [-20] * 3)
        self.assertAlmostEqual(p["mb_slope"][0], 0.5, places=3)
        self.assertEqual(p["defaults"]["dialog_amount"], 0.5)
        self.assertEqual(p["defaults"]["ieq"], "balanced")

    def test_bad_files_are_reported(self):
        for text in ("not xml", "<a/>", make_xml(right="1,2,3"),
                     make_xml(right="x"), make_xml(skip="movie")):
            with self.assertRaises(tuning.TuningError):
                self.read(text)


class Neutral(Base):
    """Laptops without a tuning from the manufacturer."""

    def neutral(self, profile):
        s = engine.Settings(tuning.load(self.dir / "missing.xml"), self.state)
        s.general["profile"] = profile
        return s

    def test_same_structure_as_a_real_one(self):
        def shape(value):
            if isinstance(value, dict):
                return {k: shape(v) for k, v in value.items()}
            return len(value) if isinstance(value, list) else None
        self.assertEqual(shape(tuning.load(self.dir / "missing.xml")),
                         shape(self.read(make_xml())))

    def test_damaged_file_does_not_stop_the_program(self):
        path = self.dir / "bad.xml"
        path.write_text("not xml")
        with contextlib.redirect_stderr(io.StringIO()) as err:
            self.assertTrue(tuning.load(path)["neutral"])
        self.assertIn("neutral", err.getvalue())

    def test_internal_speakers_are_not_pushed(self):
        # Without effects the sound must come out as it went in, on any output.
        rng = np.random.default_rng(2)
        x = np.repeat(rng.normal(0, 0.05, (48000, 1)), 2, axis=1)
        s = self.neutral("custom")
        for output in (0, 1, 2):
            y, lat = process(x, {**s.controls(), "Output": output})
            np.testing.assert_allclose(y[lat + 4096:40000], x[4096:40000 - lat],
                                       atol=2e-3)

    def test_every_profile_stays_below_full_scale(self):
        rng = np.random.default_rng(3)
        x = np.clip(rng.normal(0, 0.35, (96000, 2)), -1, 1)
        for profile in tuning.PROFILES:
            for output in (0, 1, 2):
                y, _ = process(x, {**self.neutral(profile).controls(),
                                   "Output": output})
                self.assertLess(np.abs(y).max(), 1, profile)

    def test_smart_equalizer_names_describe_the_sound(self):
        ieq = tuning.load(self.dir / "missing.xml")["ieq"]
        tilt = {name: np.mean(c[12:17]) - np.mean(c[:4]) for name, c in ieq.items()}
        self.assertGreater(tilt["detailed"], tilt["balanced"] + 2)
        self.assertLess(tilt["warm"], tilt["balanced"] - 2)


class Hearing(unittest.TestCase):
    def test_contour_passes_through_1khz(self):
        for phon in (40, 60, 80):
            self.assertAlmostEqual(hearing.contour(phon)[17], phon, delta=0.1)

    def test_known_point_of_the_standard(self):
        # ISO 226:2003, 40 phon at 100 Hz: 64.4 dB
        self.assertAlmostEqual(hearing.contour(40)[7], 64.4, delta=0.1)

    def test_bass_needs_more_compensation_than_mids(self):
        s = hearing.loudness_slopes(FREQ)
        self.assertGreater(s[0], s[1])
        self.assertGreater(s[1], 0.15)
        self.assertLess(max(s[6:9]), 0.05)


class Settings(Base):
    def test_every_control_exists_in_the_plugin(self):
        # PipeWire only warns about unknown names, so a typo would be silent.
        ctl = self.settings().controls()
        self.assertEqual(set(neutral()) - set(ctl), set())
        process(np.zeros((512, 2)), ctl)

    def test_changes_belong_to_their_profile_and_survive(self):
        s = self.settings()
        s.set("geq", [3.0] + [0.0] * 9)
        s.general["profile"] = "movie"
        self.assertFalse(s.modified())
        s.set("surround", False)
        s.save()
        s = self.settings()
        self.assertEqual(s.profile, "movie")
        self.assertEqual(s.controls()["Surround"], 0)
        s.general["profile"] = "music"
        self.assertEqual(s.current()["geq"][0], 3.0)
        s.reset()
        self.assertEqual(s.current()["geq"], [0.0] * 10)

    def test_setting_the_default_is_not_a_change(self):
        s = self.settings()
        s.set("dialog", False)
        s.set("dialog", True)
        self.assertFalse(s.modified())

    def test_current_is_a_copy(self):
        s = self.settings()
        s.current()["geq"][0] = 9
        self.assertEqual(s.current()["geq"][0], 0)

    def test_corrupt_state_falls_back(self):
        for text in ("{", "[]", '{"profiles": 3}', json.dumps({
                "profile": "nope", "enabled": "yes", "profiles": {
                    "music": {"geq": [99] * 10, "ieq": "x", "dialog": 1,
                              "surround_amount": 7, "junk": 1}}})):
            self.state.write_text(text)
            s = self.settings()
            self.assertEqual(s.profile, "music")
            self.assertIs(s.general["enabled"], True)
            self.assertFalse(s.modified())

    def test_output_choices_are_checked(self):
        for stored, kept in (({"a": "off"}, {"a": "off"}), ({"a": "loud"}, {}),
                             (["a"], {})):
            self.state.write_text(json.dumps({"outputs": stored}))
            self.assertEqual(self.settings().general["outputs"], kept)
        self.assertEqual(engine.GENERAL["outputs"], {})

    def test_equalizer_reaches_the_engine_bands(self):
        s = self.settings()
        s.set("geq", [0, 0, 0, 0, 6.0, 0, 0, 0, 0, 0])
        c = s.controls()
        self.assertEqual(c[f"User {FREQ.index(1031) + 1}"], 6)
        self.assertTrue(0 < c[f"User {FREQ.index(1313) + 1}"] < 6)

    def test_render(self):
        text = engine.render(self.settings().controls(), "alsa_output.x")
        self.assertIn('filter.smart.target = { node.name = "alsa_output.x" }', text)
        self.assertEqual(text.count("{"), text.count("}"))


class Live(unittest.TestCase):
    def test_only_changes_are_sent(self):
        calls = []
        dump = json.dumps([{"id": 7, "info": {"props": {
            "node.name": engine.FILTER_NODE}, "params": {"Props": [
                {"params": ["tuning:Enabled", 1.0]}]}}}])

        def run(cmd, **_):
            calls.append(cmd)
            return SimpleNamespace(stdout=dump if cmd[0] == "pw-dump" else "")

        live = engine.Live(run)
        self.assertEqual(live.find(), (7, {"Enabled": 1.0}, None))
        calls.clear()
        live.push({"A": 1.0, "B 1": 2.0})
        live.push({"A": 1.0, "B 1": 3.0})
        live.push({"A": 1.0, "B 1": 3.0})
        sent = [c for c in calls if c[0] == "pw-cli"]
        self.assertEqual(len(sent), 2)
        self.assertEqual(sent[1][-1], '{ params = [ "tuning:B 1" 3.0 ] }')

    def test_output_reported_by_wireplumber(self):
        dump = json.dumps([
            {"id": 3, "metadata": [
                {"subject": 7, "key": "filter.smart.disabled", "value": False},
                {"subject": 7, "key": "speaker-tuning.output",
                 "value": {"kind": "headphones"}}]},
            {"id": 7, "info": {"props": {"node.name": engine.FILTER_NODE}}}])
        live = engine.Live(lambda *a, **k: SimpleNamespace(stdout=dump))
        self.assertEqual(live.find()[2], {"kind": "headphones"})

    def test_missing_filter(self):
        live = engine.Live(lambda *a, **k: SimpleNamespace(stdout="[]"))
        with self.assertRaises(engine.EngineError):
            live.push({"A": 1})


class Languages(unittest.TestCase):
    SOURCE = pathlib.Path(engine.__file__).parent

    def used(self):
        """Every text the window passes to _()."""
        found = {name for name, _ in surround_test.POSITIONS}
        for node in ast.walk(ast.parse((self.SOURCE / "app.py").read_text())):
            if (isinstance(node, ast.Call) and getattr(node.func, "id", "") == "_"
                    and isinstance(node.args[0], ast.Constant)):
                found.add(node.args[0].value)
        return found

    def test_every_text_is_translated(self):
        files = sorted(i18n.FOLDER.glob("*.po"))
        self.assertLessEqual({"de", "es", "fr", "pt"}, {f.stem for f in files})
        for file in files:
            messages = i18n.read(file)
            self.assertEqual(set(messages), self.used(), file.stem)
            for source, text in messages.items():
                self.assertTrue(text, source)
                self.assertEqual(re.findall(r"{\w+}", text),
                                 re.findall(r"{\w+}", source))

    def test_choice_follows_the_desktop(self):
        for names, expected in (
                (["es_EC.UTF-8", "es_EC", "es", "C"], "es"),
                (["pt_PT.UTF-8", "pt", "C"], "pt"), (["de_AT@euro", "C"], "de"),
                (["en_US.UTF-8", "en", "C"], "en"), (["it_IT", "it", "C"], "en"),
                (["ca_ES", "ca", "fr", "C"], "fr"), (["en_GB", "es", "C"], "en"),
                (["C"], "en")):
            self.assertEqual(i18n.choose(names), expected, names)


if __name__ == "__main__":
    unittest.main()
