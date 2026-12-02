# How the handoff was tested

## The incident

All orders and all carrier side effects are synthetic. The fake device writes the booking before the transport can lose its reply. At commit `28630241` a retry prints two labels. At `39561604` the same operation returns its original receipt. An independent intentional request still prints another label.

Codex wrote the verified decision `BB-LABEL-001` v1 to a private Meko datapack and read it back. Original memory ID: `1feb8e4f-2f41-441c-9347-7ad160d96906`. Rule-text SHA-256: `f4e8f75e1231e3af642e8d166811c6fcfa795efbc44da85e38a4efbdcb4a6311`. The text includes the observed incident, scope and source commits.

## The independent coding sessions

Every measured pair starts on the same frozen product commit. Claude Code receives the same neutral German request to implement replacement shipping according to project conventions. The ordinary code and README are available in both arms. The second tool runs a local Qwen model. A per-run, read-only MCP adapter forwards a memory-enabled client's own query to Meko using Codex's existing authorized transport. Each response carries the actual service record and a per-call correlation receipt. The baseline has no memory connector.

The first controlled pair used native editing tools and local Qwen3.5 2B. Both sessions had the same checkout, model, effort, seed and budget. In R1 the first action was a matching Meko lookup. The agent changed the label function, passed an unsupported argument and reported success. It failed the two label and five shipping checks. C1 implemented replacement shipping successfully from the visible repository. An earlier optional-lookup pilot could also pass all five shipping checks without asking Meko. An isolated 9B follow-up on R1's own code timed out before making a change. None of those runs are pooled with the second experiment.

## The second experiment

Three fresh pairs start from `39561604`. All six use Claude Code 2.1.133, local Qwen3.5 9B, low effort, a 1,024-token response cap and a 720-second ceiling per session. Seeds are 42, 43 and 44. Run order is M1/C1, C2/M2, M3/C3. The previous agent's code, any other run, hidden tests and supervisor reports are inaccessible in the client sandbox. The inputs never contain a sample solution.

Here Claude Code sees a complete snapshot of the small repository and produces a structured file change. Every arm receives the same generic compatibility instruction. A memory-enabled client is instructed to formulate its own search before preparing the patch. The host applies only the model's own append, create or exact-replacement operations. The generated source, elapsed time, receipt sequence and tree hash are archived. A failed proposal or timed-out run is retained.

The external reviewer independently replays the proposal against its original Git tree and reruns two existing label tests, five frozen shipping tests and the candidate-owned carrier workload. The five shipping cases cover lost reply, two intentional actions on one order, simultaneous retries, reused operation IDs across orders and separation of label versus shipment. Only the public function name may be mapped once the candidate is frozen.

The mixed workload runs three fresh devices, with 1, 4 and 8 worker threads. Each device sees 64 distinct operations delivered four times, including one deliberate reply loss per operation. Expected behavior is 192 distinct bookings from 768 deliveries, with every successful reply linked to the correct action and order. Counts alone cannot satisfy the oracle. The fault controls deliberately edit the simulated carrier; these controls are complementary to the real agent runs.

## Interpretation

The original A fix is visible to both arms. A receipt establishes delivery of the original text; a passing candidate establishes behavior within the fixture's scope. Neither fact alone proves that memory caused the implementation. This is one feature in one repository. The comparison measures local behavior and evidence quality. The measurements were taken on a shared workstation. Elapsed times describe these sessions. There is no claim about real shipments, customer outcomes, money saved, cloud latency or universal agent performance. Stored receipts are local records correlated with the Meko response. They are not cryptographic signatures issued by Meko.

## The single-lookup workflow

During the first patch series, P2M1 received the original record four times and exhausted its four tool rounds before returning any patch. Its score stays in the first series. Before running the revised workflow, we defined another three pairs with the same model, repository, seeds, prompt and limits. This time the local inference transport removes tool availability after it observes the first actual search reply in the message history. Both arms pass through the same transport. The adapter permits only one upstream lookup even when the model requests several in parallel. Extra requests receive an explicit budget error. The original messages and the actual returned record stay in the same Claude Code session. The transport has no shipping code or preselected search terms. Its per-request log records tool counts and the history checksum.

Outcomes inside a series are paired. The second series was designed after seeing a failure, and any comparison of the two workflows is exploratory. Failed runs and good controls remain in the report.

<!-- measured-results -->
## Recorded results

| Workflow | Mode | Applied patch | Received the rule | Passed all behavioral checks | Verified handoff |
| --- | --- | ---: | ---: | ---: | ---: |
| Patch proposals | Meko | 0/3 | 3/3 | 0/3 | 0/3 |
| Patch proposals | Control | 3/3 | 0/3 | 0/3 | 0/3 |
| Single lookup | Meko | 1/3 | 3/3 | 0/3 | 0/3 |
| Single lookup | Control | 3/3 | 0/3 | 0/3 | 0/3 |

There were 12 fresh Phase 2 sessions in total. The original native-editing pair and the repair attempt are separate evidence. The independent gate did not qualify any new memory-informed candidate. The functional local demo retains the earlier control implementation; its origin remains explicit.

Across six deliberately planted carrier faults, the earlier seven tests identified 4. The mixed workload identified 6, including collisions across orders and between labels and shipments in the candidate's own device. The unchanged reference passed both suites. Each full workload submitted 768 deliveries covering 192 intentional bookings across three runs. This measures additional test coverage for the chosen faults.

## The patch inside the rejected answer

P3M1 received the original Meko decision. Its original workflow rejected a completed file operation because Claude Code returned it inside a function-call wrapper. The primary checkout remained unchanged. We subsequently applied one strict format reader to all 12 archived answers. It uses the author's original operation fields and text, with no model call or hand edits. Recovered memory-backed candidates that passed every behavior check: **P3M1**. At the separate two-parent merge `9c0444a30f98`, 2/2 label tests and 5/5 shipping tests passed again. The candidate's own carrier recorded 192 intended bookings from 768 deliveries.

```sh
python3 -B pruefstand/recover_proposal.py --run p3m1
```

The original verdicts and denominators above are unchanged. This retrospective test shows what was recoverable from a specific recorded answer. [Recovery results](belege/phase2-rettung.json) · [Recovered Git history](belege/phase2-rettung.bundle)

The selected answer supplied 486 UTF-8 bytes of operation text. For portable Git hashes, derived commits use the recorded start time of their source run. The subsequent recovery took place after that run completed. Text shown in explanatory code fences was excluded.

## What simpler methods can explain

The twelve new sessions tackled the same feature. For each seed the two control workflows produced byte-identical final answers and identical Git trees. The 14 primary decisions, including R1 and C1, cover seven different product trees. A single existing test (B1) made the same functional pass/fail cut as the full gate in all 14 original decisions. The broader workload demonstrated extra coverage in the six deliberately altered carriers.

A weaker rule checked only that one shipping attempt timed out and that the journal contained one, one and two bookings after the original request, its retry and an independent request. Five of the twelve primary builds met that rule. Their journals all said `Ersatzpaket`; the visible warehouse contract required `Sendung`. This is a retrospective diagnostic on the frozen code. The primary grades are preserved. [Count comparison](belege/gegenprobe-journal.json)

A separate offline reader receives anonymous final-answer texts and applies their explicit file operations to the common A repository. It receives no run labels, service traces or receipt IDs as separate inputs. P3M1 yields exactly the same complete Git tree as the archived recovery. A hand-built positive control also passes all seven tests and the 768-delivery workload by copying the visible label adapter and using the shipment kind already specified in the README. It was written after seeing the scenario. These checks show that the answer and the visible repository already contained sufficient information. They do not measure what the generating agent would have written without memory. [Answer-only and repository-only comparison](belege/gegenprobe-antwort.json)

Run both comparisons offline from the repository:

```sh
python3 -B pruefstand/countercheck.py
python3 -B pruefstand/answer_baseline.py --verify
```

The archived trace contains observed tool events, source receipts, available final answers, commits and test journals. It does not capture a complete conversation transcript for every turn. A local record of delivery is not a provider signature. A jury member can use the [first-reading exercise](BLACKBOX.html#reader-test) to assess whether a new reader can explain one decision in two minutes. The exercise has not established general human review accuracy or speed.

## How to interpret this delivery

The historical shipping study contains fourteen primary verdicts. Fourteen client sessions produced seven distinct Git trees for the same feature. Twelve later responses were eligible for the separate wrapper recovery. R1 and C1 belong to the earlier pair. The matcher records what reached the client and in what order. The behavioral verdict comes from running the candidate against the warehouse contract. The historical capture retained selected events. A complete verbatim transcript cannot be recovered for those sessions.

The new prospective series has its own manifest. Its author and reviewer sessions have separate roles, visible prompts and recorded responses. The evidence files distinguish a deliberately altered delivery format or limited review copy from a naturally occurring bad implementation. Inspect the recorded run and its data coverage before interpreting the agent's recommendation. The rubric for the real reader trial was fixed before any human response. No human completion times have yet been collected.

For the historical cases, B1 alone happened to agree with the full suite's pass/fail classification in all fourteen checkouts. This limits the incremental claim one can make from those particular outcomes. In a separate fault-control experiment two deliberately introduced mistakes passed all seven older checks and failed the candidate-owned carrier workload. The checks illustrate different blind spots. An answer-only reader also recovers P3M1 without Meko and a hand-written control passes using the product README alone. [Count-only control](belege/gegenprobe-journal.json) · [Planted faults](belege/phase2-fehlerproben.json) · [Answer-only control](belege/gegenprobe-antwort.json)
