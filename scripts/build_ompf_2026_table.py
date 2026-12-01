"""
Build Verified 2026 OMPF ($600M) Municipal Allocations Dataset
==============================================================
Parses the official Ontario Ministry of Finance 2026 OMPF publication
(388 recipient municipalities totaling $599,821,020) and maps all 379
single- and lower-tier recipients to the 414 tracked municipalities in
data/derived/fir_indicators.csv (with $0 for the 35 non-recipient
municipalities), while verifying exact pool conservation ($0.00 diff).

Outputs:
  - data/derived/ompf_2026_allocations.csv  (414 tracked single/lower-tier munis)
  - data/derived/ompf_2026_upper_tier.csv   (9 upper-tier transitional recipients)
"""

from __future__ import annotations

import re
from pathlib import Path
import pandas as pd
import pypdf

PROJECT_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_PDF = Path(
    r"C:\Users\ben.lefort\OneDrive - Ontario Federation of Agriculture\Desktop\Ben Desktop Files\Tax\Property Tax\2026\ompf\2026 Ontario Municipal Partnership Fund _ ontario.ca.pdf"
)
FIR_CSV = PROJECT_ROOT / "data" / "derived" / "fir_indicators.csv"
GEO_CSV = PROJECT_ROOT / "data" / "latest" / "wellbeing" / "dim_geography.csv"
OUT_CSV = PROJECT_ROOT / "data" / "derived" / "ompf_2026_allocations.csv"
OUT_UPPER_CSV = PROJECT_ROOT / "data" / "derived" / "ompf_2026_upper_tier.csv"

SINGLE_TIER_COUNTIES = {"Brant", "Haldimand", "Norfolk", "Prince Edward"}

# Explicit name mappings where the 2026 MoF PDF uses an updated/shortened municipal
# name compared to the StatCan/FIR dim_geography name.
EXPLICIT_PDF_TO_SGC = {
    ("Cavan Monaghan", "Township"): "3515013",           # Cavan-Millbrook-North Monaghan (FIR 1509)
    ("Dysart et al", "Municipality"): "3546024",         # Dysart and Others (FIR 4624)
    ("French River", "Municipality"): "3552001",         # French River / Rivière des Français (FIR 5201)
    ("Gordon-Barrie Island", "Municipality"): "3551024", # Gordon / Gordon-Barrie Island (FIR 5125)
    ("Grand Valley", "Town"): "3522010",                 # East Luther Grand Valley (FIR 2204)
    ("Greater Sudbury", "City"): "3553005",              # Greater Sudbury / Grand Sudbury (FIR 5307)
    ("Selwyn", "Township"): "3515015",                   # Smith-Ennismore-Lakefield (FIR 1516)
    ("Tarbutt", "Township"): "3557014",                  # Tarbutt and Tarbutt Additional (FIR 5714)
    ("The Nation", "Municipality"): "3502025",           # The Nation / La Nation (FIR 212)
    ("Trent Lakes", "Municipality"): "3515044",          # Galway-Cavendish and Harvey (FIR 1542)
    ("Wawa", "Municipality"): "3560100",                 # Wawa M (FIR 5776, Algoma)
    ("West Nipissing", "Municipality"): "3548055",       # West Nipissing / Nipissing Ouest (FIR 4852)
    ("Brant", "County"): "3529005",                      # Brant County single-tier (FIR 2920)
    ("Haldimand", "County"): "3528018",                  # Haldimand County single-tier (FIR 2810)
    ("Norfolk", "County"): "3528052",                    # Norfolk County single-tier (FIR 3310)
    ("Prince Edward", "County"): "3513020",              # Prince Edward County single-tier (FIR 1350)
    ("Hamilton", "Township"): "3514019",                 # Hamilton Tp, Northumberland (FIR 1419), NOT Hamilton City
    ("The Blue Mountains", "Town"): "3542045",           # Blue Mountains (FIR 4242, Grey)
    ("The North Shore", "Township"): "3557040",          # North Shore (FIR 5740, Algoma)
}


def norm(s: str) -> str:
    s = str(s).lower().strip()
    for a, b in [("é", "e"), ("ô", "o"), ("è", "e"), ("à", "a"), ("î", "i"), ("ç", "c")]:
        s = s.replace(a, b)
    s = re.sub(r"[^a-z0-9 ]", " ", s)
    return re.sub(r"\s+", " ", s).strip()


def parse_2026_ompf_pdf(pdf_path: Path) -> pd.DataFrame:
    reader = pypdf.PdfReader(str(pdf_path))
    rows = []
    # Municipal allocations table spans pages 3..32 (0-indexed 2..31)
    for page_idx in range(2, 32):
        txt = reader.pages[page_idx].extract_text() or ""
        for line in txt.splitlines():
            line = line.strip()
            m = re.match(
                r"^(.+?)\s+\((Township|Town|Municipality|City|Village|County|District|United Counties)\)\s+([\d ,]+)$",
                line,
            )
            if m:
                amt = int(re.sub(r"[^\d]", "", m.group(3)))
                rows.append(
                    {
                        "mof_name": m.group(1).strip(),
                        "mof_type": m.group(2).strip(),
                        "ompf_2026": amt,
                    }
                )
    df = pd.DataFrame(rows)
    if len(df) != 388:
        raise RuntimeError(f"Expected 388 recipient rows from 2026 OMPF PDF, parsed {len(df)}")
    return df


def build_tables(pdf_path: Path = DEFAULT_PDF) -> None:
    df26 = parse_2026_ompf_pdf(pdf_path)
    total_pdf = int(df26["ompf_2026"].sum())

    is_upper = df26["mof_type"].isin(["County", "District", "United Counties"]) & (
        ~df26["mof_name"].isin(SINGLE_TIER_COUNTIES)
    )
    upper_df = df26[is_upper].copy().reset_index(drop=True)
    non_upper_df = df26[~is_upper].copy().reset_index(drop=True)

    # Load 414 tracked single/lower-tier municipalities from FIR + dim_geography
    fir = pd.read_csv(FIR_CSV, low_memory=False)
    geo = pd.read_csv(GEO_CSV)
    fir["sgc_code"] = fir["sgc_code"].astype(str).str.zfill(7)
    geo["sgc_code"] = geo["sgc_code"].astype(str).str.zfill(7)

    non_up_fir = (
        fir[fir["tier"] != "upper"]
        .sort_values("year")
        .drop_duplicates("sgc_code", keep="last")[["sgc_code", "fir_code", "municipality_name", "tier"]]
        .copy()
    )
    base = non_up_fir.merge(
        geo[["sgc_code", "geo_name", "county", "csd_type"]],
        on="sgc_code",
        how="left",
    )
    if len(base) != 414:
        raise RuntimeError(f"Expected 414 non-upper-tier municipalities in FIR, found {len(base)}")

    # Build lookup index for base 414
    by_sgc = {r["sgc_code"]: r for _, r in base.iterrows()}
    by_name_type = {}
    by_name_all = {}
    for _, r in base.iterrows():
        nm = norm(r["geo_name"])
        tp = norm(r["csd_type"])
        by_name_type.setdefault((nm, tp), []).append(r["sgc_code"])
        by_name_all.setdefault(nm, []).append(r["sgc_code"])

    # Match every single one of the 379 non-upper-tier recipients
    sgc_to_2026 = {}
    sgc_to_mof_label = {}
    unmatched = []
    for _, r in non_upper_df.iterrows():
        key_exact = (r["mof_name"], r["mof_type"])
        sgc = None
        if key_exact in EXPLICIT_PDF_TO_SGC:
            sgc = EXPLICIT_PDF_TO_SGC[key_exact]
            if sgc not in by_sgc:
                raise RuntimeError(f"Explicit SGC {sgc} for {key_exact} not found in 414 base!")
        else:
            nm = norm(r["mof_name"])
            tp = norm(r["mof_type"])
            cand = by_name_type.get((nm, tp), [])
            if len(cand) == 1:
                sgc = cand[0]
            elif len(cand) == 0:
                cand2 = by_name_all.get(nm, [])
                if len(cand2) == 1:
                    sgc = cand2[0]
                else:
                    # Try matching ignoring hyphens/spaces
                    nm_compact = nm.replace(" ", "")
                    cand3 = [
                        code
                        for _, br in base.iterrows()
                        if norm(br["geo_name"]).replace(" ", "") == nm_compact
                    ]
                    if len(cand3) == 1:
                        sgc = cand3[0]
        if sgc is None:
            unmatched.append((r["mof_name"], r["mof_type"], r["ompf_2026"]))
        else:
            if sgc in sgc_to_2026:
                raise RuntimeError(f"Duplicate match onto SGC {sgc}: {sgc_to_mof_label[sgc]} vs {key_exact}")
            sgc_to_2026[sgc] = int(r["ompf_2026"])
            sgc_to_mof_label[sgc] = f"{r['mof_name']} ({r['mof_type']})"

    if unmatched:
        raise RuntimeError(f"Unmatched 2026 OMPF rows ({len(unmatched)}): {unmatched}")

    base["ompf_2026"] = base["sgc_code"].map(lambda c: sgc_to_2026.get(c, 0))
    base["mof_2026_label"] = base["sgc_code"].map(lambda c: sgc_to_mof_label.get(c, ""))
    base["ompf_2026_recipient"] = base["ompf_2026"] > 0

    # Strict pool conservation check
    sum_mapped = int(base["ompf_2026"].sum())
    sum_upper = int(upper_df["ompf_2026"].sum())
    if sum_mapped + sum_upper != total_pdf:
        raise RuntimeError(
            f"Pool conservation mismatch! mapped={sum_mapped:,} + upper={sum_upper:,} != pdf={total_pdf:,}"
        )

    out_cols = [
        "sgc_code",
        "fir_code",
        "geo_name",
        "csd_type",
        "county",
        "tier",
        "mof_2026_label",
        "ompf_2026",
        "ompf_2026_recipient",
    ]
    base[out_cols].sort_values("sgc_code").to_csv(OUT_CSV, index=False)
    upper_df.to_csv(OUT_UPPER_CSV, index=False)

    print(f"[OK] Wrote {OUT_CSV} ({len(base)} rows, {int(base['ompf_2026_recipient'].sum())} recipients, ${sum_mapped:,})")
    print(f"[OK] Wrote {OUT_UPPER_CSV} ({len(upper_df)} upper-tier rows, ${sum_upper:,})")
    print(f"[OK] Exact reconciliation with 2026 MoF PDF: ${sum_mapped + sum_upper:,} == ${total_pdf:,} ($0.00 diff)")


if __name__ == "__main__":
    build_tables()
