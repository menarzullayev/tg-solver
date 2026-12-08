"""A mole ratio written with an arrow is not a reaction equation (kimyodan_masalalar_guruh 2643749, 2026-11-20)."""

import unittest

from tgsolver.modules.checks.domain import chem


def check(text):
    return chem.check("**Shart.** x\n\n" + text)


class MoleRatioTest(unittest.TestCase):
    def test_a_ratio_with_escaped_spaces_is_not_balanced_as_an_equation(self):
        self.assertEqual(
            check(
                r"7. Reaksiya bo'yicha $1\ \mathrm{CO_2}\rightarrow1\ \mathrm{Ca(HCO_3)_2}$, ya'ni 0,5 mol."
            ),
            [],
        )

    def test_a_real_unbalanced_inline_equation_is_still_caught(self):
        self.assertEqual(
            len(check(r"Reaksiya: $\mathrm{H_2}+\mathrm{O_2}\rightarrow\mathrm{H_2O}$")), 1
        )
        self.assertEqual(
            len(check(r"Reaksiya: $2\mathrm{H_2}+\mathrm{O_2}\rightarrow3\mathrm{H_2O}$")), 1
        )

    def test_a_balanced_equation_with_coefficients_passes(self):
        self.assertEqual(
            check(r"Reaksiya: $2\mathrm{H_2}+\mathrm{O_2}\rightarrow2\mathrm{H_2O}$"), []
        )

    def test_a_coefficient_with_a_space_on_one_side_only_is_still_judged(self):
        self.assertEqual(
            len(check(r"Reaksiya: $\mathrm{H_2}+\mathrm{O_2}\rightarrow2\ \mathrm{H_2O}$")), 1
        )


if __name__ == "__main__":
    unittest.main()
