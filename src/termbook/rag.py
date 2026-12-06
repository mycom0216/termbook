"""검색 -> 근거 인용 답변. 근거가 약하면 기권하고, 약어가 여러 도메인에서 쓰이면 모호함을 표시한다."""
from __future__ import annotations
import re
from dataclasses import dataclass, field, asdict
from pathlib import Path

from .bm25 import BM25, tokenize
from .chunker import Chunk, load_chunks

DEFAULT_DATA = Path(__file__).resolve().parents[2] / "data" / "glossary"
SECOND_RATIO = 0.5  # 본문에 두 번째 청크를 넣는 최소 점수 비율
ABSTAIN_MSG = "용어집에서 답을 찾지 못했습니다. 용어집 담당자에게 문의하세요."

# 영문 약어 후보: 앞뒤가 영숫자가 아닌 2~8자 영문 단어
_ACRONYM = re.compile(r"(?<![A-Za-z0-9])[A-Za-z][A-Za-z0-9]{1,7}(?![A-Za-z0-9])")
# 질문 안에서 도메인을 가리키는 표현 (도메인 이름 자체에 더해 사용)
DOMAIN_ALIASES = {
    "고객지원": ("고객 지원", "상담"),
    "데이터": ("분석",),
}
# 렌더링에서 제외할 필드 (제목 줄에 이미 표시)
_HIDDEN_FIELDS = ("도메인", "약어")


@dataclass
class Citation:
    chunk_id: str
    doc: str
    heading: str
    score: float | None


@dataclass
class Answer:
    question: str
    abstained: bool
    ambiguous: bool
    text: str
    coverage: float | None
    citations: list[Citation] = field(default_factory=list)
    candidates: list[dict] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


def candidate_of(c: Chunk, term: str) -> dict:
    return {
        "term": term,
        "domain": c.fields.get("도메인", ""),
        "expansion": c.fields.get("풀이", ""),
        "description": c.fields.get("설명", ""),
        "chunk_id": c.id,
    }


class TermBook:
    def __init__(self, chunks: list[Chunk], min_coverage: float = 0.25, top_k: int = 3):
        self.chunks, self.min_coverage, self.top_k = chunks, min_coverage, top_k
        self.index = BM25([f"{c.doc} {c.title} {c.heading} {c.text}" for c in chunks])
        self.acronyms: dict[str, list[Chunk]] = {}
        for c in chunks:
            for a in c.fields.get("약어", "").split(","):
                a = a.strip().upper()
                if a:
                    self.acronyms.setdefault(a, []).append(c)

    @classmethod
    def from_dir(cls, path: str | Path = DEFAULT_DATA, **kw) -> "TermBook":
        return cls(load_chunks(path), **kw)

    def chunk_ids(self) -> set[str]:
        return {c.id for c in self.chunks}

    # ---- 약어 조회 -------------------------------------------------------
    # 약어 검색 결과가 여러 개면 각 정의를 근거와 함께 후보로 유지합니다.
    # 문서에 약어가 등장했다는 사실만으로 질문이 어느 업무 영역을 뜻하는지 정할 수는 없습니다.
    def lookup(self, term: str) -> list[dict]:
        """약어(대소문자 무시) 또는 용어 제목과 일치하는 모든 항목. 결정적 조회."""
        t = term.strip()
        found = list(self.acronyms.get(t.upper(), []))
        for c in self.chunks:
            if c.heading == t and c not in found:
                found.append(c)
        return [candidate_of(c, t) for c in found]

    def _known_acronyms(self, question: str) -> list[str]:
        seen: list[str] = []
        for m in _ACRONYM.findall(question):
            a = m.upper()
            if a in self.acronyms and a not in seen:
                seen.append(a)
        return seen

    def _domains(self, a: str) -> set[str]:
        return {c.fields.get("도메인", "") for c in self.acronyms[a]}

    @staticmethod
    def _mentions_domain(question: str, domain: str) -> bool:
        names = (domain,) + DOMAIN_ALIASES.get(domain, ())
        return any(n in question for n in names)

    # ---- 질의 ----------------------------------------------------------
    def _coverage(self, q_tokens: list[str], chunk_idx: int) -> float:
        """질의 용어 중 이 청크가 덮는 IDF 가중 비율. 코퍼스에 없는 용어는 미충족으로 계산."""
        uniq = set(q_tokens)
        total = sum(self.index.idf(t) for t in uniq)
        hit = sum(self.index.idf(t) for t in uniq if t in self.index.tf[chunk_idx])
        return hit / total if total else 0.0

    def ask(self, question: str) -> Answer:
        found = self._known_acronyms(question)
        # 약어가 여러 도메인에 있는 경우만 별도 규칙으로 해소한다. 문서에 단어가 많이 나온다는 이유만으로 모호한 약어의 뜻을 추측하지 않는다.
        ambiguous = [a for a in found if len(self._domains(a)) > 1]
        if not ambiguous:
            return self._search_answer(question)

        # 모호한 약어가 있으면 결정적 경로. 풀이 근거는 두 가지:
        # (1) 질문에 후보 도메인 이름이 정확히 하나 들어 있다.
        # (2) 같은 질문의 모호하지 않은 약어(예: CI/CD 의 CD)가 속한 도메인과 후보 도메인이 하나만 겹친다.
        plain = [a for a in found if a not in ambiguous]
        context = {self.acronyms[a][0].fields.get("도메인", "") for a in plain}
        chosen: dict[str, Chunk] = {a: self.acronyms[a][0] for a in plain}
        still: list[str] = []
        for a in ambiguous:
            cands = self.acronyms[a]
            matched = [c for c in cands
                       if self._mentions_domain(question, c.fields.get("도메인", ""))]
            # 명시된 도메인이 둘 이상이면 다른 약어로 하나를 추측하지 않는다.
            if not matched:
                matched = [c for c in cands if c.fields.get("도메인", "") in context]
            if len(matched) == 1:
                chosen[a] = matched[0]
            else:
                still.append(a)
        resolved = [chosen[a] for a in found if a in chosen]
        if still:
            return self._ambiguous_answer(question, still, resolved)
        return self._resolved_answer(question, resolved)

    def _ambiguous_answer(self, question: str, acronyms: list[str],
                          resolved: list[Chunk] | None = None) -> Answer:
        cands: list[dict] = []
        cites: list[Citation] = []
        lines: list[str] = []
        for a in acronyms:
            lines.append(f"'{a}'은(는) 도메인에 따라 뜻이 다릅니다. 질문에 도메인을 함께 적어 주세요.")
            for c in self.acronyms[a]:
                cd = candidate_of(c, a)
                cands.append(cd)
                cites.append(Citation(c.id, c.doc, c.heading, None))
                lines.append(f"- [{c.id}] ({cd['domain']}) {cd['expansion']}: {cd['description']}")
        for c in resolved or []:
            cands.append(candidate_of(c, c.heading))
            cites.append(Citation(c.id, c.doc, c.heading, None))
            lines.append("")
            lines.append(self._render(c))
        return Answer(question, False, True, "\n".join(lines), None, cites, cands)

    def _resolved_answer(self, question: str, chunks: list[Chunk]) -> Answer:
        text = "\n\n".join(self._render(c) for c in chunks)
        cites = [Citation(c.id, c.doc, c.heading, None) for c in chunks]
        cands = [candidate_of(c, c.heading) for c in chunks]
        return Answer(question, False, False, text, None, cites, cands)

    def _search_answer(self, question: str) -> Answer:
        hits = self.index.search(question, self.top_k)
        if not hits:
            return Answer(question, True, False, ABSTAIN_MSG, 0.0)
        q = tokenize(question)
        # 최고 순위 문서가 있다는 것과 답할 근거가 충분하다는 것은 다르다. 순위는 상대 점수, 커버리지는 질문 핵심어가 얼마나 실제로 포함됐는지 나타내는 별도 관문이다.
        cov = self._coverage(q, hits[0][0])
        if cov < self.min_coverage:
            return Answer(question, True, False, ABSTAIN_MSG, round(cov, 3))
        # 인용 목록은 상위 검색 후보를 보여 주고 본문은 더 엄격하게 고른 청크만 담는다. 호출자는 인용에 등장한 모든 문서가 본문에 실렸다고 가정하면 안 된다.
        cites = [Citation(self.chunks[i].id, self.chunks[i].doc,
                          self.chunks[i].heading, round(s, 3)) for i, s in hits]
        shown = [hits[0][0]]
        # 두 번째 청크는 (1) 1위 점수의 SECOND_RATIO 배 이상이고 (2) 그 자체로도
        # 커버리지 임계값을 넘을 때만 본문에 포함 (질문 어미만 겹친 무관한 항목 제외)
        if (len(hits) > 1 and hits[1][1] >= SECOND_RATIO * hits[0][1]
                and self._coverage(q, hits[1][0]) >= self.min_coverage):
            shown.append(hits[1][0])
        text = "\n\n".join(self._render(self.chunks[i]) for i in shown)
        cands = [candidate_of(self.chunks[i], self.chunks[i].heading) for i in shown]
        return Answer(question, False, False, text, round(cov, 3), cites, cands)

    @staticmethod
    def _render(c: Chunk) -> str:
        head = f"[{c.id}] {c.heading} ({c.fields.get('도메인', '')})"
        body = [f"- {k}: {v}" for k, v in c.fields.items() if k not in _HIDDEN_FIELDS]
        return "\n".join([head] + body)
