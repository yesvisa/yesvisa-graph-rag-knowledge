"""Offline branch-state regression: real builders, fixture captures, fake tokenizer.

No embeddings, model downloads, API calls, deployments or LINE messages occur.
"""
import ast
import contextlib
import copy
import hashlib
import io
import json
import os
from pathlib import Path
import runpy
import sys
import tempfile
import types
import unittest
from unittest.mock import patch


ROOT = Path(__file__).resolve().parents[3]
TOOLS = ROOT / "tools/rag_v4"
sys.path.insert(0, str(TOOLS))
from branch_registry import BranchRegistry

XINPU = "https://yesvisa.org/chain-store/xinpu/#branch"
XINPU_URL = XINPU.split("#")[0]
ORG = "https://yesvisa.org/#organization"
CORE = ["/taiwan-compatriot-permit/", "/taiwan-compatriot-permit/self-application/", "/taiwan-compatriot-permit/where-to-apply/", "/taiwan-compatriot-permit/recommendation/"]
CURRENT = json.loads((ROOT / "datasets/knowledge.json").read_bytes())


class FakeTokenizer:
    """Character counts exercise plumbing; never a substitute for BGE tokenization."""
    def encode(self, text, add_special_tokens=True):
        return list(range(len(text) + (2 if add_special_tokens else 0)))


class BuildFixture:
    def __init__(self, root, registry=None):
        self.root = Path(root)
        self.extract = self.root / "extract"
        self.public = self.extract / "public"
        self.public.mkdir(parents=True)
        self.registry = copy.deepcopy(registry if registry is not None else CURRENT)
        (self.root / "datasets/v4").mkdir(parents=True)
        self.registry_path = self.root / "datasets/knowledge.json"
        self.registry_path.write_text(json.dumps(self.registry, ensure_ascii=False))
        # These are test input snapshots of existing identities, not new production IDs.
        legacy = {"branches": CURRENT["branches"][:7], "services": CURRENT["services"]}
        (self.root / "datasets/entity_registry.json").write_text(json.dumps(legacy, ensure_ascii=False))
        topics = [{"name": n, "source_url": "https://yesvisa.org" + p} for n, p in zip(["台胞證申請", "台胞證自己辦", "台胞證哪裡辦", "台胞證推薦"], CORE)]
        (self.root / "datasets/v4/entity-registry.draft.json").write_text(json.dumps({"topic_index": topics}, ensure_ascii=False))
        self.pages = []
        self.texts = {}
        self.counter = 90000
        self.add("https://yesvisa.org/", [{"@id": ORG, "@type": "Organization", "name": "新中旅快簽"}], "新中旅快簽公開門市資料。", ident=38)
        records = self.registry.get("branches", []) + self.registry.get("upcoming_branches", [])
        for b in records:
            street = "臺灣大道二段300號之3，B棟9樓之3" if b["node_key"] == "Node_05" else b["address"]
            node = {"@id": b["id"], "@type": "TravelAgency", "url": b["canonical_url"], "name": b["name"], "telephone": b["telephone"], "address": {"@type": "PostalAddress", "streetAddress": street}, "openingHoursSpecification": []}
            note = b.get("operational_note", "門市提供文件核對及方案說明；營業時間與當日受理請先確認。")
            self.add(b["canonical_url"], [node], "本頁門市：" + street + "。\n" + note, ident=8916 if b["node_key"] == "Node_05" else None)
        for s in CURRENT["services"]:
            url = s["id"].split("#")[0]
            self.add(url, [{"@id": s["id"], "@type": "Service", "name": s["name"], "provider": {"@id": ORG}}], "服務條件以公開說明及門市確認為準。")
        for path in CORE:
            url = "https://yesvisa.org" + path
            self.add(url, [{"@id": url + "#webpage", "@type": "WebPage", "name": "台胞證公開說明"}], "文件與服務說明。")
        self.posts = self.root / "posts.json"
        self.posts.write_text("[]")
        self.sync()

    def add(self, url, nodes, text, ident=None, requested_at="2026-12-23T04:00:00+00:00", force_new=False):
        old = next((p for p in self.pages if p["canonical_url"] == url), None) if not force_new else None
        if old:
            old["jsonld"].extend(nodes)
            self.texts[old["id"]] += "\n" + text
            return old
        self.counter += 1
        ident = ident if ident is not None else self.counter
        row = {"id": ident, "source_url": url, "canonical_url": url, "final_url": url, "requested_at": requested_at, "http_status": 200, "complete": True, "body_extracted": True, "robots": [], "jsonld": nodes, "page_title": "門市與服務說明", "body_text_file": "public/" + str(ident) + ".txt", "date_modified": ["2026-12-23"], "source_method": "offline_test_fixture"}
        self.pages.append(row)
        self.texts[ident] = "# 公開說明\n" + text + "\n" + "辦理前請核對文件、適用資格、門市營業時間與預計取件安排。" * 6
        return row

    def sync(self):
        for p in self.pages:
            text = self.texts[p["id"]]
            p["text_sha256"] = hashlib.sha256(text.encode()).hexdigest()
            (self.public / (str(p["id"]) + ".json")).write_text(json.dumps(p, ensure_ascii=False))
            (self.public / (str(p["id"]) + ".txt")).write_text(text)
        (self.extract / "crawl-manifest.json").write_text(json.dumps({"pages": self.pages}, ensure_ascii=False))

    @contextlib.contextmanager
    def environment(self):
        env = {"YESVISA_REPO_DIR": str(self.root), "YESVISA_RAG_EXTRACT_DIR": str(self.extract), "YESVISA_BRANCH_REGISTRY": str(self.registry_path)}
        with patch.dict(os.environ, env), contextlib.redirect_stdout(io.StringIO()):
            yield

    def audit_and_knowledge(self):
        self.sync()
        with self.environment():
            runpy.run_path(str(TOOLS / "audit_conflicts.py"), run_name="__main__")
            runpy.run_path(str(TOOLS / "build_knowledge.py"), run_name="__main__")
        return json.loads((self.extract / "reconstructed-knowledge-v4.json").read_text())

    def corpus(self):
        self.sync()
        output = self.root / "corpus"
        transformers = types.ModuleType("transformers")
        transformers.AutoTokenizer = types.SimpleNamespace(from_pretrained=lambda *a, **kw: FakeTokenizer())
        argv = ["build_corpus.py", "--source-dir", str(self.public), "--post-inventory", str(self.posts), "--tokenizer", "fixture-only", "--output", str(output)]
        with self.environment(), patch.dict(sys.modules, {"transformers": transformers}), patch.object(sys, "argv", argv):
            runpy.run_path(str(TOOLS / "build_corpus.py"), run_name="__main__")
        chunks = [json.loads(s) for s in (output / "chunks.jsonl").read_text().splitlines()]
        return chunks, json.loads((output / "excluded-pages.json").read_text())


def runtime_planned_function():
    # Exercise the unchanged production method without importing FAISS/model packages.
    tree = ast.parse((ROOT / "deployments/rag_v4/retrieval_runtime/search.py").read_text())
    cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "RetrievalEngine")
    fn = copy.deepcopy(next(n for n in cls.body if isinstance(n, ast.FunctionDef) and n.name == "planned"))
    fn.decorator_list = []
    module = ast.fix_missing_locations(ast.Module(body=[fn], type_ignores=[]))
    namespace = {}
    exec(compile(module, "unchanged_runtime_planned", "exec"), namespace)
    return namespace["planned"]


class BranchLifecycleTests(unittest.TestCase):
    def test_current_registry_preserves_all_existing_ids(self):
        registry = BranchRegistry(ROOT / "datasets/knowledge.json")
        self.assertEqual(registry.operating_ids, {b["id"] for b in CURRENT["branches"]})
        self.assertEqual(len(registry.operating_ids), 8)
        self.assertEqual(registry.status(XINPU), "operating")

    def test_negative_registry_states_override_current_collection(self):
        mutations = [{"status": "planned"}, {"operating_status": "closed"}, {"branch_status": "unknown"}, {"status": False}, {"eligible_for_routing": False}, {"eligible_for_current_service_recommendations": False}, {"is_current": False}]
        for values in mutations:
            with self.subTest(values=values), tempfile.TemporaryDirectory() as temp:
                data = copy.deepcopy(CURRENT)
                next(b for b in data["branches"] if b["id"] == XINPU).update(values)
                path = Path(temp) / "registry.json"
                path.write_text(json.dumps(data))
                self.assertNotIn(XINPU, BranchRegistry(path).operating_ids)

    def test_opening_date_never_promotes_upcoming_branch(self):
        data = copy.deepcopy(CURRENT)
        b = next(b for b in data["branches"] if b["id"] == XINPU)
        data["branches"].remove(b)
        b.pop("status", None)
        b["opening_date"] = "2000-01-01"
        data["upcoming_branches"] = [b]
        with tempfile.TemporaryDirectory() as temp:
            f = BuildFixture(temp, data)
            result = f.audit_and_knowledge()
            self.assertEqual(result["summary"]["operating_branches"], 7)
            pending = next(b for b in result["pending_branches"] if b["id"] == XINPU)
            self.assertEqual(pending["operating_status"], "planned")
            self.assertFalse(pending["eligible_for_routing"])

    def test_source_validation_fails_closed(self):
        with tempfile.TemporaryDirectory() as temp:
            f = BuildFixture(temp)
            registry = BranchRegistry(f.registry_path)
            row = next(p for p in f.pages if p["canonical_url"] == XINPU_URL)
            mutations = [{"requested_at": None}, {"requested_at": "2026-12-01T00:00:00Z"}, {"http_status": 503}, {"complete": False}, {"body_extracted": False}, {"robots": ["noindex"]}, {"final_url": "https://yesvisa.org/chain-store/"}, {"eligible_for_routing": False}, {"eligible_for_current_service_recommendations": False}, {"operating_status": "planned"}, {"branch_status": "closed"}, {"lifecycle_status": "historical"}, {"is_current": False}]
            for values in mutations:
                with self.subTest(values=values):
                    policy = registry.page_policy({**row, **values})
                    self.assertTrue(policy["exclude_reasons"])
                    self.assertFalse(policy["eligible_for_routing"])

    def test_duplicate_id_or_canonical_is_rejected(self):
        for kind in ("id", "canonical"):
            with self.subTest(kind=kind), tempfile.TemporaryDirectory() as temp:
                data = copy.deepcopy(CURRENT)
                duplicate = copy.deepcopy(data["branches"][0])
                if kind == "canonical":
                    duplicate["id"] = duplicate["canonical_url"] + "#conflicting-test-identity"
                data["branches"].append(duplicate)
                path = Path(temp) / "registry.json"
                path.write_text(json.dumps(data))
                with self.assertRaisesRegex(ValueError, "Duplicate"):
                    BranchRegistry(path)

    def test_real_builders_use_eight_branches_without_old_date_text(self):
        with tempfile.TemporaryDirectory() as temp:
            f = BuildFixture(temp)
            result = f.audit_and_knowledge()
            self.assertEqual({b["id"] for b in result["branches"]}, {b["id"] for b in CURRENT["branches"]})
            self.assertEqual(result["summary"]["operating_branches"], 8)
            self.assertEqual(result["pending_branches"], [])
            self.assertEqual(result["operational_guardrails"]["eleven_am"], "工作日上午11點前到店即可；不要求11點前完成收件，仍須符合案件、文件與當日受理條件。")
            xinpu = next(b for b in result["branches"] if b["id"] == XINPU)
            self.assertIn("12 月 25、26 日公休", xinpu["operational_note"])
            conflicts = json.loads((f.extract / "conflicts.json").read_text())
            entry = next(c for c in conflicts["conflicts"] if c["id"] == "xinpu-opening-status")
            self.assertTrue(entry["eligible_for_routing"])
            self.assertEqual(entry["canonical_evidence"]["source_url"], XINPU_URL)
            self.assertEqual(next(c for c in conflicts["conflicts"] if c["id"] == "service-24h-friday-saturday-conflict")["status"], "unresolved_requires_human")

    def test_stale_richer_schema_cannot_borrow_fresh_capture(self):
        with tempfile.TemporaryDirectory() as temp:
            f = BuildFixture(temp)
            fresh = next(p for p in f.pages if p["canonical_url"] == XINPU_URL)
            old_node = copy.deepcopy(fresh["jsonld"][0])
            old_node.update({"name": "OLD_UNVERIFIED_NAME", "identifier": [{"propertyID": "bing", "value": "fixture-old"}], "extra_old_field": "long obsolete record"})
            f.add(XINPU_URL, [old_node], "舊來源不可套用另一筆新擷取時間。", requested_at="2026-12-01T00:00:00Z", force_new=True)
            result = f.audit_and_knowledge()
            branch = next(b for b in result["branches"] if b["id"] == XINPU)
            self.assertNotEqual(branch["name"], "OLD_UNVERIFIED_NAME")
            self.assertEqual(branch["source"]["retrieved_at"], fresh["requested_at"])

    def test_missing_schema_or_stale_only_source_produces_no_knowledge(self):
        for mutation in ("schema", "timestamp"):
            with self.subTest(mutation=mutation), tempfile.TemporaryDirectory() as temp:
                f = BuildFixture(temp)
                row = next(p for p in f.pages if p["canonical_url"] == XINPU_URL)
                if mutation == "schema":
                    row["jsonld"] = []
                else:
                    row["requested_at"] = "2026-12-01T00:00:00Z"
                with self.assertRaisesRegex(ValueError, "fresh canonical evidence"):
                    f.audit_and_knowledge()
                self.assertFalse((f.extract / "reconstructed-knowledge-v4.json").exists())

    def test_corpus_excludes_stale_english_and_keeps_announcement_reference(self):
        with tempfile.TemporaryDirectory() as temp:
            f = BuildFixture(temp)
            f.add("https://yesvisa.org/en/chain-store/xinpu/", [], "Xinpu is planned; this is an old English capture.", requested_at="2026-12-01T00:00:00Z")
            announcement = next(b for b in CURRENT["branches"] if b["id"] == XINPU)["announcement_url"]
            f.add(announcement, [], "歷史開幕公告保留供查證，不能當作現行門市。")
            chunks, excluded = f.corpus()
            self.assertTrue(any(x["canonical_url"].endswith("/en/chain-store/xinpu/") for x in excluded))
            current = [c for c in chunks if c["source_url"] == XINPU_URL]
            self.assertTrue(current)
            self.assertTrue(all(c["operating_status"] == "operating" and c["eligible_for_routing"] for c in current))
            historical = [c for c in chunks if c["source_url"] == announcement]
            self.assertTrue(historical)
            self.assertTrue(all(not c["answer_eligible"] and not c["eligible_for_routing"] for c in historical))
            planned = runtime_planned_function()
            self.assertFalse(any(planned(c) and "/chain-store/xinpu/" in c["source_url"] for c in chunks))
            self.assertTrue(planned({"source_url": XINPU_URL, "operating_status": "planned", "eligible_for_routing": False}))

    def test_explicit_negative_source_is_excluded_even_if_fresh(self):
        for negative in ({"eligible_for_routing": False}, {"operating_status": "planned"}, {"branch_status": "closed"}):
            with self.subTest(negative=negative), tempfile.TemporaryDirectory() as temp:
                f = BuildFixture(temp)
                row = f.add("https://yesvisa.org/en/chain-store/xinpu/", [], "Explicitly unverified branch capture.")
                row.update(negative)
                chunks, excluded = f.corpus()
                self.assertFalse(any(c["source_url"] == row["canonical_url"] for c in chunks))
                self.assertTrue(any(c["canonical_url"] == row["canonical_url"] for c in excluded))

    def test_missing_current_branch_blocks_corpus_before_output(self):
        with tempfile.TemporaryDirectory() as temp:
            f = BuildFixture(temp)
            next(p for p in f.pages if p["canonical_url"] == XINPU_URL)["requested_at"] = "2026-12-01T00:00:00Z"
            with self.assertRaisesRegex(ValueError, "Fresh canonical branch sources missing"):
                f.corpus()
            self.assertFalse((f.root / "corpus/chunks.jsonl").exists())


if __name__ == "__main__":
    unittest.main()
