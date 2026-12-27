"""Deterministic Monte Carlo team and solo operator ROI modeler with 95% confidence intervals."""

from __future__ import annotations

import math
import random
from typing import Any, Dict, List, Mapping, Optional, Sequence

from .grid_runtime import GridCell, NodeGrid, load_default_grid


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


def _clamp_numeric(val: float, low: float, high: float) -> float:
    if val < low:
        return low
    if val > high:
        return high
    return val


class RoiModeler:
    """Grid-governed deterministic Monte Carlo ROI modeler across 1 to 50 agents."""

    def __init__(
        self,
        grid: Optional[NodeGrid] = None,
        regime: Optional[str] = None,
        evidence_label: str = "modeled 2026-12-26",
    ) -> None:
        self._grid = grid or load_default_grid()
        self._cell = self._grid.resolve_cell(regime=regime)
        self._evidence_label = evidence_label
        self._recovery_samples = self._sample_effective_recovery_factors()

    @property
    def cell(self) -> GridCell:
        return self._cell

    @property
    def grid(self) -> NodeGrid:
        return self._grid

    def _sample_effective_recovery_factors(self) -> List[float]:
        draws = self._cell.get_int("roi_monte_carlo_draws")
        seed = self._cell.get_int("roi_rng_seed")
        rec_low = self._cell.get_float("rework_recovery_fraction_low")
        rec_mode = self._cell.get_float("rework_recovery_fraction_mode")
        rec_high = self._cell.get_float("rework_recovery_fraction_high")
        adopt_low = self._cell.get_float("adoption_factor_low")
        adopt_mode = self._cell.get_float("adoption_factor_mode")
        adopt_high = self._cell.get_float("adoption_factor_high")

        rng = random.Random(seed)
        samples: List[float] = []
        for _ in range(draws):
            rec = rng.triangular(rec_low, rec_high, rec_mode)
            adopt = rng.triangular(adopt_low, adopt_high, adopt_mode)
            samples.append(rec * adopt)
        samples.sort()
        return samples

    def recovery_distribution_summary(self) -> Dict[str, float]:
        """Return exact Monte Carlo summary statistics for the effective recovery multiplier."""
        low_q = self._cell.get_float("ci_lower_quantile")
        high_q = self._cell.get_float("ci_upper_quantile")
        mean_factor = sum(self._recovery_samples) / float(len(self._recovery_samples))
        ci_low_factor = _sorted_quantile(self._recovery_samples, low_q)
        ci_high_factor = _sorted_quantile(self._recovery_samples, high_q)
        return {
            "mean_factor": mean_factor,
            "ci_low_factor": ci_low_factor,
            "ci_high_factor": ci_high_factor,
            "draws": len(self._recovery_samples),
            "ci_level_pct": self._cell.get_float("ci_level_pct"),
        }

    def coordination_multiplier(self, agent_count: int) -> float:
        """Compute strictly monotonic cross-agent coordination and drift multiplier."""
        min_agents = self._cell.get_int("agent_count_min")
        max_agents = self._cell.get_int("agent_count_max")
        clamped_agents = int(_clamp_numeric(float(agent_count), float(min_agents), float(max_agents)))
        log_w = self._cell.get_float("multi_agent_log_coordination_weight")
        lin_w = self._cell.get_float("multi_agent_linear_drift_weight")
        extra = float(clamped_agents - 1)
        return 1.0 + (log_w * math.log1p(extra)) + (lin_w * extra)

    def estimate(
        self,
        agent_count: int,
        weekly_rework_hours: float,
        hourly_rate_usd: float,
    ) -> Dict[str, Any]:
        """Model monthly hours saved, avoided rework USD, net value, and payback multiple with 95% CIs."""
        min_agents = self._cell.get_int("agent_count_min")
        max_agents = self._cell.get_int("agent_count_max")
        min_hours = self._cell.get_float("weekly_rework_hours_min")
        max_hours = self._cell.get_float("weekly_rework_hours_max")
        min_rate = self._cell.get_float("hourly_rate_usd_min")
        max_rate = self._cell.get_float("hourly_rate_usd_max")

        clamped_agents = int(_clamp_numeric(float(agent_count), float(min_agents), float(max_agents)))
        clamped_hours = _clamp_numeric(float(weekly_rework_hours), min_hours, max_hours)
        clamped_rate = _clamp_numeric(float(hourly_rate_usd), min_rate, max_rate)

        monthly_price = self._cell.get_float("monthly_subscription_price_usd")
        weeks_per_month = self._cell.get_float("weeks_per_month")
        days_per_month = self._cell.get_float("days_per_month")
        low_q = self._cell.get_float("ci_lower_quantile")
        high_q = self._cell.get_float("ci_upper_quantile")
        ci_level = self._cell.get_float("ci_level_pct")
        score_digits = self._cell.get_int("score_round_digits")
        usd_digits = self._cell.get_int("currency_round_digits")
        ratio_digits = self._cell.get_int("ratio_round_digits")

        coord_mult = self.coordination_multiplier(clamped_agents)
        monthly_baseline_rework_hours = clamped_hours * coord_mult * weeks_per_month

        hours_saved_draws = [monthly_baseline_rework_hours * f for f in self._recovery_samples]
        avoided_usd_draws = [h * clamped_rate for h in hours_saved_draws]
        net_usd_draws = [v - monthly_price for v in avoided_usd_draws]
        payback_mult_draws = [v / monthly_price for v in avoided_usd_draws]
        payback_days_draws = sorted(
            (monthly_price / v) * days_per_month for v in avoided_usd_draws if v > 0.0
        )

        draw_count = float(len(self._recovery_samples))
        mean_hours = sum(hours_saved_draws) / draw_count
        mean_avoided_usd = sum(avoided_usd_draws) / draw_count
        mean_net_usd = sum(net_usd_draws) / draw_count
        mean_payback_mult = sum(payback_mult_draws) / draw_count
        mean_payback_days = (
            sum(payback_days_draws) / float(len(payback_days_draws))
            if payback_days_draws
            else days_per_month
        )

        return {
            "evidence_label": self._evidence_label,
            "grid_cell_id": self._cell.cell_id,
            "regime": self._cell.regime,
            "inputs": {
                "agent_count": clamped_agents,
                "weekly_rework_hours": round(clamped_hours, score_digits),
                "hourly_rate_usd": round(clamped_rate, usd_digits),
                "monthly_subscription_price_usd": round(monthly_price, usd_digits),
                "coordination_multiplier": round(coord_mult, score_digits),
                "monthly_baseline_rework_hours": round(monthly_baseline_rework_hours, score_digits),
            },
            "monte_carlo_draws": len(self._recovery_samples),
            "ci_level_pct": ci_level,
            "monthly_hours_saved": {
                "mean": round(mean_hours, score_digits),
                "ci_low": round(_sorted_quantile(hours_saved_draws, low_q), score_digits),
                "ci_high": round(_sorted_quantile(hours_saved_draws, high_q), score_digits),
            },
            "avoided_rework_usd": {
                "mean": round(mean_avoided_usd, usd_digits),
                "ci_low": round(_sorted_quantile(avoided_usd_draws, low_q), usd_digits),
                "ci_high": round(_sorted_quantile(avoided_usd_draws, high_q), usd_digits),
            },
            "net_monthly_value_usd": {
                "mean": round(mean_net_usd, usd_digits),
                "ci_low": round(_sorted_quantile(net_usd_draws, low_q), usd_digits),
                "ci_high": round(_sorted_quantile(net_usd_draws, high_q), usd_digits),
            },
            "payback_multiple": {
                "mean": round(mean_payback_mult, ratio_digits),
                "ci_low": round(_sorted_quantile(payback_mult_draws, low_q), ratio_digits),
                "ci_high": round(_sorted_quantile(payback_mult_draws, high_q), ratio_digits),
            },
            "payback_days": {
                "mean": round(mean_payback_days, ratio_digits),
                "ci_low": round(_sorted_quantile(payback_days_draws, low_q), ratio_digits),
                "ci_high": round(_sorted_quantile(payback_days_draws, high_q), ratio_digits),
            },
        }

    def evaluate_presets(self, presets: Sequence[Mapping[str, Any]]) -> List[Dict[str, Any]]:
        """Evaluate declarative ROI presets across solo and multi-agent operating profiles."""
        results: List[Dict[str, Any]] = []
        for preset in presets:
            est = self.estimate(
                agent_count=int(preset["agent_count"]),
                weekly_rework_hours=float(preset["weekly_rework_hours"]),
                hourly_rate_usd=float(preset["hourly_rate_usd"]),
            )
            results.append(
                {
                    "id": str(preset["id"]),
                    "label": str(preset["label"]),
                    "estimate": est,
                }
            )
        return results

    def agent_count_monotonic_sweep(
        self,
        weekly_rework_hours: Optional[float] = None,
        hourly_rate_usd: Optional[float] = None,
    ) -> List[Dict[str, Any]]:
        """Evaluate ROI across every integer agent count from agent_count_min to agent_count_max."""
        min_agents = self._cell.get_int("agent_count_min")
        max_agents = self._cell.get_int("agent_count_max")
        hours = (
            float(weekly_rework_hours)
            if weekly_rework_hours is not None
            else self._cell.get_float("weekly_rework_hours_default")
        )
        rate = (
            float(hourly_rate_usd)
            if hourly_rate_usd is not None
            else self._cell.get_float("hourly_rate_usd_default")
        )
        return [
            self.estimate(
                agent_count=agent_n,
                weekly_rework_hours=hours,
                hourly_rate_usd=rate,
            )
            for agent_n in range(min_agents, max_agents + 1)
        ]

    def browser_runtime_params(self) -> Dict[str, Any]:
        """Export exact grid and Monte Carlo factor parameters for zero-drift browser slider sync."""
        dist = self.recovery_distribution_summary()
        return {
            "evidence_label": self._evidence_label,
            "monthly_subscription_price_usd": self._cell.get_float("monthly_subscription_price_usd"),
            "agent_count_min": self._cell.get_int("agent_count_min"),
            "agent_count_max": self._cell.get_int("agent_count_max"),
            "agent_count_default": self._cell.get_int("agent_count_default"),
            "weekly_rework_hours_min": self._cell.get_float("weekly_rework_hours_min"),
            "weekly_rework_hours_max": self._cell.get_float("weekly_rework_hours_max"),
            "weekly_rework_hours_default": self._cell.get_float("weekly_rework_hours_default"),
            "hourly_rate_usd_min": self._cell.get_float("hourly_rate_usd_min"),
            "hourly_rate_usd_max": self._cell.get_float("hourly_rate_usd_max"),
            "hourly_rate_usd_default": self._cell.get_float("hourly_rate_usd_default"),
            "weeks_per_month": self._cell.get_float("weeks_per_month"),
            "days_per_month": self._cell.get_float("days_per_month"),
            "multi_agent_log_coordination_weight": self._cell.get_float(
                "multi_agent_log_coordination_weight"
            ),
            "multi_agent_linear_drift_weight": self._cell.get_float(
                "multi_agent_linear_drift_weight"
            ),
            "recovery_mean_factor": dist["mean_factor"],
            "recovery_ci_low_factor": dist["ci_low_factor"],
            "recovery_ci_high_factor": dist["ci_high_factor"],
            "monte_carlo_draws": dist["draws"],
            "ci_level_pct": dist["ci_level_pct"],
            "score_round_digits": self._cell.get_int("score_round_digits"),
            "currency_round_digits": self._cell.get_int("currency_round_digits"),
            "ratio_round_digits": self._cell.get_int("ratio_round_digits"),
        }
