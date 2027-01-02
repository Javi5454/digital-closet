// Apply the filters as soon as one changes. Without JavaScript, the form shows a button.
const filters = document.querySelector("[data-filters]");

filters?.addEventListener("change", () => {
  const params = new URLSearchParams(new FormData(filters));
  // Leave out the empty filters, so the address stays short
  for (const [name, value] of [...params]) if (!value) params.delete(name);
  const query = params.toString();
  location.href = query ? `?${query}` : location.pathname;
});
