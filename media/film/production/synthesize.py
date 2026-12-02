"""Generate an English sentence locally with the stock Kokoro voice on CPU."""
import argparse
import os
from pathlib import Path
import subprocess


def synthesize(engine, model, text, output, *, sid=3, speed=0.96):
    output.parent.mkdir(parents=True, exist_ok=True)
    command = [
        str(engine), "--provider=cpu", "--num-threads=2", f"--sid={sid}", f"--speed={speed}",
        f"--kokoro-model={model/'model.int8.onnx'}", f"--kokoro-voices={model/'voices.bin'}",
        f"--kokoro-tokens={model/'tokens.txt'}",
        f"--kokoro-lexicon={Path(__file__).with_name('pronunciation-en.txt')},{model/'lexicon-us-en.txt'}",
        "--kokoro-lang=en-us", f"--output-filename={output}", text,
    ]
    proc = subprocess.run(command, capture_output=True, timeout=240, text=True)
    if proc.returncode or not output.is_file():
        raise RuntimeError(proc.stderr[-2200:])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("text")
    parser.add_argument("output", type=Path)
    parser.add_argument("--engine", type=Path, default=os.environ.get("BLACKBOX_TTS_ENGINE"), required="BLACKBOX_TTS_ENGINE" not in os.environ)
    parser.add_argument("--model", type=Path, default=os.environ.get("BLACKBOX_TTS_MODEL"), required="BLACKBOX_TTS_MODEL" not in os.environ)
    parser.add_argument("--sid", type=int, default=3)
    parser.add_argument("--speed", type=float, default=.96)
    args = parser.parse_args()
    synthesize(args.engine, args.model, args.text, args.output, sid=args.sid, speed=args.speed)
