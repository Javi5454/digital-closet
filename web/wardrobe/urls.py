from django.urls import path

from . import views

app_name = "wardrobe"

urlpatterns = [
    path("", views.wardrobe_list, name="list"),
    path("add/", views.wardrobe_save_item, name="add"),
    path("<int:pk>/delete/", views.wardrobe_delete_item, name="delete"),
    path("<int:pk>/image/", views.wardrobe_get_image_item, name="image"),
    path("<int:pk>/edit/", views.wardrobe_save_item, name="edit"),
    path("occasions/add/", views.wardrobe_add_occasion, name="occasion_add"),
]
