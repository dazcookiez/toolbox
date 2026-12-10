"""Tests du generateur de mot de passe de maintenance Vega.

Portables (aucune dependance Windows) : importent directement le module pour
eviter le __init__ du paquet vega_backend qui charge winreg.

Round-trips, convention du chiffre de controle (le mot de passe genere doit se
decoder et un chiffre de controle falsifie doit etre refuse), plage d'ID,
expiration et entrees invalides. Lance : python -m pytest tests/test_maintenance.py
ou python tests/test_maintenance.py
"""
import importlib.util
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

_SPEC = importlib.util.spec_from_file_location(
    "vega_maintenance", Path(__file__).resolve().parent.parent / "vega_backend" / "maintenance.py"
)
M = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(M)


class MaintenanceTests(unittest.TestCase):
    def test_round_trip_ids(self):
        until = datetime.now(timezone.utc) + timedelta(hours=12)
        for uid in (M.DEFAULT_USER_ID, 0, 1, M.MAX_USER_ID):
            info = M.decode(M.generate(uid, until))
            self.assertIsNotNone(info, uid)
            self.assertEqual(info.user_id, uid)
            self.assertTrue(info.valid)

    def test_expiry_round_trips(self):
        until = datetime.now(timezone.utc) + timedelta(hours=5)
        info = M.decode(M.generate(M.DEFAULT_USER_ID, until))
        self.assertLess(abs((info.expiry_utc - until).total_seconds()), 1)

    def test_expired_decodes_but_invalid(self):
        info = M.decode(M.generate(M.DEFAULT_USER_ID, datetime.now(timezone.utc) - timedelta(hours=1)))
        self.assertIsNotNone(info)
        self.assertFalse(info.valid)

    def test_garbage_and_empty_rejected(self):
        self.assertIsNone(M.decode("not a password!!"))
        self.assertIsNone(M.decode(""))
        self.assertIsNone(M.decode(None))

    def test_out_of_range(self):
        with self.assertRaises(M.MaintenanceError):
            M.generate(M.MAX_USER_ID + 1, datetime.now(timezone.utc) + timedelta(hours=1))

    def test_tampered_check_digit_rejected(self):
        # Le chiffre de controle est le premier caractere apres inversion.
        until = datetime.now(timezone.utc) + timedelta(hours=3)
        pw = M.generate(M.DEFAULT_USER_ID, until)
        rev = pw[::-1]
        dec_map = {c: d for d in range(10) for c in M._ENC[d]}
        new_digit = (dec_map[rev[0]] + 1) % 10
        tampered = (M._ENC[new_digit][0] + rev[1:])[::-1]
        self.assertIsNone(M.decode(tampered))

    def test_generate_for_hours(self):
        pw, until = M.generate_for_hours(M.DEFAULT_USER_ID, 2)
        info = M.decode(pw)
        self.assertEqual(info.user_id, M.DEFAULT_USER_ID)
        self.assertGreater(until, datetime.now(timezone.utc))
        with self.assertRaises(M.MaintenanceError):
            M.generate_for_hours(M.DEFAULT_USER_ID, 0)


if __name__ == "__main__":
    unittest.main(verbosity=2)
