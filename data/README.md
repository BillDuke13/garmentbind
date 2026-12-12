---
pretty_name: garmentbind
license: other
license_name: garmentbind-unreleased
license_link: LICENSE
language:
- en
- ja
- zh
task_categories:
- text-to-image
- image-to-image
tags:
- image
- fashion
- lingerie
- multi-view
- synthetic
- not-for-all-audiences
size_categories:
- n<1K
annotations_creators:
- machine-generated
extra_gated_prompt: >-
  This dataset contains AI-generated product images of women's lingerie. No person
  appears in any image. Confirm the terms below to access the files.
extra_gated_fields:
  I am 18 years of age or older: checkbox
  I will not use this dataset to create sexual content of real people or any content that depicts minors: checkbox
  I accept the dataset license and the takedown policy in this card: checkbox
configs:
- config_name: images
  default: true
  data_dir: images
  drop_labels: true
---

# garmentbind

garmentbind binds women's lingerie products to multi-view reference images and multilingual prompts. Each product has five views on a pure white background with no person, a one-sentence description in English, Japanese, and Chinese, and the exact image-edit prompt that produced each view.

> **Status:** not released. The data files are not licensed for redistribution yet (see [License](#license)). The tooling is at https://github.com/memenow/garmentbind.

## Dataset summary

| Item | Value |
|---|---|
| Products | 90 (84 garments, 6 legwear accessories) |
| Images | 450 (5 views per product) |
| Views | `front`, `back`, `side`, `angle45` (three-quarter front), `detail` (close-up) |
| Garment types | dress 32, skirt_set 16, two_piece_set 12, bodysuit 9, chemise 9, robe_set 4, stockings 3, garter_set 2, swimsuit 1, tights 1, romper 1 |
| Image format | 345 JPEGs and 105 PNGs, stored as returned by the generators |
| Image sizes | 333 square, 102 portrait, 15 landscape. See the [size breakdown](#image-sizes). |
| Text | Captions in en, ja, zh per image; one edit prompt per image (English) |
| Display | Ghost mannequin for garments; invisible leg forms for legwear |

## Image sizes

Dimensions are in pixels, width first. The metadata gives the exact size of each view.

| Format | Dimensions and image counts |
|---|---|
| JPEG | 1024×1024 (291), 912×1136 (41), 1376×752 (5), 1408×704 (4), 1472×704 (3), 1456×704 (1) |
| PNG | 1254×1254 (42), 1024×1536 (27), 1122×1402 (18), 1123×1401 (8), 1199×1312 (5), 1123×1400 (3), 1774×887 (1), 1536×1024 (1) |

## Uses

**Direct uses**

- Fine-tuning text-to-image models on clean product imagery (one caption per image).
- Training image-edit or novel-view models: the front view is the input, and each other view is a target with its edit prompt.
- Reference images for text-to-video and image-to-video generation. The order front (0°), angle45 (45°), side (90°), back (180°) gives a partial turntable.

**Out-of-scope uses**

- Creating sexual content of real, identifiable people.
- Creating any content that depicts minors.
- Presenting generated images as real photos of a product.

## Dataset structure

```
products.jsonl              one row per product (the source of truth)
images/metadata.jsonl       one row per image (generated from products.jsonl)
images/p0001/front.jpg      original JPEG
images/p0001/back.png       original PNG for the same product
```

**`products.jsonl`**

| Field | Type | Description |
|---|---|---|
| `product_id` | string | Stable id, `p0001` to `p0090`. Never reused. |
| `role` | string | `garment` or `accessory` |
| `display` | string | `ghost_mannequin` or `suspended_legs` |
| `garment_type` | string | One of the types in the summary table |
| `description` | object | `en`, `ja`, `zh`: one sentence that describes the product |
| `prompts` | object | `front`, `back`, `side`, `angle45`, `detail`: the image-edit prompt sent for each view |

**`images/metadata.jsonl`**

| Field | Type | Description |
|---|---|---|
| `file_name` | string | [ImageFolder path](https://huggingface.co/docs/datasets/image_dataset) relative to `images/`, including the original `.jpg` or `.png` extension |
| `product_id`, `view` | string | Keys into `products.jsonl` |
| `role`, `display`, `garment_type` | string | Copied from `products.jsonl` for filtering |
| `azimuth_deg` | int or null | Requested view angle (0, 45, 90, 180), or null for `detail`. The actual angle and rotation direction can vary. |
| `derived_from` | string or null | `front` for the other four views; null for `front` |
| `text`, `text_ja`, `text_zh` | string | Caption: description, view phrase, display phrase |
| `edit_prompt` | string | The prompt that produced this image |
| `width`, `height`, `sha256` | int, int, string | Positive pixel dimensions and the 64-character lowercase SHA-256 digest of the original bytes |

Example caption (synthetic, not from the dataset):

```text
red satin slip dress, side view, ghost-mannequin product photo on a pure white background
```

**Loading**

```python
from datasets import load_dataset

images = load_dataset("billduke13/garmentbind", split="train")
products = load_dataset(
    "json",
    data_files="hf://datasets/billduke13/garmentbind/products.jsonl",
    split="train",
)
```

For trainer folders, use `garmentbind.py export` from the GitHub repository. For edit pairs, use the paths in `pairs.jsonl`. A target and its front view share a filename stem, but their extensions and dimensions can differ.

## Dataset creation

**Curation.** Candidate products came from product photos in the women's lingerie category. A rubric-driven review with an LLM listed every garment in each photo and rejected male models, non-garments, garments that were effectively nude as worn, and school-uniform silhouettes. A second pass chose 90 products with distinct silhouettes. Seven selected costume products still resemble uniforms; they are listed under limitations. The product photos are not part of this dataset and are not redistributed.

**Generation.** Grok Imagine generated the initial views on December 5–7, 2026. Most front views began as edits of product photos. The initial front views of p0089 and p0090 used AI-generated reference sheets. The other views use the corresponding generated front view as the reference.

On December 11, 2026, a review led to 105 replacements across 33 products using OpenAI image generation. The changes addressed visible labels, unwanted marks, filled openings, shadows, viewpoint errors, and inconsistent garment details.

- For 16 products, the previous front view served as the reference for a new front view. Each new front view then served as the sole reference for four separate edits. This includes p0044, whose earlier cropped reference lacked a C2PA manifest.
- For the other 17 products, 25 replacement views used the retained front views. This included new detail prompts for p0031 and p0090 to match the fabric and hardware.

All 450 current files retain their original generator bytes. The toolkit identifies a [C2PA manifest store](https://spec.c2pa.org/specifications/specifications/2.5/specs/C2PA_Specification.html) in every file. It checks the container and box structure without verifying cryptographic signatures. See also [OpenAI's guidance on provenance signals](https://help.openai.com/en/articles/8912793-provenance-signals-in-content-processed-by-openai-tools).

**Annotations.** An LLM wrote the descriptions from the product photos. The captions combine a description with fixed view and display phrases. `garment_type` is derived from the English description. Each `edit_prompt` is the exact prompt that the generator received.

**Personal and sensitive information.** No image shows a person. The dataset holds no personal data.

## Bias, risks, and limitations

- One category: women's lingerie, with a skew toward black, white, and pink, satin and stretch fabrics, and mini lengths.
- The back, side, and detail views are inferred by the generator from one front view. They are not photos of the real product.
- The rotation direction of `side` and `angle45` is not controlled. Check by eye before you chain views into a turntable.
- 25 products include nonsquare images. For 24 products, the dimensions vary across views. Use `export --square-png` for local training copies if a trainer requires square images or matching sizes.
- Some costume products resemble uniforms: p0009, p0048, p0063, p0064, p0075, p0083, p0084. Filter them out if your use needs it.
- Captions are machine-written and can miss or misname a detail. The Japanese wording is not consistent across products.

## Known issues

Visual review found these remaining differences. The requested view labels describe the intended camera position. They do not provide calibrated camera poses.

| Product IDs | View | Issue |
|---|---|---|
| p0001, p0002, p0015, p0031, p0062, p0066, p0069, p0075, p0084 | `angle45` | The turn appears small or nearly frontal. |
| p0043 | `back` | The straps and inner dress appear outside the robe. |
| p0082 | `back` | The large waist bow visible in the side and detail views is missing. |

The apparent backing color under fine mesh can vary between views, especially on p0001 and p0080. Stitching, lace motifs, and folds can also vary. Check the relevant views before using a product for fine-detail matching.

## AI-generated content

Created with Grok Imagine and OpenAI image generation. Every image in this dataset is AI-generated.

## Takedown policy

If you hold rights in a product shown here and want it removed, open an issue at https://github.com/memenow/garmentbind/issues or a discussion on this dataset page. Give the `product_id` and the reason. We disable the product first, review the request, and remove it from the next release.

## License

The data files (images, `products.jsonl`, `images/metadata.jsonl`) are not licensed for redistribution yet. See [LICENSE](LICENSE). The tooling is licensed under Apache-2.0.

## Citation

```bibtex
@misc{garmentbind2026,
  title  = {garmentbind: multi-view product images bound to multilingual prompts},
  author = {memenow},
  year   = {2026},
  url    = {https://github.com/memenow/garmentbind}
}
```
