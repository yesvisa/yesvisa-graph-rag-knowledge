import os
import datetime as dt
import json
import re
from pathlib import Path

BASE=Path(os.environ.get('YESVISA_RAG_EXTRACT_DIR', str(Path.cwd()/'yesvisa_rag_work'/'wp_extract')))
BASE.mkdir(parents=True,exist_ok=True)
PUBLIC=BASE/'public'
records=[]
for path in PUBLIC.glob('*.json'):
    d=json.loads(path.read_text())
    tpath=PUBLIC/f"{d['id']}.txt"
    if not tpath.exists():continue
    d['text']=tpath.read_text()
    records.append(d)

def evidence(d,line,side,heading):
    return {'page_id':d['id'],'source_url':d.get('canonical_url') or d['source_url'],'source_file':d['body_text_file'],'source_date_modified':d.get('date_modified',[]),'requested_at':d['requested_at'],'exact_text':line,'preceding_heading':heading,'claim_side':side}

weekend=[]
addresses=[]
for d in records:
    heading=''
    for line in d['text'].splitlines():
        if line.startswith('#'):heading=line
        is_one_day=bool(re.search(r'1\s*天|24\s*(?:H|h|小時)|隔日',line+heading))
        if is_one_day and re.search(r'週末.{0,10}順延|下一個製證工作日',line):
            weekend.append(evidence(d,line,'next_production_workday',heading))
        elif re.search(r'週五.{0,160}週六',line) and re.search(r'取件|取證|可取|隔日',line):
            weekend.append(evidence(d,line,'friday_to_saturday_conditional_pickup',heading))
        if re.search(r'(?:台灣|臺灣)大道.{0,12}300號(?!之3)',line) and 'B棟' in line:
            addresses.append(evidence(d,line,'older_or_shortened_address',heading))

def source(id):
    d=next(x for x in records if x['id']==id)
    return {'page_id':id,'source_url':d.get('canonical_url') or d['source_url'],'source_date_modified':d.get('date_modified',[]),'source_file':d['body_text_file']}

conflicts=[{
    'id':'service-24h-friday-saturday-conflict',
    'topic':'Friday submission for 1-day / 24-hour permit pickup',
    'status':'unresolved_requires_human',
    'reason':'The currently published urgent hub and Taichung urgent page say weekends defer 1-day pickup to the next production working day; the 24-hour page, recommendation page and other official pages say eligible Friday cases may be collected Saturday except consecutive holidays. Both cannot be safely collapsed to a single promise.',
    'resolution':'Do not automatically promise Saturday pickup or Monday pickup. Ask for submission date/time, departure time, latest pickup deadline and designated branch, then request staff confirmation. Preserve source citations for audit.',
    'retrieval_policy':{'answer_eligible':False,'only_for_human_review':True,'exclude_matching_text_from_automatic_answers':True},
    'observed_claims':weekend,
    'latest_source_priority_is_insufficient':True,
    'priority_note':'urgent page 13000 modified 2026-12-01T11:18:02+08:00; Taichung urgent8999 11:19:34; 24-hour13003 10:52:57. Do not label next-working-day claim old without evidence.'
},{
    'id':'taichung-branch-address-normalization',
    'topic':'Taichung Taiwan Boulevard branch exact postal address',
    'status':'resolved_by_canonical_branch_page',
    'resolution':'Use 臺中市西區臺灣大道二段300號之3，B棟9樓之3 as exact display address. Older shortened building strings should not replace this canonical branch value.',
    'canonical_evidence':source(8916),
    'canonical_exact_text':next(line for d in records if d['id']==8916 for line in d['text'].splitlines() if '本頁門市' in line),
    'observed_claims':addresses
},{
    'id':'xinpu-opening-status',
    'topic':'Xinpu branch opening',
    'status':'resolved_as_planned_not_currently_operating',
    'as_of':'2026-12-01',
    'resolution':'Keep current operating branch count at seven. Xinpu is planned for 2026-12-18 and is ineligible for current in-person receiving/routing until opening is independently verified; future date alone is not proof of opening.',
    'canonical_evidence':source(38),
    'canonical_exact_text':next(line for d in records if d['id']==38 for line in d['text'].splitlines() if '截至2026年12月1日' in line)
}]
out={'audit_date':dt.datetime.now(dt.timezone.utc).isoformat(),'scanned_records':len(records),'scope_note':'Targeted business-rule audit of fetched public main bodies; not a legal verification or exhaustive semantic contradiction check. Re-run after the crawl to include all records. No source website content was edited.','conflicts':conflicts}
(BASE/'conflicts.json').write_text(json.dumps(out,ensure_ascii=False,indent=2))
print(json.dumps({'scanned_records':len(records),'weekend_conflicting_snippets':len(weekend),'address_variant_snippets':len(addresses),'output':str(BASE/'conflicts.json')},ensure_ascii=False))
