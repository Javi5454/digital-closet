import logging

from django.contrib.auth.decorators import login_required
from django.http import FileResponse, HttpResponse, HttpResponseBadRequest
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from wardrobe.forms import ItemForm, OccasionForm, OutfitForm
from wardrobe.models import SEASONS, Item, Occasion, Outfit, Wear
from wardrobe.utils import matches_search
from wardrobe.weather import get_weather

logger = logging.getLogger(__name__)


# Create your views here.
@login_required
def wardrobe_list(request):
    user = request.user
    items = Item.objects.in_closet_of(user).order_by("-updated_at")
    occasions = Occasion.objects.visible_to(user)

    category = request.GET.get("category")
    if category in Item.Category.values:
        items = items.filter(category=category)

    season = request.GET.get("season")
    if season in SEASONS:
        items = items.filter(**{f"{season}": True})

    occasion = request.GET.get("occasion", "")
    if occasion.isdecimal():
        items = items.filter(occasions__in=occasions.filter(pk=occasion))

    search = request.GET.get("q", "").strip()
    if search:
        items = [item for item in items if matches_search(search, item.name)]

    context = {
        "search": search,
        "items": items,
        "categories": Item.Category.choices,
        "seasons": [(name, Item._meta.get_field(name).verbose_name) for name in SEASONS],
        "occasions": occasions,
    }
    return render(request, "wardrobe/item_list.html", context)


@login_required
def wardrobe_save_item(request, pk=None):
    """Add a new item, or edit an existing one when pk is given."""
    if pk is None:
        item = Item(owner=request.user)
    else:
        item = get_object_or_404(Item.objects.in_closet_of(request.user), pk=pk)

    if request.method == "POST":
        form = ItemForm(request.POST, request.FILES, instance=item, user=request.user)
        if form.is_valid():
            form.save()
            action = "uploaded" if pk is None else "edited"
            logger.info("User %s %s item %s", request.user.pk, action, item.pk)
            return redirect("wardrobe:list")
        photo = request.FILES.get("image")
        if photo and form.has_error("image"):
            # The type and size explain most problems, such as a format we cannot open
            logger.warning(
                "User %s sent a photo that was refused: type %r, %s bytes",
                request.user.pk,
                photo.content_type,
                photo.size,
            )
    else:
        form = ItemForm(instance=item, user=request.user)

    return render(request, "wardrobe/item_form.html", {"form": form})


@login_required
def wardrobe_delete_item(request, pk):
    item = get_object_or_404(Item.objects.in_closet_of(request.user), pk=pk)
    if request.method == "POST":
        item.remove_from_closet()
        action = "archived" if item.archived else "deleted"
        logger.info("User %s %s item %s", request.user.pk, action, pk)
        return redirect("wardrobe:list")
    return render(request, "wardrobe/item_confirm_delete.html", {"item": item})


@login_required
def wardrobe_get_image_item(request, pk):
    item = get_object_or_404(Item, pk=pk, owner=request.user)

    # The edit page asks for one version, to preview the choice before it is saved
    version = request.GET.get("version")
    if version == "original":
        photo = item.image
    elif version == "cutout":
        photo = item.cutout or item.image
    else:
        photo = item.photo
    return FileResponse(photo.open("rb"), content_type="image/jpeg")


@login_required
def wardrobe_add_occasion(request):
    if request.method == "POST":
        form = OccasionForm(request.POST, user=request.user)

        if form.is_valid():
            form.instance.owner = request.user
            occasion = form.save()
            logger.info("User %s created occasion %s", request.user.pk, occasion.pk)
            return redirect("wardrobe:list")
    else:
        form = OccasionForm(user=request.user)
    return render(request, "wardrobe/occasion_form.html", {"form": form})


@login_required
def outfit_list(request):
    outfits = (
        Outfit.objects.filter(owner=request.user)
        .order_by("-created_at")
        .prefetch_related("items", "wears")
    )

    search = request.GET.get("q", "").strip()
    if search:
        outfits = [
            outfit
            for outfit in outfits
            if matches_search(search, outfit.name, *(item.name for item in outfit.items.all()))
        ]

    return render(request, "wardrobe/outfit_list.html", {"outfits": outfits, "search": search})


@login_required
def outfit_save(request, pk=None):
    """Add a new outfit, or edit an existing one when pk is given."""
    if pk is None:
        outfit = Outfit(owner=request.user)
    else:
        outfit = get_object_or_404(Outfit, pk=pk, owner=request.user)

    if request.method == "POST":
        form = OutfitForm(request.POST, instance=outfit, user=request.user)
        if form.is_valid():
            form.save()
            action = "created" if pk is None else "edited"
            logger.info("User %s %s outfit %s", request.user.pk, action, outfit.pk)
            return redirect("wardrobe:outfit_list")
    else:
        form = OutfitForm(instance=outfit, user=request.user)

    return render(request, "wardrobe/outfit_form.html", {"form": form})


@login_required
def outfit_delete(request, pk):
    outfit = get_object_or_404(Outfit, pk=pk, owner=request.user)
    wears = outfit.wears.count()
    if request.method == "POST":
        outfit.delete_with_archived_items()
        logger.info("User %s deleted outfit %s, worn %s times", request.user.pk, pk, wears)
        return redirect("wardrobe:outfit_list")
    context = {"outfit": outfit, "wears": wears}
    return render(request, "wardrobe/outfit_confirm_delete.html", context)


@login_required
@require_POST
def outfit_wear(request, pk):
    outfit = get_object_or_404(Outfit, pk=pk, owner=request.user)
    if outfit.has_archived_items:
        return HttpResponseBadRequest()  # She no longer has all the clothes

    location = request.session.get("location")
    weather = get_weather(*location) if location else None
    # A double tap finds the wear that already exists
    _, created = Wear.objects.get_or_create(
        outfit=outfit, date=timezone.localdate(), defaults=weather or {}
    )
    if created:
        detail = "with" if weather else "without"
        logger.info("User %s wore outfit %s, %s weather", request.user.pk, outfit.pk, detail)
    return redirect_to_outfit(request, outfit)


@login_required
@require_POST
def outfit_rate(request, pk):
    outfit = get_object_or_404(Outfit, pk=pk, owner=request.user)
    ratings = {str(value): value for value in Outfit.Rating.values}
    rating = request.POST.get("rating")
    if rating not in ratings:
        return HttpResponseBadRequest()
    outfit.rating = ratings[rating]
    outfit.save(update_fields=["rating"])
    logger.info("User %s rated outfit %s with %s", request.user.pk, outfit.pk, outfit.rating)
    return redirect_to_outfit(request, outfit)


def redirect_to_outfit(request, outfit):
    """Go back to the same place of the list, with the same search."""
    query = f"?{request.GET.urlencode()}" if request.GET else ""
    return redirect(f"{reverse('wardrobe:outfit_list')}{query}#outfit-{outfit.pk}")


@login_required
@require_POST
def set_location(request):
    try:
        latitude = float(request.POST.get("latitude", ""))
        longitude = float(request.POST.get("longitude", ""))
    except ValueError:
        return HttpResponseBadRequest()

    if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
        return HttpResponseBadRequest()

    request.session["location"] = [round(latitude, 1), round(longitude, 1)]
    return HttpResponse(status=204)  # No content, but successful
