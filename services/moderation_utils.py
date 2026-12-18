"""
Pixel Shield AI - Image Validation, Result Parsing, and Analytics Helpers.

Provides pure, unit-testable helper functions for:
- Validating user-uploaded JPG/JPEG/PNG images (extension, size, Pillow integrity)
- Generating unique, collision-free S3 upload keys and deterministic result keys
- Parsing moderation labels JSON retrieved from Amazon Athena
- Computing real analytics aggregations for the Streamlit dashboard
"""

from __future__ import annotations

import io
import json
import os
import posixpath
import re
import uuid
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple

import pandas as pd
from PIL import Image, UnidentifiedImageError

VALID_MODERATION_STATUSES = ("SAFE", "UNSAFE", "REVIEW REQUIRED", "ERROR")
IMAGE_FORMAT_TO_CONTENT_TYPE = {
    "JPEG": "image/jpeg",
    "PNG": "image/png",
}


@dataclass(frozen=True)
class ImageValidationResult:
    """Structured outcome of validating an uploaded image file."""

    is_valid: bool
    error_message: str
    sanitized_filename: str
    content_type: str
    image_format: str
    width: int
    height: int
    size_bytes: int


def sanitize_filename(filename: str) -> str:
    """
    Sanitize an uploaded filename to prevent path traversal or unsafe S3 key characters.
    """
    base = os.path.basename((filename or "").replace("\\", "/")).strip()
    if not base:
        return "uploaded_image.jpg"
    stem, ext = os.path.splitext(base)
    safe_stem = re.sub(r"[^A-Za-z0-9._-]+", "_", stem).strip("._-") or "image"
    safe_ext = re.sub(r"[^A-Za-z0-9.]+", "", ext).lower()
    return f"{safe_stem[:80]}{safe_ext}"


def validate_uploaded_image(
    file_bytes: bytes,
    filename: str,
    max_size_mb: int = 10,
    allowed_extensions: Tuple[str, ...] = (".jpg", ".jpeg", ".png"),
) -> ImageValidationResult:
    """
    Validate file extension, size limits, and actual image header integrity via Pillow.

    Rejects empty files, oversized files, disallowed extensions, and non-image files
    renamed with a `.jpg`/`.png` extension.
    """
    sanitized = sanitize_filename(filename)
    ext = os.path.splitext(sanitized)[1].lower()
    allowed_normalized = tuple(e.lower() for e in allowed_extensions)

    if ext not in allowed_normalized:
        return ImageValidationResult(
            is_valid=False,
            error_message=(
                f"Unsupported file type '{ext or 'unknown'}'. "
                f"Only {', '.join(e.upper().lstrip('.') for e in allowed_normalized)} images are allowed."
            ),
            sanitized_filename=sanitized,
            content_type="",
            image_format="",
            width=0,
            height=0,
            size_bytes=len(file_bytes or b""),
        )

    if not file_bytes:
        return ImageValidationResult(
            is_valid=False,
            error_message="The uploaded file is empty (0 bytes). Please select a valid image.",
            sanitized_filename=sanitized,
            content_type="",
            image_format="",
            width=0,
            height=0,
            size_bytes=0,
        )

    size_bytes = len(file_bytes)
    max_bytes = max_size_mb * 1024 * 1024
    if size_bytes > max_bytes:
        size_mb = size_bytes / (1024 * 1024)
        return ImageValidationResult(
            is_valid=False,
            error_message=f"File size ({size_mb:.2f} MB) exceeds the {max_size_mb} MB limit.",
            sanitized_filename=sanitized,
            content_type="",
            image_format="",
            width=0,
            height=0,
            size_bytes=size_bytes,
        )

    try:
        with Image.open(io.BytesIO(file_bytes)) as img:
            img.verify()
        with Image.open(io.BytesIO(file_bytes)) as img:
            img_format = (img.format or "").upper()
            width, height = img.size
    except (UnidentifiedImageError, OSError, ValueError):
        return ImageValidationResult(
            is_valid=False,
            error_message="Invalid or corrupted image file. Please upload a valid JPG, JPEG, or PNG image.",
            sanitized_filename=sanitized,
            content_type="",
            image_format="",
            width=0,
            height=0,
            size_bytes=size_bytes,
        )

    if img_format not in IMAGE_FORMAT_TO_CONTENT_TYPE:
        return ImageValidationResult(
            is_valid=False,
            error_message=(
                f"Detected image format '{img_format or 'Unknown'}' is not supported by Pixel Shield AI. "
                "Please upload a genuine JPEG or PNG image."
            ),
            sanitized_filename=sanitized,
            content_type="",
            image_format=img_format,
            width=width,
            height=height,
            size_bytes=size_bytes,
        )

    return ImageValidationResult(
        is_valid=True,
        error_message="",
        sanitized_filename=sanitized,
        content_type=IMAGE_FORMAT_TO_CONTENT_TYPE[img_format],
        image_format=img_format,
        width=width,
        height=height,
        size_bytes=size_bytes,
    )


def generate_upload_s3_key(
    upload_prefix: str,
    sanitized_filename: str,
    now: Optional[datetime] = None,
    unique_id: Optional[str] = None,
) -> Tuple[str, str]:
    """
    Generate a unique S3 key under `upload_prefix` and a matching UTC ISO timestamp.

    Example: `uploads/20261216_163000_a1b2c3d4_sample.jpg`
    """
    utc_now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    ts_compact = utc_now.strftime("%Y%m%d_%H%M%S")
    ts_iso = utc_now.strftime("%Y-%m-%dT%H:%M:%SZ")
    short_id = (unique_id or uuid.uuid4().hex[:8]).lower()
    prefix = upload_prefix.strip().lstrip("/")
    if prefix and not prefix.endswith("/"):
        prefix = f"{prefix}/"
    s3_key = f"{prefix}{ts_compact}_{short_id}_{sanitized_filename}"
    return s3_key, ts_iso


def build_expected_result_key(
    s3_image_key: str,
    upload_prefix: str = "uploads/",
    results_prefix: str = "results/",
) -> str:
    """Compute the deterministic S3 JSON result key written by Lambda."""
    norm_upload = upload_prefix.strip().lstrip("/")
    if norm_upload and not norm_upload.endswith("/"):
        norm_upload = f"{norm_upload}/"
    norm_results = results_prefix.strip().lstrip("/")
    if norm_results and not norm_results.endswith("/"):
        norm_results = f"{norm_results}/"

    if s3_image_key.startswith(norm_upload):
        relative = s3_image_key[len(norm_upload) :]
    else:
        relative = posixpath.basename(s3_image_key)
    return f"{norm_results}{relative.lstrip('/')}.json"


def parse_moderation_labels(labels_json: Any) -> List[Dict[str, Any]]:
    """Parse `moderation_labels_json` from Athena safely into a list of label dicts."""
    if isinstance(labels_json, list):
        raw_list = labels_json
    elif isinstance(labels_json, str) and labels_json.strip():
        try:
            decoded = json.loads(labels_json)
            raw_list = decoded if isinstance(decoded, list) else []
        except json.JSONDecodeError:
            raw_list = []
    else:
        raw_list = []

    parsed: List[Dict[str, Any]] = []
    for item in raw_list:
        if not isinstance(item, dict):
            continue
        parsed.append(
            {
                "name": str(item.get("name", "Unknown")),
                "parent_name": str(item.get("parent_name", "")),
                "confidence": round(float(item.get("confidence", 0.0) or 0.0), 2),
                "taxonomy_level": int(item.get("taxonomy_level", 1) or 1),
            }
        )
    parsed.sort(key=lambda x: (-x["confidence"], x["taxonomy_level"], x["name"]))
    return parsed


def normalize_status(status: Any) -> str:
    """Normalize moderation status values consistently."""
    cleaned = str(status or "").strip().upper().replace("_", " ")
    if cleaned in VALID_MODERATION_STATUSES:
        return cleaned
    return "ERROR" if cleaned else "UNKNOWN"


def compute_analytics_summary(df: pd.DataFrame) -> Dict[str, Any]:
    """
    Compute real KPI counts, category frequencies, and trend series from an Athena DataFrame.

    Never fabricates or hardcodes synthetic statistics; returns zeroes/empty frames when
    no records exist.
    """
    if df is None or df.empty:
        return {
            "total": 0,
            "safe": 0,
            "unsafe": 0,
            "review_required": 0,
            "error": 0,
            "safe_rate": 0.0,
            "avg_max_confidence": 0.0,
            "peak_confidence": 0.0,
            "status_counts": pd.DataFrame(columns=["moderation_status", "count"]),
            "category_counts": pd.DataFrame(columns=["category", "detections", "avg_confidence", "peak_confidence"]),
            "daily_trends": pd.DataFrame(columns=["upload_date", "moderation_status", "count"]),
        }

    work = df.copy()
    work["moderation_status"] = work["moderation_status"].apply(normalize_status)
    work["max_confidence"] = pd.to_numeric(work.get("max_confidence", 0.0), errors="coerce").fillna(0.0)

    total = len(work)
    safe = int((work["moderation_status"] == "SAFE").sum())
    unsafe = int((work["moderation_status"] == "UNSAFE").sum())
    review_required = int((work["moderation_status"] == "REVIEW REQUIRED").sum())
    error = int((work["moderation_status"] == "ERROR").sum())
    safe_rate = round((safe / total) * 100.0, 1) if total > 0 else 0.0

    flagged = work[work["max_confidence"] > 0]
    avg_max_confidence = round(float(flagged["max_confidence"].mean()), 2) if not flagged.empty else 0.0
    peak_confidence = round(float(work["max_confidence"].max()), 2) if total > 0 else 0.0

    status_counts = (
        work["moderation_status"]
        .value_counts()
        .rename_axis("moderation_status")
        .reset_index(name="count")
    )

    # Aggregate moderation categories across parsed labels
    category_rows: List[Dict[str, Any]] = []
    for raw_labels in work.get("moderation_labels_parsed", []):
        if not isinstance(raw_labels, list):
            continue
        for lbl in raw_labels:
            category_rows.append(
                {
                    "category": lbl.get("name", "Unknown"),
                    "confidence": float(lbl.get("confidence", 0.0)),
                }
            )

    if category_rows:
        cat_df = pd.DataFrame(category_rows)
        category_counts = (
            cat_df.groupby("category", as_index=False)
            .agg(
                detections=("confidence", "count"),
                avg_confidence=("confidence", "mean"),
                peak_confidence=("confidence", "max"),
            )
            .sort_values(by=["detections", "avg_confidence"], ascending=[False, False])
        )
        category_counts["avg_confidence"] = category_counts["avg_confidence"].round(2)
        category_counts["peak_confidence"] = category_counts["peak_confidence"].round(2)
    else:
        category_counts = pd.DataFrame(columns=["category", "detections", "avg_confidence", "peak_confidence"])

    # Daily trends based on upload_timestamp
    trend_work = work.copy()
    trend_work["upload_date"] = trend_work["upload_timestamp"].astype(str).str.slice(0, 10)
    trend_work = trend_work[trend_work["upload_date"].str.match(r"^\d{4}-\d{2}-\d{2}$", na=False)]
    if not trend_work.empty:
        daily_trends = (
            trend_work.groupby(["upload_date", "moderation_status"], as_index=False)
            .size()
            .rename(columns={"size": "count"})
            .sort_values(by="upload_date")
        )
    else:
        daily_trends = pd.DataFrame(columns=["upload_date", "moderation_status", "count"])

    return {
        "total": total,
        "safe": safe,
        "unsafe": unsafe,
        "review_required": review_required,
        "error": error,
        "safe_rate": safe_rate,
        "avg_max_confidence": avg_max_confidence,
        "peak_confidence": peak_confidence,
        "status_counts": status_counts,
        "category_counts": category_counts,
        "daily_trends": daily_trends,
    }
