"""
Pixel Shield AI - AWS Service Integration Layer (Boto3).

Provides real AWS integrations for:
- Amazon S3: uploading validated images, checking moderation JSON presence,
  and securely retrieving private image bytes for dashboard preview.
- Amazon Athena: executing SQL queries against the Glue Data Catalog table,
  polling completion, and returning clean Pandas DataFrames.
- AWS STS / IAM Health Check: verifying live AWS connectivity without exposing
  secrets or credentials.
"""

from __future__ import annotations

import time
from typing import Any, Dict, List, Optional

import boto3
import pandas as pd
from botocore.exceptions import (
    BotoCoreError,
    ClientError,
    EndpointConnectionError,
    NoCredentialsError,
    PartialCredentialsError,
    ProfileNotFound,
)

from config.project_config import ProjectConfig
from services.moderation_utils import (
    build_expected_result_key,
    generate_upload_s3_key,
    normalize_status,
    parse_moderation_labels,
)


class AWSServiceError(Exception):
    """Sanitized, beginner-friendly exception for AWS integration errors."""


def sanitize_aws_error(exc: Exception, context: str = "") -> str:
    """
    Convert raw Boto3/Botocore exceptions into clear, non-sensitive error messages.

    Never exposes secret keys, session tokens, or full stack traces.
    """
    prefix = f"{context}: " if context else ""

    if isinstance(exc, (NoCredentialsError, PartialCredentialsError)):
        return (
            f"{prefix}AWS credentials are not configured or incomplete. "
            "Run `aws configure` or configure AWS credentials in your environment / IAM Role. "
            "See docs/deployment_guide.md (Milestone 3)."
        )
    if isinstance(exc, ProfileNotFound):
        return (
            f"{prefix}The configured AWS_PROFILE was not found on this machine. "
            "Verify your ~/.aws/config or clear AWS_PROFILE in .env."
        )
    if isinstance(exc, EndpointConnectionError):
        return (
            f"{prefix}Unable to reach AWS service endpoints. "
            "Check your internet connection and verify AWS_REGION."
        )
    if isinstance(exc, ClientError):
        err = exc.response.get("Error", {})
        code = err.get("Code", "AWSClientError")
        msg = err.get("Message", "An AWS request failed.")

        if code in {"AccessDenied", "AccessDeniedException", "UnauthorizedOperation"}:
            return (
                f"{prefix}AWS IAM permission denied ({code}). "
                "Verify that your IAM user or role includes the required permissions from iam/dashboard_iam_policy.json."
            )
        if code in {"NoSuchBucket", "404"}:
            return (
                f"{prefix}The configured Amazon S3 bucket was not found ({code}). "
                "Confirm S3_BUCKET_NAME in .env matches your created bucket in AWS."
            )
        if code in {"InvalidRequestException"} and "not found" in msg.lower():
            return (
                f"{prefix}Athena database or table was not found. "
                "Run sql/create_table.sql in the Amazon Athena Console first."
            )
        return f"{prefix}{code}: {msg}"

    if isinstance(exc, BotoCoreError):
        return f"{prefix}AWS SDK connection error ({type(exc).__name__})."

    return f"{prefix}{str(exc)}"


def format_athena_parameter(value: Any) -> str:
    """
    Format a Python scalar as an Amazon Athena ExecutionParameter literal.

    Amazon Athena requires string literals in `ExecutionParameters` to be
    explicitly wrapped in single quotes with internal quotes escaped (`''`).
    """
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, (int, float)):
        return str(value)
    escaped = str(value).replace("'", "''")
    return f"'{escaped}'"


def _validate_identifier(identifier: str, label: str) -> str:
    """Ensure SQL database/table identifiers contain only safe alphanumeric/underscore characters."""
    cleaned = (identifier or "").strip()
    if not cleaned or not all(ch.isalnum() or ch == "_" for ch in cleaned):
        raise AWSServiceError(f"Invalid {label} identifier: '{cleaned}'.")
    return cleaned


class AWSModerationService:
    """Encapsulates all real S3, Athena, Glue, and STS operations for Pixel Shield AI."""

    def __init__(self, config: ProjectConfig, session: Optional[boto3.Session] = None) -> None:
        self.config = config
        self._explicit_session = session

    def _get_session(self) -> boto3.Session:
        if self._explicit_session is not None:
            return self._explicit_session
        try:
            if self.config.aws_profile:
                return boto3.Session(
                    profile_name=self.config.aws_profile,
                    region_name=self.config.aws_region,
                )
            return boto3.Session(region_name=self.config.aws_region)
        except (ProfileNotFound, BotoCoreError) as exc:
            raise AWSServiceError(sanitize_aws_error(exc, "AWS Session Initialization")) from exc

    def _client(self, service_name: str) -> Any:
        session = self._get_session()
        return session.client(service_name, region_name=self.config.aws_region)

    def check_connection(self) -> Dict[str, Any]:
        """
        Verify real connectivity to AWS STS, Amazon S3, and Amazon Athena/Glue.

        Returns a status dictionary safe for display in the Streamlit UI.
        """
        config_issues = self.config.validate()
        if config_issues:
            return {
                "connected": False,
                "sts_ok": False,
                "s3_ok": False,
                "athena_ok": False,
                "identity_label": "Not Configured",
                "error_message": " | ".join(config_issues),
            }

        try:
            sts = self._client("sts")
            identity = sts.get_caller_identity()
            arn = str(identity.get("Arn", ""))
            # Extract only the non-sensitive identity type/suffix (never expose full account ID unnecessarily)
            identity_label = arn.split(":")[-1] if ":" in arn else "Authenticated AWS Identity"
        except Exception as exc:
            return {
                "connected": False,
                "sts_ok": False,
                "s3_ok": False,
                "athena_ok": False,
                "identity_label": "Disconnected",
                "error_message": sanitize_aws_error(exc, "AWS Authentication Check"),
            }

        try:
            s3 = self._client("s3")
            s3.head_bucket(Bucket=self.config.s3_bucket_name)
            s3_ok = True
        except Exception as exc:
            return {
                "connected": False,
                "sts_ok": True,
                "s3_ok": False,
                "athena_ok": False,
                "identity_label": identity_label,
                "error_message": sanitize_aws_error(exc, "Amazon S3 Bucket Check"),
            }

        try:
            glue = self._client("glue")
            glue.get_table(
                DatabaseName=self.config.athena_database,
                Name=self.config.athena_table,
            )
            athena_ok = True
        except ClientError as exc:
            code = exc.response.get("Error", {}).get("Code", "")
            if code == "EntityNotFoundException":
                return {
                    "connected": False,
                    "sts_ok": True,
                    "s3_ok": s3_ok,
                    "athena_ok": False,
                    "identity_label": identity_label,
                    "error_message": (
                        f"Glue/Athena table `{self.config.athena_database}.{self.config.athena_table}` "
                        "does not exist yet. Run sql/create_table.sql in the Amazon Athena Console."
                    ),
                }
            return {
                "connected": False,
                "sts_ok": True,
                "s3_ok": s3_ok,
                "athena_ok": False,
                "identity_label": identity_label,
                "error_message": sanitize_aws_error(exc, "Amazon Athena / Glue Check"),
            }
        except Exception as exc:
            return {
                "connected": False,
                "sts_ok": True,
                "s3_ok": s3_ok,
                "athena_ok": False,
                "identity_label": identity_label,
                "error_message": sanitize_aws_error(exc, "Amazon Athena / Glue Check"),
            }

        return {
            "connected": True,
            "sts_ok": True,
            "s3_ok": True,
            "athena_ok": True,
            "identity_label": identity_label,
            "error_message": "",
        }

    def upload_image_to_s3(
        self,
        file_bytes: bytes,
        sanitized_filename: str,
        content_type: str,
    ) -> Dict[str, str]:
        """Upload a validated image into the configured Amazon S3 uploads prefix."""
        if not self.config.is_bucket_configured:
            raise AWSServiceError(
                "S3_BUCKET_NAME is not configured. Update .env with your real S3 bucket name."
            )

        s3_key, upload_timestamp = generate_upload_s3_key(
            upload_prefix=self.config.s3_upload_prefix,
            sanitized_filename=sanitized_filename,
        )
        expected_result_key = build_expected_result_key(
            s3_image_key=s3_key,
            upload_prefix=self.config.s3_upload_prefix,
            results_prefix=self.config.s3_results_prefix,
        )

        try:
            s3 = self._client("s3")
            s3.put_object(
                Bucket=self.config.s3_bucket_name,
                Key=s3_key,
                Body=file_bytes,
                ContentType=content_type,
                Metadata={
                    "original-filename": sanitized_filename,
                    "upload-timestamp": upload_timestamp,
                },
            )
        except Exception as exc:
            raise AWSServiceError(sanitize_aws_error(exc, "S3 Image Upload Failed")) from exc

        return {
            "s3_bucket": self.config.s3_bucket_name,
            "s3_image_key": s3_key,
            "s3_result_key": expected_result_key,
            "upload_timestamp": upload_timestamp,
            "original_filename": sanitized_filename,
        }

    def check_s3_result_exists(self, s3_result_key: str) -> bool:
        """Return True if Lambda has already written the expected moderation JSON to S3."""
        if not s3_result_key or not self.config.effective_results_bucket:
            return False
        try:
            s3 = self._client("s3")
            s3.head_object(Bucket=self.config.effective_results_bucket, Key=s3_result_key)
            return True
        except ClientError as exc:
            code = exc.response.get("Error", {}).get("Code", "")
            if code in {"404", "NoSuchKey", "NotFound"}:
                return False
            raise AWSServiceError(sanitize_aws_error(exc, "Checking S3 Moderation Result")) from exc
        except Exception as exc:
            raise AWSServiceError(sanitize_aws_error(exc, "Checking S3 Moderation Result")) from exc

    def fetch_image_bytes(self, s3_image_key: str) -> Optional[bytes]:
        """Retrieve private image bytes from Amazon S3 for preview in Streamlit."""
        if not s3_image_key or not self.config.s3_bucket_name:
            return None
        try:
            s3 = self._client("s3")
            obj = s3.get_object(Bucket=self.config.s3_bucket_name, Key=s3_image_key)
            return obj["Body"].read()
        except Exception:
            return None

    def execute_athena_query(
        self,
        query: str,
        execution_parameters: Optional[List[str]] = None,
    ) -> pd.DataFrame:
        """
        Run an Amazon Athena SQL query, wait for completion, and return a DataFrame.
        """
        if not self.config.is_bucket_configured or not self.config.athena_output_location:
            raise AWSServiceError(
                "Athena output S3 location is not configured. Set S3_BUCKET_NAME in .env."
            )

        db_name = _validate_identifier(self.config.athena_database, "Athena database")
        athena = self._client("athena")

        start_kwargs: Dict[str, Any] = {
            "QueryString": query,
            "QueryExecutionContext": {"Database": db_name},
            "ResultConfiguration": {"OutputLocation": self.config.athena_output_location},
            "WorkGroup": self.config.athena_workgroup,
        }
        if execution_parameters:
            start_kwargs["ExecutionParameters"] = execution_parameters

        try:
            start_resp = athena.start_query_execution(**start_kwargs)
            execution_id = start_resp["QueryExecutionId"]

            deadline = time.monotonic() + self.config.athena_query_timeout_seconds
            state = "QUEUED"
            reason = ""

            while time.monotonic() < deadline:
                exec_resp = athena.get_query_execution(QueryExecutionId=execution_id)
                status = exec_resp["QueryExecution"]["Status"]
                state = status["State"]
                reason = status.get("StateChangeReason", "")
                if state in {"SUCCEEDED", "FAILED", "CANCELLED"}:
                    break
                time.sleep(self.config.athena_poll_interval_seconds)

            if state != "SUCCEEDED":
                if state in {"QUEUED", "RUNNING"}:
                    try:
                        athena.stop_query_execution(QueryExecutionId=execution_id)
                    except Exception:
                        pass
                    raise AWSServiceError(
                        f"Athena query timed out after {self.config.athena_query_timeout_seconds}s."
                    )
                raise AWSServiceError(f"Athena query {state.lower()}: {reason or 'Unknown query error.'}")

            return self._collect_athena_results(athena, execution_id)
        except AWSServiceError:
            raise
        except Exception as exc:
            raise AWSServiceError(sanitize_aws_error(exc, "Amazon Athena Query Failed")) from exc

    def _collect_athena_results(self, athena_client: Any, execution_id: str) -> pd.DataFrame:
        """Paginate `GetQueryResults` and return a structured DataFrame."""
        columns: List[str] = []
        rows: List[List[Optional[str]]] = []
        next_token: Optional[str] = None
        first_page = True

        while True:
            params: Dict[str, Any] = {"QueryExecutionId": execution_id, "MaxResults": 1000}
            if next_token:
                params["NextToken"] = next_token

            page = athena_client.get_query_results(**params)
            result_set = page.get("ResultSet", {})

            if first_page:
                col_info = result_set.get("ResultSetMetadata", {}).get("ColumnInfo", [])
                columns = [col.get("Label") or col.get("Name", f"col_{idx}") for idx, col in enumerate(col_info)]

            page_rows = result_set.get("Rows", [])
            start_index = 1 if first_page and page_rows else 0

            for row in page_rows[start_index:]:
                data_cells = row.get("Data", [])
                parsed_row = [cell.get("VarCharValue") for cell in data_cells]
                # Pad short rows safely if trailing columns are null
                if len(parsed_row) < len(columns):
                    parsed_row.extend([None] * (len(columns) - len(parsed_row)))
                rows.append(parsed_row[: len(columns)])

            first_page = False
            next_token = page.get("NextToken")
            if not next_token:
                break

        return pd.DataFrame(rows, columns=columns)

    def fetch_moderation_records(
        self,
        limit: int = 250,
        status_filter: Optional[str] = None,
        search_filename: Optional[str] = None,
        sort_order: str = "Newest First",
    ) -> pd.DataFrame:
        """
        Query moderation records from Amazon Athena with safe filtering and sorting.
        """
        db_name = _validate_identifier(self.config.athena_database, "Athena database")
        table_name = _validate_identifier(self.config.athena_table, "Athena table")
        safe_limit = max(1, min(int(limit), 1000))

        where_clauses: List[str] = []
        params: List[str] = []

        if status_filter and status_filter != "All":
            where_clauses.append("UPPER(moderation_status) = ?")
            params.append(format_athena_parameter(status_filter.strip().upper()))

        if search_filename and search_filename.strip():
            where_clauses.append("LOWER(image_filename) LIKE LOWER(?)")
            params.append(format_athena_parameter(f"%{search_filename.strip()}%"))

        where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""

        order_map = {
            "Newest First": "upload_timestamp DESC, processing_timestamp DESC",
            "Oldest First": "upload_timestamp ASC, processing_timestamp ASC",
            "Highest Confidence": "max_confidence DESC, upload_timestamp DESC",
            "Lowest Confidence": "max_confidence ASC, upload_timestamp DESC",
        }
        order_sql = order_map.get(sort_order, order_map["Newest First"])

        query = f"""
        SELECT
            image_filename,
            s3_image_key,
            s3_result_key,
            upload_timestamp,
            processing_timestamp,
            moderation_status,
            primary_category,
            max_confidence,
            avg_confidence,
            label_count,
            moderation_labels_json,
            processing_status,
            error_message,
            threshold_unsafe,
            threshold_review,
            image_size_bytes,
            rekognition_model_version
        FROM "{db_name}"."{table_name}"
        {where_sql}
        ORDER BY {order_sql}
        LIMIT {safe_limit}
        """

        df = self.execute_athena_query(query=query, execution_parameters=params or None)
        return self._normalize_records_dataframe(df)

    def fetch_record_by_s3_key(self, s3_image_key: str) -> Optional[Dict[str, Any]]:
        """Retrieve a single moderation record from Athena by its exact S3 upload key."""
        db_name = _validate_identifier(self.config.athena_database, "Athena database")
        table_name = _validate_identifier(self.config.athena_table, "Athena table")

        query = f"""
        SELECT
            image_filename,
            s3_image_key,
            s3_result_key,
            upload_timestamp,
            processing_timestamp,
            moderation_status,
            primary_category,
            max_confidence,
            avg_confidence,
            label_count,
            moderation_labels_json,
            processing_status,
            error_message,
            threshold_unsafe,
            threshold_review,
            image_size_bytes,
            rekognition_model_version
        FROM "{db_name}"."{table_name}"
        WHERE s3_image_key = ?
        ORDER BY processing_timestamp DESC
        LIMIT 1
        """
        df = self.execute_athena_query(
            query=query,
            execution_parameters=[format_athena_parameter(s3_image_key)],
        )
        normalized = self._normalize_records_dataframe(df)
        if normalized.empty:
            return None
        return normalized.iloc[0].to_dict()

    @staticmethod
    def _normalize_records_dataframe(df: pd.DataFrame) -> pd.DataFrame:
        """Convert Athena string cells into proper Python/Pandas types."""
        expected_cols = [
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
        if df.empty:
            empty_df = pd.DataFrame(columns=expected_cols + ["moderation_labels_parsed"])
            return empty_df

        work = df.copy()
        for col in expected_cols:
            if col not in work.columns:
                work[col] = None

        for num_col in ("max_confidence", "avg_confidence", "threshold_unsafe", "threshold_review"):
            work[num_col] = pd.to_numeric(work[num_col], errors="coerce").fillna(0.0).round(2)

        for int_col in ("label_count", "image_size_bytes"):
            work[int_col] = pd.to_numeric(work[int_col], errors="coerce").fillna(0).astype(int)

        for str_col in (
            "image_filename",
            "s3_image_key",
            "s3_result_key",
            "upload_timestamp",
            "processing_timestamp",
            "primary_category",
            "processing_status",
            "error_message",
            "rekognition_model_version",
        ):
            work[str_col] = work[str_col].fillna("").astype(str)

        work["moderation_status"] = work["moderation_status"].apply(normalize_status)
        work["moderation_labels_parsed"] = work["moderation_labels_json"].apply(parse_moderation_labels)
        return work
