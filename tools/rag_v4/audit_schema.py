import os
import datetime as dt
import json
from collections import defaultdict
from pathlib import Path
from urllib.parse import unquote

BASE=Path(os.environ.get('YESVISA_RAG_EXTRACT_DIR', str(Path.cwd()/'yesvisa_rag_work'/'wp_extract')))
BASE.mkdir(parents=True,exist_ok=True)
def norm(url):return unquote((url or '').split('#')[0]).rstrip('/')
def walk(obj):
    if isinstance(obj,dict):
        yield obj
        for v in obj.values():yield from walk(v)
    elif isinstance(obj,list):
        for v in obj:yield from walk(v)

service_nodes=defaultdict(list)
per_page=[]
for path in (BASE/'public').glob('*.json'):
    d=json.loads(path.read_text())
    if not d.get('body_extracted'):continue
    source=d.get('canonical_url') or d['source_url']
    nodes=[]
    for n in walk(d.get('jsonld',[])):
        typ=n.get('@type')
        types=typ if isinstance(typ,list) else [typ]
        if 'Service' in types and n.get('@id'):
            owned=norm(n['@id'])==norm(source)
            rec={'page_id':d['id'],'source_url':source,'owns_service':owned,'source_date_modified':d.get('date_modified',[]),'node':n}
            service_nodes[n['@id']].append(rec)
            nodes.append({'id':n['@id'],'owns_service':owned,'name':n.get('name')})
    per_page.append({'page_id':d['id'],'source_url':source,'parsed_jsonld_blocks':len(d.get('jsonld',[])),'declared_jsonld_blocks':d.get('jsonld_count'),'services':nodes})

out={'audited_at':dt.datetime.now(dt.timezone.utc).isoformat(),'page_count':len(per_page),'service_id_count':len(service_nodes),'semantics':'Actual schema.org Service nodes observed in fetched public HTML, not inferred from search keywords. A page may legitimately be a WebPage/FAQPage without a Service node. Prefer the canonical owning page if its facts are consistent and reviewed.','services':[{'id':id,'observations':records} for id,records in sorted(service_nodes.items())],'pages':sorted(per_page,key=lambda x:x['page_id'])}
(BASE/'schema-services.json').write_text(json.dumps(out,ensure_ascii=False,indent=2))
print(json.dumps({'page_count':len(per_page),'service_id_count':len(service_nodes),'owner_service_ids':[id for id,rs in service_nodes.items() if any(r['owns_service'] for r in rs)]},ensure_ascii=False))
