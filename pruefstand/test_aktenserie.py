"""Adversarial evidence regressions on disposable copies of the genuine pilot records."""
import copy
import json
from pathlib import Path
import tempfile
import unittest

if __package__:
    from . import aktenserie_nachweis as evidence
else:
    import aktenserie_nachweis as evidence

frozen = evidence.frozen


class EvidenceChecks(unittest.TestCase):
    def setUp(self):
        self.plan = frozen.read(frozen.ROOT/"neue_akten/manifest.json")
        self.task = self.plan["cases"][0]
        self.row = frozen.verify_case(frozen.ROOT,self.plan,self.task)
        self.original = frozen.ROOT/"neue_akten/a51"
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.folder=self.root/"neue_akten/a51"
        self.folder.mkdir(parents=True)
        (self.root/"neue_akten/model-provenance.json").write_bytes((frozen.ROOT/"neue_akten/model-provenance.json").read_bytes())
        for name in ("handoff.json","meta.json"):
            (self.folder/name).write_bytes((self.original/name).read_bytes())
        self.trace=frozen.read(self.original/"trace.json")

    def verify(self):
        (self.folder/"trace.json").write_bytes(frozen.dump(self.trace))
        return evidence.binding(self.root,self.plan,self.task,copy.deepcopy(self.row))

    def event(self,key):
        return next(e for e in self.trace if e.get("name")==key or e.get("stage")==key)

    def test_genuine_source_and_choices(self):
        row=self.verify()
        self.assertEqual(len(row["decisions"]),3)
        self.assertTrue(row["context"]["matched_reference"])

    def test_changed_recorded_model_weights(self):
        meta=frozen.read(self.folder/"meta.json")
        meta["sessions"]["author"]["gguf_sha256"]="0"*64
        (self.folder/"meta.json").write_bytes(frozen.dump(meta))
        with self.assertRaisesRegex(ValueError,"registry manifest"):
            self.verify()

    def test_manifest_claims_different_base(self):
        altered=dict(self.plan,base="0"*40)
        with self.assertRaisesRegex(ValueError,"base commit differ"):
            evidence.public_base(frozen.ROOT,altered)

    def test_changed_rule_text_or_id(self):
        event=self.event("memory_search")
        originals=copy.deepcopy(event["return"])
        for key in ("id","text"):
            with self.subTest(key=key):
                result=copy.deepcopy(originals)
                result["results"][0][key]+="altered"
                event.update({"return":result,"return_text":json.dumps(result)})
                with self.assertRaisesRegex(ValueError,"registered public source"): self.verify()

    def test_restricted_model_choice(self):
        for stage,key in (("author","decision"),("probe","probe"),("disposition","action")):
            with self.subTest(stage=stage):
                event=self.event(stage)
                before=event["request_bytes"]
                req=json.loads(before)
                req["response_format"]["json_schema"]["schema"]["properties"][key]["enum"]=[json.loads(event["answer"])[key]]
                event["request_bytes"]=json.dumps(req)
                with self.assertRaisesRegex(ValueError,"choices were restricted"): self.verify()
                event["request_bytes"]=before

    def test_reordered_delivery(self):
        self.trace[1],self.trace[2]=self.trace[2],self.trace[1]
        with self.assertRaisesRegex(ValueError,"out-of-order"): self.verify()

    def test_visible_source_is_actual_product(self):
        product=evidence.public_base(frozen.ROOT,self.plan)
        changed=self.event("lookup")
        changed["messages"][-1]["content"]=changed["messages"][-1]["content"].replace("class Buchung:","class Different:")
        (self.folder/"trace.json").write_bytes(frozen.dump(self.trace))
        with self.assertRaisesRegex(ValueError,"Visible assignment or base source"):
            evidence.binding(self.root,self.plan,self.task,copy.deepcopy(self.row),product)

    def test_asserted_test_result_does_not_replace_replay(self):
        tests=next(e for e in self.trace if e["type"]=="tests")
        tests["rows"]["basic"]["ok"]=not tests["rows"]["basic"]["ok"]
        with self.assertRaisesRegex(ValueError,"Recorded apply or test event"):
            self.verify()

    def test_different_stored_bytes(self):
        self.event("artifact_put")["args"]["content_base64"]="c21hbGw="
        with self.assertRaisesRegex(ValueError,"Meko input"): self.verify()

    def test_unrelated_disposition_history(self):
        self.event("disposition")["messages"][1]["content"]="a different case"
        with self.assertRaisesRegex(ValueError,"previous turn"): self.verify()


if __name__=="__main__":
    unittest.main()
