#!/usr/bin/env python3
"""Reproduce the initial publication evidence, before the separate V4 license update."""
from pathlib import Path
import hashlib
import json
import re

BASE = Path(__file__).resolve().parent
ROOT = BASE.parents[1]
# Freeze the 09:43 initial publication; subsequent license changes have a separate audit.
META = BASE / 'v4-metadata-at-initial-publication.jsonld'
PAGE = 'https://yesvisa.org/taipei-metro-taiwan-compatriot-permit-routing/'
EXPECTED = {
    (2, '/spatialCoverage/0/@type'): ('City', 'Place'),
    (2, '/spatialCoverage/1/@type'): ('AdministrativeArea', 'Place'),
    (3, '/@graph/0/spatialCoverage/0/@type'): ('City', 'Place'),
    (3, '/@graph/0/spatialCoverage/1/@type'): ('AdministrativeArea', 'Place'),
}

def read(path):
    return json.loads(path.read_text(encoding='utf-8'))

def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

def ptr(key):
    return str(key).replace('~', '~0').replace('/', '~1')

def diff(a, b, path=''):
    if type(a) is not type(b):
        return [{'path': path, 'before': a, 'after': b, 'kind': 'type'}]
    if isinstance(a, dict):
        assert a.keys() == b.keys(), f'Key mismatch at {path}'
        return [x for key in a for x in diff(a[key], b[key], path + '/' + ptr(key))]
    if isinstance(a, list):
        assert len(a) == len(b), f'Array length mismatch at {path}'
        return [x for i, (left, right) in enumerate(zip(a, b)) for x in diff(left, right, path + '/' + str(i))]
    return [] if a == b else [{'path': path, 'before': a, 'after': b, 'kind': 'scalar'}]

def walk(obj, path=''):
    if isinstance(obj, dict):
        yield path, obj
        for key, value in obj.items():
            yield from walk(value, path + '/' + ptr(key))
    elif isinstance(obj, list):
        for i, value in enumerate(obj):
            yield from walk(value, path + '/' + str(i))

def ids(scripts):
    return [(i, path, node['@id']) for i, obj in scripts.items() for path, node in walk(obj) if '@id' in node]

def by_type(scripts, kind):
    return [node for obj in scripts.values() for _, node in walk(obj) if node.get('@type') == kind]

def main():
    manifest = read(BASE / 'baseline/baseline-manifest.json')
    before = {}
    for i in range(5):
        name = f'live-script-{i}.jsonld'
        path = BASE / 'baseline' / name
        assert digest(path) == manifest['sha256'][name]
        before[i] = read(path)
    after = {entry['script']: entry['data'] for entry in read(BASE / 'live-routing-scripts.json')}
    assert sorted(after) == list(range(5))
    changes = [{'script': i, **d} for i in range(5) for d in diff(before[i], after[i])]
    found = {(d['script'], d['path']): (d['before'], d['after']) for d in changes}
    assert len(changes) == 4 and found == EXPECTED
    assert ids(before) == ids(after) and len(ids(before)) == 31
    assert before[3]['@graph'][1:] == after[3]['@graph'][1:]
    assert all(before[i] == after[i] for i in (0, 1, 4))
    for i in (2, 3):
        assert after[i] == read(BASE / f'replacement-script-{i}.jsonld')
    v3_before = [n for n in by_type(before, 'Dataset') if n.get('@id') == PAGE + '#dataset']
    v3_after = [n for n in by_type(after, 'Dataset') if n.get('@id') == PAGE + '#dataset']
    assert len(v3_before) == len(v3_after) == 1 and v3_before == v3_after
    assert v3_after[0]['version'] == '3.0.0'
    pattern = r'<script\s+type="application/ld\+json">\s*([\s\S]*?)\s*</script>'
    replacement = (BASE / 'replacement-scripts.html').read_text(encoding='utf-8')
    assert [json.loads(x) for x in re.findall(pattern, replacement)] == [after[2], after[3]]

    metadata = read(META)
    ai = {entry['script']: entry['data'] for entry in read(BASE / 'live-ai-scripts.json')}
    v4 = by_type(ai, 'Dataset')
    assert len(v4) == 1 and v4[0] == metadata
    assert metadata['@id'] == 'https://yesvisa.org/ai/#rag-v4-dataset'
    assert metadata['creator']['@id'] == metadata['publisher']['@id'] == 'https://yesvisa.org/#organization'
    assert metadata['version'] == '4.0'
    assert all(key not in metadata for key in ('spatialCoverage', 'license', 'sameAs'))
    faq = by_type(ai, 'FAQPage')
    assert len(faq) == 1 and len(faq[0]['mainEntity']) == 28
    release = read(BASE / 'v4-release-evidence.json')['release']
    assert metadata['identifier']['value'] == release['dataset_revision']
    urls = {f"https://huggingface.co/datasets/{release['dataset_repo']}/resolve/{release['dataset_revision']}/{f['remote_name']}" for f in release['files'].values()}
    assert len(metadata['distribution']) == 4
    assert {d['contentUrl'] for d in metadata['distribution']} == urls
    assert all(d['@type'] == 'DataDownload' for d in metadata['distribution'])
    assert {p['name']: p['value'] for p in metadata['variableMeasured']} == {'captured_source_records': 287, 'retained_documents': 259, 'text_chunks': 4096, 'embedding_dimensions': 1024}
    insertion = (BASE / 'v4-published-section.html').read_text(encoding='utf-8')
    assert insertion.count('id="rag-v4-dataset"') == 1
    assert all(url in insertion for url in urls)
    assert [json.loads(x) for x in re.findall(pattern, insertion)] == [metadata]
    assert 'scroll-margin-top:130px' in insertion
    independent = read(BASE / 'independent-live-validation.json')
    assert independent['status'] == 'passed' and all(independent['checks'].values())
    preserved = read(BASE / 'content-preservation.json')
    assert preserved['status'] == 'passed' and preserved['original_content_preserved']
    status = read(BASE / 'deployment-status.json')
    assert status['status'] == 'published'
    assert status['website']['visible_section_and_jsonld_published']
    assert status['hugging_face']['metadata_readback_json_equals_live_website']
    assert status['v4_index_rebuilt'] is False
    google = read(BASE / 'google-live-test-results.json')
    assert google['routing']['valid_datasets'] == 3 and google['routing']['noncritical_warnings'] == 0
    assert google['v4']['valid_datasets'] == 1 and google['v4']['noncritical_warnings'] == 1
    assert google['routing']['critical_errors'] == google['v4']['critical_errors'] == 0
    assert google['gsc']['submission_accepted'] and not google['gsc']['final_validation_passed']
    historical = read(BASE / 'predeployment-google-code-tests.json')
    assert historical['v4_draft_google_test']['artifact'] == META.name
    assert historical['v4_draft_google_test']['artifact_sha256'] == digest(META)
    assert historical['before']['total_noncritical_spatialCoverage_warnings'] == 4
    assert historical['after']['total_warnings'] == 0

    result = {
        'status': 'passed_captured_production_evidence_validation',
        'evidence_date': '2026-12-03',
        'scope': 'Historical local checks of the initial 2026-12-03 publication, before the separate V4 license update. The frozen metadata is checked against the original saved Google evidence; current canonical metadata is not an input. This script does not re-run Google tests, recrawl websites, or prove final indexing/AI visibility.',
        'metadata_artifact': str(META.relative_to(ROOT)),
        'routing_exact_type_changes': changes,
        'routing_all_31_id_occurrences_preserved': True,
        'routing_other_content_and_v3_unchanged': True,
        'ai_initial_v4_dataset_equals_frozen_metadata': True,
        'ai_faq_question_count': 28,
        'ai_original_content_preservation_record_passed': True,
        'v4_fixed_release_downloads_and_counts_match': True,
        'gsc_status_at_capture': 'validation_started',
        'initial_optional_warning': 'V4 license field missing at initial publication',
        'artifact_sha256': {str(p.relative_to(ROOT)): digest(p) for p in sorted(BASE.rglob('*')) if p.is_file() and p.name != 'validation.json'} | {str(META.relative_to(ROOT)): digest(META)},
    }
    (BASE / 'validation.json').write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'status': result['status'], 'routing_type_changes': len(changes), 'preserved_ids': 31, 'v4_release': '4.0', 'faq_count': 28}, ensure_ascii=False))

if __name__ == '__main__':
    main()
