"""
ROMA 2027 Conference Briefing & PDF Report Generator
====================================================
Generates an executive, OFA-branded 2-page PDF briefing for any Ontario
municipality selected at the ROMA 2027 conference booth.

Styled strictly to the official OFA Brand Identity Guidelines (2025-26):
  - OFA Crimson (#D7182A), Pickled Bluewood (#334B58),
    Tulip Tree (#ECA842), Champagne (#EDE6DE)

Includes:
- Fair Farm Tax redistribution analysis (0.15 maximum ratio target)
- OMPF $1.0 Billion Restoration: Current Formula, Rural-Targeted Gate,
  and OFA's Full 2027 Ask (50% Rural Communities Grant = $500M with
  Broadened Farm Area Measure enhancement & softened RSCM proration)
- Selected municipality 50% RCG component breakdown
- Net Fiscal Position bottom line
- Historical FIR tax & grant metrics
- Lead capture logging & SMTP/mailto delivery
"""

from __future__ import annotations

import csv
import datetime
from email.mime.application import MIMEApplication
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
import os
from pathlib import Path
import smtplib
import urllib.parse
from typing import Optional, Dict, Any, Tuple

try:
    from fpdf import FPDF
    HAS_FPDF = True
except ImportError:
    HAS_FPDF = False
    FPDF = object
import pandas as pd


# Official OFA Brand Guide 2025-26 Palette
OFA_CRIMSON    = (215, 24, 42)     # #D7182A - Primary focal brand red
OFA_VALENCIA   = (220, 73, 73)     # #DC4949 - Secondary red
OFA_BLUEWOOD   = (51, 75, 88)      # #334B58 - Authoritative dark slate/blue
OFA_TULIP      = (236, 168, 66)    # #ECA842 - Warm gold highlight accent
OFA_CHAMPAGNE  = (237, 230, 222)   # #EDE6DE - Soft brand callout background
OFA_TINT_BG    = (249, 247, 244)   # Ultra-soft warm tint
OFA_CRIMSON_BG = (253, 241, 242)   # Soft highlight tint for focal 50% RCG row
TEXT_DARK      = (30, 41, 59)      # Dark slate charcoal for crisp readability
TEXT_MUTED     = (100, 116, 139)   # Neutral slate gray
LINE_GREY      = (216, 212, 206)   # Warm subtle border
ROW_ALT_GREY   = (248, 248, 247)   # Alternating table row fill
BADGE_PASS     = (46, 125, 50)     # Universal accessible pass green
BADGE_FAIL     = (215, 24, 42)     # OFA Crimson fail/not-met badge
SLATE_CONTEXT  = (148, 163, 184)   # Muted gray context bar/card


def _clean_str(text: Any) -> str:
    """Sanitize strings for FPDF Helvetica (Latin-1 safe, no unhandled unicode)."""
    if text is None:
        return ""
    s = str(text)
    replacements = {
        "—": "-",
        "–": "-",
        "“": '"',
        "”": '"',
        "‘": "'",
        "’": "'",
        "•": "*",
        "·": "-",
        "≥": ">=",
        "≤": "<=",
        "±": "+/-",
        "…": "...",
        "×": "x",
        "→": "->",
        "\u202f": " ",
        "\xa0": " ",
    }
    for k, v in replacements.items():
        s = s.replace(k, v)
    clean = []
    for char in s:
        try:
            char.encode("latin-1")
            clean.append(char)
        except UnicodeEncodeError:
            clean.append(" ")
    return "".join(clean)


def _num(data: Dict[str, Any], key: str, default: float = 0.0) -> float:
    """Safely extract a numeric value from payload without clobbering legitimate 0.0 values."""
    val = data.get(key)
    return default if val is None else float(val)


def _fmt_signed(v: float) -> str:
    val = float(v or 0.0)
    if abs(val) < 0.5:
        return "$0"
    return f"+${val:,.0f}" if val > 0 else f"-${abs(val):,.0f}"


def _fmt_hh_month(v: float, unit: str = "/mo", signed: bool = False) -> str:
    """Format monthly residential impact cleanly (never print +$0.00/mo or +<$0.01/mo)."""
    val = float(v or 0.0)
    if 0.0 < val < 0.005:
        return f"<$0.01{unit}"
    prefix = "+" if (signed and val > 0) else ""
    return f"{prefix}${val:,.2f}{unit}"


def _fmt_signed_compact(v: float) -> str:
    val = float(v or 0.0)
    if abs(val) < 0.5:
        return "$0"
    sign = "+" if val > 0 else "-"
    av = abs(val)
    if av >= 1_000_000_000:
        return f"{sign}${av/1e9:,.2f}B"
    if av >= 1_000_000:
        return f"{sign}${av/1e6:,.2f}M"
    return f"{sign}${av:,.0f}"


class ROMABriefingPDF(FPDF):
    """Custom 2-page OFA ROMA 2027 briefing PDF styled to OFA Brand Guide 2025-26."""

    def __init__(self, muni_name: str, county: str, fir_max_year: int = 2025):
        super().__init__(orientation="P", unit="mm", format="A4")
        self.muni_name = _clean_str(muni_name)
        self.county = _clean_str(county)
        self.fir_max_year = fir_max_year
        self.set_auto_page_break(auto=False)  # Precise manual 2-page control
        self.set_margins(12, 12, 12)

    def _fit_font_size(self, text: str, max_w: float, style: str, base_pt: float, min_pt: float = 5.5) -> float:
        """Shrink font size gently if needed so no KPI label or title ever overflows a card."""
        pt = base_pt
        while pt > min_pt:
            self.set_font("Helvetica", style, pt)
            if self.get_string_width(text) <= max_w:
                return pt
            pt -= 0.4
        return min_pt

    def header(self):
        # Top banner in OFA Pickled Bluewood with OFA Crimson bottom keyline
        self.set_fill_color(*OFA_BLUEWOOD)
        self.rect(0, 0, 210, 7.6, "F")
        self.set_fill_color(*OFA_CRIMSON)
        self.rect(0, 7.6, 210, 1.0, "F")

        self.set_font("Helvetica", "B", 7)
        self.set_text_color(255, 255, 255)
        self.set_xy(12, 1.5)
        self.cell(96, 4.8, "ONTARIO FEDERATION OF AGRICULTURE  |  ROMA 2027 CONFERENCE BRIEFING")
        self.set_xy(108, 1.5)
        self.cell(90, 4.8, "FAIR FARM TAXES & FULLY FUNDED MUNICIPALITIES", align="R")

    def footer(self):
        self.set_y(-9.5)
        self.set_draw_color(*LINE_GREY)
        self.set_line_width(0.2)
        self.line(12, 287.2, 198, 287.2)
        self.set_font("Helvetica", "", 6.8)
        self.set_text_color(*TEXT_MUTED)
        self.cell(
            0,
            6,
            f"Page {self.page_no()}/{{nb}}  |  OFA Farm Finance & Policy Research  |  Sources: MMAH FIR (2010-{self.fir_max_year}) & Official 2025-2026 MoF OMPF ($600M)",
            align="C",
        )

    def draw_badge_cell(self, w: float, h: float, text: str, is_pass: bool):
        """Draw an executive colored pill badge inside a table cell without corrupting cursor."""
        x = self.get_x()
        y = self.get_y()
        self.cell(w, h, "", border=1, fill=True)

        pill_w = w - 10
        pill_h = h - 2.6
        pill_x = x + 5
        pill_y = y + 1.3

        fill_color = BADGE_PASS if is_pass else BADGE_FAIL
        self.set_fill_color(*fill_color)
        self.rect(pill_x, pill_y, pill_w, pill_h, "F")

        self.set_font("Helvetica", "B", 6.8)
        self.set_text_color(255, 255, 255)
        self.set_xy(pill_x, pill_y + 0.4)
        self.cell(pill_w, pill_h - 0.8, text, align="C")

        self.set_xy(x + w, y)

    def draw_kpi_card(
        self,
        x: float,
        y: float,
        w: float,
        h: float,
        title: str,
        main_value: str,
        subtitle: str,
        caption: str = "",
        accent_color: tuple = OFA_BLUEWOOD,
        bg_color: tuple = (255, 255, 255),
        value_color: tuple = OFA_BLUEWOOD,
    ):
        """Draw a structured KPI scorecard container with auto-fit text protection."""
        self.set_fill_color(*bg_color)
        self.set_draw_color(*LINE_GREY)
        self.set_line_width(0.3)
        self.rect(x, y, w, h, "DF")

        # Top accent stripe
        self.set_fill_color(*accent_color)
        self.rect(x, y, w, 2.4, "F")

        inner_w = w - 4.0

        # Title
        t_clean = _clean_str(title.upper())
        t_pt = self._fit_font_size(t_clean, inner_w, "B", 6.4, 5.2)
        self.set_font("Helvetica", "B", t_pt)
        self.set_text_color(*TEXT_MUTED)
        self.set_xy(x + 2.0, y + 3.8)
        self.cell(inner_w, 3.8, t_clean, align="L")

        # Main Value
        v_clean = _clean_str(main_value)
        v_pt = self._fit_font_size(v_clean, inner_w, "B", 11.8, 8.2)
        self.set_font("Helvetica", "B", v_pt)
        self.set_text_color(*value_color)
        self.set_xy(x + 2.0, y + 8.6)
        self.cell(inner_w, 6.5, v_clean, align="L")

        # Subtitle
        s_clean = _clean_str(subtitle)
        s_pt = self._fit_font_size(s_clean, inner_w, "B", 6.8, 5.4)
        self.set_font("Helvetica", "B", s_pt)
        self.set_text_color(*TEXT_DARK)
        self.set_xy(x + 2.0, y + 16.2)
        self.cell(inner_w, 3.8, s_clean, align="L")

        # Caption
        if caption:
            c_clean = _clean_str(caption)
            c_pt = self._fit_font_size(c_clean, inner_w, "", 6.2, 5.0)
            self.set_font("Helvetica", "", c_pt)
            self.set_text_color(*TEXT_MUTED)
            self.set_xy(x + 2.0, y + 20.8)
            self.cell(inner_w, 3.5, c_clean, align="L")


def generate_roma_pdf(data: Dict[str, Any]) -> bytes:
    """
    Generate an executive 2-page PDF report for the given municipality data dictionary.
    Returns the PDF as raw bytes.
    """
    muni_name = _clean_str(data.get("municipality_name", "Municipality"))
    county = _clean_str(data.get("county", ""))
    type_desc = _clean_str(data.get("type_desc", "Rural Municipality"))
    sgc_code = _clean_str(data.get("sgc_code", ""))
    fir_code = _clean_str(data.get("fir_code", ""))
    latest_year = data.get("latest_year", 2025)
    fir_max_year = data.get("fir_max_year", max(int(latest_year), 2025))

    if not HAS_FPDF:
        raise ImportError("fpdf2 is required for PDF generation. Please restart the app or install fpdf2.")

    pdf = ROMABriefingPDF(muni_name=muni_name, county=county, fir_max_year=fir_max_year)
    pdf.alias_nb_pages()

    # Extract fiscal metrics (backward-compatible fallbacks if older payload passed)
    muni_eligible = bool(data.get("muni_eligible", True))
    is_below = bool(data.get("is_below_or_equal", False))
    cur_ratio = _num(data, "current_ratio", 0.0)
    redist = _num(data, "redistribution_amount", 0.0)
    hh_month = _num(data, "res_increase_month", 0.0)

    cur_ompf = _num(data, "ompf_grant", 0.0)
    ompf_2025_val = data.get("ompf_2025")
    ompf_2025 = float(ompf_2025_val) if ompf_2025_val is not None else None
    unfet_grant = _num(data, "scenario_grant_unfettered", 0.0)
    unfettered_add = _num(data, "additional_ompf_unfettered", 0.0)
    if abs(unfettered_add) < 0.5:
        unfettered_add = 0.0

    gated_grant = _num(data, "scenario_grant_gated", 0.0)
    add_gated = _num(data, "additional_ompf_gated", 0.0)
    if abs(add_gated) < 0.5:
        add_gated = 0.0
    bonus_gated = _num(data, "bonus_gated", 0.0)

    # New Scenario C: $1.0B Rural-Targeted + 50% RCG ($500M) + Broadened FAM
    rcg50_grant = _num(data, "scenario_grant_rcg50", gated_grant)
    add_rcg50 = _num(data, "additional_ompf_rcg50", add_gated)
    if abs(add_rcg50) < 0.5:
        add_rcg50 = 0.0
    bonus_rcg50_vs_gated = _num(
        data, "bonus_rcg50_vs_gated", add_rcg50 - add_gated if muni_eligible else 0.0
    )
    net_pos_gated = _num(data, "net_position_gated", add_gated - redist if muni_eligible else 0.0)
    net_pos_rcg50 = _num(data, "net_position_rcg50", _num(data, "net_position", 0.0))
    if abs(net_pos_rcg50) < 0.5:
        net_pos_rcg50 = 0.0

    # Component breakdown (2026 Est. vs. 50% RCG Scenario)
    rcg_base_26 = _num(data, "rcg_base_est_26", 0.0)
    rcg_fam_26 = _num(data, "rcg_fam_est_26", 0.0)
    non_rcg_26 = _num(data, "non_rcg_est_26", cur_ompf if muni_eligible else 0.0)
    rcg50_base = _num(data, "rcg50_base_grant", 0.0)
    rcg50_fam = _num(data, "rcg50_fam_grant", 0.0)
    rcg50_non_rcg = _num(data, "rcg50_non_rcg_grant", rcg50_grant if muni_eligible else 0.0)

    ompf_tag = _clean_str(data.get("ompf_source_tag", "2026 MoF"))
    ompf_yr = int(data.get("ompf_data_year", 2026))
    leakage_val = _num(data, "urban_leakage", 57_744_620.0)
    tot_cur_ompf = _num(data, "total_current_ompf", 597_551_660.0)
    urb_cnt = int(data["filtered_urban_with_grant_count"]) if data.get("filtered_urban_with_grant_count") is not None else 28
    rcg50_cov_pct = _num(data, "rcg50_full_cov_pct", 95.3)
    north_new_m = _num(data, "north_new_rcg50", 127_124_289.0) / 1e6
    north_lift_pct = _num(data, "north_lift_pct", 49.1)
    non_rcg_lift_pct = _num(data, "non_rcg_lift_pct", 38.6)
    tot_relief_all_m = _num(data, "total_relief_all", 96_495_675.0) / 1e6
    tot_relief_elig_m = _num(data, "total_relief_elig", 90_526_823.0) / 1e6
    new_rural_m = _num(data, "new_rural_ompf_total", 460_192_960.0) / 1e6
    shift_mult = (new_rural_m / tot_relief_elig_m) if tot_relief_elig_m > 0 else 5.1
    is_zero_ompf_elig = bool(muni_eligible and cur_ompf <= 0.0 and rcg50_grant <= 0.0)

    # =========================================================================
    # PAGE 1: EXECUTIVE BRIEFING & KEY FISCAL METRICS
    # =========================================================================
    pdf.add_page()

    # Logo (respecting OFA Brand Guide 2025-26 clear space above divider line)
    logo_path = Path(__file__).resolve().parent / "data" / "OFA_logo.png"
    if not logo_path.exists():
        root_logo = Path(__file__).resolve().parent.parent / "app" / "data" / "OFA_logo.png"
        if root_logo.exists():
            logo_path = root_logo

    if logo_path.exists():
        try:
            pdf.image(str(logo_path), x=12, y=10.5, w=30)
        except Exception:
            pass

    # Title Header Block
    pdf.set_xy(48, 11.8)
    pdf.set_font("Helvetica", "B", 14.2)
    pdf.set_text_color(*OFA_BLUEWOOD)
    pdf.cell(150, 6.2, "Fair Farm Taxes & Fully Funded Municipalities")

    pdf.set_xy(48, 19.0)
    sub_title = f"Fiscal Briefing for {muni_name}"
    st_pt = pdf._fit_font_size(sub_title, 150, "B", 11.2, 8.5)
    pdf.set_font("Helvetica", "B", st_pt)
    pdf.set_text_color(*OFA_CRIMSON)
    pdf.cell(150, 5.2, sub_title)

    pdf.set_xy(48, 25.2)
    meta_txt = _clean_str(
        f"{type_desc}  |  County: {county or 'N/A'}  |  SGC: {sgc_code}  |  FIR: {fir_code}  |  Latest FIR: {latest_year}  |  OMPF: {ompf_yr}"
    )
    mt_pt = pdf._fit_font_size(meta_txt, 150, "", 7.3, 6.0)
    pdf.set_font("Helvetica", "", mt_pt)
    pdf.set_text_color(*TEXT_MUTED)
    pdf.cell(150, 4.2, meta_txt)

    # Divider bar (OFA Crimson, with clean clear space below logo)
    pdf.set_draw_color(*OFA_CRIMSON)
    pdf.set_line_width(0.45)
    pdf.line(12, 33.2, 198, 33.2)

    # -------------------------------------------------------------------------
    # Executive Summary Callout Box (OFA Champagne + Crimson Accent)
    # -------------------------------------------------------------------------
    callout_y = 36.2
    callout_h = 23.0
    pdf.set_fill_color(*OFA_CHAMPAGNE)
    pdf.set_draw_color(*LINE_GREY)
    pdf.set_line_width(0.3)
    pdf.rect(12, callout_y, 186, callout_h, "DF")
    pdf.set_fill_color(*OFA_CRIMSON)
    pdf.rect(12, callout_y, 3.0, callout_h, "F")

    pdf.set_xy(17.5, callout_y + 2.2)
    pdf.set_font("Helvetica", "B", 7.8)
    pdf.set_text_color(*OFA_BLUEWOOD)
    pdf.cell(177, 4.0, "EXECUTIVE SUMMARY - FISCAL BOTTOM LINE UNDER OFA'S 2027 ASK ($1.0B OMPF + 50% RCG)")

    if is_zero_ompf_elig:
        summary_body = (
            f"{muni_name} qualifies under OFA's Northern Ontario gate and currently carries a $0 allocation on the "
            f"standard {ompf_tag} OMPF schedule (receiving provincial unconditional support outside the standard OMPF "
            f"formula) with $0 local farm tax shift. Across Ontario, OFA's $1.0B Rural-Targeted OMPF (50% RCG) "
            f"delivers +${north_new_m:,.1f}M/year in new unconditional funding to Northern Ontario."
        )
    elif muni_eligible and is_below:
        summary_body = (
            f"{muni_name} already meets OFA's 0.15 maximum farm tax ratio (current: {cur_ratio:.4f}). "
            f"Under OFA's 2027 ask - restoring OMPF to $1.0 billion targeted to rural and northern municipalities "
            f"with 50% ($500M) dedicated to the Rural Communities Grant - council receives +${add_rcg50:,.0f}/year "
            f"in NEW unconditional provincial funding with zero required local tax shift."
        )
    elif muni_eligible and redist == 0:
        summary_body = (
            f"{muni_name} has no taxable farmland class ($0 local farm tax shift). Under OFA's 2027 ask "
            f"($1.0 billion Rural-Targeted OMPF with 50% Rural Communities Grant), council receives "
            f"+${add_rcg50:,.0f}/year in NEW unconditional provincial funding (bringing total OMPF from "
            f"${cur_ompf:,.0f} to ${rcg50_grant:,.0f}/year) for local roads, bridges, and core services."
        )
    elif muni_eligible and net_pos_rcg50 >= 0:
        lift_note = ""
        if net_pos_gated < 0:
            lift_note = f" Expanding RCG to 50% flips a ${abs(net_pos_gated):,.0f} proportional shortfall into surplus."
        elif bonus_rcg50_vs_gated > 1000:
            lift_note = f" Expanding RCG to 50% adds +${bonus_rcg50_vs_gated:,.0f}/yr above proportional rural scaling."
        summary_body = (
            f"Under OFA's 2027 ask ($1.0B Rural-Targeted OMPF with 50% RCG & broadened FAM), {muni_name} gains "
            f"+${add_rcg50:,.0f}/year in new provincial funding - fully covering the ${redist:,.0f} farm tax shift "
            f"and delivering a NET FISCAL SURPLUS OF +${net_pos_rcg50:,.0f}/YEAR.{lift_note}"
        )
    elif muni_eligible:
        cov_pct = (add_rcg50 / redist * 100.0) if redist > 0 else 0.0
        gap = abs(net_pos_rcg50)
        imp_note = ""
        if add_rcg50 > add_gated + 1000:
            imp_note = f" (improving coverage by +${add_rcg50 - add_gated:,.0f}/yr vs. proportional rural scaling)"
        summary_body = (
            f"Under OFA's 2027 ask ($1.0B Rural-Targeted OMPF with 50% RCG & broadened FAM), {muni_name} gains "
            f"+${add_rcg50:,.0f}/year, covering {cov_pct:.0f}% of the ${redist:,.0f} farm tax shift{imp_note}. "
            f"Remaining balance: ${gap:,.0f}/year."
        )
    else:
        hh_txt = _fmt_hh_month(hh_month, "/mo") if redist > 0 else "$0.00/mo"
        summary_body = (
            f"{muni_name} does not meet rural, agricultural, or northern OMPF gating criteria (redirecting "
            f"${leakage_val/1e6:,.1f}M in urban leakage across {urb_cnt} urban centres to rural/northern Ontario). "
            f"Local farm tax relief under a 0.15 ratio is modeled at ${redist:,.0f} ({hh_txt} per household)."
        )

    pdf.set_xy(17.5, callout_y + 6.8)
    pdf.set_font("Helvetica", "", 7.4)
    pdf.set_text_color(*TEXT_DARK)
    pdf.multi_cell(177, 4.0, _clean_str(summary_body))

    # -------------------------------------------------------------------------
    # 4-Column KPI Scorecard (Exact 186mm span: 4 x 44.25mm + 3 x 3mm gaps)
    # -------------------------------------------------------------------------
    card_y = 62.5
    card_w = 44.25
    card_h = 27.5
    gap_w = 3.0

    # Card 1: Fair Farm Taxes
    val_c1 = f"${redist:,.0f}" if redist > 0 else ("Target Met" if is_below else "$0")
    sub_c1 = f"Home: {_fmt_hh_month(hh_month, '/mo', signed=True)}" if (redist > 0 and hh_month > 0) else f"Ratio: {cur_ratio:.4f}"
    cap_c1 = "0.15 max farm ratio"
    pdf.draw_kpi_card(
        12.0, card_y, card_w, card_h,
        "1. Fair Farm Taxes", val_c1, sub_c1, cap_c1,
        accent_color=OFA_BLUEWOOD, value_color=OFA_BLUEWOOD,
    )

    # Card 2: $1.0B Current Formula
    val_c2 = _fmt_signed(unfettered_add)
    sub_c2 = f"{ompf_tag}: ${cur_ompf:,.0f}"
    cap_c2 = "Status-quo $1.0B scale"
    pdf.draw_kpi_card(
        12.0 + (card_w + gap_w), card_y, card_w, card_h,
        "2. $1.0B Current Formula", val_c2, sub_c2, cap_c2,
        accent_color=SLATE_CONTEXT, value_color=OFA_BLUEWOOD,
    )

    # Card 3: $1.0B Rural-Gated (Proportional)
    val_c3 = _fmt_signed(add_gated) if muni_eligible else "$0 (Urban)"
    sub_c3 = f"Gate Bonus: {_fmt_signed_compact(bonus_gated)}" if muni_eligible else f"Current: ${cur_ompf:,.0f}"
    cap_c3 = f"Redirects ${leakage_val/1e6:,.1f}M urban"
    pdf.draw_kpi_card(
        12.0 + 2 * (card_w + gap_w), card_y, card_w, card_h,
        "3. $1.0B Rural Gate", val_c3, sub_c3, cap_c3,
        accent_color=OFA_TULIP, value_color=OFA_BLUEWOOD,
    )

    # Card 4: OFA 2027 Ask ($1.0B + 50% RCG) — Spotlight in OFA Crimson
    val_c4 = _fmt_signed(add_rcg50) if muni_eligible else "$0 (Urban)"
    sub_c4 = f"vs Gate: {_fmt_signed_compact(bonus_rcg50_vs_gated)}" if muni_eligible else "Rural/North Only"
    cap_c4 = "50% RCG ($500M) + FAM 50%+"
    pdf.draw_kpi_card(
        12.0 + 3 * (card_w + gap_w), card_y, card_w, card_h,
        "4. $1.0B + 50% RCG Ask", val_c4, sub_c4, cap_c4,
        accent_color=OFA_CRIMSON, bg_color=OFA_CRIMSON_BG, value_color=OFA_CRIMSON,
    )

    # -------------------------------------------------------------------------
    # Section: Rural OMPF 3-Gate Eligibility
    # -------------------------------------------------------------------------
    sec1_y = 94.0
    pdf.set_xy(12, sec1_y)
    pdf.set_font("Helvetica", "B", 9.2)
    pdf.set_text_color(*OFA_BLUEWOOD)
    pdf.cell(186, 4.8, "RURAL OMPF 3-GATE ELIGIBILITY ASSESSMENT")

    pdf.set_xy(12, sec1_y + 5.0)
    pdf.set_font("Helvetica", "", 7.1)
    pdf.set_text_color(*TEXT_MUTED)
    pdf.cell(
        186,
        3.8,
        "OFA recommends targeting core OMPF grants strictly to Northern Ontario and rural/agricultural communities, ending urban leakage.",
    )

    rscm = float(data.get("muni_rscm", 0.0) or 0.0)
    fam = float(data.get("muni_fam", 0.0) or 0.0)
    fam_is_na = bool(data.get("muni_fam_is_na", False))
    fam_is_exc = bool(data.get("muni_fam_is_exception", False))
    region = str(data.get("muni_region", "") or "")
    is_northern = region in ("Northeast", "Northwest")
    pass_rscm = rscm >= 0.25
    pass_fam = fam > 0.05
    if fam_is_exc:
        fam_val_txt = f"Est. {fam:.1%} (OFA Ag Exception)"
    elif fam_is_na and rscm < 0.25:
        fam_val_txt = "N/A (MoF omits when RSCM < 25%)"
    else:
        fam_val_txt = f"{fam:.1%}"

    tbl1_y = sec1_y + 10.2
    col_w1 = [50, 48, 52, 36]
    row_h1 = 6.5

    pdf.set_xy(12, tbl1_y)
    pdf.set_fill_color(*OFA_BLUEWOOD)
    pdf.set_text_color(255, 255, 255)
    pdf.set_font("Helvetica", "B", 7.3)
    for w, h in zip(col_w1, ["Eligibility Gate", "Threshold", "Municipal Value", "Result"]):
        pdf.cell(w, 6.2, h, border=1, fill=True, align="C")

    rows1 = [
        ("Northern Ontario", "Northeast or Northwest District", region or "Southern Ontario", "PASS" if is_northern else "NOT MET", is_northern),
        ("Rural & Small Community (RSCM)", "RSCM >= 25.0%", f"{rscm:.1%}", "PASS" if pass_rscm else "NOT MET", pass_rscm),
        ("Farm Area Measure (FAM)", "FAM > 5.0%", fam_val_txt, "PASS" if pass_fam else "NOT MET", pass_fam),
    ]

    curr_y = tbl1_y + 6.2
    for i, (g_name, thresh, val, res_txt, is_p) in enumerate(rows1):
        pdf.set_xy(12, curr_y)
        bg = ROW_ALT_GREY if i % 2 == 1 else (255, 255, 255)
        pdf.set_fill_color(*bg)
        pdf.set_font("Helvetica", "", 7.3)
        pdf.set_text_color(*TEXT_DARK)

        pdf.cell(col_w1[0], row_h1, _clean_str(g_name), border=1, fill=True, align="L")
        pdf.cell(col_w1[1], row_h1, _clean_str(thresh), border=1, fill=True, align="C")
        pdf.cell(col_w1[2], row_h1, _clean_str(val), border=1, fill=True, align="C")
        pdf.draw_badge_cell(col_w1[3], row_h1, res_txt, is_p)
        curr_y += row_h1

    # -------------------------------------------------------------------------
    # Section: Revenue-Neutral Farm Tax Redistribution Table
    # -------------------------------------------------------------------------
    sec2_y = curr_y + 5.5
    pdf.set_xy(12, sec2_y)
    pdf.set_font("Helvetica", "B", 9.2)
    pdf.set_text_color(*OFA_BLUEWOOD)
    pdf.cell(186, 4.8, "REVENUE-NEUTRAL TAX SHIFT BREAKDOWN (TARGET RATIO = 0.15)")

    pdf.set_xy(12, sec2_y + 5.0)
    pdf.set_font("Helvetica", "", 7.1)
    pdf.set_text_color(*TEXT_MUTED)
    pdf.cell(
        186,
        3.8,
        "Total municipal tax levy stays 100% constant. Lowering the farm ratio to 0.15 modestly rebalances levy across classes:",
    )

    cb = data.get("class_breakdown", {})
    res_imp = float(cb.get("Residential", 0.0) or 0.0)
    com_imp = float(cb.get("Commercial", 0.0) or 0.0)
    ind_imp = float(cb.get("Industrial", 0.0) or 0.0)
    oth_imp = float(cb.get("Other", 0.0) or 0.0)

    tbl2_y = sec2_y + 10.2
    col_w2 = [48, 42, 56, 40]
    row_h2 = 6.2

    pdf.set_xy(12, tbl2_y)
    pdf.set_fill_color(*OFA_BLUEWOOD)
    pdf.set_text_color(255, 255, 255)
    pdf.set_font("Helvetica", "B", 7.3)
    for w, h in zip(col_w2, ["Property Class", "Annual Levy Impact", "Context / Household Impact", "Share of Shift"]):
        pdf.cell(w, 6.2, h, border=1, fill=True, align="C")

    farm_ctx = (
        f"Ratio drops from {cur_ratio:.4f} to 0.1500"
        if redist > 0
        else (f"Already at {cur_ratio:.4f} (<= 0.1500)" if is_below else "No taxable farmland class")
    )
    shift_rows = [
        ("Residential", _fmt_signed(res_imp), _fmt_hh_month(hh_month, "/month per home", signed=True) if hh_month > 0 else "Minimal", f"{(res_imp/redist*100):.1f}%" if redist > 0 else "0%"),
        ("Commercial", _fmt_signed(com_imp), "Commercial rate adjustment", f"{(com_imp/redist*100):.1f}%" if redist > 0 else "0%"),
        ("Industrial", _fmt_signed(ind_imp), "Industrial rate adjustment", f"{(ind_imp/redist*100):.1f}%" if redist > 0 else "0%"),
        ("All Other Classes", _fmt_signed(oth_imp), "Pipelines, managed forest, etc.", f"{(oth_imp/redist*100):.1f}%" if redist > 0 else "0%"),
        ("Farmland Class (Relief)", f"-${redist:,.0f}" if redist > 0 else "$0", farm_ctx, "100% Farm Relief" if redist > 0 else "0%"),
    ]

    curr_y2 = tbl2_y + 6.2
    for i, (c_name, imp_txt, ctx_txt, pct_txt) in enumerate(shift_rows):
        pdf.set_xy(12, curr_y2)
        is_total = (i == len(shift_rows) - 1)
        bg = OFA_CHAMPAGNE if is_total else (ROW_ALT_GREY if i % 2 == 1 else (255, 255, 255))
        pdf.set_fill_color(*bg)
        f_style = "B" if is_total else ""
        pdf.set_font("Helvetica", f_style, 7.3)
        pdf.set_text_color(*(OFA_BLUEWOOD if is_total else TEXT_DARK))

        pdf.cell(col_w2[0], row_h2, _clean_str(c_name), border=1, fill=True, align="L")
        pdf.cell(col_w2[1], row_h2, _clean_str(imp_txt), border=1, fill=True, align="R")
        pdf.cell(col_w2[2], row_h2, _clean_str(ctx_txt), border=1, fill=True, align="C")
        pdf.cell(col_w2[3], row_h2, _clean_str(pct_txt), border=1, fill=True, align="C")
        curr_y2 += row_h2

    # -------------------------------------------------------------------------
    # Anchor Card at Bottom of Page 1: Local Discussion Takeaway + 50% RCG Note
    # -------------------------------------------------------------------------
    bot1_y = curr_y2 + 6.0
    bot1_h = 34.0
    pdf.set_fill_color(*OFA_TINT_BG)
    pdf.set_draw_color(*LINE_GREY)
    pdf.set_line_width(0.3)
    pdf.rect(12, bot1_y, 186, bot1_h, "DF")
    pdf.set_fill_color(*OFA_BLUEWOOD)
    pdf.rect(12, bot1_y, 3.0, bot1_h, "F")

    pdf.set_xy(18, bot1_y + 2.8)
    pdf.set_font("Helvetica", "B", 8.0)
    pdf.set_text_color(*OFA_BLUEWOOD)
    pdf.cell(176, 4.4, "KEY TAKEAWAY FOR COUNCIL & STAFF DELIBERATIONS")

    hh_txt_p1 = _fmt_hh_month(hh_month, "/month") if redist > 0 else "$0.00/month"
    if is_zero_ompf_elig:
        takeaway_p1 = (
            f"{muni_name} qualifies under OFA's Northern Ontario gate and has no taxable farmland class ($0 farm tax "
            f"shift). Because {muni_name} currently carries a $0 allocation on the standard {ompf_tag} OMPF schedule "
            f"(receiving separate Northern unconditional provincial support), OFA's $1.0B Rural-Targeted OMPF proposal "
            f"preserves its funding while investing +${north_new_m:,.1f}M/year across Northern Ontario municipalities."
        )
    elif is_below and muni_eligible:
        takeaway_p1 = (
            f"{muni_name} already meets OFA's 0.15 farmland tax ratio benchmark (current ratio: {cur_ratio:.4f}). "
            f"Under OFA's 2027 Budget ask - restoring OMPF to $1.0 billion targeted to rural/northern communities "
            f"with the Rural Communities Grant expanded from 31% ($187M) to 50% ($500M) via a broadened Farm Area "
            f"Measure (FAM 50%+, softened RSCM proration) - council gains +${add_rcg50:,.0f}/year in new unconditional "
            f"funding for rural roads, bridges, and core services."
        )
    elif is_below and not muni_eligible:
        takeaway_p1 = (
            f"{muni_name} already meets OFA's 0.15 farmland tax ratio benchmark (current ratio: {cur_ratio:.4f}). "
            f"Under OFA's Rural-Targeted OMPF reform, core provincial grants are concentrated on rural and northern "
            f"municipalities with smaller residential and commercial assessment bases."
        )
    elif muni_eligible and redist == 0:
        takeaway_p1 = (
            f"{muni_name} has no taxable farmland property class ($0 local farm tax shift). Under OFA's 2027 ask - "
            f"restoring OMPF to $1.0 billion targeted strictly to rural and northern communities with 50% ($500M) "
            f"dedicated to the Rural Communities Grant - council receives +${add_rcg50:,.0f}/year in new unconditional "
            f"provincial funding (total OMPF: ${rcg50_grant:,.0f}/year) for local roads, bridges, and core services."
        )
    elif muni_eligible and net_pos_rcg50 >= 0:
        takeaway_p1 = (
            f"Lowering the farm tax ratio to 0.15 restores fairness after farmland assessments climbed 259% since 2010 "
            f"(and farm taxes jumped +5.8% in 2025 alone). For {muni_name}, the pre-OMPF shift is {hh_txt_p1} "
            f"per average household. Pairing fair farm taxation with OFA's $1.0B Rural-Targeted OMPF (50% RCG + broadened "
            f"FAM enhancement) delivers +${add_rcg50:,.0f}/year in new provincial funding, generating a net fiscal surplus "
            f"of +${net_pos_rcg50:,.0f}/year for local infrastructure and taxpayer relief."
        )
    elif muni_eligible:
        cov_p1 = (add_rcg50 / redist) * 100.0 if redist > 0 else 0.0
        takeaway_p1 = (
            f"Lowering the farm tax ratio to 0.15 restores fairness after farmland assessments climbed 259% since 2010. "
            f"For {muni_name}, the pre-OMPF shift is {hh_txt_p1} per average household. OFA's $1.0B Rural-Targeted "
            f"OMPF with 50% RCG ($500M) and broadened FAM enhancement delivers +${add_rcg50:,.0f}/year ({cov_p1:.0f}% coverage), "
            f"substantially narrowing the gap relative to proportional scaling (+${add_gated:,.0f}/year) while lifting province-wide "
            f"full farm tax coverage to {rcg50_cov_pct:.1f}%."
        )
    else:
        takeaway_p1 = (
            f"Lowering the farm tax ratio to 0.15 restores fairness to agricultural producers following a 259% farmland "
            f"assessment rise since 2010. Across {muni_name}'s broader urban assessment base, the revenue-neutral shift "
            f"amounts to {hh_txt_p1} per average household, while OFA's $1.0B Rural-Targeted OMPF (50% RCG) "
            f"redirects ${leakage_val/1e6:,.1f}M in urban leakage strictly to qualifying rural and northern municipalities."
        )

    pdf.set_xy(18, bot1_y + 8.0)
    pdf.set_font("Helvetica", "", 7.3)
    pdf.set_text_color(*TEXT_DARK)
    pdf.multi_cell(176, 4.1, _clean_str(takeaway_p1))

    # Compact OFA 2027 Provincial Context Strip at base of Page 1 (generous padding -> zero border collision)
    ctx_y = bot1_y + bot1_h + 6.0
    ctx_h = 27.5
    pdf.set_fill_color(*OFA_CHAMPAGNE)
    pdf.set_draw_color(*LINE_GREY)
    pdf.set_line_width(0.25)
    pdf.rect(12, ctx_y, 186, ctx_h, "DF")
    pdf.set_xy(16, ctx_y + 2.8)
    pdf.set_font("Helvetica", "B", 7.3)
    pdf.set_text_color(*OFA_BLUEWOOD)
    pdf.cell(178, 4.0, "PROVINCE-WIDE CONTEXT: OFA 2027 ONTARIO PRE-BUDGET SUBMISSION")
    pdf.set_xy(16, ctx_y + 7.6)
    pdf.set_font("Helvetica", "", 6.9)
    pdf.set_text_color(*TEXT_DARK)
    pdf.multi_cell(
        178,
        4.0,
        _clean_str(
            f"Province-wide, lowering the max farm ratio to 0.15 delivers ${tot_relief_all_m:,.1f}M/yr in farm relief (${tot_relief_elig_m:,.1f}M across eligible rural/northern communities). "
            f"Restoring OMPF to $1.0B (matching 2005 launch purchasing power of $1.04B in 2026$) and expanding RCG to 50% ($500M) via a broadened "
            f"50%+ FAM enhancement delivers +${new_rural_m:,.1f}M/yr to rural/northern Ontario ({shift_mult:.1f}x the farm tax shift), fully covers {rcg50_cov_pct:.1f}% of affected "
            f"rural municipalities, and still provides +${north_new_m:,.1f}M/yr (+{north_lift_pct:.0f}%) in new funding to Northern Ontario with zero municipal losers."
        ),
    )

    # =========================================================================
    # PAGE 2: OMPF SCENARIOS, 50% RCG BREAKDOWN, HISTORICAL TRENDS & ADVOCACY
    # =========================================================================
    pdf.add_page()

    # Section 1: Provincial OMPF Scenario Comparison (4 Scenarios)
    p2_y1 = 11.5
    pdf.set_xy(12, p2_y1)
    pdf.set_font("Helvetica", "B", 11.0)
    pdf.set_text_color(*OFA_BLUEWOOD)
    pdf.cell(186, 5.2, "PROVINCIAL OMPF SCENARIO COMPARISON (4 MODELS)")

    pdf.set_xy(12, p2_y1 + 5.5)
    pdf.set_font("Helvetica", "", 7.1)
    pdf.set_text_color(*TEXT_MUTED)
    pdf.cell(186, 3.8, "Comparing municipal grant revenues from 2026 status quo through OFA's full 2027 $1.0B + 50% RCG recommendation:")

    pool_cur_txt = f"$600M (${tot_cur_ompf/1e6:,.1f}M LT/ST)" if ompf_yr == 2026 else f"${tot_cur_ompf/1e6:,.1f}M"

    tbl_scen_y = p2_y1 + 10.2
    p2_cols = [62, 46, 38, 40]
    row_h_scen = 6.4

    pdf.set_xy(12, tbl_scen_y)
    pdf.set_fill_color(*OFA_BLUEWOOD)
    pdf.set_text_color(255, 255, 255)
    pdf.set_font("Helvetica", "B", 7.2)
    for w, h in zip(p2_cols, ["Funding Model Scenario", "Province-Wide Pool", "Municipal Grant", "Change vs Current"]):
        pdf.cell(w, 6.2, h, border=1, fill=True, align="C")

    scen_rows = [
        (f"Baseline: Current {ompf_yr} Allocation", pool_cur_txt, f"${cur_ompf:,.0f}", "$0 (Baseline)", False),
        ("Scenario A: $1.0B Restored (Current Formula)", "$1.0 Billion", f"${unfet_grant:,.0f}", f"{_fmt_signed(unfettered_add)}/yr", False),
        ("Scenario B: $1.0B Rural-Targeted (Proportional)", "$1.0 Billion (Rural Gate)", f"${gated_grant:,.0f}", f"{_fmt_signed(add_gated)}/yr", False),
        ("Scenario C: $1.0B + 50% RCG (OFA 2027 Ask)", "$1.0B ($500M RCG / $500M Other)", f"${rcg50_grant:,.0f}", f"{_fmt_signed(add_rcg50)}/yr", True),
    ]

    curr_scen_y = tbl_scen_y + 6.2
    for i, (s_name, pool_txt, m_txt, chg_txt, is_hl) in enumerate(scen_rows):
        pdf.set_xy(12, curr_scen_y)
        bg = OFA_CRIMSON_BG if is_hl else (ROW_ALT_GREY if i % 2 == 1 else (255, 255, 255))
        pdf.set_fill_color(*bg)
        pdf.set_font("Helvetica", "B" if is_hl else "", 7.1)
        pdf.set_text_color(*(OFA_CRIMSON if is_hl else TEXT_DARK))

        pdf.cell(p2_cols[0], row_h_scen, _clean_str(s_name), border=1, fill=True, align="L")
        pdf.cell(p2_cols[1], row_h_scen, _clean_str(pool_txt), border=1, fill=True, align="C")
        pdf.cell(p2_cols[2], row_h_scen, _clean_str(m_txt), border=1, fill=True, align="R")
        pdf.cell(p2_cols[3], row_h_scen, _clean_str(chg_txt), border=1, fill=True, align="R")
        curr_scen_y += row_h_scen

    pdf.set_xy(12, curr_scen_y + 1.2)
    pdf.set_font("Helvetica", "I", 6.3)
    pdf.set_text_color(*TEXT_MUTED)
    pdf.multi_cell(
        186,
        3.3,
        _clean_str(
            f"*Rural Gate redirects ${leakage_val:,.0f} ({ompf_yr} MoF) from {urb_cnt} urban centres strictly to rural/northern Ontario. "
            f"Scenario C expands RCG from 31% ($187M) to 50% ($500M) using 2026 MoF Technical Guide statutory relative weights ($152 base / $145 FAM), "
            f"lowering the FAM cliff from 70% to 50%+ with a 50% minimum RSCM floor for agricultural townships (FAM >= 50%), while scaling Non-RCG core grants to $500M (+{non_rcg_lift_pct:.1f}%)."
        ),
    )

    # -------------------------------------------------------------------------
    # Section 2: 50% RCG Component Breakdown (Selected Municipality)
    # -------------------------------------------------------------------------
    sec_comp_y = max(pdf.get_y() + 5.0, curr_scen_y + 15.5)
    pdf.set_xy(12, sec_comp_y)
    comp_title = _clean_str(f"50% RURAL COMMUNITIES GRANT COMPONENT BREAKDOWN - {muni_name}")
    ct_pt = pdf._fit_font_size(comp_title, 186, "B", 9.2, 6.0)
    pdf.set_font("Helvetica", "B", ct_pt)
    pdf.set_text_color(*OFA_BLUEWOOD)
    pdf.cell(186, 4.6, comp_title)

    tbl_comp_y = sec_comp_y + 5.4
    c_cols = [78, 36, 36, 36]
    row_h_comp = 5.6

    pdf.set_xy(12, tbl_comp_y)
    pdf.set_fill_color(*OFA_BLUEWOOD)
    pdf.set_text_color(255, 255, 255)
    pdf.set_font("Helvetica", "B", 7.0)
    for w, h in zip(c_cols, ["OMPF Grant Component", f"{ompf_yr} Est. Baseline", "$1.0B + 50% RCG", "Annual Change"]):
        pdf.cell(w, 5.8, h, border=1, fill=True, align="C")

    if muni_eligible:
        comp_rows = [
            ("Base Rural Communities Grant (+ Min. Top-Up)", rcg_base_26, rcg50_base, rcg50_base - rcg_base_26, False),
            ("Broadened FAM Farmland Enhancement (50%+)", rcg_fam_26, rcg50_fam, rcg50_fam - rcg_fam_26, False),
            ("Non-RCG Core Grants (NCG, Rural AEG, NRFCG, TA)", non_rcg_26, rcg50_non_rcg, rcg50_non_rcg - non_rcg_26, False),
            ("Total Municipal OMPF Allocation", cur_ompf, rcg50_grant, add_rcg50, True),
        ]
    else:
        comp_rows = [
            ("Base Rural Communities Grant (+ Min. Top-Up)", 0.0, 0.0, 0.0, False),
            ("Broadened FAM Farmland Enhancement (50%+)", 0.0, 0.0, 0.0, False),
            ("Non-RCG Grants (Urban AEG / Transitional)", cur_ompf, 0.0, -cur_ompf, False),
            ("Total Municipal OMPF Allocation (Urban Filtered)", cur_ompf, 0.0, -cur_ompf, True),
        ]

    curr_comp_y = tbl_comp_y + 5.8
    for i, (cname, v26, v50, vchg, is_tot) in enumerate(comp_rows):
        pdf.set_xy(12, curr_comp_y)
        bg = OFA_CHAMPAGNE if is_tot else (ROW_ALT_GREY if i % 2 == 1 else (255, 255, 255))
        pdf.set_fill_color(*bg)
        pdf.set_font("Helvetica", "B" if is_tot else "", 7.0)
        pdf.set_text_color(*(OFA_BLUEWOOD if is_tot else TEXT_DARK))
        pdf.cell(c_cols[0], row_h_comp, _clean_str(cname), border=1, fill=True, align="L")
        pdf.cell(c_cols[1], row_h_comp, f"${v26:,.0f}", border=1, fill=True, align="R")
        pdf.cell(c_cols[2], row_h_comp, f"${v50:,.0f}", border=1, fill=True, align="R")
        pdf.cell(c_cols[3], row_h_comp, _fmt_signed(vchg), border=1, fill=True, align="R")
        curr_comp_y += row_h_comp

    # -------------------------------------------------------------------------
    # Section 3: Historical Assessment & Revenue Profile (Table)
    # -------------------------------------------------------------------------
    sec_hist_y = curr_comp_y + 7.5
    pdf.set_xy(12, sec_hist_y)
    pdf.set_font("Helvetica", "B", 9.2)
    pdf.set_text_color(*OFA_BLUEWOOD)
    pdf.cell(186, 4.6, "HISTORICAL ASSESSMENT & REVENUE PROFILE (MMAH FIR SCHEDULES 10 & 22)")

    hist_data = data.get("historical_trends", [])
    h_cols = [18, 34, 34, 24, 24, 30, 22]
    tbl_hist_y = sec_hist_y + 5.4

    pdf.set_xy(12, tbl_hist_y)
    pdf.set_fill_color(*OFA_BLUEWOOD)
    pdf.set_text_color(255, 255, 255)
    pdf.set_font("Helvetica", "B", 6.9)
    for w, h in zip(h_cols, ["Year", "Farmland CVA", "Residential CVA", "Farm Ratio", "Farm Levy %", "OMPF Grant", "OMPF % Rev"]):
        pdf.cell(w, 5.8, h, border=1, fill=True, align="C")

    curr_hist_y = tbl_hist_y + 5.8
    pdf.set_font("Helvetica", "", 6.9)
    pdf.set_text_color(*TEXT_DARK)
    row_h_hist = 5.4

    if hist_data:
        for idx, row in enumerate(hist_data[-7:]):
            pdf.set_xy(12, curr_hist_y)
            bg = ROW_ALT_GREY if idx % 2 == 1 else (255, 255, 255)
            pdf.set_fill_color(*bg)
            pdf.cell(h_cols[0], row_h_hist, str(row.get("year", "")), border=1, fill=True, align="C")
            pdf.cell(h_cols[1], row_h_hist, f"${row.get('farmland_cva', 0):,.0f}", border=1, fill=True, align="R")
            pdf.cell(h_cols[2], row_h_hist, f"${row.get('residential_cva', 0):,.0f}", border=1, fill=True, align="R")
            pdf.cell(h_cols[3], row_h_hist, f"{row.get('farmland_tax_ratio', 0):.4f}", border=1, fill=True, align="C")
            pdf.cell(h_cols[4], row_h_hist, f"{row.get('farmland_share_of_taxes', 0)*100:.1f}%", border=1, fill=True, align="C")
            pdf.cell(h_cols[5], row_h_hist, f"${row.get('ompf_grant', 0):,.0f}", border=1, fill=True, align="R")
            dep = row.get("ompf_dependency", 0)
            pdf.cell(h_cols[6], row_h_hist, f"{dep*100:.1f}%" if dep else "N/A", border=1, fill=True, align="C")
            curr_hist_y += row_h_hist
    else:
        pdf.set_xy(12, curr_hist_y)
        pdf.cell(186, 5.5, "No longitudinal historical FIR data recorded for this SGC code.", border=1, align="C")
        curr_hist_y += 5.5

    # Bridge note when official 2025/2026 MoF allocations extend beyond the latest filed FIR year
    if ompf_yr == 2026 and int(latest_year) < 2026:
        pdf.set_xy(12, curr_hist_y + 1.0)
        pdf.set_font("Helvetica", "I", 6.3)
        pdf.set_text_color(*TEXT_MUTED)
        if ompf_2025 is not None and int(latest_year) < 2025:
            bridge_note = (
                f"*FIR table shows filed returns through {latest_year}. Official MoF OMPF allocations: "
                f"2025 = ${ompf_2025:,.0f} ($550M envelope) | 2026 = ${cur_ompf:,.0f} ($600M envelope)."
            )
        else:
            bridge_note = (
                f"*FIR table shows filed returns through {latest_year}. Official 2026 MoF OMPF allocation = "
                f"${cur_ompf:,.0f} ($600M provincial envelope)."
            )
        pdf.cell(186, 3.6, _clean_str(bridge_note))
        curr_hist_y += 4.8

    # -------------------------------------------------------------------------
    # Section 4: Policy Advocacy Takeaways Card
    # -------------------------------------------------------------------------
    sec_pol_y = curr_hist_y + 7.5
    pol_box_h = 58.0
    pdf.set_fill_color(255, 255, 255)
    pdf.set_draw_color(*LINE_GREY)
    pdf.set_line_width(0.3)
    pdf.rect(12, sec_pol_y, 186, pol_box_h, "DF")
    pdf.set_fill_color(*OFA_CRIMSON)
    pdf.rect(12, sec_pol_y, 3.0, pol_box_h, "F")

    pdf.set_xy(18, sec_pol_y + 3.0)
    pdf.set_font("Helvetica", "B", 8.2)
    pdf.set_text_color(*OFA_BLUEWOOD)
    pdf.cell(176, 4.2, "STRATEGIC POLICY ADVOCACY TAKEAWAYS FOR MUNICIPAL COUNCILS")

    if is_zero_ompf_elig:
        synergy_desc = (
            f"{muni_name} qualifies under OFA's Northern Ontario gate and has $0 farm tax shift. Restoring OMPF to "
            f"$1.0B (50% RCG) invests +${north_new_m:,.1f}M/yr across Northern Ontario while safeguarding separate Northern funding."
        )
    elif muni_eligible and redist == 0:
        synergy_desc = (
            f"{muni_name} has no taxable farmland class ($0 local farm tax shift), so OFA's $1.0B Rural-Targeted OMPF "
            f"(50% RCG) delivers +${add_rcg50:,.0f}/yr in net new unconditional revenue directly to council's budget."
        )
    elif muni_eligible and net_pos_rcg50 >= 0:
        synergy_desc = (
            f"Pairing the 0.15 farm ratio with OFA's $1.0B Rural-Targeted OMPF (50% RCG) delivers +${add_rcg50:,.0f}/yr "
            f"to {muni_name} - fully covering local farm tax relief with a net surplus of +${net_pos_rcg50:,.0f}/yr."
        )
    elif muni_eligible:
        cov_pct = (add_rcg50 / redist) * 100.0 if redist > 0 else 0.0
        synergy_desc = (
            f"Pairing the 0.15 farm ratio with OFA's $1.0B Rural-Targeted OMPF (50% RCG) delivers +${add_rcg50:,.0f}/yr "
            f"to {muni_name} ({cov_pct:.0f}% coverage), while raising province-wide rural full coverage to {rcg50_cov_pct:.1f}%."
        )
    else:
        synergy_desc = (
            f"Restoring OMPF to $1.0B targeted strictly to rural/northern Ontario (50% RCG) protects finite farmland "
            f"while keeping local farm tax relief modest across broader urban residential and commercial tax bases."
        )

    points = [
        (
            "1. Fair Farm Property Taxation (0.15 Maximum Ratio):",
            f"Farmland assessments climbed 259% since 2010 and farm taxes rose another +5.8% in 2025 without adding municipal service demand. Amending s. 308.1 of the Municipal Act to cap farmland ratios at 0.15 delivers ${tot_relief_all_m:,.1f}M/yr in equitable farm relief.",
        ),
        (
            "2. Restore OMPF to $1.0 Billion & Expand Rural Communities Grant to 50% ($500M):",
            f"OMPF's 2005 launch ($656M) equals $1.04B in 2026 Ontario CPI dollars. Ending ${leakage_val/1e6:,.1f}M in urban leakage across {urb_cnt} cities and raising RCG from 31% ($187M) to 50% ($500M) with a broadened 50%+ FAM enhancement delivers +${new_rural_m:,.1f}M/yr to rural and northern communities.",
        ),
        (
            "3. Revenue-Positive Synergy for Local Councils:",
            synergy_desc,
        ),
    ]

    p_curr_y = sec_pol_y + 8.5
    for title, desc in points:
        pdf.set_xy(18, p_curr_y)
        pdf.set_font("Helvetica", "B", 7.3)
        pdf.set_text_color(*OFA_CRIMSON)
        pdf.cell(176, 3.8, _clean_str(title))

        pdf.set_xy(18, p_curr_y + 4.0)
        pdf.set_font("Helvetica", "", 7.0)
        pdf.set_text_color(*TEXT_DARK)
        pdf.multi_cell(176, 3.7, _clean_str(desc))
        p_curr_y += 15.6

    # -------------------------------------------------------------------------
    # Official OFA Contact Bar & Sign-Off Block (Anchored cleanly above footer)
    # -------------------------------------------------------------------------
    sign_y = max(sec_pol_y + pol_box_h + 7.5, 257.0)
    sign_h = 22.5
    pdf.set_fill_color(*OFA_CHAMPAGNE)
    pdf.set_draw_color(*LINE_GREY)
    pdf.set_line_width(0.3)
    pdf.rect(12, sign_y, 186, sign_h, "DF")
    pdf.set_fill_color(*OFA_CRIMSON)
    pdf.rect(12, sign_y, 186, 1.2, "F")

    pdf.set_xy(16, sign_y + 3.2)
    pdf.set_font("Helvetica", "B", 7.8)
    pdf.set_text_color(*OFA_BLUEWOOD)
    pdf.cell(178, 4.0, "ONTARIO FEDERATION OF AGRICULTURE (OFA)  //  FARMS AND FOOD FOREVER")

    pdf.set_xy(16, sign_y + 8.0)
    pdf.set_font("Helvetica", "", 6.9)
    pdf.set_text_color(*TEXT_DARK)
    contact_txt = (
        "Contact: Ben Le Fort, Senior Policy & Farm Finance Analyst  |  policy@ofa.on.ca  //  ofa.on.ca  //  Tel: 519-821-8883 / 1-800-668-3276\n"
        f"ROMA 2027 Conference Booth  |  Sources: MMAH FIR (2010-{fir_max_year}), MPAC, Official 2025-2026 MoF OMPF ($600M) & 2026 Technical Guide."
    )
    pdf.multi_cell(178, 4.0, _clean_str(contact_txt))

    return bytes(pdf.output())


# =============================================================================
# LEAD CAPTURE & EMAIL DISPATCH SERVICES
# =============================================================================

LEADS_FILE = Path(__file__).resolve().parent.parent / "data" / "roma_2027_booth_leads.csv"


def save_booth_lead(
    municipality_name: str,
    sgc_code: str,
    recipient_name: str,
    recipient_email: str,
    recipient_role: str,
    net_position: float,
    status: str = "Queued",
    notes: str = "",
) -> bool:
    """Save captured conference lead details to persistent CSV."""
    LEADS_FILE.parent.mkdir(parents=True, exist_ok=True)
    is_new = not LEADS_FILE.exists()

    try:
        with open(LEADS_FILE, mode="a", newline="", encoding="utf-8") as f:
            writer = csv.writer(f)
            if is_new:
                writer.writerow([
                    "Timestamp", "Municipality", "SGC_Code", "Name", "Email",
                    "Role", "Net_Fiscal_Position", "Status", "Notes",
                ])
            writer.writerow([
                datetime.datetime.now().isoformat(timespec="seconds"),
                municipality_name,
                sgc_code,
                recipient_name,
                recipient_email,
                recipient_role,
                f"${net_position:,.0f}",
                status,
                notes,
            ])
        return True
    except Exception as e:
        print(f"Error saving lead: {e}")
        return False


def get_booth_leads_df() -> pd.DataFrame:
    """Read back all captured leads for the admin/export drawer."""
    if LEADS_FILE.exists():
        try:
            return pd.read_csv(LEADS_FILE)
        except Exception:
            return pd.DataFrame()
    return pd.DataFrame()


def send_roma_report_email(
    to_email: str,
    recipient_name: str,
    municipality_name: str,
    pdf_bytes: bytes,
    net_position: float,
    smtp_config: Optional[Dict[str, Any]] = None,
) -> Tuple[bool, str]:
    """
    Send the PDF report to the specified email address via SMTP.
    If smtp_config is not provided, attempts to read from environment variables:
    SMTP_HOST, SMTP_PORT, SMTP_USER, SMTP_PASS, SMTP_FROM
    """
    cfg = smtp_config or {}
    host = cfg.get("host") or os.environ.get("SMTP_HOST")
    port = cfg.get("port") or os.environ.get("SMTP_PORT", 587)
    user = cfg.get("user") or os.environ.get("SMTP_USER")
    password = cfg.get("password") or os.environ.get("SMTP_PASS")
    sender = cfg.get("sender") or os.environ.get("SMTP_FROM", user or "policy@ofa.on.ca")

    if not host or not user or not password:
        return (
            False,
            "SMTP server credentials not configured. Lead recorded in booth log and available for instant download.",
        )

    try:
        port = int(port)
        msg = MIMEMultipart()
        display_name = recipient_name.strip() if recipient_name else "Councilor / Municipal Colleague"
        msg["From"] = f"Ontario Federation of Agriculture <{sender}>"
        msg["To"] = to_email
        msg["Subject"] = f"OFA ROMA 2027 Briefing — Fair Farm Taxes & OMPF for {municipality_name}"

        body_html = f"""
        <html>
        <body style="font-family: Arial, sans-serif; line-height: 1.6; color: #1E293B;">
            <div style="background-color: #334B58; padding: 16px; border-bottom: 4px solid #D7182A; border-radius: 4px; color: white;">
                <h2 style="margin: 0;">Ontario Federation of Agriculture</h2>
                <p style="margin: 4px 0 0 0; font-size: 14px;">ROMA 2027 Conference — Municipal Fiscal Briefing</p>
            </div>

            <p>Dear {display_name},</p>

            <p>Thank you for stopping by the <strong>Ontario Federation of Agriculture (OFA)</strong> booth at the <strong>ROMA 2027 Conference</strong>.</p>

            <p>Attached is your customized 2-page briefing document analyzing <strong>{municipality_name}</strong>'s fiscal profile, fair farm taxation (0.15 maximum ratio), and OFA's $1.0 billion Rural-Targeted OMPF proposal with a 50% Rural Communities Grant ($500M).</p>

            <p>We look forward to continuing the conversation on how municipal leaders and agricultural producers can work together for strong rural communities.</p>

            <p style="margin-top: 24px;">Sincerely,</p>
            <p><strong>Ben Le Fort</strong><br>
            Senior Farm Policy &amp; Financial Analyst<br>
            Ontario Federation of Agriculture (OFA)<br>
            <a href="mailto:policy@ofa.on.ca">policy@ofa.on.ca</a> | <a href="https://ofa.on.ca">ofa.on.ca</a> | 519-821-8883 / 1-800-668-3276</p>
        </body>
        </html>
        """
        msg.attach(MIMEText(body_html, "html"))

        clean_name = "".join(c for c in municipality_name if c.isalnum() or c in (" ", "_")).strip().replace(" ", "_")
        attachment = MIMEApplication(pdf_bytes, _subtype="pdf")
        attachment.add_header(
            "Content-Disposition",
            "attachment",
            filename=f"OFA_ROMA2027_Briefing_{clean_name}.pdf",
        )
        msg.attach(attachment)

        with smtplib.SMTP(host, port, timeout=15) as server:
            server.starttls()
            server.login(user, password)
            server.send_message(msg)

        return (True, f"Briefing email successfully delivered to {to_email}!")

    except Exception as e:
        return (False, f"SMTP Error sending email: {str(e)}")


def generate_mailto_url(
    to_email: str,
    recipient_name: str,
    municipality_name: str,
    net_position: float = 0.0,
) -> str:
    """Generate a pre-filled mailto URL for local desktop email clients (Outlook, etc.)."""
    display_name = recipient_name.strip() if recipient_name else "Councilor / Staff"

    subject = f"OFA ROMA 2027 Briefing — Fair Farm Taxes & OMPF for {municipality_name}"
    body = (
        f"Dear {display_name},\n\n"
        f"Thank you for stopping by the Ontario Federation of Agriculture (OFA) booth at ROMA 2027.\n\n"
        f"Attached is your customized briefing on Fair Farm Taxes (0.15 ratio) & Restored $1.0 Billion Rural-Targeted OMPF (50% Rural Communities Grant) for {municipality_name}.\n\n"
        f"Sincerely,\n"
        f"Ben Le Fort\n"
        f"Ontario Federation of Agriculture (OFA)\n"
        f"policy@ofa.on.ca | ofa.on.ca | 519-821-8883\n"
    )

    params = {
        "subject": subject,
        "body": body,
    }
    return f"mailto:{to_email}?{urllib.parse.urlencode(params, quote_via=urllib.parse.quote)}"


def make_download_button_html(
    data_bytes: bytes,
    filename: str,
    mime_type: str = "application/pdf",
    button_label: str = "📥 Download 2-Page PDF Report",
    bg_color: str = "#D7182A",
    text_color: str = "#ffffff",
    border_color: str = "#B01222",
) -> str:
    """Generate a reliable, server-independent base64 download button to prevent requireServerUri errors."""
    import base64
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
