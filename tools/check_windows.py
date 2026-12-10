"""Verify the relocated release with locally synthesized, non-private audio."""
import json
import os
import runpy
import shutil
import subprocess
import sys
import tempfile
import time
import tkinter as tk
import urllib.request
from pathlib import Path

root = Path(sys.argv[1]).resolve()
sys.path.insert(0, str(root))
from studio_export import FORMATS, export_file
from studio_project import from_transcript

with tempfile.TemporaryDirectory(dir=root.parent) as temporary:
    scratch = Path(temporary)
    speech = scratch / 'test.wav'
    if len(sys.argv) > 2:
        shutil.copyfile(sys.argv[2], speech)
    else:
        # Public JFK recording distributed as the whisper.cpp test sample.
        urllib.request.urlretrieve('https://raw.githubusercontent.com/ggml-org/whisper.cpp/master/samples/jfk.wav', speech)
    checkpoint = scratch / 'checkpoint'
    env = dict(os.environ, HF_HOME=str(scratch / 'cache'))
    result = subprocess.run([sys.executable, '-I', '-X', 'utf8', '-u', str(root / 'scripts/transcribe.py'), str(speech),
                             '--device', 'cpu', '--checkpoint', str(checkpoint), '--project-only'],
                            env=env, text=True, encoding='utf-8', errors='replace',
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, timeout=300)
    print(result.stdout, flush=True)
    assert result.returncode == 0
    payload = json.loads((checkpoint / 'transcript.json').read_text(encoding='utf-8'))
    assert payload['words'] and payload['diarization_enabled']
    project = from_transcript(payload, speech)
    for kind, extension in FORMATS.items():
        for timestamps in (True, False) if kind in ('TXT', 'Word', 'PDF') else (True,):
            export_file(kind, scratch / (kind + str(timestamps) + extension), project, media=speech,
                        ffmpeg=root / 'ffmpeg/ffmpeg.exe', timestamps=timestamps)
    app_type = runpy.run_path(str(root / 'Studio.pyw'))['Studio']
    window = tk.Tk()
    app = app_type(window, data=scratch / 'data')
    window.update()
    app.set_project(project, speech, None, False)
    window.update()
    assert app.table.get_children() and app.export_btn.winfo_ismapped()
    other = scratch / 'second.wav'
    shutil.copyfile(speech, other)
    jobs = app.add_jobs([speech, other], dict(separate=False, familiar=False, device='cpu', limit=None))
    app.begin_queued_job(jobs[0])
    deadline = time.monotonic() + 180
    while any(job['state'] in ('queued', 'running') for job in jobs) and time.monotonic() < deadline:
        window.update()
        time.sleep(.04)
    assert all(job['state'] == 'ready' for job in jobs), [job['detail'] for job in jobs]
    app.destroy()
print('PASS relocated runtime, GigaAM, Nemotron, six export formats, GUI and queue', flush=True)
