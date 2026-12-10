"""Capture only application windows with fictional demonstration content."""
import ctypes
import runpy
import sys
import tempfile
import time
import tkinter as tk
from pathlib import Path

from PIL import ImageGrab

root, output = map(lambda value: Path(value).resolve(), sys.argv[1:])
sys.path.insert(0, str(root))
from studio_project import from_transcript

output.mkdir(parents=True, exist_ok=True)
app_type = runpy.run_path(str(root / 'Studio.pyw'))['Studio']
with tempfile.TemporaryDirectory(dir=root.parent) as temporary:
    window = tk.Tk()
    app = app_type(window, data=Path(temporary))
    window.geometry('1060x800+50+50')
    window.update()
    from PIL import ImageGrab
    user = ctypes.windll.user32
    user.GetAncestor.restype = ctypes.c_void_p
    ImageGrab.grab(window=user.GetAncestor(ctypes.c_void_p(window.winfo_id()), 2)).save(output / 'start.png')
    payload = dict(duration=1230, diarization_enabled=True, diarization=[], turns=[
        dict(start=8, end=17, speaker=1, text='Предлагаю начать с плана проекта. Какие задачи берём в работу на этой неделе?'),
        dict(start=18, end=29, speaker=2, text='Я подготовлю первый вариант. В четверг сможем обсудить результат и собрать обратную связь.'),
        dict(start=31, end=38, speaker=1, text='Отлично. Давайте сразу договоримся о критериях готовности.'),
        dict(start=40, end=53, speaker=2, text='Проверим основной сценарий, экспорт документа и сохранение правок.'),
        dict(start=56, end=64, speaker=1, text='Хорошо, я внесу договорённости в общий список задач.'),
    ])
    project = from_transcript(payload, Path(temporary) / 'Обсуждение проекта.wav')
    project['title'] = 'Обсуждение проекта'
    project['names'] = {'1': 'Анна', '2': 'Михаил'}
    project['processing_seconds'] = 48.6
    app.set_project(project, None, None, False)
    app.filename.set('Обсуждение проекта.wav')
    app.status.set('Демонстрационный пример')
    window.update()
    user32 = ctypes.windll.user32
    user32.GetAncestor.restype = ctypes.c_void_p

    def capture(target, filename):
        target.update()
        time.sleep(.2)
        target.update()
        handle = user32.GetAncestor(ctypes.c_void_p(target.winfo_id()), 2)
        ImageGrab.grab(window=handle).save(output / filename)

    app.show_times.set(True)
    app.refresh_controls()
    capture(window, 'editor.png')
    app.queue_visible.set(True)
    app.toggle_queue()
    app.jobs.jobs = [dict(id=str(n).zfill(32), file=f'Встреча {n}.wav', key=str(n), stamp=[0, 0],
                         options=dict(separate=True, familiar=False, device='cpu', limit=None),
                         state='ready' if n == 1 else 'paused', elapsed=48.6 if n == 1 else None,
                         detail='Демонстрационный пример') for n in (1, 2, 3)]
    app.refresh_queue()

    app.queue_table.selection_set(app.jobs.jobs[0]['id'])
    app.queue_selection()
    window.update()
    capture(app.queue_window, 'queue.png')
    app.destroy()
print('Saved window-only demonstration screenshots', flush=True)
