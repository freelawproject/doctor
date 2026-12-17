import glob
import hashlib
import io
import json
import os
import re
import subprocess
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any
from unittest.mock import patch
from zipfile import ZipFile

import centralia
import django
import eyed3
import numpy as np
import pikepdf
import requests
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, override_settings
from django.urls import reverse
from PIL import Image, ImageDraw, ImageFont
from pypdf import PdfReader

from doctor import tasks
from doctor.lib.text_extraction import (
    adjust_caption_lines,
    cleanup_content,
    column_gaps,
    estimate_char_width,
    get_word,
    insert_whitespace,
    remove_excess_whitespace,
    split_lines,
)
from doctor.lib.utils import make_buffer, make_file

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "doctor.settings")
django.setup()

asset_path = f"{Path.cwd()}/doctor/test_assets"


class HeartbeatTests(unittest.TestCase):
    def test_heartbeat(self):
        """Can we curl the heartbeat endpoint?"""
        response = requests.get("http://doctor:5050/")
        self.assertEqual(
            response.text, "Heartbeat detected.", msg="Heartbeat failed"
        )


class RECAPExtractionTests(unittest.TestCase):
    def test_recap_extraction(self):
        """Can we extract from the new recap text endpoint"""
        files = make_file(
            filename="recap_extract/gov.uscourts.cand.203070.27.0.pdf"
        )
        params = {"strip_margin": False}
        response = requests.post(
            "http://doctor:5050/extract/recap/text/",
            files=files,
            params=params,
        )
        first_line = response.json()["content"].splitlines()[0].strip()
        self.assertEqual(200, response.status_code, msg="Wrong status code")
        self.assertTrue(
            response.json()["extracted_by_ocr"], msg="Not extracted correctly"
        )
        self.assertEqual(
            "aséakOS- 08-0220 A25BA BAD Gooonene 2627 Filed! OL/2B/DE0IP ageahefi2of 2",
            first_line,
            msg="Wrong Text",
        )

    def test_recap_extraction_with_strip_margin(self):
        """Can we extract from the new recap text endpoint with strip margin?"""
        files = make_file(
            filename="recap_extract/gov.uscourts.cand.203070.27.0.pdf"
        )
        params = {"strip_margin": True}
        response = requests.post(
            "http://doctor:5050/extract/recap/text/",
            files=files,
            params=params,
        )
        first_line = response.json()["content"].splitlines()[0].strip()
        self.assertEqual(200, response.status_code, msg="Wrong status code")
        self.assertEqual(
            "1 || DONALD W. CARLSON [Bar No. 79258]",
            first_line,
            msg="Wrong Text",
        )

    def test_recap_strip_marign_with_multiple_shaped_pdfs(self):
        """Can we extract atypical shape pdf with strip margin?"""

        files = make_file(
            filename="recap_extract/gov.uscourts.azd.1085839.3.0.pdf"
        )
        params = {"strip_margin": True}
        response = requests.post(
            "http://doctor:5050/extract/recap/text/",
            files=files,
            params=params,
        )
        first_line = response.json()["content"].splitlines()[0].strip()
        self.assertEqual(200, response.status_code, msg="Wrong status code")
        self.assertEqual(
            "1   WO",
            first_line,
            msg="Wrong Text",
        )

    def test_strip_margin_without_ocr(self):
        """Can we extract from the new recap text endpoint with strip margin?"""
        files = make_file(
            filename="recap_extract/gov.uscourts.cacd.652774.40.0.pdf"
        )
        params = {"strip_margin": True}
        response = requests.post(
            "http://doctor:5050/extract/recap/text/",
            files=files,
            params=params,
        )
        first_line = response.json()["content"].splitlines()[0].strip()
        self.assertEqual(200, response.status_code, msg="Wrong status code")
        self.assertEqual("1", first_line, msg="Wrong Text")


class ExtractionTests(unittest.TestCase):
    def test_pdf_to_text(self):
        """"""
        files = make_file(filename="vector-pdf.pdf")
        data = {"ocr_available": True}
        response = requests.post(
            "http://doctor:5050/extract/doc/text/", files=files, data=data
        )
        text = response.json()["content"][:100].replace("\n", "").strip()
        self.assertEqual(200, response.status_code, msg="Wrong status code")
        self.assertEqual(
            text,
            "(Slip Opinion)              OCTOBER TERM, 2012                                       1",
            msg=text,
        )

    def test_content_extraction(self):
        """"""
        files = make_file(filename="vector-pdf.pdf")
        data = {"ocr_available": False}
        response = requests.post(
            "http://doctor:5050/extract/doc/text/", files=files, data=data
        )
        self.assertTrue(response.ok, msg="Content extraction failed")
        self.assertEqual(
            response.json()["content"][:100].replace("\n", "").strip(),
            "(Slip Opinion)              OCTOBER TERM, 2012                                       1",
            msg="Failed to extract content from .pdf file",
        )
        self.assertFalse(
            response.json()["extracted_by_ocr"],
            msg="Failed to extract by OCR",
        )
        self.assertEqual(
            response.json()["page_count"],
            30,
            msg="Failed to extract by OCR",
        )

    def test_pdf_ocr_extraction(self):
        files = make_file(filename="image-pdf.pdf")
        params = {"ocr_available": True}
        response = requests.post(
            "http://doctor:5050/extract/doc/text/",
            files=files,
            params=params,
        )
        self.assertTrue(response.ok, msg="Content extraction failed")
        content = response.json()["content"][:100].replace("\n", "").strip()
        self.assertEqual(
            content,
            "(Slip Opinion) OCTOBER TERM, 2012 1SyllabusNOTE: Where it is feasible, a syllabus (headnote) wil",
            msg="Failed to extract content from image .pdf file",
        )
        self.assertTrue(
            response.json()["extracted_by_ocr"],
            msg="Failed to extract by OCR",
        )

    def test_pdf_v2_ocr_extraction(self):
        files = make_file(filename="ocr_pdf_variation.pdf")
        params = {"ocr_available": True}
        response = requests.post(
            "http://doctor:5050/extract/doc/text/",
            files=files,
            params=params,
        )
        self.assertTrue(response.ok, msg="Content extraction failed")
        content = response.json()["content"][:100].replace("\n", "").strip()
        self.assertIn(
            "UNITED",
            content,
            msg="Failed to extract content from ocr_pdf_variation .pdf file",
        )
        self.assertTrue(
            response.json()["extracted_by_ocr"],
            msg="Failed to extract by OCR",
        )

    def test_docx_format(self):
        files = make_file(filename="word-docx.docx")
        params = {"ocr_available": False}
        response = requests.post(
            "http://doctor:5050/extract/doc/text/",
            files=files,
            params=params,
        )
        self.assertTrue(response.ok, msg="Content extraction failed")
        self.assertEqual(
            response.json()["content"][:200].replace("\n", "").strip(),
            "ex- Cpl,                                                                                                 Current Discharge and Applicant's RequestApplication R",
            msg="Failed to extract content from .docx file",
        )

    def test_doc_format(self):
        files = make_file(filename="word-doc.doc")
        data = {"ocr_available": False}
        response = requests.post(
            "http://doctor:5050/extract/doc/text/", files=files, data=data
        )
        self.assertTrue(response.ok, msg="Content extraction failed")
        content = response.json()["content"][:100].replace("\n", "").strip()
        self.assertEqual(
            content,
            "Attorneys for Appellant                            Attorneys for AppelleeSteve Carter",
            msg="Failed to extract content from .doc file",
        )
        self.assertEqual(
            response.json()["page_count"],
            None,
            msg="Failed to extract by OCR",
        )

    def test_wpd_format(self):
        files = make_file(filename="word-perfect.wpd")
        data = {"ocr_available": False}
        response = requests.post(
            "http://doctor:5050/extract/doc/text/", files=files, data=data
        )
        self.assertTrue(response.ok, msg="Content extraction failed")
        self.assertIn(
            "ATTORNEY FOR APPELLANT",
            response.json()["content"],
            msg="Failed to extract content from WPD file",
        )
        self.assertEqual(
            14259,
            len(response.json()["content"]),
            msg="Failed to extract content from WPD file",
        )


class ThumbnailTests(unittest.TestCase):
    """Can we generate thumbnail images from PDF files"""

    def test_convert_pdf_to_thumbnail_png(self):
        """Can we generate four thumbanils a pdf?"""
        files = make_file(filename="image-pdf.pdf")
        data = {"max_dimension": 350}
        response = requests.post(
            "http://doctor:5050/convert/pdf/thumbnail/",
            files=files,
            data=data,
        )
        with open("doctor/test_assets/image-pdf-thumbnail.png", "rb") as f:
            answer = f.read()
        self.assertEqual(answer, response.content)

        files = make_file(filename="image-pdf-2.pdf")
        response = requests.post(
            "http://doctor:5050/convert/pdf/thumbnail/", files=files
        )
        with open("doctor/test_assets/image-pdf-2-thumbnail.png", "rb") as f:
            second_answer = f.read()
        self.assertEqual(second_answer, response.content)

        files = make_file(filename="empty.pdf")
        response = requests.post(
            "http://doctor:5050/convert/pdf/thumbnail/", files=files
        )
        self.assertEqual(response.status_code, 400, msg="Wrong status code")

    def test_thumbnail_range(self):
        """Can we generate a thumbnail for a range of pages?"""
        files = make_file(filename="vector-pdf.pdf")
        pages = [1, 2, 3, 4]
        data = {
            "max_dimension": 350,
            "pages": json.dumps(pages),
        }

        response = requests.post(
            "http://doctor:5050/convert/pdf/thumbnails/",
            files=files,
            data=data,
        )
        with NamedTemporaryFile(suffix=".zip") as tmp:
            with open(tmp.name, "wb") as f:
                f.write(response.content)
            with ZipFile(tmp.name, "r") as zipObj:
                listOfiles = sorted(zipObj.namelist())
        self.assertEqual(len(listOfiles), 4)
        self.assertEqual(
            ["thumb-1.png", "thumb-2.png", "thumb-3.png", "thumb-4.png"],
            listOfiles,
        )


class MetadataTests(unittest.TestCase):
    """Can we count page numbers in PDF files"""

    def test_page_count_pdf(self):
        """"""
        files = make_file(filename="image-pdf.pdf")
        page_count = requests.post(
            "http://doctor:5050/utils/page-count/pdf/", files=files
        ).text
        self.assertEqual(int(page_count), 2, "Failed to get page count")

    def test_mime_type(self):
        """"""
        files = make_file(filename="image-pdf.pdf")
        params = {"mime": True}
        response = requests.post(
            "http://doctor:5050/utils/mime-type/",
            files=files,
            params=params,
        ).json()
        self.assertEqual(
            response["mimetype"],
            "application/pdf",
            msg="Failed to get mime type",
        )

    def test_broken_mime_type(self):
        """"""
        files = make_buffer(filename="broken-mime.pdf")
        params = {"mime": True}
        response = requests.post(
            "http://doctor:5050/utils/file/extension/",
            files=files,
            params=params,
        )
        self.assertEqual(response.text, ".pdf", msg="Failed to get mime type")

        files = make_buffer(filename="missouri.pdf")
        params = {"mime": True}
        response = requests.post(
            "http://doctor:5050/utils/file/extension/",
            files=files,
            params=params,
        )
        self.assertEqual(response.text, ".pdf", msg="Failed to get mime type")

    def test_mime_type_unknown_name(self):
        """"""
        files = make_buffer(filename="image-pdf.pdf")
        response = requests.post(
            "http://doctor:5050/utils/mime-type/",
            files=files,
            params={"mime": True},
        ).json()
        self.assertEqual(
            response["mimetype"],
            "application/pdf",
            msg="Failed to get mime type",
        )

    def test_get_extension(self):
        """Verify that /utils/file/extension/ correctly infers extensions for common types."""
        test_files = [
            ("image-pdf.pdf", ".pdf"),
            ("broken-mime.pdf", ".pdf"),
            ("word-docx.docx", ".docx"),
            ("word-doc.doc", ".doc"),
            ("word-perfect.wpd", ".wpd"),
            ("1.wma", ".wma"),
            ("ander_v._leo.mp3", ".mp3"),
            ("long-image.tiff", ".tiff"),
            ("small_txt.txt", ".txt"),
            ("broken_html.html", ".html"),
            ("broken_html.txt", ".html"),
            ("small.xml", ".xml"),
            ("1.rm", ".rm"),
            (
                "adobe-metadata.pdf",
                ".pdf",
            ),  # PDF with Adobe XMP metadata (issue #223)
        ]

        for filename, expected_ext in test_files:
            with self.subTest(filename=filename):
                files = make_buffer(filename=filename)
                response = requests.post(
                    "http://doctor:5050/utils/file/extension/", files=files
                )
                self.assertEqual(
                    response.text.strip(),
                    expected_ext,
                    msg=f"Failed to detect extension for {filename}",
                )

    def test_temp_file_cleanup(self):
        """Verify that uploading a file creates a temp file that is cleaned up"""
        client = Client()

        created_temp_files = []

        # Wrapper around real NamedTemporaryFile to capture the filename
        real_named_temporary_file = tempfile.NamedTemporaryFile

        def capture_temp_file_creation(*args, **kwargs):
            fp = real_named_temporary_file(*args, **kwargs)
            created_temp_files.append(fp.name)
            return fp

        filename, expected_ext = ("image-pdf.pdf", ".pdf")
        files = make_buffer(filename=filename)
        file_bytes = files["file"][1]

        django_file = SimpleUploadedFile(
            name=filename,
            content=file_bytes,
            content_type="application/pdf",
        )

        with patch(
            "tempfile.NamedTemporaryFile",
            side_effect=capture_temp_file_creation,
        ):
            response = client.post(
                reverse("file-extension"),
                data={"file": django_file},
            )

        # Validate extension result to be sure that it is working
        self.assertEqual(
            response.content.decode().strip(),
            expected_ext,
        )

        # Validate file creation count
        self.assertEqual(len(created_temp_files), 1)

        # Validate main cleanup logic
        fp = created_temp_files[0]
        self.assertFalse(
            os.path.exists(fp),
            msg=f"Temporary file was NOT deleted: {fp}",
        )

    def _capture_temp_files(self):
        """Return (patch context manager, list) capturing NamedTemporaryFile paths"""
        created_temp_files = []
        real_named_temporary_file = tempfile.NamedTemporaryFile

        def capture_temp_file_creation(*args, **kwargs):
            fp = real_named_temporary_file(*args, **kwargs)
            created_temp_files.append(fp.name)
            return fp

        patcher = patch(
            "tempfile.NamedTemporaryFile",
            side_effect=capture_temp_file_creation,
        )
        return patcher, created_temp_files

    def test_temp_file_cleanup_on_extraction_error(self):
        """Is the temp file removed when processing raises mid-request?"""
        client = Client(raise_request_exception=False)

        files = make_buffer(filename="image-pdf.pdf")
        django_file = SimpleUploadedFile(
            name="image-pdf.pdf",
            content=files["file"][1],
            content_type="application/pdf",
        )

        capture_patcher, created_temp_files = self._capture_temp_files()
        with (
            capture_patcher,
            patch(
                "doctor.views.strip_metadata_with_exiftool",
                side_effect=Exception("exiftool blew up"),
            ),
        ):
            response = client.post(
                reverse("file-extension"),
                data={"file": django_file},
            )

        self.assertEqual(response.status_code, 500)
        self.assertEqual(len(created_temp_files), 1)
        fp = created_temp_files[0]
        self.assertFalse(
            os.path.exists(fp),
            msg=f"Temporary file was NOT deleted after an error: {fp}",
        )

    def test_temp_file_cleanup_on_upload_error(self):
        """Is the temp file removed when the upload stream dies mid-write?

        A non-ValidationError raised while streaming the upload into the
        temp file (disk full, client disconnect) escapes form.is_valid()
        itself, after cleaned_data["fp"] was already recorded; the view's
        finally must still delete the partially written file.
        """

        def dying_save(self, fp):
            with open(fp, "wb") as f:
                f.write(b"%PDF-1.4 first chunk of a scan...")
            raise OSError(28, "No space left on device")

        client = Client(raise_request_exception=False)
        django_file = SimpleUploadedFile(
            name="scan.pdf",
            content=b"placeholder",
            content_type="application/pdf",
        )

        capture_patcher, created_temp_files = self._capture_temp_files()
        with (
            capture_patcher,
            patch("doctor.forms.MimeForm.temp_save_file", dying_save),
        ):
            response = client.post(
                reverse("file-extension"),
                data={"file": django_file},
            )

        self.assertEqual(response.status_code, 500)
        self.assertEqual(len(created_temp_files), 1)
        fp = created_temp_files[0]
        self.assertFalse(
            os.path.exists(fp),
            msg=f"Temporary file was NOT deleted after upload died: {fp}",
        )

    def test_thumbnail_directory_cleanup_on_error(self):
        """Is the thumbnail TemporaryDirectory removed when thumbnailing fails?"""
        client = Client(raise_request_exception=False)

        created_temp_dirs = []
        real_temporary_directory = tempfile.TemporaryDirectory

        def capture_temp_dir_creation(*args, **kwargs):
            directory = real_temporary_directory(*args, **kwargs)
            created_temp_dirs.append(directory.name)
            return directory

        files = make_buffer(filename="image-pdf.pdf")
        django_file = SimpleUploadedFile(
            name="image-pdf.pdf",
            content=files["file"][1],
            content_type="application/pdf",
        )

        with (
            patch(
                "doctor.views.TemporaryDirectory",
                side_effect=capture_temp_dir_creation,
            ),
            patch(
                "doctor.views.make_png_thumbnails",
                side_effect=Exception("pdftoppm blew up"),
            ),
        ):
            response = client.post(
                reverse("thumbnails"),
                data={"file": django_file, "pages": json.dumps([1])},
            )

        self.assertEqual(response.status_code, 500)
        self.assertEqual(len(created_temp_dirs), 1)
        directory = created_temp_dirs[0]
        self.assertFalse(
            os.path.exists(directory),
            msg=f"Temporary directory was NOT deleted after an error: {directory}",
        )


def test_embedding_text_to_image_pdf(self):
    """Can we embed text into an image PDF?"""
    data = {"ocr_available": False}

    files = make_file(filename="image-pdf.pdf")
    image_response = requests.post(
        "http://doctor:5050/extract/doc/text/", files=files, data=data
    )
    self.assertEqual(
        "",
        image_response.json()["content"].strip("\x0c"),
        msg="PDF should have no text",
    )

    # Embed text into the image pdf and check that we get some text
    new_pdf = requests.post(
        "http://doctor:5050/utils/add/text/pdf/", files=files
    )
    with NamedTemporaryFile(suffix=".pdf") as tmp:
        with open(tmp.name, "wb") as f:
            f.write(new_pdf.content)
        with open(tmp.name, "rb") as f:
            files = {"file": (tmp.name, f.read())}

        # Confirm that text is now embedded in the PDF
        response = requests.post(
            "http://doctor:5050/extract/doc/text/",
            files=files,
            data=data,
        )
        self.assertIn(
            "(SlipOpinion)             OCTOBER TERM, 2012",
            response.json()["content"],
            msg=f"Got {response.json()}",
        )

    def test_get_document_number(self):
        """Check if the PACER document number is correctly extracted from
        documents from multiple jurisdictions.
        """

        filepath = f"{Path.cwd()}/doctor/test_assets/recap_documents/"
        for file in glob.glob(os.path.join(filepath, "*.pdf")):
            filename = os.path.relpath(file, filepath)
            filename_sans_ext = filename.split(".")[0]
            doc_num = filename_sans_ext.split("_")[1]

            with open(file, "rb") as f:
                files = {"file": (filename, f.read())}

                document_number = requests.post(
                    "http://doctor:5050/utils/document-number/pdf/",
                    files=files,
                ).text

            self.assertEqual(doc_num, document_number)


class RedactionTest(unittest.TestCase):
    def test_xray_no_pdf(self):
        """Are we able to discover bad redacts?"""
        filepath = f"{Path.cwd()}/doctor/test_assets/x-ray/"
        test_files = (
            "*yes*.pdf",
            "*no*.pdf",
        )
        for pattern in test_files:
            direction = re.search("yes", pattern)
            for file in glob.glob(os.path.join(filepath, pattern)):
                filename = os.path.relpath(file, filepath)

                with open(file, "rb") as f:
                    files = {"file": (filename, f.read())}
                    response = requests.post(
                        "http://doctor:5050/utils/check-redactions/pdf/",
                        files=files,
                    )
                    # Break up the assertion so that testers can see which
                    # part is actually failing
                    self.assertTrue(response.ok)
                    bb = response.json()
                    self.assertFalse(bb["error"])
                    if not direction:
                        self.assertTrue(len(bb["results"]) == 0)
                    else:
                        self.assertFalse(len(bb["results"]) == 0)


class ImageDisclosuresTest(unittest.TestCase):
    URL = "http://doctor:5050/convert/images/pdf/"

    def test_images_to_pdf(self):
        """Do we create a PDF from several uploaded images?"""
        files = []
        for name in ("image-pdf-thumbnail.png", "image-pdf-2-thumbnail.png"):
            with open(f"{asset_path}/{name}", "rb") as f:
                files.append(("file", (name, f.read(), "image/png")))
        response = requests.post(self.URL, files=files)
        self.assertEqual(response.status_code, 200, msg="Failed status code.")
        self.assertEqual(response.content[:5], b"%PDF-")
        self.assertEqual(len(PdfReader(io.BytesIO(response.content)).pages), 2)

    def test_single_long_image_is_split_into_pages(self):
        """Is one long image split into page-sized slices?"""
        with open(f"{asset_path}/long-image.tiff", "rb") as f:
            response = requests.post(self.URL, files={"file": f})
        self.assertEqual(response.status_code, 200)
        self.assertGreater(
            len(PdfReader(io.BytesIO(response.content)).pages), 1
        )

    def test_urls_are_not_fetched(self):
        """Doctor never fetches image URLs; there is nothing to upload."""
        response = requests.post(
            self.URL, params={"sorted_urls": '["http://localhost:5050/"]'}
        )
        self.assertEqual(response.status_code, 400)


class AudioConversionTests(unittest.TestCase):
    """Test Audio Conversion"""

    def test_wma_to_mp3(self):
        """Can we convert to mp3 with metadata"""

        audio_details = {
            "court_full_name": "Testing Supreme Court",
            "court_short_name": "Testing Supreme Court",
            "court_pk": "mad",
            "court_url": "http://www.example.com/",
            "docket_number": "docket number 1 005",
            "date_argued": "2020-01-01",
            "date_argued_year": "2020",
            "case_name": "SEC v. Frank J. Custable, Jr.",
            "case_name_full": "case name full",
            "case_name_short": "short",
            "download_url": "http://media.ca7.uscourts.gov/sound/external/gw.15-1442.15-1442_07_08_2015.mp3",
        }

        files = make_file(filename="1.wma")
        response = requests.post(
            "http://doctor:5050/convert/audio/mp3/",
            files=files,
            params=audio_details,
        )
        self.assertEqual(response.status_code, 200, msg="Bad status code")

        # Validate some metadata in the MP3.
        with NamedTemporaryFile(suffix=".mp3") as tmp:
            with open(tmp.name, "wb") as mp3_data:
                mp3_data.write(response.content)
                mp3_file = eyed3.load(tmp.name)

            self.assertEqual(
                mp3_file.tag.publisher,
                "Free Law Project",
                msg="Publisher metadata failed.",
            )
            self.assertEqual(
                mp3_file.tag.title,
                "SEC v. Frank J. Custable, Jr.",
                msg="Title metadata failed.",
            )
            self.assertEqual(
                mp3_file.type,
                eyed3.core.AUDIO_MP3,
                msg="Audio conversion to mp3 failed.",
            )

    def test_audio_duration(self):
        files = make_file(filename="1.mp3")
        response = requests.post(
            "http://doctor:5050/utils/audio/duration/",
            files=files,
        )
        self.assertEqual(51.64, float(response.text), msg="Bad duration")


def render_pdf_page_to_gray(pdf_bytes: bytes, page: int) -> np.ndarray:
    """Rasterize one page of a PDF to a grayscale array at 100 dpi."""
    with NamedTemporaryFile(suffix=".pdf") as tmp:
        with open(tmp.name, "wb") as f:
            f.write(pdf_bytes)
        out = subprocess.run(
            [
                "pdftoppm",
                "-singlefile",
                "-gray",
                "-r",
                "100",
                "-f",
                str(page),
                tmp.name,
            ],
            capture_output=True,
            check=True,
        ).stdout
    return np.asarray(Image.open(io.BytesIO(out)).convert("L"))


def marker_index(gray: np.ndarray) -> int:
    """Decode the page index encoded in a fixture page's marker bar.

    The bitonal fixtures draw a black bar at x 40-140px whose height
    is (page index * 60px), so the index survives any conversion that
    preserves the raster and is wrong if pages are reordered.
    """
    column = gray[:, 90]
    return round((column < 128).sum() / 60)


class BitonalConversionTests(unittest.TestCase):
    """Inline (multipart) mode of /convert/pdf/bitonal/."""

    endpoint = "http://doctor:5050/convert/pdf/bitonal/"
    fixture = "bitonal_marker_scan.pdf"

    def convert(self, data=None, filename=None):
        return requests.post(
            self.endpoint,
            files=make_file(filename=filename or self.fixture),
            data={"dpi": 100, "threshold": 128, **(data or {})},
        )

    def test_bitonal_structure(self):
        """Is every output page a 1-bit raw CCITT G4 image?"""
        response = self.convert()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["Content-Type"], "application/pdf")
        source = PdfReader(f"{asset_path}/{self.fixture}")
        result = PdfReader(io.BytesIO(response.content))
        self.assertEqual(len(result.pages), len(source.pages))
        for source_page, result_page in zip(source.pages, result.pages):
            self.assertEqual(
                [float(v) for v in source_page.mediabox],
                [float(v) for v in result_page.mediabox],
                msg="MediaBox must be copied from the source page",
            )
            image = result_page["/Resources"]["/XObject"]["/Im0"]
            self.assertEqual(image["/Filter"], "/CCITTFaxDecode")
            self.assertEqual(image["/BitsPerComponent"], 1)
            self.assertEqual(image["/DecodeParms"]["/K"], -1)
        source_size = os.path.getsize(f"{asset_path}/{self.fixture}")
        self.assertLess(
            len(response.content),
            source_size / 2,
            msg="bitonal output should be much smaller than the scan",
        )

    def test_page_order_and_polarity(self):
        """Are pages in order, black-on-white, after conversion?"""
        response = self.convert()
        for page in range(1, 6):
            gray = render_pdf_page_to_gray(response.content, page)
            self.assertGreater(
                (gray > 128).mean(),
                0.5,
                msg=f"page {page} should be mostly white paper",
            )
            self.assertEqual(
                marker_index(gray),
                page,
                msg=f"page {page} marker decodes to the wrong index",
            )

    def test_page_range(self):
        """Does a 1-indexed inclusive page range subset correctly?"""
        response = self.convert(data={"first_page": 2, "last_page": 4})
        self.assertEqual(response.status_code, 200)
        result = PdfReader(io.BytesIO(response.content))
        self.assertEqual(len(result.pages), 3)
        for position, source_index in enumerate([2, 3, 4], start=1):
            gray = render_pdf_page_to_gray(response.content, position)
            self.assertEqual(marker_index(gray), source_index)

    def test_thresholding_does_not_dither(self):
        """Does a gradient threshold to one clean step, not speckle?"""
        response = self.convert(filename="bitonal_gradient.pdf")
        self.assertEqual(response.status_code, 200)
        gray = render_pdf_page_to_gray(response.content, 1)
        row = gray[gray.shape[0] // 2] > 128
        transitions = int((row[1:] != row[:-1]).sum())
        self.assertLessEqual(
            transitions,
            5,
            msg="a thresholded gradient must be a single black/white "
            "step; many transitions mean dithering happened",
        )
        self.assertFalse(row[0], msg="dark side should threshold black")
        self.assertTrue(row[-1], msg="light side should threshold white")

    def test_validation_failures(self):
        """Are bad parameters rejected with the error taxonomy?"""
        no_input = requests.post(self.endpoint, data={"dpi": 100})
        self.assertEqual(no_input.status_code, 400)
        self.assertEqual(no_input.json()["error_code"], "VALIDATION_FAILED")
        for bad in ({"dpi": 1200}, {"threshold": 300}, {"first_page": 0}):
            response = self.convert(data=bad)
            self.assertEqual(response.status_code, 400, msg=str(bad))
            self.assertEqual(
                response.json()["error_code"],
                "VALIDATION_FAILED",
                msg=str(bad),
            )

    def test_page_range_beyond_document(self):
        response = self.convert(data={"first_page": 99})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error_code"], "PAGE_RANGE_INVALID")

    def test_invalid_pdf_error_code(self):
        """Do garbage bytes map to INVALID_PDF rather than a 500?"""
        response = requests.post(
            self.endpoint,
            files={"file": ("bad.pdf", b"%PDF-1.7 not really a pdf")},
            data={"dpi": 100},
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error_code"], "INVALID_PDF")

    def test_corrupt_object_stream_error_code(self):
        """Does a corrupt /ObjStm map to INVALID_PDF rather than a 500?

        pypdf raises a bare AssertionError (not PdfReadError) on a
        corrupted object-stream type tag, so this pins the widened
        except tuple in convert_pdf_to_bitonal.
        """
        buffer = io.BytesIO()
        with pikepdf.open(f"{asset_path}/{self.fixture}") as pdf:
            pdf.save(
                buffer,
                object_stream_mode=pikepdf.ObjectStreamMode.generate,
            )
        corrupted = buffer.getvalue().replace(b"/ObjStm", b"/XObStm", 1)
        response = requests.post(
            self.endpoint,
            files={"file": ("corrupt.pdf", corrupted)},
            data={"dpi": 100},
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()["error_code"], "INVALID_PDF")


class StubS3Server(ThreadingHTTPServer):
    """An in-process stand-in for presigned S3 GET/PUT targets.

    Behavior is a per-instance queue of status codes so tests can
    script sequences like [500, 500, 200] to exercise retries.
    """

    def __init__(self, fixture_bytes: bytes):
        super().__init__(("127.0.0.1", 0), StubS3Handler)
        self.fixture_bytes = fixture_bytes
        self.get_statuses: list[int] = []
        self.put_statuses: list[int] = []
        self.get_count = 0
        self.put_count = 0
        self.received_puts: list[dict] = []
        # When True, GET responses omit Content-Length (HTTP/1.0
        # close-delimited body), exercising the streamed-size check.
        self.omit_get_content_length = False


class StubS3Handler(BaseHTTPRequestHandler):
    server: StubS3Server

    def log_message(self, format: str, *args: Any) -> None:
        pass

    def do_GET(self):
        self.server.get_count += 1
        status = (
            self.server.get_statuses.pop(0)
            if self.server.get_statuses
            else 200
        )
        if status != 200:
            self.send_response(status)
            self.end_headers()
            return
        body = self.server.fixture_bytes
        self.send_response(200)
        if not self.server.omit_get_content_length:
            self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_PUT(self):
        self.server.put_count += 1
        body = self.rfile.read(int(self.headers["Content-Length"]))
        status = (
            self.server.put_statuses.pop(0)
            if self.server.put_statuses
            else 200
        )
        if status == 200:
            self.server.received_puts.append(
                {
                    "sha256": hashlib.sha256(body).hexdigest(),
                    "bytes": len(body),
                    "content_type": self.headers["Content-Type"],
                }
            )
        self.send_response(status)
        self.end_headers()


class BitonalTransportTests(unittest.TestCase):
    """Presigned GET/PUT mode of /convert/pdf/bitonal/.

    The stub server runs in this test process; the suite executes
    inside the doctor container, so the service reaches it on
    127.0.0.1.
    """

    endpoint = "http://doctor:5050/convert/pdf/bitonal/"
    fixture = "bitonal_marker_scan.pdf"

    def setUp(self):
        with open(f"{asset_path}/{self.fixture}", "rb") as f:
            self.fixture_bytes = f.read()
        self.server = StubS3Server(self.fixture_bytes)
        self.thread = threading.Thread(
            target=self.server.serve_forever, daemon=True
        )
        self.thread.start()
        port = self.server.server_address[1]
        self.input_url = f"http://127.0.0.1:{port}/in/shard_0001.pdf"
        self.output_url = f"http://127.0.0.1:{port}/out/shard_0001.pdf"

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)

    def convert(self, **extra):
        return requests.post(
            self.endpoint,
            data={
                "input_url": self.input_url,
                "output_url": self.output_url,
                "dpi": 100,
                "threshold": 128,
                **extra,
            },
        )

    def test_presigned_roundtrip(self):
        """Happy path: GET the input, PUT the result, JSON summary."""
        response = self.convert()
        self.assertEqual(response.status_code, 200, msg=response.text)
        payload = response.json()
        self.assertTrue(payload["success"])
        self.assertEqual(payload["pages"], 5)
        self.assertEqual(
            payload["source_sha256"],
            hashlib.sha256(self.fixture_bytes).hexdigest(),
        )
        self.assertEqual(len(self.server.received_puts), 1)
        received = self.server.received_puts[0]
        self.assertEqual(received["sha256"], payload["sha256"])
        self.assertEqual(received["bytes"], payload["bytes"])
        self.assertEqual(received["content_type"], "application/pdf")

    def test_multipart_input_presigned_output(self):
        """Multipart in, presigned PUT out: is source_sha256 right?

        The digest comes from the form's write-time hashing (the
        upload is never re-read), so this pins that it still matches
        the uploaded bytes.
        """
        response = requests.post(
            self.endpoint,
            files={"file": (self.fixture, self.fixture_bytes)},
            data={
                "output_url": self.output_url,
                "dpi": 100,
                "threshold": 128,
            },
        )
        self.assertEqual(response.status_code, 200, msg=response.text)
        payload = response.json()
        self.assertTrue(payload["success"])
        self.assertEqual(
            payload["source_sha256"],
            hashlib.sha256(self.fixture_bytes).hexdigest(),
        )
        self.assertEqual(self.server.get_count, 0)
        self.assertEqual(len(self.server.received_puts), 1)

    def test_input_url_expired(self):
        """A 403 on the input URL must fail fast, without retries."""
        self.server.get_statuses = [403]
        response = self.convert()
        self.assertEqual(response.status_code, 502)
        self.assertEqual(response.json()["error_code"], "INPUT_URL_EXPIRED")
        self.assertEqual(self.server.get_count, 1)
        self.assertEqual(self.server.put_count, 0)

    def test_input_url_5xx_is_retried(self):
        self.server.get_statuses = [500, 500, 200]
        response = self.convert()
        self.assertEqual(response.status_code, 200, msg=response.text)
        self.assertEqual(self.server.get_count, 3)

    def test_result_url_expired(self):
        """A 403 on the output URL must fail fast, without retries."""
        self.server.put_statuses = [403]
        response = self.convert()
        self.assertEqual(response.status_code, 502)
        self.assertEqual(response.json()["error_code"], "RESULT_URL_EXPIRED")
        self.assertEqual(self.server.put_count, 1)

    def test_result_upload_5xx_is_retried(self):
        self.server.put_statuses = [500, 500, 200]
        response = self.convert()
        self.assertEqual(response.status_code, 200, msg=response.text)
        self.assertEqual(self.server.put_count, 3)

    def test_result_upload_exhausts_retries(self):
        self.server.put_statuses = [500, 500, 500]
        response = self.convert()
        self.assertEqual(response.status_code, 502)
        self.assertEqual(response.json()["error_code"], "RESULT_UPLOAD_FAILED")
        self.assertEqual(self.server.put_count, 3)

    def test_input_url_3xx_is_not_success(self):
        """follow_redirects is off, so a 3xx must be a terminal failure."""
        self.server.get_statuses = [307]
        response = self.convert()
        self.assertEqual(response.status_code, 502)
        self.assertEqual(
            response.json()["error_code"], "INPUT_DOWNLOAD_FAILED"
        )
        self.assertEqual(self.server.get_count, 1)
        self.assertEqual(self.server.put_count, 0)

    def test_result_url_3xx_is_not_success(self):
        """A redirected PUT stored nothing and must not report success."""
        self.server.put_statuses = [307]
        response = self.convert()
        self.assertEqual(response.status_code, 502)
        payload = response.json()
        self.assertFalse(payload["success"])
        self.assertEqual(payload["error_code"], "RESULT_UPLOAD_FAILED")
        self.assertEqual(self.server.put_count, 1)


class EgressPolicyTests(unittest.TestCase):
    """Tests for the egress allowlist."""

    def test_egress_blocked_error_code_over_http(self):
        """Does a blocked URL surface as EGRESS_BLOCKED, not VALIDATION_FAILED?

        Runs the view in-process with the test client because the
        containerized service runs with the allowlist disabled.
        """
        from django.test import override_settings

        with override_settings(
            DOCTOR_EGRESS_ALLOWED_HOSTS=["*.s3.amazonaws.com"]
        ):
            response = Client().post(
                reverse("convert-pdf-bitonal"),
                data={"input_url": "https://evil.example.com/shard.pdf"},
            )
        self.assertEqual(response.status_code, 400)
        payload = json.loads(response.content)
        self.assertFalse(payload["success"])
        self.assertEqual(payload["error_code"], "EGRESS_BLOCKED")

    def test_egress_policy(self):
        from django.test import override_settings

        from doctor.lib.bitonal import BitonalError
        from doctor.tasks import validate_egress_url

        with override_settings(
            DOCTOR_EGRESS_ALLOWED_HOSTS=["*.s3.amazonaws.com"]
        ):
            validate_egress_url(
                "https://bucket.s3.amazonaws.com/key?X-Amz-Signature=x"
            )
            for blocked in (
                "http://bucket.s3.amazonaws.com/key",  # not https
                "https://evil.example.com/key",  # host not allowed
                "https://127.0.0.1:9/key",  # host not allowed
            ):
                with self.assertRaises(BitonalError, msg=blocked) as ctx:
                    validate_egress_url(blocked)
                self.assertEqual(ctx.exception.error_code, "EGRESS_BLOCKED")
        with override_settings(DOCTOR_EGRESS_ALLOWED_HOSTS=[]):
            validate_egress_url("http://anything.example.com/key")

    def test_malformed_url_is_terminal(self):
        """Does a malformed URL fail as a terminal 4xx, not INTERNAL_ERROR?

        httpx.InvalidURL is not an httpx.HTTPError, and a malformed
        port passes validate_egress_url (urlparse never parses the
        port), so without an explicit catch it would escape the
        retry loop into the retryable INTERNAL_ERROR/500 catch-all
        even though retrying a broken URL can never succeed.
        """
        from django.test import override_settings

        from doctor.lib.bitonal import BitonalError
        from doctor.tasks import put_file_to_url, stream_url_to_file

        url = "https://bucket.s3.amazonaws.com:notaport/shard.pdf"
        with (
            override_settings(
                DOCTOR_EGRESS_ALLOWED_HOSTS=["*.s3.amazonaws.com"]
            ),
            tempfile.NamedTemporaryFile(suffix=".pdf") as scratch,
        ):
            with self.assertRaises(BitonalError) as ctx:
                stream_url_to_file(url, scratch.name)
            self.assertEqual(ctx.exception.error_code, "INPUT_DOWNLOAD_FAILED")
            self.assertEqual(ctx.exception.status, 400)

            with self.assertRaises(BitonalError) as ctx:
                put_file_to_url(url, scratch.name, "application/pdf")
            self.assertEqual(ctx.exception.error_code, "RESULT_UPLOAD_FAILED")
            self.assertEqual(ctx.exception.status, 400)


class BitonalGuardrailTests(unittest.TestCase):
    """Timeouts, the download cap, and the catch-all error path.

    These run the view in-process with the test client (like
    EgressPolicyTests) so that settings can be overridden and
    failures injected per test.
    """

    fixture = "bitonal_marker_scan.pdf"

    def upload(self):
        with open(f"{asset_path}/{self.fixture}", "rb") as f:
            return SimpleUploadedFile(
                self.fixture, f.read(), "application/pdf"
            )

    def test_pdftoppm_timeout_error_code(self):
        """Does a stuck pdftoppm surface as CONVERSION_TIMEOUT?"""
        from doctor.lib.bitonal import BitonalError, rasterize_page_to_gray

        with (
            patch(
                "doctor.lib.bitonal.subprocess.run",
                side_effect=subprocess.TimeoutExpired(["pdftoppm"], 120),
            ),
            self.assertRaises(BitonalError) as ctx,
        ):
            rasterize_page_to_gray("whatever.pdf", 1, 300)
        self.assertEqual(ctx.exception.error_code, "CONVERSION_TIMEOUT")
        self.assertIn("timed out", ctx.exception.message)

    def test_pdftoppm_timeout_reports_stderr(self):
        """Does the timeout carry poppler's stderr and the page?"""
        from doctor.lib.bitonal import BitonalError, rasterize_page_to_gray

        with (
            patch(
                "doctor.lib.bitonal.subprocess.run",
                side_effect=subprocess.TimeoutExpired(
                    ["pdftoppm"], 120, stderr=b"Syntax Error: bad page"
                ),
            ),
            self.assertRaises(BitonalError) as ctx,
        ):
            rasterize_page_to_gray("whatever.pdf", 3, 300)
        self.assertIn("Syntax Error: bad page", ctx.exception.message)
        self.assertEqual(ctx.exception.details["page_number"], 3)

    def test_request_page_timeout_reaches_pdftoppm(self):
        """Does page_timeout in the request bound the pdftoppm call?"""
        with patch(
            "doctor.lib.bitonal.subprocess.run",
            side_effect=subprocess.TimeoutExpired(["pdftoppm"], 45),
        ) as run:
            response = Client().post(
                reverse("convert-pdf-bitonal"),
                data={"file": self.upload(), "dpi": 72, "page_timeout": 45},
            )
        self.assertEqual(run.call_args.kwargs["timeout"], 45)
        self.assertEqual(response.status_code, 500)
        payload = json.loads(response.content)
        self.assertEqual(payload["error_code"], "CONVERSION_TIMEOUT")
        self.assertEqual(payload["page_number"], 1)
        self.assertEqual(payload["pages_completed"], 0)
        self.assertEqual(payload["timeout_limit"], "page")
        self.assertIn("elapsed_ms", payload)
        self.assertGreater(payload["pixels"], 0)

    def test_pdftoppm_failure_stays_permanent(self):
        """Does a failed pdftoppm keep the permanent error code?

        Only the timeout paths moved to CONVERSION_TIMEOUT. A defect
        in the PDF must stay CONVERSION_FAILED: the shard daemon
        retries a timeout, and retrying a corrupt page forever is
        exactly what the split of the two codes has to prevent.
        """
        with patch(
            "doctor.lib.bitonal.subprocess.run",
            return_value=subprocess.CompletedProcess(
                ["pdftoppm"], 1, b"", b"Syntax Error: damaged page tree"
            ),
        ):
            response = Client().post(
                reverse("convert-pdf-bitonal"),
                data={"file": self.upload(), "dpi": 72},
            )
        self.assertEqual(response.status_code, 500)
        payload = json.loads(response.content)
        self.assertEqual(payload["error_code"], "CONVERSION_FAILED")
        self.assertIn("damaged page tree", payload["msg"])
        self.assertEqual(payload["page_number"], 1)
        self.assertNotIn("timeout_limit", payload)

    def test_budget_clamp_reports_the_budget(self):
        """Does the budget, not the clamped page limit, get named?

        The pdftoppm call is bounded by min(page_timeout, remaining).
        When the budget is the smaller of the two, the failure must
        name the budget: naming the clamp would send the caller to
        raise page_timeout, which changes nothing.
        """
        with patch(
            "doctor.lib.bitonal.subprocess.run",
            side_effect=subprocess.TimeoutExpired(["pdftoppm"], 1),
        ):
            response = Client().post(
                reverse("convert-pdf-bitonal"),
                data={"file": self.upload(), "dpi": 72, "total_timeout": 1},
            )
        self.assertEqual(response.status_code, 500)
        payload = json.loads(response.content)
        self.assertEqual(payload["error_code"], "CONVERSION_TIMEOUT")
        self.assertEqual(payload["timeout_limit"], "total")
        self.assertIn("budget", payload["msg"])
        self.assertNotIn("timed out after", payload["msg"])
        self.assertEqual(payload["page_number"], 1)

    def test_request_total_timeout_stops_the_loop(self):
        """Does total_timeout in the request stop a later page?"""

        def slow_page(input_path, page_number, dpi, timeout=None):
            time.sleep(1.1)
            return Image.new("L", (612, 792), 255)

        with patch(
            "doctor.lib.bitonal.rasterize_page_to_gray",
            side_effect=slow_page,
        ):
            response = Client().post(
                reverse("convert-pdf-bitonal"),
                data={"file": self.upload(), "dpi": 72, "total_timeout": 1},
            )
        self.assertEqual(response.status_code, 500)
        payload = json.loads(response.content)
        self.assertEqual(payload["error_code"], "CONVERSION_TIMEOUT")
        self.assertIn("budget", payload["msg"])
        self.assertEqual(payload["page_number"], 2)
        self.assertEqual(payload["pages_completed"], 1)

    def test_timeout_above_the_ceiling_is_rejected(self):
        """Is an over-ceiling page_timeout a validation failure?"""
        from django.test import override_settings

        with override_settings(DOCTOR_BITONAL_PAGE_TIMEOUT_MAX_SECONDS=200):
            response = Client().post(
                reverse("convert-pdf-bitonal"),
                data={
                    "file": self.upload(),
                    "dpi": 72,
                    "page_timeout": 201,
                },
            )
        self.assertEqual(response.status_code, 400)
        payload = json.loads(response.content)
        self.assertEqual(payload["error_code"], "VALIDATION_FAILED")
        self.assertIn("page_timeout", payload["msg"])

    def test_total_timeout_above_the_ceiling_is_rejected(self):
        """Is an over-ceiling total_timeout a validation failure?"""
        from django.test import override_settings

        with override_settings(DOCTOR_BITONAL_TIMEOUT_SECONDS=1800):
            response = Client().post(
                reverse("convert-pdf-bitonal"),
                data={
                    "file": self.upload(),
                    "dpi": 72,
                    "total_timeout": 1801,
                },
            )
        self.assertEqual(response.status_code, 400)
        payload = json.loads(response.content)
        self.assertEqual(payload["error_code"], "VALIDATION_FAILED")
        self.assertIn("total_timeout", payload["msg"])

    def test_rejected_request_skips_the_upload_hash(self):
        """Does a rejected request avoid copying the whole upload?"""
        with patch("doctor.forms.hashlib.sha256") as digest:
            response = Client().post(
                reverse("convert-pdf-bitonal"),
                data={"file": self.upload(), "dpi": 9999},
            )
        self.assertEqual(response.status_code, 400)
        digest.assert_not_called()

    def test_conversion_budget_exhausted(self):
        """Does an exhausted whole-conversion budget stop the loop?"""
        from django.test import override_settings

        with override_settings(DOCTOR_BITONAL_TIMEOUT_SECONDS=0):
            response = Client().post(
                reverse("convert-pdf-bitonal"),
                data={"file": self.upload(), "dpi": 72},
            )
        self.assertEqual(response.status_code, 500)
        payload = json.loads(response.content)
        self.assertEqual(payload["error_code"], "CONVERSION_TIMEOUT")
        self.assertIn("budget", payload["msg"])
        self.assertEqual(payload["page_number"], 1)
        self.assertEqual(payload["pages_completed"], 0)

    def test_unexpected_error_returns_documented_json(self):
        """Does a non-BitonalError produce the JSON shape, not HTML?"""
        with patch(
            "doctor.views.convert_pdf_to_bitonal",
            side_effect=RuntimeError("pikepdf exploded"),
        ):
            response = Client().post(
                reverse("convert-pdf-bitonal"),
                data={"file": self.upload(), "dpi": 72},
            )
        self.assertEqual(response.status_code, 500)
        payload = json.loads(response.content)
        self.assertFalse(payload["success"])
        self.assertEqual(payload["error_code"], "INTERNAL_ERROR")

    def test_geometry_mismatch_error_code(self):
        """Does a MediaBox drift report PAGE_GEOMETRY_MISMATCH?"""
        from doctor.lib import bitonal
        from doctor.lib.bitonal import BitonalError, convert_pdf_to_bitonal

        real_add = bitonal.add_bitonal_page

        def skewed_add(pdf, g4, size, box, rotation):
            x0, y0, x1, y1 = box
            real_add(pdf, g4, size, (x0, y0, x1 + 5, y1), rotation)

        with (
            tempfile.NamedTemporaryFile(suffix=".pdf") as output,
            patch(
                "doctor.lib.bitonal.add_bitonal_page", side_effect=skewed_add
            ),
            self.assertRaises(BitonalError) as ctx,
        ):
            convert_pdf_to_bitonal(
                f"{asset_path}/{self.fixture}",
                output.name,
                dpi=72,
                threshold=128,
                first_page=1,
                last_page=1,
            )
        self.assertEqual(ctx.exception.error_code, "PAGE_GEOMETRY_MISMATCH")

    def _download_capped(self, omit_content_length: bool):
        """Run a presigned-GET conversion against a tiny download cap."""
        from django.test import override_settings

        with open(f"{asset_path}/{self.fixture}", "rb") as f:
            server = StubS3Server(f.read())
        server.omit_get_content_length = omit_content_length
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            port = server.server_address[1]
            with override_settings(
                DOCTOR_EGRESS_ALLOWED_HOSTS=[],
                DOCTOR_BITONAL_MAX_DOWNLOAD_BYTES=1000,
            ):
                response = Client().post(
                    reverse("convert-pdf-bitonal"),
                    data={
                        "input_url": f"http://127.0.0.1:{port}/in/shard.pdf",
                        "output_url": f"http://127.0.0.1:{port}/out/shard.pdf",
                    },
                )
            self.assertEqual(response.status_code, 400)
            payload = json.loads(response.content)
            self.assertFalse(payload["success"])
            self.assertEqual(payload["error_code"], "INPUT_TOO_LARGE")
            self.assertEqual(
                server.get_count, 1, msg="an oversized input must not retry"
            )
            self.assertEqual(server.put_count, 0)
        finally:
            server.shutdown()
            server.server_close()
            thread.join(timeout=5)

    def test_input_too_large_content_length(self):
        """Is an oversized Content-Length rejected before downloading?"""
        self._download_capped(omit_content_length=False)

    def test_input_too_large_while_streaming(self):
        """Is an oversized body without Content-Length still caught?"""
        self._download_capped(omit_content_length=True)


class TestFailedValidations(unittest.TestCase):
    def test_for_400s(self):
        """Test validation for missing audio file"""
        response = requests.post(
            "http://doctor:5050/utils/audio/duration/",
        )
        self.assertEqual(response.status_code, 400, msg="Wrong validation")

    def test_pdf_400s(self):
        """Test validation for missing PDF file"""
        response = requests.post(
            "http://doctor:5050/extract/doc/text/",
        )
        self.assertEqual(
            "Failed validation",
            response.text,
            msg="Wrong validation error",
        )
        self.assertEqual(response.status_code, 400, msg="Wrong validation")

    def test_pdf_400_mime(self):
        """Test return 400 on missing file for mime extraction"""
        response = requests.post(
            "http://doctor:5050/utils/mime-type/",
            params={"mime": True},
        )
        self.assertEqual(response.status_code, 400, msg="Wrong validation")


class TestRecapWhitespaceInsertions(unittest.TestCase):
    """Test our whitespace insertion code"""

    def test_insert_whitespace_new_line(self):
        content = "foo"
        word = {
            "line_num": 2,
            "par_num": 1,
            "left": 50,
            "top": 200,
            "width": 10,
            "height": 20,
        }
        prev = {
            "line_num": 1,
            "par_num": 1,
            "left": 10,
            "top": 100,
            "width": 30,
            "height": 20,
        }
        result = insert_whitespace(content, word, prev, 25, 0)
        self.assertEqual(result, "foo\n  ")

    def test_insert_whitespace_new_paragraph(self):
        content = "foo"
        word = {
            "line_num": 1,
            "par_num": 2,
            "left": 50,
            "top": 200,
            "width": 10,
            "height": 20,
        }
        prev = {
            "line_num": 2,
            "par_num": 1,
            "left": 10,
            "top": 100,
            "width": 30,
            "height": 20,
        }
        result = insert_whitespace(content, word, prev, 25, 0)
        self.assertEqual(result, "foo\n  ")

    def test_insert_whitespace_vertical_gap(self):
        content = "foo"
        word = {
            "line_num": 2,
            "par_num": 1,
            "left": 50,
            "top": 300,
            "width": 10,
            "height": 20,
        }
        prev = {
            "line_num": 1,
            "par_num": 1,
            "left": 10,
            "top": 100,
            "width": 30,
            "height": 20,
        }
        result = insert_whitespace(content, word, prev, 25, 0)
        self.assertEqual(result, "foo\n\n  ")

    def test_insert_whitespace_indents_by_char_width(self):
        """Is the first word of a line indented in characters of the page?"""
        content = "foo"
        word = {
            "line_num": 2,
            "par_num": 1,
            "left": 150,
            "top": 200,
            "width": 10,
            "height": 20,
        }
        prev = {
            "line_num": 1,
            "par_num": 1,
            "left": 10,
            "top": 100,
            "width": 30,
            "height": 20,
        }
        self.assertEqual(
            insert_whitespace(content, word, prev, 30, 0), "foo\n     "
        )
        self.assertEqual(
            insert_whitespace(content, word, prev, 50, 0), "foo\n   "
        )

    def test_insert_whitespace_column_gap(self):
        """Is a column gap padded out, less the space get_word left?"""
        content = "foo "
        word = {
            "line_num": 1,
            "par_num": 1,
            "left": 200,
            "top": 100,
            "width": 10,
            "height": 20,
        }
        prev = {
            "line_num": 1,
            "par_num": 1,
            "left": 10,
            "top": 100,
            "width": 30,
            "height": 20,
        }
        result = insert_whitespace(content, word, prev, 25, 6)
        self.assertEqual(result, "foo      ")

    def test_insert_whitespace_word_space(self):
        """Does a word space add nothing to the space get_word left?"""
        content = "foo "
        word = {
            "line_num": 1,
            "par_num": 1,
            "left": 200,
            "top": 100,
            "width": 10,
            "height": 20,
        }
        prev = {
            "line_num": 1,
            "par_num": 1,
            "left": 10,
            "top": 100,
            "width": 30,
            "height": 20,
        }
        result = insert_whitespace(content, word, prev, 25, 0)
        self.assertEqual(result, "foo ")


class TestRecapColumnGaps(unittest.TestCase):
    """Test how the gaps on an OCR'd line are told apart"""

    @staticmethod
    def make_line(lefts: list[int], width: int = 100) -> list[dict]:
        return [
            {
                "line_num": 1,
                "par_num": 1,
                "left": left,
                "width": width,
                "top": 0,
                "height": 20,
                "conf": 95.0,
                "text": "word",
            }
            for left in lefts
        ]

    def test_word_spaces_are_not_columns(self):
        """Are gaps of about a character left as word spaces?"""
        line = self.make_line([0, 130, 260, 390])
        self.assertEqual(column_gaps(line, 25), [0, 0, 0])

    def test_justified_line_collapses(self):
        """Do the gaps of a justified line, all stretched alike, collapse?"""
        line = self.make_line([0, 165, 330, 495, 660])
        self.assertEqual(column_gaps(line, 25), [0, 0, 0, 0])

    def test_caption_column_is_kept(self):
        """Is a caption's separator, far out from its line, kept in place?"""
        line = self.make_line([0, 130, 260, 390, 740])
        self.assertEqual(column_gaps(line, 25), [0, 0, 0, 10])

    def test_short_line_uses_width_alone(self):
        """With too few gaps to compare, does the width alone decide?"""
        line = self.make_line([0, 350, 480])
        self.assertEqual(column_gaps(line, 25), [10, 0])

    def test_char_width_measured_from_confident_words(self):
        words = [
            {"width": 174, "text": "UNITED", "conf": 96.0},
            {"width": 145, "text": "STATE", "conf": 95.0},
            {"width": 1000, "text": "||", "conf": 10.0},
            {"width": 500, "text": "garbage", "conf": 20.0},
        ]
        self.assertEqual(estimate_char_width(words), 29.0)

    def test_char_width_defaults_without_confident_words(self):
        words = [{"width": 10, "text": "a", "conf": 95.0}]
        self.assertEqual(estimate_char_width(words), 30.0)

    def test_split_lines(self):
        words = [
            {"line_num": 1, "par_num": 1},
            {"line_num": 1, "par_num": 1},
            {"line_num": 2, "par_num": 1},
            {"line_num": 1, "par_num": 2},
        ]
        self.assertEqual([len(line) for line in split_lines(words)], [2, 1, 1])


class OCRSlicingTests(unittest.IsolatedAsyncioTestCase):
    """OCR runs over fixed-size page slices.

    A 900-page scanned record rasterized and OCRed in one pass took the
    pod over its memory limit; slicing bounds ghostscript, tesseract and
    /tmp to one slice at a time. These tests build a small scanned-style
    PDF (one image per page carrying a marker word) and force several
    slices with a low DOCTOR_OCR_PAGES_PER_SLICE.
    """

    markers = ["ALPHA", "BRAVO", "CHARLIE", "DELTA", "ECHO"]

    @classmethod
    def setUpClass(cls):
        cls.tmpdir = tempfile.TemporaryDirectory()
        cls.pdf_path = os.path.join(cls.tmpdir.name, "scan.pdf")
        font = ImageFont.load_default(size=48)
        pages = []
        for marker in cls.markers:
            # A letter page at 150 DPI, white with one line of text.
            page = Image.new("L", (1275, 1650), 255)
            ImageDraw.Draw(page).text(
                (200, 300), f"Page {marker} of the record", fill=0, font=font
            )
            pages.append(page)
        pages[0].save(
            cls.pdf_path,
            save_all=True,
            append_images=pages[1:],
            resolution=150,
        )

    @classmethod
    def tearDownClass(cls):
        cls.tmpdir.cleanup()

    @staticmethod
    def leftover_tiffs():
        return set(
            glob.glob(os.path.join(tempfile.gettempdir(), "ocr_*.tiff"))
        )

    async def test_rasterize_page_range(self):
        """Does a page range render exactly those pages, and no range all?"""
        with NamedTemporaryFile(suffix=".tiff") as tiff:
            _, stderr, returncode = await tasks.rasterize_pdf(
                self.pdf_path, tiff.name, 2, 4
            )
            self.assertEqual(returncode, 0, msg=stderr)
            with Image.open(tiff.name) as rendered:
                self.assertEqual(rendered.n_frames, 3)

        with NamedTemporaryFile(suffix=".tiff") as tiff:
            _, stderr, returncode = await tasks.rasterize_pdf(
                self.pdf_path, tiff.name
            )
            self.assertEqual(returncode, 0, msg=stderr)
            with Image.open(tiff.name) as rendered:
                self.assertEqual(rendered.n_frames, len(self.markers))

    async def test_sliced_ocr_matches_single_pass(self):
        """Do three slices produce the same text as one pass?"""
        before = self.leftover_tiffs()
        # Five pages in slices of two: 1-2, 3-4, 5.
        with override_settings(DOCTOR_OCR_PAGES_PER_SLICE=2):
            success, sliced = await tasks.extract_by_ocr(self.pdf_path)
        self.assertTrue(success)
        for marker in (self.markers[0], self.markers[2], self.markers[-1]):
            self.assertIn(marker, sliced, msg=sliced)
        self.assertEqual(
            sliced.count(tasks.OCR_PAGE_SEPARATOR),
            len(self.markers) - 1,
            msg="one separator between each pair of pages, none trailing",
        )

        with override_settings(DOCTOR_OCR_PAGES_PER_SLICE=100):
            success, single = await tasks.extract_by_ocr(self.pdf_path)
        self.assertTrue(success)
        self.assertEqual(sliced, single)
        self.assertEqual(self.leftover_tiffs(), before)

    async def test_failed_slice_fails_the_document(self):
        """Does a ghostscript failure mid-document fail cleanly?

        The failure must surface as the usual (False, message) result
        without OCRing the remaining slices, and the failed slice's TIFF
        must not be left behind in the temp dir.
        """
        before = self.leftover_tiffs()
        real_rasterize = tasks.rasterize_pdf
        calls = []

        async def flaky_rasterize(path, destination, first=None, last=None):
            calls.append((first, last))
            if first == 3:
                return b"", b"Unrecoverable error", 1
            return await real_rasterize(path, destination, first, last)

        with (
            override_settings(DOCTOR_OCR_PAGES_PER_SLICE=2),
            patch("doctor.tasks.rasterize_pdf", side_effect=flaky_rasterize),
            patch(
                "doctor.tasks.convert_file_to_txt",
                wraps=tasks.convert_file_to_txt,
            ) as tesseract,
        ):
            success, text = await tasks.extract_by_ocr(self.pdf_path)
        self.assertFalse(success)
        self.assertEqual(text, tasks.OCR_FAIL_MSG)
        self.assertEqual(calls, [(1, 2), (3, 4)])
        self.assertEqual(tesseract.call_count, 1)
        self.assertEqual(self.leftover_tiffs(), before)

    async def test_failed_tesseract_slice_fails_the_document(self):
        """Does a tesseract crash on one slice fail the whole document?

        A killed tesseract leaves empty stdout and a nonzero exit code.
        That must not be taken as a slice of blank pages, which would
        leave a silent gap in the middle of the text.
        """
        before = self.leftover_tiffs()
        real_tesseract = tasks.convert_file_to_txt
        calls = []

        async def killed_tesseract(path):
            calls.append(path)
            if len(calls) == 2:
                return "", "Killed", -9
            return await real_tesseract(path)

        with (
            override_settings(DOCTOR_OCR_PAGES_PER_SLICE=2),
            patch(
                "doctor.tasks.convert_file_to_txt",
                side_effect=killed_tesseract,
            ),
            patch(
                "doctor.tasks.rasterize_pdf", wraps=tasks.rasterize_pdf
            ) as ghostscript,
        ):
            success, text = await tasks.extract_by_ocr(self.pdf_path)
        self.assertFalse(success)
        self.assertEqual(text, tasks.OCR_FAIL_MSG)
        self.assertEqual(len(calls), 2)
        self.assertEqual(ghostscript.call_count, 2)
        self.assertEqual(self.leftover_tiffs(), before)

    async def test_given_page_count_is_not_recomputed(self):
        """Does a caller-supplied page count skip the pypdf parse?"""
        with (
            override_settings(DOCTOR_OCR_PAGES_PER_SLICE=2),
            patch("doctor.tasks.get_page_count") as count,
        ):
            success, text = await tasks.extract_by_ocr(
                self.pdf_path, page_count=len(self.markers)
            )
        self.assertTrue(success)
        count.assert_not_called()
        for marker in self.markers:
            self.assertIn(marker, text)

    async def test_last_slice_is_open_ended(self):
        """Is the final slice rendered to the end of the file, not the count?

        pypdf's count only sets the slice boundaries. The last slice gets
        no last page, so ghostscript renders every page it finds there.
        """
        calls = []
        real_rasterize = tasks.rasterize_pdf

        async def spy(path, destination, first=None, last=None):
            calls.append((first, last))
            return await real_rasterize(path, destination, first, last)

        with (
            override_settings(DOCTOR_OCR_PAGES_PER_SLICE=2),
            patch("doctor.tasks.rasterize_pdf", side_effect=spy),
        ):
            success, text = await tasks.extract_by_ocr(self.pdf_path)
        self.assertTrue(success)
        self.assertEqual(calls, [(1, 2), (3, 4), (5, None)])
        self.assertEqual(text.count(tasks.OCR_PAGE_SEPARATOR), 4)

    async def test_page_count_disagreement_loses_no_pages(self):
        """Does a wrong pypdf page count still OCR every page exactly once?

        A damaged page tree can make pypdf return a count that differs from
        what ghostscript renders. An undercount must not drop the trailing
        pages, and an overcount must not append empty slices.
        """
        with override_settings(DOCTOR_OCR_PAGES_PER_SLICE=100):
            success, single = await tasks.extract_by_ocr(self.pdf_path)
        self.assertTrue(success)
        for marker in self.markers:
            self.assertIn(marker, single)

        before = self.leftover_tiffs()
        for wrong_count in (3, 4, 6, 20):
            with (
                self.subTest(pypdf_count=wrong_count),
                override_settings(DOCTOR_OCR_PAGES_PER_SLICE=2),
                patch("doctor.tasks.get_page_count", return_value=wrong_count),
            ):
                success, sliced = await tasks.extract_by_ocr(self.pdf_path)
                self.assertTrue(success)
                self.assertEqual(sliced, single)
        self.assertEqual(self.leftover_tiffs(), before)


class TestOCRConfidenceTests(unittest.TestCase):
    """Test our OCR confidence checking functions."""

    def test_confidence_zero(self):
        word_dict = {"text": "foo", "conf": 0, "left": 10, "width": 30}
        result = get_word(word_dict, 612, True)
        self.assertEqual(result, "    ")

    def test_confidence_low_and_in_margin(self):
        word_dict = {"text": "foo", "conf": 30, "left": 5, "width": 20}
        result = get_word(word_dict, 612, True)
        self.assertEqual(result, "    ")

    def test_confidence_below_threshold_short_word(self):
        word_dict = {"text": "foo", "conf": 3, "left": 200, "width": 20}
        result = get_word(word_dict, 612, True)
        self.assertEqual(result, "□□□ ")

    def test_confidence_below_threshold_long_word(self):
        word_dict = {
            "text": "foobarbazfoobarbazfoobar",
            "conf": 3,
            "left": 200,
            "width": 200,
        }
        result = get_word(word_dict, 612, True)
        self.assertEqual(result, "□□□□□□□□□□□□□□□□□□□□□□□□ ")

    def test_confidence_below_threshold_in_right_margin(self):
        word_dict = {"text": "foo", "conf": 30, "left": 580, "width": 10}
        result = get_word(word_dict, 612, True)
        self.assertEqual(result, "□□□ ")

    def test_valid_word_high_confidence(self):
        word_dict = {"text": "foo", "conf": 90, "left": 50, "width": 20}
        result = get_word(word_dict, 612, True)
        self.assertEqual(result, "foo ")

    def test_word_on_left_edge(self):
        word_dict = {"text": "foo", "conf": 50, "left": 0, "width": 20}
        result = get_word(word_dict, 612, True)
        self.assertEqual(result, "    ")


class TestWhiteSpaceRemoval(unittest.TestCase):
    def test_left_shift(self):
        """Can we properly shift our text left?"""
        document = """
        foo
    bar
    foo
    bar"""
        expected_result = """    foo
bar
foo
bar"""
        result = remove_excess_whitespace(document)
        self.assertEqual(result, expected_result)

    def test_left_shift_when_artifact_exists(self):
        """Shift left once"""
        document = """
        foo
    bar
 |  foo
    bar"""
        expected_result = """       foo
   bar
|  foo
   bar"""
        result = remove_excess_whitespace(document)
        self.assertEqual(result, expected_result)


class TestCleanupContent(unittest.TestCase):
    def setUp(self):
        # Patch the functions before each test method
        patcher1 = patch(
            "doctor.lib.text_extraction.adjust_caption_lines",
            side_effect=lambda x: x,
        )
        patcher2 = patch(
            "doctor.lib.text_extraction.remove_excess_whitespace",
            side_effect=lambda x: x,
        )
        self.mock_adjust = patcher1.start()
        self.mock_remove_whitespace = patcher2.start()
        self.addCleanup(patcher1.stop)
        self.addCleanup(patcher2.stop)

    def test_remove_floating_pipes(self):
        """Can we remove a pipe"""
        content = "This is a test line     | \nAnother line"
        expected_result = "This is a test line\nAnother line\n"
        result = cleanup_content(content, 2)
        self.assertEqual(result, expected_result)

    def test_remove_floating_artifacts_right_side(self):
        """Can we remove an artifact on the far right"""
        content = "This is a test line          e \nAnother line"
        expected_result = "This is a test line\nAnother line\n"
        result = cleanup_content(content, 2)
        self.assertEqual(result, expected_result)

    def test_remove_floating_pipes_and_artifacts(self):
        """Test to remove just the period"""
        content = "This is a test line     | and the content continues\nThis is another test line              e \nFinal line"
        expected_result = "This is a test line     | and the content continues\nThis is another test line\nFinal line\n"
        result = cleanup_content(content, 2)
        self.assertEqual(result, expected_result)

    def test_no_floating_pipes_or_artifacts(self):
        """Test that no floating pipes are an issue"""
        content = (
            "This is a test line                     JW-6\nAnother line\n"
        )
        expected_result = (
            "This is a test line                     JW-6\nAnother line\n\n"
        )
        result = cleanup_content(content, 2)
        self.assertEqual(result, expected_result)

    def test_adjust_caption(self):
        """Test if we can align the caption correctly"""
        content = """             10
                 LESLIE MASSEY,                    )  Case No.:  2:16-cv-05001 GJS
                                                       )
                                 oe                    )  PROPOSED} ORDER AWARDING
             12               Plaintiff,                    )   EQUAL ACCESS TO JUSTICE ACT
                                                )    ATTORNEY FEES AND EXPENSES
             13         VS.                              )  PURSUANT TO 28 U.S.C. § 2412(d)
                 NANCY A. BERRYHILL, Acting      )  AND COSTS PURSUANT TO 28
             14 || Commissioner of Social Security,       )  U.S.C. §  1920
             15               Defendant                 )
             16                                         ) """

        expected_result = """             10
                 LESLIE MASSEY,                             )  Case No.:  2:16-cv-05001 GJS
                                                            )
                                 oe                         )  PROPOSED} ORDER AWARDING
             12               Plaintiff,                    )   EQUAL ACCESS TO JUSTICE ACT
                                                            )    ATTORNEY FEES AND EXPENSES
             13         VS.                                 )  PURSUANT TO 28 U.S.C. § 2412(d)
                 NANCY A. BERRYHILL, Acting                 )  AND COSTS PURSUANT TO 28
             14 || Commissioner of Social Security,         )  U.S.C. §  1920
             15               Defendant                     )
             16                                             ) """
        content = adjust_caption_lines(content)
        self.assertEqual(expected_result, content)


if __name__ == "__main__":
    unittest.main()


class StructuredOpinionTests(unittest.TestCase):
    """Tests for centralia-backed structured opinion extraction.

    Run in-process with the test client so the suite does not depend on
    the containerized service being up.
    """

    def _post(self, filename="ca1-opinion.pdf", **extra):
        with open(f"{asset_path}/{filename}", "rb") as f:
            data = {
                "file": SimpleUploadedFile(filename, f.read()),
                **extra,
            }
            return Client().post(
                reverse("extract-structured-opinion"), data=data
            )

    def test_structured_extraction(self):
        """Does a digital ca1 PDF come back as a correctly parsed document?

        The assertions check real extracted content, not just that the
        keys are present: this is what proves centralia actually read
        the PDF rather than returning an empty-but-well-shaped payload.
        """
        response = self._post(court_id="ca1")
        self.assertEqual(response.status_code, 200)
        payload = json.loads(response.content)
        self.assertTrue(payload["success"])
        self.assertEqual(payload["status"], "valid")
        self.assertEqual(payload["court_id"], "ca1")

        # Case-level criteria, read off the cover page.
        cluster = payload["cluster"]
        self.assertEqual(
            cluster["case_name"],
            "DEMAN KIM v. TODD BLANCHE,* Acting Attorney General",
        )
        self.assertEqual(
            cluster["court"],
            "United States Court of Appeals For the First Circuit",
        )
        self.assertEqual(cluster["docket_number"], "No. 24-2042")
        self.assertEqual(cluster["date_filed"], "July 30, 2026")
        self.assertEqual(cluster["date_filed_iso"], "2026-07-30")
        self.assertEqual(cluster["n_pages"], 12)
        self.assertEqual(cluster["panel"], ["Aframe", "Lipez", "Dunlap"])
        self.assertEqual(
            cluster["parties"],
            ["DEMAN KIM", "TODD BLANCHE,* Acting Attorney General"],
        )
        self.assertEqual(
            cluster["lower_court"],
            "PETITION FOR REVIEW OF AN ORDER OF THE BOARD OF "
            "IMMIGRATION APPEALS",
        )
        self.assertTrue(cluster["attorneys"].startswith("Randy Olen"))

        # One entry per writing, each with its own author and body text.
        self.assertEqual(len(payload["opinions"]), 1)
        opinion = payload["opinions"][0]
        self.assertEqual(opinion["order"], 1)
        self.assertEqual(opinion["type"], "majority")
        self.assertEqual(opinion["author"], "AFRAME, Circuit Judge.")
        self.assertEqual(opinion["author_name"], "AFRAME")
        self.assertEqual(opinion["author_title"], "Circuit Judge")
        self.assertTrue(
            opinion["text"].startswith(
                "Deman Kim petitions from the Board of Immigration Appeals'"
            ),
            msg=opinion["text"][:120],
        )
        self.assertIn("requiring vacatur under Rule 11.", opinion["text"])

        # Footnotes are labeled and attached to their writing, and their
        # text is already inside opinion["text"] -- callers do not
        # stitch it back in.
        self.assertEqual(
            [f["label"] for f in opinion["footnotes"]], ["1", "2", "3"]
        )
        self.assertTrue(
            opinion["footnotes"][0]["text"].startswith(
                '"Sua sponte" typically describes a situation'
            )
        )
        self.assertIn(opinion["footnotes"][0]["text"][:40], opinion["text"])

        # The headmatter carries its own notes, separate from the body's.
        headnotes = payload["headmatter"]["footnotes"]
        self.assertEqual([f["label"] for f in headnotes], ["*"])
        self.assertIn(
            "automatically substituted for former Attorney General",
            headnotes[0]["text"],
        )
        self.assertEqual(payload["diagnostics"]["footnote_count"], 4)

        # Nothing went unaccounted for: no unplaced content, no warnings.
        diagnostics = payload["diagnostics"]
        self.assertEqual(diagnostics["rollout"], "released")
        self.assertEqual(diagnostics["residual_content"], 0)
        self.assertEqual(diagnostics["headmatter_untinted"], 0)
        self.assertEqual(diagnostics["unbylined_opinions"], 0)
        self.assertEqual(diagnostics["warnings"], [])

        # The renderings CL consumes instead of a flat pdftotext string.
        self.assertIn(
            "United States Court of Appeals", payload["headmatter"]["text"]
        )
        self.assertIn(
            "<docketnumber>No. 24-2042</docketnumber>", payload["casebody"]
        )
        self.assertIn("<parties>DEMAN KIM</parties>", payload["casebody"])
        self.assertTrue(payload["html"].startswith("<div class="))

    def test_unknown_court(self):
        """Does an unregistered court id fail loudly rather than read worse?"""
        response = self._post(court_id="notacourt")
        self.assertEqual(response.status_code, 400)
        payload = json.loads(response.content)
        self.assertFalse(payload["success"])
        self.assertEqual(payload["error_code"], "UNKNOWN_COURT")

    def test_court_not_released(self):
        """Is a held-back court refused unless allow_pending is set?

        The court is read off centralia's HELD_BACK rather than named
        here: courts graduate to released as centralia is ported, and a
        hardcoded id silently turns this into a test of the happy path.
        """
        if not centralia.HELD_BACK:
            self.skipTest("centralia is holding no courts back")
        court_id = sorted(centralia.HELD_BACK)[0]

        response = self._post(court_id=court_id)
        self.assertEqual(response.status_code, 400)
        self.assertEqual(
            json.loads(response.content)["error_code"], "COURT_NOT_RELEASED"
        )

        response = self._post(court_id=court_id, allow_pending="true")
        self.assertEqual(response.status_code, 200)
        payload = json.loads(response.content)
        self.assertTrue(payload["success"])
        self.assertEqual(payload["diagnostics"]["rollout"], "pending")

    def test_court_id_required(self):
        """Is the court id required rather than sniffed?"""
        response = self._post()
        self.assertEqual(response.status_code, 400)
        payload = json.loads(response.content)
        self.assertEqual(payload["error_code"], "VALIDATION_FAILED")
        self.assertIn("court_id", payload["msg"])
