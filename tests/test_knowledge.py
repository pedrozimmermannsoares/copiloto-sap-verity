import json
import unittest
from dataclasses import replace
from pathlib import Path

from copilot.knowledge import KEDBKey, KEDBMatcher, SQLiteKnowledgeStore, load_documents


ROOT = Path(__file__).resolve().parents[1]


class KnowledgeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.documents = load_documents(ROOT / "kb")
        self.matcher = KEDBMatcher(ROOT / "kb", documents=self.documents)
        self.store = SQLiteKnowledgeStore(ROOT / "kb", documents=self.documents)

    def tearDown(self) -> None:
        self.store.close()

    def test_corpus_has_curated_fc_and_document_sources(self) -> None:
        self.assertEqual(len(self.documents), 16)
        fc = next(document for document in self.documents if document.source_id == "FC-0001")
        self.assertEqual(fc.layer, 1)
        self.assertEqual(fc.status, "review")
        self.assertEqual(sum(document.layer == 2 for document in self.documents), 15)

    def test_kedb_rejects_ch006_placeholder_tuple(self) -> None:
        ch006 = json.loads((ROOT / "fixtures/tickets/CH-006.json").read_text(encoding="utf-8"))
        ch007 = json.loads((ROOT / "fixtures/tickets/CH-007.json").read_text(encoding="utf-8"))

        self.assertIsNone(self.matcher.match(ch006))
        self.assertIsNone(self.matcher.match(ch007))
        key = KEDBKey.from_mapping(ch006["extraction"] | {"release": ch006["release"]})
        self.assertFalse(key.is_complete())

    def test_kedb_matches_a_fully_confirmed_synthetic_tuple(self) -> None:
        documents = []
        query = {
            "transaction": "MIRO",
            "canonical_symptom": "invoice_price_variance_block",
            "release": "fixture-release-confirmed",
            "discriminators": {
                "currency": "BRL",
                "tolerance_key": "fixture-key-confirmed",
                "order_type": "standard",
                "gr_based_iv": "yes",
                "goods_receipt_status": "complete",
                "organizational_scope": "fixture-scope-confirmed",
            },
        }
        for document in self.documents:
            if document.source_id == "FC-0001":
                metadata = dict(document.metadata)
                metadata["release"] = query["release"]
                metadata["kedb_key"] = query
                metadata["status"] = "published"
                document = replace(document, metadata=metadata)
            documents.append(document)

        match = KEDBMatcher(documents=documents).match(query)

        self.assertIsNotNone(match)
        self.assertEqual(match.source_id, "FC-0001")

    def test_kedb_does_not_match_when_one_discriminator_is_missing(self) -> None:
        ch006 = json.loads((ROOT / "fixtures/tickets/CH-006.json").read_text(encoding="utf-8"))
        del ch006["extraction"]["discriminators"]["order_type"]

        self.assertIsNone(self.matcher.match(ch006))

    def test_bm25_search_returns_source_excerpt_and_score(self) -> None:
        results = self.store.search(
            "bloqueio desvio preço",
            process="MM-IV",
            status=("published", "active"),
            release="S/4HANA [VERIFICAR]",
        )

        self.assertTrue(results)
        self.assertGreaterEqual(len(results), 3)
        self.assertEqual(results[0]["source_id"], "KB-IV-003")
        self.assertTrue(results[0]["excerpt"])
        self.assertIsInstance(results[0]["score"], float)
        self.assertIsInstance(results[0]["bm25_score"], float)

    def test_bm25_hard_filters_reject_wrong_metadata(self) -> None:
        query = "desvio preço"
        self.assertEqual(self.store.search(query, process="SD"), [])
        self.assertEqual(self.store.search(query, status="draft"), [])
        self.assertEqual(self.store.search(query, release="ECC"), [])

    def test_status_filter_can_explicitly_select_review_document(self) -> None:
        results = self.store.search(
            "moeda estrangeira",
            process="MM-IV",
            status="review",
            release="S/4HANA [VERIFICAR]",
        )

        self.assertEqual(results[0]["source_id"], "KB-IV-013")
        self.assertIn("FC-0001", {result["source_id"] for result in results})

    def test_expired_or_non_active_kedb_is_never_an_exact_match(self) -> None:
        ch006 = json.loads((ROOT / "fixtures/tickets/CH-006.json").read_text(encoding="utf-8"))
        documents = []
        for document in self.documents:
            if document.source_id == "FC-0001":
                metadata = dict(document.metadata)
                metadata["status"] = "expired"
                document = replace(document, metadata=metadata)
            documents.append(document)
        self.assertIsNone(KEDBMatcher(documents=documents).match(ch006))


if __name__ == "__main__":
    unittest.main()
