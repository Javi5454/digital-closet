from django.contrib.auth.decorators import login_required
from django.http import FileResponse
from django.shortcuts import get_object_or_404, redirect, render

from wardrobe.forms import ItemForm, OccasionForm
from wardrobe.models import SEASONS, Item, Occasion


# Create your views here.
@login_required
def wardrobe_list(request):
    user = request.user
    items = Item.objects.filter(owner=user).order_by("-updated_at")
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

    context = {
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
        item = get_object_or_404(Item, pk=pk, owner=request.user)

    if request.method == "POST":
        form = ItemForm(request.POST, request.FILES, instance=item, user=request.user)
        if form.is_valid():
            form.save()
            return redirect("wardrobe:list")
    else:
        form = ItemForm(instance=item, user=request.user)

    return render(request, "wardrobe/item_form.html", {"form": form})


@login_required
def wardrobe_delete_item(request, pk):
    item = get_object_or_404(Item, pk=pk, owner=request.user)
    if request.method == "POST":
        item.delete()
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
            form.save()
            return redirect("wardrobe:list")
    else:
        form = OccasionForm(user=request.user)
    return render(request, "wardrobe/occasion_form.html", {"form": form})
