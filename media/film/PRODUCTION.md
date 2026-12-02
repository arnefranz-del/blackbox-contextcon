# Film sources and reproduction

The opening illustration shows a fictional shop incident. The browser crops and time-compressed terminal capture come from recorded BLACKBOX runs. The final chapter reads the actual A51 diagnostic result and the reviewer's disposition from the portable decision log. The closing counter uses all four prospective cases. Original files and the method are in the repository. The film preserves its original screen captures as dated evidence. The interactive viewer shipped alongside it can have newer navigation.

The English narration uses the stock Kokoro af_heart voice on a local CPU. English captions are burned in for silent viewing. A selectable timed-text track and SRT/VTT copies are also supplied. The media check decodes the complete video and audio, checks caption timing and text, and measures sound levels. A separate local speech recognizer transcribed each chapter. Human first-view comprehension and perceived voice quality remain unmeasured.

To edit the film, use `production/drehbuch.json`. The included WAV stems reproduce the soundtrack with the Python standard library. Rendering requires Pillow and FFmpeg. FFprobe is used for verification. From this film directory:

```sh
python3 -B production/prepare_voice.py --reuse
python3 -B production/render.py
python3 -B production/check_media.py
```

The renderer expects the repository's `neue_akten/decisions.json` two levels above the film directory. Optional synthesis and speech-recognition model sources are listed in `production/tts-sources.json` and `production/asr-source.json`. The supplied film plays independently of these tools.
