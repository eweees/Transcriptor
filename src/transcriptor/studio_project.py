"""Local projects, transcript editing, and text cleanup."""
import copy
import json
import math
import re
import shutil
import tempfile
import zipfile
from pathlib import Path

PROJECT_EXT = ".sttproj"
MAX_PROJECT_JSON = 80 * 1024**2


def atomic_write(destination, writer):
    destination = Path(destination)
    with tempfile.NamedTemporaryFile(dir=destination.parent, prefix=".stt-", suffix=destination.suffix,
                                     delete=False) as handle:
        staging = Path(handle.name)
    try:
        writer(staging)
        staging.replace(destination)
    finally:
        staging.unlink(missing_ok=True)


def json_bytes(data):
    return json.dumps(data, ensure_ascii=False, allow_nan=False).encode("utf-8")


def timecode(seconds, precise=False):
    millis = max(0, round(seconds * 1000))
    h, rem = divmod(millis, 3600000)
    m, rem = divmod(rem, 60000)
    s, ms = divmod(rem, 1000)
    return f"{h:02}:{m:02}:{s:02},{ms:03}" if precise else (f"{h}:{m:02}:{s:02}" if h else f"{m:02}:{s:02}")


def speaker_name(project, speaker):
    if speaker is None:
        return "Не определён" if project["diarization_enabled"] else ""
    return project["names"].get(str(speaker)) or f"Говорящий {speaker}"


def from_transcript(result, source):
    return validate({
        "version": 1, "title": Path(source).stem, "source": str(Path(source).resolve()),
        "duration": result["duration"], "diarization_enabled": result.get("diarization_enabled", False),
        "names": {}, "turns": copy.deepcopy(result["turns"]), "original": copy.deepcopy(result["turns"]),
        "segments": result.get("diarization", []), "original_words": result.get("words", []),
        "reading": {}, "rejected": [],
    })


def validate(data):
    if not isinstance(data, dict) or data.get("version") != 1:
        raise ValueError("Эта версия проекта не поддерживается.")
    if not math.isfinite(data["duration"]) or data["duration"] < 0:
        raise ValueError("Некорректная длительность записи.")
    elapsed = data.get("processing_seconds")
    if elapsed is not None and (not isinstance(elapsed, (int, float)) or not math.isfinite(elapsed) or elapsed < 0):
        raise ValueError("Некорректное время обработки.")
    for collection in ("turns", "original", "segments"):
        if not isinstance(data[collection], list):
            raise ValueError("Некорректный список реплик.")
        previous_start = -1
        for item in data[collection]:
            if not (math.isfinite(item["start"]) and math.isfinite(item["end"])
                    and 0 <= item["start"] <= item["end"]):
                raise ValueError("Некорректные временные метки.")
            if item["start"] < previous_start or item["end"] > data["duration"] + 0.1:
                raise ValueError("Временные метки нарушают порядок или выходят за пределы записи.")
            previous_start = item["start"]
            if collection != "segments" and not isinstance(item["text"], str):
                raise ValueError("Некорректный текст реплики.")
    for key in ("names", "reading"):
        if not isinstance(data[key], dict) or not all(isinstance(s, str) for s in data[key].values()):
            raise ValueError("Некорректные свойства проекта.")
    for key in data["names"]:
        if not isinstance(key, str) or not key.isascii() or not key.isdecimal() or len(key) > 18:
            raise ValueError("Некорректный идентификатор говорящего.")
    for item in data["turns"] + data["original"] + data["segments"]:
        speaker = item.get("speaker")
        if speaker is not None and type(speaker) is not int:
            raise ValueError("Некорректный идентификатор говорящего.")
    if not isinstance(data["source"], str) or not isinstance(data["title"], str):
        raise ValueError("Некорректное имя записи.")
    if "reviewed_turns" in data and (not isinstance(data["reviewed_turns"], list) or not all(
            isinstance(i, int) and 0 <= i < len(data["turns"]) for i in data["reviewed_turns"])):
        raise ValueError("Некорректные отметки проверки.")
    data.setdefault("rejected", [])
    return data


def save_project(destination, project, media, embedded):
    target = Path(destination).resolve()
    media = Path(media).resolve() if media else None
    if media == target:
        raise ValueError("Для проекта выберите имя, отличное от исходной записи.")
    if embedded and (not media or not media.is_file()):
        raise ValueError("Найдите запись перед сохранением переносимого проекта.")
    snapshot = copy.deepcopy(project)
    if not embedded and media and media.is_file():
        snapshot["source"] = str(media)
    suffix = media.suffix.casefold() if media else ""
    archive_media = "media/recording" + suffix if re.fullmatch(r"\.[a-z0-9]{1,10}", suffix) else "media/recording.bin"

    def write(path):
        with zipfile.ZipFile(path, "w", allowZip64=True) as archive:
            archive.writestr("project.json", json_bytes(snapshot), compress_type=zipfile.ZIP_DEFLATED)
            if embedded:
                archive.write(media, archive_media, compress_type=zipfile.ZIP_STORED)

    atomic_write(target, write)


def open_project(path, work):
    path = Path(path)
    with zipfile.ZipFile(path) as archive:
        info = archive.getinfo("project.json")
        if info.file_size > MAX_PROJECT_JSON:
            raise ValueError("Описание проекта слишком большое.")
        project = validate(json.loads(archive.read(info)))
        embedded = [i for i in archive.infolist() if re.fullmatch(r"media/recording\.[a-z0-9]{1,10}", i.filename)]
        if len(embedded) > 1:
            raise ValueError("В проекте найдено несколько встроенных записей.")
        if embedded:
            if embedded[0].file_size > shutil.disk_usage(work).free:
                raise ValueError("Недостаточно места для извлечения записи из проекта.")
            media = Path(work) / Path(embedded[0].filename).name
            with archive.open(embedded[0]) as source, media.open("wb") as target:
                shutil.copyfileobj(source, target, 1024 * 1024)
            return project, media, True
    original = Path(project["source"]) if project["source"] else None
    if original and original.is_file():
        return project, original, False
    relative = path.parent / original.name if original else None
    return project, relative if relative and relative.is_file() else None, False


FILLER = re.compile(r"(?<!\w)(?:угу|ага|м[м-]{2,}|э[э-]{2,})(?!\w)", re.IGNORECASE)
STUTTER = re.compile(r"(?<!\w)([а-яё]{1,3})(?:[-‑]\1){1,2}[-‑](\1[а-яё]{2,})(?!\w)", re.IGNORECASE)
REPEAT = re.compile(r"\b([а-яё]{2,})(?:,?\s+\1)+\b", re.IGNORECASE)
UNCLOSED = re.compile(r"(?:[а-яё]+[ -]+){0,4}[а-яё]{2,}(?:—|…|\.\.\.)\s*$", re.IGNORECASE)


def reading_text(project, index):
    return project["reading"].get(str(index), project["turns"][index]["text"])


def prepare_reading(project):
    def remove_stutter(match):
        complete = match[2]
        if match[0][0].isupper():
            return complete[0].upper() + complete[1:]
        return complete

    for index, turn in enumerate(project["turns"]):
        key = str(index)
        if key in project["reading"]:
            continue
        edited = STUTTER.sub(remove_stutter, turn["text"])
        if edited != turn["text"]:
            project["reading"][key] = edited


def suggestions(project):
    for index, _ in enumerate(project["turns"]):
        text = reading_text(project, index)
        for kind, pattern in (("Слово-паразит или ответ", FILLER), ("Повтор", REPEAT), ("Незаконченная фраза", UNCLOSED)):
            for match in pattern.finditer(text):
                replacement = match[1] if kind == "Повтор" else ""
                marker = [index, match.start(), match[0], kind]
                if marker not in project["rejected"]:
                    yield marker, replacement


def apply_suggestion(project, marker, replacement):
    index, start, old, _ = marker
    text = reading_text(project, index)
    end = start + len(old)
    if text[start:end] != old:
        raise ValueError("Реплика изменилась. Выберите предложение ещё раз.")
    if not replacement:
        while end < len(text) and text[end] in " ,":
            end += 1
        if end == len(text) - 1 and text[end] in ".!?":
            end += 1
    prefix, suffix = text[:start], text[end:]
    if not replacement and (not prefix.strip() or prefix.rstrip().endswith((".", "!", "?", "…"))):
        lead = len(suffix) - len(suffix.lstrip())
        suffix = suffix[:lead] + suffix[lead:lead + 1].upper() + suffix[lead + 1:]
    edited = (prefix + replacement + suffix).strip(" ,")
    project["reading"][str(index)] = edited
    project["rejected"] = [previous for previous in project["rejected"] if previous[0] != index]
