// Apply the filters as soon as one changes. Without JavaScript, the form shows a button.
const filters = document.querySelector("[data-filters]");

function applyFilters() {
  const params = new URLSearchParams(new FormData(filters));
  // Leave out the empty filters, so the address stays short
  for (const [name, value] of [...params]) if (!value.trim()) params.delete(name);
  const query = params.toString();
  location.href = query ? `?${query}` : location.pathname;
}

filters?.addEventListener("change", (event) => {
  // Text waits for Enter: leaving the search box must not reload the page
  if (event.target.type !== "search") applyFilters();
});
filters?.addEventListener("submit", (event) => {
  event.preventDefault();
  applyFilters();
});
// Some browsers, like Safari, send this when the text is cleared with the X
filters?.addEventListener("search", (event) => {
  if (!event.target.value) applyFilters();
});
