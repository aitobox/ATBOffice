# Copyright (c) 2026 AiToBox
# SPDX-License-Identifier: AGPL-3.0-only OR LicenseRef-ATBOffice-Commercial

"""Read ``a:scene3d`` and ``a:sp3d`` into what :mod:`atboffice.drawing.scene3d` paints."""

from __future__ import annotations

import math
from collections.abc import Callable
from typing import Any

from atboffice.drawing.dml import child, local_attr
from atboffice.drawing.scene3d import is_wireframe
from atboffice.vfs import etree as ET

_EMU_PER_PT = 12700.0


def _number(raw: str | None, default: float) -> float:
    """A finite number, also from a percentage."""
    try:
        value = float((raw or "").strip().rstrip("%").strip())
    except ValueError:
        return default
    return value if math.isfinite(value) else default


def _points(raw: str | None, default: float) -> float:
    value = _number(raw, math.nan)
    return round(value / _EMU_PER_PT, 2) if math.isfinite(value) else default


def _angles(rot: Any) -> tuple[float, ...]:
    """``lat``, ``lon`` and ``rev`` of an ``a:rot``, in degrees."""
    return tuple(_number(local_attr(rot, name), 0.0) / 60000.0 for name in ("lat", "lon", "rev"))


def parse_scene3d(
    sp_pr: ET.Element | None,
    color_of: Callable[[ET.Element], str | None],
    *,
    keep_flat: bool = False,
    keep_contour: bool = False,
) -> dict[str, Any] | None:
    """The camera, the light and the solid of a shape; None for a flat one.

    ``color_of`` gives the colour in an element. ``keep_flat`` returns markup that changes
    nothing on screen as well, for saving; ``keep_contour`` returns a shape that has only a
    contour.
    """
    if sp_pr is None:
        return None
    s3d_el = child(sp_pr, "scene3d")
    sp3d_el = child(sp_pr, "sp3d")
    flat_el = child(sp_pr, "flatTx") if keep_flat else None  # instead of an sp3d
    if s3d_el is None and sp3d_el is None and flat_el is None:
        return None

    camera = "orthographicFront"
    lat = lon = rev = 0.0
    light_dir = "t"
    rig = "threePt"
    fov: float | None = None
    light_rot: tuple[float, ...] | None = None

    cam_el = child(s3d_el, "camera")
    if cam_el is not None:
        camera = local_attr(cam_el, "prst") or "orthographicFront"
        fov_attr = local_attr(cam_el, "fov")
        if fov_attr is not None:
            fov = _number(fov_attr, 2700000.0) / 60000.0
        rot_el = child(cam_el, "rot")
        if rot_el is not None:
            lat, lon, rev = _angles(rot_el)
    lr_el = child(s3d_el, "lightRig")
    if lr_el is not None:
        rig = local_attr(lr_el, "rig") or "threePt"
        light_dir = local_attr(lr_el, "dir") or "t"
        light_rot_el = child(lr_el, "rot")
        if light_rot_el is not None:
            light_rot = _angles(light_rot_el)

    extrusion_h = z_pt = contour_w = 0.0
    extrusion_color: str | None = None
    contour_color: str | None = None
    bevel_t: dict[str, Any] | None = None
    material: str | None = None
    if sp3d_el is not None:
        material = local_attr(sp3d_el, "prstMaterial")
        contour_w = _points(local_attr(sp3d_el, "contourW"), 0.0)
        contour_el = child(sp3d_el, "contourClr")
        contour_color = color_of(contour_el) if contour_el is not None else None
        extrusion_h = _points(local_attr(sp3d_el, "extrusionH"), 0.0)
        z_pt = _points(local_attr(sp3d_el, "z"), 0.0)
        extrusion_el = child(sp3d_el, "extrusionClr")
        extrusion_color = color_of(extrusion_el) if extrusion_el is not None else None
        bt_el = child(sp3d_el, "bevelT")
        if bt_el is not None:
            bevel_t = {
                "w": _points(local_attr(bt_el, "w"), 6.0),
                "h": _points(local_attr(bt_el, "h"), 6.0),
                "prst": local_attr(bt_el, "prst") or "circle",
            }

    has_contour = contour_w > 0.0 and bool(contour_color)
    if (
        not keep_flat
        and extrusion_h <= 0.0
        and abs(lat) < 1e-3
        and abs(lon) < 1e-3
        and abs(rev) < 1e-3
        and camera == "orthographicFront"
        and bevel_t is None
        and not is_wireframe({"material": material})
        and not (keep_contour and has_contour)
    ):
        return None

    out: dict[str, Any] = {
        "camera": camera,
        "lat": lat,
        "lon": lon,
        "rev": rev,
        "rig": rig,
        "light_dir": light_dir,
        "extrusion_h": extrusion_h,
        "z": z_pt,
    }
    if material:
        out["material"] = material
    if extrusion_color:
        out["extrusion_color"] = extrusion_color
    if has_contour:
        out["contour_w"] = contour_w
        out["contour_color"] = contour_color
    if fov is not None:
        out["fov"] = fov
    if light_rot is not None:
        out["light_rot"] = light_rot
    if bevel_t is not None:
        out["bevel_t"] = bevel_t
    # Written back as it was read: the model covers only part of the markup.
    out["xml"] = "".join(
        ET.tostring(el, encoding="unicode").strip()
        for el in (s3d_el, sp3d_el, flat_el)
        if el is not None
    )
    return out


__all__ = ["parse_scene3d"]
