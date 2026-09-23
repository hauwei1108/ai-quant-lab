"""Paired, research-only comparison of already-frozen policy predictions.

This module does not train a model, choose features or manufacture predictions.
Every policy is evaluated on the same original opportunities and costs.
"""
from __future__ import annotations

import math
from datetime import datetime
from typing import Any


def time_value(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if parsed.tzinfo is None:
        raise ValueError("comparison timestamps require a timezone")
    return parsed


def compare(plan: dict[str, Any], rows: list[dict[str, Any]], sources: dict[str, Any] | None = None) -> dict[str, Any]:
    if plan.get("mode") != "research" or plan.get("qualification_authority") is not False:
        raise ValueError("comparison must be research-only")
    policies = plan.get("policies")
    if policies != ["baseline", "simple_rule", "small_model"]:
        raise ValueError("the three comparison policies must be declared")
    minimum = plan.get("minimum_paired_observations")
    cost = plan.get("round_trip_cost_points")
    point_value = plan.get("point_value_twd")
    if isinstance(minimum, bool) or not isinstance(minimum, int) or minimum < 1 or any(isinstance(x,bool) or not isinstance(x,(int,float)) or not math.isfinite(x) or x <= 0 for x in (cost,point_value)):
        raise ValueError("comparison sample and costs must be fixed")
    if sources is None:
        return {"status":"not_measurable","reason":"missing_frozen_sources","comparison":None,"evaluation_use":"exploratory_only","qualification_authority":False,"paper_effect":"none","live_effect":"none"}
    universe=sources["opportunity_universe"]
    features=sources["feature_spec"]["features"]
    rule=sources["simple_rule"]
    model=sources["small_model"]
    if not isinstance(universe,list) or not isinstance(features,list) or not 1<=len(features)<=3 or len(set(features))!=len(features) or any(not isinstance(name,str) or not name for name in features):
        raise ValueError("a fixed opportunity universe and one to three features are required")
    if model.get("kind")!="linear_score" or set(model.get("coefficients",{}))!=set(features) or rule.get("feature") not in features or rule.get("operator") not in (">=","<="):
        raise ValueError("unsupported or inconsistent frozen rule/model")
    if any(isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value) for value in [model.get("intercept"),model.get("threshold"),rule.get("threshold"),*model["coefficients"].values()]):
        raise ValueError("frozen model values must be finite")
    original={row["opportunity_id"]:row for row in universe}
    if len(original)!=len(universe) or set(original)!={row.get("opportunity_id") for row in rows}:
        raise ValueError("the full original opportunity universe must be preserved")
    ids = set()
    ordered = []
    missing_predictions = 0
    for row in rows:
        key = row.get("opportunity_id")
        if not isinstance(key,str) or not key or key in ids:
            raise ValueError("opportunities must have unique identities")
        ids.add(key)
        baseline=original[key]
        if any(row.get(field)!=baseline.get(field) for field in ("decision_at","features_as_of","outcome_at","gross_pnl_points","features")):
            raise ValueError("opportunity data differs from its frozen source")
        decision_at = time_value(row["decision_at"])
        if time_value(row["features_as_of"]) > decision_at or time_value(row["outcome_at"]) <= decision_at:
            raise ValueError("future information or invalid outcome timing")
        gross = row.get("gross_pnl_points")
        if isinstance(gross,bool) or not isinstance(gross,(int,float)) or not math.isfinite(gross):
            raise ValueError("each opportunity needs the frozen strategy outcome")
        selected = row.get("selected")
        if not isinstance(selected,dict) or any(type(selected.get(policy)) is not bool for policy in policies):
            missing_predictions += 1
            continue
        if selected["baseline"] is not True:
            raise ValueError("baseline must retain every original opportunity")
        values=row.get("features",{})
        if set(values)!=set(features) or any(isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value) for value in values.values()):
            raise ValueError("feature values do not match the frozen specification")
        rule_selected=values[rule["feature"]]>=rule["threshold"] if rule["operator"]==">=" else values[rule["feature"]]<=rule["threshold"]
        score=model["intercept"]+sum(model["coefficients"][name]*values[name] for name in features)
        if not math.isfinite(score) or selected["simple_rule"]!=rule_selected or selected["small_model"]!=(score>=model["threshold"]) or row["model_training_end"]!=model["trained_through"]:
            raise ValueError("predictions do not reproduce the frozen rule/model")
        if time_value(row["model_training_end"]) >= decision_at:
            raise ValueError("model training overlaps the evaluated decision")
        ordered.append((decision_at,row))
    ordered.sort(key=lambda item:(item[0],item[1]["opportunity_id"]))
    result = {"paired_opportunities":len(ordered),"missing_predictions":missing_predictions,"minimum_paired_observations":minimum,"evaluation_use":"exploratory_only","qualification_authority":False,"paper_effect":"none","live_effect":"none","comparison":None}
    # Missing predictions must never silently select a more favorable subset.
    if missing_predictions or len(ordered) < minimum:
        return {**result,"status":"not_measurable","reason":"missing_predictions" if missing_predictions else "insufficient_paired_observations"}
    def summarize(selected_rows: list[dict[str, Any]], policy: str) -> dict[str, Any]:
        pnl = [row["gross_pnl_points"]-cost if row["selected"][policy] else 0.0 for row in selected_rows]
        trades = sum(row["selected"][policy] for row in selected_rows)
        equity=peak=drawdown=0.0
        for value in pnl:
            equity += value
            peak=max(peak,equity)
            drawdown=min(drawdown,equity-peak)
        return {"opportunities":len(selected_rows),"selected_trades":trades,"net_pnl_points":sum(pnl),"net_pnl_twd":sum(pnl)*point_value,"transaction_cost_points":trades*cost,"maximum_drawdown_twd":drawdown*point_value,"net_without_best_opportunity_points":sum(pnl)-max(pnl,default=0),"selection_fraction":trades/len(selected_rows) if selected_rows else None}

    comparisons = {}
    for policy in policies:
        comparisons[policy]=summarize([row for _,row in ordered],policy)
    baseline=comparisons["baseline"]["net_pnl_twd"]
    hard_regime=comparisons["simple_rule"]["net_pnl_twd"]
    for values in comparisons.values():
        values["incremental_net_pnl_twd"]=values["net_pnl_twd"]-baseline
        values["incremental_vs_current_hard_regime_twd"]=values["net_pnl_twd"]-hard_regime
    window_results={}
    windows=plan.get("windows",[])
    if windows:
        if not isinstance(windows,list) or any(not isinstance(item,dict) or set(item)!={"name","start","end"} for item in windows):
            raise ValueError("comparison windows must declare name, start and end")
        seen=set();previous_end=None
        for window in windows:
            name=window["name"]
            start,end=time_value(window["start"]),time_value(window["end"])
            if not isinstance(name,str) or not name or name in seen or start>end or previous_end is not None and start<=previous_end:
                raise ValueError("comparison windows must be unique and ordered")
            seen.add(name);previous_end=end
            subset=[row for at,row in ordered if start<=at<=end]
            values={policy:summarize(subset,policy) for policy in policies}
            window_baseline=values["baseline"]["net_pnl_twd"]
            window_hard=values["simple_rule"]["net_pnl_twd"]
            for item in values.values():
                item["incremental_net_pnl_twd"]=item["net_pnl_twd"]-window_baseline
                item["incremental_vs_current_hard_regime_twd"]=item["net_pnl_twd"]-window_hard
            window_results[name]={"start":window["start"],"end":window["end"],"comparison":values}
    return {**result,"status":"exploratory_comparison","comparison":comparisons,"windows":window_results,"freeze_timing_externally_attested":False,"limitations":["Source hashes and predictions are verified, but historical freeze timing is not externally attested; this is not independent OOS proof.","Skipping trades changes exposure. Lower drawdown or a short positive result alone does not establish value.","Compute, data and maintenance costs are reported separately; missing bills are not assumed to be zero."]}
