"""tgsolver.langcheck: script detection, expected language, directive, lint, counters. Pure, no network."""

import unittest

from tgsolver import langcheck as lc

LAT = "**Shart.** Tenglamani yechamiz, chunki diskriminant musbat. Ildizlar topiladi va javob yoziladi. $x^2-5x+6=0$\n\n## Javob\n2 va 3"
CYR = "**Шарт.** Тенгламани ечамиз, чунки дискриминант мусбат. Илдизлар топилади ва жавоб ёзилади. $x^2-5x+6=0$\n\n## Жавоб\n2 ва 3"
RU = "**Условие.** Решаем уравнение, потому что дискриминант положителен. Корни находятся и ответ записывается. $x^2-5x+6=0$\n\n## Ответ\n2 и 3"


class DetectScript(unittest.TestCase):
    def test_cases(self):  # ported from the source router tests
        cases = {
            "Tenglamani yeching, iltimos": "uz-latn",
            "Yordam bering": "uz-latn",
            "o'qituvchi g'oya": "uz-latn",
            "Решите уравнение x^2-5x+6=0, пожалуйста": "ru",
            "Тенглама ечинг ва жавобини ёзинг": "uz-cyrl",
            "ҳисобла қандай": "uz-cyrl",
            "Please solve the equation": "en",
            "x^2-5x+6=0": "unknown",
            "sin x + cos x = 1": "unknown",
            "": "unknown",
        }
        for text, want in cases.items():
            self.assertEqual(lc.detect_script(text).lang, want, text)

    def test_confidence_is_reported(self):
        g = lc.detect_script("Тенглама ечинг ва жавобини ёзинг, қандай ечилади")
        self.assertEqual(g.lang, "uz-cyrl")
        self.assertGreaterEqual(g.confidence, 0.7)
        self.assertEqual(lc.detect_script("").confidence, 0.0)

    # ---- negative cases
    def test_short_texts_are_unknown(self):
        for t in ("ок", "Salom", "Реши", "hi", "?", "а б в"):
            self.assertEqual(lc.detect_script(t).lang, "unknown", t)

    def test_numbers_and_formulas_only_are_unknown(self):
        for t in (
            "12345 67890",
            "$$\\int_0^1 x\\,dx=\\frac12$$",
            "3x+5=20",
            "2, 3, 5, 7, 11, 13",
            "```python\nprint('привет мир')\n```",
        ):
            self.assertEqual(lc.detect_script(t).lang, "unknown", t)

    def test_formula_inside_cyrillic_prose_does_not_flip_script(self):
        self.assertEqual(
            lc.detect_script("Решите уравнение $\\sin x + \\cos x = 1$ и найдите корни").lang, "ru"
        )
        self.assertEqual(lc.detect_script("sin x + cos x = 1 тенгламани ечинг").lang, "uz-cyrl")
        self.assertEqual(
            lc.detect_script("x^2 + y^2 = r^2 tenglamani yeching bering").lang, "uz-latn"
        )

    def test_single_latin_variables_are_not_evidence(self):
        g = lc.detect_script("Найдите x и y, если a + b = c")
        self.assertEqual(g.lang, "ru")

    def test_code_block_text_is_ignored(self):
        t = "Tenglamani yeching bering ```def f(x): return the answer is what```"
        self.assertEqual(lc.detect_script(t).lang, "uz-latn")

    def test_uz_cyrl_vs_ru_confusion(self):
        self.assertEqual(
            lc.detect_script("Қандай ечилади бу тенглама, ёрдам беринг").lang, "uz-cyrl"
        )
        self.assertEqual(lc.detect_script("Помогите решить это уравнение, пожалуйста").lang, "ru")
        self.assertEqual(
            lc.detect_script(
                "Мы решаем это уравнение, потому что корни выражены через дискриминант"
            ).lang,
            "ru",
        )
        # Cyrillic with no sign of either: reported as weak ru, never confident
        g = lc.detect_script("Привет ребята хороший вечер")
        self.assertLess(g.confidence, lc.MIN_CONFIDENCE)

    def test_english_vs_uzbek_latin(self):
        self.assertEqual(lc.detect_script("What is the value of this integral, please").lang, "en")
        self.assertEqual(
            lc.detect_script("Bu integralning qiymatini hisoblang, iltimos").lang, "uz-latn"
        )

    def test_random_latin_without_evidence_is_unknown(self):
        self.assertEqual(lc.detect_script("Foobar bazqux quuxed").lang, "unknown")


class Expected(unittest.TestCase):
    def test_override_wins_over_the_person(self):
        self.assertEqual(lc.expected_language("ru", ["Tenglamani yeching bering iltimos"]), "ru")
        self.assertEqual(
            lc.expected_language("uz-latn", ["Помогите решить это уравнение"]), "uz-latn"
        )
        self.assertEqual(lc.expected_language("uz-cyrl", []), "uz-cyrl")
        self.assertEqual(lc.resolve_language("ru", ["x"]).source, "override")

    def test_uz_or_missing_follows_the_person(self):
        for cfg in (None, "uz", "auto", ""):
            self.assertEqual(
                lc.expected_language(cfg, ["Помогите решить это уравнение, пожалуйста"]), "ru", cfg
            )
            self.assertEqual(
                lc.expected_language(cfg, ["Tenglamani yeching bering"]), "uz-latn", cfg
            )
            self.assertEqual(
                lc.expected_language(cfg, ["Тенглама ечинг ва жавобини ёзинг"]), "uz-cyrl", cfg
            )

    def test_newest_confident_message_wins(self):
        self.assertEqual(
            lc.expected_language(
                None, ["Tenglamani yeching bering iltimos", "Помогите решить это, пожалуйста"]
            ),
            "ru",
        )
        # newest is a bare formula: fall back to the older readable one
        self.assertEqual(
            lc.expected_language(None, ["Тенглама ечинг ва жавобини ёзинг", "x^2-5x+6=0"]),
            "uz-cyrl",
        )

    def test_nothing_readable_means_no_expectation(self):
        self.assertIsNone(lc.expected_language(None, ["ok", "3x+5=20", ""]))
        self.assertIsNone(lc.expected_language(None, []))
        self.assertEqual(lc.expected_language(None, [], default="uz-latn"), "uz-latn")
        self.assertEqual(lc.resolve_language(None, []).source, "none")

    def test_unclear_cyrillic_gives_script_only_expectation(self):
        self.assertEqual(lc.expected_language(None, ["Привет ребята хороший вечер"]), "cyrl")

    def test_garbage_override_is_ignored_and_non_str_texts_tolerated(self):
        self.assertEqual(lc.expected_language("klingon", ["Tenglamani yeching bering"]), "uz-latn")
        self.assertEqual(
            lc.expected_language(None, [None, 5, "Tenglamani yeching bering"]), "uz-latn"
        )


class Directive(unittest.TestCase):
    def test_directives(self):
        self.assertIn("LATIN", lc.language_directive("uz-latn"))
        self.assertIn("CYRILLIC", lc.language_directive("uz-cyrl"))
        self.assertIn("Условие", lc.language_directive("ru"))
        self.assertIn("English", lc.language_directive("en"))
        self.assertIn("CYRILLIC", lc.language_directive("cyrl"))

    def test_no_directive_without_language(self):
        for v in (None, "", "unknown", "klingon"):
            self.assertEqual(lc.language_directive(v), "")


class LintLanguage(unittest.TestCase):
    def test_matching_scripts_pass(self):  # ported
        self.assertEqual(lc.lint_language(LAT, "uz-latn"), [])
        self.assertEqual(lc.lint_language(CYR, "uz-cyrl"), [])
        self.assertEqual(lc.lint_language(RU, "ru"), [])
        self.assertEqual(lc.lint_language(CYR, "cyrl"), [])
        self.assertEqual(lc.lint_language(RU, "cyrl"), [])

    def test_latin_reply_for_cyrillic_asker(self):  # ported + negative
        for lang in ("uz-cyrl", "ru", "cyrl"):
            self.assertTrue(lc.lint_language(LAT, lang), lang)

    def test_cyrillic_reply_for_latin_asker(self):
        self.assertTrue(lc.lint_language(CYR, "uz-latn"))
        self.assertTrue(lc.lint_language(RU, "uz-latn"))
        self.assertTrue(lc.lint_language(RU, "en"))

    def test_uz_cyrillic_reply_to_russian_group(self):
        p = lc.lint_language(
            "Ечимни қўямиз ва ҳисоблаймиз ўнг томонни чунки ҳамма қиймат мусбат", "ru"
        )
        self.assertTrue(p)
        self.assertEqual(lc.problem_codes(p)[0], "ru_has_uz_letters")

    def test_russian_reply_to_uz_cyrillic_asker(self):
        p = lc.lint_language(
            "Мы решаем это уравнение, потому что корни выражены через дискриминант, ответ найден",
            "uz-cyrl",
        )
        self.assertEqual(lc.problem_codes(p), ["uz_cyrl_vs_ru"])

    def test_uz_cyrl_reply_without_special_letters_is_not_blamed_for_ru(self):
        # no ў қ ғ ҳ, no word evidence either way: not judged as a mismatch
        self.assertEqual(
            lc.lint_language(
                "Тенгламани ечиш учун дискриминант топилади ва илдизлар аниқланади", "uz-cyrl"
            ),
            [],
        )

    def test_wrong_header(self):
        p = lc.lint_language(LAT.replace("**Shart.**", "**Условие.**"), "uz-latn")
        self.assertIn("header", lc.problem_codes(p))
        self.assertIn(
            "header",
            lc.problem_codes(lc.lint_language(RU.replace("**Условие.**", "**Shart.**"), "ru")),
        )
        # a missing header is lint_reply's business, not ours
        self.assertEqual(
            lc.lint_language(
                "Tenglamani yechamiz va javobni yozamiz chunki hammasi tayyor $x=2$", "uz-latn"
            ),
            [],
        )

    def test_formulas_code_tags_numbers_are_ignored(self):  # ported + negative
        self.assertEqual(lc.lint_language("$$\\int_0^1 x\\,dx=\\frac12$$", "ru"), [])
        self.assertEqual(lc.lint_language("2 va 3", "uz-cyrl"), [], "too short to judge")
        self.assertEqual(
            lc.lint_language("Ответ: $\\sin x\\cdot\\cos x$ и `print(x)` <b>да</b>", "uz-latn"), []
        )

    def test_mixed_formulas_do_not_count_as_latin(self):
        r = "**Условие.** Решите $\\sin x+\\cos x=1$ и $$x^2+y^2=r^2$$ здесь, потому что корни известны.\n\n## Ответ\n$x=\\pi/2$"
        self.assertEqual(lc.lint_language(r, "ru"), [])

    def test_latin_variables_in_cyrillic_prose_are_not_a_problem(self):
        r = "Подставим x и y в формулу, затем найдём a, b и c, потому что условие задано в общем виде."
        self.assertEqual(lc.lint_language(r, "ru"), [])

    def test_code_block_with_other_script_is_ignored(self):
        r = "Решаем уравнение, потому что корни найдены.\n```python\nprint('Tenglamani yechamiz chunki shunday')\n```\nОтвет найден."
        self.assertEqual(lc.lint_language(r, "ru"), [])
        r2 = "Tenglamani yechamiz chunki shunday, javob topildi.\n```\nпривет мир, это кириллица внутри кода тут\n```"
        self.assertEqual(lc.lint_language(r2, "uz-latn"), [])

    def test_numbers_only_reply(self):
        self.assertEqual(lc.lint_language("12 345 678 910 11 12 13 14 15 16", "ru"), [])
        self.assertEqual(lc.lint_language("12 345 678 910 11 12 13 14 15 16", "uz-latn"), [])

    def test_tags_and_links_are_ignored(self):
        r = "<details><summary>Yechim</summary>Tenglamani yechamiz chunki shunday</details> https://example.com/привет tg://photo?id=p1"
        self.assertEqual(lc.lint_language(r, "uz-latn"), [])

    def test_unknown_or_missing_language_is_not_judged(self):
        self.assertEqual(lc.lint_language(CYR, None), [])
        self.assertEqual(lc.lint_language(CYR, "unknown"), [])
        self.assertEqual(lc.lint_language(CYR, "klingon"), [])
        self.assertEqual(lc.lint_language("", "ru"), [])
        self.assertEqual(lc.lint_language(None, "ru"), [])

    def test_english_reply(self):
        self.assertEqual(
            lc.lint_language(
                "We solve the equation because the discriminant is positive, so two roots exist.",
                "en",
            ),
            [],
        )
        self.assertTrue(lc.lint_language(CYR, "en"))


class LangFix(unittest.TestCase):
    def test_prompts(self):
        self.assertIn("never change any number", lc.LANG_FIX_SYSTEM)
        s = lc.lang_fix_system("uz-cyrl")
        self.assertTrue(s.startswith(lc.LANG_FIX_SYSTEM) and "CYRILLIC" in s)
        self.assertEqual(lc.lang_fix_system(None), lc.LANG_FIX_SYSTEM)
        u = lc.lang_fix_user(["script: x"], "MSG")
        self.assertIn("- script: x", u)
        self.assertIn("<message>\nMSG\n</message>", u)
        self.assertEqual(lc.LANG_FIX_SCHEMA["required"], ["message"])


class CountersTest(unittest.TestCase):
    def test_counters(self):
        c = lc.Counters()
        c.note_resolved(lc.resolve_language("ru"))
        c.note_resolved(lc.resolve_language(None, ["Tenglamani yeching bering"]))
        c.note_resolved(lc.resolve_language(None, []))
        c.note_lint([])
        c.note_lint(["script: bad"])
        c.bump("fix_called")
        s = c.snapshot()
        self.assertEqual(
            (s["expected_override"], s["expected_detected"], s["expected_none"]), (1, 1, 1)
        )
        self.assertEqual(
            (s["lint_ok"], s["lint_problem"], s["problem_script"], s["fix_called"], s["lang_ru"]),
            (1, 1, 1, 1, 1),
        )
        self.assertIn("lint_ok=1", c.line())
        s["lint_ok"] = 99
        self.assertEqual(c.snapshot()["lint_ok"], 1, "snapshot is a copy")


if __name__ == "__main__":
    unittest.main()
