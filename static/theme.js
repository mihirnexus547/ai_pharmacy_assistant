// Run in the head, before the first paint, on every page.
(() => {
    const key = "pharm_theme";
    const system = window.matchMedia("(prefers-color-scheme: dark)");
    const root = document.documentElement;
    let preference;
    try { preference = localStorage.getItem(key); } catch { /* Storage is optional. */ }

    function applyTheme() {
        const mode = ["light", "dark"].includes(preference)
            ? preference : system.matches ? "dark" : "light";
        root.dataset.theme = root.dataset.bsTheme = mode;
        document.querySelector('meta[name="theme-color"]')?.setAttribute(
            "content", mode === "dark" ? "#0d1d20" : "#f5f8f8"
        );
        for (const button of document.querySelectorAll("theme-switch button")) {
            button.setAttribute("aria-pressed", String(button.dataset.mode === mode));
        }
    }

    applyTheme();
    system.addEventListener("change", applyTheme);
    window.addEventListener("storage", event => {
        if (event.key === key || event.key === null) {
            preference = event.newValue;
            applyTheme();
        }
    });
    window.addEventListener("pageshow", event => {
        if (!event.persisted) return;
        try { preference = localStorage.getItem(key); } catch { /* Keep the current choice. */ }
        applyTheme();
    });

    customElements.define("theme-switch", class extends HTMLElement {
        connectedCallback() {
            this.setAttribute("role", "group");
            this.setAttribute("aria-label", "Appearance");
            this.innerHTML = `
                <button type="button" data-mode="light" title="Light mode" aria-label="Light mode">
                    <svg aria-hidden="true" viewBox="0 0 24 24"><circle cx="12" cy="12" r="4"/><path d="M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19M5 19l1.5-1.5m11-11L19 5"/></svg>
                </button>
                <button type="button" data-mode="dark" title="Dark mode" aria-label="Dark mode">
                    <svg aria-hidden="true" viewBox="0 0 24 24"><path d="M21 13A9 9 0 1 1 11 3a7 7 0 0 0 10 10Z"/></svg>
                </button>`;
            this.onclick = event => {
                const button = event.target.closest("button");
                if (!button) return;
                preference = button.dataset.mode;
                applyTheme();
                try { localStorage.setItem(key, preference); } catch { /* Use for this page only. */ }
                if (!button.offsetWidth) this.querySelector('[aria-pressed="false"]').focus();
            };
            applyTheme();
        }
    });
})();
