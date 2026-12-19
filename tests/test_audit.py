import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'src'))
from ch_uid_validation_claim_audit.audit import audit, claims, evidence, prose


class AuditTests(unittest.TestCase):
    def test_claims(self):
        for subject in ('Swiss business identifier', 'Switzerland business identifier', 'Swiss UID', 'CH UID', 'Unternehmens-Identifikationsnummer', 'CHE number'):
            with self.subTest(subject=subject):
                self.assertEqual(claims('We validate ' + subject), (True, False))
                self.assertEqual(claims('We do not check ' + subject), (False, True))
        for text in ('We validate UID', 'We validate business identifier', 'We check a number'):
            self.assertEqual(claims(text), (False, False))
        self.assertEqual(claims(prose('```\nvalidate CH UID\n```\n~~~\ncheck UID\n~~~')), (False, False))

    def test_evidence(self):
        for source in ('import stdnum.ch.uid\nstdnum.ch.uid.validate(x)', 'import stdnum.ch.uid as c\nc.is_valid(x)', 'from stdnum.ch import uid as c\nc.validate(x)', 'from stdnum.ch.uid import validate as v\nv(x)', 'validate_ch_uid(x)', 'is_valid_ch_uid(x)', 'check_ch_uid(x)', 'verify_ch_uid(x)', 'validate_swiss_uid(x)', 'validate_che_number(x)'):
            self.assertTrue(evidence(source), source)
        for source in ('from stdnum.ch.uid import validate\nvalidate = other\nvalidate(x)', 'from stdnum.ch import uid as c\nc = other\nc.validate(x)', 'import stdnum.ch.vat\nstdnum.ch.vat.validate(x)', 'import stdnum.ch.ssn as c\nc.validate(x)', 'import stdnum.ch.esr as c\nc.validate(x)', 'import stdnum.be.ssn as c\nc.validate(x)', 'from stdnum.ch.vat import validate as validate_ch_uid\nvalidate_ch_uid(x)', 'broken !'):
            self.assertFalse(evidence(source), source)

    def test_findings_and_cli(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            (root / 'README.md').write_text('We validate Swiss UID.\n')
            self.assertEqual(audit(root)['findings'][0]['severity'], 'HIGH')
            (root / 'tests').mkdir()
            (root / 'tests/test_sample.py').write_text('from stdnum.ch.uid import validate\nvalidate(x)\n')
            self.assertEqual(audit(root)['findings'][0]['severity'], 'MEDIUM')
            cmd = [sys.executable, '-m', 'ch_uid_validation_claim_audit', 'audit', temp]
            env = dict(os.environ, PYTHONPATH=str(ROOT / 'src'), PYTHONDONTWRITEBYTECODE='1')
            def run(*args):
                return subprocess.run(cmd + list(args), env=env, text=True, capture_output=True)
            finding = 'documented-ch-uid-validation-claim-false'
            self.assertEqual(run().returncode, 2)
            self.assertEqual(run('--fail-on', finding).returncode, 1)
            self.assertEqual(run('--ignore', finding).returncode, 0)
            self.assertEqual(json.loads(run('--json', '--verbose').stdout)['findings'][0]['id'], finding)
            (root / 'README.md').write_text('It does not validate Swiss UID.\n')
            self.assertEqual(audit(root)['findings'][0]['severity'], 'MEDIUM')
            (root / 'app.py').write_text('from stdnum.ch.uid import is_valid\nis_valid(x)\n')
            self.assertEqual(audit(root)['findings'][0]['id'], 'documented-no-ch-uid-validation-claim-false')
            self.assertEqual(audit(root)['findings'][0]['severity'], 'HIGH')
            self.assertEqual(run('--bad').returncode, 1)
            self.assertEqual(subprocess.run(cmd[:-1] + [str(root / 'missing')], env=env, capture_output=True).returncode, 1)

    def test_self_audit_and_version(self):
        self.assertFalse(audit(ROOT)['findings'])
        self.assertEqual(claims(prose((ROOT / 'README.md').read_text())), (False, False))
        env = dict(os.environ, PYTHONPATH=str(ROOT / 'src'), PYTHONDONTWRITEBYTECODE='1')
        result = subprocess.run([sys.executable, '-m', 'ch_uid_validation_claim_audit', '--version'], env=env, text=True, capture_output=True)
        self.assertEqual((result.returncode, result.stdout.strip()), (0, '0.1.0'))


@unittest.skipUnless(importlib.util.find_spec('stdnum'), 'python-stdnum not installed')
class LiveFacts(unittest.TestCase):
    def test_interface(self):
        from stdnum.ch import uid as m
        for name in ('validate', 'is_valid', 'compact', 'format', 'calc_check_digit'):
            self.assertTrue(callable(getattr(m, name)))
        for name in ('calc_check_digits', 'checksum', 'info', 'split', 'mask'):
            self.assertFalse(hasattr(m, name))

    def test_valid_compact_and_format(self):
        from stdnum.ch import uid as m
        for value in ('CHE-100.155.212', 'CHE100155212', '100.155.212', '100155212', 'che-100.155.212', 'CHE 100 155 212'):
            self.assertEqual(m.validate(value), 'CHE100155212')
            self.assertTrue(m.is_valid(value))
        for value in ('CHE-116.281.710', 'CHE-109.322.551', 'CHE-000.000.000'):
            self.assertTrue(m.is_valid(value))
        for value, expected in (('  che-100 . 155 212 ', 'CHE100155212'), ('１００１５５２１２', 'CHE100155212'), ('abc', 'ABC'), ('', ''), ('12/3', '12/3'), ('12_3', '12_3'), ('12=3', '12=3'), ('12\\3', '12\\3')):
            self.assertEqual(m.compact(value), expected)
        for value, expected in (('CHE100155212', 'CHE-100.155.212'), ('100155212', 'CHE-100.155.212'), ('', '-'), ('abc', 'ABC-'), ('CHE100155213', 'CHE-100.155.213')):
            self.assertEqual(m.format(value), expected)

    def test_check_digit(self):
        from stdnum.ch import uid as m
        for value, expected in (('10015521', '2'), ('11628171', '0'), ('00000000', '0'), ('12345678', '8')):
            self.assertEqual(m.calc_check_digit(value), expected)
        with self.assertRaises(ValueError):
            m.calc_check_digit('CHE10015521')

    def test_errors(self):
        from stdnum.ch import uid as m
        from stdnum.exceptions import InvalidChecksum, InvalidComponent, InvalidFormat, InvalidLength
        cases = ((InvalidChecksum, ('CHE-100.155.213', '123456789')), (InvalidComponent, ('CHF100155212', 'ＣＨＥ100155212')), (InvalidFormat, ('CHE-100.155.21a',)), (InvalidLength, ('', 'abc', '10015521', '1001552120', 'CHE/100/155/212', 'CHE_100_155_212', 'CHE=100=155=212', 'CHE100155212MWST', 'DE100155212')))
        for exc, values in cases:
            for value in values:
                with self.subTest(value=value):
                    with self.assertRaises(exc):
                        m.validate(value)
                    self.assertFalse(m.is_valid(value))
