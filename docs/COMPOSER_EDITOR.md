# Sound Audio Editor

## Edit a performance

1. Open **Audio Editor** on the same project as [Composer](COMPOSER.md). Choose a clip in the upper left. The menu includes audio on instrument tracks as well as dedicated audio tracks.
2. Drag either edge of the turquoise selection to trim. Drag inside to slip the source under the same timeline position. Zoom with **+** or **−**, scroll with the slider, or choose **Fit clip**. The **View ×** multiplier enlarges quiet peaks on screen only.
3. For precise cuts, enter **In** and **Out** as milliseconds from the start of the recording. On a focused handle, arrow keys move one millisecond and Shift with an arrow moves ten. **Full source** extends the selection up to the arrangement boundary. Use Composer to move the clip or extend the arrangement.
4. Shape gain and fades, then set pitch or repair controls as needed. The waveform shows the source with a gain and fade estimate. The orange curve traces the fades. Leave headroom for later effects.
5. Compare **Play edit** with **Bypass**. Each plays the selection alone from the same start. Bypass removes gain, pitch, fades and repair while retaining the trim and short click protection. Both leave the score untouched.
6. Use **Revert** to discard this draft or **Save edit** to create a project revision. The main transport plays the saved arrangement. Save drafts before leaving the editor. Use **Undo** or **History** to recover an earlier version. The Library recording stays intact.

## Bring in audio

Choose a retained take from the Library and press **Add track**. This also works with retained generated music or vocals. **Import audio** accepts a local file up to 64 MiB for decoding in the browser. The decoded PCM WAV must also fit the [server import limit](COMPOSER_STORAGE.md). Standard PCM16 WAV is the most portable choice. Other formats depend on browser decoding and are converted locally to a playback WAV. Keep your source file if you need the original encoding or metadata.

**Record mic** requests access when clicked. It requires a secure browser context such as HTTPS or localhost, a microphone and AudioWorklet support. Check the meter and lower input level if it clips. The browser captures mono 44.1 kHz audio without routing microphone input to the speakers. The recording starts independently of project playback. **Stop recording** releases the microphone. **Review** plays the local take, **Discard** clears it and **Keep and add** uploads it to your Sound Library and attaches it to the project. A take stays local until you choose to keep it. Leaving before saving discards it.

New audio tracks start at tick zero. A recording can be up to four minutes. The project must have room for the clip and any additional bars necessary to fit it.

## Use the same edits from MCP

Use a key with `composer:write` and `artifact:download` for the project owner. Saving a new recording to the Library also requires `library:write`. Browser microphone permission and capture stay with the person using the browser.

- Use `composer_list` to find retained takes. `composer_source` accepts a `take_id` and returns the original playback WAV. `composer_add_audio` attaches a take to a new track.
- For a local recording, `composer_import_audio` takes a mono or stereo PCM16 WAV at 8–48 kHz, 10 ms to 240 s and up to the configured WAV limit (46,080,044 bytes maximum). Use one new 32-character lowercase hexadecimal `upload_id` and the same `title` and `kind` (`sample` or `recording`) for each block. Send `audio_base64` for 16,384–900,000 bytes of WAV per non-final call with `final` false. Start `offset_bytes` at zero and continue at the returned offset. On the last or only block send 1–900,000 bytes with `final` true. Include `project_id`, current `revision` and a new `track_id` on this last call to attach it immediately.
- Use `composer_get` to read the current score. Copy the clip, preserving its take ID and start. Send `composer_preview_clip` a candidate like the one below, using a real take with at least 4.25 seconds of source audio.

```json
{
  "clip": {
    "take_id": "0123456789abcdef0123456789abcdef",
    "start": 0,
    "offset_ms": 250,
    "duration_ms": 4000,
    "gain_db": -3,
    "processing": {
      "highpass_hz": 42,
      "hum_hz": 60,
      "gate_db": -62,
      "pitch_cents": 25,
      "fade_in_ms": 20,
      "fade_out_ms": 180
    }
  }
}
```

For bypass, audition the same clip with `gain_db` set to zero and `processing` omitted. To commit, replace only the target entry in the track's current `clips` array. Send `composer_edit` with `project_id`, `revision`, `track_id` and `track` containing that **whole clips array**. Omitted track fields persist. A stale revision requires fetching the latest score and reconciling your change. Use the returned revision in `composer_render` with `track_id` for an aligned stem or without it for the mix. `composer_undo` saves the prior score as a new revision.

## Processing controls

`start` uses 480 ticks per quarter note. The trim uses integer milliseconds. Clip gain ranges from −60 to +12 dB. All fields inside `processing` are optional integers. The order below is the signal path after trim and resampling to the 44.1 kHz mix rate.

| Control | Field | Range | Effect |
| --- | --- | --- | --- |
| Low cut | `highpass_hz` | 0–300 | Second-order high-pass filter for DC and low rumble. Zero disables it. |
| Remove mains hum | `hum_hz` | 0, 50, 60 | Narrow notches at the chosen frequency and the next two harmonics. Zero disables them. |
| Gate | `gate_db` | −80 to −20 | Stereo-linked downward expansion below the threshold, with short lookahead and about 80 ms release. The default of −80 disables it. |
| Pitch | `pitch_cents` | −1200 to +1200 | Fixed shift that preserves clip duration. 100 cents equals one semitone. Zero disables it. |
| Fade in and out | `fade_in_ms`, `fade_out_ms` | 0–240000 | Linear fades at each edge, limited to the trimmed length. Overlapping fades multiply. Zero disables each fade. |

The renderer then applies up to 4 ms of click protection and clip gain before the track mixer. Use gentle settings on bass and sustained performances. A low cut or notch can remove intentional notes, a gate can shorten quiet tails, and large pitch shifts can soften attacks or change vocal timbre. Pitch acts on the whole clip. Split a phrase in Composer to adjust that phrase independently.

## Host requirements and checks

The filters and fades use Studio's NumPy and SciPy. Nonzero pitch additionally uses the installed `/usr/bin/ffmpeg` [Rubber Band filter](https://ffmpeg.org/ffmpeg-filters.html#rubberband) with bounded parameters and raw floating-point PCM over local pipes. The renderer measures latency on an isolated preroll pulse and crops the output to the original frame count. If pitch processing fails the request reports an error. Set pitch to zero to use the other controls independently.

Verify `/usr/bin/ffmpeg -h filter=rubberband` and `/usr/bin/ffmpeg -L`. The tested Ubuntu installation has FFmpeg 6.1.1 built with GPL features and `librubberband2` 3.3.0. Its package records GPL v2 or later for Rubber Band. The repository ships no binary of either tool. Check [FFmpeg's build-specific licensing](https://ffmpeg.org/legal.html) and [Rubber Band's licensing terms](https://breakfastquay.com/rubberband/) before distributing binaries.

Run `python3 -B -m unittest discover -s tests -p test_composer_processing.py -v`. Checks include silence, a calibration impulse, stereo coherence, frequency shifts, failure handling, source ownership, preview versus a saved stem and undo.
