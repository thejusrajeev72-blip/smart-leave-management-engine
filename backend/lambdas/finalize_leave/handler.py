"""Lambda: finalize_leave - Atomically decrements leave_balances ONLY upon final approval."""
import os
from datetime import datetime, timezone
import boto3
from botocore.exceptions import ClientError

dynamodb = boto3.resource("dynamodb")
dynamodb_client = boto3.client("dynamodb")

REQUESTS_TABLE = os.environ.get("LEAVE_REQUESTS_TABLE", "leave_requests")
BALANCES_TABLE = os.environ.get("LEAVE_BALANCES_TABLE", "leave_balances")
CONFIG_TABLE = os.environ.get("LEAVE_CONFIG_TABLE", "leave_types_config")


def lambda_handler(event, context):
    action = event["action"]  # APPROVE | REJECT | EXPIRE
    req = event["request"]
    employee_id = req["employee_id"]
    request_id = req["request_id"]
    leave_type = req["leave_type"]
    year = int(req["year"])
    duration_days = int(req["duration_days"])
    now_iso = datetime.now(timezone.utc).isoformat()

    requests_tbl = dynamodb.Table(REQUESTS_TABLE)
    config_tbl = dynamodb.Table(CONFIG_TABLE)

    if action == "REJECT":
        requests_tbl.update_item(
            Key={"employee_id": employee_id, "request_id": request_id},
            UpdateExpression="SET #st = :st, updated_at = :now",
            ExpressionAttributeNames={"#st": "status"},
            ExpressionAttributeValues={":st": "REJECTED", ":now": now_iso},
        )
        return {"status": "REJECTED", "outcome_event": "REJECTED", "balance_deducted": False}

    if action == "EXPIRE":
        requests_tbl.update_item(
            Key={"employee_id": employee_id, "request_id": request_id},
            UpdateExpression="SET #st = :st, rejection_reason = :r, updated_at = :now",
            ExpressionAttributeNames={"#st": "status"},
            ExpressionAttributeValues={
                ":st": "EXPIRED",
                ":r": "Escalated HR approval window also elapsed after 48 hours.",
                ":now": now_iso,
            },
        )
        return {"status": "EXPIRED", "outcome_event": "REJECTED", "balance_deducted": False}

    # Final Approval: check whether this leave type enforces quota deduction
    cfg = config_tbl.get_item(Key={"leave_type": leave_type}).get("Item", {})
    enforce_quota = bool(cfg.get("enforce_quota", True))

    if not enforce_quota:
        # Unpaid leave: approve without decrementing paid balance
        requests_tbl.update_item(
            Key={"employee_id": employee_id, "request_id": request_id},
            UpdateExpression="SET #st = :st, approved_at = :now, updated_at = :now",
            ExpressionAttributeNames={"#st": "status"},
            ExpressionAttributeValues={":st": "APPROVED", ":now": now_iso},
        )
        return {"status": "APPROVED", "outcome_event": "APPROVED", "balance_deducted": False}

    # Atomic TransactWriteItems: prevents double-counting and concurrent over-deduction
    try:
        dynamodb_client.transact_write_items(
            TransactItems=[
                {
                    "Update": {
                        "TableName": BALANCES_TABLE,
                        "Key": {
                            "employee_id": {"S": employee_id},
                            "leave_type_year": {"S": f"{leave_type}#{year}"},
                        },
                        "UpdateExpression": "SET remaining_days = remaining_days - :d, used_days = used_days + :d, updated_at = :now",
                        "ConditionExpression": "remaining_days >= :d",
                        "ExpressionAttributeValues": {
                            ":d": {"N": str(duration_days)},
                            ":now": {"S": now_iso},
                        },
                    }
                },
                {
                    "Update": {
                        "TableName": REQUESTS_TABLE,
                        "Key": {
                            "employee_id": {"S": employee_id},
                            "request_id": {"S": request_id},
                        },
                        "UpdateExpression": "SET #st = :approved, approved_at = :now, updated_at = :now",
                        "ConditionExpression": "#st <> :approved",
                        "ExpressionAttributeNames": {"#st": "status"},
                        "ExpressionAttributeValues": {
                            ":approved": {"S": "APPROVED"},
                            ":now": {"S": now_iso},
                        },
                    }
                },
            ]
        )
        return {"status": "APPROVED", "outcome_event": "APPROVED", "balance_deducted": True}
    except ClientError as exc:
        if exc.response["Error"]["Code"] == "TransactionCanceledException":
            # Concurrent approval exhausted balance between submission and final approval
            requests_tbl.update_item(
                Key={"employee_id": employee_id, "request_id": request_id},
                UpdateExpression="SET #st = :st, rejection_reason = :r, updated_at = :now",
                ExpressionAttributeNames={"#st": "status"},
                ExpressionAttributeValues={
                    ":st": "AUTO_REJECTED",
                    ":r": "Insufficient remaining balance at final approval due to another concurrent approved leave.",
                    ":now": now_iso,
                },
            )
            return {
                "status": "AUTO_REJECTED",
                "outcome_event": "REJECTED",
                "balance_deducted": False,
                "reason": "Insufficient balance at final transaction",
            }
        raise
