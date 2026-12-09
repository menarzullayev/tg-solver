"""2026-11-20: a molar mass written as a sum is judged by its value; warnings name what the gate could not confirm; the page
banner keeps the finding and drops the invitation (the footer invites)."""

import unittest

from tgsolver.modules.checks.domain import chem
from tgsolver.modules.drawing.infrastructure import handwrite
from tgsolver.modules.telegram.domain import disclosure


def check(tex):
    return chem.check("**Shart.** x\n\n" + tex)


class MolarMassChainTest(unittest.TestCase):
    def test_a_sum_ending_in_the_right_value_is_not_a_problem(self):
        # Kimyo_masala_yech1m 283652: 137 + 2*14 + 6*16 = 261 was read as M = 137
        self.assertEqual(check(r"$M(\mathrm{Ba(NO_3)_2})=137+2\cdot14+6\cdot16=261$ g/mol"), [])
        self.assertEqual(check(r"$M(\mathrm{Ca(H_2PO_4)_2})=40+4+62+128=234$ g/mol"), [])
        self.assertEqual(check(r"$M(\mathrm{Ca_3(PO_4)_2})=3\cdot40+2\cdot95=310$ g/mol"), [])

    def test_a_sum_ending_in_a_wrong_value_is_still_a_problem(self):
        out = check(r"$M(\mathrm{CuSO_4})=64+32+64=200$ g/mol")
        self.assertEqual(len(out), 1)
        self.assertIn("=200", out[0])

    def test_a_plain_wrong_value_is_still_a_problem(self):
        self.assertEqual(len(check(r"$M(\mathrm{CuSO_4})=150$ g/mol")), 1)
        self.assertEqual(check(r"$M(\mathrm{CuSO_4})=160$ g/mol"), [])

    def test_a_sum_that_never_reaches_a_value_is_not_judged(self):
        self.assertEqual(check(r"$M(\mathrm{CuSO_4})=64+32+64$ g/mol"), [])

    def test_a_product_is_not_read_as_its_first_factor(self):
        self.assertEqual(check(r"$M(\mathrm{CuSO_4})=2\times80=160$ g/mol"), [])


class WarningDetailTest(unittest.TestCase):
    def test_the_first_two_findings_are_named_in_the_first_sentence(self):
        out = disclosure.with_warnings(
            "# T\n\nDemak, 5.\n", ["chem"], {"chem": ["M(Ba(NO_3)_2)=137, aslida 261.3", "b", "c"]}
        )
        self.assertIn("tasdiqlay olmadi: M(Ba(NO3)2)=137, aslida 261.3; b. Xato topsangiz", out)
        self.assertNotIn("; c", out)

    def test_a_calc_finding_reaches_the_group_without_latex(self):
        # fizika_masalayechim 108057 (2026-12-08): "1\ \textMeV = 1,6\cdot10^-13: 1 ≠ 1.6e-13" went out raw
        out = disclosure.with_warnings(
            "# T\n",
            ["calc"],
            {
                "calc": [
                    r"\frac{20}{10} = 3\ \text{s}: 2 ≠ 3",
                    r"E = 2{,}5\cdot10^{3}: 2500 ≠ 1.6e-13",
                ]
            },
        )
        self.assertIn("(20)/(10) = 3 s: 2 ≠ 3; E = 2,5·10^3: 2500 ≠ 1.6·10^-13.", out)
        self.assertNotIn("\\", out)

    def test_without_details_the_warning_is_as_before(self):
        self.assertEqual(
            disclosure.with_warnings("# T\n", ["chem"]),
            disclosure.with_warnings("# T\n", ["chem"], {"chem": []}),
        )
        self.assertIn(
            disclosure.WARNINGS["chem"]["uz"],
            disclosure.with_warnings("# T\n", ["chem"], {"calc": ["x"]}),
        )

    def test_a_warning_that_is_already_there_is_not_added_twice(self):
        once = disclosure.with_warnings("# T\n", ["reading"])
        self.assertEqual(disclosure.with_warnings(once, ["reading"]), once)


class WarningHeadTest(unittest.TestCase):
    def test_the_invitation_is_dropped_in_every_language(self):
        for lang in ("uz", "uz_cyr", "ru"):
            for kind in ("chem", "calc", "reading"):
                head = handwrite.warning_head(disclosure.WARNINGS[kind][lang].lstrip("⚠️ "))
                self.assertTrue(head)
                for word in (
                    "Xato topsangiz",
                    "Хато топсангиз",
                    "Если найдёте",
                    "Шарт бошқача",
                    "Shart boshqacha",
                    "Если условие другое",
                ):
                    self.assertNotIn(word, head, (lang, kind))

    def test_a_reading_warning_keeps_how_the_photo_was_read(self):
        head = handwrite.warning_head(disclosure.WARNINGS["reading"]["uz"].lstrip("⚠️ "))
        self.assertIn("shartda yozilgandek o'qib bajarildi", head)

    def test_a_single_sentence_is_kept_whole(self):
        self.assertEqual(handwrite.warning_head("Bir gap: 261.3 g."), "Bir gap: 261.3 g")

    def test_a_decimal_point_does_not_split_a_sentence(self):
        self.assertEqual(
            handwrite.warning_head("aslida 261.3 mol. Xato topsangiz, yozing."), "aslida 261.3 mol"
        )

    def test_the_banner_carries_the_finding(self):
        text = disclosure.with_warnings(
            "# T\n\nDemak, 5.\n", ["chem"], {"chem": ["M(X)=1, aslida 2"]}
        )
        first = handwrite.banner_up(text).split("\n\n")[0]
        self.assertIn("M(X)=1, aslida 2", first)
        self.assertNotIn("Xato topsangiz", first)


if __name__ == "__main__":
    unittest.main()
