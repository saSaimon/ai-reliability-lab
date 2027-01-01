"""Check full manifest IDs, group split isolation, metrics, and model evidence."""
import argparse,hashlib,json
from pathlib import Path
from answer_quality import metrics,MANIFEST,PROMPT
ROOT=Path(__file__).resolve().parent
def verify(e):
 d=json.loads((e/"results.json").read_text());s=d["summary"];rows=d["cases"];gold=json.loads(MANIFEST.read_text())["cases"]
 assert len(rows)==len(gold)==216 and {r["id"] for r in rows}=={r["id"] for r in gold}
 assert hashlib.sha256(MANIFEST.read_bytes()).hexdigest()==s["manifest_sha256"]
 assert hashlib.sha256(PROMPT.read_bytes()).hexdigest()==s["judge_prompt_sha256"]
 actual={r["id"]:r for r in rows}
 for c in gold:
    assert all(actual[c["id"]][k]==v for k,v in c.items())
 assert {r["group"] for r in rows if r["split"]=="calibration"}.isdisjoint({r["group"] for r in rows if r["split"]=="holdout"})
 for split,methods in s["metrics"].items():
    for m,want in methods.items():assert metrics([r for r in rows if r["split"]==split],m)==want
 actual_judgments=[r for r in rows if r["local_judge"]["verdict"] not in ("NOT_RUN","ERROR")]
 assert all(isinstance(r["local_judge"]["raw"],str) for r in actual_judgments)
 return {"unique_cases":216,"calibration":72,"holdout":144,"case_ids_exact":True,"group_disjoint":True,"metrics_recomputed":True,"actual_local_judgments":len(actual_judgments)}
if __name__=="__main__":
 p=argparse.ArgumentParser();p.add_argument("--evidence",type=Path,default=ROOT/"evidence/answer-quality");args=p.parse_args();print(json.dumps(verify(args.evidence),indent=2))
