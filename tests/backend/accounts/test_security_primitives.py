import unittest

from app.services.accounts.security import (
    validate_nickname_format,
)


class NicknameFormatValidationTest(unittest.TestCase):
    def test_valid_nickname_returns_none(self):
        self.assertIsNone(validate_nickname_format("Aigerim"))

    def test_empty_rejected(self):
        self.assertIsNotNone(validate_nickname_format(""))

    def test_length_bounds(self):
        self.assertIsNotNone(validate_nickname_format("ab"))
        self.assertIsNone(validate_nickname_format("abc"))
        self.assertIsNone(validate_nickname_format("a" * 24))
        self.assertIsNotNone(validate_nickname_format("a" * 25))

    def test_html_and_script_characters_blocked(self):
        # xss / injection payloads must never survive nickname validation
        for dangerous in ("<script>", "a&b", 'quote"', "tick'", "slash/here", "back`"):
            self.assertIsNotNone(validate_nickname_format(dangerous), dangerous)


if __name__ == "__main__":
    unittest.main()
