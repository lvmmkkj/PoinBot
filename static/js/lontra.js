// Lontrinha ajudante do painel: respostas prontas, sem chamar nenhum servidor.
(() => {
  const root = document.getElementById("lontra");
  if (!root) return;
  const { base, page, docs, support } = root.dataset;
  const $ = (id) => document.getElementById(id);
  const chat = $("lontraChat"), msgs = $("lontraMsgs"), chips = $("lontraChips"),
        botao = $("lontraBotao"), balao = $("lontraBalao"), texto = $("lontraTexto");

  // p: pergunta · k: palavras-chave · r: resposta · l: [texto, destino] · pg: páginas em que aparece primeiro
  const FAQ = [
    { p: "Por onde eu começo?", k: ["comec", "inicio", "setup", "primeir", "configurar o bot"], pg: ["overview"],
      r: "Use <code>/setup</code> no Discord: ele cria cargos, canais de log e o básico. Deixe também o cargo do Poin acima dos cargos dos membros." },
    { p: "Como mudo o XP por mensagem?", k: ["xp", "mensagem", "cooldown", "recarga", "ganho"], pg: ["levels", "overview"],
      r: "Em <b>XP & Níveis</b>, na parte de ganho de XP. No Discord também dá: <code>/config xp</code>.", l: ["Abrir XP & Níveis", "/levels"] },
    { p: "Como dar cargo por nível?", k: ["cargo por nivel", "recompensa", "premio de nivel", "cargo"], pg: ["levels"],
      r: "Em <b>XP & Níveis</b>, em Recompensas por Nível, escolha o nível e o cargo. O cargo do bot precisa estar acima do cargo entregue.", l: ["Abrir recompensas", "/levels"] },
    { p: "Como mudo o aviso de level up?", k: ["level up", "aviso", "anuncio", "subir de nivel", "upou"], pg: ["levels"],
      r: "Em <b>XP & Níveis</b>, em Anúncio de Level Up. Variáveis como <code>{mention}</code>, <code>{level}</code> e <code>{username}</code> funcionam na mensagem.", l: ["Abrir anúncio", "/levels"] },
    { p: "Como crio itens na loja?", k: ["loja", "item", "vender", "comprar item", "shop"], pg: ["economy", "overview"],
      r: "Em <b>Economia & Loja</b>, em Adicionar Novo Item. Os membros compram com <code>/loja</code> e veem o que têm com <code>/inventario</code>.", l: ["Abrir a loja", "/economy"] },
    { p: "Como se ganha moeda?", k: ["moeda", "daily", "trabalhar", "economia", "saldo", "pagar", "dinheiro"], pg: ["economy"],
      r: "Com <code>/daily</code> (com bônus por dias seguidos) e <code>/trabalhar</code>. Dá para dar moedas também ao subir de nível e por tempo em call. <code>/pagar</code> transfere, com a taxa que você escolher.", l: ["Ajustar valores", "/economy"] },
    { p: "Como bloqueio links e spam?", k: ["link", "spam", "automod", "palavra", "palavrao", "filtro", "raid", "phishing"], pg: ["automod", "overview"],
      r: "No <b>AutoMod</b> você liga cada filtro, cadastra palavras proibidas, define punições e escolhe quem fica isento.", l: ["Abrir AutoMod", "/automod"] },
    { p: "Quem pode moderar?", k: ["moderar", "staff", "poinmod", "banir", "expulsar", "advert", "punicao", "silenciar"], pg: ["moderation"],
      r: "Administradores e quem tiver o <b>cargo PoinMod</b>, definido em Configurações, aba Equipe. As últimas punições ficam em Moderação.", l: ["Abrir Configurações", "/settings"] },
    { p: "Como ativo os logs?", k: ["log", "registro", "auditoria", "apagada"], pg: ["settings", "overview", "moderation"],
      r: "Em <b>Configurações</b>, escolha um canal para cada tipo de evento e salve. No Discord, use <code>/config logs</code>.", l: ["Abrir Configurações", "/settings"] },
    { p: "Como tiro o XP de um canal?", k: ["lista negra", "blacklist", "listanegra", "sem xp", "ignorar canal", "tirar xp"], pg: ["settings", "levels"],
      r: "Em <b>XP & Níveis</b>, aba Bloqueios de XP (ou <code>/config listanegra</code>), escolha canais ou cargos que não ganham XP.", l: ["Abrir bloqueios", "/levels#bloqueios"] },
    { p: "Como bloqueio comandos num canal?", k: ["trava", "bloquear comando", "comando no canal", "diversao"], pg: ["travas", "settings"],
      r: "Use a página <b>Travas</b> do painel ou <code>/config travas</code> no Discord. Dá para travar por canal ou por cargo. Para desligar a diversão toda, adicione <code>diversao</code>.", l: ["Abrir Travas", "/travas"] },
    { p: "Como vejo as conquistas?", k: ["conquista", "conquistas", "achievement", "trofeu", "mini-game", "minigame", "jogo", "quiz", "forca"], pg: ["levels", "overview"],
      r: "Use <code>/conquistas</code> ou o botão <b>Conquistas</b> no <code>/perfil ver</code>. Elas vêm de nível, mensagens, call, sequência e dos mini-games <code>/quiz</code>, <code>/forca</code> e <code>/adivinhar</code>, que também dão XP." },
    { p: "O que vem no Premium?", k: ["premium", "preco", "valor", "quanto custa", "pagar premium", "assinar"], pg: ["premium", "overview"],
      r: "XP por voz, multiplicadores, ranking de voz e loja avançada (até 200 itens) para o servidor, além de perfil personalizado e público para quem comprou. É pagamento único por servidor.", l: ["Ver Premium", "/premium"] },
    { p: "Como ligo o XP por voz?", k: ["voz", "call", "multiplicador", "boost"], pg: ["premium"],
      r: "É Premium. Ative em <b>Premium</b> no painel ou com <code>/config voz</code>. Boosters por cargo e canal ficam no mesmo lugar.", l: ["Abrir Premium", "/premium"] },
  ];

  const limpar = (s) => s.toLowerCase().normalize("NFD").replace(/[̀-ͯ]/g, "");

  function mensagem(conteudo, eu) {
    const el = document.createElement("div");
    el.className = "lontra-msg" + (eu ? " eu" : "");
    if (eu) el.textContent = conteudo; else el.innerHTML = conteudo; // só HTML fixo deste arquivo
    msgs.appendChild(el);
    msgs.scrollTop = msgs.scrollHeight;
    return el;
  }

  function link(el, rotulo, href) {
    const a = document.createElement("a");
    a.textContent = rotulo + " →";
    a.href = href;
    if (href.startsWith("http")) { a.target = "_blank"; a.rel = "noopener"; }
    el.appendChild(a);
  }

  function responder(item, pergunta) {
    mensagem(pergunta, true);
    if (!item) {
      const el = mensagem("Essa eu ainda não sei 🦦 Tente uma das perguntas abaixo, ou veja aqui:");
      link(el, "Documentação", docs);
      link(el, "Servidor de suporte", support);
    } else {
      const el = mensagem(item.r);
      if (item.l) link(el, item.l[0], base + item.l[1]);
    }
    msgs.scrollTop = msgs.scrollHeight;
  }

  function buscar(pergunta) {
    const t = limpar(pergunta);
    let melhor = null, pontos = 0;
    for (const item of FAQ) {
      // palavras-chave mais longas são mais específicas e pesam mais
      const n = item.k.reduce((soma, k) => soma + (t.includes(k) ? k.length : 0), 0);
      if (n > pontos) { melhor = item; pontos = n; }
    }
    return melhor;
  }

  // perguntas da página atual aparecem primeiro
  const ordem = [...FAQ].sort((a, b) => b.pg.includes(page) - a.pg.includes(page));
  for (const item of ordem) {
    const b = document.createElement("button");
    b.type = "button";
    b.textContent = item.p;
    b.addEventListener("click", () => responder(item, item.p));
    chips.appendChild(b);
  }

  const guardar = () => { try { localStorage.setItem("lontraVista", "1"); } catch (e) {} };
  let vista = false;
  try { vista = localStorage.getItem("lontraVista") === "1"; } catch (e) {}
  balao.hidden = vista;

  function abrir(sim) {
    chat.hidden = !sim;
    botao.setAttribute("aria-expanded", String(sim));
    if (!sim) return;
    balao.hidden = true;
    guardar();
    if (!msgs.children.length) mensagem("Oi! Eu sou a lontrinha do Poin 🦦 Escolha uma pergunta ou escreva a sua.");
  }

  botao.addEventListener("click", () => abrir(chat.hidden));
  $("lontraFechar").addEventListener("click", () => { abrir(false); botao.focus(); });
  document.addEventListener("keydown", (e) => { if (e.key === "Escape" && !chat.hidden) { abrir(false); botao.focus(); } });
  $("lontraForm").addEventListener("submit", (e) => {
    e.preventDefault();
    const q = texto.value.trim();
    if (!q) return;
    responder(buscar(q), q);
    texto.value = "";
  });

  // Some enquanto houver um botão embaixo dela (Salvar, Adicionar...), para nunca tapar o clique
  function desviar() {
    const a = root.getBoundingClientRect();
    const tapa = chat.hidden && [...document.querySelectorAll('.dx-main button, .dx-main .btn, .savebar.on')].some((b) => {
      const r = b.getBoundingClientRect();
      return r.width && r.right > a.left - 8 && r.left < a.right && r.bottom > a.top - 8 && r.top < a.bottom;
    });
    root.classList.toggle("desviada", tapa);
  }
  let espera = 0;
  const agendar = () => { clearTimeout(espera); espera = setTimeout(desviar, 60); };
  addEventListener("scroll", agendar, { passive: true });
  addEventListener("resize", agendar);
  for (const ev of ["input", "change", "click", "transitionend"]) document.addEventListener(ev, agendar);
  addEventListener("load", desviar);
  desviar();
})();
