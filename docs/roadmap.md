# Roadmap

Where the project is going. **First version: January 6, 2027.** Updated on January 2, 2027.

Tick the boxes as you go. If time runs short, cut from the **bottom of a phase**, never its privacy or tests.

## Overview

| Phase | Dates | Goal | State |
|---|---|---|---|
| 1. Try-on test | Dec 26 | Know if the server can do try-on | Done |
| 2. Accounts and wardrobe | Dec 27 | Log in and manage clothes | Done |
| 3. Smart uploads | Dec 28–29 | Photos get cleaned and tagged | Done |
| 4. History and weather | Dec 30–31 | Record what is worn | Next |
| 5. Suggestions | Jan 1 | Propose outfits | |
| 6. Try-on in the app | Jan 2–3 | See an outfit on your own photo | |
| 7. Deploy | Jan 4–5 | Running on the server | |

## Version 1

**Logging, from phase 4 on:** the app records what it does, so problems can be debugged later. Each new feature adds its own log messages. Never log passwords, photos or exact locations.

### Phase 1: try-on test

- [x] CatVTON running on the Mac and on the GTX 1060
- [x] [Test guide](day-01/tryon-test.md) and [explanation of the script](day-01/script-explained.md)

### Phase 2: accounts and wardrobe ([guide](day-02/django.md))

- [x] Custom user with admin and member roles
- [x] Add, edit and delete clothes, with category, seasons and occasions
- [x] Photos converted to JPEG, private to their owner, removed when no longer used
- [x] English and Spanish, light and dark design
- [x] Tests for privacy and image cleanup

### Phase 3: smart uploads ([guide](day-03/smart-uploads.md))

- [x] Remove the background of garment photos
- [x] Suggest category, season and occasion with FashionCLIP, which the user can correct
- [x] Store an **embedding** (a list of numbers describing the image) for each item
- [x] Filter the closet by category, season and occasion
- [x] Let users add their own occasions from the app
- [x] Measure the tags on 15 photos kept apart: category 15/15, occasion 13/15, seasons 9/11
- [x] Choose between the cutout and the original photo

**You learn:** pretrained models, embeddings, zero-shot classification.

### Phase 4: history and weather ([guide](day-04/history-and-weather.md))

- [x] Outfits: a combination of items
- [x] "I wore this today"
- [x] Like and dislike
- [x] Weather for the phone's location
- [x] Set up Django `LOGGING`: to the console and to a file that rotates so it cannot fill the disk
- [x] Log errors with their traceback, and key events: logins, uploads, worn items and weather requests
- [x] Add the same logging to the upload worker from phase 3

**You learn:** how to collect data that a model can learn from later.

### Phase 5: suggestions

- [ ] Choose outfits that fit the occasion, season and weather
- [ ] Penalise recently repeated combinations first, then repeated items
- [ ] Adjust how soon things repeat using likes and dislikes
- [ ] Log why each suggestion was chosen: its score and penalties

**You learn:** scoring and ranking, and a simple baseline to compare future models with.

### Phase 6: try-on in the app

- [ ] Upload a base photo of yourself
- [ ] A worker that keeps the models loaded and renders one job at a time
- [ ] Progress bar, and saved renders that are never computed twice
- [ ] Tops, bottoms and dresses on the body; shoes, bags and jewelry shown beside it
- [ ] Choose the number of steps by comparing results (10 against 30)
- [ ] Log each render: duration, steps, peak GPU memory and failures

**You learn:** running a model as a service within 3 GB of memory.

### Phase 7: deploy

- [ ] New `SECRET_KEY` from an environment variable, `DEBUG` off, allowed hosts set
- [ ] Production web server with HTTPS, starting automatically with the try-on worker
- [ ] Automatic backups of the database and photos
- [ ] Logs from the web server and workers kept on the server, with rotation checked
- [ ] Installable on the iPhone home screen
- [ ] Accounts created and a full test from a phone

## Later

- [ ] Upload a photo of an outfit
- [ ] Fine-tune your own clothing classifier on the Mac, and compare it with FashionCLIP
- [ ] Train a ranking model on the history and feedback
- [ ] Better try-on: masks, resolution, accessories

## Limits to remember

- Everything runs on our own hardware, and no photos are sent to external services. The weather service only needs a location.
- The server has a GTX 1060 with 3 GB. Training happens on the Mac.
- CatVTON is licensed for non-commercial use only.
