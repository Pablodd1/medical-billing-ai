import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from transmission.freefall_portal_bridge import FreefallPortalBridge


class TestFreefallPortalBridge(unittest.TestCase):
    def setUp(self):
        self.bridge = FreefallPortalBridge(provider="ollama:qwen2.5vl:7b", decider="local")

    def test_hipaa_guard_blocks_cloud_vision_providers_by_default(self):
        with self.assertRaises(ValueError) as ctx:
            self.bridge.build_cli_command(
                "Upload claims to Office Ally",
                provider="openrouter:anthropic/claude-haiku-5.5",
            )
        self.assertIn("HIPAA_PHI_EGRESS_BLOCKED", str(ctx.exception))

        # Local Ollama, LM Studio, vLLM, and fake:demo pass cleanly
        for safe_prov in ("ollama:qwen2.5vl:7b", "lmstudio:qwen2.5vl", "vllm:llava", "fake:demo"):
            cmd = self.bridge.build_cli_command("Test dry-run", provider=safe_prov)
            self.assertIn("--dry-run", cmd)
            self.assertIn(safe_prov, cmd)

    def test_live_mode_requires_explicit_human_supervision_confirmation(self):
        with self.assertRaises(ValueError) as ctx:
            self.bridge.build_cli_command("Stage 837P", live=True, confirm_human_supervision=False)
        self.assertIn("LIVE_SUPERVISION_REQUIRED", str(ctx.exception))

        cmd = self.bridge.build_cli_command("Stage 837P", live=True, confirm_human_supervision=True)
        self.assertIn("--live", cmd)

    def test_office_ally_stage_plan_refuses_draft_837_and_allows_submittable_837(self):
        with tempfile.TemporaryDirectory() as tmp:
            draft_path = Path(tmp) / "DRAFT_NOT_FOR_SUBMISSION_NOV26_0.837"
            draft_path.write_text("ISA*00*...", encoding="utf-8")
            refused = self.bridge.build_office_ally_stage_plan(str(draft_path))
            self.assertFalse(refused["ready"])
            self.assertIn("REFUSED_DRAFT_UPLOAD", refused["error"])

            live_path = Path(tmp) / "OFFICE_ALLY_BATCH_NOV26_0.837"
            live_path.write_text("ISA*00*...", encoding="utf-8")
            plan = self.bridge.build_office_ally_stage_plan(str(live_path))
            self.assertTrue(plan["ready"])
            self.assertEqual(plan["mode"], "dry-run")
            self.assertIn("Online Claim Fix", plan["prompt"])
            self.assertIn("DO NOT click final payer submission", plan["prompt"])

    def test_eligibility_lookup_plan_is_readonly_and_dry_run_default(self):
        plan = self.bridge.build_eligibility_lookup_plan(
            patient_name="LEDO, CARMEN",
            member_id="3XW9HY7UC56",
            dob="1942-10-23",
            dos="2026-10-23",
        )
        self.assertTrue(plan["ready"])
        self.assertEqual(plan["mode"], "dry-run")
        self.assertIn("Read-only lookup", plan["prompt"])
        self.assertIn("--dry-run", plan["command"])

    @patch.object(FreefallPortalBridge, "list_ollama_models")
    def test_readiness_detects_missing_local_vision_model(self, mock_ollama):
        mock_ollama.return_value = {
            "reachable": True,
            "models": ["qwen3:8b-q4_K_M", "phi4-mini:3.8b-q4_K_M"],
            "vision_models": [],
            "recommended_install": "ollama pull qwen2.5vl:7b",
        }
        status = self.bridge.check_readiness()
        self.assertTrue(status["hipaa_local_only"])
        self.assertFalse(status["ready_for_phi_portal_automation"])
        self.assertTrue(any("ollama pull qwen2.5vl:7b" in b for b in status["blockers"]))


    def test_liquid_soft_ui_root_and_liquid_routes(self):
        from fastapi.testclient import TestClient
        from api import app

        client = TestClient(app)
        r_html = client.get("/", headers={"Accept": "text/html"})
        self.assertEqual(r_html.status_code, 200)
        self.assertIn("MedBill AI", r_html.text)
        self.assertIn("liquid-goo", r_html.text)

        r_json = client.get("/", headers={"Accept": "application/json"})
        self.assertEqual(r_json.status_code, 200)
        self.assertEqual(r_json.json()["status"], "OPERATIONAL")

        r_liq = client.get("/liquid")
        self.assertEqual(r_liq.status_code, 200)
        self.assertIn("/api/v1/assistant/code-check", r_liq.text)


if __name__ == "__main__":
    unittest.main()
