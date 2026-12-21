import io
import unittest

import pandas as pd
from openpyxl.drawing.image import Image as XLImage
from PIL import Image as PILImage

from nairobispot_import import (
    _inspect_workbook,
    _profile_image_urls,
    _to_api_profile,
    _validate_rows,
    _extract_embedded_images,
)


class NairobiSpotImportMappingTests(unittest.TestCase):
    def test_maps_workbook_headings_to_client_profile_fields(self):
        row = {
            "Source URL": "https://source.example/profile/1",
            "Name": "Example Profile",
            "Age": "26",
            "Phone number": "+254712345678",
            "Category": "Female; Independent",
            "Sub-location": "Westlands",
            "Estate / area": "Westlands",
            "City / town / county": "Nairobi",
            "Availability": "24/7",
            "Languages": "English; Swahili",
            "Services": "Incall; Outcall",
            "Photo URLs": "https://cdn.example/photo.jpg",
        }
        mapped = _to_api_profile(row, {})
        self.assertEqual(mapped["sourceUrl"], row["Source URL"])
        self.assertEqual(mapped["stageName"], "Example Profile")
        self.assertEqual(mapped["profileData"]["name"], "Example Profile")
        self.assertEqual(mapped["profileData"]["businessName"], "Example Profile")
        self.assertEqual(mapped["profileData"]["phone"], "+254712345678")
        self.assertEqual(mapped["profileData"]["age"], 26)
        self.assertEqual(mapped["profileData"]["county"], "Nairobi")
        self.assertEqual(mapped["profileData"]["location"], "Westlands")
        self.assertEqual(mapped["profileData"]["categories"], ["Female", "Independent"])
        self.assertEqual(mapped["profileData"]["category"], "Female")
        self.assertEqual(mapped["profileData"]["workingAvailability"], "24/7")
        self.assertEqual(mapped["profileData"]["languages"], ["English", "Swahili"])
        self.assertEqual(mapped["profileData"]["servicesOffered"], ["Incall", "Outcall"])
        self.assertFalse(mapped["profileData"]["published"])
        self.assertFalse(mapped["profileData"]["verified"])
        self.assertEqual(mapped["imageUrls"], ["https://cdn.example/photo.jpg"])

    def test_merges_photo_urls_from_both_workbook_sheets(self):
        row = {
            "Source URL": "https://source.example/profile/2",
            "Photo URLs": "https://cdn.example/primary.jpg",
        }
        photo_map = {
            "https://source.example/profile/2": [
                "https://cdn.example/primary.jpg",
                "https://cdn.example/gallery.jpg",
                "http://cdn.example/insecure.jpg",
            ]
        }
        self.assertEqual(
            _profile_image_urls(row, photo_map),
            ["https://cdn.example/primary.jpg", "https://cdn.example/gallery.jpg"],
        )

    def test_limits_imported_profile_photos_to_three(self):
        row = {
            "Source URL": "https://source.example/profile/limit",
            "Photo URLs": "",
        }
        photo_map = {
            row["Source URL"]: [
                "https://cdn.example/1.jpg",
                "https://cdn.example/2.jpg",
                "https://cdn.example/3.jpg",
                "https://cdn.example/4.jpg",
                "https://cdn.example/5.jpg",
            ]
        }
        self.assertEqual(
            _profile_image_urls(row, photo_map),
            photo_map[row["Source URL"]][:3],
        )

    def test_stored_photo_urls_are_used_for_profile_media(self):
        row = {
            "Source URL": "https://source.example/profile/4",
            "Name": "Four",
            "Photo URLs": "",
        }
        stored_urls = {
            "https://source.example/profile/4": [
                "https://project.supabase.co/storage/v1/object/public/listing-media/scraped-imports/batch/photo.jpg"
            ]
        }
        mapped = _to_api_profile(row, stored_urls)
        self.assertEqual(mapped["imageUrls"], stored_urls[row["Source URL"]])
        self.assertEqual(mapped["profileData"]["avatar"], stored_urls[row["Source URL"]][0])

    def test_validates_required_columns_and_duplicate_urls(self):
        frame = pd.DataFrame([
            {"Source URL": "https://source.example/profile/1", "Name": "One"},
            {"Source URL": "https://source.example/profile/1", "Name": "Two"},
            {"Source URL": "", "Name": ""},
        ])
        checks = _validate_rows(frame, {})
        self.assertEqual(checks.iloc[0]["Validation"], "Ready")
        self.assertIn("Duplicate source URL", checks.iloc[1]["Validation"])
        self.assertIn("Missing or invalid source URL", checks.iloc[2]["Validation"])
        self.assertIn("Missing name", checks.iloc[2]["Validation"])

    def test_reads_profiles_and_photos_worksheets(self):
        buffer = io.BytesIO()
        profiles = pd.DataFrame([{
            "Source URL": "https://source.example/profile/3",
            "Name": "Three",
            "Phone number": "+254700000000",
            "Photo URLs": "",
        }])
        photos = pd.DataFrame([{
            "Source URL": "https://source.example/profile/3",
            "Image URL": "https://cdn.example/three.jpg",
            "Photo number": 1,
            "Photo": "",
        }])
        image_buffer = io.BytesIO()
        PILImage.new("RGB", (8, 8), (20, 80, 140)).save(image_buffer, format="PNG")
        image_bytes = image_buffer.getvalue()
        with pd.ExcelWriter(buffer, engine="openpyxl") as writer:
            profiles.to_excel(writer, index=False, sheet_name="Profiles")
            photos.to_excel(writer, index=False, sheet_name="Photos")
            writer.book["Photos"].add_image(XLImage(io.BytesIO(image_bytes)), "D2")
        buffer.seek(0)
        frame, sheets, photo_map, embedded = _inspect_workbook(buffer)
        self.assertIn("Profiles", sheets)
        self.assertIn("Photos", sheets)
        self.assertEqual(frame.iloc[0]["Name"], "Three")
        self.assertEqual(
            photo_map["https://source.example/profile/3"],
            ["https://cdn.example/three.jpg"],
        )
        self.assertEqual(len(embedded["https://source.example/profile/3"]), 1)
        self.assertEqual(embedded["https://source.example/profile/3"][0]["content_type"], "image/png")
        with PILImage.open(io.BytesIO(embedded["https://source.example/profile/3"][0]["bytes"])) as extracted:
            self.assertEqual(extracted.getpixel((0, 0)), (20, 80, 140))


if __name__ == "__main__":
    unittest.main()
