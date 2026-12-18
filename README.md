# Pixel Shield AI

**Official Project Title:** Cloud-Based Automated Image Moderation Pipeline Using AWS Rekognition  
**Tagline:** *Smart Vision. Safer Digital World.*

---

## 1. Project Introduction

**Pixel Shield AI** is a serverless, event-driven cloud image moderation platform built on **Amazon Web Services (AWS)** and **Python**. Whenever a user uploads an image, it is validated and stored in **Amazon S3**, automatically triggers an **AWS Lambda** function, gets analyzed for unsafe content using **Amazon Rekognition**, persists structured JSON moderation outputs back to S3, and provides real-time SQL querying via **Amazon Athena** inside a modern **Streamlit** security dashboard.

---

## 2. Problem Statement

The rapid growth of social media apps, community forums, and e-commerce platforms has generated an unprecedented volume of user-uploaded images. Manual image moderation is slow, costly, inconsistent, and impossible to scale reliably.

Pixel Shield AI solves this challenge with an automated, serverless AWS pipeline that flags unsafe content (such as explicit material or violence), quantifies risk using confidence scores, routes borderline cases for human review, and stores every decision in an auditable cloud analytics store.

---

## 3. Project Objectives

1. Automatically upload validated JPG, JPEG, and PNG images to **Amazon S3**.
2. Trigger **AWS Lambda** automatically on new uploads without recursive execution loops.
3. Detect inappropriate or unsafe image content using **Amazon Rekognition (`DetectModerationLabels`)**.
4. Generate structured moderation labels and confidence percentages.
5. Classify images into **SAFE**, **REVIEW REQUIRED**, or **UNSAFE** using configurable thresholds.
6. Persist single-line JSON moderation results in a separate S3 `results/` prefix without modifying original uploads.
7. Query and analyze moderation records using **Amazon Athena** and the **AWS Glue Data Catalog**.
8. Display live metrics, image previews, confidence bars, history, and charts in a **Streamlit** dashboard.
9. Provide filename search, status filtering, sorting, and downloadable JSON/CSV moderation reports.
10. Follow AWS security best practices with least-privilege **IAM** policies and zero hardcoded credentials.

---

## 4. Mandatory Technology Stack

| Technology | Role in Pixel Shield AI |
|---|---|
| **Python** | Primary backend, Lambda, data processing, and testing language |
| **Streamlit** | Interactive dark-navy & electric-blue web security dashboard |
| **Amazon S3** | Private object storage for `uploads/`, `results/`, and `athena-results/` |
| **AWS Lambda** | Event-driven serverless compute analyzing new images automatically |
| **Amazon Rekognition** | Deep-learning image moderation (`DetectModerationLabels` API) |
| **AWS IAM** | Least-privilege roles & policies governing Lambda and dashboard access |
| **Amazon Athena** | Serverless SQL query engine over JSON results via AWS Glue Data Catalog |
| **Boto3** | Official AWS SDK for Python connecting Streamlit and Lambda to AWS services |
| **GitHub** | Version control and collaborative source code hosting |

---

## 5. System Architecture

```mermaid
flowchart LR
    A["Streamlit Dashboard (app.py)"] -->|"1. Upload Image"| B["Amazon S3 (uploads/)"]
    B -->|"2. S3 ObjectCreated Event"| C["AWS Lambda (lambda_function.py)"]
    C -->|"3. DetectModerationLabels"| D["Amazon Rekognition"]
    D -->|"4. Labels & Confidence"| C
    C -->|"5. Save Single-Line JSON"| E["Amazon S3 (results/)"]
    E -.->|"6. External Table"| F["Amazon Athena + Glue"]
    A -->|"7. SQL Queries"| F
    F -->|"8. Query Outputs"| G["Amazon S3 (athena-results/)"]
```

For full sequence diagrams, JSON schemas, and anti-recursion design details, see [docs/architecture.md](docs/architecture.md).

---

## 6. Project Folder Structure & File Purposes

```text
Pixel-Shield-AI/
├── app.py                          # Main 6-page Streamlit web dashboard (Overview, Upload, Results, History, Analytics, About)
├── lambda_function.py              # Self-contained AWS Lambda handler triggered by S3 uploads/ events
├── requirements.txt                # Python dependencies (streamlit, boto3, pandas, plotly, pillow, pytest, moto)
├── README.md                       # Primary project documentation
├── .env.example                    # Non-secret environment template (copy to .env locally)
├── .gitignore                      # Excludes .env, virtual environments, keys, and caches from Git
│
├── .streamlit/
│   └── config.toml                 # Streamlit theme & upload size configuration
│
├── config/
│   └── project_config.py           # Centralized configuration loader & safe non-secret config validator
│
├── services/
│   ├── __init__.py                 # Services package initializer
│   ├── aws_service.py              # Boto3 integration for S3, Athena, Glue, STS & sanitized error handling
│   ├── moderation_utils.py         # Pillow image validation, key generation, label parsing, analytics math
│   └── ui_styles.py                # Dark navy & electric blue CSS theme, KPI cards, status badges, Plotly styling
│
├── sql/
│   ├── create_table.sql            # Athena database & Glue external table DDL (OpenX JSON SerDe)
│   └── sample_queries.sql          # Ready-to-run Athena analytics, filtering, and trend SQL queries
│
├── iam/
│   ├── lambda_execution_policy.json # Least-privilege IAM policy for AWS Lambda role
│   └── dashboard_iam_policy.json    # Least-privilege IAM policy for Streamlit dashboard (IAM user / EC2 role)
│
├── docs/
│   ├── architecture.md             # Mermaid diagrams, data flow, JSON format, and security architecture
│   └── deployment_guide.md         # Complete AWS Console guide & 6 implementation milestones
│
├── tests/
│   ├── __init__.py                 # Tests package initializer
│   └── test_pixel_shield.py        # Automated pytest suite covering all 15 test cases
│
├── assets/
│   └── logo.png                    # Pixel Shield AI custom security shield & AI vision logo
│
├── Pixel_Shield_AI_Source.zip      # Packaged complete source code and documentation archive
└── Pixel_Shield_AI_Project_Guide.pdf # Complete printable project handbook (architecture, milestones, testing)
```

---

## 7. Quick Installation & Configuration

### Step 1: Clone or Open the Project
```bash
git clone https://github.com/YOUR_USERNAME/Pixel-Shield-AI.git
cd Pixel-Shield-AI
```

### Step 2: Create a Virtual Environment & Install Packages
```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### Step 3: Configure Environment Variables & AWS Credentials
```powershell
Copy-Item .env.example .env
aws configure --profile pixel-shield
```
Update `.env` with your real S3 bucket name and profile (never commit `.env` to Git):
```ini
AWS_REGION=us-east-1
AWS_PROFILE=pixel-shield
S3_BUCKET_NAME=pixel-shield-ai-your-unique-id
S3_UPLOAD_PREFIX=uploads/
S3_RESULTS_PREFIX=results/
S3_ATHENA_PREFIX=athena-results/
ATHENA_DATABASE=pixel_shield_db
ATHENA_TABLE=moderation_results
ATHENA_WORKGROUP=primary
MAX_FILE_SIZE_MB=10
CONFIDENCE_THRESHOLD_UNSAFE=80.0
CONFIDENCE_THRESHOLD_REVIEW=50.0
```

---

## 8. AWS Setup Summary (Default Region: `us-east-1`)

Follow [docs/deployment_guide.md](docs/deployment_guide.md) for exact AWS Console clicks across all 6 milestones:
1. **Amazon S3:** Create 1 private bucket (Block Public Access ON) with prefixes `uploads/`, `results/`, `athena-results/`.
2. **IAM Role (`PixelShieldLambdaRole`):** Attach `iam/lambda_execution_policy.json`.
3. **AWS Lambda (`pixel-shield-moderation-fn`):** Deploy `lambda_function.py` (Python 3.12+, 256 MB, 30s timeout).
4. **S3 Event Notification:** Trigger `pixel-shield-moderation-fn` on `ObjectCreated` events with **Prefix = `uploads/`**.
5. **Amazon Athena & Glue:** Set query output location to `s3://<bucket>/athena-results/` and run `sql/create_table.sql`.
6. **Dashboard IAM Permissions:** Attach `iam/dashboard_iam_policy.json` to your local IAM user (`pixel-shield-dashboard-user`) or EC2 instance profile role.

---

## 9. Running the Application

### Option A: Run Locally (Demonstration Mode)
```powershell
streamlit run app.py
```
Open `http://localhost:8501` and click **Test AWS Connection** in the left sidebar.

### Option B: Cloud Deployment (Amazon EC2)
Launch an Ubuntu EC2 instance with an attached IAM Instance Profile (`PixelShieldDashboardPolicy`), leave `AWS_PROFILE=` empty in `.env`, and run:
```bash
streamlit run app.py --server.port 8501 --server.address 0.0.0.0
```
See Milestone 4 in [docs/deployment_guide.md](docs/deployment_guide.md) for security group and deployment details.

---

## 10. Testing & Verification

Run the automated test suite locally:
```powershell
pytest -v
```

### Test Case Coverage Matrix

| # | Test Scenario | Automated Test / Verification Mode |
|---|---|---|
| 1 | Uploading a valid JPG/PNG image | Executed locally (`test_01_valid_image_validation_and_s3_upload`, Pillow + Moto S3) |
| 2 | Uploading unsupported, corrupt, empty, or oversized files | Executed locally (`test_02_unsupported_corrupted_empty_and_oversized_files`) |
| 3 | Uploading multiple images without overwriting | Executed locally (`test_03_multiple_uploads_generate_distinct_keys`, Moto S3) |
| 4 | Automatic Lambda trigger & recursion prevention | Executed locally (`test_04_lambda_trigger_and_recursive_loop_prevention`) |
| 5 | Rekognition moderation-label detection | Verified via contract mock (`test_05_and_06_...`); live inference requires AWS account |
| 6 | Confidence score generation & sorting | Executed locally (`test_05_and_06_rekognition_label_extraction_and_confidence_scores`) |
| 7 | SAFE image classification | Executed locally (`test_07_safe_classification`) |
| 8 | UNSAFE image classification | Executed locally (`test_08_unsafe_classification`) |
| 9 | REVIEW REQUIRED classification | Executed locally (`test_09_review_required_classification`) |
| 10 | Saving single-line JSON results to S3 (`results/`) | Executed locally (`test_10_results_saved_to_s3_as_single_line_athena_json_without_overwriting_upload`) |
| 11 | Athena SQL query execution & pagination | Verified via Athena response mock (`test_11_and_12_...`); live SQL requires AWS Athena |
| 12 | Dashboard result retrieval by S3 key | Executed locally (`test_11_and_12_athena_query_execution_pagination_and_retrieval`) |
| 13 | Image history filtering, analytics & SQL DDL validation | Executed locally (`test_13_history_analytics_and_sql_script_presence`) |
| 14 | AWS credential & IAM permission error handling | Executed locally (`test_14_aws_permission_and_credential_error_handling`) |
| 15 | Invalid or inaccessible S3 object handling in Lambda | Executed locally (`test_15_invalid_or_inaccessible_s3_objects_in_lambda`) |
| Live | Real AWS end-to-end smoke check | `RUN_LIVE_AWS_TESTS=1 pytest -m live_aws` (requires real AWS credentials & resources) |

---

## 11. Troubleshooting Quick Reference

| Issue | Likely Cause | Fix |
|---|---|---|
| **AWS Connection Unavailable** in dashboard | Missing `.env`, invalid `AWS_PROFILE`, or placeholder `S3_BUCKET_NAME` | Configure `aws configure` and set your real `S3_BUCKET_NAME` in `.env`. |
| **Athena table not found** error | `sql/create_table.sql` has not been executed yet | Run Statements 1 and 2 of `sql/create_table.sql` in the Athena Query Editor. |
| **Upload succeeds, but no result appears** | S3 Event Notification prefix missing or Lambda IAM role incomplete | Confirm S3 trigger prefix is `uploads/` and inspect CloudWatch Logs for `/aws/lambda/pixel-shield-moderation-fn`. |
| **Athena returns `AccessDenied`** | Missing AWS Glue permissions on dashboard policy | Attach all statements from `iam/dashboard_iam_policy.json` including `glue:GetDatabase` and `glue:GetTable`. |
| **Athena returns empty/malformed rows** | Pretty-printed multi-line JSON or mixed files inside `results/` | Keep Lambda compact single-line JSON (`json.dumps(..., separators=(",", ":"))`) and keep `athena-results/` outside `results/`. |
