// apply the saved theme before first paint to avoid a light flash
// (a file rather than inline so the content security policy can forbid inline scripts)
try {
  var t = localStorage.getItem("theme") || "dark";
  if (t === "system") t = matchMedia("(prefers-color-scheme: light)").matches ? "light" : "dark";
  document.documentElement.dataset.theme = t;
} catch (e) {}
