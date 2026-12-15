# Smart Leave and Absence Management Engine

A full-cycle, serverless leave and absence management system built on AWS (**DynamoDB, Lambda, Step Functions, API Gateway, SNS, SES, EventBridge, Cognito, and S3**).

## Architecture Overview

```mermaid
flowchart LR
    UI["S3 Static Portal + Cognito"] --> API["API Gateway HTTP API"]
    API --> SUB["Lambda: submit_leave"]
    SUB --> CFG["DynamoDB: leave_types_config"]
    SUB --> BAL["DynamoDB: leave_balances"]
    SUB --> REQ["DynamoDB: leave_requests"]
    SUB --> SFN["AWS Step Functions Workflow"]
    SFN --> NOTIFY["Lambda: notify_approver (waitForTaskToken)"]
    NOTIFY --> SNS["SNS Manager / HR Topics"]
    NOTIFY --> SES["SES Approval & Lifecycle Emails"]
    SNS --> ACT["Signed URL -> API Gateway -> handle_approval_action"]
    ACT --> SFN
    SFN --> FIN["Lambda: finalize_leave (Atomic TransactWriteItems)"]
    FIN --> BAL
    FIN --> REQ
    EB["EventBridge Weekly Cron"] --> CF["Lambda: weekly_carryforward_summary"]
    CF --> BAL
    CF --> SES
```

## Repository Structure

- `template.yaml` — AWS SAM / CloudFormation infrastructure-as-code template
- `schema/dynamodb_schemas.json` — Table schemas, GSIs, and sample items (`leave_requests`, `leave_balances`, `leave_types_config`)
- `statemachine/leave_approval_workflow.asl.json` — Step Functions ASL definition with multi-level (>5 days) HR routing and 48-hour escalation timeout
- `backend/lambdas/` — Python 3.12 Lambda functions and shared utilities
- `frontend/` — S3 static website (Employee View + Manager/HR Absence Calendar + CSV export + Cognito auth + Demo Mode)
- `scripts/seed_dynamodb.py` — Seeds leave type rules and initial employee balances
- `docs/balance_logic_walkthrough.md` — Quota enforcement and atomic balance deduction walkthrough
- `docs/edge_case_report.md` — Analysis of insufficient balance, overlapping dates, and 48h manager inaction
- `tests/test_leave_engine.py` — Automated unit tests

## Deployment Guide (AWS SAM CLI)

1. **Verify SES Email Identities** in your target AWS region (e.g., `ap-south-1`):
   - Verify your sender address, test employee email, test manager email, and HR Admin email in Amazon SES (required while in SES Sandbox).
2. **Build & Deploy Backend**:
   ```bash
   sam build
   sam deploy --guided
   ```
   Provide `SenderEmail`, `HRAdminEmail`, and a strong `TokenSigningSecret`.
3. **Seed DynamoDB Tables**:
   ```bash
   export DEMO_EMPLOYEE_EMAIL="your-verified-email@example.com"
   python3 scripts/seed_dynamodb.py --env dev --region ap-south-1
   ```
4. **Deploy Static Frontend to S3**:
   Update `frontend/config.js` with `ApiEndpoint`, `CognitoUserPoolId`, and `CognitoClientId` from SAM outputs (`DEMO_MODE: false`), then sync:
   ```bash
   aws s3 sync frontend/ s3://<FrontendBucketName>/
   ```

## End-to-End Demo & Screenshot Runbook

1. **Employee Submits Leave**: Open the S3 portal (or `frontend/index.html` locally in Demo Mode), submit a **3-day Casual Leave** (single-level) and a **6-day Earned Leave** (multi-level > 5 days).
2. **Manager Approves via Signed Link**: Open the manager SNS/SES email and click **Approve Leave** (calls `GET /approvals/action?token=...`).
3. **Capture Step Functions Execution Screenshot**: Open AWS Console → Step Functions → `SmartLeaveApprovalWorkflow-dev` → select the execution → screenshot the **Graph view** showing `WaitForManagerApproval` → `CheckRequiresHRApproval` → `FinalizeApproved` → `SendFinalOutcomeEmail`.
4. **Capture SES Email Confirmation**: Screenshot the employee's inbox showing the **Submitted** and **Approved** confirmation emails.

## Running Unit Tests Locally

```bash
python3 -m unittest discover -s tests -v
```
