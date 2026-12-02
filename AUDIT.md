# Audit report — what justified each review decision?

## A reviewer approved a failed test

In A51 a developer proposed a new way to book a replacement shipment. Meko handed the change to a separate reviewer. The reviewer chose the basic booking test because it thought the new code followed the existing pattern. The returned observation was `ok: false`. The simulator had recorded `Replacement` where its contract required `Sendung` (shipment). The reviewer cited the existence of a booking when it chose `accept`. Three of the four independent checks failed. The justified action was to repair the implementation. The observation and the reviewer's stated reason are recorded independently, in order, as events 10–12. [Trace](neue_akten/a51/trace.json) · [Original tests](neue_akten/a51/outcome.json) · [Open A51](index.html#case-a51)

## Four new handoffs

| Ticket | What the reviewer saw | Executed result on the original | Action supported by the evidence |
| --- | --- | --- | --- |
| [A51](index.html#case-a51) | Basic booking test failed. Reviewer accepted. | 1/4 passed. Wrong booking type. | Repair the implementation. |
| [A52](index.html#case-a52) | Existing label check passed. Reviewer accepted. | 1/4 passed. Separate recovery passed 4/4. | Restore the proposed code and test it. The recorder deliberately supplied the incompatible wrapper. |
| [A53](index.html#case-a53) | The requested observation was unavailable. Reviewer accepted. | 4/4 passed in the operator’s checkout. | Obtain the missing evidence before approving from the reviewer’s position. The restricted copy was a planned condition. |
| [A54](index.html#case-a54) | Basic label check passed. Reviewer accepted with the full handoff available. | 4/4 passed on a later holdout. | Accept within the tested contract. |

Four changes, four diagnostic choices and four final recommendations make **twelve decisions in four workflows**. Sixteen exchanges were recorded. Fetching a rule or delivering an artifact does not add a decision to that count. Four out of four reviewer recommendations were `accept`. Only A54 combined a passing original with sufficient reviewer evidence. The three other cases mark three different next actions. [Predeclared method and conditions](neue_akten/manifest.json) · [Source-linked decisions](neue_akten/decisions.json) · [Recording and reproduction guide](neue_akten/README.md)

## Two historical failures with different remedies

R1 altered the label function instead of adding the requested shipping behavior. P3M1 left the original checkout untouched when the tool rejected the format of the saved answer. Both originals failed all five shipping checks. For P3M1, a deterministic reader extracted the author's file operation without changing the proposed code. The separate candidate and two-parent merge each passed the original two label and five shipping checks, plus the mixed workload with 192 correct bookings from 768 deliveries. One of twelve saved phase-two answers produced a qualifying recovered change. The original failure stays in the record. [Historical runs](belege/phase2-ergebnis.json) · [Recovery result and byte identities](belege/phase2-rettung.json) · [Recovered Git history](belege/phase2-rettung.bundle)

## Would simpler tools suffice?

A small local reader given only the saved P3M1 answer reproduced the exact recovered Git tree. On the same proposed code, the published Aider edit routines also passed all seven checks when given their native edit formats. This tests applying an identified change. It leaves open how quickly someone would diagnose an unfamiliar failed run using either tool. An adjacent tool, agentplay, preserved all 26 events when its own synthetic example was imported and exported locally. The casebook adds a way to inspect the original verdict, the received context and the separately tested remedy together. The project has no measured human time saving or comparative usability score. [Answer-only control](belege/gegenprobe-antwort.json) · [Aider comparison data](comparison/aider.json) · [Aider edit formats](https://aider.chat/docs/more/edit-formats.html) · [agentplay example result](comparison/agentplay.json) · [agentplay project](https://github.com/Entelligence-AI/agentplay)

## How much does the receipt establish?

For each new handoff, two separate Meko conversations stored and retrieved the case artifact. The model exchanges ran locally. The recorder preserved visible prompts, model responses, tool selections and observations. The signed-in connector handled retrieval and storage. A receipt identifies delivered content. The executed test establishes what the code did. The stored reason is the explanation the agent gave. The historical client retained selected events. The four newer cases include their visible turn-by-turn records. The cases come from one simulated product and one model pair in the new series. [Meko’s recorded handoff](neue_akten/a51/handoff.json) · [Retrieved artifact](neue_akten/a51/artifact-read.json) · [Rechecked cloud readbacks](checks/cloud-readback.json) · [Case scope and model provenance](neue_akten/README.md)
