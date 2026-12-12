"""Check that the optional datasets loader preserves local records and image bindings."""

import struct
from pathlib import Path
from tempfile import TemporaryDirectory


def check_load(data: Path, products: list[dict], rows: list[dict]) -> list[str]:
    """Compare the loaded tables to the same records that passed validation."""
    try:
        from datasets import DownloadConfig, Image, load_dataset
        from datasets.exceptions import DatasetsError
        from yaml import YAMLError
    except ImportError:
        return ["--load needs the load group: uv run --group load garmentbind.py validate --load"]

    data = data.resolve()
    try:
        # ImageFolder can otherwise reuse an index that still points to replaced files.
        with TemporaryDirectory() as cache:
            options = {
                "split": "train",
                "cache_dir": cache,
                "download_config": DownloadConfig(local_files_only=True),
            }
            images = load_dataset(str(data), **options)
            table = load_dataset("json", data_files=str(data / "products.jsonl"), **options)
            if len(table) != len(products):
                return [f"load_dataset products: {len(table)} rows, expected {len(products)}"]
            for actual, product in zip(table, products, strict=True):
                if actual != product:
                    return [f"load_dataset products: {product['product_id']} differs"]
            if len(images) != len(rows):
                return [f"load_dataset images: {len(images)} rows, expected {len(rows)}"]
            feature = images.features.get("image")
            if not isinstance(feature, Image) or not feature.decode:
                return ["load_dataset images: missing image feature"]
            if rows:
                missing = set(rows[0]) - {"file_name"} - set(images.column_names)
                if missing:
                    return [f"load_dataset images: missing columns {sorted(missing)}"]

            # Inspect each reference before decoding it. Row order can vary by file format.
            pending = {data / "images" / row["file_name"]: row for row in rows}
            for item in images.cast_column("image", Image(decode=False)):
                ref = item["image"]
                if not isinstance(ref, dict) or ref.get("bytes") is not None:
                    return ["load_dataset images: expected a local image reference"]
                path = ref.get("path")
                if not isinstance(path, str) or "://" in path:
                    return ["load_dataset images: expected a local image reference"]
                row = pending.pop(Path(path), None)
                if row is None:
                    return ["load_dataset images: unexpected or duplicate image reference"]
                for key, value in row.items():
                    if key == "file_name":
                        continue
                    actual = item[key]
                    if type(actual) is not type(value) or actual != value:
                        return [f"load_dataset images: {row['file_name']} differs in {key}"]
                with feature.decode_example(ref) as image:
                    image.load()
    except (
        DatasetsError,
        YAMLError,
        OSError,
        ValueError,
        KeyError,
        TypeError,
        SyntaxError,
        RuntimeError,
        IndexError,
        struct.error,
    ) as exc:
        return [f"load_dataset failed: {type(exc).__name__}"]
    return []
