"""Lambda: weekly_carryforward_summary - EventBridge weekly cron for carry-forward credits and SES summaries."""
import os
from collections import defaultdict
from datetime import datetime, timezone
import boto3
from shared.utils import compute_carry_forward

dynamodb = boto3.resource("dynamodb")
ses = boto3.client("ses")

BALANCES_TABLE = os.environ.get("LEAVE_BALANCES_TABLE", "leave_balances")
CONFIG_TABLE = os.environ.get("LEAVE_CONFIG_TABLE", "leave_types_config")
SENDER_EMAIL = os.environ.get("SENDER_EMAIL", "hr-noreply@example.com")


def lambda_handler(event, context):
    balances_tbl = dynamodb.Table(BALANCES_TABLE)
    config_tbl = dynamodb.Table(CONFIG_TABLE)

    current_year = datetime.now(timezone.utc).year
    prev_year = current_year - 1
    now_iso = datetime.now(timezone.utc).isoformat()

    configs = {c["leave_type"]: c for c in config_tbl.scan().get("Items", [])}
    all_balances = balances_tbl.scan().get("Items", [])

    by_employee = defaultdict(list)
    for item in all_balances:
        by_employee[item["employee_id"]].append(item)

    credited_count = 0
    emailed_count = 0

    for employee_id, records in by_employee.items():
        by_key = {r["leave_type_year"]: r for r in records}
        employee_email = records[0].get("employee_email")
        employee_name = records[0].get("employee_name", employee_id)

        # 1. Re-credit eligible carry-forward from previous year if not yet credited for current_year
        for leave_type, cfg in configs.items():
            prev_rec = by_key.get(f"{leave_type}#{prev_year}")
            curr_key = f"{leave_type}#{current_year}"
            curr_rec = by_key.get(curr_key)
            if prev_rec and curr_rec and int(curr_rec.get("last_carry_forward_year", 0)) < prev_year:
                cf_days = compute_carry_forward(int(prev_rec.get("remaining_days", 0)), cfg)
                if cf_days > 0:
                    balances_tbl.update_item(
                        Key={"employee_id": employee_id, "leave_type_year": curr_key},
                        UpdateExpression="SET carry_forward_days = :cf, remaining_days = remaining_days + :cf, last_carry_forward_year = :py, updated_at = :now",
                        ExpressionAttributeValues={
                            ":cf": cf_days,
                            ":py": prev_year,
                            ":now": now_iso,
                        },
                    )
                    curr_rec["remaining_days"] = int(curr_rec["remaining_days"]) + cf_days
                    curr_rec["carry_forward_days"] = cf_days
                    credited_count += 1

        # 2. Send weekly balance summary email via SES
        current_year_recs = [r for r in records if int(r.get("year", 0)) == current_year]
        if employee_email and current_year_recs:
            lines = [f"Hi {employee_name},", "", f"Here is your weekly leave balance summary for {current_year}:", ""]
            for r in sorted(current_year_recs, key=lambda x: x["leave_type"]):
                lines.append(
                    f"- {r['leave_type']}: {r['remaining_days']} remaining "
                    f"(Quota: {r['annual_quota']}, Carry-Forward: {r.get('carry_forward_days', 0)}, Used: {r.get('used_days', 0)})"
                )
            lines.extend(["", "Apply or view full history in the Smart Leave Portal."])
            try:
                ses.send_email(
                    Source=SENDER_EMAIL,
                    Destination={"ToAddresses": [employee_email]},
                    Message={
                        "Subject": {"Data": f"[Weekly Summary] Your {current_year} Leave Balances"},
                        "Body": {"Text": {"Data": "\n".join(lines)}},
                    },
                )
                emailed_count += 1
            except Exception:
                pass

    return {"carry_forward_credits_applied": credited_count, "summaries_emailed": emailed_count}
