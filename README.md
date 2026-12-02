# BLACKBOX

**When an AI coding task fails, which part needs another try?** BLACKBOX lets a maintainer compare the answer an agent wrote, the code that actually ran and the result of an independent test. It keeps the original failure visible when a later attempt succeeds.

## Try the case files

[Open the live demo](https://arnefranz-del.github.io/blackbox-contextcon/) · [Watch the 91-second film](https://arnefranz-del.github.io/blackbox-contextcon/media/film/BLACKBOX.mp4) · [See the six slides](https://arnefranz-del.github.io/blackbox-contextcon/media/BLACKBOX.pdf)

After downloading the project, open [index.html](index.html) in a browser for the same case files offline.

1. **Choose what to repair.** Two proposed fixes for replacement shipments both failed five shipping tests. In [R1](index.html#case-r1/diff), the AI changed the label printer. In [P3M1](index.html#case-p3m1/answer), the patch reader skipped a valid change in the saved reply. Applying that exact change in a separate checkout passed two label checks and five shipping checks. Nobody asked the model to try again.
2. **Inspect an AI reviewer’s decision.** In [A51](index.html#case-a51/decisions), the reviewer selected a test and saw it fail. A booking appeared, so it recommended acceptance. The booking had the wrong type. Inspect the observation and the recorded explanation together to see why repair was warranted.
3. **Follow the wider experiment.** The [four recorded handoffs](neue_akten/README.md) contain twelve model decisions. For each ticket, a developer proposed a change, then a separate reviewer chose a diagnostic and decided what to do. Meko transferred the case record between the two sessions. [Original decisions and reasons](neue_akten/decisions.json)

## Replay the evidence

Use Python 3.9 or later and Git from the extracted repository root. The recorded-case replay runs offline using the Python standard library, temporary checkouts and simulated devices. It needs no account or model download.

```sh
python3 -B blackbox.py
```

| What to verify | Command | Expected result with the supplied records |
| --- | --- | --- |
| The original implementation error | `python3 -B blackbox.py check r1` | Exit **1**. The original code still fails. |
| The saved answer and the separate merge | `python3 -B pruefstand/recover_proposal.py --run p3m1` | Exit **0**. Both pass 2/2 label and 5/5 shipping checks. The simulator records 192 intended bookings from 768 deliveries at each checked state. |
| The unaltered closing index for the newer series | `python3 -B pruefstand/aktenserie_index.py` | Four cases and twelve recorded decisions. |
| Portable bytes against the Meko receipt | `python3 -B pruefstand/akten_wiederaufnehmen.py` | Offline confirmation of the archived receipt. |
| Regression checks | `python3 -B -m unittest discover -s pruefstand -p 'test_*.py'` | All tests pass. |
| The distributed files | `python3 -B pruefstand/paket_pruefen.py` | Exact file inventory and SHA-256 digests match in a fresh extraction. Add `--checkout` from a clean Git clone. |

To serve the demo locally, run `python3 -m http.server 8000 --bind 127.0.0.1` in this directory and open `http://127.0.0.1:8000/`. The static demo also works when a hosting service serves this directory at a project subpath.

## What the evidence supports

Meko’s receipts identify the rule or artifact delivered to the next session. A reviewer can compare that material with the recorded choice and with executed tests. In the historical comparison a simple reader also recovered the same code without Meko. In the later series all four AI reviewers recommended acceptance. A54 was the one case where the code passed and the reviewer had the full evidence. This is a warehouse simulation. The time a maintainer saves in everyday work has not been measured.

[Audit report and evidence map](AUDIT.md) · [Experiment design](METHOD.md) · [Optional live setup](REPRODUCE.md) · [Export and privacy](PRIVACY.md) · [English captions](media/film/BLACKBOX.vtt)
