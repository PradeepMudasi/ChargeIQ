"""Rescore the existing Phase 9A components and test rank sensitivity."""

from dataclasses import asdict, dataclass
from math import fsum

from .model import integer, quantity

COMPONENTS = (
    "demand", "occupancy", "distance", "infrastructure_scarcity", "positive_trend", "coverage",
)
EXPLANATIONS = {
    "demand": "Higher historical energy delivered near the cell",
    "occupancy": "More observed connected-port hours per device-day",
    "distance": "Greater distance to the nearest archived site",
    "infrastructure_scarcity": "Fewer archived sites within the search radius",
    "positive_trend": "Positive matched-device energy growth from 2018 to 2019",
    "coverage": "More historical device observation days",
}


@dataclass(frozen=True)
class EvidencePolicy:
    min_device_days: int = 30
    min_sessions: int = 0
    min_nearby_sites: int = 0
    require_matched_trend: bool = True

    def __post_init__(self):
        for name in ("min_device_days", "min_sessions", "min_nearby_sites"):
            integer(name, getattr(self, name))
        if type(self.require_matched_trend) is not bool:
            raise ValueError("require_matched_trend must be a boolean")


def normalized_weights(weights):
    if not isinstance(weights, dict) or set(weights) != set(COMPONENTS):
        raise ValueError("Supply weights for all six Phase 9A components")
    values = {key: quantity(key, weights[key]) for key in COMPONENTS}
    total = fsum(values.values())
    if not total:
        raise ValueError("At least one scoring weight must be positive")
    return {key: weight / total for key, weight in values.items()}


def rank_candidates(rows, weights, policy=EvidencePolicy()):
    normalized = normalized_weights(weights)
    result = []
    seen = set()
    for row in rows:
        key = row["cell_id"]
        if not isinstance(key, str) or not key or key in seen:
            raise ValueError("Candidate cell identifiers must be non-empty and unique")
        seen.add(key)
        components = {name: None if row[name] is None else quantity(name, float(row[name]), 0, 1)
                      for name in COMPONENTS}
        contributions = {name: (0.0 if not normalized[name] else
                                None if value is None else value * normalized[name])
                         for name, value in components.items()}
        evidence = {name: row[name] for name in ("nearby_device_observed_days", "nearby_sessions",
                                                "nearby_sites", "nearby_energy_kwh",
                                                "nearby_occupied_port_seconds", "nearest_site_m",
                                                "search_radius_m", "matched_energy_growth")}
        reasons = []
        for name, minimum in (("nearby_device_observed_days", policy.min_device_days),
                              ("nearby_sessions", policy.min_sessions),
                              ("nearby_sites", policy.min_nearby_sites)):
            if integer(name, evidence[name]) < minimum:
                reasons.append(f"{name} below {minimum}")
        if policy.require_matched_trend and evidence["matched_energy_growth"] is None:
            reasons.append("missing matched-year trend")
        reasons.extend(f"missing {name} component" for name, value in contributions.items() if value is None)
        score = None if reasons else fsum(contributions.values())
        drivers = sorted((name for name, value in contributions.items() if value),
                         key=lambda name: (-contributions[name], name))[:3] if not reasons else []
        result.append({
            "cell_id": key, "latitude": row["latitude"], "longitude": row["longitude"],
            "grid_m": row["grid_m"], "evidence": evidence, "components": components,
            "weighted_contributions": contributions, "score": score, "rank": None,
            "status": "insufficient_evidence" if reasons else "scored", "evidence_flags": reasons,
            "ranking_drivers": [{"component": name, "contribution": contributions[name],
                                 "explanation": EXPLANATIONS[name]} for name in drivers],
        })
    result.sort(key=lambda item: (item["score"] is None, -(item["score"] or 0), item["cell_id"]))
    for position, item in enumerate(result, 1):
        if item["score"] is not None:
            item["rank"] = position
    return result


def assess_candidates(rows, weights, policy=EvidencePolicy(), perturbation=0.25, top_k=5):
    rows = tuple(rows)
    quantity("weight perturbation", perturbation, 0, 1)
    integer("top_k", top_k, 1, 100)
    base = rank_candidates(rows, weights, policy)
    cases = [{"name": "base", "weights": normalized_weights(weights)}]
    ranks = {item["cell_id"]: {"base": item["rank"]} for item in base}
    if perturbation:
        for name in COMPONENTS:
            if not weights[name]:
                continue
            for sign, label in ((-1, "down"), (1, "up")):
                changed = {**weights, name: weights[name] * (1 + sign * perturbation)}
                if not any(changed.values()):
                    continue
                label = f"{name}_{label}"
                cases.append({"name": label, "weights": normalized_weights(changed)})
                for item in rank_candidates(rows, changed, policy):
                    ranks[item["cell_id"]][label] = item["rank"]
    for item in base:
        case_ranks = ranks[item["cell_id"]]
        eligible = [rank for rank in case_ranks.values() if rank is not None]
        item["sensitivity"] = {
            "best_rank": min(eligible) if eligible else None, "worst_rank": max(eligible) if eligible else None,
            "top_k_cases": sum(rank <= top_k for rank in eligible), "scored_cases": len(eligible),
            "case_ranks": case_ranks,
        }
    return {"kind": "exploratory_historical_assessment", "evidence_policy": asdict(policy),
            "weight_perturbation": perturbation, "top_k": top_k, "weight_cases": cases, "candidates": base}
