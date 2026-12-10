"""Tests for garmentbind.py with generated fixture images."""

import io
import os
from pathlib import Path

import pytest
from PIL import Image

import garmentbind as gb

PRODUCTS = [
    {
        "product_id": "p0001",
        "role": "garment",
        "display": "ghost_mannequin",
        "garment_type": "dress",
        "description": {
            "en": "red satin slip dress",
            "ja": "赤いサテンのスリップドレス",
            "zh": "红色缎面吊带裙",
        },
        "prompts": {v: f"Show the {v} view of the same dress." for v in gb.VIEWS},
    },
    {
        "product_id": "p0002",
        "role": "accessory",
        "display": "suspended_legs",
        "garment_type": "stockings",
        "description": {
            "en": "black sheer stockings",
            "ja": "黒いシアーストッキング",
            "zh": "黑色透明丝袜",
        },
        "prompts": {v: f"Show the {v} view of the same stockings." for v in gb.VIEWS},
    },
]


def signed_jpeg(size: tuple[int, int]) -> bytes:
    """A JPEG with a minimal APP11 segment that carries the C2PA JUMBF label."""
    buf = io.BytesIO()
    Image.new("RGB", size, "white").save(buf, "JPEG")
    raw = buf.getvalue()
    payload = b"JP\x00\x01\x00\x00\x00\x01jumbc2pa"
    segment = b"\xff\xeb" + (len(payload) + 2).to_bytes(2, "big") + payload
    return raw[:2] + segment + raw[2:]


@pytest.fixture(autouse=True)
def isolated_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Keep the maintainer's private denylist and the repository files out of the tests."""
    monkeypatch.delenv("GARMENTBIND_DENYLIST", raising=False)
    monkeypatch.setattr(gb, "tracked_files", lambda: [])


@pytest.fixture
def data(tmp_path: Path) -> Path:
    root = tmp_path / "data"
    for product in PRODUCTS:
        size = (64, 64) if product["role"] == "garment" else (96, 48)
        for view in gb.VIEWS:
            path = root / "images" / product["product_id"] / f"{view}.jpg"
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(signed_jpeg(size))
    (root / "products.jsonl").write_text(gb.dump_jsonl(PRODUCTS), encoding="utf-8")
    assert gb.main(["--data", str(root), "build"]) == 0
    return root


def test_build_writes_one_row_per_view(data: Path) -> None:
    rows = gb.read_jsonl(data / "images" / "metadata.jsonl")
    assert [r["file_name"] for r in rows[:2]] == ["p0001/front.jpg", "p0001/back.jpg"]
    assert len(rows) == len(PRODUCTS) * len(gb.VIEWS)
    side = rows[2]
    assert side["azimuth_deg"] == 90 and side["derived_from"] == "front"
    assert side["text"] == (
        "red satin slip dress, side view, ghost-mannequin product photo on a pure white background"
    )
    assert side["text_zh"] == "红色缎面吊带裙，侧面，纯白背景隐形人台商品图"
    assert gb.main(["--data", str(data), "build", "--check"]) == 0


def test_validate_passes_on_clean_data(data: Path) -> None:
    assert gb.main(["--data", str(data), "validate", "--images"]) == 0


def test_validate_catches_changed_image(data: Path) -> None:
    (data / "images" / "p0001" / "back.jpg").write_bytes(signed_jpeg((32, 32)))
    assert gb.main(["--data", str(data), "validate", "--images"]) == 1


def test_validate_warns_on_missing_c2pa(data: Path, capsys: pytest.CaptureFixture) -> None:
    buf = io.BytesIO()
    Image.new("RGB", (64, 64), "white").save(buf, "JPEG")
    (data / "images" / "p0001" / "front.jpg").write_bytes(buf.getvalue())
    gb.main(["--data", str(data), "build"])
    assert gb.main(["--data", str(data), "validate", "--images"]) == 0
    assert "p0001/front.jpg: no C2PA manifest" in capsys.readouterr().err


def test_validate_reports_malformed_rows_without_crashing(data: Path) -> None:
    products = gb.read_jsonl(data / "products.jsonl")
    del products[0]["prompts"]
    (data / "products.jsonl").write_text(gb.dump_jsonl(products), encoding="utf-8")
    assert gb.main(["--data", str(data), "validate"]) == 1
    (data / "products.jsonl").write_text("{not json\n", encoding="utf-8")
    assert gb.main(["--data", str(data), "validate"]) == 1
    (data / "products.jsonl").unlink()
    assert gb.main(["--data", str(data), "validate"]) == 1  # images without products
    products[0]["prompts"] = {v: "x" for v in gb.VIEWS}
    products[0]["product_id"] = ["p0001"]
    (data / "products.jsonl").write_text(gb.dump_jsonl(products), encoding="utf-8")
    assert gb.main(["--data", str(data), "validate"]) == 1


def test_validate_rejects_line_breaks_in_text(data: Path) -> None:
    products = gb.read_jsonl(data / "products.jsonl")
    products[0]["description"]["en"] = "red satin\u2028slip dress"
    (data / "products.jsonl").write_text(gb.dump_jsonl(products), encoding="utf-8")
    assert gb.read_jsonl(data / "products.jsonl")[0]["description"]["en"].count("\u2028") == 1
    assert gb.main(["--data", str(data), "validate"]) == 1
    for text in ("red satin slip dress\n", "red satin slip dress\r\n", "\nred satin slip dress"):
        products[0]["description"]["en"] = text
        errors = gb.check_products(products)
        assert any("line break" in e for e in errors), (text, errors)


def test_validate_compares_values_as_json(data: Path) -> None:
    path = data / "images" / "metadata.jsonl"
    rows = gb.read_jsonl(path)
    rows[0]["azimuth_deg"] = False
    path.write_text(gb.dump_jsonl(rows), encoding="utf-8")
    assert gb.main(["--data", str(data), "validate"]) == 1


def test_validate_rejects_extra_metadata_keys_and_orphans(data: Path) -> None:
    path = data / "images" / "metadata.jsonl"
    rows = gb.read_jsonl(path)
    rows[0]["source_url"] = "unreviewed"
    path.write_text(gb.dump_jsonl(rows), encoding="utf-8")
    assert gb.main(["--data", str(data), "validate"]) == 1
    gb.main(["--data", str(data), "build"])
    (data / ".DS_Store").write_bytes(b"x")
    assert gb.main(["--data", str(data), "validate", "--images"]) == 0
    (data / ".gitattributes").write_text("*.jpg filter=lfs\n", encoding="utf-8")
    cache = data / ".cache" / "huggingface"
    cache.mkdir(parents=True)
    (cache / ".gitignore").write_text("*\n", encoding="utf-8")
    assert gb.main(["--data", str(data), "validate", "--images"]) == 0
    (data / "notes.txt").write_text("x", encoding="utf-8")
    assert gb.main(["--data", str(data), "validate", "--images"]) == 1


def test_validate_rejects_loose_product_ids(data: Path) -> None:
    products = gb.read_jsonl(data / "products.jsonl")
    for bad in ("p0001\n", "p\uff10\uff10\uff10\uff11"):
        products[0]["product_id"] = bad
        errors = gb.check_products(products)
        assert any("bad or duplicate product_id" in e for e in errors), (bad, errors)


def test_validate_catches_stale_metadata(data: Path) -> None:
    products = gb.read_jsonl(data / "products.jsonl")
    products[0]["description"]["en"] = "blue satin slip dress"
    (data / "products.jsonl").write_text(gb.dump_jsonl(products), encoding="utf-8")
    assert gb.main(["--data", str(data), "validate"]) == 1
    assert gb.main(["--data", str(data), "build", "--check"]) == 1


def test_validate_catches_private_path_and_denylist(data: Path, tmp_path: Path) -> None:
    products = gb.read_jsonl(data / "products.jsonl")
    private = "Use /Users/someone/photo.jpg as the source."  # privacy: allow
    products[1]["prompts"]["detail"] = private
    (data / "products.jsonl").write_text(gb.dump_jsonl(products), encoding="utf-8")
    gb.main(["--data", str(data), "build"])
    assert gb.main(["--data", str(data), "validate"]) == 1
    products[1]["prompts"]["detail"] = "Made for ExampleShop."
    (data / "products.jsonl").write_text(gb.dump_jsonl(products), encoding="utf-8")
    gb.main(["--data", str(data), "build"])
    assert gb.main(["--data", str(data), "validate"]) == 0
    denylist = tmp_path / "denylist.txt"
    denylist.write_text("exampleshop\n# private terms\n", encoding="utf-8-sig")
    assert gb.main(["--data", str(data), "validate", "--denylist", str(denylist)]) == 1


def test_validate_rejects_bad_product_fields(data: Path) -> None:
    products = gb.read_jsonl(data / "products.jsonl")
    products[0]["garment_type"] = "hat"
    (data / "products.jsonl").write_text(gb.dump_jsonl(products), encoding="utf-8")
    assert gb.main(["--data", str(data), "validate"]) == 1


def test_export_t2i_copies_originals_with_captions(data: Path, tmp_path: Path) -> None:
    out = tmp_path / "t2i"
    previous = os.umask(0o022)
    try:
        assert gb.main(["--data", str(data), "export", "t2i", str(out), "--trigger", "gbnd"]) == 0
    finally:
        os.umask(previous)
    assert len(list(out.glob("*.jpg"))) == len(list(out.glob("*.txt"))) == 10
    text = (out / "p0002_front.txt").read_text(encoding="utf-8")
    assert text.startswith("gbnd, black sheer stockings, front view")
    original = data / "images" / "p0002" / "front.jpg"
    assert (out / "p0002_front.jpg").read_bytes() == original.read_bytes()
    assert out.stat().st_mode & 0o777 == 0o755
    assert gb.main(["--data", str(data), "export", "t2i", str(out)]) == 1  # not empty


def test_export_t2i_uses_the_language_separator(data: Path, tmp_path: Path) -> None:
    out = tmp_path / "ja"
    assert (
        gb.main(
            ["--data", str(data), "export", "t2i", str(out), "--lang", "ja", "--trigger", " gbnd "]
        )
        == 0
    )
    assert (out / "p0001_side.txt").read_text(encoding="utf-8").startswith("gbnd、赤いサテン")


def test_export_refuses_bad_targets_and_stale_data(data: Path, tmp_path: Path) -> None:
    assert gb.main(["--data", str(data), "export", "t2i", str(data / "out")]) == 1
    trigger = ["--trigger", "a、b"]
    assert gb.main(["--data", str(data), "export", "t2i", str(tmp_path / "x"), *trigger]) == 1
    (data / "images" / "p0002" / "side.jpg").unlink()
    out = tmp_path / "partial"
    assert gb.main(["--data", str(data), "export", "t2i", str(out)]) == 1
    assert not out.exists()


def test_export_edit_pairs_front_with_other_views(data: Path, tmp_path: Path) -> None:
    out = tmp_path / "edit"
    assert gb.main(["--data", str(data), "export", "edit", str(out), "--square-png"]) == 0
    targets = sorted(p.name for p in (out / "target").glob("*.png"))
    controls = sorted(p.name for p in (out / "control").glob("*.png"))
    assert targets == controls and len(targets) == 8
    assert "p0001_front.png" not in targets
    with Image.open(out / "control" / "p0002_back.png") as im:
        assert im.size == (1024, 1024)
    pairs = gb.read_jsonl(out / "pairs.jsonl")
    assert len(pairs) == 8
    assert pairs[0]["caption"] == "Show the back view of the same dress."
    assert pairs[0]["image_path"] == "target/p0001_back.png"
    assert pairs[0]["control_path"] == "control/p0001_back.png"
    assert (out / pairs[0]["control_path"]).is_file()
