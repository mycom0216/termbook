from __future__ import annotations
import argparse
import json
import sys

from .evaluate import run_eval
from .rag import TermBook
from .server import serve


def main(argv: list[str] | None = None) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
    p = argparse.ArgumentParser(prog="termbook")
    sub = p.add_subparsers(dest="cmd", required=True)
    a = sub.add_parser("ask", help="자연어 질문에 근거 인용 답변")
    a.add_argument("question")
    a.add_argument("--format", choices=["text", "json"], default="text")
    lk = sub.add_parser("lookup", help="약어/용어 결정적 조회 (검색 없음)")
    lk.add_argument("term")
    lk.add_argument("--format", choices=["text", "json"], default="text")
    sub.add_parser("eval", help="골든셋 평가")
    sv = sub.add_parser("serve", help="웹 데모 (127.0.0.1)")
    sv.add_argument("--port", type=int, default=8000)
    args = p.parse_args(argv)

    mate = TermBook.from_dir()
    if args.cmd == "ask":
        r = mate.ask(args.question)
        if args.format == "json":
            print(json.dumps(r.to_dict(), ensure_ascii=False, indent=2))
        else:
            print(r.text)
            if r.abstained:
                print("\n(기권)")
            elif r.ambiguous:
                print("\n(모호: 여러 도메인) 근거: " + ", ".join(c.chunk_id for c in r.citations))
            else:
                print("\n근거: " + ", ".join(c.chunk_id for c in r.citations))
        return 0
    if args.cmd == "lookup":
        found = mate.lookup(args.term)
        if args.format == "json":
            print(json.dumps(found, ensure_ascii=False, indent=2))
        elif not found:
            print(f"'{args.term}' 항목이 없습니다.", file=sys.stderr)
        else:
            for c in found:
                print(f"[{c['chunk_id']}] ({c['domain']}) {c['expansion']}: {c['description']}")
        return 0 if found else 1
    if args.cmd == "eval":
        print(json.dumps(run_eval(mate), ensure_ascii=False, indent=2))
        return 0
    serve(mate, args.port)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
