"""The Iowa scales include multiple recorded bows, each positioned within one file."""

from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import io
import json
import wave

from studio import composer_market as market
from studio import composer_performance as performance
from studio.composer import ScoreError, new_track
from studio.composer_offers import OFFERS, ScaleOffer


class OrchestraTests(TestCase):
    def test_each_dynamic_covers_the_range_and_uses_complete_pairs(self):
        offers = {k: o for k, o in OFFERS.items() if isinstance(o, ScaleOffer)}
        self.assertEqual(set(offers), {"iowa_violin", "iowa_cello", "iowa_horn", "iowa_oboe"})
        for key, offer in offers.items():
            with self.subTest(key=key):
                voice = market.voice(key, False)
                self.assertIn("Iowa MIS", voice["license"])
                self.assertEqual(voice["source"], offer.source)
                self.assertIn("connect", performance.phrasings(key))
                self.assertIn("Iowa MIS", json.loads(market._receipt(key))["license"])
                self.assertLessEqual(len(offer.samples), 64)
                regions = {}
                for sample in offer.samples:
                    self.assertRegex(sample.sha256, r"^[a-f0-9]{64}$")
                    self.assertRegex(sample.wav_sha256, r"^[a-f0-9]{64}$")
                    self.assertNotEqual(sample.sha256, sample.wav_sha256)
                    self.assertTrue(0 < sample.wav_bytes < sample.size <= 32 * market.MIB)
                    for cut in sample.cuts:
                        self.assertTrue(0 <= cut.offset < cut.end < (sample.wav_bytes - 44) // 2)
                        self.assertLessEqual(abs(cut.tune), 60)
                        self.assertGreater(cut.end - cut.offset, 22050)
                        for pitch in range(cut.low, cut.high + 1):
                            pair = regions.setdefault((pitch, sample.dynamic), {})
                            self.assertNotIn(cut.alternate, pair)
                            pair[cut.alternate] = sample.path
                self.assertEqual(
                    set(regions),
                    {(n, d) for n in range(voice["low"], voice["high"] + 1) for d in ("pp", "mf", "ff")},
                )
                for pair in regions.values():
                    self.assertIn(set(pair), ({0}, {1, 2}))
                    if 2 in pair:
                        self.assertNotEqual(pair[1].split(".sul")[1][0], pair[2].split(".sul")[1][0])
                mapped = market._map(offer, offer.samples)
                self.assertIn(b"xfin_lovel=", mapped)
                self.assertIn(b"xfout_hivel=", mapped)
                self.assertEqual(b"seq_position=2" in mapped, offer.category == "Strings")
                preview = market._map(offer, [market._middle(offer)])
                self.assertEqual(preview.count(b"<region>"), 1)
                self.assertNotIn(b"seq_position=", preview)

    def test_only_pinned_iowa_samples_are_fetched_and_rewrapped(self):
        offer = OFFERS["iowa_horn"]
        sample = market._middle(offer)
        raw = bytes.fromhex(
            "464f524d0000003241494646434f4d4d000000120001000000020010400eac4400000000000053534e440000000c000000000000000000028001"
        )

        def response():
            answer = io.BytesIO(raw)
            answer.status = 200
            answer.getheader = lambda _: None
            return answer

        pcm = b"\x02\x00\x01\x80"
        out = io.BytesIO()
        with wave.open(out, "wb") as w:
            w.setparams((1, 2, 44100, 0, "NONE", "not compressed"))
            w.writeframes(pcm)
        sample = sample._replace(
            size=len(raw),
            sha256=sha256(raw).hexdigest(),
            wav_bytes=48,
            wav_sha256=sha256(out.getvalue()).hexdigest(),
        )
        with TemporaryDirectory() as d, patch.object(market, "HTTPSConnection") as http:
            conn = http.return_value
            conn.getresponse.side_effect = response
            market._download(offer, sample, Path(d) / "note.wav", float("inf"))
            http.assert_called_once_with("theremin.music.uiowa.edu", timeout=12)
            self.assertTrue(conn.request.call_args.args[1].startswith("/sound%20files/MIS/"))
            self.assertEqual((Path(d) / "note.wav").read_bytes(), out.getvalue())
            for i, attrs in enumerate(
                [
                    {"sha256": "0" * 64},
                    {"wav_sha256": "0" * 64},
                    {"path": "../untrusted.aiff"},
                ]
            ):
                with self.assertRaises(ScoreError):
                    market._download(offer, sample._replace(**attrs), Path(d) / str(i), float("inf"))
            self.assertEqual(http.call_count, 3)

    def test_native_marcato_uses_its_own_bow_and_preserves_note_lengths(self):
        track = new_track("voice", "Voice", "bigcat_cello")
        track["notes"] = [
            dict(pitch=55, start=i * 480, velocity=74, length=410, articulation=g)
            for i, g in enumerate(("marcato", "marcato_bow", "slur"))
        ]
        plain, native, slur = performance.voices(track, 1440)
        self.assertTrue(native["marcato_bow"])
        self.assertEqual(native["notes"][0]["length"], 410)
        self.assertLess(plain["notes"][0]["length"], 410)
        self.assertFalse(slur["marcato_bow"])
        self.assertTrue(slur["native_legato"])
        self.assertIsNone(performance.patch_for("violin", "marcato_bow"))
