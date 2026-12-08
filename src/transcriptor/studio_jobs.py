"""Persistent local queue and recoverable run directories."""
import hashlib
import json
import os
import time
import uuid
from pathlib import Path

from studio_project import atomic_write, json_bytes

MEDIA_EXTENSIONS = {".wav", ".mp3", ".m4a", ".mp4", ".mkv", ".webm", ".flac", ".ogg", ".aac", ".mov", ".wma", ".opus"}
STATE_LABELS = {"queued": "В очереди", "running": "Обрабатывается", "paused": "Приостановлено",
                "failed": "Ошибка", "ready": "Готово"}


def source_stamp(path):
    stat = Path(path).stat()
    return [stat.st_size, stat.st_mtime_ns]


def file_key(path, stamp):
    return hashlib.sha256(json_bytes([os.path.normcase(str(Path(path).resolve())), stamp])).hexdigest()


class JobQueue:
    def __init__(self, data):
        self.root = Path(data) / "jobs"
        self.root.mkdir(parents=True, exist_ok=True)
        self.path = self.root / "queue.json"
        self.seen = {}
        self.pending = {}
        self.jobs, self.watched, self.watch_options = [], "", {}
        if self.path.is_file():
            saved = json.loads(self.path.read_text(encoding="utf-8"))
            self.watched = saved.get("watched", "")
            self.watch_options = saved.get("watch_options", {})
            self.seen = saved.get("seen", {})
            self.jobs = saved["jobs"]
            for job in self.jobs:
                if self.result(job).is_file():
                    job["state"] = "ready"
                elif job["state"] == "running":
                    job["state"] = "paused"
                    job["detail"] = "Предыдущий запуск прервался. Нажмите «Возобновить»."
            self.save()

    def save(self):
        state = dict(jobs=self.jobs, watched=self.watched, watch_options=self.watch_options, seen=self.seen)
        atomic_write(self.path, lambda tmp: tmp.write_bytes(json_bytes(state)))

    def folder(self, job):
        ident = uuid.UUID(hex=job["id"]).hex
        return self.root / ident

    def result(self, job):
        return self.folder(job) / "Результат.sttproj"

    def enqueue(self, paths, options, *, defer_save=False):
        added = []
        for path in paths:
            path = Path(path).resolve(strict=True)
            stamp = source_stamp(path)
            key = file_key(path, stamp)
            if any(j["key"] == key and j["options"] == options and j["state"] in ("queued", "running")
                   for j in self.jobs):
                continue
            job = dict(id=uuid.uuid4().hex, file=str(path), key=key, stamp=stamp,
                       options=dict(options), state="queued", detail="", elapsed=None)
            self.jobs.append(job)
            added.append(job)
        if added and not defer_save:
            self.save()
        return added

    def get(self, identity):
        return next((job for job in self.jobs if job["id"] == identity), None)

    def set_watch(self, folder, options):
        self.watched = str(Path(folder).resolve()) if folder else ""
        self.watch_options = dict(options)
        self.pending.clear()
        self.save()

    def scan(self, now=None):
        if not self.watched:
            return []
        now = time.monotonic() if now is None else now
        current = {}
        added = []
        directory = Path(self.watched)
        for path in directory.iterdir():
            try:
                if path.suffix.casefold() not in MEDIA_EXTENSIONS or not path.is_file():
                    continue
                stamp = source_stamp(path)
            except OSError:
                continue
            if not stamp[0]:
                continue
            name = os.path.normcase(str(path.resolve()))
            if self.seen.get(name) == stamp:
                continue
            previous = self.pending.get(name)
            since = previous[1] if previous and previous[0] == stamp else now
            current[name] = (stamp, since)
            if now - since < 8:
                continue
            try:
                if source_stamp(path) != stamp:
                    continue
                added.extend(self.enqueue([path], self.watch_options, defer_save=True))
            except OSError:
                continue
            self.seen[name] = stamp
            current.pop(name, None)
            self.save()
        self.pending = current
        return added
