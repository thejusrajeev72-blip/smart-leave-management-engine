# Edge Case Report — Smart Leave and Absence Management Engine

## 1. Insufficient Leave Balance
- **Trigger**: Employee requests more working days than `remaining_days` for a quota-enforced leave type (e.g., 5 days of Sick Leave when 2 remain).
- **Primary Defense (`submit_leave`)**: Evaluates `duration_days <= remaining_days` before launching Step Functions; writes `status = AUTO_REJECTED` with exact requested vs. available days and emails the employee via SES.
- **Race-Condition Defense (`finalize_leave`)**: If two simultaneous requests both pass submission pre-check (e.g., two 3-day requests when 4 days remain), DynamoDB `TransactWriteItems` enforces `ConditionExpression: remaining_days >= :d` at final approval. The first succeeds; the second cancels cleanly and transitions to `AUTO_REJECTED` without negative balances.

## 2. Overlapping Dates
- **Trigger**: Employee submits a leave whose inclusive range `[start_new, end_new]` intersects any existing `APPROVED`, `PENDING_MANAGER`, `PENDING_HR`, or `ESCALATED_TO_HR` request.
- **Logic**: `start_new <= end_existing AND start_existing <= end_new`.
- **Boundary Handling**:
  - Same-day overlap (e.g., existing ends Dec 14, new starts Dec 14) → **Blocked** (`AUTO_REJECTED` with conflicting `request_id`).
  - Adjacent dates (e.g., existing ends Dec 14, new starts Dec 15) → **Allowed**.
  - Previously `REJECTED` or `AUTO_REJECTED` dates → **Ignored** (employee may re-apply).

## 3. Manager Inaction After 48 Hours
- **Trigger**: Manager does not click Approve or Reject within 48 hours of submission.
- **Step Functions Mechanism**: `WaitForManagerApproval` uses `arn:aws:states:::lambda:invoke.waitForTaskToken` with `TimeoutSeconds: 172800` (48 hours) and a `Catch` block for `States.Timeout`.
- **Automated Escalation**:
  1. The original manager signed URL expires at 48 hours (`exp` claim in HMAC-SHA256 token).
  2. Step Functions transitions to `EscalateManagerTimeout`, notifying both the employee and HR Admin via SES.
  3. `WaitForHRApprovalAfterEscalation` issues a fresh single-use `jti` token and `task_token` to HR Admin (`status = ESCALATED_TO_HR`), invalidating the old manager link so stale clicks return HTTP 409.
  4. If HR Admin also does not respond within 48 hours, `MarkExpired` closes the request cleanly (`status = EXPIRED`) with zero balance deduction.
