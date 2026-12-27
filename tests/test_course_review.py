import unittest

from ark.hud_review import FIELDS, VERSION, compare


class IndependentReadTest(unittest.TestCase):
    def setUp(self):
        r = {k: "5" for k in FIELDS} | {k + "_pred": "5" for k in FIELDS}
        self.records = [dict(r, sha256="abc", path="example", slots_pred=""), dict(r, sha256="def")]
        self.line = dict(id="abc", values=[5, 5, None, 15, 5])

    def test_none_is_excluded_but_ocr_rejection_is_kept(self):
        report = compare(dict(version=VERSION, rows=[self.line]), self.records)
        self.assertEqual((report["reviewed"], report["total"]), (1, 2))
        self.assertEqual(report["fields"]["life"]["readable"], 0)
        self.assertEqual(report["fields"]["slots"]["agrees_previous"], 1)
        self.assertEqual(report["fields"]["slots"]["agrees_ocr"], 0)
        self.assertEqual([m["field"] for m in report["mismatches"]], ["cost", "slots"])

    def test_invalid_or_duplicate_entries_cannot_inflate_agreement(self):
        for items in (
            [],
            [self.line] * 2,
            [dict(self.line, id="x")],
            [dict(self.line, values=[False] * 5)],
        ):
            with self.assertRaises(ValueError):
                compare(dict(version=VERSION, rows=items), self.records)
