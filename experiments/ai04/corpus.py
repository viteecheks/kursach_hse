"""Fictional tariffs. Only this generator creates gold labels."""
import json
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas

FONT="/System/Library/Fonts/Supplemental/Arial.ttf"
pdfmetrics.registerFont(TTFont("Text",FONT))


def pct(n):
    return f"{n//100},{n%100:02}"


def terms(f,i,v):
    rate=700+f*100+11*i+(25 if v else 0)
    bp=50+25*(i%4)
    deposit=i%2==0
    days=90+30*i+10*f
    cap=120+10*i+f
    unit=["п.п.","п. п.","п.п."][i%3]
    def bonus(n):
        return f"{['Надбавка','Доплата','Бонус'][f]} {pct(n)} {unit}","bonus_bp",n
    rows=[("Вклад","product","deposit") if deposit else ("Накопительный счёт","product","savings"),
          (f"{['Ставка','Годовая ставка','Базовая ставка'][f]} {pct(rate)}%","rate_bp",rate),
          (f"Срок {days} дней","days",days) if deposit else
          (f"Лимит {cap} 000 руб.","cap_kop",cap*100000),
          bonus(bp)]
    if not deposit:
        rows.append(("На ежедневный остаток","balance","daily"))
    if v==0 or i%3==1:
        rows.append(("* Только новым клиентам","new_only",True))
    if v and i%3==2:
        rows.append(("* При подписке","subscription",True))
    if v==2:
        extra=[bonus(bp+25),(f"Ставка {pct(rate+75)}%","rate_bp",rate+75),
               (f"Срок {days+30} дней","days",days+30) if deposit else
               (f"Лимит {cap+5} 000 руб.","cap_kop",(cap+5)*100000)][i%3]
    else:
        extra=bonus(bp) if i%2 else (f"Ставка {pct(rate)}%","rate_bp",rate)
    rows.extend([("* "+extra[0],*extra[1:]),("* До 25% с учётом акций",None,None)])
    return rows


def render(n,f,i,v):
    rows=terms(f,i,v)
    pages=[rows[:4],rows[4:]] if f!=2 else [rows[:2],rows[2:4],rows[4:]]
    canvas=Canvas(f"pdf/{n}.pdf",pagesize=(700,440),invariant=True)
    canvas.setTitle("Учебная серия "+n)
    plan=[]
    for p,lines in enumerate(pages,1):
        scan=i in (0,3) or (i==4 and p==len(pages))
        sheet=Image.new("RGB",(2100,1320),"white")
        draw=ImageDraw.Draw(sheet)
        def rect(x,y,w,h,color):
            if scan:
                draw.rectangle((3*x,3*y,3*(x+w),3*(y+h)),fill=color)
            else:
                canvas.setFillColor(color)
                canvas.rect(x,440-y-h,w,h,stroke=0,fill=1)
        def put(x,y,text,size=13,color="#18374b",image=False,broken=False):
            font=ImageFont.truetype(FONT,size*3)
            if scan:
                draw.text((3*x,3*y),text,font=font,anchor="ls",fill=color)
            elif image:
                tile=Image.new("RGB",(870,84),"#edf6f4")
                ImageDraw.Draw(tile).text((0,60),text,font=font,anchor="ls",fill=color)
                canvas.drawInlineImage(tile,x,440-y-8,290,28)
                if broken:
                    canvas.saveState()
                    t=canvas.beginText(x,440-y)
                    t.setFont("Text",size)
                    t.setTextRenderMode(3)
                    t.textOut("Ставка 99%")
                    canvas.drawText(t)
                    canvas.restoreState()
            else:
                canvas.setFont("Text",size)
                canvas.setFillColor(color)
                canvas.drawString(x,440-y,text)
        put(28,32,f"СИНТЕТИЧЕСКАЯ СЕРИЯ     /     {n}     /     ЛИСТ {p} ИЗ {len(pages)}",10,"#02735e")
        put(28,74,["Тарифная карточка","Сравнение программ","Условия по каналам"][f],22)
        x=[30,354 if p%2 else 32,193][f]
        y=[128,141,136][f]
        put(x+9,y-12,["Предложение","Основная программа","Открытие в офисе"][f],12)
        others=[[],[32 if x==354 else 354],[25,520]][f]
        for other in others:
            put(other+8,y-12,"Другая программа" if f==1 else "Онлайн" if other==25 else "Архив",11)
        for j,(s,k,_) in enumerate(lines):
            top=y+j*54
            rect(x,top,310,50,"#edf6f4")
            for other in others:
                rect(other,top,310 if f==1 else 155,50,"#f0f1f4")
                put(other+8,top+31,"Ставка 4%",12)
            hidden=(i%3==1 and v==1 and k=="new_only")
            broken=i==5 and p==1 and j==1
            if hidden:
                rect(x+9,top+16,235,19,"#92a2ae")
            else:
                put(x+9,top+31,s,13 if i!=3 else 11,
                    image=broken or (i in (1,2) and (k=="bonus_bp" or s.startswith("*"))),
                    broken=broken)
            plan.append(dict(page=p,row=j+1,box=[x,top,x+310,top+50]))
        put(28,408,"Вымышленный тариф. Сноски относятся только к выбранной программе.",11)
        if scan:
            canvas.drawInlineImage(sheet,0,0,700,440)
        canvas.showPage()
    canvas.save()
    return plan,[None if i%3==1 and v==1 and k=="new_only" else [s,k,val] for s,k,val in rows]


if __name__=="__main__":
    Path("pdf").mkdir(exist_ok=True)
    plan,gold,split={},{},{}
    for f in range(3):
        for i in range(6):
            for v in range(3):
                n=f"Q{f+1}{i+1}-{v+1}"
                plan[n],gold[n]=render(n,f,i,v)
                split[n]=dict(part="dev" if not f else "check",layout=["card","program","channel"][f],
                              conflict=v==2,kind=["scan","cells","cells","small_scan","mixed","broken"][i])
    for key,obj in [("plan",plan),("gold",gold),("split",split)]:
        Path(key+".json").write_text(json.dumps(obj,ensure_ascii=False,indent=1)+"\n")
