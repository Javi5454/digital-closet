from functools import cache

import torch
from transformers import CLIPModel, CLIPProcessor

from wardrobe.models import SEASONS

REPO = "patrickjohncyh/fashion-clip"
REVISION = "7e3ba62ce16b379a1ab479346b66f192e76f51b7"

CATEGORY_PROMPTS = {
    "TOP": [
        "a photo of a t-shirt",
        "a photo of a sweater",
        "a photo of a casual button-down shirt",
        "a photo of a fitted crop top",
    ],
    "BOTTOM": [
        "a photo of a pair of casual pants",
        "a photo of high-waisted jeans",
        "a photo of a pleated midi skirt",
        "a photo of tailored formal trousers",
        "a photo of denim shorts",
        "a photo of a mini skirt",
    ],
    "DRESS": [
        "a photo of a floral summer dress",
        "a photo of an elegant cocktail dress",
        "a photo of a casual midi dress",
        "a photo of a slip dress",
        "a photo of a structured A-line dress",
    ],
    "OUTERWEAR": [
        "a photo of a casual denim jacket",
        "a photo of a long wool coat",
        "a photo of a tailored blazer",
        "a photo of a leather biker jacket",
        "a photo of a lightweight trench coat",
        "a photo of a puffer jacket",
    ],
    "SHOES": [
        "a photo of a pair of sneakers",
        "a photo of leather ankle boots",
        "a photo of strappy sandals",
        "a photo of formal dress shoes",
        "a photo of casual loafers",
    ],
    "BAG": [
        "a photo of a structured leather handbag",
        "a photo of a casual canvas tote bag",
        "a photo of a crossbody bag",
        "a photo of a stylish backpack",
        "a photo of an evening clutch",
    ],
    "JEWELRY": [
        "a photo of a delicate gold necklace",
        "a photo of a pair of silver hoop earrings",
        "a photo of a statement cocktail ring",
        "a photo of a woven chain bracelet",
        "a photo of a pearl drop necklace",
    ],
    "ACCESSORY": [
        "a photo of a wide-brim sun hat",
        "a photo of a silk patterned scarf",
        "a photo of a leather casual belt",
        "a photo of oversized sunglasses",
        "a photo of a knitted winter beanie",
        "a photo of a bow tie",
    ],
}

# Artículos que no varían por temporada (el prompt no depende del clima/estación)
ALL_SEASON_CATEGORIES = {"BAG", "JEWELRY", "ACCESSORY"}

# ──────────────────────────────────────────────────────────────
# TEMPORADA / CLIMA
# ──────────────────────────────────────────────────────────────
SEASON_PROMPTS = {
    ("spring", "summer"): [
        "a photo of light summer clothing",
        "a photo of a short sleeve garment",
        "a photo of breathable linen fabric",
        "a photo of pastel colored casual wear",
        "a photo of sandals or light footwear",
    ],
    ("autumn", "winter"): [
        "a photo of warm winter clothing",
        "a photo of a thick long sleeve garment",
        "a photo of heavy insulated outerwear",
        "a photo of earth tone layered clothing",
        "a photo of winter boots",
    ],
}


# ──────────────────────────────────────────────────────────────
# OCASIÓN / CONTEXTO DE USO
# ──────────────────────────────────────────────────────────────
OCCASION_PROMPTS = {
    "daily": [
        "a photo of casual everyday clothing",
        "a photo of comfortable casual wear",
        "a photo of a casual top, skirt or dress for every day",
    ],
    "work": [
        "a photo of formal office clothing",
        "a photo of business attire",
        "a photo of professional suits",
    ],
    "dinner": [
        "a photo of an elegant evening outfit",
        "a photo of sophisticated cocktail wear",
    ],
    "sports": [
        "a photo of athletic sportswear",
        "a photo of performance training clothing",
        "a photo of gym outfits",
    ],
}


@cache
def get_clip():
    model = CLIPModel.from_pretrained(REPO, revision=REVISION).eval()
    processor = CLIPProcessor.from_pretrained(REPO, revision=REVISION)
    return model, processor


def normalize(vectors):
    return vectors / vectors.norm(dim=-1, keepdim=True)


def embed_image(photo):
    model, processor = get_clip()
    with torch.inference_mode():
        vector = model.get_image_features(**processor(images=photo, return_tensors="pt"))
        return normalize(vector).cpu().numpy()[0].tolist()


@cache
def embed_texts(texts):
    model, processor = get_clip()
    with torch.inference_mode():
        vector = model.get_text_features(**processor(text=texts, return_tensors="pt", padding=True))
        return normalize(vector)


def score(embedding, prompts):
    """Return the best similarity for each label"""
    image = torch.tensor(embedding)
    return {
        label: (embed_texts(tuple(texts)) @ image).max().item() for label, texts in prompts.items()
    }


def best(scores):
    return max(scores, key=scores.get)


def guess_category(embedding):
    return best(score(embedding, CATEGORY_PROMPTS))


def guess_season(category, embedding):
    if category in ALL_SEASON_CATEGORIES:
        return SEASONS
    return best(score(embedding, SEASON_PROMPTS))


def guess_occasion(embedding):
    return best(score(embedding, OCCASION_PROMPTS))
