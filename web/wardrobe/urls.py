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
    path("outfits/", views.outfit_list, name="outfit_list"),
    path("outfits/add/", views.outfit_save, name="outfit_add"),
    path("outfits/<int:pk>/edit/", views.outfit_save, name="outfit_edit"),
    path("outfits/<int:pk>/delete/", views.outfit_delete, name="outfit_delete"),
    path("outfits/<int:pk>/wear/", views.outfit_wear, name="outfit_wear"),
    path("outfits/<int:pk>/rate/", views.outfit_rate, name="outfit_rate"),
    path("location/", views.set_location, name="set_location"),
]
