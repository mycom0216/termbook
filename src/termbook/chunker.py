"""용어집 마크다운을 '## 용어' 단위 청크로 분할한다. 청크 ID는 '문서#용어'.

각 청크 본문은 '- 키: 값' 줄로 이뤄지며, 이를 fields 딕셔너리로 파싱한다.
필수 키: 도메인, 풀이, 설명 / 선택 키: 약어, 예시
"""
from __future__ import annotations
import re
from dataclasses import dataclass, field
from pathlib import Path

_FIELD = re.compile(r"^-\s*([^:：]+?)\s*[:：]\s*(.*)$")
REQUIRED_FIELDS = ("도메인", "풀이", "설명")


@dataclass(frozen=True)
class Chunk:
    id: str
    doc: str
    heading: str
    text: str
    title: str = ""
    fields: dict = field(default_factory=dict)


def parse_fields(body: str) -> dict:
    out: dict = {}
    for line in body.splitlines():
        m = _FIELD.match(line.strip())
        if m:
            out[m.group(1)] = m.group(2).strip()
    return out


def split_markdown(doc: str, text: str) -> list[Chunk]:
    chunks: list[Chunk] = []
    heading, buf, title = "개요", [], ""

    # 다음 제목을 만나기 전에 이전 섹션의 본문을 청크로 확정한다. 반복문이 끝난 뒤에도 호출해 마지막 섹션을 빠뜨리지 않는다.
    def flush() -> None:
        body = "\n".join(buf).strip()
        if body:
            chunks.append(Chunk(f"{doc}#{heading}", doc, heading, body, title,
                                parse_fields(body)))

    for line in text.splitlines():
        if line.startswith("## "):
            flush()
            heading, buf[:] = line[3:].strip(), []
        elif line.startswith("# "):
            title = line[2:].strip()
        else:
            buf.append(line)
    flush()
    return chunks


def load_chunks(root: str | Path) -> list[Chunk]:
    out: list[Chunk] = []
    # 파일 순서가 고정되면 청크 순서도 고정된다. BM25 동점에서는 원래 순서가 유지되므로 재실행 시 같은 순위를 얻는 데 중요하다.
    for p in sorted(Path(root).glob("*.md")):
        out.extend(split_markdown(p.stem, p.read_text(encoding="utf-8")))
    return out
