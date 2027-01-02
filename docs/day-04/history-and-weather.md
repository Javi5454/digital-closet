# Day 4: history and weather

**Goal:** she saves an outfit, finds it again, says "I wore this today" and likes or dislikes it. The app stores the weather of that day.
**Time:** two sessions of 1 to 2 hours. Work on your Mac, in `web/`.

This is the short version, to reach January 6. It keeps what the suggestions of phase 5 need. The photo of an outfit is moved to "Later" in the roadmap, because nothing depends on it.

I ran the `LOGGING`, weather and model code below in a copy of the project. The rest is described for you to write.

## 0. Ideas (10 min)

**Collect before you learn.** A model can only learn from what was stored. Nobody can recover last month's weather or opinions, so we store them now, even if nothing uses them yet.

**Event:** something that happened at a moment, such as wearing an outfit. Events are added, not overwritten. That is why wearing is its own table and not a `last_worn` field: with one date you cannot count how often something is worn.

**Explicit and implicit feedback:** a like is explicit, she told us. Wearing an outfit is implicit: it suggests she likes it, but it could have been the only clean one.

## 1. The design

```
Item ◄── many to many ──► Outfit ◄── Wear (date, weather)
                            │
                          rating
```

An outfit is saved once and worn many times.

---

## Session A: outfits and history

### A1. What day is it?

In `settings.py`, `TIME_ZONE` is `"UTC"`. In Spain, something worn at half past midnight would be saved on the day before. Change it:

```python
TIME_ZONE = "Europe/Madrid"
```

The database still stores times in UTC. From now on use `timezone.localdate()` for "today", never `date.today()`.

### A2. Models

Import `timezone` from `django.utils`. In `wardrobe/models.py`:

```python
class Outfit(models.Model):
    class Rating(models.IntegerChoices):
        DISLIKE = -1, _("Dislike")
        NONE = 0, _("No rating")
        LIKE = 1, _("Like")

    owner = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="outfits"
    )
    name = models.CharField(_("name"), max_length=100, blank=True)
    items = models.ManyToManyField(Item, related_name="outfits")
    rating = models.SmallIntegerField(choices=Rating.choices, default=Rating.NONE)
    created_at = models.DateTimeField(auto_now_add=True)


class Wear(models.Model):
    outfit = models.ForeignKey(Outfit, on_delete=models.CASCADE, related_name="wears")
    date = models.DateField(default=timezone.localdate)
    temp_max = models.FloatField(null=True, blank=True)
    temp_min = models.FloatField(null=True, blank=True)
    rain_chance = models.PositiveSmallIntegerField(null=True, blank=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=["outfit", "date"], name="one_wear_per_day")
        ]
```

- The name is optional: having to invent one would make saving an outfit slower.
- `default=timezone.localdate` has **no parentheses**. With them, every row would get the day the server started.
- The constraint makes the database refuse the same outfit twice on one day.
- The weather may be empty: the service can fail, and she can refuse to share her location.

Make and run the migrations (`0004_outfit_wear`, `0005_outfit_name` and `0006_item_archived`), and register both models in the admin. There you can delete a wear saved by mistake.

### A3. Create, edit, delete and search

**Form.** `OutfitForm` is a `ModelForm` with `name` and `items`. As in `ItemForm`, it receives `user` and limits the queryset, here to `Item.objects.filter(owner=user)`. **This is the privacy check:** without it, someone could send the number of another person's item.

**Create and edit.** One view, `outfit_save`, does both, like `wardrobe_save_item`: without `pk` it starts from `Outfit(owner=request.user)`, and with `pk` it uses `get_object_or_404(..., owner=request.user)`.

- With many-to-many fields, the outfit is saved first and its items after. `form.save()` already does it in that order.
- **No repeated outfits:** they would split their history. `clean_items` compares `set(outfit.items.all())` with `set(items)` and shows an error, so the name she typed is not lost. It leaves out the outfit being edited, or it would find itself.
- **The items of a worn outfit cannot change:** if she wore a skirt on Monday and changed it for trousers on Tuesday, the app would say that she wore trousers on Monday. The form removes the `items` field, so the server ignores them even if someone sends them. The name can always change.

**Delete.** `outfit_delete` asks first and deletes only with `POST`. Her clothes stay, but `CASCADE` deletes the wears too, so the page says how many will be lost. This is for mistakes: for an outfit she no longer likes, there is "dislike".

**Search.** Both lists read `q` from the address. Clothes are found by name, together with the other filters. Outfits are found by their name or the names of their items. `matches_search` in `wardrobe/utils.py` ignores capitals and accents, so "pantalon" finds "Pantalón". It runs in Python because SQLite does not ignore accents, which is fine for the size of a closet.

**Deleting clothes.** If an item was worn, deleting it would leave a false history: that day she would seem to wear less. So `Item.remove_from_closet` chooses:

- **Never worn:** the item and its photos are deleted, as before.
- **Worn:** it is archived (`archived=True`). It leaves the closet and the outfit form, but stays in the outfits that were worn. Outfits never worn lose it.

Use `Item.objects.in_closet_of(user)` for "her clothes", so archived items never appear. An outfit with archived items cannot be worn again. When the last outfit that has an archived item is deleted, the item and its photos are deleted too. Phase 5 must not suggest these outfits, but it can learn from them.

### A4. Wear and rate

Both change data, so they only accept `POST`: add `@require_POST` from `django.views.decorators.http`, under `@login_required`. Both start with `get_object_or_404(Outfit, pk=pk, owner=request.user)`.

- **Wear:** use `Wear.objects.get_or_create(outfit=..., date=..., defaults={...})`, so a double tap does not fail. The weather goes in `defaults`. Leave it empty until session B.
- **Rate:** read `rating` from `request.POST` and accept only -1, 0 or 1. Anything else gets a 400. Pressing the chosen button again sends 0, which removes the rating.

Both go back to the same outfit in the list and keep the search (`redirect_to_outfit`). The button asks "Did you wear this outfit today?" first, in a `<dialog>` opened by `outfits.js`. The list knows if an outfit was worn today with `Outfit.worn_today`, and then its button is disabled.

### Pages

| What | Name | Status |
|---|---|---|
| List, newest first, with search | `outfit_list`, with `outfits` and `search` | Done |
| Add and edit | `outfit_add` and `outfit_edit`, with `form` | Done |
| Delete | `outfit_delete`, with `outfit` and `wears` | Done |
| Wear | `outfit_wear`, with `pk` in the address | Done |
| Rate | `outfit_rate`, with `pk` in the address | Done |
| Location | `set_location` | Done |

The list shows several photos per outfit, so it uses `prefetch_related("items", "wears")`. Without it, Django makes extra queries for every outfit.

The top bar has links to the clothes and the outfits, and the pages are in Spanish too.

---

## Session B: weather and logs

### B1. Ask for the weather

[Open-Meteo](https://open-meteo.com/en/docs) is free for non-commercial use and needs no key. Create `wardrobe/weather.py`:

```python
import json
import logging
from http.client import HTTPException
from urllib.parse import urlencode
from urllib.request import urlopen

from django.core.cache import cache

logger = logging.getLogger(__name__)
API_URL = "https://api.open-meteo.com/v1/forecast"
CACHE_SECONDS = 60 * 60


def get_weather(latitude, longitude):
    """Return today's forecast, or None if the service does not answer."""
    # One decimal is about 11 km: enough for the weather, and it does not reveal a home
    params = {
        "latitude": round(latitude, 1),
        "longitude": round(longitude, 1),
        "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max",
        "timezone": "auto",
        "forecast_days": 1,
    }
    query = urlencode(params)
    weather = cache.get(query)
    if weather is None:
        try:
            with urlopen(f"{API_URL}?{query}", timeout=5) as response:
                daily = json.load(response)["daily"]
            weather = {
                "temp_max": daily["temperature_2m_max"][0],
                "temp_min": daily["temperature_2m_min"][0],
                "rain_chance": daily["precipitation_probability_max"][0],
            }
        except (OSError, HTTPException, ValueError, KeyError, IndexError) as e:
            logger.warning("The weather service failed: %s", type(e).__name__)
            return None
        cache.set(query, weather, CACHE_SECONDS)
    return weather
```

- **`timeout=5`:** without it, a slow service would leave the page waiting.
- **Cache:** the forecast barely changes in an hour, so we do not ask on every visit.
- **`HTTPException`:** the connection can be cut in the middle of the answer, and that error is not an `OSError`.
- **Never log the error itself here:** some errors include the address, and the address has the location.

### B2. Her location

After "Yes, I wore it", `outfits.js` asks for the location, rounds it on the device, sends it and then saves the wear. If she says no, or it takes too long, the wear is saved without it.

The `set_location` view:

1. Only `POST`, and only logged in.
2. Turn `latitude` and `longitude` into `float`. Answer 400 if they are not numbers or are out of range (±90 and ±180). `float("nan")` works in Python, and the range check must reject it.
3. Round to one decimal and store them in `request.session`, not in the user's table.
4. Return `HttpResponse(status=204)`: done, nothing to show.

Then `outfit_wear` reads the session, calls `get_weather` and saves the result. **If there is no weather, the wear is saved anyway.**

**Limit:** browsers only share the location on HTTPS or `localhost`. It will work on your Mac, but not from the iPhone until phase 7.

### B3. Logs

In `settings.py`:

```python
TESTING = "test" in sys.argv
if TESTING:
    # Tests write to a temporary folder, deleted at the end, and never to the real logs
    TEST_LOGS = tempfile.TemporaryDirectory()
    LOG_DIR = Path(TEST_LOGS.name)
else:
    LOG_DIR = BASE_DIR / "logs"
    LOG_DIR.mkdir(exist_ok=True)


def log_file(name):
    return {
        "class": "logging.handlers.RotatingFileHandler",
        "filename": LOG_DIR / name,
        "maxBytes": 1024 * 1024 * 1,  # 1 MB
        "backupCount": 5,
        "delay": True,  # Open the file only when there is something to write
        "encoding": "utf-8",
        "formatter": "simple",
    }


LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "formatters": {"simple": {"format": "{asctime} {levelname} {name}: {message}", "style": "{"}},
    "handlers": {
        "console": {"class": "logging.StreamHandler", "formatter": "simple"},
        "web_file": log_file("web.log"),
        "worker_file": log_file("worker.log"),
    },
    "loggers": {
        "wardrobe": {"handlers": ["console", "web_file"], "level": "INFO"},
        "accounts": {"handlers": ["console", "web_file"], "level": "INFO"},
        "wardrobe.management": {
            "handlers": ["console", "worker_file"],
            "level": "INFO",
            "propagate": False,
        },
        # Django already prints these. This also keeps the tracebacks in the file
        "django.request": {"handlers": ["web_file"], "level": "WARNING"},
    },
}

if TESTING:
    LOGGING["handlers"]["console"] = {"class": "logging.NullHandler"}
```

- **Rotating:** at 1 MB the file becomes `web.log.1` and a new one starts. Each log uses 6 MB at most.
- **Two files:** the web and the worker are different processes. If both rotated the same file, lines would be lost.
- **The worker uses its own file without naming it:** it has `logging.getLogger(__name__)`, and its name starts with `wardrobe.management`. Because of `propagate: False`, its tests need `assertLogs("wardrobe.management")`, and not only `"wardrobe"`.

Add `logs/` to `.gitignore`. The `*.log` line does not cover `web.log.1`.

What is logged:

| Where | Events |
|---|---|
| `accounts/signals.py` | Login, logout and failed login |
| `wardrobe/views.py` | Items uploaded, edited, deleted or archived; refused photos, with their type and size; new occasions; outfits created, edited, deleted, worn (with or without weather) and rated |
| `wardrobe/weather.py` | The weather service answered or failed |
| `process_items.py` | Models loaded, and each item ready, failed or ignored, with the seconds it took |

`INFO` is for what went well, `WARNING` for something to look at, and `ERROR` for a failure with its traceback. Messages use numbers:

```python
logger.info("User %s rated outfit %s with %s", request.user.pk, outfit.pk, outfit.rating)
```

Pages that are only read are not logged: they would hide the rest. `import_labels` and `evaluate_tagger` print their result, because a person runs them and reads it.

Never log names, photos, passwords or locations. A failed login does not say what was typed, because people sometimes write the password in the name field. `AccountsConfig.ready` loads the signals. The `accounts` logger must be in `LOGGING`, or its messages are lost.

---

## Tests

Never call the real weather service: patch `wardrobe.weather.urlopen`, or `get_weather` in the view tests.

Already written, in `OutfitTests` and `ItemFilterTests`:

- Another user cannot see, edit or delete an outfit, and an outfit cannot include another user's item.
- The same items do not create a second outfit.
- The items of a worn outfit cannot change, but its name can.
- Deleting an outfit keeps its items.
- Deleting a worn item archives it, and deleting one never worn removes it with its photos.
- Another user cannot wear or rate an outfit.
- Wearing twice on one day saves one wear, and the day is the one in Spain.
- A rating that is not -1, 0 or 1 is refused.
- The search ignores accents and capitals, and never shows things of another user.

In `WeatherTests` and `LocationTests`:

- The service only gets a rounded location, and is asked once an hour for each area.
- Failures return `None`, are not cached and never log the location.
- A wrong location gets a 400, and a good one is stored rounded.
- Without location or weather, the wear is still saved.

In `EventLogTests`, `LogFileTests` and `LoginLogTests`:

- Every event of the table is logged with numbers, and the location never is.
- A broken page leaves its traceback in `web.log`.
- The web and the worker use different files, and the tests never write to the real ones.

## Questions

1. Why is `Wear` a table, and not a `last_worn` field in `Outfit`?
> Each wear is an event. A single date would be overwritten every time, so we could not know how often she wore an outfit, when, or with what weather.
2. If she deletes an item, what happens to the outfits that had it? Is the history still true?
> If the item were simply deleted, its outfits would lose it and the history would be false: that day she would seem to wear less. So worn items are archived: they leave the closet, but stay in the outfits she wore. Items never worn are deleted.
3. She has never rated 90% of her outfits. Does "no rating" mean "she does not care"?
> No, it means that we do not know. A model must not read that 0 as a neutral opinion. Wearing an outfit often is a better clue, although an indirect one.
4. Why do we store the weather, when we could ask for past weather later?
> We would need to know where she was each day, and we do not keep that, for privacy. Also, we store the forecast, which is what she could see when she got dressed, and not always what happened.

## Send me

Your code for review after session A, and again after session B, with your answers.
