# Teleion Live Interactive Org Brain Playground and ROI Studio

Your Org Brain is a combined graph and vector database that supercharges your bots and agents for more value, faster answers, and smarter responses from day one.

One simple price for everything: $49 a month, customer support, 30-day refund with no questions asked.

## What This Repository Builds

1. **Side-by-Side Comparative Retrieval Simulator (`src/scenario_simulator.py`, `data/demo_scenarios.json`):**
   Evaluates 8 multi-domain workflows (engineering incident handoff, agency managing 5 client bot stacks, solo founder handling vendor conflict, research lead reconciling conflicting measurements, customer-support escalation, multi-repo release review, logistics exception triage, and financial reconciliation) with continuous 0 to 100 scores and 95% bootstrap confidence intervals (`modeled 2026-12-26`).
2. **Deterministic Team and Solo Operator ROI Modeler (`src/roi_modeler.py`):**
   Computes monthly hours saved, avoided rework dollar value, net monthly value, payback multiple, and payback days against the single $49 a month price across 1 to 50 bots with 4,000-draw Monte Carlo 95% confidence intervals (`modeled 2026-12-26`).
3. **Standalone Zero-CDN Interactive Demo Page (`src/playground_builder.py` -> `dist/Teleion-Org-Brain-Demo.html`):**
   Self-contained HTML playground featuring the 8-scenario switcher, animated SVG graph and vector retrieval trace, simulated live side-by-side typing comparison, interactive ROI calculator sliders, real benchmark evidence banner (`measured 2026-12-26`), and single $49 a month offer strip. Zero external scripts, zero CDNs, zero cookies.
4. **Deterministic Wording and Analog-Language Auditor (`src/wording_auditor.py`, `config/wording_rules_spec.json`):**
   Enforces 100.00/100 compliance across `dist/Teleion-Org-Brain-Demo.html` (including embedded interactive data), `data/`, and `reports/` with NFKC canonicalization, invisible stealth-character stripping, zero-em-dash verification, and Wilson 95% confidence intervals.

## Build and Verification Commands

```bash
python3 -m src.playground_builder
pytest -v
```

All tunable scoring weights, pricing bounds, Monte Carlo draw counts, bootstrap seeds, and viewport dimensions resolve from `config/settings_grid.json` via `src/grid_runtime.py`.
