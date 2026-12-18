# Pixel Shield AI — Complete AWS Setup & 6-Milestone Deployment Guide

**Project Title:** Cloud-Based Automated Image Moderation Pipeline Using AWS Rekognition  
**Default AWS Region:** `us-east-1` (N. Virginia)  
**Target Audience:** Beginner Engineering Students & Project Demonstrators

---

## Before You Begin: Prerequisites & Naming Conventions

Choose a globally unique S3 bucket name before starting. Because S3 bucket names must be unique across all AWS accounts worldwide, append your initials or student ID and random digits, for example:
- **S3 Bucket Name:** `pixel-shield-ai-<your-initials>-2026` (referred to below as `YOUR_S3_BUCKET_NAME`)
- **AWS Region:** `us-east-1`
- **Lambda Function Name:** `pixel-shield-moderation-fn`
- **Lambda IAM Role Name:** `PixelShieldLambdaRole`
- **Athena Database:** `pixel_shield_db`
- **Athena Table:** `moderation_results`

Also find your **12-digit AWS Account ID** by clicking your account name in the top-right corner of the AWS Management Console (referred to below as `YOUR_AWS_ACCOUNT_ID`).

---

## Least-Privilege IAM Permissions Explained

Pixel Shield AI uses two dedicated IAM policies located in the `iam/` folder:

### A. Lambda Execution Policy ([iam/lambda_execution_policy.json](../iam/lambda_execution_policy.json))
| Permission | Resource Scope | Why It Is Needed |
|---|---|---|
| `logs:CreateLogGroup`, `logs:CreateLogStream`, `logs:PutLogEvents` | `/aws/lambda/pixel-shield-moderation-fn:*` | Allows Lambda to write execution diagnostics and errors to Amazon CloudWatch Logs. |
| `s3:GetObject` | `arn:aws:s3:::BUCKET/uploads/*` | Allows Lambda to read metadata/objects strictly from the `uploads/` folder only. |
| `s3:PutObject` | `arn:aws:s3:::BUCKET/results/*` | Allows Lambda to save moderation JSON outputs strictly into `results/` (cannot overwrite `uploads/`). |
| `rekognition:DetectModerationLabels` | `*` | Allows Lambda to call Amazon Rekognition's moderation API (AWS does not support resource-level ARNs for this action). |

### B. Streamlit Dashboard Policy ([iam/dashboard_iam_policy.json](../iam/dashboard_iam_policy.json))
| Permission | Resource Scope | Why It Is Needed |
|---|---|---|
| `s3:PutObject` | `arn:aws:s3:::BUCKET/uploads/*` | Lets the Streamlit UI upload validated images only into `uploads/`. |
| `s3:GetObject` | `uploads/*`, `results/*`, `athena-results/*` | Lets Streamlit display private image previews and read Athena query result files. |
| `s3:PutObject`, `s3:AbortMultipartUpload` | `arn:aws:s3:::BUCKET/athena-results/*` | Required by Athena to write query output CSV/metadata files under `athena-results/`. |
| `s3:ListBucket`, `s3:GetBucketLocation` | `arn:aws:s3:::BUCKET` | Required by Athena & S3 health checks to locate the bucket and list `results/` objects during SQL queries. |
| `athena:StartQueryExecution`, `athena:GetQueryExecution`, `athena:GetQueryResults`, `athena:StopQueryExecution`, `athena:GetWorkGroup` | `workgroup/primary` | Lets Streamlit execute SQL queries, wait for completion, and fetch table rows. |
| `glue:GetDatabase`, `glue:GetDatabases`, `glue:GetTable`, `glue:GetTables`, `glue:GetPartition`, `glue:GetPartitions` | `catalog`, `pixel_shield_db`, `moderation_results` | Athena stores table definitions in the AWS Glue Data Catalog; without these permissions, Athena queries fail with AccessDenied. |

---

# Six Implementation Milestones

---

## Milestone 1: AWS Infrastructure Setup

### Objective
Create the Amazon S3 bucket and prefixes, IAM roles/policies, AWS Lambda moderation function, S3 Event Notification trigger, and Amazon Athena / Glue database & table in `us-east-1`.

### Step-by-Step AWS Console Instructions

#### Step 1.1 — Create Amazon S3 Bucket and Folder Prefixes
1. Open **AWS Management Console** → confirm top-right region is **US East (N. Virginia) `us-east-1`**.
2. Search for **S3** → click **Buckets** → click **Create bucket**.
3. Configure:
   - **Bucket name:** `pixel-shield-ai-<your-id>-2026` (must be globally unique).
   - **Object Ownership:** ACLs disabled (recommended).
   - **Block Public Access settings:** Keep **Block all public access** **CHECKED** (security best practice).
   - Click **Create bucket**.
4. Open your new bucket and click **Create folder** three times to create:
   - `uploads` (becomes `uploads/`)
   - `results` (becomes `results/`)
   - `athena-results` (becomes `athena-results/`)

#### Step 1.2 — Create Lambda Execution IAM Role (`PixelShieldLambdaRole`)
1. Search for **IAM** → **Roles** → **Create role**.
2. **Trusted entity type:** `AWS service` → **Use case:** `Lambda` → click **Next**.
3. Skip managed policies for now → click **Next**.
4. **Role name:** `PixelShieldLambdaRole` → click **Create role**.
5. Open `PixelShieldLambdaRole` → **Permissions** tab → **Add permissions** → **Create inline policy** → switch to **JSON** tab.
6. Paste the contents of `iam/lambda_execution_policy.json`, replacing:
   - `YOUR_AWS_ACCOUNT_ID` with your 12-digit AWS Account ID
   - `YOUR_S3_BUCKET_NAME` with your exact S3 bucket name
7. Click **Next**, name the policy `PixelShieldLambdaPolicy`, and click **Create policy**.

#### Step 1.3 — Create the AWS Lambda Function
1. Search for **Lambda** → **Functions** → **Create function**.
2. Choose **Author from scratch**:
   - **Function name:** `pixel-shield-moderation-fn`
   - **Runtime:** `Python 3.12` (or `Python 3.13`)
   - **Architecture:** `x86_64`
   - **Permissions:** Expand *Change default execution role* → select **Use an existing role** → pick `PixelShieldLambdaRole`.
3. Click **Create function**.
4. Open the **Code** tab → open `lambda_function.py` in the workspace, copy the entire file, paste it into AWS Lambda's `lambda_function.py` editor, and click **Deploy**.
5. Go to **Configuration** → **General configuration** → **Edit**:
   - Set **Memory** to `256 MB`
   - Set **Timeout** to `30 seconds`
   - Click **Save**.
6. Go to **Configuration** → **Environment variables** → **Edit** and add:
   - `UPLOAD_PREFIX` = `uploads/`
   - `RESULTS_PREFIX` = `results/`
   - `CONFIDENCE_THRESHOLD_UNSAFE` = `80.0`
   - `CONFIDENCE_THRESHOLD_REVIEW` = `50.0`
   - `REKOGNITION_MIN_CONFIDENCE` = `50.0`
   *(Note: Do NOT add `AWS_REGION` manually; AWS Lambda reserves and injects `AWS_REGION` automatically.)*

#### Step 1.4 — Configure S3 Event Notification Trigger (Non-Recursive)
1. Go back to **S3** → open your bucket → **Properties** tab.
2. Scroll to **Event notifications** → click **Create event notification**.
3. Configure:
   - **Event name:** `pixel-shield-upload-trigger`
   - **Prefix:** `uploads/` *(CRITICAL: Prevents `results/` writes from re-triggering Lambda!)*
   - **Suffix:** Leave empty *(Recommended so both `.jpg`/`.JPG` and `.png`/`.PNG` trigger cleanly; Lambda filters extensions case-insensitively).*
   - **Event types:** Check **All object create events (`s3:ObjectCreated:*`)**.
   - **Destination:** Select **Lambda function** → select `pixel-shield-moderation-fn`.
4. Click **Save changes**.

#### Step 1.5 — Configure Amazon Athena & AWS Glue Table
1. Search for **Athena** → **Query editor**.
2. If prompted for a query result location (or click **Settings** tab → **Manage**):
   - Set **Location of query result** to `s3://YOUR_S3_BUCKET_NAME/athena-results/`
   - Click **Save**.
3. Open `sql/create_table.sql`, replace `YOUR_S3_BUCKET_NAME` with your actual bucket name.
4. Run **Statement 1** (`CREATE DATABASE IF NOT EXISTS pixel_shield_db...`), then **Statement 2** (`CREATE EXTERNAL TABLE IF NOT EXISTS pixel_shield_db.moderation_results...`).

### Expected Output
- Database `pixel_shield_db` and table `moderation_results` appear in Athena's left schema panel.
- S3 Event Notification shows `pixel-shield-upload-trigger` targeting `pixel-shield-moderation-fn` on prefix `uploads/`.

### Verification Checklist
- [ ] S3 bucket created with Block Public Access enabled and folders `uploads/`, `results/`, `athena-results/`.
- [ ] `PixelShieldLambdaRole` has CloudWatch, `uploads/*` read, `results/*` write, and Rekognition permissions.
- [ ] `pixel-shield-moderation-fn` deployed with 30s timeout and environment variables.
- [ ] S3 event notification prefix is strictly `uploads/`.
- [ ] Athena query output location is `s3://YOUR_S3_BUCKET_NAME/athena-results/` and table `moderation_results` exists.

### Common Errors & Solutions
- **Error:** `Unable to validate the following destination configurations` when saving S3 event notification.
  **Solution:** Ensure Lambda function is in the same region (`us-east-1`) as the S3 bucket. If added from Lambda Console (`Add trigger -> S3`), AWS automatically adds the S3 invoke permission.
- **Error:** Recursive Lambda loop / skyrocketing invocations.
  **Solution:** Verify the S3 trigger Prefix is `uploads/` (never blank) and `RESULTS_PREFIX` is `results/`.

---

## Milestone 2: Source Code and GitHub Setup

### Objective
Understand the project structure, prepare `.gitignore` so secrets are never pushed, and push Pixel Shield AI to a GitHub repository.

### Step-by-Step Instructions
1. Open the project root directory (`Pixel-Shield-AI` / `d:\HARSHITH PERSONAL\bujji`).
2. Verify all required files exist (`app.py`, `lambda_function.py`, `requirements.txt`, `config/project_config.py`, `services/`, `sql/`, `iam/`, `docs/`, `tests/`, `assets/logo.png`, `.gitignore`, `.env.example`).
3. Confirm `.env` is listed in `.gitignore` and is **NOT** tracked by Git.
4. Create a new repository on GitHub named `Pixel-Shield-AI`.

### Commands to Execute
```bash
git init
git status
git add .
git commit -m "Initial commit: Pixel Shield AI automated AWS image moderation pipeline"
git branch -M main
git remote add origin https://github.com/YOUR_USERNAME/Pixel-Shield-AI.git
git push -u origin main
```

### Expected Output
`git status` never lists `.env` or `.venv/`. All source code, SQL, IAM templates, and docs appear cleanly on GitHub.

### Verification Checklist
- [ ] Repository created on GitHub.
- [ ] `.gitignore` prevents `.env`, `.venv/`, and credential files from being committed.
- [ ] `README.md` renders cleanly on the GitHub homepage.

### Common Errors & Solutions
- **Error:** `git` is not recognized in PowerShell.
  **Solution:** Install Git for Windows from `https://git-scm.com/download/win` and restart your terminal.
- **Error:** Accidentally committed `.env` before adding `.gitignore`.
  **Solution:** Rotate/revoke the exposed AWS keys immediately in IAM Console, run `git rm --cached .env`, commit, and update `.env` with fresh credentials.

---

## Milestone 3: Cloud Environment Configuration

### Objective
Set up Python, install required dependencies, create a least-privilege IAM User for local development, and configure `.env` and AWS CLI credentials securely.

### Step-by-Step AWS Console Navigation (Dashboard IAM User)
1. Go to **IAM** → **Users** → **Create user**.
2. **User name:** `pixel-shield-dashboard-user` → click **Next**.
3. Select **Attach policies directly** → **Create policy** → **JSON** tab.
4. Paste `iam/dashboard_iam_policy.json` (replacing `YOUR_AWS_ACCOUNT_ID` and `YOUR_S3_BUCKET_NAME`), name it `PixelShieldDashboardPolicy`, and attach it to `pixel-shield-dashboard-user`.
5. Open `pixel-shield-dashboard-user` → **Security credentials** tab → **Create access key** → select **Local code** → save the **Access key ID** and **Secret access key**.

### Commands to Execute (Windows PowerShell)
```powershell
# 1. Create and activate Python virtual environment
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 2. Install all project dependencies
pip install -r requirements.txt

# 3. Install AWS CLI v2 if needed and configure named profile securely
aws configure --profile pixel-shield
# Enter Access Key ID, Secret Access Key, region: us-east-1, output: json

# 4. Create local .env from template
Copy-Item .env.example .env
```

Edit `.env` with your actual values:
```ini
AWS_REGION=us-east-1
AWS_PROFILE=pixel-shield
S3_BUCKET_NAME=pixel-shield-ai-<your-id>-2026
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

### Expected Output
Running `aws sts get-caller-identity --profile pixel-shield` prints JSON containing your `UserId`, `Account`, and `Arn` ending in `user/pixel-shield-dashboard-user`.

### Verification Checklist
- [ ] Virtual environment active and `pip list` shows `streamlit`, `boto3`, `plotly`, `pandas`, `pillow`.
- [ ] AWS credentials configured via `aws configure --profile pixel-shield` (never hardcoded in Python files).
- [ ] `.env` updated with your exact `S3_BUCKET_NAME` and `AWS_PROFILE=pixel-shield`.

### Common Errors & Solutions
- **Error:** `ProfileNotFound: The config profile (pixel-shield) could not be found`.
  **Solution:** Run `aws configure --profile pixel-shield` or leave `AWS_PROFILE=` empty in `.env` if using the `[default]` AWS profile.
- **Error:** `AccessDenied` on Athena query.
  **Solution:** Confirm `glue:GetDatabase` and `glue:GetTable` are included in `PixelShieldDashboardPolicy`.

---

## Milestone 4: Application Deployment and AWS Integration

### Objective
Launch the Streamlit dashboard (Option A: Local Demonstration, or Option B: Cloud EC2 Deployment) and verify live connectivity across STS, S3, Lambda, Rekognition, and Athena.

### Option A: Local Demonstration (Recommended for College Viva / Demo)
```powershell
.\.venv\Scripts\Activate.ps1
streamlit run app.py
```
1. Browser opens `http://localhost:8501`.
2. In the left dark-navy sidebar, click **Test AWS Connection**.
3. Verify the green banner displays **AWS Pipeline Connected** with your Region, S3 Bucket, and Athena Table.

### Option B: Cloud Deployment on Amazon EC2 (Ubuntu 24.04)
Instead of rewriting the dashboard into Flask, run Streamlit directly behind an EC2 security group and **IAM Instance Profile** (so zero access keys are stored on the server!):

1. **Create EC2 IAM Role:**
   - **IAM** → **Roles** → **Create role** → **AWS service: EC2**.
   - Attach `PixelShieldDashboardPolicy` → name the role `PixelShieldEC2DashboardRole`.
2. **Launch EC2 Instance:**
   - **EC2 Console** → **Launch instance** (`t3.small` or `t3.micro`, Ubuntu 24.04 LTS, region `us-east-1`).
   - Under **Advanced details** → **IAM instance profile** → select `PixelShieldEC2DashboardRole`.
   - Under **Security group**: allow **SSH (port 22)** from *My IP*, and **Custom TCP (port 8501)** from *My IP* (or put behind an ALB/Nginx HTTPS proxy for production).
3. **Deploy on EC2 via SSH:**
   ```bash
   sudo apt update && sudo apt install -y python3-venv python3-pip git
   git clone https://github.com/YOUR_USERNAME/Pixel-Shield-AI.git
   cd Pixel-Shield-AI
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   cp .env.example .env
   # Edit .env: set S3_BUCKET_NAME=pixel-shield-ai-<your-id>-2026 and leave AWS_PROFILE= blank!
   streamlit run app.py --server.port 8501 --server.address 0.0.0.0
   ```

### Local Execution vs. Cloud Deployment Comparison

| Aspect | Option A: Local Demonstration | Option B: Cloud Deployment (EC2) |
|---|---|---|
| **Authentication** | AWS CLI named profile (`~/.aws/credentials`) | EC2 IAM Instance Profile Role (zero static keys on disk) |
| **Access URL** | `http://localhost:8501` | `http://<EC2-PUBLIC-IP>:8501` (or HTTPS domain via Nginx/ALB) |
| **Setup Speed** | Instant on student laptop | ~10 minutes server provisioning |
| **Best For** | Classroom viva, offline/local code walkthroughs | Multi-user demo, remote access, always-on portfolio showcase |

### Verification Checklist
- [ ] Sidebar shows green `Status: Connected`.
- [ ] Home/Overview displays real KPI cards without connection warnings.
- [ ] About Project page displays correct non-secret configuration values.

---

## Milestone 5: Functional Testing

### Objective
Execute automated tests locally and verify end-to-end real AWS image moderation across Upload, S3, Lambda, Rekognition, Athena, History, and Analytics.

### Commands to Execute (Automated Local Test Suite)
```powershell
pytest -v
```
**Expected Output:** All 15 unit/integration tests in `tests/test_pixel_shield.py` pass (`12 passed, 1 skipped` where the 1 skipped test is the optional `live_aws` test unless `RUN_LIVE_AWS_TESTS=1` is set).

### End-to-End Real AWS Functional Walkthrough
1. **Valid Safe Image Upload:** Open **Image Upload** → upload a clean `.jpg` or `.png` banner → click **Upload & Scan Image** → wait 3–5 seconds → click **Refresh Moderation Result** → verify **SAFE** badge and `0` unsafe labels.
2. **Invalid File Rejection:** Try uploading a `.txt` file or a renamed `.txt` as `.jpg` → verify Streamlit rejects it with a clear validation error before calling S3.
3. **AWS CloudWatch Verification:** Open **CloudWatch** → **Log groups** → `/aws/lambda/pixel-shield-moderation-fn` → verify log entry `Processed image=uploads/... status=SAFE`.
4. **S3 Separation Check:** In **S3 Console**, verify original image remains untouched in `uploads/`, JSON output file exists in `results/`, and Athena CSV output exists in `athena-results/`.
5. **Athena & Dashboard Verification:** Open **Image History**, test filename search and status filtering, export CSV, and inspect charts in **Analytics**.

### Common Errors & Solutions
- **Error:** Lambda result never appears after upload.
  **Solution:** Check S3 Event Notification prefix (`uploads/`), verify `PixelShieldLambdaRole` has `rekognition:DetectModerationLabels` and `s3:PutObject` on `results/*`, and inspect CloudWatch Logs for the Lambda function.
- **Error:** Athena returns 0 rows even though JSON files exist in `results/`.
  **Solution:** Verify `LOCATION 's3://YOUR_BUCKET/results/'` in `sql/create_table.sql` has a trailing `/` and matches the exact bucket name.

---

## Milestone 6: Final Verification and Cleanup

### Objective
Capture demonstration screenshots/evidence for project submission and safely delete AWS resources afterward to prevent ongoing cloud costs.

### Final Demo Evidence Checklist
1. Screenshot of **Home / Overview** showing connected AWS pipeline & KPI cards.
2. Screenshot of **Image Upload** showing validation, S3 upload confirmation, and refreshed moderation result.
3. Screenshot of **Image Moderation Results** displaying image preview, verdict banner, and confidence bars.
4. Screenshot of **Image History** & **Analytics** Plotly charts.
5. Screenshot of **AWS Console**: S3 folders (`uploads/`, `results/`), Lambda CloudWatch log, and Athena query output.
6. Output of `pytest -v` showing all automated tests passing.

### Safe AWS Resource Cleanup (After Project Evaluation)
1. **Empty S3 Bucket:** S3 Console → select bucket → **Empty** → type *permanently delete* → then **Delete** bucket.
2. **Delete Lambda Function:** Lambda Console → `pixel-shield-moderation-fn` → **Actions** → **Delete**.
3. **Delete Athena Table & Database:** Run in Athena Query Editor:
   ```sql
   DROP TABLE IF EXISTS pixel_shield_db.moderation_results;
   DROP DATABASE IF EXISTS pixel_shield_db;
   ```
4. **Delete IAM Role, User & Policies:** IAM Console → delete `PixelShieldLambdaRole`, `pixel-shield-dashboard-user`, `PixelShieldDashboardPolicy`, and `PixelShieldEC2DashboardRole` (if created).
5. **Delete EC2 Instance (if used):** EC2 Console → Instance state → **Terminate instance**.
6. **Delete CloudWatch Log Group:** CloudWatch → Log groups → `/aws/lambda/pixel-shield-moderation-fn` → **Delete log group(s)**.
