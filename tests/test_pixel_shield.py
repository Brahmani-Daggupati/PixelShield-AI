"""
Pixel Shield AI - Comprehensive Automated Test Suite (Tests 1 through 15).

Covers:
  1. Uploading a valid image
  2. Uploading an unsupported / corrupted / oversized file
  3. Uploading multiple images without key collisions
  4. Automatic Lambda S3 trigger + recursion prevention
  5. Rekognition moderation-label extraction
  6. Confidence score generation & ranking
  7. Safe image classification
  8. Unsafe image classification
  9. Review Required image classification
 10. Saving single-line Athena-compatible JSON results to S3 (without modifying original)
 11. Athena SQL query execution & result pagination
 12. Dashboard result retrieval by S3 key
 13. Image history filtering, searching, sorting, and analytics calculation
 14. AWS permission & credential error handling (without secret exposure)
 15. Invalid or inaccessible S3 object handling

Note on test boundaries:
- Local automated tests use synthetic Pillow images, Moto (`@mock_aws`) for S3/STS,
  and deterministic mocks for Amazon Rekognition `DetectModerationLabels` and Amazon
  Athena query responses so all 15 scenarios run offline without AWS charges.
- Real end-to-end AWS cloud tests (marked `live_aws`) require an actual AWS account
  with deployed S3 Event Notifications, Lambda, Rekognition, and Glue/Athena table.
  Enable them with: `RUN_LIVE_AWS_TESTS=1 pytest -m live_aws`.
"""

from __future__ import annotations

import io
import json
import os
from pathlib import Path
from typing import Any, Dict, List
from unittest.mock import MagicMock

import boto3
import pandas as pd
import pytest
from botocore.exceptions import ClientError, NoCredentialsError
from moto import mock_aws
from PIL import Image, ImageDraw

import lambda_function
from config.project_config import ProjectConfig
from services.aws_service import (
    AWSModerationService,
    AWSServiceError,
    format_athena_parameter,
    sanitize_aws_error,
)
from services.moderation_utils import (
    build_expected_result_key,
    compute_analytics_summary,
    validate_uploaded_image,
)

TEST_BUCKET = "pixel-shield-test-bucket"
TEST_REGION = "us-east-1"


def create_synthetic_image_bytes(
    fmt: str = "JPEG",
    size: tuple[int, int] = (240, 160),
    color: tuple[int, int, int] = (37, 99, 235),
) -> bytes:
    """Create a clean synthetic geometric test image in memory (no explicit content)."""
    img = Image.new("RGB", size, color=color)
    draw = ImageDraw.Draw(img)
    draw.rectangle([20, 20, size[0] - 20, size[1] - 20], outline=(255, 255, 255), width=4)
    draw.ellipse([size[0] // 3, size[1] // 3, 2 * size[0] // 3, 2 * size[1] // 3], fill=(14, 165, 233))
    buffer = io.BytesIO()
    img.save(buffer, format=fmt)
    return buffer.getvalue()


def make_test_config(bucket_name: str = TEST_BUCKET) -> ProjectConfig:
    """Create an isolated ProjectConfig for tests."""
    return ProjectConfig(
        aws_region=TEST_REGION,
        s3_bucket_name=bucket_name,
        s3_upload_prefix="uploads/",
        s3_results_prefix="results/",
        s3_athena_prefix="athena-results/",
        athena_database="pixel_shield_db",
        athena_table="moderation_results",
        athena_workgroup="primary",
        athena_poll_interval_seconds=0.01,
        athena_query_timeout_seconds=5,
        max_file_size_mb=5,
        confidence_threshold_unsafe=80.0,
        confidence_threshold_review=50.0,
        rekognition_min_confidence=50.0,
    )


def make_s3_event(bucket: str, key: str, size: int = 1024) -> Dict[str, Any]:
    """Construct a realistic Amazon S3 ObjectCreated Lambda event payload."""
    return {
        "Records": [
            {
                "eventSource": "aws:s3",
                "eventName": "ObjectCreated:Put",
                "s3": {
                    "bucket": {"name": bucket},
                    "object": {"key": key, "size": size},
                },
            }
        ]
    }


# ------------------------------------------------------------------------------
# Test Cases 1–3: Image Validation & S3 Upload
# ------------------------------------------------------------------------------
def test_01_valid_image_validation_and_s3_upload():
    """TC-01: Valid JPG and PNG synthetic images pass validation and upload to S3 uploads/."""
    jpg_bytes = create_synthetic_image_bytes("JPEG")
    png_bytes = create_synthetic_image_bytes("PNG", color=(16, 185, 129))

    res_jpg = validate_uploaded_image(jpg_bytes, "campus_banner.jpg", max_size_mb=5)
    assert res_jpg.is_valid is True
    assert res_jpg.image_format == "JPEG"
    assert res_jpg.content_type == "image/jpeg"
    assert res_jpg.width == 240 and res_jpg.height == 160

    res_png = validate_uploaded_image(png_bytes, "diagram.PNG", max_size_mb=5)
    assert res_png.is_valid is True
    assert res_png.image_format == "PNG"
    assert res_png.content_type == "image/png"

    with mock_aws():
        s3 = boto3.client("s3", region_name=TEST_REGION)
        s3.create_bucket(Bucket=TEST_BUCKET)
        service = AWSModerationService(
            config=make_test_config(),
            session=boto3.Session(region_name=TEST_REGION),
        )
        upload_info = service.upload_image_to_s3(
            file_bytes=jpg_bytes,
            sanitized_filename=res_jpg.sanitized_filename,
            content_type=res_jpg.content_type,
        )
        assert upload_info["s3_image_key"].startswith("uploads/")
        assert upload_info["s3_result_key"].startswith("results/")
        assert upload_info["s3_result_key"].endswith(".json")

        head = s3.head_object(Bucket=TEST_BUCKET, Key=upload_info["s3_image_key"])
        assert head["ContentLength"] == len(jpg_bytes)
        assert head["Metadata"]["original-filename"] == "campus_banner.jpg"


def test_02_unsupported_corrupted_empty_and_oversized_files():
    """TC-02: Unsupported extensions, spoofed files, 0-byte files, and oversized files are rejected."""
    # Unsupported extension
    res_txt = validate_uploaded_image(b"plain text", "notes.txt", max_size_mb=5)
    assert res_txt.is_valid is False
    assert "Unsupported file type" in res_txt.error_message

    # Fake image (text bytes renamed as .jpg)
    res_spoof = validate_uploaded_image(b"not really a jpeg", "malware.jpg", max_size_mb=5)
    assert res_spoof.is_valid is False
    assert "Invalid or corrupted image" in res_spoof.error_message

    # Empty 0-byte file
    res_empty = validate_uploaded_image(b"", "empty.png", max_size_mb=5)
    assert res_empty.is_valid is False
    assert "empty" in res_empty.error_message.lower()

    # Oversized file (> 1 MB limit)
    big_bytes = b"\xff\xd8\xff" + b"0" * (1_200_000)
    res_big = validate_uploaded_image(big_bytes, "large.jpg", max_size_mb=1)
    assert res_big.is_valid is False
    assert "exceeds" in res_big.error_message.lower()


def test_03_multiple_uploads_generate_distinct_keys():
    """TC-03: Uploading the same filename multiple times produces distinct non-overwriting S3 keys."""
    img_bytes = create_synthetic_image_bytes("JPEG")
    with mock_aws():
        s3 = boto3.client("s3", region_name=TEST_REGION)
        s3.create_bucket(Bucket=TEST_BUCKET)
        service = AWSModerationService(
            config=make_test_config(),
            session=boto3.Session(region_name=TEST_REGION),
        )
        u1 = service.upload_image_to_s3(img_bytes, "sample.jpg", "image/jpeg")
        u2 = service.upload_image_to_s3(img_bytes, "sample.jpg", "image/jpeg")
        u3 = service.upload_image_to_s3(img_bytes, "sample.jpg", "image/jpeg")

        keys = {u1["s3_image_key"], u2["s3_image_key"], u3["s3_image_key"]}
        result_keys = {u1["s3_result_key"], u2["s3_result_key"], u3["s3_result_key"]}
        assert len(keys) == 3
        assert len(result_keys) == 3
        listed = s3.list_objects_v2(Bucket=TEST_BUCKET, Prefix="uploads/")
        assert listed["KeyCount"] == 3


# ------------------------------------------------------------------------------
# Test Cases 4–10: Lambda Trigger, Recursion Prevention, Rekognition, Classification, S3 JSON
# ------------------------------------------------------------------------------
def test_04_lambda_trigger_and_recursive_loop_prevention():
    """TC-04: Lambda processes uploads/ (with URL decoding) and skips results/ or folder markers."""
    with mock_aws():
        s3 = boto3.client("s3", region_name=TEST_REGION)
        s3.create_bucket(Bucket=TEST_BUCKET)
        img_bytes = create_synthetic_image_bytes("JPEG")
        s3.put_object(
            Bucket=TEST_BUCKET,
            Key="uploads/my test image.jpg",
            Body=img_bytes,
            Metadata={"original-filename": "my test image.jpg", "upload-timestamp": "2026-12-16T10:00:00Z"},
        )

        mock_rekognition = MagicMock()
        mock_rekognition.detect_moderation_labels.return_value = {
            "ModerationLabels": [],
            "ModerationModelVersion": "7.0",
        }

        # Event 1: URL-encoded upload key (+ represents space in S3 events)
        resp = lambda_function.lambda_handler(
            make_s3_event(TEST_BUCKET, "uploads/my+test+image.jpg", len(img_bytes)),
            s3_client=s3,
            rekognition_client=mock_rekognition,
        )
        assert resp["statusCode"] == 200
        body = json.loads(resp["body"])
        assert body["results"][0]["moderation_status"] == "SAFE"

        # Event 2: Event from results/ prefix MUST be skipped (no recursive call!)
        mock_rekognition.reset_mock()
        resp_res = lambda_function.lambda_handler(
            make_s3_event(TEST_BUCKET, "results/my+test+image.jpg.json", 512),
            s3_client=s3,
            rekognition_client=mock_rekognition,
        )
        res_body = json.loads(resp_res["body"])
        assert res_body["results"][0]["moderation_status"] == "SKIPPED"
        mock_rekognition.detect_moderation_labels.assert_not_called()

        # Event 3: Folder marker key MUST be skipped
        resp_dir = lambda_function.lambda_handler(
            make_s3_event(TEST_BUCKET, "uploads/", 0),
            s3_client=s3,
            rekognition_client=mock_rekognition,
        )
        assert json.loads(resp_dir["body"])["results"][0]["moderation_status"] == "SKIPPED"


def test_05_and_06_rekognition_label_extraction_and_confidence_scores():
    """TC-05 & TC-06: Moderation labels and sorted confidence scores are generated accurately."""
    raw_labels = [
        {"Name": "Weapons", "ParentName": "Violence", "Confidence": 72.34, "TaxonomyLevel": 2},
        {"Name": "Violence", "ParentName": "", "Confidence": 89.12, "TaxonomyLevel": 1},
    ]
    classified = lambda_function.classify_moderation_labels(
        raw_labels=raw_labels,
        threshold_unsafe=80.0,
        threshold_review=50.0,
    )
    assert classified["label_count"] == 2
    assert classified["max_confidence"] == 89.12
    assert classified["avg_confidence"] == 80.73
    assert classified["confidence_scores"] == [89.12, 72.34]
    assert classified["label_names"] == ["Violence", "Weapons"]
    assert classified["primary_category"] == "Violence"


def test_07_safe_classification():
    """TC-07: Images with no relevant labels above review threshold are classified SAFE."""
    res_empty = lambda_function.classify_moderation_labels([], threshold_unsafe=80.0, threshold_review=50.0)
    assert res_empty["moderation_status"] == "SAFE"
    assert res_empty["max_confidence"] == 0.0
    assert res_empty["primary_category"] == "None"

    res_low = lambda_function.classify_moderation_labels(
        [{"Name": "Suggestive", "ParentName": "", "Confidence": 35.0}],
        threshold_unsafe=80.0,
        threshold_review=50.0,
    )
    assert res_low["moderation_status"] == "SAFE"
    assert res_low["label_count"] == 0


def test_08_unsafe_classification():
    """TC-08: Images meeting or exceeding unsafe threshold (>= 80%) are classified UNSAFE."""
    res = lambda_function.classify_moderation_labels(
        [{"Name": "Graphic Violence", "ParentName": "Violence", "Confidence": 94.6}],
        threshold_unsafe=80.0,
        threshold_review=50.0,
    )
    assert res["moderation_status"] == "UNSAFE"
    assert res["max_confidence"] == 94.6
    assert res["primary_category"] == "Violence"


def test_09_review_required_classification():
    """TC-09: Images between review (50%) and unsafe (80%) thresholds are classified REVIEW REQUIRED."""
    res = lambda_function.classify_moderation_labels(
        [{"Name": "Suggestive", "ParentName": "", "Confidence": 64.25}],
        threshold_unsafe=80.0,
        threshold_review=50.0,
    )
    assert res["moderation_status"] == "REVIEW REQUIRED"
    assert res["max_confidence"] == 64.25
    assert res["primary_category"] == "Suggestive"


def test_10_results_saved_to_s3_as_single_line_athena_json_without_overwriting_upload():
    """TC-10: Lambda writes single-line JSON to results/ matching Athena schema and leaves uploads/ intact."""
    with mock_aws():
        s3 = boto3.client("s3", region_name=TEST_REGION)
        s3.create_bucket(Bucket=TEST_BUCKET)
        img_bytes = create_synthetic_image_bytes("PNG")
        upload_key = "uploads/20261216_120000_abcd1234_demo.png"
        s3.put_object(
            Bucket=TEST_BUCKET,
            Key=upload_key,
            Body=img_bytes,
            Metadata={"original-filename": "demo.png", "upload-timestamp": "2026-12-16T12:00:00Z"},
        )

        mock_rek = MagicMock()
        mock_rek.detect_moderation_labels.return_value = {
            "ModerationLabels": [{"Name": "Alcohol", "ParentName": "", "Confidence": 68.5, "TaxonomyLevel": 1}],
            "ModerationModelVersion": "7.0",
        }

        lambda_function.lambda_handler(
            make_s3_event(TEST_BUCKET, upload_key, len(img_bytes)),
            s3_client=s3,
            rekognition_client=mock_rek,
        )

        # Original image must remain untouched
        orig_obj = s3.get_object(Bucket=TEST_BUCKET, Key=upload_key)
        assert orig_obj["Body"].read() == img_bytes

        # Result JSON must be single-line NDJSON compatible with Athena JsonSerDe
        expected_result_key = build_expected_result_key(upload_key, "uploads/", "results/")
        result_raw = s3.get_object(Bucket=TEST_BUCKET, Key=expected_result_key)["Body"].read().decode("utf-8")
        lines = result_raw.splitlines()
        assert len(lines) == 1, "Athena JsonSerDe requires compact single-line JSON per object."

        parsed = json.loads(lines[0])
        required_keys = {
            "image_filename",
            "s3_image_key",
            "s3_result_key",
            "upload_timestamp",
            "processing_timestamp",
            "moderation_status",
            "primary_category",
            "max_confidence",
            "avg_confidence",
            "label_count",
            "moderation_labels",
            "label_names",
            "confidence_scores",
            "moderation_labels_json",
            "processing_status",
            "error_message",
        }
        assert required_keys.issubset(parsed.keys())
        assert parsed["image_filename"] == "demo.png"
        assert parsed["moderation_status"] == "REVIEW REQUIRED"
        assert parsed["processing_status"] == "COMPLETED"
        assert json.loads(parsed["moderation_labels_json"])[0]["name"] == "Alcohol"


# ------------------------------------------------------------------------------
# Test Cases 11–13: Athena Query Execution, Retrieval, History & Analytics
# ------------------------------------------------------------------------------
def _build_athena_row(values: List[str]) -> Dict[str, Any]:
    return {"Data": [{"VarCharValue": v} for v in values]}


def test_11_and_12_athena_query_execution_pagination_and_retrieval():
    """TC-11 & TC-12: Athena execution polls until SUCCEEDED, paginates results, and retrieves record."""
    mock_athena = MagicMock()
    mock_athena.start_query_execution.return_value = {"QueryExecutionId": "qid-123"}
    mock_athena.get_query_execution.side_effect = [
        {"QueryExecution": {"Status": {"State": "RUNNING"}}},
        {"QueryExecution": {"Status": {"State": "SUCCEEDED"}}},
    ]

    col_names = [
        "image_filename",
        "s3_image_key",
        "s3_result_key",
        "upload_timestamp",
        "processing_timestamp",
        "moderation_status",
        "primary_category",
        "max_confidence",
        "avg_confidence",
        "label_count",
        "moderation_labels_json",
        "processing_status",
        "error_message",
        "threshold_unsafe",
        "threshold_review",
        "image_size_bytes",
        "rekognition_model_version",
    ]
    col_info = [{"Name": c, "Label": c} for c in col_names]
    labels_json = json.dumps([{"name": "Explicit Nudity", "parent_name": "", "confidence": 92.4, "taxonomy_level": 1}])

    mock_athena.get_query_results.side_effect = [
        {
            "ResultSet": {
                "ResultSetMetadata": {"ColumnInfo": col_info},
                "Rows": [
                    _build_athena_row(col_names),
                    _build_athena_row([
                        "sample_unsafe.jpg",
                        "uploads/20261216_120000_aa11_sample_unsafe.jpg",
                        "results/20261216_120000_aa11_sample_unsafe.jpg.json",
                        "2026-12-16T12:00:00Z",
                        "2026-12-16T12:00:03Z",
                        "UNSAFE",
                        "Explicit Nudity",
                        "92.4",
                        "92.4",
                        "1",
                        labels_json,
                        "COMPLETED",
                        "",
                        "80.0",
                        "50.0",
                        "24500",
                        "7.0",
                    ]),
                ],
            },
            "NextToken": "page-2",
        },
        {
            "ResultSet": {
                "ResultSetMetadata": {"ColumnInfo": col_info},
                "Rows": [
                    _build_athena_row([
                        "safe_logo.png",
                        "uploads/20261216_120100_bb22_safe_logo.png",
                        "results/20261216_120100_bb22_safe_logo.png.json",
                        "2026-12-16T12:01:00Z",
                        "2026-12-16T12:01:02Z",
                        "SAFE",
                        "None",
                        "0.0",
                        "0.0",
                        "0",
                        "[]",
                        "COMPLETED",
                        "",
                        "80.0",
                        "50.0",
                        "10240",
                        "7.0",
                    ])
                ],
            }
        },
    ]

    mock_session = MagicMock()
    mock_session.client.return_value = mock_athena

    service = AWSModerationService(config=make_test_config(), session=mock_session)
    df = service.fetch_moderation_records(limit=50, status_filter="SAFE", search_filename="O'Reilly")

    assert len(df) == 2
    assert df.iloc[0]["image_filename"] == "sample_unsafe.jpg"
    assert df.iloc[0]["moderation_status"] == "UNSAFE"
    assert df.iloc[0]["max_confidence"] == 92.4
    assert df.iloc[0]["moderation_labels_parsed"][0]["name"] == "Explicit Nudity"
    assert df.iloc[1]["moderation_status"] == "SAFE"

    # Verify Amazon Athena ExecutionParameters are wrapped in SQL single quotes with '' escaping
    call_kwargs = mock_athena.start_query_execution.call_args.kwargs
    assert call_kwargs["ExecutionParameters"] == ["'SAFE'", "'%O''Reilly%'"]
    assert format_athena_parameter("uploads/test's.jpg") == "'uploads/test''s.jpg'"
    assert format_athena_parameter(42) == "42"
    assert format_athena_parameter(True) == "TRUE"


def test_13_history_analytics_and_sql_script_presence():
    """TC-13: Analytics aggregation computes real counts, category frequencies, and daily trends."""
    df = pd.DataFrame(
        [
            {
                "image_filename": "a.jpg",
                "moderation_status": "SAFE",
                "max_confidence": 0.0,
                "upload_timestamp": "2026-12-15T10:00:00Z",
                "moderation_labels_parsed": [],
            },
            {
                "image_filename": "b.jpg",
                "moderation_status": "UNSAFE",
                "max_confidence": 91.5,
                "upload_timestamp": "2026-12-16T11:00:00Z",
                "moderation_labels_parsed": [{"name": "Violence", "confidence": 91.5}],
            },
            {
                "image_filename": "c.jpg",
                "moderation_status": "REVIEW REQUIRED",
                "max_confidence": 63.0,
                "upload_timestamp": "2026-12-16T12:00:00Z",
                "moderation_labels_parsed": [{"name": "Suggestive", "confidence": 63.0}],
            },
        ]
    )
    summary = compute_analytics_summary(df)
    assert summary["total"] == 3
    assert summary["safe"] == 1
    assert summary["unsafe"] == 1
    assert summary["review_required"] == 1
    assert summary["safe_rate"] == 33.3
    assert summary["peak_confidence"] == 91.5
    assert len(summary["category_counts"]) == 2
    assert len(summary["daily_trends"]) == 3

    # Verify SQL scripts exist and match Athena table/SerDe configuration
    sql_path = Path(__file__).resolve().parent.parent / "sql" / "create_table.sql"
    sql_text = sql_path.read_text(encoding="utf-8")
    assert "CREATE EXTERNAL TABLE" in sql_text
    assert "org.openx.data.jsonserde.JsonSerDe" in sql_text
    assert "moderation_labels_json STRING" in sql_text


# ------------------------------------------------------------------------------
# Test Cases 14–15: AWS Permission Errors & Invalid/Inaccessible S3 Objects
# ------------------------------------------------------------------------------
def test_14_aws_permission_and_credential_error_handling():
    """TC-14: Credential and IAM AccessDenied errors yield sanitized, actionable diagnostics."""
    msg_no_creds = sanitize_aws_error(NoCredentialsError(), "S3 Upload")
    assert "AWS credentials are not configured" in msg_no_creds

    access_denied = ClientError(
        {"Error": {"Code": "AccessDenied", "Message": "User is not authorized to perform s3:PutObject"}},
        "PutObject",
    )
    msg_denied = sanitize_aws_error(access_denied, "S3 Upload")
    assert "IAM permission denied" in msg_denied
    assert "dashboard_iam_policy.json" in msg_denied

    mock_sts = MagicMock()
    mock_sts.get_caller_identity.side_effect = access_denied
    mock_session = MagicMock()
    mock_session.client.return_value = mock_sts

    service = AWSModerationService(config=make_test_config(), session=mock_session)
    conn = service.check_connection()
    assert conn["connected"] is False
    assert "IAM permission denied" in conn["error_message"]


def test_15_invalid_or_inaccessible_s3_objects_in_lambda():
    """TC-15: Invalid image format or Rekognition InvalidS3ObjectException persists FAILED error JSON."""
    with mock_aws():
        s3 = boto3.client("s3", region_name=TEST_REGION)
        s3.create_bucket(Bucket=TEST_BUCKET)

        # Case A: Bad file extension placed directly into uploads/ via S3 Console
        bad_key = "uploads/not_an_image.txt"
        s3.put_object(Bucket=TEST_BUCKET, Key=bad_key, Body=b"hello")
        mock_rek = MagicMock()

        lambda_function.lambda_handler(
            make_s3_event(TEST_BUCKET, bad_key, 5),
            s3_client=s3,
            rekognition_client=mock_rek,
        )
        res_bad = json.loads(
            s3.get_object(Bucket=TEST_BUCKET, Key="results/not_an_image.txt.json")["Body"].read().decode("utf-8")
        )
        assert res_bad["processing_status"] == "FAILED"
        assert res_bad["moderation_status"] == "ERROR"
        assert "Unsupported image extension" in res_bad["error_message"]
        mock_rek.detect_moderation_labels.assert_not_called()

        # Case B: Corrupt image bytes causing Rekognition InvalidImageFormatException
        corrupt_key = "uploads/corrupt.jpg"
        s3.put_object(Bucket=TEST_BUCKET, Key=corrupt_key, Body=b"corrupt-bytes")
        mock_rek.detect_moderation_labels.side_effect = ClientError(
            {"Error": {"Code": "InvalidImageFormatException", "Message": "Request has invalid image format"}},
            "DetectModerationLabels",
        )
        lambda_function.lambda_handler(
            make_s3_event(TEST_BUCKET, corrupt_key, 13),
            s3_client=s3,
            rekognition_client=mock_rek,
        )
        res_corrupt = json.loads(
            s3.get_object(Bucket=TEST_BUCKET, Key="results/corrupt.jpg.json")["Body"].read().decode("utf-8")
        )
        assert res_corrupt["processing_status"] == "FAILED"
        assert res_corrupt["moderation_status"] == "ERROR"
        assert "InvalidImageFormatException" in res_corrupt["error_message"]


def test_16_streamlit_dashboard_renders_all_sections_cleanly(monkeypatch):
    """Verify the Streamlit app renders all 6 navigation pages cleanly without uncaught errors."""
    from streamlit.testing.v1 import AppTest

    monkeypatch.setenv("S3_BUCKET_NAME", "")
    monkeypatch.setenv("AWS_PROFILE", "")

    app_path = Path(__file__).resolve().parent.parent / "app.py"
    at = AppTest.from_file(str(app_path), default_timeout=20)
    at.run()
    assert not at.exception

    # Navigate through every section in the sidebar radio (disconnected state)
    for page_name in [
        "Image Upload",
        "Image Moderation Results",
        "Image History",
        "Analytics",
        "About Project",
        "Home / Overview",
    ]:
        at.sidebar.radio[0].set_value(page_name).run()
        assert not at.exception, f"Page '{page_name}' raised exception: {at.exception}"

    # Verify results, history, and analytics render cleanly when records are present in session state
    sample_records = pd.DataFrame(
        [
            {
                "image_filename": "demo_safe.jpg",
                "s3_image_key": "uploads/20261216_120000_aa11_demo_safe.jpg",
                "s3_result_key": "results/20261216_120000_aa11_demo_safe.jpg.json",
                "upload_timestamp": "2026-12-16T12:00:00Z",
                "processing_timestamp": "2026-12-16T12:00:02Z",
                "moderation_status": "SAFE",
                "primary_category": "None",
                "max_confidence": 0.0,
                "avg_confidence": 0.0,
                "label_count": 0,
                "moderation_labels_json": "[]",
                "moderation_labels_parsed": [],
                "processing_status": "COMPLETED",
                "error_message": "",
                "threshold_unsafe": 80.0,
                "threshold_review": 50.0,
                "image_size_bytes": 12400,
                "rekognition_model_version": "7.0",
            },
            {
                "image_filename": "demo_review.png",
                "s3_image_key": "uploads/20261216_120500_bb22_demo_review.png",
                "s3_result_key": "results/20261216_120500_bb22_demo_review.png.json",
                "upload_timestamp": "2026-12-16T12:05:00Z",
                "processing_timestamp": "2026-12-16T12:05:02Z",
                "moderation_status": "REVIEW REQUIRED",
                "primary_category": "Suggestive",
                "max_confidence": 67.5,
                "avg_confidence": 67.5,
                "label_count": 1,
                "moderation_labels_json": '[{"name":"Suggestive","parent_name":"","confidence":67.5,"taxonomy_level":1}]',
                "moderation_labels_parsed": [{"name": "Suggestive", "parent_name": "", "confidence": 67.5, "taxonomy_level": 1}],
                "processing_status": "COMPLETED",
                "error_message": "",
                "threshold_unsafe": 80.0,
                "threshold_review": 50.0,
                "image_size_bytes": 18900,
                "rekognition_model_version": "7.0",
            },
        ]
    )
    at.session_state["aws_status"] = {
        "connected": True,
        "sts_ok": True,
        "s3_ok": True,
        "athena_ok": True,
        "identity_label": "user/test",
        "error_message": "",
    }
    at.session_state["records_loaded_once"] = True
    at.session_state["records_df"] = sample_records
    for page_name in [
        "Home / Overview",
        "Image Moderation Results",
        "Image History",
        "Analytics",
    ]:
        at.sidebar.radio[0].set_value(page_name).run()
        assert not at.exception, f"Populated page '{page_name}' raised exception: {at.exception}"

    # Test programmatic navigation from Home -> Inspect Result -> Image Moderation Results
    at.sidebar.radio[0].set_value("Home / Overview").run()
    inspect_btn = next(b for b in at.button if b.label == "Inspect Result")
    inspect_btn.click().run()
    assert not at.exception
    assert at.sidebar.radio[0].value == "Image Moderation Results"


# ------------------------------------------------------------------------------
# Optional Live AWS Account End-to-End Smoke Test
# ------------------------------------------------------------------------------
@pytest.mark.skipif(
    os.environ.get("RUN_LIVE_AWS_TESTS") != "1",
    reason="Requires a configured real AWS account (set RUN_LIVE_AWS_TESTS=1 to run).",
)
def test_live_aws_connection_smoke():
    """Live verification against real AWS STS, S3, and Glue/Athena."""
    from config.project_config import load_config

    cfg = load_config()
    service = AWSModerationService(config=cfg)
    status = service.check_connection()
    assert status["connected"] is True, status["error_message"]
