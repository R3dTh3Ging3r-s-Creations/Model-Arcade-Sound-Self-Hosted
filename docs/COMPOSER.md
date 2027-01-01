# Model Arcade Composer

Start [Sound](../README.md#first-take) and enter the browser token under **Local access**. Studio and Composer share the server, catalog and audio files. A fresh tab requires entering the token again.

## Sampled playback

MIDI editing and export work without downloaded sound banks. For sampled keyboard, playback and mixdown, install FluidSynth, a General MIDI SoundFont, NumPy and SciPy. On Debian or Ubuntu with system Python, try the following commands.

```sh
sudo apt install ffmpeg fluidsynth fluid-soundfont-gm python3-numpy python3-scipy
export SOUND_COMPOSER_FLUID=/usr/bin/fluidsynth
export SOUND_COMPOSER_BANK=/usr/share/sounds/sf2/FluidR3_GM.sf2
test -x "$SOUND_COMPOSER_FLUID" && test -r "$SOUND_COMPOSER_BANK"
python3 -c 'import numpy, scipy'
python3 launch.py
```

The two paths shown are defaults. For a virtual environment, install NumPy and SciPy in that interpreter. If your distribution places the bank elsewhere, supply its absolute path. Mastering uses `/usr/bin/ffmpeg` with `ebur128`, `acompressor` and `alimiter`. For clip pitch changes, verify the Rubber Band filter with `ffmpeg -h filter=rubberband`. Check **Profile → Studio administration → Audio tools**, then play the quartet and export a short stem to verify playback. The separate production renderer check covers generation engines.

For the downloadable library, [build sfizz and the base instruments](COMPOSER_SFZ.md). Set `SOUND_COMPOSER_SFZ` before launching Sound. This enables the SFZ renderer and [43 download choices](COMPOSER_SOURCES.md). Open **Library → Instruments**, check a voice's size and terms, preview it and install it. Recordings come from their original hosts on demand. The other [operator-installed banks](COMPOSER_INSTRUMENTS.md) are optional. Back them up separately if outside the Sound data directory.

## Write and record

1. Open **Lanterns at Low Tide**. Listen to the eight-bar quartet. Select cello and play the part on its own. The selected part drives the inspector, piano roll and keyboard.
2. Edit a note's pitch, length or velocity. Try a different articulation. For a connected string line, select a phrase and use **Shape phrase → Apply & compare**. Judge the result against the same passage in context.
3. Set tempo, meter and playhead. Use **USB MIDI** in a browser that supports Web MIDI or play the on-screen keys. Select **Overdub** to add a line. Record, stop, inspect the notes and adjust timing. Keyboard previews use compact samples. Use a printed WAV to judge the full instrument.
4. Add another part or open a larger orchestral template. Import a MIDI file to make a separate editable score. Add retained music, vocals or an original recording in [Audio Editor](COMPOSER_EDITOR.md). Keep the source intact and save clip edits as revisions.

## Play The Light We Leave On

Choose **New → Start with** in Composer. Each option starts its own editable copy. The corresponding boolean on `composer_list` reports whether a template is ready. Use the same ID as the `template` in `composer_create`.

| Performance | ID | Parts | Sound |
| --- | --- | ---: | --- |
| Original | `light` | 15 | Original orchestration |
| Chamber | `light_chamber` | 20 | Soloists and string sections |
| Rephrased | `light_rephrased` | 20 | Revised bow, breath and expression curves |
| At the Door | `light_at_the_door` | 22 | Four Iowa players answer the original soloists |

For Rephrased, set up sampled playback, the [sfizz base](COMPOSER_SFZ.md) and the [VSCO and Salamander packs](COMPOSER_INSTRUMENTS.md#provisioning). To unlock At the Door, search **Iowa** in **Library → Instruments**. Install cello, horn, violin and oboe, about 446 MiB in total. Reload Composer after an MCP installation. These voices need no additional server or model.

Rephrased and At the Door have the same 3,479 pitches, starts and lengths. Compare the cello at 3:03 and the horn at 4:03. The first full export can take several minutes on a CPU. For quick comparisons, print a few bars. Keep the [piano credit](COMPOSER_INSTRUMENTS.md#source-and-credit) with distributed recordings of these performances.

![The 22 editable parts of At the Door in Composer](at-the-door.png)

## Mix, compare and export

Use **Mix & Master** to adjust gain, pan, EQ, sends and bus routing. Use automation to bring a part forward only where it needs to lead. Compare the master with the unprocessed mix and check peaks. Export a part or stereo mix for its recorded sound. Choose MIDI for the notes and timing.

**History** can audition an earlier part against the other tracks in the current arrangement. Undo creates a revision. A stale editor must reload the current revision before writing. A prior version needs its original instruments to reproduce its sound.

## Work on the same score from MCP

Create a [Composer key and client configuration](COMPOSER_STORAGE.md).

1. Call `composer_status`, then `composer_list`. Choose an existing `project_id`.
2. Call `composer_get` and keep its revision. Use `composer_render` with the project ID, revision, `track_id` and optionally both `start_tick` and `end_tick` for a passage of up to 30 seconds. For passages up to eight seconds, add `listen: true` for an inline audition alongside the stereo WAV. One quarter note is 480 ticks.
3. Call `composer_edit` with the same ID, revision, track ID and only the fields to change. When editing notes, send the full revised notes array for that part. If another editor saved first, read again and reapply the intended edit to the new version.
4. Render the new revision. Supply a track ID and the earlier `source_revision` to hear the old part in the new mix. Use `composer_undo` if necessary. Compare local prints with `python3 scripts/composer/audition.py A.wav --compare B.wav --start 5 --length 8 -o comparison.wav`.

## Reproduce the browser and client check

With the audio environment set, make Node.js 22+, Playwright Core and Chrome available. From the checkout root, run `CHROME_BIN=/absolute/path/to/chrome node tests/smoke_composer.cjs`. It uses disposable data, edits the piano through the browser, verifies its WAV against MCP, edits the cello through MCP and checks the other stems. The test simulates keyboard input. Actual MIDI devices and speaker playback depend on the workstation.

## Optional offline transcription

[Basic Pitch](https://github.com/spotify/basic-pitch) suggests editable notes for a retained recording up to 60 seconds long. Review the pitches and timing before adding them. A solo recording works best. This optional setup uses the ONNX backend with Python 3.12 and Basic Pitch 0.4.0. Keep its separate interpreter available to the launcher by exporting `SOUND_COMPOSER_PITCH_PYTHON` each time.

```sh
umask 077
runtime="$HOME/.local/share/sound-composer/pitch"
python3.12 -m venv "$runtime"
export SOUND_COMPOSER_PITCH_PYTHON="$runtime/bin/python"
"$SOUND_COMPOSER_PITCH_PYTHON" -m pip install numpy==1.26.4 setuptools==80.10.2 \
  onnxruntime==1.32.0 resampy==0.4.2 librosa==0.11.0 mir_eval==0.8.2 pretty_midi==0.2.11.post0
"$SOUND_COMPOSER_PITCH_PYTHON" -m pip install --no-deps basic-pitch==0.4.0
python3 -B -m unittest discover -s tests -p test_composer_transcribe.py
```

Call `composer_transcribe` with the retained take ID and a tempo between 30 and 240 BPM. A suggestion leaves the saved project untouched. Use `composer_edit` to apply the notes to a track after reviewing them.
