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
        paths = filedialog.askopenfilenames(parent=self.window,
                    filetypes=[("Аудио и видео", " ".join("*" + x for x in sorted(MEDIA_EXTENSIONS))),
                               ("Все файлы", "*.*")])
        if paths:
            try:
                self.add_jobs(paths, self.job_options())
            except OSError as exc:
                self.error(exc)

    def set_watch_folder(self):
        folder = filedialog.askdirectory(parent=self.window)
        if folder:
            self.jobs.set_watch(folder, self.job_options())
            if hasattr(self, "watch_text"):
                self.watch_text.set("Автопапка · " + self.jobs.watched)
            self.refresh_queue()

    def stop_watch_folder(self):
        self.jobs.set_watch(None, {})
        if hasattr(self, "watch_text"):
            self.watch_text.set("Автопапка отключена")

    def toggle_queue(self):
        if self.queue_visible.get():
            self.show_queue()
            self.queue_window.deiconify()
            self.queue_window.lift()
        elif self.queue_window:
            self.queue_window.withdraw()

    def show_queue(self):
        if self.queue_window and self.queue_window.winfo_exists():
            return
        popup = self.queue_window = tk.Toplevel(self.window)
        popup.title("Записи · очередь и готовые результаты")
        popup.geometry("820x440")
        popup.minsize(650,300)
        popup.transient(self.window)
        def hide():
            self.queue_visible.set(False)
            popup.withdraw()
        popup.protocol("WM_DELETE_WINDOW", hide)
        panel = ttk.Frame(popup, padding=6)
        panel.pack(fill="both", expand=True)
        row = self.row(panel, (0, 7))
        ttk.Label(row, text="Двойной щелчок по готовой записи открывает её расшифровку", style="Muted.TLabel").pack(side="left")




        self.watch_text = tk.StringVar(value="Автопапка · " + self.jobs.watched if self.jobs.watched else "Автопапка отключена")


        frame = ttk.Frame(panel)
        frame.pack(fill="both", expand=True)
        self.queue_table = ttk.Treeview(frame, columns=("file", "state", "elapsed"), show="headings", selectmode="browse", height=2)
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

        bottom = self.row(panel, (8, 0))
        self.queue_stop = self.button(bottom, "Приостановить", self.pause_selected)
        self.queue_resume = self.button(bottom, "Возобновить", self.resume_selected)
        self.queue_remove = self.button(bottom, "Убрать из списка", self.remove_selected)
        self.queue_open = self.button(bottom, "Открыть результат", self.open_queue_result)
        bottom.pack_forget()
        bottom.pack(side="bottom", fill="x")
        frame.pack_forget()
        frame.pack(fill="both", expand=True)
        self.refresh_queue()
        if not self.queue_visible.get():
            popup.withdraw()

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
        self.queue_remove.configure(state="normal" if self.queue_table.selection() and state != "running" else "disabled")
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

    def remove_selected(self):
        selection = self.queue_table.selection()
        if not selection:
            return
        identity = selection[0]
        job = self.jobs.get(identity)
        if job and job["state"] == "running":
            return
        if identity.startswith("pending-"):
            index = int(identity.split("-")[1])
            paths = getattr(self, "pending_files", None) or []
            if index < len(paths):
                paths.pop(index)
            self.queue_table.delete(*[item for item in self.queue_table.get_children() if item.startswith("pending-")])
            for i, path in enumerate(paths):
                self.queue_table.insert("", "end", iid=f"pending-{i}", values=(Path(path).name, "Выбран", "—"))
            self.input = Path(paths[0]) if paths else None
            self.run_btn.configure(text=f"Расшифровать все ({len(paths)})" if len(paths) > 1 else "Расшифровать")
            self.filename.set(Path(paths[0]).name if len(paths) == 1 else f"Выбрано записей · {len(paths)}" if paths else "Выберите записи")
            self.refresh_controls()
        elif job:
            self.jobs.jobs.remove(job)
            self.jobs.save()
            self.queue_table.delete(identity)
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
        path = filedialog.askopenfilename(parent=self.window,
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
