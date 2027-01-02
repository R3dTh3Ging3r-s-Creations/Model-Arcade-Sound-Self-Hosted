# Soundscape field guide for agents

Call `soundscape_guide` with `{}` at the start of a scene. The guide runs locally in the MCP adapter. It reads no projects, starts no jobs and uses no extra grants. For one part, pass `{"stage":"review"}`. The stages are `plan`, `takes`, `arrange`, `review` and `deliver`.

## Check the plan before generating

Try [Bellwater](BELLWATER.md) as a budget check. Send these arguments to `soundscape_guide`.

```json
{"stage":"plan","duration_seconds":264,"clip_count":298}
```

The **4:24 duration fits** the eight-minute timeline. **298 placements exceed the 64-clip limit by 234**. A clip is one use of a piece of audio, even if another clip plays the same source. The limit covers all tracks combined. Instrument notes have their own budget. The tool checks the supplied counts independently. It cannot see your actual project, storage, grants or installed engines.

Bellwater used 77 sources. Counting clip starts per scene gives 56, 90, 83 and 69. Even one project per scene would leave three over budget. For dense scenes, print separate beds, water and close effects as submixes. Keep the editable revisions, start offsets and tail lengths. Place the prints in a final project and keep changing elements like the score separate. A submix still costs one placement. Trim overlapping room tails by ear.

Use `list_models` to check modes and durations. With Composer access, check `composer_status` and `composer_list` for engines, limits, available instruments and kept audio. Composer needs `composer:write` and `artifact:download`. Imports and keeping mixes also need `library:write`. A Composer import takes mono or stereo PCM16 WAV at 8–48 kHz, up to 240 seconds and within the configured upload limit. Split a longer print and convert a copy, preserving the original.

## Build one believable action

Start with the listener. In the rowboat you hear the oarlock through the hull before the blade hits the water. Listen to [the first strokes](https://youtu.be/qyRpSLv6H38?t=60). Try making just one stroke work in an eight-second sketch.

1. **Isolate the sound that went wrong.** A combined rowing take tied the splash to a squeak. The second prompt asked for “Kayak paddle dipping into water repeatedly. Close splashes and water dripping from a paddle.” For a model with negative prompts, exclude voices, birds, animals, music and creaking. Keep the best splashes from either version.
2. **Keep alternatives.** Use `generate_recipe` on a suitable renderer, poll `get_job_status` and audition `download_wav`. Change the idempotency key for a new take. Repeat an identical submission with its original key only if the response was lost. Keep the exact audio along with prompt and settings.
3. **Place by ear.** Use the `take_id` from `save_to_library` on a job your integration submitted, or choose an eligible asset in `composer_list`. Create a project with `composer_create`, then use `composer_add_audio` or `composer_edit`. The Current Project collection holds files for export. Composer stores timing.

The built-in synth recognizes keywords like “rain” and “metal bell”. Use an appropriate installed renderer or `composer_import_audio` with an authorized recording for detailed water sounds.

Set a fixed tempo of 120 BPM in 4/4 and allow at least four bars. The example uses 480 ticks per quarter, or 960 ticks per second at this tempo. Clip starts are ticks. Source offsets and durations are milliseconds. Use the saved tempo map when tempo changes.

| Event | Time | Start tick | Listen for |
| --- | ---: | ---: | --- |
| Wood against oarlock | 3.75 s | 3600 | A small knock ahead of the blade |
| Hull | 3.76 s | 3610 | A creak that carries through the splash |
| Paddle | 4.00 s | 3840 | A close catch on one side |
| Wake | 4.41 s | 4234 | A softer response on the other side |
| Spray | 5.14 s | 4934 | The blade lifting clear |
| Optional drip | 5.65 s | 5424 | One late drop, then room for the next stroke |

For a first A/B, turn mastering off in this sketch, use `master_db: 0` and leave enough headroom on both versions. Lower just the wake by 8 dB and replay the same eight seconds. Listen for a smaller response on the opposite side of the boat. If either version hits the ceiling, Sound can rescale the entire mix, including the wood before the wake. Lower the shared gain and compare again.

Vary the gaps, swap sides and skip some drips. Use separate tracks for different pan positions. Keep a quiet bed running through cuts. Listen with the music muted before adding a short instrumental reply. A pitch edit keeps the original duration. Varispeed and continuously moving pans need separate processing.

Read the latest `composer_get` before editing. Each supplied array replaces that whole lane. Preserve other clips and note the revision before and after the change. Reload after a conflict. Keep the cue, time, source, fault, change and verdict together.

## Hear the change

| Question | How to check |
| --- | --- |
| Did the edit work alone? | Use `composer_preview_clip` or solo a track. Then check the same seconds in context. |
| What will an agent receive? | Pass `project_id`, `revision`, `start_tick: 0`, `end_tick: 7680` and `listen: true` to `composer_render` at the tempo above. The client saves a stereo 44.1 kHz WAV and returns a mono 22.05 kHz listening copy for audio-capable hosts. Inline audio is limited to **8 seconds**. Omit `listen` for a passage up to **30 seconds**. |
| Did an earlier version work better? | Keep the same lead-in. For the earlier track in today’s mix, include `track_id`, `source_revision` and `solo: false` in the passage request. Compare at matched level. Change one cause, then repeat. |
| Does a sound move convincingly? | Use the stereo file. Compare with a mono fold. If the host can only read text, give the user a timestamped listening check. Label machine observations and state what remains unheard. |
| Does the final print hold up? | Render without tick bounds. Short previews can change release tails and mastering. Check the whole print for gaps, repeats, speech, noise, clipped attacks and abrupt ends. Listen through every transition and compare with the score muted. |

On a machine with the checkout and two full stereo PCM16 prints at the same rate, this makes a level-matched A/B of the same interval. Use an unused output name.

```sh
python3 scripts/composer/audition.py previous.wav --compare current.wav --start 0 --length 8 -o stroke-ab.wav
```

## Deliver a mix another agent can revise

Use `composer_analyze` on the final revision with and without mastering. Record loudness, true peak and duration. Check the actual delivered encode. Use `composer_keep_mix` for a retained copy if authorized. Track and bus stems bypass mastering. Check alignment and the summed result before describing stems as reconstructing the master.

Hand off the master, requested alternates, credits, source and revision IDs, cue sheet and any external processing. Include time ranges reviewed, changes kept or reverted, and outstanding listening questions. A successful render or a plausible caption alone cannot establish that the illusion works.
