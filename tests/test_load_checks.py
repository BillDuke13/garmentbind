"""Exercise the optional loader contract without requiring the load dependency group."""

import struct
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest
from PIL import Image

from load_checks import check_load


class ImageFeature:
    def __init__(self, decode: bool = True):
        self.decode = decode

    def decode_example(self, ref: dict) -> Image.Image:
        return Image.open(ref["path"])


class ImageTable(list):
    features = {"image": ImageFeature()}

    @property
    def column_names(self) -> list[str]:
        return list(self[0])

    def cast_column(self, name: str, feature: ImageFeature) -> list:
        assert name == "image" and not feature.decode
        return self


@pytest.fixture
def loaded(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    products = [{"product_id": "p0001", "prompts": {"front": "Front", "back": "Back"}}]
    table = [products[0].copy()]
    rows = []
    images = ImageTable()
    folder = tmp_path / "images" / "p0001"
    folder.mkdir(parents=True)
    for view, ext in [("front", ".jpg"), ("back", ".png")]:
        path = folder / (view + ext)
        Image.new("RGB", (4, 6)).save(path)
        fields = dict(
            product_id="p0001",
            view=view,
            text="Blue",
            text_ja="青",
            text_zh="蓝",
            edit_prompt=products[0]["prompts"][view],
        )
        rows.append(dict(fields, file_name=f"p0001/{path.name}"))
        images.append(dict(fields, image={"path": str(path.resolve()), "bytes": None}))
    images.reverse()
    caches = []

    def load_dataset(name: str, *, split, cache_dir, download_config, data_files=None):
        assert split == "train" and download_config.local_files_only
        caches.append(Path(cache_dir))
        assert caches[-1].is_dir()
        if name == "json":
            assert data_files == str(tmp_path.resolve() / "products.jsonl")
            return table
        assert name == str(tmp_path.resolve())
        return images

    module = SimpleNamespace(
        DownloadConfig=SimpleNamespace, Image=ImageFeature, load_dataset=load_dataset
    )
    monkeypatch.setitem(sys.modules, "datasets", module)
    monkeypatch.setitem(sys.modules, "yaml", SimpleNamespace(YAMLError=MockYAMLError))
    monkeypatch.setitem(
        sys.modules, "datasets.exceptions", SimpleNamespace(DatasetsError=MockDatasetsError)
    )
    return (tmp_path, products, rows), images, table, caches


def test_mixed_images_use_fresh_temporary_cache(loaded) -> None:
    args, _, _, caches = loaded
    assert check_load(*args) == []
    assert check_load(*args) == []
    assert len(set(caches)) == 2
    assert not any(cache.exists() for cache in caches)


def test_imagefolder_dropped_metadata(loaded) -> None:
    args, images, _, _ = loaded
    images[:] = [{"image": row["image"]} for row in images]
    assert "missing columns" in check_load(*args)[0]


@pytest.mark.parametrize(
    "field", ["product_id", "view", "text", "text_ja", "text_zh", "edit_prompt"]
)
def test_imagefolder_wrong_binding(loaded, field: str) -> None:
    args, images, _, _ = loaded
    images[1][field] = "incorrect"
    assert field in check_load(*args)[0]


@pytest.mark.parametrize(
    ("field", "expected", "actual"), [("width", 64, 64.0), ("azimuth_deg", 0, False)]
)
def test_imagefolder_requires_exact_metadata_types(loaded, field, expected, actual) -> None:
    args, images, _, _ = loaded
    for row in args[2]:
        row[field] = expected
    for item in images:
        item[field] = expected
    images[1][field] = actual
    assert check_load(*args) == [f"load_dataset images: p0001/front.jpg differs in {field}"]


def test_duplicate_image_reference(loaded) -> None:
    args, images, _, _ = loaded
    images[1] = images[0]
    assert "duplicate" in check_load(*args)[0]


def test_equivalent_local_image_reference(loaded) -> None:
    args, images, _, _ = loaded
    ref = images[0]["image"]
    path = Path(ref["path"])
    # On Windows this also mixes native directory separators with a POSIX suffix.
    ref["path"] = f"{path.parent}/./{path.name}"
    assert check_load(*args) == []


@pytest.mark.parametrize(
    "ref", [None, {}, {"path": []}, {"path": "https://example.org/back.png"}, {"path": "other.png"}]
)
def test_invalid_reference_is_never_decoded(loaded, monkeypatch, ref) -> None:
    args, images, _, _ = loaded
    images[0]["image"] = ref
    monkeypatch.setattr(ImageFeature, "decode_example", lambda *_: pytest.fail("unexpected decode"))
    assert "image reference" in check_load(*args)[0]


def test_embedded_bytes_cannot_override_local_file(loaded) -> None:
    args, images, _, _ = loaded
    images[0]["image"]["bytes"] = b"override"
    assert "image reference" in check_load(*args)[0]


def test_products_must_match(loaded) -> None:
    args, _, table, _ = loaded
    table[0]["prompts"] = {"front": "Back", "back": "Front"}
    assert "products" in check_load(*args)[0]


class MockDatasetsError(Exception):
    pass


class MockYAMLError(Exception):
    pass


@pytest.mark.parametrize("error", [RuntimeError, MockDatasetsError, MockYAMLError, struct.error])
def test_loader_error_redacts_details(loaded, monkeypatch: pytest.MonkeyPatch, error) -> None:
    def fail(*args, **kwargs):
        raise error("sensitive loader detail")

    monkeypatch.setattr(sys.modules["datasets"], "load_dataset", fail)
    assert check_load(*loaded[0]) == [f"load_dataset failed: {error.__name__}"]


def test_missing_load_group(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(sys.modules, "datasets", None)
    monkeypatch.setitem(sys.modules, "yaml", None)
    assert "--load needs the load group" in check_load(tmp_path, [], [])[0]
