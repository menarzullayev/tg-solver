"""tgsolver.arith and tgsolver.bio (owner decision of 2026-11-10): number equalities and Chargaff's rule.

Every "passes" case below is a real equality from a past answer that an earlier draft of the check
flagged by mistake; every "caught" case is a real equality with one digit changed."""
import unittest

from tgsolver import arith, bio


def ok(tex):
    return arith.check(tex) == []


class RightEqualitiesPass(unittest.TestCase):
    def test_plain_computations(self):
        for tex in (r"$$N=\frac{150\cdot100}{25}=600\ \text{ta}$$", r"$$n=600:3=200$$",
                    r"$$G+U=100\%-20\%-10\%=70\%$$", r"$$x=\frac{76{,}8}{2}=38{,}4\ \text{g}$$",
                    r"$$\frac{1}{\pi}\cdot\pi=1$$", r"$$\sqrt{16}=4$$", r"$$2^{10}=1024$$", r"$$m=200\cdot120=24000$$"):
            self.assertTrue(ok(tex), tex)

    def test_number_systems(self):
        self.assertTrue(ok(r"$$1011_2=11_{10}$$"))
        self.assertTrue(ok(r"$$(FF)_{16}=255$$"))

    def test_false_alarms_found_on_past_answers(self):
        for tex in (
                r"$$2^{200}=10^{60{,}206}$$",                              # a rounded exponent is an estimate
                r"$$20+2=22\%$$",                                          # % on one side only: a label
                r"$$80:160=50\%$$",                                        # % on one side only: a conversion
                r"$$0{,}8=80\text{ \%}$$",                                 # % inside \text
                r"$$6\cdot10^{-7}\ \text{m}=600\ \text{nm}$$",             # different units
                r"$$-\,14{,}6-28{,}7=589{,}5\text{ g}$$",                  # continues the previous block
                r"$$+\,6+5+5+5+2+1=50$$",
                r"$$0=2$$",                                                # a contradiction, nothing computed
                r"$$0*(0*4)=1$$",                                          # an operation the task defines
                r"$$(0,2)*(1,1)=(2,2)$$",
                r"$$-2{,}083-8{,}333+0{,}521=-9{,}896$$",                  # rounded inputs
                r"$$\frac{37{,}69^2}{2\cdot9}=78{,}91$$",
                r"$$9:3:3:1$$", r"$$x=2$$"):
            self.assertTrue(ok(tex), tex)


class WrongEqualitiesAreCaught(unittest.TestCase):
    def test_changed_results(self):
        for tex in (r"$$2\cdot3=7$$", r"$$0{,}6\cdot64=38{,}7$$", r"$$0{,}3\cdot27=8{,}4$$",
                    r"$$32400\cdot0{,}15=4863$$", r"$$19{,}5+11{,}2+5{,}4+20{,}4=56{,}8\text{ g}$$",
                    r"$$-147-20-75=-245$$", r"$$N=\frac{150\cdot100}{25}=601\ \text{ta}$$",
                    r"$$(1011)_2=12$$", r"$$n=600:3=300$$"):
            self.assertEqual(len(arith.check(tex)), 1, tex)

    def test_a_chain_is_checked_link_by_link(self):
        problems = arith.check(r"$$x=2\cdot3=6=7$$")
        self.assertEqual(len(problems), 1)
        self.assertIn("6 = 7", problems[0])


class ChargaffTest(unittest.TestCase):
    def test_equal_pairs_pass(self):
        self.assertEqual(bio.check("DNK molekulasida A = 20%, demak T = 20%, G = 30%, S = 30%."), [])

    def test_unequal_pairs_are_caught(self):
        self.assertEqual(len(bio.check("DNK molekulasida A = 20%, T = 25%, G = 30%, S = 25%.")), 2)

    def test_four_shares_must_add_up_to_100(self):
        self.assertEqual(len(bio.check("DNK da A = 20%, T = 20%, G = 20%, C = 20%.")), 1)

    def test_one_strand_and_rna_are_left_alone(self):
        self.assertEqual(bio.check("DNK ning bir zanjirida A = 20%, T = 30%."), [])
        self.assertEqual(bio.check("i-RNK da A = 20% va S = 10%."), [])


class RoundedPercentages(unittest.TestCase):
    """A percentage rounded to the written decimals holds (8761962637/1788935, 2026-11-10: a right answer
    was sent with a false calc warning)."""

    def test_rounded_percent_of_a_fraction_holds(self):
        for s in (r"$$\omega(\mathrm{BaCl_2})=\frac{1{,}969}{54{,}406}=3{,}6\%$$",
                  r"$$\omega(\mathrm{HCl})=\frac{0{,}186}{54{,}406}=0{,}34\%$$",
                  r"$$\frac{1,969}{54,406}=3,6\%$$"):
            self.assertEqual(arith.check(s), [], s)

    def test_a_wrong_percentage_is_still_caught(self):
        # NEGATIVE: the looser reading must not let a wrong digit or a missing x100 through
        self.assertNotEqual(arith.check(r"$$\frac{1{,}969}{54{,}406}=3{,}7\%$$"), [])
        self.assertNotEqual(arith.check(r"$$\frac{1{,}969}{54{,}406}=36\%$$"), [])


class DegreesAndRadians(unittest.TestCase):
    """Radians on one side, degrees on the other (Milliy_Sertifikat_BMBA 1015531, 2026-11-11: a right
    answer went out with a false calc warning for pi/9 = 20 degrees)."""

    def test_a_conversion_holds(self):
        for s in (r"$$\frac{\pi}{9} = 20°$$", r"$$\frac{2\pi}{3} = 120^\circ$$", r"$$x=\frac{\pi}{4}=45°$$",
                  r"$$0{,}35 = 20°$$"):
            self.assertEqual(arith.check(s), [], s)

    def test_a_wrong_conversion_is_still_caught(self):
        # NEGATIVE: the degree reading must not let a wrong angle through, nor a radian value with no degree sign
        self.assertNotEqual(arith.check(r"$$\frac{\pi}{9} = 30°$$"), [])
        self.assertNotEqual(arith.check(r"$$\frac{\pi}{9} = 20$$"), [])


class UnitDefinitions(unittest.TestCase):
    """"1 MeV = 1,6·10^-13" with the J outside the formula went out as a calc warning on a right answer
    (fizika_masalayechim 108057, 2026-12-08)."""

    def test_a_unit_definition_is_not_judged(self):
        for s in (r"($1\ \text{MeV}=1{,}6\cdot10^{-13}$ J)", r"$$1\ \text{eV}=1{,}6\cdot10^{-19}$$",
                  r"$$1{,}6\cdot10^{-13}=1\ \text{MeV}$$"):
            self.assertEqual(arith.check(s), [], s)

    def test_a_wrong_equality_with_a_unit_is_still_caught(self):
        # NEGATIVE: only "1 unit = ..." is skipped; a computed value with a unit is still checked
        self.assertNotEqual(arith.check(r"$$\frac{20}{10}=3\ \text{s}$$"), [])
        self.assertNotEqual(arith.check(r"$$E=2\cdot3=7\ \text{J}$$"), [])


if __name__ == "__main__":
    unittest.main()
