import contextlib
import io
import json
import sys
import threading
import unittest
import urllib.parse
import urllib.request
from http.server import HTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from termbook.bm25 import tokenize
from termbook.chunker import REQUIRED_FIELDS, parse_fields, split_markdown
from termbook.cli import main as cli_main
from termbook.evaluate import run_eval
from termbook.rag import TermBook
from termbook.server import make_handler


class TestCorpus(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mate = TermBook.from_dir()

    def test_corpus_size_and_unique_ids(self):
        ids = [c.id for c in self.mate.chunks]
        self.assertGreaterEqual(len({c.doc for c in self.mate.chunks}), 6)
        self.assertEqual(len(ids), len(set(ids)))

    def test_every_chunk_has_required_fields(self):
        for c in self.mate.chunks:
            for f in REQUIRED_FIELDS:
                self.assertTrue(c.fields.get(f), f"{c.id} 에 {f} 없음")

    def test_chunk_id_is_doc_hash_heading(self):
        self.assertIn("payment#PG", self.mate.chunk_ids())
        self.assertIn("payment#멱등성 키", self.mate.chunk_ids())

    def test_domains_cover_required_four(self):
        domains = {c.fields["도메인"] for c in self.mate.chunks}
        self.assertTrue({"개발", "운영", "결제", "데이터"} <= domains)


class TestUnits(unittest.TestCase):
    def test_tokenize_keeps_acronym_and_drops_question_habits(self):
        t = tokenize("PG가 뭐야?")
        self.assertIn("pg", t)
        self.assertNotIn("뭐야", t)

    def test_parse_fields(self):
        f = parse_fields("- 약어: PG\n- 도메인: 결제\n본문 줄\n- 풀이: Payment Gateway")
        self.assertEqual(f, {"약어": "PG", "도메인": "결제", "풀이": "Payment Gateway"})

    def test_split_markdown_uses_h2_as_term(self):
        cs = split_markdown("d", "# T\n## A\n- 도메인: x\n## B\n- 도메인: y")
        self.assertEqual([c.id for c in cs], ["d#A", "d#B"])
        self.assertEqual(cs[1].fields["도메인"], "y")


class TestAsk(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.mate = TermBook.from_dir()

    def test_plain_answer_cites_source(self):
        a = self.mate.ask("MTTR은 어떻게 계산하나요?")
        self.assertFalse(a.abstained)
        self.assertFalse(a.ambiguous)
        self.assertEqual(a.citations[0].chunk_id, "ops#MTTR")
        self.assertIn("ops#MTTR", a.text)
        self.assertIn("장애 건수로 나누어", a.text)

    def test_ambiguous_pg_lists_all_candidates(self):
        a = self.mate.ask("PG가 뭐야?")
        self.assertTrue(a.ambiguous)
        self.assertFalse(a.abstained)
        self.assertEqual({c.doc for c in a.citations}, {"payment", "data"})
        self.assertIn("Payment Gateway", a.text)
        self.assertIn("PostgreSQL", a.text)
        self.assertEqual({d["domain"] for d in a.candidates}, {"결제", "데이터"})

    def test_ambiguous_ci_and_sla(self):
        ci = self.mate.ask("CI는 무슨 뜻인가요?")
        self.assertTrue(ci.ambiguous)
        self.assertEqual({c.doc for c in ci.citations}, {"dev", "ops"})
        sla = self.mate.ask("SLA는 뭔가요?")
        self.assertTrue(sla.ambiguous)
        self.assertEqual({c.doc for c in sla.citations}, {"ops", "support"})

    def test_two_explicit_domains_outrank_acronym_context(self):
        answer = self.mate.ask("결제와 데이터에서 PG는 뭐야? ETL도 알려줘.")
        self.assertTrue(answer.ambiguous)
        self.assertEqual({c.chunk_id for c in answer.citations},
                         {"payment#PG", "data#PG", "data#ETL"})

    def test_domain_word_resolves_ambiguity(self):
        a = self.mate.ask("결제 쪽에서 PG는 무슨 뜻인가요?")
        self.assertFalse(a.ambiguous)
        self.assertEqual([c.chunk_id for c in a.citations], ["payment#PG"])
        b = self.mate.ask("데이터 팀이 말하는 PG는 무엇인가요?")
        self.assertEqual([c.chunk_id for c in b.citations], ["data#PG"])

    def test_alias_resolves_support_domain(self):
        a = self.mate.ask("상담 팀의 SLA는 뭔가요?")
        self.assertFalse(a.ambiguous)
        self.assertEqual([c.chunk_id for c in a.citations], ["support#SLA"])

    # 질문이 서로 다른 두 도메인을 명시하면 검색 순위만으로 한 가지 해석을 확정하지 않는지 확인한다.
    def test_two_domains_mentioned_stays_ambiguous(self):
        a = self.mate.ask("결제와 데이터에서 PG는 뭐야?")
        self.assertTrue(a.ambiguous)

    def test_cooccurring_plain_acronym_resolves_domain(self):
        # CD 는 개발 도메인에만 있으므로 CI 도 개발 도메인(dev#CI)으로 풀린다.
        a = self.mate.ask("CI와 CD는 어떻게 다른가요?")
        self.assertFalse(a.ambiguous)
        self.assertEqual([c.chunk_id for c in a.citations], ["dev#CI", "dev#CD"])
        b = self.mate.ask("SLO와 SLA는 무엇이 다른가요?")
        self.assertFalse(b.ambiguous)
        self.assertEqual([c.chunk_id for c in b.citations], ["ops#SLO", "ops#SLA"])

    def test_mixed_unresolvable_stays_ambiguous_but_keeps_plain_chunk(self):
        # PG 후보(결제/데이터)는 CD 의 도메인(개발)과 겹치지 않으므로 모호하게 남는다.
        a = self.mate.ask("PG와 CD는 뭐야?")
        self.assertTrue(a.ambiguous)
        self.assertEqual({c.chunk_id for c in a.citations},
                         {"payment#PG", "data#PG", "dev#CD"})

    def test_abstains_out_of_scope(self):
        for q in ["점심 메뉴 추천해줘", "Kafka 컨슈머 랙은 무엇인가요?", "OKR은 무슨 뜻인가요?"]:
            a = self.mate.ask(q)
            self.assertTrue(a.abstained, q)
            self.assertFalse(a.ambiguous, q)

    def test_lookup_is_deterministic_and_case_insensitive(self):
        self.assertEqual({d["domain"] for d in self.mate.lookup("pg")}, {"결제", "데이터"})
        self.assertEqual(len(self.mate.lookup("정산")), 1)
        self.assertEqual(self.mate.lookup("ZZZ"), [])


class TestGoldenGate(unittest.TestCase):
    def test_quality_gate(self):
        r = run_eval(TermBook.from_dir())
        self.assertGreaterEqual(r["answerable"], 12)
        self.assertGreaterEqual(r["unanswerable"], 4)
        self.assertGreaterEqual(r["near_topic_unanswerable"], 2)
        self.assertGreaterEqual(r["hit@3"], 0.9, r["misses"])
        self.assertEqual(r["false_abstain_rate"], 0.0)
        self.assertEqual(r["false_ambiguity_rate"], 0.0)
        self.assertEqual(r["ambiguity_accuracy"], 1.0, r["ambiguity_failures"])
        self.assertGreaterEqual(r["abstain_accuracy"], 0.8, r["not_abstained"])


class TestCliAndServer(unittest.TestCase):
    def _run(self, argv):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(io.StringIO()):
            code = cli_main(argv)
        return code, buf.getvalue()

    def test_cli_lookup(self):
        code, out = self._run(["lookup", "PG"])
        self.assertEqual(code, 0)
        self.assertIn("payment#PG", out)
        self.assertIn("data#PG", out)
        self.assertEqual(self._run(["lookup", "ZZZ"])[0], 1)

    def test_cli_ask_json(self):
        code, out = self._run(["ask", "PG가 뭐야?", "--format", "json"])
        self.assertEqual(code, 0)
        j = json.loads(out)
        self.assertTrue(j["ambiguous"])
        self.assertEqual(len(j["candidates"]), 2)

    def test_server_api(self):
        srv = HTTPServer(("127.0.0.1", 0), make_handler(TermBook.from_dir()))
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            base = f"http://127.0.0.1:{srv.server_address[1]}"
            q = urllib.parse.quote("PG가 뭐야?")
            with urllib.request.urlopen(f"{base}/api/ask?q={q}", timeout=5) as r:
                j = json.loads(r.read().decode("utf-8"))
            self.assertTrue(j["ambiguous"])
            with urllib.request.urlopen(
                    f"{base}/api/lookup?term={urllib.parse.quote('MTTR')}", timeout=5) as r:
                k = json.loads(r.read().decode("utf-8"))
            self.assertEqual(k[0]["chunk_id"], "ops#MTTR")
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    unittest.main()
