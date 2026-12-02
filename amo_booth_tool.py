import sys
from pathlib import Path
import base64

# Add project root to sys.path so 'app' imports work
project_root = str(Path(__file__).parent.absolute())
if project_root not in sys.path:
    sys.path.insert(0, project_root)
app_dir = str(Path(__file__).parent.absolute() / "app")
if app_dir not in sys.path:
    sys.path.insert(0, app_dir)

import streamlit as st
import pandas as pd
import plotly.express as px
import plotly.graph_objects as go

import os
from app.smart_read import smart_read
from app.utils import inject_theme_css, global_footer
from app.farm_tax.farm_tax_report import calculate_ratio_direct
from app.roma_ompf_model import (
    FAM_EXCEPTION_ESTIMATES,
    TARGET_FARM_TAX_RATIO,
    SCENARIO_OMPF_TOTAL,
    RCG_POOL_TARGET,
    NON_RCG_POOL_TARGET,
    build_ompf_scenario_model,
    is_eligible_muni,
    safe_float,
    to_fir_int,
)
from app.roma_report import (
    generate_roma_pdf,
    save_booth_lead,
    get_booth_leads_df,
    send_roma_report_email,
    generate_mailto_url,
)

# Official OFA Brand Identity Guidelines (2025-26)
OFA_CRIMSON = "#D7182A"
OFA_VALENCIA = "#DC4949"
OFA_BLUEWOOD = "#334B58"
OFA_TULIP = "#ECA842"
OFA_CHAMPAGNE = "#EDE6DE"
OFA_SLATE_MUTED = "#94A3B8"
OFA_SLATE_LIGHT = "#CBD5E1"
OFA_TEXT_DARK = "#1E293B"


def make_download_button_html(
    data_bytes: bytes,
    filename: str,
    mime_type: str = "application/pdf",
    button_label: str = "📥 Download 2-Page PDF Report",
    bg_color: str = OFA_CRIMSON,
    text_color: str = "#ffffff",
    border_color: str = "#B01222",
) -> str:
    """Generate a reliable, server-independent base64 download button to prevent requireServerUri errors."""
    b64_data = base64.b64encode(data_bytes).decode("utf-8")
    return f"""
    <div style="margin: 0.6rem 0;">
        <a href="data:{mime_type};base64,{b64_data}" download="{filename}" target="_blank" style="
            display: flex;
            align-items: center;
            justify-content: center;
            background-color: {bg_color};
            color: {text_color} !important;
            padding: 0.6rem 1.2rem;
            font-size: 0.95rem;
            font-weight: 600;
            text-decoration: none;
            border-radius: 6px;
            border: 1px solid {border_color};
            width: 100%;
            text-align: center;
            box-sizing: border-box;
            box-shadow: 0 1px 3px rgba(0,0,0,0.12);
            cursor: pointer;
            transition: opacity 0.2s;
        " onmouseover="this.style.opacity='0.9'" onmouseout="this.style.opacity='1.0'">
            {button_label}
        </a>
    </div>
    """


def fmt_signed_md(val: float) -> str:
    """Format signed currency string safe for Streamlit markdown (escaped dollar sign)."""
    v = float(val or 0.0)
    if abs(v) < 0.5:
        return "\\$0"
    return f"+\\${v:,.0f}" if v > 0 else f"-\\${abs(v):,.0f}"


def fmt_signed_dollar(val: float) -> str:
    """Format signed currency cleanly for dataframe tables (+$1,234 / -$1,234 / $0; never $+ or $-0)."""
    v = float(val or 0.0)
    if abs(v) < 0.5:
        return "$0"
    return f"+${v:,.0f}" if v > 0 else f"-${abs(v):,.0f}"


def fmt_hh_month_md(val: float) -> str:
    """Format monthly household impact cleanly for Streamlit markdown (handles sub-cent shifts)."""
    v = float(val or 0.0)
    if 0.0 < v < 0.005:
        return "<\\$0.01/mo"
    return f"\\${v:,.2f}/mo"


def fmt_dollar_axis(val: float) -> str:
    """Clean direct label without trailing .0 on whole numbers."""
    v = float(val or 0.0)
    if abs(v) < 0.5:
        return "$0"
    if abs(v) >= 1_000_000_000:
        s = f"{v / 1e9:.2f}".rstrip("0").rstrip(".")
        return f"${s}B"
    return f"${v:,.0f}"


try:
    import pydeck as pdk
    HAS_PYDECK = True
except ImportError:
    HAS_PYDECK = False

st.set_page_config(
    page_title="ROMA 2027 Interactive Tool",
    page_icon="🏛️",
    layout="wide",
    initial_sidebar_state="expanded",
)

inject_theme_css()

# OFA Brand Identity (2025-26) styling: Pickled Bluewood, Crimson, Champagne, Arial
# Explicit contrast pairing guarantees readability across both light theme and manual dark overrides.
st.markdown(f"""
<style>
    header[data-testid="stHeader"] {{display: none;}}
    footer {{display: none;}}
    .stApp {{font-family: Arial, Helvetica, sans-serif;}}
    [data-testid="stSidebar"] {{
        background: linear-gradient(180deg, #F8F5F1 0%, {OFA_CHAMPAGNE} 100%);
        border-right: 1px solid #DFD7CE;
        color: {OFA_TEXT_DARK};
    }}
    [data-testid="stSidebar"] p,
    [data-testid="stSidebar"] label,
    [data-testid="stSidebar"] [data-testid="stMarkdownContainer"],
    [data-testid="stSidebar"] [data-testid="stCaptionContainer"],
    [data-testid="stSidebar"] [data-testid="stMetricValue"],
    [data-testid="stSidebar"] [data-testid="stMetricLabel"] {{
        color: {OFA_TEXT_DARK} !important;
    }}
    [data-testid="stSidebar"] h1,
    [data-testid="stSidebar"] h2,
    [data-testid="stSidebar"] h3 {{
        color: {OFA_BLUEWOOD} !important;
        font-family: Arial, Helvetica, sans-serif;
    }}
    .stApp h1, .stApp h2, .stApp h3 {{
        color: {OFA_BLUEWOOD};
        font-family: Arial, Helvetica, sans-serif;
    }}
    @media (prefers-color-scheme: dark) {{
        [data-testid="stAppViewContainer"][style*="rgb(14, 17, 23)"] h1,
        [data-testid="stAppViewContainer"][style*="rgb(14, 17, 23)"] h2,
        [data-testid="stAppViewContainer"][style*="rgb(14, 17, 23)"] h3 {{
            color: #E2E8F0;
        }}
    }}
    .ofa-bridge-strip {{
        display: flex;
        flex-wrap: wrap;
        gap: 12px;
        align-items: center;
        justify-content: space-between;
        background-color: {OFA_CHAMPAGNE};
        border-left: 4px solid {OFA_CRIMSON};
        border-radius: 6px;
        padding: 12px 16px;
        margin: 8px 0 16px 0;
        color: {OFA_TEXT_DARK};
        font-family: Arial, Helvetica, sans-serif;
    }}
    .ofa-bridge-item {{
        flex: 1 1 180px;
    }}
    .ofa-bridge-label {{
        font-size: 0.78rem;
        text-transform: uppercase;
        letter-spacing: 0.04em;
        color: {OFA_BLUEWOOD};
        font-weight: 700;
    }}
    .ofa-bridge-val {{
        font-size: 1.2rem;
        font-weight: 700;
        color: {OFA_TEXT_DARK};
    }}
</style>
""", unsafe_allow_html=True)


@st.cache_data(max_entries=1, ttl=1800)
def load_fir_data():
    try:
        return smart_read("data/derived/fir_indicators.csv", low_memory=False)
    except FileNotFoundError:
        return pd.DataFrame()


@st.cache_data(max_entries=1, ttl=1800)
def load_geo_data():
    try:
        return smart_read("data/latest/wellbeing/dim_geography.csv")
    except FileNotFoundError:
        return pd.DataFrame()


@st.cache_data(max_entries=1, ttl=1800)
def load_boundaries():
    try:
        import geopandas as gpd
        gdf = gpd.read_file("data/latest/wellbeing/ontario_csd_boundaries.geojson")
        gdf["sgc_code"] = gdf["sgc_code"].astype(str).str.zfill(7)
        return gdf
    except Exception:
        return None


@st.cache_data(max_entries=1, ttl=1800)
def load_fam_rscm_data():
    """Load the 2016 FAM/RSCM dataset from the Ministry of Finance."""
    try:
        fam_path = Path(__file__).parent.absolute() / "data" / "derived" / "ompf_fam_rscm_2016.xlsx"
        fam_df = pd.read_excel(fam_path, skiprows=5)
        fam_df = fam_df.rename(columns={
            "MunId": "fir_code",
            "Rural and Small Community Measure (RSCM)*": "RSCM",
            "Farm Area Measure (FAM)**": "FAM",
        })
        # Align 2016 MoF MunId codes with current MMAH FIR codes
        munid_remap = {
            5124: 5125,  # Gordon/Barrie Island M (Manitoulin, Northeast)
            5446: 5447,  # Charlton and Dack M (Timiskaming, Northeast)
            1950: 1999,  # Toronto C (GTA)
        }
        fam_df["fir_code"] = fam_df["fir_code"].replace(munid_remap)
        fam_df["FAM_raw"] = pd.to_numeric(fam_df["FAM"], errors="coerce")
        fam_df["FAM_is_na"] = fam_df["FAM_raw"].isna()
        fam_df["FAM"] = fam_df["FAM_raw"].fillna(0.0)
        fam_df["RSCM"] = pd.to_numeric(fam_df["RSCM"], errors="coerce").fillna(0.0)
        # Add Moosonee T (FIR 5665, Cochrane District, Northeast Ontario) omitted from the 2016 table
        if 5665 not in set(fam_df["fir_code"]):
            moosonee_row = pd.DataFrame([{
                "fir_code": 5665,
                "Municipality": "Moosonee T",
                "Tier": "ST",
                "Region": "Northeast",
                "RSCM": 1.0,
                "FAM_raw": 0.0,
                "FAM_is_na": False,
                "FAM": 0.0,
            }])
            fam_df = pd.concat([fam_df, moosonee_row], ignore_index=True)
        return fam_df
    except Exception:
        return pd.DataFrame()


@st.cache_data(max_entries=1, ttl=1800)
def load_ompf_2025_data():
    """Load official 2025 Ministry of Finance OMPF ($550M) allocations mapped to all 414 municipalities."""
    try:
        p = Path(__file__).parent.absolute() / "data" / "derived" / "ompf_2025_allocations.csv"
        if p.exists():
            df25 = pd.read_csv(p)
            df25["sgc_code"] = df25["sgc_code"].astype(str).str.zfill(7)
            df25["ompf_2025"] = pd.to_numeric(df25["ompf_2025"], errors="coerce").fillna(0.0)
            return df25
    except Exception:
        pass
    return pd.DataFrame()


@st.cache_data(max_entries=1, ttl=1800)
def load_ompf_2026_data():
    """Load official 2026 Ministry of Finance OMPF ($600M) allocations mapped to all 414 municipalities."""
    try:
        p = Path(__file__).parent.absolute() / "data" / "derived" / "ompf_2026_allocations.csv"
        if p.exists():
            df26 = pd.read_csv(p)
            df26["sgc_code"] = df26["sgc_code"].astype(str).str.zfill(7)
            df26["ompf_2026"] = pd.to_numeric(df26["ompf_2026"], errors="coerce").fillna(0.0)
            return df26
    except Exception:
        pass
    return pd.DataFrame()


@st.cache_data(max_entries=1, ttl=1800)
def load_ompf_model_bundle():
    """Build and cache the 414-municipality OMPF + 50% RCG scenario model."""
    fir = load_fir_data()
    fam_df = load_fam_rscm_data()
    o25_df = load_ompf_2025_data()
    o26_df = load_ompf_2026_data()

    rscm_lkp = dict(zip(fam_df["fir_code"], fam_df["RSCM"])) if not fam_df.empty else {}
    fam_lkp = dict(zip(fam_df["fir_code"], fam_df["FAM"])) if not fam_df.empty else {}
    fam_na_lkp = dict(zip(fam_df["fir_code"], fam_df["FAM_is_na"])) if not fam_df.empty else {}
    reg_lkp = dict(zip(fam_df["fir_code"], fam_df["Region"])) if not fam_df.empty else {}
    o25_lkp = dict(zip(o25_df["sgc_code"], o25_df["ompf_2025"])) if not o25_df.empty else {}
    o26_lkp = dict(zip(o26_df["sgc_code"], o26_df["ompf_2026"])) if not o26_df.empty else {}

    bundle = build_ompf_scenario_model(
        fir_df=fir,
        rscm_lookup=rscm_lkp,
        fam_lookup=fam_lkp,
        fam_na_lookup=fam_na_lkp,
        region_lookup=reg_lkp,
        ompf_2026_lookup=o26_lkp,
        ompf_2025_lookup=o25_lkp,
    )
    return bundle, rscm_lkp, fam_lkp, fam_na_lkp, reg_lkp, o25_lkp, o26_lkp


fir_df = load_fir_data()
geo_df = load_geo_data()
boundaries = load_boundaries()

if fir_df.empty or geo_df.empty:
    st.error("Data missing. Please run ETL pipelines.")
    st.stop()

(
    model_bundle,
    rscm_lookup,
    fam_lookup,
    fam_na_lookup,
    region_lookup,
    ompf_2025_lookup,
    ompf_2026_lookup,
) = load_ompf_model_bundle()

HAS_OMPF_2025 = len(ompf_2025_lookup) > 0
HAS_OMPF_2026 = len(ompf_2026_lookup) > 0

FIR_MIN_YEAR = int(fir_df["year"].min())
FIR_MAX_YEAR = int(fir_df["year"].max())

# Ensure SGC codes are strings
fir_df["sgc_code"] = fir_df["sgc_code"].astype(str).str.zfill(7)
geo_df["sgc_code"] = geo_df["sgc_code"].astype(str).str.zfill(7)

muni_model_df = model_bundle.muni_table
arch_summary_df = model_bundle.archetype_summary
prov_metrics = model_bundle.metrics

TOTAL_CURRENT_OMPF = prov_metrics["total_current_ompf"]
RURAL_CURRENT_OMPF = prov_metrics["rural_current_ompf"]
URBAN_LEAKAGE_OMPF = prov_metrics["urban_leakage_ompf"]
ELIGIBLE_MUNI_COUNT = prov_metrics["eligible_muni_count"]
FILTERED_URBAN_COUNT = prov_metrics["filtered_urban_count"]
FILTERED_URBAN_WITH_GRANT_COUNT = prov_metrics["filtered_urban_with_grant_count"]


def is_eligible(fir_code):
    return is_eligible_muni(fir_code, rscm_lookup, fam_lookup, region_lookup)


# Create municipality lookups
community_lookup = {}
csd_type_lookup = {}
county_lookup = {}
for _, row in geo_df.iterrows():
    name = str(row.get("geo_name", "")).strip()
    county = str(row.get("county", "")).strip() if pd.notna(row.get("county")) else ""
    csd_type = str(row.get("csd_type", "")).strip() if pd.notna(row.get("csd_type")) else ""
    code = row["sgc_code"]
    if code == "3556106" and csd_type.lower() == "indian reserve":
        csd_type = "Town"  # Town of Moosonee
    elif code == "3560100":
        # FIR crosswalk assigns Municipality of Wawa (FIR 5776, Algoma District) to 3560100
        name = "Wawa"
        county = "Algoma"
        csd_type = "Municipality"

    csd_type_lookup[code] = csd_type
    county_lookup[code] = county

    if county and name.lower() == county.lower() and csd_type:
        label = f"{name} ({csd_type})"
    elif county and csd_type:
        label = f"{name} ({csd_type}, {county})"
    elif county:
        label = f"{name} ({county})"
    elif csd_type:
        label = f"{name} ({csd_type})"
    else:
        label = name
    community_lookup[code] = label

reverse_lookup = {v: k for k, v in community_lookup.items()}
available_sgcs = sorted(muni_model_df["sgc_code"].unique())
available_names = sorted([community_lookup.get(c, c) for c in available_sgcs if c in community_lookup])

with st.sidebar:
    logo_path = Path(__file__).parent / "app" / "data" / "OFA_logo.png"
    if logo_path.exists():
        try:
            with open(logo_path, "rb") as f:
                b64_logo = base64.b64encode(f.read()).decode("utf-8")
            st.markdown(
                f'<div style="text-align: center; margin-bottom: 1rem; background: #FFFFFF; '
                f'padding: 10px 14px; border-radius: 8px; border: 1px solid #E5DDD4;">'
                f'<img src="data:image/png;base64,{b64_logo}" width="145" alt="OFA Logo">'
                f'</div>',
                unsafe_allow_html=True,
            )
        except Exception:
            st.markdown("### 🌾 OFA")
    else:
        st.markdown("### 🌾 OFA")
    st.markdown("## 🏛️ ROMA 2027")
    st.markdown("**Rural Ontario Municipal Association**")
    st.caption("OFA Fair Farm Taxes & \\$1.0B OMPF (50% RCG) Briefing Tool")

    default_idx = next((i for i, n in enumerate(available_names) if n.startswith("Zorra (")), 0)
    selected_name = st.selectbox("Select Municipality", options=available_names, index=default_idx)
    selected_sgc = reverse_lookup[selected_name]

    st.markdown("---")
    st.metric("Municipalities Tracked", len(available_names))
    st.caption(
        f"**OFA 2027 Ask:** 0.15 max farm ratio · \\$1.0B Rural-Targeted OMPF · 50% RCG (\\$500M) + Broadened FAM (50%+)"
    )
    st.caption(f"Sources: Ontario FIR ({FIR_MIN_YEAR}–{FIR_MAX_YEAR}) & Official 2025–2026 MoF OMPF (\\$600M)")

    # Booth Leads Counter & Export
    leads_df = get_booth_leads_df()
    if not leads_df.empty:
        st.markdown("---")
        st.metric("📋 ROMA Leads Captured", len(leads_df))
        leads_csv = leads_df.to_csv(index=False).encode("utf-8")
        st.markdown(
            make_download_button_html(
                data_bytes=leads_csv,
                filename="ROMA_2027_Booth_Leads.csv",
                mime_type="text/csv",
                button_label="📥 Export Booth Leads (CSV)",
                bg_color="#ffffff",
                text_color=OFA_BLUEWOOD,
                border_color=OFA_BLUEWOOD,
            ),
            unsafe_allow_html=True,
        )

    with st.expander("⚙️ Laptop Email Setup (Optional)", expanded=False):
        st.caption("Configure SMTP to send emails directly from this laptop.")
        smtp_h = st.text_input("SMTP Host", value=os.environ.get("SMTP_HOST", ""), placeholder="smtp.office365.com")
        smtp_p = st.number_input("SMTP Port", value=int(os.environ.get("SMTP_PORT", 587)), min_value=25, max_value=65535)
        smtp_u = st.text_input("Username / Email", value=os.environ.get("SMTP_USER", ""), placeholder="ben.lefort@ofa.on.ca")
        smtp_pwd = st.text_input("Password / App Password", type="password", value=os.environ.get("SMTP_PASS", ""))
        if smtp_h and smtp_u and smtp_pwd:
            st.session_state["smtp_config"] = {
                "host": smtp_h,
                "port": smtp_p,
                "user": smtp_u,
                "password": smtp_pwd,
                "sender": smtp_u,
            }
            st.success("✅ SMTP active for live dispatch.")
        else:
            st.info("When unconfigured, leads are saved locally with 1-click Outlook draft.")

# Get historical and modeled data for selected municipality
muni_df = fir_df[fir_df["sgc_code"] == selected_sgc].sort_values("year")
latest_year = int(muni_df["year"].max())
latest_row = muni_df[muni_df["year"] == latest_year].iloc[0]
mod_row = muni_model_df.loc[selected_sgc]
fir_code = int(mod_row["fir_code"])

muni_type = csd_type_lookup.get(selected_sgc, "")
muni_county = county_lookup.get(selected_sgc, "")
tier_val = latest_row.get("tier", "")
tier_name = "Single-Tier Municipality" if tier_val == "single" else "Lower-Tier Municipality"
type_desc = f"{muni_type} ({tier_name})" if muni_type else tier_name

st.markdown("## Fair Farm Taxes & Fully Funded Municipalities")
st.markdown(f"### Key Fiscal Metrics for **{selected_name}**")
st.caption(
    f"🏛️ **Classification:** {type_desc} · **County/Region:** {muni_county or 'N/A'} · "
    f"**Archetype:** {mod_row['archetype']} · **SGC Code:** `{selected_sgc}` · **FIR Code:** `{fir_code}`"
)

# --- Eligibility Banner ---
muni_rscm = float(mod_row["rscm"])
muni_fam_is_exception = bool(mod_row["fam_is_exception"])
muni_fam = float(mod_row["fam"])
muni_fam_is_na = bool(mod_row["fam_is_na"])
muni_region = str(mod_row["region"])
muni_eligible = bool(mod_row["is_eligible"])
muni_is_ta_only = bool(mod_row["is_ta_only"])

if muni_fam_is_exception:
    fam_display_str = f"Est. {muni_fam:.1%} (OFA Ag Exception; MoF N/A)"
elif muni_fam_is_na and muni_rscm < 0.25:
    fam_display_str = "N/A (Not published by MoF when RSCM < 25%)"
else:
    fam_display_str = f"{muni_fam:.1%}"

if muni_eligible:
    reasons = []
    if muni_region in ("Northeast", "Northwest"):
        reasons.append(f"Northern Ontario ({muni_region})")
    if muni_rscm >= 0.25:
        reasons.append(f"RSCM ≥ 25% ({muni_rscm:.1%})")
    if muni_fam > 0.05:
        if muni_fam_is_exception:
            reasons.append(f"FAM > 5% (Est. {muni_fam:.1%} — OFA Rural Ag Exception; MoF omits FAM below 25% RSCM)")
        else:
            reasons.append(f"FAM > 5% ({muni_fam:.1%})")
    st.success(f"✅ **{selected_name}** qualifies under OFA's Rural-Targeted OMPF Guidelines — {', '.join(reasons)}")
else:
    st.error(
        f"🚫 **{selected_name}** would NOT qualify under OFA's Rural-Targeted OMPF Guidelines based on published MoF data "
        f"(RSCM: {muni_rscm:.1%} | FAM: {fam_display_str} | Region: {muni_region or 'N/A'})"
    )
    if muni_fam_is_na and muni_rscm >= 0.05 and safe_float(mod_row.get("farmland_cva")) >= 50_000_000 and muni_type.lower() != "city":
        st.info(
            "ℹ️ **Note on Farm Area Measure (FAM):** The Ministry of Finance only publishes FAM values for municipalities with RSCM ≥ 25%. "
            "Under OFA's 3-Gate model (Northern OR RSCM ≥ 25% OR FAM > 5%), agricultural municipalities with substantial active farmland "
            "would be evaluated by MoF using Ontario Parcel farmland area data."
        )

# --- Section 1: Map ---
if HAS_PYDECK and boundaries is not None:
    with st.container():
        col_m1, col_m2 = st.columns([3, 2])
        with col_m1:
            st.markdown("#### Geographic Distribution & Rural Eligibility")
        with col_m2:
            map_view = st.radio(
                "Map Focus",
                options=["Local / County Focus", "Province-Wide Overview"],
                horizontal=True,
                label_visibility="collapsed",
            )

        map_df = muni_model_df[["sgc_code", "farmland_tax_ratio", "fir_code", "is_eligible"]].reset_index(drop=True).copy()
        map_geo = boundaries.merge(map_df, on="sgc_code", how="left")
        map_geo["display_name"] = map_geo["sgc_code"].map(lambda c: community_lookup.get(c, c))
        map_geo["county_name"] = map_geo["sgc_code"].map(lambda c: county_lookup.get(c, ""))
        map_geo["muni_type"] = map_geo["sgc_code"].map(lambda c: csd_type_lookup.get(c, ""))

        def _row_is_eligible(row) -> bool:
            val = row.get("is_eligible")
            return bool(val) if pd.notna(val) else False

        def get_color(row):
            if row["sgc_code"] == selected_sgc:
                return [215, 24, 42, 235]     # OFA Crimson - Selected Municipality
            elif _row_is_eligible(row):
                return [51, 75, 88, 120]      # OFA Pickled Bluewood tint - Eligible Rural/Northern
            elif pd.notna(row.get("farmland_tax_ratio")) and row.get("farmland_tax_ratio", 0) > 0:
                return [236, 168, 66, 140]    # OFA Tulip Tree tint - Filtered Urban w/ Farmland
            else:
                return [203, 213, 225, 90]    # Muted Slate Gray - No Data / Non-Ag Urban

        def get_line_color(row):
            if row["sgc_code"] == selected_sgc:
                return [236, 168, 66, 255]    # Tulip Tree gold border on selected
            return [255, 255, 255, 120]

        def get_status_label(row):
            if row["sgc_code"] == selected_sgc:
                return "Selected Municipality"
            elif _row_is_eligible(row):
                return "Eligible (Rural / Northern)"
            elif pd.notna(row.get("farmland_tax_ratio")) and row.get("farmland_tax_ratio", 0) > 0:
                return "Filtered Out (Urban)"
            else:
                return "No Data / Non-Ag Urban"

        map_geo["fill_color"] = map_geo.apply(get_color, axis=1)
        map_geo["line_color"] = map_geo.apply(get_line_color, axis=1)
        map_geo["status_label"] = map_geo.apply(get_status_label, axis=1)

        export_geo = map_geo[
            ["geometry", "fill_color", "line_color", "display_name", "status_label", "county_name", "muni_type", "sgc_code"]
        ].copy()

        selected_feature = export_geo[export_geo["sgc_code"] == selected_sgc]
        if map_view == "Local / County Focus" and not selected_feature.empty:
            proj_centroid = selected_feature.geometry.to_crs(epsg=3347).centroid.to_crs(epsg=4326).iloc[0]
            lat, lon = proj_centroid.y, proj_centroid.x
            zoom_val = 8.8
        else:
            lat, lon = 44.5, -79.5
            zoom_val = 6.2

        view_state = pdk.ViewState(latitude=lat, longitude=lon, zoom=zoom_val, pitch=0)
        layer = pdk.Layer(
            "GeoJsonLayer",
            data=export_geo.__geo_interface__,
            pickable=True,
            stroked=True,
            filled=True,
            get_fill_color="properties.fill_color",
            get_line_color="properties.line_color",
            get_line_width=300,
            line_width_min_pixels=1,
            auto_highlight=True,
            highlight_color=[236, 168, 66, 170],
        )
        tooltip = {
            "html": "<b>{display_name}</b><br/>Classification: {muni_type}<br/>County: {county_name}<br/>Status: <b>{status_label}</b>",
            "style": {"backgroundColor": OFA_BLUEWOOD, "color": "white", "font-family": "Arial, sans-serif", "font-size": "12px"},
        }
        deck = pdk.Deck(
            layers=[layer],
            initial_view_state=view_state,
            tooltip=tooltip,
            map_provider="carto",
            map_style="light",
        )
        st.pydeck_chart(deck, height=360)
        st.caption("🔴 Selected Municipality  ·  🔷 Eligible (Rural / Northern)  ·  🟡 Filtered Out (Urban w/ Farmland)  ·  ⬜ Other / No Data")
        if map_view == "Local / County Focus":
            st.caption(f"📍 Showing municipal boundary for **{selected_name}** and neighboring municipalities in **{muni_county}**.")

# --- Detailed Tax Shift Calculation for Selected Municipality ---
TARGET_RATIO = TARGET_FARM_TAX_RATIO
tax_data_year = int(mod_row["tax_data_year"])
tax_row = muni_df[muni_df["year"] == tax_data_year].iloc[0]
current_ratio = float(mod_row["farmland_tax_ratio"])
is_below_or_equal = bool(mod_row["is_below_or_equal"])

res = None
if not is_below_or_equal and current_ratio > 0:
    res = calculate_ratio_direct(
        chosen_ratio=TARGET_RATIO,
        farm_cva=safe_float(tax_row.get("farmland_cva")),
        res_cva=safe_float(tax_row.get("residential_cva")),
        com_cva=safe_float(tax_row.get("commercial_cva")),
        ind_cva=safe_float(tax_row.get("industrial_cva")),
        ft_ratio=current_ratio,
        ct_ratio=safe_float(tax_row.get("commercial_tax_ratio")),
        it_ratio=safe_float(tax_row.get("industrial_tax_ratio")),
        total_muni_taxes=safe_float(tax_row.get("total_muni_taxes")),
        current_res_taxes=safe_float(tax_row.get("residential_muni_taxes")),
        current_burden=safe_float(tax_row.get("farmland_share_of_taxes")),
        total_households=float(mod_row["total_households"]),
    )

redistribution_amount = float(mod_row["redistribution_amount"])
ompf_grant = float(mod_row["ompf_grant_current"])
ompf_data_year = int(mod_row["ompf_data_year"])
ompf_source_tag = str(mod_row["ompf_source_tag"])

scenario_grant_unfettered = float(mod_row["scenario_grant_unfettered"])
additional_ompf_unfettered = float(mod_row["additional_ompf_unfettered"])
scenario_grant_gated = float(mod_row["scenario_grant_gated"])
additional_ompf_gated = float(mod_row["additional_ompf_gated"])
bonus_gated = float(mod_row["bonus_gated"])
net_position_gated = float(mod_row["net_position_gated"])

scenario_grant_rcg50 = float(mod_row["scenario_grant_rcg50"])
additional_ompf_rcg50 = float(mod_row["additional_ompf_rcg50"])
bonus_rcg50_vs_gated = float(mod_row["bonus_rcg50_vs_gated"])
net_position_rcg50 = float(mod_row["net_position_rcg50"])

rcg_base_est_26 = float(mod_row["rcg_base_est_26"])
rcg_fam_est_26 = float(mod_row["rcg_fam_est_26"])
non_rcg_est_26 = float(mod_row["non_rcg_est_26"])
rcg50_base_grant = float(mod_row["rcg50_base_grant"])
rcg50_fam_grant = float(mod_row["rcg50_fam_grant"])
rcg50_non_rcg_grant = float(mod_row["rcg50_non_rcg_grant"])

# --- Section 2: 4-Column KPI Scorecard ---
st.markdown("---")
col1, col2, col3, col4 = st.columns(4)

with col1:
    st.markdown("#### 🌾 1. Fair Farm Taxes")
    if current_ratio == 0:
        st.info("No farm tax data available.")
    elif is_below_or_equal:
        st.metric("Farm Tax Relief", "Target Met")
        st.caption(f"✅ Already ≤ **{TARGET_RATIO:.2f}** (Current: **{current_ratio:.4f}**)")
    else:
        st.metric("Farm Tax Relief (0.15)", f"${redistribution_amount:,.0f}")
        if res and res.res_increase_per_household_month:
            st.caption(f"Pre-OMPF home impact: **{fmt_hh_month_md(res.res_increase_per_household_month)}** · Current: {current_ratio:.4f} ({tax_data_year} FIR)")
        else:
            st.caption(f"Current ratio: **{current_ratio:.4f}** ({tax_data_year} FIR)")
        if tax_data_year != latest_year:
            st.caption(f"ℹ️ *{latest_year} FIR Schedule 26A blank; using {tax_data_year} FIR.*")

with col2:
    st.markdown("#### 📊 2. \\$1.0B Current Formula")
    st.metric("Additional Annual OMPF", f"${additional_ompf_unfettered:,.0f}")
    st.caption(f"Current ({ompf_source_tag}): **\\${ompf_grant:,.0f}** → Scenario: **\\${scenario_grant_unfettered:,.0f}**")
    st.caption("Proportional scale-up to \\$1.0B (keeps urban leakage).")

with col3:
    st.markdown("#### 🛡️ 3. \\$1.0B Rural Gate")
    if muni_eligible:
        delta_gated = f"+${bonus_gated:,.0f} vs current formula" if abs(bonus_gated) >= 0.5 else None
        st.metric(
            "Additional OMPF (Gated)",
            f"${additional_ompf_gated:,.0f}",
            delta=delta_gated,
        )
        st.caption(
            f"Scenario: **\\${scenario_grant_gated:,.0f}** · Redirects \\${URBAN_LEAKAGE_OMPF/1e6:,.1f}M from {FILTERED_URBAN_WITH_GRANT_COUNT} urban centres."
        )
    else:
        delta_urb = f"-${ompf_grant:,.0f}" if ompf_grant >= 0.5 else None
        st.metric("OMPF (Rural Gate)", "$0", delta=delta_urb)
        st.caption("Does not meet Northern, RSCM ≥ 25%, or FAM > 5% gates.")

with col4:
    st.markdown("#### 🎯 4. \\$1.0B + 50% RCG (OFA Ask)")
    if muni_eligible:
        if abs(bonus_rcg50_vs_gated) < 0.5:
            delta_txt = None
        elif bonus_rcg50_vs_gated > 0:
            delta_txt = f"+${bonus_rcg50_vs_gated:,.0f} vs rural gate"
        else:
            delta_txt = f"-${abs(bonus_rcg50_vs_gated):,.0f} vs rural gate"
        st.metric(
            "Additional OMPF (50% RCG)",
            f"${additional_ompf_rcg50:,.0f}",
            delta=delta_txt,
        )
        st.caption(
            f"Scenario: **\\${scenario_grant_rcg50:,.0f}** · 50% RCG (\\$500M) + Broadened FAM (50%+)."
        )
    else:
        delta_urb4 = f"-${ompf_grant:,.0f}" if ompf_grant >= 0.5 else None
        st.metric("OMPF (50% RCG Ask)", "$0", delta=delta_urb4)
        st.caption("Core OMPF reserved strictly for rural & northern Ontario.")

# --- Bottom Line Callout (OFA Full 2027 Ask: 0.15 Ratio + $1.0B Rural-Targeted + 50% RCG) ---
if muni_eligible and ompf_grant <= 0.0 and scenario_grant_rcg50 <= 0.0:
    st.info(
        f"💡 **Bottom Line for {selected_name} (OFA 2027 Ask — \\$1.0B + 50% RCG):** "
        f"{selected_name} qualifies under OFA's Northern Ontario gate and currently has a \\$0 baseline on the standard "
        f"{ompf_source_tag} OMPF schedule (receiving provincial unconditional support outside the standard OMPF formula)."
    )
elif muni_eligible and redistribution_amount > 0:
    if net_position_rcg50 >= 0:
        extra_note = ""
        if net_position_gated < 0:
            extra_note = (
                f" Expanding RCG to 50% with broadened FAM flips a **-\\${abs(net_position_gated):,.0f}** proportional shortfall into net surplus."
            )
        elif bonus_rcg50_vs_gated > 1000:
            extra_note = f" Expanding RCG to 50% adds **{fmt_signed_md(bonus_rcg50_vs_gated)}/year** above proportional rural scaling."
        st.success(
            f"💡 **Bottom Line for {selected_name} (OFA 2027 Ask — \\$1.0B + 50% RCG):** "
            f"Your municipality gains **\\${additional_ompf_rcg50:,.0f}/year** in new unconditional OMPF funding — "
            f"more than covering the **\\${redistribution_amount:,.0f}** farm tax shift. "
            f"**Net fiscal surplus: +\\${net_position_rcg50:,.0f}/year.**{extra_note}"
        )
    else:
        gap = abs(net_position_rcg50)
        coverage_pct = (additional_ompf_rcg50 / redistribution_amount) * 100.0 if redistribution_amount > 0 else 0.0
        cov_gated_pct = (additional_ompf_gated / redistribution_amount) * 100.0 if redistribution_amount > 0 else 0.0
        lift_str = (
            f" (up from **{cov_gated_pct:.0f}%** under proportional scaling — closing **\\${additional_ompf_rcg50 - additional_ompf_gated:,.0f}** of the gap)"
            if additional_ompf_rcg50 > additional_ompf_gated + 1000
            else ""
        )
        st.info(
            f"💡 **Bottom Line for {selected_name} (OFA 2027 Ask — \\$1.0B + 50% RCG):** "
            f"Your municipality gains **\\${additional_ompf_rcg50:,.0f}/year** in new OMPF funding, covering **{coverage_pct:.0f}%** "
            f"of the **\\${redistribution_amount:,.0f}** farm tax shift{lift_str}. Remaining balance: **\\${gap:,.0f}/year.**"
        )
elif muni_eligible and is_below_or_equal:
    st.success(
        f"💡 **Bottom Line for {selected_name} (OFA 2027 Ask — \\$1.0B + 50% RCG):** "
        f"{selected_name} already meets OFA's 0.15 farm tax target and receives **\\${additional_ompf_rcg50:,.0f}/year** "
        f"in additional unconditional OMPF funding with zero local farm tax shift."
    )
elif muni_eligible:
    st.success(
        f"💡 **Bottom Line for {selected_name} (OFA 2027 Ask — \\$1.0B + 50% RCG):** "
        f"{selected_name} has no taxable farmland class (\\$0 farm tax shift) and receives **+\\${additional_ompf_rcg50:,.0f}/year** "
        f"in additional unconditional OMPF funding (total OMPF: **\\${scenario_grant_rcg50:,.0f}/year**)."
    )

# --- Section 2.5: ROMA 2027 Conference Action Center ---
historical_records = []
if not muni_df.empty:
    for _, h_row in muni_df.iterrows():
        h_farm_cva = safe_float(h_row.get("farmland_cva"))
        h_res_cva = safe_float(h_row.get("residential_cva"))
        if h_farm_cva == 0 and h_res_cva == 0:
            continue
        historical_records.append({
            "year": int(h_row.get("year", 0)),
            "farmland_cva": h_farm_cva,
            "residential_cva": h_res_cva,
            "farmland_tax_ratio": safe_float(h_row.get("farmland_tax_ratio")),
            "farmland_share_of_taxes": safe_float(h_row.get("farmland_share_of_taxes")),
            "ompf_grant": safe_float(h_row.get("ompf_grant")),
            "ompf_dependency": safe_float(h_row.get("ompf_dependency")),
        })

class_breakdown_dict = {}
if res:
    class_breakdown_dict = {
        "Residential": res.res_increase_total,
        "Commercial": res.com_increase_total,
        "Industrial": res.ind_increase_total,
        "Other": res.other_increase_total,
    }

report_payload = {
    "municipality_name": selected_name,
    "county": muni_county,
    "type_desc": type_desc,
    "sgc_code": selected_sgc,
    "fir_code": fir_code,
    "latest_year": latest_year,
    "fir_max_year": FIR_MAX_YEAR,
    "ompf_data_year": ompf_data_year,
    "ompf_source_tag": ompf_source_tag,
    "total_current_ompf": TOTAL_CURRENT_OMPF,
    "filtered_urban_with_grant_count": FILTERED_URBAN_WITH_GRANT_COUNT,
    "muni_rscm": muni_rscm,
    "muni_fam": muni_fam,
    "muni_fam_is_na": muni_fam_is_na,
    "muni_fam_is_exception": muni_fam_is_exception,
    "muni_region": muni_region,
    "muni_eligible": muni_eligible,
    "current_ratio": current_ratio,
    "target_ratio": TARGET_RATIO,
    "is_below_or_equal": is_below_or_equal,
    "redistribution_amount": redistribution_amount,
    "res_increase_month": res.res_increase_per_household_month if res else 0.0,
    "res_increase_year": res.res_increase_per_household if res else 0.0,
    "ompf_grant": ompf_grant,
    "ompf_2025": float(mod_row["ompf_2025"]),
    "scenario_grant_unfettered": scenario_grant_unfettered,
    "additional_ompf_unfettered": additional_ompf_unfettered,
    "scenario_grant_gated": scenario_grant_gated,
    "additional_ompf_gated": additional_ompf_gated,
    "bonus_gated": bonus_gated,
    "scenario_grant_rcg50": scenario_grant_rcg50,
    "additional_ompf_rcg50": additional_ompf_rcg50,
    "bonus_rcg50_vs_gated": bonus_rcg50_vs_gated,
    "net_position_gated": net_position_gated,
    "net_position_rcg50": net_position_rcg50,
    "net_position": net_position_rcg50,
    "rcg_base_est_26": rcg_base_est_26,
    "rcg_fam_est_26": rcg_fam_est_26,
    "non_rcg_est_26": non_rcg_est_26,
    "rcg50_base_grant": rcg50_base_grant,
    "rcg50_fam_grant": rcg50_fam_grant,
    "rcg50_non_rcg_grant": rcg50_non_rcg_grant,
    "rcg50_full_cov_pct": prov_metrics["rcg50_full_cov_pct"],
    "north_new_rcg50": prov_metrics["north_new_rcg50"],
    "north_lift_pct": prov_metrics["north_lift_pct"],
    "non_rcg_lift_pct": prov_metrics["non_rcg_lift_pct"],
    "total_relief_all": prov_metrics["total_relief_all"],
    "total_relief_elig": prov_metrics["total_relief_elig"],
    "new_rural_ompf_total": prov_metrics["new_rural_ompf_total"],
    "urban_leakage": URBAN_LEAKAGE_OMPF,
    "class_breakdown": class_breakdown_dict,
    "historical_trends": historical_records,
}

pdf_bytes = generate_roma_pdf(report_payload)
clean_name = "".join(c for c in selected_name if c.isalnum() or c in (" ", "_", "-")).strip().replace(" ", "_")

st.markdown("---")
st.markdown("### 🏛️ ROMA 2027 Delegate Action Center")

action_col1, action_col2 = st.columns([1, 2])

with action_col1:
    st.markdown("#### 📄 Executive Briefing")
    st.markdown("Customized 2-page OFA briefing summarizing farm tax equity, \\$1.0B OMPF scenarios, and 50% RCG component details.")
    pdf_filename = f"OFA_ROMA2027_Briefing_{clean_name}.pdf"
    st.markdown(
        make_download_button_html(
            data_bytes=pdf_bytes,
            filename=pdf_filename,
            mime_type="application/pdf",
            button_label="📥 Download 2-Page PDF Report",
            bg_color=OFA_CRIMSON,
            text_color="#ffffff",
            border_color="#B01222",
        ),
        unsafe_allow_html=True,
    )
    st.caption("Includes official OFA branding, 3-gate eligibility audit, 50% RCG breakdown, tax shift table, and longitudinal FIR trends.")

with action_col2:
    st.markdown("#### 📬 Auto-Populate & Email Report to Delegate")
    st.markdown("Enter delegate contact details below to dispatch this municipal briefing and record the booth conversation.")

    with st.form(key=f"roma_email_form_{selected_sgc}"):
        em_c1, em_c2 = st.columns(2)
        with em_c1:
            recip_email = st.text_input("Councilor / Staff Email *", placeholder="councillor@municipality.ca")
        with em_c2:
            recip_name = st.text_input("Name & Title (Optional)", placeholder="e.g. Mayor Jane Smith")

        em_c3, em_c4 = st.columns([1.5, 2.5])
        with em_c3:
            recip_role = st.selectbox(
                "Role",
                ["Councillor / Mayor", "Municipal Staff / CAO", "OFA Member / Farmer", "Other Delegate"],
            )
        with em_c4:
            notes = st.text_input("Booth Notes (Optional)", placeholder="Key priorities or comments...")

        btn_submit = st.form_submit_button("✉️ Send PDF Report to Delegate", use_container_width=True)

    if btn_submit:
        if not recip_email or "@" not in recip_email or "." not in recip_email.split("@")[-1]:
            st.error("Please enter a valid email address.")
        else:
            save_booth_lead(
                municipality_name=selected_name,
                sgc_code=selected_sgc,
                recipient_name=recip_name,
                recipient_email=recip_email,
                recipient_role=recip_role,
                net_position=net_position_rcg50,
                status="Captured",
                notes=notes,
            )

            smtp_config = st.session_state.get("smtp_config", {})
            success, msg = send_roma_report_email(
                to_email=recip_email,
                recipient_name=recip_name,
                municipality_name=selected_name,
                pdf_bytes=pdf_bytes,
                net_position=net_position_rcg50,
                smtp_config=smtp_config,
            )

            if success:
                st.success(f"✅ {msg}")
            else:
                st.success(f"📋 **Lead Captured:** Contact recorded in ROMA 2027 booth log! ({recip_email})")
                mailto_link = generate_mailto_url(
                    to_email=recip_email,
                    recipient_name=recip_name,
                    municipality_name=selected_name,
                    net_position=net_position_rcg50,
                )
                st.info(f"ℹ️ {msg}")
                st.markdown(
                    f"""
                    <div style="margin-top: 8px;">
                        <a href="{mailto_link}" target="_blank" style="display: inline-block; padding: 7px 16px; background-color: {OFA_BLUEWOOD}; color: white !important; text-decoration: none; border-radius: 4px; font-weight: bold; font-size: 13px;">
                            ✉️ Click to Open Pre-Filled Draft in Outlook / Mail Client
                        </a>
                    </div>
                    """,
                    unsafe_allow_html=True,
                )


def make_chart_config(chart_title: str):
    clean_muni = "".join(c for c in selected_name if c.isalnum() or c in (" ", "_", "-")).strip().replace(" ", "_")
    clean_title = "".join(c for c in chart_title if c.isalnum() or c in (" ", "_", "-")).strip().replace(" ", "_")
    return {
        "toImageButtonOptions": {
            "format": "png",
            "filename": f"{clean_muni}_{clean_title}",
            "height": 600,
            "width": 1000,
            "scale": 2.5,
        },
        "displayModeBar": True,
        "displaylogo": False,
    }


def apply_ofa_chart_layout(fig: go.Figure, **kwargs):
    """Apply clean publication-grade OFA Brand Guide 2025-26 styling to Plotly charts."""
    fig.update_layout(
        font=dict(family="Arial, Helvetica, sans-serif", color=OFA_TEXT_DARK, size=12),
        plot_bgcolor="#FFFFFF",
        paper_bgcolor="#FFFFFF",
        title_font=dict(family="Arial, Helvetica, sans-serif", size=15, color=OFA_BLUEWOOD),
        xaxis=dict(showgrid=False, linecolor="#CBD5E1"),
        yaxis=dict(showgrid=True, gridcolor="#EEF2F6", zerolinecolor="#CBD5E1"),
        **kwargs,
    )
    return fig


# --- Section 3: Fair Farm Taxes Details ---
with st.expander("📈 Fair Farm Taxes — Details", expanded=True):
    if not muni_df.empty:
        c1, c2 = st.columns(2)
        with c1:
            cva_df = muni_df[["year", "farmland_cva", "residential_cva"]].copy().dropna(subset=["farmland_cva", "residential_cva"])
            cva_df = cva_df[(cva_df["farmland_cva"] > 0) & (cva_df["residential_cva"] > 0)].copy()
            if not cva_df.empty:
                base_year = int(cva_df["year"].min())
                end_year = int(cva_df["year"].max())
                base_farm = cva_df.iloc[0]["farmland_cva"]
                base_res = cva_df.iloc[0]["residential_cva"]
                cva_df["Farmland Assessment"] = (cva_df["farmland_cva"] / base_farm) * 100
                cva_df["Residential Assessment"] = (cva_df["residential_cva"] / base_res) * 100

                fig = px.line(
                    cva_df,
                    x="year",
                    y=["Farmland Assessment", "Residential Assessment"],
                    title=f"Farmland vs. Residential Assessment Growth ({base_year}–{end_year}, Index=100)",
                    color_discrete_map={"Farmland Assessment": OFA_CRIMSON, "Residential Assessment": OFA_BLUEWOOD},
                )
                fig.update_traces(line=dict(width=2.8))
                apply_ofa_chart_layout(
                    fig,
                    yaxis_title="Index (Base Year = 100)",
                    xaxis_title="Year",
                    legend_title=None,
                    legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1.0),
                    margin=dict(l=65, r=40, t=75, b=50),
                )
                st.plotly_chart(fig, use_container_width=True, config=make_chart_config("Assessment_Growth"))

        with c2:
            share_src = muni_df[(muni_df["farmland_cva"].fillna(0) > 0) | (muni_df["residential_cva"].fillna(0) > 0)]
            share_df = share_src[["year", "farmland_share_of_taxes"]].dropna().copy()
            if not share_df.empty:
                sh_end = int(share_df["year"].max())
                share_df["Farm Tax Share (%)"] = share_df["farmland_share_of_taxes"] * 100
                fig2 = px.area(
                    share_df,
                    x="year",
                    y="Farm Tax Share (%)",
                    title=f"Farmland Share of Total Municipal Levy (to {sh_end} FIR)",
                    color_discrete_sequence=[OFA_CRIMSON],
                )
                apply_ofa_chart_layout(
                    fig2,
                    yaxis_title="Share of Tax Levy (%)",
                    xaxis_title="Year",
                    margin=dict(l=65, r=40, t=75, b=50),
                )
                st.plotly_chart(fig2, use_container_width=True, config=make_chart_config("Farmland_Tax_Share"))

        if res:
            st.markdown("#### Revenue-Neutral Redistribution Breakdown (0.15 Target Ratio)")
            breakdown = pd.DataFrame([
                {"Property Class": "Residential", "Annual Levy Impact": res.res_increase_total},
                {"Property Class": "Commercial", "Annual Levy Impact": res.com_increase_total},
                {"Property Class": "Industrial", "Annual Levy Impact": res.ind_increase_total},
                {"Property Class": "All Other Classes", "Annual Levy Impact": res.other_increase_total},
            ])
            st.dataframe(breakdown.style.format({"Annual Levy Impact": "${:,.0f}"}), hide_index=True, use_container_width=True)

# --- Section 4: OMPF Funding & 50% RCG Details ---
with st.expander("📉 OMPF Funding & 50% Rural Communities Grant Details", expanded=True):
    if not muni_df.empty:
        c1, c2 = st.columns(2)
        with c1:
            ompf_df = muni_df[["year", "ompf_grant"]].dropna().copy()
            ompf_df["year"] = ompf_df["year"].astype(int)
            ompf_df["Source"] = "FIR Actual"
            extra_rows = []
            if HAS_OMPF_2025 and 2025 not in set(ompf_df["year"]):
                extra_rows.append({
                    "year": 2025,
                    "ompf_grant": float(ompf_2025_lookup.get(selected_sgc, 0.0)),
                    "Source": "MoF Allocation",
                })
            if HAS_OMPF_2026 and 2026 not in set(ompf_df["year"]):
                extra_rows.append({
                    "year": 2026,
                    "ompf_grant": ompf_grant,
                    "Source": "MoF Allocation",
                })
            if extra_rows:
                ompf_df = pd.concat([ompf_df, pd.DataFrame(extra_rows)], ignore_index=True).sort_values("year")
            if not ompf_df.empty:
                fig3 = px.bar(
                    ompf_df,
                    x="year",
                    y="ompf_grant",
                    color="Source",
                    title="Historical OMPF Allocation (FIR Actuals & 2025–2026 MoF)",
                    color_discrete_map={"FIR Actual": OFA_BLUEWOOD, "MoF Allocation": OFA_CRIMSON},
                )
                apply_ofa_chart_layout(
                    fig3,
                    yaxis_title="Grant Amount ($)",
                    xaxis_title="Year",
                    yaxis_tickformat="$,.0f",
                    legend_title=None,
                    legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="right", x=1.0),
                    margin=dict(l=85, r=40, t=75, b=50),
                )
                fig3.update_xaxes(dtick=2)
                st.plotly_chart(fig3, use_container_width=True, config=make_chart_config("OMPF_Grant_History"))

        with c2:
            dep_src = muni_df[muni_df["total_revenue"].fillna(0) > 0]
            dep_df = dep_src[["year", "ompf_dependency"]].dropna().copy()
            if not dep_df.empty:
                dep_end = int(dep_df["year"].max())
                dep_df["OMPF Share (%)"] = dep_df["ompf_dependency"] * 100
                fig4 = px.line(
                    dep_df,
                    x="year",
                    y="OMPF Share (%)",
                    title=f"OMPF Share of Total Municipal Revenue (to {dep_end} FIR)",
                    color_discrete_sequence=[OFA_BLUEWOOD],
                )
                fig4.update_traces(line=dict(width=2.8))
                apply_ofa_chart_layout(
                    fig4,
                    yaxis_title="OMPF Share of Revenue (%)",
                    xaxis_title="Year",
                    margin=dict(l=65, r=40, t=75, b=50),
                )
                st.plotly_chart(fig4, use_container_width=True, config=make_chart_config("OMPF_Revenue_Share"))

        # 4-Scenario Comparison Bar Chart (Muted context -> Pickled Bluewood -> OFA Crimson spotlight)
        st.markdown("#### 💰 OMPF Funding Scenarios: Status Quo to OFA's \\$1.0B + 50% RCG Ask")

        scenario_data = pd.DataFrame([
            {"Scenario": f"Current ({ompf_source_tag})", "OMPF Amount": ompf_grant},
            {"Scenario": "$1.0B (Current Formula)", "OMPF Amount": scenario_grant_unfettered},
            {"Scenario": "$1.0B (Rural Gate)", "OMPF Amount": scenario_grant_gated},
            {"Scenario": "$1.0B + 50% RCG (OFA Ask)", "OMPF Amount": scenario_grant_rcg50},
        ])

        bar_colors = [OFA_SLATE_MUTED, OFA_SLATE_LIGHT, OFA_BLUEWOOD, OFA_CRIMSON]
        max_bar = float(scenario_data["OMPF Amount"].max())
        fig5 = go.Figure(data=[
            go.Bar(
                x=scenario_data["Scenario"],
                y=scenario_data["OMPF Amount"],
                marker_color=bar_colors,
                width=0.56,
                text=[fmt_dollar_axis(v) for v in scenario_data["OMPF Amount"]],
                textposition="outside",
                textfont=dict(size=12, color=OFA_TEXT_DARK, family="Arial, Helvetica, sans-serif"),
            )
        ])
        if muni_eligible and scenario_grant_rcg50 > 0:
            fig5_title = f"50% Rural Communities Grant Delivers {fmt_dollar_axis(scenario_grant_rcg50)} Annually to {selected_name}"
        elif muni_eligible:
            fig5_title = f"{selected_name} Receives Unconditional Provincial Support Outside the Standard OMPF Formula"
        else:
            fig5_title = "Rural-Targeted OMPF Redirects Urban Grants Strictly to Rural & Northern Communities"
        apply_ofa_chart_layout(
            fig5,
            title=fig5_title,
            yaxis_title="Annual OMPF Allocation ($)",
            showlegend=False,
            height=410,
            margin=dict(l=85, r=45, t=70, b=50),
        )
        if max_bar > 0:
            fig5.update_yaxes(tickformat="$,.0f", range=[0, max_bar * 1.18])
        else:
            fig5.update_yaxes(range=[0, 100_000], tickvals=[0], ticktext=["$0"])
        st.plotly_chart(fig5, use_container_width=True, config=make_chart_config("OMPF_Scenario_Comparison"))

        # Compact Net-Score Bridge (eliminates mental math between New OMPF and Farm Tax Shift)
        if muni_eligible and (ompf_grant > 0 or scenario_grant_rcg50 > 0 or redistribution_amount > 0):
            net_color = "#1B5E20" if net_position_rcg50 >= 0 else OFA_CRIMSON
            net_label = "Net Annual Fiscal Surplus" if net_position_rcg50 >= 0 else "Remaining Annual Gap"
            st.markdown(
                f"""
                <div class="ofa-bridge-strip">
                    <div class="ofa-bridge-item">
                        <div class="ofa-bridge-label">New OMPF ($1.0B + 50% RCG)</div>
                        <div class="ofa-bridge-val">{fmt_signed_dollar(additional_ompf_rcg50)} / yr</div>
                    </div>
                    <div class="ofa-bridge-item">
                        <div class="ofa-bridge-label">0.15 Farm Tax Relief</div>
                        <div class="ofa-bridge-val">{fmt_signed_dollar(-redistribution_amount)} / yr</div>
                    </div>
                    <div class="ofa-bridge-item">
                        <div class="ofa-bridge-label">{net_label}</div>
                        <div class="ofa-bridge-val" style="color: {net_color};">{fmt_signed_dollar(net_position_rcg50)} / yr</div>
                    </div>
                </div>
                """,
                unsafe_allow_html=True,
            )

        # Component Breakdown Table for Selected Municipality
        st.markdown(f"#### 🧩 50% RCG Component Breakdown — {selected_name}")
        if muni_eligible:
            comp_df = pd.DataFrame([
                {
                    "OMPF Component": "Base Rural Communities Grant (+ Min. Top-Up)",
                    f"{ompf_source_tag} Est.": rcg_base_est_26,
                    "$1.0B + 50% RCG": rcg50_base_grant,
                    "Annual Change": rcg50_base_grant - rcg_base_est_26,
                },
                {
                    "OMPF Component": "Broadened FAM Farmland Enhancement (50%+)",
                    f"{ompf_source_tag} Est.": rcg_fam_est_26,
                    "$1.0B + 50% RCG": rcg50_fam_grant,
                    "Annual Change": rcg50_fam_grant - rcg_fam_est_26,
                },
                {
                    "OMPF Component": "Non-RCG Core Grants (NCG, Rural AEG, NRFCG, TA)",
                    f"{ompf_source_tag} Est.": non_rcg_est_26,
                    "$1.0B + 50% RCG": rcg50_non_rcg_grant,
                    "Annual Change": rcg50_non_rcg_grant - non_rcg_est_26,
                },
                {
                    "OMPF Component": "Total Municipal OMPF Allocation",
                    f"{ompf_source_tag} Est.": ompf_grant,
                    "$1.0B + 50% RCG": scenario_grant_rcg50,
                    "Annual Change": additional_ompf_rcg50,
                },
            ])
        else:
            comp_df = pd.DataFrame([
                {
                    "OMPF Component": "Rural Communities Grant (Base + Broadened FAM)",
                    f"{ompf_source_tag} Est.": 0.0,
                    "$1.0B + 50% RCG": 0.0,
                    "Annual Change": 0.0,
                },
                {
                    "OMPF Component": "Non-RCG Grants (Urban AEG / Transitional)",
                    f"{ompf_source_tag} Est.": ompf_grant,
                    "$1.0B + 50% RCG": 0.0,
                    "Annual Change": -ompf_grant,
                },
                {
                    "OMPF Component": "Total Municipal OMPF Allocation (Urban Filtered)",
                    f"{ompf_source_tag} Est.": ompf_grant,
                    "$1.0B + 50% RCG": 0.0,
                    "Annual Change": -ompf_grant,
                },
            ])

        st.dataframe(
            comp_df.style.format({
                f"{ompf_source_tag} Est.": "${:,.0f}",
                "$1.0B + 50% RCG": "${:,.0f}",
                "Annual Change": fmt_signed_dollar,
            }),
            hide_index=True,
            use_container_width=True,
        )

        ta_note = (
            " *(Note: Official 2025→2026 MoF allocations confirm this municipality is Transitional-Assistance-Only at exact 80.0% in 2026, so its 2026 Base RCG is modeled at \\$0.)*"
            if muni_is_ta_only
            else ""
        )
        st.caption(
            f"**Methodology Transparency:** Because MoF publishes municipal OMPF totals and statutory formulas (2026 OMPF Technical Guide) rather than private municipal workbooks, "
            f"each municipality's 2026 RCG vs. Non-RCG baseline is reconstructed from official 2026 MoF rates (\\$318/HH NCG, \\$152/HH Base RCG, +\\$145/HH FAM, \\$100K min. top-up), "
            f"bounded by its verified 2026 MoF total and exact 80% Transitional-Assistance-Only check. Under OFA's 50% RCG ask (\\$500M RCG / \\$500M Non-RCG), "
            f"the FAM enhancement cliff drops from 70% to **50%+** with a **50% minimum RSCM floor** for agricultural townships (FAM ≥ 50%), yielding implied statutory rates of "
            f"**\\${prov_metrics['rcg50_implied_base_per_hh']:,.2f}/HH** Base RCG + up to **+\\${prov_metrics['rcg50_implied_fam_max_per_hh']:,.2f}/HH** FAM enhancement "
            f"(**\\${prov_metrics['rcg50_implied_max_per_hh']:,.2f}/HH** max) and a **+{prov_metrics['non_rcg_lift_pct']:.1f}%** lift on all Non-RCG grants.{ta_note}"
        )

# --- Section 5: Eligibility Details & Province-Wide 50% RCG Impact ---
with st.expander("🔍 Rural Eligibility Gate & Province-Wide 50% RCG Impact", expanded=False):
    st.markdown("#### Proposed 3-Gate Eligibility Model")
    st.markdown("""
    Under OFA's proposed OMPF guideline reform, a municipality must meet **at least one** of the following criteria to qualify for core OMPF grants:

    | Gate | Metric | Threshold | Source |
    |------|--------|-----------|--------|
    | 🏔️ Northern | Located in Northern Ontario | Northeast or Northwest district | Ministry of Finance |
    | 🏘️ RSCM | Rural and Small Community Measure | ≥ 25% | Statistics Canada |
    | 🌾 FAM | Farm Area Measure | > 5% | MPAC / Ontario Parcel |
    """)

    st.markdown(f"#### {selected_name} — Eligibility Breakdown")

    gate_data = pd.DataFrame([
        {"Gate": "🏔️ Northern Ontario", "Value": muni_region if muni_region else "Southern Ontario", "Threshold": "Northeast or Northwest", "Pass": "✅" if muni_region in ("Northeast", "Northwest") else "❌"},
        {"Gate": "🏘️ RSCM", "Value": f"{muni_rscm:.1%}", "Threshold": "≥ 25%", "Pass": "✅" if muni_rscm >= 0.25 else "❌"},
        {"Gate": "🌾 FAM", "Value": fam_display_str, "Threshold": "> 5%", "Pass": "✅" if muni_fam > 0.05 else "❌"},
    ])
    st.dataframe(gate_data, hide_index=True, use_container_width=True)

    if muni_eligible:
        st.success(f"**Result:** {selected_name} **passes** the 3-Gate eligibility test and qualifies for core OMPF funding under OFA's reform.")
    else:
        st.error(f"**Result:** {selected_name} **fails** all three gates based on published MoF metrics and is classified as urban.")

    st.markdown("---")
    st.markdown("#### Province-Wide Impact: Proportional Rural Gate vs. \\$1.0B + 50% RCG (2026 MoF Baseline)")

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Eligible Rural/North Munis", ELIGIBLE_MUNI_COUNT)
    m2.metric("Urban Leakage Redirected", f"${URBAN_LEAKAGE_OMPF/1e6:,.1f}M", delta=f"{FILTERED_URBAN_WITH_GRANT_COUNT} urban centres")
    m3.metric(
        "Full Farm Shift Coverage",
        f"{prov_metrics['rcg50_full_cov_pct']:.1f}%",
        delta=f"+{prov_metrics['rcg50_full_cov_pct'] - prov_metrics['gated_full_cov_pct']:.1f} pts vs proportional",
    )
    m4.metric(
        "Eligible Losers vs. 2026",
        f"{prov_metrics['rcg50_losers_count']}",
        delta=f"+${prov_metrics['north_new_rcg50']/1e6:,.1f}M to North",
    )

    disp_arch = arch_summary_df.rename(columns={
        "Municipal Group": "Group",
        "Municipalities": "Munis",
        "Farm Tax Relief (0.15)": "0.15 Relief",
        "New OMPF ($1B Rural Gate)": "New: Rural Gate",
        "New OMPF ($1B + 50% RCG)": "New: 50% RCG",
        "Total OMPF ($1B + 50% RCG)": "Total: 50% RCG",
        "Shortfalls (Rural Gate)": "Gaps: Gate",
        "Shortfalls (50% RCG)": "Gaps: 50% RCG",
    }).copy()
    st.dataframe(
        disp_arch.style.format({
            "Munis": "{:,d}",
            "2026 OMPF": "${:,.0f}",
            "0.15 Relief": "${:,.0f}",
            "New: Rural Gate": fmt_signed_dollar,
            "New: 50% RCG": fmt_signed_dollar,
            "Total: 50% RCG": "${:,.0f}",
            "Gaps: Gate": "{:,d}",
            "Gaps: 50% RCG": "{:,d}",
        }),
        hide_index=True,
        use_container_width=True,
    )
    st.caption(
        f"Exact pool conservation verified: \\$500M Rural Communities Grant (\\${prov_metrics['rcg50_base_total']/1e6:,.1f}M Base RCG + "
        f"\\${prov_metrics['rcg50_fam_total']/1e6:,.1f}M Broadened FAM Enhancement) + \\$500M Non-RCG Core Pool = **\\$1.0 billion** across "
        f"{ELIGIBLE_MUNI_COUNT} eligible rural & northern municipalities. Full farm tax shift coverage rises from "
        f"{prov_metrics['gated_full_cov_n']}/{prov_metrics['n_shift_elig']} ({prov_metrics['gated_full_cov_pct']:.1f}%, \\${prov_metrics['gated_shortfall_gap']/1e6:,.1f}M gap) "
        f"to **{prov_metrics['rcg50_full_cov_n']}/{prov_metrics['n_shift_elig']} ({prov_metrics['rcg50_full_cov_pct']:.1f}%, \\${prov_metrics['rcg50_shortfall_gap']/1e6:,.1f}M gap; "
        f"{prov_metrics['rcg50_dollar_cov_pct']:.1f}% of rural farm tax shift dollars covered)**."
    )

global_footer()
