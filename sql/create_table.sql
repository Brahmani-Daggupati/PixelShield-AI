-- ==============================================================================
-- Pixel Shield AI - Amazon Athena & AWS Glue Data Catalog Setup Script
-- ==============================================================================
-- Instructions:
-- 1. Open the Amazon Athena Console in region us-east-1.
-- 2. Configure your Query Result Location to:
--      s3://YOUR_S3_BUCKET_NAME/athena-results/
-- 3. Replace YOUR_S3_BUCKET_NAME below with your actual S3 bucket name.
-- 4. Run Statement 1 (CREATE DATABASE), then Statement 2 (CREATE EXTERNAL TABLE).
-- 5. Verify with Statement 3 (SELECT).
-- ==============================================================================

-- Statement 1: Create the Athena / Glue Data Catalog Database
CREATE DATABASE IF NOT EXISTS pixel_shield_db
COMMENT 'Database for Pixel Shield AI automated image moderation results';

-- Statement 2: Create the External Table mapped to Lambda JSON outputs in S3
CREATE EXTERNAL TABLE IF NOT EXISTS pixel_shield_db.moderation_results (
    image_filename STRING COMMENT 'Original uploaded image filename',
    s3_image_key STRING COMMENT 'Full S3 key under the uploads/ prefix',
    s3_result_key STRING COMMENT 'Full S3 key of the JSON moderation result under results/',
    upload_timestamp STRING COMMENT 'UTC ISO-8601 timestamp when image was uploaded',
    processing_timestamp STRING COMMENT 'UTC ISO-8601 timestamp when Lambda completed analysis',
    moderation_status STRING COMMENT 'SAFE, UNSAFE, REVIEW REQUIRED, or ERROR',
    primary_category STRING COMMENT 'Highest-priority detected moderation category or None',
    max_confidence DOUBLE COMMENT 'Highest confidence score among detected labels (0-100)',
    avg_confidence DOUBLE COMMENT 'Average confidence score among detected labels (0-100)',
    label_count INT COMMENT 'Total number of relevant moderation labels detected',
    moderation_labels ARRAY<STRUCT<
        name: STRING,
        parent_name: STRING,
        confidence: DOUBLE,
        taxonomy_level: INT
    >> COMMENT 'Structured list of Amazon Rekognition moderation labels',
    label_names ARRAY<STRING> COMMENT 'Flat list of detected moderation label names',
    confidence_scores ARRAY<DOUBLE> COMMENT 'Flat list of detected confidence scores',
    moderation_labels_json STRING COMMENT 'Compact JSON string of moderation_labels for deterministic parsing',
    processing_status STRING COMMENT 'COMPLETED or FAILED',
    error_message STRING COMMENT 'Sanitized error description when processing_status is FAILED',
    threshold_unsafe DOUBLE COMMENT 'Configured UNSAFE confidence threshold used during classification',
    threshold_review DOUBLE COMMENT 'Configured REVIEW REQUIRED confidence threshold used during classification',
    image_size_bytes BIGINT COMMENT 'Uploaded image size in bytes',
    rekognition_model_version STRING COMMENT 'Amazon Rekognition moderation model version'
)
ROW FORMAT SERDE 'org.openx.data.jsonserde.JsonSerDe'
WITH SERDEPROPERTIES (
    'ignore.malformed.json' = 'TRUE',
    'case.insensitive' = 'TRUE'
)
STORED AS TEXTFILE
LOCATION 's3://YOUR_S3_BUCKET_NAME/results/'
TBLPROPERTIES (
    'classification' = 'json',
    'has_encrypted_data' = 'false'
);

-- Statement 3: Quick Verification Query
SELECT
    image_filename,
    moderation_status,
    primary_category,
    max_confidence,
    processing_status,
    upload_timestamp
FROM pixel_shield_db.moderation_results
ORDER BY upload_timestamp DESC
LIMIT 10;
