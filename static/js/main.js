document.addEventListener("DOMContentLoaded", () => {
  // Ícones do Lucide
  if (typeof lucide !== "undefined") {
    lucide.createIcons();
  }

  // 1. Navbar mobile
  const nav = document.querySelector(".nav");
  const toggle = document.getElementById("navToggle");
  const setOpen = (open) => {
    if (!nav || !toggle) return;
    nav.classList.toggle("open", open);
    toggle.setAttribute("aria-expanded", String(open));
    toggle.setAttribute("aria-label", open ? "Fechar menu" : "Abrir menu");
  };
  if (toggle && nav) {
    toggle.addEventListener("click", () => setOpen(!nav.classList.contains("open")));
  }

  // 2. Menus <details> (Mais / conta): fecha ao clicar fora ou com Esc
  const menus = document.querySelectorAll("details.nav-more, details.user-dropdown");
  document.addEventListener("click", (ev) => {
    menus.forEach((d) => { if (d.open && !d.contains(ev.target)) d.open = false; });
  });
  document.addEventListener("keydown", (ev) => {
    if (ev.key !== "Escape") return;
    menus.forEach((d) => { d.open = false; });
    setOpen(false);
  });

  // 3. Accordion (FAQ)
  document.querySelectorAll(".accordion-head").forEach((btn) => {
    btn.addEventListener("click", () => {
      const item = btn.closest(".accordion-item");
      if (!item) return;
      const open = item.classList.toggle("open");
      btn.setAttribute("aria-expanded", String(open));
    });
  });

  // 4. Animação de entrada ao rolar
  if ("IntersectionObserver" in window && !window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
    const io = new IntersectionObserver((entries) => {
      entries.forEach((e) => { if (e.isIntersecting) { e.target.classList.add("in"); io.unobserve(e.target); } });
    }, { threshold: 0.12 });
    document.querySelectorAll(".lp-section .feat-copy, .lp-section .feat-media, .lp-faixa, .lp-head, main > section .card, .srv, .blog-card")
      .forEach((el) => { el.classList.add("reveal"); io.observe(el); });
  }
});
