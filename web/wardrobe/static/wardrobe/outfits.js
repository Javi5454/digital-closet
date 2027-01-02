// Ask before saving a wear. Without JavaScript, the button saves it directly.
const dialog = document.querySelector("[data-wear-dialog]");
const LOCATION_WAIT = 15_000;
let pendingForm = null;

document.addEventListener("submit", (event) => {
  if (!dialog || !event.target.matches("[data-wear]")) return;
  event.preventDefault();
  pendingForm = event.target;
  dialog.showModal();
});

// Listen to the answer, and not to "close": that event can arrive late
dialog?.addEventListener("submit", async (event) => {
  if (event.submitter?.value !== "yes") return;
  const form = pendingForm;
  const button = form.querySelector("button");
  button.disabled = true;
  // The location is only for the weather: with or without it, the wear is saved.
  // The browser does not limit the time of its permission question, so we do.
  const limit = new Promise((resolve) => setTimeout(resolve, LOCATION_WAIT));
  await Promise.race([sendLocation(form), limit]).catch(() => {});
  button.disabled = false; // The back button can show this same page again
  form.submit(); // This does not send the submit event, so it does not ask again
});

async function sendLocation(form) {
  const { coords } = await new Promise((resolve, reject) => {
    navigator.geolocation.getCurrentPosition(resolve, reject, {
      maximumAge: 60 * 60 * 1000, // A location from the last hour is good enough
      timeout: 8000,
    });
  });
  const body = new FormData();
  body.set("csrfmiddlewaretoken", form.elements.csrfmiddlewaretoken.value);
  // The exact location never leaves the device
  body.set("latitude", coords.latitude.toFixed(1));
  body.set("longitude", coords.longitude.toFixed(1));
  await fetch(dialog.dataset.locationUrl, { method: "POST", body });
}
