import unittest

from bs4 import BeautifulSoup

from scraper_extractors import extract_age, photo_urls


class ProfileExtractionTests(unittest.TestCase):
    def test_extracts_age_from_age_label(self):
        soup = BeautifulSoup("<div class='profile-age'>Age: 26 years</div>", "html.parser")
        self.assertEqual(extract_age(soup), "26")

    def test_extracts_age_from_data_attribute(self):
        soup = BeautifulSoup("<span data-age='24'>24</span>", "html.parser")
        self.assertEqual(extract_age(soup), "24")

    def test_extracts_age_from_directory_card_text(self):
        soup = BeautifulSoup("<article><a>Lyssa</a><p>23 Years</p></article>", "html.parser")
        self.assertEqual(extract_age(soup), "23")

    def test_does_not_infer_age_from_birth_date_or_accept_underage(self):
        soup = BeautifulSoup("<p>Date of birth: 2001-04-02</p><span class='age'>17</span>", "html.parser")
        self.assertEqual(extract_age(soup), "")

    def test_uses_gallery_photos_and_skips_love_icons_and_open_graph(self):
        html = """
        <html><head><meta property='og:image' content='/generic.jpg'></head>
        <body><div class='profile-gallery'>
          <img src='/love-icon.png' alt='love icon' width='400' height='400'>
          <img src='/profile.jpg' alt='Lyssa profile photo' width='600' height='800'>
        </div></body></html>
        """
        soup = BeautifulSoup(html, "html.parser")
        self.assertEqual(
            photo_urls(soup, "https://nai-raha.com/profile/lyssa", fallback_selectors=[
                ".profile-gallery img", "meta[property='og:image']"
            ]),
            ["https://nai-raha.com/profile.jpg"],
        )

    def test_uses_fallback_gallery_selectors_with_legacy_config(self):
        soup = BeautifulSoup(
            "<div class='profile-gallery'><img src='/profile.jpg' width='600' height='800'></div>",
            "html.parser",
        )
        self.assertEqual(
            photo_urls(
                soup,
                "https://example.com/p/1",
                configured_selectors=[".profile-photo", "meta[property='og:image']"],
                fallback_selectors=[".profile-gallery img"],
            ),
            ["https://example.com/profile.jpg"],
        )

    def test_skips_small_decorative_images(self):
        soup = BeautifulSoup(
            "<div class='gallery'><img src='/tiny.png' width='32' height='32'></div>",
            "html.parser",
        )
        self.assertEqual(
            photo_urls(soup, "https://example.com/p/1", fallback_selectors=[".gallery img"]),
            [],
        )

    def test_uses_largest_srcset_variant(self):
        soup = BeautifulSoup(
            "<div class='gallery'><img srcset='/small.jpg 320w, /large.jpg 1200w' width='600' height='800'></div>",
            "html.parser",
        )
        self.assertEqual(
            photo_urls(soup, "https://example.com/p/1", fallback_selectors=[".gallery img"]),
            ["https://example.com/large.jpg"],
        )


if __name__ == "__main__":
    unittest.main()

        soup = BeautifulSoup(
            "<div class='gallery'><img src='/tiny.png' width='32' height='32'></div>",
            "html.parser",
        )
        self.assertEqual(
            photo_urls(soup, "https://example.com/p/1", fallback_selectors=[".gallery img"]),
            [],
        )

    def test_uses_largest_srcset_variant(self):
        soup = BeautifulSoup(
            "<div class='gallery'><img srcset='/small.jpg 320w, /large.jpg 1200w' width='600' height='800'></div>",
            "html.parser",
        )
        self.assertEqual(
            photo_urls(soup, "https://example.com/p/1", fallback_selectors=[".gallery img"]),
            ["https://example.com/large.jpg"],
        )


if __name__ == "__main__":
    unittest.main()
