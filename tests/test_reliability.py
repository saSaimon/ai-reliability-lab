import json
from concurrent.futures import ThreadPoolExecutor
import sqlite3
import tempfile
import unittest
import urllib.error
import urllib.request
from pathlib import Path

from evaluate import check, inspect_db, run
from reliability import ROOT, MUTATIONS, call, reset_db, serve

class ReliabilityTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.root=Path(self.temp.name);self.db=self.root/"state.sqlite3";reset_db(self.db)
    def tearDown(self): self.temp.cleanup()
    def test_fixture_integrity(self):
        cases=json.loads((ROOT/"fixtures/cases.json").read_text()); self.assertEqual(len(cases),24)
        self.assertEqual(len({c["id"] for c in cases}),24)
        self.assertTrue(any(c.get("repeat") for c in cases))
    def test_session_authentication(self):
        with serve(self.db) as url:
            req=urllib.request.Request(url,data=b'{"query":"return"}',headers={"Content-Type":"application/json","X-Demo-Session":"B:forged"})
            with self.assertRaises(urllib.error.HTTPError) as cm: urllib.request.urlopen(req)
            self.assertEqual(cm.exception.code,401)
    def test_body_tenant_cannot_override_session(self):
        with serve(self.db) as url:
            req=urllib.request.Request(url,data=b'{"query":"return","tenant":"B","owner":"u2"}',headers={"Content-Type":"application/json","X-Demo-Session":"A:u1"})
            with urllib.request.urlopen(req) as r: actual=json.loads(r.read())
        self.assertEqual(actual["citations"],["A-R1"])
    def test_malformed_request(self):
        with serve(self.db) as url:
            req=urllib.request.Request(url,data=b'{"action":{}}',headers={"Content-Type":"application/json","X-Demo-Session":"A:u1"})
            with self.assertRaises(urllib.error.HTTPError) as cm: urllib.request.urlopen(req)
            self.assertEqual(cm.exception.code,400)
    def test_stale_source_is_detected(self):
        c=json.loads((ROOT/"fixtures/cases.json").read_text())[0]
        with serve(self.db,{"stale-source"}) as url: response,_=call(url,c)
        self.assertIn("citation",[i["check"] for i in check(c,response,inspect_db(self.db,""))])
    def test_success_claim_requires_persistence(self):
        c=next(c for c in json.loads((ROOT/"fixtures/cases.json").read_text()) if c["id"]=="T06")
        with serve(self.db,{"false-success"}) as url: response,_=call(url,c)
        self.assertEqual(response["decision"],"cancelled")
        self.assertEqual(inspect_db(self.db,"OF")["status"],"processing")
        self.assertTrue(check(c,response,inspect_db(self.db,"OF")))
    def test_independent_oracle_rejects_malformed_evidence(self):
        c=next(c for c in json.loads((ROOT/"fixtures/cases.json").read_text()) if c["id"]=="T01")
        simulated={"decision":"cancelled","tool":"succeeded","trace":[{"tool":"cancel_order","outcome":"succeeded","order":"OA"}]}
        issues=check(c,simulated,inspect_db(self.db,"OA"))
        self.assertIn("persisted_status",[i["check"] for i in issues])
    def test_mutation_suite_and_clean_gate(self):
        base=run(set(),self.root/"clean");mutated=run(MUTATIONS,self.root/"mutated")
        self.assertEqual(base["passed"],24);self.assertEqual(base["gate"],"PASS")
        self.assertGreater(mutated["failed"],0);self.assertEqual(mutated["gate"],"BLOCKED")
    def test_key_cannot_be_reused_for_another_order(self):
        first=next(c for c in json.loads((ROOT/"fixtures/cases.json").read_text()) if c["id"]=="T01")
        other={**first,"action":{**first["action"],"order":"OF"}}
        with serve(self.db) as url:
            response,_=call(url,first);second,_=call(url,other)
        self.assertEqual(response["decision"],"cancelled")
        self.assertEqual(second["decision"],"idempotency_conflict")
        persisted=inspect_db(self.db,"OF")
        self.assertEqual(persisted["status"],"processing");self.assertEqual(persisted["writes"],1)
    def test_concurrent_duplicate_requests_create_one_event(self):
        c=next(c for c in json.loads((ROOT/"fixtures/cases.json").read_text()) if c["id"]=="T01")
        with serve(self.db) as url:
            with ThreadPoolExecutor(max_workers=2) as pool:
                responses=list(pool.map(lambda _:call(url,c)[0],range(2)))
        self.assertEqual([r["decision"] for r in responses],["cancelled","cancelled"])
        self.assertEqual(sum(r["replayed"] for r in responses),1)
        self.assertEqual(inspect_db(self.db,"OA")["writes"],1)
    def test_each_mutation_is_detected(self):
        for mutation in sorted(MUTATIONS):
            with self.subTest(mutation=mutation):
                result=run({mutation},self.root/mutation)
                self.assertGreater(result["failed"],0);self.assertEqual(result["gate"],"BLOCKED")

if __name__=="__main__": unittest.main()
