"""Unit tests for quota enforcement, overlap detection, signed URL tokens, and carry-forward logic."""
import sys
import time
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend" / "lambdas"))

from shared.utils import (
    calculate_leave_days,
    evaluate_quota,
    find_overlapping_requests,
    generate_signed_token,
    ranges_overlap,
    verify_signed_token,
)
from shared.utils import compute_carry_forward


class TestLeaveEngineLogic(unittest.TestCase):
    def test_working_day_calculation_excludes_weekends(self):
        # Mon 2026-12-14 to Mon 2026-12-21 = 6 working days (excludes Sat 19, Sun 20)
        self.assertEqual(calculate_leave_days("2026-12-14", "2026-12-21", exclude_weekends=True), 6)

    def test_end_date_before_start_date_raises(self):
        with self.assertRaises(ValueError):
            calculate_leave_days("2026-12-20", "2026-12-15")

    def test_quota_enforcement_insufficient_balance(self):
        cfg = {"leave_type": "SICK", "display_name": "Sick Leave", "enforce_quota": True, "active": True}
        bal = {"remaining_days": 2}
        ok, msg = evaluate_quota(cfg, bal, 4)
        self.assertFalse(ok)
        self.assertIn("Insufficient Sick Leave balance", msg)

    def test_quota_enforcement_unpaid_exempt(self):
        cfg = {"leave_type": "UNPAID", "display_name": "Unpaid Leave", "enforce_quota": False, "active": True}
        ok, _ = evaluate_quota(cfg, {"remaining_days": 0}, 10)
        self.assertTrue(ok)

    def test_overlap_detection_inclusive_boundaries(self):
        existing = [
            {"request_id": "REQ-1", "start_date": "2026-12-10", "end_date": "2026-12-14", "status": "APPROVED"},
            {"request_id": "REQ-2", "start_date": "2026-12-20", "end_date": "2026-12-22", "status": "REJECTED"},
        ]
        # Overlaps on boundary day 2026-12-14
        conflicts = find_overlapping_requests(existing, "2026-12-14", "2026-12-16")
        self.assertEqual(len(conflicts), 1)
        self.assertEqual(conflicts[0]["request_id"], "REQ-1")
        # Does NOT conflict with REJECTED request
        self.assertEqual(len(find_overlapping_requests(existing, "2026-12-20", "2026-12-21")), 0)
        # Adjacent non-overlapping dates are allowed
        self.assertFalse(ranges_overlap("2026-12-10", "2026-12-14", "2026-12-15", "2026-12-18"))

    def test_signed_token_valid_tampered_and_expired(self):
        secret = "test-signing-secret-123"
        token = generate_signed_token({"request_id": "REQ-1", "decision": "APPROVE"}, secret, ttl_seconds=60)
        ok, payload, err = verify_signed_token(token, secret)
        self.assertTrue(ok, err)
        self.assertEqual(payload["decision"], "APPROVE")

        # Tampered token rejected
        ok_bad, _, _ = verify_signed_token(token[:-3] + "xyz", secret)
        self.assertFalse(ok_bad)

        # Expired token rejected
        expired_token = generate_signed_token({"request_id": "REQ-1"}, secret, ttl_seconds=-5)
        ok_exp, _, err_exp = verify_signed_token(expired_token, secret)
        self.assertFalse(ok_exp)
        self.assertIn("expired", err_exp.lower())

    def test_carry_forward_cap(self):
        earned_cfg = {"carry_forward_enabled": True, "max_carry_forward": 10}
        sick_cfg = {"carry_forward_enabled": False, "max_carry_forward": 0}
        self.assertEqual(compute_carry_forward(14, earned_cfg), 10)
        self.assertEqual(compute_carry_forward(6, earned_cfg), 6)
        self.assertEqual(compute_carry_forward(8, sick_cfg), 0)


if __name__ == "__main__":
    unittest.main()
