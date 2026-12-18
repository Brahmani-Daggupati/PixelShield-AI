"""
Pixel Shield AI - AWS Lambda Image Moderation Handler.

Triggered automatically by Amazon S3 ObjectCreated events on the designated
uploads prefix (default: `uploads/`). Analyzes uploaded JPG/JPEG/PNG images
using Amazon Rekognition `DetectModerationLabels`, classifies each image into
SAFE, REVIEW REQUIRED, or UNSAFE using configurable confidence thresholds,
and stores single-line JSON results in a separate S3 results prefix
(default: `results/`) compatible with Amazon Athena.

Note: This module is intentionally self-contained using only Python standard
library modules and built-in AWS Lambda `boto3` so it can be deployed directly
into AWS Lambda without custom layers or third-party dependencies.
"""

from __future__ import annotations

import json
import logging
import os
import posixpath
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import unquote_plus

import boto3
from botocore.exceptions import BotoCoreError, ClientError

logger = logging.getLogger(__name__)
logger.setLevel(logging.INFO)

SUPPORTED_EXTENSIONS = (".jpg", ".jpeg", ".png")

STATUS_SAFE = "SAFE"
STATUS_UNSAFE = "UNSAFE"
STATUS_REVIEW_REQUIRED = "REVIEW REQUIRED"
STATUS_ERROR = "ERROR"

PROCESSING_COMPLETED = "COMPLETED"
PROCESSING_FAILED = "FAILED"


def normalize_prefix(prefix: str, default: str) -> str:
    """Normalize an S3 key prefix to have no leading slash and one trailing slash."""
    cleaned = (prefix or default).strip().lstrip("/")
    if not cleaned:
        cleaned = default.strip().lstrip("/")
    if not cleaned.endswith("/"):
        cleaned = f"{cleaned}/"
    return cleaned


def _get_float_env(name: str, default: float) -> float:
    raw = os.environ.get(name, "").strip()
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        logger.warning("Invalid float value for %s; falling back to %.2f", name, default)
        return default


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _sanitize_error_message(exc: Exception) -> str:
    """Extract a clean, non-sensitive error description suitable for logs and UI."""
    if isinstance(exc, ClientError):
        err = exc.response.get("Error", {})
        code = err.get("Code", "AWSClientError")
        message = err.get("Message", "An AWS service error occurred.")
        return f"{code}: {message}"
    return f"{type(exc).__name__}: {str(exc)}"


def build_result_key(object_key: str, upload_prefix: str, results_prefix: str) -> str:
    """Map `uploads/<name>` to `results/<name>.json` deterministically."""
    if object_key.startswith(upload_prefix):
        relative_part = object_key[len(upload_prefix) :]
    else:
        relative_part = posixpath.basename(object_key)
    relative_part = relative_part.lstrip("/")
    return f"{results_prefix}{relative_part}.json"


def is_eligible_upload_key(
    object_key: str,
    source_bucket: str,
    target_bucket: str,
    upload_prefix: str,
    results_prefix: str,
) -> Tuple[bool, str]:
    """
    Validate S3 object key to prevent recursive Lambda execution.

    Returns `(True, "")` if eligible for moderation processing, or `(False, reason)`
    when the event should be skipped cleanly.
    """
    if not object_key or object_key.endswith("/"):
        return False, "Skipped empty key or folder marker object."

    if source_bucket == target_bucket and upload_prefix == results_prefix:
        return False, "Configuration error: upload and results prefixes are identical in the same bucket."

    if object_key.startswith(results_prefix):
        return False, f"Skipped object inside results prefix ({results_prefix}) to prevent recursion."

    if not object_key.startswith(upload_prefix):
        return False, f"Skipped object outside upload prefix ({upload_prefix})."

    return True, ""


def classify_moderation_labels(
    raw_labels: List[Dict[str, Any]],
    threshold_unsafe: float = 80.0,
    threshold_review: float = 50.0,
) -> Dict[str, Any]:
    """
    Normalize Amazon Rekognition moderation labels and apply classification thresholds.

    Classification rules:
    - SAFE: No relevant moderation labels meet or exceed `threshold_review`.
    - UNSAFE: At least one label meets or exceeds `threshold_unsafe`.
    - REVIEW REQUIRED: Labels meet `threshold_review` but are below `threshold_unsafe`.
    """
    normalized_labels: List[Dict[str, Any]] = []
    for item in raw_labels or []:
        name = str(item.get("Name", "Unknown")).strip() or "Unknown"
        parent_name = str(item.get("ParentName", "")).strip()
        confidence = round(float(item.get("Confidence", 0.0)), 2)
        taxonomy_level = int(item.get("TaxonomyLevel", 1 if not parent_name else 2))
        normalized_labels.append(
            {
                "name": name,
                "parent_name": parent_name,
                "confidence": confidence,
                "taxonomy_level": taxonomy_level,
            }
        )

    # Sort highest confidence first, with parent labels prioritized on ties
    normalized_labels.sort(key=lambda x: (-x["confidence"], x["taxonomy_level"], x["name"]))

    relevant_labels = [lbl for lbl in normalized_labels if lbl["confidence"] >= threshold_review]

    if not relevant_labels:
        moderation_status = STATUS_SAFE
        max_confidence = 0.0
        avg_confidence = 0.0
        primary_category = "None"
    else:
        max_confidence = round(max(lbl["confidence"] for lbl in relevant_labels), 2)
        avg_confidence = round(
            sum(lbl["confidence"] for lbl in relevant_labels) / len(relevant_labels),
            2,
        )
        if max_confidence >= threshold_unsafe:
            moderation_status = STATUS_UNSAFE
        else:
            moderation_status = STATUS_REVIEW_REQUIRED

        top_parent = next((lbl for lbl in relevant_labels if not lbl["parent_name"]), None)
        if top_parent is not None:
            primary_category = top_parent["name"]
        else:
            primary_category = relevant_labels[0]["parent_name"] or relevant_labels[0]["name"]

    label_names = [lbl["name"] for lbl in relevant_labels]
    confidence_scores = [lbl["confidence"] for lbl in relevant_labels]

    return {
        "moderation_status": moderation_status,
        "primary_category": primary_category,
        "max_confidence": max_confidence,
        "avg_confidence": avg_confidence,
        "label_count": len(relevant_labels),
        "moderation_labels": relevant_labels,
        "label_names": label_names,
        "confidence_scores": confidence_scores,
        "moderation_labels_json": json.dumps(relevant_labels, separators=(",", ":")),
    }


def _extract_object_metadata(
    s3_client: Any,
    bucket: str,
    object_key: str,
    fallback_size: int,
) -> Tuple[str, str, int]:
    """Fetch original filename, upload timestamp, and object size via S3 HeadObject."""
    default_filename = posixpath.basename(object_key)
    default_timestamp = _utc_now_iso()
    image_size_bytes = fallback_size

    try:
        head = s3_client.head_object(Bucket=bucket, Key=object_key)
        metadata = head.get("Metadata", {}) or {}
        original_filename = metadata.get("original-filename") or default_filename
        upload_ts = metadata.get("upload-timestamp")
        if not upload_ts and head.get("LastModified"):
            upload_ts = head["LastModified"].astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        image_size_bytes = int(head.get("ContentLength", fallback_size) or fallback_size)
        return original_filename, upload_ts or default_timestamp, image_size_bytes
    except (ClientError, BotoCoreError) as exc:
        logger.warning("Could not read S3 HeadObject metadata for %s: %s", object_key, _sanitize_error_message(exc))
        return default_filename, default_timestamp, image_size_bytes


def _write_json_result(s3_client: Any, bucket: str, result_key: str, record: Dict[str, Any]) -> None:
    """
    Write a single-line JSON result record to S3 for Amazon Athena compatibility.

    Amazon Athena's JsonSerDe treats each newline as a separate row, so results
    must be serialized compactly without multi-line indentation.
    """
    body = json.dumps(record, separators=(",", ":")) + "\n"
    s3_client.put_object(
        Bucket=bucket,
        Key=result_key,
        Body=body.encode("utf-8"),
        ContentType="application/json",
    )


def process_s3_record(
    record: Dict[str, Any],
    s3_client: Any,
    rekognition_client: Any,
    upload_prefix: str,
    results_prefix: str,
    results_bucket_override: str = "",
    threshold_unsafe: float = 80.0,
    threshold_review: float = 50.0,
    rekognition_min_confidence: float = 50.0,
) -> Dict[str, Any]:
    """Process a single S3 event record through Rekognition and persist JSON output."""
    s3_info = record.get("s3", {})
    source_bucket = s3_info.get("bucket", {}).get("name", "")
    raw_key = s3_info.get("object", {}).get("key", "")
    object_key = unquote_plus(raw_key)
    event_size = int(s3_info.get("object", {}).get("size", 0) or 0)

    target_bucket = results_bucket_override or source_bucket

    eligible, skip_reason = is_eligible_upload_key(
        object_key=object_key,
        source_bucket=source_bucket,
        target_bucket=target_bucket,
        upload_prefix=upload_prefix,
        results_prefix=results_prefix,
    )
    if not eligible:
        logger.info("%s (key=%s)", skip_reason, object_key)
        return {"status": "SKIPPED", "s3_image_key": object_key, "reason": skip_reason}

    result_key = build_result_key(object_key, upload_prefix, results_prefix)
    image_filename, upload_timestamp, image_size_bytes = _extract_object_metadata(
        s3_client=s3_client,
        bucket=source_bucket,
        object_key=object_key,
        fallback_size=event_size,
    )

    extension = posixpath.splitext(object_key)[1].lower()
    if extension not in SUPPORTED_EXTENSIONS:
        error_msg = (
            f"Unsupported image extension '{extension or 'none'}'. "
            f"Allowed formats: {', '.join(SUPPORTED_EXTENSIONS)}."
        )
        result_record = {
            "image_filename": image_filename,
            "s3_image_key": object_key,
            "s3_result_key": result_key,
            "upload_timestamp": upload_timestamp,
            "processing_timestamp": _utc_now_iso(),
            "moderation_status": STATUS_ERROR,
            "primary_category": "Validation Error",
            "max_confidence": 0.0,
            "avg_confidence": 0.0,
            "label_count": 0,
            "moderation_labels": [],
            "label_names": [],
            "confidence_scores": [],
            "moderation_labels_json": "[]",
            "processing_status": PROCESSING_FAILED,
            "error_message": error_msg,
            "threshold_unsafe": threshold_unsafe,
            "threshold_review": threshold_review,
            "image_size_bytes": image_size_bytes,
            "rekognition_model_version": "",
        }
        _write_json_result(s3_client, target_bucket, result_key, result_record)
        return result_record

    if image_size_bytes <= 0:
        error_msg = "Uploaded S3 image object is empty (0 bytes) or inaccessible."
        result_record = {
            "image_filename": image_filename,
            "s3_image_key": object_key,
            "s3_result_key": result_key,
            "upload_timestamp": upload_timestamp,
            "processing_timestamp": _utc_now_iso(),
            "moderation_status": STATUS_ERROR,
            "primary_category": "Invalid Object",
            "max_confidence": 0.0,
            "avg_confidence": 0.0,
            "label_count": 0,
            "moderation_labels": [],
            "label_names": [],
            "confidence_scores": [],
            "moderation_labels_json": "[]",
            "processing_status": PROCESSING_FAILED,
            "error_message": error_msg,
            "threshold_unsafe": threshold_unsafe,
            "threshold_review": threshold_review,
            "image_size_bytes": image_size_bytes,
            "rekognition_model_version": "",
        }
        _write_json_result(s3_client, target_bucket, result_key, result_record)
        return result_record

    try:
        rekognition_response = rekognition_client.detect_moderation_labels(
            Image={"S3Object": {"Bucket": source_bucket, "Name": object_key}},
            MinConfidence=rekognition_min_confidence,
        )
        raw_labels = rekognition_response.get("ModerationLabels", [])
        model_version = str(rekognition_response.get("ModerationModelVersion", ""))

        classified = classify_moderation_labels(
            raw_labels=raw_labels,
            threshold_unsafe=threshold_unsafe,
            threshold_review=threshold_review,
        )

        result_record = {
            "image_filename": image_filename,
            "s3_image_key": object_key,
            "s3_result_key": result_key,
            "upload_timestamp": upload_timestamp,
            "processing_timestamp": _utc_now_iso(),
            "moderation_status": classified["moderation_status"],
            "primary_category": classified["primary_category"],
            "max_confidence": classified["max_confidence"],
            "avg_confidence": classified["avg_confidence"],
            "label_count": classified["label_count"],
            "moderation_labels": classified["moderation_labels"],
            "label_names": classified["label_names"],
            "confidence_scores": classified["confidence_scores"],
            "moderation_labels_json": classified["moderation_labels_json"],
            "processing_status": PROCESSING_COMPLETED,
            "error_message": "",
            "threshold_unsafe": threshold_unsafe,
            "threshold_review": threshold_review,
            "image_size_bytes": image_size_bytes,
            "rekognition_model_version": model_version,
        }
        _write_json_result(s3_client, target_bucket, result_key, result_record)
        logger.info(
            "Processed image=%s status=%s max_confidence=%.2f result_key=%s",
            object_key,
            classified["moderation_status"],
            classified["max_confidence"],
            result_key,
        )
        return result_record

    except (ClientError, BotoCoreError, Exception) as exc:
        error_msg = _sanitize_error_message(exc)
        logger.error("Failed to moderate image %s: %s", object_key, error_msg)
        result_record = {
            "image_filename": image_filename,
            "s3_image_key": object_key,
            "s3_result_key": result_key,
            "upload_timestamp": upload_timestamp,
            "processing_timestamp": _utc_now_iso(),
            "moderation_status": STATUS_ERROR,
            "primary_category": "Processing Error",
            "max_confidence": 0.0,
            "avg_confidence": 0.0,
            "label_count": 0,
            "moderation_labels": [],
            "label_names": [],
            "confidence_scores": [],
            "moderation_labels_json": "[]",
            "processing_status": PROCESSING_FAILED,
            "error_message": error_msg,
            "threshold_unsafe": threshold_unsafe,
            "threshold_review": threshold_review,
            "image_size_bytes": image_size_bytes,
            "rekognition_model_version": "",
        }
        try:
            _write_json_result(s3_client, target_bucket, result_key, result_record)
        except (ClientError, BotoCoreError) as write_exc:
            logger.error(
                "Unable to persist error JSON to %s: %s",
                result_key,
                _sanitize_error_message(write_exc),
            )
        return result_record


def lambda_handler(
    event: Dict[str, Any],
    context: Any = None,
    s3_client: Optional[Any] = None,
    rekognition_client: Optional[Any] = None,
) -> Dict[str, Any]:
    """
    AWS Lambda entry point for S3 ObjectCreated image moderation events.

    Supports dependency injection of `s3_client` and `rekognition_client`
    for isolated automated testing while defaulting to standard Boto3 clients
    in production AWS Lambda execution.
    """
    region = os.environ.get("AWS_REGION", "us-east-1").strip() or "us-east-1"
    upload_prefix = normalize_prefix(os.environ.get("UPLOAD_PREFIX", "uploads/"), "uploads/")
    results_prefix = normalize_prefix(os.environ.get("RESULTS_PREFIX", "results/"), "results/")
    results_bucket_override = os.environ.get("RESULTS_BUCKET", "").strip()
    threshold_unsafe = _get_float_env("CONFIDENCE_THRESHOLD_UNSAFE", 80.0)
    threshold_review = _get_float_env("CONFIDENCE_THRESHOLD_REVIEW", 50.0)
    rekognition_min_conf = _get_float_env("REKOGNITION_MIN_CONFIDENCE", min(threshold_review, 50.0))

    s3 = s3_client or boto3.client("s3", region_name=region)
    rekognition = rekognition_client or boto3.client("rekognition", region_name=region)

    records = event.get("Records", []) if isinstance(event, dict) else []
    if not records:
        logger.warning("Received event with no S3 Records.")
        return {
            "statusCode": 200,
            "body": json.dumps({"processed": 0, "results": []}),
        }

    outcomes: List[Dict[str, Any]] = []
    for record in records:
        outcome = process_s3_record(
            record=record,
            s3_client=s3,
            rekognition_client=rekognition,
            upload_prefix=upload_prefix,
            results_prefix=results_prefix,
            results_bucket_override=results_bucket_override,
            threshold_unsafe=threshold_unsafe,
            threshold_review=threshold_review,
            rekognition_min_confidence=rekognition_min_conf,
        )
        outcomes.append(outcome)

    return {
        "statusCode": 200,
        "body": json.dumps(
            {
                "processed": len(outcomes),
                "results": [
                    {
                        "s3_image_key": item.get("s3_image_key", ""),
                        "moderation_status": item.get("moderation_status", item.get("status", "")),
                        "processing_status": item.get("processing_status", item.get("status", "")),
                    }
                    for item in outcomes
                ],
            }
        ),
    }
