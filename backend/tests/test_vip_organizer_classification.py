import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image, ImageChops, ImageDraw

from backend.services.vip_organizer_service import (
    BUNDLED_FONT_PATH,
    INFO_LENGTH_LINE_Y,
    INFO_PRODUCT_BOX,
    _catalog_product_page,
    _classify_product_metrics,
    _detail_showcase_page,
    _detail_shape_offset_y,
    _api_analysis_prompt,
    _font,
    _has_centered_wordmark,
    _info_page,
    _info_product_auto_layout,
    _info_value_lines,
    _info_width_ruler_geometry,
    _jd_product_body_bbox,
    _jd_size_product_layout,
    _model_showcase_page,
    _multi_angle_page,
    _multi_angle_safe_box,
    _multi_angle_visual_row_shift,
    _normalized_product_page,
    _paste_layer,
    _paste_info_product,
    _paste_product,
    _refine_product_classifications,
    _render_slot_image,
    _slot_map,
    _tag_certificate_page,
    analyze_assets,
)


def metrics(**overrides):
    values = {
        "alpha_ratio": 0.0,
        "foreground_ratio": 0.15,
        "foreground_fill_ratio": 0.7,
        "bbox_ratio": 0.22,
        "object_ratio": 1.2,
        "sharpness": 1000.0,
        "edge_ratio": 0.05,
        "center_gold_ratio": 0.02,
    }
    values.update(overrides)
    return values


class BagViewSelectionTests(unittest.TestCase):
    def slots(self, samples, roles=None, tags=None, platform="jd"):
        rows = {i: dict(sample, id=i, file_name=f"asset-{i}.jpg") for i, sample in enumerate(samples, 1)}
        with (
            patch("backend.services.vip_organizer_service._validate_session_assets"),
            patch("backend.services.vip_organizer_service._uploaded_rows", side_effect=lambda ids: [rows[i] for i in ids]),
            patch("backend.services.vip_organizer_service._image_metrics", side_effect=lambda row: dict(row)),
        ):
            result = analyze_assets("session", list(rows), [], [], roles, tags, platform=platform)
        return {slot["file_name"]: slot for slot in result["slots"]}

    def test_wordmark_requires_centered_row_not_repeating_zipper_teeth(self):
        hsv = np.zeros((400, 400, 3), dtype=np.uint8)
        for x in (164, 184, 204, 224):
            hsv[240:264, x:x + 12] = (25, 155, 185)
        self.assertTrue(_has_centered_wordmark(hsv))
        self.assertFalse(_has_centered_wordmark(np.roll(hsv, 120, axis=0)))
        for x in (144, 244):
            hsv[240:264, x:x + 12] = (25, 155, 185)
        self.assertFalse(_has_centered_wordmark(hsv))

    def test_spread_chain_and_diagonal_opening_are_not_fronts(self):
        sparse = metrics(main_component_ratio=1, main_component_fill_ratio=0.4,
                         main_symmetry_error=0.4, main_top_fill_ratio=0.5,
                         main_bottom_fill_ratio=0.3, main_base_fill_ratio=0.16)
        self.assertEqual(_classify_product_metrics(sparse)[:2], ("strap", ["strap_chain"]))
        self.assertNotEqual(_classify_product_metrics(dict(sparse, main_base_fill_ratio=0.5))[0], "strap")
        opening = dict(sparse, main_component_fill_ratio=0.52, main_bottom_fill_ratio=0.54,
                       main_angle_degrees=50, main_center_y=0.62)
        self.assertEqual(_classify_product_metrics(opening)[0], "top")

    def test_detail_priority_and_explicit_tags_on_both_platforms(self):
        samples = [
            metrics(bbox_ratio=1, main_component_ratio=1, sharpness=3200, view_asymmetry=0.45),
            metrics(bbox_ratio=0.6, main_component_ratio=1, view_wordmark=1, center_gold_ratio=0),
            metrics(bbox_ratio=1, main_component_ratio=1, component_count=12,
                    main_component_fill_ratio=0.85, view_center_shadow=45, center_gold_ratio=0.4),
            metrics(bbox_ratio=1, main_component_ratio=1, component_count=8,
                    main_component_fill_ratio=0.6, view_center_shadow=40, foreground_fill_ratio=0.8),
        ]
        for platform, logo, lining in (("jd", "3.jpg", "4.jpg"), ("vip", "4.jpg", "15.jpg")):
            auto = self.slots(samples, platform=platform)
            self.assertEqual(auto[logo]["image_ids"], [2])
            self.assertEqual(auto[lining]["image_ids"], [3])
            manual = self.slots(samples, tags={1: ["logo"], 4: ["inner_pocket_label"]}, platform=platform)
            self.assertEqual(manual[logo]["image_ids"], [1])
            self.assertEqual(manual[lining]["image_ids"], [4])
            self.assertEqual(manual[lining]["confidence"], 100)
            if platform == "vip":
                self.assertEqual(manual["605.jpg"]["image_ids"], [1])
                self.assertEqual(manual["604.jpg"]["image_ids"], [4])
        cleared = self.slots(samples, roles={3: "ignore"}, tags={2: []})
        self.assertEqual(cleared["3.jpg"]["image_ids"], [1])
        self.assertEqual(cleared["4.jpg"]["image_ids"], [4])

    def test_duplicate_front_prefers_plain_shot_unless_user_selects_accessory(self):
        samples = [
            metrics(object_ratio=1.31, view_asymmetry=0.015, main_symmetry_error=0.02, center_gold_ratio=0),
            metrics(object_ratio=1.31, view_asymmetry=0.08, main_symmetry_error=0.07, center_gold_ratio=0.03),
        ]
        slots = self.slots(samples, platform="vip")
        self.assertEqual(slots["606.jpg"]["image_ids"][0], 1)
        self.assertEqual(slots["401.jpg"]["image_ids"], [1])
        self.assertEqual(self.slots(samples, roles={2: "front"})["5.jpg"]["image_ids"], [2])

    def test_missing_closeups_fall_back_to_front_and_top_with_warning(self):
        samples = [metrics(object_ratio=1.31), metrics(object_ratio=0.8, foreground_ratio=0.1)]
        slots = self.slots(samples)
        for filename, expected in (("3.jpg", 1), ("4.jpg", 2)):
            self.assertEqual(slots[filename]["image_ids"], [expected])
            self.assertLess(slots[filename]["confidence"], 50)
            self.assertIn("人工确认", slots[filename]["reason"])

    def test_no_front_or_closeups_prefers_angle_over_opening_for_logo(self):
        samples = [metrics(), metrics(object_ratio=0.8, foreground_ratio=0.1)]
        slots = self.slots(samples)
        self.assertEqual(slots["3.jpg"]["image_ids"], [1])
        self.assertEqual(slots["4.jpg"]["image_ids"], [2])
        self.assertLess(slots["3.jpg"]["confidence"], 50)


class VipOrganizerClassificationTests(unittest.TestCase):
    @staticmethod
    def _small_catalog_product() -> Image.Image:
        image = Image.new("RGB", (800, 800), "white")
        for x in range(300, 500):
            for y in range(340, 460):
                image.putpixel((x, y), (190, 115, 140))
        return image

    @staticmethod
    def _large_catalog_product() -> Image.Image:
        image = Image.new("RGB", (800, 800), "white")
        for x in range(40, 760):
            for y in range(184, 616):
                image.putpixel((x, y), (190, 115, 140))
        return image

    def test_catalog_product_is_cropped_upscaled_and_visually_aligned(self):
        rendered = _catalog_product_page(self._small_catalog_product())
        foreground = ImageChops.difference(rendered, Image.new("RGB", rendered.size, "white")).getbbox()

        self.assertIsNotNone(foreground)
        assert foreground is not None
        self.assertGreaterEqual(foreground[2] - foreground[0], 530)
        self.assertAlmostEqual((foreground[0] + foreground[2]) / 2, 400, delta=2)
        self.assertAlmostEqual((foreground[1] + foreground[3]) / 2, 424, delta=2)

    def test_catalog_tall_handle_drop_is_opt_in(self):
        tote = Image.new("RGBA", (440, 440), (0, 0, 0, 0))
        draw = ImageDraw.Draw(tote)
        draw.arc((120, 20, 320, 285), 180, 360, fill=(30, 30, 30, 255), width=24)
        draw.rectangle((45, 180, 395, 410), fill=(70, 70, 70, 255))
        white = Image.new("RGB", (800, 800), "white")

        unchanged = _normalized_product_page(
            tote,
            auto_handle_layout=True,
            auto_offset_y=-0.03,
        )
        catalog = _catalog_product_page(tote)
        unchanged_bbox = ImageChops.difference(unchanged, white).getbbox()
        catalog_bbox = ImageChops.difference(catalog, white).getbbox()

        self.assertIsNotNone(unchanged_bbox)
        self.assertIsNotNone(catalog_bbox)
        assert unchanged_bbox is not None and catalog_bbox is not None
        self.assertEqual(unchanged_bbox[0], catalog_bbox[0])
        self.assertEqual(unchanged_bbox[2], catalog_bbox[2])
        self.assertAlmostEqual(catalog_bbox[1] - unchanged_bbox[1], 65, delta=2)
        self.assertAlmostEqual(catalog_bbox[3] - unchanged_bbox[3], 65, delta=2)
        with patch("backend.services.vip_organizer_service._load_image", return_value=tote):
            transparent = _render_slot_image("30.png", [1], {})
        self.assertIsNotNone(transparent)
        assert transparent is not None
        transparent_bbox = transparent.getchannel("A").getbbox()
        self.assertIsNotNone(transparent_bbox)
        assert transparent_bbox is not None
        self.assertAlmostEqual(
            (transparent_bbox[1] + transparent_bbox[3]) / 2,
            (catalog_bbox[1] + catalog_bbox[3]) / 2,
            delta=2,
        )

    def test_multi_angle_tall_handles_pull_both_rows_toward_visual_center(self):
        tote = Image.new("RGBA", (440, 440), (0, 0, 0, 0))
        draw = ImageDraw.Draw(tote)
        draw.arc((120, 20, 320, 285), 180, 360, fill=(30, 30, 30, 255), width=24)
        draw.rectangle((45, 180, 395, 410), fill=(70, 70, 70, 255))
        ordinary = Image.new("RGBA", (440, 440), (0, 0, 0, 0))
        ImageDraw.Draw(ordinary).rectangle((45, 90, 395, 410), fill=(70, 70, 70, 255))

        self.assertEqual(_multi_angle_visual_row_shift(tote), 13)
        self.assertEqual(_multi_angle_visual_row_shift(ordinary), 0)

        with (
            patch("backend.services.vip_organizer_service._load_image", return_value=self._small_catalog_product()),
            patch("backend.services.vip_organizer_service._multi_angle_visual_row_shift", return_value=0),
        ):
            baseline = _multi_angle_page([1, 2, 3, 4])
        with (
            patch("backend.services.vip_organizer_service._load_image", return_value=self._small_catalog_product()),
            patch("backend.services.vip_organizer_service._multi_angle_visual_row_shift", return_value=13),
        ):
            centered = _multi_angle_page([1, 2, 3, 4])

        def row_bbox(image: Image.Image, top: int, bottom: int) -> tuple[int, int, int, int]:
            crop = image.crop((0, top, 750, bottom))
            pixels = np.asarray(crop)
            foreground = (
                (pixels[:, :, 0] > 150)
                & (pixels[:, :, 0] < 225)
                & (pixels[:, :, 1] < 150)
                & (pixels[:, :, 2] < 170)
            )
            bbox = Image.fromarray((foreground * 255).astype(np.uint8), mode="L").getbbox()
            self.assertIsNotNone(bbox)
            assert bbox is not None
            return bbox[0], bbox[1] + top, bbox[2], bbox[3] + top

        baseline_top = row_bbox(baseline, 170, 380)
        centered_top = row_bbox(centered, 170, 395)
        baseline_bottom = row_bbox(baseline, 470, 710)
        centered_bottom = row_bbox(centered, 455, 710)
        self.assertEqual(centered_top[1] - baseline_top[1], 13)
        self.assertEqual(centered_top[3] - baseline_top[3], 13)
        self.assertEqual(centered_bottom[1] - baseline_bottom[1], -13)
        self.assertEqual(centered_bottom[3] - baseline_bottom[3], -13)

    def test_multi_angle_manual_movement_is_clipped_to_its_larger_quadrant(self):
        source = Image.new("RGBA", (200, 200), (190, 55, 65, 255))
        adjustment = {"offset_x": 0.8, "offset_y": 0.8}
        with (
            patch("backend.services.vip_organizer_service._load_image", return_value=source),
            patch("backend.services.vip_organizer_service._multi_angle_visual_row_shift", return_value=0),
        ):
            rendered = _multi_angle_page([1], [adjustment])

        pixels = np.asarray(rendered)
        foreground = (pixels[:, :, 0] > 150) & (pixels[:, :, 1] < 100) & (pixels[:, :, 2] < 100)
        bbox = Image.fromarray((foreground * 255).astype(np.uint8), mode="L").getbbox()
        self.assertIsNotNone(bbox)
        assert bbox is not None
        safe_box = _multi_angle_safe_box(0)
        self.assertEqual(safe_box, (30, 135, 375, 420))
        self.assertGreaterEqual(bbox[0], safe_box[0])
        self.assertGreaterEqual(bbox[1], safe_box[1])
        self.assertLessEqual(bbox[2], safe_box[2])
        self.assertLessEqual(bbox[3], safe_box[3])
        self.assertEqual(bbox[2], safe_box[2])
        self.assertEqual(bbox[3], safe_box[3])

    def test_vip_second_catalog_slot_lowers_only_tall_handle_bags_a_little_more(self):
        tote = Image.new("RGBA", (440, 440), (0, 0, 0, 0))
        draw = ImageDraw.Draw(tote)
        draw.arc((120, 20, 320, 285), 180, 360, fill=(30, 30, 30, 255), width=24)
        draw.rectangle((45, 180, 395, 410), fill=(70, 70, 70, 255))
        with patch("backend.services.vip_organizer_service._load_image", return_value=tote):
            second = _render_slot_image("2.jpg", [1], {})
            third = _render_slot_image("3.jpg", [1], {})

        self.assertIsNotNone(second)
        self.assertIsNotNone(third)
        assert second is not None and third is not None
        white = Image.new("RGB", (800, 800), "white")
        second_bbox = ImageChops.difference(second, white).getbbox()
        third_bbox = ImageChops.difference(third, white).getbbox()
        self.assertIsNotNone(second_bbox)
        self.assertIsNotNone(third_bbox)
        assert second_bbox is not None and third_bbox is not None
        self.assertAlmostEqual(second_bbox[1] - third_bbox[1], 11, delta=1)
        self.assertAlmostEqual(second_bbox[3] - third_bbox[3], 11, delta=1)

    def test_detail_shape_offset_moves_tall_details_lower_than_wide_details(self):
        self.assertEqual(_detail_shape_offset_y(Image.new("RGBA", (60, 120))), -0.105)
        self.assertEqual(_detail_shape_offset_y(Image.new("RGBA", (120, 120))), -0.11)
        self.assertEqual(_detail_shape_offset_y(Image.new("RGBA", (180, 100))), -0.13)

    def test_jd_measurement_includes_hobo_shoulders(self):
        layer = Image.new("RGBA", (520, 420), (0, 0, 0, 0))
        mask = Image.new("L", layer.size, 0)
        draw = ImageDraw.Draw(mask)
        draw.polygon(
            [(25, 75), (95, 18), (170, 120), (260, 165), (350, 120), (425, 18), (495, 75), (470, 385), (50, 385)],
            fill=255,
        )
        draw.ellipse((125, -35, 395, 180), fill=0)
        layer.paste((70, 80, 90, 255), mask=mask)

        _, top, _, bottom = _jd_product_body_bbox(layer)

        self.assertLessEqual(top, 35)
        self.assertGreaterEqual(bottom, 380)

    def test_catalog_product_normalizes_small_and_large_source_scale(self):
        white = Image.new("RGB", (800, 800), "white")
        small_bbox = ImageChops.difference(_catalog_product_page(self._small_catalog_product()), white).getbbox()
        large_bbox = ImageChops.difference(_catalog_product_page(self._large_catalog_product()), white).getbbox()

        self.assertIsNotNone(small_bbox)
        self.assertIsNotNone(large_bbox)
        assert small_bbox is not None and large_bbox is not None
        for small_edge, large_edge in zip(small_bbox, large_bbox):
            self.assertAlmostEqual(small_edge, large_edge, delta=3)
        self.assertGreaterEqual(large_bbox[0], 120)
        self.assertLessEqual(large_bbox[2], 680)
        self.assertGreaterEqual(large_bbox[1], 170)
        self.assertLessEqual(large_bbox[3], 710)

    def test_all_non_model_page_sizes_use_normalized_safe_areas(self):
        source = self._small_catalog_product()
        white_800 = Image.new("RGB", (800, 800), "white")
        white_750 = Image.new("RGB", (750, 750), "white")

        standard_bbox = ImageChops.difference(_normalized_product_page(source), white_800).getbbox()
        tag_bbox = ImageChops.difference(
            _normalized_product_page(source, size=(750, 750), box=(90, 105, 660, 665)),
            white_750,
        ).getbbox()
        transparent = _normalized_product_page(source, transparent=True)

        self.assertIsNotNone(standard_bbox)
        self.assertIsNotNone(tag_bbox)
        assert standard_bbox is not None and tag_bbox is not None
        self.assertGreaterEqual(standard_bbox[0], 120)
        self.assertLessEqual(standard_bbox[2], 680)
        self.assertGreaterEqual(tag_bbox[0], 90)
        self.assertLessEqual(tag_bbox[2], 660)
        self.assertEqual(transparent.mode, "RGBA")
        self.assertEqual(transparent.getpixel((0, 0))[3], 0)

    def test_detail_page_fills_reference_window_without_changing_source_color(self):
        source = Image.new("RGB", (320, 480), "#b52226")
        rendered = _detail_showcase_page(source)

        self.assertEqual(rendered.getpixel((51, 400)), (255, 255, 255))
        self.assertEqual(rendered.getpixel((52, 181)), (181, 34, 38))
        self.assertEqual(rendered.getpixel((694, 703)), (181, 34, 38))
        self.assertEqual(rendered.getpixel((695, 400)), (255, 255, 255))

    def test_white_studio_detail_with_chain_is_reframed_above_the_bottom_edge(self):
        source = Image.new("RGB", (400, 600), "white")
        draw = ImageDraw.Draw(source)
        draw.line((155, 260, 190, 90, 225, 260), fill="#171717", width=12)
        draw.rectangle((110, 255, 290, 520), fill="#171717")

        rendered = _detail_showcase_page(source)
        pixels = np.asarray(rendered)
        ys, xs = np.where(pixels.mean(axis=2) < 80)

        self.assertGreater(len(xs), 0)
        self.assertLess(int(ys.max()), 690)
        self.assertGreater(float(ys.mean()), 455)
        self.assertLess(float(ys.mean()), 470)

    def test_detail_position_adjustment_keeps_the_automatic_cutout_scale(self):
        source = Image.new("RGB", (400, 600), "white")
        draw = ImageDraw.Draw(source)
        draw.line((155, 260, 190, 90, 225, 260), fill="#171717", width=12)
        draw.rectangle((110, 255, 290, 520), fill="#171717")

        automatic = _detail_showcase_page(source)
        adjusted = _detail_showcase_page(source, {"offset_x": 0.03, "offset_y": -0.02})
        boxes = []
        for image in (automatic, adjusted):
            pixels = np.asarray(image)
            y_grid = np.indices(pixels.shape[:2])[0]
            ys, xs = np.where((pixels.mean(axis=2) < 80) & (y_grid > 160))
            boxes.append((int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1))
        automatic_box, adjusted_box = boxes

        self.assertLessEqual(abs((adjusted_box[2] - adjusted_box[0]) - (automatic_box[2] - automatic_box[0])), 2)
        self.assertLessEqual(abs((adjusted_box[3] - adjusted_box[1]) - (automatic_box[3] - automatic_box[1])), 2)
        self.assertGreater(adjusted_box[0], automatic_box[0])
        self.assertLess(adjusted_box[1], automatic_box[1])

    def test_detail_manual_adjustment_never_covers_the_title_area(self):
        source = Image.new("RGB", (320, 480), "#b52226")
        rendered = _detail_showcase_page(source, {"zoom": 1.8, "offset_y": -0.5})

        # The editable 604/605 image starts below the fixed title. A strong
        # upward movement must not paint source pixels into that title band.
        for y in range(0, 135):
            for x in range(rendered.width):
                self.assertNotEqual(rendered.getpixel((x, y)), (181, 34, 38))

    def test_detail_zoom_changes_are_continuous(self):
        source = Image.new("RGB", (320, 480), "#b52226")
        page_105 = _detail_showcase_page(source, {"zoom": 1.05})
        page_110 = _detail_showcase_page(source, {"zoom": 1.10})

        def source_bbox(image):
            pixels = np.asarray(image)
            mask = (
                (pixels[:, :, 0] > 170)
                & (pixels[:, :, 0] < 195)
                & (pixels[:, :, 1] < 50)
                & (pixels[:, :, 2] < 60)
            )
            return Image.fromarray((mask * 255).astype(np.uint8), mode="L").getbbox()

        bbox_105 = source_bbox(page_105)
        bbox_110 = source_bbox(page_110)
        self.assertIsNotNone(bbox_105)
        self.assertIsNotNone(bbox_110)
        assert bbox_105 is not None and bbox_110 is not None
        width_ratio = (bbox_110[2] - bbox_110[0]) / (bbox_105[2] - bbox_105[0])
        self.assertGreater(width_ratio, 1.01)
        self.assertLess(width_ratio, 1.08)
        center_105 = ((bbox_105[0] + bbox_105[2]) / 2, (bbox_105[1] + bbox_105[3]) / 2)
        center_110 = ((bbox_110[0] + bbox_110[2]) / 2, (bbox_110[1] + bbox_110[3]) / 2)
        self.assertLessEqual(abs(center_105[0] - center_110[0]), 2)
        self.assertLessEqual(abs(center_105[1] - center_110[1]), 2)

    def test_template_product_box_allows_upscaling(self):
        canvas = Image.new("RGB", (750, 665), "white")
        _paste_product(canvas, self._small_catalog_product(), (378, 270, 665, 470))
        foreground = ImageChops.difference(canvas, Image.new("RGB", canvas.size, "white")).getbbox()

        self.assertIsNotNone(foreground)
        assert foreground is not None
        self.assertGreaterEqual(foreground[2] - foreground[0], 270)
        self.assertAlmostEqual((foreground[0] + foreground[2]) / 2, 521.5, delta=2)

    def test_info_page_manual_zoom_only_composites_the_product_once(self):
        source = self._small_catalog_product()
        with patch("backend.services.vip_organizer_service._paste_info_product",
                   wraps=_paste_info_product) as paste:
            _info_page({}, source, {"zoom": 1.2, "offset_x": 0.1})
        self.assertEqual(paste.call_count, 1)

    def test_info_page_reflows_each_section_after_manual_breaks(self):
        info = {
            "main_material": "面层：合成革",
            "lining_material": "织物",
            "wearing_method": "手提/单肩/斜挎",
        }
        original = _info_page(info)
        multiline = _info_page({
            **info,
            "main_material": "面层：合成革\r\n底层：牛剖层皮革",
            "lining_material": "织物\n聚酯纤维",
        })

        def section(image, top):
            return np.asarray(image.crop((45, top, 210, top + 58)))

        for top, shift in [(216, 0), (312, 25), (408, 50)]:
            with self.subTest(top=top):
                expected = section(original, top)
                self.assertTrue(np.any(expected < 200))
                np.testing.assert_array_equal(section(multiline, top + shift), expected)
        for top in (275, 396):
            self.assertTrue(np.any(np.asarray(multiline.crop((45, top, 210, top + 24))) < 200))
            self.assertEqual(multiline.crop((45, top + 24, 210, top + 62)).getextrema(), ((255, 255),) * 3)
        np.testing.assert_array_equal(np.asarray(original)[:, 220:], np.asarray(multiline)[:, 220:])

    def test_info_page_multiline_limits_and_fallback(self):
        self.assertEqual(_info_value_lines(" \r\n "), ["待填写"])
        self.assertEqual(_info_value_lines("甲\r乙\n\n丙"), ["甲", "乙", "", "丙"])
        self.assertEqual(_info_value_lines("棉" * 18 + "麻"), ["棉" * 18, "麻"])
        text = "一\n二\n三\n四\n五\n六"
        self.assertEqual(_info_value_lines(text), ["一", "二", "三", "四", "五…"])
        page = _info_page(dict.fromkeys(("main_material", "lining_material", "wearing_method"), text))
        column = np.asarray(page)[:, 45:210]
        self.assertTrue(np.all(column[:100] == 255))
        self.assertTrue(np.any(column[630:660] < 200))
        self.assertTrue(np.all(column[660:] == 255))

    def test_info_page_keeps_product_clear_of_lower_dimension_line(self):
        page = Image.new("RGB", (750, 665), "white")
        _paste_product(page, self._small_catalog_product(), INFO_PRODUCT_BOX)
        foreground = ImageChops.difference(page, Image.new("RGB", page.size, "white")).getbbox()

        self.assertIsNotNone(foreground)
        assert foreground is not None
        self.assertLessEqual(foreground[3], INFO_PRODUCT_BOX[3])
        self.assertGreaterEqual(INFO_LENGTH_LINE_Y - foreground[3], 28)

    def test_info_page_lowers_no_handle_bags_and_reduces_right_edge_pressure(self):
        wide_layout = _info_product_auto_layout(
            520,
            240,
            (0, 0, 520, 240),
            0.0,
        )
        tall_handle_layout = _info_product_auto_layout(
            220,
            520,
            (0, 180, 220, 520),
            0.8,
        )

        self.assertEqual(wide_layout["scale"], 0.92)
        self.assertEqual(wide_layout["shift_x"], -16)
        self.assertAlmostEqual(wide_layout["drop_y"], 0.028)
        self.assertEqual(tall_handle_layout["scale"], 1.0)
        self.assertEqual(tall_handle_layout["shift_x"], 0.0)
        self.assertEqual(tall_handle_layout["drop_y"], 0.0)

        width_ruler = _info_width_ruler_geometry(
            (330, 260, 640, 480),
            product_center=(490.5, 374.5),
        )
        self.assertEqual(len(width_ruler["segments"]), 3)
        self.assertGreater(width_ruler["segments"][0][1][0], width_ruler["segments"][0][0][0])

    def test_info_page_manual_movement_stays_linear_from_automatic_baseline(self):
        source = Image.new("RGBA", (520, 240), (74, 118, 158, 255))
        base_canvas = Image.new("RGB", (750, 665), "white")
        moved_canvas = Image.new("RGB", (750, 665), "white")
        base = _paste_info_product(base_canvas, source, None)
        moved = _paste_info_product(
            moved_canvas,
            source,
            {"offset_x": 0.1, "offset_y": -0.1},
        )

        expected_x = round(0.1 * (INFO_PRODUCT_BOX[2] - INFO_PRODUCT_BOX[0]))
        expected_y = round(-0.1 * (INFO_PRODUCT_BOX[3] - INFO_PRODUCT_BOX[1]))
        for edge in (0, 2):
            self.assertAlmostEqual(moved[edge] - base[edge], expected_x, delta=1)
        for edge in (1, 3):
            self.assertAlmostEqual(moved[edge] - base[edge], expected_y, delta=1)
        self.assertGreater(
            (base[1] + base[3]) / 2,
            (INFO_PRODUCT_BOX[1] + INFO_PRODUCT_BOX[3]) / 2 + 5,
        )

    def test_high_confidence_primary_roles(self):
        cases = [
            (metrics(alpha_ratio=0.4), "transparent"),
            (metrics(object_ratio=2.8, bbox_ratio=0.2), "bottom"),
            (metrics(object_ratio=0.28, foreground_ratio=0.05), "strap"),
            (metrics(object_ratio=0.45, foreground_ratio=0.07, bbox_ratio=0.1), "side"),
            (metrics(object_ratio=0.82, foreground_ratio=0.1, bbox_ratio=0.2), "top"),
            (metrics(object_ratio=1.18, foreground_fill_ratio=0.72, bbox_ratio=0.22), "semi_side"),
        ]
        for sample, expected in cases:
            with self.subTest(expected=expected):
                self.assertEqual(_classify_product_metrics(sample)[0], expected)

    def test_closeups_receive_multiple_detail_tags(self):
        role, tags, _, _ = _classify_product_metrics(metrics(
            foreground_ratio=0.75,
            foreground_fill_ratio=0.75,
            bbox_ratio=1.0,
            sharpness=800,
            center_gold_ratio=0.3,
        ))
        self.assertEqual(role, "detail")
        self.assertIn("interior", tags)
        self.assertIn("inner_pocket_label", tags)
        self.assertNotIn("hardware", tags)

    def test_full_views_use_logo_hint_but_keep_unknown_face_low_confidence(self):
        front_role, front_tags, _, _ = _classify_product_metrics(metrics(object_ratio=1.31, center_gold_ratio=0.02))
        unknown_role, _, unknown_confidence, _ = _classify_product_metrics(metrics(object_ratio=1.31, center_gold_ratio=0.002))
        self.assertEqual(front_role, "front")
        self.assertIn("logo", front_tags)
        self.assertEqual(unknown_role, "front")
        self.assertLess(unknown_confidence, 60)

    def test_batch_refinement_uses_depth_edges_without_mistaking_front_accessories(self):
        samples = [
            {
                "id": 1,
                "suggested_role": "front",
                "suggested_tags": [],
                "role_confidence": 76,
                "main_component_ratio": 1.03,
                "main_component_fill_ratio": 0.60,
                "main_body_side_edge_ratio": 11.5,
                "strict_center_gold_ratio": 0.002,
                "bbox_ratio": 0.41,
            },
            {
                "id": 2,
                "suggested_role": "front",
                "suggested_tags": [],
                "role_confidence": 76,
                "main_component_ratio": 0.94,
                "main_component_fill_ratio": 0.61,
                "main_body_side_edge_ratio": 2.15,
                "strict_center_gold_ratio": 0.004,
                "bbox_ratio": 0.44,
            },
            {
                "id": 3,
                "suggested_role": "front",
                "suggested_tags": ["logo", "hardware"],
                "role_confidence": 76,
                "main_component_ratio": 1.03,
                "main_component_fill_ratio": 0.60,
                "main_body_side_edge_ratio": 0.85,
                "strict_center_gold_ratio": 0.009,
                "bbox_ratio": 0.42,
            },
            {
                "id": 4,
                "suggested_role": "front",
                "suggested_tags": [],
                "role_confidence": 58,
                "main_component_ratio": 1.04,
                "main_component_fill_ratio": 0.61,
                "main_body_side_edge_ratio": 99.0,
                "strict_center_gold_ratio": 0.0,
                "bbox_ratio": 0.40,
            },
        ]

        _refine_product_classifications(samples)

        roles = {sample["id"]: sample["suggested_role"] for sample in samples}
        self.assertEqual(roles[2], "semi_side")
        self.assertEqual(roles[3], "front")
        self.assertEqual(roles[4], "back")

    def test_batch_refinement_uses_lowest_confidence_as_back_fallback(self):
        samples = [
            {
                "id": image_id,
                "suggested_role": "front",
                "suggested_tags": [],
                "role_confidence": confidence,
                "main_component_ratio": ratio,
                "main_component_fill_ratio": 0.61,
                "main_body_side_edge_ratio": 1.0 + image_id,
                "main_symmetry_error": 0.01 * image_id,
                "strict_center_gold_ratio": 0.001,
                "bbox_ratio": 0.40,
                "sharpness": 1000 + image_id,
            }
            for image_id, confidence, ratio in [(1, 76, 1.20), (2, 58, 1.18), (3, 70, 1.12)]
        ]

        _refine_product_classifications(samples)

        fallback = next(item for item in samples if item["suggested_role"] == "back")
        self.assertEqual(fallback["id"], 2)
        self.assertEqual(fallback["role_confidence"], 58)
        self.assertIn("置信度最低", fallback["role_reason"])

    def test_api_analysis_prompt_matches_local_roles_and_detail_tags(self):
        prompt = _api_analysis_prompt()

        for role in ("front", "semi_side", "side", "back", "top", "bottom", "transparent", "strap", "detail"):
            self.assertIn(role, prompt)
        for tag in (
            "logo",
            "hardware",
            "strap_chain",
            "zipper_opening",
            "interior",
            "inner_pocket_label",
            "material_texture",
            "bottom_detail",
        ):
            self.assertIn(tag, prompt)
        self.assertIn("同批相对校正", prompt)
        self.assertIn("不得改为detail", prompt)
        self.assertIn("ELLE金属Logo面料近景", prompt)
        self.assertIn("同批必备视图约束", prompt)
        self.assertIn("五个不同index", prompt)

    def test_batch_guarantee_recovers_required_views_from_detail_candidates(self):
        samples = [
            {
                "id": 1,
                "file_name": "半侧.jpg",
                **metrics(
                    foreground_ratio=0.16,
                    bbox_ratio=0.21,
                    main_component_ratio=1.19,
                    main_component_fill_ratio=0.76,
                    main_symmetry_error=0.07,
                    main_body_side_edge_ratio=1.32,
                ),
                "suggested_role": "semi_side",
                "suggested_tags": [],
                "role_confidence": 84,
                "role_reason": "",
            },
            {
                "id": 2,
                "file_name": "背面.jpg",
                **metrics(
                    foreground_ratio=0.15,
                    bbox_ratio=0.21,
                    main_component_ratio=1.26,
                    main_component_fill_ratio=0.73,
                    main_symmetry_error=0.03,
                    strict_center_gold_ratio=0.0,
                    main_body_side_edge_ratio=0.90,
                ),
                "suggested_role": "back",
                "suggested_tags": [],
                "role_confidence": 82,
                "role_reason": "",
            },
            {
                "id": 3,
                "file_name": "全侧.jpg",
                **metrics(
                    foreground_ratio=0.06,
                    bbox_ratio=0.08,
                    main_component_ratio=0.44,
                    main_component_fill_ratio=0.72,
                    main_symmetry_error=0.07,
                    strict_center_gold_ratio=0.0,
                    main_body_side_edge_ratio=0.76,
                ),
                "suggested_role": "side",
                "suggested_tags": [],
                "role_confidence": 90,
                "role_reason": "",
            },
            {
                "id": 4,
                "file_name": "正面.jpg",
                **metrics(
                    foreground_ratio=0.16,
                    bbox_ratio=0.23,
                    main_component_ratio=1.31,
                    main_component_fill_ratio=0.72,
                    main_symmetry_error=0.09,
                    strict_center_gold_ratio=0.0028,
                    main_body_side_edge_ratio=1.05,
                ),
                "suggested_role": "front",
                "suggested_tags": ["logo", "hardware"],
                "role_confidence": 58,
                "role_reason": "",
            },
            {
                "id": 5,
                "file_name": "开口.jpg",
                **metrics(
                    foreground_ratio=0.10,
                    bbox_ratio=0.19,
                    main_component_ratio=0.80,
                    main_component_fill_ratio=0.51,
                    main_symmetry_error=0.50,
                    main_body_side_edge_ratio=0.07,
                    center_gold_ratio=0.08,
                ),
                "suggested_role": "detail",
                "suggested_tags": ["hardware"],
                "role_confidence": 74,
                "role_reason": "",
            },
            {
                "id": 6,
                "file_name": "透明.png",
                **metrics(
                    alpha_ratio=0.4,
                    foreground_ratio=0.39,
                    bbox_ratio=0.68,
                    main_component_ratio=1.31,
                ),
                "suggested_role": "transparent",
                "suggested_tags": [],
                "role_confidence": 99,
                "role_reason": "",
            },
        ]

        _refine_product_classifications(samples)

        roles = {sample["id"]: sample["suggested_role"] for sample in samples}
        self.assertEqual(roles[1], "semi_side")
        self.assertEqual(roles[3], "side")
        self.assertEqual(roles[4], "front")
        self.assertEqual(roles[5], "top")
        self.assertEqual(roles[6], "transparent")

    def test_export_templates_have_bundled_chinese_font_and_fixed_white_frames(self):
        self.assertTrue(BUNDLED_FONT_PATH.exists())
        self.assertEqual(getattr(_font(24), "path", ""), str(BUNDLED_FONT_PATH))
        self.assertEqual(_font(24).getname()[1], "Regular")
        self.assertEqual(_font(24, True).getname()[1], "Bold")

        source = Image.new("RGB", (320, 480), "#b52226")
        model_page = _model_showcase_page(source)
        detail_page = _detail_showcase_page(source)
        self.assertEqual(model_page.size, (750, 750))
        self.assertEqual(detail_page.size, (750, 750))
        self.assertEqual(model_page.getpixel((20, 20)), (255, 255, 255))
        self.assertEqual(model_page.getpixel((100, 100)), (181, 34, 38))
        self.assertEqual(detail_page.getpixel((20, 300)), (255, 255, 255))
        self.assertEqual(detail_page.getpixel((100, 300)), (181, 34, 38))
        self.assertEqual(detail_page.getpixel((375, 300)), (181, 34, 38))
        self.assertEqual(detail_page.getpixel((700, 300)), (255, 255, 255))

    def test_slot_renderer_keeps_model_layouts_separate_from_product_normalization(self):
        source = Image.new("RGB", (320, 480), "#b52226")
        with patch("backend.services.vip_organizer_service._load_image", return_value=source):
            square_model = _render_slot_image("1.jpg", [11], {})
            portrait_model = _render_slot_image("50.jpg", [11], {})
            product = _render_slot_image("2.jpg", [12], {})

        self.assertIsNotNone(square_model)
        self.assertIsNotNone(portrait_model)
        self.assertIsNotNone(product)
        assert square_model is not None and portrait_model is not None and product is not None
        self.assertEqual(square_model.size, (800, 800))
        self.assertEqual(portrait_model.size, (950, 1200))
        self.assertEqual(product.size, (800, 800))
        self.assertEqual(square_model.getpixel((20, 20)), (181, 34, 38))
        self.assertEqual(product.getpixel((20, 20)), (255, 255, 255))

    def test_detail_slots_keep_the_uploaded_detail_frame(self):
        source = Image.new("RGB", (320, 480), "#b52226")
        with patch("backend.services.vip_organizer_service._load_image", return_value=source):
            logo_detail = _render_slot_image("4.jpg", [11], {})
            interior_detail = _render_slot_image("15.jpg", [12], {})
            detail_showcase = _render_slot_image("604.jpg", [12], {})
            hardware_showcase = _render_slot_image("605.jpg", [11], {})

        self.assertIsNotNone(logo_detail)
        self.assertIsNotNone(interior_detail)
        self.assertIsNotNone(detail_showcase)
        self.assertIsNotNone(hardware_showcase)
        assert (
            logo_detail is not None
            and interior_detail is not None
            and detail_showcase is not None
            and hardware_showcase is not None
        )
        self.assertEqual(logo_detail.size, (800, 800))
        self.assertEqual(interior_detail.size, (800, 800))
        self.assertEqual(logo_detail.getpixel((20, 400)), (181, 34, 38))
        self.assertEqual(logo_detail.getpixel((400, 400)), (181, 34, 38))
        self.assertEqual(interior_detail.getpixel((780, 400)), (255, 255, 255))
        self.assertEqual(interior_detail.getpixel((400, 400)), (181, 34, 38))
        self.assertEqual(detail_showcase.size, (750, 750))
        self.assertEqual(hardware_showcase.size, (750, 750))
        self.assertEqual(detail_showcase.getpixel((375, 400)), (181, 34, 38))
        self.assertEqual(hardware_showcase.getpixel((375, 400)), (181, 34, 38))
        self.assertIsNone(ImageChops.difference(detail_showcase, hardware_showcase).getbbox())

    def test_vip_logo_detail_composites_transparent_pixels_on_white(self):
        source = Image.new("RGBA", (320, 480), (0, 0, 0, 0))
        ImageDraw.Draw(source).rectangle((80, 120, 240, 360), fill=(181, 34, 38, 255))

        with patch("backend.services.vip_organizer_service._load_image", return_value=source):
            rendered = _render_slot_image("4.jpg", [11], {})

        self.assertIsNotNone(rendered)
        assert rendered is not None
        self.assertEqual(rendered.getpixel((20, 20)), (255, 255, 255))
        self.assertEqual(rendered.getpixel((400, 400)), (181, 34, 38))

    def test_interior_slot_enlarges_a_small_subject_on_a_white_studio_frame(self):
        source = Image.new("RGB", (400, 600), "white")
        ImageDraw.Draw(source).rectangle((120, 85, 365, 540), fill="#252525")

        with patch("backend.services.vip_organizer_service._load_image", return_value=source):
            rendered = _render_slot_image("15.jpg", [12], {})

        self.assertIsNotNone(rendered)
        assert rendered is not None
        foreground = ImageChops.difference(rendered, Image.new("RGB", rendered.size, "white")).getbbox()
        self.assertIsNotNone(foreground)
        assert foreground is not None
        self.assertGreaterEqual(foreground[3] - foreground[1], 700)
        self.assertAlmostEqual((foreground[0] + foreground[2]) / 2, 400, delta=2)
        self.assertAlmostEqual((foreground[1] + foreground[3]) / 2, 400, delta=2)

    def test_interior_slot_keeps_a_full_bleed_detail_frame_unchanged(self):
        source = Image.new("RGB", (800, 800), "#7fa1bd")
        ImageDraw.Draw(source).rectangle((0, 260, 800, 800), fill="#8a6548")

        with patch("backend.services.vip_organizer_service._load_image", return_value=source):
            rendered = _render_slot_image("15.jpg", [12], {})

        self.assertIsNotNone(rendered)
        assert rendered is not None
        self.assertIsNone(ImageChops.difference(rendered, source).getbbox())

    def test_jd_fourth_slot_enlarges_white_border_details_but_keeps_full_bleed_frames(self):
        small = self._small_catalog_product()
        full_bleed = Image.new("RGB", (800, 800), "#7fa1bd")
        ImageDraw.Draw(full_bleed).rectangle((0, 260, 800, 800), fill="#8a6548")

        with patch("backend.services.vip_organizer_service._load_image", return_value=small):
            enlarged = _render_slot_image("4.jpg", [11], {}, platform="jd")
        with patch("backend.services.vip_organizer_service._load_image", return_value=full_bleed):
            unchanged = _render_slot_image("4.jpg", [12], {}, platform="jd")

        self.assertIsNotNone(enlarged)
        self.assertIsNotNone(unchanged)
        assert enlarged is not None and unchanged is not None
        pixels = np.asarray(enlarged)
        foreground = (
            (pixels[:, :, 0] > 150)
            & (pixels[:, :, 0] < 225)
            & (pixels[:, :, 1] < 150)
            & (pixels[:, :, 2] < 170)
        )
        bbox = Image.fromarray((foreground * 255).astype(np.uint8), mode="L").getbbox()
        self.assertIsNotNone(bbox)
        assert bbox is not None
        self.assertGreaterEqual(bbox[2] - bbox[0], 690)
        self.assertEqual(unchanged.getpixel((400, 400)), full_bleed.getpixel((400, 400)))
        self.assertEqual(unchanged.getpixel((700, 700)), full_bleed.getpixel((700, 700)))

    def test_jd_comparison_keeps_tall_handle_product_below_logo_clearance(self):
        cutout = Image.new("RGBA", (440, 700), (0, 0, 0, 0))
        draw = ImageDraw.Draw(cutout)
        draw.arc((120, 20, 320, 360), 180, 360, fill=(30, 30, 30, 255), width=24)
        draw.rectangle((45, 250, 395, 680), fill=(70, 70, 70, 255))
        body = (45, 250, 395, 680)
        product_info = {"product_length": "200", "product_height": "140"}

        unconstrained = _jd_size_product_layout(
            cutout,
            body,
            (800, 800),
            product_info,
            None,
            enforce_logo_clearance=False,
        )
        constrained = _jd_size_product_layout(cutout, body, (800, 800), product_info, None)

        self.assertLess(unconstrained["paste_y"], 195)
        self.assertEqual(constrained["paste_y"], 195)
        self.assertGreater(constrained["paste_y"], unconstrained["paste_y"])
        self.assertEqual(constrained["body_box"][1] - unconstrained["body_box"][1], 77)

    def test_jd_second_slot_keeps_handles_below_logo_safe_line(self):
        tote = Image.new("RGBA", (440, 700), (0, 0, 0, 0))
        draw = ImageDraw.Draw(tote)
        draw.arc((120, 20, 320, 360), 180, 360, fill=(30, 30, 30, 255), width=24)
        draw.rectangle((45, 250, 395, 680), fill=(70, 70, 70, 255))

        with patch("backend.services.vip_organizer_service._load_image", return_value=tote):
            square = _render_slot_image("2.jpg", [1], {}, platform="jd", target_folder="800")
            portrait = _render_slot_image("2.jpg", [1], {}, platform="jd", target_folder="750")
            raised = _render_slot_image(
                "2.jpg",
                [1],
                {},
                [{"offset_y": -0.2}],
                platform="jd",
                target_folder="800",
            )

        self.assertIsNotNone(square)
        self.assertIsNotNone(portrait)
        self.assertIsNotNone(raised)
        assert square is not None and portrait is not None and raised is not None

        def product_top(image: Image.Image, left: int) -> int:
            crop = image.crop((left, 0, image.width, image.height))
            bbox = ImageChops.difference(crop, Image.new("RGB", crop.size, "white")).getbbox()
            self.assertIsNotNone(bbox)
            assert bbox is not None
            return bbox[1]

        square_top = product_top(square, 250)
        portrait_top = product_top(portrait, 260)
        raised_top = product_top(raised, 250)
        self.assertGreaterEqual(square_top, 162)
        self.assertGreaterEqual(portrait_top, 175)
        self.assertLessEqual(square_top, 180)
        self.assertLessEqual(portrait_top, 190)
        self.assertLess(raised_top, square_top - 50)

    def test_slot_map_links_the_two_model_output_sizes(self):
        mapped = _slot_map([
            {
                "file_name": "1.jpg",
                "image_ids": [7],
                "adjustments": [{"zoom": 1.2, "offset_x": 0.1}],
            },
            {
                "file_name": "50.jpg",
                "image_ids": [9],
                "adjustments": [{"zoom": 0.8, "offset_y": -0.1}],
            },
            {"file_name": "2.jpg", "image_ids": [3]},
        ])

        self.assertEqual(mapped["1.jpg"]["image_ids"], [7])
        self.assertEqual(mapped["50.jpg"]["image_ids"], [7])
        self.assertEqual(mapped["2.jpg"]["image_ids"], [3])
        self.assertEqual(mapped["1.jpg"]["adjustments"][0]["zoom"], 1.2)
        self.assertEqual(mapped["50.jpg"]["adjustments"][0]["zoom"], 0.8)

    def test_manual_adjustment_moves_and_scales_without_changing_source_color(self):
        source = Image.new("RGB", (800, 800), "white")
        ImageDraw.Draw(source).rectangle((250, 250, 550, 550), fill="#b52226")
        adjustment = {
            "zoom": 1.35,
            "offset_x": 0.16,
            "offset_y": -0.08,
            "crop_x": 0,
            "crop_y": 0,
            "crop_width": 1,
            "crop_height": 1,
        }

        with patch("backend.services.vip_organizer_service._load_image", return_value=source):
            automatic = _render_slot_image("4.jpg", [11], {})
            adjusted = _render_slot_image("4.jpg", [11], {}, [adjustment])

        self.assertIsNotNone(automatic)
        self.assertIsNotNone(adjusted)
        assert automatic is not None and adjusted is not None
        white = Image.new("RGB", adjusted.size, "white")
        automatic_bbox = ImageChops.difference(automatic, white).getbbox()
        adjusted_bbox = ImageChops.difference(adjusted, white).getbbox()
        self.assertIsNotNone(automatic_bbox)
        self.assertIsNotNone(adjusted_bbox)
        assert automatic_bbox is not None and adjusted_bbox is not None
        self.assertGreater(adjusted_bbox[2] - adjusted_bbox[0], automatic_bbox[2] - automatic_bbox[0])
        self.assertGreater((adjusted_bbox[0] + adjusted_bbox[2]) / 2, (automatic_bbox[0] + automatic_bbox[2]) / 2)
        self.assertEqual(adjusted.getpixel((400, 400)), (181, 34, 38))

    def test_tag_certificate_keeps_the_complete_original_layout(self):
        source = Image.new("RGB", (400, 600), "white")
        draw = ImageDraw.Draw(source)
        draw.rectangle((150, 30, 250, 65), fill=(180, 20, 30))
        draw.rectangle((35, 145, 365, 330), fill=(20, 80, 160))
        draw.rectangle((55, 430, 345, 500), fill=(20, 150, 70))
        draw.rectangle((130, 545, 270, 575), fill=(180, 20, 170))

        rendered = _tag_certificate_page(source)

        self.assertEqual(rendered.size, (750, 750))
        # The complete portrait image is scaled as one layer. Its internal
        # whitespace and every section, including the price, remain intact.
        pixels = np.asarray(rendered)
        self.assertGreater(np.count_nonzero((pixels[:, :, 0] > 140) & (pixels[:, :, 1] < 70)), 100)
        self.assertGreater(np.count_nonzero((pixels[:, :, 2] > 130) & (pixels[:, :, 0] < 80)), 100)
        non_white = ImageChops.difference(rendered, Image.new("RGB", rendered.size, "white")).getbbox()
        self.assertIsNotNone(non_white)
        assert non_white is not None
        self.assertAlmostEqual(non_white[0], 166, delta=3)
        self.assertAlmostEqual(non_white[2], 585, delta=3)
        self.assertLess(non_white[1], 45)
        self.assertGreater(non_white[3], 715)

    def test_tag_certificate_manual_crop_removes_only_the_selected_price_area(self):
        source = Image.new("RGB", (400, 600), "white")
        draw = ImageDraw.Draw(source)
        draw.rectangle((150, 30, 250, 65), fill=(180, 20, 30))
        draw.rectangle((35, 145, 365, 330), fill=(20, 80, 160))
        draw.rectangle((55, 430, 345, 500), fill=(20, 150, 70))
        draw.rectangle((130, 545, 270, 575), fill=(180, 20, 170))
        adjustment = {
            "crop_x": 0,
            "crop_y": 0,
            "crop_width": 1,
            "crop_height": 0.86,
            "zoom": 1,
            "offset_x": 0,
            "offset_y": 0,
        }

        rendered = _tag_certificate_page(source, adjustment)
        pixels = np.asarray(rendered)

        title_pixels = (
            (pixels[:, :, 0] > 140)
            & (pixels[:, :, 1] < 70)
            & (pixels[:, :, 2] < 90)
        )
        price_pixels = (
            (pixels[:, :, 0] > 140)
            & (pixels[:, :, 1] < 80)
            & (pixels[:, :, 2] > 120)
        )
        self.assertGreater(np.count_nonzero(title_pixels), 100)
        self.assertEqual(np.count_nonzero(price_pixels), 0)

    def test_slot_selection_keeps_semi_side_separate_from_front(self):
        samples = [
            {"id": 1, **metrics(object_ratio=1.19, foreground_ratio=0.16, foreground_fill_ratio=0.75, bbox_ratio=0.215)},
            {"id": 2, **metrics(object_ratio=0.62, main_component_ratio=1.31, foreground_ratio=0.16, foreground_fill_ratio=0.72, bbox_ratio=0.229)},
            {"id": 3, **metrics(object_ratio=1.26, foreground_ratio=0.15, foreground_fill_ratio=0.73, bbox_ratio=0.212, center_gold_ratio=0.006)},
            {"id": 4, **metrics(object_ratio=0.80, foreground_ratio=0.10, foreground_fill_ratio=0.51, bbox_ratio=0.193, center_gold_ratio=0.14)},
            {"id": 5, **metrics(alpha_ratio=0.4, object_ratio=1.31, bbox_ratio=0.67)},
        ]
        for sample in samples:
            sample.update({"file_name": f"{sample['id']}.jpg", "file_path": f"{sample['id']}.jpg"})
        lookup = {sample["id"]: sample for sample in samples}

        with (
            patch("backend.services.vip_organizer_service._validate_session_assets"),
            patch("backend.services.vip_organizer_service._uploaded_rows", side_effect=lambda ids: [lookup[item] for item in ids]),
            patch("backend.services.vip_organizer_service._image_metrics", side_effect=lambda row: dict(row)),
        ):
            result = analyze_assets("session", [1, 2, 3, 4, 5], [], [])
            jd_result = analyze_assets("session", [1, 2, 3, 4, 5], [], [], platform="jd")

        slots = {slot["file_name"]: slot["image_ids"] for slot in result["slots"]}
        jd_slots = {slot["file_name"]: slot["image_ids"] for slot in jd_result["slots"]}
        self.assertEqual(slots["2.jpg"], [1])
        self.assertEqual(slots["401.jpg"], [5])
        self.assertEqual(slots["606.jpg"], [2, 1, 3, 4])
        self.assertEqual(jd_slots["5.jpg"], [5])


if __name__ == "__main__":
    unittest.main()
