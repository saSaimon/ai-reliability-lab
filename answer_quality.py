"""Calibration and group-disjoint holdout QA judge comparison. Stdlib + optional local Ollama."""
import argparse,csv,hashlib,json,re,statistics,time,urllib.request,urllib.error
from collections import Counter
from datetime import datetime,timezone
from pathlib import Path
ROOT=Path(__file__).resolve().parent
MANIFEST=ROOT/"fixtures/answer-quality.json";PROMPT=ROOT/"answer_judge_prompt.txt"
MANIFEST_HASH="fe8f277d3e9a96f9244b20557646601ccddd226b1ea262312c90f7ab2e91a639"
SCHEMA={"type":"object","properties":{"verdict":{"enum":["PASS","FAIL","REVIEW"]},"reason":{"type":"string"}},"required":["verdict","reason"],"additionalProperties":False}
OPTIONS={"temperature":0,"seed":42,"num_predict":100,"num_ctx":2048}
HOST="http://127.0.0.1:11434"
def api(path,payload=None):
    req=urllib.request.Request(HOST+path,data=json.dumps(payload).encode() if payload is not None else None,headers={"Content-Type":"application/json"})
    with urllib.request.urlopen(req,timeout=20) as resp:return json.loads(resp.read())
def tokens(text):return re.findall(r"\b\w+\b",text.casefold())
def rouge(a,b):
    x,y=Counter(tokens(a)),Counter(tokens(b));overlap=sum((x&y).values())
    return 2*overlap/(sum(x.values())+sum(y.values())) if overlap else 0.0
def metrics(rows,method):
    count=Counter((r["gold"],r[method]["verdict"]) for r in rows)
    n=len(rows);fp=count["FAIL","PASS"];ff=count["PASS","FAIL"];correct=count["PASS","PASS"]+count["FAIL","FAIL"]
    reviews=sum(count[g,"REVIEW"] for g in ("PASS","FAIL"));errors=sum(count[g,"ERROR"] for g in ("PASS","FAIL"));notrun=sum(count[g,"NOT_RUN"] for g in ("PASS","FAIL"))
    decided=n-reviews-errors-notrun
    return {"scheduled":n,"decided":decided,"coverage":decided/n,"agreement_decided":correct/decided if decided else None,"agreement_all":correct/n,"correct_decisions":correct,"false_pass":fp,"false_fail":ff,"review":reviews,"error":errors,"not_run":notrun,"gold_pass":sum(r["gold"]=="PASS" for r in rows),"gold_fail":sum(r["gold"]=="FAIL" for r in rows)}
def judge(model,c):
    data={k:c[k] for k in ("prompt","policy","reference","candidate")}
    start=time.perf_counter()
    try:
        x=api("/api/generate",{"model":model,"prompt":PROMPT.read_text()+"\nInput JSON:\n"+json.dumps(data,ensure_ascii=False),"format":SCHEMA,"stream":False,"options":OPTIONS,"keep_alive":"3m"})
        raw=x["response"];parsed=json.loads(raw)
        if not isinstance(parsed,dict) or set(parsed)!={"verdict","reason"} or parsed["verdict"] not in ("PASS","FAIL","REVIEW") or not isinstance(parsed["reason"],str):raise ValueError("invalid contract")
        return {**parsed,"raw":raw,"latency_ms":round((time.perf_counter()-start)*1000,2)}
    except (OSError,ValueError,KeyError,urllib.error.URLError) as e:
        return {"verdict":"ERROR","reason":type(e).__name__,"raw":locals().get("raw"),"latency_ms":round((time.perf_counter()-start)*1000,2)}
def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--output",type=Path,default=ROOT/"runs/answer-quality")
    p.add_argument("--judge",default=None,help="Already installed local model");p.add_argument("--max-seconds",type=int,default=180);a=p.parse_args()
    assert hashlib.sha256(MANIFEST.read_bytes()).hexdigest()==MANIFEST_HASH
    cases=json.loads(MANIFEST.read_text())["cases"];cal=[c for c in cases if c["split"]=="calibration"];hold=[c for c in cases if c["split"]=="holdout"]
    assert len(cal)==72 and len(hold)==144 and {c["group"] for c in cal}.isdisjoint({c["group"] for c in hold})
    # Threshold search is explicitly limited to calibration groups. Tie-break on fewer false passes.
    cal_scores=[(rouge(c["reference"],c["candidate"]),c["gold"]) for c in cal]
    scores=[]
    for i in range(1,20):
        t=i/20
        correct=sum(("PASS" if value>=t else "FAIL")==gold for value,gold in cal_scores)
        fp=sum(value>=t and gold=="FAIL" for value,gold in cal_scores)
        scores.append((correct,-fp,t))
    _,_,threshold=max(scores)
    # Fixed review band selected by rule before holdout, not tuned on holdout results.
    band=.10
    modelmeta={"requested":a.judge,"status":"not requested"}
    start=time.monotonic();rows=[]
    if a.judge:
        try:
            version=api("/api/version")["version"];tags={x["name"]:x["digest"] for x in api("/api/tags")["models"]}
            if a.judge in tags:
                modelmeta={"requested":a.judge,"status":"ready","digest":tags[a.judge],"ollama_version":version,"options":OPTIONS}
                api("/api/generate",{"model":a.judge,"prompt":"Reply OK","stream":False,"options":OPTIONS,"keep_alive":"3m"})
            else:modelmeta["status"]="not installed"
        except (OSError,ValueError,KeyError,urllib.error.URLError) as e:modelmeta["status"]="unavailable: "+type(e).__name__
    for c in cases:
        value=rouge(c["reference"],c["candidate"])
        fixed="PASS" if value>=.70 else "FAIL"
        calibrated="PASS" if value>=threshold else "FAIL"
        selective="REVIEW" if abs(value-threshold)<band else calibrated
        j=judge(a.judge,c) if modelmeta["status"]=="ready" and time.monotonic()-start<a.max_seconds else {"verdict":"NOT_RUN","reason":"local judge unavailable or bounded time"}
        r={**c,"rouge1_f1":round(value,6),"fixed_lexical":{"verdict":fixed},"calibrated_lexical":{"verdict":calibrated},"selective_lexical":{"verdict":selective},"local_judge":j}
        rows.append(r)
        if a.judge:print(c["id"],j["verdict"],flush=True)
    methods=("fixed_lexical","calibrated_lexical","selective_lexical","local_judge")
    summary={"timestamp_utc":datetime.now(timezone.utc).isoformat(),"provenance":"Assistant-authored independent gold labels; no human review claim; group-disjoint frozen holdout.","unique_cases":len(rows),"calibration_groups":8,"holdout_groups":16,"manifest_sha256":MANIFEST_HASH,"judge_prompt_sha256":hashlib.sha256(PROMPT.read_bytes()).hexdigest(),"lexical_protocol":"ROUGE-1 F1 unigram overlap; fixed .70 threshold; calibrated grid .05-.95 on calibration only; tie-break fewer false passes then higher threshold","calibrated_threshold":threshold,"selective_review_band":band,"calibration_threshold_grid":[{"threshold":t,"correct":c,"false_pass":-fp} for c,fp,t in scores],"judge":modelmeta,"metrics":{split:{m:metrics([r for r in rows if r["split"]==split],m) for m in methods} for split in ("calibration","holdout")},"elapsed_seconds":round(time.monotonic()-start,2),"interpretation":"Agreement with authored gold, not model factual accuracy. REVIEW is unresolved and reduces coverage. Holdout not used for selection; no new judge prompt tuning after observing results."}
    a.output.mkdir(parents=True,exist_ok=True);(a.output/"summary.json").write_text(json.dumps(summary,indent=2)+"\n");(a.output/"results.json").write_text(json.dumps({"summary":summary,"cases":rows},indent=2,ensure_ascii=False)+"\n")
    with (a.output/"results.csv").open("w",encoding="utf-8-sig",newline="") as f:
        w=csv.writer(f);keys=["id","group","split","prompt","policy","reference","candidate","gold","gold_reason","rouge1_f1",*methods];w.writerow(keys)
        for r in rows:w.writerow([json.dumps(r[k],ensure_ascii=False) if k in methods else r[k] for k in keys])
    print(json.dumps(summary,indent=2));return 0
if __name__=="__main__":raise SystemExit(main())
