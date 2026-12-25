import zipfile
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import numpy as np
from PIL import Image, ImageChops, ImageDraw

from backend.services import vip_organizer_service as service


def test_jd_export_uses_separate_800_and_750_folders(tmp_path, monkeypatch):
    monkeypatch.setattr(service, "_session_result_dir", lambda _session_id: tmp_path)
    monkeypatch.setattr(service, "_validate_slot_map", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(service, "_assert_session_active", lambda _session_id: None)
    monkeypatch.setattr(service, "_session_write_checkpoint", lambda _session_id: None)
    monkeypatch.setattr(
        service,
        "_render_slot_image",
        lambda *_args, **_kwargs: Image.new("RGB", (32, 32), "white"),
    )

    slots = [
        {"file_name": file_name, "image_ids": [1], "adjustments": []}
        for file_name, *_ in service.JD_SLOT_DEFINITIONS
    ]
    session_id = "a" * 32
    result = service._export_package(
        session_id, slots, {"product_length": "185", "product_height": "150"}, "jd"
    )
    export_id = result["download_url"].split("/")[-2]
    zip_path = service.export_zip(session_id, export_id)

    with zipfile.ZipFile(zip_path) as archive:
        names = set(archive.namelist())
        assert archive.testzip() is None
        assert all(item.compress_type == zipfile.ZIP_STORED for item in archive.infolist())

    expected_800 = {
        "800/0-无logo.jpg",
        "800/1.jpg",
        "800/2.jpg",
        "800/3.jpg",
        "800/4.jpg",
        "800/5.jpg",
        "800/透明.png",
    }
    expected_750 = {f"750/{index}.jpg" for index in range(1, 6)}

    assert names == expected_800 | expected_750
    assert all(name.startswith(("800/", "750/")) for name in names)


def test_batch_download_exports_only_current_platform_files_without_zip(tmp_path, monkeypatch):
    monkeypatch.setattr(service, "_session_result_dir", lambda _: tmp_path)
    monkeypatch.setattr(service, "_validate_slot_map", lambda *_: None)
    monkeypatch.setattr(service, "_assert_session_active", lambda _: None)
    monkeypatch.setattr(service, "_session_write_checkpoint", lambda _: None)
    monkeypatch.setattr(
        service, "_render_slot_image",
        lambda name, *_: Image.new("RGB", (24, 24), "white") if name in {"401.jpg", "5.jpg"} else None,
    )
    info = {"product_length": "185", "product_height": "150", "product_thickness": "65"}
    for platform, expected in (("vip", {"401.jpg"}), ("jd", {"800/5.jpg", "750/5.jpg"})):
        result = service._export_package("a" * 32, [], info, platform, include_zip=False)
        assert result["download_url"] is None
        assert result["generated_count"] == len(expected)
        assert {url.split("/files/")[1] for url in result["previews"]} == expected
        assert result["missing"]
        for url in result["previews"]:
            path = tmp_path / url.split("/exports/")[1].split("/", 1)[1].replace("/files/", "/")
            with Image.open(path) as image:
                assert image.size == (24, 24)
    assert not list(tmp_path.glob("*.zip"))


def _dark_pixel_bbox(image: Image.Image) -> tuple[int, int, int, int]:
    pixels = np.asarray(image.convert("RGB"))
    mask = pixels.mean(axis=2) < 245
    ys, xs = np.where(mask)
    return int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1


def _bright_pixel_bbox(image: Image.Image) -> tuple[int, int, int, int]:
    pixels = np.asarray(image.convert("RGB"))
    mask = pixels.mean(axis=2) > 50
    ys, xs = np.where(mask)
    return int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1


def _red_pixel_bbox(image: Image.Image) -> tuple[int, int, int, int]:
    pixels = np.asarray(image.convert("RGB"))
    mask = (
        (pixels[:, :, 0] > 150)
        & (pixels[:, :, 1] < 100)
        & (pixels[:, :, 2] < 100)
    )
    ys, xs = np.where(mask)
    return int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1


def test_jd_logo_matches_example_geometry():
    canvas_800 = Image.new("RGB", (800, 800), "white")
    service._draw_jd_elle_logo(canvas_800, canvas_800.size)
    assert _dark_pixel_bbox(canvas_800) == (32, 38, 222, 98)

    canvas_750 = Image.new("RGB", (750, 1000), "white")
    service._draw_jd_elle_logo(canvas_750, canvas_750.size)
    assert _dark_pixel_bbox(canvas_750) == (56, 45, 246, 105)


def test_jd_white_logo_uses_the_same_geometry():
    canvas_800 = Image.new("RGB", (800, 800), "#222222")
    service._draw_jd_elle_logo(canvas_800, canvas_800.size, "white")
    assert _bright_pixel_bbox(canvas_800) == (32, 38, 222, 98)

    canvas_750 = Image.new("RGB", (750, 1000), "#222222")
    service._draw_jd_elle_logo(canvas_750, canvas_750.size, "white")
    assert _bright_pixel_bbox(canvas_750) == (56, 45, 246, 105)


def test_jd_logo_layers_use_the_supplied_templates_exactly():
    for color, path in (("black", service.JD_LOGO_BLACK_PATH), ("white", service.JD_LOGO_WHITE_PATH)):
        with Image.open(path) as source:
            expected = source.convert("RGBA").resize((190, 60), Image.Resampling.LANCZOS)
        actual = service._jd_elle_logo_layer(color)
        assert np.array_equal(np.asarray(actual), np.asarray(expected))


def test_jd_logo_color_is_stored_per_output_slot():
    slot_map = service._slot_map(
        [
            {"file_name": "0-无logo.jpg", "image_ids": [1], "adjustments": []},
            {"file_name": "1.jpg", "image_ids": [1], "adjustments": [], "logo_color": "white"},
            {"file_name": "2.jpg", "image_ids": [2], "adjustments": []},
        ],
        "jd",
    )

    assert slot_map["1.jpg"]["logo_color"] == "white"
    assert slot_map["2.jpg"]["logo_color"] == "black"


def test_jd_folder_adjustments_are_normalized_and_kept_separately():
    slot_map = service._slot_map(
        [
            {
                "file_name": "2.jpg",
                "image_ids": [2],
                "adjustments": [{"zoom": 1.0}],
                "folder_adjustments": {
                    "800": [{"zoom": 1.24, "offset_x": 0.12}],
                    "750": [{"zoom": 0.91, "offset_y": -0.08}],
                    "unknown": [{"zoom": 9}],
                },
            }
        ],
        "jd",
    )

    slot = slot_map["2.jpg"]
    assert set(slot["folder_adjustments"]) == {"800", "750"}
    assert service._slot_adjustments_for_folder(slot, "800")[0]["zoom"] == 1.24
    assert service._slot_adjustments_for_folder(slot, "800")[0]["offset_x"] == 0.12
    assert service._slot_adjustments_for_folder(slot, "750")[0]["zoom"] == 0.91
    assert service._slot_adjustments_for_folder(slot, "750")[0]["offset_y"] == -0.08


def test_jd_logo_colors_are_kept_separately_per_folder():
    slot_map = service._slot_map(
        [
            {
                "file_name": "1.jpg",
                "image_ids": [1],
                "adjustments": [],
                "logo_color": "black",
                "folder_logo_colors": {
                    "800": "white",
                    "750": "black",
                    "unknown": "white",
                },
            }
        ],
        "jd",
    )

    slot = slot_map["1.jpg"]
    assert slot["folder_logo_colors"] == {"800": "white", "750": "black"}
    assert service._slot_logo_color_for_folder(slot, "800") == "white"
    assert service._slot_logo_color_for_folder(slot, "750") == "black"
    assert service._slot_logo_color_for_folder(slot, "other") == "black"


def test_jd_export_uses_the_logo_color_for_each_folder():
    captured: dict[str, str] = {}

    def render_slot(
        file_name,
        _image_ids,
        _product_info,
        _adjustments,
        _platform,
        target_folder,
        logo_color,
    ):
        if file_name == "1.jpg":
            captured[target_folder] = logo_color
        return Image.new("RGB", (32, 32), "white")

    slots = [
        {
            "file_name": file_name,
            "image_ids": [1],
            "adjustments": [],
            **(
                {
                    "logo_color": "black",
                    "folder_logo_colors": {"800": "white", "750": "black"},
                }
                if file_name == "1.jpg"
                else {}
            ),
        }
        for file_name, *_ in service.JD_SLOT_DEFINITIONS
    ]
    with (
        TemporaryDirectory() as temporary_directory,
        patch.object(service, "_session_result_dir", return_value=Path(temporary_directory)),
        patch.object(service, "_validate_slot_map"),
        patch.object(service, "_assert_session_active"),
        patch.object(service, "_session_write_checkpoint"),
        patch.object(service, "_render_slot_image", side_effect=render_slot),
    ):
        service._export_package(
            "a" * 32,
            slots,
            {"product_length": "200", "product_height": "140"},
            "jd",
        )

    assert captured == {"800": "white", "750": "black"}


def test_jd_export_uses_the_adjustments_for_each_target_folder(tmp_path, monkeypatch):
    captured: dict[str, list[dict]] = {}
    monkeypatch.setattr(service, "_session_result_dir", lambda _session_id: tmp_path)
    monkeypatch.setattr(service, "_validate_slot_map", lambda *_args, **_kwargs: None)
    monkeypatch.setattr(service, "_assert_session_active", lambda _session_id: None)
    monkeypatch.setattr(service, "_session_write_checkpoint", lambda _session_id: None)

    def render_slot(
        file_name,
        _image_ids,
        _product_info,
        adjustments,
        _platform,
        target_folder,
        _logo_color,
    ):
        if file_name == "2.jpg":
            captured[target_folder] = adjustments
        return Image.new("RGB", (32, 32), "white")

    monkeypatch.setattr(service, "_render_slot_image", render_slot)
    slots = [
        {
            "file_name": file_name,
            "image_ids": [1],
            "adjustments": [{"zoom": 1.0}],
            **(
                {
                    "folder_adjustments": {
                        "800": [{"zoom": 1.28, "offset_x": 0.11}],
                        "750": [{"zoom": 0.94, "offset_x": -0.07}],
                    }
                }
                if file_name == "2.jpg"
                else {}
            ),
        }
        for file_name, *_ in service.JD_SLOT_DEFINITIONS
    ]

    service._export_package(
        "a" * 32,
        slots,
        {"product_length": "200", "product_height": "140"},
        "jd",
    )

    assert captured["800"][0]["zoom"] == 1.28
    assert captured["800"][0]["offset_x"] == 0.11
    assert captured["750"][0]["zoom"] == 0.94
    assert captured["750"][0]["offset_x"] == -0.07


def test_jd_logo_detail_fills_the_canvas_without_white_border():
    source = Image.new("RGB", (800, 800), (181, 34, 38))
    with patch.object(service, "_load_image", return_value=source):
        rendered = service._render_jd_slot_image("3.jpg", [1], {}, [])

    assert rendered is not None
    assert rendered.size == (800, 800)
    assert rendered.getpixel((2, 400)) == (181, 34, 38)
    assert rendered.getpixel((797, 400)) == (181, 34, 38)


def test_jd_logo_detail_manual_offset_moves_the_image_horizontally():
    source = Image.new("RGB", (800, 800), "white")
    ImageDraw.Draw(source).rectangle((300, 300, 499, 499), fill="black")
    with (
        patch.object(service, "_load_image", return_value=source),
        patch.object(service, "_draw_jd_elle_logo"),
    ):
        automatic = service._render_jd_slot_image("3.jpg", [1], {}, [])
        moved_left = service._render_jd_slot_image("3.jpg", [1], {}, [{"offset_x": -0.25}])
        moved_right = service._render_jd_slot_image("3.jpg", [1], {}, [{"offset_x": 0.25}])

    assert automatic is not None
    assert moved_left is not None
    assert moved_right is not None
    assert _dark_pixel_bbox(automatic) == (300, 300, 500, 500)
    assert _dark_pixel_bbox(moved_left) == (100, 300, 300, 500)
    assert _dark_pixel_bbox(moved_right) == (500, 300, 700, 500)


def test_jd_model_manual_offset_moves_freely_on_both_axes():
    source = Image.new("RGB", (800, 800), "white")
    ImageDraw.Draw(source).rectangle((300, 300, 499, 499), fill="black")
    with patch.object(service, "_draw_jd_elle_logo"):
        automatic = service._jd_model_page(source, (800, 800), None, with_logo=True)
        moved = service._jd_model_page(
            source,
            (800, 800),
            {"offset_x": -0.25, "offset_y": -0.25},
            with_logo=True,
        )

    assert _dark_pixel_bbox(automatic) == (300, 300, 500, 500)
    assert _dark_pixel_bbox(moved) == (100, 100, 300, 300)


def test_jd_product_first_manual_move_starts_from_automatic_position():
    source = Image.new("RGBA", (300, 430), (0, 0, 0, 0))
    draw = ImageDraw.Draw(source)
    draw.arc((70, 10, 230, 250), 180, 360, fill=(35, 35, 35, 255), width=12)
    draw.rounded_rectangle((45, 145, 255, 410), radius=18, fill=(45, 45, 45, 255))

    with (
        patch.object(service, "_product_cutout", return_value=source),
        patch.object(service, "_draw_jd_elle_logo"),
    ):
        automatic = service._jd_product_page(source, (800, 800), None)
        moved = service._jd_product_page(source, (800, 800), {"offset_y": -0.01})

    automatic_box = _dark_pixel_bbox(automatic)
    moved_box = _dark_pixel_bbox(moved)
    assert moved_box[0] == automatic_box[0]
    assert moved_box[2] == automatic_box[2]
    assert -8 <= moved_box[1] - automatic_box[1] <= -4
    assert -8 <= moved_box[3] - automatic_box[3] <= -4


def test_jd_product_zoom_keeps_body_bottom_anchor_for_both_folders_and_shapes():
    wide = Image.new("RGBA", (500, 300), (0, 0, 0, 0))
    ImageDraw.Draw(wide).rectangle(
        (20, 40, 479, 279),
        fill=(220, 20, 20, 255),
    )
    long_handle = Image.new("RGBA", (300, 430), (0, 0, 0, 0))
    long_handle_draw = ImageDraw.Draw(long_handle)
    long_handle_draw.arc(
        (70, 10, 230, 250),
        180,
        360,
        fill=(20, 20, 20, 255),
        width=12,
    )
    long_handle_draw.rounded_rectangle(
        (45, 145, 255, 410),
        radius=18,
        fill=(220, 20, 20, 255),
    )
    cases = (
        (
            wide,
            (20, 40, 480, 280),
            0.0,
            {
                (800, 800): (124, 256, 676, 544),
                (750, 1000): (122, 367, 628, 631),
            },
        ),
        (
            long_handle,
            (45, 145, 256, 411),
            1.0,
            {
                (800, 800): (261, 353, 538, 702),
                (750, 1000): (189, 430, 560, 896),
            },
        ),
    )
    zooms = (0.77, 0.78, 0.79, 1.0, 1.05, 1.20)

    for source, body_box, handle_lift, expected_defaults in cases:
        for output_size in ((800, 800), (750, 1000)):
            with (
                patch.object(service, "_product_cutout", return_value=source),
                patch.object(service, "_info_measurement_bbox", return_value=body_box),
                patch.object(service, "_handle_visual_lift", return_value=handle_lift),
                patch.object(service, "_draw_jd_elle_logo"),
            ):
                boxes = [
                    _red_pixel_bbox(service._jd_product_page(
                        source,
                        output_size,
                        None if zoom == 1.0 else {"zoom": zoom},
                    ))
                    for zoom in zooms
                ]

            default_box = boxes[zooms.index(1.0)]
            assert all(
                abs(actual - expected) <= 1
                for actual, expected in zip(
                    default_box,
                    expected_defaults[output_size],
                )
            )
            # The 77/78/79% steps exercise the former constraint boundary.
            # The visible bag body must keep one horizontal centre and one
            # bottom baseline while its size changes monotonically.
            centers_x = [(box[0] + box[2]) / 2 for box in boxes]
            bottoms = [box[3] for box in boxes]
            tops = [box[1] for box in boxes]
            widths = [box[2] - box[0] for box in boxes]
            assert max(centers_x) - min(centers_x) <= 1
            assert max(bottoms) - min(bottoms) <= 2
            assert tops == sorted(tops, reverse=True)
            assert widths == sorted(widths)


def test_auto_handle_product_slots_keep_one_body_bottom_zoom_anchor():
    wide = Image.new("RGBA", (500, 300), (0, 0, 0, 0))
    ImageDraw.Draw(wide).rectangle(
        (20, 40, 479, 279),
        fill=(220, 20, 20, 255),
    )
    long_handle = Image.new("RGBA", (300, 430), (0, 0, 0, 0))
    long_handle_draw = ImageDraw.Draw(long_handle)
    long_handle_draw.arc(
        (70, 10, 230, 250),
        180,
        360,
        fill=(20, 20, 20, 255),
        width=12,
    )
    long_handle_draw.rounded_rectangle(
        (45, 145, 255, 410),
        radius=18,
        fill=(220, 20, 20, 255),
    )
    jd_transparent_name = service.JD_SLOT_DEFINITIONS[-1][0]
    renderers = (
        (
            "vip-2",
            lambda adjustment: service._render_slot_image(
                "2.jpg", [1], {}, [adjustment] if adjustment else [],
            ),
        ),
        (
            "vip-3",
            lambda adjustment: service._render_slot_image(
                "3.jpg", [1], {}, [adjustment] if adjustment else [],
            ),
        ),
        (
            "vip-30",
            lambda adjustment: service._render_slot_image(
                "30.png", [1], {}, [adjustment] if adjustment else [],
            ),
        ),
        (
            "jd-transparent",
            lambda adjustment: service._render_slot_image(
                jd_transparent_name,
                [1],
                {},
                [adjustment] if adjustment else [],
                platform="jd",
            ),
        ),
    )
    cases = (
        (
            wide,
            (20, 40, 480, 280),
            0.0,
            {
                "vip-2": (142, 290, 658, 558),
                "vip-3": (142, 290, 658, 558),
                "vip-30": (140, 287, 660, 561),
                "jd-transparent": (140, 287, 660, 561),
            },
        ),
        (
            long_handle,
            (45, 145, 256, 411),
            1.0,
            {
                "vip-2": (267, 332, 532, 666),
                "vip-3": (267, 321, 532, 655),
                "vip-30": (264, 318, 535, 658),
                "jd-transparent": (264, 318, 535, 658),
            },
        ),
    )
    zooms = (0.77, 0.78, 0.79, 1.0, 1.05, 1.20)

    for source, body_box, handle_lift, expected_defaults in cases:
        with (
            patch.object(service, "_load_image", return_value=source),
            patch.object(service, "_product_cutout", return_value=source),
            patch.object(service, "_info_measurement_bbox", return_value=body_box),
            patch.object(service, "_handle_visual_lift", return_value=handle_lift),
            patch.object(service, "_draw_jd_elle_logo"),
        ):
            for slot_name, render in renderers:
                boxes = [
                    _red_pixel_bbox(render(
                        None if zoom == 1.0 else {"zoom": zoom},
                    ))
                    for zoom in zooms
                ]

                # Lock in the exact automatic layout that existed before the
                # stable anchor was applied. Zooming must not alter 100%.
                default_box = boxes[zooms.index(1.0)]
                assert all(
                    abs(actual - expected) <= 1
                    for actual, expected in zip(
                        default_box,
                        expected_defaults[slot_name],
                    )
                )
                centers_x = [(box[0] + box[2]) / 2 for box in boxes]
                bottoms = [box[3] for box in boxes]
                tops = [box[1] for box in boxes]
                widths = [box[2] - box[0] for box in boxes]
                # Resampling an odd-sized body can move either raster edge by
                # one pixel even though the geometric centre is unchanged.
                assert max(centers_x) - min(centers_x) <= 2
                assert max(bottoms) - min(bottoms) <= 2
                assert tops == sorted(tops, reverse=True)
                assert widths == sorted(widths)


def test_jd_long_handle_product_and_transparent_slots_are_lifted():
    source = Image.new("RGBA", (300, 430), (0, 0, 0, 0))
    draw = ImageDraw.Draw(source)
    draw.arc((70, 10, 230, 250), 180, 360, fill=(35, 35, 35, 255), width=12)
    draw.rounded_rectangle((45, 145, 255, 410), radius=18, fill=(45, 45, 45, 255))

    with (
        patch.object(service, "_load_image", return_value=source),
        patch.object(service, "_product_cutout", return_value=source),
        patch.object(service, "_draw_jd_elle_logo"),
    ):
        product = service._render_jd_slot_image("2.jpg", [1], {}, [])
        transparent = service._render_jd_slot_image("透明.png", [1], {}, [])

    assert product is not None
    assert transparent is not None
    product_box = _dark_pixel_bbox(product)
    transparent_box = transparent.getchannel("A").getbbox()
    assert transparent_box is not None
    assert 168 <= product_box[1] <= 175
    assert (transparent_box[1] + transparent_box[3]) / 2 < (170 + 710) / 2


def test_jd_interior_detail_fills_the_canvas_without_white_border():
    source = Image.new("RGB", (800, 800), (181, 34, 38))
    with patch.object(service, "_load_image", return_value=source):
        rendered = service._render_jd_slot_image("4.jpg", [1], {}, [])

    assert rendered is not None
    assert rendered.size == (800, 800)
    assert rendered.getpixel((2, 400)) == (181, 34, 38)
    assert rendered.getpixel((797, 400)) == (181, 34, 38)


def test_jd_single_model_preview_does_not_create_vip_model_slot():
    slot_map = service._slot_map(
        [{"file_name": "1.jpg", "image_ids": [7], "adjustments": [], "logo_color": "white"}],
        "jd",
    )

    assert slot_map["1.jpg"]["image_ids"] == [7]
    assert "50.jpg" not in slot_map


def test_manual_crop_switches_cover_templates_to_contain():
    assert service._crop_aware_mode(None, "cover") == "cover"
    assert service._crop_aware_mode({"crop_y": 0.1, "crop_height": 0.8}, "cover") == "contain"


def test_401_manual_product_layer_can_move_outside_original_box():
    source = Image.new("RGBA", (20, 20), (210, 20, 20, 255))
    clipped = Image.new("RGB", (100, 100), "white")
    floating = Image.new("RGB", (100, 100), "white")
    adjustment = {"offset_y": 1.0}

    service._paste_product(clipped, source, (40, 40, 60, 60), adjustment)
    service._paste_product_floating(floating, source, (40, 40, 60, 60), adjustment)

    assert clipped.getpixel((50, 70)) == (255, 255, 255)
    assert floating.getpixel((50, 70))[0] > floating.getpixel((50, 70))[1]


def test_expanded_safe_boxes_match_editor_padding_rules():
    assert service._expanded_safe_box((120, 170, 680, 710), (800, 800)) == (76, 126, 724, 754)
    assert service._expanded_safe_box((78, 195, 323, 365), (750, 750), padding_ratio=0.06) == (33, 150, 368, 410)


def test_jd_shape_profiles_cover_extreme_and_common_handbag_proportions():
    assert service._jd_product_shape_profile(80, 200)[0] == "very_tall"
    assert service._jd_product_shape_profile(130, 200)[0] == "tall"
    assert service._jd_product_shape_profile(200, 200)[0] == "balanced"
    assert service._jd_product_shape_profile(320, 200)[0] == "wide"
    assert service._jd_product_shape_profile(430, 200)[0] == "very_wide"
    assert service._jd_product_shape_profile(200, 200, physical_ratio=3.0)[0] == "very_wide"
    assert service._jd_product_shape_profile(300, 160, physical_ratio=0.45)[0] == "tall"


def test_jd_phone_comparison_waits_for_length_and_height():
    assert not service._jd_size_dimensions_ready({})
    assert not service._jd_size_dimensions_ready({"product_length": "200"})
    assert service._jd_size_dimensions_ready({"product_length": "200", "product_height": "140"})


def test_vip_info_page_waits_for_all_dimensions_and_formats_mm():
    assert not service._vip_info_ready({})
    assert not service._vip_info_ready({"product_length": "195"})
    assert not service._vip_info_ready({"product_length": "195", "product_height": "140"})
    assert service._vip_info_ready({
        "product_length": "195",
        "product_height": "140",
        "product_thickness": "55",
    })
    assert service._vip_info_ready({
        "product_length": "195",
        "product_height": "140",
        "product_width": "55",
    })
    assert service._dimension_mm("195") == "195mm"
    assert service._dimension_mm("195.55") == "195.6mm"
    assert service._dimension_mm("195.25") == "195.3mm"
    assert service._dimension_mm("2.55") == "2.6mm"
    assert service._dimension_mm(".5") == "0.5mm"


def test_dimension_parser_rejects_non_positive_or_mixed_values():
    for value in (None, "", "0", "0.0", "-5", "+5", "1e2", "NaN", "inf", "195mm", "19.5cm", "195abc"):
        assert service._dimension_value_mm(value) is None
    assert service._dimension_value_mm(" 195.5 ") == 195.5
    assert service._dimension_value_mm(".5") == 0.5


def test_vip_info_measurement_excludes_sparse_handle():
    layer = Image.new("RGBA", (360, 420), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    draw.arc((105, 20, 255, 230), 180, 360, fill=(30, 30, 30, 255), width=10)
    draw.rectangle((65, 175, 295, 385), fill=(70, 70, 70, 255))

    left, top, right, bottom = service._info_measurement_bbox(layer)

    assert top >= 160
    assert bottom >= 380
    assert left <= 70
    assert right >= 290


def test_vip_info_product_is_clipped_to_editor_safe_area_only():
    source = Image.new("RGBA", (100, 100), (210, 20, 20, 255))
    canvas = Image.new("RGB", (750, 665), "white")
    with (
        patch.object(service, "_product_cutout", return_value=source),
        patch.object(service, "_handle_visual_lift", return_value=0.0),
        patch.object(service, "_jd_product_body_bbox", return_value=(0, 0, 100, 100)),
        patch.object(service, "_info_product_auto_layout", return_value={
            "scale": 1.0,
            "shift_x": 0.0,
            "drop_y": 0.0,
            "edge_pressure": 0.0,
        }),
    ):
        body = service._paste_info_product(
            canvas,
            source,
            {"zoom": 4.0, "offset_x": -0.5},
        )

    assert body[0] < 30
    assert canvas.getpixel((29, 300)) == (255, 255, 255)
    assert canvas.getpixel((30, 300))[0] > canvas.getpixel((30, 300))[1]
    assert canvas.getpixel((719, 300))[0] > canvas.getpixel((719, 300))[1]
    assert canvas.getpixel((720, 300)) == (255, 255, 255)


def test_vip_info_thickness_ruler_may_cross_safe_area_after_product_clip():
    page = service._info_page(
        {
            "product_length": "195",
            "product_height": "140",
            "product_thickness": "55",
        },
        None,
        {"width_ruler_offset_x": 0.3},
    )
    pixels = np.asarray(page)
    assert np.any(pixels[470:570, 721:750] < 245)


def test_vip_info_measurement_excludes_thick_tote_handles():
    layer = Image.new("RGBA", (440, 440), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    draw.arc((120, 20, 320, 285), 180, 360, fill=(30, 30, 30, 255), width=42)
    draw.rectangle((45, 180, 395, 410), fill=(70, 70, 70, 255))

    left, top, right, bottom = service._info_measurement_bbox(layer)

    assert top >= 175
    assert bottom >= 405
    assert left <= 50
    assert right >= 390


def test_measurement_excludes_wide_braided_handle_and_hanging_cords():
    layer = Image.new("RGBA", (420, 740), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    draw.line([(87, 310), (150, 60), (210, 25), (270, 60), (333, 310)], fill="pink", width=32)
    draw.rectangle((10, 310, 409, 639), fill="pink")
    draw.line((210, 630, 270, 727), fill="pink", width=6)
    for measure in (service._info_measurement_bbox, service._jd_product_body_bbox):
        assert measure(layer) == (10, 310, 410, 640)


def test_measurement_recovers_solid_rounded_top_but_stops_at_handle():
    layer = Image.new("RGBA", (400, 460), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    draw.arc((150, 20, 250, 160), 180, 360, fill="black", width=12)
    draw.rounded_rectangle((10, 80, 389, 439), radius=145, fill="brown")
    for measure in (service._info_measurement_bbox, service._jd_product_body_bbox):
        _, top, _, _ = measure(layer)
        assert 80 <= top <= 85


def test_opaque_background_inside_tall_handle_is_not_a_rounded_top():
    layer = Image.new("RGBA", (400, 580), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    draw.rounded_rectangle((110, 15, 290, 280), radius=80, fill="white", outline="black", width=15)
    draw.rectangle((10, 245, 389, 569), fill="black")
    assert service._info_measurement_bbox(layer)[1] == 245
    assert service._handle_visual_lift(layer) == 1.0


def test_dangling_cord_length_ruler_clears_product_and_keeps_its_own_anchor():
    layer = Image.new("RGBA", (300, 500), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    draw.rectangle((10, 90, 289, 399), fill="red")
    draw.line((140, 390, 185, 490), fill="red", width=6)
    info = {"product_length": "200", "product_height": "210", "product_thickness": "60"}
    for size in ((750, 665), (800, 800), (750, 1000)):
        with (
            patch.object(service, "_product_cutout", return_value=layer),
            patch.object(service, "_transform_product_ruler_segment", wraps=service._transform_product_ruler_segment) as transform,
        ):
            def render(adjustment):
                transform.reset_mock()
                if size == (750, 665):
                    page = service._info_page(info, layer, adjustment)
                else:
                    page = service._jd_size_comparison_page(None, size, info, adjustment, prepared_cutout=layer)
                return page, transform.call_args_list[0].args[0][1]

            page, line_y = render(None)
            pixels = np.asarray(page)
            red = (pixels[:, :, 0] > 180) & (pixels[:, :, 1] < 70) & (pixels[:, :, 2] < 70)
            assert line_y >= np.where(red)[0].max() + 9
            if size == (750, 665):
                body = service._paste_info_product(Image.new("RGB", size), layer, None)
                assert line_y < 545
            else:
                body = service._jd_size_product_layout(layer, service._jd_product_body_bbox(layer), size, info, None)["body_box"]
            stored = {f"product_ruler_base_{key}": value for key, value in zip(("left", "top", "right", "bottom"), body)}
            _, moved_line_y = render({**stored, "zoom": 1.15, "offset_y": -0.12})
            assert moved_line_y == line_y


def test_vip_info_measurement_includes_hobo_body_shoulders():
    layer = Image.new("RGBA", (520, 420), (0, 0, 0, 0))
    mask = Image.new("L", layer.size, 0)
    draw = ImageDraw.Draw(mask)
    draw.polygon(
        [
            (25, 75),
            (95, 18),
            (170, 120),
            (260, 165),
            (350, 120),
            (425, 18),
            (495, 75),
            (470, 385),
            (50, 385),
        ],
        fill=255,
    )
    draw.ellipse((125, -35, 395, 180), fill=0)
    layer.paste((70, 80, 90, 255), mask=mask)

    left, top, right, bottom = service._info_measurement_bbox(layer)

    assert top <= 35
    assert bottom >= 380
    assert left <= 55
    assert right >= 465


def test_handle_visual_lift_scales_with_handle_height():
    def handbag(handle_top: int | None) -> Image.Image:
        layer = Image.new("RGBA", (440, 440), (0, 0, 0, 0))
        draw = ImageDraw.Draw(layer)
        if handle_top is not None:
            draw.arc((120, handle_top, 320, 285), 180, 360, fill=(30, 30, 30, 255), width=24)
        draw.rectangle((45, 180, 395, 410), fill=(70, 70, 70, 255))
        return layer

    no_handle = service._handle_visual_lift(handbag(None))
    low_handle = service._handle_visual_lift(handbag(145))
    high_handle = service._handle_visual_lift(handbag(20))
    hobo = Image.new("RGBA", (520, 420), (0, 0, 0, 0))
    hobo_mask = Image.new("L", hobo.size, 0)
    hobo_draw = ImageDraw.Draw(hobo_mask)
    hobo_draw.polygon(
        [(25, 75), (95, 18), (170, 120), (260, 165), (350, 120), (425, 18), (495, 75), (470, 385), (50, 385)],
        fill=255,
    )
    hobo_draw.ellipse((125, -35, 395, 180), fill=0)
    hobo.paste((70, 80, 90, 255), mask=hobo_mask)

    assert no_handle == 0
    assert service._handle_visual_lift(hobo) == 0
    assert 0 <= low_handle < high_handle
    assert high_handle > 0.5


def _vip_info_test_source() -> Image.Image:
    source = Image.new("RGBA", (300, 220), (0, 0, 0, 0))
    draw = ImageDraw.Draw(source)
    draw.arc((90, 10, 210, 135), 180, 360, fill=(40, 40, 40, 255), width=8)
    draw.rectangle((35, 90, 265, 205), fill=(70, 80, 90, 255))
    return source


def test_vip_info_only_product_keeps_all_rulers_fixed():
    source = _vip_info_test_source()
    base_body = service._paste_info_product(Image.new("RGB", (750, 665), "white"), source, None)
    adjusted_body = service._paste_info_product(
        Image.new("RGB", (750, 665), "white"),
        source,
        {"zoom": 1.1, "offset_x": 0.08, "offset_y": -0.04},
    )

    fixed = service._info_ruler_geometry(base_body)
    product_only = service._info_ruler_geometry(base_body)
    fixed_width = service._info_width_ruler_geometry(base_body)

    assert product_only == fixed
    assert fixed_width["segments"][0][0][0] > base_body[2]
    assert fixed_width["segments"][0][0][1] > base_body[3]


def test_vip_info_product_and_rulers_share_zoom_and_movement():
    source = _vip_info_test_source()

    base_body = service._paste_info_product(Image.new("RGB", (750, 665), "white"), source, None)
    adjusted_body = service._paste_info_product(
        Image.new("RGB", (750, 665), "white"),
        source,
        {"zoom": 1.1, "offset_x": 0.08, "offset_y": -0.04},
    )
    base_ruler = service._info_ruler_geometry(base_body)
    adjusted_ruler = service._info_ruler_geometry(adjusted_body)
    base_width = service._info_width_ruler_geometry(base_body)
    product_adjusted_width = service._info_width_ruler_geometry(base_body, {
        "zoom": 1.1,
        "offset_x": 0.08,
        "offset_y": -0.04,
    })
    adjusted_width = service._info_width_ruler_geometry(base_body, {
        "width_ruler_scale": 1.2,
        "width_ruler_offset_x": 0.08,
        "width_ruler_offset_y": -0.04,
    })

    assert adjusted_ruler["right"] - adjusted_ruler["left"] > base_ruler["right"] - base_ruler["left"]
    assert adjusted_ruler["left"] > base_ruler["left"]
    assert adjusted_ruler["top"] < base_ruler["top"]
    assert product_adjusted_width == base_width
    assert adjusted_width["segments"] != base_width["segments"]
    assert adjusted_width["text"] != base_width["text"]


def test_vip_info_rulers_start_with_one_shared_gap():
    body = (360.0, 280.0, 560.0, 470.0)
    ruler = service._info_ruler_geometry(body)
    width_ruler = service._info_width_ruler_geometry(body)
    width_start = width_ruler["segments"][0][0]

    height_gap = ruler["left"] - ruler["vertical_x"]
    length_gap = ruler["horizontal_y"] - ruler["bottom"]
    width_gap = round(((width_start[0] - body[2]) ** 2 + (width_start[1] - body[3]) ** 2) ** 0.5)

    assert height_gap == 34
    assert length_gap == 34
    assert width_gap == 34


def test_vip_info_ruler_gaps_expand_with_linked_product_zoom():
    body = (360.0, 280.0, 560.0, 470.0)
    gap_scale = 1.25
    ruler = service._info_ruler_geometry(body, gap_scale)
    width_ruler = service._info_width_ruler_geometry(
        body,
        {"product_ruler_gap_scale": gap_scale},
    )
    width_start = width_ruler["segments"][0][0]

    height_gap = ruler["left"] - ruler["vertical_x"]
    length_gap = ruler["horizontal_y"] - ruler["bottom"]
    width_gap = round(((width_start[0] - body[2]) ** 2 + (width_start[1] - body[3]) ** 2) ** 0.5)

    expected_gap = 34 * gap_scale
    assert abs(height_gap - expected_gap) <= 1
    assert abs(length_gap - expected_gap) <= 1
    assert abs(width_gap - expected_gap) <= 1


def test_vip_info_enlarged_rulers_never_fold_back_into_product():
    body = (80.0, 180.0, 690.0, 590.0)
    gap_scale = 2.0
    ruler = service._info_ruler_geometry(body, gap_scale)
    width_ruler = service._info_width_ruler_geometry(
        body,
        {"product_ruler_gap_scale": gap_scale},
    )
    width_start = width_ruler["segments"][0][0]

    assert ruler["horizontal_y"] > body[3]
    assert ruler["vertical_x"] < body[0]
    assert width_start[0] > body[2]
    assert width_start[1] > body[3]


def test_vip_info_rulers_use_calibrated_body_insets():
    body = (360.4, 280.4, 559.6, 469.6)

    ruler = service._info_ruler_geometry(body)

    assert ruler["top"] == round(body[1] - 5)
    assert ruler["bottom"] == round(body[3] - 9)
    assert service.INFO_HEIGHT_RULER_SHIFT_Y == 5


def test_vip_info_width_ruler_stays_rigid_after_repeated_adjustments():
    body = (360.0, 280.0, 560.0, 470.0)
    geometry = service._info_width_ruler_geometry(
        body,
        {
            "product_ruler_group_scale": 1.18,
            "product_ruler_group_offset_x": -0.12,
            "product_ruler_group_offset_y": 0.09,
            "width_ruler_scale": 1.7,
            "width_ruler_offset_x": 0.16,
            "width_ruler_offset_y": -0.11,
        },
        product_center=(500.0, 390.0),
    )
    main, start_cap, end_cap = geometry["segments"]
    start_cap_center = (
        (start_cap[0][0] + start_cap[1][0]) / 2,
        (start_cap[0][1] + start_cap[1][1]) / 2,
    )
    end_cap_center = (
        (end_cap[0][0] + end_cap[1][0]) / 2,
        (end_cap[0][1] + end_cap[1][1]) / 2,
    )
    main_center = (
        (main[0][0] + main[1][0]) / 2,
        (main[0][1] + main[1][1]) / 2,
    )
    text_distance = (
        (geometry["text"][0] - main_center[0]) ** 2
        + (geometry["text"][1] - main_center[1]) ** 2
    ) ** 0.5

    assert abs(start_cap_center[0] - main[0][0]) <= 1
    assert abs(start_cap_center[1] - main[0][1]) <= 1
    assert abs(end_cap_center[0] - main[1][0]) <= 1
    assert abs(end_cap_center[1] - main[1][1]) <= 1
    assert abs(text_distance - 26) <= 1


def test_vip_info_linked_rulers_use_the_same_canvas_transform_as_product():
    source = _vip_info_test_source()
    base_body = service._paste_info_product(Image.new("RGB", (750, 665), "white"), source, None)
    product_adjustment = {"zoom": 1.1, "offset_x": 0.08, "offset_y": -0.04}
    adjusted_body = service._paste_info_product(
        Image.new("RGB", (750, 665), "white"),
        source,
        product_adjustment,
    )
    base_ruler = service._info_ruler_geometry(base_body)
    product_dx = product_adjustment["offset_x"] * (
        service.INFO_PRODUCT_BOX[2] - service.INFO_PRODUCT_BOX[0]
    )
    product_dy = product_adjustment["offset_y"] * (
        service.INFO_PRODUCT_BOX[3] - service.INFO_PRODUCT_BOX[1]
    )
    normalized = service._normalize_adjustment({
        "product_ruler_group_scale": 1.1,
        "product_ruler_group_offset_x": product_dx / (750 * 0.18),
        "product_ruler_group_offset_y": product_dy / (665 * 0.18),
    })
    start, end = service._transform_product_ruler_segment(
        (base_ruler["left"], base_ruler["horizontal_y"]),
        (base_ruler["right"], base_ruler["horizontal_y"]),
        (
            (service.INFO_PRODUCT_BOX[0] + service.INFO_PRODUCT_BOX[2]) / 2,
            (service.INFO_PRODUCT_BOX[1] + service.INFO_PRODUCT_BOX[3]) / 2,
        ),
        normalized,
        scale=1,
        offset_x=0,
        offset_y=0,
        canvas_size=(750, 665),
    )

    origin_x = (service.INFO_PRODUCT_BOX[0] + service.INFO_PRODUCT_BOX[2]) / 2
    origin_y = (service.INFO_PRODUCT_BOX[1] + service.INFO_PRODUCT_BOX[3]) / 2
    expected_left = origin_x + (base_ruler["left"] - origin_x) * 1.1 + product_dx
    expected_right = origin_x + (base_ruler["right"] - origin_x) * 1.1 + product_dx
    expected_horizontal_y = origin_y + (base_ruler["horizontal_y"] - origin_y) * 1.1 + product_dy
    assert abs(start[0] - expected_left) <= 2
    assert abs(end[0] - expected_right) <= 2
    assert abs(start[1] - expected_horizontal_y) <= 2
    vertical_start, vertical_end = service._transform_product_ruler_segment(
        (base_ruler["vertical_x"], base_ruler["top"]),
        (base_ruler["vertical_x"], base_ruler["bottom"]),
        (
            (service.INFO_PRODUCT_BOX[0] + service.INFO_PRODUCT_BOX[2]) / 2,
            (service.INFO_PRODUCT_BOX[1] + service.INFO_PRODUCT_BOX[3]) / 2,
        ),
        normalized,
        scale=1,
        offset_x=0,
        offset_y=0,
        canvas_size=(750, 665),
    )
    expected_vertical_x = origin_x + (base_ruler["vertical_x"] - origin_x) * 1.1 + product_dx
    expected_top = origin_y + (base_ruler["top"] - origin_y) * 1.1 + product_dy
    expected_bottom = origin_y + (base_ruler["bottom"] - origin_y) * 1.1 + product_dy
    assert abs(vertical_start[0] - expected_vertical_x) <= 2
    assert abs(vertical_start[1] - expected_top) <= 2
    assert abs(vertical_end[1] - expected_bottom) <= 2

    base_width = service._info_width_ruler_geometry(base_body)
    grouped_width = service._info_width_ruler_geometry(
        base_body,
        {
            "product_ruler_group_scale": 1.1,
            "product_ruler_group_offset_x": product_dx / (750 * 0.18),
            "product_ruler_group_offset_y": product_dy / (665 * 0.18),
        },
        product_center=(origin_x, origin_y),
    )
    for base_point, grouped_point in zip(base_width["segments"][0], grouped_width["segments"][0]):
        expected_x = origin_x + (base_point[0] - origin_x) * 1.1 + product_dx
        expected_y = origin_y + (base_point[1] - origin_y) * 1.1 + product_dy
        assert abs(grouped_point[0] - expected_x) <= 2
        assert abs(grouped_point[1] - expected_y) <= 2


def test_layer_clamp_is_continuous_when_zoom_crosses_safe_area_size():
    # 604/605 use the 30..720 editable interval. Crossing from one pixel
    # smaller to one pixel larger must not jump back to an unclamped origin.
    just_inside = service._clamp_layer_origin(200, 689, 30, 720)
    just_outside = service._clamp_layer_origin(200, 691, 30, 720)

    assert just_inside == 31
    assert just_outside == 30
    assert abs(just_inside - just_outside) == 1


def test_vip_info_centers_and_lifts_the_complete_product_layer():
    source = _vip_info_test_source()
    cutout = service._product_cutout(source)
    canvas = Image.new("RGB", (750, 665), "white")
    service._paste_info_product(canvas, source, None)
    left, top, right, bottom = service.INFO_PRODUCT_BOX
    handle_lift = service._handle_visual_lift(cutout)
    automatic_layout = service._info_product_auto_layout(
        cutout.width,
        cutout.height,
        service._jd_product_body_bbox(cutout),
        handle_lift,
    )
    product = ImageChops.difference(canvas, Image.new("RGB", canvas.size, "white")).getbbox()
    expected_lift = (
        service.INFO_PRODUCT_HANDLE_LIFT_Y
        * handle_lift
        * (bottom - top)
    )

    assert product is not None
    expected_center_x = (left + right) / 2 + round(automatic_layout["shift_x"])
    expected_center_y = (
        (top + bottom) / 2
        - expected_lift
        + round(automatic_layout["drop_y"] * (bottom - top))
    )
    assert abs((product[0] + product[2]) / 2 - expected_center_x) <= 1
    assert abs((product[1] + product[3]) / 2 - expected_center_y) <= 1


def test_vip_info_template_box_is_fifty_percent_larger():
    left, top, right, bottom = service.INFO_PRODUCT_BOX

    assert right - left == round(262 * 1.5)
    assert bottom - top == round(182 * 1.5)


def test_vip_info_exact_renderer_uses_full_product_scale():
    source = Image.new("RGBA", (200, 100), (80, 90, 100, 255))
    with (
        patch.object(service, "_product_cutout", return_value=source),
        patch.object(service, "_jd_product_body_bbox", return_value=(0, 0, 200, 100)),
    ):
        body = service._paste_info_product(
            Image.new("RGB", (750, 665), "white"),
            source,
            None,
        )

    box_width = service.INFO_PRODUCT_BOX[2] - service.INFO_PRODUCT_BOX[0]
    automatic_layout = service._info_product_auto_layout(
        source.width,
        source.height,
        (0, 0, source.width, source.height),
        0,
    )
    expected_width = box_width * service.INFO_PRODUCT_SCALE * automatic_layout["scale"]
    assert abs((body[2] - body[0]) - expected_width) <= 1


def test_vip_info_long_handles_receive_extra_product_scale():
    ordinary = Image.new("RGBA", (300, 430), (0, 0, 0, 0))
    ImageDraw.Draw(ordinary).rounded_rectangle((45, 145, 255, 410), radius=18, fill=(45, 45, 45, 255))
    long_handle = ordinary.copy()
    ImageDraw.Draw(long_handle).arc((70, 10, 230, 250), 180, 360, fill=(35, 35, 35, 255), width=12)

    ordinary_lift = service._handle_visual_lift(ordinary)
    long_handle_lift = service._handle_visual_lift(long_handle)
    ordinary_scale = service.INFO_PRODUCT_SCALE * (1 + service.INFO_PRODUCT_HANDLE_SCALE * ordinary_lift)
    long_handle_scale = service.INFO_PRODUCT_SCALE * (1 + service.INFO_PRODUCT_HANDLE_SCALE * long_handle_lift)

    assert ordinary_lift == 0
    assert long_handle_lift > 0.5
    assert long_handle_scale > ordinary_scale


def test_vip_info_long_handles_are_lifted_away_from_footer():
    ordinary = Image.new("RGBA", (300, 430), (0, 0, 0, 0))
    ImageDraw.Draw(ordinary).rounded_rectangle((45, 145, 255, 410), radius=18, fill=(45, 45, 45, 255))
    long_handle = ordinary.copy()
    ImageDraw.Draw(long_handle).arc((70, 10, 230, 250), 180, 360, fill=(35, 35, 35, 255), width=12)

    ordinary_lift_y = service.INFO_PRODUCT_HANDLE_LIFT_Y * service._handle_visual_lift(ordinary)
    long_handle_lift_y = service.INFO_PRODUCT_HANDLE_LIFT_Y * service._handle_visual_lift(long_handle)

    assert ordinary_lift_y == 0
    assert abs(long_handle_lift_y - 0.04) < 0.001


def test_vip_info_rulers_remain_visible_in_both_adjustment_modes():
    info = {"product_length": "195", "product_height": "140", "product_thickness": "55"}
    source = _vip_info_test_source()
    adjustment = {"zoom": 1.1, "offset_x": 0.08, "offset_y": -0.04}

    product_only = service._info_page(info, source, {**adjustment, "product_show_ruler": False})
    linked = service._info_page(info, source, {**adjustment, "product_show_ruler": True})
    adjusted_body = service._paste_info_product(Image.new("RGB", (750, 665), "white"), source, adjustment)
    adjusted_ruler = service._info_ruler_geometry(adjusted_body)

    assert product_only.getpixel((adjusted_ruler["left"] + 5, adjusted_ruler["horizontal_y"])) != (255, 255, 255)
    assert np.array_equal(np.asarray(product_only), np.asarray(linked))


def test_product_thickness_prefers_new_api_field_and_accepts_legacy_width():
    assert service._product_thickness({"product_thickness": "55", "product_width": "99"}) == "55"
    assert service._product_thickness({"product_width": "55"}) == "55"


def test_jd_product_zoom_keeps_one_baseline_transform_for_every_shape():
    cases = [
        ((140, 360), (35, 70, 105, 310)),
        ((260, 320), (45, 70, 215, 270)),
        ((360, 250), (35, 55, 325, 205)),
        ((500, 220), (35, 60, 465, 180)),
    ]
    for size, body_box in cases:
        layer = Image.new("RGBA", size, (0, 0, 0, 0))
        base = service._jd_size_product_layout(layer, body_box, (800, 800), {"product_length": "200", "product_height": "140"}, None)
        zoomed = service._jd_size_product_layout(
            layer,
            body_box,
            (800, 800),
            {"product_length": "200", "product_height": "140"},
            {"zoom": 1.1},
        )

        assert abs(zoomed["scale"] / base["scale"] - 1.1) < 0.001
        assert zoomed["base_body_height"] == base["base_body_height"]
        assert zoomed["body_box"][2] - zoomed["body_box"][0] > base["body_box"][2] - base["body_box"][0]
        assert zoomed["body_box"][3] - zoomed["body_box"][1] > base["body_box"][3] - base["body_box"][1]


def test_jd_comparison_product_first_zoom_step_keeps_automatic_anchor():
    source = Image.new("RGBA", (300, 430), (0, 0, 0, 0))
    draw = ImageDraw.Draw(source)
    draw.arc((70, 10, 230, 250), 180, 360, fill=(40, 40, 40, 255), width=12)
    draw.rounded_rectangle((45, 145, 255, 410), radius=18, fill=(150, 160, 175, 255))
    body_box = service._jd_product_body_bbox(source)
    info = {"product_length": "200", "product_height": "140"}

    base, _ = service._jd_comparison_product_layout(source, body_box, (800, 800), info, None)
    zoomed, _ = service._jd_comparison_product_layout(
        source,
        body_box,
        (800, 800),
        info,
        {"zoom": 1.02},
    )
    base_body = base["body_box"]
    zoomed_body = zoomed["body_box"]

    assert abs((base_body[0] + base_body[2]) / 2 - (zoomed_body[0] + zoomed_body[2]) / 2) <= 1
    assert abs(base_body[3] - zoomed_body[3]) <= 1
    assert zoomed_body[2] - zoomed_body[0] > base_body[2] - base_body[0]


def test_jd_phone_alignment_uses_current_rendered_body():
    body_box = (120, 210, 360, 410)
    assert service._normalize_adjustment(None)["phone_alignment"] == "bottom"
    assert service._jd_aligned_phone_top(body_box, 100, "center") == 260
    assert service._jd_aligned_phone_top(body_box, 100, "bottom") == 310


def test_jd_phone_renderer_accepts_fractional_position():
    canvas = Image.new("RGB", (800, 800), "white")
    box = service._draw_jd_phone_reference(canvas, 600.4, 212.6, 163.2)
    assert all(isinstance(value, int) for value in box)


def test_jd_phone_renderer_does_not_override_editor_scale_with_pixel_minimums():
    canvas = Image.new("RGB", (800, 800), "white")
    reference = service._jd_phone_reference_layer()
    assert reference is not None
    box = service._draw_jd_phone_reference(canvas, 600, 210, 40)
    assert box[3] - box[1] == 40
    assert box[2] - box[0] == round(40 * reference.width / reference.height)
    assert box[2] - box[0] < 42


def test_jd_phone_reference_keeps_the_phone_interior_opaque():
    reference = service._jd_phone_reference_layer()
    assert reference is not None
    alpha = reference.getchannel("A")
    assert alpha.getpixel((reference.width // 4, reference.height // 2)) == 255
    assert alpha.getpixel((reference.width * 3 // 4, reference.height // 2)) == 255


def test_jd_product_movement_does_not_move_the_phone():
    source = Image.new("RGBA", (420, 320), (0, 0, 0, 0))
    draw = ImageDraw.Draw(source)
    draw.arc((120, 15, 300, 205), 180, 360, fill=(40, 40, 40, 255), width=12)
    draw.rounded_rectangle((45, 130, 375, 300), radius=18, fill=(150, 160, 175, 255))
    info = {"product_length": "200", "product_height": "140"}
    phone_positions: list[tuple[int, int, int]] = []

    def capture_phone(_canvas, center_x, top, height):
        phone_positions.append((round(center_x), round(top), round(height)))
        return round(center_x - 30), round(top), round(center_x + 30), round(top + height)

    with patch.object(service, "_draw_jd_phone_reference", side_effect=capture_phone):
        service._jd_size_comparison_page(source, (800, 800), info, None)
        service._jd_size_comparison_page(
            source,
            (800, 800),
            info,
            {"offset_x": 0.22, "offset_y": -0.18},
        )

    assert phone_positions[0] == phone_positions[1]


def test_jd_manual_product_movement_can_cross_the_automatic_logo_clearance():
    source = Image.new("RGBA", (300, 430), (0, 0, 0, 0))
    draw = ImageDraw.Draw(source)
    draw.arc((70, 10, 230, 250), 180, 360, fill=(40, 40, 40, 255), width=12)
    draw.rounded_rectangle((45, 145, 255, 410), radius=18, fill=(150, 160, 175, 255))
    body_box = service._jd_product_body_bbox(source)
    info = {"product_length": "200", "product_height": "140"}

    automatic = service._jd_size_product_layout(source, body_box, (800, 800), info, None)
    raised = service._jd_size_product_layout(
        source,
        body_box,
        (800, 800),
        info,
        {"offset_y": -0.8},
        enforce_logo_clearance=False,
    )

    assert raised["paste_y"] < automatic["paste_y"] - 40
    assert raised["paste_y"] >= raised["safe_box"][1]

    freely_raised = service._jd_size_product_layout(
        source,
        body_box,
        (800, 800),
        info,
        {"offset_y": -0.8},
        enforce_logo_clearance=False,
        clamp_to_safe=False,
    )
    assert freely_raised["paste_y"] < freely_raised["safe_box"][1]


def test_jd_size_linked_rulers_use_the_same_canvas_transform_as_product():
    source = Image.new("RGBA", (300, 430), (0, 0, 0, 0))
    draw = ImageDraw.Draw(source)
    draw.arc((70, 10, 230, 250), 180, 360, fill=(40, 40, 40, 255), width=12)
    draw.rounded_rectangle((45, 145, 255, 410), radius=18, fill=(150, 160, 175, 255))
    body_box = service._jd_product_body_bbox(source)
    info = {"product_length": "200", "product_height": "140"}
    base = service._jd_size_product_layout(source, body_box, (800, 800), info, None)
    adjusted = service._jd_size_product_layout(
        source,
        body_box,
        (800, 800),
        info,
        {"zoom": 1.12, "offset_x": 0.09, "offset_y": -0.06},
        enforce_logo_clearance=False,
        clamp_to_safe=False,
    )
    base_body = base["body_box"]
    adjusted_body = adjusted["body_box"]
    dx = (adjusted_body[0] + adjusted_body[2] - base_body[0] - base_body[2]) / 2
    dy = adjusted_body[3] - base_body[3]
    normalized = service._normalize_adjustment({
        "product_ruler_group_scale": 1.12,
        "product_ruler_group_offset_x": dx / (800 * 0.18),
        "product_ruler_group_offset_y": dy / (800 * 0.18),
    })
    center = ((base_body[0] + base_body[2]) / 2, base_body[3])
    horizontal_y = min(800 - 70, base_body[3] + max(28, round(800 * 0.045)))
    start, end = service._transform_product_ruler_segment(
        (base_body[0], horizontal_y),
        (base_body[2], horizontal_y),
        center,
        normalized,
        scale=1,
        offset_x=0,
        offset_y=0,
        canvas_size=(800, 800),
    )
    assert abs(start[0] - adjusted_body[0]) <= 2
    assert abs(end[0] - adjusted_body[2]) <= 2
    vertical_x = max(30, base_body[0] - max(28, round(800 * 0.045)))
    vertical_start, vertical_end = service._transform_product_ruler_segment(
        (vertical_x, base_body[1]),
        (vertical_x, base_body[3]),
        center,
        normalized,
        scale=1,
        offset_x=0,
        offset_y=0,
        canvas_size=(800, 800),
    )
    assert abs(vertical_start[1] - adjusted_body[1]) <= 2
    assert abs(vertical_end[1] - adjusted_body[3]) <= 2


def test_jd_phone_alignment_uses_the_same_automatic_product_baseline():
    source = Image.new("RGBA", (300, 430), (0, 0, 0, 0))
    draw = ImageDraw.Draw(source)
    draw.arc((70, 10, 230, 250), 180, 360, fill=(40, 40, 40, 255), width=12)
    draw.rounded_rectangle((45, 145, 255, 410), radius=18, fill=(150, 160, 175, 255))
    info = {"product_length": "200", "product_height": "140"}
    cutout = service._product_cutout(source)
    body_box = service._jd_product_body_bbox(cutout)
    baseline = service._jd_size_product_layout(cutout, body_box, (800, 800), info, None)
    phone_positions: list[tuple[int, int, int]] = []

    def capture_phone(_canvas, center_x, top, height):
        phone_positions.append((round(center_x), round(top), round(height)))
        return round(center_x - 30), round(top), round(center_x + 30), round(top + height)

    with patch.object(service, "_draw_jd_phone_reference", side_effect=capture_phone):
        service._jd_size_comparison_page(source, (800, 800), info, {"phone_alignment": "bottom"})
        service._jd_size_comparison_page(source, (800, 800), info, {"phone_alignment": "center"})

    bottom_top = service._jd_aligned_phone_top(
        baseline["body_box"],
        phone_positions[0][2],
        "bottom",
    )
    center_top = service._jd_aligned_phone_top(
        baseline["body_box"],
        phone_positions[1][2],
        "center",
    )
    assert phone_positions[0][1] == bottom_top
    assert phone_positions[1][1] == center_top


def test_jd_phone_first_zoom_step_keeps_the_automatic_anchor():
    source = Image.new("RGBA", (300, 430), (0, 0, 0, 0))
    draw = ImageDraw.Draw(source)
    draw.arc((70, 10, 230, 250), 180, 360, fill=(40, 40, 40, 255), width=12)
    draw.rounded_rectangle((45, 145, 255, 410), radius=18, fill=(150, 160, 175, 255))
    info = {"product_length": "200", "product_height": "140"}

    for alignment in ("bottom", "center"):
        phone_positions: list[tuple[int, int, int, int]] = []

        def capture_phone(_canvas, center_x, top, phone_height):
            reference = service._jd_phone_reference_layer()
            ratio = reference.width / reference.height if reference is not None else 0.83
            phone_width = max(42, round(phone_height * ratio))
            left = round(center_x - phone_width / 2)
            phone_positions.append((left, round(top), phone_width, round(phone_height)))
            return left, round(top), left + phone_width, round(top + phone_height)

        with patch.object(service, "_draw_jd_phone_reference", side_effect=capture_phone):
            service._jd_size_comparison_page(source, (800, 800), info, {
                "phone_alignment": alignment,
                "phone_scale": 1.0,
            })
            service._jd_size_comparison_page(source, (800, 800), info, {
                "phone_alignment": alignment,
                "phone_scale": 1.02,
            })

        base, zoomed = phone_positions
        assert zoomed[3] > base[3]
        assert abs((base[0] + base[2] / 2) - (zoomed[0] + zoomed[2] / 2)) <= 1
        if alignment == "bottom":
            assert abs((base[1] + base[3]) - (zoomed[1] + zoomed[3])) <= 1
        else:
            assert abs((base[1] + base[3] / 2) - (zoomed[1] + zoomed[3] / 2)) <= 1


def test_jd_default_comparison_group_keeps_a_safe_gap_and_ruler_clearance():
    assert service._jd_adaptive_phone_extra_gap((800, 800), 200) == 48
    assert service._jd_adaptive_phone_extra_gap((750, 1000), 200) == 28
    source = Image.new("RGBA", (700, 250), (80, 90, 105, 255))
    body_box = (0, 0, 700, 250)
    info = {"product_length": "400", "product_height": "60"}

    for width, height in ((800, 800), (750, 1000)):
        layout = service._jd_size_product_layout(source, body_box, (width, height), info, None)
        safe_right = layout["safe_box"][2]
        object_gap = max(16, round(width * 0.025))
        phone_default_shift_x = 8 if height > width else 12
        phone_ruler_gap = max(22, round(width * 0.035))
        phone_label_clearance = max(40, round(width * 0.05))
        phone_height = max(
            round(height * 0.095),
            min(
                round(height * 0.46),
                round(layout["base_body_height"] * service.JD_PHONE_HEIGHT_MM / layout["height_mm"]),
            ),
        )
        phone_width = max(42, round(phone_height * service.JD_PHONE_ASPECT_RATIO))
        minimum_phone_left = layout["body_box"][2] + object_gap
        maximum_phone_left = safe_right - phone_width - phone_ruler_gap - phone_label_clearance
        available_extra_gap = max(0, maximum_phone_left - minimum_phone_left)
        phone_left = minimum_phone_left + service._jd_adaptive_phone_extra_gap((width, height), available_extra_gap)

        assert phone_left - layout["body_box"][2] >= object_gap
        if available_extra_gap >= phone_default_shift_x:
            assert phone_left - layout["body_box"][2] >= object_gap + phone_default_shift_x
        assert phone_left + phone_width + phone_ruler_gap + phone_label_clearance <= safe_right + 2


def test_jd_vertical_dimension_text_uses_the_shared_measure_color():
    canvas = Image.new("RGB", (800, 800), "white")
    service._draw_jd_dimension_bar(canvas, (120, 240), (120, 560), "200mm", vertical=True)
    pixels = np.asarray(canvas)
    assert np.any(np.all(pixels == (112, 112, 112), axis=2))
    assert not np.any(np.all(pixels == (85, 85, 85), axis=2))


def test_jd_phone_label_font_shrinks_with_a_small_phone():
    regular = service._jd_phone_label_font((800, 800), 220)
    small = service._jd_phone_label_font((800, 800), 120)
    tiny = service._jd_phone_label_font((800, 800), 40)
    enlarged = service._jd_phone_label_font((800, 800), 120, 1.5)

    assert getattr(small, "size", 0) < getattr(regular, "size", 0)
    assert getattr(tiny, "size", 0) == 10
    assert getattr(enlarged, "size", 0) > getattr(small, "size", 0)


def test_jd_metric_rounding_matches_browser_half_up_at_point_five():
    assert service._round_half_up_int(16.5) == 17
    assert getattr(service._jd_measure_font((750, 1000)), "size", 0) == 17
    assert service._jd_phone_label_gap((800, 800), 120) < service._jd_phone_label_gap((800, 800), 220)


def test_jd_phone_label_adjustment_is_normalized_independently():
    normalized = service._normalize_adjustment({
        "phone_label_scale": 1.35,
        "phone_label_offset_x": 0.2,
        "phone_label_offset_y": -0.15,
        "phone_label_linked": False,
    })

    assert normalized["phone_label_scale"] == 1.35
    assert normalized["phone_label_offset_x"] == 0.2
    assert normalized["phone_label_offset_y"] == -0.15
    assert normalized["phone_label_linked"] is False
    assert service._normalize_adjustment({})["phone_label_linked"] is True


def test_jd_size_rulers_stay_visible_when_adjusting_objects_only():
    source = Image.new("RGBA", (420, 320), (0, 0, 0, 0))
    draw = ImageDraw.Draw(source)
    draw.arc((120, 15, 300, 205), 180, 360, fill=(40, 40, 40, 255), width=12)
    draw.rounded_rectangle((45, 130, 375, 300), radius=18, fill=(150, 160, 175, 255))
    info = {"product_length": "200", "product_height": "140"}

    linked = service._jd_size_comparison_page(
        source,
        (800, 800),
        info,
        {"product_show_ruler": True, "phone_show_ruler": True},
    )
    objects_only = service._jd_size_comparison_page(
        source,
        (800, 800),
        info,
        {"product_show_ruler": False, "phone_show_ruler": False},
    )
    moved_phone_only = service._jd_size_comparison_page(
        source,
        (800, 800),
        info,
        {"phone_offset_x": -0.15, "phone_offset_y": -0.12, "phone_show_ruler": False},
    )

    assert np.array_equal(np.asarray(linked), np.asarray(objects_only))
    assert not np.array_equal(np.asarray(objects_only), np.asarray(moved_phone_only))


def test_independent_ruler_adjustments_are_normalized_and_transformed():
    normalized = service._normalize_adjustment({
        "product_ruler_group_scale": 9,
        "product_ruler_group_offset_x": 0.2,
        "length_ruler_scale": 9,
        "height_ruler_offset_x": -9,
        "phone_ruler_scale": 0.125,
        "phone_ruler_offset_y": 8,
        "phone_label_scale": 4,
        "phone_label_offset_x": -8,
    })

    assert normalized["product_ruler_group_scale"] == 4.0
    assert normalized["product_ruler_group_offset_x"] == 0.2
    assert normalized["length_ruler_scale"] == 2.0
    assert normalized["height_ruler_offset_x"] == -1.5
    assert normalized["phone_ruler_scale"] == 0.125
    assert normalized["phone_ruler_offset_y"] == 8
    assert normalized["phone_label_scale"] == 4
    assert normalized["phone_label_offset_x"] == -8

    start, end = service._transform_ruler_segment(
        (100, 200),
        (300, 200),
        scale=1.25,
        offset_x=0.1,
        offset_y=-0.2,
        canvas_size=(800, 800),
    )

    assert start == (89, 171)
    assert end == (339, 171)


def test_product_cutout_removes_connected_light_gradient_without_losing_white_bag():
    source = Image.new("RGB", (500, 500), "white")
    pixels = np.asarray(source).copy()
    yy, xx = np.indices((500, 500))
    gradient = np.clip(250 - (1 - np.minimum(1, np.hypot(xx - 250, yy - 250) / 360)) * 15, 232, 250).astype(np.uint8)
    pixels[:, :, 0] = gradient
    pixels[:, :, 1] = gradient
    pixels[:, :, 2] = gradient
    source = Image.fromarray(pixels, "RGB")
    draw = ImageDraw.Draw(source)
    draw.rounded_rectangle((145, 180, 355, 360), radius=20, fill="#f7f7f5", outline="#252525", width=8)
    draw.rectangle((225, 155, 275, 190), fill="#252525")

    cutout = service._product_cutout(source)

    assert cutout.width < 280
    assert cutout.height < 260
    assert np.asarray(cutout.getchannel("A")).mean() > 80


def test_jd_body_measurement_excludes_sparse_handle_and_chain():
    layer = Image.new("RGBA", (360, 420), (0, 0, 0, 0))
    draw = ImageDraw.Draw(layer)
    draw.arc((105, 20, 255, 230), 180, 360, fill=(30, 30, 30, 255), width=12)
    draw.rectangle((65, 175, 295, 385), fill=(70, 70, 70, 255))

    left, top, right, bottom = service._jd_product_body_bbox(layer)

    assert top >= 160
    assert bottom >= 380
    assert left <= 70
    assert right >= 290


def test_jd_size_slot_keeps_labeled_front_even_for_narrow_bag():
    metrics = {
        1: {
            "id": 1, "alpha_ratio": 0.0, "foreground_ratio": 0.15,
            "bbox_ratio": 0.22, "main_component_ratio": 0.42,
            "foreground_fill_ratio": 0.82, "center_gold_ratio": 0.25,
            "sharpness": 80.0,
        },
        2: {
            "id": 2, "alpha_ratio": 0.0, "foreground_ratio": 0.15,
            "bbox_ratio": 0.22, "main_component_ratio": 1.12,
            "foreground_fill_ratio": 0.80, "center_gold_ratio": 0.05,
            "sharpness": 90.0,
        },
    }

    def rows(image_ids):
        return [metrics[image_id].copy() for image_id in image_ids]

    def classify(item):
        return ("front", [], 86, "front") if item["id"] == 1 else ("side", [], 90, "side")

    with (
        patch.object(service, "_validate_session_assets"),
        patch.object(service, "_uploaded_rows", side_effect=rows),
        patch.object(service, "_image_metrics", side_effect=lambda item: item),
        patch.object(service, "_classify_product_metrics", side_effect=classify),
        patch.object(service, "_refine_product_classifications"),
    ):
        result = service.analyze_assets("a" * 32, [1, 2], [], [], platform="jd")

    size_slot = next(slot for slot in result["slots"] if slot["file_name"] == "5.jpg")
    assert size_slot["image_ids"] == [1]


def test_jd_size_slot_prefers_transparent_front_when_available():
    metrics = {
        1: {
            "id": 1, "alpha_ratio": 0.0, "foreground_ratio": 0.15,
            "bbox_ratio": 0.22, "main_component_ratio": 1.12,
            "foreground_fill_ratio": 0.82, "center_gold_ratio": 0.25,
            "sharpness": 80.0,
        },
        2: {
            "id": 2, "alpha_ratio": 0.35, "foreground_ratio": 0.15,
            "bbox_ratio": 0.22, "main_component_ratio": 1.12,
            "foreground_fill_ratio": 0.82, "center_gold_ratio": 0.25,
            "sharpness": 75.0,
        },
    }

    def rows(image_ids):
        return [metrics[image_id].copy() for image_id in image_ids]

    def classify(item):
        return ("transparent", [], 99, "transparent") if item["id"] == 2 else ("front", [], 88, "front")

    with (
        patch.object(service, "_validate_session_assets"),
        patch.object(service, "_uploaded_rows", side_effect=rows),
        patch.object(service, "_image_metrics", side_effect=lambda item: item),
        patch.object(service, "_classify_product_metrics", side_effect=classify),
        patch.object(service, "_refine_product_classifications"),
    ):
        result = service.analyze_assets("a" * 32, [1, 2], [], [], platform="jd")

    size_slot = next(slot for slot in result["slots"] if slot["file_name"] == "5.jpg")
    assert size_slot["image_ids"] == [2]
    assert size_slot["confidence"] == 98


def test_product_ruler_base_is_preserved_for_exact_preview():
    normalized = service._normalize_adjustment({
        "product_ruler_base_left": 321.25,
        "product_ruler_base_top": 278.5,
        "product_ruler_base_right": 612.75,
        "product_ruler_base_bottom": 489.5,
    })
    assert service._stored_product_ruler_base(normalized) == (321.25, 278.5, 612.75, 489.5)
    invalid = service._normalize_adjustment({
        "product_ruler_base_left": 500,
        "product_ruler_base_top": 300,
        "product_ruler_base_right": 400,
        "product_ruler_base_bottom": 450,
    })
    assert service._stored_product_ruler_base(invalid) is None


class JdOrganizerGeometryTests(unittest.TestCase):
    def test_product_ruler_base_is_preserved(self):
        test_product_ruler_base_is_preserved_for_exact_preview()

    def test_jd_logo_detail_manual_horizontal_movement(self):
        test_jd_logo_detail_manual_offset_moves_the_image_horizontally()

    def test_jd_model_manual_movement(self):
        test_jd_model_manual_offset_moves_freely_on_both_axes()

    def test_jd_product_first_manual_move_is_continuous(self):
        test_jd_product_first_manual_move_starts_from_automatic_position()

    def test_jd_product_zoom_keeps_body_bottom_anchor(self):
        test_jd_product_zoom_keeps_body_bottom_anchor_for_both_folders_and_shapes()

    def test_auto_handle_product_slots_keep_body_bottom_anchor(self):
        test_auto_handle_product_slots_keep_one_body_bottom_zoom_anchor()

    def test_jd_long_handle_product_slots_are_lifted(self):
        test_jd_long_handle_product_and_transparent_slots_are_lifted()

    def test_jd_interior_detail_is_full_bleed(self):
        test_jd_interior_detail_fills_the_canvas_without_white_border()

    def test_black_logo_template_geometry(self):
        test_jd_logo_matches_example_geometry()

    def test_white_logo_template_geometry(self):
        test_jd_white_logo_uses_the_same_geometry()

    def test_logo_uses_supplied_template(self):
        test_jd_logo_layers_use_the_supplied_templates_exactly()

    def test_logo_colors_are_independent_per_folder(self):
        test_jd_logo_colors_are_kept_separately_per_folder()

    def test_export_uses_independent_folder_logo_colors(self):
        test_jd_export_uses_the_logo_color_for_each_folder()

    def test_shape_profiles(self):
        test_jd_shape_profiles_cover_extreme_and_common_handbag_proportions()

    def test_zoom_uses_one_baseline_transform(self):
        test_jd_product_zoom_keeps_one_baseline_transform_for_every_shape()

    def test_product_first_zoom_step_keeps_anchor(self):
        test_jd_comparison_product_first_zoom_step_keeps_automatic_anchor()

    def test_phone_alignment_tracks_rendered_body(self):
        test_jd_phone_alignment_uses_current_rendered_body()

    def test_phone_renderer_rounds_coordinates(self):
        test_jd_phone_renderer_accepts_fractional_position()

    def test_phone_renderer_respects_small_editor_scale(self):
        test_jd_phone_renderer_does_not_override_editor_scale_with_pixel_minimums()

    def test_phone_reference_keeps_interior_opaque(self):
        test_jd_phone_reference_keeps_the_phone_interior_opaque()

    def test_product_movement_keeps_phone_fixed(self):
        test_jd_product_movement_does_not_move_the_phone()

    def test_manual_product_movement_can_cross_automatic_logo_clearance(self):
        test_jd_manual_product_movement_can_cross_the_automatic_logo_clearance()

    def test_phone_alignment_uses_automatic_product_baseline(self):
        test_jd_phone_alignment_uses_the_same_automatic_product_baseline()

    def test_phone_first_zoom_step_keeps_anchor(self):
        test_jd_phone_first_zoom_step_keeps_the_automatic_anchor()

    def test_default_comparison_group_keeps_safe_spacing(self):
        test_jd_default_comparison_group_keeps_a_safe_gap_and_ruler_clearance()

    def test_vertical_dimension_text_uses_shared_color(self):
        test_jd_vertical_dimension_text_uses_the_shared_measure_color()

    def test_jd_metric_rounding_matches_browser(self):
        test_jd_metric_rounding_matches_browser_half_up_at_point_five()

    def test_jd_object_only_modes_keep_rulers_visible(self):
        test_jd_size_rulers_stay_visible_when_adjusting_objects_only()

    def test_independent_ruler_adjustments(self):
        test_independent_ruler_adjustments_are_normalized_and_transformed()

    def test_linked_rulers_share_product_canvas_transform(self):
        test_vip_info_linked_rulers_use_the_same_canvas_transform_as_product()

    def test_jd_linked_rulers_share_product_canvas_transform(self):
        test_jd_size_linked_rulers_use_the_same_canvas_transform_as_product()

    def test_safe_area_zoom_transition_is_continuous(self):
        test_layer_clamp_is_continuous_when_zoom_crosses_safe_area_size()

    def test_phone_comparison_dimension_gate(self):
        test_jd_phone_comparison_waits_for_length_and_height()

    def test_vip_info_dimension_gate_and_units(self):
        test_vip_info_page_waits_for_all_dimensions_and_formats_mm()

    def test_dimension_parser_is_strict(self):
        test_dimension_parser_rejects_non_positive_or_mixed_values()

    def test_vip_info_excludes_handle(self):
        test_vip_info_measurement_excludes_sparse_handle()

    def test_vip_info_product_uses_safe_clip(self):
        test_vip_info_product_is_clipped_to_editor_safe_area_only()

    def test_vip_info_thickness_ruler_can_leave_safe_area(self):
        test_vip_info_thickness_ruler_may_cross_safe_area_after_product_clip()

    def test_vip_info_excludes_thick_handles(self):
        test_vip_info_measurement_excludes_thick_tote_handles()

    def test_vip_info_includes_hobo_shoulders(self):
        test_vip_info_measurement_includes_hobo_body_shoulders()

    def test_handle_lift_is_proportional(self):
        test_handle_visual_lift_scales_with_handle_height()

    def test_vip_info_product_only_keeps_rulers_fixed(self):
        test_vip_info_only_product_keeps_all_rulers_fixed()

    def test_vip_info_rulers_follow_product(self):
        test_vip_info_product_and_rulers_share_zoom_and_movement()

    def test_vip_info_ruler_gaps_follow_product_zoom(self):
        test_vip_info_ruler_gaps_expand_with_linked_product_zoom()

    def test_vip_info_enlarged_rulers_stay_outside_product(self):
        test_vip_info_enlarged_rulers_never_fold_back_into_product()

    def test_vip_info_centers_complete_product(self):
        test_vip_info_centers_and_lifts_the_complete_product_layer()

    def test_vip_info_template_box_is_larger(self):
        test_vip_info_template_box_is_fifty_percent_larger()

    def test_vip_info_exact_renderer_uses_full_scale(self):
        test_vip_info_exact_renderer_uses_full_product_scale()

    def test_vip_info_long_handles_receive_extra_scale(self):
        test_vip_info_long_handles_receive_extra_product_scale()

    def test_vip_info_long_handles_are_lifted_from_footer(self):
        test_vip_info_long_handles_are_lifted_away_from_footer()

    def test_vip_info_rulers_stay_visible(self):
        test_vip_info_rulers_remain_visible_in_both_adjustment_modes()

    def test_connected_background_cutout(self):
        test_product_cutout_removes_connected_light_gradient_without_losing_white_bag()

    def test_body_measurement_excludes_handle(self):
        test_jd_body_measurement_excludes_sparse_handle_and_chain()

    def test_narrow_front_is_not_replaced_by_side(self):
        test_jd_size_slot_keeps_labeled_front_even_for_narrow_bag()

    def test_transparent_front_is_preferred_for_size_comparison(self):
        test_jd_size_slot_prefers_transparent_front_when_available()
