"""Queue window and the single-worker scheduler for the desktop app."""
import shutil
import time
import uuid
from pathlib import Path
import tkinter as tk
from tkinter import filedialog, ttk

from studio_jobs import STATE_LABELS
from studio_project import timecode


class QueueActions:
    def job_options(self, *, cpu_sample=False):
        separate = self.split.get()
        return dict(separate=separate, familiar=separate and self.use_profiles.get() and not cpu_sample,
                    device="cpu" if cpu_sample else {"Авто": "auto", "Процессор": "cpu",
                                                    "NVIDIA CUDA": "cuda"}[self.device.get()],
                    limit=60 if cpu_sample else None)

    def add_jobs(self, paths, options):
        prepared = []
        for path in paths:
            path = Path(path).resolve()
            if path.is_relative_to(self.work):
                capture = self.data / "recordings"
                capture.mkdir(exist_ok=True)
                permanent = capture / (uuid.uuid4().hex[:8] + "-" + path.name)
                shutil.copyfile(path, permanent)
                path = permanent
            prepared.append(path)
        jobs = self.jobs.enqueue(prepared, options)
        self.refresh_queue()
        return jobs

    def select_jobs(self):
        from tkinter import filedialog
        from studio_jobs import MEDIA_EXTENSIONS
        paths = filedialog.askopenfilenames(parent=self.queue_window,
                    filetypes=[("Аудио и видео", " ".join("*" + x for x in sorted(MEDIA_EXTENSIONS))),
                               ("Все файлы", "*.*")])
        if paths:
            try:
                self.add_jobs(paths, self.job_options())
            except OSError as exc:
                self.error(exc)

    def set_watch_folder(self):
        folder = filedialog.askdirectory(parent=self.queue_window)
        if folder:
            self.jobs.set_watch(folder, self.job_options())
            self.watch_text.set("Автопапка · " + self.jobs.watched)
            self.refresh_queue()

    def stop_watch_folder(self):
        self.jobs.set_watch(None, {})
        self.watch_text.set("Автопапка отключена")

    def show_queue(self):
        if self.queue_window and self.queue_window.winfo_exists():
            self.queue_window.lift()
            return
        popup = self.queue_window = tk.Toplevel(self.window)
        popup.title("Очередь расшифровки")
        popup.geometry("820x465")
        popup.minsize(710, 380)
        panel = ttk.Frame(popup, padding=16)
        panel.pack(fill="both", expand=True)
        row = self.row(panel, (0, 7))
        self.button(row, "Добавить файлы…", self.select_jobs, action=True)
        self.button(row, "Автопапка…", self.set_watch_folder)
        self.button(row, "Отключить автопапку", self.stop_watch_folder)
        self.button(row, "Замер CPU · до 1 мин", self.benchmark_cpu, side="right")
        self.watch_text = tk.StringVar(value="Автопапка · " + self.jobs.watched if self.jobs.watched else "Автопапка отключена")
        ttk.Label(panel, textvariable=self.watch_text, style="Muted.TLabel", wraplength=760).pack(anchor="w", pady=(1, 8))
        ttk.Label(panel, text="Задачи идут по одной. Автопапка берёт файлы, когда они перестают меняться.",
                  style="Muted.TLabel").pack(anchor="w", pady=(0, 7))
        frame = ttk.Frame(panel)
        frame.pack(fill="both", expand=True)
        self.queue_table = ttk.Treeview(frame, columns=("file", "state", "elapsed"), show="headings", selectmode="browse")
        for key, title, size in (("file", "Запись", 430), ("state", "Статус", 145), ("elapsed", "Время", 115)):
            self.queue_table.heading(key, text=title, anchor="w")
            self.queue_table.column(key, width=size, stretch=key == "file")
        scroll = ttk.Scrollbar(frame, command=self.queue_table.yview)
        self.queue_table.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.queue_table.pack(side="left", fill="both", expand=True)
        self.queue_table.bind("<<TreeviewSelect>>", lambda _: self.queue_selection())
        self.queue_table.bind("<Double-1>", lambda _: self.open_queue_result())
        self.queue_detail = tk.StringVar(value="")
        ttk.Label(panel, textvariable=self.queue_detail, style="Muted.TLabel", wraplength=750).pack(anchor="w", pady=(7, 0))
        bottom = self.row(panel, (8, 0))
        self.queue_stop = self.button(bottom, "Приостановить", self.pause_selected)
        self.queue_resume = self.button(bottom, "Возобновить", self.resume_selected)
        self.queue_open = self.button(bottom, "Открыть результат", self.open_queue_result, action=True)
        self.refresh_queue()

    def selected_job(self):
        if not self.queue_window or not self.queue_window.winfo_exists():
            return None
        selection = self.queue_table.selection()
        return self.jobs.get(selection[0]) if selection else None

    def queue_selection(self):
        job = self.selected_job()
        state = job["state"] if job else ""
        self.queue_stop.configure(state="normal" if state in ("queued", "running") else "disabled")
        self.queue_resume.configure(state="normal" if state in ("failed", "paused") else "disabled")
        self.queue_open.configure(state="normal" if state == "ready" and not self.busy else "disabled")
        self.queue_detail.set(job["detail"] if job else "")

    def refresh_queue(self):
        if not self.queue_window or not self.queue_window.winfo_exists():
            return
        for job in self.jobs.jobs:
            elapsed = job["elapsed"]
            values = (Path(job["file"]).name + (" · замер CPU" if job["options"].get("limit") else ""),
                      STATE_LABELS[job["state"]], timecode(elapsed) if elapsed is not None else "—")
            if self.queue_table.exists(job["id"]):
                self.queue_table.item(job["id"], values=values)
            else:
                self.queue_table.insert("", "end", iid=job["id"], values=values)
        self.queue_selection()

    def pause_selected(self):
        job = self.selected_job()
        if not job:
            return
        if job["state"] == "running" and self.current_job == job:
            self.cancel_processing()
        elif job["state"] == "queued":
            job.update(state="paused", detail="Задача приостановлена до запуска.")
            self.jobs.save()
            self.refresh_queue()

    def resume_selected(self):
        job = self.selected_job()
        if job and job["state"] in ("paused", "failed"):
            job.update(state="queued", detail="Ожидает возобновления.")
            self.jobs.save()
            self.refresh_queue()

    def open_queue_result(self):
        job = self.selected_job()
        if job and job["state"] == "ready" and not self.busy:
            self.continue_with(lambda: self.open_path(self.jobs.result(job)))

    def benchmark_cpu(self):
        path = filedialog.askopenfilename(parent=self.queue_window,
                    title="Выберите запись для замера CPU (будет обработана первая минута)")
        if path:
            try:
                added = self.add_jobs([path], self.job_options(cpu_sample=True))
                if added:
                    self.queue_table.selection_set(added[0]["id"])
                    self.queue_table.see(added[0]["id"])
            except OSError as exc:
                self.error(exc)

    def queue_tick(self):
        if self.closing:
            return
        if not self.busy and not self.recorder:
            try:
                added = self.jobs.scan()
                if added:
                    self.refresh_queue()
            except OSError:
                if self.watch_error != self.jobs.watched:
                    self.status.set("Автопапка недоступна. Проверьте путь в очереди.")
                self.watch_error = self.jobs.watched
            else:
                self.watch_error = None
            next_job = next((job for job in self.jobs.jobs if job["state"] == "queued"), None)
            if next_job:
                self.begin_queued_job(next_job)
            elif self.worker and time.monotonic() - self.last_job_finished >= 15:
                self.close_worker()
        self.window.after(1500, self.queue_tick)
