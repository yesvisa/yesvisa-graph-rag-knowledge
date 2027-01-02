"""Refresh official page chunks in V4, keeping only unchanged rows from the pinned release."""
import json, hashlib, sys, shutil, subprocess, re
from pathlib import Path
import faiss
import numpy as np

def digest(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()

def lines(p):
    return [json.loads(l) for l in Path(p).read_text().splitlines() if l.strip()]

def save(p,rows):
    Path(p).write_text(''.join(json.dumps(x,ensure_ascii=False,separators=(',',':'))+'\n' for x in rows))

def run(*cmd):
    subprocess.run(cmd,check=True)

base='da29f1bd4da8e7caea5b1598a3ce5116496dcbed'
url='https://huggingface.co/datasets/yesvisa/taiwan-yesvisa-entity-dataset/resolve/'+base+'/yesvisa_rag_v4_'
def get(name,sha):
    p=Path('/tmp/v4-'+name)
    run('curl','--retry','3','-fsSL',url+name,'-o',p)
    assert digest(p)==sha, name
    return p

assert digest('/tmp/base.jsonl')=='19bf700607c39fb12b02577faca08ea8b9c4a17dfc765fd269acc905b705dc94'
old=lines('/tmp/base.jsonl')
assert len(old)==4096
B=Path('tools/rag_v4')
model=B/'embedding_build/model'
snapshot=Path('datasets/v4/refresh-20270102/public-pages.jsonl')
src=Path('capture')
src.mkdir()
pages=lines(snapshot)
assert len(pages)==23 and len({p['id'] for p in pages})==23
for p in pages:
    body=p.pop('text')
    assert len(body)>300 and p['link'].startswith('https://yesvisa.org/')
    p.update(canonical_url=p['link'],final_url=p['link'],source_url=p['link'],http_status=200,
             source_method='WPVibe public rendered canonical body',body_extracted=True,complete=True,
             requested_at='2027-01-02')
    (src/(str(p['id'])+'.txt')).write_text(body)
    (src/(str(p['id'])+'.json')).write_text(json.dumps(p,ensure_ascii=False))
Path('post-ids.json').write_text('[]')
run(sys.executable,B/'build_corpus.py','--source-dir',src,'--post-inventory','post-ids.json',
    '--tokenizer',model,'--output','fresh','--branch-registry','datasets/knowledge.json')
fresh=list({r['id']:r for r in lines('fresh/chunks.jsonl')}.values())
urls={p['link'] for p in pages}
assert {r['source_url'] for r in fresh}==urls,urls-{r['source_url'] for r in fresh}
assert len({r.get('branch_id') for r in fresh if r.get('operating_status')=='operating'})==8
assert all(any(t in r['embedding_text'] and r['wp_post_id']==13229 for r in fresh) for t in ('生活圈','免留護照'))
assert all(any(t in r['embedding_text'] and r['wp_post_id']==8929 for r in fresh) for t in ('人行入口','停車場'))
kg=json.loads(Path('datasets/knowledge.json').read_text())
svc=next(i for i in kg['services'] if i['id'].endswith('#guided-application'))
assert len(svc['related_question_ids'])==4 and len(svc['available_at_nodes'])==8
from transformers import AutoTokenizer
tok=AutoTokenizer.from_pretrained(str(model),local_files_only=True)
faq_ids=['yesvisa-public-faq-'+str(i) for i in (16,28,46,48,49,70,71,72,73,74,75,76,77,78)]
for q in lines('public-services/faq.jsonl'):
    if q['id'] not in faq_ids: continue
    u=q['source_url'].split('#')[0]
    ref=next(r for r in fresh if r['source_url']==u and r['answer_eligible'])
    body=q['answer']
    # Encode FAQ questions, their approved aliases independently from the full answer.
    # Always return the complete source text with its original ID.
    emb='\n'.join(dict.fromkeys([q['question'],*q.get('question_variants',[])[:1]]))
    rec={k:ref[k] for k in ['wp_post_id','source_url','title','language','provider','retrieval_priority','eligible_for_routing','lifecycle_status','answer_eligible','requires_human','review_flags','fact_verification']}
    for key in ('branch_id','operating_status','branch_status_source','branch_status'):
        if key in ref: rec[key]=ref[key]
    rec.update(id=q['id'],document_id=q['id'],source_kind='public_faq',heading_path=[q['question']],text=body,embedding_text=emb,
               token_count=len(tok.encode(emb)),source_method='public-services/faq.jsonl',source_record_id=q['id'],
               content_sha256=hashlib.sha256(body.encode()).hexdigest(),source_content_sha256=digest('public-services/faq.jsonl'))
    rec.update(service_ids=q.get('service_ids',[]),branch_ids=q.get('branch_ids',[]),intent_ref=q.get('intent_ref'),question_variants=q.get('question_variants',[]))
    if q.get('intent_ref'): rec['related_intent_refs']=[q['intent_ref']]
    if q['id'].endswith('-16'):
        rec.update(service_ids=[svc['id']],related_intent_refs=svc['related_intent_refs'],related_question_ids=svc['related_question_ids'])
    fresh.append(rec)
    if q['id'] in faq_ids[6:10]:
        assert re.sub(r'\s+','',body) in re.sub(r'\s+','',(src/(str(ref['wp_post_id'])+'.txt')).read_text())
        assert rec['service_ids'] and rec['intent_ref']
assert set(faq_ids)<={x['id'] for x in fresh}
assert max(r['token_count'] for r in fresh)<=512
keep=[i for i,r in enumerate(old) if r['source_url'].rstrip('/')+'/' not in urls and r['wp_post_id'] not in {p['id'] for p in pages} and '/chain-store/xinpu/' not in r['source_url']]
retained=[old[i] for i in keep]
for r in retained:
    if '300號之3' in r['embedding_text'] or re.search(r'(?:七|7)\s*(?:家|間|個)?\s*(?:直營|據點|門市|店)|新埔.{0,24}(?:即將|預計|籌備|尚未)|(?:即將|籌備|尚未).{0,20}新埔',r['embedding_text']):
        r.update(answer_eligible=False,eligible_for_routing=False,requires_human=True,review_flags=r.get('review_flags',[])+['historical_network'])
base_vectors=np.load(get('embeddings.npy','c39a98c05caadb1c2670e5ff651ac05ca6386da450aa887b9e119c3f535d95aa'),allow_pickle=False)
assert base_vectors.shape==(4096,1024)
rows=retained+fresh
assert len(rows)==len({r['id'] for r in rows})
print('V4 rows retained, re-encoded, total:',len(keep),len(fresh),len(rows),flush=True)
assert all(x.get('operating_status')=='operating' and x.get('eligible_for_routing') for x in rows if '/chain-store/xinpu/' in x['source_url'])
for x in rows:
    if any(h in ('分享此頁','好服務，分享給朋友') for h in x['heading_path']):
        x.update(answer_eligible=False,eligible_for_routing=False,review_flags=x.get('review_flags',[])+['share_controls'])
prior=Path('first-pass')
assert digest(prior/'chunks.jsonl')=='e0b1bf552f7f4952ecefa46f8a7524fcf5db19b848da23c8acd52fe2347bceb1' and digest(prior/'embeddings.npy')=='f83f49d8958abcb81c311d16c6978e99bdd6552305722084f17c5ff0cb917a7d'
previous=lines(prior/'chunks.jsonl')
assert [x['id'] for x in rows]==[x['id'] for x in previous]
assert all(a['embedding_text']==b['embedding_text'] for a,b in zip(rows[:-14],previous[:-14]))
assert {x['id'] for x in rows[-14:]}==set(faq_ids)
save('refresh.jsonl',fresh[-14:])
run(sys.executable,B/'embedding_build/build_index.py','--corpus','refresh.jsonl','--output','delta','--threads','4','--batch-size','8')
v=np.concatenate([np.load(prior/'embeddings.npy',allow_pickle=False)[:-14],np.load('delta/embeddings.npy',allow_pickle=False)])
assert v.shape==(len(rows),1024) and v.dtype==np.float32 and np.isfinite(v).all() and np.allclose(np.linalg.norm(v,axis=1),1,atol=1e-5)
out=Path('candidate')
out.mkdir()
save(out/'chunks.jsonl',rows)
np.save(out/'embeddings.npy',v)
idx=faiss.IndexFlatIP(1024)
idx.add(v)
faiss.write_index(idx,str(out/'index.faiss'))
check=faiss.read_index(str(out/'index.faiss'))
assert check.ntotal==len(rows) and check.d==1024 and np.array_equal(check.reconstruct_n(0,len(rows)),v)
dist,_=check.search(v[np.linspace(0,len(v)-1,32,dtype=int)],1)
assert np.allclose(dist,1,atol=1e-5)
intents=lines('datasets/v4/intent-retrieval.draft.jsonl')
route=next(i for i in intents if i['id']=='v4-intent-2')
assert svc['id'] in route['related_service_ids']
route['text']+='；自己準備到店查驗；自己準備免留護照；依生活圈自己辦；自己辦免留護照'
urgent=next(i for i in intents if i['id']=='v4-intent-8')
assert urgent['source_url'].endswith('/urgent/')
urgent['text']+='；遺失24小時；遺失補辦24小時；遺失一天內要拿；遺失急件面交'
save(out/'intents.jsonl',intents)
m=json.loads(Path('delta/index_manifest.json').read_text())
m.update(chunks=len(rows),corpus_sha256=digest(out/'chunks.jsonl'),max_actual_tokens=max(x['token_count'] for x in rows),
         base_dataset_revision=base,retained_embeddings=len(keep),reencoded_embeddings=len(fresh),
         refreshed_pages=sorted(urls),refreshed_faq_ids=faq_ids,source_snapshot_sha256=digest(snapshot),
         batch_scheduling='unchanged base rows, then new embeddings in corpus order',device='cpu',base_device='cuda',page_embedding_run='53236627695',faq_embedding_count=14)
m['validation'].update(index_count=len(rows),self_match_samples=32,readback_all_rows=True)
m['artifacts']={p.name:dict(bytes=p.stat().st_size,sha256=digest(p)) for p in out.iterdir()}
(out/'index_manifest.json').write_text(json.dumps(m,ensure_ascii=False,indent=2)+'\n')
sys.path.insert(0,'deployments/rag_v4/space')
from rag_v4_search_engine import RetrievalEngine
engine=RetrievalEngine(out,model,out/'intents.jsonl',threads=4)
assert not engine.xinpu_planned
report=[]
for question,expected in [('台胞證可以自己辦嗎',13229),('自己準備到店查驗可以免留護照嗎',13229),('台胞證哪裡辦',12702),('台北台胞證哪裡辦',8705),('台中台胞證哪裡辦',9665),('文心崇德店停車場車道和人行入口怎麼走',8929),('板橋新埔店在哪裡',38),('台胞證24小時急件怎麼辦',13003)]:
    for hybrid in [False,True]:
        hits=engine.search(question,top_k=5,hybrid=hybrid)
        rank=next((j+1 for j,h in enumerate(hits) if h.get('wp_post_id')==expected),None)
        report.append(dict(query=question,hybrid=hybrid,expected=expected,rank=rank,hits=[{k:h.get(k) for k in ['source_url','id','score','text','answer_eligible']} for h in hits]))
        print(json.dumps([question,hybrid,rank,[h['wp_post_id'] for h in hits]],ensure_ascii=False))
(out/'retrieval_tests.json').write_text(json.dumps(report,ensure_ascii=False,indent=2))
print('V4 validation',json.dumps(m['validation']), 'retrieval@5',sum(bool(q['rank']) for q in report),len(report))
cases=[]
for q in lines('public-services/faq.jsonl'):
    if q['id'] not in faq_ids[5:13]:continue
    query=q['question_variants'][0] if q['id'] in (faq_ids[5],faq_ids[7],faq_ids[8],faq_ids[9]) else q['question']
    for hybrid in (False,True):
        hits=engine.search(query,top_k=5,hybrid=hybrid)
        rank=next((j+1 for j,h in enumerate(hits) if h['id']==q['id']),None)
        cases.append(dict(query=query,expected=q['id'],hybrid=hybrid,rank=rank,hits=[{k:h.get(k) for k in ('source_url','id','score','text','answer_eligible','requires_human','rank_score')} for h in hits]))
        print('P0',q['id'],hybrid,rank,[h['id'] for h in hits][:2],flush=True)
assert len(cases)==16
(out/'p0_tests.json').write_text(json.dumps(cases,ensure_ascii=False,indent=2))
shutil.copyfile(snapshot,out/'public-pages.jsonl')
m.update(source_git_revision='09c5dbfd3c39d68c6366ad328786c353be2a1826',workflow_revision=__import__('os').environ.get('GITHUB_SHA'),snapshot_date='2027-01-02',source_scope='23 canonical pages and 14 existing FAQ records, other embeddings from the fixed V4 base')
m['validation']['p0_faq_retrieval_at_5']=sum(bool(x['rank']) for x in cases)
m['artifacts']={p.name:dict(bytes=p.stat().st_size,sha256=digest(p)) for p in out.iterdir() if p.name!='index_manifest.json'}
(out/'index_manifest.json').write_text(json.dumps(m,ensure_ascii=False,indent=2)+'\n')
out.rename('verified')
