"""Transcript filtering, review flags, undo, and the continuous player."""
import copy
import re
import threading
import tkinter as tk
from bisect import bisect_left, bisect_right
from operator import itemgetter
from tkinter import ttk

from studio_audio import play_media
from studio_project import speaker_name, timecode


def overlaps(project):
    """Union of times where two distinct labels are simultaneously active."""
    edges = []
    for span in project["segments"]:
        speaker = span.get("speaker")
        if speaker is not None and span["end"] > span["start"]:
            edges.extend(((span["start"], 1, speaker), (span["end"], -1, speaker)))
    masks, counts, previous = [], {}, None
    for point, delta, speaker in sorted(edges):
        if previous is not None and point > previous and len(counts) >= 2:
            if masks and masks[-1][1] == previous:
                masks[-1] = (masks[-1][0], point)
            else:
                masks.append((previous, point))
        value = counts.get(speaker, 0) + delta
        if value:
            counts[speaker] = value
        else:
            counts.pop(speaker, None)
        previous = point
    return masks


class EditorActions:
    def build_tools(self, parent):
        self.undo_stack, self.overlap_ranges = [], []
        self.query = tk.StringVar()
        self.only_review = tk.BooleanVar()
        self.player_position = tk.DoubleVar()
        self.player_stamp = tk.StringVar(value="00:00 / 00:00")
        self.dragging_playhead = False
        self.continuous = False
        row = self.row(parent, (0, 7))
        ttk.Label(row, text="Поиск").pack(side="left", padx=(0, 6))
        self.find_entry = ttk.Entry(row, textvariable=self.query, width=25)
        self.find_entry.pack(side="left", padx=(0, 7))
        self.filter_speaker = ttk.Combobox(row, state="readonly", width=16, values=("Все говорящие",))
        self.filter_speaker.current(0)
        self.filter_speaker.pack(side="left", padx=(0, 7))
        self.filter_speaker.bind("<<ComboboxSelected>>", self.filters_changed)
        self.review_toggle = ttk.Checkbutton(row, text="Спорные", variable=self.only_review,
                                             command=self.filters_changed)
        self.review_toggle.pack(side="left", padx=(0, 7))
        self.replace_btn = self.button(row, "Найти и заменить…", self.replace_dialog, side="right")
        self.undo_btn = self.button(row, "Отменить правку", self.undo_edit, side="right")
        self.query.trace_add("write", self.filters_changed)

    def build_player(self, parent):
        row = self.row(parent, (6, 3))
        self.master_play = self.button(row, "▶ Вся запись", self.toggle_continuous)
        ttk.Label(row, textvariable=self.player_stamp, style="Muted.TLabel", width=18).pack(side="right", padx=(8, 0))
        self.seekbar = ttk.Scale(row, from_=0, to=1, variable=self.player_position, command=self.marker_changed)
        self.seekbar.pack(side="left", fill="x", expand=True)
        self.seekbar.bind("<ButtonPress-1>", self.seek_press)
        self.seekbar.bind("<ButtonRelease-1>", self.seek_release)

    def seek_press(self, _event):
        self.dragging_playhead = True

    def seek_release(self, _event):
        self.dragging_playhead = False
        if self.continuous:
            self.play_from(self.player_position.get())

    def marker_changed(self, _value=None):
        duration = self.project["duration"] if self.project else 0
        self.player_stamp.set(f"{timecode(self.player_position.get())} / {timecode(duration)}")
        self.highlight_position(self.player_position.get())

    def toggle_continuous(self):
        if self.continuous:
            self.stop_play()
        elif self.project and self.media:
            start = self.player_position.get()
            self.play_from(start if start < self.project["duration"] - .05 else 0)

    def play_from(self, start):
        if self.busy or self.recorder or not self.project or not self.media:
            return
        self.stop_play()
        self.continuous = True
        self.play_button = self.master_play
        self.master_play.configure(text="■ Остановить")
        serial, stop, media, duration = self.play_serial, threading.Event(), self.media, self.project["duration"]
        self.play_stop = stop
        self.player_position.set(start)
        self.marker_changed()

        def listen():
            try:
                play_media(self.ffmpeg, media, start, duration, stop,
                           lambda position: self.events.put(("play-position", (serial, position))))
                self.events.put(("play_done", serial))
            except Exception as exc:
                self.events.put(("play_error", (serial, str(exc))))
        self.run_audio_worker(listen)

    def show_position(self, serial, value):
        if serial != self.play_serial or self.dragging_playhead:
            return
        self.player_position.set(value)
        self.marker_changed()

    def highlight_position(self, value):
        if not self.project:
            return
        rows = self.current_rows()
        index = bisect_right(self.play_starts, value) - 1
        playing = None
        while index >= 0 and self.play_ends[index] >= value:
            ident = str(index)
            if value <= rows[index]["end"] and self.table.exists(ident):
                playing = ident
                break
            index -= 1
        if playing == self.playing_row:
            return
        if self.playing_row is not None and self.table.exists(self.playing_row):
            tags = self.table.item(self.playing_row, "tags")
            self.table.item(self.playing_row, tags=[tag for tag in tags if tag != "playing"])
        self.playing_row = playing
        if playing is not None:
            self.table.item(playing, tags=(*self.table.item(playing, "tags"), "playing"))
            self.table.see(playing)

    def reset_project_tools(self):
        self.undo_stack.clear()
        self.overlap_ranges = overlaps(self.project)
        self.filter_speaker.current(0)
        self.only_review.set(False)
        self.player_position.set(0)
        self.seekbar.configure(to=max(.1, self.project["duration"]))
        self.marker_changed()
        self.query.set("")

    def sync_filter_speakers(self):
        index = self.filter_speaker.current()
        selected = self.filter_ids[index] if index > 0 else None
        ids = self.speakers(self.project)
        self.filter_ids = ["all", None, *ids] if self.project["diarization_enabled"] else ["all"]
        names = ["Все говорящие", *[speaker_name(self.project, speaker) for speaker in self.filter_ids[1:]]]
        self.filter_speaker.configure(values=names)
        self.filter_speaker.current(self.filter_ids.index(selected) if index > 0 and selected in self.filter_ids else 0)

    def filters_changed(self, *_):
        if hasattr(self, "show_times"):
            self.refresh_controls()
        if self.project:
            self.commit_edit()
            self.refresh_table(self.selected)

    def review_reason(self, index, turn, reviewed):
        if index in reviewed or not self.project["diarization_enabled"]:
            return ""
        if turn.get("speaker") is None:
            return "Говорящий не определён"
        begin, end = turn["start"], turn["end"]
        left = bisect_right(self.overlap_ranges, begin, key=itemgetter(1))
        right = bisect_left(self.overlap_ranges, end, lo=left, key=itemgetter(0))
        if any(min(end, last) - max(begin, first) >= .08 for first, last in self.overlap_ranges[left:right]):
            return "Перекрытие голосов"
        return ""

    def toggle_reviewed(self):
        if self.selected is None or self.busy:
            return
        self.commit_edit()
        index = self.selected
        self.remember_edit()
        marks = set(self.project.get("reviewed_turns", []))
        if index in marks:
            marks.remove(index)
        else:
            marks.add(index)
        self.project["reviewed_turns"] = sorted(marks)
        self.dirty = True
        self.refresh_table(index)

    def remember_edit(self):
        fields = ("turns", "segments", "names", "reading", "rejected", "reviewed_turns")
        self.undo_stack.append({key: copy.deepcopy(self.project[key]) for key in fields if key in self.project})
        del self.undo_stack[:-25]

    def undo_edit(self, _event=None):
        if not self.busy and self.project:
            self.commit_edit()
            if self.undo_stack:
                previous = self.undo_stack.pop()
                self.project.pop("reviewed_turns", None)
                self.project.update(previous)
                self.overlap_ranges = overlaps(self.project)
                self.dirty = True
                self.refresh_table(self.selected)
                self.status.set("Правка отменена")
        return "break"

    def replace_words(self, term, substitute, all_rows):
        self.commit_edit()
        if not term or self.version.current() == 2:
            return 0
        pattern = re.compile(re.escape(term), re.IGNORECASE)
        selected = self.selected
        indices = range(len(self.project["turns"])) if all_rows else ([] if selected is None else [selected])
        edits = {}
        count = 0
        for index in indices:
            before = self.row_text(index)
            after, found = pattern.subn(lambda _: substitute, before)
            if after != before:
                edits[index] = after
                count += found
        if edits:
            self.remember_edit()
            for index, value in edits.items():
                if self.version.current() == 1:
                    self.project["reading"][str(index)] = value
                else:
                    self.project["turns"][index]["text"] = value
            self.project["rejected"] = [marker for marker in self.project["rejected"] if marker[0] not in edits]
            self.dirty = True
            self.refresh_table(selected)
        return count

    def replace_dialog(self):
        if not self.project or self.version.current() == 2:
            return
        popup = tk.Toplevel(self.window)
        popup.title("Найти и заменить")
        popup.transient(self.window)
        popup.grab_set()
        panel = ttk.Frame(popup, padding=16)
        panel.pack(fill="both", expand=True)
        for title in ("Найти текст", "Заменить на"):
            ttk.Label(panel, text=title).pack(anchor="w")
            entry = ttk.Entry(panel, width=40)
            entry.pack(fill="x", pady=(3, 10))
            if title == "Найти текст":
                find = entry
            else:
                replace = entry
        find.insert(0, self.query.get())
        find.focus_set()
        status = ttk.Label(panel, style="Muted.TLabel")
        status.pack(anchor="w")
        actions = self.row(panel, (7, 0))

        def apply(all_rows):
            count = self.replace_words(find.get(), replace.get(), all_rows)
            status.configure(text=f"Заменено: {count}" if count else "Совпадений для замены нет")
        self.button(actions, "В реплике", lambda: apply(False))
        self.button(actions, "Во всём тексте", lambda: apply(True), action=True)
        self.button(actions, "Закрыть", popup.destroy)
