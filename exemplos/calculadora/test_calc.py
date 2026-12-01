import unittest

from calc import divide, media, soma


class TestCalc(unittest.TestCase):
    def test_soma(self):
        self.assertEqual(soma(2, 3), 5)

    def test_divide(self):
        self.assertEqual(divide(9, 3), 3)
        with self.assertRaises(ValueError):
            divide(1, 0)

    def test_media_de_dois(self):
        self.assertEqual(media([2, 4]), 3)

    def test_media_de_varios(self):
        self.assertEqual(media([1, 2, 3, 4]), 2.5)

    def test_media_vazia(self):
        with self.assertRaises(ValueError):
            media([])


if __name__ == "__main__":
    unittest.main()
