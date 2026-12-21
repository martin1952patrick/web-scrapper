import unittest

from bs4 import BeautifulSoup

from scraper_extractors import extract_age, extract_labeled_value, photo_urls, structured_profile_data


class ProfileExtractionTests(unittest.TestCase):
    def test_country_is_reduced_to_country_name_from_contact_panel(self):
        from scraper_extractors import normalize_country_value
        self.assertEqual(
            normalize_country_value("Kenya Phone: +254102303557 Text me: Send me an email Close"),
            "Kenya",
        )

    def test_country_code_is_normalized(self):
        from scraper_extractors import normalize_country_value
        self.assertEqual(normalize_country_value("KE"), "Kenya")

    def test_review_count_keeps_only_numeric_count(self):
        from scraper_extractors import normalize_review_count
        self.assertEqual(normalize_review_count("12 reviews"), "12")
        self.assertEqual(normalize_review_count("Reviews: 7"), "7")

    def test_review_prompts_and_empty_state_are_blank(self):
        from scraper_extractors import normalize_review_count
        text = (
            "Add review You need to register or login to be able to post a review "
            "No reviews yet. Have you met this escort in person?"
        )
        self.assertEqual(normalize_review_count(text), "")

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

    def test_collects_images_from_every_gallery_selector(self):
        soup = BeautifulSoup(
            """
            <div class="profile-photo"><img src="/cover.jpg" width="600" height="800"></div>
            <div class="profile-gallery"><img src="/gallery-1.jpg" width="600" height="800"></div>
            <div class="escort-gallery"><img src="/gallery-2.jpg" width="600" height="800"></div>
            """,
            "html.parser",
        )
        self.assertEqual(
            photo_urls(
                soup, "https://example.com/profile/1",
                fallback_selectors=[".profile-photo img", ".profile-gallery img", ".escort-gallery img"],
            ),
            [
                "https://example.com/cover.jpg",
                "https://example.com/gallery-1.jpg",
                "https://example.com/gallery-2.jpg",
            ],
        )

    def test_skips_location_widget_and_finds_profile_location(self):
        from scraper_extractors import extract_location_value
        soup = BeautifulSoup(
            """
            <div class="location-widget">Search location…; {"items":[],"byRoot":{"3713":["3716"]},"rows":[]}</div>
            <div class="profile-location">Westlands</div>
            """,
            "html.parser",
        )
        self.assertEqual(
            extract_location_value(soup, [".location-widget", ".profile-location"]),
            "Westlands",
        )

    def test_rejects_location_picker_json_in_sub_location(self):
        from scraper_extractors import clean_location_value
        widget = 'Search location…; {"items":[],"byRoot":{"3713":["3716"]},"popularDistricts":["3716"],"rows":[]}'
        self.assertEqual(clean_location_value(widget), "")

    def test_keeps_one_clean_sub_location(self):
        from scraper_extractors import clean_location_value
        self.assertEqual(clean_location_value("Westlands"), "Westlands")
        self.assertEqual(clean_location_value("Westlands; Nairobi; Kenya"), "Westlands")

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

    def test_keeps_small_rendered_thumbnail_when_full_image_is_lazy_loaded(self):
        soup = BeautifulSoup(
            '<div class="gallery"><img src="/thumb.jpg" data-lazy-src="/full.jpg" width="120" height="120"></div>',
            "html.parser",
        )
        self.assertEqual(
            photo_urls(soup, "https://example.com/p/1", fallback_selectors=[".gallery img"]),
            ["https://example.com/full.jpg"],
        )

    def test_uses_lazy_loaded_srcset_when_present(self):
        soup = BeautifulSoup(
            '<div class="gallery"><img src="/placeholder.jpg" data-lazy-srcset="/small.jpg 320w, /large.jpg 1400w"></div>',
            "html.parser",
        )
        self.assertEqual(
            photo_urls(soup, "https://example.com/p/1", fallback_selectors=[".gallery img"]),
            ["https://example.com/large.jpg"],
        )

    def test_prefers_linked_full_size_gallery_image(self):
        soup = BeautifulSoup(
            '<div class="gallery"><a href="/uploads/original.jpg"><img src="/uploads/thumb.jpg"></a></div>',
            "html.parser",
        )
        self.assertEqual(
            photo_urls(soup, "https://example.com/p/1", fallback_selectors=[".gallery img"]),
            ["https://example.com/uploads/original.jpg"],
        )

    def test_discovers_images_inside_common_swiper_gallery_without_site_specific_selector(self):
        soup = BeautifulSoup(
            '<div class="swiper-wrapper"><div class="swiper-slide"><img src="/media/photo-1.jpg"></div></div>',
            "html.parser",
        )
        self.assertEqual(
            photo_urls(soup, "https://example.com/profile/1"),
            ["https://example.com/media/photo-1.jpg"],
        )

    def test_prefers_picture_source_full_resolution_srcset(self):
        soup = BeautifulSoup(
            '<div class="profile-gallery"><picture><source srcset="/small.webp 320w, /full.webp 1600w"><img src="/preview.jpg"></picture></div>',
            "html.parser",
        )
        self.assertEqual(
            photo_urls(soup, "https://example.com/profile/1"),
            ["https://example.com/full.webp"],
        )

    def test_extracts_css_background_image_from_gallery_container(self):
        soup = BeautifulSoup(
            '<div class="profile-gallery" style="background-image: url(\'/uploads/profile.jpg\')"></div>',
            "html.parser",
        )
        self.assertEqual(
            photo_urls(soup, "https://example.com/profile/1"),
            ["https://example.com/uploads/profile.jpg"],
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


    def test_transfers_browser_cookies_to_requests_cookie_jar(self):
        import requests
        from scraper_extractors import transfer_browser_cookies

        jar = requests.cookies.RequestsCookieJar()
        transfer_browser_cookies([
            {"name": "session", "value": "abc123", "domain": ".example.com", "path": "/", "secure": True},
            {"name": "preference", "value": "gallery", "domain": "example.com", "path": "/profile"},
        ], jar)

        self.assertEqual(jar.get("session", domain=".example.com", path="/"), "abc123")
        self.assertEqual(jar.get("preference", domain="example.com", path="/profile"), "gallery")

    def test_uses_browser_resolved_current_src_for_lazy_gallery(self):
        soup = BeautifulSoup(
            '<div class="profile-gallery"><img src="data:image/gif;base64,AAAA" '
            'data-browser-current-src="https://cdn.example.com/photos/full-image.jpg"></div>',
            "html.parser",
        )
        self.assertEqual(
            photo_urls(soup, "https://example.com/profile/1"),
            ["https://cdn.example.com/photos/full-image.jpg"],
        )

    def test_uses_browser_computed_background_for_gallery_container(self):
        soup = BeautifulSoup(
            '<div class="profile-gallery" '
            'data-browser-background="https://cdn.example.com/photos/background.webp"></div>',
            "html.parser",
        )
        self.assertEqual(
            photo_urls(soup, "https://example.com/profile/1"),
            ["https://cdn.example.com/photos/background.webp"],
        )

    def test_extracts_age_from_schema_json_ld(self):
        soup = BeautifulSoup(
            '<script type="application/ld+json">{"@type":"Person","name":"A","age":29}</script>',
            "html.parser",
        )
        self.assertEqual(extract_age(soup), "29")

    def test_extracts_schema_json_ld_address_and_contact(self):
        soup = BeautifulSoup(
            '<script type="application/ld+json">{"@type":"Person","name":"A","telephone":"+254700000000","address":{"@type":"PostalAddress","addressLocality":"Westlands","addressRegion":"Nairobi"}}</script>',
            "html.parser",
        )
        data = structured_profile_data(soup)
        self.assertEqual(data["name"], "A")
        self.assertEqual(data["telephone"], "+254700000000")
        self.assertEqual(data["neighbourhood"], "Westlands")
        self.assertEqual(data["city_county"], "Nairobi")

    def test_extracts_definition_list_and_table_labels(self):
        soup = BeautifulSoup(
            "<dl><dt>Location</dt><dd>Westlands</dd></dl><table><tr><th>Phone</th><td>0700000000</td></tr></table>",
            "html.parser",
        )
        self.assertEqual(extract_labeled_value(soup, "neighbourhood"), "Westlands")
        self.assertEqual(extract_labeled_value(soup, "phone"), "0700000000")

    def test_ignores_date_of_birth_as_age(self):
        soup = BeautifulSoup("<dl><dt>Date of birth</dt><dd>1998-01-01</dd></dl>", "html.parser")
        self.assertEqual(extract_age(soup), "")


if __name__ == "__main__":
    unittest.main()




class NairobiRahaExtractionTests(unittest.TestCase):
    def test_explicit_name_label_beats_generic_seo_title_and_heading(self):
        from scraper_extractors import extract_nairobiraha_profile_name
        soup = BeautifulSoup(
            "<title>Kenya #1 Nairobi Escorts directory</title>"
            "<h1>Nairobi Escorts Directory</h1>"
            "<section><strong>Name:</strong><span>Hamisa Spa</span></section>",
            "html.parser",
        )
        self.assertEqual(extract_nairobiraha_profile_name(soup), "Hamisa Spa")

    def test_structured_name_is_used_before_profile_heading(self):
        from scraper_extractors import extract_nairobiraha_profile_name
        soup = BeautifulSoup(
            '<script type="application/ld+json">{"@type":"Person","name":"Hamisa Spa"}</script>'
            "<main><h1>Generic directory heading</h1></main>",
            "html.parser",
        )
        self.assertEqual(extract_nairobiraha_profile_name(soup), "Hamisa Spa")

    def test_profile_specific_heading_is_fallback(self):
        from scraper_extractors import extract_nairobiraha_profile_name
        soup = BeautifulSoup("<article><h1>Hamisa Spa</h1></article>", "html.parser")
        self.assertEqual(extract_nairobiraha_profile_name(soup), "Hamisa Spa")
