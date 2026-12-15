"""Lambda: submit_leave - Validates quota & overlapping dates, writes DynamoDB, starts Step Functions."""
import json
import os
import uuid
from datetime import datetime, timezone
import boto3
from boto3.dynamodb.conditions import Key

from shared.utils import (
    calculate_leave_days,
    evaluate_quota,
    find_overlapping_requests,
    json_response,
)

dynamodb = boto3.resource("dynamodb")
sfn = boto3.client("stepfunctions")
ses = boto3.client("ses")

REQUESTS_TABLE = os.environ.get("LEAVE_REQUESTS_TABLE", "leave_requests")
BALANCES_TABLE = os.environ.get("LEAVE_BALANCES_TABLE", "leave_balances")
CONFIG_TABLE = os.environ.get("LEAVE_CONFIG_TABLE", "leave_types_config")
STATE_MACHINE_ARN = os.environ.get("STATE_MACHINE_ARN", "")
SENDER_EMAIL = os.environ.get("SENDER_EMAIL", "hr-noreply@example.com")


def _send_auto_reject_email(to_email: str, employee_name: str, request_id: str, reason: str):
    try:
        ses.send_email(
            Source=SENDER_EMAIL,
            Destination={"ToAddresses": [to_email]},
            Message={
                "Subject": {"Data": f"[Leave Auto-Rejected] Request {request_id}"},
                "Body": {
                    "Text": {
                        "Data": (
                            f"Hi {employee_name},\n\n"
                            f"Your leave request ({request_id}) was automatically rejected.\n"
                            f"Reason: {reason}\n\n"
                            f"Please review your balance or existing approved dates in the Leave Portal."
                        )
                    }
                },
            },
        )
    except Exception:
        pass


def lambda_handler(event, context):
    body = json.loads(event.get("body") or "{}")
    employee_id = body.get("employee_id")
    employee_name = body.get("employee_name", employee_id)
    employee_email = body.get("employee_email")
    manager_id = body.get("manager_id", "MGR-2001")
    manager_email = body.get("manager_email")
    leave_type = (body.get("leave_type") or "").upper()
    start_date = body.get("start_date")
    end_date = body.get("end_date")
    reason = body.get("reason", "")

    if not all([employee_id, employee_email, manager_email, leave_type, start_date, end_date]):
        return json_response(400, {"error": "Missing required fields"})

    try:
        duration_days = calculate_leave_days(start_date, end_date, exclude_weekends=True)
    except ValueError as exc:
        return json_response(400, {"error": str(exc)})

    if duration_days <= 0:
        return json_response(400, {"error": "Selected date range contains 0 working days"})

    year = int(start_date[:4])
    now_iso = datetime.now(timezone.utc).isoformat()
    request_id = f"REQ-{year}-{uuid.uuid4().hex[:6].upper()}"

    requests_tbl = dynamodb.Table(REQUESTS_TABLE)
    balances_tbl = dynamodb.Table(BALANCES_TABLE)
    config_tbl = dynamodb.Table(CONFIG_TABLE)

    # 1. Load configurable leave type rules (no hardcoding)
    config_resp = config_tbl.get_item(Key={"leave_type": leave_type})
    config = config_resp.get("Item")
    if not config:
        return json_response(400, {"error": f"Unknown leave type: {leave_type}"})

    # 2. Check leave balance (auto-reject if insufficient)
    bal_resp = balances_tbl.get_item(
        Key={"employee_id": employee_id, "leave_type_year": f"{leave_type}#{year}"}
    )
    balance_item = bal_resp.get("Item")
    ok_quota, quota_msg = evaluate_quota(config, balance_item, duration_days)

    # 3. Check overlapping approved or pending leaves for the same employee
    existing_resp = requests_tbl.query(KeyConditionExpression=Key("employee_id").eq(employee_id))
    conflicts = find_overlapping_requests(existing_resp.get("Items", []), start_date, end_date)

    rejection_reason = None
    if not ok_quota:
        rejection_reason = quota_msg
    elif conflicts:
        conflict_ids = ", ".join(c["request_id"] for c in conflicts)
        rejection_reason = (
            f"Overlapping leave detected with existing request(s): {conflict_ids} "
            f"({conflicts[0]['start_date']} to {conflicts[0]['end_date']})."
        )

    hr_threshold = int(config.get("hr_approval_threshold_days", 5))
    record = {
        "employee_id": employee_id,
        "request_id": request_id,
        "employee_name": employee_name,
        "employee_email": employee_email,
        "manager_id": manager_id,
        "manager_email": manager_email,
        "leave_type": leave_type,
        "leave_type_name": config.get("display_name", leave_type),
        "start_date": start_date,
        "end_date": end_date,
        "year_month": start_date[:7],
        "year": year,
        "duration_days": duration_days,
        "reason": reason,
        "requires_hr_approval": duration_days > hr_threshold,
        "status": "AUTO_REJECTED" if rejection_reason else "PENDING_MANAGER",
        "rejection_reason": rejection_reason or "",
        "created_at": now_iso,
        "updated_at": now_iso,
    }

    # Write request to DynamoDB (Note: balance is NOT decremented here!)
    requests_tbl.put_item(Item=record)

    if rejection_reason:
        _send_auto_reject_email(employee_email, employee_name, request_id, rejection_reason)
        return json_response(
            200,
            {
                "request_id": request_id,
                "status": "AUTO_REJECTED",
                "reason": rejection_reason,
                "record": record,
            },
        )

    # 4. Start AWS Step Functions multi-level workflow
    execution_arn = ""
    if STATE_MACHINE_ARN:
        exec_resp = sfn.start_execution(
            stateMachineArn=STATE_MACHINE_ARN,
            name=f"{request_id}-{uuid.uuid4().hex[:4]}",
            input=json.dumps(record),
        )
        execution_arn = exec_resp["executionArn"]
        requests_tbl.update_item(
            Key={"employee_id": employee_id, "request_id": request_id},
            UpdateExpression="SET execution_arn = :arn",
            ExpressionAttributeValues={":arn": execution_arn},
        )

    return json_response(
        201,
        {
            "request_id": request_id,
            "status": "PENDING_MANAGER",
            "execution_arn": execution_arn,
            "requires_hr_approval": record["requires_hr_approval"],
            "record": record,
        },
    )
