"""Lambda: handle_approval_action - Verifies signed URL token (or Cognito dashboard POST) and resumes Step Functions."""
import json
import os
from datetime import datetime, timezone
import boto3

from shared.utils import html_response, json_response, verify_signed_token

dynamodb = boto3.resource("dynamodb")
sfn = boto3.client("stepfunctions")

REQUESTS_TABLE = os.environ.get("LEAVE_REQUESTS_TABLE", "leave_requests")
TOKEN_SIGNING_SECRET = os.environ.get("TOKEN_SIGNING_SECRET", "dev-secret")


def lambda_handler(event, context):
    http_method = event.get("requestContext", {}).get("http", {}).get("method", "GET")
    requests_tbl = dynamodb.Table(REQUESTS_TABLE)

    if http_method == "GET":
        params = event.get("queryStringParameters") or {}
        token = params.get("token", "")
        valid, payload, err = verify_signed_token(token, TOKEN_SIGNING_SECRET)
        if not valid:
            return html_response(403, "Invalid or Expired Link", err, accent="#b91c1c")

        employee_id = payload["employee_id"]
        request_id = payload["request_id"]
        decision = payload["decision"]
        role = payload["role"]
        jti = payload["jti"]
        comments = params.get("comments", "")
    else:
        body = json.loads(event.get("body") or "{}")
        employee_id = body.get("employee_id")
        request_id = body.get("request_id")
        decision = (body.get("decision") or "").upper()
        role = body.get("role", "MANAGER")
        comments = body.get("comments", "")
        jti = None

    if decision not in ("APPROVE", "REJECT"):
        return json_response(400, {"error": "Decision must be APPROVE or REJECT"})

    resp = requests_tbl.get_item(Key={"employee_id": employee_id, "request_id": request_id})
    item = resp.get("Item")
    if not item:
        return html_response(404, "Request Not Found", f"Leave request {request_id} was not found.", "#b91c1c")

    # Single-use replay protection for signed URL links
    if http_method == "GET" and item.get("active_token_jti") != jti:
        return html_response(
            409,
            "Action Already Recorded",
            f"Leave request {request_id} has already been processed or escalated.",
            accent="#b45309",
        )

    task_token = item.get("task_token")
    if not task_token:
        return html_response(
            409,
            "No Pending Approval",
            f"Leave request {request_id} is no longer awaiting approval (current status: {item.get('status')}).",
            accent="#b45309",
        )

    # Clear task_token and active_token_jti atomically before resuming Step Functions
    requests_tbl.update_item(
        Key={"employee_id": employee_id, "request_id": request_id},
        UpdateExpression="REMOVE task_token, active_token_jti SET last_approver_role = :r, last_decision = :d, approver_comments = :c, updated_at = :now",
        ExpressionAttributeValues={
            ":r": role,
            ":d": decision,
            ":c": comments,
            ":now": datetime.now(timezone.utc).isoformat(),
        },
    )

    sfn.send_task_success(
        taskToken=task_token,
        output=json.dumps({"decision": decision, "role": role, "comments": comments}),
    )

    if http_method == "GET":
        color = "#0f766e" if decision == "APPROVE" else "#b91c1c"
        verb = "Approved" if decision == "APPROVE" else "Rejected"
        return html_response(
            200,
            f"Leave Request {verb}",
            f"Thank you. Request <strong>{request_id}</strong> for <strong>{item.get('employee_name')}</strong> has been marked as <strong>{verb}</strong> by {role}.",
            accent=color,
        )

    return json_response(200, {"request_id": request_id, "decision": decision, "role": role})
