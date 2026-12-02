"""Verify the exact completed case traces offline, or retrieve the private Meko artifact."""
import argparse
import base64
from datetime import datetime, timezone
from hashlib import sha256
import json
from pathlib import Path
from uuid import uuid4

if __package__:
    from .aktenserie_index import INDEX, RESULT, decisions, frozen, inventory
    from .release_record import distinct_conversations, utc_stamp
else:
    from aktenserie_index import INDEX, RESULT, decisions, frozen, inventory
    from release_record import distinct_conversations, utc_stamp

ROOT = Path(__file__).resolve().parents[1]
RECEIPT = ROOT / "abschluss/MEKO_NEUE_AKTEN.json"
AGENT = "blackbox-case-audit"
TOOLS = ["conversation_create", "artifact_put", "conversation_create", "artifact_get"]


def verified_summary(root):
    data = root / "neue_akten"
    if frozen.read(data / INDEX) != inventory(root):
        raise ValueError("Case evidence differs from the closing index")
    reviewed = decisions(root)
    if frozen.dump(reviewed) != (data / RESULT).read_bytes():
        raise ValueError("Closing decision summary differs from the replay")
    return reviewed


def payload():
    data = ROOT / "neue_akten"
    reviewed = verified_summary(ROOT)
    names = [INDEX, RESULT] + [c["case"] + "/trace.json" for c in reviewed["cases"]]
    blobs = {name: base64.b64encode((data / name).read_bytes()).decode("ascii") for name in names}
    return frozen.dump({"format":"blackbox-visible-traces-v1","files_base64":blobs})


def verify_receipt(receipt, data):
    if (receipt.get("origin") != "Meko Cloud" or receipt.get("tools") != TOOLS
            or receipt.get("sha256") != sha256(data).hexdigest()
            or type(receipt.get("bytes")) is not int or receipt["bytes"] != len(data)
            or not distinct_conversations(receipt.get("write_conversation"), receipt.get("read_conversation"))):
        raise ValueError("Archived Meko record differs from the service, conversations or complete local cases")
    utc_stamp(receipt.get("read_utc"))


def conversation(client, title):
    from release_record import field
    reply = client.call("conversation_create",agent_id=AGENT,session_id=str(uuid4()),title=title)
    return field(reply,"conversation_id","id")


def review(live=False, deposit=False):
    data = payload()
    checksum = sha256(data).hexdigest()
    if not deposit:
        receipt = json.loads(RECEIPT.read_bytes())
        verify_receipt(receipt, data)
    if live or deposit:
        from meko import Meko
        from release_record import field
        if deposit and RECEIPT.exists():
            raise ValueError("A completed private deposit is already recorded.")
        with Meko() as client:
            if deposit:
                writer = conversation(client,"BLACKBOX · store completed warehouse traces")
                put = client.call("artifact_put",agent_id=AGENT,conversation_id=writer,
                                  filename="warehouse-review-traces.json",content_type="application/json",
                                  content_base64=base64.b64encode(data).decode("ascii"))
                if field(put,"content_hash") != checksum:
                    raise ValueError("Meko acknowledged a different content hash")
            reader = conversation(client,"BLACKBOX · resume completed warehouse review")
            returned = client.call("artifact_get",agent_id=AGENT,conversation_id=reader,content_hash=checksum)
            if base64.b64decode(field(returned,"content_base64"),validate=True) != data:
                raise ValueError("Meko returned different content")
        if deposit:
            receipt={"origin":"Meko Cloud","tools":TOOLS,
                     "write_conversation":writer,"read_conversation":reader,"read_utc":datetime.now(timezone.utc).isoformat(),
                     "sha256":checksum,"bytes":len(data),"scope":"Bitwise copy of the four visible model/tool traces, decision summary and closing index; local model exchanges are retained as artifacts."}
            verify_receipt(receipt, data)
            with RECEIPT.open("x",encoding="utf-8") as stream:
                stream.write(json.dumps(receipt,indent=2)+"\n")
    print(f"{'Meko readback' if deposit or live else 'Archived receipt'}: {len(data)} bytes, SHA-256 {checksum}")


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    group=parser.add_mutually_exclusive_group()
    group.add_argument("--read-live",action="store_true",help="read the archived traces from the configured private pack")
    group.add_argument("--deposit-private",action="store_true",help="store and read back the completed synthetic traces once")
    args=parser.parse_args()
    review(args.read_live,args.deposit_private)
