"""Personal codes are found by their date and check digit and masked wherever
they stand (issue #251). Every code here is made up: serial 000 is never issued."""

from __future__ import annotations

import unittest

from scraper.shared.personal_codes import MASK, is_personal_code, mask_text, mask_value


def made_up(first_ten: str) -> str:
    """`first_ten` with its check digit."""
    return next(first_ten + str(d) for d in range(10) if is_personal_code(first_ten + str(d)))


CODE = made_up("3900101000")
OTHER = made_up("4851231000")


class PersonalCodes(unittest.TestCase):
    def test_a_code_needs_a_real_date_and_the_right_check_digit(self):
        # Worked by hand: 3+18+0+0+5+0+7+0+0+0 = 33, 33 mod 11 = 0.
        self.assertEqual(CODE, "39001010000")
        self.assertEqual(sum(is_personal_code(CODE[:10] + str(d)) for d in range(10)), 1)
        # 29 February only in a leap year.
        self.assertTrue(any(is_personal_code("3880229000" + str(d)) for d in range(10)))
        for first_ten in ("3890229000", "3901301000", "3900132000", "0900101000", "7900101000"):
            with self.subTest(first_ten):
                self.assertFalse(any(is_personal_code(first_ten + str(d)) for d in range(10)))
        for text in ("", "3900101", CODE + "0", "３９００１０１００００"):
            with self.subTest(text):
                self.assertFalse(is_personal_code(text))

    def test_the_second_check_when_the_first_gives_ten(self):
        weights = (1, 2, 3, 4, 5, 6, 7, 8, 9, 1)
        tens = [
            f"3900101{serial:03d}" for serial in range(100)
            if sum(int(d) * w for d, w in zip(f"3900101{serial:03d}", weights)) % 11 == 10
        ]
        self.assertTrue(tens)
        for first_ten in tens:
            self.assertEqual(sum(is_personal_code(first_ten + str(d)) for d in range(10)), 1)

    def test_it_is_masked_in_prose_and_in_an_address(self):
        self.assertEqual(mask_text(f"A. k. {CODE}, gyvena Vilniuje"), (f"A. k. {MASK}, gyvena Vilniuje", 1))
        self.assertEqual(mask_text(f"https://example.lt/foto/{CODE}.jpg"), (f"https://example.lt/foto/{MASK}.jpg", 1))
        self.assertEqual(mask_text(f"{CODE};{OTHER}"), (f"{MASK};{MASK}", 2))

    def test_what_is_not_a_code_stays(self):
        for text in (
            "+37060000000", "37060000000", "LT12" + CODE + "00000", CODE + "1", "1" + CODE,
            "123456789", "2024-10-13", "",
            "a" * 20 + CODE + "b" * 33,  # a file hash
        ):
            with self.subTest(text):
                self.assertEqual(mask_text(text), (text, 0))

    def test_a_latvian_company_number_is_not_a_code(self):
        # It reads as a woman born in March 1900, and one in ten passes the check.
        for prefix in ("40003", "40103", "40203"):
            for serial in range(300):
                text = f"SIA PAVYZDYS, reg. Nr. {prefix}{serial:06d}"
                self.assertEqual(mask_text(text), (text, 0))
        # A man born in March 2000 is a person.
        self.assertTrue(any(is_personal_code("5000301000" + str(d)) for d in range(10)))

    def test_a_mistyped_code_is_masked_after_its_label(self):
        for typed in ("3900101000", "39013990001", CODE):
            for label in ("a.k. ", "A. k. ", "a.k.", "a. k.: "):
                with self.subTest(label + typed):
                    self.assertEqual(mask_text(f"Jonas, {label}{typed}, paskola"), (f"Jonas, {label}{MASK}, paskola", 1))
        # A nine-digit company code is not one, whatever its label.
        self.assertEqual(mask_text("UAB, a. k. 123456789"), ("UAB, a. k. 123456789", 0))

    def test_a_value_is_masked_at_every_depth(self):
        value = {
            "rows": [["Sandoris", f"Jonas ({CODE})"], [int(OTHER), 5, None, True, 1.5]],
            CODE: {"text": "nieko"},
            "after": "x",
        }
        masked, count = mask_value(value)
        self.assertEqual(count, 3)
        self.assertEqual(
            masked,
            {"rows": [["Sandoris", f"Jonas ({MASK})"], [MASK, 5, None, True, 1.5]], MASK: {"text": "nieko"}, "after": "x"},
        )
        self.assertEqual(list(masked), ["rows", MASK, "after"])
        self.assertEqual(mask_value(masked)[1], 0)


if __name__ == "__main__":
    unittest.main()
