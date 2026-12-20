"""Only this file knows the synthetic truth. Paired revisions per product."""
import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas

FONT = "/System/Library/Fonts/Supplemental/Arial.ttf"
pdfmetrics.registerFont(TTFont("A", FONT))
font = ImageFont.truetype(FONT,42)


def data(f,i,v):
    dep = i%2 == 0
    rate = 600+100*f+i*17+25*v
    bonus = 50+i*25
    def percent(n):
        return f"{n//100},{n%100:02d}"
    intro = [("Вклад","product","deposit") if dep else ("Накопительный счёт","product","savings"),
             (["Ставка ","Базовая ставка ","Годовая ставка "][f]+percent(rate)+"%","rate_bp",rate)]
    if dep:
        term = 60+30*i+f
        intro.append((f"Срок {term} дней","days",term))
    else:
        intro.extend([("На ежедневный остаток","balance","daily"),
                      (f"Лимит {50+i} 000 руб.","cap_kop",(50+i)*100000)])
    intro.append((["Надбавка ","Бонус ","Доплата "][f]+percent(bonus)+" п.п.","bonus_bp",bonus))
    foot = []
    if not v or i%2:
        foot.append(("* Только новым клиентам","new_only",True))
    if not i%2:
        foot.append(("* Пополнение запрещено","no_topup",True))
    if v:
        foot.append(("* При подписке","subscription",True))
    if (i+v)%2:
        foot.append(("* Надбавка "+percent(bonus+25)+" п.п.","bonus_bp",bonus+25))
    else:
        foot.append(("* Ставка "+percent(rate+50)+"%","rate_bp",rate+50))
    foot.append(("* До 29% с учётом акций",None,None))
    return [intro,foot] if f!=2 else [intro[:2],intro[2:],foot]


def render(name,f,i,v):
    pages = data(f,i,v)
    c = Canvas(f"pdf/{name}.pdf",pagesize=(640,460),invariant=True)
    c.setTitle("Синтетический тариф "+name)
    boxes,truth = [],[]
    for p,rows in enumerate(pages,1):
        scan = i==0 or (i==3 and p==1)
        page = Image.new("RGB",(1920,1380),"white")
        draw = ImageDraw.Draw(page)
        def rect(x,y,w,h,color):
            c.setFillColor(color)
            c.rect(x,460-y-h,w,h,fill=1,stroke=0)
            draw.rectangle((3*x,3*y,3*(x+w),3*(y+h)),fill=color)
        def put(x,y,s,size=14,color="#173854",raster=False,damaged=False):
            c.setFont("A",size)
            c.setFillColor(color)
            if raster or damaged:
                tile = Image.new("RGB",(858,75),"#eef6f5")
                ImageDraw.Draw(tile).text((0,0),s,font=font,fill=color)
                c.drawInlineImage(tile,x,460-y-7,286,25)
                if damaged:
                    c.saveState()
                    t = c.beginText(x,460-y)
                    t.setTextRenderMode(3)
                    t.textOut("Ставка 99%")
                    c.drawText(t)
                    c.restoreState()
            else:
                c.drawString(x,460-y,s)
            draw.text((3*x,3*y),s,font=ImageFont.truetype(FONT,3*size),fill=color,anchor="ls")
        put(30,36,"УЧЕБНАЯ РЕДАКЦИЯ     /     "+name+"     /     "+str(p)+" из "+str(len(pages)),11,"#007366")
        put(30,76,"Сноски к тарифу" if p==len(pages) else "Условия размещения",23)
        x = [32,322 if p==1 else 24,28 if p%2 else 326][f]
        y = [140,158,133][f]
        step = [51,48,57][f]
        if f:
            other = 24 if x>300 else 324
            put(other+8,y-13,"Архивная редакция",13)
            for j in range(len(rows)):
                rect(other,y+j*step,294,step-3,"#f1f2f4")
                put(other+8,y+j*step+30,"Ставка 3%",13,"#526678")
        put(x+8,y-13,"Действующие условия",13,"#007366")
        for j,(s,k,n) in enumerate(rows):
            top = y+j*step
            rect(x,top,294,step-3,"#eef6f5")
            put(x+8,top+30,s,raster=i in (1,3) and p==len(pages) and j==len(rows)-2,
                damaged=i in (2,3) and p==1 and j==1 and not scan)
            boxes.append(dict(page=p,row=j+1,box=[x,top,x+294,top+step-3]))
            truth.append([s,k,n])
        put(30,427,"Вымышленный пример. Учитывайте только действующую редакцию.",11)
        if scan:
            # Start a fresh page stream so even invisible selectable text is absent.
            c._code.clear()
            c.drawInlineImage(page,0,0,640,460)
        c.showPage()
    c.save()
    return boxes,truth


if __name__=="__main__":
    Path("pdf").mkdir(exist_ok=True)
    plans,truth,split = {},{},{}
    for f in range(3):
        for i in range(4):
            for v in range(2):
                key = f"N{f+1}{i+1}-{v+1}"
                plans[key],truth[key] = render(key,f,i,v)
                split[key] = ["dev" if f==0 else "check",["card","mirror","ledger"][f],
                              ["scan","raster","damaged","mixed"][i]]
    for name,data in [("plans",plans),("gold",truth),("split",split)]:
        Path(name+".json").write_text(json.dumps(data,ensure_ascii=False,indent=1)+"\n")
