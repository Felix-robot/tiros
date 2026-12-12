from dataclasses import dataclass


@dataclass(frozen=True)
class RetrievalEvaluation:
    baseline_recall_at_k: float
    hybrid_recall_at_k: float
    query_count: int
    passed: bool


def evaluate_recall(
    judgments: dict[str, set[str]],
    baseline_rankings: dict[str, list[str]],
    hybrid_rankings: dict[str, list[str]],
    *,
    k: int = 10,
) -> RetrievalEvaluation:
    def recall(rankings: dict[str, list[str]]) -> float:
        values: list[float] = []
        for query_id, relevant in judgments.items():
            if not relevant:
                continue
            found = set(rankings.get(query_id, [])[:k]) & relevant
            values.append(len(found) / len(relevant))
        return sum(values) / len(values) if values else 0.0

    baseline = recall(baseline_rankings)
    hybrid = recall(hybrid_rankings)
    return RetrievalEvaluation(
        baseline_recall_at_k=baseline,
        hybrid_recall_at_k=hybrid,
        query_count=len(judgments),
        passed=hybrid >= baseline,
    )
