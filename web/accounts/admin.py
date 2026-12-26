from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from .models import User


# Register your models here.
@admin.register(User)
class ClosetUserAdmin(UserAdmin):
    fieldsets = UserAdmin.fieldsets + (("Closet", {"fields": ("role",)}),)
    add_fieldsets = UserAdmin.add_fieldsets + (("Closet", {"fields": ("role",)}),)
