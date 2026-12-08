"""Helper: speech -> text / SRT using faster-whisper (runs inside the app's own venv).

Usage (called by video_to_audio.py):
  transcribe.py --audio A.wav --model medium [--language ur] --out-base PATH_WITHOUT_EXT [--txt] [--srt] [--offset SEC] [--gentle]
Prints 'STATUS: ...' and 'PCT: n' lines.
"""
import argparse
import sys

SENTENCE_END = ".?!۔؟…"  # . ? ! (Urdu full stop) (Arabic ?) ...


def status(msg):
    print("STATUS: " + msg, flush=True)


def srt_time(sec):
    ms = int(round(max(0.0, sec) * 1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def add_cuda_dlls():
    """ctranslate2 needs cuBLAS/cuDNN. PyTorch (same venv) already ships them in torch/lib: reuse, no extra download."""
    import os
    for base in sys.path:
        d = os.path.join(base, "torch", "lib")
        if os.path.isdir(d) and os.path.exists(os.path.join(d, "cublas64_12.dll")):
            os.add_dll_directory(d)
            os.environ["PATH"] = d + os.pathsep + os.environ.get("PATH", "")
            return


def transcribe(a, device, compute):
    from faster_whisper import WhisperModel
    status(f"Loading model: {a.model} ({'GPU' if device == 'cuda' else 'CPU'}) - first run downloads it...")
    if a.gentle:
        # fewer CPU threads; on GPU use the lighter int8 mix (less VRAM)
        compute = "int8_float16" if device == "cuda" else compute
        model = WhisperModel(a.model, device=device, compute_type=compute, cpu_threads=2, num_workers=1)
    else:
        model = WhisperModel(a.model, device=device, compute_type=compute)
    status("Transcribing speech...")
    lang = a.language or None
    if device == "cuda":
        # batched decoding: several audio chunks at once on the GPU (far faster than one by one)
        from faster_whisper import BatchedInferencePipeline
        pipe = BatchedInferencePipeline(model=model)
        segments, info = pipe.transcribe(a.audio, language=lang, beam_size=5, word_timestamps=True,
                                         batch_size=4 if a.gentle else 8)
    else:
        segments, info = model.transcribe(a.audio, language=lang, beam_size=5, word_timestamps=True,
                                          vad_filter=True, condition_on_previous_text=False)
    total = info.duration or 0
    out = []
    for seg in segments:
        out.append((seg.start, seg.end, seg.text.strip(), list(seg.words or [])))
        if total:
            print(f"PCT: {min(99, int(seg.end / total * 100))}", flush=True)
    return out, info


def regroup(segs, max_chars, max_dur, soft_min):
    """Re-cut the (long) segments into short lines using word timings.
    A line ends at max_chars / max_dur, or at a sentence end once it has at least soft_min characters."""
    lines = []
    for start, end, text, words in segs:
        if not words:
            if text:
                lines.append((start, end, text))
            continue
        cur = []
        for w in words:
            cur.append(w)
            txt = "".join(x.word for x in cur).strip()
            if (len(txt) >= max_chars or w.end - cur[0].start >= max_dur
                    or (txt[-1:] in SENTENCE_END and len(txt) >= soft_min)):
                lines.append((cur[0].start, w.end, txt))
                cur = []
        if cur:
            txt = "".join(x.word for x in cur).strip()
            if txt:
                lines.append((cur[0].start, cur[-1].end, txt))
    return lines


def two_lines(text, width=42):
    """Wrap a long subtitle into at most two balanced lines."""
    if len(text) <= width or " " not in text:
        return text
    mid = len(text) // 2
    cut = min((i for i, ch in enumerate(text) if ch == " "), key=lambda i: abs(i - mid))
    return text[:cut].strip() + "\n" + text[cut:].strip()


def main():
    add_cuda_dlls()
    ap = argparse.ArgumentParser()
    ap.add_argument("--audio", required=True)
    ap.add_argument("--model", default="medium")
    ap.add_argument("--language", default="")
    ap.add_argument("--out-base", required=True)
    ap.add_argument("--txt", action="store_true")
    ap.add_argument("--srt", action="store_true")
    ap.add_argument("--offset", type=float, default=0.0)
    ap.add_argument("--gentle", action="store_true", help="low CPU/GPU load")
    a = ap.parse_args()

    try:
        import ctranslate2
        has_gpu = ctranslate2.get_cuda_device_count() > 0
    except Exception:  # noqa: BLE001
        has_gpu = False

    result = None
    if has_gpu:
        try:
            result = transcribe(a, "cuda", "float16")
        except Exception as e:  # noqa: BLE001
            status(f"GPU did not work ({type(e).__name__}), falling back to CPU...")
    if result is None:
        result = transcribe(a, "cpu", "int8")
    segs, info = result
    status(f"Detected language: {info.language}")

    if a.txt:
        with open(a.out_base + ".txt", "w", encoding="utf-8") as f:
            f.write("\n".join(t for _, _, t in regroup(segs, 220, 60, 1)) + "\n")
    if a.srt:
        with open(a.out_base + ".srt", "w", encoding="utf-8") as f:
            for n, (start, end, text) in enumerate(regroup(segs, 80, 6.0, 20), 1):
                f.write(f"{n}\n{srt_time(start + a.offset)} --> {srt_time(end + a.offset)}\n{two_lines(text)}\n\n")
    print("PCT: 100", flush=True)
    print("DONE", flush=True)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # noqa: BLE001
        print("ERROR: " + repr(e), file=sys.stderr, flush=True)
        sys.exit(1)
