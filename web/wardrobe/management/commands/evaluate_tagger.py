from django.core.management.base import BaseCommand, CommandError

from wardrobe import tagging
from wardrobe.models import SEASONS, Item


class Command(BaseCommand):
    help = "Compare the guesses of the tagger with the labels chosen by a person"

    def add_arguments(self, parser):
        parser.add_argument("username")

    def handle(self, *args, username, **options):
        items = (
            Item.objects.filter(owner__username=username, status=Item.Status.READY)
            .prefetch_related("occasions")
            .order_by("name")
        )
        if not items:
            raise CommandError(f"{username} has no processed items")

        categories, seasons, occasions = [], [], []
        for item in items:
            guess = tagging.guess_category(item.embedding)
            categories.append((item.name, {item.category}, {guess}))

            # Bags, jewelry and accessories follow a fixed rule, not the model
            if item.category not in tagging.ALL_SEASON_CATEGORIES:
                real = {season for season in SEASONS if getattr(item, season)}
                guess = tagging.guess_season(item.category, item.embedding)
                seasons.append((item.name, real, set(guess)))

            real = {occasion.name for occasion in item.occasions.all()}
            guess = tagging.guess_occasion(item.embedding)
            occasions.append((item.name, real, {guess}))

        self.report("Category", categories, [{name} for name in tagging.CATEGORY_PROMPTS])
        self.report("Seasons", seasons, [set(pair) for pair in tagging.SEASON_PROMPTS])
        self.report("Occasion", occasions, [{name} for name in tagging.OCCASION_PROMPTS])

    def report(self, title, rows, possible_guesses):
        if not rows:
            return
        total = len(rows)
        # A guess is right when it shares something with what the person chose
        mistakes = [(name, real, guess) for name, real, guess in rows if not real & guess]
        correct = total - len(mistakes)
        # What we would get by always giving the same answer
        baseline = max(sum(bool(real & same) for _, real, _ in rows) for same in possible_guesses)
        self.stdout.write(
            f"\n{title}: {correct}/{total} ({correct / total:.0%}), "
            f"always the same answer: {baseline / total:.0%}"
        )
        for name, real, guess in mistakes:
            self.stdout.write(f"  {name}: {', '.join(sorted(real))} -> {', '.join(sorted(guess))}")
