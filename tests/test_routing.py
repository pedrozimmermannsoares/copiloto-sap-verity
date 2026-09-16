import unittest
from pathlib import Path

from copilot.configuration import ConfigurationStore
from copilot.routing import route_ticket


class RoutingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        integrations = ConfigurationStore(Path("config")).integrations()["integrations"]
        cls.by_id = {integration["id"]: integration for integration in integrations}

    def test_specific_integration_uses_its_pipeline(self) -> None:
        decision = route_ticket(self.by_id["servicenow-finance"])
        self.assertEqual(decision.pipeline_version, "PIPE-MMIV@4.0")
        self.assertEqual(decision.method, "integration_default")

    def test_p0_integration_starts_mmiv_directly(self) -> None:
        decision = route_ticket(self.by_id["jira-ams"])
        self.assertEqual(decision.pipeline_version, "PIPE-MMIV@4.0")
        self.assertEqual(decision.method, "integration_default")


if __name__ == "__main__":
    unittest.main()
