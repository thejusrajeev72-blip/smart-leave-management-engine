#!/usr/bin/env python3
"""Seeds leave_types_config and sample leave_balances into DynamoDB."""
import argparse
import os
from datetime import datetime, timezone
import boto3


def seed(env: str, region: str):
    ddb = boto3.resource("dynamodb", region_name=region)
    config_tbl = ddb.Table(f"leave_types_config_{env}")
    bal_tbl = ddb.Table(f"leave_balances_{env}")

    leave_types = [
        {"leave_type": "SICK", "display_name": "Sick Leave", "annual_quota": 10, "is_paid": True, "enforce_quota": True, "carry_forward_enabled": False, "max_carry_forward": 0, "hr_approval_threshold_days": 5, "active": True},
        {"leave_type": "CASUAL", "display_name": "Casual Leave", "annual_quota": 12, "is_paid": True, "enforce_quota": True, "carry_forward_enabled": False, "max_carry_forward": 0, "hr_approval_threshold_days": 5, "active": True},
        {"leave_type": "EARNED", "display_name": "Earned Leave", "annual_quota": 15, "is_paid": True, "enforce_quota": True, "carry_forward_enabled": True, "max_carry_forward": 10, "hr_approval_threshold_days": 5, "active": True},
        {"leave_type": "UNPAID", "display_name": "Unpaid Leave (LOP)", "annual_quota": 999, "is_paid": False, "enforce_quota": False, "carry_forward_enabled": False, "max_carry_forward": 0, "hr_approval_threshold_days": 5, "active": True},
    ]

    for item in leave_types:
        config_tbl.put_item(Item=item)
        print(f"Seeded leave_types_config: {item['leave_type']}")

    now_iso = datetime.now(timezone.utc).isoformat()
    year = datetime.now(timezone.utc).year
    sample_employee = {
        "employee_id": "EMP-1001",
        "employee_name": "Demo Employee",
        "employee_email": os.environ.get("DEMO_EMPLOYEE_EMAIL", "employee@example.com"),
    }

    for lt in leave_types:
        bal_tbl.put_item(
            Item={
                **sample_employee,
                "leave_type_year": f"{lt['leave_type']}#{year}",
                "leave_type": lt["leave_type"],
                "year": year,
                "annual_quota": lt["annual_quota"],
                "carry_forward_days": 0,
                "used_days": 0,
                "remaining_days": lt["annual_quota"],
                "last_carry_forward_year": year - 1,
                "updated_at": now_iso,
            }
        )
        print(f"Seeded leave_balances: {sample_employee['employee_id']} -> {lt['leave_type']}#{year}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--env", default="dev")
    parser.add_argument("--region", default="ap-south-1")
    args = parser.parse_args()
    seed(args.env, args.region)
