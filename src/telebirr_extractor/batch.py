from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Sequence

from .core import extract_telebirr_statement

DEFAULT_IMAGE_GLOBS = ("*.png", "*.jpg", "*.jpeg")


def iter_image_paths(
    images_dir: str | Path,
    image_globs: Sequence[str] = DEFAULT_IMAGE_GLOBS,
) -> list[Path]:
    """Return image paths in deterministic order for batch processing."""
    images_dir = Path(images_dir)
    seen: set[Path] = set()
    image_paths: list[Path] = []

    for pattern in image_globs:
        for image_path in sorted(images_dir.glob(pattern)):
            resolved = image_path.resolve()
            if resolved in seen:
                continue
            seen.add(resolved)
            image_paths.append(image_path)

    return image_paths


def write_json(data: dict[str, Any], output_path: str | Path) -> None:
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)

    with output_path.open("w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)


def process_image_directory(
    images_dir: str | Path,
    output_dir: str | Path,
    *,
    use_llm_fallback: bool = False,
    image_globs: Sequence[str] = DEFAULT_IMAGE_GLOBS,
    overwrite: bool = True,
) -> list[Path]:
    """Extract all matching images in a folder and write one JSON per image."""
    output_dir = Path(output_dir)
    output_paths: list[Path] = []

    for image_path in iter_image_paths(images_dir, image_globs=image_globs):
        output_path = output_dir / f"{image_path.stem}.json"
        if output_path.exists() and not overwrite:
            continue

        doc = extract_telebirr_statement(
            image_path,
            use_llm_fallback=use_llm_fallback,
            return_artifacts=False,
        )
        write_json(doc, output_path)
        output_paths.append(output_path)

    return output_paths
