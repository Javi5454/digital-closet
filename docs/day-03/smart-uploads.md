# Day 3: smart uploads

**Goal:** she takes a photo of a garment; the app removes the background and fills in what it is. She can correct it, filter her closet and add her own occasions.
**Time:** two sessions of about 2 hours. Work on your Mac, in `web/`.

The code snippets here show how to call each library. I have **not run them**, so tell me about any error.

## 0. Ideas (15 min)

**Pretrained model:** someone already trained it on huge amounts of data. You only run it.

**Segmentation:** label each pixel. For background removal there are two labels: garment or background.

**CLIP** turns an image into a list of numbers, and a text into another list of the same length. The lists are called **embeddings**. The model was trained so that a picture and its description end up pointing in a similar direction. FashionCLIP is CLIP trained further on fashion products.

**Zero-shot classification:** to classify a photo without training anything, write one sentence per class, and pick the sentence whose embedding is closest to the image's.

## 1. The design

Models take seconds to load and run, so the web page must not wait for them.

```
upload ─► item saved as PENDING ─► page answers at once
                    │
       worker (a second terminal) ─► remove background ─► tag ─► READY
```

This worker is practice for phase 6, where the try-on works the same way.

---

## Session A: the worker and background removal

### A1. Add the libraries

```bash
uv add "rembg[cpu]" "transformers==4.56.2" "torch==2.7.1"
```

Then copy the `[tool.uv]`, `[tool.uv.sources]` and `[[tool.uv.index]]` blocks from `spikes/tryon/pyproject.toml` into `web/pyproject.toml`, without the `torchvision` line. Run `uv lock` and `uv sync`, and check that the lock file has a `+cu126` torch for Linux.

Keep the version pins. In newer `transformers` releases the calls below return something different.

### A2. Model changes

In `Item`:

| Field | Type | Why |
|---|---|---|
| `status` | choices: pending, ready, failed. Default pending | What the worker has to do |
| `cutout` | `ImageField`, may be empty | The garment without background. Keep the original too, so you can redo it |
| `embedding` | `JSONField`, may be empty | Needed for suggestions later |
| `category` | add `blank=True`, default `""` | Empty means "detect it" |

Make and run the migration. Then:

- A **new or replaced** image sets `status` back to pending and clears `cutout` and `embedding`.
- Extend `signals.py` so `cutout` files are deleted too. Add a test for it, like the ones you have.
- The `image` view serves the cutout if there is one, otherwise the original.

### A3. The worker

Create `wardrobe/management/commands/process_items.py` (with an `__init__.py` in `management/` and in `commands/`). A command is a class called `Command`, with a `handle` method.

It should:

1. Load the models **once**, at the start.
2. Loop: take the oldest pending item, process it, mark it ready.
3. If something fails, log the error, mark it failed and continue. One bad photo must not stop the worker.
4. Sleep a couple of seconds when there is nothing to do.
5. Accept `--once`: process what is pending and exit. It makes testing easier.

Think about this: the user may edit an item while the worker is processing it. If you call `item.save()` with the old object, you overwrite their change. Reload it first with `refresh_from_db()`, or use `save(update_fields=[...])`.

### A4. Remove the background

Put the model code in its own module, `wardrobe/ai.py`, so views never import it by accident.

```python
from rembg import new_session, remove

session = new_session("u2net")          # downloads the model the first time
rgba = remove(image, session=session)   # image is a PIL image
```

The result has a fourth channel, **alpha**: how solid each pixel is. Paste it on a white background using alpha as the mask, and save it as JPEG in `cutout`.

```bash
uv run manage.py process_items --once
```

**Check:** upload a garment photo taken on a bed or a chair, run the command and reload. Try `u2netp`, the small version, and compare quality and time.

---

## Session B: tagging, filters and occasions

### B1. Zero-shot tagging

```python
import torch
from transformers import CLIPModel, CLIPProcessor

REPO = "patrickjohncyh/fashion-clip"
REVISION = "7e3ba62ce16b379a1ab479346b66f192e76f51b7"

model = CLIPModel.from_pretrained(REPO, revision=REVISION).eval()
processor = CLIPProcessor.from_pretrained(REPO, revision=REVISION)

with torch.inference_mode():
    image_vector = model.get_image_features(**processor(images=image, return_tensors="pt"))
    text_vectors = model.get_text_features(
        **processor(text=prompts, return_tensors="pt", padding=True)
    )
```

What you write:

1. A dictionary from each category to one or more English prompts, such as `"a photo of a t-shirt"`.
2. **Normalize** every vector (divide it by its length).
3. Multiply `image_vector @ text_vectors.T`. Each number is a **cosine similarity**.
4. Take the best one. With several prompts per category, keep each category's best score.

Save the normalized image vector in `embedding`.

**Only fill what is empty.** Category if it is blank, seasons if none is ticked, occasions if none is chosen. A person's choice always wins. In the form, the empty category option should read "Detect automatically".

### B2. Measure it

Do not trust a model because one example looked right.

1. Upload about 30 garments, and choose their category yourself.
2. Write a command that runs the tagger on them and compares. Print the **accuracy** (correct ÷ total) and every mistake.
3. Change your prompts and measure again.

Keep these numbers. They are the baseline your own classifier must beat later.

Expect category to work much better than season and occasion, which depend on taste more than on the picture. If season guessing is poor, simple rules may do better (outerwear is autumn and winter).

### B3. Filters and own occasions

The list view reads `category`, `season` and `occasion` from `request.GET` and filters. Keep `owner=request.user` first, and only accept season values from a list you define: never pass user text as a field name.

To add an occasion, make a small form with only `name`. The view sets `owner`. Reject a name the user can already see.

I write the pages, once these exist:

| What | Name or context |
|---|---|
| Add occasion URL | `occasion_add` |
| Its template context | `form` |
| List context | `items`, `categories`, `seasons`, `occasions` |

Tell me when your views work, and I will add the filter bar, the new page and a "processing" mark on pending items.

## Tests

Tests must not load the real models: they are slow and need downloads. Replace your functions in `ai.py` with `unittest.mock.patch`, and check that:

1. The worker marks an item ready.
2. A failure marks it failed and the next item is still processed.
3. A category chosen by the user is not overwritten.
4. Filters never show another user's items.

## Questions

1. Why does the worker load the models once, and not for every item?
2. What does a cosine similarity of 1 mean? And 0?
3. Zero-shot always picks some category, even for a photo of a dog. How could you detect that the model is unsure?
4. Why store the embedding, when you already have the image?

## Send me

Your code for review, your accuracy numbers and your answers.
