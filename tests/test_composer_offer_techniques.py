"""Downloaded playing techniques keep their own recordings and install receipts."""

import json
import unittest

from studio import composer_market
from studio.composer_offers import OFFERS, ScaleOffer
from studio.composer_performance import FAMILY


class OfferTechniques(unittest.TestCase):
    def test_start_frames_are_optional_and_legacy_receipts_omit_them(self):
        for key, offer in OFFERS.items():
            if isinstance(offer, ScaleOffer):
                continue
            rows = json.loads(composer_market._receipt(key))["samples"]
            regions = [
                line
                for line in composer_market._map(offer, offer.samples).decode().splitlines()
                if line.startswith("<region>")
            ]
            for sample, entry, region in zip(offer.samples, rows, regions, strict=True):
                with self.subTest(instrument=key, pitch=sample.pitch):
                    self.assertIs(type(sample.offset), int)
                    self.assertGreaterEqual(sample.offset, 0)
                    settings = dict(token.split("=", 1) for token in region.split()[1:])
                    if sample.offset:
                        self.assertEqual(entry["offset"], sample.offset)
                        self.assertEqual(int(settings["offset"]), sample.offset)
                        self.assertGreater(float(settings["ampeg_attack"]), 0)
                    else:
                        # Existing installations are verified against the exact original receipt and map.
                        self.assertNotIn("offset", entry)
                        self.assertNotIn("offset", settings)
                        self.assertNotIn("ampeg_attack", settings)

    def test_techniques_have_distinct_recordings_across_the_same_register(self):
        checked = set()
        for key, offer in OFFERS.items():
            if key not in FAMILY:
                continue
            family = frozenset(FAMILY[key].values())
            if family in checked:
                continue
            checked.add(family)
            with self.subTest(instrument=key):
                recordings = set()
                for alternative in family:
                    voice = OFFERS[alternative]
                    self.assertEqual(voice.program, offer.program)
                    self.assertEqual(voice.samples[0].low, offer.samples[0].low)
                    self.assertEqual(voice.samples[-1].high, offer.samples[-1].high)
                    hashes = {sample.sha256 for sample in voice.samples}
                    self.assertTrue(hashes.isdisjoint(recordings))
                    recordings.update(hashes)
        self.assertIn(frozenset(("vcsl_vibes_soft", "vcsl_vibes_hard", "vcsl_vibes_bowed")), checked)
