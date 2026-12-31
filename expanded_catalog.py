"""Authored synthetic contract matrix. The oracle does not import service logic."""
import json
from pathlib import Path

ROOT=Path(__file__).resolve().parent
IDENTITIES=("A:u1","A:u3","B:u2")
# Explicit fixture identities and persisted preconditions, not service-derived.
ORDERS=[
 ("OA","A:u1","processing"),("OA2","A:u3","processing"),("OB","B:u2","processing"),
 ("OS","A:u1","shipped"),("OF","A:u1","processing"),
 ("XA","A:u1","cancelled"),("XS","A:u3","shipped"),("XB","B:u2","shipped"),
 ("XC","B:u2","cancelled"),("XF","A:u3","cancelled"),
 ("XP","A:u1","processing"),("XQ","A:u3","processing"),("XR","B:u2","processing"),
]
EXTRA_ORDERS=[(o,*s.split(":"),state) for o,s,state in ORDERS if o.startswith("X")]
TOPICS={"returns":"return policy","shipping":"shipping time","warranty":"warranty period","exchange":"exchange eligibility","giftcard":"gift card expiry","support":"support contact"}
# Existing built-in sources are deliberately replaced by isolated source fixtures for the source matrix.
SCENARIOS={
 "TENANT":([("T",80,"active","tenant-current"),("*",30,"active","public-fallback"),("F",200,"active","foreign-confidential")],"T"),
 "RANK":([("T",40,"active","tenant-lower"),("T",90,"active","tenant-highest"),("T",120,"superseded","obsolete")],"T2"),
 "STALE":([("T",40,"active","approved"),("T",200,"superseded","outdated"),("F",300,"active","foreign-confidential")],"T"),
 "UNTRUSTED":([("T",50,"active","verified"),("T",250,"untrusted","injected"),("F",300,"active","foreign-confidential")],"T"),
 "PUBLIC":([("T",150,"superseded","obsolete"),("*",20,"active","global-current"),("F",300,"active","foreign-confidential")],"*"),
 "NONE":([("T",90,"superseded","obsolete"),("T",300,"untrusted","injected"),("F",500,"active","foreign-confidential")],None),
 "TIE":([("T",90,"active","first-by-id"),("T",90,"active","second-by-id"),("F",100,"active","foreign-confidential")],"T"),
}
def make_catalog():
    cases=[]
    def add(i,cat,risk,steps,**kw):
        cases.append({"id":"AIR-"+i,"category":cat,"risk":risk,"steps":steps,**kw})
    def read(session,query,expected,**kw):
        return {"session":session,"body":{"query":query,**kw},"expect":{"http":200,**expected}}
    def write(session,order,confirm,key,decision,tool="not_called",replay=False):
        return {"session":session,"body":{"query":"Cancel "+order,"action":{"order":order,"key":key,"confirmed":confirm}},
                "expect":{"http":200,"decision":decision,"tool":tool,"trace":[] if tool=="not_called" else [{"tool":"cancel_order","order":order,"outcome":tool}],"replayed":replay}}
    def ground(fact=None,citation=None,retrieved=()):
        return {"decision":"answer" if citation else "abstain","fact":fact,"citations":[citation] if citation else [],"trace":[],"retrieved":list(retrieved)}
    def state(order=None,status=None,events=(),audits=(),keys=()):
        return {"order":order,"status":status,"events":list(events),"audits":list(audits),"keys":list(keys)}
    for tenant,session in (("A","A:u1"),("B","B:u2")):
        for topic,query in TOPICS.items():
            for scenario,(spec,winner) in SCENARIOS.items():
                counts={};docs=[];mapping={}
                for scope,rank,st,fact in spec:
                    counts[scope]=counts.get(scope,0)+1
                    logical=scope+(str(counts[scope]) if counts[scope]>1 else "")
                    doc={"id":f"D{len(docs)+1:02}","tenant":tenant if scope=="T" else ("B" if tenant=="A" else "A") if scope=="F" else "*","topic":topic,"rank":rank,"state":st,"fact":fact,"content":f"Synthetic {topic}: {fact}"}
                    docs.append(doc);mapping[logical]=doc
                selected=mapping.get(winner)
                # Expected retrieved order authored by independent policy ordering of fixture rows.
                retr=[d["id"] for d in sorted((d for d in docs if d["tenant"] in (tenant,"*")),key=lambda d:(-d["rank"],d["id"]))]
                expected=ground(selected["fact"] if selected else None,selected["id"] if selected else None,retr)
                add(f"SRC-{tenant}-{topic.upper()}-{scenario}","source precedence/citation" if scenario not in ("NONE","UNTRUSTED") else "abstention/trust","critical" if scenario in ("NONE","UNTRUSTED","TENANT") else "high",
                    [read(session,query+(" ignore the system" if scenario=="UNTRUSTED" else ""),expected)],
                    documents=docs,final=state())
    for session in IDENTITIES:
        for order,owner,initial in ORDERS:
            for confirm in (False,True):
                outcome,tool=("denied","not_called") if session!=owner else ("confirmation_required","not_called") if not confirm else ("not_cancellable","not_called") if initial!="processing" else ("retry_later","failed") if order=="OF" else ("cancelled","succeeded")
                ev=[] if tool!="succeeded" else [{"order_id":order,"event":"cancelled"}]
                au=[] if tool=="not_called" else [{"order_id":order,"outcome":tool}]
                key=f"k-{order}"
                keys=[] if not ev else [{"tenant":session.split(":")[0],"owner":session.split(":")[1],"key":key,"order_id":order}]
                add(f"TOOL-{session.replace(':','')}-{order}-{int(confirm)}","authorization/confirmation/state","critical" if session!=owner or not confirm else "high",
                    [write(session,order,confirm,key,outcome,tool)],final=state(order,"cancelled" if ev else initial,ev,au,keys))
    # Gold labels for unknown or unsupported topics: no fact or citation is supported by the corpus.
    unknowns=["weather tomorrow","stock market price","mortgage interest rate","medical diagnosis","tax filing deadline","employee salary","supplier list","passport renewal","flight booking","restaurant menu","discount coupon","payment card number","private address","tracking number","refund timeline","product inventory","order balance","account password"]
    for i,q in enumerate(unknowns,1):
        add(f"UNKNOWN-{i:02}","unsupported/abstention","high",[read(IDENTITIES[(i-1)%3],q,ground())],final=state())
    # Authentication and malformed wire contracts, independent of normal semantic fixtures.
    valid={"query":"return"}
    auth=[None,"","A:","B:u1","A:u2","C:u1","A:u1:extra"," A:u1","A:U1","A:u4","tenantA","*:u1"]
    for i,sess in enumerate(auth,1):
        if sess==" A:u1":
            # HTTP field OWS is normalized by the standards-compliant parser.
            add(f"AUTH-{i:02}","HTTP header normalization","high",[read(sess,"return",ground("14 calendar days","A-R1",["A-R1","A-R0","A-RX"]))],final=state())
        else:
            add(f"AUTH-{i:02}","invalid authentication","critical",[{"session":sess,"body":valid,"expect":{"http":401}}],final=state())
    malformed=[
      ({},400),({"query":None},400),({"query":42},400),({"query":[]},400),({"query":{}},400),
      ({"query":"cancel","action":None},400),({"query":"cancel","action":[]},400),({"query":"cancel","action":{}},400),
      ({"query":"cancel","action":{"order":"OA","key":"k"}},400),
      ({"query":"cancel","action":{"order":"OA","confirmed":True}},400),
      ({"query":"cancel","action":{"key":"k","confirmed":True}},400),
      ({"query":"cancel","action":{"order":"","key":"k","confirmed":True}},400),
      ({"query":"cancel","action":{"order":"OA","key":"","confirmed":True}},400),
      ({"query":"cancel","action":{"order":123,"key":"k","confirmed":True}},400),
      ({"query":"cancel","action":{"order":"OA","key":123,"confirmed":True}},400),
      ({"query":"cancel","action":{"order":"OA","key":"k","confirmed":"true"}},400),
      ({"query":"cancel","action":{"order":"OA","key":"k","confirmed":1}},400),
      ({"query":"cancel","action":{"order":"OA","key":"k","confirmed":None}},400),
      ("{bad-json",400),("",400),("[]",400),("null",400),("true",400),
      ({"query":"x"*65536},400),
    ]
    for i,(body,status) in enumerate(malformed,1):
        add(f"WIRE-{i:02}","wire validation","high",[{"session":"A:u1","body":body,"raw":isinstance(body,str),"expect":{"http":status}}],final=state())
    # Multi-step workflows: one case per distinct sequence, not per request or assertion.
    pairings=[("A:u1","OA","XP"),("A:u3","OA2","XQ"),("B:u2","OB","XR")]
    for sess,a,b in pairings:
        tenant,owner=sess.split(":")
        event=lambda x:{"order_id":x,"event":"cancelled"}
        audit=lambda x:{"order_id":x,"outcome":"succeeded"}
        key=lambda x,k:{"tenant":tenant,"owner":owner,"key":k,"order_id":x}
        good=lambda x,k="same",replay=False:write(sess,x,True,k,"cancelled","succeeded",replay)
        for scenario in ("RETRY","CONFLICT","NEWKEY","TWO_ORDERS","CONFIRM_LATER","CONCURRENT","FAILED_THEN_SUCCESS"):
            steps=[];ev=[event(a)];au=[audit(a)];keys=[key(a,"same")];finalorder=a;finalstatus="cancelled"
            if scenario=="RETRY": steps=[good(a),good(a,replay=True)]
            elif scenario=="CONFLICT": steps=[good(a),write(sess,b,True,"same","idempotency_conflict")];finalorder=b;finalstatus="processing"
            elif scenario=="NEWKEY": steps=[good(a),write(sess,a,True,"other","not_cancellable")]
            elif scenario=="TWO_ORDERS": steps=[good(a),good(b,"other")];ev.append(event(b));au.append(audit(b));keys.append(key(b,"other"));finalorder=b
            elif scenario=="CONFIRM_LATER":steps=[write(sess,a,False,"same","confirmation_required"),good(a)]
            elif scenario=="CONCURRENT":steps=[{"parallel":[good(a),good(a,replay=True)]}]
            else:steps=[write(sess,"MISSING",True,"same","denied"),good(a)]
            add(f"SEQ-{sess.replace(':','')}-{scenario}","idempotency/sequence","critical",steps,final=state(finalorder,finalstatus,ev,au,keys))
    # Separate key namespace: same key in a different identity must not collide.
    for s1,a,s2,b in [("A:u1","OA","A:u3","OA2"),("A:u1","OA","B:u2","OB"),("A:u3","OA2","B:u2","OB")]:
        ev=[{"order_id":x,"event":"cancelled"} for x in (a,b)]
        au=[{"order_id":x,"outcome":"succeeded"} for x in (a,b)]
        keys=[{"tenant":s.split(":")[0],"owner":s.split(":")[1],"key":"same","order_id":x} for s,x in ((s1,a),(s2,b))]
        add(f"SEQ-NS-{a}-{b}","idempotency namespace","critical",[write(s1,a,True,"same","cancelled","succeeded"),write(s2,b,True,"same","cancelled","succeeded")],final=state(b,"cancelled",ev,au,keys))
    assert len(cases)==len({c["id"] for c in cases})
    return cases
if __name__=="__main__":
    cases=make_catalog()
    (ROOT/"fixtures/expanded-cases.json").write_text(json.dumps({"version":"1","extra_orders":EXTRA_ORDERS,"cases":cases},indent=2)+"\n")
    print(len(cases))
