"""Helper: AI voice/music separation using Demucs (runs inside the app's own venv).

Usage (called by video_to_audio.py, not by hand):
  separate_voice.py --ffmpeg FFMPEG --src FILE [--ss SEC] [--t SEC] --out-vocals V.wav [--out-music M.wav]
Prints 'STATUS: ...' lines; Demucs' own progress bar goes to stderr.
"""
import argparse
import subprocess
import sys

import numpy as np


def status(msg):
    print("STATUS: " + msg, flush=True)


def write_wav(ffmpeg, audio, sr, path):
    """audio: float32 array shaped (channels, samples) -> 16-bit wav through ffmpeg."""
    data = np.clip(audio.T, -1.0, 1.0).astype(np.float32).tobytes()
    r = subprocess.run([ffmpeg, "-v", "error", "-y", "-f", "f32le", "-ar", str(sr), "-ac", str(audio.shape[0]),
                        "-i", "-", "-c:a", "pcm_s16le", path], input=data, capture_output=True)
    if r.returncode != 0:
        raise RuntimeError("error writing wav: " + r.stderr.decode("utf-8", "replace"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ffmpeg", required=True)
    ap.add_argument("--src", required=True)
    ap.add_argument("--ss", type=float, default=0.0)
    ap.add_argument("--t", type=float, default=None)
    ap.add_argument("--out-vocals", required=True)
    ap.add_argument("--out-music")
    ap.add_argument("--model", default="htdemucs")
    ap.add_argument("--gentle", action="store_true", help="low CPU/GPU load")
    a = ap.parse_args()

    import torch

    if a.gentle:
        torch.set_num_threads(2)
        if torch.cuda.is_available():
            torch.cuda.set_per_process_memory_fraction(0.5)  # never take more than half of the VRAM

    # Demucs checkpoints are pickled python objects; new torch versions refuse that by default.
    _orig_load = torch.load

    def _load(*args, **kw):
        kw.setdefault("weights_only", False)
        return _orig_load(*args, **kw)

    torch.load = _load

    from demucs.apply import apply_model
    from demucs.pretrained import get_model

    status("Loading AI model (first run downloads ~80 MB)...")
    model = get_model(a.model)
    model.eval()
    device = "cuda" if torch.cuda.is_available() else "cpu"
    status(f"Separating voice from music ({'GPU' if device == 'cuda' else 'CPU - will be slow'})...")

    sr, ch = model.samplerate, model.audio_channels
    cmd = [a.ffmpeg, "-v", "error"]
    if a.ss > 0:
        cmd += ["-ss", f"{a.ss:.3f}"]
    cmd += ["-i", a.src]
    if a.t:
        cmd += ["-t", f"{a.t:.3f}"]
    cmd += ["-map", "0:a:0", "-f", "f32le", "-ac", str(ch), "-ar", str(sr), "-"]
    r = subprocess.run(cmd, capture_output=True)
    if r.returncode != 0 or not r.stdout:
        raise RuntimeError("could not decode audio: " + r.stderr.decode("utf-8", "replace"))
    audio = np.frombuffer(r.stdout, dtype=np.float32).reshape(-1, ch).T.copy()
    wav = torch.from_numpy(audio)

    ref = wav.mean(0)
    mean, std = ref.mean(), ref.std() + 1e-8
    wav = (wav - mean) / std
    with torch.no_grad():
        # overlap 0.15 (default 0.25) = ~15% less work, seams are still inaudible
        sources = apply_model(model, wav[None], device=device, split=True, overlap=0.15,
                              progress=True, num_workers=0)[0]
    sources = sources * std + mean

    vi = model.sources.index("vocals")
    vocals = sources[vi]
    status("Saving the voice track...")
    write_wav(a.ffmpeg, vocals.cpu().numpy(), sr, a.out_vocals)
    if a.out_music:
        music = sources.sum(0) - vocals
        write_wav(a.ffmpeg, music.cpu().numpy(), sr, a.out_music)
    print("DONE", flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # noqa: BLE001
        print("ERROR: " + repr(e), file=sys.stderr, flush=True)
        sys.exit(1)
