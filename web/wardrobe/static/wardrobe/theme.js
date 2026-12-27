// Loaded in <head> without defer, so the right colours are set before the page is drawn.
// Without a saved choice, the page follows the light or dark mode of the device.
{
  const KEY = "closet-theme";
  const root = document.documentElement;
  const deviceDark = matchMedia("(prefers-color-scheme: dark)");

  function savedTheme() {
    // Storage can be blocked by the browser settings
    try { return localStorage.getItem(KEY); } catch { return null; }
  }

  function apply(theme = savedTheme() || (deviceDark.matches ? "dark" : "light")) {
    root.dataset.theme = theme;
    document.querySelector("meta[name=theme-color]").content = theme === "dark" ? "#000000" : "#f2f2f7";
    document.querySelector("[data-theme-switch]")?.setAttribute("aria-checked", theme === "dark");
  }

  apply();
  deviceDark.addEventListener("change", () => apply());
  // Update pages restored with the back button, and other open tabs
  addEventListener("pageshow", () => apply());
  addEventListener("storage", () => apply());

  document.addEventListener("DOMContentLoaded", () => {
    apply();
    document.querySelector("[data-theme-switch]").addEventListener("click", () => {
      const theme = root.dataset.theme === "dark" ? "light" : "dark";
      try { localStorage.setItem(KEY, theme); } catch { /* It still changes on this page */ }
      apply(theme);
    });
  });
}
