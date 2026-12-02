import base64
import inspect
import threading
from unittest.mock import patch

import cv2
import numpy as np
from django.test import SimpleTestCase

from core.admin import FaceProfileAdmin
from core.views_smart_room import (
    FACE_MAX_BASE64_CHARS,
    _FACE_MODELS,
    _face_detect,
    _face_detect_with_quality,
    _face_image_from_base64,
    _face_input_quality,
    _face_load_models,
    face_id_dang_ky,
    face_id_xac_thuc,
)


def checkerboard(width=640, height=480):
    values = (np.indices((height, width)).sum(axis=0) % 2 * 100 + 80).astype(
        np.uint8
    )
    return np.repeat(values[:, :, None], 3, axis=2)


def data_url(image, extension=".jpg", mime="image/jpeg"):
    ok, encoded = cv2.imencode(extension, image)
    if not ok:
        raise AssertionError("Unable to encode test image")
    payload = base64.b64encode(encoded.tobytes()).decode("ascii")
    return f"data:{mime};base64,{payload}"


class FaceImageBoundaryTests(SimpleTestCase):
    def test_valid_jpeg_and_png_decode_within_bounds(self):
        image = checkerboard()
        for extension, mime in ((".jpg", "image/jpeg"), (".png", "image/png")):
            with self.subTest(extension=extension):
                decoded = _face_image_from_base64(
                    data_url(image, extension=extension, mime=mime)
                )
                self.assertEqual(decoded.shape, image.shape)

    def test_oversize_invalid_base64_mime_and_format_fail_closed(self):
        self.assertIsNone(_face_image_from_base64("A" * (FACE_MAX_BASE64_CHARS + 1)))
        self.assertIsNone(_face_image_from_base64("data:image/jpeg;base64,%%%"))
        self.assertIsNone(
            _face_image_from_base64(
                "data:image/gif;base64," + base64.b64encode(b"GIF89a").decode()
            )
        )
        self.assertIsNone(
            _face_image_from_base64(
                "data:image/jpeg;base64," + base64.b64encode(b"not-jpeg").decode()
            )
        )

    @patch("core.views_smart_room.FACE_MAX_PIXELS", 100)
    def test_pixel_limit_is_checked_after_decode(self):
        self.assertIsNone(_face_image_from_base64(data_url(checkerboard(20, 20))))


class FaceQualityGateTests(SimpleTestCase):
    def test_good_input_reports_brightness_and_sharpness(self):
        quality = _face_input_quality(checkerboard())
        self.assertGreaterEqual(quality["brightness"], 45)
        self.assertGreaterEqual(quality["sharpness"], 35)

    def test_low_resolution_dark_bright_and_blur_are_rejected(self):
        cases = (
            np.full((100, 100, 3), 128, np.uint8),
            np.zeros((480, 640, 3), np.uint8),
            np.full((480, 640, 3), 255, np.uint8),
            np.full((480, 640, 3), 128, np.uint8),
        )
        for image in cases:
            with self.subTest(mean=float(image.mean())):
                with self.assertRaises(ValueError):
                    _face_input_quality(image)

    def test_detector_rejects_multiple_faces(self):
        detector = type("Detector", (), {
            "setInputSize": lambda self, size: None,
            "detect": lambda self, image: (
                None, np.ones((2, 15), dtype=np.float32)
            ),
        })()
        with self.assertRaisesRegex(ValueError, "nhiều khuôn mặt"):
            _face_detect(checkerboard(), detector)

    def test_face_size_and_landmarks_are_validated(self):
        quality = _face_input_quality(checkerboard())
        detector = type("Detector", (), {
            "setInputSize": lambda self, size: None,
            "detect": lambda self, image: (
                None,
                np.array([[
                    10, 10, 20, 20,
                    11, 11, 18, 11, 15, 14, 12, 18, 18, 18, 0.9,
                ]], dtype=np.float32),
            ),
        })()
        with self.assertRaisesRegex(ValueError, "quá xa"):
            _face_detect_with_quality(checkerboard(), detector, quality)


class FaceModelCacheTests(SimpleTestCase):
    def tearDown(self):
        if hasattr(_FACE_MODELS, "pair"):
            delattr(_FACE_MODELS, "pair")

    @patch("core.views_smart_room.os.path.exists", return_value=True)
    @patch("core.views_smart_room.cv2.FaceRecognizerSF.create")
    @patch("core.views_smart_room.cv2.FaceDetectorYN.create")
    def test_models_are_cached_per_thread_not_shared_mutably(
        self, create_detector, create_recognizer, exists,
    ):
        create_detector.side_effect = lambda *args: object()
        create_recognizer.side_effect = lambda *args: object()
        first = _face_load_models()
        self.assertIs(first, _face_load_models())
        child_result = []

        def load_in_child():
            child_result.append(_face_load_models())

        thread = threading.Thread(target=load_in_child)
        thread.start()
        thread.join()
        self.assertIsNot(first, child_result[0])
        self.assertEqual(create_detector.call_count, 2)
        self.assertEqual(create_recognizer.call_count, 2)


class FaceSecuritySourceContractTests(SimpleTestCase):
    def test_enrollment_inference_precedes_write_transaction(self):
        source = inspect.getsource(face_id_dang_ky)
        self.assertLess(
            source.index("prepared = _face_prepare_frame(image_data)"),
            source.index("with transaction.atomic():"),
        )

    def test_final_decision_rechecks_locked_permission(self):
        source = inspect.getsource(face_id_xac_thuc)
        self.assertIn("@transaction.atomic", source)
        self.assertIn("QuyenRaVao.objects.select_for_update()", source)
        self.assertIn("_quyen_co_hop_dong_hien_tai(locked)", source)

    def test_generic_admin_hides_raw_biometrics(self):
        self.assertIn("face_encoding", FaceProfileAdmin.exclude)
        self.assertIn("anh_dai_dien", FaceProfileAdmin.exclude)

    def test_terminal_labels_similarity_and_liveness_limit_honestly(self):
        from pathlib import Path
        from django.conf import settings

        root = Path(settings.BASE_DIR)
        script = (root / "static/js/smart_room_p6h.js").read_text(encoding="utf-8")
        template = (root / "templates/core/xac_thuc_face_id.html").read_text(
            encoding="utf-8"
        )
        self.assertIn("Cosine similarity (không phải xác suất)", script)
        self.assertIn("chưa có liveness/anti-spoof đã kiểm chứng", template)
