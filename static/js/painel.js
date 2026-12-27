/* Poin — melhorias de uso do painel
   1) select[multiple] vira etiquetas clicáveis com busca
   2) barra fixa "alterações não salvas" */
(function () {
  "use strict";
  const main = document.querySelector(".dx-main");
  if (!main) return;

  const esc = (t) => String(t).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  const semAcento = (t) => t.normalize("NFD").replace(/[̀-ͯ]/g, "").toLowerCase();

  /* ── 0. Abas: <nav class="dx-abas"> com data-aba-ir, seções com data-aba ── */
  const botoesAba = Array.from(main.querySelectorAll("[data-aba-ir]"));
  if (botoesAba.length) {
    const chave = "aba:" + location.pathname;
    const abrir = (nome) => {
      if (!botoesAba.some((b) => b.dataset.abaIr === nome)) nome = botoesAba[0].dataset.abaIr;
      botoesAba.forEach((b) => b.setAttribute("aria-selected", String(b.dataset.abaIr === nome)));
      main.querySelectorAll("[data-aba]").forEach((el) => { el.hidden = el.dataset.aba !== nome; });
      // lembra a aba depois que o formulário salva e a página recarrega
      sessionStorage.setItem(chave, nome);
    };
    botoesAba.forEach((b) => b.addEventListener("click", () => abrir(b.dataset.abaIr)));
    abrir(location.hash.slice(1) || sessionStorage.getItem(chave));
  }

  // campo inválido numa aba escondida: o navegador travaria o envio sem dizer nada
  main.addEventListener("invalid", (e) => {
    const parte = e.target.closest("[data-aba][hidden]");
    if (!parte) return;
    main.querySelector('[data-aba-ir="' + parte.dataset.aba + '"]').click();
    setTimeout(() => e.target.reportValidity());
  }, true);

  /* ── 1. Etiquetas ─────────────────────────────────────── */
  function montarEtiquetas(select) {
    if (select.dataset.chips === "off" || select.closest(".chips")) return;
    const box = document.createElement("div");
    box.className = "chips";
    box.innerHTML =
      '<div class="chips-escolhidos"></div>' +
      '<input type="search" class="chips-busca" placeholder="Buscar e clicar para adicionar..." aria-label="Buscar">' +
      '<div class="chips-lista" role="listbox" aria-multiselectable="true"></div>';
    select.insertAdjacentElement("afterend", box);
    select.hidden = true;
    select.style.display = "none";

    const escolhidos = box.querySelector(".chips-escolhidos");
    const busca = box.querySelector(".chips-busca");
    const lista = box.querySelector(".chips-lista");

    function desenhar() {
      const termo = semAcento(busca.value.trim());
      const opts = Array.from(select.options);
      const marcados = opts.filter((o) => o.selected);
      escolhidos.innerHTML = marcados.length
        ? marcados.map((o) => '<button type="button" class="chip-on" data-v="' + esc(o.value) + '" title="Remover">' + esc(o.text) + ' <span aria-hidden="true">×</span></button>').join("")
        : '<span class="chips-vazio">Nenhum selecionado</span>';
      const livres = opts.filter((o) => !o.selected && (!termo || semAcento(o.text).includes(termo)));
      lista.innerHTML = livres.slice(0, 60).map((o) => '<button type="button" class="chip-off" role="option" data-v="' + esc(o.value) + '">+ ' + esc(o.text) + "</button>").join("")
        + (livres.length > 60 ? '<span class="chips-vazio">Use a busca para ver mais</span>' : "")
        + (!livres.length ? '<span class="chips-vazio">' + (termo ? "Nada encontrado" : "Todos selecionados") + "</span>" : "");
    }

    function alternar(valor, marcar) {
      const o = Array.from(select.options).find((x) => x.value === valor);
      if (!o) return;
      o.selected = marcar;
      select.dispatchEvent(new Event("change", { bubbles: true }));
      desenhar();
    }

    escolhidos.addEventListener("click", (e) => { const b = e.target.closest(".chip-on"); if (b) alternar(b.dataset.v, false); });
    lista.addEventListener("click", (e) => { const b = e.target.closest(".chip-off"); if (b) { alternar(b.dataset.v, true); busca.focus(); } });
    busca.addEventListener("input", desenhar);
    busca.addEventListener("keydown", (e) => {
      if (e.key === "Enter") { e.preventDefault(); const p = lista.querySelector(".chip-off"); if (p) { alternar(p.dataset.v, true); busca.value = ""; desenhar(); } }
    });
    select.form && select.form.addEventListener("reset", () => setTimeout(desenhar));
    desenhar();
  }
  main.querySelectorAll("select[multiple]").forEach(montarEtiquetas);

  /* ── 1b. Módulo desligado = opções travadas ───────────── */
  main.querySelectorAll("input[data-liga]").forEach((sw) => {
    const caixa = sw.closest(sw.dataset.liga);
    if (!caixa) return;
    const cabeca = sw.closest(".tb-head, .am-header, .toggle-header") || sw.closest("label").parentElement;
    const alvos = [];
    let no = cabeca;
    while (no && no !== caixa) {
      Array.from(no.parentElement.children).forEach((irmao) => {
        if (irmao === no || irmao.matches(".toggle-desc, input[type=hidden], h3, h3 + p")) return;
        if (irmao.querySelector('[type="submit"]') || irmao.matches('[type="submit"]')) return;
        alvos.push(irmao);
      });
      no = no.parentElement;
    }
    let aviso = null;
    if (!caixa.matches(".toggle-box")) {
      aviso = document.createElement("p");
      aviso.className = "mod-aviso";
      aviso.innerHTML = "Ligue a chave para editar estas opções.";
      cabeca.insertAdjacentElement("afterend", aviso);
    }
    const aplicar = () => {
      const off = !sw.checked;
      alvos.forEach((el) => { el.inert = off; el.classList.toggle("bloqueado", off); });
      if (aviso) aviso.hidden = !off;
    };
    sw.addEventListener("change", aplicar);
    aplicar();
  });

  /* ── 2. Barra de alterações não salvas ────────────────── */
  const forms = Array.from(main.querySelectorAll('form[method="POST" i]')).filter((f) =>
    f.dataset.savebar !== "off" &&
    f.querySelectorAll('input:not([type=hidden]), select, textarea').length >= 2 &&
    f.querySelector('[type="submit"], button:not([type])')
  );
  if (!forms.length) return;

  const barra = document.createElement("div");
  barra.className = "savebar";
  barra.setAttribute("role", "status");
  barra.innerHTML =
    '<span><b>Você tem alterações não salvas.</b> <small>Salve antes de sair da página.</small></span>' +
    '<div><button type="button" class="btn btn-ghost btn-sm" data-acao="desfazer">Desfazer</button>' +
    '<button type="button" class="btn btn-primary btn-sm" data-acao="salvar">Salvar alterações</button></div>';
  document.body.appendChild(barra);

  let sujo = null;
  const sujos = new Set();
  let enviando = false;
  const marcar = (f) => { sujo = f; sujos.add(f); barra.classList.add("on"); };

  forms.forEach((f) => {
    const onMuda = (e) => { if (e.target.closest(".chips-busca") || e.target.type === "search") return; marcar(f); };
    f.addEventListener("input", onMuda);
    f.addEventListener("change", onMuda);
    f.addEventListener("click", (e) => { if (e.target.closest(".tb-rm, .btn-remove, .tb-add, .btn-add")) marcar(f); });
    f.addEventListener("submit", () => { enviando = true; });
  });

  // A barra substitui o botão "Salvar" do fim de cada formulário: some o duplicado.
  forms.forEach((f) => {
    const botoes = Array.from(f.querySelectorAll('[type="submit"], button:not([type])'))
      .concat(f.id ? Array.from(document.querySelectorAll('[type="submit"][form="' + f.id + '"]')) : []);
    botoes.filter((b) => /salvar/i.test(b.textContent)).forEach((b) => {
      const pai = b.parentElement;
      const so = pai && pai !== f && pai.children.length === 1;
      (so ? pai : b).hidden = true;
      (so ? pai : b).style.display = "none";
    });
  });

  barra.addEventListener("click", async (e) => {
    const b = e.target.closest("button");
    if (!b || !sujo) return;
    if (b.dataset.acao === "desfazer") { enviando = true; location.reload(); return; }
    // com mais de um formulário alterado, os outros vão antes, sem sair da página
    for (const f of sujos) {
      if (f === sujo) continue;
      if (!f.reportValidity()) return;
      const r = await fetch(f.getAttribute("action") || location.pathname, { method: "POST", body: new FormData(f) });
      if (!r.ok || (await r.text()).includes("dx-alert-error")) {
        alert("Uma parte não foi salva. Confira os campos e salve de novo.");
        return;
      }
      sujos.delete(f);
    }
    if (sujo.requestSubmit) sujo.requestSubmit(); else { enviando = true; sujo.submit(); }
  });

  window.addEventListener("beforeunload", (e) => {
    if (sujo && !enviando) { e.preventDefault(); e.returnValue = ""; }
  });
})();
