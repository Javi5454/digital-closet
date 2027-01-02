# digital-closet

A self-hosted wardrobe app with AI: upload your clothes, get outfit suggestions and see yourself wearing them. It is also a project for learning machine learning and deep learning.

**Status:** accounts, the wardrobe and automatic tagging work; try-on runs as a separate test. See the [roadmap](docs/roadmap.md) for what comes next.

## Planned features

First version (target: January 6, 2027):

- Accounts for several users, with two roles
- Clothing uploads with background removal and automatic tagging (season, occasion, type), editable by hand
- Outfit suggestions based on the occasion, the local weather and what was worn recently
- Worn-today history, likes and dislikes
- Virtual try-on on your own photo (tops, bottoms and dresses), if it fits on the server
- English and Spanish, usable from an iPhone

Later:

- A clothing classifier fine-tuned by us
- A ranking model that learns from feedback
- Better try-on quality

## Planned stack

| Part | Choice |
|---|---|
| Backend | Django, SQLite |
| Frontend | Django templates, HTMX |
| Try-on | CatVTON weights, in a background worker |
| Tagging | FashionCLIP |

Everything runs on our own hardware: a Linux server with a GTX 1060 3GB for the app, and a Mac for training. No photos are sent to external services.

## Try-on test

`spikes/tryon` checks whether virtual try-on fits on the server. Follow the [day 1 guide](docs/day-01/tryon-test.md), and see [how the script works](docs/day-01/script-explained.md).

## Repository layout

| Folder | Content |
|---|---|
| [`docs/`](docs/README.md) | Guides, one folder per day |
| `spikes/` | Throwaway experiments, such as the try-on test |
| `web/` | The Django app |

## Working on it

`web/` and `spikes/tryon/` are separate [uv](https://docs.astral.sh/uv/) projects, each with its own environment. Inside either folder, `uv sync` installs it and `uv run <command>` runs things in it.

## Translations

The app is in English and Spanish. The Spanish text is in `web/locale/es/LC_MESSAGES/django.po`. These commands need GNU gettext (`brew install gettext` on a Mac). From `web/`, collect new text after changing a template or a label:

```bash
uv run manage.py makemessages -l es --ignore .venv
```

Fill in the empty `msgstr` lines, then compile. The compiled `.mo` file is not in git, so run this after cloning too:

```bash
uv run manage.py compilemessages --ignore .venv
```

## Code style

[Ruff](https://docs.astral.sh/ruff/) formats and checks all the Python, with the rules in [`ruff.toml`](ruff.toml): double quotes, lines of up to 100 characters and sorted imports. From the repository root:

```bash
uvx ruff format .
```

```bash
uvx ruff check --fix .
```

In VS Code, install the recommended Ruff extension and files are formatted when you save.

## Privacy

Keep personal photos in a `photos/` folder. Git ignores it, along with `results/`.

## Credits and licences

Try-on uses the [CatVTON](https://huggingface.co/zhengchong/CatVTON) weights by Zheng Chong et al., licensed [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/): non-commercial use only. The other pretrained models have their own licences.
