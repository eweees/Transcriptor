"""Local WAV recording, bounded preview, and speaker profile matching."""
import ctypes
import json
import math
import subprocess
import threading
import wave
from pathlib import Path

from studio_project import atomic_write, json_bytes

HIDE = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def clip(ffmpeg, media, destination, start, end):
    duration = max(.08, end - start)
    result = subprocess.run(
        [str(ffmpeg), "-nostdin", "-v", "error", "-ss", f"{start:.3f}", "-i", str(media),
         "-t", f"{duration:.3f}", "-map", "0:a:0", "-vn", "-ac", "1", "-ar", "16000",
         "-c:a", "pcm_s16le", "-y", str(destination)],
        capture_output=True, creationflags=HIDE, timeout=60,
    )
    if result.returncode:
        raise RuntimeError(result.stderr.decode("utf-8", "replace").strip())


def default_audio_device(direction):
    import sounddevice as sd
    preferred = [driver[f"default_{direction}_device"] for driver in sd.query_hostapis()
                 if driver["name"] == "Windows WASAPI"]
    for device in [*preferred, sd.default.device[0 if direction == "input" else 1]]:
        if device is not None and device >= 0:
            info = sd.query_devices(device)
            if info[f"max_{direction}_channels"]:
                return device, info
    return None


def microphone_options():
    selected = default_audio_device("input")
    return [(selected[0], selected[1]["name"])] if selected else []


def open_audio_stream(direction, device, rate, channels):
    """Try WASAPI RAW without changing global Windows audio settings."""
    import sounddevice as sd
    info = sd.query_devices(device)
    options = []
    if sd.query_hostapis(info["hostapi"])["name"] == "Windows WASAPI":
        try:
            settings = sd.WasapiSettings(auto_convert=direction == "output")
            settings._streaminfo.streamOption = sd._lib.eStreamOptionRaw
            options.append((settings, True))
        except AttributeError:
            pass
        options.append((sd.WasapiSettings(auto_convert=direction == "output"), False))
    else:
        options.append((None, False))
    stream_type = sd.RawInputStream if direction == "input" else sd.RawOutputStream
    last_error = None
    for settings, raw_requested in options:
        for count in channels:
            stream = None
            try:
                stream = stream_type(device=device, samplerate=rate, channels=count, dtype="int16",
                                     blocksize=max(512, rate // 10), extra_settings=settings)
                stream.start()
                return stream, count, raw_requested
            except sd.PortAudioError as exc:
                last_error = exc
                if stream is not None:
                    stream.close()
    raise last_error or RuntimeError("Устройство звука не поддерживает нужное число каналов.")


class Recorder:
    def __init__(self, path, device, events):
        self.path, self.device, self.events = Path(path), device, events
        self.stop_event = threading.Event()
        threading.Thread(target=self.record, name="microphone", daemon=True).start()

    def stop(self):
        self.stop_event.set()

    def record(self):
        import numpy as np
        import sounddevice as sd
        frames = 0
        try:
            info = sd.query_devices(self.device, "input")
            rate = int(info["default_samplerate"])
            block = max(512, rate // 10)
            options = list(dict.fromkeys((1, min(2, info["max_input_channels"]))))
            stream, channels, raw_requested = open_audio_stream("input", self.device, rate, options)
            try:
                with wave.open(str(self.path), "wb") as file:
                    file.setparams((channels, 2, rate, 0, "NONE", "not compressed"))
                    self.events.put(("recording", (info["name"], raw_requested)))
                    overflow_count = 0
                    while not self.stop_event.is_set():
                        packet, overflow = stream.read(block)
                        if not packet:
                            continue
                        file.writeframesraw(bytes(packet))
                        frames += len(packet) // (2 * channels)
                        overflow_count += int(overflow)
                        peak = float(np.max(np.abs(np.frombuffer(packet, dtype="<i2").astype(np.int32)))) / 32768
                        self.events.put(("record_level", (frames / rate, peak)))
            finally:
                stream.close()
            if not frames:
                raise RuntimeError("Микрофон не передал звук.")
            self.events.put(("record_done", (self.path, frames / rate, overflow_count)))
        except Exception as exc:
            if frames:
                self.events.put(("record_done", (self.path, frames / rate, overflow_count)))
            else:
                self.path.unlink(missing_ok=True)
            self.events.put(("record_error", f"Не удалось записать звук. Проверьте микрофон и разрешение доступа в системных настройках.\n\n{exc}"))


def play_wave(path, stop):
    import numpy as np
    selected = default_audio_device("output")
    if not selected:
        raise RuntimeError("В системе не выбрано устройство воспроизведения.")
    device, info = selected
    with wave.open(str(path), "rb") as wav:
        rate, source = wav.getframerate(), wav.getnchannels()
        if wav.getsampwidth() != 2:
            raise ValueError("Для прослушивания нужен WAV PCM 16 бит.")
        if stop.is_set():
            return
        choices = [source]
        if source == 1 and info["max_output_channels"] >= 2:
            choices.append(2)
        if source == 2 and info["max_output_channels"] == 1:
            choices = [1]
        stream, channels, _ = open_audio_stream("output", device, rate, choices)
        try:
            while not stop.is_set() and (packet := wav.readframes(max(512, rate // 10))):
                if channels != source:
                    array = np.frombuffer(packet, dtype="<i2")
                    packet = (array.repeat(2) if source == 1 else
                              array.reshape(-1, 2).mean(axis=1).astype("<i2")).tobytes()
                stream.write(packet)
            if stop.is_set():
                stream.abort()
            else:
                stream.stop()
        finally:
            stream.close()


def play_media(ffmpeg, media, offset, duration, stop, position):
    """Stream mono PCM from a timestamp without building a second full audio file."""
    import tempfile
    import numpy as np
    selected = default_audio_device("output")
    if not selected:
        raise RuntimeError("В системе не выбрано устройство воспроизведения.")
    device, info = selected
    rate = 16000
    choices = (1, 2) if info["max_output_channels"] >= 2 else (1,)
    args = [str(ffmpeg), "-nostdin", "-v", "error", "-ss", f"{offset:.3f}", "-i", str(media),
            "-t", f"{max(.03, duration-offset):.3f}", "-map", "0:a:0", "-vn",
            "-ac", "1", "-ar", str(rate), "-f", "s16le", "pipe:1"]
    if stop.is_set():
        return
    with tempfile.TemporaryFile() as diagnostics, subprocess.Popen(
            args, stdout=subprocess.PIPE, stderr=diagnostics, creationflags=HIDE) as process:
        stream = None
        frames = 0
        try:
            stream, channels, _ = open_audio_stream("output", device, rate, choices)
            while not stop.is_set() and (packet := process.stdout.read(3200)):
                frames += len(packet) // 2
                if channels == 2:
                    packet = np.frombuffer(packet, dtype="<i2").repeat(2).tobytes()
                stream.write(packet)
                position(min(duration, offset + frames / rate))
            if stop.is_set():
                stream.abort()
            else:
                status = process.wait()
                if status:
                    diagnostics.seek(0)
                    raise RuntimeError(diagnostics.read(3000).decode("utf-8", "replace"))
                stream.stop()
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait()
            if stream is not None:
                stream.close()


def voice_clips(project, speaker):
    spans = project["segments"] or project["turns"]
    own = []
    for segment in spans:
        if segment.get("speaker") != speaker:
            continue
        start, end = segment["start"] + .15, segment["end"] - .15
        if end - start < 1:
            continue
        if any(other.get("speaker") != speaker and other["start"] < end and other["end"] > start
               for other in spans):
            continue
        own.append((start, end))
    return [(begin, min(end, begin + 6)) for begin, end in sorted(own, key=lambda x: x[1] - x[0], reverse=True)[:2]]


class Voices:
    def __init__(self, root, profile_path):
        self.root, self.path = Path(root), Path(profile_path)
        self.extractor = None

    def profiles(self):
        if not self.path.exists():
            return {}
        data = json.loads(self.path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("Файл профилей голосов повреждён.")
        return data

    def save_profiles(self, data):
        atomic_write(self.path, lambda tmp: tmp.write_bytes(json_bytes(data)))

    def representation(self, ffmpeg, media, work, clips):
        import numpy as np
        import soundfile as sf
        if self.extractor is None:
            dll = self.root / "Lib/site-packages/Scripts/onnxruntime.dll"
            if dll.is_file():
                ctypes.WinDLL(str(dll))
            import sherpa_onnx
            model, = (self.root.parent / "speaker-model").glob("*.onnx")
            config = sherpa_onnx.SpeakerEmbeddingExtractorConfig(model=str(model), num_threads=2, provider="cpu")
            self.extractor = sherpa_onnx.SpeakerEmbeddingExtractor(config)
        if len(clips) < 2:
            raise ValueError("Нужно два чистых фрагмента речи этого голоса.")
        vectors = []
        dest = Path(work) / "voice-feature.wav"
        for start, end in clips:
            clip(ffmpeg, media, dest, start, end)
            samples, rate = sf.read(dest, dtype="float32")
            stream = self.extractor.create_stream()
            stream.accept_waveform(rate, samples)
            stream.input_finished()
            if not self.extractor.is_ready(stream):
                raise ValueError("Фрагмент голоса слишком короткий.")
            vec = np.asarray(self.extractor.compute(stream))
            length = float(np.linalg.norm(vec))
            if not math.isfinite(length) or length <= 0:
                raise ValueError("Не удалось получить образец голоса.")
            vectors.append(vec / length)
        mean = np.mean(vectors, axis=0)
        return (mean / np.linalg.norm(mean)).tolist()

    def candidate(self, vector):
        import numpy as np
        results = sorted(((float(np.dot(vector, saved)), name)
                          for name, saved in self.profiles().items() if len(saved) == len(vector)), reverse=True)
        if not results or results[0][0] < .68:
            return None
        if len(results) > 1 and results[0][0] - results[1][0] < .12:
            return None
        return results[0][1]
