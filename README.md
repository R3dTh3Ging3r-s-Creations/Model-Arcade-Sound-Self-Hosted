# Model Arcade Sound & Music

Write music in **Model Arcade Composer**, record notes, arrange audio, edit a waveform and mix individual parts. Production Studio can generate sound effects and music to use alongside your own instruments. Your browser and an optional MCP client share projects, recordings and version history on one Linux computer.

[Start a score](docs/COMPOSER.md) · [Install instruments](docs/COMPOSER_INSTRUMENTS.md) · [Edit audio](docs/COMPOSER_EDITOR.md) · [Set storage and API access](docs/COMPOSER_STORAGE.md)

## Bellwater

Three knocks on a dock. A rowboat pulls away. Somewhere below the water, a bell answers.

[![Watch Bellwater on YouTube. A lantern glows in a wooden rowboat beside a misty dock.](docs/bellwater.jpg)](https://youtu.be/qyRpSLv6H38)

**[Watch on YouTube · 4:24](https://youtu.be/qyRpSLv6H38)** · [Scene guide, production notes and credits](docs/BELLWATER.md)

This four-scene soundscape tells its story without dialogue. Listen on headphones for the shift from open air to underwater at [2:10](https://youtu.be/qyRpSLv6H38?t=130). Generated effects, procedural Foley and a quiet Composer score carry the scene.

**Making a scene with an agent?** Call `soundscape_guide` with `{}` in the Sound MCP client or open the [field guide](docs/SOUNDSCAPE_GUIDE.md). It covers clip budgets, layering an oar stroke, comparing takes and checking the stereo mix.

## First take

Use Linux with Python 3.12 and a modern browser. Run the studio as your regular user. The default synthesizer uses the Python standard library and needs no GPU, cloud account or downloaded models.

```sh
git clone https://github.com/R3dTh3Ging3r-s-Creations/Model-Arcade-Sound-Self-Hosted.git
cd Model-Arcade-Sound-Self-Hosted
python3 launch.py
```

1. Leave the server running. In a second terminal, run `cat ~/.local/share/model-arcade-sound/browser.token`.
2. Open [Create → Local access](http://127.0.0.1:8765/#studio-access). Paste the token and click **Load available models**. Keep the token private.
3. Choose **Music** and try `dark minor groove, 92 BPM`. Or choose **Sound effects** and try `metal bell`, `rain` or `kick drum`.
4. Press **Ctrl+Enter** to generate. Click **Play latest take**, then open **Takes** to keep a favorite in **Library**. Press **Ctrl+K** for quick actions.

The built-in synthesizer uses keywords, tempo and a seed to make 1–10 second mono clips at 24 kHz. It cannot interpret arbitrary descriptions or sing lyrics. The three starter sounds are synthesized in the browser.

![The Create screen with the local synthesizer, duration controls and sound starters](docs/studio.png)

## First score

Open [Composer](http://127.0.0.1:8765/#composer) in the same tab after entering your browser token. Choose **Lanterns at Low Tide** to edit piano, cello, strings and drums. Enter notes, connect a USB MIDI keyboard in a supported browser, or import a MIDI file. Save the arrangement as MIDI or [set up sampled playback](docs/COMPOSER.md#sampled-playback) for keyboard audio, mixdown and stem export.

![Composer showing the editable piano part in an original eight-bar quartet](docs/composer.png)

The default launcher uses one local owner. **Profile** links to [Studio administration](http://127.0.0.1:8765/admin/accounts) and [API keys & MCP](http://127.0.0.1:8765/integrations). Unlock either with your local browser token. These owner pages are disabled when using a custom token file with `--tokens` and `--db`.

Try an original five-minute piece with [four editable orchestral performances](docs/COMPOSER.md#play-the-light-we-leave-on). The latest one pairs the original soloists with four separately downloadable players.

## Where everything lives

The server listens only on `127.0.0.1`. It is intended for one user on one machine. Keep it off public networks. Your browser token, integration credentials, SQLite databases and saved audio belong in the private data directory. To change the port or data directory, use `python3 launch.py --port 8768 --data "$HOME/my-audio"`. An existing data directory must belong to you, have mode 0700 and sit outside the source tree.

Wait for active jobs to finish, then press **Ctrl+C** before backing up the entire data directory. Keep backups private. To update, run `git pull --ff-only` from the checkout and restart with the same options. Use a separate data directory when switching renderers so queued jobs and their settings stay together.

## Check renderers after maintenance

After updating drivers, system packages or models, run `python3 launch.py --check-renderers` before starting the studio. Pass the same renderer options you normally use. For example, use `python3 launch.py --check-renderers --ace-xl-gpu 0` for an installed ACE-Step XL bundle on GPU 0.

The check exits before opening the data directory, recovering jobs, changing credentials or starting a server. It checks the selected renderers as follows.

- The local synthesizer produces a one-second WAV in memory and checks its format and audio signal.
- With `--stable-audio`, the check loads the local pipeline on your selected device. Allow enough memory for the model.
- With an ACE-Step option, the check verifies the required programs, systemd user manager, pinned bundle and selected GPU when applicable.

The AI checks stop before inference. If a check fails, review the indicated renderer and its dependencies before restarting. After a successful check, start the studio normally and try a short take.

## Optional AI rendering

The app ships without weights, third-party executables or sample recordings. Check each provider's terms before using a model. These integrations are experimental. The default synthesizer, API, browser, restart and bundle validation have been tested. The optional AI paths have not undergone an end-to-end inference test in this edition.

### Stable Audio Open

Obtain a complete local Diffusers-format [Stable Audio Open 1.0 model](https://huggingface.co/stabilityai/stable-audio-open-1.0) with safetensors weights. The folder must include `model_index.json`, tokenizer, text encoder, transformer, VAE and scheduler. Use a fresh Python environment and install [PyTorch](https://pytorch.org/get-started/locally/) for your hardware. Then install the [Stable Audio pipeline](https://huggingface.co/docs/diffusers/api/pipelines/stable_audio) dependencies.

```sh
python3 -m venv "$HOME/.venvs/arcade-sound"
. "$HOME/.venvs/arcade-sound/bin/activate"
# Install the PyTorch build for your CPU or CUDA setup here.
python -m pip install diffusers transformers accelerate safetensors sentencepiece numpy
python launch.py --stable-audio "$HOME/models/stable-audio-open-1.0" --device cuda \
  --data "$HOME/.local/share/model-arcade-sound-open"
```

Use `--device cpu` for CPU inference, which can be slow. The launcher reads local files only. This replaces the default synthesizer with a 44.1 kHz renderer for 1–10 second clips. If the model fails, the app reports an error. It never silently substitutes a synthesized take.

### ACE-Step music

This advanced option requires a matching Linux worker build and weights, systemd user services, FFmpeg and ffprobe. The XL profile also checks for the exact 8 GB GTX 1080 profile and NVIDIA utilities. Other GPUs should use the Diffusers option. Inspect the required filenames and SHA-256 values before staging anything.

```sh
python3 scripts/setup_ace_bundle.py --profile ace-cpu --manifest
mkdir -m 700 "$HOME/arcade-bundles"
python3 scripts/setup_ace_bundle.py --profile ace-cpu \
  --input-dir "$HOME/ace-inputs" --bundle-parent "$HOME/arcade-bundles"
python3 launch.py --ace-cpu
```

Supply the exact files in a flat input folder. The installer verifies and copies them outside the checkout and creates a local `.venv` link. Keep Python virtual environments elsewhere. For the XL profile use `ace-xl` in both setup commands and launch with `--ace-xl-gpu 0`. Use one ACE profile per installation.

## Optional MCP connection

For composition, use **Profile → API keys & MCP → Composer**. Add Library access to import WAV files and keep mixes. The **Library manager** preset additionally needs the owner to enable MCP installations in storage settings. Use `composer_status` to check the runtime. Follow the [connection and permissions guide](docs/COMPOSER_STORAGE.md) for scoped keys, client configuration and monitored previews.

For a client that only generates and downloads takes, use the command line.

1. With the server running, issue a 30-day credential using `python3 launch.py --issue-mcp-key`. Include the same `--data` option if you changed it. Record the key ID and store the secret in your MCP client's secret manager.
2. Adapt [the client example](experiments/studio_mcp/client-example.json) to the absolute checkout path and server port. Pass the secret as `STUDIO_API_KEY` through the client environment. Set `STUDIO_DOWNLOAD_DIR` to an existing absolute private folder for WAV downloads. Keep credentials out of the example and repository.
3. Call `list_models`, then `generate_recipe`, `get_job_status` and `download_wav`. Use the returned model ID. The default renderer uses the compatibility ID `fixture`. Reuse an idempotency key only when retrying the same submission.
4. Revoke access with `python3 launch.py --revoke-mcp-key KEY_ID`.

The default key permits generation, status and audio downloads. Use `--issue-mcp-key --all-scopes` only for trusted clients that need additional access including score edits, library writes, instrument management and cancellation. Some tools require a specific engine or export capability. Batch retry is only available for eligible batch takes. The default renderer supports single takes and WAV export.

### If a connection drops

The adapter retries a timed-out or disconnected `get_job_status` once on a fresh connection. It never automatically repeats a submission or other write.

- If you have a job ID, keep polling that ID. A timeout can occur while the renderer is still working.
- If a submission response was lost, repeat the exact same recipe and idempotency key through the same integration to retrieve the original job if it was accepted.
- If a single take has reached `failed`, use a new idempotency key only when you intend to start a new take.

## Tests

From the repository root, with no models required, run

```sh
python3 -m unittest discover -s tests
python3 -m unittest discover -s experiments/studio_mcp
python3 tests/smoke_restart.py
# Optional with Node.js 22+
node --test tests/test_composer*.mjs
```

The tests use temporary data and loopback ports. Composer tests exercise project revisions, MIDI, scoped keys, storage and the stdio adapter. Some rendering checks need the optional audio environment. The production checks cover two consecutive music takes, WAV downloads, interrupted status reads and renderer checks. The restart test checks the job, library membership and saved edit across two server processes.

With Chromium and Playwright Core available, set `CHROME_BIN` to the executable path and run `node tests/smoke_local_settings.cjs` to check browser key rotation, storage and stale saves on temporary local data. See [the browser and client check](docs/COMPOSER.md#reproduce-the-browser-and-client-check) for the sampled quartet.

## License

[MIT](LICENSE) covers the app code. Model weights, external runtimes and third-party packages have their own terms. Review [bank and engine credits](docs/COMPOSER_INSTRUMENTS.md#source-and-credit) and [sample permissions](docs/COMPOSER_SOURCES.md) before distribution. No samples, models or plugin binaries are bundled.
