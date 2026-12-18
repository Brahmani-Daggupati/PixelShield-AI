"""
Pixel Shield AI - Centralized Project Configuration Module.

Loads non-secret settings and optional environment overrides from `.env`
using `python-dotenv` without exposing AWS credentials in the frontend.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Dict, List, Tuple

from dotenv import load_dotenv

# Resolve project root directory and load .env if present (never overrides real env vars)
PROJECT_ROOT = Path(__file__).resolve().parent.parent
ENV_FILE_PATH = PROJECT_ROOT / ".env"
load_dotenv(dotenv_path=ENV_FILE_PATH, override=False)

PLACEHOLDER_BUCKETS = {
    "",
    "pixel-shield-ai-demo-bucket",
    "pixel-shield-ai-your-unique-id",
    "your-s3-bucket-name",
    "YOUR_S3_BUCKET_NAME",
}


def normalize_s3_prefix(prefix: str, default: str) -> str:
    """Ensure an S3 prefix has no leading slash and ends with a trailing slash."""
    cleaned = (prefix or default).strip().lstrip("/")
    if not cleaned:
        cleaned = default.strip().lstrip("/")
    if not cleaned.endswith("/"):
        cleaned = f"{cleaned}/"
    return cleaned


def _parse_int(env_name: str, default: int, minimum: int = 1) -> int:
    raw = os.environ.get(env_name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
        return max(value, minimum)
    except ValueError:
        return default


def _parse_float(env_name: str, default: float, minimum: float = 0.0, maximum: float = 100.0) -> float:
    raw = os.environ.get(env_name, "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
        return min(max(value, minimum), maximum)
    except ValueError:
        return default


@dataclass(frozen=True)
class ProjectConfig:
    """Immutable runtime configuration for Pixel Shield AI."""

    # Brand Identity
    project_name: str = "PIXEL SHIELD AI"
    official_title: str = "Cloud-Based Automated Image Moderation Pipeline Using AWS Rekognition"
    tagline: str = "Smart Vision. Safer Digital World."

    # AWS Region & Profile (credentials are handled securely via Boto3 chain)
    aws_region: str = "us-east-1"
    aws_profile: str = ""

    # Amazon S3 Settings
    s3_bucket_name: str = ""
    s3_results_bucket: str = ""
    s3_upload_prefix: str = "uploads/"
    s3_results_prefix: str = "results/"
    s3_athena_prefix: str = "athena-results/"
    athena_output_location_override: str = ""

    # Amazon Athena & Glue Data Catalog Settings
    athena_database: str = "pixel_shield_db"
    athena_table: str = "moderation_results"
    athena_workgroup: str = "primary"
    athena_poll_interval_seconds: float = 1.0
    athena_query_timeout_seconds: int = 45

    # Upload Validation & Moderation Thresholds
    max_file_size_mb: int = 10
    allowed_extensions: Tuple[str, ...] = (".jpg", ".jpeg", ".png")
    confidence_threshold_unsafe: float = 80.0
    confidence_threshold_review: float = 50.0
    rekognition_min_confidence: float = 50.0

    @property
    def effective_results_bucket(self) -> str:
        """Bucket used for storing Lambda JSON moderation results."""
        return self.s3_results_bucket or self.s3_bucket_name

    @property
    def athena_output_location(self) -> str:
        """Full S3 URI where Amazon Athena writes query result artifacts."""
        if self.athena_output_location_override:
            uri = self.athena_output_location_override.rstrip("/")
            return f"{uri}/"
        if not self.s3_bucket_name:
            return ""
        return f"s3://{self.s3_bucket_name}/{self.s3_athena_prefix}"

    @property
    def max_file_size_bytes(self) -> int:
        """Maximum allowed upload size in bytes."""
        return self.max_file_size_mb * 1024 * 1024

    @property
    def is_bucket_configured(self) -> bool:
        """True if S3_BUCKET_NAME has been customized away from placeholder values."""
        return self.s3_bucket_name.strip() not in PLACEHOLDER_BUCKETS

    def validate(self) -> List[str]:
        """Return a list of configuration issues or warnings without leaking secrets."""
        issues: List[str] = []
        if not self.aws_region:
            issues.append("AWS_REGION is not configured (recommended: us-east-1).")
        if not self.is_bucket_configured:
            issues.append(
                "S3_BUCKET_NAME is not configured or still uses a placeholder value. "
                "Update S3_BUCKET_NAME in your .env file."
            )
        if self.s3_upload_prefix == self.s3_results_prefix and (
            self.s3_bucket_name == self.effective_results_bucket
        ):
            issues.append(
                "S3_UPLOAD_PREFIX and S3_RESULTS_PREFIX must be distinct in the same bucket "
                "to prevent recursive Lambda execution."
            )
        if self.confidence_threshold_review > self.confidence_threshold_unsafe:
            issues.append(
                "CONFIDENCE_THRESHOLD_REVIEW cannot exceed CONFIDENCE_THRESHOLD_UNSAFE."
            )
        if self.max_file_size_mb > 15:
            issues.append(
                "MAX_FILE_SIZE_MB exceeds Amazon Rekognition's 15 MB S3 object limit."
            )
        return issues

    def get_safe_summary(self) -> Dict[str, str]:
        """Return non-sensitive configuration metadata safe for UI display."""
        return {
            "AWS Region": self.aws_region,
            "AWS Profile": self.aws_profile or "(Default Credential Chain / IAM Role)",
            "S3 Bucket": self.s3_bucket_name or "Not Configured",
            "Upload Prefix": self.s3_upload_prefix,
            "Results Prefix": self.s3_results_prefix,
            "Athena Output URI": self.athena_output_location or "Not Configured",
            "Athena Database": self.athena_database,
            "Athena Table": self.athena_table,
            "Athena Workgroup": self.athena_workgroup,
            "Max Upload Size": f"{self.max_file_size_mb} MB",
            "Unsafe Threshold": f">= {self.confidence_threshold_unsafe:.1f}%",
            "Review Required Threshold": f">= {self.confidence_threshold_review:.1f}%",
        }


def load_config() -> ProjectConfig:
    """Load configuration from environment variables and `.env` file."""
    load_dotenv(dotenv_path=ENV_FILE_PATH, override=False)

    aws_region = os.environ.get("AWS_REGION", "us-east-1").strip() or "us-east-1"
    aws_profile = os.environ.get("AWS_PROFILE", "").strip()
    s3_bucket_name = os.environ.get("S3_BUCKET_NAME", "").strip()
    s3_results_bucket = os.environ.get("S3_RESULTS_BUCKET", "").strip()
    s3_upload_prefix = normalize_s3_prefix(os.environ.get("S3_UPLOAD_PREFIX", "uploads/"), "uploads/")
    s3_results_prefix = normalize_s3_prefix(os.environ.get("S3_RESULTS_PREFIX", "results/"), "results/")
    s3_athena_prefix = normalize_s3_prefix(os.environ.get("S3_ATHENA_PREFIX", "athena-results/"), "athena-results/")
    athena_output_override = os.environ.get("ATHENA_OUTPUT_LOCATION", "").strip()

    athena_database = os.environ.get("ATHENA_DATABASE", "pixel_shield_db").strip() or "pixel_shield_db"
    athena_table = os.environ.get("ATHENA_TABLE", "moderation_results").strip() or "moderation_results"
    athena_workgroup = os.environ.get("ATHENA_WORKGROUP", "primary").strip() or "primary"

    max_file_size_mb = min(_parse_int("MAX_FILE_SIZE_MB", 10, minimum=1), 15)
    threshold_unsafe = _parse_float("CONFIDENCE_THRESHOLD_UNSAFE", 80.0, minimum=1.0, maximum=100.0)
    threshold_review = _parse_float("CONFIDENCE_THRESHOLD_REVIEW", 50.0, minimum=0.0, maximum=100.0)
    rekognition_min_conf = _parse_float(
        "REKOGNITION_MIN_CONFIDENCE",
        min(threshold_review, 50.0),
        minimum=0.0,
        maximum=100.0,
    )
    poll_interval = _parse_float("ATHENA_POLL_INTERVAL_SECONDS", 1.0, minimum=0.2, maximum=10.0)
    query_timeout = _parse_int("ATHENA_QUERY_TIMEOUT_SECONDS", 45, minimum=5)

    return ProjectConfig(
        aws_region=aws_region,
        aws_profile=aws_profile,
        s3_bucket_name=s3_bucket_name,
        s3_results_bucket=s3_results_bucket,
        s3_upload_prefix=s3_upload_prefix,
        s3_results_prefix=s3_results_prefix,
        s3_athena_prefix=s3_athena_prefix,
        athena_output_location_override=athena_output_override,
        athena_database=athena_database,
        athena_table=athena_table,
        athena_workgroup=athena_workgroup,
        athena_poll_interval_seconds=poll_interval,
        athena_query_timeout_seconds=query_timeout,
        max_file_size_mb=max_file_size_mb,
        confidence_threshold_unsafe=threshold_unsafe,
        confidence_threshold_review=threshold_review,
        rekognition_min_confidence=rekognition_min_conf,
    )
