# Balance Logic Walkthrough — Smart Leave and Absence Management Engine

## 1. Zero-Hardcoding Policy Configuration (`leave_types_config`)
All leave types (`SICK`, `CASUAL`, `EARNED`, `UNPAID`) and their rules live in the DynamoDB `leave_types_config` table (PK: `leave_type`). HR administrators can adjust `annual_quota`, `enforce_quota`, `carry_forward_enabled`, `max_carry_forward`, or `hr_approval_threshold_days` directly in DynamoDB without redeploying Lambda code.

## 2. Balance Storage Model (`leave_balances`)
`leave_balances` uses `PK: employee_id` and `SK: leave_type_year` (e.g., `EARNED#2026`), guaranteeing exactly one record per employee, per leave type, per calendar year. Each item tracks `annual_quota`, `carry_forward_days`, `used_days`, `remaining_days`, and `last_carry_forward_year`.

## 3. Two-Phase Quota Enforcement (No Double-Counting)
1. **Submission Pre-Check (`submit_leave`)**: Reads `leave_types_config` and `leave_balances`. For quota-enforced types (`enforce_quota = true`), if `duration_days > remaining_days`, the request is immediately saved with `status = AUTO_REJECTED` and a clear reason message via SES. **No balance is deducted at submission.**
2. **Atomic Final-Approval Deduction (`finalize_leave`)**: Balance is decremented **only** when Step Functions reaches `FinalizeApproved` (after Manager approval for `<= 5` working days, or Manager + HR Admin approval for `> 5` working days). Deduction uses DynamoDB `TransactWriteItems` with two conditional updates:
   - `leave_balances`: `SET remaining_days = remaining_days - :d, used_days = used_days + :d` with `ConditionExpression: remaining_days >= :d`
   - `leave_requests`: `SET status = 'APPROVED'` with `ConditionExpression: status <> 'APPROVED'`
   If a concurrent approval already consumed the balance, `TransactionCanceledException` safely aborts the deduction and transitions the second request to `AUTO_REJECTED`.

## 4. Unpaid Leave & Weekly Carry-Forward
- **Unpaid Leave (`UNPAID`)**: Configured with `enforce_quota = false`, allowing approval without decrementing paid quotas while still recording dates on the live absence calendar.
- **Weekly EventBridge Job (`weekly_carryforward_summary`)**: Runs every Monday at 08:00 UTC (`cron(0 8 ? * MON *)`), applies capped carry-forward (`min(prev_remaining, max_carry_forward)`) idempotently using `last_carry_forward_year`, and emails each employee a formatted SES balance summary.
