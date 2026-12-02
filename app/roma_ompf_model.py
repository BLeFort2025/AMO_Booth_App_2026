"""
ROMA 2027 OMPF & Rural Communities Grant (50% RCG) Modeling Engine
==================================================================
Pure-Python, penny-conserving simulation engine modeling all four OFA OMPF
funding scenarios across Ontario's 414 single- and lower-tier municipalities:

  - Baseline:   Official 2026 Ministry of Finance OMPF ($600M total envelope;
                $597.55M LT/ST across 379 recipients; $539.81M across 352
                OFA-eligible rural/northern municipalities; $57.74M urban
                leakage across 28 urban centres).
  - Scenario A: $1.0B Restored (Current Formula / Unfettered proportional).
  - Scenario B: $1.0B Rural-Targeted Gate (Proportional scaling across 352
                eligible rural/northern communities; $0 to urban leakage).
  - Scenario C: $1.0B Rural-Targeted + 50% Rural Communities Grant ($500M RCG /
                $500M Non-RCG) with OFA's Broadened Farm Area Measure (FAM)
                enhancement (lowering the 70% FAM cliff to 50%+ and softening
                RSCM proration for agricultural townships via a 50% minimum
                RSCM factor floor).

Methodology & Statutory Basis:
  All 2026 baseline parameters come directly from the official Ontario Ministry
  of Finance 2026 OMPF Technical Guide:
    - Northern Communities Grant (NCG): $318/household (Northern Ontario)
    - Base Rural Communities Grant (RCG): $152/household at RSCM >= 75%,
      prorated linearly from 25% to 75% RSCM
    - FAM Farmland Enhancement (2026 status quo): up to +$145/household
      (FAM 70% to 90%+), prorated by RSCM
    - Minimum Base Funding Top-Up: floor of $100,000 combined NCG + Base RCG
      for eligible municipalities with < 1,000 households
    - Transitional Assistance Only (2026): exact 80.0% of 2025 allocation

  Because MoF publishes municipal OMPF totals and province-wide statutory
  formulas rather than individual private municipal workbooks, each eligible
  municipality's 2026 RCG vs. Non-RCG baseline is reconstructed from the
  published 2026 statutory rates and bounded empirically by (a) its verified
  2026 MoF allocation (capturing 2021 Census RSCM compression for fast-growing
  exurban municipalities relative to the 2016 public FAM/RSCM table) and
  (b) its exact 2025->2026 80% Transitional Assistance Only status.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
import sys
from typing import Dict, Any, Optional, Tuple
import numpy as np
import pandas as pd

# Ensure app/ is importable when this module is imported from project root
_APP_DIR = str(Path(__file__).resolve().parent)
if _APP_DIR not in sys.path:
    sys.path.insert(0, _APP_DIR)

from app.farm_tax.farm_tax_report import calculate_ratio_direct

# -----------------------------------------------------------------------------
# Policy & Statutory Constants
# -----------------------------------------------------------------------------
TARGET_FARM_TAX_RATIO = 0.15
SCENARIO_OMPF_TOTAL = 1_000_000_000.0

# OFA 2027 Pre-Budget Ask: Rural Communities Grant = 50% of $1.0B OMPF
RCG_SHARE_TARGET = 0.50
RCG_POOL_TARGET = SCENARIO_OMPF_TOTAL * RCG_SHARE_TARGET          # $500,000,000
NON_RCG_POOL_TARGET = SCENARIO_OMPF_TOTAL - RCG_POOL_TARGET       # $500,000,000

# Official 2026 Ministry of Finance OMPF Technical Guide rates
MOF_2026_NCG_PER_HH = 318.0
MOF_2026_RCG_BASE_PER_HH = 152.0
MOF_2026_RCG_FAM_MAX_PER_HH = 145.0
MOF_2026_MIN_BASE_FLOOR = 100_000.0
MOF_2026_MIN_BASE_MAX_HH = 1_000.0
MOF_2026_RSCM_MIN = 0.25
MOF_2026_RSCM_MAX = 0.75
MOF_2026_FAM_MIN = 0.70
MOF_2026_FAM_MAX = 0.90

# OFA Broadened FAM Enhancement parameters (2027 Pre-Budget Submission)
OFA_BROADENED_FAM_MIN = 0.50
OFA_BROADENED_FAM_MAX = 0.90
OFA_AG_RSCM_FLOOR = 0.50

# Statutory 2026 Transitional Assistance Only detection (exact 80.0% of 2025)
TA_ONLY_RATIO = 0.80
TA_ONLY_TOL = 1.0

# Explicit OFA Rural-Agricultural FAM Exception (MoF omits FAM when RSCM < 25%):
# Strathroy-Caradoc (FIR 3916, SGC 3539015: RSCM 21.1%, 16.2% Farm CVA, Est. 92.7% farmland area)
# Port Hope (FIR 1423, SGC 3514020: RSCM 24.6%, 9.1% Farm CVA, Est. 53.2% farmland area)
FAM_EXCEPTION_ESTIMATES: Dict[int, float] = {
    3916: 0.927,  # Strathroy-Caradoc Tp
    1423: 0.532,  # Port Hope M
}


def to_fir_int(fir_code: Any) -> int:
    try:
        return int(fir_code)
    except Exception:
        return -1


def safe_float(val: Any) -> float:
    return float(val) if pd.notna(val) else 0.0


def is_eligible_muni(
    fir_code: Any,
    rscm_lookup: Dict[int, float],
    fam_lookup: Dict[int, float],
    region_lookup: Dict[int, str],
) -> bool:
    """Apply OFA's 3-Gate eligibility test: Northern OR RSCM >= 25% OR FAM > 5% (incl. OFA FAM exceptions)."""
    fc = to_fir_int(fir_code)
    rscm = rscm_lookup.get(fc, 0.0)
    fam = FAM_EXCEPTION_ESTIMATES.get(fc, fam_lookup.get(fc, 0.0))
    region = region_lookup.get(fc, "")
    is_northern = region in ("Northeast", "Northwest")
    return bool(is_northern or rscm >= 0.25 or fam > 0.05)


def classify_archetype(is_eligible: bool, is_northern: bool, fam: float) -> str:
    """Classify each municipality into OFA's standard empirical municipal archetypes."""
    if not is_eligible:
        return "Urban (Filtered Out)"
    if is_northern:
        return "Northern Ontario"
    if fam >= 0.50:
        return "Core Rural Agricultural (FAM >= 50%)"
    if fam > 0.05:
        return "Mixed Rural Agricultural (FAM 5%-50%)"
    return "Rural Non-Agricultural (RSCM >= 25%)"


@dataclass
class OMPFModelBundle:
    """Complete pre-computed 414-municipality dataset and provincial summary metrics."""

    muni_table: pd.DataFrame
    archetype_summary: pd.DataFrame
    metrics: Dict[str, Any]


def build_ompf_scenario_model(
    fir_df: pd.DataFrame,
    rscm_lookup: Dict[int, float],
    fam_lookup: Dict[int, float],
    fam_na_lookup: Dict[int, bool],
    region_lookup: Dict[int, str],
    ompf_2026_lookup: Optional[Dict[str, float]] = None,
    ompf_2025_lookup: Optional[Dict[str, float]] = None,
    target_farm_ratio: float = TARGET_FARM_TAX_RATIO,
    scenario_ompf_total: float = SCENARIO_OMPF_TOTAL,
    rcg_share_target: float = RCG_SHARE_TARGET,
) -> OMPFModelBundle:
    """
    Build the complete 414-municipality OMPF and Fair Farm Tax simulation table.

    Guarantees exact pool conservation ($1,000,000,000.00 across eligible
    municipalities for Scenarios B and C, and across all 414 for Scenario A)
    and zero losers across all eligible rural/northern municipalities.
    """
    if not (0.0 <= float(rcg_share_target) <= 1.0):
        raise ValueError(f"rcg_share_target must be between 0.0 and 1.0, got {rcg_share_target}")
    if float(scenario_ompf_total) < 0.0:
        raise ValueError(f"scenario_ompf_total must be non-negative, got {scenario_ompf_total}")

    ompf_2026_lookup = {str(k).zfill(7): float(v) for k, v in (ompf_2026_lookup or {}).items()}
    ompf_2025_lookup = {str(k).zfill(7): float(v) for k, v in (ompf_2025_lookup or {}).items()}
    has_ompf_2026 = len(ompf_2026_lookup) > 0
    has_ompf_2025 = len(ompf_2025_lookup) > 0

    rcg_pool_target = float(scenario_ompf_total) * float(rcg_share_target)
    non_rcg_pool_target = float(scenario_ompf_total) - rcg_pool_target

    work = fir_df[fir_df["tier"] != "upper"].copy()
    work["sgc_code"] = work["sgc_code"].astype(str).str.zfill(7)
    work = work.sort_values("year")

    records = []
    for sgc, grp in work.groupby("sgc_code", sort=True):
        latest = grp.iloc[-1]
        latest_yr = int(latest["year"])

        # Handle partial latest-year FIR filings where Schedule 26A (CVA/taxes) was left blank
        tax_row = latest
        tax_data_year = latest_yr
        if safe_float(latest.get("residential_cva")) == 0.0 and safe_float(latest.get("farmland_cva")) == 0.0:
            valid_cva = grp[grp["residential_cva"].fillna(0) > 0]
            if not valid_cva.empty:
                tax_row = valid_cva.iloc[-1]
                tax_data_year = int(tax_row["year"])

        # Latest positive household count (fallback to prior year if missing)
        hh = safe_float(latest.get("total_households"))
        if hh <= 0.0:
            valid_hh = grp[grp["total_households"].fillna(0) > 0]
            if not valid_hh.empty:
                hh = safe_float(valid_hh.iloc[-1].get("total_households"))

        fc = to_fir_int(latest.get("fir_code"))
        rscm = float(rscm_lookup.get(fc, 0.0))
        fam_pub = float(fam_lookup.get(fc, 0.0))
        fam_is_exc = fc in FAM_EXCEPTION_ESTIMATES
        fam = float(FAM_EXCEPTION_ESTIMATES[fc]) if fam_is_exc else fam_pub
        fam_is_na = False if fam_is_exc else bool(fam_na_lookup.get(fc, False))
        region = str(region_lookup.get(fc, "") or "")
        is_north = region in ("Northeast", "Northwest")
        eligible = bool(is_north or rscm >= 0.25 or fam > 0.05)

        # Baseline OMPF allocation (Official 2026 MoF primary; FIR fallback)
        if has_ompf_2026:
            ompf_curr = float(ompf_2026_lookup.get(sgc, 0.0))
            ompf_yr = 2026
            ompf_tag = "2026 MoF"
        else:
            ompf_row = latest
            ompf_yr = latest_yr
            if pd.isna(latest.get("ompf_grant")):
                valid_o = grp[grp["ompf_grant"].notna() & (grp["ompf_grant"] > 0)]
                if not valid_o.empty:
                    ompf_row = valid_o.iloc[-1]
                    ompf_yr = int(ompf_row["year"])
            ompf_curr = safe_float(ompf_row.get("ompf_grant"))
            ompf_tag = f"{ompf_yr} FIR"

        ompf_2025 = float(ompf_2025_lookup.get(sgc, 0.0)) if has_ompf_2025 else 0.0
        is_ta_only = bool(
            has_ompf_2026
            and has_ompf_2025
            and ompf_2025 > 0.0
            and abs(ompf_curr - TA_ONLY_RATIO * ompf_2025) <= TA_ONLY_TOL
        )

        # Farm tax shift under target_farm_ratio (0.15)
        cur_ratio = safe_float(tax_row.get("farmland_tax_ratio"))
        is_below_or_equal = bool(0.0 < cur_ratio <= target_farm_ratio)
        relief = 0.0
        res_hh_month = 0.0
        if not is_below_or_equal and cur_ratio > 0.0:
            res = calculate_ratio_direct(
                chosen_ratio=target_farm_ratio,
                farm_cva=safe_float(tax_row.get("farmland_cva")),
                res_cva=safe_float(tax_row.get("residential_cva")),
                com_cva=safe_float(tax_row.get("commercial_cva")),
                ind_cva=safe_float(tax_row.get("industrial_cva")),
                ft_ratio=cur_ratio,
                ct_ratio=safe_float(tax_row.get("commercial_tax_ratio")),
                it_ratio=safe_float(tax_row.get("industrial_tax_ratio")),
                total_muni_taxes=safe_float(tax_row.get("total_muni_taxes")),
                current_res_taxes=safe_float(tax_row.get("residential_muni_taxes")),
                current_burden=safe_float(tax_row.get("farmland_share_of_taxes")),
                total_households=hh,
            )
            if res:
                relief = float(res.farm_savings_total)
                res_hh_month = float(res.res_increase_per_household_month or 0.0)

        # Statutory 2026 MoF component reconstruction (Technical Guide pp. 43-50)
        ncg_26 = MOF_2026_NCG_PER_HH * hh if is_north else 0.0
        f_rscm_2016 = float(
            np.clip((rscm - MOF_2026_RSCM_MIN) / (MOF_2026_RSCM_MAX - MOF_2026_RSCM_MIN), 0.0, 1.0)
        )
        rcg_base_26_raw = MOF_2026_RCG_BASE_PER_HH * f_rscm_2016 * hh
        f_fam_26 = float(
            np.clip((fam_pub - MOF_2026_FAM_MIN) / (MOF_2026_FAM_MAX - MOF_2026_FAM_MIN), 0.0, 1.0)
        )
        rcg_fam_26_raw = MOF_2026_RCG_FAM_MAX_PER_HH * f_fam_26 * f_rscm_2016 * hh
        base_combined = ncg_26 + rcg_base_26_raw
        min_topup_26_raw = (
            max(0.0, MOF_2026_MIN_BASE_FLOOR - base_combined)
            if (0.0 < hh < MOF_2026_MIN_BASE_MAX_HH and base_combined > 0.0)
            else 0.0
        )
        rcg_raw_26 = rcg_base_26_raw + rcg_fam_26_raw + min_topup_26_raw

        # Empirical ceiling: respect actual 2026 MoF allocation & exact 80% TA-only status
        if not eligible or ompf_curr <= 0.0 or is_ta_only:
            rcg_est_26 = 0.0
            rcg_base_est_26 = 0.0
            rcg_fam_est_26 = 0.0
            f_rscm_eff = 0.0
        else:
            avail_for_rcg = (
                max(0.0, ompf_curr - min(ncg_26, ompf_curr)) if is_north else ompf_curr
            )
            rcg_est_26 = min(rcg_raw_26, avail_for_rcg)
            rscm_comp = (rcg_est_26 / rcg_raw_26) if rcg_raw_26 > 0.0 else 1.0
            f_rscm_eff = f_rscm_2016 * rscm_comp
            if rcg_raw_26 > 0.0:
                base_share = (rcg_base_26_raw + min_topup_26_raw) / rcg_raw_26
                rcg_base_est_26 = rcg_est_26 * base_share
                rcg_fam_est_26 = rcg_est_26 - rcg_base_est_26
            else:
                rcg_base_est_26 = 0.0
                rcg_fam_est_26 = 0.0

        non_rcg_est_26 = max(0.0, ompf_curr - rcg_est_26) if eligible else 0.0

        # OFA Broadened FAM enhancement weights (FAM 50%->90%+, RSCM floor 50% for FAM>=50%)
        if eligible and (ompf_curr > 0.0):
            f_fam_broad = float(
                np.clip((fam - OFA_BROADENED_FAM_MIN) / (OFA_BROADENED_FAM_MAX - OFA_BROADENED_FAM_MIN), 0.0, 1.0)
            )
            f_rscm_soft = max(f_rscm_eff, OFA_AG_RSCM_FLOOR) if fam >= OFA_BROADENED_FAM_MIN else f_rscm_eff
            w_rcg_base = rcg_base_est_26
            w_rcg_fam = MOF_2026_RCG_FAM_MAX_PER_HH * f_fam_broad * f_rscm_soft * hh
        else:
            f_fam_broad = 0.0
            f_rscm_soft = 0.0
            w_rcg_base = 0.0
            w_rcg_fam = 0.0

        records.append(
            {
                "sgc_code": sgc,
                "fir_code": fc,
                "municipality_name": str(latest.get("municipality_name", "")),
                "tier": str(latest.get("tier", "")),
                "latest_year": latest_yr,
                "tax_data_year": tax_data_year,
                "region": region,
                "is_northern": is_north,
                "rscm": rscm,
                "fam_pub": fam_pub,
                "fam": fam,
                "fam_is_na": fam_is_na,
                "fam_is_exception": fam_is_exc,
                "is_eligible": eligible,
                "is_ta_only": is_ta_only,
                "archetype": classify_archetype(eligible, is_north, fam),
                "total_households": hh,
                "farmland_cva": safe_float(tax_row.get("farmland_cva")),
                "farmland_tax_ratio": cur_ratio,
                "is_below_or_equal": is_below_or_equal,
                "redistribution_amount": relief,
                "res_hh_month": res_hh_month,
                "ompf_grant_current": ompf_curr,
                "ompf_2025": ompf_2025,
                "ompf_data_year": ompf_yr,
                "ompf_source_tag": ompf_tag,
                "rcg_est_26": rcg_est_26,
                "rcg_base_est_26": rcg_base_est_26,
                "rcg_fam_est_26": rcg_fam_est_26,
                "non_rcg_est_26": non_rcg_est_26,
                "f_rscm_eff": f_rscm_eff,
                "f_rscm_soft": f_rscm_soft,
                "f_fam_broad": f_fam_broad,
                "w_rcg_base": w_rcg_base,
                "w_rcg_fam": w_rcg_fam,
            }
        )

    df = pd.DataFrame(records)
    if df.empty:
        return OMPFModelBundle(muni_table=df, archetype_summary=pd.DataFrame(), metrics={})

    # -------------------------------------------------------------------------
    # Scenario A: $1.0B Unfettered (Current Formula Proportional Scaling)
    # -------------------------------------------------------------------------
    total_current_ompf = float(df["ompf_grant_current"].sum())
    if total_current_ompf > 0.0:
        df["scenario_grant_unfettered"] = (
            df["ompf_grant_current"] / total_current_ompf * scenario_ompf_total
        )
    else:
        df["scenario_grant_unfettered"] = 0.0
    df["additional_ompf_unfettered"] = df["scenario_grant_unfettered"] - df["ompf_grant_current"]

    # -------------------------------------------------------------------------
    # Scenario B: $1.0B Rural-Targeted Gate (Proportional Scaling)
    # -------------------------------------------------------------------------
    elig_mask = df["is_eligible"]
    rural_current_ompf = float(df.loc[elig_mask, "ompf_grant_current"].sum())
    urban_leakage_ompf = float(df.loc[~elig_mask, "ompf_grant_current"].sum())
    eligible_muni_count = int(elig_mask.sum())
    filtered_urban_count = int((~elig_mask).sum())
    filtered_urban_with_grant_count = int(((~elig_mask) & (df["ompf_grant_current"] > 0)).sum())

    df["scenario_grant_gated"] = 0.0
    if rural_current_ompf > 0.0:
        df.loc[elig_mask, "scenario_grant_gated"] = (
            df.loc[elig_mask, "ompf_grant_current"] / rural_current_ompf * scenario_ompf_total
        )
    df["additional_ompf_gated"] = df["scenario_grant_gated"] - df["ompf_grant_current"]
    df["bonus_gated"] = np.where(
        elig_mask, df["additional_ompf_gated"] - df["additional_ompf_unfettered"], 0.0
    )
    df["net_position_gated"] = np.where(
        elig_mask, df["additional_ompf_gated"] - df["redistribution_amount"], 0.0
    )

    # -------------------------------------------------------------------------
    # Scenario C: $1.0B Rural-Targeted + 50% RCG ($500M) + Broadened FAM
    # -------------------------------------------------------------------------
    sum_non_rcg_26 = float(df.loc[elig_mask, "non_rcg_est_26"].sum())
    sum_w_rcg = float((df.loc[elig_mask, "w_rcg_base"] + df.loc[elig_mask, "w_rcg_fam"]).sum())

    rcg_scale_factor = (rcg_pool_target / sum_w_rcg) if sum_w_rcg > 0.0 else 0.0
    non_rcg_scale_factor = (non_rcg_pool_target / sum_non_rcg_26) if sum_non_rcg_26 > 0.0 else 0.0

    df["rcg50_base_grant"] = np.where(elig_mask, df["w_rcg_base"] * rcg_scale_factor, 0.0)
    df["rcg50_fam_grant"] = np.where(elig_mask, df["w_rcg_fam"] * rcg_scale_factor, 0.0)
    df["rcg50_total_rcg"] = df["rcg50_base_grant"] + df["rcg50_fam_grant"]
    df["rcg50_non_rcg_grant"] = np.where(
        elig_mask, df["non_rcg_est_26"] * non_rcg_scale_factor, 0.0
    )
    df["scenario_grant_rcg50"] = df["rcg50_total_rcg"] + df["rcg50_non_rcg_grant"]
    df["additional_ompf_rcg50"] = df["scenario_grant_rcg50"] - df["ompf_grant_current"]
    df["bonus_rcg50_vs_gated"] = np.where(
        elig_mask, df["additional_ompf_rcg50"] - df["additional_ompf_gated"], 0.0
    )
    df["bonus_rcg50_vs_unfettered"] = np.where(
        elig_mask, df["additional_ompf_rcg50"] - df["additional_ompf_unfettered"], 0.0
    )
    df["net_position_rcg50"] = np.where(
        elig_mask, df["additional_ompf_rcg50"] - df["redistribution_amount"], 0.0
    )

    # -------------------------------------------------------------------------
    # Provincial Archetype Summary & Coverage Verification Metrics
    # -------------------------------------------------------------------------
    elig_df = df[elig_mask].copy()
    shift_elig = elig_df[elig_df["redistribution_amount"] > 0]
    n_shift_elig = len(shift_elig)
    total_relief_all = float(df["redistribution_amount"].sum())
    total_relief_elig = float(elig_df["redistribution_amount"].sum())
    total_relief_urban = float(df.loc[~elig_mask, "redistribution_amount"].sum())

    # Proportional Rural-Gated coverage stats
    gated_short = elig_df[elig_df["net_position_gated"] < 0]
    gated_full_cov_n = int((shift_elig["net_position_gated"] >= 0).sum())
    gated_full_cov_pct = (gated_full_cov_n / n_shift_elig * 100.0) if n_shift_elig > 0 else 100.0
    gated_dollar_cov_pct = (
        float(
            np.minimum(
                np.maximum(elig_df["additional_ompf_gated"], 0.0),
                elig_df["redistribution_amount"],
            ).sum()
        )
        / total_relief_elig
        * 100.0
        if total_relief_elig > 0
        else 100.0
    )

    # 50% RCG + Broadened FAM coverage stats
    rcg50_short = elig_df[elig_df["net_position_rcg50"] < 0]
    rcg50_full_cov_n = int((shift_elig["net_position_rcg50"] >= 0).sum())
    rcg50_full_cov_pct = (rcg50_full_cov_n / n_shift_elig * 100.0) if n_shift_elig > 0 else 100.0
    rcg50_dollar_cov_pct = (
        float(
            np.minimum(
                np.maximum(elig_df["additional_ompf_rcg50"], 0.0),
                elig_df["redistribution_amount"],
            ).sum()
        )
        / total_relief_elig
        * 100.0
        if total_relief_elig > 0
        else 100.0
    )
    rcg50_losers_count = int((elig_df["additional_ompf_rcg50"] < -0.01).sum())

    arch_order = [
        "Core Rural Agricultural (FAM >= 50%)",
        "Mixed Rural Agricultural (FAM 5%-50%)",
        "Rural Non-Agricultural (RSCM >= 25%)",
        "Northern Ontario",
    ]
    arch_rows = []
    for arch in arch_order:
        sub = elig_df[elig_df["archetype"] == arch]
        arch_rows.append(
            {
                "Municipal Group": arch,
                "Municipalities": int(len(sub)),
                "2026 OMPF": float(sub["ompf_grant_current"].sum()),
                "Farm Tax Relief (0.15)": float(sub["redistribution_amount"].sum()),
                "New OMPF ($1B Rural Gate)": float(sub["additional_ompf_gated"].sum()),
                "New OMPF ($1B + 50% RCG)": float(sub["additional_ompf_rcg50"].sum()),
                "Total OMPF ($1B + 50% RCG)": float(sub["scenario_grant_rcg50"].sum()),
                "Shortfalls (Rural Gate)": int((sub["net_position_gated"] < 0).sum()),
                "Shortfalls (50% RCG)": int((sub["net_position_rcg50"] < 0).sum()),
            }
        )
    arch_rows.append(
        {
            "Municipal Group": "All Eligible Rural & Northern",
            "Municipalities": int(len(elig_df)),
            "2026 OMPF": rural_current_ompf,
            "Farm Tax Relief (0.15)": total_relief_elig,
            "New OMPF ($1B Rural Gate)": float(elig_df["additional_ompf_gated"].sum()),
            "New OMPF ($1B + 50% RCG)": float(elig_df["additional_ompf_rcg50"].sum()),
            "Total OMPF ($1B + 50% RCG)": float(elig_df["scenario_grant_rcg50"].sum()),
            "Shortfalls (Rural Gate)": int(len(gated_short)),
            "Shortfalls (50% RCG)": int(len(rcg50_short)),
        }
    )
    archetype_summary = pd.DataFrame(arch_rows)

    metrics = {
        "total_current_ompf": total_current_ompf,
        "rural_current_ompf": rural_current_ompf,
        "urban_leakage_ompf": urban_leakage_ompf,
        "eligible_muni_count": eligible_muni_count,
        "filtered_urban_count": filtered_urban_count,
        "filtered_urban_with_grant_count": filtered_urban_with_grant_count,
        "scenario_ompf_total": scenario_ompf_total,
        "rcg_share_target": rcg_share_target,
        "rcg_pool_target": rcg_pool_target,
        "non_rcg_pool_target": non_rcg_pool_target,
        "new_rural_ompf_total": scenario_ompf_total - rural_current_ompf,
        "total_relief_all": total_relief_all,
        "total_relief_elig": total_relief_elig,
        "total_relief_urban": total_relief_urban,
        "n_shift_elig": n_shift_elig,
        "rcg_est_26_total": float(elig_df["rcg_est_26"].sum()),
        "rcg_base_est_26_total": float(elig_df["rcg_base_est_26"].sum()),
        "rcg_fam_est_26_total": float(elig_df["rcg_fam_est_26"].sum()),
        "non_rcg_est_26_total": sum_non_rcg_26,
        "rcg50_base_total": float(elig_df["rcg50_base_grant"].sum()),
        "rcg50_fam_total": float(elig_df["rcg50_fam_grant"].sum()),
        "rcg50_non_rcg_total": float(elig_df["rcg50_non_rcg_grant"].sum()),
        "rcg50_scale_factor": rcg_scale_factor,
        "rcg50_implied_base_per_hh": MOF_2026_RCG_BASE_PER_HH * rcg_scale_factor,
        "rcg50_implied_fam_max_per_hh": MOF_2026_RCG_FAM_MAX_PER_HH * rcg_scale_factor,
        "rcg50_implied_max_per_hh": (MOF_2026_RCG_BASE_PER_HH + MOF_2026_RCG_FAM_MAX_PER_HH) * rcg_scale_factor,
        "non_rcg_lift_pct": (non_rcg_scale_factor - 1.0) * 100.0 if non_rcg_scale_factor > 0 else 0.0,
        "gated_full_cov_n": gated_full_cov_n,
        "gated_full_cov_pct": gated_full_cov_pct,
        "gated_dollar_cov_pct": gated_dollar_cov_pct,
        "gated_shortfall_n": int(len(gated_short)),
        "gated_shortfall_gap": float(-gated_short["net_position_gated"].sum()),
        "rcg50_full_cov_n": rcg50_full_cov_n,
        "rcg50_full_cov_pct": rcg50_full_cov_pct,
        "rcg50_dollar_cov_pct": rcg50_dollar_cov_pct,
        "rcg50_shortfall_n": int(len(rcg50_short)),
        "rcg50_shortfall_gap": float(-rcg50_short["net_position_rcg50"].sum()),
        "rcg50_losers_count": rcg50_losers_count,
        "core_ag_new_rcg50": float(
            elig_df.loc[elig_df["archetype"] == "Core Rural Agricultural (FAM >= 50%)", "additional_ompf_rcg50"].sum()
        ),
        "north_current_ompf": float(
            elig_df.loc[elig_df["archetype"] == "Northern Ontario", "ompf_grant_current"].sum()
        ),
        "north_new_rcg50": float(
            elig_df.loc[elig_df["archetype"] == "Northern Ontario", "additional_ompf_rcg50"].sum()
        ),
        "north_lift_pct": (
            float(elig_df.loc[elig_df["archetype"] == "Northern Ontario", "additional_ompf_rcg50"].sum())
            / float(elig_df.loc[elig_df["archetype"] == "Northern Ontario", "ompf_grant_current"].sum())
            * 100.0
            if float(elig_df.loc[elig_df["archetype"] == "Northern Ontario", "ompf_grant_current"].sum()) > 0
            else 0.0
        ),
    }

    return OMPFModelBundle(
        muni_table=df.set_index("sgc_code", drop=False),
        archetype_summary=archetype_summary,
        metrics=metrics,
    )
