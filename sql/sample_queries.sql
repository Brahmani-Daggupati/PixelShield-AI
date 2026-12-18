-- ==============================================================================
-- Pixel Shield AI - Analytics & Reporting SQL Queries for Amazon Athena
-- ==============================================================================

-- 1. Summary KPI Counts by Moderation Status
SELECT
    moderation_status,
    COUNT(*) AS total_images,
    ROUND(AVG(max_confidence), 2) AS average_max_confidence
FROM pixel_shield_db.moderation_results
GROUP BY moderation_status
ORDER BY total_images DESC;

-- 2. Recent Moderation History (Newest First)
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
    image_size_bytes,
    rekognition_model_version
FROM pixel_shield_db.moderation_results
ORDER BY upload_timestamp DESC, processing_timestamp DESC
LIMIT 200;

-- 3. Filter Only Unsafe & Review Required Images for Human Audit
SELECT
    image_filename,
    s3_image_key,
    moderation_status,
    primary_category,
    max_confidence,
    label_names,
    processing_timestamp
FROM pixel_shield_db.moderation_results
WHERE moderation_status IN ('UNSAFE', 'REVIEW REQUIRED')
ORDER BY max_confidence DESC, upload_timestamp DESC;

-- 4. Moderation Category Breakdown (Unnesting Structured Rekognition Labels)
SELECT
    lbl.name AS category_name,
    COALESCE(NULLIF(lbl.parent_name, ''), lbl.name) AS parent_category,
    COUNT(*) AS detection_count,
    ROUND(AVG(lbl.confidence), 2) AS avg_confidence,
    ROUND(MAX(lbl.confidence), 2) AS peak_confidence
FROM pixel_shield_db.moderation_results
CROSS JOIN UNNEST(moderation_labels) AS t(lbl)
GROUP BY lbl.name, COALESCE(NULLIF(lbl.parent_name, ''), lbl.name)
ORDER BY detection_count DESC, avg_confidence DESC;

-- 5. Daily Processing Trend by Moderation Status
SELECT
    substr(upload_timestamp, 1, 10) AS upload_date,
    moderation_status,
    COUNT(*) AS image_count
FROM pixel_shield_db.moderation_results
WHERE upload_timestamp IS NOT NULL AND upload_timestamp <> ''
GROUP BY substr(upload_timestamp, 1, 10), moderation_status
ORDER BY upload_date ASC, moderation_status;

-- 6. Audit Failed Processing Jobs
SELECT
    image_filename,
    s3_image_key,
    processing_timestamp,
    error_message
FROM pixel_shield_db.moderation_results
WHERE processing_status = 'FAILED'
ORDER BY processing_timestamp DESC;
