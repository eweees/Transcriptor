"""Run on the actual relocated Apple Silicon bundle before packaging."""
import json
import os
import platform
import runpy
import subprocess
import sys
import tempfile
import tkinter as tk
from pathlib import Path

root = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(root))
from studio_export import FORMATS, export_file
from studio_project import from_transcript

assert sys.platform == 'darwin' and platform.machine() == 'arm64'
with tempfile.TemporaryDirectory() as temporary:
    scratch = Path(temporary)
    audio = scratch / 'sample.aiff'
    voices = subprocess.check_output(['say', '-v', '?'], text=True)
    russian = next((line.split()[0] for line in voices.splitlines() if 'ru_RU' in line), None)
    speech = ('Здравствуйте. Проверяем локальное распознавание русской речи. '
              'Сегодня мы обсуждаем новый проект. Пожалуйста, сохраните эту встречу как документ. Спасибо.'
              if russian else 'Hello. We are testing a local audio transcription application. '
              'Please save this conversation as a document. Thank you.')
    subprocess.run(['say', *(['-v', russian] if russian else []), '-o', str(audio), speech], check=True)
    print('Speech test language:', 'Russian' if russian else 'English (Russian voice unavailable)', flush=True)
    for mode in ('cpu', 'auto'):
        checkpoint = scratch / mode
        env = dict(os.environ, HF_HOME=str(scratch / 'cache'))
        result = subprocess.run([sys.executable, '-I', '-u', str(root / 'scripts/transcribe.py'), str(audio),
                                 '--device', mode, '--checkpoint', str(checkpoint), '--project-only'],
                                env=env, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=300)
        print(result.stdout, flush=True)
        assert result.returncode == 0
        payload = json.loads((checkpoint / 'transcript.json').read_text())
        assert payload['words'] and payload['diarization_enabled']
        project = from_transcript(payload, audio)
        for kind, extension in FORMATS.items():
            export_file(kind, scratch / (mode + extension), project, media=audio,
                        ffmpeg=root / 'ffmpeg/ffmpeg', timestamps=False)
    app_type = runpy.run_path(str(root / 'Studio.pyw'))['Studio']
    window = tk.Tk()
    app = app_type(window, data=scratch / 'data')
    window.update()
    app.set_project(project, audio, None, False)
    window.update()
    assert app.table.get_children() and app.export_btn.winfo_ismapped()
    app.destroy()
print('PASS arm64 relocated runtime, CPU and automatic diarization, six exports and GUI', flush=True)
