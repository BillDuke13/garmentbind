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
| Image format | JPEG, as returned by the generator, with its C2PA manifest (one exception, see below) |
| Image sizes | 1024×1024 for 72 products, 912×1136 for 14 products, landscape (up to 1472×704) for 4 products. All views of a product share one size, except p0090 (1456×704 front, 1472×704 other views). |
| Text | Captions in en, ja, zh per image; one edit prompt per image (English) |
| Display | Ghost mannequin for garments; invisible leg forms for legwear |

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
images/p0001/front.jpg      ... back.jpg, side.jpg, angle45.jpg, detail.jpg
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
| `file_name` | string | Image path relative to `images/` |
| `product_id`, `view` | string | Keys into `products.jsonl` |
| `role`, `display`, `garment_type` | string | Copied from `products.jsonl` for filtering |
| `azimuth_deg` | int or null | 0, 45, 90, 180; null for `detail`. The rotation direction is not controlled. |
| `derived_from` | string or null | `front` for the other four views; null for `front` |
| `text`, `text_ja`, `text_zh` | string | Caption: description, view phrase, display phrase |
| `edit_prompt` | string | The prompt that produced this image |
| `width`, `height`, `sha256` | int, int, string | Read from the file |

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

For trainer folders (image plus `.txt` caption, or edit pairs), use `garmentbind.py export` from the GitHub repository.

## Dataset creation

**Curation.** Candidate products came from product photos in the women's lingerie category. A rubric-driven review with an LLM listed every garment in each photo and rejected male models, non-garments, garments that were effectively nude as worn, and school-uniform silhouettes. A second pass chose 90 products with distinct silhouettes. Seven selected costume products still resemble uniforms; they are listed under limitations. The product photos are not part of this dataset and are not redistributed.

**Generation.** Every image was made with Grok Imagine image editing between 2026-12-05 and 2026-12-07:

- The `front` view is an edit of a product photo that removes the person, the background, and every other item, and shows the empty garment on a ghost mannequin.
- The other four views are edits of the generated front view.
- The images are the unmodified generator outputs. Each file keeps the C2PA manifest that the generator embedded.

Exceptions:

- The front views of p0089 and p0090 are edits of AI-generated reference sheets, not product photos.
- The front view of p0044 is a crop of a wider generator output, re-encoded as JPEG so that it matches the framing of the other four views, which were edited from this crop. It has no C2PA manifest. Its `edit_prompt` is the prompt of the wider output.

**Annotations.** An LLM wrote the descriptions from the product photos. The captions combine a description with fixed view and display phrases. `garment_type` is derived from the English description. Each `edit_prompt` is the exact prompt that the generator received.

**Personal and sensitive information.** No image shows a person. The dataset holds no personal data.

## Bias, risks, and limitations

- One category: women's lingerie, with a skew toward black, white, and pink, satin and stretch fabrics, and mini lengths.
- The back, side, and detail views are inferred by the generator from one front view. They are not photos of the real product.
- The rotation direction of `side` and `angle45` is not controlled. Check by eye before you chain views into a turntable.
- 18 products are not square. Pad them if a trainer needs square or matching sizes (`export --square-png` does this).
- Some costume products resemble uniforms: p0009, p0048, p0063, p0064, p0075, p0083, p0084. Filter them out if your use needs it.
- Captions are machine-written and can miss or misname a detail. The Japanese wording is not consistent across products.

## Known issues

A spot check of 18 products found these defects. They need a new generation and are kept for now. Other products can have similar defects.

| product_id | View | Issue |
|---|---|---|
| p0001 | back | Shows one stocking instead of a pair |
| p0008 | all | A skin-tone band shows at the waist; the side view has a floor shadow |
| p0013 | front, angle45 | A neck label with text is visible; angle45 is nearly the same as front |
| p0020 | angle45 | Lace placement differs from the other views |
| p0031 | detail | Shows a lace panel and a glitter ruffle that the garment does not have |
| p0044 | angle45 | Nearly frontal, not a 45° turn |
| p0062 | detail | Cutout shape and strap ends differ from the front view |
| p0074 | front, side, angle45 | A round badge on the skirt; angle45 shows a side view |
| p0089 | angle45 | Turned about 15°, not 45° |
| p0090 | detail | Shows a lace panel that the other views do not have |

## AI-generated content

Created with Grok. Every image in this dataset is AI-generated.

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
