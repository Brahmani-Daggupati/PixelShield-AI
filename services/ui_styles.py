"""
Pixel Shield AI - UI Theme, Styling, and Reusable HTML Visual Components.

Implements the dark navy and electric blue security platform aesthetic paired
with crisp white/light-grey content cards, modern typography, rounded panels,
subtle shadows, and clear status indicators.
"""

from __future__ import annotations

import html
from typing import Dict

import plotly.graph_objects as go

STATUS_PALETTE: Dict[str, Dict[str, str]] = {
    "SAFE": {
        "bg": "#ECFDF5",
        "border": "#10B981",
        "text": "#065F46",
        "accent": "#10B981",
        "label": "SAFE",
        "desc": "No policy-violating moderation labels met the review threshold.",
    },
    "UNSAFE": {
        "bg": "#FEF2F2",
        "border": "#EF4444",
        "text": "#991B1B",
        "accent": "#EF4444",
        "label": "UNSAFE",
        "desc": "High-confidence moderation content detected. Automated block recommended.",
    },
    "REVIEW REQUIRED": {
        "bg": "#FFFBEB",
        "border": "#F59E0B",
        "text": "#92400E",
        "accent": "#F59E0B",
        "label": "REVIEW REQUIRED",
        "desc": "Moderate-confidence flags detected. Human moderator inspection recommended.",
    },
    "ERROR": {
        "bg": "#F1F5F9",
        "border": "#64748B",
        "text": "#334155",
        "accent": "#64748B",
        "label": "ERROR",
        "desc": "Processing encountered an error. Inspect error diagnostics below.",
    },
}


def get_custom_css() -> str:
    """Return global CSS stylesheet for the Pixel Shield AI dashboard."""
    return """
    <style>
        @import url('https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700;800&display=swap');

        html, body, [class*="css"] {
            font-family: 'Inter', -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
        }

        /* Main light-grey canvas */
        .stApp {
            background-color: #F4F7FB;
            color: #0F172A;
        }

        .block-container {
            padding-top: 1.5rem;
            padding-bottom: 2.5rem;
            max-width: 1360px;
        }

        /* Dark Navy Sidebar */
        [data-testid="stSidebar"] {
            background: linear-gradient(180deg, #070D1F 0%, #0A1128 55%, #0F1C3F 100%);
            border-right: 1px solid rgba(59, 130, 246, 0.22);
        }

        [data-testid="stSidebar"] * {
            color: #E2E8F0;
        }

        [data-testid="stSidebar"] hr {
            border-color: rgba(148, 163, 184, 0.2);
        }

        /* Sidebar Navigation Radio Styling */
        [data-testid="stSidebar"] .stRadio > div {
            gap: 0.35rem;
        }

        [data-testid="stSidebar"] .stRadio label {
            background: rgba(255, 255, 255, 0.04);
            border: 1px solid rgba(148, 163, 184, 0.14);
            border-radius: 10px;
            padding: 0.6rem 0.85rem;
            transition: all 0.18s ease;
            cursor: pointer;
        }

        [data-testid="stSidebar"] .stRadio label:hover {
            background: rgba(37, 99, 235, 0.22);
            border-color: rgba(59, 130, 246, 0.55);
            transform: translateX(2px);
        }

        /* Sidebar buttons */
        [data-testid="stSidebar"] .stButton > button {
            background: linear-gradient(135deg, #2563EB 0%, #1D4ED8 100%);
            color: #FFFFFF !important;
            border: 1px solid rgba(96, 165, 250, 0.45);
            border-radius: 10px;
            font-weight: 600;
            transition: all 0.2s ease;
        }

        [data-testid="stSidebar"] .stButton > button:hover {
            background: linear-gradient(135deg, #3B82F6 0%, #2563EB 100%);
            box-shadow: 0 4px 14px rgba(37, 99, 235, 0.4);
        }

        /* Primary CTA buttons in main content */
        .stButton > button[kind="primary"] {
            background: linear-gradient(135deg, #2563EB 0%, #0EA5E9 100%);
            color: #FFFFFF;
            border: none;
            border-radius: 10px;
            font-weight: 600;
            padding: 0.55rem 1.25rem;
            box-shadow: 0 4px 12px rgba(37, 99, 235, 0.25);
            transition: all 0.2s ease;
        }

        .stButton > button[kind="primary"]:hover {
            transform: translateY(-1px);
            box-shadow: 0 6px 18px rgba(37, 99, 235, 0.35);
        }

        /* Secondary buttons */
        .stButton > button, .stDownloadButton > button {
            border-radius: 10px;
            font-weight: 600;
            border: 1px solid #CBD5E1;
            transition: all 0.18s ease;
        }

        .stButton > button:hover, .stDownloadButton > button:hover {
            border-color: #2563EB;
            color: #1D4ED8;
        }

        /* Hero Banner */
        .ps-hero {
            background: linear-gradient(135deg, #0A1128 0%, #102048 52%, #1D4ED8 100%);
            border-radius: 16px;
            padding: 1.75rem 2rem;
            color: #FFFFFF;
            box-shadow: 0 12px 30px rgba(10, 17, 40, 0.18);
            border: 1px solid rgba(59, 130, 246, 0.3);
            margin-bottom: 1.35rem;
        }

        .ps-hero-badge {
            display: inline-block;
            background: rgba(14, 165, 233, 0.22);
            border: 1px solid rgba(56, 189, 248, 0.45);
            color: #BAE6FD;
            font-size: 0.74rem;
            font-weight: 700;
            letter-spacing: 0.08em;
            text-transform: uppercase;
            padding: 0.25rem 0.7rem;
            border-radius: 999px;
            margin-bottom: 0.65rem;
        }

        .ps-hero h1 {
            margin: 0;
            font-size: 1.95rem;
            font-weight: 800;
            letter-spacing: -0.02em;
            color: #FFFFFF;
        }

        .ps-hero-tagline {
            color: #93C5FD;
            font-size: 1.02rem;
            font-weight: 600;
            margin-top: 0.2rem;
            margin-bottom: 0.7rem;
        }

        .ps-hero-desc {
            color: #CBD5E1;
            font-size: 0.93rem;
            line-height: 1.55;
            margin: 0;
            max-width: 820px;
        }

        /* White Rounded KPI / Content Cards */
        .ps-card {
            background: #FFFFFF;
            border-radius: 14px;
            padding: 1.25rem 1.35rem;
            border: 1px solid #E2E8F0;
            box-shadow: 0 4px 16px rgba(15, 23, 42, 0.05);
            transition: transform 0.2s ease, box-shadow 0.2s ease;
            margin-bottom: 1rem;
        }

        .ps-card:hover {
            transform: translateY(-2px);
            box-shadow: 0 10px 24px rgba(15, 23, 42, 0.09);
        }

        .ps-kpi-label {
            font-size: 0.78rem;
            font-weight: 700;
            text-transform: uppercase;
            letter-spacing: 0.06em;
            color: #64748B;
            margin-bottom: 0.4rem;
        }

        .ps-kpi-value {
            font-size: 2.05rem;
            font-weight: 800;
            color: #0F172A;
            line-height: 1.15;
        }

        .ps-kpi-sub {
            font-size: 0.82rem;
            color: #475569;
            margin-top: 0.35rem;
        }

        .ps-section-title {
            font-size: 1.25rem;
            font-weight: 700;
            color: #0A1128;
            margin: 0.25rem 0 0.85rem 0;
            display: flex;
            align-items: center;
            gap: 0.5rem;
        }

        /* Status Badges */
        .ps-status-pill {
            display: inline-flex;
            align-items: center;
            gap: 0.4rem;
            padding: 0.28rem 0.78rem;
            border-radius: 999px;
            font-size: 0.78rem;
            font-weight: 700;
            letter-spacing: 0.04em;
            text-transform: uppercase;
        }

        .ps-status-banner {
            border-radius: 14px;
            padding: 1.1rem 1.35rem;
            margin-bottom: 1rem;
        }

        /* Connection / Alert Cards */
        .ps-conn-card {
            border-radius: 12px;
            padding: 0.95rem 1.15rem;
            margin-bottom: 1.1rem;
            font-size: 0.9rem;
            line-height: 1.5;
        }

        .ps-conn-ok {
            background: #ECFDF5;
            border: 1px solid #A7F3D0;
            color: #065F46;
        }

        .ps-conn-err {
            background: #FEF2F2;
            border: 1px solid #FECACA;
            color: #991B1B;
        }

        /* Architecture flow pills */
        .ps-flow-row {
            display: flex;
            flex-wrap: wrap;
            align-items: center;
            gap: 0.5rem;
            margin-top: 0.95rem;
        }

        .ps-flow-step {
            background: rgba(255, 255, 255, 0.12);
            border: 1px solid rgba(147, 197, 253, 0.35);
            color: #F8FAFC;
            padding: 0.3rem 0.7rem;
            border-radius: 8px;
            font-size: 0.78rem;
            font-weight: 600;
        }

        .ps-flow-arrow {
            color: #38BDF8;
            font-weight: 800;
        }

        /* Confidence progress bar */
        .ps-bar-wrap {
            background: #E2E8F0;
            border-radius: 999px;
            height: 10px;
            width: 100%;
            overflow: hidden;
            margin-top: 0.35rem;
        }

        .ps-bar-fill {
            height: 100%;
            border-radius: 999px;
        }

        /* Streamlit native panels polish */
        [data-testid="stFileUploader"] {
            background: #FFFFFF;
            border-radius: 14px;
            padding: 0.9rem;
            border: 1px dashed #93C5FD;
        }

        div[data-testid="stDataFrame"] {
            background: #FFFFFF;
            border-radius: 12px;
            padding: 0.4rem;
            border: 1px solid #E2E8F0;
        }
    </style>
    """


def render_kpi_card(label: str, value: str, subtitle: str, accent_color: str = "#2563EB") -> str:
    """Return HTML for an elevated KPI metric card."""
    safe_label = html.escape(label)
    safe_value = html.escape(value)
    safe_sub = html.escape(subtitle)
    return f"""
    <div class="ps-card" style="border-top: 4px solid {accent_color};">
        <div class="ps-kpi-label">{safe_label}</div>
        <div class="ps-kpi-value" style="color: {accent_color};">{safe_value}</div>
        <div class="ps-kpi-sub">{safe_sub}</div>
    </div>
    """


def render_status_pill(status: str) -> str:
    """Return an inline HTML pill badge for SAFE / UNSAFE / REVIEW REQUIRED / ERROR."""
    style = STATUS_PALETTE.get(status, STATUS_PALETTE["ERROR"])
    safe_label = html.escape(style["label"])
    return (
        f'<span class="ps-status-pill" '
        f'style="background:{style["bg"]}; border:1px solid {style["border"]}; color:{style["text"]};">'
        f'<span style="width:8px;height:8px;border-radius:50%;background:{style["accent"]};display:inline-block;"></span>'
        f'{safe_label}</span>'
    )


def render_status_banner(status: str, primary_category: str, max_confidence: float) -> str:
    """Return a prominent HTML status banner for the Moderation Results page."""
    style = STATUS_PALETTE.get(status, STATUS_PALETTE["ERROR"])
    safe_cat = html.escape(primary_category or "None")
    return f"""
    <div class="ps-status-banner"
         style="background:{style['bg']}; border:1.5px solid {style['border']}; color:{style['text']};">
        <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:0.5rem;">
            <div>
                <div style="font-size:0.75rem; font-weight:700; text-transform:uppercase; letter-spacing:0.08em;">
                    Moderation Verdict
                </div>
                <div style="font-size:1.65rem; font-weight:800; margin-top:0.15rem;">
                    {html.escape(style['label'])}
                </div>
            </div>
            <div style="text-align:right;">
                <div style="font-size:0.78rem; font-weight:600;">Primary Category: <b>{safe_cat}</b></div>
                <div style="font-size:1.15rem; font-weight:800;">Peak Confidence: {max_confidence:.2f}%</div>
            </div>
        </div>
        <div style="font-size:0.88rem; margin-top:0.45rem; opacity:0.92;">
            {html.escape(style['desc'])}
        </div>
    </div>
    """


def style_plotly_figure(fig: go.Figure, title: str = "") -> go.Figure:
    """Apply consistent Pixel Shield AI styling to Plotly charts."""
    fig.update_layout(
        title=dict(text=title, font=dict(size=15, color="#0A1128", family="Inter, sans-serif")),
        paper_bgcolor="#FFFFFF",
        plot_bgcolor="#F8FAFC",
        font=dict(color="#334155", family="Inter, sans-serif", size=12),
        margin=dict(l=24, r=24, t=48, b=24),
        legend=dict(
            orientation="h",
            yanchor="bottom",
            y=-0.22,
            xanchor="center",
            x=0.5,
        ),
    )
    fig.update_xaxes(gridcolor="#E2E8F0", zerolinecolor="#CBD5E1")
    fig.update_yaxes(gridcolor="#E2E8F0", zerolinecolor="#CBD5E1")
    return fig
