"""Exercise the actual hybrid ranker with deterministic test scores, no model API."""
import json, threading
from collections import defaultdict
from pathlib import Path
from types import SimpleNamespace
import numpy as np
import search
tc=search._TC_CITY
root=Path(__file__).resolve().parents[3]
f=root/'datasets/v4/intent-retrieval.draft.jsonl'
def check(code):
    router=code.IntentRouter(f)
    kg=json.loads((root/'datasets/knowledge.json').read_text())
    cases=[(d['district'][3:],d['source_url'].split('/')[-2].removesuffix('-district'),None,None,None) for n in kg['district_routing'] if n['node_key'] in {'Node_05','Node_06'} for d in n['district_routes']]
    assert len(cases)==29 and len({r[1] for r in cases})==27
    tests=[]
    for d,slug,*_ in cases:
        for prompt in ['臺中市'+d+'附近辦台胞證有推薦的嗎？','住台中'+d+'，台胞證哪裡辦？','台中市'+d+'附近哪裡可以辦台胞證？','台中市'+d+'週日想辦台胞證，附近哪裡辦？']:
            tests.append((prompt,tc+slug+'-district/'))
    for prompt in ['台中附近辦台胞證有推薦的嗎？','臺中市台胞證代辦推薦']:
        tests.append((prompt,tc))
    for prompt in ['南屯區附近台胞證哪裡辦','南屯台胞證代辦推薦']:
        tests.append((prompt,tc+'nantun-district/'))
    negatives=['台北大安區台胞證代辦推薦','大安區台胞證哪裡辦','北區週日想去辦台胞證，附近哪裡辦','附近辦台胞證有推薦的嗎','台中南屯台胞證急件費用','台中南屯越南簽證推薦','台北到台中北屯辦台胞證哪裡辦','台中西區的台胞證申請文件','台中南屯、北屯哪裡辦台胞證','台中南屯台胞證跨區取件附近門市','新北板橋附近辦台胞證','台中西區週五辦台胞證週六哪裡取件','台南中西區台胞證代辦','桃園附近台胞證哪裡辦','台中南屯週日辦護照推薦','台中北屯台胞證代辦24小時取件','大肚子孕婦附近哪裡辦台胞證','大里路附近台胞證代辦推薦','龍井茶專賣店附近台胞證代辦推薦']
    for q in negatives: assert code.taichung_guide(q) is None, q
    pages=sorted(set([url for _,url in tests]+[code._TC_SUNDAY]+[url for _,url in router.routes]))
    e=code.RetrievalEngine.__new__(code.RetrievalEngine)
    e.rows=[dict(id=str(i),answer_eligible=True,source_url=u,text='旅客比較門市與交通資訊。'*8,heading_path=[]) for i,u in enumerate(pages)]
    e.url_rows=defaultdict(list)
    for i,url in enumerate(pages):e.url_rows[url].append(i)
    e.router=router;e.lexical=code.BigramBM25(e.rows);e.min_dense_score=.5;e.lock=threading.Lock();e.xinpu_planned=True
    e.model=SimpleNamespace(tokenizer=lambda *a,**kw:{'input_ids':[1]},max_seq_length=256,encode=lambda *a,**kw:np.ones((1,1024)))
    e.index=SimpleNamespace(ntotal=len(pages),search=lambda q,n: (np.full((1,n),.8),np.arange(n).reshape(1,n)))
    for q,u in tests:
        v=e.search(q)
        assert v[0]['intent_route']==u and v[0]['source_url']==u, (q,u,v[0]['intent_route'],v[0]['source_url'])
        if '週日' in q:assert code._TC_SUNDAY in [h['source_url'] for h in v]
    q=tests[0][0];url=tests[0][1];idx=pages.index(url)
    e.rows[idx]['answer_eligible']=False
    assert url not in [v['source_url'] for v in e.search(q)] and e.search(q)[0]['intent_route']!=url
    e.rows[idx]['answer_eligible']=True
    e.min_dense_score=.95
    assert not e.search(q)[0]['answer_eligible']
    assert e.search(q,hybrid=False)[0]['intent_route']==None
    assert all(v['requires_human'] for v in e.search('台中南屯台胞證週五辦，週六能取件嗎？'))
    return {'district_queries':116,'extra_positive':len(tests)-116,'negative':len(negatives),'guardrails':4,'method':'offline fixture scores; V4 router, eligibility and hybrid scoring code; no live inference'}
if __name__=='__main__': print(json.dumps(check(search),ensure_ascii=False))
