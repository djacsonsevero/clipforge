"""Editor de vídeo do ClipForge (docs/adr/0011)."""

from clipforge_video.render import (
    Brand,
    QcReport,
    RenderError,
    RenderSpec,
    has_motion_video,
    inspect_output,
    measure_loudness,
    render,
)
from clipforge_video.thumbnail import ThumbnailSpec, inspect_thumbnail, render_thumbnail

__all__ = [
    "Brand",
    "QcReport",
    "RenderError",
    "RenderSpec",
    "ThumbnailSpec",
    "has_motion_video",
    "inspect_output",
    "inspect_thumbnail",
    "measure_loudness",
    "render",
    "render_thumbnail",
]
