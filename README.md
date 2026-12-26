# Husnexa Clip Voice

A small Windows desktop tool that turns a video (or audio file) into clean audio and text.

<img src="screenshots/demo.gif" alt="Clip Voice demo" width="600">

- **Video to audio:** MP3, WAV, M4A, FLAC, OGG, OPUS. The whole file or only a selected part (start + end or duration).
- **Remove music, keep the voice:** AI separation (Demucs).
- **Remove noise** and **normalize volume** (ffmpeg).
- **Transcript (TXT) and SRT subtitles:** AI transcription (faster-whisper), about 99 languages including Urdu, English, Punjabi and Arabic.
- Every feature is its own checkbox. Presets for "audio only", "transcript only" and "clean voice".
- Stream copy when the source audio already is the wanted format at the chosen quality or below (instant, no quality loss).
- Gentle mode lowers the CPU/GPU load: low priority, fewer CPU threads, less video memory, short pauses between the AI steps. Dark and light themes with a choice of accent colour.

## Screenshots

![Clean voice preset, Graphite theme with Blue accent](screenshots/main-graphite.png)

| Selected part, Midnight + Violet | Transcript only, Light + Teal |
|---|---|
| ![Convert only 1:30 to 4:45](screenshots/range-midnight.png) | ![Transcript and SRT, no audio file](screenshots/transcript-light.png) |

## Download

Get the latest **`Husnexa-Clip-Voice-Windows.zip`** from [Releases](https://github.com/Husnexa/husnexa-clip-voice/releases/latest),
unzip it anywhere and run `Husnexa Clip Voice.exe`. No Python needed for converting audio; you only need
[ffmpeg](https://ffmpeg.org/) (for example `winget install Gyan.FFmpeg`). Music removal and transcripts still need
Python 3.11 to 3.14 (64-bit, from [python.org](https://www.python.org/downloads/)) installed, because their AI packages are installed into their own folder the first time.

## Requirements

- Windows 10/11
- [ffmpeg](https://ffmpeg.org/) on your PATH (for example `winget install Gyan.FFmpeg`), or choose it once with **Set ffmpeg...**
- Only for music removal and transcripts, or to run from source: Python 3.11 to 3.14, 64-bit, from python.org (tkinter is included; the Microsoft Store version does not work for the AI features)
- Optional: an NVIDIA GPU makes the AI features much faster

## Run

```powershell
python video_to_audio.py
```

or double-click `run.bat`.

## Optional AI features

Music removal and transcription need extra packages (PyTorch + Demucs, faster-whisper): about 3 GB with
an NVIDIA GPU, about 300 MB without one.
They are **not** installed by default. Press the **Install** button next to the option inside the app; the packages go
into their own virtual environment at `%LOCALAPPDATA%\VideoToAudio\venv`, so your system Python is not touched.
AI models are downloaded the first time you use them.

## Files

| File | What it does |
|---|---|
| `video_to_audio.py` | the app (window, options, pipeline) |
| `separate_voice.py` | helper: music removal with Demucs |
| `transcribe.py` | helper: transcript and SRT with faster-whisper |
| `run.bat` | starts the app without a console window |
| `build.ps1` | builds the Windows `.exe` and the zip for a release |
| `icon.ico`, `app_icon.png`, `logo_small*.png` | icon and logo files |

## Third-party tools

The app calls [ffmpeg](https://ffmpeg.org/), [Demucs](https://github.com/adefossez/demucs) and
[faster-whisper](https://github.com/SYSTRAN/faster-whisper). They are installed separately and keep their own licenses.

## Support

Questions, problems or ideas: email **[support@husnexa.pk](mailto:support@husnexa.pk)** or [open an issue](https://github.com/Husnexa/husnexa-clip-voice/issues).

Website: **[husnexa.pk/apps/clip-voice](https://husnexa.pk/apps/clip-voice/)**

## License

MIT, see [LICENSE](LICENSE).

---

Crafted by M. Husnan
