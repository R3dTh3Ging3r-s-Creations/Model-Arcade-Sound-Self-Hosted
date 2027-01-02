import json
import re
import subprocess
import sys
import unittest
from pathlib import Path


REPO = Path(__file__).resolve().parents[2]
STAGES = ("plan", "takes", "arrange", "review", "deliver")


class SoundscapeGuideTests(unittest.TestCase):
    def test_offline_guide_matches_registered_tools(self):
        key = "ezs1." + "1" * 32 + "." + "a" * 43
        messages = [
            {"id": "init", "method": "initialize", "params": {"protocolVersion": "2025-06-18"}},
            {"method": "notifications/initialized"},
            {"id": "list", "method": "tools/list"},
        ]
        cases = {"all": {}, **{stage: {"stage": stage} for stage in STAGES},
                 "bellwater": {"stage": "plan", "duration_seconds": 264, "clip_count": 298},
                 "limit": {"duration_seconds": 480, "clip_count": 64},
                 "long": {"duration_seconds": 481, "clip_count": 0},
                 "negative": {"clip_count": -1}, "boolean": {"duration_seconds": True},
                 "bad": {"stage": "unknown"}, "extra": {"stage": "plan", "other": 1}}
        for rid, args in cases.items():
            messages.append({"id": rid, "method": "tools/call",
                             "params": {"name": "soundscape_guide", "arguments": args}})
        proc = subprocess.run(
            [sys.executable, "-B", "-m", "experiments.studio_mcp"], cwd=REPO,
            env={"STUDIO_API_ORIGIN": "http://127.0.0.1:1", "STUDIO_API_KEY": key},
            input="".join(json.dumps({"jsonrpc": "2.0", **m}) + "\n" for m in messages),
            text=True, capture_output=True, timeout=10,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertEqual(proc.stderr, "")
        self.assertNotIn(key, proc.stdout)
        results = {}
        for reply in map(json.loads, proc.stdout.splitlines()):
            self.assertNotIn("error", reply)
            results[reply["id"]] = reply["result"]
        self.assertIn("soundscape_guide", results["init"]["instructions"])
        tools = {tool["name"]: tool for tool in results["list"]["tools"]}
        guide_tool = tools["soundscape_guide"]
        self.assertIs(guide_tool["annotations"]["readOnlyHint"], True)
        self.assertIs(guide_tool["annotations"]["destructiveHint"], False)
        schema = guide_tool["inputSchema"]
        self.assertEqual(schema["required"], [])
        self.assertCountEqual(schema["properties"]["stage"]["enum"], STAGES)

        def read(rid):
            self.assertFalse(results[rid].get("isError"))
            return json.loads(results[rid]["content"][0]["text"])["guide"]

        guide = read("all")
        self.assertCountEqual(guide, STAGES)
        mentioned = set()
        for stage, steps in guide.items():
            self.assertIsInstance(steps, list)
            self.assertTrue(steps)
            self.assertEqual(read(stage), {stage: steps})
            mentioned.update(re.findall(r"`([a-z][a-z0-9_]*)`", "\n".join(steps)))
        self.assertIn("64 audio clips total across all tracks", " ".join(guide["plan"]))
        self.assertIn("298 placements", " ".join(guide["plan"]))
        self.assertIn("stereo", " ".join(guide["review"]))
        self.assertIn("mono", " ".join(guide["review"]))
        self.assertIn("master_db=0", " ".join(guide["review"]))
        self.assertTrue(mentioned)
        self.assertEqual(mentioned - tools.keys(), set())
        # Cover optional single-take review and effects only where available.
        for name, tool in tools.items():
            fields = tool["inputSchema"]["properties"]
            if {"job_id", "start_ms", "duration_ms"} <= fields.keys() and "other_job_id" not in fields:
                self.assertIn(name, mentioned)
        def output(rid):
            return json.loads(results[rid]["content"][0]["text"])

        self.assertNotIn("budget", output("all"))
        self.assertEqual(read("bellwater"), read("plan"))
        self.assertEqual(output("bellwater")["budget"], {
            "duration_seconds": {"planned": 264, "within_limit": True, "over_by": 0},
            "clip_count": {"planned": 298, "within_limit": False, "over_by": 234},
        })
        self.assertTrue(all(s["within_limit"] for s in output("limit")["budget"].values()))
        self.assertEqual(output("long")["budget"]["duration_seconds"]["over_by"], 1)
        self.assertEqual(output("review")["audition"], {
            "passage_seconds": 30, "inline_seconds": 8, "inline_channels": 1,
            "inline_hz": 22050, "wav_channels": 2, "wav_hz": 44100,
        })
        for rid in ("bad", "extra", "negative", "boolean"):
            self.assertIs(results[rid]["isError"], True)


if __name__ == "__main__":
    unittest.main()
