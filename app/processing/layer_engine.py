"""Non-destructive Multi-Layer Compositor, Transforms, Masks, Undo/Redo & Version Snapshots."""

from __future__ import annotations

import copy
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import List, Optional, Tuple

import numpy as np
from PIL import Image, ImageChops


@dataclass
class Layer:
    layer_id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    name: str = "Layer"
    kind: str = "image"  # image, solid, logo
    image: Optional[Image.Image] = None
    mask: Optional[Image.Image] = None  # L-mode mask (255=visible, 0=hidden)
    visible: bool = True
    opacity: float = 1.0  # 0.0 .. 1.0
    blend_mode: str = "normal"  # normal, multiply, screen, overlay
    offset_x: int = 0
    offset_y: int = 0
    locked: bool = False

    def clone(self) -> "Layer":
        return Layer(
            layer_id=self.layer_id,
            name=self.name,
            kind=self.kind,
            image=self.image.copy() if self.image is not None else None,
            mask=self.mask.copy() if self.mask is not None else None,
            visible=self.visible,
            opacity=self.opacity,
            blend_mode=self.blend_mode,
            offset_x=self.offset_x,
            offset_y=self.offset_y,
            locked=self.locked,
        )


@dataclass
class VersionSnapshot:
    version_id: str
    label: str
    timestamp: str
    image: Image.Image


def _blend_arrays(base_rgb: np.ndarray, top_rgb: np.ndarray, mode: str) -> np.ndarray:
    b = base_rgb.astype(np.float32) / 255.0
    t = top_rgb.astype(np.float32) / 255.0
    if mode == "multiply":
        res = b * t
    elif mode == "screen":
        res = 1.0 - (1.0 - b) * (1.0 - t)
    elif mode == "overlay":
        res = np.where(b < 0.5, 2.0 * b * t, 1.0 - 2.0 * (1.0 - b) * (1.0 - t))
    else:
        res = t
    return (np.clip(res, 0.0, 1.0) * 255.0).astype(np.uint8)


class LayerDocument:
    """
    Non-destructive layered image document preserving original image intact,
    with full Undo/Redo and intermediate version snapshots.
    """

    def __init__(self, max_undo: int = 25) -> None:
        self.original_path: str = ""
        self.original_image: Optional[Image.Image] = None
        self.width: int = 0
        self.height: int = 0
        self.layers: List[Layer] = []  # index 0 = bottom, last = top
        self.active_layer_index: int = 0
        self.versions: List[VersionSnapshot] = []
        self._undo_stack: List[Tuple[int, int, List[Layer], int]] = []
        self._redo_stack: List[Tuple[int, int, List[Layer], int]] = []
        self._max_undo = max_undo

    def has_document(self) -> bool:
        return self.original_image is not None and len(self.layers) > 0

    def load_image(self, image: Image.Image, path: str = "", name: str = "Background") -> None:
        rgba = image.convert("RGBA")
        self.original_path = path
        self.original_image = rgba.copy()
        self.width, self.height = rgba.size
        self.layers = [Layer(name=name, kind="image", image=rgba.copy(), visible=True, opacity=1.0)]
        self.active_layer_index = 0
        self._undo_stack.clear()
        self._redo_stack.clear()
        self.versions = [
            VersionSnapshot(
                version_id=uuid.uuid4().hex[:8],
                label="Original Imported",
                timestamp=datetime.now().strftime("%H:%M:%S"),
                image=rgba.copy(),
            )
        ]

    def _push_undo(self) -> None:
        snap = (self.width, self.height, [l.clone() for l in self.layers], self.active_layer_index)
        self._undo_stack.append(snap)
        if len(self._undo_stack) > self._max_undo:
            self._undo_stack.pop(0)
        self._redo_stack.clear()

    @property
    def can_undo(self) -> bool:
        return len(self._undo_stack) > 0

    @property
    def can_redo(self) -> bool:
        return len(self._redo_stack) > 0

    def undo(self) -> bool:
        if not self._undo_stack:
            return False
        self._redo_stack.append((self.width, self.height, [l.clone() for l in self.layers], self.active_layer_index))
        self.width, self.height, self.layers, self.active_layer_index = self._undo_stack.pop()
        return True

    def redo(self) -> bool:
        if not self._redo_stack:
            return False
        self._undo_stack.append((self.width, self.height, [l.clone() for l in self.layers], self.active_layer_index))
        self.width, self.height, self.layers, self.active_layer_index = self._redo_stack.pop()
        return True

    def add_version(self, label: str, image: Optional[Image.Image] = None) -> VersionSnapshot:
        snap_img = image.copy() if image is not None else self.render()
        ver = VersionSnapshot(
            version_id=uuid.uuid4().hex[:8],
            label=label,
            timestamp=datetime.now().strftime("%H:%M:%S"),
            image=snap_img,
        )
        self.versions.append(ver)
        if len(self.versions) > 30:
            self.versions = [self.versions[0]] + self.versions[-29:]
        return ver

    def add_layer(self, image: Image.Image, name: str = "New Layer", kind: str = "image", save_version: bool = True) -> Layer:
        self._push_undo()
        rgba = image.convert("RGBA")
        if self.width == 0 or self.height == 0:
            self.width, self.height = rgba.size
        layer = Layer(name=name, kind=kind, image=rgba)
        self.layers.append(layer)
        self.active_layer_index = len(self.layers) - 1
        if save_version:
            self.add_version(name)
        return layer

    def add_solid_layer(self, color_rgba: Tuple[int, int, int, int], name: str = "Color Fill") -> Layer:
        img = Image.new("RGBA", (max(1, self.width), max(1, self.height)), color_rgba)
        return self.add_layer(img, name=name, kind="solid", save_version=False)

    def remove_layer(self, index: int) -> bool:
        if len(self.layers) <= 1 or not (0 <= index < len(self.layers)):
            return False
        self._push_undo()
        self.layers.pop(index)
        self.active_layer_index = max(0, min(self.active_layer_index, len(self.layers) - 1))
        return True

    def move_layer(self, index: int, delta: int) -> bool:
        target = index + delta
        if not (0 <= index < len(self.layers) and 0 <= target < len(self.layers)):
            return False
        self._push_undo()
        self.layers[index], self.layers[target] = self.layers[target], self.layers[index]
        self.active_layer_index = target
        return True

    def set_layer_visibility(self, index: int, visible: bool) -> None:
        if 0 <= index < len(self.layers):
            self._push_undo()
            self.layers[index].visible = visible

    def set_layer_opacity(self, index: int, opacity: float) -> None:
        if 0 <= index < len(self.layers):
            self._push_undo()
            self.layers[index].opacity = max(0.0, min(1.0, float(opacity)))

    def set_layer_blend_mode(self, index: int, mode: str) -> None:
        if 0 <= index < len(self.layers):
            self._push_undo()
            self.layers[index].blend_mode = mode

    def apply_layer_mask(self, index: int, mask_l: Image.Image) -> None:
        if 0 <= index < len(self.layers):
            self._push_undo()
            self.layers[index].mask = mask_l.convert("L")

    def flatten(self) -> None:
        if len(self.layers) <= 1:
            return
        self._push_undo()
        flat = self.render()
        self.layers = [Layer(name="Merged Image", kind="image", image=flat)]
        self.active_layer_index = 0
        self.add_version("Flattened Layers", flat)

    # ------------------------------------------------------------------
    # Non-Destructive Document Transforms
    # ------------------------------------------------------------------
    def rotate(self, angle_deg: float) -> None:
        if not self.has_document():
            return
        self._push_undo()
        for layer in self.layers:
            if layer.image is not None:
                layer.image = layer.image.rotate(-angle_deg, expand=True, resample=Image.Resampling.BICUBIC)
            if layer.mask is not None:
                layer.mask = layer.mask.rotate(-angle_deg, expand=True, resample=Image.Resampling.BICUBIC)
        if self.layers and self.layers[0].image is not None:
            self.width, self.height = self.layers[0].image.size
        self.add_version(f"Rotate {angle_deg:g}°")

    def flip(self, horizontal: bool = True) -> None:
        if not self.has_document():
            return
        self._push_undo()
        op = Image.Transpose.FLIP_LEFT_RIGHT if horizontal else Image.Transpose.FLIP_TOP_BOTTOM
        for layer in self.layers:
            if layer.image is not None:
                layer.image = layer.image.transpose(op)
            if layer.mask is not None:
                layer.mask = layer.mask.transpose(op)
        self.add_version("Flip Horizontal" if horizontal else "Flip Vertical")

    def crop(self, box: Tuple[int, int, int, int]) -> None:
        if not self.has_document():
            return
        x1, y1, x2, y2 = box
        x1 = max(0, min(self.width - 1, x1))
        y1 = max(0, min(self.height - 1, y1))
        x2 = max(x1 + 1, min(self.width, x2))
        y2 = max(y1 + 1, min(self.height, y2))
        self._push_undo()
        for layer in self.layers:
            if layer.image is not None:
                canvas = Image.new("RGBA", (self.width, self.height), (0, 0, 0, 0))
                canvas.paste(layer.image, (layer.offset_x, layer.offset_y), layer.image)
                layer.image = canvas.crop((x1, y1, x2, y2))
                layer.offset_x, layer.offset_y = 0, 0
            if layer.mask is not None:
                layer.mask = layer.mask.crop((x1, y1, x2, y2))
        self.width, self.height = x2 - x1, y2 - y1
        self.add_version(f"Crop {self.width}×{self.height}")

    def resize_canvas(self, new_w: int, new_h: int) -> None:
        if not self.has_document():
            return
        self._push_undo()
        for layer in self.layers:
            if layer.image is not None:
                layer.image = layer.image.resize((new_w, new_h), Image.Resampling.LANCZOS)
            if layer.mask is not None:
                layer.mask = layer.mask.resize((new_w, new_h), Image.Resampling.LANCZOS)
            layer.offset_x, layer.offset_y = 0, 0
        self.width, self.height = new_w, new_h
        self.add_version(f"Resize {new_w}×{new_h}")

    def render(self) -> Image.Image:
        """Composite all visible layers from bottom to top with blend modes, opacity, and masks."""
        if not self.layers or self.width <= 0 or self.height <= 0:
            return Image.new("RGBA", (1, 1), (0, 0, 0, 0))

        base = np.zeros((self.height, self.width, 4), dtype=np.uint8)
        for layer in self.layers:
            if not layer.visible or layer.image is None or layer.opacity <= 0.001:
                continue

            canvas = Image.new("RGBA", (self.width, self.height), (0, 0, 0, 0))
            img = layer.image.convert("RGBA")
            canvas.paste(img, (layer.offset_x, layer.offset_y), img)

            if layer.mask is not None:
                m = layer.mask.convert("L")
                if m.size != (self.width, self.height):
                    m = m.resize((self.width, self.height), Image.Resampling.BILINEAR)
                orig_a = canvas.getchannel("A")
                combined_a = ImageChops.multiply(orig_a, m)
                canvas.putalpha(combined_a)

            top_arr = np.array(canvas, dtype=np.uint8)
            src_a = (top_arr[:, :, 3].astype(np.float32) / 255.0) * float(layer.opacity)
            dst_a = base[:, :, 3].astype(np.float32) / 255.0

            if layer.blend_mode == "normal":
                blended_rgb = top_arr[:, :, :3]
            else:
                blended_rgb = _blend_arrays(base[:, :, :3], top_arr[:, :, :3], layer.blend_mode)

            out_a = src_a + dst_a * (1.0 - src_a)
            safe_a = np.where(out_a > 1e-6, out_a, 1.0)
            out_rgb = (
                blended_rgb.astype(np.float32) * src_a[:, :, None]
                + base[:, :, :3].astype(np.float32) * (dst_a * (1.0 - src_a))[:, :, None]
            ) / safe_a[:, :, None]

            base[:, :, :3] = np.clip(out_rgb, 0, 255).astype(np.uint8)
            base[:, :, 3] = np.clip(out_a * 255.0, 0, 255).astype(np.uint8)

        return Image.fromarray(base, mode="RGBA")
