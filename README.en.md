<div align="center">

<img src="docs/images/logo.png" width="72" height="72" alt="Transcriptor logo">

<h1 align="center">Transcriptor</h1>

<p><strong>Your recordings, turned into readable text.</strong><br>
Local Russian speech transcription from audio and video.</p>

<p>
<a href="https://github.com/eweees/Transcriptor/releases/latest"><img src="docs/images/badge-release.svg" height="24" alt="Latest release"></a>
<a href="docs/installation.md"><img src="docs/images/badge-windows.svg" height="24" alt="Windows 11 x64"></a>
<a href="LICENSE"><img src="docs/images/badge-license.svg" height="24" alt="MIT application code"></a>
</p>

<p><a href="https://github.com/eweees/Transcriptor/releases/latest"><strong>Download for Windows</strong></a> &nbsp;·&nbsp; <a href="docs/usage.md">User guide</a> &nbsp;·&nbsp; <a href="README.md">Русский</a></p>

</div>

<p align="center">
<img src="docs/images/workflow-en.png" width="1100" alt="Audio or microphone → FFmpeg preparation → optional Nemotron speaker separation → GigaAM recognition → editing and export">
</p>

<p align="center"><sub>GigaAM-v4 recognizes speech. Nemotron separates speakers when needed.<br>Name speakers yourself and hide timestamps if you prefer.</sub></p>

## Install

1. Download the full `Transcriptor-Windows-x64-…-Setup.exe` from Releases.
2. Choose an installation directory and open Transcriptor from the Start menu.
3. Select audio or video, optionally enable speaker separation, and start transcription.

Python, model weights and FFmpeg are bundled. CPU processing works offline.
A full portable ZIP is also available: extract the entire archive and run `TranscriptionStudio.exe`.
The application has no publisher code signature. Keep Windows protection enabled; verify the source and SHA-256.

**Version 1.6.7.** Full packages are available from Releases.
Optional NVIDIA acceleration can be installed from View → Processing device. Installation requires internet; the full CUDA Toolkit is unnecessary. [When acceleration helps](https://github.com/eweees/Transcriptor/releases/tag/v1.6.7).

## Features

- MP3, WAV, M4A, FLAC, OGG, WebM, MP4 and other formats supported by bundled FFmpeg.
- File queue, folder monitoring and microphone recorder.
- Optional diarization, manual speaker names and experimental familiar-voice profiles.
- Transcript table, search, filters, editing, undo and playback highlighting.
- Saved projects, cancellation and resuming completed processing chunks.
- TXT, Word, PDF, HTML, SRT and JSON export. Timestamps can be omitted from TXT, Word and PDF.
- A separate reading version with rule-based cleanup; no language-model semantic rewriting.

People are not identified by name automatically. Recognition and diarization may be wrong, especially with overlapping speech.

## Interface

<p align="center"><img src="docs/images/editor.png" width="1040" alt="Transcript editor with speakers, playback, text editing and export"></p>

The screenshot uses demonstration lines and fictional names.

## Requirements

| Item | Status |
|---|---|
| OS | Windows 11 x64 target; installer allows Windows 10, not separately validated |
| Python | Bundled |
| CPU | x64; Intel Core i5-12600K tested locally |
| RAM | Test PC: 32 GB. Minimum on a separate machine is unverified |
| Storage | Base bundle about 1.32 GB; optional NVIDIA acceleration adds about 5.3 GB |
| GPU | Optional; RTX 5070 12 GB tested with PyTorch 2.9.1 CUDA 12.8 |
| AMD / Intel GPU | No GPU acceleration; CPU processing |
| macOS | Windows distribution only; macOS deferred |

## Performance and limits

On one 60-second meeting excerpt, warm CPU processing took about 6.2 seconds,
while fully CUDA processing took about 9.4 seconds because CUDA diarization startup dominates short clips.
These are machine- and recording-specific measurements. The faster experimental hybrid is not enabled in production.
[Method and results](docs/benchmarks.md).

## Development and licensing

Source: `src/transcriptor`; build tooling: `tools`; dependencies: `requirements`; documentation: `docs`.
Weights, runtimes, private recordings and audit outputs are excluded from Git.

[Development](docs/development.md) · [Architecture](docs/architecture.md) · [Roadmap](ROADMAP.md) · [Contributing](CONTRIBUTING.md) · [Security](SECURITY.md)

Application code: [MIT](LICENSE). Dependencies retain their own licenses: GigaAM-v4 MIT,
Nemotron OpenMDW 1.1. See [third-party notices](THIRD_PARTY_NOTICES.md).
The bundle uses LGPL FFmpeg; matching source and build flags are included.

An independent project, not an official NVIDIA or GigaAM product.
