"""골든셋 평가.

항목 종류
- 답변 가능: expect_doc 있음 (모호하지 않아야 함. 도메인을 적어 모호성을 푼 질문 포함)
- 모호: expect_ambiguous=true, expect_docs=[...]  (ambiguous 로 표시되고 모든 후보 문서를 인용해야 함)
- 답변 불가: expect_doc 없음 (기권해야 함). near=true 는 코퍼스와 주제가 가까운 항목.
"""
from __future__ import annotations
import json
from pathlib import Path

from .rag import TermBook

DEFAULT_GOLDEN = Path(__file__).resolve().parents[2] / "eval" / "golden.json"


def run_eval(mate: TermBook, golden_path: str | Path = DEFAULT_GOLDEN) -> dict:
    items = json.loads(Path(golden_path).read_text(encoding="utf-8"))
    # 답변 가능·모호·답변 불가의 성공 기준은 다르므로 분모를 나눈다. 주제는 비슷하지만 근거가 없는 near 사례는 기권 동작을 따로 확인한다.
    amb = [i for i in items if i.get("expect_ambiguous")]
    ans = [i for i in items if i.get("expect_doc") and not i.get("expect_ambiguous")]
    una = [i for i in items if not i.get("expect_doc") and not i.get("expect_ambiguous")]
    near = [i for i in una if i.get("near")]

    h1 = h3 = false_abstain = false_amb = 0
    misses, ans_cov, una_cov = [], [], []
    for it in ans:
        a = mate.ask(it["question"])
        docs = [c.doc for c in a.citations]
        if a.coverage is not None:
            ans_cov.append(a.coverage)
        false_abstain += a.abstained
        false_amb += a.ambiguous
        h1 += docs[:1] == [it["expect_doc"]]
        if it["expect_doc"] in docs[:3]:
            h3 += 1
        else:
            misses.append(it["question"])

    amb_ok, amb_fail = 0, []
    for it in amb:
        a = mate.ask(it["question"])
        docs = {c.doc for c in a.citations}
        # 모호하다는 표시만으로는 통과하지 않는다. 독자가 뜻을 구분할 수 있도록 골든셋의 후보 문서가 모두 인용돼야 한다.
        if a.ambiguous and set(it["expect_docs"]) <= docs:
            amb_ok += 1
        else:
            amb_fail.append(it["question"])

    abstained = {}
    for it in una:
        a = mate.ask(it["question"])
        if a.coverage is not None:
            una_cov.append(a.coverage)
        abstained[it["question"]] = a.abstained

    n = max(len(ans), 1)
    return {
        "answerable": len(ans), "ambiguous_cases": len(amb),
        "unanswerable": len(una), "near_topic_unanswerable": len(near),
        "hit@1": round(h1 / n, 3), "hit@3": round(h3 / n, 3),
        "false_abstain_rate": round(false_abstain / n, 3),
        "false_ambiguity_rate": round(false_amb / n, 3),
        "ambiguity_accuracy": round(amb_ok / max(len(amb), 1), 3),
        "abstain_accuracy": round(sum(abstained.values()) / max(len(una), 1), 3),
        "near_topic_abstain_accuracy": round(
            sum(abstained[i["question"]] for i in near) / max(len(near), 1), 3),
        "min_answerable_coverage": round(min(ans_cov), 3) if ans_cov else None,
        "max_unanswerable_coverage": round(max(una_cov), 3) if una_cov else None,
        "threshold": mate.min_coverage,
        "misses": misses,
        "ambiguity_failures": amb_fail,
        "not_abstained": [q for q, v in abstained.items() if not v],
    }
