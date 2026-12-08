"""Chemistry answers are checked by arithmetic (decision of 2026-11-05)."""

import unittest

from tgsolver.modules.checks.domain import chem
from tgsolver.modules.checks.domain.chem import balance_problem as bp


class BalanceTest(unittest.TestCase):
    def test_balanced_reactions_pass(self):
        for tex in (
            r"2\mathrm{H_2}+\mathrm{O_2}\rightarrow2\mathrm{H_2O}",
            r"\mathrm{CO_2}+\mathrm{H_2}\rightleftharpoons\mathrm{CO}+\mathrm{H_2O}",
            r"2\mathrm{Na_3PO_4}+3\mathrm{CaCl_2}\rightarrow\mathrm{Ca_3(PO_4)_2}\downarrow+6\mathrm{NaCl}",
            r"\mathrm{SO_4^{2-}}+\mathrm{Ba^{2+}}\rightarrow\mathrm{BaSO_4}\downarrow",
            r"\mathrm{CuSO_4\cdot5H_2O}\rightarrow\mathrm{CuSO_4}+5\mathrm{H_2O}",
            r"\mathrm{Fe^{3+}}+\mathrm{e^-}\rightarrow\mathrm{Fe^{2+}}",
            r"\dfrac{1}{2}\mathrm{N_2}+\dfrac{3}{2}\mathrm{H_2}\rightarrow\mathrm{NH_3}",
            r"\mathrm{C_2H_5OH}+3\mathrm{O_2}\rightarrow2\mathrm{CO_2}+3\mathrm{H_2O}",
            r"\mathrm{H_2SO_4(aq)}+2\mathrm{NaOH}\to\mathrm{Na_2SO_4}+2\mathrm{H_2O}",
        ):
            self.assertIsNone(bp(tex), tex)

    def test_wrong_coefficient_or_atom_is_caught(self):
        self.assertIn("atomlar", bp(r"\mathrm{H_2}+\mathrm{O_2}\rightarrow\mathrm{H_2O}"))
        self.assertIn(
            "Ca",
            bp(r"\mathrm{Na_3PO_4}+\mathrm{CaCl_2}\rightarrow\mathrm{Ca_3(PO_4)_2}+\mathrm{NaCl}"),
        )
        self.assertIn(
            "atomlar", bp(r"\mathrm{CuSO_4\cdot5H_2O}\rightarrow\mathrm{CuSO_4}+4\mathrm{H_2O}")
        )

    def test_wrong_charge_is_caught(self):
        self.assertIn("zaryad", bp(r"\mathrm{Fe^{3+}}\rightarrow\mathrm{Fe^{2+}}"))
        self.assertIn("zaryad", bp(r"\mathrm{Fe^{2+}}+\mathrm{e^-}\rightarrow\mathrm{Fe^{3+}}"))

    def test_what_cannot_be_read_is_not_a_failure(self):
        for tex in (
            r"\mathrm{R-COOH}+\mathrm{NaOH}\rightarrow\mathrm{RCOONa}+\mathrm{H_2O}",  # generic radical
            r"\mathrm{A}\rightarrow\mathrm{B}\rightarrow\mathrm{C}",  # a chain
            r"\mathrm{X}+\mathrm{O_2}\rightarrow\mathrm{CO_2}",
        ):  # an unknown
            self.assertIsNone(bp(tex), tex)


class CheckTest(unittest.TestCase):
    def test_mathematics_is_left_alone(self):
        text = (
            r"$$\lim_{x\to0}\frac{\sin x}{x}=1$$"
            "\n\n"
            r"$$A\rightarrow B$$"
            "\n\n"
            r"$$\mathrm{tg}\,x\to0$$"
            "\n\n"
            r"$$M(a,b)=5$$"
        )
        self.assertEqual(chem.check(text), [])

    def test_a_reaction_broken_over_two_blocks_is_read_whole(self):
        good = (
            r"$$2\mathrm{Na_3PO_4}+3\mathrm{CaCl_2}\rightarrow$$"
            "\n\n"
            r"$$\mathrm{Ca_3(PO_4)_2}+6\mathrm{NaCl}$$"
        )
        self.assertEqual(chem.check(good), [])
        bad = (
            r"$$2\mathrm{Na_3PO_4}+3\mathrm{CaCl_2}\rightarrow$$"
            "\n\n"
            r"$$\mathrm{Ca_3(PO_4)_2}+2\mathrm{NaCl}$$"
        )
        self.assertEqual(len(chem.check(bad)), 1)
        next_starts = r"$$2\mathrm{H_2}+\mathrm{O_2}$$" "\n\n" r"$$\rightarrow\mathrm{H_2O}$$"
        self.assertEqual(len(chem.check(next_starts)), 1)

    def test_molar_mass(self):
        self.assertEqual(chem.check(r"$$M(\mathrm{H_2SO_4})=98$$"), [])
        self.assertEqual(chem.check(r"$M(\mathrm{Ca(OH)_2})=74$ g/mol"), [])
        self.assertEqual(chem.check(r"$$M(\mathrm{CuCl_2})=135$$"), [])  # rounded book values pass
        self.assertEqual(
            chem.check(r"$$M(\mathrm{Cu_2S})=160$$"), []
        )  # 2*64+32, as school books count
        self.assertEqual(
            chem.check(r"$$M(\mathrm{Cu_2S})=159{,}2$$"), []
        )  # the exact value is right too
        self.assertEqual(len(chem.check(r"$$M(\mathrm{Cu_2S})=96$$")), 1)
        self.assertEqual(len(chem.check(r"$$M(\mathrm{H_2SO_4})=96$$")), 1)
        self.assertEqual(
            len(chem.check(r"$$M(\mathrm{Ca(OH)_2})=57$$")), 1
        )  # the bracket was forgotten


if __name__ == "__main__":
    unittest.main()


class UnknownLetterTest(unittest.TestCase):
    """Decision of 2026-11-08: "M(Y)=64" for an unknown metal Y was read as yttrium (Kimyo_Sertifikat_Chat/784573)."""

    def test_unknown_metal_letter_is_not_an_element(self):
        msg = "X va Y metallar. Y ning molyar massasi:\n\n$$M(\mathrm{Y})=\frac{12{,}864}{0{,}201}=64$$"
        self.assertEqual(chem.check(msg), [])

    def test_a_real_element_is_still_checked(self):
        self.assertEqual(chem.check("Ittriy: $M(\mathrm{Y})=64$ g/mol"), ["M(Y)=64, aslida 88.9"])

    def test_answer_options_do_not_make_unknowns(self):
        self.assertEqual(chem.unknowns("Javob: B) 5, C) 6"), set())


class FalseAlarmTest(unittest.TestCase):
    """DECISION-004: 4 of 4 chemistry stops were false alarms; these two still fired on 2026-11-09."""

    def test_a_concentration_is_not_a_molar_mass(self):
        # KIMYO_S_A 951531: "C_M(AgNO_3)=0,5 mol/l" was read as M(AgNO_3)=0.5
        self.assertEqual(chem.check(r"$C_M(\mathrm{AgNO_3})=0{,}5$ mol/l"), [])
        self.assertEqual(chem.check(r"$$C_{M}(\mathrm{AgNO_3})=0{,}5$$"), [])

    def test_a_wrong_molar_mass_is_still_caught_next_to_a_concentration(self):
        msg = r"$C_M(\mathrm{AgNO_3})=0{,}5$ mol/l, $M(\mathrm{AgNO_3})=150$ g/mol"
        self.assertEqual(chem.check(msg), ["M(AgNO_3)=150, aslida 169.9"])

    def test_the_tasks_own_scheme_is_not_checked(self):
        # Kimyo_Sertifikat_Chat 785030: the task asks to balance this scheme, so it is unbalanced on purpose
        msg = (
            "**Shart.** Tenglamani tenglashtiring:\n\n"
            r"$$\mathrm{P_2S_5+NO_3^-+H^+}\rightarrow$$"
            "\n\n"
            r"$$\mathrm{PO_4^{3-}+SO_4^{2-}+NO_2+H_2O}$$"
            "\n\n"
            "**Berilgan:** ...\n\n"
            r"$$\mathrm{P_2S_5}+40\mathrm{HNO_3}\rightarrow$$"
            "\n\n"
            r"$$2\mathrm{H_3PO_4}+5\mathrm{H_2SO_4}+40\mathrm{NO_2}+12\mathrm{H_2O}$$"
        )
        self.assertEqual(chem.check(msg), [])

    def test_an_unbalanced_reaction_after_the_statement_is_still_caught(self):
        msg = (
            "**Shart.** Tenglamani tenglashtiring.\n\n**Yechim:**\n\n"
            r"$$\mathrm{P_2S_5}+40\mathrm{HNO_3}\rightarrow$$"
            "\n\n"
            r"$$2\mathrm{H_3PO_4}+5\mathrm{H_2SO_4}+40\mathrm{NO_2}+10\mathrm{H_2O}$$"
        )
        self.assertEqual(len(chem.check(msg)), 1)
        # a statement with no heading after it ends with its paragraph, so the answer is still checked
        tail = (
            "**Shart.** Tenglashtiring.\n\n"
            r"$$\mathrm{H_2}+\mathrm{O_2}\rightarrow\mathrm{H_2O}$$"
        )
        self.assertEqual(len(chem.check(tail)), 1)

    def test_a_statement_that_asks_no_balancing_is_checked_as_before(self):
        # the reply's own reaction right under **Shart.**, with only "## Javob" after it, must be checked
        msg = (
            "**Shart.** H2 yonadi.\n\n"
            r"$$\mathrm{H_2}+\mathrm{O_2}\rightarrow\mathrm{H_2O}$$"
            "\n\n## Javob\n\n$1$"
        )
        self.assertEqual(len(chem.check(msg)), 1)

    def test_an_oxidation_state_change_is_not_a_reaction(self):
        self.assertEqual(
            chem.check(r"Oksidlanish ($\mathrm{S^{-2}}\rightarrow\mathrm{S^{+6}}$)"), []
        )
        self.assertEqual(chem.check(r"$\mathrm{N^{+5}}\rightarrow\mathrm{N^{+4}}$"), [])
        # one atom on each side but different elements, or two of them, is still checked
        self.assertEqual(len(chem.check(r"$$\mathrm{Fe}\rightarrow\mathrm{Cu}$$")), 1)
        self.assertEqual(len(chem.check(r"$$\mathrm{Cl}\rightarrow\mathrm{Cl_2}$$")), 1)
