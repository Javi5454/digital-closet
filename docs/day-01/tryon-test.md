# Day 1: can the GTX 1060 do virtual try-on?

**Goal:** one picture of a person wearing a garment, made on your server.
**Time:** 1 to 2 hours, mostly waiting for downloads (about 4.5 GB of models, plus PyTorch).

This is the riskiest part of the project, so we test it before building anything around it.

The script has been run on the Mac with sample images, where one render at 384×512 took about half a minute. **It has not been run on a GTX 1060**, so memory use and speed there are unknown. The UNet weights alone take 1.5 GB.

## 1. The idea (10 min)

The model is a **diffusion model**. It was trained to remove noise from pictures. To create an image, it starts from pure noise and removes a little at each **step**.

Three models take turns:

| Model | Job |
|---|---|
| Clothes parser (SegFormer) | Labels every pixel (hair, arm, top...) to build the **mask**: the area to repaint |
| VAE | Compresses a picture into a small **latent**, and turns latents back into pictures |
| UNet (CatVTON) | Removes the noise, looking at the person and the garment stacked together |

**Why memory is the problem:** the GPU must hold the model's **weights** plus the **activations** (intermediate results). The script saves memory in four ways:

1. 16-bit numbers for the UNet instead of 32-bit.
2. Only one large model on the GPU at a time.
3. Two small passes through the UNet instead of one double pass.
4. A small image, 384×512.

Find each of the four in `tryon_test.py`. It is the best way to read it.

## 2. Prepare the server

Check the graphics driver:

```bash
nvidia-smi
```

You should see the GTX 1060 and a **driver version**. You need 560 or newer, **but below 590**: NVIDIA removed support for your card in 590. The 580 series is a good choice. If the command fails or the version is outside that range, stop and tell me your Linux version.

Note how much memory is already in use. A desktop environment takes some of your 3 GB, so run the server without one if you can.

Install [uv](https://docs.astral.sh/uv/getting-started/installation/), which manages Python versions and packages, following its official page.

## 3. Copy the files

Copy the `spikes/tryon` folder to the server (with `scp`, or a USB stick). Inside it, create a `photos` folder with:

- **A photo of her:** standing, facing the camera, arms slightly away from the body, good light. The script crops it to a 3:4 vertical frame from the centre.
- **A garment photo:** one item, flat or on a hanger, plain light background, seen from the front. A product photo from a shop is ideal for the first try.

Her photos stay on your own machines. `.gitignore` already keeps `photos/` out of git.

## 4. Install

`tryon` is a **uv project**: `pyproject.toml` lists what it needs and `uv.lock` pins the exact versions. Inside the folder, run:

```bash
uv sync
```

This creates `.venv` with Python 3.12 and installs everything. On Linux it picks the PyTorch build for CUDA 12.6, because many newer builds no longer support your card. Then `uv run` runs a command in that environment, with no need to activate it.

Check that PyTorch can really compute on the GPU:

```bash
uv run python -c "import torch; x = torch.ones(8, 8, device='cuda'); print(torch.cuda.get_device_name(), (x @ x).sum().item())"
```

Expected: the card's name and `512.0`.

## 5. Run

First only the mask, which is quick and runs on the CPU:

```bash
uv run tryon_test.py --person photos/her.jpg --garment photos/top.jpg --type upper --mask-only
```

Open `results/mask.png`. White is what will be repainted. It should cover the current top, the chest and the arms, but not the face. The mask matters a lot: in testing, when it left the chest out, the new top copied the old neckline.

A warning about `unsafe serialization` is expected: the base model is only published in the older file format.

Then the real test. In a second terminal, run `watch -n 1 nvidia-smi` to see the memory move.

```bash
uv run tryon_test.py --person photos/her.jpg --garment photos/top.jpg --type upper
```

## 6. If something fails

| You see | Try |
|---|---|
| `CUDA out of memory` | Add `--low-vram` (much slower) |
| Still out of memory | Also add `--width 288 --height 384` |
| `no GPU found` | Repeat the GPU check in step 4 |
| `the mask is empty` | Use a photo that shows the body part you are replacing |
| Anything else | Send me the whole error message |

## 7. Questions to answer (your first lesson)

Run each experiment and write down what you observe.

1. `--steps 10`, then `30`, then `50`. How do quality and time change?
> The iteration the script makes for get a better quality.
2. `--guidance 1.0`, then `2.5`, then `5`. What does guidance control?
> The noise acceptation.
3. Change `--seed`. Why does the result change?
> The first entry of the model.
4. Why does the script move the VAE to the CPU before running the UNet?
> IDK

### Feedback

1. **Steps: mostly right.** Each step removes a bit of noise, so more steps mean smaller, more careful corrections. Time grows roughly in proportion, and quality improves less and less.
2. **Guidance: not quite.** It controls how strongly the result follows the garment: `noise = without + guidance × (with − without)`. Too high can look harsh.
3. **Seed: right idea.** It decides which random noise the UNet starts from, so a different seed ends in a different picture.
4. **VAE to CPU:** to free GPU memory. The VAE is only needed to encode and decode, so it waits in system RAM while the UNet runs.

**Still to answer:** the clothes parser never goes to the GPU. Why is that reasonable here, and what would we gain and lose by moving it there?
> It is not fully necessary to be in the VRAM and it will use some storage that will be better used by other models.

**Feedback: correct.** The parser doesn't need the GPU, and the memory is better spent on the UNet. (Say *memory* or *VRAM*: *storage* usually means the disk.) What you would gain is speed, but only on a step that runs once, while the UNet runs many times. You could also get both: run the parser on the GPU, then move it off before the UNet starts.

## Send me

- The time and peak memory printed at the end.
- Whether the result looks like her wearing that garment (describe it, or share the image if you are comfortable doing so).
- Your answers to the questions, even if you are unsure.

**What happens next:** if it works, we build the app around it. If it does not fit or looks too poor, we decide together: drop try-on from the January 6 version, or run it on your Mac for the first demo.
