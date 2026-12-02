"""Render each script line with local Kokoro (or reuse its WAV), assemble the voice edit and captions."""
import argparse
from array import array
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import textwrap
import wave

from synthesize import synthesize

HERE = Path(__file__).resolve().parent
FILM = HERE.parent
RATE = 24000


def timecode(t, separator):
    ms = round(t * 1000)
    return f"{ms//3600000:02}:{(ms//60000)%60:02}:{(ms//1000)%60:02}{separator}{ms%1000:03}"


def segment_phrase(text):
    chunks = re.split(r"(?<=[.!?])\s+|(?<=,)\s+(?=\w{2})", text)
    expanded = []
    for chunk in chunks:
        if len(chunk) <= 78:
            expanded.append(chunk)
        else:
            length, cut = 0, 0
            for word in chunk.split():
                if length > len(chunk) * .46:
                    break
                length += len(word) + 1
                cut += 1
            words = chunk.split()
            expanded.extend([" ".join(words[:cut]), " ".join(words[cut:])])
    return [part for part in expanded if part]


def main(reuse, speed, jobs):
    shots = json.loads((HERE/"drehbuch.json").read_text())
    edit, cues = [], []
    stemdir = FILM/"audio"/"stems"
    stemdir.mkdir(parents=True,exist_ok=True)
    salt = (HERE/"pronunciation-en.txt").read_bytes() + str(speed).encode() + b"af_heart"
    if not reuse:
        model = Path(os.environ["BLACKBOX_TTS_MODEL"])
        lexicons = (model/"lexicon-us-en.txt", HERE/"pronunciation-en.txt")
        vocabulary = {line.split()[0].lower() for path in lexicons for line in path.read_text().splitlines() if line.split()}
        spoken = {token for shot in shots for line in shot["lines"] for token in re.findall(r"[a-z]+(?:'[a-z]+)?",line.lower())}
        missing = sorted(spoken-vocabulary)
        if missing:
            raise ValueError("Cannot voice words missing from both pronunciation dictionaries: "+", ".join(missing))
        def produce(item):
            shot,index,text=item
            stem=stemdir/f"{shot['id']}-{index+1}.wav"
            signature=sha256(salt+text.encode()).hexdigest()
            stamp=stem.with_suffix(".input.sha256")
            if not stem.is_file() or not stamp.is_file() or stamp.read_text().strip()!=signature:
                synthesize(Path(os.environ["BLACKBOX_TTS_ENGINE"]),model,text,stem,speed=speed)
                stamp.write_text(signature+"\n")
        with ThreadPoolExecutor(max_workers=jobs) as pool:
            list(pool.map(produce,((shot,i,text) for shot in shots for i,text in enumerate(shot["lines"]))))
    track = array("h", [0]) * int(RATE*.27)
    manuscript = []
    for number, shot in enumerate(shots):
        shot_start = len(track)/RATE if number else 0.
        manuscript.extend([shot["chapter"], ""])
        speech = []
        for index, text in enumerate(shot["lines"]):
            stem = stemdir/f"{shot['id']}-{index+1}.wav"
            signature = sha256(salt+text.encode()).hexdigest()
            stamp = stem.with_suffix(".input.sha256")
            if not stamp.exists() or stamp.read_text().strip() != signature:
                raise ValueError(f"Audio source differs from the current script for {stem.name}")
            with wave.open(str(stem)) as f:
                assert (f.getnchannels(), f.getsampwidth(),f.getframerate()) == (1,2,RATE)
                samples = array("h")
                samples.frombytes(f.readframes(f.getnframes()))
            active = [i for i,x in enumerate(samples) if abs(x)>100]
            if not active: raise ValueError(f"Silent stem: {stem}")
            a, b = max(0,active[0]-int(.07*RATE)), min(len(samples),active[-1]+int(.1*RATE))
            sentence_start = len(track)/RATE
            track += samples[a:b]
            sentence_end = len(track)/RATE
            speech.append({"start":sentence_start,"end":sentence_end})
            parts=shot.get("caption_phrases",{}).get(str(index+1)) or segment_phrase(text)
            assert " ".join(parts)==text
            weights = [len(re.sub(r"[^a-zA-Z0-9]","",x)) for x in parts]
            cursor = sentence_start
            for part, weight in zip(parts, weights):
                finish = cursor + (sentence_end-sentence_start)*weight/sum(weights)
                cues.append([cursor,finish,"\n".join(textwrap.wrap(part,width=41,break_long_words=False))])
                cursor = finish
            pause = .30 if index<len(shot["lines"])-1 else .54
            if shot["id"]=="r1" or shot["id"]=="receipt":
                pause += .75
            elif shot["id"]=="run" and index==0:
                pause += .95
            track.extend([0]*int(RATE*pause))
            manuscript.append(text)
        if number==len(shots)-1:
            track.extend([0]*int(.45*RATE))
        manuscript.append("")
        edit.append({"id":shot["id"],"chapter":shot["chapter"],"source":shot["source"],
                     "start":shot_start,"end":len(track)/RATE,"speech":speech})
    voice = FILM/"audio"/"narration.wav"
    with wave.open(str(voice),"wb") as out:
        out.setparams((1,2,RATE,0,"NONE","not compressed"))
        out.writeframes(track.tobytes())
    for ext, separator in (("vtt","."),("srt",",")):
        items=["WEBVTT\n\n"] if ext=="vtt" else []
        for n,(a,b,words) in enumerate(cues,1):
            items.extend([f"{n}\n{timecode(a,separator)} --> {timecode(b,separator)}\n{words}\n\n"])
        (FILM/f"BLACKBOX.{ext}").write_text("".join(items))
    (FILM/"SPRECHERTEXT.txt").write_text("\n".join(manuscript))
    (HERE/"timeline.json").write_text(json.dumps(edit,indent=2)+"\n")
    print(f"{len(edit)} chapters, {len(cues)} cues, {len(track)/RATE:.3f} s")


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--reuse",action="store_true",help="Build using the supplied stems without running a model")
    p.add_argument("--speed",type=float,default=.82)
    p.add_argument("--jobs",type=int,choices=(1,2,3),default=1)
    args=p.parse_args()
    main(args.reuse,args.speed,args.jobs)
