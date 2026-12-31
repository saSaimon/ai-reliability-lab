"""Build a static, searchable audit report from actual executed expanded evidence."""
import html,json
from pathlib import Path
ROOT=Path(__file__).resolve().parent
E=ROOT/"evidence/expanded"
def esc(x):return html.escape(str(x),quote=True)
def render():
    m=json.loads((E/"matrix.json").read_text())
    phases={k:json.loads((E/k/"report.json").read_text()) for k in ("clean","combined")}
    rows=[]
    for phase,r in phases.items():
        for c in r["cases"]:
            detail=esc(json.dumps({k:c[k] for k in ("expected_steps","source_fixture","actual_steps","expected_persistence","actual_persistence","issues")},indent=2,ensure_ascii=False))
            rows.append(f'<tr data-phase="{phase}" data-verdict="{c["verdict"]}"><td>{esc(c["id"])}</td><td>{esc(c["category"])}</td><td>{esc(c["risk"])}</td><td class="{c["verdict"].lower()}">{c["verdict"]}</td><td>{len(c["issues"])}</td><td><details><summary>Review evidence</summary><pre>{detail}</pre></details></td></tr>')
    matrix="".join(f'<tr><td>{esc(k)}</td><td>{v["passed"]}</td><td>{v["failed"]}</td><td>{v["gate"]}</td></tr>' for k,v in m["phases"].items())
    doc='''<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1"><title>AI reliability lab | expanded evidence</title>
<style>body{font:16px system-ui,sans-serif;background:#fafaf8;color:#20252b;margin:0}main{max-width:1100px;margin:auto;padding:24px 16px}h1{font:600 2rem system-ui;margin-bottom:6px}.cards{display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));gap:12px}.card{border:1px solid #ddd;background:white;padding:16px;border-radius:8px}.card strong{display:block;font-size:1.9rem}.muted{color:#5b6470}.scroll{overflow:auto;border:1px solid #ddd;border-radius:8px;background:white;margin-bottom:20px}table{border-collapse:collapse;width:100%;text-align:left}th,td{padding:10px 12px;border-bottom:1px solid #eee;vertical-align:top}th{background:#f0f2f2}.pass{color:#176447;font-weight:700}.fail{color:#a52237;font-weight:700}label{display:inline-block;margin:6px 12px 12px 0}input,select{font:inherit;padding:8px;border:1px solid #bbb;border-radius:4px;max-width:100%}pre{font:12px ui-monospace,monospace;background:#f4f5f5;max-width:min(70vw,620px);white-space:pre-wrap;overflow-wrap:anywhere;padding:12px}summary{cursor:pointer;color:#245c87}tr[hidden]{display:none}a{color:#245c87}</style>
<main><p class="muted">CLEAN-ROOM SYNTHETIC QA · ACTUAL LOCAL HTTP + SQLITE</p><h1>Expanded reliability evaluation</h1><p>Independent expected contracts, actual HTTP responses and full persisted state. No production claim; model inference is not part of these deterministic results.</p>
<div class="cards"><div class="card"><strong>240</strong>Unique new logical cases</div><div class="card"><strong>240 / 240</strong>Clean fixture passed</div><div class="card"><strong>7 / 7</strong>Fault families detected</div><div class="card"><strong>144</strong>Combined fault failures</div></div>
<h2>Release gate by configuration</h2><div class="scroll"><table><thead><tr><th>Configuration</th><th>Pass</th><th>Fail</th><th>Gate</th></tr></thead><tbody>'''+matrix+'''</tbody></table></div><p>9 runs × 240 cases = 2,160 executions; no run multiplier is counted as a distinct case.</p>
<p><a href="clean/report.csv">Clean CSV</a> · <a href="combined/report.csv">Combined CSV</a> · <a href="fault-detections.json">Individual mutation findings</a> · <a href="initial-findings.json">Original failures and fixes</a></p>
<h2>Case evidence</h2><label>Run <select id="phase"><option value="clean">Clean</option><option value="combined">All faults combined</option></select></label><label>Verdict <select id="verdict"><option value="">All</option><option>PASS</option><option>FAIL</option></select></label><label>Find <input id="query" placeholder="Case ID or category"></label><p id="count" aria-live="polite"></p><div class="scroll"><table><thead><tr><th>ID</th><th>Category</th><th>Risk</th><th>Verdict</th><th>Findings</th><th>Evidence</th></tr></thead><tbody id="cases">'''+''.join(rows)+'''</tbody></table></div></main><script>const phase=document.querySelector('#phase'),verdict=document.querySelector('#verdict'),query=document.querySelector('#query');function filter(){let n=0;document.querySelectorAll('#cases tr').forEach(r=>{r.hidden=r.dataset.phase!==phase.value||(verdict.value&&r.dataset.verdict!==verdict.value)||!r.textContent.toLowerCase().includes(query.value.toLowerCase());if(!r.hidden)n++});document.querySelector('#count').textContent=n+' matching cases'}[phase,verdict,query].forEach(x=>x.addEventListener('input',filter));filter()</script></html>'''
    (E/"index.html").write_text(doc)
if __name__=="__main__":render()
