"""Lambda: send_notification - Sends SES lifecycle emails on every stage change."""
import os
import boto3

ses = boto3.client("ses")
SENDER_EMAIL = os.environ.get("SENDER_EMAIL", "hr-noreply@example.com")
HR_ADMIN_EMAIL = os.environ.get("HR_ADMIN_EMAIL", "hr-admin@example.com")


def lambda_handler(event, context):
    event_type = event["event_type"]
    req = event["request"]
    to_email = req["employee_email"]
    name = req.get("employee_name", req["employee_id"])
    req_id = req["request_id"]
    dates = f"{req['start_date']} to {req['end_date']} ({req['duration_days']} working day(s))"

    templates = {
        "SUBMITTED": (
            f"[Leave Submitted] Request {req_id}",
            f"Hi {name},\n\nYour {req['leave_type']} leave request ({req_id}) for {dates} has been submitted and routed to your manager for approval.\n\nNo balance has been deducted yet; balance is updated only upon final approval.",
        ),
        "MANAGER_APPROVED_PENDING_HR": (
            f"[Manager Approved - Pending HR] Request {req_id}",
            f"Hi {name},\n\nYour manager approved leave request {req_id} ({dates}). Because this request exceeds 5 working days, it has been routed to HR Admin for final approval.",
        ),
        "MANAGER_TIMEOUT_ESCALATION": (
            f"[Escalated to HR - 48h Timeout] Request {req_id}",
            f"Hi {name},\n\nYour manager did not respond within 48 hours for leave request {req_id} ({dates}). It has been automatically escalated to HR Admin.",
        ),
        "APPROVED": (
            f"[Leave Approved] Request {req_id}",
            f"Hi {name},\n\nGreat news! Your {req['leave_type']} leave request ({req_id}) for {dates} has received final approval. Your leave balance has been updated accordingly.",
        ),
        "REJECTED": (
            f"[Leave Rejected] Request {req_id}",
            f"Hi {name},\n\nYour {req['leave_type']} leave request ({req_id}) for {dates} was not approved. Your leave balance remains unchanged.",
        ),
    }

    subject, body_text = templates.get(
        event_type,
        (f"[Leave Update] Request {req_id}", f"Status update ({event_type}) for leave request {req_id}."),
    )

    recipients = [to_email]
    if event_type == "MANAGER_TIMEOUT_ESCALATION":
        recipients.append(HR_ADMIN_EMAIL)

    try:
        ses.send_email(
            Source=SENDER_EMAIL,
            Destination={"ToAddresses": recipients},
            Message={
                "Subject": {"Data": subject},
                "Body": {"Text": {"Data": body_text}},
            },
        )
    except Exception as exc:
        return {"sent": False, "error": str(exc), "event_type": event_type}

    return {"sent": True, "event_type": event_type, "recipients": recipients}
