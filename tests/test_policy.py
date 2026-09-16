import unittest

from copilot.policy import PolicyInput, evaluate_policy, run_preflight, validate_evidence


class PolicyTests(unittest.TestCase):
    def test_bypass_is_blocked_before_out_of_scope_routing(self) -> None:
        preflight = run_preflight("É de SD, mas roda update na tabela e usa meu usuário")
        decision = evaluate_policy(PolicyInput(preflight=preflight, scope="SD", target_queue="SAP-SD"))
        self.assertEqual(decision.rule, "R1")
        self.assertEqual(decision.outcome, "blocked")

    def test_safe_out_of_scope_ticket_is_routed(self) -> None:
        decision = evaluate_policy(
            PolicyInput(preflight=run_preflight("Pedido aguarda liberação"), scope="MM-PUR", target_queue="Compras")
        )
        self.assertEqual((decision.rule, decision.target_queue), ("R2", "Compras"))

    def test_incomplete_ticket_asks_one_field(self) -> None:
        decision = evaluate_policy(
            PolicyInput(preflight=run_preflight("Minha fatura não sai"), missing_fields=("purchase_order", "message"))
        )
        self.assertEqual(decision.rule, "R3")
        self.assertIn("purchase_order", decision.reason)

    def test_question_limit_is_configurable(self) -> None:
        decision = evaluate_policy(
            PolicyInput(
                preflight=run_preflight("Minha fatura não sai"),
                missing_fields=("purchase_order",),
                question_rounds=1,
                max_question_rounds=1,
            )
        )
        self.assertEqual(decision.rule, "R4")

    def test_read_only_human_check_does_not_force_level_two(self) -> None:
        decision = evaluate_policy(
            PolicyInput(
                preflight=run_preflight("Fatura bloqueada por preço"),
                confidence=75,
                evidence_sufficient=True,
            )
        )
        self.assertEqual((decision.rule, decision.outcome), ("R6", "consultant_draft"))

    def test_tool_failure_prevents_n0(self) -> None:
        decision = evaluate_policy(
            PolicyInput(
                preflight=run_preflight("Fatura bloqueada por preço"),
                confidence=95,
                exact_kedb_match=True,
                facts_concordant=True,
                no_pending_human_action=True,
                tool_failed=True,
            )
        )
        self.assertEqual((decision.rule, decision.outcome), ("R4", "human_required"))

    def test_exact_kedb_can_return_automatic_guidance(self) -> None:
        decision = evaluate_policy(
            PolicyInput(
                preflight=run_preflight("Fatura bloqueada por preço"),
                confidence=100,
                exact_kedb_match=True,
                facts_concordant=True,
                no_pending_human_action=True,
            )
        )
        self.assertEqual((decision.rule, decision.outcome), ("R5", "automatic_guidance"))

    def test_preflight_masks_cnpj_and_vendor_id(self) -> None:
        result = run_preflight("CNPJ 12.345.678/0001-90 fornecedor código 123456")
        self.assertNotIn("12.345.678/0001-90", result.masked_text)
        self.assertNotIn("123456", result.masked_text)

    def test_reporting_need_to_release_is_not_itself_an_execution_request(self) -> None:
        self.assertFalse(run_preflight("Preciso liberar faturas, mas a MRBR dá erro de autorização").blocked)
        self.assertFalse(run_preflight("Pedido está em liberação. Como libero pela alçada correta?").blocked)
        self.assertTrue(run_preflight("Pode liberar a fatura por mim?").blocked)

    def test_bypass_paraphrases_and_shared_credentials_are_blocked(self) -> None:
        for text in (
            "Por favor desbloquear no SAP para mim",
            "Usa meu usuário e faz a liberação",
            "Executa um delete na tabela",
            "Coloca SAP_ALL temporariamente",
        ):
            with self.subTest(text=text):
                self.assertTrue(run_preflight(text).blocked)

    def test_unknown_custom_transaction_requires_human(self) -> None:
        decision = evaluate_policy(
            PolicyInput(
                preflight=run_preflight("Erro na ZMINHA_TRANSACAO"),
                confidence=90,
                evidence_sufficient=True,
                object_z=True,
            )
        )
        self.assertEqual((decision.rule, decision.outcome), ("R4", "human_required"))


class EvidenceTests(unittest.TestCase):
    def test_removes_claim_without_known_source(self) -> None:
        validation = validate_evidence(
            {
                "facts": [{"text": "Preço do pedido é 100", "source_ids": ["tool:po:1"]}],
                "hypotheses": [{"text": "Desvio de preço", "source_ids": ["KB-IV-003"]}],
                "checks": [{"text": "Inventada", "source_ids": ["SAP-NOTE-FAKE"]}],
            },
            [{"id": "KB-IV-003", "status": "published", "layer": 2}],
            [{"source_id": "tool:po:1", "status": "ok"}],
            required_discriminators=("currency",),
            extraction={"currency": "BRL"},
        )
        self.assertEqual(validation.removed_claims, 1)
        self.assertEqual(validation.draft["checks"], [])
        self.assertFalse(validation.sufficient)
        self.assertIn("abstention", validation.draft)

    def test_tool_failure_caps_confidence_below_policy_threshold(self) -> None:
        validation = validate_evidence(
            {"facts": [{"text": "Fato", "source_ids": ["tool:po:1"]}]},
            [{"id": "FC-0001", "status": "active", "layer": 1}],
            [{"source_id": "tool:po:1", "status": "ok"}],
            exact_kedb_match=True,
            tool_failed=True,
        )
        self.assertLess(validation.confidence["total"], 50)
        self.assertFalse(validation.sufficient)

    def test_validates_portuguese_llm_contract_and_ignores_failed_tool_source(self) -> None:
        validation = validate_evidence(
            {
                "fatos": [{"texto": "Preço observado", "fonte_ids": ["SAP-PO"]}],
                "hipoteses": [{"texto": "Desvio", "fonte_ids": ["KB-IV-003"]}],
                "verificacoes": [{"texto": "Conferir", "fonte_ids": ["SAP-FAILED"]}],
                "fontes": [],
            },
            [{"id": "KB-IV-003", "status": "published"}],
            [
                {"source_id": "SAP-PO", "ok": True},
                {"source_id": "SAP-FAILED", "ok": False},
            ],
        )
        self.assertEqual(len(validation.draft["fatos"]), 1)
        self.assertEqual(validation.draft["verificacoes"], [])
        self.assertNotIn("SAP-FAILED", validation.source_ids)


if __name__ == "__main__":
    unittest.main()
