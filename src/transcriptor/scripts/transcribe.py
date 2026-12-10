"""Offline GigaAM transcription with optional Nemotron diarization."""
import argparse
import contextlib
import json
import os
import shutil
import subprocess
import sys
import time
import tempfile
import traceback
from bisect import bisect_left, bisect_right
from datetime import datetime
from itertools import accumulate
from pathlib import Path

ROOT = Path(os.environ.get("TRANSCRIPTION_ASSETS", Path(__file__).resolve().parents[1]))
APP_ROOT = Path(__file__).resolve().parents[1]

def save(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, suffix='.part', delete=False) as file:
        temp = Path(file.name)
    try:
        temp.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
        temp.replace(path)
    finally:
        temp.unlink(missing_ok=True)


class Stopped(Exception):
    pass


class Checkpoint:
    def __init__(self, stop, directory=None):
        self.stop, self.directory = stop, directory

    def check(self):
        if self.stop and self.stop.exists():
            raise Stopped

    def run(self, args, **kwargs):
        self.check()
        with subprocess.Popen(args, **kwargs) as process:
            while True:
                try:
                    status = process.wait(timeout=.25)
                    if status:
                        raise subprocess.CalledProcessError(status, args)
                    return
                except subprocess.TimeoutExpired:
                    if self.stop and self.stop.exists():
                        process.terminate()
                        try:
                            process.wait(timeout=2)
                        except subprocess.TimeoutExpired:
                            process.kill()
                            process.wait()
                        raise Stopped

    @contextlib.contextmanager
    def lock(self):
        if not self.directory:
            yield
            return
        if os.name == 'nt':
            import msvcrt
        else:
            import fcntl
        self.directory.mkdir(parents=True, exist_ok=True)
        with (self.directory / 'run.lock').open('a+b') as handle:
            if not handle.tell():
                handle.write(b'0')
                handle.flush()
            handle.seek(0)
            try:
                if os.name == 'nt':
                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError as exc:
                raise RuntimeError('Эта запись уже обрабатывается другим экземпляром.') from exc
            try:
                yield
            finally:
                handle.seek(0)
                if os.name == 'nt':
                    msvcrt.locking(handle.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    fcntl.flock(handle, fcntl.LOCK_UN)

def stamp(seconds, srt=False):
    ms = max(0, round(seconds * 1000))
    hours, ms = divmod(ms, 3600000)
    minutes, ms = divmod(ms, 60000)
    seconds, ms = divmod(ms, 1000)
    return f'{hours:02}:{minutes:02}:{seconds:02}' + (f',{ms:03}' if srt else '')

def main(argv=None, models=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('audio', type=Path)
    speaker_options = parser.add_mutually_exclusive_group()
    speaker_options.add_argument('--diarization', type=Path, help='Reuse existing diarization JSON for this exact recording')
    speaker_options.add_argument('--no-diarization', action='store_true', help='Transcribe without detecting speakers')
    parser.add_argument('--limit', type=float, help='Process only the first N seconds for testing')
    parser.add_argument('--output-root', type=Path, default=ROOT / 'output')
    parser.add_argument('--device', choices=('auto', 'cpu', 'cuda'), default='auto')
    parser.add_argument('--project-only', action='store_true', help='Do not generate legacy TXT/SRT files')
    parser.add_argument('--checkpoint', type=Path)
    parser.add_argument('--cancel-file', type=Path)
    args = parser.parse_args(argv)
    job = Checkpoint(args.cancel_file, args.checkpoint)
    try:
        with job.lock():
            transcribe(args, parser, job, models if models is not None else {})
    except Stopped:
        print('STOPPED', flush=True)
        return 130
    return 0


def serve():
    models = {}
    for line in sys.stdin:
        try:
            status = main(json.loads(line), models)
        except Exception:
            models.clear()
            traceback.print_exc()
            status = 1
        except SystemExit as exc:
            status = exc.code
        print(f'WORKER_STATUS: {status}', flush=True)


def ready_wav(source, soundfile):
    if source.suffix.lower() != '.wav':
        return False
    try:
        info = soundfile.info(str(source))
    except (OSError, RuntimeError):
        return False
    return (info.format in ('WAV', 'WAVEX') and info.subtype == 'PCM_16'
            and info.channels == 1 and info.samplerate == 16000 and info.frames > 0)


def speech_result(model, chunk, device):
    import torch

    if device == 'cuda' and torch.cuda.mem_get_info()[0] >= 8 * 1024**3:
        try:
            return model.transcribe_longform(str(chunk), word_timestamps=True,
                                             fr_batch_size=8, fr_num_workers=0, vad_batch_size=16)
        except torch.cuda.OutOfMemoryError:
            pass
        torch.cuda.empty_cache()
    return model.transcribe_longform(str(chunk), word_timestamps=True,
                                     fr_batch_size=1, fr_num_workers=0, vad_batch_size=1)


def transcribe(args, parser, job, models):
    source = args.audio.resolve(strict=True)
    if args.limit is not None and args.limit <= 0:
        parser.error('--limit must be positive')
    ffmpeg = next((ROOT / 'ffmpeg').rglob('ffmpeg.exe' if os.name == 'nt' else 'ffmpeg'))
    os.environ.setdefault('HF_HOME', str(ROOT / 'cache/huggingface'))
    os.environ.update(HF_HUB_OFFLINE='1', TRANSFORMERS_OFFLINE='1', HF_HUB_DISABLE_TELEMETRY='1')
    if os.environ['PATH'].partition(os.pathsep)[0] != str(ffmpeg.parent):
        os.environ['PATH'] = str(ffmpeg.parent) + os.pathsep + os.environ['PATH']
    started = time.perf_counter()
    out = args.checkpoint.resolve() if args.checkpoint else args.output_root.resolve() / datetime.now().strftime('%Y%m%d_%H%M%S_%f')
    out.mkdir(parents=True, exist_ok=bool(args.checkpoint))
    if args.checkpoint:
        stat = source.stat()
        signature = dict(version=1, source=str(source), size=stat.st_size, mtime=stat.st_mtime_ns,
                         limit=args.limit, device=args.device, split=not args.no_diarization,
                         diarization=str(args.diarization.resolve()) if args.diarization else None)
        manifest = out / 'checkpoint.json'
        if manifest.is_file():
            if json.loads(manifest.read_text(encoding='utf-8')) != signature:
                raise RuntimeError('Файл или настройки изменились. Добавьте запись как новую задачу.')
        else:
            save(manifest, signature)
    job.check()
    print('[1/4] Converting audio...', flush=True)
    import soundfile as sf
    wav = out / 'audio.wav'
    if not wav.is_file() and args.limit is None and ready_wav(source, sf):
        wav = source
    elif not wav.is_file():
        partial = out / 'audio.part.wav'
        command = [str(ffmpeg), '-nostdin', '-y', '-hide_banner', '-loglevel', 'warning', '-i', str(source)]
        if args.limit:
            command += ['-t', str(args.limit)]
        job.run(command + ['-map', '0:a:0', '-vn', '-ac', '1', '-ar', '16000', '-c:a', 'pcm_s16le', str(partial)])
        partial.replace(wav)
    import torch
    if args.device == 'cuda' and not torch.cuda.is_available():
        raise RuntimeError('PyTorch CUDA недоступен. Выберите режим «Процессор».')
    device = 'cuda' if args.device != 'cpu' and torch.cuda.is_available() else 'cpu'
    if device == 'cpu':
        torch.set_num_threads(min(6, os.cpu_count() or 2))
    print(f'DEVICE: {device}', flush=True)
    segments = []
    if not args.no_diarization:
        print('[2/4] Diarization...', flush=True)
        diar_path = out / 'diarization.json'
        if diar_path.is_file():
            diar = json.loads(diar_path.read_text(encoding='utf-8-sig', errors='replace'))
        elif args.diarization:
            diar = json.loads(args.diarization.read_text(encoding='utf-8-sig', errors='replace'))
        else:
            model_path = next((ROOT / 'NvidiaNemotron').rglob('Nemotron-3-Diarization.q8_0.gguf'))
            if sys.platform == 'darwin':
                nemo = APP_ROOT / 'NeMoSpeech/bin/nemo-speech'
                cpu_nemo = nemo
            else:
                cpu_nemo = APP_ROOT / 'NeMoSpeechCPU/bin/nemo-speech.exe'
                nemo = cpu_nemo if device == 'cpu' and cpu_nemo.is_file() else ROOT / 'NeMoSpeech/bin/nemo-speech.exe'
            if device != "cpu" and os.environ.get("TRANSCRIPTION_NEMO_PATH"):
                nemo = Path(os.environ["TRANSCRIPTION_NEMO_PATH"])
            # The portable executable has a UTF-8 manifest. Patch a private copy
            # of the pre-existing CUDA executable when a native path is Unicode.
            env = os.environ.copy()
            local_launcher = None
            try:
                if os.name == 'nt' and nemo != cpu_nemo and not all(str(path).isascii() for path in (wav, model_path, nemo, diar_path)):
                    local_launcher = out / 'nemo-speech-utf8.exe'
                    shutil.copyfile(nemo, local_launcher)
                    job.run([sys.executable, '-I', '-X', 'utf8',
                             str(APP_ROOT / 'scripts/utf8_manifest.py'), str(local_launcher)])
                    env['PATH'] = str(nemo.parent) + os.pathsep + env['PATH']
                    nemo = local_launcher
                partial = out / 'diarization.part.json'
                partial.unlink(missing_ok=True)
                job.run([str(nemo), 'diarize', str(wav), '--model', str(model_path),
                         '--device', ('cuda:0' if device == 'cuda' else
                                      'auto' if sys.platform == 'darwin' and args.device == 'auto' else 'cpu'),
                         '--preset', 'v3-offline',
                         '--format', 'json', '--output', str(partial)], env=env)
            finally:
                if local_launcher:
                    local_launcher.unlink(missing_ok=True)
            diar = json.loads(partial.read_text(encoding='utf-8-sig', errors='replace'))
            partial.unlink(missing_ok=True)
        diar['file'] = str(source)
        save(diar_path, diar)
        segments = sorted(diar['segments'], key=lambda s: s['start'])
    print('[3/4] Loading GigaAM...', flush=True)
    job.check()
    if not str(ROOT / 'GigaAM').isascii():
        from sentencepiece import SentencePieceProcessor

        def load_tokenizer(processor, filename):
            return processor.LoadFromSerializedProto(Path(filename).read_bytes())

        SentencePieceProcessor.LoadFromFile = load_tokenizer
    model = models.get(device)
    all_words = []
    with sf.SoundFile(str(wav)) as audio:
        duration = len(audio) / audio.samplerate
        chunk_frames = (60 if device == 'cpu' else 120) * audio.samplerate
        print(f'ASR: 0.000/{duration:.3f} seconds; elapsed {time.perf_counter()-started:.0f}s', flush=True)
        while audio.tell() < len(audio):
            job.check()
            first = audio.tell()
            offset = audio.tell() / audio.samplerate
            end = min(first + chunk_frames, len(audio))
            checkpoint = out / f'chunk_{first:012d}_{end:012d}.json'
            if checkpoint.is_file():
                words = json.loads(checkpoint.read_text(encoding='utf-8'))
                audio.seek(end)
                print(f'REUSED: {end / audio.samplerate:.3f}', flush=True)
            else:
                if model is None:
                    from transformers import AutoModel
                    model = AutoModel.from_pretrained(str(ROOT / 'GigaAM'), trust_remote_code=True,
                        local_files_only=True, low_cpu_mem_usage=False).eval().to(device)
                    # The editor and all export formats consume punctuation-aware E2E output.
                    if 'raw' in model.model.heads:
                        del model.model.heads['raw']
                    models[device] = model
                job.check()
                data = audio.read(chunk_frames, dtype='int16')
                chunk = out / 'asr_chunk.wav'
                sf.write(str(chunk), data, audio.samplerate, subtype='PCM_16')
                result = speech_result(model, chunk, device)
                words = [dict(text=word.text, start=round(word.start + offset, 3), end=round(word.end + offset, 3))
                         for segment in result['e2e'].segments for word in segment.words or []]
                save(checkpoint, words)
            all_words.extend(words)
            print(f'ASR: {end / audio.samplerate:.3f}/{duration:.3f} seconds; elapsed {time.perf_counter()-started:.0f}s', flush=True)
    job.check()
    print('[4/4] Saving transcript...', flush=True)
    turns = []
    starts = [segment['start'] for segment in segments]
    furthest_ends = list(accumulate((segment['end'] for segment in segments), max))
    for word in all_words:
        scores = {}
        first = bisect_right(furthest_ends, word['start'])
        stop = bisect_left(starts, word['end'], first)
        for segment in segments[first:stop]:
            overlap = max(0, min(word['end'], segment['end']) - max(word['start'], segment['start']))
            if overlap:
                speaker = segment['speaker']
                scores[speaker] = scores.get(speaker, 0) + overlap
        speaker = max(scores, key=scores.get) if scores else None
        if not args.no_diarization:
            word.update(speaker=speaker, candidate_speakers=sorted(scores))
        if (not turns or turns[-1].get('speaker') != speaker or word['start']-turns[-1]['end'] > 1.5 or word['end']-turns[-1]['start'] > 8 or len(turns[-1]['text'])+len(word['text']) > 100):
            turn = dict(start=word['start'], end=word['end'], text=word['text'])
            if not args.no_diarization:
                turn['speaker'] = speaker
            turns.append(turn)
        else:
            turns[-1]['end'] = max(turns[-1]['end'], word['end'])
            turns[-1]['text'] += ' ' + word['text']
    save(out / 'transcript.json', dict(source=str(source), duration=duration, elapsed_seconds=round(time.perf_counter()-started, 2), words=all_words, turns=turns, diarization=segments, diarization_enabled=not args.no_diarization, device=device))
    if args.project_only:
        print(f'Done in {time.perf_counter()-started:.1f}s. Results: {out}', flush=True)
        return

    def caption(turn):
        if 'speaker' not in turn:
            return turn['text']
        speaker = turn['speaker'] if turn['speaker'] is not None else '?'
        return f"Спикер {speaker}: {turn['text']}"

    (out / 'transcript.txt').write_text('\n'.join(f"[{stamp(t['start'])} — {stamp(t['end'])}] {caption(t)}" for t in turns), encoding='utf-8-sig')
    (out / 'transcript.srt').write_text('\n\n'.join(f"{i}\n{stamp(t['start'], True)} --> {stamp(max(t['end'], t['start']+.01), True)}\n{caption(t)}" for i,t in enumerate(turns, 1)) + '\n', encoding='utf-8-sig')
    print(f'Done in {time.perf_counter()-started:.1f}s. Results: {out}', flush=True)

if __name__ == '__main__':
    if sys.argv[1:] == ['--worker']:
        serve()
    else:
        sys.exit(main())
