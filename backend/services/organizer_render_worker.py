from __future__ import annotations

from typing import Any

from .heavy_worker_io import run_worker


def _handle(payload: dict[str, Any]) -> Any:
    from . import vip_organizer_service as service

    operation = payload["operation"]
    if operation == "preview":
        return service._render_previews(
            payload["session_id"],
            payload["slots"],
            payload["product_info"],
            payload["platform"],
            payload["target_folder"],
            payload.get("file_names"),
        )
    if operation == "preview_slot":
        return service._render_slot_preview(
            payload["session_id"],
            payload["slots"],
            payload["product_info"],
            payload["file_name"],
            payload["platform"],
            payload["target_folder"],
        )
    if operation == "organizer_layer":
        return service._render_organizer_layer_cache(
            payload["image_id"],
            payload.get("adjustment"),
        )
    if operation == "export":
        return service._export_package(
            payload["session_id"],
            payload["slots"],
            payload["product_info"],
            payload["platform"],
            include_zip=payload.get("include_zip", True),
        )
    raise ValueError("Unsupported organizer worker operation")


if __name__ == "__main__":
    run_worker(_handle)
