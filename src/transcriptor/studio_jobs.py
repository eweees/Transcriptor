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
        self.backup = self.path.with_suffix(".backup.json")
        self.recovery_notice = ""
        saved = None
        for candidate in (self.path, self.backup):
            if not candidate.is_file():
                continue
            try:
                saved = self.read_snapshot(candidate)
                break
            except (ValueError, KeyError, TypeError):
                if candidate == self.path:
                    preserved = self.path.with_name(f"queue-damaged-{uuid.uuid4().hex}.json")
                    self.path.rename(preserved)
                    self.recovery_notice = f"Повреждённая очередь сохранена в {preserved.name}"
        if saved is not None:
            self.watched = saved.get("watched", "")
            self.watch_options = saved.get("watch_options", {})
            self.seen = saved.get("seen", {})
            self.jobs = saved["jobs"]
        if self.recovery_notice:
            known = {job["id"] for job in self.jobs}
            for folder in self.root.iterdir():
                result = folder / "Результат.sttproj"
                if not result.is_file() or folder.name in known:
                    continue
                try:
                    if uuid.UUID(hex=folder.name).hex != folder.name:
                        continue
                except ValueError:
                    continue
                self.jobs.append(dict(id=folder.name, file=str(result), state="ready",
                                      detail="Восстановленный результат", elapsed=None, options={}))
        for job in self.jobs:
            if self.result(job).is_file():
                job["state"] = "ready"
            elif job["state"] == "running":
                job.update(state="paused", detail="Прошлый запуск прервался. Нажмите «Возобновить».")
        if saved is not None or self.recovery_notice:
            self.save()

    @staticmethod
    def read_snapshot(path):
        snapshot = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(snapshot, dict) or not isinstance(snapshot["jobs"], list):
            raise ValueError("Некорректная очередь.")
        if not isinstance(snapshot.get("watched", ""), str):
            raise ValueError("Некорректная папка наблюдения.")
        for field in ("seen", "watch_options"):
            if not isinstance(snapshot.get(field, {}), dict):
                raise ValueError("Некорректные настройки очереди.")
        for job in snapshot["jobs"]:
            if (not isinstance(job, dict) or not isinstance(job["id"], str)
                    or uuid.UUID(hex=job["id"]).hex != job["id"]
                    or job["state"] not in STATE_LABELS or not isinstance(job["file"], str)
                    or not isinstance(job["options"], dict) or not isinstance(job["detail"], str)
                    or (job["elapsed"] is not None and type(job["elapsed"]) not in (int, float))):
                raise ValueError("Некорректная задача.")
        return snapshot

    def save(self):
        state = dict(jobs=self.jobs, watched=self.watched, watch_options=self.watch_options, seen=self.seen)
        payload = json_bytes(state)
        atomic_write(self.path, lambda tmp: tmp.write_bytes(payload))
        atomic_write(self.backup, lambda tmp: tmp.write_bytes(payload))

    def folder(self, job):
        ident = uuid.UUID(hex=job["id"]).hex
        return self.root / ident

    def result(self, job):
        return self.folder(job) / "Результат.sttproj"

    def enqueue(self, paths, options, *, defer_save=False):
        added = []
        sources = [Path(path).resolve(strict=True) for path in paths]
        stamps = [source_stamp(path) for path in sources]
        for path, stamp in zip(sources, stamps):
            key = file_key(path, stamp)
            if any(j.get("key") == key and j["options"] == options and j["state"] in ("queued", "running")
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
