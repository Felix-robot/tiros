import math
from collections import defaultdict
from typing import Any


def _metrics(
    cases: list[dict[str, Any]], rankings: dict[str, list[str]], k: int = 10
) -> dict[str, float]:
    recalls: list[float] = []
    ndcgs: list[float] = []
    reciprocal_ranks: list[float] = []
    for case in cases:
        query_id = str(case["query_id"])
        grades = {str(key): int(value) for key, value in case["relevance"].items()}
        relevant = {key for key, value in grades.items() if value >= 2}
        ranked = rankings.get(query_id, [])[:k]
        recalls.append(len(relevant & set(ranked)) / len(relevant) if relevant else 1.0)
        dcg = sum(
            (2 ** grades.get(item, 0) - 1) / math.log2(rank + 2)
            for rank, item in enumerate(ranked)
        )
        ideal = sorted(grades.values(), reverse=True)[:k]
        idcg = sum(
            (2**grade - 1) / math.log2(rank + 2) for rank, grade in enumerate(ideal)
        )
        ndcgs.append(dcg / idcg if idcg else 1.0)
        first = next(
            (rank for rank, item in enumerate(ranked, 1) if item in relevant), None
        )
        reciprocal_ranks.append(1 / first if first else 0.0)
    count = max(1, len(cases))
    return {
        "recall_at_10": sum(recalls) / count,
        "ndcg_at_10": sum(ndcgs) / count,
        "mrr": sum(reciprocal_ranks) / count,
        "case_count": float(len(cases)),
    }


def compare_rankings(
    cases: list[dict[str, Any]],
    baseline: dict[str, list[str]],
    candidate: dict[str, list[str]],
) -> tuple[dict[str, float], dict[str, float], dict[str, Any], bool]:
    baseline_metrics = _metrics(cases, baseline)
    candidate_metrics = _metrics(cases, candidate)
    slices: dict[str, Any] = {}
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for case in cases:
        type_key = f"type:{case.get('request_type', 'OTHER')}"
        circle_key = f"circle:{case.get('circle', 'NONE')}"
        grouped[type_key].append(case)
        grouped[circle_key].append(case)
    for name, rows in grouped.items():
        slices[name] = {
            "baseline": _metrics(rows, baseline),
            "candidate": _metrics(rows, candidate),
        }
    passed = (
        candidate_metrics["recall_at_10"] >= baseline_metrics["recall_at_10"]
        and candidate_metrics["ndcg_at_10"] >= baseline_metrics["ndcg_at_10"]
    )
    return baseline_metrics, candidate_metrics, slices, passed
