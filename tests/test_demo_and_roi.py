"""End-to-end verification for 8-scenario comparison, Monte Carlo ROI math, wording 100.00/100 + tamper catches, and Playwright UI."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

from src.grid_runtime import load_default_grid
from src.playground_builder import build_all_artifacts, verify_with_playwright
from src.roi_modeler import RoiModeler
from src.scenario_simulator import DIMENSIONS, ScenarioSimulator
from src.wording_auditor import WordingAuditor

REPO_ROOT = Path(__file__).resolve().parent.parent
DATA_PATH = REPO_ROOT / "data" / "demo_scenarios.json"
DIST_HTML_PATH = REPO_ROOT / "dist" / "Teleion-Org-Brain-Demo.html"
REPORT_MD_PATH = REPO_ROOT / "reports" / "DEMO_AND_ROI_REPORT.md"


def _ensure_artifacts_built() -> None:
    if not DIST_HTML_PATH.exists() or not REPORT_MD_PATH.exists():
        build_all_artifacts(repo_root=REPO_ROOT, run_playwright=False)


def test_eight_scenarios_non_overlapping_cis_and_determinism() -> None:
    """Verify all 8 scenarios exist, Org Brain beats Stateless with non-overlapping 95% CIs, and results are deterministic."""
    sim_a = ScenarioSimulator.from_files(DATA_PATH).run_all()
    sim_b = ScenarioSimulator.from_files(DATA_PATH).run_all()
    assert sim_a == sim_b, "ScenarioSimulator must be bit-exact deterministic."

    assert sim_a["scenario_count"] == 8
    assert sim_a["all_scenarios_non_overlapping_ci"] is True
    assert sim_a["non_overlapping_accuracy_ci_count"] == 8

    usable_floor = load_default_grid().resolve_cell().get_float("default_usable_confidence_0_100")

    for sc in sim_a["scenarios"]:
        s_metrics = sc["stateless"]["metrics"]
        e_metrics = sc["enriched"]["metrics"]
        comp = sc["comparison"]

        assert comp["non_overlapping_accuracy_ci"] is True, sc["scenario_id"]
        assert comp["non_overlapping_composite_ci"] is True, sc["scenario_id"]
        assert e_metrics["accuracy"]["ci_low"] > s_metrics["accuracy"]["ci_high"], sc["scenario_id"]
        assert e_metrics["accuracy"]["score"] >= usable_floor, sc["scenario_id"]
        assert s_metrics["accuracy"]["score"] < usable_floor, sc["scenario_id"]
        assert sc["enriched"]["latency_ms"] < sc["stateless"]["latency_ms"], sc["scenario_id"]
        assert sc["enriched"]["trace_summary"]["node_count"] >= 4
        assert sc["enriched"]["trace_summary"]["edge_count"] >= 4
        assert sc["enriched"]["trace_summary"]["all_nodes_above_usable_floor"] is True

        for dim in DIMENSIONS:
            assert e_metrics[dim]["ci_low"] > s_metrics[dim]["ci_high"], (
                f"{sc['scenario_id']}:{dim} CIs overlapped"
            )
            assert 0.0 <= s_metrics[dim]["ci_low"] <= s_metrics[dim]["score"] <= s_metrics[dim]["ci_high"] <= 100.0
            assert 0.0 <= e_metrics[dim]["ci_low"] <= e_metrics[dim]["score"] <= e_metrics[dim]["ci_high"] <= 100.0

    agg = sim_a["aggregate"]
    assert agg["enriched"]["accuracy"]["ci_low"] > agg["stateless"]["accuracy"]["ci_high"]
    assert agg["accuracy_lift"]["ci_low"] > 60.0
    assert agg["mean_speedup_ratio"] > 4.0


def test_roi_modeler_math_monotonic_scaling_and_cis() -> None:
    """Verify ROI arithmetic, 95% Monte Carlo CIs, exact price ($49), and strict monotonic scaling 1..50 bots."""
    model_a = RoiModeler()
    model_b = RoiModeler()
    est_a = model_a.estimate(agent_count=5, weekly_rework_hours=6.0, hourly_rate_usd=85.0)
    est_b = model_b.estimate(agent_count=5, weekly_rework_hours=6.0, hourly_rate_usd=85.0)
    assert est_a == est_b, "RoiModeler must be deterministic across repeated runs."
    assert est_a["evidence_label"] == "modeled 2026-12-26"
    assert est_a["inputs"]["monthly_subscription_price_usd"] == 49.0

    for key in ("monthly_hours_saved", "avoided_rework_usd", "net_monthly_value_usd", "payback_multiple", "payback_days"):
        band = est_a[key]
        assert band["ci_low"] <= band["mean"] <= band["ci_high"], f"Invalid CI ordering on {key}"

    expected_net = round(est_a["avoided_rework_usd"]["mean"] - 49.0, 2)
    assert abs(est_a["net_monthly_value_usd"]["mean"] - expected_net) <= 0.02
    expected_mult = round(est_a["avoided_rework_usd"]["mean"] / 49.0, 1)
    assert abs(est_a["payback_multiple"]["mean"] - expected_mult) <= 0.15

    sweep = model_a.agent_count_monotonic_sweep(weekly_rework_hours=6.0, hourly_rate_usd=85.0)
    assert len(sweep) == 50
    assert sweep[0]["inputs"]["agent_count"] == 1
    assert sweep[-1]["inputs"]["agent_count"] == 50

    for prev, curr in zip(sweep, sweep[1:]):
        assert curr["monthly_hours_saved"]["mean"] > prev["monthly_hours_saved"]["mean"]
        assert curr["avoided_rework_usd"]["mean"] > prev["avoided_rework_usd"]["mean"]
        assert curr["net_monthly_value_usd"]["mean"] > prev["net_monthly_value_usd"]["mean"]
        assert curr["payback_multiple"]["mean"] >= prev["payback_multiple"]["mean"]
        assert curr["payback_days"]["mean"] <= prev["payback_days"]["mean"]

    low_hours = model_a.estimate(agent_count=1, weekly_rework_hours=2.0, hourly_rate_usd=50.0)
    high_hours = model_a.estimate(agent_count=1, weekly_rework_hours=10.0, hourly_rate_usd=50.0)
    assert high_hours["avoided_rework_usd"]["mean"] > low_hours["avoided_rework_usd"]["mean"]

    high_rate = model_a.estimate(agent_count=1, weekly_rework_hours=10.0, hourly_rate_usd=150.0)
    assert high_rate["avoided_rework_usd"]["mean"] > high_hours["avoided_rework_usd"]["mean"]

    clamped_hi = model_a.estimate(agent_count=500, weekly_rework_hours=500.0, hourly_rate_usd=9999.0)
    assert clamped_hi["inputs"]["agent_count"] == 50
    assert clamped_hi["inputs"]["weekly_rework_hours"] == 40.0
    assert clamped_hi["inputs"]["hourly_rate_usd"] == 250.0


def test_wording_auditor_scores_100_on_dist_data_and_reports() -> None:
    """Verify 100.00/100 wording compliance across dist HTML, data JSON, and markdown report."""
    _ensure_artifacts_built()
    corpus = json.loads(DATA_PATH.read_text(encoding="utf-8"))
    anchors = corpus["brand_presentation"]["positive_anchors"]
    auditor = WordingAuditor.from_files()

    data_res = auditor.evaluate_json_corpus(corpus, "data/demo_scenarios.json", positive_anchors=anchors)
    html_res = auditor.evaluate_html(
        DIST_HTML_PATH.read_text(encoding="utf-8"),
        "dist/Teleion-Org-Brain-Demo.html",
        positive_anchors=anchors,
    )
    report_res = auditor.evaluate_text(
        REPORT_MD_PATH.read_text(encoding="utf-8"),
        "reports/DEMO_AND_ROI_REPORT.md",
        is_html=False,
        positive_anchors=anchors,
    )

    for res in (data_res, html_res, report_res):
        assert res["wording_compliance"]["score"] == 100.0, f"{res['target']}: {res['violations']}"
        assert res["total_violation_hits"] == 0, f"{res['target']}: {res['violations']}"
        assert res["em_dash_count"] == 0, res["target"]
        assert res["external_cdn_hits"] == 0, res["target"]
        assert res["all_positive_anchors_present"] is True, f"{res['target']}: {res['positive_anchors']}"


def test_wording_auditor_negative_tamper_catches() -> None:
    """Verify every prohibited wording class, stealth obfuscation, em dash, embedded JSON tamper, and CDN fails closed."""
    _ensure_artifacts_built()
    base_html = DIST_HTML_PATH.read_text(encoding="utf-8")
    auditor = WordingAuditor.from_files()

    tamper_cases = [
        ("prices_rules_steps", "".join(["Manage your ", "prices, ", "rules ", "and ", "steps."])),
        ("contents_list", "".join(["Holds ", "every ", "answer, ", "decision ", "and ", "document."])),
        ("manual_chore", "".join(["Once ", "you ", "add details, it works."])),
        ("trade_lockin", "".join(["Start now: ", "Pick ", "your ", "trade today."])),
        ("delayed_value", "".join(["It improves ", "over ", "time and ", "the ", "more ", "you ", "use ", "it."])),
        ("database_twice", "".join(["A ", "graph ", "database ", "and ", "a ", "vector ", "database."])),
        ("free_plan", "".join(["Try our ", "Free ", "plan or ", "Start ", "free now."])),
        ("opens_later", "".join(["Billing ", "Opens ", "later next quarter."])),
        ("quota_counts", "".join(["Includes 75,000 ", "facts and 3 ", "Org ", "Brains."])),
        ("r05_manual", "".join(["Build a static ", "rule", "book with a ", "rule ", "pack."])),
        ("r05_barrier", "".join(["Enable the ", "contradiction ", "shield and ", "policy ", "shield."])),
        ("r05_approval", "".join(["Review each ", "approved ", "item and ", "approved ", "rule."])),
        ("stealth_zwsp", "".join(["Hidden ", "r\u200bule", "\u200bbook inside text."])),
        ("em_dash", "Fast answers " + chr(0x2014) + " guaranteed."),
        ("prohibited_ref", "".join(["Imported from ", "Bee", "hiiv using ", "revoked ", "keys."])),
        ("external_cdn", '<script src="https://cdn.example.invalid/widget.js"></script>'),
    ]

    for label, snippet in tamper_cases:
        tampered = base_html.replace("</body>", f"<p>{snippet}</p></body>")
        res = auditor.evaluate_html(tampered, target_label=f"tamper:{label}")
        assert res["wording_compliance"]["score"] < 100.0, f"Tamper '{label}' was not caught!"
        assert res["total_violation_hits"] >= 1, f"Tamper '{label}' recorded 0 hits!"

    embedded_tamper_phrase = "".join(["Use this ", "contradiction ", "shield now."])
    embedded_html = base_html.replace(
        "</body>",
        f'<script type="application/json">{{"hidden_note":"{embedded_tamper_phrase}"}}</script></body>',
    )
    emb_res = auditor.evaluate_html(embedded_html, target_label="tamper:embedded_json")
    assert emb_res["wording_compliance"]["score"] < 100.0
    assert emb_res["total_violation_hits"] >= 1


def test_simplicity_linter_on_standalone_html() -> None:
    """Verify standalone HTML meets the teleion-design-system open-surface simplicity standard."""
    _ensure_artifacts_built()
    linter_script = Path.home() / ".agents" / "skills" / "teleion-design-system" / "scripts" / "simplicity_linter.py"
    if linter_script.exists():
        proc = subprocess.run(
            [sys.executable, str(linter_script), "--html-file", str(DIST_HTML_PATH)],
            check=True,
            capture_output=True,
            text=True,
        )
        payload = json.loads(proc.stdout)
        result = payload["results"][0]
        assert result["meets_usable_clarity_floor"] is True
        assert result["clarity_score_0_100"] >= 90.0, result
        assert result["visible_pre_blocks"] == 0
        assert result["jargon_hits_count"] == 0
        assert result["em_dash_count"] == 0
    else:
        auditor = WordingAuditor.from_files()
        res = auditor.evaluate_html(DIST_HTML_PATH.read_text(encoding="utf-8"), str(DIST_HTML_PATH))
        assert res["simplicity_score_0_100"] >= 90.0
        assert res["open_surface_pre_blocks"] == 0


def test_playwright_desktop_and_mobile_interactive_verification() -> None:
    """Verify dist/Teleion-Org-Brain-Demo.html in headless Chromium at 1280x900 and 390x844."""
    _ensure_artifacts_built()
    os.environ.pop("DISPLAY", None)
    cell = load_default_grid().resolve_cell()
    pw_report = verify_with_playwright(DIST_HTML_PATH, cell)

    assert pw_report["all_viewports_clean"] is True, pw_report
    assert len(pw_report["viewports"]) == 2
    by_label = {vp["label"]: vp for vp in pw_report["viewports"]}
    assert by_label["desktop"]["width"] == 1280
    assert by_label["desktop"]["height"] == 900
    assert by_label["mobile"]["width"] == 390
    assert by_label["mobile"]["height"] == 844

    expected_default_roi = RoiModeler().estimate(
        agent_count=cell.get_int("agent_count_default"),
        weekly_rework_hours=cell.get_float("weekly_rework_hours_default"),
        hourly_rate_usd=cell.get_float("hourly_rate_usd_default"),
    )

    for vp in pw_report["viewports"]:
        assert vp["console_errors"] == 0, vp
        assert vp["page_errors"] == 0, vp
        assert vp["external_requests"] == 0, vp
        assert vp["horizontal_overflow_px"] == 0, vp
        assert vp["interactive_verified"] is True, vp
        assert vp["tab_count"] == 8
        assert vp["unique_prompts_rendered"] == 8
        assert vp["svg_node_count"] >= 4
        assert abs(vp["roi_default_payback_multiple"] - expected_default_roi["payback_multiple"]["mean"]) <= 0.1
        assert abs(vp["roi_default_hours_saved"] - expected_default_roi["monthly_hours_saved"]["mean"]) <= 0.1
        assert vp["roi_high_payback_multiple"] > vp["roi_low_payback_multiple"]
