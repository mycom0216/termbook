# TermBook

사내 용어집·약어 RAG — **근거 인용 + 근거 없으면 기권 + 같은 약어가 여러 도메인이면 모든 뜻을 나열(모호성 표시)**. 외부 의존성 없음(Python 표준 라이브러리).

> 코퍼스(용어 39개)와 골든셋은 작성자가 만든 **가상 데이터**입니다.

## 실행
저장소 루트에서 경로를 지정한 뒤 실행합니다.

- Windows PowerShell: `$env:PYTHONPATH = 'src'`
- macOS / Linux: `export PYTHONPATH=src`

```bash
python -m termbook ask "PG가 뭐야?"                 # 결제/데이터 두 뜻을 모두 보여 줌
python -m termbook ask "결제 쪽에서 PG는 무슨 뜻인가요?"  # 도메인 단서로 해소
python -m termbook lookup PG                        # 검색 없는 결정적 조회
python -m termbook eval                             # 골든셋 평가
python -m termbook serve                            # http://127.0.0.1:8000
python -m unittest discover -s tests
```

## 구조
```
data/glossary/   가상 용어집 6개 (dev·ops·payment·data·security·support)
src/termbook/    chunker · bm25 · rag · evaluate · cli · server
eval/golden.json 골든셋 25문항 (가능 16 + 모호 3 + 불가 6)
docs/            요구사항 분석서·명세서, 개발일정표, 포트폴리오, 순서도, 데이터정의서
```

## 동작
1. 질문에서 영문 약어를 뽑아 약어 색인과 대조한다.
2. 약어가 2개 이상 도메인에 정의돼 있으면 후보를 모두 나열하고 `ambiguous=true`. 질문에 후보 도메인이 정확히 하나 있으면 그 뜻으로 확정한다. 후보 도메인이 명시되지 않았을 때만 같이 쓰인 모호하지 않은 약어(예: CI/CD의 CD)를 단서로 쓴다. 도메인이 둘 이상 명시되면 다른 약어가 등장해도 후보를 모두 남긴다.
3. 그 외에는 BM25(한글 bigram) 상위 3개 청크 → IDF 가중 커버리지 검사(0.25 미만이면 기권) → 필드 원문과 출처 ID(`문서#용어`)로 답변.

## 현재 평가 (가상 데이터, 회귀 방지용)
hit@1 1.00 · hit@3 1.00 · 오기권 0 · 오모호 0 · 모호성 정확도 1.00 · 기권 정확도 1.00 (주제 근접 3/3)
단위·회귀 테스트 22개 통과. **기권 임계값 여유가 작다**(답변 불가 최대 0.24 vs 임계값 0.25) — 자세한 한계는 [포트폴리오](docs/04_포트폴리오.md) 참고.

## 문서
- [요구사항 분석서](docs/01_요구사항분석서.md)
- [요구사항 명세서](docs/02_요구사항명세서.md)
- [개발 일정표](docs/03_개발일정표.md)
- [포트폴리오](docs/04_포트폴리오.md)
- [순서도](docs/05_순서도.md)
- [데이터 정의서](docs/06_데이터정의서.md)
