"""Deterministic scoring for the synthetic DocPilot benchmark. No model calls."""
from math import ceil
import re
from statistics import mean


def validate(corpus):
    docs = corpus["documents"]
    pages = {code + str(i): text for code, doc in docs.items()
             for i, text in enumerate(doc["pages"], 1)}
    cases = corpus["cases"]
    if len({c["id"] for c in cases}) != len(cases) or not all(c["question"].strip() for c in cases):
        raise ValueError("Cases need unique IDs and non-empty questions")
    if {bool(c["pages"]) for c in cases} != {True, False}:
        raise ValueError("Include both answerable and unanswerable cases")
    for case in cases:
        expected = set(case["pages"])
        if (not expected <= pages.keys() or len(expected) != len(case["pages"])
                or bool(expected) != bool(case["keywords"]) or len(expected) > 4):
            raise ValueError("Invalid evidence: " + case["id"])
        if any(not word or not any(contains(pages[p], word) for p in expected)
               for word in case["keywords"]):
            raise ValueError("Keyword missing from evidence: " + case["id"])


def contains(text, word):
    text = "".join(text.split())
    if word.isdecimal():
        return bool(re.search(r"(?<!\d)" + word + r"(?!\d)", text))
    return word in text


def recall(pages, hits):
    if not pages:
        return None
    return len(set(pages).intersection(h["page"] for h in hits[:4])) / len(set(pages))


def score(case, row):
    pages = set(case["pages"])
    citations = row.get("citations", [])
    cited = {c["page"] for c in citations if c["valid"]}
    missing = [key for key in case["keywords"] if not contains(row.get("answer", ""), key)]
    if row.get("error"):
        status = "请求失败"
    elif not pages:
        status = "正确拒答" if not row["answered"] and not citations else "无据作答"
    elif not row["answered"]:
        status = "有据拒答"
    elif not all(c["valid"] for c in citations) or cited != pages:
        status = "引用偏差"
    elif missing:
        status = "关键词缺失"
    else:
        status = "标注匹配"
    return {
        **case, **row, "status": status, "missing": missing,
        "vector_recall": recall(pages, row["vector"]),
        "hybrid_recall": recall(pages, row["hybrid"]),
        "citation_recall": len(cited & pages) / len(pages) if pages else None,
    }


def retrieval(rows, method):
    ranks = [next((i for i, hit in enumerate(row[method][:4], 1) if hit["page"] in row["pages"]), 0)
             for row in rows]
    return {
        "recall_at_4": mean(row[method + "_recall"] for row in rows),
        "hit_at_1": ranks.count(1) / len(ranks),
        "mrr_at_4": mean(1 / rank if rank else 0 for rank in ranks),
        "complete": sum(row[method + "_recall"] == 1 for row in rows),
    }


def timing(rows, key):
    values = sorted(r[key] for r in rows if r.get(key) is not None and not r.get("error"))
    return {"n": len(values), **{
        f"p{p}": values[ceil(len(values) * p / 100) - 1] if values else None for p in (50, 95)
    }}


def evaluate(corpus, raw):
    validate(corpus)
    if [r["id"] for r in raw["results"]] != [c["id"] for c in corpus["cases"]]:
        raise ValueError("Incomplete or misaligned case results")
    rows = [score(c, r) for c, r in zip(corpus["cases"], raw["results"], strict=True)]
    positive = [r for r in rows if r["pages"]]
    negative = [r for r in rows if not r["pages"]]
    metrics = {
        "positive": len(positive), "negative": len(negative),
        "vector": retrieval(positive, "vector"), "hybrid": retrieval(positive, "hybrid"),
        "citation_recall": mean(r["citation_recall"] for r in positive),
        "matched": sum(r["status"] == "标注匹配" for r in positive),
        "refused": sum(r["status"] == "正确拒答" for r in negative),
        "errors": sum(r["status"] == "请求失败" for r in rows),
        "first_ms": timing(rows, "first_ms"), "total_ms": timing(rows, "total_ms"),
    }
    warnings = []
    if metrics["errors"]:
        warnings.append("有请求失败，请检查本机服务与流式响应。")
    if metrics["hybrid"]["recall_at_4"] < max(0.90, metrics["vector"]["recall_at_4"]):
        warnings.append("混合检索的 Recall@4 低于 90% 或低于纯向量基线。")
    for r in rows:
        if r["status"] == "无据作答":
            warnings.append(r["id"] + " 缺少依据，系统仍然给出了答案。")
        if any(not c["valid"] for c in r.get("citations", [])):
            warnings.append(r["id"] + " 引文无法在对应原文页逐字核实。")
        if r["group"] in ("原文定位", "长页短语") and r["status"] != "标注匹配":
            warnings.append(r["id"] + " 原文定位未通过。")
    return {**{k: v for k, v in raw.items() if k != "results"}, "documents": corpus["documents"],
            "rows": rows, "metrics": metrics, "warnings": warnings}
