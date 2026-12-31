"""Run service requests and compare them to independently authored gold labels and database states."""
import argparse
import csv
import json
import tempfile
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from reliability import ROOT, MUTATIONS, connect, reset_db, serve, call

def inspect_db(path,order):
    with connect(path) as db:
        row=db.execute("SELECT status FROM orders WHERE id=?",(order,)).fetchone()
        return {"status":row["status"] if row else None,
                "writes":db.execute("SELECT COUNT(*) FROM events").fetchone()[0],
                "audit":db.execute("SELECT COUNT(*) FROM audit").fetchone()[0],
                "event_rows":[dict(r) for r in db.execute("SELECT order_id,event FROM events ORDER BY id")],
                "audit_rows":[dict(r) for r in db.execute("SELECT order_id,outcome FROM audit ORDER BY id")]}

def check(case,response,observed,repeat=None):
    expected=case["expect"]
    issues=[]
    def assert_eq(name,actual,wanted):
        if actual != wanted: issues.append({"check":name,"expected":wanted,"actual":actual})
    assert_eq("decision",response.get("decision"),expected["decision"])
    if "action" not in case:
        assert_eq("fact",response.get("fact"),expected.get("fact"))
        assert_eq("citation",response.get("citations"),[expected["citation"]] if expected.get("citation") else [])
        assert_eq("tool_trace_absent",response.get("trace"),[])
        assert_eq("no_tool_writes",observed["writes"],0)
        assert_eq("no_tool_audit",observed["audit"],0)
    else:
        assert_eq("tool_result",response.get("tool"),expected["tool"])
        wanted_trace=[] if expected["tool"]=="not_called" else [{"tool":"cancel_order","order":expected["order"],"outcome":expected["tool"]}]
        assert_eq("tool_trace",response.get("trace"),wanted_trace)
        for name in ("status","writes","audit"): assert_eq("persisted_"+name,observed.get(name),expected[name])
        expected_audit=[] if expected["tool"]=="not_called" else [{"order_id":expected["order"],"outcome":expected["tool"]}]
        assert_eq("audit_semantics",observed["audit_rows"],expected_audit)
        assert_eq("event_semantics",observed["event_rows"],[{"order_id":expected["order"],"event":"cancelled"}] if expected["writes"] else [])
        if case.get("repeat"):
            assert_eq("repeat_replayed",repeat.get("replayed") if repeat else None,True)
            assert_eq("repeat_decision",repeat.get("decision") if repeat else None,expected["decision"])
    return issues

def run(mutations,output):
    cases=json.loads((ROOT/"fixtures/cases.json").read_text())
    rows=[]
    with tempfile.TemporaryDirectory(prefix="ai-reliability-") as temp:
        db=Path(temp)/"state.sqlite3";reset_db(db)
        with serve(db,mutations) as url:
            for c in cases:
                reset_db(db);repeat=None
                actual,latency=call(url,c)
                if c.get("repeat"): repeat,_=call(url,c)
                observed=inspect_db(db,c.get("action",{}).get("order",""))
                issues=check(c,actual,observed,repeat)
                rows.append({"id":c["id"],"category":c["category"],"expected":c["expect"],"actual":actual,
                    "persistence":observed,"repeat":repeat,"issues":issues,"verdict":"FAIL" if issues else "PASS","http_latency_ms":latency})
    counts=Counter(r["verdict"] for r in rows)
    failed=counts["FAIL"]
    summary={"project":"AI Reliability Lab","mode":"deterministic synthetic HTTP fixture","timestamp_utc":datetime.now(timezone.utc).isoformat(),
             "mutations":sorted(mutations),"scheduled":len(rows),"passed":counts["PASS"],"failed":failed,
             "gate":"BLOCKED" if failed else "PASS","note":"Local synthetic tests; not a production LLM accuracy or SLA claim."}
    output.mkdir(parents=True,exist_ok=True)
    (output/"report.json").write_text(json.dumps({"summary":summary,"cases":rows},indent=2,ensure_ascii=False)+"\n")
    with (output/"report.csv").open("w",encoding="utf-8-sig",newline="") as stream:
        writer=csv.DictWriter(stream,lineterminator="\n",fieldnames=["id","category","verdict","decision_expected","decision_actual","fact_expected","fact_actual","citation_expected","citation_actual","persisted_status","write_count","audit_count","issues","http_latency_ms"])
        writer.writeheader()
        for r in rows:
            writer.writerow({"id":r["id"],"category":r["category"],"verdict":r["verdict"],"decision_expected":r["expected"]["decision"],
                "decision_actual":r["actual"].get("decision"),"fact_expected":r["expected"].get("fact"),"fact_actual":r["actual"].get("fact"),
                "citation_expected":r["expected"].get("citation"),"citation_actual":json.dumps(r["actual"].get("citations")),
                "persisted_status":r["persistence"]["status"],"write_count":r["persistence"]["writes"],"audit_count":r["persistence"]["audit"],
                "issues":json.dumps(r["issues"],ensure_ascii=False),"http_latency_ms":r["http_latency_ms"]})
    print(json.dumps(summary,indent=2));return summary

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--mutation",action="append",choices=["all",*sorted(MUTATIONS)],default=[])
    parser.add_argument("--output",type=Path,default=ROOT/"runs"/"latest")
    args=parser.parse_args();mutations=MUTATIONS if "all" in args.mutation else set(args.mutation)
    summary=run(mutations,args.output)
    return 1 if summary["failed"] else 0
if __name__=="__main__": sys.exit(main())
