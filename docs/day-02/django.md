# Day 2: Django, users, roles and uploads

**Goal:** she can log in, upload a photo of a garment, see her closet and delete items. Nobody else can see her photos.
**Time:** two sessions of 1 to 2 hours. Work on your Mac.

You write the Python. The pages are already written, in `web/templates/`.

## 0. How Django works (10 min)

A request goes through three things you write:

```
browser ─► urls.py (which view?) ─► views.py (what to do) ─► template (the page)
                                        │
                                    models.py (the database)
```

A **project** holds the settings. It is made of **apps**, each with one job. We will have two: `accounts` (users and roles) and `wardrobe` (clothes).

A **model** is a Python class that becomes a database table. A **migration** is the file that creates or changes that table.

---

## Session A: project, users and roles

### A1. Create the project

`web` is already a **uv project**: `pyproject.toml` lists Django, Pillow and pillow-heif, and `uv.lock` pins their versions. From the repository root:

```bash
cd web
```

```bash
uv sync
```

```bash
uv run django-admin startproject config .
```

```bash
uv run manage.py startapp accounts
```

```bash
uv run manage.py startapp wardrobe
```

`uv run` uses the project's environment, so you don't need to activate anything. To add a package later, use `uv add <name>`, and commit both `pyproject.toml` and `uv.lock`.

This environment is separate from the try-on one, on purpose: they need different libraries.

**Do not run `migrate` yet.**

### A2. A custom user model (before the first migration)

Changing the user model after the first migration is very painful, so we do it now.

In `accounts/models.py`, create `User`, which inherits from `AbstractUser`, with one extra field, `role`:

- Use a `models.TextChoices` class with two values: `ADMIN` and `MEMBER`.
- The default is `MEMBER`.

The role decides the permissions, so there is one source of truth:

- In `save()`, set `is_staff` and `is_superuser` to `True` for admins and `False` for members.
- `createsuperuser` must create an admin. Write a manager that inherits from `UserManager`, overrides `create_superuser` to set `role`, and assign it with `objects = ...`.

Then in `config/settings.py`:

```python
AUTH_USER_MODEL = "accounts.User"
```

Add `accounts` and `wardrobe` to `INSTALLED_APPS`.

In `accounts/admin.py`, register your user with `UserAdmin` and add `role` to its `fieldsets` and `add_fieldsets`, so admins can create users and choose their role.

Now:

```bash
uv run manage.py makemigrations accounts
```

```bash
uv run manage.py migrate
```

```bash
uv run manage.py createsuperuser
```

### A3. Login and languages

In `config/settings.py`:

1. Add `BASE_DIR / "templates"` to `TEMPLATES[0]["DIRS"]`.
2. Add `django.middleware.locale.LocaleMiddleware` to `MIDDLEWARE`, **after** `SessionMiddleware` and **before** `CommonMiddleware`. The order matters.
3. Set `LANGUAGES` to English and Spanish.
4. Set `LOGIN_URL = "login"`, `LOGIN_REDIRECT_URL = "/"` and `LOGOUT_REDIRECT_URL = "login"`.

In `config/urls.py`, include:

| Path | Include |
|---|---|
| `accounts/` | `django.contrib.auth.urls` |
| `i18n/` | `django.conf.urls.i18n` |
| (empty) | `wardrobe.urls` |

For now, `wardrobe/urls.py` needs `app_name = "wardrobe"` and an empty `urlpatterns`.

**Check:** run `uv run manage.py runserver` and open `http://127.0.0.1:8000/accounts/login/`. You see the login page. Logging in then fails at `/`, which is expected until session B.

---

## Session B: clothes and uploads

### B1. Models

In `wardrobe/models.py`:

**`Occasion`**: `name`, and `owner` (a `ForeignKey` to the user that may be empty). Empty means a default occasion that everyone has. A filled owner means a user added it.

**`Item`**:

| Field | Type |
|---|---|
| `owner` | `ForeignKey` to the user, delete with the user |
| `name` | short text |
| `category` | choices: top, bottom, dress, outerwear, shoes, bag, accessory |
| `spring`, `summer`, `autumn`, `winter` | booleans |
| `occasions` | `ManyToManyField` to `Occasion`, may be empty |
| `image` | `ImageField` |
| `created` | set automatically |

Hints:

- Point to the user with `settings.AUTH_USER_MODEL`, not by importing the class.
- Wrap every label and choice in `gettext_lazy`, so it can be translated later.
- Give `upload_to` a function that returns something like `user_3/<random>.jpg`. Use `uuid4`, so file names reveal nothing and never collide.

In settings, set `MEDIA_ROOT = BASE_DIR / "media"`. Then make and run the migrations, and register both models in the admin. Add the occasions daily, work and dinner there.

### B2. iPhone photos

In `wardrobe/apps.py`, add a `ready()` method that calls `register_heif_opener()`. Django can then accept HEIC files.

Browsers often cannot display HEIC, and phone photos are huge. So before saving, convert every upload:

1. Open it with Pillow.
2. Apply `ImageOps.exif_transpose` (you know why from day 1).
3. Convert to RGB.
4. Shrink it with `thumbnail((1536, 1536))`.
5. Save it as JPEG into a `ContentFile`.

Put this in the form's `clean_image` method.

### B3. Form and views

In `wardrobe/forms.py`, a `ModelForm` for `Item`. **Leave `owner` out**: the view sets it. A user must never choose whose closet they write to. The form should offer only the default occasions and the user's own, so pass the user to `__init__`.

The templates expect exactly these names:

| URL name | Path | Template | Context |
|---|---|---|---|
| `list` | `""` | `wardrobe/item_list.html` | `items` |
| `add` | `add/` | `wardrobe/item_form.html` | `form` |
| `delete` | `<int:pk>/delete/` | `wardrobe/item_confirm_delete.html` | `item` |
| `image` | `<int:pk>/image/` | none, returns the file | |

Write them as functions, each with `@login_required`. In `add`, pass `request.FILES` to the form, and remember that many-to-many fields are saved after the object (`save(commit=False)`, then `save_m2m()`). Delete only on `POST`.

### B4. Privacy: the important part

Every query for items must filter by owner:

```python
item = get_object_or_404(Item, pk=pk, owner=request.user)
```

Without `owner=`, anyone logged in could read any photo by changing the number in the address.

For the same reason we **do not** publish the `media` folder. The `image` view checks the owner and then returns `FileResponse(item.image.open("rb"))`.

### B5. Prove it with tests

In `wardrobe/tests.py`, create two users and one item owned by the first. Check that:

1. The owner gets the image (status 200).
2. The other user gets 404.
3. A visitor who is not logged in is redirected to the login page.

```bash
uv run manage.py test
```

### Try it on your iPhone

With the phone on the same Wi-Fi, add your Mac's local address to `ALLOWED_HOSTS` and run:

```bash
uv run manage.py runserver 0.0.0.0:8000
```

This development server is only for your home network, never for the internet. Deployment comes later.

## Questions

1. Why must the custom user model exist before the first migration?
> Because without, the first migration points to an original table and after migrating it would not be fixed.
2. What could go wrong if the form included `owner`?
> Privacy. The server must decide the privacy rules, not the frontend.
3. Why 404 and not 403 for another user's item?
> Avoid giving extra info.
4. Deleting an item removes its database row. Does it remove the image file? Find out, and fix it if not.
> Fixed

## Send me

Your code for review, the test output and your answers. Ask as soon as you are stuck for more than 20 minutes.
