"""Read-only release checks, public YesVisa artifacts and public retrieval endpoints only."""
import hashlib,json,sys,time,urllib.request as u
from pathlib import Path
base=Path(__file__).parent
cfg=json.loads((base/'candidate.json').read_text())
old=json.loads((base/'rollback.json').read_text())
revision=cfg['dataset_revision']
hub='https://huggingface.co/'
space='https://yesvisa-yesvisa-gemini-rag.hf.space'
def fetch(url,body=None):
    req=u.Request(url,data=None if body is None else json.dumps(body).encode(),headers={'Content-Type':'application/json','User-Agent':'YesVisa-RAG-V4-validation'})
    with u.urlopen(req,timeout=150) as resp:
        return resp.read()
def call(name,**args):
    root=space+'/gradio_api/call/'
    event=json.loads(fetch(root+'v2/'+name,args))['event_id']
    stream=fetch(root+name+'/'+event).decode()
    for block in stream.split('\n\n'):
        if 'event: complete' in block:
            item=json.loads(next(i[5:] for i in block.splitlines() if i.startswith('data:')))
            return item[0] if isinstance(item,list) else item
    raise ValueError('No complete response')
def data(release):
    assert release['dataset_repo']=='yesvisa/taiwan-yesvisa-entity-dataset'
    result={}
    for local,entry in release['files'].items():
        url=hub+'datasets/'+release['dataset_repo']+'/resolve/'+release['dataset_revision']+'/'+entry['remote_name']
        blob=fetch(url)
        assert hashlib.sha256(blob).hexdigest()==entry['sha256'],local
        result[local]=blob
        print(release['dataset_revision'][:8],local,len(blob),'SHA-256 OK')
    return result
if sys.argv[1]=='check':
    assert json.loads(fetch(hub+'spaces/yesvisa/yesvisa-gemini-rag/raw/dbbef2a3bd6b9604bfcf29df3bdb675752aa4533/rag_v4_release.json'))==old
    data(old)
    data(cfg)
    print('rollback and candidate artifacts verified')
    sys.exit()
for i in range(45):
    try:
        state=call('rag_v4_status')
        print('runtime',state.get('dataset_revision'),state.get('status'))
        if state.get('dataset_revision')==revision:break
    except Exception as exc:
        print('warming',type(exc).__name__)
    time.sleep(12)
else:raise RuntimeError('new runtime not available')
assert json.loads(fetch(space+'/healthz'))['status']=='ok'
assets=data(cfg)
m=json.loads(assets['index_manifest.json'])
rows={r['id']:r for r in map(json.loads,assets['chunks.jsonl'].splitlines())}
assert len(rows)==m['chunks']
report=[]
for k in range(70,79):
    target='yesvisa-public-faq-'+str(k)
    expected=rows[target]
    q=expected['heading_path'][0]
    if k in [70,72,73,74]:q=expected['question_variants'][0]
    for attempt in range(3):
        try:
            result=call('rag_v4_search',question=q,top_k=5)
            if result.get('status')=='ready':break
        except Exception as e:print('search waiting',type(e).__name__)
        time.sleep(8)
    else:raise RuntimeError('not ready')
    assert result['dataset_revision']==revision and result['index_chunks']==len(rows)
    assert result['corpus_sha256']==m['corpus_sha256'] and result['model_revision']==m['model_revision']
    hits=result['hits']
    assert hits and all(h['text']==rows[h['id']]['text'] for h in hits)
    rank=next((i+1 for i,h in enumerate(hits) if h['id']==target and h['answer_eligible']),None)
    print(k,rank,hits[0]['id'],hits[0]['text'][:80])
    report.append(dict(query=q,expected=target,rank=rank,hits=[{key:h.get(key) for key in ('id','text','score','source_url','answer_eligible','query_review_reason','operating_status')} for h in hits]))
state=call('rag_v4_status')
assert state['dataset_revision']==revision and state['ready'] and state['index_chunks']==len(rows)
print('live',state)
Path('live.json').write_text(json.dumps(dict(state=state,tests=report),ensure_ascii=False,indent=2))
with open(__import__('os').environ['GITHUB_STEP_SUMMARY'],'a') as f:
    print('RAG V4 • '+revision+' • '+str(len(rows))+' vectors\n\n|FAQ|問題|前五名位置|首筆|\n|---|---|---|---|',file=f)
    for r in report:print('|',r['expected'],'|',r['query'],'|',r['rank'],'|',r['hits'][0]['id'],'|',file=f)
