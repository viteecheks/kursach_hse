"""Paired layout stress test. Reflow a readable source from each family."""
from pathlib import Path

import pdfplumber
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas

from common import read, texts, write

pdfmetrics.registerFont(TTFont("Body","/System/Library/Fonts/Supplemental/Arial.ttf"))


def render(path,lines,seed):
    canvas = Canvas(str(path),pagesize=(920,448),invariant=True)
    canvas.setTitle("Сравнительная таблица "+path.stem)
    def cell(x,y,w,h,s,fill="#edf2f4",ink="#203c52",size=10):
        canvas.setFillColor(fill)
        canvas.rect(x,448-y-h,w-1,h-1,stroke=0,fill=1)
        canvas.setFillColor(ink)
        canvas.setFont("Body",size)
        canvas.drawString(x+10,448-y-h/2-4,s)
        assert pdfmetrics.stringWidth(s,"Body",size)<w-18
    for p in range(3):
        cell(24,23,870,38,"Сравнение редакций    /    "+path.stem+"    /    лист "+str(p+1),
             "#ffffff",size=18)
        cell(24,66,870,30,"Учебный материал. Выберите розничный сегмент и текущую редакцию.",
             "#ffffff","#007363",12)
        top = 112+p*7
        height = 38+seed*2
        retail = (seed+p)%2
        widths = [208,228,208,228] if p!=1 else [230,206,230,206]
        x = 24
        for g in range(2):
            cell(x,top,sum(widths[:2]),31,"Розница" if g==retail else "Другой сегмент",
                 "#183752","#ffffff",12)
            for c in range(2):
                w = widths[2*g+c]
                active = c==(seed+p+g)%2
                target = g==retail and active
                cell(x,top+31,w,26,"Текущая" if active else "Архив",
                     "#cdece3" if target else "#d9e4ea")
                for i,line in enumerate(lines[p*len(lines)//3:(p+1)*len(lines)//3]):
                    value = line if target else ["Ставка 4%","Срок 90 дней","Без пополнения"][i]
                    cell(x,top+57+i*height,w,height,value,"#edf9f5" if target else "#f2f5f7",size=9)
                x += w
        cell(24,383,870,30,"Продолжение одной редакции. Сноски распространяются на все листы.",
             "#ffffff","#476378")
        canvas.showPage()
    canvas.save()


def parse(path):
    found = []
    with pdfplumber.open(path) as pdf:
        for page in pdf.pages:
            words = page.extract_words()
            def bounds(word):
                return next(r for r in page.rects if r["x0"]<=word["x0"]<r["x1"]
                            and r["top"]<=word["top"]<r["bottom"])
            group = bounds(next(w for w in words if w["text"]=="Розница"))
            header = bounds(next(w for w in words if w["text"]=="Текущая"
                                 and group["x0"]<w["x0"]<group["x1"]))
            cells = sorted((r for r in page.rects if r["x0"]==header["x0"]
                            and r["width"]==header["width"] and r["top"]>header["bottom"]),
                           key=lambda r:r["top"])
            for i,r in enumerate(cells,1):
                box = [r[k] for k in ("x0","top","x1","bottom")]
                found.append(dict(page=page.page_number,row=i,box=box,text=page.crop(box).extract_text()))
    return found


if __name__=="__main__":
    Path("layout").mkdir(exist_ok=True)
    docs,split = read("inputs"),read("split")
    report = {}
    for i,f in enumerate(sorted({s[1] for s in split.values()})):
        name = next(n for n,d in docs.items() if split[n][1]==f and all(texts(d)))
        lines = texts(docs[name])
        path = Path("layout")/(name+".pdf")
        render(path,lines,i)
        rows = parse(path)
        report[name] = dict(family=f,rows=rows,matched=[r["text"] for r in rows]==lines)
        print(name,len(rows),report[name]["matched"])
    write("layout_report",report)
