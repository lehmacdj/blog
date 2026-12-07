import sqlite3
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import photos
from photos import _keywords_query, _live_video_source, normalize_caption


class LiveVideoSourceTests(unittest.TestCase):
    def row(self, uuid="U1", directory="5", adjustments=0, subtype=2):
        return (uuid, 0, 0, directory, f"{uuid}.heic", "IMG_1.HEIC",
                adjustments, subtype, "")

    def test_non_live_photo_returns_none(self):
        self.assertIsNone(_live_video_source(self.row(subtype=0)))

    def test_unedited_live_photo_uses_original_mov(self):
        with tempfile.TemporaryDirectory() as tmp:
            lib = Path(tmp)
            with patch.object(photos, "PHOTOS_LIBRARY", lib):
                self.assertEqual(
                    _live_video_source(self.row(adjustments=0, subtype=2)),
                    lib / "originals" / "5" / "U1_3.mov",
                )

    def test_edited_live_photo_prefers_render_then_falls_back(self):
        with tempfile.TemporaryDirectory() as tmp:
            lib = Path(tmp)
            with patch.object(photos, "PHOTOS_LIBRARY", lib):
                self.assertEqual(
                    _live_video_source(self.row(adjustments=2, subtype=2)),
                    lib / "originals" / "5" / "U1_3.mov",
                )
                render = (
                    lib / "resources" / "renders" / "5" / "U1_2_100_a.mov"
                )
                render.parent.mkdir(parents=True)
                render.write_bytes(b"")
                self.assertEqual(
                    _live_video_source(self.row(adjustments=2, subtype=2)),
                    render,
                )


class KeywordsQueryTests(unittest.TestCase):
    def test_finds_numbered_join_table(self):
        db = sqlite3.connect(":memory:")
        db.executescript("""
            CREATE TABLE ZASSET (Z_PK INTEGER PRIMARY KEY, ZUUID TEXT);
            CREATE TABLE ZADDITIONALASSETATTRIBUTES (
                Z_PK INTEGER PRIMARY KEY, ZASSET INTEGER);
            CREATE TABLE ZKEYWORD (Z_PK INTEGER PRIMARY KEY, ZTITLE TEXT);
            CREATE TABLE Z_1KEYWORDS (
                Z_1ASSETATTRIBUTES INTEGER, Z_53KEYWORDS INTEGER);
            INSERT INTO ZASSET VALUES (1, 'U1'), (2, 'U2');
            INSERT INTO ZADDITIONALASSETATTRIBUTES VALUES (10, 1), (20, 2);
            INSERT INTO ZKEYWORD VALUES (5, 'travel'), (6, 'balloons');
            INSERT INTO Z_1KEYWORDS VALUES (10, 5), (10, 6);
        """)
        self.assertEqual(
            db.execute(_keywords_query(db)).fetchall(),
            [("U1", "balloons"), ("U1", "travel")],
        )

    def test_missing_join_table_is_an_error(self):
        db = sqlite3.connect(":memory:")
        with self.assertRaises(sqlite3.OperationalError):
            _keywords_query(db)


class NormalizeCaptionTests(unittest.TestCase):
    def test_line_separators_become_newlines(self):
        self.assertEqual(
            normalize_caption(" One.\u2028\u2028Two.\r\nThree.\n"),
            "One.\n\nTwo.\nThree.",
        )


if __name__ == "__main__":
    unittest.main()
