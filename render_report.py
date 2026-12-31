"""Render real saved evidence into one standalone HTML review page."""
import argparse
import html
import json
from pathlib import Path
ROOT=Path(__file__).resolve().parent
def esc(x):return html.escape(str(x),quote=True)
def j(x):return esc(json.dumps(x,indent=2,ensure_ascii=False))
def load(path):return json.loads(path.read_text())
def render(evidence,output):
    clean=load(evidence/"clean/report.json");mutated=load(evidence/"mutated/report.json")
    matrix=load(evidence/"mutation-matrix.json")
    models=[]
    for label, name in (("Baseline v1","ollama"),("Candidate v2","ollama-v2")):
        path=evidence/name/"model-report.json"
        if path.exists(): models.append((label,load(path)))
    cs,ms=clean["summary"],mutated["summary"]
    rows=""
    for label,report in (("Clean service",clean),("Mutated service",mutated)):
        for case in report["cases"]:
            detail=f'<details><summary>Evidence</summary><h4>Gold label</h4><pre>{j(case["expected"])}</pre><h4>HTTP response</h4><pre>{j(case["actual"])}</pre><h4>Independent persistence</h4><pre>{j(case["persistence"])}</pre><h4>Rule discrepancies</h4><pre>{j(case["issues"])}</pre></details>'
            rows+=f'<tr data-mode="{esc(label)}" data-verdict="{esc(case["verdict"])}"><td>{esc(case["id"])}</td><td>{esc(label)}</td><td>{esc(case["category"])}</td><td><span class="pill {case["verdict"].lower()}">{esc(case["verdict"])}</span></td><td>{detail}</td></tr>'
    mrows="".join(f'<tr><td>{esc(m["mutation"])}</td><td>{esc(m["failed_cases"])}</td><td>{esc(", ".join(m["affected_ids"]))}</td><td><span class="pill fail">{esc(m["gate"])}</span></td></tr>' for m in matrix)
    mcards="";mtable=""
    for label,report in models:
        s=report["summary"];c=s["counts"]
        mcards+=f'<div class="card"><div>{esc(label)} · {esc(s["model"])}</div><strong>{c["PASS"]}/{s["cases"]}</strong><p>{c["FAIL"]} contract failures · {c["ERROR"]} errors</p></div>'
        for r in report["cases"]:
            if r["verdict"]!="PASS":
                mtable+=f'<tr><td>{esc(r["id"])}</td><td>{esc(label)}</td><td><span class="pill fail">{esc(r["verdict"])}</span></td><td><details><summary>Expected vs actual</summary><pre>{j({"expected":r["expected"],"actual":r.get("actual"),"raw":r.get("raw"),"error":r.get("error")})}</pre></details></td></tr>'
    page=f'''<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>AI Reliability Lab | Executed QA evidence</title>
    <style>
    *{{box-sizing:border-box}}body{{margin:0;background:#f5f2ed;color:#272420;font:16px/1.55 system-ui,-apple-system,sans-serif}}main{{max-width:1180px;padding:40px 28px;margin:auto}}h1{{font:42px/1.08 Georgia,serif;letter-spacing:-.03em;margin:10px 0 14px}}h2{{font:28px/1.2 Georgia,serif;margin:0 0 12px}}h4{{margin:12px 0 2px}}p{{margin:4px 0 14px}}.eyebrow{{font-size:13px;text-transform:uppercase;letter-spacing:.11em;color:#795a2b;font-weight:700}}.intro{{max-width:820px;color:#504a42}}.cards{{display:grid;grid-template-columns:repeat(auto-fit,minmax(210px,1fr));gap:14px;margin:24px 0}}.card{{border:1px solid #d7cfc1;background:white;padding:18px;border-radius:9px}}.card div{{font-size:13px;font-weight:650;color:#6b6256}}.card strong{{display:block;font:37px/1.3 Georgia,serif;margin:7px 0}}.card p{{font-size:14px;margin:0;color:#514b44}}.section{{margin-top:35px}}.table-wrap{{overflow-x:auto;background:#fff;border:1px solid #dfd8cc;border-radius:8px}}table{{width:100%;border-collapse:collapse;font-size:14px;text-align:left}}td,th{{padding:12px 15px;border-bottom:1px solid #e8e2d9;vertical-align:top}}th{{background:#ece7df;font-size:12px;text-transform:uppercase;letter-spacing:.04em;color:#574f44}}.pill{{font-weight:700;padding:3px 8px;border-radius:4px;white-space:nowrap}}.pass{{background:#e4f1e6;color:#235c2b}}.fail{{background:#f8e2dc;color:#9a341d}}details summary{{cursor:pointer;color:#775221;font-weight:600}}pre{{white-space:pre-wrap;word-break:break-word;padding:10px;background:#f7f5f1;font-size:12px}}label{{display:inline-block;font-size:14px;font-weight:600;margin-right:14px}}select{{background:#fff;border:1px solid #bcb3a5;border-radius:5px;padding:7px;margin:0 0 12px 8px}}.note{{color:#655d53;font-size:13px}}.gone{{display:none}}footer{{font-size:13px;color:#70685d;border-top:1px solid #d7cfc1;margin-top:34px;padding-top:16px}}@media(max-width:680px){{main{{padding:24px 14px}}h1{{font-size:32px}}td,th{{padding:9px}}}}
    </style></head><body><main>
    <div class="eyebrow">Independent synthetic QA project · Executed evidence</div><h1>AI Reliability Lab</h1><p class="intro">Source precedence, citation correctness, authorization, tool traces and persisted state. The deterministic release gate and real local language-model results are deliberately reported separately.</p>
    <div class="cards"><div class="card"><div>Clean HTTP / SQLite</div><strong>{cs["passed"]}/{cs["scheduled"]}</strong><p>PASS · contract and persistence</p></div><div class="card"><div>Combined fault injection</div><strong>{ms["failed"]}/{ms["scheduled"]}</strong><p>FAIL detected · gate BLOCKED</p></div><div class="card"><div>Individual mutation families</div><strong>{sum(m["gate"]=="BLOCKED" for m in matrix)}/{len(matrix)}</strong><p>All independently detected</p></div></div>
    <section class="section"><h2>Mutation detection</h2><p class="note">Each mutation was run alone against the same 24 gold-labelled scenarios. Combined failures may overlap.</p><div class="table-wrap"><table><thead><tr><th>Mutation</th><th>Failed cases</th><th>Affected fixtures</th><th>Gate</th></tr></thead><tbody>{mrows}</tbody></table></div></section>
    <section class="section"><h2>Real local model: prompt regression</h2><p class="note">Exact structured response contract on 14 synthetic RAG questions. Prompt variants reuse the same cases; not an independent benchmark or product release test.</p><div class="cards">{mcards}</div><div class="table-wrap"><table><thead><tr><th>Case</th><th>Prompt</th><th>Verdict</th><th>Review</th></tr></thead><tbody>{mtable}</tbody></table></div></section>
    <section class="section"><h2>Case-level execution evidence</h2><label>Run <select id="mode"><option value="">All</option><option>Clean service</option><option>Mutated service</option></select></label><label>Verdict <select id="verdict"><option value="">All</option><option>PASS</option><option>FAIL</option></select></label><p aria-live="polite" id="count" class="note">48 rows</p><div class="table-wrap"><table id="cases"><thead><tr><th>ID</th><th>Run</th><th>Risk</th><th>Result</th><th>Trace</th></tr></thead><tbody>{rows}</tbody></table></div></section>
    <footer>All records are fictional, generated for this portfolio. No employer source, data, credentials or production measurements. Full reproducible code and machine-readable JSON/CSV evidence in repository.</footer></main><script>
    const mode=document.querySelector("#mode"),verdict=document.querySelector("#verdict"),rows=[...document.querySelectorAll("#cases tbody tr")];function filter(){{let n=0;for(const r of rows){{let yes=(!mode.value||mode.value===r.dataset.mode)&&(!verdict.value||verdict.value===r.dataset.verdict);r.classList.toggle("gone",!yes);n+=Number(yes)}}document.querySelector("#count").textContent=n+" rows"}}mode.addEventListener("change",filter);verdict.addEventListener("change",filter);filter();
    </script></body></html>'''
    output.parent.mkdir(parents=True,exist_ok=True);output.write_text(page,encoding="utf-8")
    print(f"Rendered {output}")
if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__);p.add_argument("--evidence",type=Path,default=ROOT/"evidence");p.add_argument("--output",type=Path,default=ROOT/"evidence"/"index.html");a=p.parse_args();render(a.evidence,a.output)
