"""Standard MIDI import into a score, independent of browser or sampler."""

from base64 import b64encode
from pathlib import Path
import shutil
import struct
import subprocess
import tempfile
import unittest

from studio.composer import ScoreError, command, quartet
from studio.composer_audio import midi
from studio.composer_midi import parse_midi
from studio.queue import Store


END = b"\0\xff\x2f\0"
NOTE = b"\0\x90\x3c\x60\x83\x60\x80\x3c\0"


def smf(*chunks, fmt=0, ppq=480):
    head = struct.pack(">4sIHHH", b"MThd", 6, fmt, len(chunks), ppq)
    return head + b"".join(b"MTrk" + len(t).to_bytes(4, "big") + t for t in chunks)


class MidiImport(unittest.TestCase):
    def test_lanterns_export_preserves_every_performance_event(self):
        timing = dict(bpm=96, beats=4, unit=4, bars=8)
        original = quartet()
        score = parse_midi(midi(dict(timing, tracks=original)))
        self.assertEqual({k: score[k] for k in timing}, timing)
        self.assertEqual(len(score["tracks"]), 4)
        for before, after in zip(original, score["tracks"], strict=True):
            self.assertEqual(before["instrument"], after["instrument"])
            self.assertEqual(before["name"], after["name"])
            self.assertCountEqual(before["notes"], after["notes"])

    def test_type_zero_channels_running_status_zero_velocity_and_scaling(self):
        # Two cello notes and a kick in the same chunk. Three eighth notes per bar.
        chunk = bytes.fromhex(
            "00 ff 58 04 03 03 18 08 00 c0 2a 00 90 3c 60 00 40 65 00 99 24 61 "
            "60 89 24 00 00 90 3c 00 60 40 00 00 ff 2f 00"
        )
        score = parse_midi(smf(chunk, ppq=96))
        self.assertEqual((score["bpm"], score["beats"], score["unit"], score["bars"]), (120, 3, 8, 2))
        cello, drums = score["tracks"]
        self.assertEqual((cello["instrument"], drums["instrument"]), ("cello", "drums"))
        self.assertNotEqual(cello["id"], drums["id"])
        self.assertEqual(
            cello["notes"],
            [
                dict(pitch=60, velocity=96, start=0, length=480),
                dict(pitch=64, velocity=101, start=0, length=960),
            ],
        )
        self.assertEqual(drums["notes"], [dict(pitch=36, velocity=97, start=0, length=480)])

    def test_invalid_or_ambiguous_input_fails_without_saving(self):
        tempo = bytes.fromhex("00 ff 51 03 07 a1 20")
        bad = [
            b"not a MIDI file",
            smf(NOTE + END)[:-1],
            smf(NOTE + END) + b"extra",
            smf(NOTE),
            smf(NOTE + END, fmt=2),
            smf(NOTE + END, ppq=0),
            smf(NOTE + END, ppq=0xE728),
            smf(END, END),
            smf(END),
            smf(NOTE + END, *[END] * 65, fmt=1),
            smf(NOTE + END + b"trailing"),
            smf(b"\0\x90\x3c\x60" + END),
            smf(b"\0\x90\x3c\x60" + NOTE + END),
            smf(b"\0\x80\x3c\0" + END),
            smf(b"\x80" * 4 + NOTE + END),
            smf(b"\0\x90\x80\x40" + END),
            smf(NOTE * 8193 + END),
            smf(b"\0\xe0\0\x40" * 65536 + NOTE + END),
            smf(b"\0\xff\x03\xff\xff\xff\x7f" + NOTE + END),
            smf(b"\0\xb0\x40\x7f" + NOTE + END),
            smf(NOTE + b"\0\xc0\x2a" + END),
            smf(b"\0\xd0\x40" + NOTE + END),
            smf(b"\0\xf0\x01\xf7" + NOTE + END),
            smf(tempo + NOTE + tempo[:-1] + b"\x21" + END),
            smf(NOTE + b"\0\xff\x58\x04\x03\x02\x18\x08" + END),
            smf(NOTE + b"\xff\xff\xff\x7f\xff\x2f\0"),
            b"X" * 375001,
        ]
        for i, data in enumerate(bad):
            with self.subTest(i=i), self.assertRaises(ScoreError) as error:
                parse_midi(data)
            self.assertEqual(error.exception.status, 400)
        with tempfile.TemporaryDirectory() as tmp:
            store = Store(Path(tmp) / "catalog.sqlite")
            for encoded in ("???", b64encode(bad[1]).decode("ascii")):
                with self.assertRaises(ScoreError):
                    command(
                        store, "member", "MCP", dict(action="import_midi", title="Bad", midi_base64=encoded)
                    )
            self.assertEqual(command(store, "member", "MCP", {"action": "list"})["projects"], [])

    def test_independent_tonejs_file(self):
        node = shutil.which("node")
        if (
            not node
            or subprocess.run(
                [node, "-e", "require.resolve('@tonejs/midi')"], capture_output=True, timeout=10
            ).returncode
        ):
            self.skipTest("Provide @tonejs/midi via NODE_PATH for independent MIDI checks.")
        script = """
            const {Midi} = require('@tonejs/midi');
            const m = new Midi();
            m.header.setTempo(106);
            m.header.timeSignatures = [{ticks: 0, timeSignature: [6, 8]}];
            m.header.update();
            const t = m.addTrack();
            t.name = 'Oboe';
            t.channel = 4;
            t.instrument.number = 68;
            t.addNote({midi: 73, ticks: 240, durationTicks: 720, velocity: 99/127});
            process.stdout.write(Buffer.from(m.toArray()));
        """
        data = subprocess.check_output([node, "-e", script], timeout=10)
        score = parse_midi(data)
        self.assertEqual((score["bpm"], score["beats"], score["unit"], score["bars"]), (106, 6, 8, 1))
        (oboe,) = score["tracks"]
        self.assertEqual((oboe["name"], oboe["instrument"]), ("Oboe", "oboe"))
        self.assertEqual(oboe["notes"], [dict(start=240, pitch=73, length=720, velocity=99)])
