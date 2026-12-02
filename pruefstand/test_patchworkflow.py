"""Offline controls for the patch editor and per-session lookup budget."""
import copy
import json
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from threading import Thread
from urllib.request import Request, urlopen
from pathlib import Path
import tempfile
import unittest

from pruefstand.dateivorschlag import apply_proposal
from pruefstand.suchbudget import TOOL, budgeted_request, budget_server


class PatchWorkflowTests(unittest.TestCase):
    def test_generic_edit_operations_preserve_authored_source(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root/"model.py").write_text("x = 1\n")
            ops = [{"op":"replace","file":"model.py","old":"1","text":"2"},
                   {"op":"append","file":"model.py","text":"y = x\n"},
                   {"op":"create","file":"other.py","text":"value = 4\n"}]
            apply_proposal(root,"```json\n"+json.dumps({"changes":ops})+"\n```")
            self.assertEqual((root/"model.py").read_text(),"x = 2\ny = x\n")
            self.assertEqual((root/"other.py").read_text(),"value = 4\n")

    def test_ambiguous_replacement_aborts_whole_proposal(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root/"artifact.md").write_text("a a")
            changes = [{"file":"new.py","op":"create","text":"ok = 1"},
                       {"file":"artifact.md","op":"replace","old":"a","text":"b"}]
            with self.assertRaises(ValueError):
                apply_proposal(root,json.dumps({"changes":changes}))
            self.assertFalse((root/"new.py").exists())
            self.assertEqual((root/"artifact.md").read_text(),"a a")

    def test_tool_remains_available_until_matching_reply(self):
        base={"tools":[{"name":TOOL}], "messages":[{"role":"assistant","content":[
            {"type":"tool_use","id":"k","name":TOOL}]}]}
        self.assertEqual(budgeted_request(base)[0],base)
        for other in [{"type":"tool_result","tool_use_id":"unrelated"},{"type":"text","text":"tool_result"}]:
            request=copy.deepcopy(base)
            request["messages"].append({"role":"user","content":[other]})
            self.assertEqual(budgeted_request(request)[0],request)

    def test_policy_retains_exact_messages_and_only_removes_tools(self):
        req={"model":"local","stream":True,"tools":[{"name":TOOL}],"tool_choice":"auto",
             "messages":[{"role":"assistant","content":[{"type":"tool_use","name":TOOL,"id":"k"}]},
                         {"role":"user","content":[{"type":"tool_result","tool_use_id":"k","content":"actual record"}]}]}
        before=copy.deepcopy(req)
        after,log=budgeted_request(req)
        self.assertEqual(req,before)
        self.assertEqual(after,{k:v for k,v in before.items() if k not in ("tools","tool_choice")})
        self.assertEqual((log["completed_searches"],log["from_tools"],log["to_tools"]),(1,1,0))

    def test_model_transport_preserves_response_and_submitted_history(self):
        forwarded = []
        class Model(BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_POST(self):
                forwarded.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                self.send_response(200)
                self.send_header("Content-Type","text/event-stream")
                self.end_headers()
                self.wfile.write(b"data: local-test-response\n\n")

        with tempfile.TemporaryDirectory() as tmp:
            upstream = ThreadingHTTPServer(("127.0.0.1",0),Model)
            proxy = budget_server(upstream.server_port,Path(tmp)/"policy.jsonl")
            for service in (proxy,upstream):
                Thread(target=service.serve_forever,daemon=True).start()
            try:
                messages=[{"role":"assistant","content":[{"type":"tool_use","name":TOOL,"id":"sample"}]},
                          {"role":"user","content":[{"type":"tool_result","tool_use_id":"sample","content":"sample response"}]}]
                body={"model":"local","messages":messages,"tools":[{"name":TOOL}],"stream":True}
                req=Request(f"http://127.0.0.1:{proxy.server_port}/v1/messages",data=json.dumps(body).encode(),
                            headers={"Content-Type":"application/json"},method="POST")
                with urlopen(req,timeout=4) as reply:
                    self.assertEqual(reply.read(),b"data: local-test-response\n\n")
                self.assertEqual(forwarded,[{"model":"local","messages":messages,"stream":True}])
                self.assertEqual(json.loads((Path(tmp)/"policy.jsonl").read_text())["to_tools"],0)
            finally:
                for service in (proxy,upstream):
                    service.shutdown()
                    service.server_close()

    def test_control_keeps_prompt_and_options(self):
        base={"model":"local","messages":[{"role":"user","content":"ordinary work request"}],"stream":True}
        self.assertEqual(budgeted_request(base)[0],base)


if __name__ == "__main__":
    unittest.main()
