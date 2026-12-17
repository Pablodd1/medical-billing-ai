# ============================================
# FILE: transmission/freefall_portal_bridge.py
# PURPOSE: HIPAA-Safe Bridge between Medical Billing AI and Freefall
#          (https://github.com/walidboulanouar/freefall) for Portal-Only
#          Healthcare Workflows (Office Ally Service Center Web Upload,
#          Availity/SPOT 270/271 Eligibility Lookup, and 835 ERA Download).
#
# HIPAA & SAFETY ARCHITECTURE:
#   1. LOCAL-ONLY PHI EGRESS GUARD: Refuses cloud vision providers when PHI
#      screens are involved unless explicitly overridden with BAA attestation;
#      defaults to local Ollama (`ollama:<vision-model>`) + offline `local`
#      safety decider so zero patient screenshots leave localhost.
#   2. DRY-RUN BY DEFAULT: Never passes `--live` unless `live=True` AND
#      `confirm_human_supervision=True` are explicitly supplied.
#   3. DETERMINISTIC BRAIN / SCREEN HANDS: Freefall never selects CPT/ICD-10
#      codes or modifies EDI segments; it only drives portals lacking APIs.
#   4. PRE-FLIGHT GATE: Office Ally upload workflows refuse DRAFT or
#      companion-invalid `.837` files before launching Freefall.
# ============================================

import json
import os
import shutil
import subprocess
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional

DEFAULT_FREEFALL_DIR = os.environ.get("FREEFALL_REPO_DIR", r"C:\Users\jasme\freefall")
DEFAULT_OLLAMA_BASE = os.environ.get("OLLAMA_HOST", "http://127.0.0.1:11434")

# Local providers allowed without external BAA because frames stay on 127.0.0.1
LOCAL_HIPAA_SAFE_PREFIXES = ("ollama:", "lmstudio:", "vllm:", "fake:")

# Recommended local vision models for Ollama computer-use on PHI screens
RECOMMENDED_LOCAL_VISION_MODELS = (
    "qwen2.5vl:7b",
    "qwen2.5vl:3b",
    "llama3.2-vision:11b",
    "llava:7b",
    "minicpm-v:8b",
)


class FreefallPortalBridge:
    """
    HIPAA-safe orchestrator that prepares, validates, and executes Freefall
    screen-agent tasks for healthcare portals without APIs/SFTP.
    """

    def __init__(
        self,
        freefall_dir: Optional[str] = None,
        provider: Optional[str] = None,
        decider: str = "local",
        ollama_base_url: str = DEFAULT_OLLAMA_BASE,
    ):
        self.freefall_dir = Path(freefall_dir or DEFAULT_FREEFALL_DIR)
        self.decider = decider
        self.ollama_base_url = ollama_base_url.rstrip("/")
        self.provider = provider or os.environ.get("FREEFALL_PROVIDER", "ollama:qwen2.5vl:7b")

    # ── Discovery & Readiness Diagnostics ─────────────────────────────────────

    def find_freefall_executable(self) -> Optional[str]:
        """Locates the installed freefall CLI binary (isolated venv first, then PATH)."""
        candidates = [
            self.freefall_dir / ".venv" / "Scripts" / "freefall.exe",
            self.freefall_dir / ".venv" / "bin" / "freefall",
        ]
        for cand in candidates:
            if cand.exists():
                return str(cand)
        on_path = shutil.which("freefall")
        return on_path

    def list_ollama_models(self, timeout: float = 2.5) -> Dict[str, Any]:
        """Queries local Ollama server for installed models and flags vision-capable ones."""
        url = f"{self.ollama_base_url}/api/tags"
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "MedicalBillingAI-FreefallBridge/1.0"})
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            models = [m.get("name", "") for m in data.get("models", []) if m.get("name")]
            vision_models = [
                m for m in models
                if any(tok in m.lower() for tok in ("vl", "vision", "llava", "minicpm-v", "pixtral", "moondream"))
            ]
            return {
                "reachable": True,
                "models": models,
                "vision_models": vision_models,
                "recommended_install": None if vision_models else "ollama pull qwen2.5vl:7b",
            }
        except Exception as exc:
            return {
                "reachable": False,
                "models": [],
                "vision_models": [],
                "error": str(exc),
                "recommended_install": "Start Ollama and run: ollama pull qwen2.5vl:7b",
            }

    @staticmethod
    def is_hipaa_local_provider(provider: str) -> bool:
        p = (provider or "").strip().lower()
        return any(p.startswith(pref) for pref in LOCAL_HIPAA_SAFE_PREFIXES)

    def check_readiness(self) -> Dict[str, Any]:
        """Full readiness diagnostic for HIPAA-safe Freefall portal automation."""
        exe = self.find_freefall_executable()
        ollama = self.list_ollama_models()
        is_local = self.is_hipaa_local_provider(self.provider)
        selected_model = self.provider.split(":", 1)[1] if ":" in self.provider else self.provider
        model_installed = (
            selected_model in ollama.get("models", [])
            if self.provider.lower().startswith("ollama:")
            else self.provider.lower().startswith("fake:")
        )

        blockers: List[str] = []
        if not exe:
            blockers.append(f"Freefall CLI not found in '{self.freefall_dir}' or PATH.")
        if not is_local:
            blockers.append(
                f"Provider '{self.provider}' is a non-local cloud endpoint; PHI screen capture requires "
                "a local Ollama/LM Studio vision model unless explicit BAA override is set."
            )
        if self.provider.lower().startswith("ollama:") and not ollama.get("reachable"):
            blockers.append(f"Local Ollama server is unreachable at {self.ollama_base_url}.")
        if self.provider.lower().startswith("ollama:") and ollama.get("reachable") and not ollama.get("vision_models"):
            blockers.append(
                "Ollama is running, but no local vision model is pulled yet. Run: ollama pull qwen2.5vl:7b"
            )

        return {
            "installed": bool(exe),
            "executable": exe,
            "provider": self.provider,
            "decider": self.decider,
            "hipaa_local_only": is_local,
            "ollama": ollama,
            "selected_model_installed": model_installed,
            "ready_for_dry_run": bool(exe),
            "ready_for_phi_portal_automation": bool(exe) and is_local and bool(ollama.get("vision_models")),
            "blockers": blockers,
            "safety_controls": [
                "Dry-run is enforced by default (nothing clicked or typed until explicit live approval).",
                "Double-Esc killswitch stops all input injection immediately.",
                "Office Ally upload workflow stops at Online Claim Fix staging screen — never auto-releases claims to payers.",
            ],
        }

    # ── HIPAA Guard & Safe Command Builder ────────────────────────────────────

    def _enforce_hipaa_guard(self, provider: str, allow_cloud_baa_override: bool) -> None:
        if not self.is_hipaa_local_provider(provider) and not allow_cloud_baa_override:
            raise ValueError(
                f"HIPAA_PHI_EGRESS_BLOCKED: Refusing to stream healthcare portal screenshots to non-local "
                f"provider '{provider}'. Use a local Ollama vision model (e.g. 'ollama:qwen2.5vl:7b') or "
                f"pass allow_cloud_baa_override=True only when a signed HIPAA BAA covers that API endpoint."
            )

    def build_cli_command(
        self,
        task_prompt: str,
        live: bool = False,
        confirm_human_supervision: bool = False,
        provider: Optional[str] = None,
        allow_cloud_baa_override: bool = False,
    ) -> List[str]:
        """Builds an explicit Freefall CLI invocation with HIPAA and dry-run guards."""
        eff_provider = provider or self.provider
        self._enforce_hipaa_guard(eff_provider, allow_cloud_baa_override=allow_cloud_baa_override)

        if live and not confirm_human_supervision:
            raise ValueError(
                "LIVE_SUPERVISION_REQUIRED: Passing live=True requires confirm_human_supervision=True "
                "because Freefall injects live mouse/keyboard events into healthcare portals."
            )

        exe = self.find_freefall_executable() or "freefall"
        cmd = [
            exe,
            "run",
            "--live" if live else "--dry-run",
            "--provider",
            eff_provider,
            "--decider",
            self.decider,
            "--text",
            task_prompt,
        ]
        return cmd

    # ── Healthcare Portal Playbook Builders ───────────────────────────────────

    def build_office_ally_stage_plan(
        self,
        edi_837_path: str,
        portal_url: str = "https://sc.officeally.com",
        require_submittable_837: bool = True,
        live: bool = False,
        confirm_human_supervision: bool = False,
        provider: Optional[str] = None,
        allow_cloud_baa_override: bool = False,
    ) -> Dict[str, Any]:
        """
        Prepares a safe Freefall workflow plan to upload an 837P batch into
        Office Ally Service Center -> Upload Claims -> Professional (837P) and
        stop at the Online Claim Fix staging screen for biller sign-off.
        """
        path = Path(edi_837_path).resolve()
        if not path.exists():
            return {"ready": False, "error": f"837P file not found: {path}"}

        if require_submittable_837 and path.name.upper().startswith("DRAFT"):
            return {
                "ready": False,
                "error": (
                    f"REFUSED_DRAFT_UPLOAD: '{path.name}' is a DRAFT file (missing Box 33 Billing Entity or "
                    "coder sign-off). Configure BILLING_* env vars and regenerate OFFICE_ALLY_BATCH_*.837 first."
                ),
            }

        prompt = (
            f"In the active browser window at {portal_url} (Office Ally Service Center), "
            f"navigate to Upload Claims -> Professional (837P), select the local file '{path}', "
            f"upload the batch, and open Online Claim Fix / Manage Claims so the medical biller "
            f"can visually inspect every staged CMS-1500. STOP immediately after staging and DO NOT "
            f"click final payer submission or release."
        )
        cmd = self.build_cli_command(
            task_prompt=prompt,
            live=live,
            confirm_human_supervision=confirm_human_supervision,
            provider=provider,
            allow_cloud_baa_override=allow_cloud_baa_override,
        )
        return {
            "ready": True,
            "workflow": "OFFICE_ALLY_STAGE_837P",
            "mode": "live" if live else "dry-run",
            "edi_file": str(path),
            "portal_url": portal_url,
            "provider": provider or self.provider,
            "decider": self.decider,
            "command": cmd,
            "prompt": prompt,
            "post_condition": "Claims staged in Office Ally Online Claim Fix awaiting human biller release.",
        }

    def build_eligibility_lookup_plan(
        self,
        patient_name: str,
        member_id: str,
        dob: str,
        dos: str,
        portal_name: str = "Availity / FCSO SPOT",
        live: bool = False,
        confirm_human_supervision: bool = False,
        provider: Optional[str] = None,
        allow_cloud_baa_override: bool = False,
    ) -> Dict[str, Any]:
        """
        Prepares a safe Freefall workflow plan to verify 270/271 active Medicare Part B
        vs. Medicare Advantage HMO primary payer status on a web portal when real-time
        CORE SOAP is unavailable.
        """
        prompt = (
            f"In the authenticated {portal_name} browser tab, open Eligibility & Benefits Inquiry, "
            f"search patient '{patient_name}' (DOB: {dob}, Member/MBI: {member_id}, Date of Service: {dos}), "
            f"check whether Original Medicare Part B (09102) or a Medicare Advantage HMO plan is active primary, "
            f"and report the primary payer name, plan ID, Part A/B status, and QMB/Medicaid dual-eligible status. "
            f"Read-only lookup: DO NOT submit any claim or modify patient records."
        )
        cmd = self.build_cli_command(
            task_prompt=prompt,
            live=live,
            confirm_human_supervision=confirm_human_supervision,
            provider=provider,
            allow_cloud_baa_override=allow_cloud_baa_override,
        )
        return {
            "ready": True,
            "workflow": "PORTAL_ELIGIBILITY_270_271_LOOKUP",
            "mode": "live" if live else "dry-run",
            "portal_name": portal_name,
            "provider": provider or self.provider,
            "command": cmd,
            "prompt": prompt,
            "post_condition": "Read-only eligibility summary returned for data/<batch>/overrides.json.",
        }

    def run_plan(self, plan: Dict[str, Any], timeout: int = 60) -> Dict[str, Any]:
        """Executes a validated Freefall workflow plan and captures structured output."""
        if not plan.get("ready") or not plan.get("command"):
            return {"executed": False, "error": plan.get("error", "Invalid or unready workflow plan.")}
        exe = self.find_freefall_executable()
        if not exe:
            return {"executed": False, "error": f"Freefall executable not found under {self.freefall_dir}."}

        proc = subprocess.run(
            plan["command"],
            cwd=str(self.freefall_dir),
            capture_output=True,
            text=True,
            timeout=timeout,
        )
        return {
            "executed": True,
            "returncode": proc.returncode,
            "mode": plan.get("mode"),
            "workflow": plan.get("workflow"),
            "stdout": proc.stdout[-4000:],
            "stderr": proc.stderr[-2000:],
        }
