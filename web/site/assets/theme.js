// The theme before the first paint: the reader's choice if one was made, else the system's.
(function () {
  var theme = null;
  try { theme = localStorage.getItem("theme"); } catch (error) { /* no storage: the system's */ }
  if (theme !== "light" && theme !== "dark") theme = window.matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark";
  document.documentElement.dataset.theme = theme;
})();
