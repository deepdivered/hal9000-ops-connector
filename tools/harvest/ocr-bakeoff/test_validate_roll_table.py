import unittest
from validate_roll_table import validate


def rows(labels, cols=2):
    return [[str(l)] + ["x"] * (cols - 1) for l in labels]


class T(unittest.TestCase):
    def test_d6_ok(self):
        self.assertTrue(validate(rows(range(1, 7)), "d6")["ok"])

    def test_d6_missing_row(self):
        r = validate(rows([1, 2, 3, 5, 6]), "d6")
        self.assertFalse(r["ok"])
        self.assertTrue(any("missing results: [4]" in p for p in r["problems"]))

    def test_d20_ranges_ok(self):
        self.assertTrue(validate(rows(["1-5", "6-10", "11-15", "16-20"]), "d20")["ok"])

    def test_d20_overlap_and_gap(self):
        r = validate(rows(["1-5", "5-10", "12-20"]), "d20")
        self.assertFalse(r["ok"])
        txt = " ".join(r["problems"])
        self.assertIn("roll 5", txt)
        self.assertIn("missing results: [11]", txt)

    def test_d66_full_ok(self):
        labels = [t * 10 + u for t in range(1, 7) for u in range(1, 7)]
        self.assertTrue(validate(rows(labels), "d66")["ok"])

    def test_d66_impossible_label(self):
        labels = [t * 10 + u for t in range(1, 7) for u in range(1, 7)]
        labels[6] = 17
        r = validate(rows(labels), "d66")
        self.assertFalse(r["ok"])
        self.assertTrue(any("not a possible d66" in p for p in r["problems"]))

    def test_d66_ranges_ok(self):
        self.assertTrue(validate(rows(["11-16", "21-26", "31-36", "41-46", "51-56", "61-66"]), "d66")["ok"])

    def test_d100_with_00_and_en_dash(self):
        labels = [f"{i:02d}\u2013{i+9:02d}" for i in range(1, 91, 10)] + ["91-99", "00"]
        self.assertTrue(validate(rows(labels), "d100")["ok"])

    def test_d100_single_rows_short(self):
        r = validate(rows(range(1, 100)), "d100")
        self.assertFalse(r["ok"])
        self.assertTrue(any("needs 100 rows" in p for p in r["problems"]))

    def test_2d6_weighted_ok(self):
        self.assertTrue(validate(rows(["2-3", "4-5", "6-8", "9-10", "11", "12"]), "2d6")["ok"])

    def test_2d6_single_needs_11(self):
        r = validate(rows(range(2, 12)), "2d6")
        self.assertFalse(r["ok"])

    def test_misread_digit(self):
        r = validate(rows(["1", "2", "3", "4", "S", "6"]), "d6")
        self.assertFalse(r["ok"])
        self.assertTrue(any("misread" in p for p in r["problems"]))

    def test_column_mismatch(self):
        t = rows(range(1, 7))
        t[2] = ["3"]
        r = validate(t, "d6")
        self.assertFalse(r["ok"])
        self.assertTrue(any("row 3 has 1 columns" in p for p in r["problems"]))

    def test_not_rising(self):
        r = validate(rows([1, 3, 2, 4, 5, 6]), "d6")
        self.assertFalse(r["ok"])
        self.assertTrue(any("not rising" in p for p in r["problems"]))

    def test_header_column_count(self):
        t = {"header": ["d6", "Encounter", "Notes"], "rows": rows(range(1, 7))}
        self.assertFalse(validate(t, "d6")["ok"])


    def test_d4_d8_d10_d12_ok(self):
        self.assertTrue(validate(rows(range(1, 5)), "d4")["ok"])
        self.assertTrue(validate(rows(range(1, 9)), "d8")["ok"])
        self.assertTrue(validate(rows(range(1, 13)), "d12")["ok"])
        self.assertTrue(validate(rows([str(i) for i in range(1, 10)] + ["0"]), "d10")["ok"])

    def test_d8_missing(self):
        self.assertFalse(validate(rows([1, 2, 3, 4, 5, 6, 8]), "d8")["ok"])

    def test_empty_first_cell_merged(self):
        t = rows(range(1, 7))
        t.insert(3, ["", "wraps onto the next line"])
        r = validate(t, "d6")
        self.assertTrue(r["ok"])
        self.assertEqual(r["merged"], 1)

    def test_text_first_cell_merged(self):
        t = rows(range(1, 7))
        t.insert(2, ["goblin chief with spear", "x"])
        r = validate(t, "d6")
        self.assertTrue(r["ok"])
        self.assertEqual(r["merged"], 1)


if __name__ == "__main__":
    unittest.main()
