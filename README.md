# digital-closet

A self-hosted wardrobe app with AI: upload your clothes, get outfit suggestions and see yourself wearing them. It is also a project for learning machine learning and deep learning.

**Status:** early. Only the virtual try-on test exists so far.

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

`spikes/tryon` checks whether virtual try-on fits on the server. Follow the [day 1 guide](docs/guides/day-01-tryon-test.md), and see [how the script works](docs/guides/day-01-script-explained.md).

## Privacy

Keep personal photos in a `photos/` folder. Git ignores it, along with `results/`.

## Credits and licences

Try-on uses the [CatVTON](https://huggingface.co/zhengchong/CatVTON) weights by Zheng Chong et al., licensed [CC BY-NC-SA 4.0](https://creativecommons.org/licenses/by-nc-sa/4.0/): non-commercial use only. The other pretrained models have their own licences.
