"""Lambda: get_leaves_and_balances - Serves Employee view, Team Absence Calendar, Pending Queue, and CSV Report."""
import csv
import io
import os
import boto3
from boto3.dynamodb.conditions import Key

from shared.utils import json_response

dynamodb = boto3.resource("dynamodb")

REQUESTS_TABLE = os.environ.get("LEAVE_REQUESTS_TABLE", "leave_requests")
BALANCES_TABLE = os.environ.get("LEAVE_BALANCES_TABLE", "leave_balances")
CONFIG_TABLE = os.environ.get("LEAVE_CONFIG_TABLE", "leave_types_config")


def lambda_handler(event, context):
    route_key = event.get("routeKey", "")
    path_params = event.get("pathParameters") or {}
    query_params = event.get("queryStringParameters") or {}

    requests_tbl = dynamodb.Table(REQUESTS_TABLE)
    balances_tbl = dynamodb.Table(BALANCES_TABLE)
    config_tbl = dynamodb.Table(CONFIG_TABLE)

    if "/employees/" in route_key:
        employee_id = path_params["employee_id"]
        balances = balances_tbl.query(KeyConditionExpression=Key("employee_id").eq(employee_id)).get("Items", [])
        history = requests_tbl.query(KeyConditionExpression=Key("employee_id").eq(employee_id)).get("Items", [])
        configs = config_tbl.scan().get("Items", [])
        return json_response(200, {"balances": balances, "history": history, "leave_types": configs})

    if "/calendar" in route_key:
        year_month = query_params.get("year_month", "2026-12")
        items = requests_tbl.query(
            IndexName="CalendarMonthIndex",
            KeyConditionExpression=Key("year_month").eq(year_month),
        ).get("Items", [])
        approved = [i for i in items if i.get("status") == "APPROVED"]
        return json_response(200, {"year_month": year_month, "absences": approved})

    if "/approvals/pending" in route_key:
        pending = []
        for st in ("PENDING_MANAGER", "PENDING_HR", "ESCALATED_TO_HR"):
            resp = requests_tbl.query(
                IndexName="StatusCreatedIndex",
                KeyConditionExpression=Key("status").eq(st),
            )
            pending.extend(resp.get("Items", []))
        return json_response(200, {"pending": pending})

    if "/reports/csv" in route_key:
        all_items = requests_tbl.scan().get("Items", [])
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(["request_id", "employee_id", "employee_name", "leave_type", "start_date", "end_date", "duration_days", "status"])
        for r in all_items:
            writer.writerow([
                r.get("request_id", ""),
                r.get("employee_id", ""),
                r.get("employee_name", ""),
                r.get("leave_type", ""),
                r.get("start_date", ""),
                r.get("end_date", ""),
                r.get("duration_days", ""),
                r.get("status", ""),
            ])
        return {
            "statusCode": 200,
            "headers": {
                "Content-Type": "text/csv",
                "Content-Disposition": 'attachment; filename="leave_report.csv"',
                "Access-Control-Allow-Origin": "*",
            },
            "body": buf.getvalue(),
        }

    return json_response(404, {"error": "Unknown route"})
