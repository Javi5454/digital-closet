// Show the chosen photo before it is uploaded. The file stays in the browser until "Save".
const picker = document.querySelector("[data-photo-picker]");

if (picker) {
  const input = picker.querySelector("input[type=file]");
  const preview = picker.querySelector("img");
  const hint = picker.querySelector(".photo-hint");
  const title = hint.querySelector("strong");
  const detail = hint.querySelector("span");
  const change = picker.querySelector(".photo-change");
  const initial = { src: preview.getAttribute("src"), title: title.textContent, detail: detail.textContent };
  let objectUrl = null;

  function show(hasPreview, hasPhoto) {
    preview.hidden = !hasPreview;
    hint.hidden = hasPreview;
    change.hidden = !hasPhoto;
  }

  function update() {
    if (objectUrl) URL.revokeObjectURL(objectUrl);
    objectUrl = null;
    const file = input.files[0];
    if (file) {
      objectUrl = URL.createObjectURL(file);
      preview.src = objectUrl;
      show(true, true);
    } else {
      // The user cancelled the dialog: go back to the saved photo, if any
      title.textContent = initial.title;
      detail.textContent = initial.detail;
      if (initial.src) preview.src = initial.src;
      else preview.removeAttribute("src");
      show(Boolean(initial.src), Boolean(initial.src));
    }
  }

  // Some browsers cannot display HEIC. The upload still works, so show the file name.
  preview.addEventListener("error", () => {
    if (!objectUrl) return;
    title.textContent = input.files[0].name;
    detail.textContent = picker.dataset.noPreview;
    show(false, true);
  });

  input.addEventListener("change", update);
  // After going back, the browser may restore the chosen file
  if (input.files.length) update();
}
