// Acha as imagens do capítulo, manda traduzir as que estão perto da tela
// (e as próximas), e troca pela versão traduzida. Liga/desliga é geral
// (nenhuma lista de sites é guardada). Só mexe em imagens altas de quadrinho.
(() => {
  if (window.__tradutorManhwa) return;
  window.__tradutorManhwa = true;

  const ADIANTE = 3;                // quantas imagens à frente traduzir
  const MARGEM = "0px 0px 4000px 0px"; // começa antes de aparecer na tela
  const ATRIBUTOS_LAZY = ["data-src", "data-lazy-src", "data-original", "data-url", "data-cfsrc"];

  let ativo = false;
  let mostrandoOriginal = false;
  const estado = new WeakMap();     // img → {fase, original, traduzida, erro}
  let fila = [];
  let trabalhando = false;
  let ultimoErro = "";

  // ---------- imagens candidatas ----------
  function urlDe(img) {
    const atual = img.currentSrc || img.src || "";
    if (atual && !atual.startsWith("data:") && !(img.complete && img.naturalWidth > 0 && img.naturalWidth < 50)) {
      return atual;
    }
    for (const a of ATRIBUTOS_LAZY) {
      const v = img.getAttribute(a);
      if (v && !v.startsWith("data:")) return new URL(v.trim(), location.href).href;
    }
    return atual.startsWith("data:") ? "" : atual;
  }

  function ehCandidata(img) {
    const e = estado.get(img);
    if (e && (e.fase === "ok" || e.fase === "fila" || e.fase === "traduzindo")) return false;
    const r = img.getBoundingClientRect();
    const larguraTela = Math.min(window.innerWidth, 900);
    if (r.width < larguraTela * 0.5 && r.width < 450) return false;
    if (img.complete && img.naturalWidth > 0) {
      if (img.naturalWidth < 300 || img.naturalHeight < 300) return false;
      if (img.naturalHeight / img.naturalWidth < 1.2) return false; // só página/tira de quadrinho (alta)
    }
    return !!urlDe(img);
  }

  function candidatas() {
    return Array.from(document.images).filter((img) => estado.get(img)?.fase === "ok" || ehCandidata(img));
  }

  // código do capítulo: hash do endereço, feito aqui. O servidor nunca vê o site.
  let codigoCapitulo = "", codigoDe = "";
  async function capitulo() {
    const end = location.origin + location.pathname;
    if (codigoDe !== end) {
      const h = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(end));
      codigoCapitulo = Array.from(new Uint8Array(h)).slice(0, 16).map((b) => b.toString(16).padStart(2, "0")).join("");
      codigoDe = end;
    }
    return codigoCapitulo;
  }

  // ---------- fila (mais perto da tela primeiro) ----------
  function enfileirar(img) {
    if (!ativo || !ehCandidata(img)) return;
    estado.set(img, { ...(estado.get(img) || {}), fase: "fila" });
    fila.push(img);
    atualizarSelo();
    processar();
  }

  function proxima() {
    let melhor = -1, melhorDist = Infinity;
    fila.forEach((img, i) => {
      const top = img.getBoundingClientRect().top;
      const dist = top < -window.innerHeight ? 1e9 + Math.abs(top) : Math.max(0, top);
      if (dist < melhorDist) { melhorDist = dist; melhor = i; }
    });
    return melhor < 0 ? null : fila.splice(melhor, 1)[0];
  }

  async function processar() {
    if (trabalhando) return;
    trabalhando = true;
    try {
      while (ativo && fila.length) {
        const img = proxima();
        if (!img || !document.contains(img)) continue;
        const url = urlDe(img);
        if (!url) { estado.set(img, { fase: "nova" }); continue; }
        estado.set(img, { ...(estado.get(img) || {}), fase: "traduzindo" });
        atualizarSelo();
        let res;
        try {
          res = await browser.runtime.sendMessage({
            tipo: "traduzir", url, capitulo: await capitulo(),
          });
        } catch (e) {
          res = { erro: "extensão atualizada: recarregue a página" };
        }
        if (!res || res.erro) {
          ultimoErro = res ? res.erro : "sem resposta da extensão: recarregue a página";
          estado.set(img, { fase: "erro", erro: ultimoErro });
          atualizarSelo();
          continue;
        }
        const blob = res.dataUrl; // data: URL pronta (vem do background)
        estado.set(img, { fase: "ok", original: url, traduzida: blob });
        aplicar(img);
        ultimoErro = "";
        atualizarSelo();
      }
    } finally {
      trabalhando = false;
      atualizarSelo();
    }
  }

  // ---------- troca de imagem ----------
  function aplicar(img) {
    const e = estado.get(img);
    if (!e || e.fase !== "ok") return;
    const alvo = mostrandoOriginal || !ativo ? e.original : e.traduzida;
    if (img.src === alvo) return;
    img.__tmTrocando = true;
    if (img.hasAttribute("srcset")) {
      img.dataset.tmSrcset = img.getAttribute("srcset");
      img.removeAttribute("srcset");
    }
    img.src = alvo;
    img.__tmTrocando = false;
  }

  function aplicarTodas() {
    for (const img of document.images) aplicar(img);
  }

  // ---------- observadores ----------
  const visao = new IntersectionObserver((entradas) => {
    if (!ativo) return;
    for (const en of entradas) {
      if (!en.isIntersecting) continue;
      const lista = candidatas();
      const i = lista.indexOf(en.target);
      enfileirar(en.target);
      if (i >= 0) for (let k = 1; k <= ADIANTE && i + k < lista.length; k++) enfileirar(lista[i + k]);
    }
  }, { rootMargin: MARGEM });

  function observar(img) {
    if (img.__tmObservada) return;
    img.__tmObservada = true;
    visao.observe(img);
    img.addEventListener("load", () => {
      if (!ativo || img.__tmTrocando) return;
      if (!trabalhando && !fila.length) atualizarSelo();
      const e = estado.get(img);
      if (!e || e.fase === "nova" || e.fase === "erro") {
        visao.unobserve(img); visao.observe(img); // reavalia agora que carregou
      }
    });
  }

  const mutacoes = new MutationObserver((ms) => {
    for (const m of ms) {
      if (m.type === "attributes" && m.target.tagName === "IMG") {
        const img = m.target;
        const e = estado.get(img);
        if (e && e.fase === "ok" && !img.__tmTrocando && img.src !== e.traduzida) {
          if (img.src === e.original || urlDe(img) === e.original) {
            // lazy-load do site recolocou a original: devolve a traduzida
            if (ativo && !mostrandoOriginal) aplicar(img);
          } else {
            // o site trocou por OUTRA imagem: traduz de novo
            estado.set(img, { fase: "nova" });
            if (ativo) { visao.unobserve(img); visao.observe(img); }
          }
        }
      }
      for (const n of m.addedNodes || []) {
        if (n.tagName === "IMG") observar(n);
        else if (n.querySelectorAll) n.querySelectorAll("img").forEach(observar);
      }
    }
  });

  // ---------- indicador: anel de progresso discreto ----------
  // Erro / modo original → pílula de texto (como antes). Tudo certo → anel
  // cinza que vai ficando verde conforme as páginas do capítulo são
  // traduzidas; completo → verde com ✓ e some. Parado no meio → some também.
  // Toque no anel = alterna original/traduzida.
  const NS = "http://www.w3.org/2000/svg";
  const R = 13, C = 2 * Math.PI * R;
  let selo, pilula, anel, arco, check, timerSumir = null;

  function paginasCapitulo() {
    let total = 0, ok = 0;
    for (const img of document.images) {
      const f = estado.get(img)?.fase;
      if (f === "ok") { total++; ok++; }
      else if (f === "fila" || f === "traduzindo" || ehCandidata(img)) total++;
    }
    return { total, ok };
  }

  function el(tag, attrs) {
    const e = document.createElementNS(NS, tag);
    for (const [k, v] of Object.entries(attrs)) e.setAttribute(k, v);
    return e;
  }

  function criarSelo() {
    if (selo) return;
    selo = document.createElement("div");
    Object.assign(selo.style, {
      position: "fixed", right: "12px", bottom: "16px", zIndex: 2147483647,
      cursor: "pointer", userSelect: "none", transition: "opacity .4s ease",
      opacity: "0", pointerEvents: "none",
    });
    selo.title = "Toque para alternar original/traduzida";
    selo.addEventListener("click", () => {
      mostrandoOriginal = !mostrandoOriginal;
      aplicarTodas();
      atualizarSelo();
    });

    pilula = document.createElement("div");
    Object.assign(pilula.style, {
      font: "600 13px/1.2 system-ui, sans-serif", color: "#fff", padding: "8px 12px",
      borderRadius: "999px", boxShadow: "0 2px 8px rgba(0,0,0,.35)", display: "none",
      background: "rgba(20,20,24,.78)", maxWidth: "70vw",
    });

    anel = el("svg", { width: "36", height: "36", viewBox: "0 0 36 36" });
    anel.style.display = "block";
    anel.appendChild(el("circle", { cx: "18", cy: "18", r: "17", fill: "rgba(20,20,24,.55)" }));
    anel.appendChild(el("circle", { cx: "18", cy: "18", r: String(R), fill: "none",
      stroke: "rgba(255,255,255,.35)", "stroke-width": "3" }));
    arco = el("circle", { cx: "18", cy: "18", r: String(R), fill: "none", stroke: "#2ecc71",
      "stroke-width": "3", "stroke-linecap": "round", "stroke-dasharray": String(C),
      "stroke-dashoffset": String(C), transform: "rotate(-90 18 18)" });
    arco.style.transition = "stroke-dashoffset .35s ease";
    anel.appendChild(arco);
    check = el("path", { d: "M11.5 18.5 l4.2 4.2 l8.3 -9", fill: "none", stroke: "#2ecc71",
      "stroke-width": "3", "stroke-linecap": "round", "stroke-linejoin": "round" });
    check.style.opacity = "0";
    check.style.transition = "opacity .25s ease";
    anel.appendChild(check);

    selo.append(pilula, anel);
    document.documentElement.appendChild(selo);
  }

  function mostrar(opacidade) {
    clearTimeout(timerSumir); timerSumir = null;
    selo.style.opacity = String(opacidade);
    selo.style.pointerEvents = "auto";
  }

  function sumirDepois(ms) {
    if (timerSumir) return;
    timerSumir = setTimeout(() => {
      timerSumir = null;
      selo.style.opacity = "0";
      selo.style.pointerEvents = "none";
    }, ms);
  }

  function modoPilula(texto, fundo) {
    anel.style.display = "none";
    pilula.style.display = "block";
    pilula.style.background = fundo;
    pilula.textContent = texto;
    mostrar(1);
  }

  function atualizarSelo() {
    if (!ativo) { if (selo) { selo.style.opacity = "0"; selo.style.pointerEvents = "none"; } return; }
    criarSelo();
    if (ultimoErro) return modoPilula("⚠ " + ultimoErro, "rgba(150,30,30,.88)");
    if (mostrandoOriginal) return modoPilula("Original · toque p/ traduzir", "rgba(20,20,24,.78)");

    pilula.style.display = "none";
    anel.style.display = "block";
    const { total, ok } = paginasCapitulo();
    if (!total) { selo.style.opacity = "0"; selo.style.pointerEvents = "none"; return; } // página comum
    const p = Math.min(1, ok / total);
    arco.setAttribute("stroke-dashoffset", String(C * (1 - p)));
    const pend = fila.length + (trabalhando ? 1 : 0);
    if (p >= 1) {
      check.style.opacity = "1";
      mostrar(0.5);
      sumirDepois(1800);          // capítulo todo pronto: ✓ e some
    } else if (pend) {
      check.style.opacity = "0";
      mostrar(0.5);               // traduzindo: anel visível, discreto
    } else {
      check.style.opacity = "0";
      sumirDepois(1500);          // em dia com a leitura: some até precisar de novo
    }
  }

  // ---------- ligar/desligar por site ----------
  function ligar() {
    ativo = true;
    document.querySelectorAll("img").forEach(observar);
    mutacoes.observe(document.documentElement, {
      childList: true, subtree: true, attributes: true, attributeFilter: ["src", "srcset"],
    });
    // reavalia o que já está na tela
    for (const img of document.images) { visao.unobserve(img); visao.observe(img); }
    aplicarTodas();
    atualizarSelo();
  }

  function desligar() {
    ativo = false;
    fila.forEach((img) => estado.set(img, { fase: "nova" }));
    fila = [];
    aplicarTodas(); // volta às originais
    atualizarSelo();
  }

  async function lerConfig() {
    const { ligado = false } = await browser.storage.local.get({ ligado: false });
    if (ligado && !ativo) ligar();
    else if (!ligado && ativo) desligar();
  }

  browser.storage.onChanged.addListener((mud) => {
    if (mud.ligado) lerConfig();
    if (mud.idioma && ativo) {
      // idioma mudou: retraduz tudo
      for (const img of document.images) {
        const e = estado.get(img);
        if (e && e.fase === "ok") { img.__tmTrocando = true; img.src = e.original; img.__tmTrocando = false; estado.set(img, { fase: "nova" }); }
      }
      for (const img of document.images) { visao.unobserve(img); visao.observe(img); }
    }
  });

  lerConfig();
})();
