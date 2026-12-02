"""Build official 2025 MoF OMPF ($550M) municipal allocation CSV mapped to all 414 single/lower-tier municipalities.

Source: https://www.ontario.ca/document/2025-ontario-municipal-partnership-fund/municipal-allocations
Reconciles to $0.00 discrepancy against the official MoF total.
"""
from __future__ import annotations

import re
from pathlib import Path
import pandas as pd
import requests
from bs4 import BeautifulSoup

URL_2025 = "https://www.ontario.ca/document/2025-ontario-municipal-partnership-fund/municipal-allocations"
REPO = Path(r"C:\Projects\AMO_Booth_App_2026")
OUT_LTST = REPO / "data" / "derived" / "ompf_2025_allocations.csv"
OUT_UPPER = REPO / "data" / "derived" / "ompf_2025_upper_tier.csv"

UPPER_TIER_KEYWORDS = ("County", "Region", "Regional Municipality", "District Municipality")

# Exact same explicit crosswalk validated for 2026 OMPF
EXPLICIT_MOF_TO_SGC: dict[tuple[str, str], str] = {
    ("Hamilton", "Township"): "3514019",
    ("Grand Valley", "Town"): "3522012",
    ("Tarbutt", "Township"): "3557014",
    ("The Nation", "Municipality"): "3502025",
    ("Wawa", "Municipality"): "3560100",
    ("The Blue Mountains", "Town"): "3542045",
    ("The North Shore", "Township"): "3557040",
    ("Temiskaming Shores", "City"): "3554020",
    ("St.-Charles", "Municipality"): "3552004",
    ("St. Charles", "Municipality"): "3552004",
    ("French River", "Municipality"): "3552001",
    ("Killarney", "Municipality"): "3551031",
    ("Central Manitoulin", "Municipality"): "3551021",
    ("Northeastern Manitoulin and the Islands", "Town"): "3551024",
    ("Gordon/Barrie Island", "Municipality"): "3551028",
    ("Charlton and Dack", "Municipality"): "3554032",
    ("Kawartha Lakes", "City"): "3516010",
    ("Prince Edward", "County"): "3513020",  # Single-tier County!
    ("Norfolk", "County"): "3528052",        # Single-tier County!
    ("Haldimand", "County"): "3528018",      # Single-tier County!
    ("Brant", "County"): "3529005",          # Single-tier County!
    ("Chatham-Kent", "Municipality"): "3536020",
    ("Greater Sudbury", "City"): "3553005",
    ("Loyalist", "Township"): "3511005",
    ("South-West Oxford", "Township"): "3532002",
    ("East Zorra-Tavistock", "Township"): "3532038",
    ("Zorra", "Township"): "3532027",
    ("Blandford-Blenheim", "Township"): "3532045",
    ("Norwich", "Township"): "3532004",
}


def norm_name(s: str) -> str:
    s = s.lower().strip()
    s = s.replace("\u2019", "'").replace("\u2018", "'").replace("\u2013", "-").replace("\u2014", "-")
    s = re.sub(r"\bst\.\s*", "saint ", s)
    s = re.sub(r"\bst-", "saint ", s)
    s = re.sub(r"\bsainte-", "sainte ", s)
    s = re.sub(r"[^a-z0-9]+", " ", s).strip()
    return s


def norm_type(t: str) -> str:
    t = t.lower().strip()
    mapping = {
        "c": "city", "cy": "city", "city": "city",
        "t": "town", "town": "town",
        "tp": "township", "township": "township",
        "m": "municipality", "mu": "municipality", "municipality": "municipality",
        "v": "village", "vl": "village", "village": "village",
        "co": "county", "county": "county",
        "r": "region", "region": "region",
        "dm": "district municipality", "district municipality": "district municipality",
        "united counties": "united counties",
    }
    return mapping.get(t, t)


def parse_2025_html() -> tuple[list[dict], int]:
    r = requests.get(URL_2025, headers={"User-Agent": "Mozilla/5.0"}, timeout=30)
    r.raise_for_status()
    soup = BeautifulSoup(r.text, "html.parser")
    rows = []
    official_total = 0
    for tr in soup.find_all("tr"):
        cells = [c.get_text(" ", strip=True) for c in tr.find_all(["td", "th"])]
        if len(cells) < 2:
            continue
        name_col = cells[0].strip()
        amt_col = cells[-1].strip()
        if not name_col or name_col.lower().startswith("municipality"):
            continue
        digits = re.sub(r"[^\d]", "", amt_col)
        if not digits:
            continue
        amt = int(digits)
        if name_col.lower().startswith("total"):
            official_total = amt
            continue
        # Parse "Name (Type)" or "County of X"
        m = re.match(r"^(.+?)\s*\(([^)]+)\)\s*$", name_col)
        if m:
            raw_name, raw_type = m.group(1).strip(), m.group(2).strip()
        else:
            raw_name, raw_type = name_col, ""
        rows.append({"mof_label": name_col, "raw_name": raw_name, "raw_type": raw_type, "ompf_2025": amt})
    return rows, official_total


def main() -> None:
    rows, official_total = parse_2025_html()
    print(f"Parsed {len(rows)} rows from ontario.ca 2025 OMPF page | sum=${sum(r['ompf_2025'] for r in rows):,} | official_total=${official_total:,}")

    # Load base 414 municipalities from our verified 2026 allocations table
    base26 = pd.read_csv(REPO / "data" / "derived" / "ompf_2026_allocations.csv")
    base26["sgc_code"] = base26["sgc_code"].astype(str).str.strip()

    # Also build exact mof_2026_label -> sgc_code lookup since MoF labels are nearly identical year to year!
    label26_to_sgc = {
        str(lbl).strip().lower(): sgc
        for lbl, sgc in zip(base26["mof_2026_label"], base26["sgc_code"])
        if pd.notna(lbl) and str(lbl).strip()
    }
    name_type_to_sgc = {}
    name_only_to_sgc: dict[str, list[str]] = {}
    for _, br in base26.iterrows():
        nn = norm_name(str(br["geo_name"]))
        nt = norm_type(str(br["csd_type"]))
        sgc = br["sgc_code"]
        name_type_to_sgc[(nn, nt)] = sgc
        name_only_to_sgc.setdefault(nn, []).append(sgc)

    # Known upper-tier names from 2026 upper tier table
    up26 = pd.read_csv(REPO / "data" / "derived" / "ompf_2026_upper_tier.csv")
    known_upper_labels = set(up26["mof_2026_label"].astype(str).str.strip().str.lower()) if "mof_2026_label" in up26.columns else set()

    sgc_to_2025: dict[str, tuple[str, int]] = {}
    upper_rows = []
    unmatched = []

    for row in rows:
        lbl = row["mof_label"]
        lbl_low = lbl.lower().strip()
        rname = row["raw_name"]
        rtype = row["raw_type"]
        amt = row["ompf_2025"]

        # 1. Exact label match to 2026 LT/ST
        sgc = label26_to_sgc.get(lbl_low)
        # 2. Explicit dictionary
        if not sgc:
            sgc = EXPLICIT_MOF_TO_SGC.get((rname, rtype))
        # 3. Check if upper-tier county/district/region (NOT single-tier Brant/Haldimand/Norfolk/Prince Edward)
        if not sgc and (
            lbl_low in known_upper_labels
            or rtype.lower() in ("county", "united counties", "district", "district municipality", "region", "regional municipality")
            or lbl_low.startswith(("county of ", "united counties of ", "district municipality of ", "regional municipality of "))
            or lbl_low.endswith((" uco", " county", " district"))
        ):
            upper_rows.append({"mof_2025_label": lbl, "ompf_2025": amt})
            continue
        # 4. Normalized (name, type)
        if not sgc:
            sgc = name_type_to_sgc.get((norm_name(rname), norm_type(rtype)))
        # 5. Unique normalized name match
        if not sgc:
            cands = name_only_to_sgc.get(norm_name(rname), [])
            if len(cands) == 1:
                sgc = cands[0]

        if not sgc:
            unmatched.append(row)
        else:
            if sgc in sgc_to_2025:
                raise RuntimeError(f"Duplicate SGC {sgc}: {sgc_to_2025[sgc]} vs {row}")
            sgc_to_2025[sgc] = (lbl, amt)

    if unmatched:
        print(f"UNMATCHED ({len(unmatched)}):")
        for u in unmatched:
            print(" ", u)
        raise SystemExit(1)

    out_df = base26[["sgc_code", "fir_code", "geo_name", "csd_type", "county", "tier"]].copy()
    out_df["mof_2025_label"] = out_df["sgc_code"].map(lambda c: sgc_to_2025[c][0] if c in sgc_to_2025 else "")
    out_df["ompf_2025"] = out_df["sgc_code"].map(lambda c: sgc_to_2025[c][1] if c in sgc_to_2025 else 0)
    out_df["ompf_2025_recipient"] = out_df["ompf_2025"] > 0

    up_df = pd.DataFrame(upper_rows)
    lt_sum = int(out_df["ompf_2025"].sum())
    up_sum = int(up_df["ompf_2025"].sum()) if not up_df.empty else 0
    combined = lt_sum + up_sum
    parsed_sum = sum(r["ompf_2025"] for r in rows)

    print(f"Mapped LT/ST:   {int(out_df['ompf_2025_recipient'].sum())} funded / {len(out_df)} total | sum=${lt_sum:,}")
    print(f"Mapped Upper:   {len(up_df)} counties/districts | sum=${up_sum:,}")
    print(f"Combined sum:   ${combined:,} | Parsed sum: ${parsed_sum:,} | Diff: ${combined - parsed_sum:,}")
    if official_total:
        print(f"Official total: ${official_total:,} | Diff vs official: ${combined - official_total:,}")
    assert combined == parsed_sum
    if official_total:
        assert combined == official_total

    out_df.to_csv(OUT_LTST, index=False)
    up_df.to_csv(OUT_UPPER, index=False)
    print(f"Saved: {OUT_LTST}")
    print(f"Saved: {OUT_UPPER}")


if __name__ == "__main__":
    main()
