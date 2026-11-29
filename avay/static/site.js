const themeToggle = document.querySelector("[data-theme-toggle]");
if (themeToggle) {
  const preference = matchMedia("(prefers-color-scheme: dark)");
  const getTheme = () =>
    document.documentElement.dataset.theme ||
    (preference.matches ? "dark" : "light");
  const updateThemeButton = () => {
    const dark = getTheme() === "dark";
    themeToggle.setAttribute("aria-pressed", String(dark));
    themeToggle.title = dark ? "پوسته روشن" : "پوسته تیره";
  };
  updateThemeButton();
  preference.addEventListener("change", updateThemeButton);
  themeToggle.addEventListener("click", () => {
    const next = getTheme() === "dark" ? "light" : "dark";
    document.documentElement.dataset.theme = next;
    try {
      localStorage.setItem("avay-theme", next);
    } catch {
      // The current page can still switch themes.
    }
    updateThemeButton();
  });
}

document.querySelectorAll("[data-copy]").forEach((button) => {
  button.addEventListener("click", async () => {
    const example = button.closest(".code-example");
    const status = example.querySelector('[role="status"]');
    try {
      await navigator.clipboard.writeText(
        example.querySelector("code").textContent,
      );
      status.textContent = "کپی شد";
    } catch {
      const range = document.createRange();
      range.selectNodeContents(example.querySelector("code"));
      getSelection().removeAllRanges();
      getSelection().addRange(range);
      status.textContent = "کد را کپی کنید";
    }
  });
});
