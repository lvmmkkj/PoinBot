/* PoinBot — Página de Comandos: busca, filtro e expansão */
(function () {
  "use strict";

  const list = document.getElementById("cmdsList");
  if (!list) return;

  const searchInput = document.getElementById("cmdSearch");
  const filters = document.getElementById("cmdsFilters");
  const noResult = document.getElementById("cmdsNoResult");
  const cards = Array.from(list.querySelectorAll(".cmd-card"));

  let activeCat = "all";
  let query = "";

  // ----------------------------------------------------------
  // Normaliza texto (remove acentos)
  // ----------------------------------------------------------
  function norm(s) {
    return (s || "")
      .toString()
      .toLowerCase()
      .normalize("NFD")
      .replace(/[\u0300-\u036f]/g, "");
  }

  // ----------------------------------------------------------
  // Expansão dos cards
  // ----------------------------------------------------------
  list.addEventListener("click", (e) => {
    const head = e.target.closest(".cmd-head");
    if (!head) return;
    const card = head.closest(".cmd-card");
    const isOpen = card.classList.toggle("open");
    head.setAttribute("aria-expanded", isOpen ? "true" : "false");
  });

  // ----------------------------------------------------------
  // Filtro + busca
  // ----------------------------------------------------------
  function apply() {
    const q = norm(query);
    let visiveis = 0;

    cards.forEach((card) => {
      const cat = card.dataset.category;
      const matchCat = activeCat === "all" || cat === activeCat;

      const haystack = norm(
        card.dataset.name + " " +
        card.dataset.desc + " " +
        (card.dataset.subs || "")
      );
      const matchQuery = !q || haystack.includes(q);

      const show = matchCat && matchQuery;
      card.classList.toggle("hidden", !show);
      if (show) visiveis++;
    });

    if (noResult) {
      noResult.classList.toggle("hidden", visiveis > 0);
    }
  }

  // ----------------------------------------------------------
  // Inputs
  // ----------------------------------------------------------
  if (searchInput) {
    let debounce;
    searchInput.addEventListener("input", (e) => {
      clearTimeout(debounce);
      debounce = setTimeout(() => {
        query = e.target.value.trim();
        apply();
      }, 90);
    });
  }

  if (filters) {
    filters.addEventListener("click", (e) => {
      const btn = e.target.closest(".cmds-filter");
      if (!btn) return;
      filters.querySelectorAll(".cmds-filter").forEach((b) =>
        b.classList.toggle("active", b === btn)
      );
      activeCat = btn.dataset.cat || "all";
      apply();
    });
  }
})();