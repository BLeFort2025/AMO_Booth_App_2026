"""
Comprehensive verification suite for the ROMA 2027 OMPF + 50% RCG model and 2-page PDFs.

Covers:
  - All 414 single/lower-tier Ontario municipalities
  - Exact $1,000,000,000.00 pool conservation across Scenarios A, B, and C
  - Exact 50%/50% RCG ($500M) vs Non-RCG ($500M) split
  - Zero-loser guarantee across all 352 eligible rural & northern municipalities
  - Zero urban leakage across all 62 urban municipalities ($57.74M redirected)
  - Exact 80% Transitional-Assistance-Only detection (6 eligible + 12 urban = 18)
  - Explicit OFA FAM exceptions (Strathroy-Caradoc & Port Hope)
  - Alignment with OFA 2027 Pre-Budget Submission empirical targets
  - Edge cases (empty DF, FIR fallback, Moosonee $0, Cockburn Island 1 HH, legacy PDF payload)
  - Full 414-municipality 2-page PDF rendering, exact page count, and formatting audit
"""

from __future__ import annotations

import io
import re
import sys
from pathlib import Path

import numpy as np
import pandas as pd
import pypdf
import pytest

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
if str(PROJECT_ROOT / "app") not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT / "app"))

from app.farm_tax.farm_tax_report import calculate_ratio_direct
from app.roma_ompf_model import (
    SCENARIO_OMPF_TOTAL,
    TARGET_FARM_TAX_RATIO,
    build_ompf_scenario_model,
    safe_float,
)
from app.roma_report import generate_roma_pdf


@pytest.fixture(scope="module")
def loaded_datasets():
    fir = pd.read_csv(PROJECT_ROOT / "data/derived/fir_indicators.csv", low_memory=False)
    fir["sgc_code"] = fir["sgc_code"].astype(str).str.zfill(7)
    geo = pd.read_csv(PROJECT_ROOT / "data/latest/wellbeing/dim_geography.csv")
    geo["sgc_code"] = geo["sgc_code"].astype(str).str.zfill(7)

    fam_df = pd.read_excel(PROJECT_ROOT / "data/derived/ompf_fam_rscm_2016.xlsx", skiprows=5)
    fam_df = fam_df.rename(columns={
        "MunId": "fir_code",
        "Rural and Small Community Measure (RSCM)*": "RSCM",
        "Farm Area Measure (FAM)**": "FAM",
    })
    fam_df["fir_code"] = fam_df["fir_code"].replace({5124: 5125, 5446: 5447, 1950: 1999})
    fam_df["FAM_raw"] = pd.to_numeric(fam_df["FAM"], errors="coerce")
    fam_df["FAM_is_na"] = fam_df["FAM_raw"].isna()
    fam_df["FAM"] = fam_df["FAM_raw"].fillna(0.0)
    fam_df["RSCM"] = pd.to_numeric(fam_df["RSCM"], errors="coerce").fillna(0.0)
    if 5665 not in set(fam_df["fir_code"]):
        fam_df = pd.concat([fam_df, pd.DataFrame([{
            "fir_code": 5665, "Municipality": "Moosonee T", "Tier": "ST",
            "Region": "Northeast", "RSCM": 1.0, "FAM_raw": 0.0, "FAM_is_na": False, "FAM": 0.0,
        }])], ignore_index=True)

    o25 = pd.read_csv(PROJECT_ROOT / "data/derived/ompf_2025_allocations.csv")
    o25["sgc_code"] = o25["sgc_code"].astype(str).str.zfill(7)
    o26 = pd.read_csv(PROJECT_ROOT / "data/derived/ompf_2026_allocations.csv")
    o26["sgc_code"] = o26["sgc_code"].astype(str).str.zfill(7)

    rscm_lkp = dict(zip(fam_df["fir_code"], fam_df["RSCM"]))
    fam_lkp = dict(zip(fam_df["fir_code"], fam_df["FAM"]))
    fam_na_lkp = dict(zip(fam_df["fir_code"], fam_df["FAM_is_na"]))
    reg_lkp = dict(zip(fam_df["fir_code"], fam_df["Region"]))
    o25_lkp = dict(zip(o25["sgc_code"], o25["ompf_2025"]))
    o26_lkp = dict(zip(o26["sgc_code"], o26["ompf_2026"]))

    bundle = build_ompf_scenario_model(
        fir_df=fir,
        rscm_lookup=rscm_lkp,
        fam_lookup=fam_lkp,
        fam_na_lookup=fam_na_lkp,
        region_lookup=reg_lkp,
        ompf_2026_lookup=o26_lkp,
        ompf_2025_lookup=o25_lkp,
    )
    return {
        "fir": fir,
        "geo": geo,
        "rscm_lkp": rscm_lkp,
        "fam_lkp": fam_lkp,
        "fam_na_lkp": fam_na_lkp,
        "reg_lkp": reg_lkp,
        "o25_lkp": o25_lkp,
        "o26_lkp": o26_lkp,
        "bundle": bundle,
    }


def test_universe_counts_and_baseline_reconciliation(loaded_datasets):
    b = loaded_datasets["bundle"]
    df = b.muni_table
    m = b.metrics

    assert len(df) == 414
    assert m["eligible_muni_count"] == 352
    assert m["filtered_urban_count"] == 62
    assert m["filtered_urban_with_grant_count"] == 28
    assert abs(m["total_current_ompf"] - 597_551_660.0) < 0.01
    assert abs(m["rural_current_ompf"] - 539_807_040.0) < 0.01
    assert abs(m["urban_leakage_ompf"] - 57_744_620.0) < 0.01
    assert abs(m["rural_current_ompf"] + m["urban_leakage_ompf"] - m["total_current_ompf"]) < 0.01


def test_exact_pool_conservation_all_scenarios(loaded_datasets):
    df = loaded_datasets["bundle"].muni_table
    elig = df[df["is_eligible"]]
    urb = df[~df["is_eligible"]]

    # Scenario A: $1.0B Unfettered across all 414
    assert abs(df["scenario_grant_unfettered"].sum() - SCENARIO_OMPF_TOTAL) < 0.01

    # Scenario B: $1.0B Rural-Targeted Gate across 352 eligible; $0 urban
    assert abs(elig["scenario_grant_gated"].sum() - SCENARIO_OMPF_TOTAL) < 0.01
    assert abs(urb["scenario_grant_gated"].sum()) < 1e-6

    # Scenario C: $1.0B + 50% RCG ($500M RCG + $500M Non-RCG) across 352 eligible; $0 urban
    assert abs(elig["scenario_grant_rcg50"].sum() - SCENARIO_OMPF_TOTAL) < 0.01
    assert abs(elig["rcg50_total_rcg"].sum() - 500_000_000.0) < 0.01
    assert abs(elig["rcg50_non_rcg_grant"].sum() - 500_000_000.0) < 0.01
    assert abs(urb["scenario_grant_rcg50"].sum()) < 1e-6


def test_per_municipality_component_identity_and_zero_losers(loaded_datasets):
    df = loaded_datasets["bundle"].muni_table
    elig = df[df["is_eligible"]]

    # Every eligible municipality's 2026 components sum exactly to ompf_grant_current
    diff_26 = (
        elig["rcg_base_est_26"] + elig["rcg_fam_est_26"] + elig["non_rcg_est_26"] - elig["ompf_grant_current"]
    ).abs().max()
    assert diff_26 < 0.01

    # Every eligible municipality's 50% RCG components sum exactly to scenario_grant_rcg50
    diff_50 = (
        elig["rcg50_base_grant"] + elig["rcg50_fam_grant"] + elig["rcg50_non_rcg_grant"] - elig["scenario_grant_rcg50"]
    ).abs().max()
    assert diff_50 < 0.01

    # Zero losers among all 352 eligible rural & northern municipalities
    assert (elig["additional_ompf_rcg50"] >= -0.01).all()
    funded_elig = elig[elig["ompf_grant_current"] > 0]
    assert len(funded_elig) == 351
    assert (funded_elig["additional_ompf_rcg50"] > 0).all()

    # Minimum % gain across all 351 funded eligible communities >= 38%
    min_pct_gain = (funded_elig["additional_ompf_rcg50"] / funded_elig["ompf_grant_current"]).min()
    assert min_pct_gain >= 0.38


def test_ofa_2027_submission_benchmarks_and_key_municipalities(loaded_datasets):
    b = loaded_datasets["bundle"]
    df = b.muni_table
    m = b.metrics

    # Farm tax relief reconciliation
    assert 96.0e6 <= m["total_relief_all"] <= 97.0e6
    assert 90.0e6 <= m["total_relief_elig"] <= 91.0e6
    assert 5.5e6 <= m["total_relief_urban"] <= 6.5e6

    # 50% RCG targets from OFA 2027 Ontario Pre-Budget Submission
    assert m["rcg50_full_cov_pct"] > 94.0
    assert m["rcg50_dollar_cov_pct"] > 96.5
    assert 181.0e6 <= m["core_ag_new_rcg50"] <= 276.0e6
    assert 64.0e6 <= m["north_new_rcg50"] <= 138.0e6
    assert m["rcg50_losers_count"] == 0
    assert m["rcg50_shortfall_n"] < m["gated_shortfall_n"]
    assert m["rcg50_shortfall_gap"] < m["gated_shortfall_gap"]

    # Zorra Tp (3532027) flips from proportional shortfall to net surplus under 50% RCG
    zorra = df.loc["3532027"]
    assert zorra["is_eligible"]
    assert zorra["net_position_gated"] < 0
    assert zorra["net_position_rcg50"] > 400_000.0

    # Strathroy-Caradoc (3539015) & Port Hope (3514020) OFA FAM exceptions
    strathroy = df.loc["3539015"]
    assert strathroy["is_eligible"] and strathroy["fam_is_exception"]
    assert strathroy["net_position_gated"] < 0
    assert strathroy["net_position_rcg50"] > 1_000_000.0

    port_hope = df.loc["3514020"]
    assert port_hope["is_eligible"] and port_hope["fam_is_exception"] and port_hope["is_ta_only"]
    assert port_hope["rcg50_fam_grant"] > 100_000.0

    # Exact TA-Only detection: Wasaga Beach & Carleton Place flagged, Centre Wellington (85%) NOT flagged
    assert bool(df.loc["3543064", "is_ta_only"]) is True   # Wasaga Beach
    assert bool(df.loc["3509028", "is_ta_only"]) is True   # Carleton Place
    assert bool(df.loc["3523025", "is_ta_only"]) is False  # Centre Wellington (85% floor)
    assert df.loc["3543064", "rcg_est_26"] == 0.0

    # Urban leakage centers strictly filtered to $0
    for urban_sgc in ["3520005", "3537039", "3506008"]:  # Toronto, Windsor, Ottawa
        assert bool(df.loc[urban_sgc, "is_eligible"]) is False
        assert df.loc[urban_sgc, "scenario_grant_rcg50"] == 0.0

    # Moosonee ($0 2026 OMPF) & Cockburn Island (1 HH) clean edge cases
    moosonee = df.loc["3556106"]
    assert moosonee["is_eligible"]
    assert moosonee["scenario_grant_rcg50"] == 0.0
    assert not np.isnan(moosonee["scenario_grant_rcg50"])

    cockburn = df.loc["3551034"]
    assert cockburn["is_eligible"]
    assert np.isfinite(cockburn["scenario_grant_rcg50"]) and cockburn["scenario_grant_rcg50"] > cockburn["ompf_grant_current"]


def test_fallback_without_mof_csv_and_empty_input(loaded_datasets):
    # Empty FIR DF handled cleanly
    empty_fir = loaded_datasets["fir"].iloc[0:0].copy()
    empty_bundle = build_ompf_scenario_model(
        fir_df=empty_fir,
        rscm_lookup={}, fam_lookup={}, fam_na_lookup={}, region_lookup={},
    )
    assert empty_bundle.muni_table.empty

    # Invalid policy parameter guards
    with pytest.raises(ValueError):
        build_ompf_scenario_model(
            fir_df=empty_fir, rscm_lookup={}, fam_lookup={}, fam_na_lookup={}, region_lookup={},
            rcg_share_target=1.25,
        )
    with pytest.raises(ValueError):
        build_ompf_scenario_model(
            fir_df=empty_fir, rscm_lookup={}, fam_lookup={}, fam_na_lookup={}, region_lookup={},
            scenario_ompf_total=-1.0,
        )

    # 60% RCG upper-end sensitivity check also satisfies OFA 2027 Pre-Budget bounds & zero losers
    b60 = build_ompf_scenario_model(
        fir_df=loaded_datasets["fir"],
        rscm_lookup=loaded_datasets["rscm_lkp"],
        fam_lookup=loaded_datasets["fam_lkp"],
        fam_na_lookup=loaded_datasets["fam_na_lkp"],
        region_lookup=loaded_datasets["reg_lkp"],
        ompf_2026_lookup=loaded_datasets["o26_lkp"],
        ompf_2025_lookup=loaded_datasets["o25_lkp"],
        rcg_share_target=0.60,
    )
    assert abs(b60.muni_table.loc[b60.muni_table["is_eligible"], "scenario_grant_rcg50"].sum() - SCENARIO_OMPF_TOTAL) < 0.01
    assert b60.metrics["rcg50_losers_count"] == 0
    assert 181.0e6 <= b60.metrics["core_ag_new_rcg50"] <= 276.0e6
    assert 64.0e6 <= b60.metrics["north_new_rcg50"] <= 138.0e6

    # FIR fallback (no 2026/2025 MoF lookups) still conserves $1.0B across eligible munis
    fb_bundle = build_ompf_scenario_model(
        fir_df=loaded_datasets["fir"],
        rscm_lookup=loaded_datasets["rscm_lkp"],
        fam_lookup=loaded_datasets["fam_lkp"],
        fam_na_lookup=loaded_datasets["fam_na_lkp"],
        region_lookup=loaded_datasets["reg_lkp"],
        ompf_2026_lookup={},
        ompf_2025_lookup={},
    )
    fb_elig = fb_bundle.muni_table[fb_bundle.muni_table["is_eligible"]]
    assert abs(fb_elig["scenario_grant_rcg50"].sum() - SCENARIO_OMPF_TOTAL) < 0.01
    assert abs(fb_elig["rcg50_total_rcg"].sum() - 500_000_000.0) < 0.01


def test_standalone_import_and_currency_formatters():
    """Verify app.roma_ompf_model imports cleanly from project root alone and currency formatters never emit $+ or $-0."""
    import subprocess
    proc = subprocess.run(
        [sys.executable, "-c", "from app.roma_ompf_model import build_ompf_scenario_model; print('OK')"],
        cwd=str(PROJECT_ROOT),
        capture_output=True,
        text=True,
        check=False,
    )
    assert proc.returncode == 0, f"Standalone import failed: {proc.stderr}"

    from app.roma_report import _fmt_hh_month, _fmt_signed
    assert _fmt_signed(0.0) == "$0"
    assert _fmt_signed(-0.0) == "$0"
    assert _fmt_signed(880095.0) == "+$880,095"
    assert _fmt_signed(-25333700.0) == "-$25,333,700"
    assert _fmt_hh_month(0.0001) == "<$0.01/mo"
    assert _fmt_hh_month(20.23) == "$20.23/mo"


def test_all_414_two_page_pdfs_and_formatting_compliance(loaded_datasets):
    """Render all 414 municipal PDFs and verify exact 2-page length and zero formatting bugs."""
    fir = loaded_datasets["fir"]
    geo = loaded_datasets["geo"]
    b = loaded_datasets["bundle"]
    df = b.muni_table
    pm = b.metrics

    geo_by_sgc = geo.set_index("sgc_code")
    fir_groups = {sgc: grp.sort_values("year") for sgc, grp in fir[fir["tier"] != "upper"].groupby("sgc_code")}
    fir_max_year = int(fir["year"].max())

    # Forbidden patterns: "$1,000 million" / "1,000 million", raw NaN/None leaks
    forbidden_billion_re = re.compile(r"\$?1,000\s*million", re.IGNORECASE)

    for sgc, row in df.iterrows():
        muni_grp = fir_groups[sgc]
        tax_yr = int(row["tax_data_year"])
        tax_row = muni_grp[muni_grp["year"] == tax_yr].iloc[0]

        if sgc in geo_by_sgc.index:
            grow = geo_by_sgc.loc[sgc]
            name = str(grow.get("geo_name", row["municipality_name"]))
            county = str(grow.get("county", "")) if pd.notna(grow.get("county")) else ""
            csd_type = str(grow.get("csd_type", "")) if pd.notna(grow.get("csd_type")) else ""
        else:
            name, county, csd_type = str(row["municipality_name"]), "", ""
        if sgc == "3560100":
            name, county, csd_type = "Wawa", "Algoma", "Municipality"

        label = f"{name} ({csd_type}, {county})" if (county and csd_type) else name

        res = None
        if not bool(row["is_below_or_equal"]) and float(row["farmland_tax_ratio"]) > 0:
            res = calculate_ratio_direct(
                chosen_ratio=TARGET_FARM_TAX_RATIO,
                farm_cva=safe_float(tax_row.get("farmland_cva")),
                res_cva=safe_float(tax_row.get("residential_cva")),
                com_cva=safe_float(tax_row.get("commercial_cva")),
                ind_cva=safe_float(tax_row.get("industrial_cva")),
                ft_ratio=float(row["farmland_tax_ratio"]),
                ct_ratio=safe_float(tax_row.get("commercial_tax_ratio")),
                it_ratio=safe_float(tax_row.get("industrial_tax_ratio")),
                total_muni_taxes=safe_float(tax_row.get("total_muni_taxes")),
                current_res_taxes=safe_float(tax_row.get("residential_muni_taxes")),
                current_burden=safe_float(tax_row.get("farmland_share_of_taxes")),
                total_households=float(row["total_households"]),
            )

        hist = []
        for _, h_row in muni_grp.iterrows():
            if safe_float(h_row.get("farmland_cva")) == 0 and safe_float(h_row.get("residential_cva")) == 0:
                continue
            hist.append({
                "year": int(h_row["year"]),
                "farmland_cva": safe_float(h_row.get("farmland_cva")),
                "residential_cva": safe_float(h_row.get("residential_cva")),
                "farmland_tax_ratio": safe_float(h_row.get("farmland_tax_ratio")),
                "farmland_share_of_taxes": safe_float(h_row.get("farmland_share_of_taxes")),
                "ompf_grant": safe_float(h_row.get("ompf_grant")),
                "ompf_dependency": safe_float(h_row.get("ompf_dependency")),
            })

        payload = {
            "municipality_name": label,
            "county": county,
            "type_desc": csd_type or "Municipality",
            "sgc_code": sgc,
            "fir_code": int(row["fir_code"]),
            "latest_year": int(row["latest_year"]),
            "fir_max_year": fir_max_year,
            "ompf_data_year": int(row["ompf_data_year"]),
            "ompf_source_tag": str(row["ompf_source_tag"]),
            "total_current_ompf": pm["total_current_ompf"],
            "filtered_urban_with_grant_count": pm["filtered_urban_with_grant_count"],
            "muni_rscm": float(row["rscm"]),
            "muni_fam": float(row["fam"]),
            "muni_fam_is_na": bool(row["fam_is_na"]),
            "muni_fam_is_exception": bool(row["fam_is_exception"]),
            "muni_region": str(row["region"]),
            "muni_eligible": bool(row["is_eligible"]),
            "current_ratio": float(row["farmland_tax_ratio"]),
            "target_ratio": TARGET_FARM_TAX_RATIO,
            "is_below_or_equal": bool(row["is_below_or_equal"]),
            "redistribution_amount": float(row["redistribution_amount"]),
            "res_increase_month": res.res_increase_per_household_month if res else 0.0,
            "res_increase_year": res.res_increase_per_household if res else 0.0,
            "ompf_grant": float(row["ompf_grant_current"]),
            "ompf_2025": float(row["ompf_2025"]),
            "scenario_grant_unfettered": float(row["scenario_grant_unfettered"]),
            "additional_ompf_unfettered": float(row["additional_ompf_unfettered"]),
            "scenario_grant_gated": float(row["scenario_grant_gated"]),
            "additional_ompf_gated": float(row["additional_ompf_gated"]),
            "bonus_gated": float(row["bonus_gated"]),
            "scenario_grant_rcg50": float(row["scenario_grant_rcg50"]),
            "additional_ompf_rcg50": float(row["additional_ompf_rcg50"]),
            "bonus_rcg50_vs_gated": float(row["bonus_rcg50_vs_gated"]),
            "net_position_gated": float(row["net_position_gated"]),
            "net_position_rcg50": float(row["net_position_rcg50"]),
            "net_position": float(row["net_position_rcg50"]),
            "rcg_base_est_26": float(row["rcg_base_est_26"]),
            "rcg_fam_est_26": float(row["rcg_fam_est_26"]),
            "non_rcg_est_26": float(row["non_rcg_est_26"]),
            "rcg50_base_grant": float(row["rcg50_base_grant"]),
            "rcg50_fam_grant": float(row["rcg50_fam_grant"]),
            "rcg50_non_rcg_grant": float(row["rcg50_non_rcg_grant"]),
            "rcg50_full_cov_pct": pm["rcg50_full_cov_pct"],
            "north_new_rcg50": pm["north_new_rcg50"],
            "north_lift_pct": pm["north_lift_pct"],
            "non_rcg_lift_pct": pm["non_rcg_lift_pct"],
            "total_relief_all": pm["total_relief_all"],
            "total_relief_elig": pm["total_relief_elig"],
            "new_rural_ompf_total": pm["new_rural_ompf_total"],
            "urban_leakage": pm["urban_leakage_ompf"],
            "class_breakdown": {
                "Residential": res.res_increase_total if res else 0.0,
                "Commercial": res.com_increase_total if res else 0.0,
                "Industrial": res.ind_increase_total if res else 0.0,
                "Other": res.other_increase_total if res else 0.0,
            },
            "historical_trends": hist,
        }

        pdf_bytes = generate_roma_pdf(payload)
        assert len(pdf_bytes) > 2000, f"PDF too small for {label}"
        reader = pypdf.PdfReader(io.BytesIO(pdf_bytes))
        assert len(reader.pages) == 2, f"Expected exact 2-page PDF for {label}, got {len(reader.pages)}"

        full_text = (reader.pages[0].extract_text() or "") + "\n" + (reader.pages[1].extract_text() or "")
        assert not forbidden_billion_re.search(full_text), f"Forbidden '$1,000 million' found in PDF for {label}"
        assert "50% RCG" in full_text, f"Missing 50% RCG scenario in PDF for {label}"
        assert "nan" not in full_text.lower().split(), f"NaN token leaked into PDF for {label}"
        assert "+$0/year" not in full_text, f"Nonsensical '+$0/year' found in PDF for {label}"
        assert "from $0 to $0" not in full_text, f"Nonsensical 'from $0 to $0' found in PDF for {label}"
        assert "+$0.00/mo" not in full_text, f"Sub-cent '+$0.00/mo' formatting bug in PDF for {label}"
        assert "+<$" not in full_text, f"Awkward '+<$' formatting bug in PDF for {label}"
        assert "pre-OMPF shift is $0.00/month" not in full_text, f"No-farmland '$0.00/month' copy bug in PDF for {label}"


def test_legacy_pdf_payload_backward_compatibility():
    """Calling generate_roma_pdf with an older payload lacking new rcg50 keys still yields a valid 2-page PDF."""
    legacy_payload = {
        "municipality_name": "Sample Township",
        "county": "Sample County",
        "muni_eligible": True,
        "redistribution_amount": 250_000.0,
        "ompf_grant": 500_000.0,
        "scenario_grant_unfettered": 836_000.0,
        "additional_ompf_unfettered": 336_000.0,
        "scenario_grant_gated": 926_000.0,
        "additional_ompf_gated": 426_000.0,
        "net_position": 176_000.0,
    }
    pdf_bytes = generate_roma_pdf(legacy_payload)
    reader = pypdf.PdfReader(io.BytesIO(pdf_bytes))
    assert len(reader.pages) == 2


def test_source_files_dollar_billion_formatting_and_no_syntax_errors():
    """Verify no touched source file prints '$1,000 million' and all compile cleanly."""
    import py_compile

    forbidden = re.compile(r"\$?1,000\s*million", re.IGNORECASE)
    for rel in ["amo_booth_tool.py", "app/roma_ompf_model.py", "app/roma_report.py"]:
        fp = PROJECT_ROOT / rel
        py_compile.compile(str(fp), doraise=True)
        txt = fp.read_text(encoding="utf-8")
        assert not forbidden.search(txt), f"Forbidden '$1,000 million' string found in {rel}"


def test_streamlit_app_renders_diverse_municipalities():
    """Headless Streamlit AppTest across default, FAM exception, Northern, urban, and edge municipalities."""
    import os
    from streamlit.testing.v1 import AppTest

    orig_cwd = os.getcwd()
    try:
        os.chdir(str(PROJECT_ROOT))
        at = AppTest.from_file("amo_booth_tool.py", default_timeout=30)
        at.run()
        assert not at.exception, f"Default load exception: {at.exception}"
        assert not at.error, f"Unexpected default load error: {[e.value for e in at.error]}"

        avail = list(at.sidebar.selectbox[0].options)
        for prefix, expect_urban_err in [
            ("Strathroy-Caradoc", False),
            ("Port Hope", False),
            ("Greater Sudbury", False),
            ("North Bay", False),
            ("Cockburn Island", False),
            ("Windsor", True),
            ("Toronto", True),
            ("Huron East", False),
            ("Moosonee", False),
        ]:
            match = next((x for x in avail if x.startswith(prefix + " (") or x.startswith(prefix + " /")), None)
            assert match is not None, f"Municipality {prefix} not found in selectbox"
            at.sidebar.selectbox[0].select(match).run()
            assert not at.exception, f"Streamlit exception on {match}: {at.exception}"
            if expect_urban_err:
                assert len(at.error) >= 1
            else:
                assert len(at.error) == 0, f"Unexpected error on eligible {match}: {[e.value for e in at.error]}"
    finally:
        os.chdir(orig_cwd)

