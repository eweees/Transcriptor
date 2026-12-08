"""Export an edited transcript into one selected offline format."""
import base64
import html
import os
import re
import subprocess
import tempfile
import sys
from pathlib import Path

from studio_project import atomic_write, json_bytes, reading_text, speaker_name, timecode

FORMATS = {"Word": ".docx", "PDF": ".pdf", "HTML": ".html",
           "TXT": ".txt", "SRT": ".srt", "JSON": ".json"}
XML_INVALID = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")


def export_rows(project, reading):
    rows = []
    for index, turn in enumerate(project["turns"]):
        body = reading_text(project, index) if reading else turn["text"]
        body = XML_INVALID.sub("", body).strip()
        if body:
            rows.append({**turn, "text": body, "name": speaker_name(project, turn.get("speaker"))})
    return rows


def grouped(rows):
    blocks = []
    for row in rows:
        if not blocks or row["name"] != blocks[-1][1] or row["start"] - blocks[-1][0] >= 60:
            blocks.append((row["start"], row["name"], [row["text"]]))
        else:
            blocks[-1][2].append(row["text"])
    return [(start, name, " ".join(text)) for start, name, text in blocks]


def export_file(kind, destination, project, reading=False, media=None, ffmpeg=None, timestamps=True):
    if not project["turns"]:
        raise ValueError("В проекте пока нет расшифровки.")
    if media and Path(destination).resolve() == Path(media).resolve():
        raise ValueError("Выберите другое имя, чтобы сохранить запись.")
    rows = export_rows(project, reading)
    if not rows:
        raise ValueError("В выбранной версии нет текста.")
    blocks = grouped(rows)
    title = XML_INVALID.sub("", " ".join(project["title"].split())) or "Расшифровка записи"
    edition = "Версия для чтения" if reading else "Дословная расшифровка"

    def write(path):
        if kind == "Word":
            write_word(path, title, edition, blocks, timestamps)
        elif kind == "PDF":
            write_pdf(path, title, edition, blocks, timestamps)
        elif kind == "HTML":
            if not media or not Path(media).is_file():
                raise ValueError("Найдите запись перед экспортом HTML с плеером.")
            write_html(path, title, edition, rows, media, ffmpeg)
        elif kind == "TXT":
            path.write_text("\n\n".join(f"{('[' + timecode(start) + '] ') if timestamps else ''}{name + ': ' if name else ''}{body}"
                                      for start, name, body in blocks) + "\n", encoding="utf-8-sig")
        elif kind == "SRT":
            path.write_text("\n\n".join(
                f"{index}\n{srt_time(row['start'])}"
                f" --> {srt_time(max(row['end'], row['start'] + .01))}\n"
                f"{row['name'] + ': ' if row['name'] else ''}{' '.join(row['text'].split())}"
                for index, row in enumerate(rows, 1)) + "\n", encoding="utf-8-sig")
        elif kind == "JSON":
            path.write_bytes(json_bytes({
                "title": title, "edition": edition, "duration": project["duration"],
                "speaker_names": project["names"], "turns": rows, "diarization": project["segments"],
                "original_words": project.get("original_words", []),
            }))
        else:
            raise ValueError("Неизвестный формат экспорта.")

    atomic_write(destination, write)


def srt_time(seconds):
    millis = max(0, round(seconds * 1000))
    h, rem = divmod(millis, 3600000)
    m, rem = divmod(rem, 60000)
    s, ms = divmod(rem, 1000)
    return f"{h:02}:{m:02}:{s:02},{ms:03}"


def write_word(path, title, edition, blocks, timestamps=True):
    from docx import Document
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn
    from docx.shared import Inches, Pt, RGBColor

    doc = Document()
    doc.core_properties.title = title
    doc.core_properties.author = ""
    section = doc.sections[0]
    section.page_width, section.page_height = Inches(8.5), Inches(11)
    section.top_margin = section.bottom_margin = Inches(.72)
    section.left_margin = section.right_margin = Inches(.87)
    normal = doc.styles["Normal"]
    normal.font.name, normal.font.size = "Arial", Pt(11)
    normal.font.color.rgb = RGBColor.from_string("202421")
    normal.paragraph_format.line_spacing = 1.24
    normal.paragraph_format.space_after = Pt(11)
    heading = doc.styles["Title"]
    heading.font.name, heading.font.size = "Arial", Pt(25)
    heading.font.color.rgb = RGBColor(0, 0, 0)
    heading.paragraph_format.keep_with_next = True
    title_paragraph = doc.add_paragraph(title, style="Title")
    for properties in (heading.element.get_or_add_pPr(), title_paragraph._p.get_or_add_pPr()):
        borders = properties.find(qn("w:pBdr"))
        if borders is not None:
            properties.remove(borders)
    border = OxmlElement("w:pBdr")
    bottom = OxmlElement("w:bottom")
    bottom.set(qn("w:val"), "nil")
    border.append(bottom)
    title_paragraph._p.get_or_add_pPr().append(border)
    metadata = doc.add_paragraph(edition)
    metadata.runs[0].font.color.rgb = RGBColor.from_string("58665D")
    metadata.paragraph_format.space_after = Pt(19)
    metadata.paragraph_format.keep_with_next = True
    for start, name, body in blocks:
        p = doc.add_paragraph()
        p.paragraph_format.keep_with_next = True
        p.paragraph_format.space_after = Pt(3)
        if name:
            p.add_run(name).bold = True
            p.add_run("   ")
        stamp = p.add_run(timecode(start) if timestamps else "")
        stamp.font.color.rgb = RGBColor.from_string("58665D")
        stamp.font.size = Pt(9)
        doc.add_paragraph(body)
    doc.save(path)


def write_pdf(path, title, edition, blocks, timestamps=True):
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import letter
    from reportlab.lib.styles import ParagraphStyle
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont
    from reportlab.platypus import Paragraph, SimpleDocTemplate

    fonts = (Path('/System/Library/Fonts/Supplemental') if sys.platform == 'darwin'
             else Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts")
    regular, bold = ('Arial.ttf', 'Arial Bold.ttf') if sys.platform == 'darwin' else ('arial.ttf', 'arialbd.ttf')
    pdfmetrics.registerFont(TTFont("StudioArial", str(fonts / regular)))
    pdfmetrics.registerFont(TTFont("StudioArialBold", str(fonts / bold)))
    pdfmetrics.registerFontFamily("StudioArial", normal="StudioArial", bold="StudioArialBold",
                                  italic="StudioArial", boldItalic="StudioArialBold")
    body = ParagraphStyle("Body", fontName="StudioArial", fontSize=11, leading=15,
                          spaceAfter=11, textColor=colors.HexColor("#202421"))
    title_style = ParagraphStyle("Title", parent=body, fontName="StudioArialBold",
                                 fontSize=24, leading=29, keepWithNext=True, spaceAfter=8)
    meta = ParagraphStyle("Meta", parent=body, fontSize=9, leading=12,
                          textColor=colors.HexColor("#58665D"), keepWithNext=True, spaceAfter=17)
    cue = ParagraphStyle("Cue", parent=body, leading=14, spaceAfter=3, keepWithNext=True)
    flow = [Paragraph(html.escape(title), title_style), Paragraph(edition, meta)]
    for start, name, text in blocks:
        label = f"<b>{html.escape(name)}</b> &nbsp;" if name else ""
        if label or timestamps:
            flow.append(Paragraph(label + (f'<font size="9" color="#58665D">{timecode(start)}</font>' if timestamps else ''), cue))
        flow.append(Paragraph(html.escape(text).replace("\n", "<br/>"), body))
    SimpleDocTemplate(str(path), pagesize=letter, leftMargin=62, rightMargin=62,
                      topMargin=53, bottomMargin=53, title=title).build(flow)


def write_html(path, title, edition, rows, media, ffmpeg):
    escaped = html.escape(title)
    with tempfile.TemporaryDirectory(dir=path.parent, prefix=".stt-audio-") as directory:
        mac = sys.platform == 'darwin'
        audio = Path(directory) / ("recording.m4a" if mac else "recording.mp3")
        codec = ['-c:a', 'aac'] if mac else ['-c:a', 'libmp3lame']
        subprocess.run([str(ffmpeg), "-nostdin", "-v", "error", "-i", str(media), "-map", "0:a:0",
                        "-vn", "-ac", "1", *codec, "-b:a", "48k", str(audio)],
                       check=True, capture_output=True, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        with path.open("w", encoding="utf-8") as file, audio.open("rb") as sound:
            file.write(f'''<!doctype html><html lang="ru"><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>{escaped}</title>
<style>
body{{margin:0;background:#f4f1eb;color:#25382f;font:16px/1.6 system-ui,sans-serif}}
main{{max-width:820px;margin:auto;padding:2rem 1rem 5rem}} h1{{font:2rem Georgia,serif}}
header{{position:sticky;top:0;background:#f4f1eb;padding:.5rem 0 1rem}} audio{{width:100%}}
section{{background:#fffdf9;border-radius:12px;padding:1rem 1.25rem}} article{{margin-bottom:1.2rem}}
button{{font:inherit;color:#345a42;background:#dce9dc;border:0;border-radius:6px;padding:.2rem .55rem;cursor:pointer}}
.meta{{color:#58665d}} p{{margin:.3rem 0;white-space:pre-wrap}}
@media print{{header{{position:static}}audio{{display:none}}article{{break-inside:avoid}}}}
</style><main><h1>{escaped}</h1><p class="meta">{edition}</p>
<header><audio id="audio" controls preload="metadata" src="data:audio/{'mp4' if mac else 'mpeg'};base64,''')
            while chunk := sound.read(3 * 65536):
                file.write(base64.b64encode(chunk).decode("ascii"))
            file.write('"></audio></header><section>')
            for row in rows:
                speaker = f" <strong>{html.escape(row['name'])}</strong>" if row["name"] else ""
                file.write(f'<article><button data-time="{row["start"]:.3f}">{timecode(row["start"])}</button>{speaker}'
                           f'<p>{html.escape(row["text"])}</p></article>')
            file.write('''</section></main><script>
const audio = document.getElementById('audio');
document.addEventListener('click', event => {
    const button = event.target.closest('button[data-time]');
    if (!button) return;
    audio.currentTime = Number(button.dataset.time);
    audio.play().catch(() => {});
});
</script></html>''')
