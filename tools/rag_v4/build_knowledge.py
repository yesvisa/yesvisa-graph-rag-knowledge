import os
import copy
import datetime as dt
import hashlib
import json
import re
from collections import defaultdict
from pathlib import Path
from urllib.parse import unquote
from branch_registry import BranchRegistry

BASE=Path(os.environ.get('YESVISA_RAG_EXTRACT_DIR', str(Path.cwd()/'yesvisa_rag_work'/'wp_extract')))
BASE.mkdir(parents=True,exist_ok=True)
REPO=Path(os.environ.get('YESVISA_REPO_DIR',str(Path(__file__).resolve().parents[2])))
LEGACY=json.loads((REPO/'datasets/entity_registry.json').read_text())
DRAFT=json.loads((REPO/'datasets/v4/entity-registry.draft.json').read_text())
PAGES=json.loads((BASE/'crawl-manifest.json').read_text())['pages']
NOW=dt.datetime.now(dt.timezone.utc).isoformat()
ORG='https://yesvisa.org/#organization'
BRANCH_REGISTRY=BranchRegistry()
BRANCHES=list(BRANCH_REGISTRY.records)
if not {b['id'] for b in LEGACY['branches']}.issubset(BRANCHES):
    raise ValueError('Current branch registry must preserve existing branch IDs')

def norm(u):return unquote((u or '').split('#')[0]).rstrip('/')
def types(o):
    t=o.get('@type',[])
    return [t] if isinstance(t,str) else t
def walk(o):
    if isinstance(o,dict):
        yield o
        for v in o.values():yield from walk(v)
    elif isinstance(o,list):
        for v in o:yield from walk(v)
def compact(o):return json.dumps(o,ensure_ascii=False,sort_keys=True,separators=(',',':'))
def addrnorm(t):return re.sub(r'[,，\s]','',t.replace('台','臺').replace('2段','二段'))
def bing_values(n):
    return [str(p['value']) for p in n.get('identifier',[]) if isinstance(p,dict) and 'bing' in str(p.get('propertyID','')).lower() and 'value' in p]

obs=defaultdict(list)
page_by_url={norm(d.get('canonical_url') or d['final_url']):d for d in PAGES}
for page in PAGES:
    canonical=page.get('canonical_url') or page['final_url']
    text=(BASE/page['body_text_file']).read_text()
    for order,node in enumerate(walk(page.get('jsonld',[]))):
        if node.get('@id') and node.get('@type'):
            obs[node['@id']].append({'page_id':page['id'],'source_url':canonical,'requested_url':page['source_url'],'date_modified':page.get('date_modified',[]),'retrieved_at':page['requested_at'],'owns_node':norm(node['@id'])==norm(canonical),'native_canonical_request':norm(page['source_url'])==norm(canonical),'noindex':any('noindex' in r.lower() for r in page.get('robots',[])),'node':node,'node_order':order,'body_text':text,'_capture':page})

def rank(o,kind):
    n=o['node']
    basic=(o['owns_node'],o['native_canonical_request'],not o['noindex'])
    if kind=='branch':
        street=(n.get('address') or {}).get('streetAddress','') if isinstance(n.get('address'),dict) else ''
        match=bool(street and addrnorm(street) in addrnorm(o['body_text']))
        return basic+(match,bool(bing_values(n)),bool(n.get('telephone')),len(n),len(compact(n)))
    return basic+(bool(n.get('name')),len(n),len(compact(n)))

def select(id,kind):
    candidates=obs[id]
    if kind=='branch' and BRANCH_REGISTRY.status(id)=='operating':
        verified=[o for o in candidates if o['owns_node'] and o['native_canonical_request'] and not o['noindex'] and not BRANCH_REGISTRY.source_checks(id,o['_capture'])]
        if verified:candidates=verified
    return max(candidates,key=lambda o:rank(o,kind))
def source(o):
    return {k:o[k] for k in ['page_id','source_url','requested_url','date_modified','retrieved_at','owns_node','native_canonical_request','noindex']}

selected={ORG:select(ORG,'org')}
selected.update({id:select(id,'branch') for id in BRANCHES if obs[id]})
service_ids=sorted(id for id,rs in obs.items() if any('Service' in types(o['node']) for o in rs))
for id in service_ids:
    candidates=[o for o in obs[id] if 'Service' in types(o['node'])]
    selected[id]=max(candidates,key=lambda o:rank(o,'service'))

duplicate_audit=[]
fields=['name','provider','address','telephone','geo','openingHoursSpecification','offers','description']
for id,o in selected.items():
    rs=[r for r in obs[id] if r['owns_node'] and r['native_canonical_request']]
    unique={compact(r['node']):r for r in rs}
    if len(unique)<2:continue
    field_conflicts={}
    for key in fields:
        vals={compact(r['node'][key]):r['node'][key] for r in unique.values() if key in r['node']}
        if len(vals)>1:field_conflicts[key]=list(vals.values())
    if field_conflicts:
        duplicate_audit.append({'id':id,'source_url':o['source_url'],'selected_node_sha256':hashlib.sha256(compact(o['node']).encode()).hexdigest(),'selected_source':source(o),'resolution':'Canonical owning page preferred. Branch address fields prefer an observed schema node whose street address matches the visible canonical body; otherwise retain most complete observed node and preserve differences for review. No source site was edited.','field_differences':field_conflicts,'observed_nodes':[r['node'] for r in unique.values()]})

conflict_data=json.loads((BASE/'conflicts.json').read_text())
conflict_page_ids={x['page_id'] for c in conflict_data['conflicts'] if c['status']=='unresolved_requires_human' for x in c.get('observed_claims',[])}
services=[]
for id in service_ids:
    o=selected[id];n=o['node'];provider=n.get('provider')
    provider_parts=provider if isinstance(provider,list) else [provider]
    provider_ids=[p.get('@id') if isinstance(p,dict) else p for p in provider_parts if (isinstance(p,dict) and p.get('@id')) or isinstance(p,str)]
    provider_id=provider_ids[0] if len(provider_ids)==1 else None
    services.append({'id':id,'name':n.get('name'),'canonical_url':id.split('#')[0],'schema':copy.deepcopy(n),'observed_provider_id':provider_id,'observed_provider_ids':provider_ids,'provider_relation_status':'observed' if provider_ids else 'not_present_in_selected_node','definition_status':'observed_on_owning_canonical_page' if o['owns_node'] else 'observed_on_other_page_only','source':source(o),'source_pages':sorted(set(x['source_url'] for x in obs[id])),'legacy_service_id':id in {x['id'] for x in LEGACY['services']},'source_has_unresolved_business_rule_conflict':o['page_id'] in conflict_page_ids,'fact_verification':'official_page_observed_not_independent_fact_verification','automatic_answer_policy':'apply_chunk_level_conflict_guards_and_source_priority','source_noindex':o['noindex'],'eligible_for_production_graph':not o['noindex']})

branches=[]
pending=[]
for old in BRANCH_REGISTRY.records.values():
    id=old['id'];o=selected.get(id);new=copy.deepcopy(old)
    state=BRANCH_REGISTRY.status(id)
    if state!='operating':
        new.update({'operating_status':state,'eligible_for_routing':False,'opening_must_be_verified_before_activation':True,'branch_status_source':BRANCH_REGISTRY.provenance()})
        if o:new.update({'schema':copy.deepcopy(o['node']),'source':source(o)})
        pending.append(new)
        continue
    failures=BRANCH_REGISTRY.source_checks(id,o['_capture'] if o else {})
    if not o or not o['owns_node'] or not o['native_canonical_request'] or o['noindex']:
        failures.append('missing_owning_canonical_branch_schema')
    if failures:
        raise ValueError('Branch '+id+' requires fresh canonical evidence: '+', '.join(failures))
    n=o['node']
    new.update({'name':n.get('name',old['name']),'canonical_url':n.get('url',old['canonical_url']),'telephone':n.get('telephone',old['telephone']),'observed_schema':n,'source':source(o),'operating_status':'operating','eligible_for_routing':True,'identity_observed_at':NOW,'external_identifier_validation':'observed_on_official_site; external Google/Bing records not independently matched in this build'})
    new['branch_status_source']=BRANCH_REGISTRY.provenance()
    new['telephone_observed']=n.get('telephone')
    phone_match=re.fullmatch(r'0([2-8])[- ]?(\d{3,4})[- ]?(\d{4})',str(new['telephone']))
    if phone_match:
        new['telephone']='+886-'+ '-'.join(phone_match.groups())
    if n.get('address'):
        a=n['address'];new['address_components']=a
        new['address']=' '.join(str(a[k]) for k in ['postalCode','addressRegion','addressLocality','streetAddress'] if a.get(k))
    if n.get('geo'):new['geo']={k:v for k,v in n['geo'].items() if k!='@type'}
    bv=bing_values(n)
    new['bing']={'ypid':bv[0] if bv else None,'observed_source_url':o['source_url'],'externally_verified':False}
    branches.append(new)

intents=[]
for old in DRAFT['topic_index']:
    target=old['source_url'];page=page_by_url.get(norm(target))
    candidates=[]
    for id,rs in obs.items():
        if norm(id)!=norm(target):continue
        for r in rs:
            if any(t in types(r['node']) for t in ['WebPage','FAQPage','CollectionPage']):candidates.append(r)
    web=max(candidates,key=lambda o:rank(o,'webpage')) if candidates else None
    if web:selected[web['node']['@id']]=web
    intent=copy.deepcopy(old)
    intent.update({'type':'SearchIntent','vocabulary':'yesvisa custom dataset field; not claimed as a schema.org class','source_status':'public_http_200_full_body_extracted' if page else 'not_in_current_crawl','webpage_id':web['node']['@id'] if web else None,'related_service_ids':[s['id'] for s in services if norm(s['canonical_url'])==norm(target) and s['definition_status']=='observed_on_owning_canonical_page'],'observed_at':page['requested_at'] if page else None,'full_body_sha256':page.get('text_sha256') if page else None})
    intents.append(intent)

legacy_service_ids={s['id'] for s in LEGACY['services']}
missing=sorted(legacy_service_ids-set(service_ids))
legacy_alias_candidates=[
 {'legacy_id':'https://yesvisa.org/chain-store/#service','observed_current_id':'https://yesvisa.org/chain-store/#service-network','status':'compatibility_candidate_not_asserted_sameAs'},
 {'legacy_id':'https://yesvisa.org/no-passport/#service','observed_current_id':'https://yesvisa.org/taiwan-compatriot-permit/no-passport/#service','status':'compatibility_candidate_not_asserted_sameAs'},
 {'legacy_id':'https://yesvisa.org/taiwan-compatriot-permit/12-hour/#service','observed_current_id':'https://yesvisa.org/taiwan-compatriot-permit/urgent/12-hour/#service','status':'compatibility_candidate_not_asserted_sameAs'},
 {'legacy_id':'https://yesvisa.org/taiwan-compatriot-permit/self-application/#service','observed_current_id':'https://yesvisa.org/taiwan-compatriot-permit/self-application/#passport-verification','status':'compatibility_candidate_not_asserted_sameAs'},
 {'legacy_id':'https://yesvisa.org/taiwan-compatriot-permit/faq/#service','observed_current_id':None,'status':'legacy_candidate_no_observed_Service_definition_preserved_for_review'},
 {'legacy_id':'https://yesvisa.org/taiwan-compatriot-permit/photo/#service','observed_current_id':None,'status':'legacy_candidate_no_observed_Service_definition_preserved_for_review'}]

for x in legacy_alias_candidates:
    x['source']='IDs in user-provided initial dataset; mapping candidates inferred from current canonical page/topic, not published identity aliases.'

summary={'public_records_fetched':len(PAGES),'actual_Service_ids_observed':len(services),'Service_definitions_on_owning_canonical_page':sum(s['definition_status']=='observed_on_owning_canonical_page' for s in services),'Service_definitions_observed_elsewhere_only':sum(s['definition_status']!='observed_on_owning_canonical_page' for s in services),'Service_nodes_from_noindex_pages_excluded_from_production':sum(s['source_noindex'] for s in services),'production_eligible_observed_Service_ids':sum(s['eligible_for_production_graph'] for s in services),'legacy_service_ids_preserved':len(legacy_service_ids)-len(missing),'legacy_service_ids_missing':missing,'operating_branches':len(branches),'planned_branches':sum(b['operating_status']=='planned' for b in pending),'non_operating_branches':len(pending),'search_intents':len(intents),'branch_bing_ypids_observed':sum(bool(b['bing']['ypid']) for b in branches),'same_owner_duplicate_entities_with_field_variants':len(duplicate_audit)}

knowledge={'schema_version':'4.0','build_timestamp':NOW,'build_status':'rebuilt_from_complete_public_body_crawl_with_explicit_conflict_guards','language':'zh-TW','source_authority_policy':'Published canonical owner page and visible body take precedence for site identity. Observation timestamps are not verification timestamps. Unresolved operational contradictions require staff confirmation. Google/Bing identifiers are observed, not independently validated.','source_manifest':'crawl-manifest.json','source_schema_inventory':'schema-services.json','source_conflicts':'conflicts.json','summary':summary,'organization':{'id':ORG,'schema':selected[ORG]['node'],'source':source(selected[ORG])},'branches':branches,'pending_branches':pending,'branch_status_source':BRANCH_REGISTRY.provenance(),'services':services,'topic_index':intents,'preserved_legacy_service_records':LEGACY['services'],'legacy_unresolved_service_ids':missing,'legacy_alias_candidates':legacy_alias_candidates,'operational_guardrails':{'eleven_am':'工作日上午11點前到店即可；不要求11點前完成收件，仍須符合案件、文件與當日受理條件。','friday_24h_saturday_pickup':'Current official sources conflict. Do not automatically promise pickup day; collect dates/deadlines and obtain staff confirmation.','cross_region_pickup':'Only eligible plans and designated pickup branch confirmed at submission; completion does not permit arbitrary later branch changes.','planned_branch':'Do not route current in-person cases to planned, closed or unverified branches; an opening date alone is not verification.','unverified_operational_facts':'Retrieval evidence is not a guarantee of issuance or boarding.'}}

# Observed graph preserves selected source nodes verbatim; custom guardrails stay in the knowledge wrapper.
graph={'@context':'https://schema.org','@graph':[copy.deepcopy(o['node']) for id,o in sorted(selected.items())]}
assert {b['id'] for b in branches}==BRANCH_REGISTRY.operating_ids
assert all(b['eligible_for_routing'] is False for b in pending)
assert len(branches)+len(pending)==len(BRANCHES)
assert not missing,missing
assert len(graph['@graph'])==len({n['@id'] for n in graph['@graph']})
assert next(t for t in intents if t['name']=='台胞證推薦')['related_service_ids']==[]
taichung=next(b for b in branches if b['id']=='https://yesvisa.org/chain-store/taichung/#node-05')
assert taichung['address_components']['streetAddress']=='臺灣大道二段300號之3，B棟9樓之3'
(BASE/'reconstructed-knowledge-v4.json').write_text(json.dumps(knowledge,ensure_ascii=False,indent=2))
(BASE/'observed-schema-v4.jsonld').write_text(json.dumps(graph,ensure_ascii=False,indent=2))
(BASE/'schema-duplicate-audit.json').write_text(json.dumps({'audited_at':NOW,'summary':summary,'node_selection_provenance':[{'id':id,**source(o)} for id,o in sorted(selected.items())],'duplicate_entities':duplicate_audit},ensure_ascii=False,indent=2))
print(json.dumps(summary,ensure_ascii=False))
print(json.dumps({'graph_nodes':len(graph['@graph']),'graph_unique_ids':len({n['@id'] for n in graph['@graph']}),'files':['reconstructed-knowledge-v4.json','observed-schema-v4.jsonld','schema-duplicate-audit.json']},ensure_ascii=False))
