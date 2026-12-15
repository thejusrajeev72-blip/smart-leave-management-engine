"""Shared utilities for Smart Leave and Absence Management Engine."""
import base64
import hashlib
import hmac
import json
import os
import time
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any, Dict, List, Tuple


class DecimalEncoder(json.JSONEncoder):
    def default(self, obj: Any) -> Any:
        if isinstance(obj, Decimal):
            return int(obj) if obj % 1 == 0 else float(obj)
        return super().default(obj)


def json_response(status_code: int, body: Dict[str, Any]) -> Dict[str, Any]:
    return {
        "statusCode": status_code,
        "headers": {
            "Content-Type": "application/json",
            "Access-Control-Allow-Origin": "*",
            "Access-Control-Allow-Headers": "Authorization,Content-Type",
            "Access-Control-Allow-Methods": "GET,POST,PUT,OPTIONS",
        },
        "body": json.dumps(body, cls=DecimalEncoder),
    }


def html_response(status_code: int, title: str, message: str, accent: str = "#0f766e") -> Dict[str, Any]:
    html = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>{title}</title>
  <style>
    body {{ font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', sans-serif; background: #f8fafc; color: #0f172a; display: flex; align-items: center; justify-content: center; min-height: 100vh; margin: 0; }}
    .card {{ background: #fff; border: 1px solid #e2e8f0; border-top: 5px solid {accent}; border-radius: 10px; max-width: 520px; padding: 32px; box-shadow: 0 8px 24px rgba(15,23,42,0.08); }}
    h1 {{ margin: 0 0 12px; font-size: 22px; color: {accent}; }}
    p {{ margin: 0; line-height: 1.6; color: #334155; }}
  </style>
</head>
<body>
  <div class="card">
    <h1>{title}</h1>
    <p>{message}</p>
  </div>
</body>
</html>"""
    return {
        "statusCode": status_code,
        "headers": {"Content-Type": "text/html; charset=utf-8"},
        "body": html,
    }


def parse_iso_date(date_str: str) -> date:
    return datetime.strptime(date_str, "%Y-%m-%d").date()


def calculate_leave_days(start_str: str, end_str: str, exclude_weekends: bool = True) -> int:
    """Calculates inclusive leave duration. Optionally excludes Saturday/Sunday."""
    start = parse_iso_date(start_str)
    end = parse_iso_date(end_str)
    if end < start:
        raise ValueError("end_date cannot be earlier than start_date")
    days = 0
    current = start
    while current <= end:
        if not exclude_weekends or current.weekday() < 5:
            days += 1
        current += timedelta(days=1)
    return days


def ranges_overlap(start_a: str, end_a: str, start_b: str, end_b: str) -> bool:
    """Returns True if two inclusive ISO date ranges [start_a, end_a] and [start_b, end_b] overlap."""
    sa, ea = parse_iso_date(start_a), parse_iso_date(end_a)
    sb, eb = parse_iso_date(start_b), parse_iso_date(end_b)
    return sa <= eb and sb <= ea


def find_overlapping_requests(
    existing_requests: List[Dict[str, Any]],
    start_date: str,
    end_date: str,
    blocking_statuses: Tuple[str, ...] = ("APPROVED", "PENDING_MANAGER", "PENDING_HR", "ESCALATED_TO_HR"),
) -> List[Dict[str, Any]]:
    """Checks for overlapping approved or in-flight leaves for the same employee."""
    conflicts = []
    for req in existing_requests:
        if req.get("status") in blocking_statuses:
            if ranges_overlap(start_date, end_date, req["start_date"], req["end_date"]):
                conflicts.append(req)
    return conflicts


def generate_signed_token(payload: Dict[str, Any], secret: str, ttl_seconds: int = 172800) -> str:
    """Generates a URL-safe HMAC-SHA256 signed token with an expiration timestamp."""
    data = dict(payload)
    data["exp"] = int(time.time()) + ttl_seconds
    raw_bytes = json.dumps(data, separators=(",", ":"), sort_keys=True).encode("utf-8")
    encoded_payload = base64.urlsafe_b64encode(raw_bytes).decode("ascii").rstrip("=")
    sig = hmac.new(secret.encode("utf-8"), encoded_payload.encode("ascii"), hashlib.sha256).digest()
    encoded_sig = base64.urlsafe_b64encode(sig).decode("ascii").rstrip("=")
    return f"{encoded_payload}.{encoded_sig}"


def verify_signed_token(token: str, secret: str) -> Tuple[bool, Dict[str, Any], str]:
    """Verifies signature and expiration of an HMAC-SHA256 signed approval token."""
    try:
        parts = token.split(".")
        if len(parts) != 2:
            return False, {}, "Malformed token format"
        encoded_payload, encoded_sig = parts
        expected_sig = hmac.new(
            secret.encode("utf-8"), encoded_payload.encode("ascii"), hashlib.sha256
        ).digest()
        expected_encoded = base64.urlsafe_b64encode(expected_sig).decode("ascii").rstrip("=")
        if not hmac.compare_digest(encoded_sig, expected_encoded):
            return False, {}, "Invalid token signature"

        padding = "=" * (-len(encoded_payload) % 4)
        payload = json.loads(base64.urlsafe_b64decode(encoded_payload + padding).decode("utf-8"))
        if int(time.time()) > int(payload.get("exp", 0)):
            return False, payload, "Approval link has expired (48-hour window elapsed)"
        return True, payload, ""
    except Exception as exc:
        return False, {}, f"Token verification failed: {exc}"


def evaluate_quota(config: Dict[str, Any], balance_record: Dict[str, Any], duration_days: int) -> Tuple[bool, str]:
    """Pure-function quota check against configurable leave_types_config and leave_balances."""
    if not config or not config.get("active", True):
        return False, "Leave type is inactive or not configured"
    if not config.get("enforce_quota", True):
        return True, "Unpaid or quota-exempt leave type"
    remaining = int(balance_record.get("remaining_days", 0)) if balance_record else 0
    if duration_days > remaining:
        return (
            False,
            f"Insufficient {config.get('display_name', config.get('leave_type'))} balance: "
            f"requested {duration_days} day(s), available {remaining} day(s).",
        )
    return True, "Sufficient balance"

def compute_carry_forward(previous_remaining: int, config: Dict[str, Any]) -> int:
    """Computes eligible carry-forward days based on leave_types_config rules."""
    if not config.get("carry_forward_enabled", False):
        return 0
    max_cf = int(config.get("max_carry_forward", 0))
    return max(0, min(int(previous_remaining), max_cf))
