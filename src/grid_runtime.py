"""Grid-first configuration runtime with ParameterBounds, GridLedger, OperationCostLedger, and boundary auto-expansion."""

from __future__ import annotations

import copy
import hashlib
import json
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Mapping, Optional, Sequence, Tuple

LIFECYCLE_STATES: Tuple[str, ...] = (
    "represented",
    "applicable",
    "proposed",
    "dispatched",
    "evaluated",
    "verified",
    "promoted",
)


class GridLifecycleError(ValueError):
    """Raised when a configuration cell violates monotonic lifecycle progression rules."""


class GridConstraintError(ValueError):
    """Raised when a configuration cell violates a cross-parameter grid constraint."""


@dataclass(frozen=True)
class NodeParameter:
    """Single typed axis inside a multi-dimensional NodeGrid."""

    name: str
    kind: str
    default: Any
    low: Optional[float] = None
    high: Optional[float] = None
    choices: Tuple[Any, ...] = field(default_factory=tuple)
    unit: str = ""
    description: str = ""

    def clamp(self, value: Any) -> Any:
        """Clamp or validate a candidate value strictly within declared axis bounds."""
        if self.kind == "boolean":
            if not isinstance(value, bool):
                raise ValueError(f"Parameter '{self.name}' requires a boolean value.")
            return value
        if self.kind == "choice":
            if value not in self.choices:
                raise ValueError(
                    f"Parameter '{self.name}' value {value!r} not in allowed choices {self.choices!r}."
                )
            return value
        if self.kind == "integer_range":
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError(f"Parameter '{self.name}' requires an integer numeric value.")
            numeric = int(round(value))
            low_bound = int(self.low) if self.low is not None else numeric
            high_bound = int(self.high) if self.high is not None else numeric
            if numeric < low_bound:
                return low_bound
            if numeric > high_bound:
                return high_bound
            return numeric
        if self.kind == "float_range":
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise ValueError(f"Parameter '{self.name}' requires a float numeric value.")
            numeric_f = float(value)
            low_f = float(self.low) if self.low is not None else numeric_f
            high_f = float(self.high) if self.high is not None else numeric_f
            if numeric_f < low_f:
                return low_f
            if numeric_f > high_f:
                return high_f
            return numeric_f
        raise ValueError(f"Unsupported axis kind '{self.kind}' on parameter '{self.name}'.")

    def to_dict(self) -> Dict[str, Any]:
        payload: Dict[str, Any] = {
            "name": self.name,
            "kind": self.kind,
            "default": self.default,
            "unit": self.unit,
            "description": self.description,
        }
        if self.low is not None:
            payload["low"] = self.low
        if self.high is not None:
            payload["high"] = self.high
        if self.choices:
            payload["choices"] = list(self.choices)
        return payload


@dataclass(frozen=True)
class GridConstraint:
    """Declarative cross-parameter constraint enforced across resolved grid cells."""

    name: str
    kind: str
    fields: Tuple[str, ...] = field(default_factory=tuple)
    target: Optional[float] = None
    target_field: Optional[str] = None
    left: Optional[str] = None
    right: Optional[str] = None

    def validate(self, values: Mapping[str, Any], epsilon: float) -> None:
        if self.kind == "sum_equals":
            total = sum(float(values[f]) for f in self.fields)
            expected = float(self.target if self.target is not None else 0.0)
            if abs(total - expected) > epsilon:
                raise GridConstraintError(
                    f"Constraint '{self.name}' failed: sum({self.fields})={total} != {expected}."
                )
            return
        if self.kind == "sum_fields_equal_field":
            if self.target_field is None:
                raise GridConstraintError(f"Constraint '{self.name}' missing target_field.")
            total = sum(float(values[f]) for f in self.fields)
            expected = float(values[self.target_field])
            if abs(total - expected) > epsilon:
                raise GridConstraintError(
                    f"Constraint '{self.name}' failed: sum({self.fields})={total} != {self.target_field}({expected})."
                )
            return
        if self.kind == "greater_than":
            if self.left is None or self.right is None:
                raise GridConstraintError(f"Constraint '{self.name}' missing left/right fields.")
            if not (float(values[self.left]) > float(values[self.right])):
                raise GridConstraintError(
                    f"Constraint '{self.name}' failed: {self.left}({values[self.left]}) <= {self.right}({values[self.right]})."
                )
            return
        if self.kind == "greater_or_equal":
            if self.left is None or self.right is None:
                raise GridConstraintError(f"Constraint '{self.name}' missing left/right fields.")
            if not (float(values[self.left]) >= float(values[self.right])):
                raise GridConstraintError(
                    f"Constraint '{self.name}' failed: {self.left}({values[self.left]}) < {self.right}({values[self.right]})."
                )
            return
        raise GridConstraintError(f"Unknown constraint kind '{self.kind}' in '{self.name}'.")


class ParameterBounds:
    """Runtime boundary clamping and cross-parameter constraint enforcer."""

    def __init__(
        self,
        axes: Mapping[str, NodeParameter],
        constraints: Sequence[GridConstraint],
        float_equality_epsilon: float,
    ) -> None:
        self._axes = dict(axes)
        self._constraints = tuple(constraints)
        self._epsilon = float(float_equality_epsilon)

    def clamp_value(self, name: str, value: Any) -> Any:
        if name not in self._axes:
            raise KeyError(f"Unknown grid parameter '{name}'.")
        return self._axes[name].clamp(value)

    def clamp_cell(self, raw_values: Mapping[str, Any]) -> Dict[str, Any]:
        clamped: Dict[str, Any] = {}
        for name, axis in self._axes.items():
            candidate = raw_values.get(name, axis.default)
            clamped[name] = axis.clamp(candidate)
        self.validate_cell(clamped)
        return clamped

    def validate_cell(self, values: Mapping[str, Any]) -> None:
        for name, axis in self._axes.items():
            if name not in values:
                raise KeyError(f"Missing required grid parameter '{name}'.")
            axis.clamp(values[name])
        for constraint in self._constraints:
            constraint.validate(values, self._epsilon)


@dataclass(frozen=True)
class GridCell:
    """Resolved, validated configuration cell from a specific NodeGrid generation."""

    cell_id: str
    grid_id: str
    generation: int
    regime: str
    values: Mapping[str, Any]

    def get(self, key: str) -> Any:
        if key not in self.values:
            raise KeyError(f"Parameter '{key}' not present in GridCell '{self.cell_id}'.")
        return self.values[key]

    def get_int(self, key: str) -> int:
        return int(self.get(key))

    def get_float(self, key: str) -> float:
        return float(self.get(key))

    def get_bool(self, key: str) -> bool:
        val = self.get(key)
        if not isinstance(val, bool):
            raise TypeError(f"Parameter '{key}' is not a boolean.")
        return val

    def get_str(self, key: str) -> str:
        return str(self.get(key))

    def to_dict(self) -> Dict[str, Any]:
        return {
            "cell_id": self.cell_id,
            "grid_id": self.grid_id,
            "generation": self.generation,
            "regime": self.regime,
            "values": dict(self.values),
        }


@dataclass
class GridLedgerEntry:
    """Single lifecycle state transition for a configuration cell."""

    cell_id: str
    state: str
    recorded_at_utc: str
    evidence: Dict[str, Any]


class GridLedger:
    """Enforces monotonic cell lifecycle transitions and blocks unverified promotions."""

    def __init__(self) -> None:
        self._state_by_cell: Dict[str, str] = {}
        self._history: List[GridLedgerEntry] = []

    def current_state(self, cell_id: str) -> Optional[str]:
        return self._state_by_cell.get(cell_id)

    def transition(
        self,
        cell_id: str,
        target_state: str,
        evidence: Optional[Mapping[str, Any]] = None,
    ) -> GridLedgerEntry:
        if target_state not in LIFECYCLE_STATES:
            raise GridLifecycleError(f"Unknown lifecycle state '{target_state}'.")

        target_idx = LIFECYCLE_STATES.index(target_state)
        current = self._state_by_cell.get(cell_id)

        if current is None:
            if target_idx != 0:
                raise GridLifecycleError(
                    f"Cell '{cell_id}' must enter 'represented' before '{target_state}'."
                )
        else:
            current_idx = LIFECYCLE_STATES.index(current)
            if target_idx != current_idx + 1:
                raise GridLifecycleError(
                    f"Cell '{cell_id}' cannot jump from '{current}' to '{target_state}'."
                )

        if target_state == "promoted" and current != "verified":
            raise GridLifecycleError(
                f"Cell '{cell_id}' cannot be promoted without prior 'verified' state."
            )

        entry = GridLedgerEntry(
            cell_id=cell_id,
            state=target_state,
            recorded_at_utc=datetime.now(timezone.utc).isoformat(),
            evidence=dict(evidence or {}),
        )
        self._state_by_cell[cell_id] = target_state
        self._history.append(entry)
        return entry

    def advance_to(
        self,
        cell_id: str,
        target_state: str,
        evidence: Optional[Mapping[str, Any]] = None,
    ) -> List[GridLedgerEntry]:
        """Advance a cell step-by-step through every declared intermediate state."""
        if target_state not in LIFECYCLE_STATES:
            raise GridLifecycleError(f"Unknown lifecycle state '{target_state}'.")
        target_idx = LIFECYCLE_STATES.index(target_state)
        current = self._state_by_cell.get(cell_id)
        start_idx = 0 if current is None else LIFECYCLE_STATES.index(current) + 1
        entries: List[GridLedgerEntry] = []
        for idx in range(start_idx, target_idx + 1):
            entries.append(self.transition(cell_id, LIFECYCLE_STATES[idx], evidence))
        return entries

    def is_promoted(self, cell_id: str) -> bool:
        return self._state_by_cell.get(cell_id) == "promoted"

    def history(self, cell_id: Optional[str] = None) -> List[Dict[str, Any]]:
        return [
            {
                "cell_id": e.cell_id,
                "state": e.state,
                "recorded_at_utc": e.recorded_at_utc,
                "evidence": dict(e.evidence),
            }
            for e in self._history
            if cell_id is None or e.cell_id == cell_id
        ]


@dataclass(frozen=True)
class OperationCostRecord:
    """Empirical observation backing contextual regime selection."""

    regime: str
    cell_id: str
    workload_signature: str
    mean_latency_ms: float
    utility_score: float
    violation_count: int
    recorded_at_utc: str


class OperationCostLedger:
    """Records empirical run evidence to guide contextual grid regime selection."""

    def __init__(self) -> None:
        self._records: List[OperationCostRecord] = []

    def record(
        self,
        regime: str,
        cell_id: str,
        workload_signature: str,
        mean_latency_ms: float,
        utility_score: float,
        violation_count: int,
    ) -> OperationCostRecord:
        item = OperationCostRecord(
            regime=regime,
            cell_id=cell_id,
            workload_signature=workload_signature,
            mean_latency_ms=float(mean_latency_ms),
            utility_score=float(utility_score),
            violation_count=int(violation_count),
            recorded_at_utc=datetime.now(timezone.utc).isoformat(),
        )
        self._records.append(item)
        return item

    def best_regime_for(self, workload_signature: str, fallback_regime: str) -> str:
        matching = [
            r
            for r in self._records
            if r.workload_signature == workload_signature and r.violation_count == 0
        ]
        if not matching:
            return fallback_regime
        ranked = sorted(matching, key=lambda r: (-r.utility_score, r.mean_latency_ms))
        return ranked[0].regime

    def records(self) -> List[Dict[str, Any]]:
        return [
            {
                "regime": r.regime,
                "cell_id": r.cell_id,
                "workload_signature": r.workload_signature,
                "mean_latency_ms": r.mean_latency_ms,
                "utility_score": r.utility_score,
                "violation_count": r.violation_count,
                "recorded_at_utc": r.recorded_at_utc,
            }
            for r in self._records
        ]


class NodeGrid:
    """Multi-dimensional declarative configuration grid with boundary auto-expansion."""

    def __init__(self, spec: Mapping[str, Any]) -> None:
        self._spec = copy.deepcopy(dict(spec))
        self.schema_id = str(self._spec["schema_id"])
        self.grid_id = str(self._spec["grid_id"])
        self.generation = int(self._spec["generation"])
        self.default_regime = str(self._spec["default_regime"])
        self._meta_controls = dict(self._spec["meta_controls"])

        self._axes: Dict[str, NodeParameter] = {}
        for axis_raw in self._spec["axes"]:
            param = NodeParameter(
                name=str(axis_raw["name"]),
                kind=str(axis_raw["kind"]),
                default=axis_raw["default"],
                low=axis_raw.get("low"),
                high=axis_raw.get("high"),
                choices=tuple(axis_raw.get("choices", ())),
                unit=str(axis_raw.get("unit", "")),
                description=str(axis_raw.get("description", "")),
            )
            self._axes[param.name] = param

        self._constraints: Tuple[GridConstraint, ...] = tuple(
            GridConstraint(
                name=str(c["name"]),
                kind=str(c["kind"]),
                fields=tuple(c.get("fields", ())),
                target=c.get("target"),
                target_field=c.get("target_field"),
                left=c.get("left"),
                right=c.get("right"),
            )
            for c in self._spec.get("constraints", ())
        )
        self._regimes: Dict[str, Dict[str, Any]] = {
            str(k): dict(v) for k, v in self._spec.get("regimes", {}).items()
        }
        self.bounds = ParameterBounds(
            axes=self._axes,
            constraints=self._constraints,
            float_equality_epsilon=float(self._meta_controls["float_equality_epsilon"]),
        )
        self.ledger = GridLedger()
        self.cost_ledger = OperationCostLedger()

    @classmethod
    def from_file(cls, path: Path) -> "NodeGrid":
        raw = json.loads(Path(path).read_text(encoding="utf-8"))
        return cls(raw)

    @property
    def axes(self) -> Mapping[str, NodeParameter]:
        return dict(self._axes)

    @property
    def regimes(self) -> Tuple[str, ...]:
        return tuple(self._regimes.keys())

    def _compute_cell_id(self, regime: str, values: Mapping[str, Any]) -> str:
        payload = json.dumps(
            {
                "grid_id": self.grid_id,
                "generation": self.generation,
                "regime": regime,
                "values": dict(values),
            },
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
        digest = hashlib.sha256(payload).hexdigest()
        prefix_len = int(values["hash_display_prefix_len"])
        return f"{self.grid_id}:g{self.generation}:{regime}:{digest[:prefix_len]}"

    def resolve_cell(
        self,
        regime: Optional[str] = None,
        overrides: Optional[Mapping[str, Any]] = None,
    ) -> GridCell:
        chosen_regime = regime or self.default_regime
        if chosen_regime not in self._regimes:
            raise KeyError(f"Unknown grid regime '{chosen_regime}'.")
        merged: Dict[str, Any] = {name: axis.default for name, axis in self._axes.items()}
        merged.update(self._regimes[chosen_regime].get("overrides", {}))
        if overrides:
            merged.update(overrides)
        clamped = self.bounds.clamp_cell(merged)
        cell_id = self._compute_cell_id(chosen_regime, clamped)
        if self.ledger.current_state(cell_id) is None:
            self.ledger.transition(
                cell_id,
                "represented",
                {"regime": chosen_regime, "generation": self.generation},
            )
            self.ledger.transition(
                cell_id,
                "applicable",
                {"constraints_validated": len(self._constraints)},
            )
        return GridCell(
            cell_id=cell_id,
            grid_id=self.grid_id,
            generation=self.generation,
            regime=chosen_regime,
            values=clamped,
        )

    def select_regime(self, workload_signature: str, fallback_regime: Optional[str] = None) -> GridCell:
        selected = self.cost_ledger.best_regime_for(
            workload_signature=workload_signature,
            fallback_regime=fallback_regime or self.default_regime,
        )
        return self.resolve_cell(regime=selected)

    def expand_boundary(self, axis_name: str, observed_optimum: float) -> "NodeGrid":
        """Auto-expand a saturated numeric axis into a new NodeGrid generation."""
        if axis_name not in self._axes:
            raise KeyError(f"Unknown axis '{axis_name}'.")
        axis = self._axes[axis_name]
        if axis.kind not in ("integer_range", "float_range"):
            raise ValueError(f"Axis '{axis_name}' of kind '{axis.kind}' cannot auto-expand.")
        if axis.low is None or axis.high is None:
            raise ValueError(f"Axis '{axis_name}' missing low/high bounds.")

        span = float(axis.high) - float(axis.low)
        tolerance = float(self._meta_controls["boundary_saturation_tolerance"])
        expansion_factor = float(self._meta_controls["expansion_factor"])
        margin = span * tolerance

        new_low = float(axis.low)
        new_high = float(axis.high)
        expanded = False

        if float(observed_optimum) >= float(axis.high) - margin:
            new_high = float(axis.high) + span * (expansion_factor - 1.0)
            expanded = True
        if float(observed_optimum) <= float(axis.low) + margin:
            candidate_low = float(axis.low) - span * (expansion_factor - 1.0)
            new_low = candidate_low if axis.low < 0.0 else max(0.0, candidate_low)
            expanded = True

        if not expanded:
            return self

        next_spec = copy.deepcopy(self._spec)
        next_spec["generation"] = self.generation + 1
        for axis_raw in next_spec["axes"]:
            if axis_raw["name"] == axis_name:
                if axis.kind == "integer_range":
                    axis_raw["low"] = int(round(new_low))
                    axis_raw["high"] = int(round(new_high))
                else:
                    axis_raw["low"] = float(new_low)
                    axis_raw["high"] = float(new_high)
        return NodeGrid(next_spec)


def default_grid_path() -> Path:
    """Resolve the repository's canonical settings_grid.json path."""
    return Path(__file__).resolve().parent.parent / "config" / "settings_grid.json"


def load_default_grid(path: Optional[Path] = None) -> NodeGrid:
    """Load and return a fresh NodeGrid instance from config/settings_grid.json."""
    return NodeGrid.from_file(path or default_grid_path())
