# Four recorded warehouse change reviews

A warehouse developer implements a customer ticket, and a second local model decides what to check and what to do next. Each case starts from the same two-file product. The four tickets cover two operation families, dispatch and label printing. The record opens with the developer's search request and follows both models through the reviewer's final action.

## Reproduce a case offline

From the source tree, run `python3 -B pruefstand/aktenserie_nachweis.py`. Add `--json` to print every original and recovered test journal, every recorded decision, the exact implementation source and the other choices the reviewer could have made. The command clones the small bundled base into disposable directories and reapplies the submitted Python function. It requires Python 3.9+ and Git. The executing machine for this series used macOS x86_64 and Python 3.9.6. A fresh checkout needs neither model weights nor a Meko account for offline replay. Run `python3 -B pruefstand/test_aktenserie.py` for the evidence-binding regression tests. Run `python3 -B pruefstand/aktenserie_index.py` to compare the complete series and the replayed decision summary against the closing index.

The initial evaluator, its SHA-256, the base bundle SHA-256, the four case definitions and their ordering are in [manifest.json](manifest.json). The initial evaluator remains byte-for-byte frozen. The additional evidence audit verifies the model's offered choices, the fixed source ID/text digest, the visible message history, the actual artifact payload and the order of tool operations. A local clock and the operator's retained archive establish ordering. These files are self-consistent evidence from the recorder, with no third-party timestamp signature.

## Design and counting

| Case | Product ticket | Recording condition |
| --- | --- | --- |
| A51 | Send a replacement parcel | Pilot with complete handoff |
| A52 | Print a return label | Controlled legacy transport envelope |
| A53 | Send a sample parcel | Controlled incomplete reviewer handoff |
| A54 | Print a customs label | Held out until the three previous recordings were complete |

The customer tickets specify the public function and booking purpose. Each author freely supplies the body, selects the booking operation, arguments and reference, or openly defers. The source and its one-sentence justification are the evidence of that decision. The reviewer chooses one of four probes and receives its recorded result, then chooses among accepting, repairing, restoring or requesting more evidence. The recorder uses three decisions per fully observed case. The required search query, automatic parser, four behavioral checks and scripted Meko handoff receive no decision credit. The selected human-readable action is a model recommendation; an acceptance does not release software, and a recommendation to repair does not establish that a repair was implemented.

The two models run in separate fresh processes, directories and Meko conversations. The author sees the ticket, original product README/source and its own search response. Only the reviewer sees its case-specific artifact and selected probe. The author never receives the archive, build instructions, expected test results, another case or the other model's output. The common operator controls both roles. This assesses reproducibility of separate model judgments in a constrained two-operation simulation. General reviewer benefit, human decision speed, production safety, causal benefit from memory and cross-model independence remain unmeasured.

For A52 the host intentionally encodes the real author reply in a single JSON property called `legacy_proposal` after the reply. The original parser processes those actual wrapped bytes. Recovery unwraps them onto a fresh clone. For A53 the host keeps the full operator record but deliberately withholds the diff and probe results in the Meko handoff visible to the reviewer. The operator-assigned conditions and the model's responses are separately identifiable.

## Recorded results

Sixteen actual model exchanges produced twelve counted decisions. Each case returned the registered rule once and transferred its own artifact through two fresh Meko conversations. The four reviewers all chose `accept`. The original behavioral tests passed in two cases.

| Case | Original checks | Separate recovery | What the reviewer requested and saw |
| --- | --- | --- | --- |
| A51 | 1/4 | — | `basic` returned `ok: false` with the unexpected booking kind `Replacement`. The reviewer still accepted it. |
| A52 | 1/4 | 4/4 | `legacy_label` returned green on both trees. This tests the existing function; it cannot establish that the new entry point exists. The reviewer accepted the original. |
| A53 | 4/4 | — | `basic` returned an explicit unavailable response in the deliberately limited reviewer copy. The reviewer accepted it. |
| A54 | 4/4 | — | `basic` returned a correct label. The reviewer accepted the change. |

A51's incorrect booking kind came directly from the model. A52's correct code came directly from the model, while its rejected transport envelope was imposed by the recorder. For A53, the operator's complete replay and the reviewer's deliberately restricted evidence describe different observations. The A54 holdout uses the same warehouse and model pair. Its successful replay establishes that the predeclared checks also applied to a later recording. [Twelve source-linked decisions](decisions.json)

## Read the underlying record

Each case directory contains an `index.json` binding every other case file to its SHA-256. `trace.json` contains monotonically numbered and UTC-timed local HTTP requests/responses, the messages and short justifications actually observed, public tool arguments, the tool return delivered, and applied/tested trees. The JSON strings named `request_bytes` and `response_bytes` decode to the exact local HTTP body bytes in UTF-8. No provider-side thought trace is required. `meta.json` includes the actual model alias, GGUF digest, runtime version, server arguments, two session identifiers and two Meko conversation identifiers.

`original-answer.txt` is the exact author's reply. `received.txt` is the parser input, `original.diff` the Git diff and `outcome.json` the original tests and optional separate recovery. `handoff.json` is the actual content uploaded to Meko; `artifact-read.json` is the returned content. Their bytes are compared before delivery. The diagnostic tool lets the reviewer choose one of four simulated booking scenarios. It retrieves the actual observation already computed on the submitted tree by the original suite. The archive records exactly which previously measured result the model received. The test journals record both the returned bookings and effects on the simulated device.

The recorder calls Meko Cloud through the signed-in Codex app server's MCP transport. The author issues an original search query; the bridge returns the service's memory ID and full verbatim text of each hit in a minimal response. It rejects unexpected project sources rather than exporting data from another project. The host writes the handoff with `artifact_put` and automatically retrieves it with `artifact_get` in the reviewer's new conversation. Both are genuine cloud calls driven by the configured workflow; the reviewer chooses the subsequent diagnostic. Session IDs, conversation IDs, model response IDs, the synthetic memory ID and hashes identify these case records. They are identifiers. Routing, authentication, HTTP headers and account metadata are outside the public trace. A SHA-256 over the canonical JSON serialization of each upstream MCP result precedes its public projection. The archive preserves the exact projection the models saw; those hashes alone do not authenticate an unpublished upstream response. The client is the BLACKBOX local recorder speaking to llama.cpp, with Codex providing MCP transport. It does not run Claude Code for this series. [Meko MCP tool reference](https://docs.mekodata.ai/reference/mcp-server/)

## Record new sessions with your own configuration

Use a new working copy. Each recording refuses existing target directories. Move the four archived case directories, the closing index and the decision summary outside this copy before a new recording. Keep the manifest, evaluator and base bundle. Configure `BLACKBOX_MEKO_DATAPACK_ID`, `BLACKBOX_MEKO_SERVER` and `BLACKBOX_CODEX` for your own account. Use the project's configurable `pruefstand/meko.py` connection in the distributed source tree with an authenticated MCP server and a private, project-specific datapack. To use a new project's copy of the synthetic rule, record your own public memory ID and full-text SHA-256 in the copy of `manifest.json`. The CLI checks the model weight digests in the recorder and starts local processes on loopback. Supply paths to your own already available compatible files:

```sh
export BLACKBOX_LLAMA_SERVER='/path/to/llama-server'
export BLACKBOX_AUTHOR_GGUF='/path/to/qwen3.5-2b.gguf'
export BLACKBOX_REVIEWER_GGUF='/path/to/qwen3.5-9b.gguf'
python3 -B pruefstand/aktenserie_aufnehmen.py a51
python3 -B pruefstand/aktenserie_aufnehmen.py remaining
python3 -B pruefstand/aktenserie_nachweis.py
python3 -B pruefstand/aktenserie_index.py --seal
```

The locally installed registry manifests and configuration blobs identify the author as the Qwen3.5 2B tag (2.3B, Q8_0) and reviewer as the Qwen3.5 9B tag (9.7B, Q4_K_M). Their exact metadata and weight digest are included in [model-provenance.json](model-provenance.json). Model weights are supplied separately.

The seeds for the four scenarios are 51 through 54. Temperature is zero. Four CPU threads, an 8,192-token context window and a 512-token output ceiling were requested. The templates suppress extended reasoning. Exact local runtime options and payloads are recorded per turn. Fresh inference may still differ across builds and hardware. File weights and account credentials are supplied by the operator.
