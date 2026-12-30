"""Convert a native stereo 48 kHz float WAV to a validated PCM24 master."""
import json
import subprocess
import tempfile
import wave


def convert_float32_pcm24(source, output, gain, frames, *, measure, label):
    # Fail closed if a runner ever supplies integer PCM instead of its float WAV.
    metadata=json.loads(subprocess.run(
                          ["/usr/bin/ffprobe","-v","error","-show_entries",
                           "stream=codec_name,sample_rate,channels:format=format_name",
                           "-of","json",str(source)],timeout=12,check=True,
                          stdin=subprocess.DEVNULL,capture_output=True,text=True).stdout)
    if (metadata.get("format") != {"format_name":"wav"}
            or metadata.get("streams") != [{"codec_name":"pcm_f32le","sample_rate":"48000","channels":2}]):
        raise ValueError(f"{label} high precision requires float32 source audio")
    with tempfile.TemporaryFile(dir=source.parent) as raw:
        subprocess.run(["/usr/bin/ffmpeg","-nostdin","-hide_banner","-loglevel","error",
                        "-i",str(source),"-map","0:a:0","-af",f"volume={gain:.3f}dB",
                        "-c:a","pcm_s24le","-f","s24le","pipe:1"],
                       timeout=12,check=True,stdin=subprocess.DEVNULL,stdout=raw,stderr=subprocess.DEVNULL)
        if raw.tell() != frames*6:
            raise ValueError(f"Unexpected length of {label} native PCM24")
        raw.seek(0)
        # Use the same plain WAV layout as the existing precision sidecar.
        with wave.open(str(output),"wb") as master:
            master.setparams((2,3,48_000,frames,"NONE","not compressed"))
            while chunk := raw.read(6*16384):
                master.writeframesraw(chunk)
    if measure(output)>-1.8:
        raise ValueError("PCM24 true peak exceeds its acceptance limit")
