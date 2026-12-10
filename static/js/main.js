(() => {
  const sidebar = document.querySelector("[data-sidebar]");
  const backdrop = document.querySelector("[data-sidebar-backdrop]");
  const toggle = document.querySelector("[data-sidebar-toggle]");
  const close = document.querySelector("[data-sidebar-close]");

  const setSidebar = (open) => {
    if (!sidebar) return;
    sidebar.classList.toggle("is-open", open);
    backdrop?.classList.toggle("is-open", open);
    document.body.classList.toggle("nav-open", open);
    toggle?.setAttribute("aria-expanded", String(open));
  };

  toggle?.addEventListener("click", () => setSidebar(true));
  close?.addEventListener("click", () => setSidebar(false));
  backdrop?.addEventListener("click", () => setSidebar(false));

  document.querySelectorAll("[data-menu]").forEach((menu) => {
    const button = menu.querySelector("[data-menu-button]");
    const panel = menu.querySelector("[data-menu-panel]");
    if (!button || !panel) return;

    button.addEventListener("click", (event) => {
      event.stopPropagation();
      const isOpen = !panel.classList.contains("is-open");
      document.querySelectorAll("[data-menu-panel].is-open").forEach((openPanel) => {
        if (openPanel !== panel) {
          openPanel.classList.remove("is-open");
          openPanel.closest("[data-menu]")?.querySelector("[data-menu-button]")
            ?.setAttribute("aria-expanded", "false");
        }
      });
      panel.classList.toggle("is-open", isOpen);
      menu.classList.toggle("is-active", isOpen);
      button.setAttribute("aria-expanded", String(isOpen));
    });
  });

  document.addEventListener("click", () => {
    document.querySelectorAll("[data-menu-panel].is-open").forEach((panel) => {
      panel.classList.remove("is-open");
      panel.closest("[data-menu]")?.classList.remove("is-active");
      panel.closest("[data-menu]")?.querySelector("[data-menu-button]")
        ?.setAttribute("aria-expanded", "false");
    });
  });

  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") {
      setSidebar(false);
      document.querySelectorAll("[data-menu-panel].is-open").forEach((panel) => {
        panel.classList.remove("is-open");
      });
    }
  });

  document.querySelectorAll("[data-flash-close]").forEach((button) => {
    button.addEventListener("click", () => {
      button.closest(".flash")?.remove();
    });
  });

  const searchInput = document.querySelector("[data-table-search]");
  if (searchInput) {
    searchInput.addEventListener("input", () => {
      const term = searchInput.value.trim().toLowerCase();
      document.querySelectorAll("[data-filter-row]").forEach((row) => {
        row.hidden = term.length > 0 && !row.textContent.toLowerCase().includes(term);
      });
    });
  }
})();
