# Model Arcade Sound & Music

Make short instrumentals and sound effects on your own Linux computer. Queue takes in the browser, audition them, edit a loop and save the versions you like. An optional MCP adapter connects local tools to the same queue.

![The Create screen with the local synthesizer, duration controls and sound starters](docs/studio.png)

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

## Where everything lives

The server listens only on `127.0.0.1`. It is intended for one user on one machine. Keep it off public networks. Your browser token, integration credentials, SQLite databases and saved audio belong in the private data directory. To change the port or data directory, use `python3 launch.py --port 8768 --data "$HOME/my-audio"`. An existing data directory must belong to you, have mode 0700 and sit outside the source tree.

Wait for active jobs to finish, then press **Ctrl+C** before backing up the entire data directory. Keep backups private. To update, run `git pull --ff-only` from the checkout and restart with the same options. Use a separate data directory when switching renderers so queued jobs and their settings stay together.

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

1. With the server running, issue a 30-day credential using `python3 launch.py --issue-mcp-key`. Include the same `--data` option if you changed it. Record the key ID and store the secret in your MCP client's secret manager.
2. Adapt [the client example](experiments/studio_mcp/client-example.json) to the absolute checkout path and server port. Pass the secret as `STUDIO_API_KEY` through the client environment. Set `STUDIO_DOWNLOAD_DIR` to an existing absolute private folder for WAV downloads. Keep credentials out of the example and repository.
3. Call `list_models`, then `generate_recipe`, `get_job_status` and `download_wav`. Use the returned model ID. The default renderer uses the compatibility ID `fixture`. Reuse an idempotency key only when retrying the same submission.
4. Revoke access with `python3 launch.py --revoke-mcp-key KEY_ID`.

The default key permits generation, status and audio downloads. Use `--issue-mcp-key --all-scopes` only for trusted clients that need additional access such as library writes or cancellation. Some tools require a specific engine or export capability. Batch retry is only available for eligible batch takes. The default renderer supports single takes and WAV export.

## Tests

From the repository root, with no models required, run

```sh
python3 -m unittest discover -s tests
python3 -m unittest discover -s experiments/studio_mcp
python3 tests/smoke_restart.py
```

The tests use temporary data and loopback ports. The restart test checks the job, library membership and saved edit across two server processes.

## License

[MIT](LICENSE) covers the app code. Model weights, external runtimes and third-party packages have their own terms.
