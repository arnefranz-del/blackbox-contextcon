"""Decode the film and verify duration, chapters, caption timing, speech gaps and optional local ASR."""
import argparse
import difflib
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile

HERE=Path(__file__).resolve().parent
FILM=HERE.parent
MOVIE_NAME="BLACKBOX.mp4"


def cmd(args):
    p=subprocess.run(list(map(str,args)),capture_output=True,text=True,check=True)
    return p.stdout,p.stderr

def textnorm(text):
    return re.findall(r"[a-z0-9]+",text.lower())

def seconds(text):
    h,m,s=re.split(":",text.strip().replace(",","."))
    return int(h)*3600+int(m)*60+float(s)

def main(asr, movie, destination):
    movie=movie or FILM/MOVIE_NAME
    shots=json.loads((HERE/"timeline.json").read_text()); checks={}
    media=json.loads(cmd(["ffprobe","-v","error","-show_format","-show_streams","-show_chapters","-of","json",movie])[0])
    checks["streams"]=[{"type":s["codec_type"],"codec":s["codec_name"],"duration":s.get("duration"),
                       **{k:s[k] for k in ("width","height","sample_rate","channels") if k in s}} for s in media["streams"]]
    checks["duration_seconds"]=float(media["format"]["duration"])
    capture=json.loads((FILM/"aufnahmen/browser-opening/capture.json").read_text())
    checks["movie_sha256"]=sha256(movie.read_bytes()).hexdigest()
    checks["source_html_sha256"]=capture["sourceSha256"]
    assert sha256((FILM/"aufnahmen/BLACKBOX.html").read_bytes()).hexdigest()==capture["sourceSha256"]
    checks["first_browser_evidence_seconds"]=round(next(s["start"] for s in shots if s["source"]=="browser-opening"),3)
    assert checks["first_browser_evidence_seconds"]<15
    checks["standalone_test_result_seconds"]=round(next(s["speech"][1]["start"] for s in shots if s["id"]=="run"),3)
    checks["subtitle_safe_area_y_px"]=[615,720]
    def luminance(color):
        v=[int(color[p:p+2],16)/255 for p in (0,2,4)]
        v=[x/12.92 if x<.04045 else ((x+.055)/1.055)**2.4 for x in v]
        return sum(a*b for a,b in zip(v,(.2126,.7152,.0722)))
    checks["subtitle_contrast_ratio"]=round((luminance("FFFDF7")+.05)/(luminance("102328")+.05),1)
    checks["chapter_timing_seconds"]={s["id"]:[round(s["start"],3),round(s["end"],3)] for s in shots}
    assert abs(checks["duration_seconds"]-shots[-1]["end"])<.15
    assert {s["codec_type"] for s in media["streams"]}>={"video","audio","subtitle"}
    checks["chapters"]=[c["tags"]["title"] for c in media["chapters"]]
    assert checks["chapters"]==[s["chapter"] for s in shots]
    cmd(["ffmpeg","-nostdin","-v","error","-i",movie,"-map","0:v:0","-map","0:a:0","-f","null","-"])
    checks["full_audio_video_decode"]="successful"
    subtitle_counts={}
    for ext in ("srt","vtt"):
        subs=(FILM/f"BLACKBOX.{ext}").read_text()
        spans=[(seconds(a),seconds(b)) for a,b in re.findall(r"([\d:,.]+) --> ([\d:,.]+)",subs)]
        assert spans and all(b>a and a>=0 and b<=checks["duration_seconds"] for a,b in spans)
        assert all(a[1]<=b[0]+.001 for a,b in zip(spans,spans[1:]))
        subtitle_counts[ext]=len(spans)
    assert len(set(subtitle_counts.values()))==1
    checks["subtitle_cues"]=subtitle_counts
    original_sub=(FILM/"BLACKBOX.srt").read_text().strip()
    embedded=cmd(["ffmpeg","-v","error","-nostdin","-i",movie,"-map","0:s:0","-c:s","srt","-f","srt","pipe:1"])[0].strip()
    assert original_sub==embedded
    checks["embedded_subtitle_words_and_timestamps_equal_srt"]=True
    captions=" ".join(" ".join(bl.splitlines()[2:]) for bl in original_sub.split("\n\n"))
    script=json.loads((HERE/"drehbuch.json").read_text())
    intended=" ".join(t for shot in script for t in shot["lines"])
    assert textnorm(captions)==textnorm(intended)
    checks["words_in_spoken_script"]=len(intended.split())
    checks["caption_words_equal_script"]=True
    checks["word_rate_over_full_edit_wpm"]=round(len(intended.split())*60/checks["duration_seconds"],1)
    _,loud=cmd(["ffmpeg","-hide_banner","-nostdin","-i",movie,"-vn","-af","loudnorm=I=-17:TP=-1.5:LRA=7:print_format=json","-f","null","-"])
    ln,_=json.JSONDecoder().raw_decode(loud[loud.rfind("{"):])
    checks["final_audio_measured"]={k:ln[k] for k in ("input_i","input_tp","input_lra","input_thresh")}
    _,quiet=cmd(["ffmpeg","-hide_banner","-nostdin","-i",movie,"-vn","-af","silencedetect=noise=-45dB:d=1","-f","null","-"])
    checks["silences_longer_than_one_second"]=[line.split("] ")[-1] for line in quiet.splitlines() if "silence_start" in line or "silence_end" in line]
    if asr:
        exe=os.environ["BLACKBOX_ASR_ENGINE"]; model=Path(os.environ["BLACKBOX_ASR_MODEL"])
        script=json.loads((HERE/"drehbuch.json").read_text())
        with tempfile.TemporaryDirectory() as temp:
            args=[exe,"--provider=cpu","--num-threads=2",f"--whisper-encoder={model/'tiny.en-encoder.int8.onnx'}",
                  f"--whisper-decoder={model/'tiny.en-decoder.int8.onnx'}",f"--tokens={model/'tiny.en-tokens.txt'}"]
            for i,s in enumerate(shots):
                dest=Path(temp)/f"{i}.wav"
                cmd(["ffmpeg","-v","error","-nostdin","-ss",s["start"],"-i",movie,"-t",s["end"]-s["start"],"-map","0:a:0","-ac","1","-ar","16000",dest])
                args.append(dest)
            out,err=cmd(args)
        seen=[json.loads(line)["text"].strip() for line in (out+"\n"+err).splitlines() if line.startswith('{"lang"')]
        if len(seen)!=len(shots):
            raise ValueError(f"Expected one audio transcript per chapter. Received {len(seen)}")
        checks["independent_asr"]=[{"chapter":s["id"],"transcript":actual,"word_sequence_similarity":round(
             difflib.SequenceMatcher(None,textnorm(" ".join(s["lines"])),textnorm(actual)).ratio(),3)} for s,actual in zip(script,seen)]
    if destination:
        destination.write_text(json.dumps(checks,indent=2,ensure_ascii=False)+"\n")
    print(json.dumps(checks,indent=2,ensure_ascii=False))
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--asr",action="store_true")
    p.add_argument("--movie",type=Path,help="Override the default root delivery file or local render")
    p.add_argument("--output",type=Path,help="Optionally save the measured report (default: print only)")
    args=p.parse_args(); main(args.asr,args.movie,args.output)
