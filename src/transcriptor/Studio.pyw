"""Offline desktop transcription studio."""
import copy
import json
import logging
from logging.handlers import RotatingFileHandler
import os
import queue
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid
import tkinter as tk
from itertools import accumulate
from math import sin
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk

from studio_audio import HIDE, Recorder, Voices, clip, microphone_options, play_wave, voice_clips
from studio_export import FORMATS, export_file
from studio_editor_ui import EditorActions, overlaps
from studio_jobs import JobQueue, source_stamp
from studio_queue_ui import QueueActions
from studio_platform import MAC, data_directory, executable, python_executable, sound_settings
from studio_project import (PROJECT_EXT, apply_suggestion, atomic_write, from_transcript, open_project,
                            prepare_reading, reading_text, save_project, speaker_name, suggestions, timecode)

ROOT = Path(__file__).resolve().parent
RUNTIME = ROOT / "runtime"
DATA = data_directory(ROOT)
MEDIA = [("Аудио и видео", "*.wav *.mp3 *.m4a *.mp4 *.mkv *.webm *.flac *.ogg *.aac *.mov *.wma"),
         ("Все файлы", "*.*")]
CREAM, PAPER, INK, SOFT, GREEN, SAGE, LILAC = (
    "#f4f1eb", "#fffdf9", "#26382f", "#59675f", "#426651", "#dce9dc", "#e9e3f2")
STAGES = {"[1/4]": "Подготовка записи", "[2/4]": "Nemotron · определение говорящих",
          "[3/4]": "GigaAM · распознавание речи", "[4/4]": "Подготовка текста"}


class Studio(QueueActions, EditorActions):
    def __init__(self, window, data=DATA, assets=None):
        self.window, self.data = window, Path(data)
        self.data.mkdir(parents=True, exist_ok=True)
        self.workspace = tempfile.TemporaryDirectory(prefix="session-", dir=self.data)
        self.work = Path(self.workspace.name)
        self.assets = Path(assets or os.environ.get("STUDIO_CUDA_ASSETS", ROOT))
        self.ffmpeg = executable(ROOT, "ffmpeg", "ffmpeg")
        self.voices = Voices(RUNTIME, self.data / "voices.json")
        self.events = queue.Queue()
        self.jobs = JobQueue(self.data)
        self.queue_window = self.current_job = self.cancel_path = self.auto_open_id = None
        self.worker = self.worker_key = None
        self.last_job_finished = 0
        self.watch_error = None
        self.filter_ids, self.play_starts = ["all"], []
        self.play_ends = []
        self.playing_row = None
        self.project = self.project_path = self.media = self.input = self.recording = self.recorder = None
        self.embedded = self.dirty = self.busy = False
        self.selected = None
        self.play_serial = 0
        self.play_button = None
        self.play_stop = None
        self.audio_workers = []
        self.closing = False
        self.help_window = None
        self.devices = []
        self.model_stage = None
        self.model_split = True
        self.animation = 0
        self.showing_recorder = False

        window.title("Транскрибатор")
        icon = ROOT / "studio.ico"
        if icon.is_file() and not MAC:
            window.iconbitmap(default=str(icon))
        window.geometry(f"{min(1060, window.winfo_screenwidth() - 50)}x"
                        f"{max(675, min(770, window.winfo_screenheight() - 85))}")
        window.minsize(940, 675)
        window.configure(bg=CREAM)
        window.protocol("WM_DELETE_WINDOW", self.close)
        self.style()
        base = ttk.Frame(window, padding=(24, 16))
        base.pack(fill="both", expand=True)
        header = ttk.Frame(base)
        header.pack(fill="x")
        self.help_btn = self.button(header, "Инструкция", self.help, side="right")
        info = ROOT / "help.png"
        if info.is_file():
            self.help_image = tk.PhotoImage(file=info)
            self.help_btn.configure(image=self.help_image, text="", width=3)
        self.mic_button = tk.Canvas(header, width=38, height=38, bg=CREAM,
                                    highlightthickness=0, cursor="hand2", takefocus=True)
        self.mic_button.pack(side="left")
        from PIL import Image, ImageDraw, ImageTk
        mic = Image.new("RGBA", (152,152), CREAM)
        draw = ImageDraw.Draw(mic)
        draw.ellipse((4,4,148,148), fill=GREEN)
        draw.rounded_rectangle((64,34,88,88), radius=12, fill=PAPER)
        draw.arc((48,51,104,108), start=0, end=180, fill=PAPER, width=7)
        draw.line((76,108,76,124), fill=PAPER, width=7)
        draw.line((61,124,91,124), fill=PAPER, width=7)
        self.microphone_icon = ImageTk.PhotoImage(mic.resize((38,38),Image.Resampling.LANCZOS))
        self.mic_button.create_image(19,19,image=self.microphone_icon)
        self.mic_button.bind("<Button-1>", lambda _: self.switch_recorder())
        self.mic_button.bind("<Return>", lambda _: self.switch_recorder())
        self.mic_button.bind("<space>", lambda _: self.switch_recorder())
        self.return_button = ttk.Button(header, text="← К расшифровке", command=self.switch_recorder)

        self.gpu_name = None
        self.cpu_name = "Процессор"
        if sys.platform == "win32":
            import winreg
            try:
                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
                    self.cpu_name = winreg.QueryValueEx(key, "ProcessorNameString")[0].strip()
            except OSError:
                pass
        self.hardware_status = tk.StringVar(value="Проверяем устройства обработки…")
        ttk.Label(header, textvariable=self.hardware_status, style="Muted.TLabel").pack(side="right", padx=12)
        self.content = ttk.Frame(base)
        self.content.pack(fill="both", expand=True, pady=(13, 9))
        self.transcript = ttk.Frame(self.content, padding=(0, 4))
        self.transcript.pack(fill="both", expand=True)
        self.recorder_tab = ttk.Frame(self.content, padding=(10, 14))
        self.status = tk.StringVar(value=self.jobs.recovery_notice or "Выберите запись или откройте проект")
        status_row = self.row(base, (2, 5))
        self.processing_time = tk.StringVar(value="")
        ttk.Label(status_row, textvariable=self.processing_time, foreground=GREEN,
                  font=("Segoe UI", 10, "bold")).pack(side="right", padx=(12, 0))
        ttk.Label(status_row, textvariable=self.status, style="Muted.TLabel", wraplength=620).pack(side="left")
        progress_row = self.row(base)
        self.remaining = tk.StringVar(value="")
        ttk.Label(progress_row, textvariable=self.remaining, style="Muted.TLabel").pack(side="right", padx=(8, 0))
        self.progress = ttk.Progressbar(progress_row, mode="determinate")
        self.progress.pack(fill="x", side="left", expand=True)
        self.cancel_btn = self.button(progress_row, "Отменить обработку", self.cancel_processing, side="right")
        status_row.pack_forget()
        progress_row.pack_forget()
        progress_row.pack(side="bottom", fill="x", pady=(4, 0))
        status_row.pack(side="bottom", fill="x", pady=(2, 5))
        self.content.pack_forget()
        self.content.pack(fill="both", expand=True, pady=(13, 9))
        self.build_transcript()
        self.welcome = ttk.Frame(self.transcript, height=250)
        self.welcome.pack_propagate(False)
        center = ttk.Frame(self.welcome)
        center.place(relx=.5, y=8, anchor="n")
        self.welcome_title = ttk.Label(center, text="Расшифровка аудио и видео", font=("Segoe UI", 23, "bold"))
        self.welcome_title.pack(pady=(0, 10))
        ttk.Label(center, text="Выберите один или несколько аудио- или видеофайлов", style="Muted.TLabel").pack(pady=(0, 18))
        self.source_card = ttk.Label(center, text="", wraplength=650, justify="center", font=("Segoe UI", 12))
        self.source_card.pack(pady=(8, 14))
        self.welcome_action = self.button(center, "Выбрать файлы…", self.choose_media, action=True)
        self.welcome_action.pack_configure(side="top", anchor="center", padx=0)
        self.build_recorder()
        self.cancel_btn.pack_forget()
        if self.jobs.jobs:
            self.show_queue()
        window.bind("<Control-f>", lambda _: self.find_entry.focus_set())
        window.bind("<Control-z>", self.undo_edit)
        if MAC:
            window.bind("<Command-f>", lambda _: self.find_entry.focus_set())
            window.bind("<Command-z>", self.undo_edit)
        self.refresh_controls()
        threading.Thread(target=self.detect_hardware, daemon=True).start()
        window.after(50, self.poll)
        window.after(1000, self.queue_tick)

    def style(self):
        style = ttk.Style(self.window)
        style.theme_use("clam")
        style.configure(".", background=CREAM, foreground=INK, font=("Segoe UI", 10))
        self.participant_switch_style(style)
        style.configure("Muted.TLabel", foreground=SOFT)
        style.configure("TButton", padding=(9, 6), bordercolor="#d9ddd4", relief="flat")
        style.map("TButton", background=[("active", SAGE)], foreground=[("disabled", "#7d877f")])
        style.configure("Action.TButton", background=GREEN, foreground=PAPER, padding=(18, 11), font=("Segoe UI", 11, "bold"))
        style.map("Action.TButton", background=[("disabled", "#e0e1d8"), ("active", "#355642")],
                  foreground=[("disabled", "#647069")])
        style.configure("Treeview", background=PAPER, fieldbackground=PAPER, rowheight=32, borderwidth=0, font=("Segoe UI", 11))
        style.map("Treeview", background=[("selected", SAGE)], foreground=[("selected", INK)])
        style.configure("Horizontal.TProgressbar", background="#8aa996", troughcolor="#e4e6dc", thickness=5)
    def detect_hardware(self):
        candidates = [self.data / "cuda", self.assets, ROOT.parent]
        for path in dict.fromkeys(candidates):
            if (path / "ready.json").is_file():
                try:
                    ready = json.loads((path / "ready.json").read_text(encoding="utf-8"))
                    if Path(ready["base_runtime"]).resolve() != RUNTIME.resolve():
                        continue
                except (OSError, ValueError, KeyError, TypeError):
                    continue
            python = path / "venv/Scripts/python.exe"
            if not (python.is_file() and (path / "NeMoSpeech/bin/nemo-speech.exe").is_file()
                    and ((path / "ready.json").is_file() or (path / "GigaAM/model.safetensors").is_file())):
                continue
            try:
                probe = subprocess.run([str(python), "-I", "-c",
                    "import torch; print(torch.cuda.get_device_name(0) if torch.cuda.is_available() else '')"],
                    capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=25,
                    creationflags=HIDE)
                name = probe.stdout.strip()
                if probe.returncode == 0 and name:
                    self.events.put(("hardware", (path, name)))
                    return
            except (OSError, subprocess.TimeoutExpired):
                continue
        self.events.put(("hardware", (ROOT, None)))

    def install_cuda(self):
        if self.busy:
            messagebox.showinfo("NVIDIA", "Дождитесь завершения обработки.", parent=self.window)
            return
        if not messagebox.askyesno("Ускорение NVIDIA", "Будут загружены официальные компоненты PyTorch CUDA и NeMo. "
                "Требуются интернет, совместимый драйвер NVIDIA и не менее 10 ГБ свободного места. "
                "Установка откроется в отдельном окне. После завершения перезапустите приложение. Продолжить?", parent=self.window):
            return
        self.close_worker()
        subprocess.Popen([str(python_executable(RUNTIME)), "-I", "-X", "utf8",
                          str(ROOT / "scripts/setup_cuda.py"), str(self.data / "cuda")],
                         creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0))

    def hardware_changed(self, result):
        self.assets, self.gpu_name = result
        self.device_menu.delete(0, "end")
        options = [("Авто", "Авто · " + (self.gpu_name or self.cpu_name)),
                   ("Процессор", "Процессор · " + self.cpu_name)]
        if self.gpu_name:
            options.append(("NVIDIA CUDA", "Видеокарта · " + self.gpu_name))
        self.device.configure(values=[key for key, label in options])
        for key, label in options:
            self.device_menu.add_radiobutton(label=label, value=key, variable=self.device_choice,
                                            command=self.select_device)
        if not self.gpu_name:
            self.device_menu.add_separator()
            self.device_menu.add_command(label="Установить ускорение NVIDIA…", command=self.install_cuda)
        if not self.busy:
            self.select_device()

    def select_device(self):
        if self.busy:
            self.device_choice.set(self.device.get())
            return
        self.device.set(self.device_choice.get())
        selected = self.gpu_name if self.device.get() != "Процессор" and self.gpu_name else self.cpu_name
        self.hardware_status.set("Выбрано · " + selected)

    def participant_switch_style(self, style):
        from PIL import Image, ImageDraw, ImageTk
        self.participant_icons = []
        for on in (False, True):
            picture = Image.new("RGBA", (176, 80), CREAM)
            draw = ImageDraw.Draw(picture)
            draw.rounded_rectangle((2, 4, 142, 76), radius=36, fill=GREEN if on else "#9ba79e")
            x = 74 if on else 10
            draw.ellipse((x, 12, x+56, 68), fill=PAPER)
            self.participant_icons.append(ImageTk.PhotoImage(picture.resize((44,20), Image.Resampling.LANCZOS)))
        style.element_create("Participant.indicator", "image", self.participant_icons[0],
                             ("selected", self.participant_icons[1]))
        style.layout("Participant.TCheckbutton", [("Checkbutton.padding", {"children": [
            ("Participant.indicator", {"side": "left", "sticky": ""}),
            ("Checkbutton.label", {"side": "left"})]})])

    def help(self):
        if self.help_window and self.help_window.winfo_exists():
            self.help_window.lift()
            return
        popup = self.help_window = tk.Toplevel(self.window)
        popup.title("Как пользоваться приложением")
        popup.transient(self.window)
        popup.resizable(False, False)
        panel = ttk.Frame(popup, padding=23)
        panel.pack(fill="both", expand=True)
        ttk.Label(panel, text="Быстрый старт", image=getattr(self, "help_image", ""),
                  compound="left", font=("Georgia", 21)).pack(anchor="w", pady=(0, 12))
        for title, body in (
            ("1 · Добавьте запись", "Откройте аудио или видео. Чтобы записать голос в приложении, "
             "выберите «Диктофон», остановите запись и нажмите «Использовать запись»."),
            ("2 · Запустите расшифровку", "Нажмите «Расшифровать» или «Расшифровать все». По завершении рядом со строкой состояния "
             "появится время обработки."),
            ("3 · Проверьте текст", "Выберите реплику, чтобы прослушать её или подписать говорящего. "
             "Нажмите на время в таблице, чтобы слушать запись дальше. Поиск, фильтр и «Спорные» помогают вычитать текст."),
            ("4 · Сохраните результат", "Для дальнейшей работы сохраните проект. Для чтения или отправки "
             "нажмите «Сохранить файл…» и выберите формат. Несколько файлов выбираются одновременно. Наблюдение за папкой доступно в меню «Файл»."),
        ):
            ttk.Label(panel, text=title, font=("Segoe UI", 10, "bold")).pack(anchor="w")
            ttk.Label(panel, text=body, style="Muted.TLabel", justify="left", wraplength=500).pack(anchor="w", pady=(3, 10))
        self.button(panel, "Закрыть", popup.destroy, side="right")
        popup.update_idletasks()
        x = self.window.winfo_rootx() + (self.window.winfo_width() - popup.winfo_reqwidth()) // 2
        y = self.window.winfo_rooty() + (self.window.winfo_height() - popup.winfo_reqheight()) // 2
        popup.geometry(f"+{max(0, x)}+{max(0, y)}")
        popup.bind("<Escape>", lambda _: popup.destroy())

    def draw_models(self):
        c = self.models
        width = c.winfo_width()
        if width < 360:
            return
        c.delete("all")
        active = self.model_stage in ("[1/4]", "[2/4]", "[3/4]", "[4/4]")
        x, y = 28, 29
        c.create_polygon(x-17,y-9,x-17,y-25,x-3,y-14, fill="#c78255", outline="")
        c.create_polygon(x+17,y-9,x+17,y-25,x+3,y-14, fill="#c78255", outline="")
        c.create_oval(x-20,y-16,x+20,y+18,fill="#d99a6c",outline="")
        c.create_polygon(x-18,y,x,y+18,x+18,y,x,y+7,fill="#fff4df",outline="")
        for eye in (-8,8):
            c.create_oval(x+eye-2,y-5,x+eye+1,y-2,fill=INK,outline="")
        c.create_oval(x-2,y+7,x+2,y+10,fill=INK,outline="")
        c.create_rectangle(57,18,89,48,fill=PAPER,outline="#acb6a8")
        for line in range(3):
            c.create_line(62,26+line*6,82,26+line*6,fill="#bac5b4")
        if self.model_stage == "[2/4]":
            for radius in (5, 10):
                c.create_arc(39-radius, 5-radius, 39+radius, 5+radius, start=280, extent=120,
                             outline=GREEN, width=1 + (self.animation // 5) % 2, style="arc")
        offset = 3*sin(self.animation*.5) if self.model_stage == "[3/4]" else 0
        c.create_line(78+offset,35,91+offset,17,fill=GREEN,width=3)
        labels = {"[1/4]":"Подготавливаем запись", "[2/4]":"Различаем голоса · Nemotron",
                  "[3/4]":"Записываем речь · GigaAM", "[4/4]":"Готовим результат", "done":"Готово — запись распознана"}
        c.create_text(110,30,text=labels.get(self.model_stage,"Готово — запись распознана" if self.project else "Выберите запись для распознавания" if not self.input else "Запись готова к распознаванию"),anchor="w",fill=INK,font=("Segoe UI",11))

    def button(self, row, text, callback, *, side="left", action=False):
        widget = ttk.Button(row, text=text, command=callback, style="Action.TButton" if action else "TButton")
        widget.pack(side=side, padx=(0, 6))
        return widget

    def row(self, parent, padding=(0, 0)):
        row = ttk.Frame(parent)
        row.pack(fill="x", pady=padding)
        return row

    def build_transcript(self):
        toolbar = self.row(self.transcript)
        self.choose_btn = self.button(toolbar, "Выбрать файлы…", self.choose_media)
        self.open_btn = self.button(toolbar, "Открыть проект…", self.request_open)
        self.save_btn = self.button(toolbar, "Сохранить работу", self.request_save)
        self.link_btn = self.button(toolbar, "Найти запись…", self.relink)

        self.run_btn = self.button(toolbar, "Расшифровать", self.start_transcription, side="right", action=True)
        self.filename = tk.StringVar(value="")
        ttk.Label(self.transcript, textvariable=self.filename, style="Muted.TLabel", wraplength=830).pack(anchor="w", pady=(6, 0))
        options = self.options_row = self.row(self.transcript, (9, 10))
        try:
            self.preferences = json.loads((self.data / "preferences.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.preferences = {}
        if not isinstance(self.preferences, dict):
            self.preferences = {}
        self.split = tk.BooleanVar(value=self.preferences.get("separate", True))
        self.use_profiles = tk.BooleanVar(value=False)
        self.split_check = ttk.Checkbutton(options, text="Разделять участников", variable=self.split,
                                           command=self.split_changed, style="Participant.TCheckbutton")
        self.split_check.pack(side="left")
        self.profile_check = ttk.Checkbutton(options, text="Узнавать знакомые голоса", variable=self.use_profiles,
                                             style="TCheckbutton")
        self.profile_check.pack(side="left", padx=12)
        self.profile_check.configure(command=lambda: self.status.set("Имена будут предложены по ранее сохранённым образцам голоса" if self.use_profiles.get() else "Режим знакомых голосов выключен"))
        self.device = ttk.Combobox(options, values=["Авто", "Процессор"] + (
            ["NVIDIA CUDA"] if self.assets != ROOT else []), width=15, state="readonly")
        self.device.set("Авто")

        model_row = self.row(self.transcript, (0, 9))
        self.summary = tk.StringVar(value="")

        self.models = tk.Canvas(model_row, height=52, bg=CREAM, highlightthickness=0)
        self.models.pack(side="left", fill="x", expand=True)
        self.models.bind("<Configure>", lambda _: self.draw_models())
        self.results_frame = ttk.Frame(self.transcript)
        self.results_frame.pack(fill="both", expand=True)
        editor = self.row(self.results_frame, (0, 7))
        self.voices_btn = self.button(editor, "Все говорящие", self.speaker_dialog)
        self.clean_btn = self.button(editor, "Подготовить для чтения", self.cleanup_dialog)
        self.build_tools(self.results_frame)
        self.search_tools = self.find_entry.master
        self.version = ttk.Combobox(self.find_entry.master, values=("Текст с правками", "Вариант для чтения", "Как распознано"),
                                    state="readonly", width=21)
        self.version.current(0)

        self.version.bind("<<ComboboxSelected>>", self.version_changed)
        self.version.pack(in_=self.find_entry.master, side="right")
        editor.pack_forget()
        self.show_times = tk.BooleanVar(value=False)
        self.queue_visible = tk.BooleanVar(value=False)
        self.show_speakers = tk.BooleanVar(value=True)
        table_options = self.row(self.results_frame, (0, 6))
        ttk.Checkbutton(table_options, text="Таймкоды", variable=self.show_times, command=self.refresh_controls).pack(side="left", padx=(0, 12))
        self.speakers_toggle = ttk.Checkbutton(table_options, text="Говорящие", variable=self.show_speakers, command=self.refresh_controls)
        self.speakers_toggle.pack(side="left")
        ttk.Label(table_options, textvariable=self.summary, style="Muted.TLabel").pack(side="right")
        view = tk.Menu(self.window, tearoff=False)
        view.add_checkbutton(label="Список записей", variable=self.queue_visible, command=self.toggle_queue)
        view.add_checkbutton(label="Показывать таймкоды", variable=self.show_times, command=self.refresh_controls)
        device_menu = self.device_menu = tk.Menu(view, tearoff=False)
        self.device_choice = tk.StringVar(value=self.device.get())
        for name in self.device.cget("values"):
            device_menu.add_radiobutton(label=name, variable=self.device_choice,
                                        command=self.select_device)
        view.add_cascade(label="Устройство обработки", menu=device_menu)
        files = tk.Menu(self.window, tearoff=False)
        files.add_command(label="Открыть проект…", command=self.request_open)
        files.add_command(label="Сохранить проект…", command=self.request_save)
        files.add_command(label="Наблюдать за папкой…", command=self.set_watch_folder)
        files.add_command(label="Отключить наблюдение", command=self.stop_watch_folder)
        edit_menu = tk.Menu(self.window, tearoff=False)
        edit_menu.add_command(label="Подготовить для чтения…", command=self.cleanup_dialog)
        edit_menu.add_command(label="Найти и заменить…", command=self.replace_dialog)
        edit_menu.add_command(label="Отменить правку", command=self.undo_edit)
        menu = tk.Menu(self.window)
        menu.add_cascade(label="Файл", menu=files)
        menu.add_cascade(label="Правка", menu=edit_menu)
        menu.add_cascade(label="Вид", menu=view)
        self.window.configure(menu=menu)
        edit_menu.add_command(label="Участники и знакомые голоса…", command=self.speaker_dialog)
        self.file_menu, self.edit_menu = files, edit_menu
        for widget in (self.open_btn, self.save_btn, self.clean_btn, self.replace_btn, self.undo_btn, self.voices_btn):
            widget.pack_forget()
        table_frame = ttk.Frame(self.results_frame)
        table_frame.pack(fill="both", expand=True)
        self.table = ttk.Treeview(table_frame, show="headings", columns=("time", "speaker", "text", "review"),
                                  selectmode="browse", height=4)
        for column, title, size in (("time", "Время", 70), ("speaker", "Говорящий", 135), ("text", "Реплика", 465),
                                    ("review", "Проверка", 145)):
            self.table.heading(column, text=title, anchor="w")
            self.table.column(column, width=size, minwidth=size if column != "text" else 140, stretch=column == "text")
        scroll = ttk.Scrollbar(table_frame, orient="vertical", command=self.table.yview)
        self.table.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.table.pack(side="left", fill="both", expand=True)
        self.empty_table = ttk.Label(self.table, text="Расшифрованные реплики появятся здесь", style="Muted.TLabel")
        self.table.bind("<<TreeviewSelect>>", self.select_turn)
        self.table.bind("<Double-1>", self.table_double_click)
        self.table.bind("<ButtonRelease-1>", self.timestamp_click)
        self.table.bind("<F2>", lambda _: self.rename_selected_speaker())
        self.table.tag_configure("review", foreground="#805022")
        self.table.tag_configure("playing", background=SAGE)
        self.build_player(self.results_frame)
        self.edit_label = ttk.Label(self.results_frame, text="Редактирование реплики · правки применяются автоматически", style="Muted.TLabel")
        self.edit_label.pack(anchor="w")
        self.text = tk.Text(self.results_frame, height=2, wrap="word", background=PAPER, fg=INK,
                            relief="flat", padx=10, pady=8, font=("Segoe UI", 11))
        self.text.pack(fill="x", pady=(7, 5))
        self.text.bind("<FocusOut>", lambda _: self.commit_edit())
        self.text.bind("<Control-Return>", lambda _: (self.commit_edit(), "break")[1])
        editbar = self.row(self.results_frame, (0, 7))
        self.play_btn = self.button(editbar, "▶ Слушать реплику", self.play_turn)
        self.speaker_choice = ttk.Combobox(editbar, state="disabled", width=23)

        self.speaker_choice.bind("<<ComboboxSelected>>", self.assign_speaker)
        self.speaker_choice.set("Говорящий в реплике")
        self.rename_btn = self.button(editbar, "Подписать говорящего", self.rename_selected_speaker)
        self.review_btn = self.button(editbar, "Отметить проверенным", self.toggle_reviewed, side="right")
        footer = self.row(self.results_frame)

        self.formats = ttk.Combobox(footer, values=list(FORMATS), state="readonly", width=9)
        self.formats.current(0)

        self.export_timestamps = tk.BooleanVar(value=True)

        self.export_btn = self.button(footer, "Сохранить файл…", self.export_dialog, action=True)
        # Reserve controls below the table before allocating expandable space.
        children = list(self.results_frame.winfo_children())
        trailing = children[children.index(table_frame) + 1:]
        for widget in trailing:
            if widget.winfo_manager():
                widget.pack_forget()
        for widget in reversed(trailing):
            if widget is not self.formats:
                widget.pack(side="bottom", fill="x", pady=3)
        self.result_details = trailing
        self.table_options = table_options
        table_frame.pack_forget()
        table_frame.pack(fill="both", expand=True)


    def build_recorder(self):
        ttk.Label(self.recorder_tab, text="Диктофон", font=("Georgia", 22)).pack(anchor="w")
        ttk.Label(self.recorder_tab, text="Начните запись. После остановки её можно прослушать или передать в расшифровку.",
                  style="Muted.TLabel").pack(anchor="w", pady=(4, 17))
        row = self.row(self.recorder_tab, (0, 12))
        self.mic_name = tk.StringVar(value="Системный микрофон по умолчанию")
        ttk.Label(row, textvariable=self.mic_name, wraplength=670).pack(side="left", padx=(0, 8))
        self.mic_refresh = self.button(row, "Настройки звука", self.open_sound_settings, side="right")
        self.record_clock = tk.StringVar(value="00:00")
        ttk.Label(self.recorder_tab, textvariable=self.record_clock, font=("Segoe UI", 34)).pack(anchor="w")
        fox = tk.Canvas(self.recorder_tab, width=110, height=60, bg=CREAM, highlightthickness=0)
        fox.pack(anchor="w", pady=5)
        fox.create_polygon(15,35,18,8,35,20,52,8,57,35,36,52, fill="#d99a6c", outline="")
        fox.create_polygon(18,33,36,49,54,33,36,38, fill="#fff4df", outline="")
        for x in (27,44):
            fox.create_oval(x,27,x+3,30,fill=INK,outline="")
        fox.create_oval(33,38,38,42,fill=INK,outline="")
        fox.create_oval(76,15,88,36,fill=GREEN,outline="")
        fox.create_arc(71,21,93,43,start=180,extent=180,style="arc",outline=GREEN,width=2)
        fox.create_line(82,43,82,52,fill=GREEN,width=2)
        fox.create_line(75,52,89,52,fill=GREEN,width=2)
        self.level = ttk.Progressbar(self.recorder_tab)
        self.level.pack(fill="x", pady=(4, 16))
        actions = self.row(self.recorder_tab)
        self.record_btn = self.button(actions, "Начать запись", self.toggle_record, action=True)
        self.record_play = self.button(actions, "▶ Прослушать", self.preview_recording)
        self.record_save = self.button(actions, "Сохранить WAV…", self.save_recording)
        self.record_asr = self.button(actions, "Использовать запись", self.recording_to_input, side="right", action=True)

    def switch_recorder(self):
        self.commit_edit()
        self.stop_play()
        self.showing_recorder = not self.showing_recorder
        if self.showing_recorder:
            self.transcript.pack_forget()
            self.recorder_tab.pack(fill="both", expand=True)
            self.mic_button.pack_forget()
            self.return_button.pack(side="left")
        else:
            self.recorder_tab.pack_forget()
            self.transcript.pack(fill="both", expand=True)
            self.return_button.pack_forget()
            self.mic_button.pack(side="left")
        if self.showing_recorder and not self.busy and not self.recorder:
            self.load_microphones()

    def open_sound_settings(self):
        try:
            sound_settings()
        except OSError as exc:
            self.error(exc)

    def load_microphones(self):
        try:
            self.devices = microphone_options()
            if self.devices:
                self.mic_name.set("Микрофон · " + self.devices[0][1])
                self.status.set("Готов к записи")
            else:
                self.mic_name.set("Микрофон не выбран")
                self.status.set("Выберите устройство ввода в системных настройках звука")
        except Exception as exc:
            self.error(exc)
        self.refresh_controls()

    def refresh_controls(self):
        active = not self.busy and self.recorder is None
        if not active:
            self.close_export_panel()
        ready_input = bool(self.input or self.project or self.jobs.jobs)
        if ready_input:
            self.welcome.pack_forget()
            if not self.options_row.winfo_manager():
                self.options_row.pack(fill="x", pady=(9, 10), **({"before": self.results_frame} if self.results_frame.winfo_manager() else {}))
            if not self.choose_btn.winfo_manager():
                self.choose_btn.pack(side="left", padx=6)
            if not self.run_btn.winfo_manager():
                self.run_btn.pack(side="right", padx=6)
        else:
            if not self.options_row.winfo_manager():
                self.options_row.pack(fill="x", before=self.results_frame, pady=(9, 10))
            self.choose_btn.pack_forget()
            self.run_btn.pack_forget()
            if not self.welcome.winfo_manager():
                self.welcome.pack(fill="x", before=self.options_row, pady=(6, 12))

        if not (self.input or self.project or self.busy):
            self.choose_btn.pack_forget()
        if not self.input or not (self.project or self.busy):
            self.run_btn.pack_forget()

        current = self.project is not None
        if not current and not self.busy:
            if not self.welcome.winfo_manager():
                self.welcome.pack(fill="x", before=self.options_row, pady=(6, 12))
            paths = getattr(self, "pending_files", None) or ([self.input] if self.input else [])
            self.welcome_title.configure(text="Записи готовы к расшифровке" if paths else "Расшифровка аудио и видео")
            self.source_card.configure(text="\n".join(Path(path).name for path in paths[:4]) + (f"\nЕщё файлов · {len(paths)-4}" if len(paths)>4 else ""))
            self.welcome_action.configure(text=f"Расшифровать все ({len(paths)})" if len(paths)>1 else "Расшифровать" if paths else "Выбрать файлы…",
                                          command=self.start_transcription if paths else self.choose_media)
        else:
            self.welcome.pack_forget()
        diar = current and self.project["diarization_enabled"]
        row = current and self.selected is not None
        edit = row and self.version.current() != 2
        conditions = (
            (self.choose_btn, active), (self.open_btn, active), (self.run_btn, active and self.input),
            (self.save_btn, active and current), (self.link_btn, active and current),
            (self.voices_btn, active and diar), (self.clean_btn, active and current),
            (self.export_btn, active and current), (self.rename_btn, active and row and diar and self.version.current() != 2),
            (self.play_btn, active and row and self.media), (self.split_check, active),
            (self.profile_check, active and self.split.get()), (self.record_btn, self.devices and not self.busy),
            (self.mic_refresh, active), (self.record_play, active and self.recording),
            (self.record_save, active and self.recording), (self.record_asr, active and self.recording),
            (self.master_play, active and current and self.media), (self.seekbar, active and current and self.media),
            (self.find_entry, active and current), (self.review_toggle, active and diar),
            (self.undo_btn, active and current and bool(self.undo_stack)),
            (self.replace_btn, active and current and self.version.current() != 2),
            (self.review_btn, active and row and diar and self.version.current() != 2),
        )
        for widget, enabled in conditions:
            widget.configure(state="normal" if enabled else "disabled")
        if self.current_job and not self.cancel_btn.winfo_manager():
            self.cancel_btn.pack(side="right", padx=6)
        elif not self.current_job:
            self.cancel_btn.pack_forget()
        for menu, index, widget in ((self.file_menu, 0, self.open_btn), (self.file_menu, 1, self.save_btn),
                                    (self.edit_menu, 0, self.clean_btn), (self.edit_menu, 1, self.replace_btn),
                                    (self.edit_menu, 2, self.undo_btn), (self.edit_menu, 3, self.voices_btn)):
            menu.entryconfigure(index, state="disabled" if widget.instate(["disabled"]) else "normal")
        self.cancel_btn.configure(state="normal" if self.current_job and self.cancel_path and not self.cancel_path.exists()
                                  else "disabled")
        if current and not self.media:
            if not self.link_btn.winfo_manager():
                self.link_btn.pack(side="left", padx=(0, 6))
        else:
            self.link_btn.pack_forget()
        if row and diar and edit:
            if not self.speaker_choice.winfo_manager():
                self.speaker_choice.pack(side="left", padx=8)
        else:
            self.speaker_choice.pack_forget()
        self.speaker_choice.configure(state="readonly" if active and row and diar and self.version.current() == 0 else "disabled")
        self.filter_speaker.configure(state="readonly" if active and diar else "disabled")
        reviewed = row and self.selected in self.project.get("reviewed_turns", [])
        self.review_btn.configure(text="Вернуть на проверку" if reviewed else "Отметить проверенным")
        for widget in (self.device, self.formats, self.version):
            widget.configure(state="readonly" if active else "disabled")
        self.text.configure(state="normal" if active and edit else "disabled")
        if current and not self.results_frame.winfo_manager():
            self.results_frame.pack(fill="both", expand=True)
        elif not current and not self.results_frame.winfo_manager():
            self.results_frame.pack(fill="both", expand=True)
        self.speakers_toggle.configure(state="normal" if active and diar else "disabled")
        if current:
            if not self.search_tools.winfo_manager():
                self.search_tools.pack(fill="x", before=self.table_options if self.table_options.winfo_manager() else self.table.master, pady=(0, 7))
            self.empty_table.place_forget()
            if not self.table_options.winfo_manager():
                self.table_options.pack(fill="x", before=self.table.master, pady=(0, 6))
            for widget in reversed(self.result_details):
                if not widget.winfo_manager():
                    widget.pack(side="bottom", fill="x", pady=3)
        else:
            self.search_tools.pack_forget()
            self.empty_table.place(relx=.5, rely=.5, anchor="center")
            self.table_options.pack_forget()
            for widget in self.result_details:
                widget.pack_forget()
        self.table.configure(displaycolumns=(["time"] if self.show_times.get() else []) + (["speaker"] if diar and self.show_speakers.get() else []) + ["text"] + (["review"] if self.only_review.get() else []))
        for widget, visible in ((self.profile_check, self.split.get()), (self.review_btn, row and diar and self.only_review.get()), (self.rename_btn, row and diar)):
            if visible and not widget.winfo_manager():
                widget.pack(side="left", padx=6)
            elif not visible:
                widget.pack_forget()
        if not self.models.master.winfo_manager():
            self.models.master.pack(fill="x", before=self.results_frame, pady=(0, 9))
        if not self.busy:
            self.draw_models()

    def set_percent(self, percent, *, complete=False):
        self.progress.stop()
        self.progress.configure(mode="determinate", value=percent)
        self.remaining.set("100% · готово" if complete else f"{int(percent)}% аудио")

    def split_changed(self):
        self.preferences["separate"] = self.split.get()
        (self.data / "preferences.json").write_text(json.dumps(self.preferences), encoding="utf-8")
        self.model_stage = None
        self.progress.configure(value=0)
        self.remaining.set("")
        self.refresh_controls()

    def error(self, exc):
        self.status.set("Операция не завершилась")
        messagebox.showerror("Транскрибатор", str(exc), parent=self.window)

    def background(self, kind, fn, status):
        self.busy = True
        self.status.set(status)
        self.progress.configure(value=0, mode="indeterminate")
        self.progress.start(14)
        self.remaining.set("")
        self.refresh_controls()

        def run():
            try:
                self.events.put((kind, fn()))
            except Exception as exc:
                self.events.put(("error", str(exc)))
        threading.Thread(target=run, daemon=True).start()

    def finish_job(self):
        self.busy = False
        self.progress.stop()
        self.progress.configure(mode="determinate", value=0)
        self.remaining.set("")
        self.refresh_controls()

    def poll(self):
        try:
            self.process_events()
        finally:
            self.window.after(50, self.poll)

    def process_events(self):
        while not self.events.empty():
            kind, value = self.events.get_nowait()
            if kind in ("stage", "progress") and self.cancel_path and self.cancel_path.exists():
                continue
            if kind == "hardware":
                self.hardware_changed(value)
            elif kind == "actual-device":
                label = self.gpu_name if value == "cuda" else self.cpu_name
                self.hardware_status.set("Обработка · " + (label or "NVIDIA CUDA"))
            elif kind == "stage":
                self.status.set(STAGES[value])
                self.model_stage = value
                self.progress.stop()
                self.progress.configure(value=0, mode="indeterminate")
                self.progress.start(14)
                self.remaining.set("Подготовка" if value == "[1/4]" else "Говорящие" if value == "[2/4]"
                                   else "Распознавание" if value == "[3/4]" else "Сохранение")
            elif kind == "progress":
                done, total = value
                self.set_percent(min(100, 100 * done / max(total, .001)))
                self.status.set(f"GigaAM · распознано {timecode(done)} из {timecode(total)}")
                if self.current_job:
                    self.current_job["detail"] = self.status.get()
                    self.refresh_queue()
            elif kind == "queued-result":
                self.finish_queued_job(*value)
            elif kind == "recording":
                mic_name, raw_requested = value
                self.status.set(f"Идёт запись · {mic_name}" + ("" if raw_requested else " · системный режим"))
            elif kind == "record_level":
                seconds, peak = value
                self.record_clock.set(timecode(seconds))
                self.level.configure(value=peak * 100)
            elif kind == "record_done":
                self.recording, duration, overflows = value
                self.end_record()
                self.status.set(f"Запись готова · {timecode(duration)}" + (" · были пропуски звука" if overflows else ""))
            elif kind == "record_error":
                self.end_record()
                self.error(value)
            elif kind == "play":
                serial, path = value
                if self.play_serial == serial:
                    self.start_playback(path, serial)
            elif kind == "play_done":
                self.finish_play(value)
            elif kind == "play-position":
                self.show_position(*value)
            elif kind == "play_error":
                serial, exc = value
                if self.play_serial == serial:
                    self.stop_play()
                    self.error(exc)
            else:
                self.finish_job()
                if kind == "error":
                    if self.model_stage != "done":
                        self.model_stage = None
                    self.draw_models()
                    self.error(value)
                elif kind == "opened":
                    project, media, path, embedded = value
                    self.set_project(project, media, path, embedded)
                    self.status.set("Проект открыт" if media else "Проект открыт. Найдите исходную запись для прослушивания.")
                elif kind == "saved":
                    self.project_path, self.embedded, proceed = value
                    self.dirty = False
                    self.status.set(f"Проект сохранён · {self.project_path.name}")
                    if proceed:
                        proceed()
                elif kind == "exported":
                    self.status.set(f"Файл сохранён · {value.name}")
                elif kind == "profile":
                    self.status.set(f"Голос «{value}» сохранён на этом компьютере")
        if self.model_stage not in (None, "done") and self.busy:
            self.animation += 1
            self.draw_models()

    def choose_media(self):
        names = filedialog.askopenfilenames(parent=self.window, filetypes=MEDIA)
        if names:
            self.set_input(Path(names[0]))
            self.pending_files = list(names)
            self.filename.set(Path(names[0]).name if len(names) == 1 else f"Выбрано записей · {len(names)}")
            self.run_btn.configure(text=f"Расшифровать все ({len(names)})" if len(names) > 1 else "Расшифровать")
            self.show_queue()
            self.refresh_controls()
            self.queue_detail.set("Выбрано файлов · " + str(len(names)))
            self.queue_table.delete(*self.queue_table.get_children())
            self.refresh_queue()
            for i, name in enumerate(names):
                self.queue_table.insert("", "end", iid=f"pending-{i}", values=(Path(name).name, "Выбран", "—"))

    def set_input(self, media):
        self.pending_files = None
        self.input = Path(media)
        self.model_stage = None
        self.progress.configure(value=0)
        self.remaining.set("")
        self.filename.set(f"Для распознавания · {self.input.name}")
        self.run_btn.configure(text="Расшифровать")
        self.refresh_controls()

    def continue_with(self, action):
        self.commit_edit()
        if not self.dirty:
            action()
            return
        answer = messagebox.askyesnocancel("Несохранённые правки", "Сохранить текущий проект?", parent=self.window)
        if answer:
            self.request_save(proceed=action)
        elif answer is False:
            action()

    def start_transcription(self):
        if self.input and not self.busy and self.recorder is None:
            self.continue_with(self.run_transcription)

    def run_transcription(self):
        try:
            added = self.add_jobs(getattr(self, "pending_files", None) or [self.input], self.job_options())
        except OSError as exc:
            self.error(exc)
            return
        if added:
            self.pending_files = None
            self.run_btn.configure(text="Расшифровать")
            if self.queue_window and self.queue_window.winfo_exists():
                for item in self.queue_table.get_children():
                    if item.startswith("pending-"):
                        self.queue_table.delete(item)
            self.auto_open_id = added[0]["id"]
            self.begin_queued_job(added[0])

    def begin_queued_job(self, job):
        self.commit_edit()
        self.stop_play()
        options = job["options"]
        self.model_split = options["separate"]
        self.model_stage = "[1/4]"
        self.current_job = job
        folder = self.jobs.folder(job)
        folder.mkdir(parents=True, exist_ok=True)
        self.cancel_path = stop = folder / ("stop-" + uuid.uuid4().hex)
        job.update(state="running", detail="Запуск обработки")
        self.jobs.save()
        self.refresh_queue()

        def work():
            try:
                media = Path(job["file"])
                if source_stamp(media) != job["stamp"]:
                    raise ValueError("Исходный файл изменился. Добавьте его заново.")
                result = self.transcribe(media, checkpoint=folder / "checkpoint", stop=stop, **options)
                if result is None:
                    return "paused", None
                project, media, _, found = result
                if source_stamp(media) != job["stamp"]:
                    raise ValueError("Исходный файл изменился во время обработки.")
                project["voice_suggestions"] = {str(speaker): name for speaker, name in found.items()}
                save_project(self.jobs.result(job), project, media, False)
                try:
                    scratch = folder / "checkpoint"
                    if scratch.resolve() == self.jobs.root.resolve() / job["id"] / "checkpoint":
                        shutil.rmtree(scratch)
                except OSError:
                    pass
                return "ready", result
            except Exception as exc:
                return "failed", str(exc)
            finally:
                stop.unlink(missing_ok=True)
        self.background("queued-result", work, "Запуск · " + Path(job["file"]).name)

    def cancel_processing(self):
        if self.cancel_path and self.current_job:
            self.cancel_path.touch(exist_ok=True)
            self.status.set("Останавливаю. Готовые фрагменты будут сохранены.")
            self.current_job["detail"] = "Остановка с сохранением готовых фрагментов"
            self.refresh_controls()
            self.refresh_queue()

    def finish_queued_job(self, state, result):
        job = self.current_job
        self.current_job = self.cancel_path = None
        self.last_job_finished = time.monotonic()
        self.finish_job()
        job["state"] = state
        if state == "ready":
            project, media, device, found = result
            elapsed = job["elapsed"] = project["processing_seconds"]
            if job["options"].get("limit"):
                speed = project["duration"] / max(.1, elapsed)
                job["detail"] = f"CPU: {timecode(project['duration'])} аудио за {elapsed:.1f} с · {speed:.2f}×"
            else:
                job["detail"] = f"{timecode(project['duration'])} аудио · готовый проект"
            self.model_stage = "done"
            self.set_percent(100, complete=True)
            self.status.set("Готово · " + Path(job["file"]).name + (" · NVIDIA CUDA" if device == "cuda" else " · CPU"))
            if job["id"] == self.auto_open_id:
                self.set_project(project, media, self.jobs.result(job), False)
                if found:
                    self.suggest_names(found)
        else:
            self.model_stage = None
            job["detail"] = result if state == "failed" else "Готовые фрагменты сохранены. Нажмите «Возобновить»."
            text = job["detail"].splitlines()[-1] if job["detail"] else "Ошибка"
            self.status.set(text)
        if job["id"] == self.auto_open_id:
            self.auto_open_id = None
        self.jobs.save()
        self.draw_models()
        self.refresh_queue()

    def close_worker(self):
        process, self.worker, self.worker_key = self.worker, None, None
        if process:
            try:
                try:
                    process.stdin.close()
                except BrokenPipeError:
                    pass
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()
            finally:
                process.stdout.close()

    def transcribe(self, media, separate, familiar, device, checkpoint, stop, limit=None):
        started = time.perf_counter()
        addon = device != "cpu" and (self.assets / "ready.json").is_file()
        selected_assets = self.assets if device != "cpu" and not addon else ROOT
        external = selected_assets != ROOT
        python = selected_assets / "venv/Scripts/python.exe" if external else python_executable(RUNTIME)
        if addon:
            python = self.assets / "venv/Scripts/python.exe"
        args = [str(media),
                "--device", device, "--project-only", "--checkpoint", str(checkpoint), "--cancel-file", str(stop)]
        if limit:
            args += ["--limit", str(limit)]
        if not separate:
            args.append("--no-diarization")
        env = dict(os.environ, TRANSCRIPTION_ASSETS=str(selected_assets), HF_HOME=str(self.data / "cache"))
        if addon:
            env["TRANSCRIPTION_NEMO_PATH"] = str(self.assets / "NeMoSpeech/bin/nemo-speech.exe")
        key = (python, device)
        if limit or not self.worker or self.worker_key != key or self.worker.poll() is not None:
            self.close_worker()
            self.worker = subprocess.Popen([str(python), "-I", "-X", "utf8", "-u",
                                           str(ROOT / "scripts/transcribe.py"), "--worker"],
                                           stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                           stderr=subprocess.STDOUT, env=env, text=True, encoding="utf-8",
                                           errors="replace", creationflags=HIDE)
            self.worker_key = key
        result = None
        log = []
        code = None
        process = self.worker
        try:
            process.stdin.write(json.dumps(args, ensure_ascii=True) + "\n")
            process.stdin.flush()
            for line in process.stdout:
                line = line.strip()
                initial = line.split(maxsplit=1)[0] if line else ""
                if initial == "WORKER_STATUS:":
                    code = int(line.split()[1])
                    break
                elif initial == "DEVICE:":
                    self.events.put(("actual-device", line.split(":",1)[1].strip()))
                elif initial in STAGES:
                    self.events.put(("stage", initial))
                elif initial == "ASR:":
                    self.events.put(("progress", tuple(map(float, line.split()[1].split("/")))))
                elif line.startswith("Done in ") and ". Results: " in line:
                    result = Path(line.split(". Results: ", 1)[1])
                log.append(line)
                del log[:-18]
        finally:
            if limit or code not in (0, 130):
                self.close_worker()
        if code == 130:
            return None
        if code != 0 or not result:
            raise RuntimeError("\n".join(log) or "Модуль распознавания завершился. Можно возобновить задачу.")
        report = json.loads((result / "transcript.json").read_text(encoding="utf-8"))
        project = from_transcript(report, media)
        found = {}
        if familiar and self.voices.profiles():
            for speaker in self.speakers(project):
                if stop.exists():
                    return None
                samples = voice_clips(project, speaker)
                if len(samples) == 2:
                    try:
                        candidate = self.voices.candidate(self.voices.representation(self.ffmpeg, media, self.work, samples))
                    except (ValueError, RuntimeError):
                        continue
                    if candidate:
                        found[speaker] = candidate
        project["processing_device"] = report["device"]
        project["processing_device_name"] = self.gpu_name if report["device"] == "cuda" else self.cpu_name
        project["processing_seconds"] = round(time.perf_counter() - started, 1)
        return project, media, report["device"], found

    def set_project(self, project, media, path, embedded, dirty=False):
        self.stop_play()
        self.project, self.media, self.project_path = project, media, path
        self.embedded, self.dirty = embedded, dirty
        if project.get("processing_device_name"):
            self.hardware_status.set("Обработано · " + project["processing_device_name"])
        elapsed = project.get("processing_seconds")
        if elapsed is None:
            self.processing_time.set("")
        else:
            minutes, seconds = divmod(elapsed, 60)
            value = (f"{int(minutes)} мин " if minutes else "") + f"{seconds:.1f}".replace(".", ",") + " с"
            self.processing_time.set("Обработано за " + value)
        if media:
            self.input = media
        else:
            self.input = None
        self.filename.set(project["title"] + ("" if media else " · запись не найдена"))
        self.version.current(0)
        self.selected = None
        self.reset_project_tools()
        self.refresh_table()

    @staticmethod
    def speakers(project):
        return sorted({span["speaker"] for span in project["turns"] + project["segments"]
                       if span.get("speaker") is not None} | {int(key) for key in project["names"]})

    def current_rows(self):
        return self.project["original" if self.version.current() == 2 else "turns"]

    def row_text(self, index):
        if self.version.current() == 1:
            return reading_text(self.project, index)
        return self.current_rows()[index]["text"]

    def refresh_table(self, index=None):
        self.selected = None
        self.playing_row = None
        self.sync_filter_speakers()
        filter_index = self.filter_speaker.current()
        query = self.query.get().strip().casefold()
        reviewed = set(self.project.get("reviewed_turns", []))
        items = self.table.get_children()
        if items:
            self.table.delete(*items)
        rows = self.current_rows()
        self.play_starts = [turn["start"] for turn in rows]
        self.play_ends = list(accumulate((turn["end"] for turn in rows), max))
        for i, turn in enumerate(rows):
            name, text = speaker_name(self.project, turn.get("speaker")), self.row_text(i)
            reason = self.review_reason(i, turn, reviewed)
            if filter_index > 0 and turn.get("speaker") != self.filter_ids[filter_index]:
                continue
            if query and query not in (name + " " + text).casefold():
                continue
            if self.only_review.get() and not reason:
                continue
            self.table.insert("", "end", iid=str(i), values=(timecode(turn["start"]),
                              name, " ".join(text.split()), reason or ("Проверено" if i in reviewed else "")),
                              tags=("review",) if reason else ())
        count = len(self.speakers(self.project))
        self.summary.set(f"{timecode(self.project['duration'])} · Голосов по разметке: {count}"
                         if self.project["diarization_enabled"] else timecode(self.project["duration"]))
        visible = self.table.get_children()
        if visible:
            iid = str(index) if index is not None and self.table.exists(str(index)) else visible[0]
            self.table.selection_set(iid)
            self.table.see(iid)
        else:
            self.text.configure(state="normal")
            self.text.delete("1.0", "end")
        self.select_turn()
        self.highlight_position(self.player_position.get())

    def version_changed(self, _event):
        self.selected = None
        if self.project:
            self.refresh_table()

    def select_turn(self, _event=None):
        selection = self.table.selection()
        if not selection or not self.project:
            self.refresh_controls()
            return
        index = int(selection[0])
        if index == self.selected:
            return
        self.commit_edit()
        self.selected = index
        turn = self.current_rows()[index]
        self.text.configure(state="normal")
        self.text.delete("1.0", "end")
        self.text.insert("1.0", self.row_text(index))
        self.speaker_ids = [None] + self.speakers(self.project)
        self.speaker_choice.configure(values=[speaker_name(self.project, s) for s in self.speaker_ids])
        self.speaker_choice.current(self.speaker_ids.index(turn.get("speaker")) if turn.get("speaker") in self.speaker_ids else 0)
        self.refresh_controls()

    def commit_edit(self):
        if self.selected is None or self.busy or self.version.current() == 2:
            return
        i = self.selected
        text = self.text.get("1.0", "end-1c").strip()
        if text == self.row_text(i):
            return
        self.remember_edit()
        if self.version.current() == 1:
            self.project["reading"][str(i)] = text
        else:
            self.project["turns"][i]["text"] = text
        self.project["rejected"] = [marker for marker in self.project["rejected"] if marker[0] != i]
        if self.table.exists(str(i)):
            self.table.set(str(i), "text", " ".join(text.split()))
        self.dirty = True
        self.undo_btn.configure(state="normal")

    def assign_speaker(self, _event=None):
        item = self.speaker_choice.current()
        if self.selected is not None and self.version.current() == 0 and item >= 0:
            self.commit_edit()
            index = self.selected
            if self.project["turns"][index].get("speaker") == self.speaker_ids[item]:
                return
            self.remember_edit()
            self.project["turns"][index]["speaker"] = self.speaker_ids[item]
            self.dirty = True
            self.refresh_table(index)

    def clicked_column(self, event):
        column = self.table.identify_column(event.x)
        columns = self.table.cget("displaycolumns")
        index = int(column[1:]) - 1 if column else -1
        return columns[index] if 0 <= index < len(columns) else None

    def timestamp_click(self, event):
        row = self.table.identify_row(event.y)
        if row and self.clicked_column(event) == "time":
            self.play_from(self.current_rows()[int(row)]["start"])

    def table_double_click(self, event):
        if self.table.identify_row(event.y):
            self.select_turn()
            if self.clicked_column(event) == "speaker":
                self.rename_selected_speaker()
            elif self.clicked_column(event) != "time":
                self.play_turn()

    def rename_selected_speaker(self):
        if (self.busy or self.recorder or not self.project or self.selected is None or
                not self.project["diarization_enabled"] or self.version.current() == 2):
            return
        self.commit_edit()
        index = self.selected
        turn = self.project["turns"][index]
        speaker = turn.get("speaker")
        previous = self.project["names"].get(str(speaker), "")
        name = simpledialog.askstring("Подписать говорящего",
            "Как подписать этого говорящего? Имя появится у всех его реплик." if speaker is not None
            else "Как подписать говорящего в этой реплике?",
            initialvalue=previous, parent=self.window)
        if name is None:
            return
        name = name.strip()
        if name == previous:
            return
        self.remember_edit()
        if speaker is None and name:
            speaker = max(self.speakers(self.project), default=0) + 1
            turn["speaker"] = speaker
        if speaker is not None:
            if name:
                self.project["names"][str(speaker)] = name
            else:
                self.project["names"].pop(str(speaker), None)
            self.dirty = True
            self.refresh_table(index)
            self.status.set(f"Имя «{name}» применено" if name else "Восстановлена исходная метка")

    def relink(self):
        name = filedialog.askopenfilename(parent=self.window, filetypes=MEDIA)
        if name:
            self.media = Path(name)
            self.project["source"] = str(self.media)
            self.dirty = True
            self.filename.set(f"{self.project['title']} · {self.media.name}")
            self.refresh_controls()

    def request_open(self):
        name = filedialog.askopenfilename(parent=self.window, filetypes=[("Проекты расшифровки", "*" + PROJECT_EXT)])
        if name:
            self.continue_with(lambda: self.open_path(Path(name)))

    def open_path(self, path):
        def read():
            directory = Path(tempfile.mkdtemp(prefix="project-", dir=self.work))
            project, media, embedded = open_project(path, directory)
            return project, media, path, embedded
        self.background("opened", read, "Открываю проект")

    def request_save(self, proceed=None):
        if not self.project or self.busy:
            return
        self.commit_edit()
        path = self.project_path
        if proceed and path:
            embed = self.embedded
        else:
            embed = messagebox.askyesnocancel("Запись в проекте",
                "Включить записанный звук или видео в проект?\n\n"
                "Да — переносимый проект с записью.\nНет — небольшой проект со ссылкой на файл.",
                parent=self.window)
            if embed is None:
                return
            name = filedialog.asksaveasfilename(parent=self.window, defaultextension=PROJECT_EXT,
                initialfile=path.name if path else self.project["title"] + PROJECT_EXT,
                initialdir=path.parent if path else None, filetypes=[("Проект расшифровки", "*" + PROJECT_EXT)])
            if not name:
                return
            path = Path(name)
        if not embed and self.media and self.media.is_relative_to(self.work):
            self.error("Запись пока временная. Включите её в проект или сохраните WAV на вкладке «Диктофон».")
            return
        project, media = copy.deepcopy(self.project), self.media
        def write():
            save_project(path, project, media, embed)
            return path, embed, proceed
        self.background("saved", write, "Сохраняю проект")

    def close_export_panel(self):
        panel = getattr(self, "export_panel", None)
        if panel is not None and panel.winfo_exists():
            panel.destroy()
        self.export_panel = None

    def export_dialog(self):
        if not self.project or self.busy:
            return
        panel = getattr(self, "export_panel", None)
        if panel is not None and panel.winfo_exists():
            self.close_export_panel()
            return
        panel = self.export_panel = ttk.Frame(self.window, padding=16, relief="solid", borderwidth=1)
        ttk.Label(panel, text="Сохранить расшифровку", font=("Segoe UI", 11, "bold")).pack(anchor="w", pady=(0, 12))
        ttk.Label(panel, text="Формат файла").pack(anchor="w")
        self.export_format = tk.StringVar(value=self.formats.get())
        choice = ttk.Combobox(panel, values=list(FORMATS), textvariable=self.export_format, state="readonly", width=27)
        choice.pack(fill="x", pady=(5, 12))
        times = ttk.Checkbutton(panel, text="Включить таймкоды", variable=self.export_timestamps)
        times.pack(anchor="w")
        hint = ttk.Label(panel, text="Для TXT, Word и PDF", style="Muted.TLabel")
        hint.pack(anchor="w", pady=(4, 12))
        def changed(_event=None):
            self.formats.set(self.export_format.get())
            supported = self.export_format.get() in ("TXT", "Word", "PDF")
            times.configure(state="normal" if supported else "disabled")
            hint.configure(text="Для TXT, Word и PDF" if supported else "Временная разметка задаётся форматом")
        choice.bind("<<ComboboxSelected>>", changed)
        changed()
        actions = ttk.Frame(panel)
        actions.pack(fill="x")
        def save():
            self.formats.set(self.export_format.get())
            self.close_export_panel()
            self.request_export()
        self.export_save_button = self.button(actions, "Сохранить…", save, action=True)
        self.button(actions, "Закрыть", self.close_export_panel)
        panel.update_idletasks()
        x = self.export_btn.winfo_rootx() - self.window.winfo_rootx()
        y = self.export_btn.winfo_rooty() - self.window.winfo_rooty() + self.export_btn.winfo_height() + 4
        if y + panel.winfo_reqheight() > self.window.winfo_height():
            y = self.export_btn.winfo_rooty() - self.window.winfo_rooty() - panel.winfo_reqheight() - 4
        panel.place(x=max(8, min(x, self.window.winfo_width()-panel.winfo_reqwidth()-8)), y=max(8,y))
        panel.lift()
        choice.focus_set()
        panel.bind("<Escape>", lambda _: self.close_export_panel())

    def request_export(self):
        self.commit_edit()
        kind = self.formats.get()
        ext = FORMATS[kind]
        name = filedialog.asksaveasfilename(parent=self.window, defaultextension=ext,
            initialfile=self.project["title"] + ext, filetypes=[(kind, "*" + ext)])
        if not name:
            return
        path, project, media, reading = Path(name), copy.deepcopy(self.project), self.media, self.version.current() == 1
        export_timestamps = self.export_timestamps.get()
        if self.project_path and path.resolve() == self.project_path.resolve():
            self.error("Выберите отдельное имя для экспорта.")
            return
        if self.version.current() == 2:
            project["turns"] = project["original"]
            project["names"] = {}
        def write():
            export_file(kind, path, project, reading, media, self.ffmpeg, timestamps=export_timestamps)
            return path
        self.background("exported", write, "Готовлю файл")

    def play_turn(self):
        if self.play_button == self.play_btn:
            self.stop_play()
            return
        if self.selected is not None and self.media and not self.busy:
            turn = self.current_rows()[self.selected]
            self.play(self.media, turn["start"], turn["end"], self.play_btn)

    def play(self, media, start, end, button=None):
        self.stop_play()
        serial = self.play_serial
        self.play_button = button
        if button:
            button.configure(text="■ Остановить")
        def prepare():
            try:
                destination = self.work / f"play-{serial}.wav"
                clip(self.ffmpeg, media, destination, start, end)
                self.events.put(("play", (serial, destination)))
            except Exception as exc:
                self.events.put(("play_error", (serial, str(exc))))
        self.run_audio_worker(prepare)

    def stop_play(self):
        self.play_serial += 1
        self.continuous = False
        if self.play_stop:
            self.play_stop.set()
            self.play_stop = None
        if self.play_button:
            text = "▶ Вся запись" if self.play_button == self.master_play else (
                "▶ Слушать реплику" if self.play_button == self.play_btn else "▶ Прослушать")
            self.play_button.configure(text=text)
        self.play_button = None
        if self.playing_row is not None and self.table.exists(self.playing_row):
            self.table.item(self.playing_row, tags=[tag for tag in self.table.item(self.playing_row, "tags") if tag != "playing"])
        self.playing_row = None

    def finish_play(self, serial):
        if serial == self.play_serial:
            self.stop_play()

    def start_playback(self, path, serial):
        self.play_stop = stop = threading.Event()
        def listen():
            try:
                play_wave(path, stop)
                self.events.put(("play_done", serial))
            except Exception as exc:
                self.events.put(("play_error", (serial, str(exc))))
        self.run_audio_worker(listen)

    def run_audio_worker(self, action):
        self.audio_workers = [worker for worker in self.audio_workers if worker.is_alive()]
        worker = threading.Thread(target=action, name="audio-preview", daemon=True)
        self.audio_workers.append(worker)
        worker.start()

    def speaker_dialog(self):
        self.commit_edit()
        popup = tk.Toplevel(self.window)
        popup.title("Имена и голоса")
        popup.transient(self.window)
        popup.grab_set()
        panel = ttk.Frame(popup, padding=15)
        panel.pack(fill="both", expand=True)
        ids = self.speakers(self.project)
        def display_names():
            return [f"{i} · {speaker_name(self.project, i)}" for i in ids]
        labels = display_names()
        voices = ttk.Combobox(panel, values=labels, state="readonly", width=32)
        voices.pack(fill="x")
        name = ttk.Entry(panel, width=32)
        name.pack(fill="x", pady=7)
        toolbar = self.row(panel)

        def choose_voice(_event=None):
            ident = ids[voices.current()]
            name.delete(0, "end")
            name.insert(0, self.project["names"].get(str(ident), ""))

        def rename():
            ident = ids[voices.current()]
            new_name = name.get().strip()
            if new_name == self.project["names"].get(str(ident), ""):
                return
            self.remember_edit()
            if new_name:
                self.project["names"][str(ident)] = new_name
            else:
                self.project["names"].pop(str(ident), None)
            index = voices.current()
            voices.configure(values=display_names())
            voices.current(index)
            self.dirty = True
            self.refresh_table(self.selected)

        def sample(number):
            clips = voice_clips(self.project, ids[voices.current()])
            if self.media and number < len(clips):
                self.play(self.media, *clips[number])
            else:
                messagebox.showinfo("Прослушивание", "Для этого голоса нет ещё одного чистого фрагмента.", parent=popup)

        def save_voice():
            ident = ids[voices.current()]
            profile = name.get().strip()
            if not profile or not self.media:
                messagebox.showinfo("Профиль голоса", "Введите имя и откройте запись.", parent=popup)
                return
            if not messagebox.askyesno("Сохранить образец голоса",
                    f"Сохранить профиль «{profile}» для сравнения с будущими записями на этом компьютере?",
                    parent=popup):
                return
            rename()
            samples = voice_clips(self.project, ident)
            media = self.media
            popup.destroy()
            def work():
                vector = self.voices.representation(self.ffmpeg, media, self.work, samples)
                profiles = self.voices.profiles()
                profiles[profile] = vector
                self.voices.save_profiles(profiles)
                return profile
            self.background("profile", work, "Сохраняю профиль голоса")

        def merge():
            source = ids[voices.current()]
            destination = simpledialog.askinteger("Объединить голоса", "Введите номер голоса, с которым объединить.",
                                                  parent=popup, minvalue=1)
            if destination is None:
                return
            if destination == source or destination not in ids:
                messagebox.showinfo("Объединение", "Выберите номер другого голоса из записи.", parent=popup)
                return
            self.remember_edit()
            for span in self.project["turns"] + self.project["segments"]:
                if span.get("speaker") == source:
                    span["speaker"] = destination
            source_name = self.project["names"].pop(str(source), "")
            if source_name:
                self.project["names"].setdefault(str(destination), source_name)
            self.overlap_ranges = overlaps(self.project)
            self.dirty = True
            self.refresh_table(self.selected)
            popup.destroy()

        self.button(toolbar, "Сохранить имя", rename)
        self.button(toolbar, "▶ Отрывок 1", lambda: sample(0))
        self.button(toolbar, "▶ Отрывок 2", lambda: sample(1))
        self.button(toolbar, "Стоп", self.stop_play)
        actions = self.row(panel, (7, 0))
        self.button(actions, "Объединить…", merge)
        self.button(actions, "Запомнить голос…", save_voice)
        self.button(actions, "Профили…", lambda: self.manage_profiles(popup))
        if ids:
            voices.current(0)
            choose_voice()
            voices.bind("<<ComboboxSelected>>", choose_voice)
        else:
            popup.destroy()
            self.status.set("Говорящие не обнаружены")

    def manage_profiles(self, parent):
        profiles = self.voices.profiles()
        if not profiles:
            messagebox.showinfo("Знакомые голоса", "Сохранённых профилей пока нет.", parent=parent)
            return
        popup = tk.Toplevel(parent)
        popup.title("Знакомые голоса")
        popup.transient(parent)
        box = tk.Listbox(popup, height=7, width=35)
        box.pack(padx=12, pady=12)
        for name in sorted(profiles):
            box.insert("end", name)
        def remove():
            if box.curselection():
                idx = box.curselection()[0]
                name = box.get(idx)
                if messagebox.askyesno("Удалить профиль", f"Удалить сохранённый голос «{name}»?", parent=popup):
                    profiles.pop(name)
                    self.voices.save_profiles(profiles)
                    box.delete(idx)
        ttk.Button(popup, text="Удалить профиль…", command=remove).pack(pady=(0, 10))
        popup.grab_set()
        parent.wait_window(popup)
        parent.grab_set()

    def suggest_names(self, candidates):
        for ident, name in candidates.items():
            if messagebox.askyesno("Знакомый голос", f"Говорящий {ident} похож на «{name}». Подписать этим именем?",
                                   parent=self.window):
                self.remember_edit()
                self.project["names"][str(ident)] = name
                self.dirty = True
        self.refresh_table()

    def cleanup_dialog(self):
        self.commit_edit()
        before = dict(self.project["reading"])
        self.remember_edit()
        prepare_reading(self.project)
        if before == self.project["reading"]:
            self.undo_stack.pop()
        self.dirty |= before != self.project["reading"]
        self.version.current(1)
        self.refresh_table(self.selected)
        popup = tk.Toplevel(self.window)
        popup.title("Версия для чтения")
        popup.transient(self.window)
        popup.grab_set()
        panel = ttk.Frame(popup, padding=15)
        panel.pack(fill="both", expand=True)
        desc = ttk.Label(panel, wraplength=445)
        desc.pack(anchor="w", pady=(0, 12))
        buttons = self.row(panel)
        current = None

        def load():
            nonlocal current
            current = next(suggestions(self.project), None)
            if not current:
                popup.destroy()
                self.status.set("Версия для чтения готова")
                return
            marker, _ = current
            index, _, old, kind = marker
            desc.configure(text=f"{kind} · {timecode(self.project['turns'][index]['start'])}\n\n"
                                f"«{reading_text(self.project, index)}»\n\nНа проверку: «{old}»")

        def review(accept):
            marker, replacement = current
            self.remember_edit()
            if accept:
                apply_suggestion(self.project, marker, replacement)
            else:
                self.project["rejected"].append(marker)
            self.dirty = True
            self.refresh_table(marker[0])
            load()

        self.button(buttons, "Сократить", lambda: review(True), action=True)
        self.button(buttons, "Оставить", lambda: review(False))
        self.button(buttons, "Закрыть", popup.destroy)
        load()

    def toggle_record(self):
        if self.recorder:
            self.recorder.stop()
            self.record_btn.configure(state="disabled")
            self.status.set("Завершаю запись")
            return
        self.load_microphones()
        if not self.devices:
            return
        self.stop_play()
        recordings = self.data / "recordings"
        recordings.mkdir(exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=recordings, prefix="Запись микрофона-", suffix=".wav", delete=False) as file:
            path = Path(file.name)
        self.record_clock.set("00:00")
        self.recorder = Recorder(path, self.devices[0][0], self.events)
        self.record_btn.configure(text="Остановить запись")
        self.refresh_controls()

    def end_record(self):
        self.recorder = None
        self.level.configure(value=0)
        self.record_btn.configure(text="Начать запись")
        self.refresh_controls()

    def preview_recording(self):
        if self.play_button == self.record_play:
            self.stop_play()
            return
        if self.recording:
            self.stop_play()
            self.play_button = self.record_play
            self.record_play.configure(text="■ Остановить")
            self.start_playback(self.recording, self.play_serial)

    def save_recording(self):
        name = filedialog.asksaveasfilename(parent=self.window, initialfile="Запись микрофона.wav",
                                           defaultextension=".wav", filetypes=[("Запись WAV", "*.wav")])
        if name:
            path, previous = Path(name), self.recording
            if path.resolve() == previous.resolve():
                return
            try:
                atomic_write(path, lambda staging: shutil.copyfile(previous, staging))
            except OSError as exc:
                self.error(exc)
                return
            if previous == self.media:
                self.media = path
                self.project["source"] = str(path)
                self.dirty = True
            if previous == self.input:
                self.set_input(path)
            self.recording = path
            self.status.set(f"Запись сохранена · {path.name}")

    def recording_to_input(self):
        if self.recording:
            self.set_input(self.recording)
            if self.showing_recorder:
                self.switch_recorder()
            self.status.set("Запись выбрана. Нажмите «Расшифровать» или «Расшифровать все».")

    def close(self):
        if self.busy or self.recorder:
            hint = "Нажмите «Отменить обработку» и дождитесь сохранения фрагментов." if self.current_job else "Завершите запись или дождитесь операции."
            messagebox.showinfo("Приложение занято", hint, parent=self.window)
            return
        self.continue_with(self.destroy)

    def destroy(self):
        if self.closing:
            return
        self.closing = True
        self.stop_play()
        self.finish_close()

    def finish_close(self):
        if any(worker.is_alive() for worker in self.audio_workers):
            self.status.set("Останавливаю звук перед закрытием")
            self.window.after(50, self.finish_close)
            return
        self.close_worker()
        self.workspace.cleanup()
        self.window.destroy()


if __name__ == "__main__":
    if sys.platform == "win32":
        import ctypes
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except (AttributeError, OSError):
            ctypes.windll.user32.SetProcessDPIAware()
    window = tk.Tk()
    from studio_platform import lock_data_directory

    try:
        instance_lock = lock_data_directory(DATA)
    except OSError as exc:
        window.withdraw()
        messagebox.showerror("Транскрибатор", str(exc), parent=window)
        window.destroy()
        sys.exit(1)
    logger = logging.getLogger("transcriptor")
    logger.setLevel(logging.ERROR)
    logger.addHandler(RotatingFileHandler(DATA / "errors.log", maxBytes=1024**2, backupCount=2, encoding="utf-8"))

    def report_error(kind, error, trace):
        logger.error("Ошибка интерфейса", exc_info=(kind, error, trace))
        messagebox.showerror("Транскрибатор", "Ошибка приложения. Подробности сохранены в errors.log.", parent=window)

    window.report_callback_exception = report_error
    try:
        studio = Studio(window)
    except Exception:
        logger.exception("Ошибка запуска")
        messagebox.showerror("Транскрибатор", "Ошибка запуска. Подробности сохранены в errors.log.", parent=window)
        window.destroy()
        sys.exit(1)
    if len(sys.argv) > 1:
        target = Path(sys.argv[1])
        if target.suffix.casefold() == PROJECT_EXT:
            studio.open_path(target)
        else:
            studio.set_input(target)
    window.mainloop()
