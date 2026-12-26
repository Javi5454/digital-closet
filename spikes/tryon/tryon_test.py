"""Day 1 test: can virtual try-on run on a 3 GB GPU?

Uses the CatVTON weights (Zheng Chong et al., licence CC BY-NC-SA 4.0:
personal, non-commercial use). The code is a small rewrite that keeps only
one model at a time on the GPU.

    python tryon_test.py --person photos/her.jpg --garment photos/top.jpg --type upper
"""

import argparse
import os
import time
from pathlib import Path

# Must be set before torch is imported. Reduces GPU memory fragmentation.
os.environ.setdefault("PYTORCH_CUDA_ALLOC_CONF", "expandable_segments:True")

import numpy as np
import torch
from accelerate import cpu_offload
from diffusers import AutoencoderKL, DDIMScheduler, UNet2DConditionModel
from huggingface_hub import snapshot_download
from PIL import Image, ImageFilter, ImageOps
from pillow_heif import register_heif_opener
from safetensors.torch import load_file
from transformers import AutoModelForSemanticSegmentation, SegformerImageProcessor

register_heif_opener()  # lets Pillow open iPhone .heic photos

BASE_REPO = "booksforcharlie/stable-diffusion-inpainting"
BASE_REVISION = "d260cf3646fe94c6d5d70820b77512f836d7cce2"
CATVTON_REPO = "zhengchong/CatVTON"
CATVTON_REVISION = "2969fcf85fe62f2036605716f0b56f0b81d01d79"
VAE_REPO = "stabilityai/sd-vae-ft-mse"
PARSER_REPO = "mattmdjaga/segformer_b2_clothes"

# Labels of the clothes parser.
HAT, HAIR, GLASSES, UPPER, SKIRT, PANTS, DRESS, BELT = 1, 2, 3, 4, 5, 6, 7, 8
L_SHOE, R_SHOE, FACE, L_LEG, R_LEG, L_ARM, R_ARM, BAG, SCARF = range(9, 18)

# For each garment type: (areas to repaint, areas to protect)
MASK_RULES = {
    "upper": ([UPPER, DRESS, L_ARM, R_ARM], [HAT, HAIR, GLASSES, FACE, SKIRT, PANTS, BAG]),
    "lower": ([SKIRT, PANTS, BELT, L_LEG, R_LEG], [HAIR, FACE, UPPER, L_SHOE, R_SHOE, BAG]),
    "overall": (
        [UPPER, DRESS, SKIRT, PANTS, BELT, L_ARM, R_ARM, L_LEG, R_LEG],
        [HAT, HAIR, GLASSES, FACE, L_SHOE, R_SHOE, BAG],
    ),
}


def load_photo(path):
    # exif_transpose applies the rotation that phones store as metadata
    return ImageOps.exif_transpose(Image.open(path)).convert("RGB")


def head_only(face):
    """The parser also labels neck and chest skin as "face". Keep only the head:
    walk down from the forehead and stop where it narrows into the neck."""
    widest = 0
    for y, width in enumerate(face.sum(axis=1)):
        widest = max(widest, width)
        if widest and width < 0.75 * widest:
            head = face.copy()
            head[y:] = False
            return head
    return face


def make_mask(person, garment_type):
    """Find the pixels to repaint (white). Runs on the CPU."""
    processor = SegformerImageProcessor.from_pretrained(PARSER_REPO)
    model = AutoModelForSemanticSegmentation.from_pretrained(PARSER_REPO).eval()
    with torch.inference_mode():
        logits = model(**processor(images=person, return_tensors="pt")).logits
    logits = torch.nn.functional.interpolate(
        logits, size=person.size[::-1], mode="bilinear", align_corners=False
    )
    labels = logits.argmax(dim=1)[0].numpy()

    repaint, protect = MASK_RULES[garment_type]
    mask = Image.fromarray((np.isin(labels, repaint) * 255).astype(np.uint8))
    # Fill each row from the leftmost to the rightmost white pixel. This covers the
    # chest and other gaps, so a new neckline does not copy the old one.
    filled = np.array(mask)
    # Only down to the lowest pixel of the clothes being replaced
    rows = np.flatnonzero(
        np.isin(labels, repaint).any(axis=1)
        if garment_type != "upper"
        else np.isin(labels, [UPPER, DRESS]).any(axis=1)
    )
    for row in filled[: rows[-1] + 1] if rows.size else []:
        white = np.flatnonzero(row)
        if white.size:
            row[white[0] : white[-1] + 1] = 255
    mask = Image.fromarray(filled)
    # Grow the mask so the new garment can have a different shape from the old one
    mask = mask.filter(ImageFilter.MaxFilter(21))
    pixels = np.array(mask)
    pixels[np.isin(labels, [label for label in protect if label != FACE])] = 0
    pixels[head_only(labels == FACE)] = 0
    return Image.fromarray(pixels)


def to_tensor(image):
    """PIL image -> tensor of shape (1, 3, H, W) with values in [-1, 1]."""
    array = np.array(image, dtype=np.float32) / 127.5 - 1.0
    return torch.from_numpy(array).permute(2, 0, 1).unsqueeze(0)


class PassThrough(torch.nn.Module):
    """Stands in for a layer and returns its input unchanged."""

    def forward(self, hidden_states, **kwargs):
        return hidden_states


def load_unet():
    unet = UNet2DConditionModel.from_pretrained(BASE_REPO, revision=BASE_REVISION, subfolder="unet")

    # Replace the self-attention weights with the ones CatVTON trained for try-on
    folder = snapshot_download(
        CATVTON_REPO, revision=CATVTON_REVISION, allow_patterns=["dresscode-16k-512/attention/*"]
    )
    weights = load_file(Path(folder) / "dresscode-16k-512" / "attention" / "model.safetensors")
    # The file numbers the 16 self-attention layers 0, 8, 16, ... (the authors'
    # code counted their sub-modules too), so we translate that to 0, 1, 2, ...
    renamed = {}
    for key, value in weights.items():
        index, rest = key.split(".", 1)
        renamed[f"{int(index) // 8}.{rest}"] = value
    attention = torch.nn.ModuleList(
        [module for name, module in unet.named_modules() if name.endswith("attn1")]
    )
    attention.load_state_dict(renamed)  # fails if anything is missing or does not fit

    # CatVTON uses no text prompt, so the weights of the text cross-attention
    # layers can be dropped. The layers must still pass their input through,
    # because the model was trained with that signal added back.
    for module in unet.modules():
        if getattr(module, "attn2", None) is not None:
            module.attn2 = PassThrough()
    return unet.eval()


def free_memory(device):
    if device == "cuda":
        torch.cuda.empty_cache()


@torch.inference_mode()
def try_on(person, garment, mask, args, device):
    # Half precision halves the memory. The VAE stays in full precision because
    # it can produce black images in half precision on some cards.
    dtype = torch.float16 if device == "cuda" else torch.float32
    generator = torch.Generator("cpu").manual_seed(args.seed)

    vae = AutoencoderKL.from_pretrained(VAE_REPO).eval()
    unet = load_unet().to(dtype=dtype)
    scheduler = DDIMScheduler.from_pretrained(
        BASE_REPO, revision=BASE_REVISION, subfolder="scheduler"
    )

    image = to_tensor(person)
    mask_t = (torch.from_numpy(np.array(mask, dtype=np.float32) / 255.0) >= 0.5).float()[None, None]
    masked_image = image * (mask_t < 0.5)

    # Step 1: compress both pictures into small "latents" with the VAE
    vae.to(device)
    scale = vae.config.scaling_factor
    person_latent = vae.encode(masked_image.to(device)).latent_dist.mode() * scale
    garment_latent = vae.encode(to_tensor(garment).to(device)).latent_dist.mode() * scale
    vae.to("cpu")
    free_memory(device)

    person_latent, garment_latent = person_latent.to(dtype), garment_latent.to(dtype)
    mask_latent = torch.nn.functional.interpolate(
        mask_t, size=person_latent.shape[-2:], mode="nearest"
    ).to(device, dtype)

    # CatVTON's idea: stack person and garment into one tall picture
    condition = torch.cat([person_latent, garment_latent], dim=2)
    no_garment = torch.cat([person_latent, torch.zeros_like(garment_latent)], dim=2)
    mask_latent = torch.cat([mask_latent, torch.zeros_like(mask_latent)], dim=2)

    # Step 2: start from noise and remove it little by little
    latents = torch.randn(condition.shape, generator=generator).to(device, dtype)
    scheduler.set_timesteps(args.steps, device=device)

    if args.low_vram:
        cpu_offload(unet, execution_device=torch.device(device))  # very slow
    else:
        unet.to(device)

    for i, t in enumerate(scheduler.timesteps, start=1):

        def predict_noise(cond):
            model_input = torch.cat([latents, mask_latent, cond], dim=1)
            return unet(model_input, t, encoder_hidden_states=None, return_dict=False)[0]

        # Classifier-free guidance, as two passes instead of one batch of two
        without = predict_noise(no_garment)
        with_garment = predict_noise(condition)
        noise = without + args.guidance * (with_garment - without)
        latents = scheduler.step(noise, t, latents, eta=1.0, generator=generator).prev_sample
        print(f"\rstep {i}/{args.steps}", end="", flush=True)
    print()

    del unet
    free_memory(device)

    # Step 3: keep the person half and turn it back into pixels
    person_half = latents.chunk(2, dim=2)[0].float() / scale
    vae.to(device)
    decoded = vae.decode(person_half).sample
    if not torch.isfinite(decoded).all():
        raise RuntimeError("The result contains NaN values")
    array = ((decoded / 2 + 0.5).clamp(0, 1)[0].permute(1, 2, 0).cpu().numpy() * 255).round()
    result = Image.fromarray(array.astype(np.uint8))

    # Keep the original pixels (face, background) outside the mask
    soft_mask = mask.filter(ImageFilter.GaussianBlur(3))
    return Image.composite(result, person, soft_mask)


def main():
    parser = argparse.ArgumentParser(description="Virtual try-on test")
    parser.add_argument("--person", required=True)
    parser.add_argument("--garment", required=True)
    parser.add_argument("--type", choices=MASK_RULES, default="upper")
    parser.add_argument("--width", type=int, default=384)
    parser.add_argument("--height", type=int, default=512)
    parser.add_argument("--steps", type=int, default=30)
    parser.add_argument("--guidance", type=float, default=2.5)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--mask-only", action="store_true", help="only create the mask")
    parser.add_argument("--low-vram", action="store_true", help="use if you run out of memory")
    args = parser.parse_args()
    if args.width % 16 or args.height % 16:
        parser.error("--width and --height must be multiples of 16")

    if torch.cuda.is_available():
        device = "cuda"
    elif torch.backends.mps.is_available():
        device = "mps"
    else:
        parser.error("no GPU found")

    size = (args.width, args.height)
    person = ImageOps.fit(load_photo(args.person), size, Image.LANCZOS)  # crops to 3:4
    garment = ImageOps.pad(load_photo(args.garment), size, Image.LANCZOS, color="white")

    output = Path("results")
    output.mkdir(exist_ok=True)
    mask = make_mask(person, args.type)
    mask.save(output / "mask.png")
    if not mask.getbbox():
        parser.error("the mask is empty: use a photo that shows the body part for this type")
    if args.mask_only:
        print("Saved results/mask.png")
        return

    start = time.time()
    result = try_on(person, garment, mask, args, device)
    name = f"{Path(args.person).stem}_{Path(args.garment).stem}_{args.width}x{args.height}.png"
    result.save(output / name)
    print(f"Saved results/{name} in {time.time() - start:.0f} s")
    if device == "cuda":
        print(f"Peak GPU memory: {torch.cuda.max_memory_reserved() / 1024**3:.2f} GB")


if __name__ == "__main__":
    main()
