"""Helper: AI voice/music separation using Demucs (runs inside the app's own venv).

Usage (called by video_to_audio.py, not by hand):
  separate_voice.py --ffmpeg FFMPEG --src FILE [--ss SEC] [--t SEC] [--total SEC] --out-vocals V.wav [--out-music M.wav]
Prints 'STATUS: ...' and 'PCT: n' lines; a first-run model download shows its own progress bar on stderr.

The audio is streamed through in windows of two minutes, so a long file needs no more memory than a short one.
"""
import argparse
import glob
import hashlib
import os
import subprocess
import sys
import tempfile
import time

import numpy as np

WINDOW = 120.0   # seconds of audio held in memory at once
SEAM = 5.0       # seconds shared by two windows; the results are cross-faded there
OVERLAP = 0.15   # inside a window (Demucs default 0.25): ~15% less work, seams are still inaudible
REST = 0.35      # gentle mode: pause after each step, as a share of the time the step took


def status(msg):
    print("STATUS: " + msg, flush=True)


class Decoder:
    """ffmpeg -> float32 blocks shaped (channels, samples)."""

    def __init__(self, a, sr, ch):
        cmd = [a.ffmpeg, "-v", "error"]
        if a.ss > 0:
            cmd += ["-ss", f"{a.ss:.3f}"]
        cmd += ["-i", a.src]
        if a.t:
            cmd += ["-t", f"{a.t:.3f}"]
        cmd += ["-map", "0:a:0", "-f", "f32le", "-ac", str(ch), "-ar", str(sr), "-"]
        self.ch = ch
        self.err = tempfile.TemporaryFile()  # a file, not a pipe: a damaged video can print more than a pipe holds
        self.p = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=self.err, stdin=subprocess.DEVNULL)

    def read(self, samples):
        data = self.p.stdout.read(samples * self.ch * 4)  # blocks until full or the end of the stream
        n = len(data) // (self.ch * 4)
        return np.frombuffer(data[:n * self.ch * 4], dtype=np.float32).reshape(n, self.ch).T

    def close(self):
        code = self.p.wait()
        if code != 0:
            self.err.seek(0)
            raise RuntimeError("could not decode audio: " + self.err.read().decode("utf-8", "replace")[-1000:])


class WavWriter:
    """float32 blocks shaped (channels, samples) -> 16-bit wav through ffmpeg."""

    def __init__(self, ffmpeg, path, sr, ch):
        self.err = tempfile.TemporaryFile()
        self.p = subprocess.Popen([ffmpeg, "-v", "error", "-y", "-f", "f32le", "-ar", str(sr), "-ac", str(ch),
                                   "-i", "-", "-c:a", "pcm_s16le", "-rf64", "auto", path],
                                  stdin=subprocess.PIPE, stderr=self.err)

    def _error(self):
        self.err.seek(0)
        return RuntimeError("error writing wav: " + self.err.read().decode("utf-8", "replace")[-1000:])

    def write(self, audio):
        try:
            self.p.stdin.write(np.clip(audio.T, -1.0, 1.0).astype(np.float32).tobytes())
        except OSError:
            self.p.wait()
            raise self._error() from None

    def close(self):
        try:
            self.p.stdin.close()
        except OSError:
            pass
        if self.p.wait() != 0:
            raise self._error()


def drop_damaged_models(torch):
    """Demucs checkpoints are pickles and their file name ends in the start of their SHA-256.
    A cached file that does not match (cut-off download, swapped file) is removed and downloaded again."""
    for path in glob.glob(os.path.join(torch.hub.get_dir(), "checkpoints", "*-????????.th")):
        want = os.path.basename(path)[:-3].rsplit("-", 1)[1]
        with open(path, "rb") as f:
            got = hashlib.file_digest(f, "sha256").hexdigest()
        if not got.startswith(want.lower()):
            os.remove(path)


class Separator:
    def __init__(self, torch, model, gentle, total):
        self.torch, self.model, self.gentle, self.total = torch, model, gentle, total
        self.device = "cuda" if torch.cuda.is_available() else "cpu"
        self.done = 0.0     # seconds of audio in finished windows
        self.vi = model.sources.index("vocals")
        self.announce()

    def announce(self):
        status(f"Separating voice from music ({'GPU' if self.device == 'cuda' else 'CPU - will be slow'})...")

    def _apply(self, wav, length):
        from demucs.apply import apply_model
        t = {"start": 0.0}

        def on_step(d):
            if d.get("state") == "start":
                t["start"] = time.monotonic()
                return
            if self.device == "cuda":
                self.torch.cuda.synchronize()
            if self.gentle:  # let the GPU/CPU breathe between the steps
                time.sleep(min(2.0, REST * (time.monotonic() - t["start"])))
            if self.total:
                pos = self.done + min(length, d.get("segment_offset", 0) / self.model.samplerate)
                print(f"PCT: {min(99, int(pos / self.total * 100))}", flush=True)

        with self.torch.no_grad():
            return apply_model(self.model, wav[None], device=self.device, split=True, overlap=OVERLAP,
                               progress=False, num_workers=0, callback=on_step)[0]

    def __call__(self, audio):
        """audio (channels, samples) -> (vocals, music)"""
        length = audio.shape[1] / self.model.samplerate
        wav = self.torch.from_numpy(np.ascontiguousarray(audio))
        ref = wav.mean(0)
        mean, std = ref.mean(), ref.std(unbiased=False) + 1e-8
        wav = (wav - mean) / std
        try:
            sources = self._apply(wav, length)
        except Exception as e:  # noqa: BLE001  (old card, too little video memory, driver trouble)
            if self.device != "cuda":
                raise
            print(f"GPU error: {e!r}", file=sys.stderr, flush=True)
            status("The graphics card could not do this, using the CPU (slow)...")
            self.device = "cpu"
            self.model.to("cpu")
            try:
                self.torch.cuda.empty_cache()
            except Exception:  # noqa: BLE001
                pass
            sources = self._apply(wav, length)
        sources = sources * std + mean
        vocals = sources[self.vi]
        music = sources.sum(0) - vocals
        return vocals.cpu().numpy(), music.cpu().numpy()


def separate(read, sep, write, window, seam):
    """Run `sep` over the stream in windows that share `seam` samples, cross-fading the shared part."""
    fade = np.linspace(0.0, 1.0, seam, dtype=np.float32)
    buf, tail = read(window), None
    if buf.shape[1] == 0:
        raise RuntimeError("there is no audio in the selected part")
    while True:
        # look ahead one seam: a tiny rest is joined to this window instead of becoming a window of its own
        more = read(window - seam) if buf.shape[1] >= window else buf[:, :0]
        last = more.shape[1] == 0
        if not last and more.shape[1] < seam:
            buf, last = np.concatenate([buf, more], axis=1), True
        out = sep(buf)
        if tail is not None:
            for o, t in zip(out, tail):
                o[:, :seam] = o[:, :seam] * fade + t * (1.0 - fade)
        if last:
            write(out)
            return
        write([o[:, :-seam] for o in out])
        tail = [o[:, -seam:].copy() for o in out]
        sep.done += (buf.shape[1] - seam) / sep.model.samplerate
        buf = np.concatenate([buf[:, -seam:], more], axis=1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--ffmpeg", required=True)
    ap.add_argument("--src", required=True)
    ap.add_argument("--ss", type=float, default=0.0)
    ap.add_argument("--t", type=float, default=None)
    ap.add_argument("--total", type=float, default=None, help="length of the audio, for the progress bar")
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

    from demucs.pretrained import get_model

    status("Loading AI model (first run downloads ~80 MB)...")
    drop_damaged_models(torch)
    model = get_model(a.model)
    model.eval()

    sr, ch = model.samplerate, model.audio_channels
    sep = Separator(torch, model, a.gentle, a.total or a.t)
    dec = Decoder(a, sr, ch)
    writers = [WavWriter(a.ffmpeg, a.out_vocals, sr, ch)]
    if a.out_music:
        writers.append(WavWriter(a.ffmpeg, a.out_music, sr, ch))

    def write(out):
        for w, o in zip(writers, out):
            w.write(o)

    try:
        separate(dec.read, sep, write, int(WINDOW * sr), int(SEAM * sr))
    except Exception:
        try:
            dec.p.wait(timeout=2)
        except subprocess.TimeoutExpired:  # still decoding: the error is ours, not ffmpeg's
            dec.p.kill()
            raise
        dec.close()  # a decoding error explains an empty stream better
        raise
    dec.close()
    status("Saving the voice track...")
    for w in writers:
        w.close()
    print("PCT: 100", flush=True)
    print("DONE", flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # noqa: BLE001
        print("ERROR: " + repr(e), file=sys.stderr, flush=True)
        sys.exit(1)
