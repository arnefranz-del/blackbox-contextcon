"""Render the illustrated lay-audience cut from its recorded case files and voice edit."""
from functools import lru_cache
from hashlib import sha256
from pathlib import Path
import json
import re
import subprocess
import tempfile
from PIL import Image, ImageDraw, ImageFont

HERE = Path(__file__).resolve().parent
FILM = HERE.parent
MEDIA = FILM / "aufnahmen"
W,H,FPS = 1280,720,24
PAPER = "#F7F3E8"
BLACK = "#192B30"
BLUE = "#203E46"
TEAL = "#086B62"
TEAL_LIGHT = "#B6E6D3"
RUST = "#A44036"
ORANGE = "#E08448"
MUTED = "#526669"
RULE = "#C8C9B8"
CREAM = "#FFFDF7"

@lru_cache(maxsize=48)
def font(size, face="sans"):
    files = {
        "sans":("/System/Library/Fonts/Supplemental/Arial.ttf","/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"),
        "bold":("/System/Library/Fonts/Supplemental/Arial Bold.ttf","/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
        "serif":("/System/Library/Fonts/Supplemental/Georgia.ttf","/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf"),
        "mono":("/System/Library/Fonts/Menlo.ttc","/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf")}
    return ImageFont.truetype(next(n for n in files[face] if Path(n).is_file()),size)

def txt(d,xy,words,size=26,face="sans",ink=BLACK,anchor="la"):
    d.text(xy,words,font=font(size,face),fill=ink,anchor=anchor)

def brand(d,source,dark=False):
    bg,fg=(BLACK,PAPER) if dark else (PAPER,BLACK)
    d.rounded_rectangle((60,33,85,58),radius=5,fill=fg)
    d.line((66,40,78,40,78,51,68,51),fill=bg,width=2)
    txt(d,(98,45),"BLACKBOX",22,"bold",fg,"lm")
    txt(d,(1220,45),source,19,"sans",TEAL_LIGHT if dark else MUTED,"rm")
    d.line((60,78,1220,78),fill="#43575A" if dark else RULE,width=1)

def new(source,dark=False):
    im=Image.new("RGB",(W,H),BLACK if dark else PAPER)
    d=ImageDraw.Draw(im);brand(d,source,dark)
    return im,d

@lru_cache(maxsize=12)
def frame(scene,seq):
    folder=MEDIA/scene
    meta=json.loads((folder/"capture.json").read_bytes())
    assert meta["sourceSha256"]==sha256((MEDIA/"BLACKBOX.html").read_bytes()).hexdigest()
    item=meta["frames"][seq]
    p=folder/item["file"]
    assert sha256(p.read_bytes()).hexdigest()==item["sha256"]
    with Image.open(p) as im:
        return im.convert("RGB")

def real_crop(im,scene,seq,box,xy,width):
    cut=frame(scene,seq).crop(box)
    height=round(cut.height*width/cut.width)
    im.paste(cut.resize((width,height),Image.Resampling.LANCZOS),xy)
    return width/(box[2]-box[0])

def evidence():
    html=(MEDIA/"BLACKBOX.html").read_bytes()
    block=re.search(rb'<script id="data" type="application/json">(.*?)</script>',html,re.S)
    cases={c["id"]:c for c in json.loads(block[1])["casebook"]["cases"]}
    grades={}
    for name in ("r1","p3m1"):
        caseset=cases[name]["original"]["shipping"]
        grades[name]=f"{sum(x['ok'] for x in caseset.values())}/{len(caseset)}"
    events=[json.loads(x) for x in (MEDIA/"terminal-recovery.cast").read_text().splitlines()]
    assert events[0]["exit_code"]==0 and cases["p3m1"]["context"]["before_boundary"]==1
    transcript="".join(row[2] for row in events[1:]).replace("\r","")
    merge=re.search(r"^  merge\s+([0-9a-f]+)\s+labels (\d+/\d+)\s+shipping (\d+/\d+)\s+bookings (\d+/\d+)",transcript,re.M)
    assert merge is not None and grades["r1"]=="0/5" and grades["p3m1"]=="0/5"
    assert merge.group(2,3)==("2/2","5/5")
    return grades,merge.groups(),transcript

GRADES,MERGE,TERMINAL=evidence()

def mug_and_box(im):
    # Original geometric illustration, drawn at double resolution for a smooth outline.
    s=2; art=Image.new("RGBA",(630*s,455*s));a=ImageDraw.Draw(art)
    def points(coords):return [(round(x*s),round(y*s)) for x,y in coords]
    def poly(coords,fill):a.polygon(points(coords),fill=fill)
    def line(coords,fill,width=2):a.line(points(coords),fill=fill,width=width*s,joint="curve")
    def oval(box,fill,outline=None,width=1):
        a.ellipse(tuple(round(v*s) for v in box), fill=fill, outline=outline, width=width*s)
    oval((46,345,568,412),"#D9DCB9")
    # A folded postal carton with tape, a label and handling arrows.
    poly([(109,124),(317,52),(526,135),(321,217)],"#E9B47A")
    poly([(109,124),(321,208),(321,380),(111,294)],"#C77F47")
    poly([(321,208),(526,135),(524,307),(321,380)],"#D99556")
    poly([(205,91),(244,77),(454,158),(412,174)],"#F3D7A4")
    poly([(412,174),(454,158),(454,221),(413,237)],"#EAC48B")
    line([(109,124),(321,208),(526,135)],"#8D5938",2)
    line([(321,208),(321,379)],"#8D5938",2)
    poly([(353,257),(429,230),(429,279),(353,308)],"#FFF2D8")
    for i in range(10):
        x=359+i*5; y=267-i*1.8; line([(x,y),(x,y+23)],"#433C30",2 if i%3==0 else 1)
    for x,y in ((468,278),(486,272)):
        line([(x,y+16),(x,y-5)],"#6D462F",3)
        poly([(x-5,y+1),(x,y-9),(x+5,y-3)],"#6D462F")
    # The chipped ceramic rim, its broken piece and a visible fracture.
    oval((193,246,284,336),TEAL)
    oval((206,263,269,316),"#C8874D")
    poly([(56,228),(212,228),(202,351),(185,366),(103,375),(70,345)],"#5EA79A")
    oval((69,313,202,374),"#5EA79A")
    poly([(59,239),(82,248),(93,353),(77,341)],"#95C5AC")
    oval((53,209,214,253),"#C5DEC3")
    oval((63,217,205,243),"#336C69")
    poly([(131,217),(145,214),(155,222),(149,237),(138,232)],"#D9A16A")
    line([(150,239),(140,264),(149,278),(137,304),(141,317)],"#244D4D",3)
    poly([(223,373),(247,366),(253,382),(235,396)],"#80B7A1")
    line([(223,373),(239,377),(253,382)],"#C5DEC3",2)
    image=art.resize((630,455),Image.Resampling.LANCZOS)
    im.paste(image,(607,119),image)

def hero():
    im,d=new("Illustrated shipping example")
    txt(d,(62,133),"The mug arrived",64,"serif")
    txt(d,(62,213),"broken.",78,"serif")
    d.line((66,329,146,329),fill=ORANGE,width=6)
    txt(d,(64,369),"The shop owes you",33)
    txt(d,(64,410),"a replacement.",33)
    mug_and_box(im)
    return im

def score(d,x,y,name,grade,small,*,good=False,dark=False,width=540):
    color=TEAL_LIGHT if good and dark else TEAL if good else RUST
    txt(d,(x,y),name,22,"bold",PAPER if dark else MUTED)
    txt(d,(x,y+54),grade,78,"bold",color)
    txt(d,(x+178,y+91),small,24,"sans",PAPER if dark else BLACK)

def cases(stage):
    im,d=new("Reviewing two AI fixes  /  recorded case files")
    txt(d,(60,96),"Do both fixes need new code?",55,"serif")
    # Direct, readable crop from the offline browser. Both source case IDs are present here.
    real_crop(im,"browser-opening",0,(130,340,1145,505),(60,203),1160)
    d.line((638,421,638,556),fill=RULE,width=1)
    score(d,81,419,"First attempt  ·  R1",GRADES["r1"],"shipping checks")
    score(d,678,419,"Second attempt  ·  P3M1",GRADES["p3m1"],"shipping checks")
    if stage:
        d.rectangle((58,567,1222,604),fill="#E3EBDA")
        txt(d,(640,585),"BLACKBOX compares the saved answer with the software that ran.",23,"bold",TEAL,"mm")
    return im

def line_card(im,scene,seq,box,mark,summary):
    d=ImageDraw.Draw(im); x,y=61,234
    d.rounded_rectangle((x,y,1219,459),14,fill="#E6E7DC")
    txt(d,(84,250),summary,19,"bold",MUTED)
    scale=real_crop(im,scene,seq,box,(83,309),1113)
    x1,y1,x2,y2=mark
    left=83+int((x1-box[0])*scale);right=83+int((x2-box[0])*scale)
    baseline=309+int((y2-box[1])*scale)+2
    d.line((left,baseline,right,baseline),fill=ORANGE,width=5)

def first(stage):
    im,d=new("First attempt  /  R1")
    txt(d,(60,101),"It changed the label printer.",56,"serif")
    txt(d,(63,175),"The replacement still could not be booked.",28)
    line_card(im,"browser-r1",3,(145,345,715,416),(184,382,282,398),"Recorded change  /  enlarged")
    txt(d,(61,498),"versandlabel",30,"mono",TEAL)
    txt(d,(323,502),"means “shipping label.”",31)
    if stage:txt(d,(1219,555),"Decision    Repair the code.",25,"bold",RUST,"ra")
    return im

def second(stage):
    im,d=new("Second attempt  /  P3M1")
    txt(d,(60,101),"The shipping change was there.",55,"serif")
    txt(d,(63,175),"Written in the saved answer. Never applied to the original software.",26)
    if stage==0:
        line_card(im,"browser-p3m1",4,(146,383,718,419),(357,386,419,404),"Saved answer  /  enlarged")
        txt(d,(61,497),"Sendung",30,"mono",TEAL)
        txt(d,(242,500),"means “shipment.”",31)
    else:
        line_card(im,"browser-p3m1",4,(145,444,690,496),(148,446,232,461),"The format the tool rejected  /  enlarged")
        txt(d,(61,494),"The tool stopped here.",31,"bold")
        txt(d,(61,545),"Original shipping result    "+GRADES["p3m1"],24,"sans",RUST)
    return im

def rerun(stage):
    im,d=new("Recorded test run  /  idle time shortened",True)
    txt(d,(60,102),"All seven checks passed." if stage>=2 else "We tried the exact saved change.",53,"serif",PAPER)
    d.rounded_rectangle((61,210,1219,391),13,fill="#0D2026")
    txt(d,(81,232),"LOCAL TEST RECORDING",17,"mono",TEAL_LIGHT)
    cmd=TERMINAL.splitlines()[0]
    txt(d,(80,270),cmd,20,"mono",PAPER)
    if stage:
        original=next(x for x in TERMINAL.splitlines() if x.startswith("P3M1"))
        merge=next(x for x in TERMINAL.splitlines() if x.lstrip().startswith("merge"))
        txt(d,(80,313),original,20,"mono","#F1BAA6")
        txt(d,(80,348),merge,20,"mono",TEAL_LIGHT)
    if stage<2:
        txt(d,(80,459),"Earlier shipping result",25,"sans",PAPER)
        txt(d,(79,492),GRADES["p3m1"],57,"bold","#F1BAA6")
    if stage>=2:
        score(d,80,422,"On the saved change",MERGE[1],"label checks",good=True,dark=True)
        d.line((633,429,633,555),fill="#465B58")
        score(d,683,422,"On the saved change",MERGE[2],"shipping checks",good=True,dark=True)
    return im

def rule():
    im,d=new("Recorded memory receipt  /  P3M1")
    txt(d,(60,97),"What did the AI receive?",55,"serif")
    txt(d,(63,176),"Meko recorded the delivery of the rule.",28)
    d.rounded_rectangle((60,242,1218,373),12,fill="#E6E7DC")
    txt(d,(83,254),"Original receipt  /  enlarged",19,"bold",MUTED)
    real_crop(im,"browser-context",3,(154,188,465,226),(83,292),600)
    txt(d,(63,418),"Rule",22,"bold",TEAL)
    txt(d,(63,456),"A retry should book",35,"serif")
    txt(d,(63,502),"one shipment.",35,"serif")
    d.line((637,422,637,557),fill=RULE)
    txt(d,(674,418),"Evidence",22,"bold",TEAL)
    txt(d,(674,456),"The receipt records delivery.",32,"serif")
    txt(d,(674,506),"Tests show what the code did.",29)
    return im

def ending():
    im,d=new("The review decision",True)
    txt(d,(62,107),"Would you redo both?",57,"serif",PAPER)
    d.line((62,213,1218,213),fill="#41585A")
    txt(d,(65,244),"First attempt",25,"sans","#CBD3C8")
    txt(d,(63,284),"Repair the code.",62,"serif",PAPER)
    d.line((62,390,1218,390),fill="#41585A")
    txt(d,(65,425),"Second attempt",25,"sans","#CBD3C8")
    txt(d,(63,466),"Recover and test the saved answer.",50,"serif",TEAL_LIGHT)
    return im

def reviewer_case(stage):
    project = HERE.parents[2]
    summary = json.loads((project / "neue_akten/decisions.json").read_bytes())
    case = next(c for c in summary["cases"] if c["case"] == "a51")
    probe, decision = case["decisions"][1:]
    observed = probe["observed_return"]["original"]
    assert probe["choice"] == "basic" and observed["ok"] is False
    assert observed["journal"][0][0] == "Replacement" and decision["choice"] == "accept"
    assert probe["trace_sequence"] < decision["trace_sequence"]
    assert summary["model_decisions"] == 12 and summary["cases_recorded"] == 4
    im, d = new("Recorded reviewer decision  /  A51")
    txt(d, (62,110), "Would you trust this approval?", 52, "serif")
    txt(d, (64,190), "A second AI reviewed the first agent’s change.", 29)
    d.line((64,272,1212,272), fill=RULE, width=2)
    txt(d, (64,306), "What the reviewer tested", 25, "bold", MUTED)
    txt(d, (64,365), "One replacement shipment", 39, "serif")
    if stage >= 1:
        label = "Passed" if observed["ok"] else "Failed"
        txt(d,(66,451),label,52,"bold",RUST)
        txt(d,(69,523),'Booking type: “'+observed["journal"][0][0]+'”',23)
        d.line((640,297,640,552), fill=RULE, width=1)
        txt(d,(679,306),"What the reviewer decided",25,"bold",MUTED)
        txt(d,(679,365),decision["choice"].capitalize(),52,"serif")
    if stage >= 2:
        txt(d,(679,459),"Open case A51",37,"bold",TEAL)
        txt(d,(679,518),"12 decisions across 4 handoffs",25)
    return im

def secs(s):
    h,m,s=s.replace(",",".").split(":")
    return int(h)*3600+int(m)*60+float(s)

def read_subtitles():
    items=[]
    for block in (FILM/"BLACKBOX.srt").read_text().strip().split("\n\n"):
        lines=block.splitlines();a,b=lines[1].split(" --> ")
        items.append((secs(a),secs(b)," ".join(lines[2:])))
    return items

def write_caption(im,phrase):
    d=ImageDraw.Draw(im)
    d.rectangle((0,615,W,H),fill="#102328")
    if not phrase:return im
    width=1120;f=font(29);lines=[""]
    for part in phrase.split():
        word=(lines[-1]+" "+part).strip()
        if d.textlength(word,font=f)>width and lines[-1]:lines.append(part)
        else:lines[-1]=word
    assert len(lines)<=2
    for i,line in enumerate(lines):txt(d,(640,669+(i-(len(lines)-1)/2)*37),line,29,"sans",CREAM,"mm")
    return im

def visual_edits(shots):
    # All artwork and plain-language glosses are editorial. Only the crops and PTY
    # text are recordings. The numeric overlays are derived from those recordings.
    scenes=[[(0,hero())],[(0,cases(0)),(.60,cases(1))],[(0,first(0)),(.66,first(1))],
            [(0,second(0)),(.58,second(1))],[(0,rerun(0)),(.22,rerun(1)),(.52,rerun(2))],
            [(0,rule())],[(0,ending())],
            [(0,reviewer_case(0)),(.37,reviewer_case(1)),(.73,reviewer_case(2))]]
    if len(scenes) != len(shots):
        raise ValueError("Every chapter needs a visual scene")
    changes=[]
    for shot,frames in zip(shots,scenes):
        for index,(fraction,im) in enumerate(frames):
            when=shot["start"]+fraction*(shot["end"]-shot["start"])
            if shot["id"]=="run" and index==2:
                when=shot["speech"][1]["start"]
            changes.append((when,im))
    return changes

def main():
    shots=json.loads((HERE/"timeline.json").read_bytes())
    visual=visual_edits(shots);subs=read_subtitles()
    end=round(shots[-1]["end"]*FPS)
    times=sorted({0,end}|{round(t*FPS) for t,_ in visual}|{round(t*FPS) for a,b,_ in subs for t in (a,b)})
    with tempfile.TemporaryDirectory() as workspace:
        work=Path(workspace);listing=["ffconcat version 1.0"]
        for n,(a,b) in enumerate(zip(times,times[1:])):
            at=(a+.51)/FPS
            image=next(im for t,im in reversed(visual) if t<=at).copy()
            caption=next((s for x,y,s in subs if x<=at<y),"")
            name=f"{n:04}.png";write_caption(image,caption).save(work/name)
            listing.extend([f"file '{name}'","option framerate 24",f"duration {(b-a)/FPS:.8f}"])
        listing+=["file '"+name+"'","option framerate 24"]
        (work/"frames").write_text("\n".join(listing)+"\n")
        chapters=";FFMETADATA1\n"+"".join(f"[CHAPTER]\nTIMEBASE=1/1000\nSTART={round(s['start']*1000)}\nEND={round(s['end']*1000)}\ntitle={s['chapter']}\n" for s in shots)
        (work/"chapters").write_text(chapters)
        args=["ffmpeg","-hide_banner","-loglevel","error","-nostdin","-y","-f","concat","-safe","0","-i",work/"frames","-i",FILM/"audio/narration.wav","-i",FILM/"BLACKBOX.srt","-f","ffmetadata","-i",work/"chapters","-map","0:v","-map","1:a","-map","2:s","-map_metadata","3","-map_chapters","3","-t",f"{shots[-1]['end']:.6f}","-vf","fps=24,format=yuv420p","-c:v","libx264","-preset","veryfast","-crf","17","-threads","3","-c:a","aac","-b:a","112k","-ar","48000","-af","loudnorm=I=-17:TP=-1.5:LRA=7","-c:s","mov_text","-disposition:s:0","0","-metadata:s:s:0","language=eng","-metadata:s:a:0","language=eng","-metadata","title=BLACKBOX | Would you redo both?","-movflags","+faststart",FILM/"BLACKBOX.mp4"]
        subprocess.run(list(map(str,args)),check=True)

if __name__=="__main__":main()
