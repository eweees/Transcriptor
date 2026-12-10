"""Draw lightweight, editable README diagrams from the actual processing pipeline."""
import html
import math
import os
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'docs/images'
W, H, SCALE = 1400, 600, 2
CREAM, PAPER, INK, SOFT = '#f4f1eb', '#fffdf9', '#26382f', '#657368'
GREEN, SAGE, LILAC, BORDER = '#426651', '#dce9dc', '#e9e3f2', '#d6dcd2'


class Drawing:
    def __init__(self):
        self.image = Image.new('RGBA', (W*SCALE, H*SCALE))
        self.draw = ImageDraw.Draw(self.image)
        self.svg = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">']

    def box(self, x, y, w, h, fill, radius=18, stroke=None, width=1):
        self.draw.rounded_rectangle(tuple(round(v*SCALE) for v in (x,y,x+w,y+h)), radius=radius*SCALE,
                                    fill=fill, outline=stroke, width=width*SCALE)
        self.svg.append(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{radius}" fill="{fill}" stroke="{stroke or "none"}" stroke-width="{width}"/>')

    def line(self, points, color=GREEN, width=2, dashed=False):
        if dashed:
            for a,b in zip(points,points[1:]):
                length=math.dist(a,b)
                for offset in range(0,math.ceil(length),14):
                    end=min(offset+7,length)
                    q=[(a[0]+(b[0]-a[0])*t/length,a[1]+(b[1]-a[1])*t/length) for t in (offset,end)]
                    self.draw.line([(round(x*SCALE),round(y*SCALE)) for x,y in q],fill=color,width=width*SCALE)
        else:
            self.draw.line([(round(x*SCALE),round(y*SCALE)) for x,y in points],fill=color,width=width*SCALE,joint='curve')
        coords=' '.join(f'{x},{y}' for x,y in points)
        dash=' stroke-dasharray="7 7"' if dashed else ''
        self.svg.append(f'<polyline points="{coords}" fill="none" stroke="{color}" stroke-width="{width}" stroke-linecap="round" stroke-linejoin="round"{dash}/>')

    def polygon(self, points, fill):
        self.draw.polygon([(round(x*SCALE),round(y*SCALE)) for x,y in points],fill=fill)
        self.svg.append('<polygon points="'+' '.join(f'{x},{y}' for x,y in points)+f'" fill="{fill}"/>')

    def circle(self,x,y,r,fill):
        self.draw.ellipse(tuple(round(v*SCALE) for v in (x-r,y-r,x+r,y+r)),fill=fill)
        self.svg.append(f'<circle cx="{x}" cy="{y}" r="{r}" fill="{fill}"/>')

    def text(self, value,x,y,size=18,color=INK,bold=False,center=False):
        fonts=Path(os.environ.get('WINDIR','C:/Windows'))/'Fonts'
        try:font=ImageFont.truetype(str(fonts/('seguisb.ttf' if bold else 'segoeui.ttf')),size*SCALE)
        except OSError:font=ImageFont.truetype('DejaVuSans-Bold.ttf' if bold else 'DejaVuSans.ttf',size*SCALE)
        length=self.draw.textlength(value,font=font)/SCALE
        left=x-length/2 if center else x
        self.draw.text((round(left*SCALE),round(y*SCALE)),value,font=font,fill=color,anchor='lt')
        self.svg.append(f'<text x="{x}" y="{y+size*.83}" text-anchor="{"middle" if center else "start"}" font-family="Segoe UI, DejaVu Sans, Arial, sans-serif" font-size="{size}" font-weight="{600 if bold else 400}" fill="{color}">{html.escape(value)}</text>')

    def arrow(self,x1,x2,y):
        self.line([(x1,y),(x2,y)],'#84998b',3)
        self.line([(x2-7,y-5),(x2,y),(x2-7,y+5)],'#84998b',3)

    def waveform(self,x,y,w,height,color=GREEN):
        self.line([(x,y),(x+w,y)],BORDER,1)
        for n in range(31):
            amplitude=height*(.18+.82*abs(math.sin(n*1.77))*math.sin(math.pi*(n+1)/33))
            px=x+n*w/30
            self.line([(px,y-amplitude/2),(px,y+amplitude/2)],color,3)

    def fox(self,cx,cy):
        orange,light='#cb895b','#fff7e9'
        self.polygon([(cx-27,cy-5),(cx-26,cy-31),(cx-7,cy-18),(cx+7,cy-18),(cx+26,cy-31),(cx+27,cy-5),(cx+19,cy+17),(cx,cy+29),(cx-19,cy+17)],orange)
        self.polygon([(cx-23,cy-24),(cx-12,cy-17),(cx-22,cy-10)],'#edbb96')
        self.polygon([(cx+23,cy-24),(cx+12,cy-17),(cx+22,cy-10)],'#edbb96')
        self.polygon([(cx-23,cy+2),(cx,cy+14),(cx+23,cy+2),(cx+16,cy+17),(cx,cy+25),(cx-16,cy+17)],light)
        for dx in (-11,11):self.circle(cx+dx,cy-2,2,INK)
        self.polygon([(cx-4,cy+12),(cx+4,cy+12),(cx,cy+16)],INK)
        self.line([(cx,cy+16),(cx,cy+19)],INK,1)

    def save(self,name):
        OUT.mkdir(exist_ok=True,parents=True)
        self.svg.append('</svg>')
        (OUT/(name+'.svg')).write_text('\n'.join(self.svg)+'\n',encoding='utf-8')
        self.image.save(OUT/(name+'.png'),optimize=True)


def diagram(language):
    ru=language=='ru'
    d=Drawing();d.box(1,1,W-2,H-2,CREAM,28,BORDER)
    d.text('Как запись превращается в текст' if ru else 'From recording to readable text',700,35,38,bold=True,center=True)
    d.text('Две нейросети. Понятный результат. Всё на вашем компьютере.' if ru else 'Two models. A clear transcript. Everything stays on your computer.',700,90,20,SOFT,center=True)
    positions=[(40,228),(312,214),(570,228),(842,228),(1114,246)]
    titles=['Аудио / видео','Подготовка','Nemotron','GigaAM','Готовый текст'] if ru else ['Audio / video','Preparation','Nemotron','GigaAM','Your transcript']
    captions=['или диктофон','FFmpeg','Кто и когда говорит','Слова и','Редактор + экспорт'] if ru else ['or microphone recording','FFmpeg','Who speaks and when','Words and','Review + export']
    colors=[PAPER,'#eeece4',SAGE,LILAC,PAPER]
    for i,((x,w),title,caption,color) in enumerate(zip(positions,titles,captions,colors)):
        d.box(x,163,w,268,color,18,BORDER)
        d.text(f'0{i+1}',x+20,183,14,SOFT,bold=True)
        d.text(title,x+20,213,26,bold=True)
        d.text(caption,x+20,255,16,SOFT)
    d.waveform(62,334,181,61)
    d.text('MP3 · WAV · MP4',154,387,16,SOFT,center=True)
    d.waveform(332,320,57,20,'#9baba0');d.waveform(332,353,57,20,'#9baba0')
    d.arrow(403,420,336);d.waveform(435,336,69,34)
    d.text('16 кГц · моно' if ru else '16 kHz · mono',419,387,16,SOFT,center=True)
    for i,color in enumerate((GREEN,'#8a79a0','#bc845e')):
        y=310+i*29;d.circle(598,y,10,PAPER);d.text(str(i+1),598,y-9,13,INK,center=True)
        d.line([(620,y),(773,y)],'#c6d6c6',4)
        start=620+(0,35,15)[i];end=start+(83,108,66)[i];d.line([(start,y),(min(end,773),y)],color,7)
    d.box(590,393,135 if ru else 112,22,PAPER,11)
    d.text('по желанию' if ru else 'optional',657 if ru else 646,396,13,GREEN,center=True)
    d.text('временные метки' if ru else 'timestamps',862,277,16,SOFT)
    d.fox(900,346)
    d.box(946,308,80,68,PAPER,5,'#b3b0bf')
    for y in (325,338,351):d.line([(957,y),(1008,y)],'#b9c9b9',2)
    d.line([(988,356),(1021,312)],GREEN,4)
    d.polygon([(986,360),(988,349),(994,354)],GREEN)
    d.text('Речь → текст' if ru else 'Speech → text',956,393,15,SOFT,center=True)
    for i,(label,color) in enumerate(zip(['Давайте начнём…','Да, давайте…'] if ru else ["Let’s begin…","Sounds good…"],(GREEN,'#8a79a0'))):
        y=307+i*49;d.circle(1142,y,10,color);d.text(str(i+1),1142,y-9,13,PAPER,center=True)
        d.text(label,1160,y-10,15,INK)
        d.line([(1160,y+16),(1327-i*20,y+16)],'#c7d0c7',3)
    for i,label in enumerate(('TXT','Word','PDF')):
        x=1134+i*69;d.box(x,393,61,23,(SAGE,LILAC,'#eee8df')[i],7)
        d.text(label,x+30,396,13,INK,center=True)
    for i in range(4):d.arrow(positions[i][0]+positions[i][1]+6,positions[i+1][0]-8,303)
    d.line([(548,303),(548,476),(820,476),(820,303)],'#9bae9e',2,True)
    for x in (548,820):d.circle(x,303,4,'#84998b')
    d.text('Если разделение выключено' if ru else 'When speaker separation is off',684,494,16,SOFT,center=True)
    d.text('Имена задаёте вы · Таймкоды можно скрыть · Файлы остаются у вас' if ru else 'Name speakers yourself · Hide timestamps if needed · Keep your files private',700,552,18,SOFT,center=True)
    d.save('workflow-'+language)


if __name__=='__main__':
    for language in ('ru','en'):diagram(language)
    icon=ROOT/'build/TranscriptionStudio/studio.ico'
    if icon.exists():
        with Image.open(icon) as mark:mark.convert('RGBA').save(OUT/'logo.png',optimize=True)
    version=(ROOT/'VERSION').read_text(encoding='ascii').strip()
    for name,left,right,color,ink in [('release','release',version,GREEN,'#ffffff'),('windows','Windows','11 x64',LILAC,INK),('license','code','MIT',SAGE,INK)]:
        a,b=len(left)*7+20,len(right)*7+20
        badge=f'<svg xmlns="http://www.w3.org/2000/svg" width="{a+b}" height="24" role="img" aria-label="{left}: {right}"><title>{left}: {right}</title><defs><clipPath id="round"><rect width="{a+b}" height="24" rx="5"/></clipPath></defs><g clip-path="url(#round)"><rect width="{a}" height="24" fill="{INK}"/><rect x="{a}" width="{b}" height="24" fill="{color}"/></g><g font-family="Segoe UI,Arial,sans-serif" font-size="12" text-anchor="middle"><text x="{a/2}" y="16" fill="#ffffff">{left}</text><text x="{a+b/2}" y="16" fill="{ink}">{right}</text></g></svg>'
        (OUT/('badge-'+name+'.svg')).write_text(badge+'\n',encoding='utf-8')
    for p in sorted(OUT.glob('workflow-*')):print(p.name,p.stat().st_size)
