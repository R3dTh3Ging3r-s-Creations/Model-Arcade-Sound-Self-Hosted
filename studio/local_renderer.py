"""Offline clip rendering. Optional weights are supplied by the operator."""
from array import array
import hashlib
import io
import json
import math
import os
from pathlib import Path
import random
import re
import sys
import wave

_pipeline = None


def configure(path, device):
    global _pipeline
    if _pipeline is not None:
        raise RuntimeError("Restart to switch renderers")
    folder = Path(path).resolve(strict=True)
    if not (folder / "model_index.json").is_file():
        raise ValueError("Expected a local Diffusers model directory")
    os.environ["HF_HUB_OFFLINE"] = "1"
    import torch
    from diffusers import StableAudioPipeline
    if device == "cuda" and not torch.cuda.is_available():
        raise ValueError("CUDA unavailable. Select CPU or install compatible PyTorch.")
    pipe = StableAudioPipeline.from_pretrained(
        str(folder), local_files_only=True, use_safetensors=True,
        torch_dtype=torch.float16 if device == "cuda" else torch.float32,
    ).to(device)
    pipe.set_progress_bar_config(disable=True)
    _pipeline = (pipe, device)


def device_label():
    return "gpu" if _pipeline and _pipeline[1] == "cuda" else "cpu"


def label():
    return "Stable Audio Open" if _pipeline else "Local synthesizer"


def _inference(recipe, seed):
    import torch
    pipe, device = _pipeline
    rate = int(pipe.vae.sampling_rate)
    duration = recipe["duration"]
    if rate != 44100:
        raise ValueError("This adapter expects 44.1 kHz audio")
    with torch.inference_mode():
        audio = pipe(prompt=recipe["prompt"], audio_end_in_s=float(duration),
                     generator=torch.Generator(device=device).manual_seed(seed),
                     num_inference_steps=100).audios[0].detach().float().cpu()
    if audio.ndim != 2 or audio.shape[0] not in (1, 2) or not torch.isfinite(audio).all():
        raise ValueError("Invalid model result")
    audio = audio[:, :rate * duration]
    if audio.shape[1] != rate * duration or not audio.abs().max().item():
        raise ValueError("Silent or incomplete model result")
    data = (audio.clamp(-1, 1) * 32767).round().short().T.contiguous().numpy()
    return rate, audio.shape[0], data.astype("<i2").tobytes()


def _synthesize(recipe, seed):
    """A small sequencer and noise synth for use without model weights."""
    rng = random.Random(seed)
    rate = 24000
    count = recipe["duration"] * rate
    prompt = recipe["prompt"].lower()
    music = recipe["kind"] == "music"
    minor = any(x in prompt for x in ("minor", "dark", "sad"))
    scale = (0, 3 if minor else 4, 5, 7, 10 if minor else 11, 12, 15 if minor else 16)
    root = 110 * 2 ** (rng.randrange(8) / 12)
    notes = [rng.choice(scale) for _ in range(8)]
    notes[0] = 0
    tempo = re.search(r"\b(\d{2,3})\s*bpm\b", prompt)
    bpm = min(200, max(45, int(tempo[1]))) if tempo else (140 if "fast" in prompt else 90)
    step = 30 / bpm
    metallic = any(x in prompt for x in ("bell", "chime", "metal", "coin"))
    impact = any(x in prompt for x in ("kick", "hit", "boom", "slam"))
    airy = any(x in prompt for x in ("rain", "wind", "ocean", "water"))
    sustained = recipe["mode"] in ("ambience", "loop") or airy
    samples = array("h")
    sin, tau, exp = math.sin, math.tau, math.exp
    low = 0.0
    for i in range(count):
        t = i / rate
        noise = rng.uniform(-1, 1)
        low += 0.09 * (noise - low)
        if music:
            k = int(t / step)
            pos = t - k * step
            phase = tau * root * 2 ** (1 + notes[k % 8] / 12) * pos
            attack = min(1, pos * 130, (step - pos) * 110)
            value = attack * exp(-5 * pos) * (0.36 * sin(phase) + 0.09 * sin(2 * phase))
            beat = t % (step * 2)
            value += 0.19 * sin(tau * root * t) * exp(-3 * beat)
            value += 0.24 * sin(tau * (53 * beat + 2 * (1 - exp(-35 * beat)))) * exp(-15 * beat)
            value += 0.075 * noise * exp(-62 * pos)
        elif metallic:
            phase = tau * root * 4 * t
            value = exp(-3.2 * t) * (0.46 * sin(phase) + 0.22 * sin(2.73 * phase) + 0.15 * sin(4.61 * phase))
        elif impact:
            value = 0.66 * sin(tau * (48 * t + 3 * (1 - exp(-45 * t)))) * exp(-9 * t)
            value += 0.26 * noise * exp(-32 * t)
        elif sustained:
            value = (0.65 * low + (0.055 if "rain" in prompt else 0.012) * noise) * (0.8 + 0.2 * sin(tau * 0.45 * t))
        else:
            sweep = t / recipe["duration"]
            value = (low + 0.12 * sin(tau * root * t * (1 + sweep))) * sin(math.pi * sweep) ** 2
        edge = min(1, i / 100, (count - i - 1) / 600)
        samples.append(round(30000 * edge * max(-1, min(1, value))))
    if sys.byteorder != "little":
        samples.byteswap()
    return rate, 1, samples.tobytes()


def render_clip(recipe):
    seed = int.from_bytes(hashlib.sha256(json.dumps(recipe, sort_keys=True).encode()).digest()[:4], "big")
    seed = recipe.get("seed", seed)
    rate, channels, raw = (_inference if _pipeline else _synthesize)(recipe, seed)
    output = io.BytesIO()
    with wave.open(output, "wb") as wav:
        wav.setparams((channels, 2, rate, 0, "NONE", "not compressed"))
        wav.writeframes(raw)
    return output.getvalue()
