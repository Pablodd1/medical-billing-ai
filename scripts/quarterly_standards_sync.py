# ============================================
# FILE: scripts/quarterly_standards_sync.py
# PURPOSE: Quarterly CMS MPFS / AMA CPT / ICD-10-CM / NCCI / FDA Standards Audit & Sync Runner
#          Checks reference data freshness, verifies all JSON/CSV tables & unit tests,
#          and writes a timestamped quarterly compliance audit report.
# ============================================

import json
import os
import subprocess
import sys
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Dict, List

REPO_ROOT = Path(__file__).resolve().parent.parent
REF_DIR = REPO_ROOT / "compliance" / "reference_data"
STANDARDS_PATH = REF_DIR / "standards_2026.json"
MPFS_PATH = REF_DIR / "mpfs_rates_2026_2027.json"
REPORT_DIR = REPO_ROOT / "exports" / "quarterly_audits"


def _quarter_label(d: date) -> str:
    q = (d.month - 1) // 3 + 1
    return f"{d.year}_Q{q}"


def run_quarterly_audit(today: date = None, run_tests: bool = True) -> Dict[str, Any]:
    today = today or date.today()
    report: Dict[str, Any] = {
        "audit_date": today.isoformat(),
        "quarter": _quarter_label(today),
        "next_scheduled_sync": (today + timedelta(days=90)).isoformat(),
        "checks": {},
        "warnings": [],
        "status": "PASS",
    }

    # 1. Verify standards_2026.json & mpfs_rates_2026_2027.json
    for label, path in (("standards_json", STANDARDS_PATH), ("mpfs_rates_json", MPFS_PATH)):
        if not path.exists():
            report["checks"][label] = {"exists": False}
            report["warnings"].append(f"Missing required reference file: {path.name}")
            report["status"] = "FAIL"
            continue
        data = json.loads(path.read_text(encoding="utf-8"))
        meta = data.get("metadata", {})
        last_str = meta.get("last_updated") or meta.get("last_synced") or ""
        age_days = None
        if last_str:
            try:
                age_days = (today - date.fromisoformat(last_str[:10])).days
            except ValueError:
                age_days = None
        stale = age_days is not None and age_days > 95
        if stale:
            report["warnings"].append(
                f"{path.name} is {age_days} days old (>95 days). Refresh CMS MPFS/NCCI/ICD-10-CM tables."
            )
        report["checks"][label] = {
            "exists": True,
            "version": meta.get("version") or meta.get("schema_version"),
            "last_updated": last_str,
            "age_days": age_days,
            "stale": stale,
        }

    # 2. Verify CSV reference datasets (NCCI PTP, NCCI MUE, FCSO LCD)
    sys.path.insert(0, str(REPO_ROOT))
    from compliance.reference_data import ReferenceDataLibrary
    from compliance.knowledge_base import MedicalCodingAssistant

    lib = ReferenceDataLibrary()
    report["checks"]["reference_csvs"] = lib.status_summary()

    # 3. Verify MPFS conversion factors & 2027 transitions are loaded
    kb = MedicalCodingAssistant()
    sched = kb.get_mpfs_schedule()
    cfs = sched.get("conversion_factors", {})
    report["checks"]["mpfs_conversion_factors"] = {
        "2026_non_qp": cfs.get("2026", {}).get("non_qp_standard"),
        "2026_qp": cfs.get("2026", {}).get("qp_apm"),
        "2027_non_qp": cfs.get("2027", {}).get("non_qp_standard"),
        "2027_qp": cfs.get("2027", {}).get("qp_apm"),
        "cpt_count": len(sched.get("cpt_national_rates", {})),
    }

    # 4. Run full compliance & pipeline unit test suite
    if run_tests:
        proc = subprocess.run(
            [sys.executable, "-m", "unittest", "discover", "-s", "tests", "-p", "test_*.py"],
            cwd=str(REPO_ROOT),
            capture_output=True,
            text=True,
            timeout=120,
        )
        tests_ok = proc.returncode == 0
        report["checks"]["unit_tests"] = {
            "passed": tests_ok,
            "returncode": proc.returncode,
            "summary": (proc.stderr or proc.stdout).strip().splitlines()[-1] if (proc.stderr or proc.stdout).strip() else "",
        }
        if not tests_ok:
            report["status"] = "FAIL"
            report["warnings"].append("Unit test suite failed during quarterly standards sync.")

    # 5. Persist timestamped audit report
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    out_path = REPORT_DIR / f"standards_sync_{today.isoformat()}.json"
    out_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    report["report_path"] = str(out_path)
    return report


if __name__ == "__main__":
    res = run_quarterly_audit()
    print(json.dumps(res, indent=2))
    sys.exit(0 if res["status"] == "PASS" else 1)
