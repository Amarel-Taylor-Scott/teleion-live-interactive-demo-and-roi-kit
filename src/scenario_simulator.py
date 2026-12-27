"""Deterministic side-by-side comparative retrieval simulator with bootstrap 95% CIs."""

from __future__ import annotations

import json
import math
import random
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

from .grid_runtime import GridCell, NodeGrid, load_default_grid

DIMENSIONS: Tuple[str, ...] = (
    "accuracy",
    "relevance",
    "reliability",
    "confidence",
    "novelty",
)


def default_corpus_path() -> Path:
    """Resolve the canonical declarative comparative scenario corpus path."""
    return Path(__file__).resolve().parent.parent / "data" / "demo_scenarios.json"


def _sorted_quantile(sorted_values: Sequence[float], quantile: float) -> float:
    count = len(sorted_values)
    if count == 0:
        return 0.0
    if count == 1:
        return float(sorted_values[0])
    pos = quantile * float(count - 1)
    lo_idx = int(math.floor(pos))
    hi_idx = int(math.ceil(pos))
    frac = pos - float(lo_idx)
    return float(sorted_values[lo_idx]) * (1.0 - frac) + float(sorted_values[hi_idx]) * frac


def bootstrap_mean_ci(
    values: Sequence[float],
    cell: GridCell,
    rng: random.Random,
    clamp_to_score_scale: bool = True,
) -> Dict[str, float]:
    """Compute point mean and deterministic bootstrap 95% confidence interval."""
    scale_min = cell.get_float("score_scale_min")
    scale_max = cell.get_float("score_scale_max")
    resamples = cell.get_int("bootstrap_resamples")
    low_q = cell.get_float("ci_lower_quantile")
    high_q = cell.get_float("ci_upper_quantile")
    digits = cell.get_int("score_round_digits")
    ci_level = cell.get_float("ci_level_pct")

    sample_count = len(values)
    if sample_count == 0:
        return {
            "score": 0.0,
            "ci_low": 0.0,
            "ci_high": 0.0,
            "ci_level_pct": ci_level,
            "sample_count": 0,
        }

    floats = [float(v) for v in values]
    mean_val = sum(floats) / float(sample_count)
    boot_means: List[float] = []
    for _ in range(resamples):
        total = 0.0
        for _ in range(sample_count):
            total += floats[rng.randrange(sample_count)]
        boot_means.append(total / float(sample_count))
    boot_means.sort()

    raw_low = _sorted_quantile(boot_means, low_q)
    raw_high = _sorted_quantile(boot_means, high_q)

    if clamp_to_score_scale:
        mean_val = max(scale_min, min(scale_max, mean_val))
        raw_low = max(scale_min, min(mean_val, raw_low))
        raw_high = max(mean_val, min(scale_max, raw_high))
    else:
        raw_low = min(mean_val, raw_low)
        raw_high = max(mean_val, raw_high)

    return {
        "score": round(mean_val, digits),
        "ci_low": round(raw_low, digits),
        "ci_high": round(raw_high, digits),
        "ci_level_pct": ci_level,
        "sample_count": sample_count,
    }


def _probe_composite(probe: Mapping[str, Any], weights: Mapping[str, float]) -> float:
    total = 0.0
    for dim in DIMENSIONS:
        total += float(probe[dim]) * float(weights[dim])
    return total


class ScenarioSimulator:
    """Evaluates stateless baseline vs graph+vector enriched responses across multi-domain traces."""

    def __init__(
        self,
        corpus: Mapping[str, Any],
        grid: Optional[NodeGrid] = None,
        regime: Optional[str] = None,
    ) -> None:
        self._grid = grid or load_default_grid()
        self._cell = self._grid.resolve_cell(regime=regime)
        self._corpus = dict(corpus)
        self._weights: Dict[str, float] = {
            "accuracy": self._cell.get_float("weight_accuracy"),
            "relevance": self._cell.get_float("weight_relevance"),
            "reliability": self._cell.get_float("weight_reliability"),
            "confidence": self._cell.get_float("weight_confidence"),
            "novelty": self._cell.get_float("weight_novelty"),
        }

    @classmethod
    def from_files(
        cls,
        corpus_path: Optional[Path] = None,
        grid: Optional[NodeGrid] = None,
        regime: Optional[str] = None,
    ) -> "ScenarioSimulator":
        raw = json.loads(Path(corpus_path or default_corpus_path()).read_text(encoding="utf-8"))
        return cls(raw, grid=grid, regime=regime)

    @property
    def cell(self) -> GridCell:
        return self._cell

    @property
    def grid(self) -> NodeGrid:
        return self._grid

    def _evaluate_arm(
        self,
        probes: Sequence[Mapping[str, Any]],
        rng: random.Random,
    ) -> Dict[str, Dict[str, float]]:
        metrics: Dict[str, Dict[str, float]] = {}
        for dim in DIMENSIONS:
            dim_values = [float(p[dim]) for p in probes]
            metrics[dim] = bootstrap_mean_ci(dim_values, self._cell, rng, clamp_to_score_scale=True)
        comp_values = [_probe_composite(p, self._weights) for p in probes]
        metrics["composite"] = bootstrap_mean_ci(
            comp_values, self._cell, rng, clamp_to_score_scale=True
        )
        return metrics

    def _evaluate_trace_summary(self, graph_trace: Mapping[str, Any]) -> Dict[str, Any]:
        digits = self._cell.get_int("score_round_digits")
        usable_floor = self._cell.get_float("default_usable_confidence_0_100")
        nodes = list(graph_trace.get("nodes", ()))
        edges = list(graph_trace.get("edges", ()))
        node_confs = [float(n["confidence_0_100"]) for n in nodes]
        edge_strengths = [float(e["strength_0_100"]) for e in edges]
        mean_node_conf = sum(node_confs) / float(len(node_confs)) if node_confs else 0.0
        mean_edge_str = sum(edge_strengths) / float(len(edge_strengths)) if edge_strengths else 0.0
        min_node_conf = min(node_confs) if node_confs else 0.0
        return {
            "node_count": len(nodes),
            "edge_count": len(edges),
            "mean_node_confidence_0_100": round(mean_node_conf, digits),
            "min_node_confidence_0_100": round(min_node_conf, digits),
            "mean_edge_strength_0_100": round(mean_edge_str, digits),
            "all_nodes_above_usable_floor": min_node_conf >= usable_floor,
            "usable_confidence_floor": usable_floor,
        }

    def run_all(self) -> Dict[str, Any]:
        """Run deterministic comparative evaluation across all scenarios in the declarative corpus."""
        rng = random.Random(self._cell.get_int("bootstrap_rng_seed"))
        digits = self._cell.get_int("score_round_digits")
        ratio_digits = self._cell.get_int("ratio_round_digits")
        usable_floor = self._cell.get_float("default_usable_confidence_0_100")
        evidence_label = str(self._corpus.get("scenario_evidence_label", "modeled 2026-12-26"))

        scenario_results: List[Dict[str, Any]] = []
        all_stateless_probes: Dict[str, List[float]] = {dim: [] for dim in DIMENSIONS}
        all_stateless_probes["composite"] = []
        all_enriched_probes: Dict[str, List[float]] = {dim: [] for dim in DIMENSIONS}
        all_enriched_probes["composite"] = []
        all_paired_acc_lifts: List[float] = []
        all_paired_comp_lifts: List[float] = []
        stateless_latencies: List[float] = []
        enriched_latencies: List[float] = []

        for scenario in self._corpus.get("scenarios", ()):
            stateless_raw = scenario["stateless_bot"]
            enriched_raw = scenario["org_brain_bot"]
            stateless_probes = list(stateless_raw["criterion_probes"])
            enriched_probes = list(enriched_raw["criterion_probes"])

            stateless_metrics = self._evaluate_arm(stateless_probes, rng)
            enriched_metrics = self._evaluate_arm(enriched_probes, rng)

            paired_acc_diffs = [
                float(ep["accuracy"]) - float(sp["accuracy"])
                for sp, ep in zip(stateless_probes, enriched_probes)
            ]
            paired_comp_diffs = [
                _probe_composite(ep, self._weights) - _probe_composite(sp, self._weights)
                for sp, ep in zip(stateless_probes, enriched_probes)
            ]
            acc_lift_ci = bootstrap_mean_ci(
                paired_acc_diffs, self._cell, rng, clamp_to_score_scale=False
            )
            comp_lift_ci = bootstrap_mean_ci(
                paired_comp_diffs, self._cell, rng, clamp_to_score_scale=False
            )

            stateless_ms = float(stateless_raw["latency_ms"])
            enriched_ms = float(enriched_raw["latency_ms"])
            latency_reduction_ms = round(stateless_ms - enriched_ms, digits)
            speedup_ratio = round(
                stateless_ms / enriched_ms if enriched_ms > 0.0 else 0.0,
                ratio_digits,
            )

            non_overlapping_acc = (
                enriched_metrics["accuracy"]["ci_low"] > stateless_metrics["accuracy"]["ci_high"]
            )
            non_overlapping_comp = (
                enriched_metrics["composite"]["ci_low"] > stateless_metrics["composite"]["ci_high"]
            )

            trace_summary = self._evaluate_trace_summary(enriched_raw["graph_trace"])

            for dim in DIMENSIONS:
                all_stateless_probes[dim].extend(float(p[dim]) for p in stateless_probes)
                all_enriched_probes[dim].extend(float(p[dim]) for p in enriched_probes)
            all_stateless_probes["composite"].extend(
                _probe_composite(p, self._weights) for p in stateless_probes
            )
            all_enriched_probes["composite"].extend(
                _probe_composite(p, self._weights) for p in enriched_probes
            )
            all_paired_acc_lifts.extend(paired_acc_diffs)
            all_paired_comp_lifts.extend(paired_comp_diffs)
            stateless_latencies.append(stateless_ms)
            enriched_latencies.append(enriched_ms)

            scenario_results.append(
                {
                    "scenario_id": str(scenario["scenario_id"]),
                    "short_label": str(scenario["short_label"]),
                    "title": str(scenario["title"]),
                    "domain_tag": str(scenario["domain_tag"]),
                    "persona": str(scenario["persona"]),
                    "prompt": str(scenario["prompt"]),
                    "evidence_label": evidence_label,
                    "stateless": {
                        "answer": str(stateless_raw["answer"]),
                        "failure_mode": str(stateless_raw["failure_mode"]),
                        "latency_ms": round(stateless_ms, digits),
                        "metrics": stateless_metrics,
                        "meets_usable_accuracy_floor": (
                            stateless_metrics["accuracy"]["score"] >= usable_floor
                        ),
                    },
                    "enriched": {
                        "answer": str(enriched_raw["answer"]),
                        "resolution_note": str(enriched_raw["resolution_note"]),
                        "latency_ms": round(enriched_ms, digits),
                        "vector_match_score_0_100": round(
                            float(enriched_raw["vector_match_score_0_100"]), digits
                        ),
                        "graph_hops": int(enriched_raw["graph_hops"]),
                        "graph_trace": enriched_raw["graph_trace"],
                        "trace_summary": trace_summary,
                        "metrics": enriched_metrics,
                        "meets_usable_accuracy_floor": (
                            enriched_metrics["accuracy"]["score"] >= usable_floor
                        ),
                    },
                    "comparison": {
                        "accuracy_lift": acc_lift_ci,
                        "composite_lift": comp_lift_ci,
                        "latency_reduction_ms": latency_reduction_ms,
                        "speedup_ratio": speedup_ratio,
                        "non_overlapping_accuracy_ci": non_overlapping_acc,
                        "non_overlapping_composite_ci": non_overlapping_comp,
                    },
                }
            )

        aggregate_stateless = {
            key: bootstrap_mean_ci(vals, self._cell, rng, clamp_to_score_scale=True)
            for key, vals in all_stateless_probes.items()
        }
        aggregate_enriched = {
            key: bootstrap_mean_ci(vals, self._cell, rng, clamp_to_score_scale=True)
            for key, vals in all_enriched_probes.items()
        }
        aggregate_acc_lift = bootstrap_mean_ci(
            all_paired_acc_lifts, self._cell, rng, clamp_to_score_scale=False
        )
        aggregate_comp_lift = bootstrap_mean_ci(
            all_paired_comp_lifts, self._cell, rng, clamp_to_score_scale=False
        )

        mean_stateless_ms = (
            sum(stateless_latencies) / float(len(stateless_latencies))
            if stateless_latencies
            else 0.0
        )
        mean_enriched_ms = (
            sum(enriched_latencies) / float(len(enriched_latencies))
            if enriched_latencies
            else 0.0
        )
        non_overlapping_count = sum(
            1 for s in scenario_results if s["comparison"]["non_overlapping_accuracy_ci"]
        )

        self._grid.cost_ledger.record(
            regime=self._cell.regime,
            cell_id=self._cell.cell_id,
            workload_signature="multi_domain_comparative_eval",
            mean_latency_ms=round(mean_enriched_ms, digits),
            utility_score=aggregate_enriched["composite"]["score"],
            violation_count=len(scenario_results) - non_overlapping_count,
        )

        return {
            "schema_id": "universal.comparative_simulation_report.v1",
            "evidence_label": evidence_label,
            "grid_provenance": {
                "grid_id": self._cell.grid_id,
                "generation": self._cell.generation,
                "regime": self._cell.regime,
                "cell_id": self._cell.cell_id,
            },
            "scenario_count": len(scenario_results),
            "expected_scenario_count": self._cell.get_int("expected_scenario_count"),
            "non_overlapping_accuracy_ci_count": non_overlapping_count,
            "all_scenarios_non_overlapping_ci": non_overlapping_count == len(scenario_results),
            "aggregate": {
                "stateless": aggregate_stateless,
                "enriched": aggregate_enriched,
                "accuracy_lift": aggregate_acc_lift,
                "composite_lift": aggregate_comp_lift,
                "mean_stateless_latency_ms": round(mean_stateless_ms, digits),
                "mean_enriched_latency_ms": round(mean_enriched_ms, digits),
                "mean_speedup_ratio": round(
                    mean_stateless_ms / mean_enriched_ms if mean_enriched_ms > 0.0 else 0.0,
                    ratio_digits,
                ),
            },
            "scenarios": scenario_results,
        }
