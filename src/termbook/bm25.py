"""의존성 없는 BM25. 한글은 글자 bigram, 질문 어미 bigram은 stop 처리."""
from __future__ import annotations
import math
import re
from collections import Counter

_TOKEN = re.compile(r"[A-Za-z0-9_\-.]+|[가-힣]+")
# 질문 어미/조사 성격의 흔한 bigram (검색 변별력 없음)
STOP = frozenset(
    "어떻 떻게 하나 나요 되나 되면 인가 가요 있나 얼마 마인 언제 며칠 안에 먼저 하죠 해야 "
    "무엇 엇인 엇이 이었 었나 가능 능한 한가 에서 에는 하면 하는 는지 지요 주세 세요 해줘 "
    "대해 에게 어디 어느 무슨 어떤 으로 해도 알려 려줘 해서 몇 야 하 "
    "뭐 뭘 하고 있는 있어 인지 디에 어야 "
    "뭐야 뭔가 뭔지 뜻 뜻이 뜻은 의미 인가요 한가요 인데 인지요 쓰면 좋은 은가 은지".split()
)


def tokenize(text: str) -> list[str]:
    out: list[str] = []
    for m in _TOKEN.findall(text.lower()):
        if "가" <= m[0] <= "힣":
            out.extend([m] if len(m) == 1 else [m[i:i + 2] for i in range(len(m) - 1)])
        else:
            out.append(m)
    return [t for t in out if t not in STOP]


class BM25:
    def __init__(self, docs: list[str], k1: float = 1.5, b: float = 0.75):
        self.k1, self.b = k1, b
        self.tf = [Counter(tokenize(d)) for d in docs]
        self.len = [sum(c.values()) for c in self.tf]
        self.avg = (sum(self.len) / len(docs)) if docs else 0.0
        self.n = len(docs)
        df: Counter = Counter()
        for c in self.tf:
            # 문서 빈도(df)는 단어가 나온 문서 수다. 각 문서의 Counter에 같은 단어가 여러 번 있어도 keys()를 쓰므로 df는 그 문서에서 한 번만 증가한다.
            df.update(c.keys())
        self.df = df

    def idf(self, term: str) -> float:
        # 인덱스에 없는 용어는 df=0 -> 가장 희귀한 용어로 취급
        d = self.df.get(term, 0)
        return math.log(1 + (self.n - d + 0.5) / (d + 0.5))

    def score(self, q_tokens: list[str], i: int) -> float:
        s, tf, dl = 0.0, self.tf[i], self.len[i]
        # 질문에서 같은 토큰을 반복해도 가중치가 중복되지 않는다. 빈도 보정은 질문이 아니라 각 문서에 나타난 횟수에 적용한다.
        for t in set(q_tokens):
            f = tf.get(t, 0)
            if f:
                s += self.idf(t) * f * (self.k1 + 1) / (
                    f + self.k1 * (1 - self.b + self.b * dl / self.avg))
        return s

    def search(self, query: str, k: int = 3) -> list[tuple[int, float]]:
        q = tokenize(query)
        ranked = sorted(((i, self.score(q, i)) for i in range(self.n)),
                        key=lambda x: -x[1])
        return [r for r in ranked[:k] if r[1] > 0]
