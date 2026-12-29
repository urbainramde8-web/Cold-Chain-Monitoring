(function () {
    const STORAGE_KEY = "coldchain-theme";

    function getCurrentTheme() {
        const attr = document.documentElement.getAttribute("data-theme");
        if (attr === "light" || attr === "dark") return attr;
        try {
            const saved = localStorage.getItem(STORAGE_KEY);
            if (saved === "light" || saved === "dark") return saved;
        } catch (e) {}
        return "dark";
    }

    function updateToggleButtons(theme) {
        const buttons = document.querySelectorAll(".theme-toggle");
        buttons.forEach((btn) => {
            const label = btn.querySelector(".theme-toggle-label");
            const isDark = theme === "dark";
            if (label) {
                label.textContent = isDark ? "Mode jour" : "Mode nuit";
            }
            btn.setAttribute("aria-pressed", isDark ? "true" : "false");
            btn.setAttribute("title", isDark ? "Passer en mode jour (fond blanc)" : "Passer en mode nuit (fond noir)");
        });
    }

    function applyTheme(theme, persist) {
        const normalized = theme === "light" ? "light" : "dark";
        document.documentElement.setAttribute("data-theme", normalized);
        if (persist) {
            try {
                localStorage.setItem(STORAGE_KEY, normalized);
            } catch (e) {}
        }
        updateToggleButtons(normalized);
        document.dispatchEvent(new CustomEvent("themechange", { detail: { theme: normalized } }));
    }

    function toggleTheme() {
        const next = getCurrentTheme() === "dark" ? "light" : "dark";
        applyTheme(next, true);
    }

    function initThemeControls() {
        const theme = getCurrentTheme();
        document.documentElement.setAttribute("data-theme", theme);
        updateToggleButtons(theme);
        document.querySelectorAll(".theme-toggle").forEach((btn) => {
            if (!btn.dataset.themeBound) {
                btn.dataset.themeBound = "1";
                btn.addEventListener("click", toggleTheme);
            }
        });
    }

    window.getColdChainTheme = getCurrentTheme;
    window.toggleColdChainTheme = toggleTheme;

    if (document.readyState === "loading") {
        document.addEventListener("DOMContentLoaded", initThemeControls);
    } else {
        initThemeControls();
    }
})();
