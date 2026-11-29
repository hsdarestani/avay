try {
  const saved = localStorage.getItem("avay-theme");
  if (saved === "light" || saved === "dark")
    document.documentElement.dataset.theme = saved;
} catch {
  // Follow the operating system preference if storage is blocked.
}
