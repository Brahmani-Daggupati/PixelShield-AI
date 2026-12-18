# Pixel Shield AI — System Architecture & Data Flow

**Official Project Title:** Cloud-Based Automated Image Moderation Pipeline Using AWS Rekognition  
**Tagline:** *Smart Vision. Safer Digital World.*  
**Default AWS Region:** `us-east-1`

---

## 1. High-Level Architecture Diagram

```mermaid
flowchart LR
    User["User / Moderator (Web Browser)"]
    UI["Streamlit Dashboard (app.py + Boto3)"]
    S3Up["Amazon S3 Bucket (uploads/ prefix)"]
    Event["S3 Event Notification (ObjectCreated, Prefix: uploads/)"]
    Lambda["AWS Lambda (lambda_function.py)"]
    Rek["Amazon Rekognition (DetectModerationLabels API)"]
    S3Res["Amazon S3 Bucket (results/ prefix JSON)"]
    Glue["AWS Glue Data Catalog (pixel_shield_db.moderation_results)"]
    Athena["Amazon Athena (Serverless SQL Engine)"]
    S3Ath["Amazon S3 Bucket (athena-results/ prefix)"]
    IAM["AWS IAM (Least-Privilege Roles & Policies)"]

    User -->|"1. Upload JPG/JPEG/PNG"| UI
    UI -->|"2. Validated PutObject"| S3Up
    S3Up -->|"3. Auto Trigger"| Event
    Event -->|"4. Invoke Event"| Lambda
    Lambda -->|"5. Analyze S3Object"| Rek
    Rek -->|"6. Labels + Confidence"| Lambda
    Lambda -->|"7. Write Single-Line JSON"| S3Res
    S3Res -.->|"8. External Table Location"| Glue
    UI -->|"9. Execute SQL Query"| Athena
    Athena -->|"Reads Schema"| Glue
    Athena -->|"Scans JSON Records"| S3Res
    Athena -->|"Writes Query CSV/Meta"| S3Ath
    Athena -->|"10. Return Results"| UI
    UI -->|"11. Private Preview (GetObject)"| S3Up
    IAM -.->|"Governs Access"| Lambda
    IAM -.->|"Governs Access"| UI
```

---

## 2. End-to-End Event Sequence

```mermaid
sequenceDiagram
    autonumber
    actor U as User
    participant ST as Streamlit Dashboard (app.py)
    participant S3 as Amazon S3 (uploads / results)
    participant L as AWS Lambda (lambda_function.py)
    participant R as Amazon Rekognition
    participant A as Amazon Athena & Glue

    U->>ST: Select JPG/JPEG/PNG file & click "Upload & Scan Image"
    ST->>ST: Validate extension, <= 10 MB size, and Pillow header
    ST->>S3: PutObject to uploads/<timestamp>_<id>_<name>.jpg
    S3-->>ST: 200 OK Upload Confirmed
    S3->>L: S3 Event Notification (ObjectCreated on uploads/)
    L->>L: Verify key starts with uploads/ & not results/ (Anti-recursion)
    L->>S3: HeadObject (read original-filename & upload-timestamp metadata)
    L->>R: DetectModerationLabels(S3Object, MinConfidence=50.0)
    R-->>L: ModerationLabels[] + Confidence Scores
    L->>L: Classify -> SAFE / REVIEW REQUIRED / UNSAFE
    L->>S3: PutObject compact single-line JSON to results/<key>.json
    U->>ST: Click "Refresh Moderation Result"
    ST->>A: StartQueryExecution (SELECT ... WHERE s3_image_key = ?)
    A->>S3: Scan JSON files in results/
    A-->>ST: Return query rows via GetQueryResults
    ST->>S3: GetObject image bytes from uploads/ for private preview
    ST-->>U: Render status banner, confidence bars, history & analytics
```

---

## 3. AWS Services & Responsibilities

| AWS Service | Resource / Identifier | Role in Pixel Shield AI |
|---|---|---|
| **Amazon S3** | Single bucket with 3 prefixes (`uploads/`, `results/`, `athena-results/`) | Separates raw uploaded images from processed JSON records and Athena query outputs. Original uploaded images are never overwritten. |
| **AWS Lambda** | `pixel-shield-moderation-fn` (Python 3.12+) | Event-driven serverless compute triggered automatically whenever an object is created under `uploads/`. |
| **Amazon Rekognition** | `DetectModerationLabels` API | Pre-trained deep learning vision API returning moderation categories, parent taxonomies, and confidence scores (0–100%). |
| **AWS IAM** | `PixelShieldLambdaRole` & `PixelShieldDashboardPolicy` | Enforces least-privilege permissions scoped strictly to required buckets, prefixes, Athena workgroup, and Glue catalog resources. |
| **AWS Glue Data Catalog** | Database `pixel_shield_db`, Table `moderation_results` | Stores schema metadata (`org.openx.data.jsonserde.JsonSerDe`) mapping S3 JSON outputs into SQL columns. |
| **Amazon Athena** | Workgroup `primary` | Serverless SQL query engine powering dashboard overview metrics, search/filter history, and analytics aggregations. |
| **Python + Boto3 + Streamlit** | `app.py`, `services/aws_service.py` | Interactive dark-navy & electric-blue web interface connecting to AWS securely using the standard credential chain. |

---

## 4. Detailed Step-by-Step Workflow

### Step 1: Image Upload & Validation (`app.py` + `services/moderation_utils.py`)
1. The user uploads an image via Streamlit's file uploader.
2. `validate_uploaded_image()` enforces:
   - Allowed extensions: `.jpg`, `.jpeg`, `.png` (case-insensitive).
   - Non-empty payload (`size_bytes > 0`) and file size `<= MAX_FILE_SIZE_MB` (default `10 MB`, safely inside Rekognition's `15 MB` S3 limit).
   - Real image binary verification via Pillow `Image.verify()`, blocking text or executable files renamed as `.jpg`.
3. `generate_upload_s3_key()` creates a unique key `uploads/YYYYMMDD_HHMMSS_<uuid8>_<sanitized_name>` so repeated uploads of the same filename never overwrite earlier images.
4. Original filename and UTC timestamp are saved as S3 object metadata (`original-filename`, `upload-timestamp`).

### Step 2: Automatic Lambda Trigger & Anti-Recursion Guard (`lambda_function.py`)
1. Amazon S3 fires an `s3:ObjectCreated:*` event notification filtered strictly to prefix **`uploads/`**.
2. Inside `lambda_function.py`, `is_eligible_upload_key()` enforces a secondary code-level guard:
   - URL-decodes the S3 key with `urllib.parse.unquote_plus`.
   - Ignores folder markers ending with `/`.
   - Rejects any key inside `results/` or outside `uploads/`.
   - Aborts if `upload_prefix == results_prefix` in the same bucket.
3. This dual infrastructure + code defense guarantees **zero recursive Lambda invocation loops**.

### Step 3: Rekognition Analysis & Error Handling
1. Lambda retrieves metadata via `s3.head_object` and verifies the file extension and non-zero size.
2. Lambda calls `rekognition.detect_moderation_labels(Image={"S3Object": ...}, MinConfidence=...)`.
3. Any AWS API failure (`InvalidImageFormatException`, `InvalidS3ObjectException`, `ImageTooLargeException`, `AccessDeniedException`) is caught, sanitized, and saved to `results/` with `moderation_status = "ERROR"` and `processing_status = "FAILED"` so the pipeline fails gracefully and visibly.

### Step 4: Configurable Classification Logic
`classify_moderation_labels()` evaluates all returned labels against two configurable thresholds (defaults: `CONFIDENCE_THRESHOLD_REVIEW = 50.0`, `CONFIDENCE_THRESHOLD_UNSAFE = 80.0`):
- **`SAFE`**: Zero moderation labels meet or exceed `threshold_review` (`50.0%`).
- **`REVIEW REQUIRED`**: One or more labels fall between `threshold_review` (`50.0%`) and `threshold_unsafe` (`80.0%`), flagging the image for human inspection.
- **`UNSAFE`**: Highest confidence meets or exceeds `threshold_unsafe` (`80.0%`).

> **Important Note:** Amazon Rekognition provides probabilistic confidence scores and does not guarantee 100% perfection. Keeping a `REVIEW REQUIRED` tier enables safe human-in-the-loop oversight.

### Step 5: Athena-Compatible JSON Result Persistence
Lambda maps `uploads/<relative_key>` to `results/<relative_key>.json` and serializes **single-line compact JSON** (`json.dumps(..., separators=(",", ":")) + "\n"`).
Single-line JSON (NDJSON) is critical because `org.openx.data.jsonserde.JsonSerDe` treats every newline as a separate table row.

```json
{"image_filename":"sample.jpg","s3_image_key":"uploads/20261216_120000_abcd1234_sample.jpg","s3_result_key":"results/20261216_120000_abcd1234_sample.jpg.json","upload_timestamp":"2026-12-16T12:00:00Z","processing_timestamp":"2026-12-16T12:00:02Z","moderation_status":"SAFE","primary_category":"None","max_confidence":0.0,"avg_confidence":0.0,"label_count":0,"moderation_labels":[],"label_names":[],"confidence_scores":[],"moderation_labels_json":"[]","processing_status":"COMPLETED","error_message":"","threshold_unsafe":80.0,"threshold_review":50.0,"image_size_bytes":24512,"rekognition_model_version":"7.0"}
```

### Step 6: Amazon Athena & Glue Data Catalog Integration
- `sql/create_table.sql` creates database `pixel_shield_db` and external table `moderation_results` pointing to `s3://<bucket>/results/`.
- Query results are stored separately in `s3://<bucket>/athena-results/` so Athena output files are never scanned back into `moderation_results`.
- Parameterized Athena queries (`ExecutionParameters`) power filtered history search and single-image lookup safely against SQL injection.

### Step 7: Streamlit Interactive Dashboard (`app.py`)
- Queries live data from Amazon Athena (never hardcoded mock statistics).
- Fetches private uploaded images via `s3.get_object` so the S3 bucket remains completely private with **Block Public Access** enabled.
- Displays clear, sanitized diagnostics whenever AWS credentials, S3 bucket, or Athena table setup is missing.

---

## 5. Security Architecture Summary

| Security Control | Implementation in Pixel Shield AI |
|---|---|
| **No Hardcoded Keys** | `app.py` and `lambda_function.py` use Boto3's standard credential chain (IAM Role / AWS CLI profile / environment variables). |
| **Private S3 Bucket** | Block Public Access stays **ON**; Streamlit previews images securely via authenticated `s3:GetObject`. |
| **Prefix-Scoped IAM** | Lambda can only `GetObject` on `uploads/*` and `PutObject` on `results/*`. Dashboard can only upload to `uploads/*` and write Athena results to `athena-results/*`. |
| **Input Validation** | Validates extension, size (`<= 10 MB`), and binary JPEG/PNG structure using Pillow before uploading to S3. |
| **Sanitized Errors** | `sanitize_aws_error()` translates Boto3 exceptions into actionable guidance without leaking stack traces or secret tokens. |
| **Git Hygiene** | `.gitignore` blocks `.env`, `.streamlit/secrets.toml`, keys (`*.pem`, `*.key`), and virtual environments. |
