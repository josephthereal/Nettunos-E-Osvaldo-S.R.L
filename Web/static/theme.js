(() => {
  try {
    const t = localStorage.getItem("no-theme");
    if (t === "light" || t === "dark") document.documentElement.dataset.theme = t;
  } catch (e) {}
})();
