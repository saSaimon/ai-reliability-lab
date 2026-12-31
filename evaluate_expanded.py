"""Independently verify expanded synthetic HTTP contracts and persisted SQLite state."""
import argparse,csv,hashlib,json,sys,tempfile,time,urllib.request,urllib.error
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime,timezone
from pathlib import Path
from reliability import ROOT,MUTATIONS,connect,reset_db,serve

MANIFEST=ROOT/"fixtures/expanded-cases.json"
def snapshot(path):
    with connect(path) as db:
        return {"orders":{r["id"]:r["status"] for r in db.execute("SELECT id,status FROM orders")},
                "events":[dict(r) for r in db.execute("SELECT order_id,event FROM events ORDER BY id")],
                "audits":[dict(r) for r in db.execute("SELECT order_id,outcome FROM audit ORDER BY id")],
                "keys":[dict(r) for r in db.execute("SELECT tenant,owner,key,order_id FROM idempotency ORDER BY tenant,owner,key")]}
def request(url,step):
    body=step["body"].encode() if step.get("raw") else json.dumps(step["body"]).encode()
    headers={"Content-Type":"application/json"}
    if step["session"] is not None:headers["X-Demo-Session"]=step["session"]
    start=time.perf_counter()
    try:
        with urllib.request.urlopen(urllib.request.Request(url,data=body,headers=headers),timeout=4) as response:
            out=json.loads(response.read());status=response.status
    except urllib.error.HTTPError as e:
        status=e.code;out={};e.close()
    except (OSError,ValueError) as e:
        status=0;out={"transport_error":type(e).__name__}
    return {"http":status,**out,"latency_ms":round((time.perf_counter()-start)*1000,2)}
def compare(expected,actual,prefix):
    return [{"check":prefix+"."+k,"expected":v,"actual":actual.get(k)} for k,v in expected.items() if actual.get(k)!=v]
def run_phase(mutations,output):
    manifest=json.loads(MANIFEST.read_text());cases=manifest["cases"]
    assert len(cases)==len({c["id"] for c in cases})==240
    rows=[];started=time.perf_counter()
    with tempfile.TemporaryDirectory(prefix="ai-expanded-") as tmp:
        db=Path(tmp)/"state.sqlite3";reset_db(db)
        with serve(db,mutations) as url:
            for c in cases:
                reset_db(db)
                with connect(db) as conn:
                    conn.executemany("INSERT INTO orders VALUES (?,?,?,?)",manifest["extra_orders"])
                    if "documents" in c:
                        conn.execute("DELETE FROM documents")
                        conn.executemany("INSERT INTO documents VALUES (:id,:tenant,:topic,:rank,:state,:fact,:content)",c["documents"])
                before=snapshot(db);actual_steps=[];issues=[]
                for i,step in enumerate(c["steps"],1):
                    if "parallel" in step:
                        with ThreadPoolExecutor(max_workers=2) as pool:
                            result=list(pool.map(lambda s:request(url,s),step["parallel"]))
                        result.sort(key=lambda r:r.get("replayed",False))
                        actual_steps.append(result)
                        for j,(wanted,actual) in enumerate(zip(step["parallel"],result),1):issues.extend(compare(wanted["expect"],actual,f"step{i}.{j}"))
                    else:
                        result=request(url,step);actual_steps.append(result)
                        issues.extend(compare(step["expect"],result,f"step{i}"))
                actual_db=snapshot(db);want=c["final"];expected_orders=before["orders"].copy()
                for e in want["events"]:expected_orders[e["order_id"]]="cancelled"
                # Actual state of every seeded order, not just one target, must reconcile.
                expected_db={"orders":expected_orders,"events":want["events"],"audits":want["audits"],
                             "keys":sorted(want["keys"],key=lambda r:(r["tenant"],r["owner"],r["key"]))}
                if want["order"]:
                    assert expected_orders[want["order"]]==want["status"],c["id"]
                issues.extend(compare(expected_db,actual_db,"persisted"))
                rows.append({"id":c["id"],"category":c["category"],"risk":c["risk"],"expected_steps":c["steps"],"source_fixture":c.get("documents"),"actual_steps":actual_steps,"expected_persistence":expected_db,"actual_persistence":actual_db,"issues":issues,"verdict":"FAIL" if issues else "PASS"})
    counts=Counter(r["verdict"] for r in rows);groups={}
    for r in rows:groups.setdefault(r["category"],Counter())[r["verdict"]]+=1
    summary={"mode":"synthetic deterministic HTTP + independent complete SQLite snapshot","manifest_sha256":hashlib.sha256(MANIFEST.read_bytes()).hexdigest(),"timestamp_utc":datetime.now(timezone.utc).isoformat(),"mutations":sorted(mutations),"unique_cases":len(rows),"passed":counts["PASS"],"failed":counts["FAIL"],"gate":"BLOCKED" if counts["FAIL"] else "PASS","duration_s":round(time.perf_counter()-started,3),"by_category":groups}
    output.mkdir(parents=True,exist_ok=True)
    (output/"report.json").write_text(json.dumps({"summary":summary,"cases":rows},indent=2)+"\n")
    with (output/"report.csv").open("w",newline="",encoding="utf-8-sig") as stream:
        w=csv.writer(stream);w.writerow(["id","category","risk","verdict","expected_steps","actual_http_observations","expected_persistence","actual_persistence","issues"])
        for r in rows:w.writerow([r[k] if k in ("id","category","risk","verdict") else json.dumps(r[k],ensure_ascii=False) for k in ("id","category","risk","verdict","expected_steps","actual_steps","expected_persistence","actual_persistence","issues")])
    print(json.dumps(summary,indent=2));return summary
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--output",type=Path,default=ROOT/"runs/expanded")
    p.add_argument("--mutation",action="append",choices=["all",*sorted(MUTATIONS)],default=[])
    p.add_argument("--matrix",action="store_true",help="Run clean and all individual and combined fault phases")
    a=p.parse_args()
    if a.matrix:
        results={"clean":run_phase(set(),a.output/"clean")}
        for m in sorted(MUTATIONS):results[m]=run_phase({m},a.output/m)
        results["combined"]=run_phase(MUTATIONS,a.output/"combined")
        passed=results["clean"]["gate"]=="PASS" and all(results[k]["gate"]=="BLOCKED" for k in results if k!="clean")
        result={"matrix_pass":passed,"mutations_detected":sum(results[k]["gate"]=="BLOCKED" for k in MUTATIONS),"phases":results}
        (a.output/"matrix.json").write_text(json.dumps(result,indent=2)+"\n")
        return 0 if passed else 1
    m=MUTATIONS if "all" in a.mutation else set(a.mutation)
    return 1 if run_phase(m,a.output)["failed"] else 0
if __name__=="__main__":sys.exit(main())
