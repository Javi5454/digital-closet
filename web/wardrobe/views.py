from django.contrib.auth.decorators import login_required
from django.http import FileResponse
from django.shortcuts import get_object_or_404, redirect, render

from wardrobe.forms import ItemForm
from wardrobe.models import Item


# Create your views here.
@login_required
def wardrobe_list(request):
    user = request.user
    items = Item.objects.filter(owner=user).order_by("-updated_at")
    context = {
        "items": items,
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

    return FileResponse(item.cutout or item.image.open("rb"), content_type="image/jpeg")
