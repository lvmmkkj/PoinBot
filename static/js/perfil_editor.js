// Editor de perfil (global e servidor): desfazer, restaurar padrão,
// validação por campo, aviso de alterações não salvas e acessibilidade.
(function () {
  'use strict';

  const form = document.getElementById('profile-form');
  if (!form) return;

  const campos = () => Array.from(form.querySelectorAll('input, select, textarea'))
    .filter(el => el.name !== 'csrf_token' && el.type !== 'file' && el.type !== 'submit');

  // ── Estado inicial (o que está salvo) ──
  const inicial = new Map();
  function snapshot() {
    inicial.clear();
    campos().forEach(el => inicial.set(el, (el.type === 'checkbox' || el.type === 'radio') ? el.checked : el.value));
  }

  function atual(el) { return (el.type === 'checkbox' || el.type === 'radio') ? el.checked : el.value; }

  function disparar(el) {
    el.dispatchEvent(new Event('input', { bubbles: true }));
    el.dispatchEvent(new Event('change', { bubbles: true }));
  }

  // ── Validação ──
  const HEX = /^#?([0-9A-Fa-f]{3}|[0-9A-Fa-f]{6})$/;
  const SLUG = /^[A-Za-z0-9_-]{1,30}$/;
  const PROIBIDOS = /['"()\\<>{};\s]/;

  const regras = {
    hex: v => !v || HEX.test(v.trim()) ? '' : 'Cor inválida. Use o formato #RRGGBB, por exemplo #FF5733.',
    slug: v => !v || SLUG.test(v.trim()) ? '' : 'Use só letras sem acento, números, - e _ (até 30).',
    url: v => {
      v = v.trim();
      if (!v) return '';
      if (!/^https?:\/\//i.test(v)) return 'Cole o endereço completo, começando com https://.';
      if (PROIBIDOS.test(v) || v.length > 500) return 'Esse link tem caracteres não permitidos (espaços, aspas ou parênteses).';
      return '';
    },
  };
  regras['url-img'] = v => {
    v = v.trim();
    if (!v || /^(https:\/\/((www\.)?poinbot\.xyz|poin\.yngs\.dev))?\/static\/img\/backgrounds\//.test(v)) return '';
    const base = regras.url(v);
    if (base) return base;
    return '';
  };

  function erroEl(el) {
    const id = el.dataset.errId || ('err-' + el.name);
    return document.getElementById(id);
  }

  function mostrarErro(el, msg) {
    const box = erroEl(el);
    const alvo = el.closest('.color-picker-box, .slug-container');
    if (box) { box.textContent = msg; box.hidden = !msg; }
    if (msg) el.setAttribute('aria-invalid', 'true'); else el.removeAttribute('aria-invalid');
    if (alvo) alvo.classList.toggle('is-invalid', !!msg);
  }

  function validar(el) {
    const regra = regras[el.dataset.validate];
    if (!regra) return true;
    const msg = regra(el.value || '');
    mostrarErro(el, msg);
    return !msg;
  }

  form.querySelectorAll('[data-validate]').forEach(el => {
    el.addEventListener('blur', () => validar(el));
    el.addEventListener('input', () => { if (el.getAttribute('aria-invalid') === 'true') validar(el); });
  });

  // Arquivo de cursor
  const cursor = document.getElementById('cursor_file');
  if (cursor) {
    cursor.addEventListener('change', () => {
      const f = cursor.files && cursor.files[0];
      let msg = '';
      if (f) {
        const ext = (f.name.split('.').pop() || '').toLowerCase();
        if (!['png', 'cur', 'ico'].includes(ext)) msg = 'Formato não aceito. Envie um arquivo .png, .cur ou .ico.';
        else if (f.size > 1024 * 1024) msg = 'Arquivo grande demais (' + Math.round(f.size / 1024) + ' KB). O máximo é 1 MB.';
      }
      const box = document.getElementById('err-cursor_file');
      if (box) { box.textContent = msg; box.hidden = !msg; }
      if (msg) cursor.value = '';
      atualizarEstado();
    });
  }

  // Limite de 3 insígnias com mensagem no lugar do alert
  form.querySelectorAll('.badge-toggle').forEach(cb => {
    cb.addEventListener('change', () => {
      const marcadas = form.querySelectorAll('.badge-toggle:checked').length;
      const box = document.getElementById('err-badges');
      if (marcadas > 3) {
        cb.checked = false;
        if (box) { box.textContent = 'Você pode exibir no máximo 3 insígnias. Desmarque uma antes.'; box.hidden = false; }
      } else if (box) { box.hidden = true; }
    }, true);
  });

  // ── Galeria de fundos: teclado e estado ──
  const grade = form.querySelectorAll('.banner-item');
  grade.forEach(item => {
    item.setAttribute('role', 'radio');
    item.setAttribute('tabindex', '0');
    item.addEventListener('keydown', e => {
      if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); item.click(); }
    });
  });
  function sincronizarGrade() {
    const oculto = document.getElementById('input-bg-url');
    if (!grade.length || !oculto) return;
    const v = oculto.value || '';
    grade.forEach(item => {
      const ok = !!item.dataset.url && v.endsWith(item.dataset.url);
      item.classList.toggle('active', ok);
      item.setAttribute('aria-checked', ok ? 'true' : 'false');
    });
  }

  // ── Alterações não salvas ──
  const barra = document.getElementById('save-bar');
  const status = document.getElementById('save-status');
  const btnDesfazer = document.getElementById('btn-desfazer');
  const btnSalvar = form.querySelector('button[type="submit"]');
  let enviando = false;
  // Página voltou com erro do servidor: mostra o que foi digitado, que ainda não está salvo
  const comErro = form.dataset.temErro === '1';

  function sujo() {
    if (comErro) return true;
    if (cursor && cursor.files && cursor.files.length) return true;
    for (const [el, v] of inicial) if (atual(el) !== v) return true;
    return false;
  }

  function atualizarEstado() {
    const s = sujo();
    if (barra) barra.classList.toggle('is-dirty', s);
    if (status) status.textContent = s ? '● Alterações não salvas' : '✓ Tudo salvo';
    if (btnDesfazer) btnDesfazer.disabled = !s;
    if (btnSalvar) btnSalvar.disabled = !s;  // sem alteração não há o que enviar
    sincronizarGrade();
  }

  form.addEventListener('input', atualizarEstado);
  form.addEventListener('change', atualizarEstado);
  // a galeria de fundos muda o campo oculto só com clique, sem evento de input
  form.addEventListener('click', () => setTimeout(atualizarEstado));
  window.addEventListener('beforeunload', e => {
    if (!enviando && sujo()) { e.preventDefault(); e.returnValue = ''; }
  });

  // ── Desfazer: volta ao que está salvo ──
  function restaurar(valores) {
    for (const [el, v] of valores) {
      if (el.type === 'checkbox' || el.type === 'radio') el.checked = v; else el.value = v;
    }
    if (cursor) { cursor.value = ''; disparar(cursor); }
    for (const [el] of valores) disparar(el);
    // Alguns handlers copiam valores entre campos: reaplica e redesenha a prévia
    for (const [el, v] of valores) {
      if (el.type === 'checkbox' || el.type === 'radio') el.checked = v; else el.value = v;
    }
    if (typeof window.updatePreview === 'function') window.updatePreview();
    if (typeof window.updateFramePreview === 'function') window.updateFramePreview();
    form.querySelectorAll('.field-error').forEach(b => { b.hidden = true; });
    form.querySelectorAll('[aria-invalid]').forEach(el => el.removeAttribute('aria-invalid'));
    form.querySelectorAll('.is-invalid').forEach(el => el.classList.remove('is-invalid'));
    atualizarEstado();
  }

  if (btnDesfazer) btnDesfazer.addEventListener('click', () => {
    if (comErro) { enviando = true; window.location.href = window.location.href; return; }
    restaurar(new Map(inicial));
  });

  // ── Restaurar padrão: só campos com data-default; aplica ao salvar ──
  const btnPadrao = document.getElementById('btn-padrao');
  if (btnPadrao) btnPadrao.addEventListener('click', () => {
    if (!confirm('Voltar cor, fundo, moldura, fonte e efeitos para o padrão?\nBio, insígnias e links continuam iguais. Nada muda até você clicar em Salvar.')) return;
    const valores = new Map();
    campos().forEach(el => {
      if (el.dataset.default === undefined) return;
      if (el.type === 'checkbox') valores.set(el, el.dataset.default === 'true');
      else valores.set(el, el.dataset.default);
    });
    for (const [el, v] of valores) {
      if (el.type === 'checkbox') el.checked = v; else el.value = v;
      disparar(el);
    }
    if (cursor) cursor.value = '';
    atualizarEstado();
  });

  // ── Envio: valida tudo antes ──
  form.addEventListener('submit', e => {
    let primeiro = null;
    form.querySelectorAll('[data-validate]').forEach(el => {
      if (!validar(el) && !primeiro) primeiro = el;
    });
    if (primeiro) {
      e.preventDefault();
      if (window.abrirAbaDe) window.abrirAbaDe(primeiro);
      primeiro.focus();
      primeiro.scrollIntoView({ behavior: 'smooth', block: 'center' });
      return;
    }
    enviando = true;
    const btn = form.querySelector('button[type="submit"]');
    if (btn) { btn.disabled = true; btn.innerHTML = 'Salvando…'; }
  });

  // Erro vindo do servidor: leva até o primeiro campo marcado
  document.addEventListener('DOMContentLoaded', () => {
    snapshot();
    if (comErro) {
      const campo = form.querySelector('[aria-invalid="true"]');
      if (campo) { if (window.abrirAbaDe) window.abrirAbaDe(campo); campo.focus(); campo.scrollIntoView({ block: 'center' }); }
    }
    atualizarEstado();
  });
})();
