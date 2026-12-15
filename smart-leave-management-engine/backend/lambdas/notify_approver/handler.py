"""Lambda: notify_approver - Invoked by Step Functions waitForTaskToken; sends SNS + signed URLs."""
import json
import os
import uuid
from datetime import datetime, timezone
from urllib.parse import urlencode
import boto3

from shared.utils import generate_signed_token

dynamodb = boto3.resource("dynamodb")
sns = boto3.client("sns")
ses = boto3.client("ses")

REQUESTS_TABLE = os.environ.get("LEAVE_REQUESTS_TABLE", "leave_requests")
MANAGER_SNS_TOPIC_ARN = os.environ.get("MANAGER_SNS_TOPIC_ARN", "")
HR_SNS_TOPIC_ARN = os.environ.get("HR_SNS_TOPIC_ARN", "")
APPROVAL_API_BASE_URL = os.environ.get("APPROVAL_API_BASE_URL", "https://api.example.com/dev")
TOKEN_SIGNING_SECRET = os.environ.get("TOKEN_SIGNING_SECRET", "dev-secret")
SENDER_EMAIL = os.environ.get("SENDER_EMAIL", "hr-noreply@example.com")
HR_ADMIN_EMAIL = os.environ.get("HR_ADMIN_EMAIL", "hr-admin@example.com")


def lambda_handler(event, context):
    approver_role = event["approver_role"]  # MANAGER or HR_ADMIN
    task_token = event["task_token"]
    req = event["request"]
    escalated = bool(event.get("escalated", False))

    employee_id = req["employee_id"]
    request_id = req["request_id"]
    jti = f"tok_{uuid.uuid4().hex[:12]}"
    new_status = "PENDING_MANAGER" if approver_role == "MANAGER" else (
        "ESCALATED_TO_HR" if escalated else "PENDING_HR"
    )

    # Persist active task token + single-use jti in DynamoDB
    requests_tbl = dynamodb.Table(REQUESTS_TABLE)
    requests_tbl.update_item(
        Key={"employee_id": employee_id, "request_id": request_id},
        UpdateExpression="SET task_token = :tt, active_token_jti = :jti, #st = :st, updated_at = :now",
        ExpressionAttributeNames={"#st": "status"},
        ExpressionAttributeValues={
            ":tt": task_token,
            ":jti": jti,
            ":st": new_status,
            ":now": datetime.now(timezone.utc).isoformat(),
        },
    )

    # Generate HMAC-SHA256 signed links valid for 48 hours (172800s)
    base_payload = {
        "employee_id": employee_id,
        "request_id": request_id,
        "role": approver_role,
        "jti": jti,
    }
    approve_token = generate_signed_token({**base_payload, "decision": "APPROVE"}, TOKEN_SIGNING_SECRET, 172800)
    reject_token = generate_signed_token({**base_payload, "decision": "REJECT"}, TOKEN_SIGNING_SECRET, 172800)

    approve_url = f"{APPROVAL_API_BASE_URL}/approvals/action?{urlencode({'token': approve_token})}"
    reject_url = f"{APPROVAL_API_BASE_URL}/approvals/action?{urlencode({'token': reject_token})}"

    prefix = "[ESCALATED - 48h Manager Timeout] " if escalated else ""
    subject = f"{prefix}Leave Approval Needed ({approver_role}): {req['employee_name']} ({req['duration_days']}d)"
    message = (
        f"Action Required ({approver_role})\n"
        f"Employee: {req['employee_name']} ({employee_id})\n"
        f"Leave Type: {req['leave_type']}\n"
        f"Dates: {req['start_date']} to {req['end_date']} ({req['duration_days']} working day(s))\n"
        f"Reason: {req.get('reason', 'N/A')}\n\n"
        f"APPROVE (signed link, valid 48h):\n{approve_url}\n\n"
        f"REJECT (signed link, valid 48h):\n{reject_url}\n"
    )

    topic_arn = MANAGER_SNS_TOPIC_ARN if approver_role == "MANAGER" else HR_SNS_TOPIC_ARN
    if topic_arn:
        sns.publish(TopicArn=topic_arn, Subject=subject[:100], Message=message)

    # Also send direct HTML email via SES to the assigned approver
    recipient = req["manager_email"] if approver_role == "MANAGER" else HR_ADMIN_EMAIL
    try:
        ses.send_email(
            Source=SENDER_EMAIL,
            Destination={"ToAddresses": [recipient]},
            Message={
                "Subject": {"Data": subject},
                "Body": {
                    "Text": {"Data": message},
                    "Html": {
                        "Data": (
                            f"<h3>{subject}</h3>"
                            f"<p><strong>Employee:</strong> {req['employee_name']} ({employee_id})<br/>"
                            f"<strong>Leave Type:</strong> {req['leave_type']}<br/>"
                            f"<strong>Dates:</strong> {req['start_date']} to {req['end_date']} ({req['duration_days']} working days)<br/>"
                            f"<strong>Reason:</strong> {req.get('reason', 'N/A')}</p>"
                            f"<p>"
                            f"<a href='{approve_url}' style='background:#0f766e;color:#fff;padding:10px 18px;text-decoration:none;border-radius:6px;margin-right:10px;'>Approve Leave</a>"
                            f"<a href='{reject_url}' style='background:#b91c1c;color:#fff;padding:10px 18px;text-decoration:none;border-radius:6px;'>Reject Leave</a>"
                            f"</p>"
                            f"<p style='font-size:12px;color:#64748b;'>Links are cryptographically signed and expire in 48 hours.</p>"
                        )
                    },
                },
            },
        )
    except Exception:
        pass

    return {"notified": True, "role": approver_role, "jti": jti}
