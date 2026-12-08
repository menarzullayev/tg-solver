"""A reply never talks about the model or its input (2026-12-08 review: "variantlar matni menga berilmagan"
went out in fizika_masalayechim 108057 while the options were in the photo)."""

import unittest

from tgsolver.modules.checks.domain.lint import lint_reply

HEAD = "# 52-masala\n\n**Shart.** 33 g modda va 33 g antimodda.\n\n"


def talk(problems):
    return [p for p in problems if "talks about you" in p]


class SelfTalkTest(unittest.TestCase):
    def test_talk_about_the_input_is_a_problem(self):
        for s in (
            "Eslatma: rasmdagi A)-E) javob variantlarining matni menga berilmagan, shuning uchun kiritilmadi.",
            "Men rasmni to'liq ko'ra olmadim.",
            "Варианты ответов мне не даны.",
            "Я не вижу условие полностью.",
        ):
            self.assertTrue(talk(lint_reply(HEAD + s + "\n")), s)

    def test_an_ordinary_solution_is_not_flagged(self):
        # NEGATIVE: words of a solution must not trigger it
        for s in (
            "Demak, B bu CH3COOH, A bu C5H10O2.",
            "Shartda Z berilmagan, element massa soniga qarab tanlandi.",
            "Har bir menzurkaga 2 ml quyildi.",
            "> AI (Claude) yordamida tayyorlandi · xato topsangiz, javob ostida yozing",
        ):
            self.assertEqual(talk(lint_reply(HEAD + s + "\n")), [], s)


if __name__ == "__main__":
    unittest.main()
