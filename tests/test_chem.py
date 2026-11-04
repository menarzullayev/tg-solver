"""Chemistry answers are checked by arithmetic (decision of 2026-11-05)."""
import unittest

from tgsolver import chem
from tgsolver.chem import balance_problem as bp


class BalanceTest(unittest.TestCase):
    def test_balanced_reactions_pass(self):
        for tex in (r"2\mathrm{H_2}+\mathrm{O_2}\rightarrow2\mathrm{H_2O}",
                    r"\mathrm{CO_2}+\mathrm{H_2}\rightleftharpoons\mathrm{CO}+\mathrm{H_2O}",
                    r"2\mathrm{Na_3PO_4}+3\mathrm{CaCl_2}\rightarrow\mathrm{Ca_3(PO_4)_2}\downarrow+6\mathrm{NaCl}",
                    r"\mathrm{SO_4^{2-}}+\mathrm{Ba^{2+}}\rightarrow\mathrm{BaSO_4}\downarrow",
                    r"\mathrm{CuSO_4\cdot5H_2O}\rightarrow\mathrm{CuSO_4}+5\mathrm{H_2O}",
                    r"\mathrm{Fe^{3+}}+\mathrm{e^-}\rightarrow\mathrm{Fe^{2+}}",
                    r"\dfrac{1}{2}\mathrm{N_2}+\dfrac{3}{2}\mathrm{H_2}\rightarrow\mathrm{NH_3}",
                    r"\mathrm{C_2H_5OH}+3\mathrm{O_2}\rightarrow2\mathrm{CO_2}+3\mathrm{H_2O}",
                    r"\mathrm{H_2SO_4(aq)}+2\mathrm{NaOH}\to\mathrm{Na_2SO_4}+2\mathrm{H_2O}"):
            self.assertIsNone(bp(tex), tex)

    def test_wrong_coefficient_or_atom_is_caught(self):
        self.assertIn("atomlar", bp(r"\mathrm{H_2}+\mathrm{O_2}\rightarrow\mathrm{H_2O}"))
        self.assertIn("Ca", bp(r"\mathrm{Na_3PO_4}+\mathrm{CaCl_2}\rightarrow\mathrm{Ca_3(PO_4)_2}+\mathrm{NaCl}"))
        self.assertIn("atomlar", bp(r"\mathrm{CuSO_4\cdot5H_2O}\rightarrow\mathrm{CuSO_4}+4\mathrm{H_2O}"))

    def test_wrong_charge_is_caught(self):
        self.assertIn("zaryad", bp(r"\mathrm{Fe^{3+}}\rightarrow\mathrm{Fe^{2+}}"))
        self.assertIn("zaryad", bp(r"\mathrm{Fe^{2+}}+\mathrm{e^-}\rightarrow\mathrm{Fe^{3+}}"))

    def test_what_cannot_be_read_is_not_a_failure(self):
        for tex in (r"\mathrm{R-COOH}+\mathrm{NaOH}\rightarrow\mathrm{RCOONa}+\mathrm{H_2O}",   # generic radical
                    r"\mathrm{A}\rightarrow\mathrm{B}\rightarrow\mathrm{C}",                     # a chain
                    r"\mathrm{X}+\mathrm{O_2}\rightarrow\mathrm{CO_2}"):                          # an unknown
            self.assertIsNone(bp(tex), tex)


class CheckTest(unittest.TestCase):
    def test_mathematics_is_left_alone(self):
        text = (r"$$\lim_{x\to0}\frac{\sin x}{x}=1$$" "\n\n" r"$$A\rightarrow B$$" "\n\n"
                r"$$\mathrm{tg}\,x\to0$$" "\n\n" r"$$M(a,b)=5$$")
        self.assertEqual(chem.check(text), [])

    def test_a_reaction_broken_over_two_blocks_is_read_whole(self):
        good = r"$$2\mathrm{Na_3PO_4}+3\mathrm{CaCl_2}\rightarrow$$" "\n\n" r"$$\mathrm{Ca_3(PO_4)_2}+6\mathrm{NaCl}$$"
        self.assertEqual(chem.check(good), [])
        bad = r"$$2\mathrm{Na_3PO_4}+3\mathrm{CaCl_2}\rightarrow$$" "\n\n" r"$$\mathrm{Ca_3(PO_4)_2}+2\mathrm{NaCl}$$"
        self.assertEqual(len(chem.check(bad)), 1)
        next_starts = r"$$2\mathrm{H_2}+\mathrm{O_2}$$" "\n\n" r"$$\rightarrow\mathrm{H_2O}$$"
        self.assertEqual(len(chem.check(next_starts)), 1)

    def test_molar_mass(self):
        self.assertEqual(chem.check(r"$$M(\mathrm{H_2SO_4})=98$$"), [])
        self.assertEqual(chem.check(r"$M(\mathrm{Ca(OH)_2})=74$ g/mol"), [])
        self.assertEqual(chem.check(r"$$M(\mathrm{CuCl_2})=135$$"), [])        # rounded book values pass
        self.assertEqual(chem.check(r"$$M(\mathrm{Cu_2S})=160$$"), [])         # 2*64+32, as school books count
        self.assertEqual(chem.check(r"$$M(\mathrm{Cu_2S})=159{,}2$$"), [])     # the exact value is right too
        self.assertEqual(len(chem.check(r"$$M(\mathrm{Cu_2S})=96$$")), 1)
        self.assertEqual(len(chem.check(r"$$M(\mathrm{H_2SO_4})=96$$")), 1)
        self.assertEqual(len(chem.check(r"$$M(\mathrm{Ca(OH)_2})=57$$")), 1)   # the bracket was forgotten


if __name__ == "__main__":
    unittest.main()
