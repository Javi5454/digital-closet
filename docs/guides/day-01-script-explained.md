# How `tryon_test.py` works

Read this with [the script](../../spikes/tryon/tryon_test.py) open beside it.

## 0. The whole thing on one page

```
person photo ──► clothes parser ──► mask (what to repaint)
      │                               │
      └──► erase the masked area ◄────┘
                     │
garment photo ──► VAE encoder ──► latents, stacked: [person / garment]
                                      │
                           random noise + UNet × 30 steps
                                      │
                         VAE decoder (person half only)
                                      │
                     paste back onto the original ──► result
```

The script does not **train** anything. It only runs models other people trained. This is called **inference**.

## 1. Five words you need

| Word | Meaning |
|---|---|
| **Tensor** | A grid of numbers with several dimensions. Images and everything inside the models are tensors |
| **Shape** | The size of each dimension. `(1, 3, 512, 384)` is 1 image, 3 colours, 512 rows, 384 columns |
| **Weights** | The numbers a model learned during training |
| **Activations** | The intermediate results while the model runs. They also use GPU memory |
| **Latent** | A small compressed version of an image that keeps what matters |

## 2. The top of the file

- `PYTORCH_CUDA_ALLOC_CONF` is set **before** importing torch, because torch reads it when it starts. It helps the GPU reuse free memory instead of leaving small unusable gaps.
- `register_heif_opener()` lets Pillow read iPhone photos.
- The `..._REPO` constants say which models to download from Hugging Face. `..._REVISION` pins an exact version, so the script does not change behaviour if someone updates the files.
- `MASK_RULES` says, for each garment type, which parts of the body to repaint and which to protect.

## 3. Preparing the photos (`main`, `load_photo`)

Phones often store a photo sideways, plus a note saying "rotate me". `exif_transpose` applies that note.

Then the two photos are resized to the same size, in different ways:

- `ImageOps.fit` for the person: fills the frame and **crops** what is left over.
- `ImageOps.pad` for the garment: keeps the whole garment and adds **white borders**.

Width and height must be multiples of 16 because the models shrink the image several times, and each halving must give a whole number.

## 4. The mask (`make_mask`, `head_only`)

The clothes parser is a **segmentation** model: it gives every pixel a label.

1. `logits` are scores, one per label, at low resolution.
2. `interpolate` scales them up to the photo's size.
3. `argmax` picks the label with the highest score for each pixel.

Then we turn labels into a black and white mask:

1. White where the label is in the "repaint" list.
2. Fill each row between its leftmost and rightmost white pixel, to cover the chest.
3. `MaxFilter(21)` grows the white area, so a looser garment has room.
4. Paint the protected areas black again.

`head_only` is a **heuristic**: a practical rule that is not guaranteed to work. The parser calls chest skin "face", so it walks down from the forehead and stops where the width drops below 75% of the widest row. If a mask looks wrong around the neck, look here first.

## 5. Numbers instead of pixels (`to_tensor`)

Pixels go from 0 to 255. Neural networks work better with small values centred on zero, so `/ 127.5 - 1` maps them to -1 … 1.

`permute(2, 0, 1)` moves colour to the front, because PyTorch expects `(channels, height, width)`. `unsqueeze(0)` adds the batch dimension.

## 6. Building the model (`load_unet`, `PassThrough`)

We start from **Stable Diffusion inpainting**, a UNet that fills in a masked part of an image. CatVTON retrained only a small part of it: the **self-attention** layers.

**Attention** lets each position in the image look at other positions and copy information from them. That is how the person half can "see" the garment half.

- The script loads CatVTON's weights into the 16 self-attention layers. The renaming is only because the file numbers them differently.
- `load_state_dict` is strict: a missing or wrong-sized weight raises an error.
- The **cross-attention** layers normally read a text prompt. There is none here, so `PassThrough` replaces them and their weights are freed.

A lesson from building this: deleting those layers completely looked harmless, but the garment was ignored. The model was trained with their input added back. Code can run without errors and still be wrong, so always look at the output.

## 7. The try-on (`try_on`)

`@torch.inference_mode()` tells PyTorch we will not train, so it does not keep the information needed for learning. This saves a lot of memory.

`dtype` is **float16** on your GPU: half the size of float32, with less precision. The VAE stays in float32.

### 7.1 Encode

The VAE turns each image into a latent 8 times smaller on each side:

| Tensor | Shape at 384×512 |
|---|---|
| Image | `(1, 3, 512, 384)` |
| Latent | `(1, 4, 64, 48)` |
| Person and garment stacked | `(1, 4, 128, 48)` |
| UNet input | `(1, 9, 128, 48)` |

`dim=2` is height, so `torch.cat(..., dim=2)` puts the person on top of the garment. This is CatVTON's main idea.

The 9 channels of the UNet input are: 4 of noisy image, 1 of mask, and 4 of the masked person with the garment.

### 7.2 Denoise

`latents` starts as pure random noise. The **seed** decides which noise, so the same seed gives the same result on the same machine.

At each step:

1. The UNet predicts which part of the picture is noise. It does this twice: **without** the garment and **with** it.
2. **Classifier-free guidance** exaggerates the difference:

   `noise = without + guidance × (with − without)`

   With `guidance = 1` you get the plain "with" prediction. Higher values follow the garment more strongly, but too high looks harsh.
3. The **scheduler** removes some of that noise. It decides how much at each step.

### 7.3 Decode

`chunk(2, dim=2)[0]` keeps the top half, the person. The VAE decoder turns it back into pixels, and the code maps -1 … 1 back to 0 … 255.

Finally `Image.composite` keeps your original pixels wherever the mask is black, so the face and background are not regenerated. The blur softens the edge.

## 8. Where the memory goes

| Moment | On the GPU |
|---|---|
| Parser | Nothing, it runs on the CPU |
| Encode | VAE |
| Denoise | UNet (about 1.5 GB of weights, plus activations) |
| Decode | VAE, while the UNet stays in system RAM |

`--low-vram` uses `cpu_offload`: each piece of the UNet moves to the GPU only while it is being used. It needs much less memory and is much slower.

## 9. Exercises

Try to answer before running. Keep the answers, and we will go through them.

1. Add `print(latents.shape)` inside the loop. What does it show at `--width 288 --height 384`?
2. Set `--guidance 1.0`. The code still calls the UNet twice. Change it to call it once in that case. How much time do you save?
3. Comment out the row filling in `make_mask`. What changes in the mask, and in the result?
4. Save the latent every 5 steps and decode each one. What appears first: shapes or details?
5. Which lines load files from disk on every run? This is what the app's worker will do only once.

Exercise 5 is the most useful preparation for the app.
