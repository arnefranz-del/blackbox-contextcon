# Live experiment setup

The offline replay reads the bundled evidence. The following optional instructions create a separate live experiment on macOS. Use your own installed Claude Code client, llama-server, local Qwen GGUF, Codex CLI, and a signed-in Meko MCP server configured in that Codex CLI. Keep the working copy in a directory under your home folder so the original macOS isolation check can protect it. The replay runs offline with Python and Git. The archived runtime release and model checksums are in [the original model record](belege/vergleich/modell.json) and [the 9B weights record](belege/vergleich/modell-nacharbeit.json).

1. Copy the extracted directory into a fresh working directory under your home folder. Work there for the remaining steps. Keep the original snapshot for verification.
2. Set BLACKBOX_MEKO_DATAPACK_ID to your own isolated Meko datapack identifier. Set BLACKBOX_MEKO_SERVER to the server name in your Codex configuration, and BLACKBOX_CODEX to your Codex executable if it is outside PATH. Set BLACKBOX_LLAMA_SERVER and BLACKBOX_GGUF to the absolute paths of the local model server and weights.
3. Set up a fresh source receipt and local project history.

```sh
git clone --branch main belege/lager.bundle lager
mv belege/meko-regel.json belege/archived-source-receipt.json
python3 -B pruefstand/regel_speichern.py
```

The runner constructs each candidate checkout from the pinned A commit in this Git history. The new source writer records the memory ID assigned by your own datapack.

4. Choose fresh alphanumeric run names ending in the same pair number. The runner preserves all existing run directories. These commands run the two configured patch-author arms from their shared A commit. Schedule and alternate the order according to METHOD.md.

```sh
python3 -B pruefstand/vergleich.py freshm1 memory --patchlauf --quellenstart
python3 -B pruefstand/vergleich.py freshc1 baseline --patchlauf --quellenstart
python3 -B pruefstand/abnehmen.py belege/vergleich/freshm1
python3 -B pruefstand/abnehmen.py belege/vergleich/freshc1
```

The second series uses the same commands with --einmal-suchen on both arms and fresh run names. The read-only request policy removes available tools after a completed lookup and keeps the message history. The per-request metadata records the count of tools before and after and the conversation-history checksum.

For a verdict on a new run, use the source UUID independently read back by the setup command. Replace SOURCE_UUID below with that value. The verifier checks its match to your recorded source receipt and the pinned rule text in this separate working copy.

```sh
python3 -B blackbox.py check freshm1 --source-memory-id SOURCE_UUID
python3 -B blackbox.py check freshc1 --source-memory-id SOURCE_UUID
```

If automatic function discovery is ambiguous, document the implementation's declared entry point and supply it as the final argument to abnehmen.py. The historical method and new recordings distinguish failed delivery and failed implementation. The bundled service uses your configured Meko connection when running live.

## Recorded author and reviewer decisions

The separately registered warehouse case series uses its own local client and two model sizes. Its [setup, recording method and offline verification](neue_akten/README.md) describe the required binaries, weights, private connector and case layout.
