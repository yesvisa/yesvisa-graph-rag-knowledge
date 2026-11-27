"""Run offline reference answers and structural integrity checks from the unpacked directory."""
import json
import sqlite3
from pathlib import Path
from reference import answer, KB, ROOT, INDEX
def read(name):return json.loads((ROOT/name).read_text())
def lines(name):return [json.loads(l) for l in (ROOT/name).read_text().splitlines()]
def check_assets():
    assert len(INDEX)==len({i["canonical_url"] for i in KB["intents"]})==5
    assert len(KB["branches"])==8 and sum(b["status"]=="operating" for b in KB["branches"])==7
    assert len(KB["prices"]["rows"])==6 and all(len(v)==3 for v in KB["prices"]["rows"].values())
    nodes=lines("kg-nodes.jsonl");ids={n["id"] for n in nodes};edges=lines("kg-edges.jsonl")
    assert len(ids)==len(nodes)
    assert all(e["subject"] in ids and e["object"] in ids for e in edges)
    assert len({(e["subject"],e["predicate"],e["object"]) for e in edges})==len(edges)
    for i in INDEX.values():
        assert all(k in ids for k in i["service_ids"]+i["question_ids"])
        assert all(k in KB["rules"] for k in i["rule_refs"])
        assert [e["object"] for e in edges if e["subject"]=="urn:yesvisa:permit-route:"+i["intent_key"] and e["predicate"]=="canonicalAnswer"]==[i["canonical_url"]]
    docs=lines("rag.jsonl");assert len({r["id"] for r in docs})==len(docs) and all(r["text"] for r in docs)
    for f in read("faq-plan.json"):
        markup=read(f["file"]);assert markup["@context"]=="https://schema.org" and markup["@type"]=="FAQPage" and markup["url"]==f["canonical"] and markup["@id"]==f["recommended_id"]
        for q in markup["mainEntity"]:
            assert q["@type"]=="Question" and q["name"] and q["acceptedAnswer"]["@type"]=="Answer" and q["acceptedAnswer"]["text"]
def import_twice():
    """Verify upsert keys and graph references in an in-memory staging database."""
    con=sqlite3.connect(":memory:")
    try:
        con.executescript("""
          PRAGMA foreign_keys=ON;
          CREATE TABLE routes(url TEXT PRIMARY KEY, body TEXT NOT NULL);
          CREATE TABLE docs(id TEXT PRIMARY KEY, body TEXT NOT NULL);
          CREATE TABLE nodes(id TEXT PRIMARY KEY, body TEXT NOT NULL);
          CREATE TABLE edges(s TEXT REFERENCES nodes(id), p TEXT, o TEXT REFERENCES nodes(id), PRIMARY KEY(s,p,o));
        """)
        tables=[("routes","url",KB["intents"],"canonical_url"),("docs","id",lines("rag.jsonl"),"id"),("nodes","id",lines("kg-nodes.jsonl"),"id")]
        edges=lines("kg-edges.jsonl")
        for _ in range(2):
            with con:
                for table,key,rows,field in tables:
                    con.executemany(f"INSERT INTO {table} VALUES(?,?) ON CONFLICT({key}) DO UPDATE SET body=excluded.body",[(r[field],json.dumps(r,ensure_ascii=False)) for r in rows])
                con.executemany("INSERT INTO edges VALUES(?,?,?) ON CONFLICT DO NOTHING",[(r["subject"],r["predicate"],r["object"]) for r in edges])
        sizes={t:con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0] for t in ("routes","docs","nodes","edges")}
        assert list(sizes.values())==[len(r) for _,_,r,_ in tables]+[len(edges)]
        return sizes
    finally:
        con.close()
def run():
    check_assets()
    sizes=import_twice()
    samples=read("answer-samples.json")["samples"]
    assert all(all(t in s["answer"] for t in s["checks"]["includes"]) and not any(t in s["answer"] for t in s["checks"]["excludes"]) for s in samples)
    cases=read("test-cases.json")
    results=[]
    for c in cases:
        actual=answer(c["question"],c["slots"]);exp=c["expect"]
        ok=(actual["intent"]==exp["intent"] and actual["outcome"]==exp["outcome"]
            and actual["canonical_url"]==INDEX[exp["intent"]]["canonical_url"]
            and all(x in actual["text"] for x in exp["includes"])
            and not any(x in actual["text"] for x in exp["excludes"]))
        results.append({"id":c["id"],"passed":ok,"actual":actual})
        if not ok: print(c["id"],actual,exp)
    report={"mode":"本地客服參考規則、示例語句路由與規格檢查。日期與已知槽位由案例提供；未連線呼叫正式模型、LINE 或向量庫。","cases":len(cases),"passed":sum(r["passed"] for r in results),"structural_checks":"pass","temporary_sqlite_upsert_twice":sizes,"review_answer_samples":len(samples),"results":results}
    (ROOT/"test-results.json").write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n")
    print(f'{report["passed"]}/{len(cases)}')
    return int(report["passed"]!=len(cases))
if __name__=="__main__":raise SystemExit(run())
