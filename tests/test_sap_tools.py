import json
import unittest
from pathlib import Path

from copilot.sap_tools import SapTools


ROOT = Path(__file__).resolve().parents[1]


class SapToolsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.tools = SapTools(ROOT / "fixtures/sap")

    def test_purchase_order_is_read_only_and_carries_source_id(self) -> None:
        first = self.tools.get_purchase_order("4500012399")

        self.assertTrue(first["ok"])
        self.assertEqual(first["source_id"], "SAP-FIXTURE-PO-4500012399")
        self.assertEqual({"header", "items", "history"}, set(first["data"]) - {"po", "source_id"})

        first["data"]["header"]["currency"] = "MUTATED"
        second = self.tools.get_purchase_order("4500012399")
        self.assertEqual(second["data"]["header"]["currency"], "BRL")

    def test_supplier_invoice_accepts_document_or_reference(self) -> None:
        by_document = self.tools.get_supplier_invoice(doc="5105600140")
        by_reference = self.tools.get_supplier_invoice(ref="NF-0062399")

        self.assertTrue(by_document["ok"])
        self.assertEqual(by_document["source_id"], "SAP-FIXTURE-INVOICE-5105600140")
        self.assertEqual(by_reference["source_id"], by_document["source_id"])
        self.assertIn("blocks", by_document["data"])

    def test_auth_check_is_read_only_and_explicit(self) -> None:
        response = self.tools.get_auth_check("MSILVA", "release_blocked_invoice")

        self.assertTrue(response["ok"])
        self.assertFalse(response["data"]["allowed"])
        self.assertEqual(response["source_id"], "SAP-FIXTURE-AUTH-MSILVA-release_blocked_invoice")

    def test_missing_and_unknown_identifiers_return_and_register_failures(self) -> None:
        missing = self.tools.get_purchase_order("")
        unknown = self.tools.get_supplier_invoice(doc="UNKNOWN")
        missing_auth = self.tools.get_auth_check("MSILVA", None)

        for response in (missing, unknown, missing_auth):
            self.assertFalse(response["ok"])
            self.assertTrue(response["failure_registered"])
            self.assertIsNotNone(response["source_id"])
            self.assertIn("code", response["error"])
            self.assertIn("message", response["error"])
        self.assertEqual(len(self.tools.failure_log()), 3)
        self.assertEqual(self.tools.failure_log()[1]["code"], "unknown_identifier")

    def test_catalog_contains_only_three_read_only_tools(self) -> None:
        catalog = json.loads((ROOT / "config/tools/catalog.json").read_text(encoding="utf-8"))
        tools = catalog["tools"]

        self.assertEqual({tool["id"] for tool in tools}, {"get_purchase_order", "get_supplier_invoice", "get_auth_check"})
        self.assertEqual(len(tools), 3)
        self.assertTrue(all(tool["access"] == "READ_ONLY" and tool["read_only"] for tool in tools))


if __name__ == "__main__":
    unittest.main()
