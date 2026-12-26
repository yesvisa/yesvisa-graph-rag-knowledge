"""Real BGE-M3 / FAISS retrieval with transparent lexical and intent routing.

No synthetic vectors, LLM generated answers or outbound customer messaging.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import hashlib
import json
import math
import os
from pathlib import Path
import re
import threading
import unicodedata
from urllib.parse import urlsplit, urlunsplit

MODEL_ID = "BAAI/bge-m3"
MODEL_REVISION = "5617a9f61b028005a4858fdac845db406aefb181"
OPENING_QUESTION = re.compile(r"開幕|開業|何時開|什麼時候開")


def needs_human(query: str) -> bool:
    """A currently unresolved Friday/24-hour source conflict needs a human."""
    q = normalize(query)
    friday = bool(re.search(r"週五|周五|星期五|禮拜五", q))
    next_day = bool(re.search(r"24小時|24h|二十四小時|1天|一天|隔天|次日|翌日", q))
    saturday_pickup = bool(re.search(r"週六|周六|星期六|禮拜六", q)) and bool(re.search(r"取件|拿到|拿證|領件", q))
    return friday and (next_day or saturday_pickup)


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).lower().replace("臺", "台")
    return "".join(ch for ch in text if ch.isalnum())


def tokens(text: str) -> list[str]:
    normalized = normalize(text)
    grams = [normalized[i : i + 2] for i in range(max(0, len(normalized) - 1))]
    # Preserve meaningful standalone Latin words/numbers in addition to bigrams.
    grams += re.findall(r"[a-z]+|[0-9]+", normalized)
    return grams or ([normalized] if normalized else [])


def canonical_url(value: str) -> str:
    parsed = urlsplit(value)
    return urlunsplit((parsed.scheme, parsed.netloc, parsed.path.rstrip("/") + "/", "", ""))


def digest(path: Path) -> str:
    result = hashlib.sha256()
    with path.open("rb") as handle:
        while block := handle.read(8 * 1024 * 1024):
            result.update(block)
    return result.hexdigest()


class BigramBM25:
    def __init__(self, rows: list[dict]):
        self.lengths = []
        self.postings = defaultdict(list)
        for i, row in enumerate(rows):
            terms = tokens(row.get("embedding_text", row["text"]))
            self.lengths.append(len(terms))
            for term, frequency in Counter(terms).items():
                self.postings[term].append((i, frequency))
        self.average_length = sum(self.lengths) / max(1, len(rows))
        self.count = len(rows)

    def search(self, query: str) -> dict[int, float]:
        scores = defaultdict(float)
        for term in set(tokens(query)):
            posting = self.postings.get(term, [])
            idf = math.log(1 + (self.count - len(posting) + 0.5) / (len(posting) + 0.5))
            for index, frequency in posting:
                norm = 1.2 * (0.25 + 0.75 * self.lengths[index] / max(1, self.average_length))
                scores[index] += idf * frequency * 2.2 / (frequency + norm)
        return dict(scores)


# Routing hints compiled from the existing district_routes for the standalone
# Space package. A hint only ranks existing eligible chunks, never creates one.
_TC_CITY = "https://yesvisa.org/taichung-taiwan-compatriot-permit/"
_TC_GUIDES = {
    "中區": "west",
    "東區": "eastern",
    "西區": "west",
    "南區": "southern",
    "北區": "north",
    "西屯區": "west",
    "南屯區": "nantun",
    "北屯區": "beitun",
    "豐原區": "fengyuan",
    "大里區": "dali",
    "太平區": "taiping",
    "清水區": "qingshui",
    "沙鹿區": "shalu",
    "大甲區": "dajia",
    "東勢區": "dongshi",
    "梧棲區": "wuqi",
    "烏日區": "wuri",
    "神岡區": "shengang",
    "大肚區": "dadu",
    "大雅區": "daya",
    "后里區": "houli",
    "霧峰區": "wufeng",
    "潭子區": "tanzi",
    "龍井區": "longjing",
    "外埔區": "waipu",
    "和平區": "heping",
    "石岡區": "shigang",
    "大安區": "daan",
    "新社區": "xinshe",
}
_TC_AMBIGUOUS = {"中區", "東區", "西區", "南區", "北區", "大安區", "和平區"}
_TC_INTENTS = {
    "https://yesvisa.org/taiwan-compatriot-permit/",
    "https://yesvisa.org/taiwan-compatriot-permit/recommendation/",
    "https://yesvisa.org/taiwan-compatriot-permit/where-to-apply/",
}
_TC_SUNDAY = "https://yesvisa.org/chain-store/wenxin-chongde-store/"


def taichung_service_source(query: str) -> str | None:
    """Route explicit city questions only. Never infer a visit date or GPS location."""
    match = re.fullmatch(r"(?:請問)?台中市?(.+)", normalize(query))
    if not match:
        return None
    q = match.group(1)
    # Match complete questions so additional constraints keep the normal routing.
    for pattern, suffix in (
        (r"台胞證過期(?:去哪裡辦|可以自己辦嗎|換發)", "renewal/expired/"),
        (r"哪裡辦台胞證比較快|台胞證急件哪裡辦", "urgent/"),
        (r"哪裡辦台胞證可以(?:順便|免費)拍照|辦台胞證可以現場拍照嗎|台胞證不用先拍照", "photo-service/"),
        (r"台胞證(?:去哪裡辦|哪裡辦)|(?:附近)?哪裡可以辦台胞證", ""),
        (r"台胞證(?:自己辦|可以自己辦嗎)|哪邊可以自己辦台胞證", ""),
        (r"哪裡辦台胞證不用留護照|辦台胞證護照可以當場拿回嗎", ""),
        (r"(?:假日|週末|星期日|下班)哪裡(?:可以)?辦台胞證|星期六可以辦台胞證嗎", ""),
    ):
        if re.fullmatch(pattern, q):
            return _TC_CITY + suffix
    return None


def taichung_guide(query: str) -> str | None:
    """Resolve an explicit permit-location question. Never infer GPS from 'nearby'."""
    q = normalize(query)
    if "台胞證" not in q or re.search(r"台北|新北|桃園|台南|高雄|新竹|嘉義|彰化|雲林|苗栗|南投|台東|基隆|屏東|宜蘭|花蓮|中壢|松江南京|板橋", q):
        return None
    if not re.search(r"哪[裡裏里邊家間]|那[裡裏里邊家間]|在[哪那]|去哪|何處|附近|推薦|門市|地點|地址|就近|怎麼去|交通|到店|搭車|公車|捷運|代辦", q):
        return None
    if re.search(r"跨區|跨店|跨縣|取件|急件|小時|24h|12h|價格|多少錢|費用|文件|照片|補發|遺失|換發|國定假日|連假", q):
        return None
    # Remove the city before matching so 台中市中區 and 台中西區 stay distinct.
    if "台中山" in q or "中西區" in q.replace("台中", "") or "大肚子" in q:
        return None
    city = "台中" in q
    local = q.replace("台中市", "").replace("台中", "")
    matches = []
    for district, slug in _TC_GUIDES.items():
        if district in _TC_AMBIGUOUS:
            if not city:
                continue
            token = district[:-1] if district in {"大安區", "和平區"} and not re.search(r"(大安|和平)(路|街|巷|大道)", local) else district
        else:
            token = district[:-1]
        if token in local and (city or not re.search(re.escape(token) + r"(路|街|巷|大道|茶|里)", local)):
            matches.append((district, slug))
    # Leave multi-district comparisons to the normal retrieval path.
    if len(matches) > 1:
        return None
    if matches:
        return _TC_CITY + matches[0][1] + "-district/"
    if city and not re.search(r"區|鄉|鎮", local):
        return _TC_CITY
    return None


def permit_location_source(query: str) -> str | None:
    """Select a local source for explicit visit intent. No answers or new entity IDs."""
    q = normalize(query)
    if "台胞證" not in q or re.search(
        r"跨區|跨店|取件|領件|領證|寄到|急件|小時|24h|12h|費用|多少錢|價格|"
        r"照片規|照片尺寸|遺失|補發|毀損|連假|國定假日|自己辦|自行|進度|已送件|"
        r"開幕|停業|歇業|出國|出發|班機|比較|哪家快|授權|是否合法", q
    ):
        return None
    if not re.search(r"哪[裡裏里邊]|那[裡裏里邊]|在哪|去哪|地點|地址|電話|門市|面交|交件|到店|停車|入口|怎麼去|怎麼走", q):
        return None
    regions = {key for key, pattern in (
        ("taipei", r"台北"),
        ("newtaipei", r"新北|板橋|板南線|新埔"),
        ("taoyuan", r"桃園|中壢|南崁|蘆竹"),
        ("taichung", r"台中|文心崇德|台灣大道|北屯"),
    ) if re.search(pattern, q)}
    if len(regions) != 1 or re.search(r"高雄|台南|基隆|宜蘭|新竹|彰化|大陸|香港|澳門", q):
        return None
    region = regions.pop()
    sunday = bool(re.search(r"[週周]日|星期[日天]|禮拜[日天]", q))
    if region == "newtaipei" and (re.search("新埔|板橋", q) or
            ("板南線" in q and re.search(r"下班|晚間|七點|19點", q) and re.search("面交|交件|到店", q))):
        return "https://yesvisa.org/chain-store/xinpu/"
    if region == "taoyuan" and ("桃園站前" in q or
            (sunday and re.search("中壢|南崁|蘆竹", q) and re.search("面交|到店|交件", q))):
        return "https://yesvisa.org/chain-store/taoyuan/"
    if region == "taichung":
        if (sunday and re.search("停車|到店|面交|交件", q)) or (
                re.search("文心崇德|崇德路|北屯", q) and re.search("入口|停車|地址|電話", q)
                and "台灣大道" not in q):
            return _TC_SUNDAY
        if re.search("台灣大道|公益路", q) and re.search("停車|入口|車道", q) and "崇德" not in q:
            return "https://yesvisa.org/chain-store/taichung/"
    if re.fullmatch(r"(?:請問)?(?:台北|新北|桃園|台中)市?(?:台胞證(?:要去|去)?[哪那][裡裏里](?:辦理|辦|申請)|哪裡(?:可以)?辦台胞證)", q):
        return f"https://yesvisa.org/{region}-taiwan-compatriot-permit/"
    return None


class IntentRouter:
    def __init__(self, path: Path | None):
        self.routes = []
        if path and path.exists():
            for line in path.read_text(encoding="utf-8").splitlines():
                if not line.strip():
                    continue
                row = json.loads(line)
                for phrase in re.split(r"[；;]", row.get("text", "")):
                    phrase = normalize(phrase)
                    if phrase:
                        self.routes.append((phrase, canonical_url(row["source_url"])))

    def match(self, query: str) -> tuple[str | None, str | None]:
        normalized = normalize(query)
        exact = [(len(phrase), phrase, url) for phrase, url in self.routes if phrase in normalized]
        generic_match = None
        if exact:
            _, phrase, url = max(exact, key=lambda item: (item[0], item[1]))
            if url != "https://yesvisa.org/taiwan-compatriot-permit/":
                return url, phrase
            generic_match = (url, phrase)
        # General colloquial aliases route only within a known service topic.
        # These patterns select source pages; they do not provide factual answers.
        if "台胞證" in normalized:
            aliases = [
                (r"自己|自行|親辦", "self-application"),
                (r"推薦|哪家旅行社", "recommendation"),
                (r"哪裡|哪邊|去哪|何處|什麼地方", "where-to-apply"),
                (r"多少錢|價格|價錢|費用", "price"),
                (r"要帶|準備.*(資料|文件)|證件", "documents"),
            ]
            for pattern, slug in aliases:
                if re.search(pattern, normalized):
                    return f"https://yesvisa.org/taiwan-compatriot-permit/{slug}/", f"alias:{pattern}"
        return generic_match or (None, None)


class RetrievalEngine:
    def __init__(
        self,
        index_dir: str | Path,
        model_path: str | Path | None = None,
        intent_path: str | Path | None = None,
        min_dense_score: float = 0.48,
        threads: int = 2,
    ):
        import faiss
        import torch
        from sentence_transformers import SentenceTransformer

        self.index_dir = Path(index_dir)
        self.manifest = json.loads((self.index_dir / "index_manifest.json").read_text(encoding="utf-8"))
        if self.manifest.get("model_id") != MODEL_ID or self.manifest.get("model_revision") != MODEL_REVISION:
            raise ValueError("Index model/revision does not match this BGE-M3 runtime")
        if not self.manifest.get("normalize_embeddings") or self.manifest.get("dimensions") != 1024:
            raise ValueError("Expected normalized 1024-dimensional BGE-M3 dense embeddings")
        chunks_path = self.index_dir / "chunks.jsonl"
        index_path = self.index_dir / "index.faiss"
        expected_corpus = self.manifest.get("corpus_sha256")
        if expected_corpus and digest(chunks_path) != expected_corpus:
            raise ValueError("Corpus hash mismatch: vector row mapping cannot be trusted")
        expected_index = self.manifest.get("artifacts", {}).get("index.faiss", {}).get("sha256")
        if expected_index and digest(index_path) != expected_index:
            raise ValueError("FAISS index hash mismatch")
        self.rows = [json.loads(line) for line in chunks_path.read_text(encoding="utf-8").splitlines() if line.strip()]
        self.index = faiss.read_index(str(index_path))
        if self.index.ntotal != len(self.rows) or self.index.d != 1024:
            raise ValueError("FAISS count/dimensions do not match corpus")
        if len({row["id"] for row in self.rows}) != len(self.rows):
            raise ValueError("Corpus chunk IDs must be unique")
        torch.set_num_threads(threads)
        faiss.omp_set_num_threads(threads)
        selected_model = str(model_path) if model_path else MODEL_ID
        self.model = SentenceTransformer(
            selected_model, device="cpu", trust_remote_code=False, revision=MODEL_REVISION,
        )
        self.model.max_seq_length = int(self.manifest["max_tokens"])
        self.min_dense_score = min_dense_score
        self.lexical = BigramBM25(self.rows)
        self.router = IntentRouter(Path(intent_path) if intent_path else None)
        self.url_rows = defaultdict(list)
        for i, row in enumerate(self.rows):
            self.url_rows[canonical_url(row["source_url"])].append(i)
        self.xinpu_planned = any(self.planned(row) and "/chain-store/xinpu/" in row.get("source_url", "") for row in self.rows)
        self.lock = threading.RLock()

    @staticmethod
    def planned(row: dict) -> bool:
        return (
            row.get("operating_status") == "planned"
            or row.get("branch_status") == "planned"
            or row.get("lifecycle_status") == "planned"
            or row.get("eligible_for_routing") is False
            or "/chain-store/xinpu/" in row.get("source_url", "")
            and row.get("operating_status") != "operating"
        )

    @staticmethod
    def source_priority(row: dict) -> int:
        url = row.get("source_url", "")
        path = urlsplit(url).path
        if path == "/":
            return 0
        if any(path.startswith(prefix) for prefix in (
            "/taiwan-compatriot-permit/", "/vietnamvisa/", "/passport-and-other-visa/", "/chain-store/",
        )):
            return 3
        if path.startswith("/ai/"):
            return 2
        return 1

    @staticmethod
    def section_adjustment(query: str, row: dict, route_match: bool) -> tuple[float, list[str]]:
        """Prefer answer-bearing passages to navigation tiles on the same page.

        Repeated heading ancestry can otherwise make a local CTA score above a
        complete introductory explanation for an unspecific service question.
        This changes rank only; it never upgrades a source's answer eligibility.
        """
        text = row.get("text", "").strip()
        headings = row.get("heading_path") or []
        adjustment, reasons = 0.0, []
        if len(text) < 60:
            adjustment -= 0.012
            reasons.append("short_navigation_or_fragment")
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        if len(lines) >= 4 and "|" not in text:
            navigation_lines = sum(len(line) < 36 and not re.search(r"[。！？；]", line) for line in lines)
            if navigation_lines / len(lines) >= 0.65:
                adjustment -= 0.010
                reasons.append("navigation_heavy_passage")
        geographic = r"台北|臺北|新北|桃園|中壢|南崁|台中|臺中|北屯|文心崇德|松江南京|新埔|板橋|新竹|高雄|香港|澳門|中國大陸"
        if not re.search(geographic, query) and re.search(geographic, " ".join(headings[1:])):
            adjustment -= 0.009
            reasons.append("unrequested_local_subsection")
        if route_match and len(text) >= 80:
            if len(headings) <= 1:
                adjustment += 0.015
                reasons.append("page_introduction")
            last_heading = normalize(headings[-1]) if headings else ""
            query_normalized = normalize(query)
            if len(query_normalized) >= 4 and query_normalized in last_heading:
                adjustment += 0.008
                reasons.append("matching_question_heading")
            if row.get("source_url") == "https://yesvisa.org/taiwan-compatriot-permit/" and re.search(r"怎麼辦|如何申請|辦理流程|步驟完成申請|先確認案件", last_heading):
                adjustment += 0.010
                reasons.append("application_overview")
        return adjustment, reasons

    def search(self, query: str, top_k: int = 3, include_reference: bool = False, hybrid: bool = True) -> list[dict]:
        import numpy as np

        query = query.strip()
        if not query or top_k < 1:
            return []
        if len(self.model.tokenizer(query, truncation=False, add_special_tokens=True)["input_ids"]) > self.model.max_seq_length:
            raise ValueError("Query exceeds the configured tokenizer limit")
        with self.lock:
            query_vector = self.model.encode(
                [query], normalize_embeddings=True, convert_to_numpy=True, show_progress_bar=False,
            ).astype(np.float32, copy=False)
            dense_scores, dense_ids = self.index.search(query_vector, self.index.ntotal)
        dense = {int(i): float(s) for i, s in zip(dense_ids[0], dense_scores[0]) if i >= 0}
        opening_question = bool(OPENING_QUESTION.search(query))
        human_required = needs_human(query)
        review_reason = "friday_24h_source_conflict" if human_required else None
        if self.xinpu_planned and "新埔" in query and not opening_question:
            human_required = True
            review_reason = "named_branch_not_operating"
        allowed = {
            i for i, row in enumerate(self.rows)
            if include_reference or (row.get("answer_eligible") is True and (not self.planned(row) or opening_question))
        }
        dense_order = [int(i) for i in dense_ids[0] if int(i) in allowed]
        lexical_scores = self.lexical.search(query) if hybrid else {}
        lexical_order = sorted((i for i in lexical_scores if i in allowed), key=lambda i: (-lexical_scores[i], i))
        ranks = defaultdict(float)
        for rank, i in enumerate(dense_order, 1):
            ranks[i] += 1.0 / (60 + rank)
        for rank, i in enumerate(lexical_order, 1):
            ranks[i] += 0.8 / (60 + rank)
        route_url, matched_phrase = self.router.match(query) if hybrid else (None, None)
        sunday_ids = set()
        if hybrid and (not route_url or route_url in _TC_INTENTS):
            guide = taichung_guide(query)
            if guide and allowed.intersection(self.url_rows.get(guide, ())):
                route_url, matched_phrase = guide, "district:" + guide.rstrip("/").rsplit("/", 1)[-1]
                if re.search(r"週日|周日|星期[日天]|禮拜[日天]|週天", query):
                    sunday_ids = allowed.intersection(self.url_rows.get(_TC_SUNDAY, ()))
        if hybrid and not human_required and not opening_question and (not route_url or route_url in _TC_INTENTS):
            local = permit_location_source(query)
            # Even with include_reference, never boost an unverified/closed store.
            if local and any(
                i in allowed and self.rows[i].get("answer_eligible") is True
                and not self.planned(self.rows[i])
                and ("/chain-store/" not in local or (
                    self.rows[i].get("operating_status") == "operating"
                    and (self.rows[i].get("branch_id") or "").split("#")[0] == local
                )) for i in self.url_rows.get(local, ())
            ):
                route_url, matched_phrase = local, "location:" + local.rstrip("/").split("/")[-1]
        route_ids = set(self.url_rows.get(route_url, []))
        if hybrid and not human_required and not opening_question:
            service = taichung_service_source(query)
            if service:
                candidates = {
                    i for i in self.url_rows.get(service, ()) if i in allowed
                    and self.rows[i].get("answer_eligible") is True
                    and not self.rows[i].get("requires_human") and not self.planned(self.rows[i])
                    and dense.get(i, -1.0) >= self.min_dense_score
                }
                if candidates:
                    route_url, matched_phrase = service, "taichung:" + normalize(query)
                    route_ids = candidates
        section_changes = {}
        for i in ranks:
            if hybrid:
                ranks[i] += self.source_priority(self.rows[i]) * 0.0002
            if i in route_ids:
                ranks[i] += 0.04
            if i in sunday_ids:
                ranks[i] += 0.025
            if hybrid:
                section_changes[i] = self.section_adjustment(query, self.rows[i], i in route_ids)
                ranks[i] += section_changes[i][0]
        ordered = sorted(ranks, key=lambda i: (-ranks[i], -dense[i], self.rows[i]["id"]))
        result = []
        seen_urls = set()
        for i in ordered:
            row = self.rows[i]
            url = canonical_url(row["source_url"])
            if url in seen_urls:
                continue
            seen_urls.add(url)
            confidence_ok = dense[i] >= self.min_dense_score
            eligible = (
                row.get("answer_eligible") is True and confidence_ok
                and not row.get("requires_human") and not human_required
                and (not self.planned(row) or opening_question)
            )
            result.append({
                **row,
                "score": round(dense[i], 7),
                "dense_score": round(dense[i], 7),
                "lexical_score": round(lexical_scores.get(i, 0.0), 7),
                "rank_score": round(ranks[i], 9),
                "section_rank_adjustment": section_changes.get(i, (0.0, []))[0],
                "section_rank_reasons": section_changes.get(i, (0.0, []))[1],
                "answer_eligible": eligible,
                "requires_human": bool(row.get("requires_human") or human_required),
                "query_review_reason": review_reason,
                "source_answer_eligible": row.get("answer_eligible") is True,
                "confidence_status": "above_threshold" if confidence_ok else "low_confidence",
                "min_dense_score": self.min_dense_score,
                "intent_route": route_url,
                "matched_intent_phrase": matched_phrase,
                "route_boost_applied": i in route_ids,
                "operating_status": "planned" if self.planned(row) else row.get("operating_status", "not_applicable"),
                "retrieval_method": "bge-m3_dense+unicode_bigram_bm25+rrf+intent_route" if hybrid else "bge-m3_dense",
                "embedding_model": MODEL_ID,
                "embedding_model_revision": MODEL_REVISION,
            })
            if len(result) >= top_k:
                break
        return result


_engine = None
_engine_lock = threading.Lock()


def get_engine() -> RetrievalEngine:
    global _engine
    if _engine is None:
        with _engine_lock:
            if _engine is None:
                base = Path(__file__).resolve().parent.parent
                index_dir = os.environ.get("YESVISA_INDEX_DIR", str(base / "datasets/v4/index"))
                candidate_model = base / "embedding_build/model"
                model_path = os.environ.get("BGE_M3_MODEL_PATH") or (str(candidate_model) if candidate_model.exists() else None)
                intent_path = os.environ.get("YESVISA_INTENT_PATH", str(base / "datasets/v4/intent-retrieval.draft.jsonl"))
                _engine = RetrievalEngine(
                    index_dir=index_dir, model_path=model_path, intent_path=intent_path,
                    min_dense_score=float(os.environ.get("YESVISA_MIN_DENSE_SCORE", "0.48")),
                    threads=int(os.environ.get("YESVISA_SEARCH_THREADS", "2")),
                )
    return _engine


def search(query: str, top_k: int = 3, include_reference: bool = False) -> list[dict]:
    return get_engine().search(query, top_k=top_k, include_reference=include_reference)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--index", type=Path, required=True)
    parser.add_argument("--model-path", type=Path)
    parser.add_argument("--intents", type=Path)
    parser.add_argument("--query", action="append", required=True)
    parser.add_argument("--top-k", type=int, default=3)
    parser.add_argument("--include-reference", action="store_true")
    parser.add_argument("--dense-only", action="store_true")
    parser.add_argument("--min-dense-score", type=float, default=0.48)
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    engine = RetrievalEngine(args.index, args.model_path, args.intents, min_dense_score=args.min_dense_score)
    results = [{"query": query, "hits": engine.search(query, args.top_k, args.include_reference, not args.dense_only)} for query in args.query]
    payload = json.dumps({"model_id": MODEL_ID, "model_revision": MODEL_REVISION, "results": results}, ensure_ascii=False, indent=2) + "\n"
    if args.output:
        args.output.write_text(payload, encoding="utf-8")
    else:
        print(payload)


if __name__ == "__main__":
    main()
