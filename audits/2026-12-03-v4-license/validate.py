#!/usr/bin/env python3
"""Validate saved V4 license-update evidence without network access.

Run from a repository checkout with the captured WordPress content files:
  python audits/2026-12-03-v4-license/validate.py \
    --before-html /path/to/wp-before.html --after-html /path/to/wp-after.html

HTML captures are explicit inputs, not downloaded by this script. Output records
their hashes and labels only, never the caller's local filesystem paths.
"""
from pathlib import Path
import argparse
import hashlib
import json
import re

BASE = Path(__file__).resolve().parent
ROOT = BASE.parents[1]
METADATA = ROOT / 'datasets/v4/metadata/dataset.jsonld'
TERMS = ROOT / 'datasets/v4/metadata/LICENSE-20261203.md'
FROZEN = ROOT / 'audits/2026-12-03-dataset-spatialcoverage/v4-metadata-at-initial-publication.jsonld'
DATASET_ID = 'https://yesvisa.org/ai/#rag-v4-dataset'
ORGANIZATION_ID = 'https://yesvisa.org/#organization'
RELEASE = 'da29f1bd4da8e7caea5b1598a3ce5116496dcbed'
SOURCE_REVISION = 'a105651b493c462a45e092541af526b6d0ec1916'
DOWNLOAD_BASE = 'https://huggingface.co/datasets/yesvisa/taiwan-yesvisa-entity-dataset/resolve/'
FILES = {
    'yesvisa_rag_v4_chunks.jsonl',
    'yesvisa_rag_v4_intents.jsonl',
    'yesvisa_rag_v4_index_manifest.json',
    'yesvisa_rag_v4_index.faiss',
}
COUNTS = {
    'captured_source_records': 287,
    'retained_documents': 259,
    'text_chunks': 4096,
    'embedding_dimensions': 1024,
}
LICENSE = {
    '@type': 'CreativeWork',
    'name': '新中旅快簽 RAG V4 分來源授權條款（2026-12-03 版）',
    'url': 'https://yesvisa.org/ai/#rag-v4-license-20261203',
}
JSON_SCRIPT = re.compile(
    r'<script\b[^>]*\btype\s*=\s*[\"\']application/ld\+json[\"\'][^>]*>([\s\S]*?)</script\s*>',
    re.IGNORECASE,
)


def check(condition, description):
    if not condition:
        raise AssertionError(description)


def read_json(path):
    return json.loads(path.read_text(encoding='utf-8'))


def sha256(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def pointer(key):
    return str(key).replace('~', '~0').replace('/', '~1')


def walk(value, path=''):
    if isinstance(value, dict):
        yield path, value
        for key, child in value.items():
            yield from walk(child, path + '/' + pointer(key))
    elif isinstance(value, list):
        for index, child in enumerate(value):
            yield from walk(child, path + '/' + str(index))


def has_type(node, kind):
    value = node.get('@type', [])
    return value == kind or isinstance(value, list) and kind in value


def typed_nodes(scripts, kind):
    return [node for item in scripts for _, node in walk(item['data']) if has_type(node, kind)]


def id_occurrences(scripts):
    return [(index, path, node['@id']) for index, item in enumerate(scripts)
            for path, node in walk(item['data']) if '@id' in node]


def scripts_from(html):
    return [{'raw': match.group(0), 'data': json.loads(match.group(1))}
            for match in JSON_SCRIPT.finditer(html)]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--before-html', type=Path, required=True)
    parser.add_argument('--after-html', type=Path, required=True)
    args = parser.parse_args()
    before_path = BASE / 'metadata-before.jsonld'
    after_path = BASE / 'metadata-after.jsonld'
    section_path = BASE / 'license-section.html'
    before = read_json(before_path)
    after = read_json(after_path)
    check('license' not in before, 'Captured pre-update metadata already has license')
    check(set(after) == set(before) | {'license'}, 'Metadata added or removed unexpected keys')
    check({key: value for key, value in after.items() if key != 'license'} == before,
          'An existing metadata value changed')
    check(after['license'] == LICENSE, 'Unexpected license object')
    check(read_json(METADATA) == after, 'Canonical metadata differs from the captured after artifact')
    check(read_json(FROZEN) == before, 'Initial publication snapshot differs from pre-license metadata')
    check(sha256(FROZEN) == sha256(before_path), 'Initial snapshot bytes were not preserved')
    check(after['@id'] == DATASET_ID and after['version'] == '4.0', 'Dataset identity or version changed')
    for field in ('creator', 'publisher', 'provider'):
        check(after[field]['@id'] == ORGANIZATION_ID, 'Organization identity changed: ' + field)
    check(after['identifier']['value'] == RELEASE, 'Fixed release reference changed')
    urls = {DOWNLOAD_BASE + RELEASE + '/' + name for name in FILES}
    check(len(after['distribution']) == 4, 'Unexpected download count')
    check({item['contentUrl'] for item in after['distribution']} == urls, 'Pinned download URLs differ')
    check(all(item['@type'] == 'DataDownload' for item in after['distribution']), 'Wrong distribution type')
    counts = {item['name']: item['value'] for item in after['variableMeasured']}
    check(counts == COUNTS, 'Source, document, chunk or embedding counts changed')
    check(after['isBasedOn']['url'] == DOWNLOAD_BASE + SOURCE_REVISION + '/yesvisa_rag_v4_source_manifest.json',
          'Source manifest revision changed')
    check('於2026年12月1日建置' in after['description'], 'Original build date changed')

    # Decode bytes directly so line-ending normalization cannot hide HTML edits.
    before_html = args.before_html.read_bytes().decode('utf-8')
    after_html = args.after_html.read_bytes().decode('utf-8')
    section = section_path.read_bytes().decode('utf-8')
    check(section not in before_html, 'Visible license block was already in the before capture')
    check(after_html.count(section) == 1, 'Expected visible license block is missing or duplicated')
    anchor = 'id="rag-v4-license-20261203"'
    check(before_html.count(anchor) == 0 and after_html.count(anchor) == 1, 'License anchor is not uniquely added')
    check(after_html.count('id="rag-v4-dataset"') == before_html.count('id="rag-v4-dataset"') == 1,
          'Original V4 visible anchor changed')
    check(LICENSE['url'].split('#')[1] == 'rag-v4-license-20261203', 'License URL and visible anchor differ')
    check(RELEASE in section and 'LICENSE-20261203.md' in section, 'Visible terms omit their release or document link')
    terms = TERMS.read_text(encoding='utf-8')
    check(LICENSE['url'] in terms and DATASET_ID in terms and RELEASE in terms,
          'Terms document omits its canonical URL, dataset ID or fixed release')
    check(all(name in terms for name in FILES), 'Terms document omits a distribution file')

    before_scripts = scripts_from(before_html)
    after_scripts = scripts_from(after_html)
    check(len(before_scripts) == len(after_scripts), 'JSON-LD script count changed')
    check(typed_nodes(before_scripts, 'Dataset') == [before], 'Before capture does not contain exactly the expected V4 Dataset')
    check(typed_nodes(after_scripts, 'Dataset') == [after], 'After capture does not contain exactly the expected V4 Dataset')
    target = [index for index, item in enumerate(before_scripts) if item['data'] == before]
    check(len(target) == 1, 'Expected one standalone V4 Dataset script')
    target = target[0]
    check(after_scripts[target]['data'] == after, 'V4 Dataset script position changed')
    for index, (old, new) in enumerate(zip(before_scripts, after_scripts)):
        if index != target:
            check(old == new, 'An unrelated JSON-LD script changed')
    before_ids = id_occurrences(before_scripts)
    check(before_ids == id_occurrences(after_scripts), 'An existing JSON-LD @id occurrence changed')
    old_faq = typed_nodes(before_scripts, 'FAQPage')
    new_faq = typed_nodes(after_scripts, 'FAQPage')
    check(len(old_faq) == len(new_faq) == 1 and old_faq == new_faq, 'FAQPage content changed')
    check(len(new_faq[0]['mainEntity']) == 28, 'Expected 28 retained FAQ entries')
    restored = after_html.replace(section, '', 1)
    check(restored.count(after_scripts[target]['raw']) == 1, 'V4 JSON-LD raw block is not unique')
    restored = restored.replace(after_scripts[target]['raw'], before_scripts[target]['raw'], 1)
    check(restored == before_html, 'HTML changed beyond the exact license section and V4 metadata addition')
    check(all(before_html.count(url) == after_html.count(url) for url in urls), 'Visible or structured download links changed')

    artifacts = [Path(__file__).resolve(), before_path, after_path, section_path, METADATA, TERMS, FROZEN]
    result = {
        'status': 'passed_captured_license_update_validation',
        'evidence_date': '2026-12-03',
        'scope': 'Local comparison of captured WordPress content, metadata, visible terms and fixed release references. No Google test, remote recrawl, source-rights audit, downloaded asset verification or AI visibility conclusion is performed by this script.',
        'metadata_changes': [{'path': '/license', 'kind': 'added', 'after': LICENSE}],
        'all_existing_metadata_values_preserved': True,
        'canonical_metadata_equals_captured_after': True,
        'initial_metadata_snapshot_byte_identical': True,
        'dataset_id': DATASET_ID,
        'dataset_version': '4.0',
        'organization_id': ORGANIZATION_ID,
        'release_revision': RELEASE,
        'source_manifest_revision': SOURCE_REVISION,
        'distribution_urls_preserved': sorted(urls),
        'source_statistics_preserved': counts,
        'original_build_date_preserved': '2026-12-01',
        'jsonld_script_count_preserved': len(after_scripts),
        'all_existing_jsonld_id_occurrences_preserved': len(before_ids),
        'unrelated_jsonld_scripts_byte_identical': True,
        'faq_content_identical': True,
        'faq_question_count': 28,
        'visible_license_section_added_once': True,
        'license_url_matches_visible_anchor': True,
        'all_other_html_byte_identical_after_reversing_expected_changes': True,
        'html_capture_sha256': {'before': sha256(args.before_html), 'after': sha256(args.after_html)},
        'artifact_sha256': {str(path.relative_to(ROOT)): sha256(path) for path in artifacts},
        'reproduce': 'Run validate.py with --before-html and --after-html pointing to the saved WordPress content captures; their hashes must match this record.',
    }
    (BASE / 'validation.json').write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'status': result['status'], 'metadata_changes': ['/license'],
                      'preserved_id_occurrences': len(before_ids), 'faq_count': 28,
                      'unchanged_downloads': len(urls), 'all_other_html_preserved': True}, ensure_ascii=False))


if __name__ == '__main__':
    main()
