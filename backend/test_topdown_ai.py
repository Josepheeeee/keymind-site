"""纯离线验证图像编辑请求、提示词和四道质检。"""

import base64
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import httpx
from PIL import Image, ImageDraw

from backend.experimental_v3 import topdown_ai as ai
from backend.experimental_v3.media_appearance import (
    foreground_palette_distance, is_clean_white_topdown, layout_aspect_range,
)


def board(background="white", case="#171717", caps="#ffdb35", height=250):
    image = Image.new("RGB", (900, 460), background)
    draw = ImageDraw.Draw(image)
    draw.rectangle((150, 72, 749, 71 + height), case)
    for y in range(80, 72 + height - 36, 40):
        for x in range(160, 730, 40):
            draw.rectangle((x, y, x + 24, y + 30), caps)
    return image


def encode(image, fmt="PNG"):
    stream = io.BytesIO()
    image.save(stream, fmt)
    return stream.getvalue()


class TopdownTest(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "official.png"
        self.original = encode(board("#b6aaa7"))
        self.path.write_bytes(self.original)
        self.entry = dict(brand="机械", model_name="K75", appearance_3d=dict(layout_pct=75))

    def test_prompt_uses_only_verified_facts(self):
        self.entry.update(secret="无关资料", color_key="未知色", verified_hardware={"has_knob": False})
        prompt = ai.build_topdown_prompt(self.entry)
        for word in ("机械", "K75", "无旋钮", "云朵", "指示灯", "90°", "#ffffff", "orthographic"):
            self.assertIn(word, prompt)
        for word in ("无关资料", "未知色", "75%", "有小屏", "无小屏"):
            self.assertNotIn(word, prompt)
        self.entry["verified_hardware"].update(layout_pct=65, has_screen=True)
        self.assertIn("65% 配列", ai.build_topdown_prompt(self.entry))
        self.assertIn("有小屏", ai.build_topdown_prompt(self.entry))

    def test_ranges_background_and_dominant_color_distance(self):
        for pct, expected in ((62, (2.45, 3.35)), (70, (2.45, 3.45)), (78, (2.05, 2.85)),
                              (90, (2.2, 3.05)), (99, (2.45, 3.4)), (100, (2.65, 3.6))):
            self.assertEqual(layout_aspect_range(pct), expected)
        with patch.object(Image.Image, "save", side_effect=AssertionError("检测不应编码")):
            self.assertTrue(is_clean_white_topdown(board()))
            self.assertFalse(is_clean_white_topdown(board("gray")))
        self.assertLess(foreground_palette_distance(board(), board("#b6aaa7")), 10)
        self.assertGreater(foreground_palette_distance(board(), board(case="#ff7799", caps="#4499ff")), 62)

    def test_successful_retry_normalizes_and_records_metrics(self):
        generator = Mock(side_effect=[b"bad", encode(board(), "WEBP")])
        with self.assertLogs(ai.__name__):
            png, meta = ai.generate_ai_topdown(self.path, self.entry, generator_fn=generator, width=800, height=500)
        with Image.open(io.BytesIO(png)) as image:
            self.assertEqual((image.format, image.size), ("PNG", (800, 500)))
            self.assertEqual(image.getpixel((0, 0)), (255, 255, 255))
            x0, y0, x1, y1 = image.convert("L").point(lambda x: 255 if x < 150 else 0).getbbox()
            self.assertAlmostEqual(x1 - x0, .84 * 800, delta=2)
            self.assertAlmostEqual(y1 + y0, 500, delta=2)
        self.assertEqual(meta["attempts"], 2)
        self.assertEqual(meta["aspect_ratio"], 2.4)
        self.assertLess(meta["color_distance"], 62)
        self.assertEqual(self.path.read_bytes(), self.original)
        self.assertEqual(generator.call_args.args, (self.original, ai.build_topdown_prompt(self.entry)))

    def test_gate_reasons_and_retry_limit(self):
        banner = board()
        ImageDraw.Draw(banner).rectangle((120, 15, 720, 55), "red")
        for output, reason in (
            (board("gray"), "geometry_or_bg_failed"), (banner, "geometry_or_bg_failed"),
            (board().rotate(10, fillcolor="white"), "geometry_or_bg_failed"),
            (board(height=180), "aspect_ratio_mismatch"),
            (board(case="#ff7799", caps="#4499ff"), "color_drift"),
        ):
            with self.subTest(reason=reason), self.assertLogs(ai.__name__) as logs:
                generator = Mock(return_value=encode(output))
                self.assertIsNone(ai.generate_ai_topdown(self.path, self.entry, generator_fn=generator))
                self.assertEqual(generator.call_count, 2)
                self.assertEqual(len(logs.output), 2)
                self.assertTrue(all(reason in msg for msg in logs.output))

    def test_absent_generator_bad_reference_and_errors_are_safe(self):
        with patch.dict(os.environ, {"OPENAI_API_KEY": "mock"}, clear=True), patch.object(httpx, "Client") as http:
            self.assertIsNone(ai.make_generator())
            self.assertIsNone(ai.generate_ai_topdown(self.path, self.entry))
            http.assert_not_called()
        generator = Mock(side_effect=RuntimeError("不可输出的服务异常内容"))
        with self.assertLogs(ai.__name__) as logs:
            self.assertIsNone(ai.generate_ai_topdown(self.path, self.entry, generator_fn=generator, max_attempts=1))
        self.assertNotIn("不可输出", str(logs.output))
        self.path.write_bytes(b"broken")
        self.assertIsNone(ai.generate_ai_topdown(self.path, self.entry, generator_fn=generator))
        generator.assert_called_once()

    def test_openai_multipart_base64_and_binary_responses(self):
        generated = encode(board())
        requests = []

        def respond(request):
            requests.append(request)
            if len(requests) == 1:
                return httpx.Response(200, json={"data": [{"b64_json": base64.b64encode(generated).decode()}]})
            return httpx.Response(200, content=generated, headers={"Content-Type": "image/png"})

        with patch.dict(os.environ, {"OPENAI_API_KEY": "mock"}, clear=True):
            generator = ai.make_generator(enabled=True, transport=httpx.MockTransport(respond))
            _, meta = ai.generate_ai_topdown(self.path, self.entry, generator_fn=generator)
            self.assertEqual(meta["model"], "openai/gpt-image-1")
            self.assertEqual(generator(self.original, "提示词"), generated)
        request = requests[-1]
        self.assertEqual(str(request.url), "https://api.openai.com/v1/images/edits")
        self.assertEqual(request.headers["Authorization"], "Bearer mock")
        self.assertIn("multipart/form-data", request.headers["Content-Type"])
        for value in (b'gpt-image-1', b'name="image"', self.original, "提示词".encode()):
            self.assertIn(value, request.content)

    def test_gemini_inline_auto_detection_and_overrides(self):
        requests = []
        generated = encode(board())

        def respond(request):
            requests.append(request)
            parts = [{"text": "说明"}, {"inlineData": {"data": base64.b64encode(generated).decode()}}]
            return httpx.Response(200, json={"candidates": [{"content": {"parts": parts}}]})

        with patch.dict(os.environ, {"GEMINI_API_KEY": "mock"}, clear=True):
            generate = ai.make_generator(enabled=True, transport=httpx.MockTransport(respond))
            self.assertEqual(generate(self.original, "提示词"), generated)
            self.assertEqual(requests[0].url.path, "/v1beta/models/gemini-2.5-flash-image:generateContent")
            os.environ.update(KEYMIND_TOPDOWN_PROVIDER="gemini", KEYMIND_TOPDOWN_MODEL="custom",
                              KEYMIND_TOPDOWN_BASE_URL="https://example.test/api/", KEYMIND_TOPDOWN_API_KEY="local")
            generate = ai.make_generator(enabled=True, transport=httpx.MockTransport(respond))
            self.assertEqual(generate(self.original, "提示词"), generated)
        request = requests[-1]
        self.assertEqual(str(request.url), "https://example.test/api/models/custom:generateContent")
        self.assertEqual(request.headers["x-goog-api-key"], "local")
        body = json.loads(request.content)
        self.assertEqual(body["generationConfig"]["responseModalities"], ["IMAGE"])
        text, photo = body["contents"][0]["parts"]
        self.assertEqual(text["text"], "提示词")
        self.assertEqual(photo["inlineData"]["mimeType"], "image/png")
        self.assertEqual(base64.b64decode(photo["inlineData"]["data"]), self.original)


if __name__ == "__main__":
    unittest.main()
