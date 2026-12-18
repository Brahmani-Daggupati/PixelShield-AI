"""
Pixel Shield AI - Interactive Streamlit Cloud Security Dashboard.

Official Title:
    Cloud-Based Automated Image Moderation Pipeline Using AWS Rekognition

Sections:
    A. Home / Overview
    B. Image Upload
    C. Image Moderation Results
    D. Image History
    E. Analytics
    F. About Project
"""

from __future__ import annotations

import html
import json
from pathlib import Path
from typing import Any, Dict, List, Optional

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from config.project_config import PROJECT_ROOT, ProjectConfig, load_config
from services.aws_service import AWSModerationService, AWSServiceError
from services.moderation_utils import compute_analytics_summary, validate_uploaded_image
from services.ui_styles import (
    STATUS_PALETTE,
    get_custom_css,
    render_kpi_card,
    render_status_banner,
    render_status_pill,
    style_plotly_figure,
)

LOGO_PATH = PROJECT_ROOT / "assets" / "logo.png"

NAV_OPTIONS = [
    "Home / Overview",
    "Image Upload",
    "Image Moderation Results",
    "Image History",
    "Analytics",
    "About Project",
]


def init_session_state() -> None:
    """Initialize required Streamlit session state keys cleanly."""
    defaults: Dict[str, Any] = {
        "nav_radio": "Home / Overview",
        "pending_page": None,
        "aws_status": None,
        "records_df": pd.DataFrame(),
        "records_error": "",
        "records_loaded_once": False,
        "last_upload_info": None,
        "last_upload_result": None,
        "last_upload_pending_msg": "",
        "selected_s3_key": "",
    }
    for key, value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = value


def navigate_to(page_name: str) -> None:
    """Queue a programmatic navigation transition cleanly before widget instantiation."""
    st.session_state.pending_page = page_name


def refresh_aws_connection(service: AWSModerationService) -> Dict[str, Any]:
    """Run live AWS STS/S3/Athena connectivity checks and store outcome."""
    status = service.check_connection()
    st.session_state.aws_status = status
    return status


def load_athena_records(service: AWSModerationService, force: bool = False) -> pd.DataFrame:
    """
    Fetch moderation records from Amazon Athena when AWS is connected.

    Never generates fake or hardcoded fallback metrics if AWS is unavailable.
    """
    if st.session_state.aws_status is None:
        refresh_aws_connection(service)

    status = st.session_state.aws_status
    if not status or not status.get("connected"):
        st.session_state.records_df = pd.DataFrame()
        st.session_state.records_error = (status or {}).get(
            "error_message", "AWS connection is not configured."
        )
        st.session_state.records_loaded_once = True
        return st.session_state.records_df

    if not st.session_state.records_loaded_once or force:
        try:
            df = service.fetch_moderation_records(limit=300)
            st.session_state.records_df = df
            st.session_state.records_error = ""
        except AWSServiceError as exc:
            st.session_state.records_df = pd.DataFrame()
            st.session_state.records_error = str(exc)
        st.session_state.records_loaded_once = True

    return st.session_state.records_df


def render_connection_banner(status: Optional[Dict[str, Any]], config: ProjectConfig) -> None:
    """Render a clear live AWS pipeline status or error banner."""
    if not status:
        return

    if status.get("connected"):
        st.markdown(
            f"""
            <div class="ps-conn-card ps-conn-ok">
                <b>AWS Pipeline Connected</b> &nbsp;|&nbsp;
                Region: <code>{html.escape(config.aws_region)}</code> &nbsp;|&nbsp;
                Bucket: <code>{html.escape(config.s3_bucket_name)}</code> &nbsp;|&nbsp;
                Athena Table: <code>{html.escape(config.athena_database)}.{html.escape(config.athena_table)}</code>
                &nbsp;|&nbsp; Identity: <code>{html.escape(status.get("identity_label", ""))}</code>
            </div>
            """,
            unsafe_allow_html=True,
        )
    else:
        err_msg = html.escape(status.get("error_message", "AWS connection unavailable."))
        st.markdown(
            f"""
            <div class="ps-conn-card ps-conn-err">
                <b>AWS Connection Unavailable</b><br/>
                {err_msg}<br/>
                <span style="font-size:0.84rem;">
                    Live moderation metrics are disabled until a valid AWS S3 + Athena environment is connected.
                    Follow <code>docs/deployment_guide.md</code> (Milestones 1–4) to configure your AWS resources.
                </span>
            </div>
            """,
            unsafe_allow_html=True,
        )


def render_hero_header(config: ProjectConfig) -> None:
    """Render the top Pixel Shield AI branding banner."""
    st.markdown(
        f"""
        <div class="ps-hero">
            <div class="ps-hero-badge">AWS Serverless Computer Vision Security</div>
            <h1>{html.escape(config.project_name)}</h1>
            <div class="ps-hero-tagline">{html.escape(config.tagline)}</div>
            <p class="ps-hero-desc">
                {html.escape(config.official_title)}. Automatically scans images uploaded to Amazon S3
                using AWS Lambda and Amazon Rekognition, persists structured JSON results to S3,
                and delivers real-time analytics powered by Amazon Athena.
            </p>
            <div class="ps-flow-row">
                <span class="ps-flow-step">1. Streamlit Upload</span>
                <span class="ps-flow-arrow">&rarr;</span>
                <span class="ps-flow-step">2. Amazon S3 (uploads/)</span>
                <span class="ps-flow-arrow">&rarr;</span>
                <span class="ps-flow-step">3. AWS Lambda</span>
                <span class="ps-flow-arrow">&rarr;</span>
                <span class="ps-flow-step">4. Amazon Rekognition</span>
                <span class="ps-flow-arrow">&rarr;</span>
                <span class="ps-flow-step">5. Amazon S3 (results/)</span>
                <span class="ps-flow-arrow">&rarr;</span>
                <span class="ps-flow-step">6. Amazon Athena</span>
            </div>
        </div>
        """,
        unsafe_allow_html=True,
    )


def render_label_bars(
    labels: List[Dict[str, Any]],
    threshold_unsafe: float,
    threshold_review: float,
) -> None:
    """Render confidence bars for detected Rekognition moderation labels."""
    if not labels:
        st.info("No unsafe or suspicious moderation labels were detected for this image.")
        return

    for lbl in labels:
        name = html.escape(str(lbl.get("name", "Unknown")))
        parent = str(lbl.get("parent_name", "")).strip()
        conf = float(lbl.get("confidence", 0.0))
        parent_badge = f" (Category: {html.escape(parent)})" if parent else " (Top-Level Category)"

        if conf >= threshold_unsafe:
            bar_color = "#EF4444"
            tier = "High Risk"
        elif conf >= threshold_review:
            bar_color = "#F59E0B"
            tier = "Review Tier"
        else:
            bar_color = "#3B82F6"
            tier = "Low Signal"

        width_pct = min(max(conf, 0.0), 100.0)
        st.markdown(
            f"""
            <div style="background:#FFFFFF; border:1px solid #E2E8F0; border-radius:10px;
                        padding:0.75rem 0.95rem; margin-bottom:0.55rem;">
                <div style="display:flex; justify-content:space-between; align-items:center;">
                    <div>
                        <span style="font-weight:700; color:#0F172A;">{name}</span>
                        <span style="font-size:0.8rem; color:#64748B;">{parent_badge}</span>
                    </div>
                    <div style="font-weight:800; color:{bar_color};">
                        {conf:.2f}% <span style="font-size:0.75rem; font-weight:600; color:#64748B;">({tier})</span>
                    </div>
                </div>
                <div class="ps-bar-wrap">
                    <div class="ps-bar-fill" style="width:{width_pct:.1f}%; background:{bar_color};"></div>
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )


def render_sidebar(config: ProjectConfig, service: AWSModerationService) -> str:
    """Render the dark navy navigation sidebar and live AWS status widget."""
    with st.sidebar:
        col_logo, col_title = st.columns([1, 2.7])
        with col_logo:
            if LOGO_PATH.exists():
                st.image(str(LOGO_PATH), width=58)
        with col_title:
            st.markdown(
                f"""
                <div style="padding-top:0.2rem;">
                    <div style="font-size:1.05rem; font-weight:800; color:#FFFFFF; letter-spacing:0.03em;">
                        {html.escape(config.project_name)}
                    </div>
                    <div style="font-size:0.73rem; color:#93C5FD; font-weight:500;">
                        {html.escape(config.tagline)}
                    </div>
                </div>
                """,
                unsafe_allow_html=True,
            )

        st.markdown("---")
        st.markdown(
            "<div style='font-size:0.74rem; text-transform:uppercase; letter-spacing:0.08em; "
            "color:#94A3B8; font-weight:700; margin-bottom:0.35rem;'>Platform Navigation</div>",
            unsafe_allow_html=True,
        )

        if st.session_state.pending_page in NAV_OPTIONS:
            st.session_state.nav_radio = st.session_state.pending_page
            st.session_state.pending_page = None

        selected_page = st.radio(
            "Navigation",
            options=NAV_OPTIONS,
            key="nav_radio",
            label_visibility="collapsed",
        )

        st.markdown("---")
        st.markdown(
            "<div style='font-size:0.74rem; text-transform:uppercase; letter-spacing:0.08em; "
            "color:#94A3B8; font-weight:700; margin-bottom:0.45rem;'>AWS Cloud Connection</div>",
            unsafe_allow_html=True,
        )

        aws_status = st.session_state.aws_status
        if aws_status and aws_status.get("connected"):
            dot_color = "#10B981"
            status_text = "Connected"
        else:
            dot_color = "#EF4444"
            status_text = "Disconnected"

        st.markdown(
            f"""
            <div style="background:rgba(255,255,255,0.06); border:1px solid rgba(148,163,184,0.2);
                        border-radius:10px; padding:0.7rem 0.85rem; margin-bottom:0.7rem; font-size:0.82rem;">
                <div style="display:flex; align-items:center; gap:0.45rem; font-weight:700; color:#FFFFFF;">
                    <span style="width:9px;height:9px;border-radius:50%;background:{dot_color};display:inline-block;"></span>
                    Status: {status_text}
                </div>
                <div style="color:#CBD5E1; margin-top:0.35rem; font-size:0.78rem;">
                    Region: <b>{html.escape(config.aws_region)}</b><br/>
                    Bucket: <b>{html.escape(config.s3_bucket_name or 'Not set')}</b>
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        if st.button("Test AWS Connection", width="stretch"):
            with st.spinner("Verifying STS, S3, and Athena..."):
                refresh_aws_connection(service)
                load_athena_records(service, force=True)
            st.rerun()

        if st.button("Refresh All Data", width="stretch"):
            with st.spinner("Querying Amazon Athena..."):
                refresh_aws_connection(service)
                load_athena_records(service, force=True)
            st.rerun()

        st.markdown("---")
        st.markdown(
            "<div style='font-size:0.74rem; color:#94A3B8; line-height:1.45;'>"
            "Thresholds: Review &ge; <b>{:.0f}%</b> &middot; Unsafe &ge; <b>{:.0f}%</b>"
            "</div>".format(config.confidence_threshold_review, config.confidence_threshold_unsafe),
            unsafe_allow_html=True,
        )

    return selected_page


# ------------------------------------------------------------------------------
# Page A: Home / Overview
# ------------------------------------------------------------------------------
def render_home_page(config: ProjectConfig, service: AWSModerationService) -> None:
    """Render Home / Overview dashboard with KPI cards and recent Athena activity."""
    render_hero_header(config)

    df = load_athena_records(service, force=False)
    render_connection_banner(st.session_state.aws_status, config)

    if st.session_state.records_error and st.session_state.aws_status and st.session_state.aws_status.get("connected"):
        st.error(f"Athena Query Error: {st.session_state.records_error}")

    summary = compute_analytics_summary(df)

    c1, c2, c3, c4 = st.columns(4)
    with c1:
        st.markdown(
            render_kpi_card(
                "Total Images Processed",
                str(summary["total"]),
                "Queried live from Amazon Athena",
                "#2563EB",
            ),
            unsafe_allow_html=True,
        )
    with c2:
        st.markdown(
            render_kpi_card(
                "Safe Images",
                str(summary["safe"]),
                f"Safe rate: {summary['safe_rate']:.1f}%",
                "#10B981",
            ),
            unsafe_allow_html=True,
        )
    with c3:
        st.markdown(
            render_kpi_card(
                "Unsafe Images",
                str(summary["unsafe"]),
                f"Threshold >= {config.confidence_threshold_unsafe:.0f}%",
                "#EF4444",
            ),
            unsafe_allow_html=True,
        )
    with c4:
        st.markdown(
            render_kpi_card(
                "Review Required",
                str(summary["review_required"]),
                f"Range {config.confidence_threshold_review:.0f}%–{config.confidence_threshold_unsafe:.0f}%",
                "#F59E0B",
            ),
            unsafe_allow_html=True,
        )

    col_head, col_btn = st.columns([4, 1])
    with col_head:
        st.markdown('<div class="ps-section-title">Recent Moderation Activity</div>', unsafe_allow_html=True)
    with col_btn:
        if st.button("Refresh Activity", key="home_refresh", width="stretch"):
            with st.spinner("Refreshing records from Amazon Athena..."):
                load_athena_records(service, force=True)
            st.rerun()

    if df.empty:
        if st.session_state.aws_status and st.session_state.aws_status.get("connected"):
            st.info(
                "No moderation results found in Amazon Athena yet. "
                "Go to **Image Upload** to upload your first image for automated moderation."
            )
        else:
            st.info(
                "Connect your AWS S3 bucket, Lambda function, and Athena table to populate live moderation metrics."
            )
        return

    recent_df = df.head(10).copy()
    display_df = recent_df[
        [
            "image_filename",
            "moderation_status",
            "primary_category",
            "max_confidence",
            "processing_status",
            "upload_timestamp",
        ]
    ].rename(
        columns={
            "image_filename": "Filename",
            "moderation_status": "Moderation Status",
            "primary_category": "Primary Category",
            "max_confidence": "Peak Confidence (%)",
            "processing_status": "Pipeline Status",
            "upload_timestamp": "Upload Timestamp (UTC)",
        }
    )
    st.dataframe(display_df, width="stretch", hide_index=True)

    st.markdown("#### Quick Inspect")
    options_map = {
        f"{row['image_filename']} | {row['moderation_status']} ({row['upload_timestamp']})": row["s3_image_key"]
        for _, row in recent_df.iterrows()
    }
    col_sel, col_go = st.columns([3.2, 1])
    with col_sel:
        chosen_label = st.selectbox("Select a recent image to inspect", list(options_map.keys()))
    with col_go:
        st.write("")
        if st.button("Inspect Result", type="primary", width="stretch"):
            st.session_state.selected_s3_key = options_map[chosen_label]
            navigate_to("Image Moderation Results")
            st.rerun()


# ------------------------------------------------------------------------------
# Page B: Image Upload
# ------------------------------------------------------------------------------
def render_upload_page(config: ProjectConfig, service: AWSModerationService) -> None:
    """Render the Image Upload workflow with validation, S3 upload, and Athena result polling."""
    st.markdown('<div class="ps-section-title">Upload Image for Automated Moderation</div>', unsafe_allow_html=True)
    if st.session_state.aws_status is None:
        refresh_aws_connection(service)
    render_connection_banner(st.session_state.aws_status, config)

    col_left, col_right = st.columns([1.15, 1])

    with col_left:
        st.markdown(
            f"""
            <div class="ps-card">
                <div style="font-weight:700; color:#0A1128; margin-bottom:0.35rem;">1. Select & Validate Image</div>
                <div style="font-size:0.86rem; color:#475569;">
                    Supported formats: <b>JPG, JPEG, PNG</b> &middot; Maximum size: <b>{config.max_file_size_mb} MB</b>.
                    Uploaded images are stored privately in <code>s3://{html.escape(config.s3_bucket_name or 'your-bucket')}/{html.escape(config.s3_upload_prefix)}</code>.
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        uploaded_file = st.file_uploader(
            "Choose an image file (JPG, JPEG, PNG)",
            type=["jpg", "jpeg", "png"],
            accept_multiple_files=False,
        )

        if uploaded_file is not None:
            file_bytes = uploaded_file.getvalue()
            validation = validate_uploaded_image(
                file_bytes=file_bytes,
                filename=uploaded_file.name,
                max_size_mb=config.max_file_size_mb,
                allowed_extensions=config.allowed_extensions,
            )

            if not validation.is_valid:
                st.error(validation.error_message)
            else:
                st.success(
                    f"Validation passed: `{validation.sanitized_filename}` "
                    f"({validation.image_format}, {validation.width}x{validation.height} px, "
                    f"{validation.size_bytes / 1024:.1f} KB)"
                )
                st.image(file_bytes, caption=f"Preview: {validation.sanitized_filename}", width="stretch")

                aws_ready = bool(st.session_state.aws_status and st.session_state.aws_status.get("s3_ok"))
                if not aws_ready:
                    st.warning("Configure valid AWS credentials and S3 bucket in .env to enable live S3 upload.")

                if st.button("Upload & Scan Image", type="primary", width="stretch"):
                    with st.spinner("Uploading validated image to Amazon S3..."):
                        try:
                            upload_info = service.upload_image_to_s3(
                                file_bytes=file_bytes,
                                sanitized_filename=validation.sanitized_filename,
                                content_type=validation.content_type,
                            )
                            st.session_state.last_upload_info = upload_info
                            st.session_state.last_upload_result = None
                            st.session_state.last_upload_pending_msg = (
                                "Image uploaded to S3! AWS Lambda is analyzing it with Amazon Rekognition. "
                                "Wait 2–5 seconds and click **Refresh Moderation Result**."
                            )
                            st.session_state.selected_s3_key = upload_info["s3_image_key"]
                        except AWSServiceError as exc:
                            st.error(str(exc))

    with col_right:
        st.markdown(
            """
            <div class="ps-card">
                <div style="font-weight:700; color:#0A1128; margin-bottom:0.35rem;">2. Pipeline Execution & Moderation Status</div>
                <div style="font-size:0.86rem; color:#475569;">
                    Once uploaded to Amazon S3, S3 Event Notifications automatically trigger AWS Lambda
                    to invoke Amazon Rekognition and write results for Amazon Athena.
                </div>
            </div>
            """,
            unsafe_allow_html=True,
        )

        upload_info = st.session_state.last_upload_info
        if not upload_info:
            st.info("Upload an image on the left to trigger the AWS moderation pipeline.")
            return

        st.success(
            f"**Upload Confirmed**\n\n"
            f"- **Filename:** `{upload_info['original_filename']}`\n"
            f"- **S3 Bucket:** `{upload_info['s3_bucket']}`\n"
            f"- **S3 Upload Key:** `{upload_info['s3_image_key']}`\n"
            f"- **Upload Time (UTC):** `{upload_info['upload_timestamp']}`"
        )

        if st.button("Refresh Moderation Result", type="primary", width="stretch"):
            with st.spinner("Checking Lambda S3 output and querying Amazon Athena..."):
                try:
                    result_exists = service.check_s3_result_exists(upload_info["s3_result_key"])
                    if not result_exists:
                        st.session_state.last_upload_result = None
                        st.session_state.last_upload_pending_msg = (
                            "Lambda result JSON has not appeared in S3 yet (`results/`). "
                            "Please wait a few seconds and click Refresh Moderation Result again. "
                            "If this persists, verify the S3 Event Notification trigger on `uploads/`."
                        )
                    else:
                        athena_record = service.fetch_record_by_s3_key(upload_info["s3_image_key"])
                        if athena_record:
                            st.session_state.last_upload_result = athena_record
                            st.session_state.last_upload_pending_msg = ""
                            load_athena_records(service, force=True)
                        else:
                            st.session_state.last_upload_pending_msg = (
                                "Result file exists in S3, but Athena has not returned the row yet. "
                                "Click Refresh Moderation Result again."
                            )
                except AWSServiceError as exc:
                    st.error(str(exc))

        result = st.session_state.last_upload_result
        if result:
            st.markdown(
                render_status_banner(
                    result["moderation_status"],
                    result["primary_category"],
                    float(result["max_confidence"]),
                ),
                unsafe_allow_html=True,
            )
            if result.get("error_message"):
                st.error(f"Processing Error: {result['error_message']}")
            render_label_bars(
                result.get("moderation_labels_parsed", []),
                config.confidence_threshold_unsafe,
                config.confidence_threshold_review,
            )
            if st.button("Open Full Report in Moderation Results", width="stretch"):
                st.session_state.selected_s3_key = result["s3_image_key"]
                navigate_to("Image Moderation Results")
                st.rerun()
        elif st.session_state.last_upload_pending_msg:
            st.warning(st.session_state.last_upload_pending_msg)


# ------------------------------------------------------------------------------
# Page C: Image Moderation Results
# ------------------------------------------------------------------------------
def render_results_page(config: ProjectConfig, service: AWSModerationService) -> None:
    """Render detailed moderation breakdown retrieved from Amazon Athena & S3."""
    col_t, col_r = st.columns([4, 1])
    with col_t:
        st.markdown('<div class="ps-section-title">Image Moderation Results</div>', unsafe_allow_html=True)
    with col_r:
        if st.button("Refresh Results", key="results_refresh", width="stretch"):
            with st.spinner("Refreshing records from Amazon Athena..."):
                load_athena_records(service, force=True)
            st.rerun()

    df = load_athena_records(service, force=False)
    render_connection_banner(st.session_state.aws_status, config)

    if df.empty:
        st.info("No processed moderation records available in Amazon Athena yet.")
        return

    keys = df["s3_image_key"].tolist()
    labels_by_key = {
        row["s3_image_key"]: f"{row['image_filename']} — {row['moderation_status']} ({row['upload_timestamp']})"
        for _, row in df.iterrows()
    }
    default_idx = keys.index(st.session_state.selected_s3_key) if st.session_state.selected_s3_key in keys else 0

    selected_key = st.selectbox(
        "Select processed image record",
        options=keys,
        index=default_idx,
        format_func=lambda k: labels_by_key.get(k, k),
    )
    st.session_state.selected_s3_key = selected_key

    record = df[df["s3_image_key"] == selected_key].iloc[0].to_dict()

    col_img, col_detail = st.columns([1, 1.35])
    with col_img:
        st.markdown('<div class="ps-card">', unsafe_allow_html=True)
        st.markdown("**Uploaded Image Preview**")
        with st.spinner("Loading image preview from S3..."):
            img_bytes = service.fetch_image_bytes(selected_key)
        if img_bytes:
            st.image(img_bytes, caption=record["image_filename"], width="stretch")
        else:
            st.warning("Image preview unavailable (object may have been removed or S3 access is restricted).")

        st.markdown(
            f"""
            <div style="font-size:0.84rem; color:#334155; line-height:1.6; margin-top:0.5rem;">
                <b>Filename:</b> {html.escape(record['image_filename'])}<br/>
                <b>S3 Image Key:</b> <code>{html.escape(record['s3_image_key'])}</code><br/>
                <b>S3 Result Key:</b> <code>{html.escape(record['s3_result_key'])}</code><br/>
                <b>Upload Time (UTC):</b> {html.escape(record['upload_timestamp'])}<br/>
                <b>Processed Time (UTC):</b> {html.escape(record['processing_timestamp'])}<br/>
                <b>File Size:</b> {int(record['image_size_bytes']) / 1024:.1f} KB<br/>
                <b>Rekognition Model:</b> {html.escape(record['rekognition_model_version'] or 'N/A')}
            </div>
            """,
            unsafe_allow_html=True,
        )
        st.markdown("</div>", unsafe_allow_html=True)

    with col_detail:
        st.markdown(
            render_status_banner(
                record["moderation_status"],
                record["primary_category"],
                float(record["max_confidence"]),
            ),
            unsafe_allow_html=True,
        )

        m1, m2, m3 = st.columns(3)
        with m1:
            st.metric("Labels Detected", int(record["label_count"]))
        with m2:
            st.metric("Avg Confidence", f"{float(record['avg_confidence']):.2f}%")
        with m3:
            st.metric("Pipeline Status", record["processing_status"] or "UNKNOWN")

        if record.get("error_message"):
            st.error(f"Lambda Error Diagnostic: {record['error_message']}")

        st.markdown("#### Detected Moderation Labels & Confidence Scores")
        render_label_bars(
            record.get("moderation_labels_parsed", []),
            float(record.get("threshold_unsafe") or config.confidence_threshold_unsafe),
            float(record.get("threshold_review") or config.confidence_threshold_review),
        )

        export_payload = {k: v for k, v in record.items() if k != "moderation_labels_parsed"}
        export_payload["moderation_labels"] = record.get("moderation_labels_parsed", [])
        json_str = json.dumps(export_payload, indent=2)

        st.download_button(
            label="Download JSON Moderation Report",
            data=json_str.encode("utf-8"),
            file_name=f"{record['image_filename']}_moderation_report.json",
            mime="application/json",
            width="stretch",
        )

        with st.expander("Inspect Raw Athena Record (JSON)"):
            st.code(json_str, language="json")


# ------------------------------------------------------------------------------
# Page D: Image History
# ------------------------------------------------------------------------------
def render_history_page(config: ProjectConfig, service: AWSModerationService) -> None:
    """Render searchable, filterable, sortable Athena history table and CSV export."""
    st.markdown('<div class="ps-section-title">Image Moderation History (Amazon Athena)</div>', unsafe_allow_html=True)
    if st.session_state.aws_status is None:
        refresh_aws_connection(service)
    render_connection_banner(st.session_state.aws_status, config)

    with st.container():
        c1, c2, c3, c4 = st.columns([2, 1.3, 1.3, 1])
        with c1:
            search_term = st.text_input("Search by filename", placeholder="e.g. product_photo.jpg")
        with c2:
            status_filter = st.selectbox(
                "Filter by status",
                options=["All", "SAFE", "UNSAFE", "REVIEW REQUIRED", "ERROR"],
            )
        with c3:
            sort_order = st.selectbox(
                "Sort order",
                options=["Newest First", "Oldest First", "Highest Confidence", "Lowest Confidence"],
            )
        with c4:
            st.write("")
            run_query_clicked = st.button("Query Athena", type="primary", width="stretch")

    aws_connected = bool(st.session_state.aws_status and st.session_state.aws_status.get("connected"))
    if not aws_connected:
        st.info("Connect AWS credentials and Athena table to query historical moderation records.")
        return

    if run_query_clicked:
        with st.spinner("Executing SQL query on Amazon Athena..."):
            try:
                filtered_df = service.fetch_moderation_records(
                    limit=300,
                    status_filter=status_filter,
                    search_filename=search_term,
                    sort_order=sort_order,
                )
                st.session_state.history_df = filtered_df
                st.session_state.history_filter_sig = (search_term, status_filter, sort_order)
                st.session_state.history_error = ""
            except AWSServiceError as exc:
                st.session_state.history_df = pd.DataFrame()
                st.session_state.history_filter_sig = None
                st.session_state.history_error = str(exc)

    current_sig = (search_term, status_filter, sort_order)
    if (
        st.session_state.get("history_df") is not None
        and st.session_state.get("history_filter_sig") == current_sig
    ):
        history_df = st.session_state.history_df
    else:
        base_df = load_athena_records(service, force=False)
        history_df = base_df.copy()
        if not history_df.empty:
            if status_filter != "All":
                history_df = history_df[history_df["moderation_status"] == status_filter]
            if search_term.strip():
                history_df = history_df[
                    history_df["image_filename"].str.contains(search_term.strip(), case=False, na=False)
                ]
            if sort_order == "Oldest First":
                history_df = history_df.sort_values(by=["upload_timestamp", "processing_timestamp"], ascending=True)
            elif sort_order == "Highest Confidence":
                history_df = history_df.sort_values(by="max_confidence", ascending=False)
            elif sort_order == "Lowest Confidence":
                history_df = history_df.sort_values(by="max_confidence", ascending=True)
            else:
                history_df = history_df.sort_values(by=["upload_timestamp", "processing_timestamp"], ascending=False)

    if st.session_state.get("history_error"):
        st.error(st.session_state.history_error)
        return

    if history_df.empty:
        st.info("No matching moderation records found.")
        return

    col_meta, col_dl = st.columns([3, 1])
    with col_meta:
        st.markdown(f"**Showing {len(history_df)} moderation record(s) from Amazon Athena**")
    with col_dl:
        export_cols = [c for c in history_df.columns if c != "moderation_labels_parsed"]
        csv_bytes = history_df[export_cols].to_csv(index=False).encode("utf-8")
        st.download_button(
            "Export CSV Report",
            data=csv_bytes,
            file_name="pixel_shield_moderation_history.csv",
            mime="text/csv",
            width="stretch",
        )

    table_df = history_df[
        [
            "image_filename",
            "moderation_status",
            "primary_category",
            "max_confidence",
            "label_count",
            "processing_status",
            "upload_timestamp",
            "processing_timestamp",
            "s3_image_key",
        ]
    ].rename(
        columns={
            "image_filename": "Filename",
            "moderation_status": "Status",
            "primary_category": "Primary Category",
            "max_confidence": "Max Confidence (%)",
            "label_count": "Labels",
            "processing_status": "Pipeline Status",
            "upload_timestamp": "Upload Time (UTC)",
            "processing_timestamp": "Processed Time (UTC)",
            "s3_image_key": "S3 Key",
        }
    )
    st.dataframe(table_df, width="stretch", hide_index=True)

    st.markdown("#### Open Historical Record")
    choices = {
        f"{row['image_filename']} | {row['moderation_status']} | {row['upload_timestamp']}": row["s3_image_key"]
        for _, row in history_df.iterrows()
    }
    c_sel, c_btn = st.columns([3.2, 1])
    with c_sel:
        pick = st.selectbox("Choose record to inspect", list(choices.keys()), key="hist_pick")
    with c_btn:
        st.write("")
        if st.button("View Details", width="stretch"):
            st.session_state.selected_s3_key = choices[pick]
            navigate_to("Image Moderation Results")
            st.rerun()


# ------------------------------------------------------------------------------
# Page E: Analytics
# ------------------------------------------------------------------------------
def render_analytics_page(config: ProjectConfig, service: AWSModerationService) -> None:
    """Render interactive Plotly analytics charts powered by live Athena data."""
    col_t, col_r = st.columns([4, 1])
    with col_t:
        st.markdown('<div class="ps-section-title">Moderation Analytics & Trends</div>', unsafe_allow_html=True)
    with col_r:
        if st.button("Refresh Analytics", key="analytics_refresh", width="stretch"):
            with st.spinner("Updating analytics from Amazon Athena..."):
                load_athena_records(service, force=True)
            st.rerun()

    df = load_athena_records(service, force=False)
    render_connection_banner(st.session_state.aws_status, config)

    if df.empty:
        st.info("No Athena records available to plot analytics yet. Upload and moderate images first.")
        return

    summary = compute_analytics_summary(df)

    k1, k2, k3, k4 = st.columns(4)
    with k1:
        st.markdown(render_kpi_card("Total Analyzed", str(summary["total"]), "All Athena records", "#2563EB"), unsafe_allow_html=True)
    with k2:
        st.markdown(render_kpi_card("Safe Approval Rate", f"{summary['safe_rate']:.1f}%", f"{summary['safe']} safe images", "#10B981"), unsafe_allow_html=True)
    with k3:
        st.markdown(render_kpi_card("Avg Flagged Confidence", f"{summary['avg_max_confidence']:.1f}%", "Across detected labels", "#F59E0B"), unsafe_allow_html=True)
    with k4:
        st.markdown(render_kpi_card("Peak Confidence", f"{summary['peak_confidence']:.1f}%", "Highest single detection", "#EF4444"), unsafe_allow_html=True)

    col_left, col_right = st.columns(2)

    with col_left:
        status_df = summary["status_counts"]
        color_map = {k: v["accent"] for k, v in STATUS_PALETTE.items()}
        color_map["UNKNOWN"] = "#94A3B8"
        fig_pie = px.pie(
            status_df,
            names="moderation_status",
            values="count",
            hole=0.52,
            color="moderation_status",
            color_discrete_map=color_map,
        )
        fig_pie.update_traces(textposition="inside", textinfo="percent+label")
        style_plotly_figure(fig_pie, "Safe vs Unsafe vs Review Distribution")
        st.plotly_chart(fig_pie, width="stretch")

    with col_right:
        cat_df = summary["category_counts"]
        if not cat_df.empty:
            top_cats = cat_df.head(10).sort_values(by="detections", ascending=True)
            fig_cat = px.bar(
                top_cats,
                x="detections",
                y="category",
                orientation="h",
                color="avg_confidence",
                color_continuous_scale=["#38BDF8", "#2563EB", "#EF4444"],
                labels={"detections": "Detections", "category": "Moderation Category", "avg_confidence": "Avg Conf (%)"},
            )
            style_plotly_figure(fig_cat, "Top Detected Rekognition Categories")
            st.plotly_chart(fig_cat, width="stretch")
        else:
            st.info("No unsafe or review-tier categories have been detected across processed images.")

    col_b1, col_b2 = st.columns(2)

    with col_b1:
        conf_series = pd.to_numeric(df["max_confidence"], errors="coerce").fillna(0.0)
        fig_hist = go.Figure(
            data=[
                go.Histogram(
                    x=conf_series,
                    nbinsx=12,
                    marker_color="#2563EB",
                    opacity=0.88,
                    name="Images",
                )
            ]
        )
        fig_hist.add_vline(
            x=config.confidence_threshold_review,
            line_dash="dash",
            line_color="#F59E0B",
            annotation_text=f"Review ({config.confidence_threshold_review:.0f}%)",
        )
        fig_hist.add_vline(
            x=config.confidence_threshold_unsafe,
            line_dash="dash",
            line_color="#EF4444",
            annotation_text=f"Unsafe ({config.confidence_threshold_unsafe:.0f}%)",
        )
        fig_hist.update_layout(xaxis_title="Peak Confidence (%)", yaxis_title="Image Count")
        style_plotly_figure(fig_hist, "Confidence Score Distribution & Thresholds")
        st.plotly_chart(fig_hist, width="stretch")

    with col_b2:
        trend_df = summary["daily_trends"]
        if not trend_df.empty:
            fig_trend = px.bar(
                trend_df,
                x="upload_date",
                y="count",
                color="moderation_status",
                barmode="stack",
                color_discrete_map={**{k: v["accent"] for k, v in STATUS_PALETTE.items()}, "UNKNOWN": "#94A3B8"},
                labels={"upload_date": "Upload Date (UTC)", "count": "Images Processed", "moderation_status": "Status"},
            )
            style_plotly_figure(fig_trend, "Daily Image Moderation Volume Trend")
            st.plotly_chart(fig_trend, width="stretch")
        else:
            st.info("Insufficient timestamp data to render daily trend chart.")


# ------------------------------------------------------------------------------
# Page F: About Project
# ------------------------------------------------------------------------------
def render_about_page(config: ProjectConfig) -> None:
    """Render project overview, architecture, objectives, tech stack, and safe config."""
    render_hero_header(config)

    col_ov, col_prob = st.columns(2)
    with col_ov:
        st.markdown(
            """
            <div class="ps-card">
                <h4 style="margin-top:0; color:#0A1128;">Project Overview</h4>
                <p style="color:#334155; font-size:0.92rem; line-height:1.6;">
                    <b>Pixel Shield AI</b> is a serverless, event-driven cloud image moderation platform built
                    on Amazon Web Services. Whenever a user uploads an image, Amazon S3 automatically triggers an
                    AWS Lambda function that invokes Amazon Rekognition to evaluate moderation labels and confidence
                    scores, archives structured JSON outputs to S3, and surfaces real-time insights via Amazon Athena
                    and Streamlit.
                </p>
            </div>
            """,
            unsafe_allow_html=True,
        )
    with col_prob:
        st.markdown(
            """
            <div class="ps-card">
                <h4 style="margin-top:0; color:#0A1128;">Problem Statement</h4>
                <p style="color:#334155; font-size:0.92rem; line-height:1.6;">
                    Social platforms, forums, and e-commerce marketplaces receive huge volumes of user-uploaded images.
                    Manual content moderation is slow, expensive, error-prone, and impossible to scale reliably.
                    Pixel Shield AI automates first-line screening with deterministic threshold rules (Safe, Review Required,
                    Unsafe), minimizing manual workload while preserving human-in-the-loop review for borderline cases.
                </p>
            </div>
            """,
            unsafe_allow_html=True,
        )

    st.markdown('<div class="ps-section-title">Mandatory Cloud & AI Technology Stack</div>', unsafe_allow_html=True)
    tech_items = [
        ("Amazon S3", "Stores uploaded images (uploads/), Lambda JSON outputs (results/), and Athena query files (athena-results/)."),
        ("AWS Lambda", "Serverless Python compute triggered automatically by S3 ObjectCreated events on uploads/."),
        ("Amazon Rekognition", "AI computer vision DetectModerationLabels API identifying unsafe categories and confidence scores."),
        ("AWS IAM", "Enforces least-privilege access for Lambda execution and Streamlit dashboard queries."),
        ("Amazon Athena", "Serverless SQL engine + AWS Glue Data Catalog querying JSON moderation records in S3."),
        ("Python & Boto3", "Core application language and official AWS SDK connecting Streamlit, S3, Athena, and Rekognition."),
        ("Streamlit & Plotly", "Responsive dark-navy & electric-blue interactive dashboard for upload, history, and analytics."),
        ("GitHub", "Version control and collaboration repository hosting source code, IAM policies, SQL, and docs."),
    ]
    t_cols = st.columns(4)
    for idx, (title, desc) in enumerate(tech_items):
        with t_cols[idx % 4]:
            st.markdown(
                f"""
                <div class="ps-card" style="min-height:138px;">
                    <div style="font-weight:800; color:#1D4ED8; font-size:0.96rem; margin-bottom:0.35rem;">{html.escape(title)}</div>
                    <div style="font-size:0.83rem; color:#475569; line-height:1.45;">{html.escape(desc)}</div>
                </div>
                """,
                unsafe_allow_html=True,
            )

    col_obj, col_cfg = st.columns([1.2, 1])
    with col_obj:
        st.markdown('<div class="ps-section-title">Key Project Objectives</div>', unsafe_allow_html=True)
        objectives = [
            "Automatically upload validated JPG/JPEG/PNG images to Amazon S3.",
            "Trigger AWS Lambda automatically on new image uploads without recursion.",
            "Detect unsafe image content using Amazon Rekognition DetectModerationLabels.",
            "Generate structured moderation labels and confidence scores.",
            "Classify images into Safe, Review Required, and Unsafe using configurable thresholds.",
            "Persist compact Athena-compatible JSON results in a dedicated S3 prefix.",
            "Query historical and analytics moderation data directly via Amazon Athena SQL.",
            "Provide an enterprise-grade Streamlit dashboard with history, filtering, and charts.",
            "Follow AWS security best practices with least-privilege IAM and zero hardcoded keys.",
            "Provide complete beginner-friendly setup, testing, and deployment documentation.",
        ]
        items_html = "".join(f"<li style='margin-bottom:0.35rem;'>{html.escape(o)}</li>" for o in objectives)
        st.markdown(
            f"""
            <div class="ps-card">
                <ol style="margin:0; padding-left:1.25rem; color:#334155; font-size:0.88rem; line-height:1.5;">
                    {items_html}
                </ol>
            </div>
            """,
            unsafe_allow_html=True,
        )

    with col_cfg:
        st.markdown('<div class="ps-section-title">Active Runtime Configuration</div>', unsafe_allow_html=True)
        safe_cfg = config.get_safe_summary()
        cfg_df = pd.DataFrame(
            [{"Setting": k, "Configured Value": v} for k, v in safe_cfg.items()]
        )
        st.dataframe(cfg_df, width="stretch", hide_index=True)
        st.caption("AWS credentials and secret tokens are never exposed in the dashboard UI.")


def main() -> None:
    """Main entry point for the Pixel Shield AI Streamlit application."""
    page_icon = str(LOGO_PATH) if LOGO_PATH.exists() else "🛡️"
    st.set_page_config(
        page_title="Pixel Shield AI | Automated Image Moderation",
        page_icon=page_icon,
        layout="wide",
        initial_sidebar_state="expanded",
    )
    st.markdown(get_custom_css(), unsafe_allow_html=True)

    init_session_state()
    config = load_config()
    service = AWSModerationService(config=config)

    active_page = render_sidebar(config, service)

    if active_page == "Home / Overview":
        render_home_page(config, service)
    elif active_page == "Image Upload":
        render_upload_page(config, service)
    elif active_page == "Image Moderation Results":
        render_results_page(config, service)
    elif active_page == "Image History":
        render_history_page(config, service)
    elif active_page == "Analytics":
        render_analytics_page(config, service)
    elif active_page == "About Project":
        render_about_page(config)


if __name__ == "__main__":
    main()
