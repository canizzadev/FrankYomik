// Tradutor de Manhwa — script da página.
//
// Tudo começa DESLIGADO. Em página com quadrinho (imagens altas) aparece um
// botão discreto no canto:
//   • toque no botão → traduz daqui pra baixo (o que já passou fica em inglês);
//   • com a tradução ligada, toque → alterna original/traduzida;
//   • × → desliga e esconde o botão neste site (vai pra lista do menu).
// Segurar o dedo numa imagem qualquer → "Traduzir imagem" (só ela).
// Segurar de novo enquanto o aviso está na tela → menu normal do Firefox.
//
// Nenhum site é gravado por conta própria: a lista de "sites sem botão" é só a
// que VOCÊ monta (fica no celular). Os sites ligados nesta sessão ficam só na
// memória do Firefox e somem ao fechar.
(() => {
  if (window.__tradutorManhwa) return;
  window.__tradutorManhwa = true;

  const ADIANTE = 3;                // quantas imagens à frente traduzir
  const MARGEM = "0px 0px 4000px 0px"; // começa antes de aparecer na tela
  const ATRIBUTOS_LAZY = ["data-src", "data-lazy-src", "data-original", "data-url", "data-cfsrc"];
  const HOST = location.hostname.replace(/^www\./, "");

  // sites que nunca mostram o botão (buscadores, vídeo, redes, e-mail…)
  const BLOQUEIO_PADRAO = [
    "youtube.com", "youtu.be", "facebook.com", "instagram.com", "x.com", "twitter.com",
    "tiktok.com", "whatsapp.com", "linkedin.com", "reddit.com", "wikipedia.org", "bing.com",
    "duckduckgo.com", "search.brave.com", "yahoo.com", "netflix.com", "twitch.tv",
    "github.com", "claude.ai", "chatgpt.com", "openai.com", "outlook.com", "live.com",
    "mercadolivre.com.br", "spotify.com",
  ];
  const BLOQUEIO_REGEX = [/(^|\.)google\.[a-z.]+$/, /(^|\.)amazon\.[a-z.]+$/];

  let ativo = false;                // tradução da página ligada
  let mostrandoOriginal = false;
  let botaoPermitido = false;       // botão ligado no menu e site fora da lista
  let temQuadrinho = false;         // a página tem imagem alta de quadrinho
  const estado = new WeakMap();     // img → {fase, original, traduzida, erro, manual}
  let fila = [];
  let trabalhando = false;
  let ultimoErro = "";

  function bloqueado(lista) {
    const todos = BLOQUEIO_PADRAO.concat(lista || []);
    if (BLOQUEIO_REGEX.some((r) => r.test(HOST))) return true;
    return todos.some((s) => {
      s = String(s).trim().toLowerCase().replace(/^https?:\/\//, "").replace(/^www\./, "").replace(/\/.*$/, "");
      return s && (HOST === s || HOST.endsWith("." + s));
    });
  }

  // ---------- imagens ----------
  function urlDe(img) {
    const atual = img.currentSrc || img.src || "";
    if (atual && !atual.startsWith("data:") && !(img.complete && img.naturalWidth > 0 && img.naturalWidth < 50)) {
      return atual;
    }
    for (const a of ATRIBUTOS_LAZY) {
      const v = img.getAttribute(a);
      if (v && !v.startsWith("data:")) return new URL(v.trim(), location.href).href;
    }
    // data: de verdade (imagem embutida grande) também serve; placeholder minúsculo não
    if (atual.startsWith("data:") && img.naturalWidth >= 100) return atual;
    return "";
  }

  function ehQuadrinho(img) {
    const r = img.getBoundingClientRect();
    const larguraTela = Math.min(window.innerWidth, 900);
    if (r.width < larguraTela * 0.5 && r.width < 450) return false;
    if (img.complete && img.naturalWidth > 0) {
      if (img.naturalWidth < 300 || img.naturalHeight < 300) return false;
      if (img.naturalHeight / img.naturalWidth < 1.2) return false; // só página/tira (alta)
    }
    return !!urlDe(img);
  }

  function ehCandidata(img) {
    const f = estado.get(img)?.fase;
    if (f === "ok" || f === "fila" || f === "traduzindo" || f === "pulada") return false;
    return ehQuadrinho(img);
  }

  function candidatas() {
    return Array.from(document.images).filter((img) => estado.get(img)?.fase === "ok" || ehCandidata(img));
  }

  // blob: só existe dentro da página → converte aqui (canvas) antes de mandar
  async function enderecoParaEnviar(img, url) {
    if (!url.startsWith("blob:")) return url;
    if (!img.complete) await new Promise((ok) => img.addEventListener("load", ok, { once: true }));
    const c = document.createElement("canvas");
    c.width = img.naturalWidth; c.height = img.naturalHeight;
    c.getContext("2d").drawImage(img, 0, 0);
    return c.toDataURL("image/png");
  }

  // código do capítulo: hash do endereço, feito aqui. O servidor nunca vê o site.
  async function hash16(texto) {
    const h = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(texto));
    return Array.from(new Uint8Array(h)).slice(0, 16).map((b) => b.toString(16).padStart(2, "0")).join("");
  }

  let codigoCapitulo = "", codigoDe = "";
  async function capitulo() {
    const end = location.origin + location.pathname;
    if (codigoDe !== end) {
      codigoCapitulo = await hash16(end);
      codigoDe = end;
    }
    return codigoCapitulo;
  }

  // ---------- série (p/ o glossário de nomes valer entre capítulos) ----------
  // Endereço do capítulo sem a parte do capítulo:
  //   /manga/nome/chapter-12 → /manga/nome      /nome-capitulo-12/ → /nome
  //   /series/nome/12        → /series/nome     /en/x/nome/season-2-ep-30/viewer → /en/x/nome
  // Se não sobrar nada que identifique a série (ex.: /chapter/<id>/1), devolve
  // "" e o servidor usa o código do capítulo (nunca mistura séries diferentes).
  // Também vira só um hash antes de sair do celular.
  function caminhoSerie(pathname) {
    const PALAVRA = "(?:chapters?|chap|ch|capitulos?|cap|cp|episodes?|episodios?|epis[oó]dio|eps?|vol(?:ume)?|v|seasons?|s|temporada|t|part(?:e)?|pages?|paginas?|pg|p|c|e|n|no)";
    const LONGA = "(?:chapters?|chap|ch|capitulos?|cap|episodes?|episodios?|epis[oó]dio|ep|vol(?:ume)?|seasons?|temporada|part(?:e)?)";
    const NUM = "\\d+(?:[.,_-]\\d+)?[a-z]?";
    const fimNumerado = new RegExp(`(^|[-_. ])(${PALAVRA}[-_. ]?)?${NUM}$`, "i");
    const segCapitulo = new RegExp(`^${LONGA}[-_. ]?\\d+([-_. ].*)?$`, "i");
    const soPalavra = new RegExp(`^(${PALAVRA}|viewer|read|reader|ler|leitor|view|online|all-pages|full|webtoon-viewer)$`, "i");
    const GENERICO = /^(manga|mangas|manhwa|manhua|comic|comics|series|serie|title|titles|webtoon|webtoons|obra|obras|read|ler|leitura|reader|online|book|books|novel|en|pt|pt-br|br|es|fr|de|it|chapter|chapters|capitulo|capitulos|episode|viewer)$/i;
    let partes;
    try { partes = decodeURIComponent(pathname || "").split("/"); } catch (e) { partes = (pathname || "").split("/"); }
    const segs = partes.map((s) => s.trim().toLowerCase().replace(/\.(html?|php|aspx?)$/, "")).filter(Boolean);
    let tirouNumero = false;
    for (let guarda = 0; guarda < 20 && segs.length; guarda++) {
      const ult = segs[segs.length - 1];
      if (segCapitulo.test(ult)) { segs.pop(); tirouNumero = true; continue; }
      if (soPalavra.test(ult)) { segs.pop(); continue; }
      const m = ult.match(fimNumerado);
      if (m) {
        // número puro (sem "chapter", "ep"...) só sai uma vez: pode ser o id da série
        if (!m[2] && tirouNumero) break;
        const resto = ult.slice(0, m.index).replace(/[-_. ]+$/, "");
        tirouNumero = true;
        if (resto) segs[segs.length - 1] = resto; else segs.pop();
        continue;
      }
      break;
    }
    if (!segs.length || segs.every((s) => GENERICO.test(s))) return "";
    return "/" + segs.join("/");
  }

  let codigoSerie = "", serieDe = "";
  async function serie() {
    const end = location.origin + location.pathname;
    if (serieDe !== end) {
      const cam = caminhoSerie(location.pathname);
      codigoSerie = cam ? await hash16("serie|" + location.origin + cam) : "";
      serieDe = end;
    }
    return codigoSerie;
  }

  // ---------- fila (mais perto da tela primeiro; pedido manual na frente) ----------
  function enfileirar(img, manual = false) {
    if (manual) {
      const f = estado.get(img)?.fase;
      if (f === "ok" || f === "fila" || f === "traduzindo") return;
      if (!urlDe(img)) return;
    } else if (!ativo || !ehCandidata(img)) return;
    estado.set(img, { ...(estado.get(img) || {}), fase: "fila", manual });
    fila.push(img);
    atualizarSelo();
    processar();
  }

  function proxima() {
    const m = fila.findIndex((img) => estado.get(img)?.manual);
    if (m >= 0) return fila.splice(m, 1)[0];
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
      while (fila.length) {
        const img = proxima();
        if (!img || !document.contains(img)) continue;
        const manual = !!estado.get(img)?.manual;
        if (!ativo && !manual) { estado.set(img, { fase: "nova" }); continue; }
        const url = urlDe(img);
        if (!url) { estado.set(img, { fase: "nova" }); continue; }
        estado.set(img, { ...(estado.get(img) || {}), fase: "traduzindo" });
        atualizarSelo();
        let res;
        try {
          res = await browser.runtime.sendMessage({
            tipo: "traduzir", url: await enderecoParaEnviar(img, url), capitulo: await capitulo(),
            serie: await serie(),
          });
        } catch (e) {
          res = { erro: "extensão atualizada: recarregue a página" };
        }
        if (!res || res.erro) {
          ultimoErro = res ? res.erro : "sem resposta da extensão: recarregue a página";
          estado.set(img, { fase: "erro", erro: ultimoErro, manual });
          if (manual) avisoImagem.erro(ultimoErro);
          atualizarSelo();
          continue;
        }
        estado.set(img, { fase: "ok", original: url, traduzida: res.dataUrl, manual });
        aplicar(img);
        if (manual) avisoImagem.pronto(img);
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
    const alvo = mostrandoOriginal || (!ativo && !e.manual) ? e.original : e.traduzida;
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
      if (img.__tmTrocando) return;
      procurarQuadrinho();
      if (!ativo) return;
      if (!trabalhando && !fila.length) atualizarSelo();
      const e = estado.get(img);
      if (!e || e.fase === "nova" || e.fase === "erro") {
        visao.unobserve(img); visao.observe(img); // reavalia agora que carregou
      }
    });
  }

  const mutacoes = new MutationObserver((ms) => {
    let novas = false;
    for (const m of ms) {
      if (m.type === "attributes" && m.target.tagName === "IMG") {
        const img = m.target;
        const e = estado.get(img);
        if (e && e.fase === "ok" && !img.__tmTrocando && img.src !== e.traduzida) {
          if (img.src === e.original || urlDe(img) === e.original) {
            // lazy-load do site recolocou a original: devolve a traduzida
            if ((ativo || e.manual) && !mostrandoOriginal) aplicar(img);
          } else {
            // o site trocou por OUTRA imagem: traduz de novo (se a página estiver ligada)
            estado.set(img, { fase: "nova" });
            if (ativo) { visao.unobserve(img); visao.observe(img); }
          }
        }
      }
      for (const n of m.addedNodes || []) {
        if (n.tagName === "IMG") { observar(n); novas = true; }
        else if (n.querySelectorAll) n.querySelectorAll("img").forEach((i) => { observar(i); novas = true; });
      }
    }
    if (novas) procurarQuadrinho();
  });

  let timerProcura = null;
  function procurarQuadrinho() {
    if (temQuadrinho || timerProcura) return;
    timerProcura = setTimeout(() => {
      timerProcura = null;
      temQuadrinho = Array.from(document.images).some(ehQuadrinho);
      if (temQuadrinho) atualizarSelo();
    }, 400);
  }

  // ---------- botão flutuante ----------
  // Desligado: círculo com balãozinho (toque = traduzir daqui pra baixo) + ×.
  // Ligado: anel que fica verde conforme as páginas ficam prontas; toque =
  // original/traduzida. Pronto → ✓ e fica bem apagadinho, mas continua ali.
  const NS = "http://www.w3.org/2000/svg";
  const R = 13, C = 2 * Math.PI * R;
  let selo, pilula, anel, fundoAnel, trilho, arco, check, icone, fechar, timerSumir = null;

  function paginasCapitulo() {
    let total = 0, ok = 0;
    for (const img of document.images) {
      const e = estado.get(img);
      if (e?.manual) continue;
      if (e?.fase === "ok") { total++; ok++; }
      else if (e?.fase === "fila" || e?.fase === "traduzindo" || ehCandidata(img)) total++;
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
      opacity: "0", pointerEvents: "none", WebkitTapHighlightColor: "transparent",
    });
    selo.addEventListener("click", (ev) => {
      ev.preventDefault(); ev.stopPropagation();
      if (!ativo) { ligar({ daquiPraBaixo: true }); return; }
      if (ultimoErro) { ultimoErro = ""; reavaliarTudo(); atualizarSelo(); return; } // toque no erro = tentar de novo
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

    anel = el("svg", { width: "40", height: "40", viewBox: "0 0 36 36" });
    anel.style.display = "block";
    fundoAnel = el("circle", { cx: "18", cy: "18", r: "17", fill: "rgba(20,20,24,.6)" });
    trilho = el("circle", { cx: "18", cy: "18", r: String(R), fill: "none",
      stroke: "rgba(255,255,255,.35)", "stroke-width": "3" });
    arco = el("circle", { cx: "18", cy: "18", r: String(R), fill: "none", stroke: "#2ecc71",
      "stroke-width": "3", "stroke-linecap": "round", "stroke-dasharray": String(C),
      "stroke-dashoffset": String(C), transform: "rotate(-90 18 18)" });
    arco.style.transition = "stroke-dashoffset .35s ease";
    check = el("path", { d: "M11.5 18.5 l4.2 4.2 l8.3 -9", fill: "none", stroke: "#2ecc71",
      "stroke-width": "3", "stroke-linecap": "round", "stroke-linejoin": "round" });
    check.style.opacity = "0";
    check.style.transition = "opacity .25s ease";
    // ícone "traduzir": balão de fala com A
    icone = el("g", {});
    icone.appendChild(el("path", { d: "M9 11.5 h18 a2 2 0 0 1 2 2 v8 a2 2 0 0 1 -2 2 h-9 l-4 3.5 v-3.5 h-5 a2 2 0 0 1 -2 -2 v-8 a2 2 0 0 1 2 -2 z",
      fill: "none", stroke: "#fff", "stroke-width": "1.8", "stroke-linejoin": "round" }));
    const letra = el("text", { x: "18", y: "21.3", "text-anchor": "middle", fill: "#fff",
      "font-size": "8.5", "font-weight": "700", "font-family": "system-ui, sans-serif" });
    letra.textContent = "A";
    icone.appendChild(letra);
    anel.append(fundoAnel, trilho, arco, check, icone);

    // × pequeno no canto (área de toque maior que o desenho)
    fechar = document.createElement("div");
    Object.assign(fechar.style, {
      position: "absolute", left: "-14px", top: "-14px", width: "28px", height: "28px",
      display: "flex", alignItems: "center", justifyContent: "center",
    });
    const xis = document.createElement("div");
    Object.assign(xis.style, {
      width: "16px", height: "16px", borderRadius: "50%", background: "rgba(20,20,24,.75)",
      color: "#fff", font: "700 12px/16px system-ui, sans-serif", textAlign: "center",
    });
    xis.textContent = "×";
    fechar.appendChild(xis);
    fechar.title = "Esconder neste site";
    fechar.addEventListener("click", async (ev) => {
      ev.preventDefault(); ev.stopPropagation();
      desligar();
      browser.runtime.sendMessage({ tipo: "sessao", acao: "desligar", host: HOST }).catch(() => {});
      const { bloqueados = [] } = await browser.storage.local.get({ bloqueados: [] });
      if (!bloqueados.includes(HOST)) await browser.storage.local.set({ bloqueados: bloqueados.concat(HOST) });
      // o storage.onChanged esconde o botão
    });

    selo.append(pilula, anel, fechar);
    document.documentElement.appendChild(selo);
  }

  function mostrar(opacidade) {
    clearTimeout(timerSumir); timerSumir = null;
    selo.style.opacity = String(opacidade);
    selo.style.pointerEvents = "auto";
  }

  function esconder() {
    if (!selo) return;
    clearTimeout(timerSumir); timerSumir = null;
    selo.style.opacity = "0";
    selo.style.pointerEvents = "none";
  }

  function apagarDepois(ms, opacidade) {
    if (timerSumir) return;
    timerSumir = setTimeout(() => { timerSumir = null; selo.style.opacity = String(opacidade); }, ms);
  }

  function modoPilula(texto, fundo) {
    anel.style.display = "none";
    pilula.style.display = "block";
    pilula.style.background = fundo;
    pilula.textContent = texto;
    mostrar(1);
  }

  function atualizarSelo() {
    if (!botaoPermitido || (!ativo && !temQuadrinho)) return esconder();
    criarSelo();
    if (ativo && ultimoErro) return modoPilula("⚠ " + ultimoErro + " · toque p/ tentar de novo", "rgba(150,30,30,.88)");
    if (ativo && mostrandoOriginal) return modoPilula("Original · toque p/ traduzir", "rgba(20,20,24,.78)");

    pilula.style.display = "none";
    anel.style.display = "block";
    if (!ativo) {                 // esperando você tocar
      icone.style.display = ""; trilho.style.display = "none"; arco.style.display = "none";
      check.style.opacity = "0";
      selo.title = "Traduzir daqui pra baixo";
      return mostrar(0.5);
    }
    icone.style.display = "none"; trilho.style.display = ""; arco.style.display = "";
    selo.title = "Toque para alternar original/traduzida";
    const { total, ok } = paginasCapitulo();
    const p = total ? Math.min(1, ok / total) : 1;
    arco.setAttribute("stroke-dashoffset", String(C * (1 - p)));
    const pend = fila.length + (trabalhando ? 1 : 0);
    if (p >= 1 && !pend) {
      check.style.opacity = "1";
      mostrar(0.5);
      apagarDepois(1800, 0.25);   // tudo pronto: ✓ e fica bem apagado (segue na tela)
    } else if (pend) {
      check.style.opacity = "0";
      mostrar(0.5);               // traduzindo: anel visível, discreto
    } else {
      check.style.opacity = "0";
      apagarDepois(1500, 0.25);   // em dia com a leitura
    }
  }

  // ---------- segurar numa imagem → "Traduzir imagem" ----------
  const avisoImagem = (() => {
    let caixa = null, alvo = null, timer = null, desde = 0;
    function criar() {
      if (caixa) return;
      caixa = document.createElement("div");
      Object.assign(caixa.style, {
        position: "fixed", zIndex: 2147483647, display: "none", alignItems: "center", gap: "2px",
        font: "600 14px/1 system-ui, sans-serif", color: "#fff", background: "rgba(20,20,24,.88)",
        borderRadius: "999px", boxShadow: "0 2px 10px rgba(0,0,0,.4)", userSelect: "none",
        WebkitTapHighlightColor: "transparent",
      });
      const bt = document.createElement("div");
      Object.assign(bt.style, { padding: "12px 14px", cursor: "pointer" });
      bt.textContent = "Traduzir imagem";
      bt.addEventListener("click", (ev) => {
        ev.preventDefault(); ev.stopPropagation();
        if (!alvo) return;
        texto("Traduzindo…");
        clearTimeout(timer); timer = null;
        enfileirar(alvo, true);
      });
      const x = document.createElement("div");
      Object.assign(x.style, { padding: "12px 14px 12px 6px", cursor: "pointer", opacity: ".75" });
      x.textContent = "×";
      x.addEventListener("click", (ev) => { ev.preventDefault(); ev.stopPropagation(); fechar(); });
      caixa.append(bt, x);
      caixa.__bt = bt;
      document.documentElement.appendChild(caixa);
    }
    function texto(t) { caixa.__bt.textContent = t; }
    function fechar() {
      clearTimeout(timer); timer = null;
      if (caixa) caixa.style.display = "none";
      alvo = null;
    }
    function abrir(img, x, y) {
      criar();
      alvo = img; desde = Date.now();
      texto(estado.get(img)?.fase === "ok" ? "Já traduzida ✓" : "Traduzir imagem");
      caixa.style.display = "flex";
      const w = caixa.offsetWidth || 180, h = caixa.offsetHeight || 40;
      caixa.style.left = Math.max(8, Math.min(window.innerWidth - w - 8, x - w / 2)) + "px";
      caixa.style.top = Math.max(8, Math.min(window.innerHeight - h - 8, y - h - 24)) + "px";
      clearTimeout(timer);
      timer = setTimeout(fechar, 5000);
    }
    function aberto(img) { return caixa && caixa.style.display !== "none" && alvo === img; }
    function pronto(img) {
      if (alvo !== img) return;
      texto("Pronto ✓");
      timer = setTimeout(fechar, 1200);
    }
    function erro(msg) {
      if (!caixa || !alvo) return;
      texto("⚠ " + msg);
      timer = setTimeout(fechar, 4000);
    }
    window.addEventListener("scroll", () => {
      const f = alvo && estado.get(alvo)?.fase;
      if (alvo && Date.now() - desde > 600 && f !== "fila" && f !== "traduzindo") fechar();
    }, { passive: true });
    return { abrir, aberto, pronto, erro, fechar };
  })();

  function imagemEm(ev) {
    if (ev.target && ev.target.tagName === "IMG") return ev.target;
    // sites que cobrem a imagem com uma camada transparente
    const pts = document.elementsFromPoint ? document.elementsFromPoint(ev.clientX, ev.clientY) : [];
    return pts.find((n) => n.tagName === "IMG") || null;
  }

  const toque = window.matchMedia && window.matchMedia("(pointer: coarse)").matches;
  document.addEventListener("contextmenu", (ev) => {
    if (!toque || !botaoPermitido) return;
    const img = imagemEm(ev);
    if (!img) return;
    const r = img.getBoundingClientRect();
    if (r.width < 120 || r.height < 80 || !urlDe(img)) return;
    if (avisoImagem.aberto(img)) { avisoImagem.fechar(); return; } // 2º toque longo: menu normal
    ev.preventDefault();
    avisoImagem.abrir(img, ev.clientX, ev.clientY);
  }, true);

  // ---------- ligar/desligar ----------
  let observando = false;
  function comecarObservar() {
    if (observando) return;
    observando = true;
    document.querySelectorAll("img").forEach(observar);
    mutacoes.observe(document.documentElement, {
      childList: true, subtree: true, attributes: true, attributeFilter: ["src", "srcset"],
    });
  }

  function reavaliarTudo() {
    for (const img of document.images) {
      if (estado.get(img)?.fase === "erro") estado.set(img, { fase: "nova" });
      visao.unobserve(img); visao.observe(img);
    }
  }

  function ligar({ daquiPraBaixo = false } = {}) {
    if (ativo) return;
    ativo = true;
    mostrandoOriginal = false;
    ultimoErro = "";
    browser.runtime.sendMessage({ tipo: "sessao", acao: "ligar", host: HOST }).catch(() => {});
    if (daquiPraBaixo) {
      // o que já ficou pra trás (acima da tela) não é traduzido
      for (const img of document.images) {
        const e = estado.get(img);
        if (e && e.fase === "ok") continue;
        if (img.getBoundingClientRect().bottom < 0 && ehQuadrinho(img)) estado.set(img, { fase: "pulada" });
      }
    }
    comecarObservar();
    reavaliarTudo();
    aplicarTodas();
    atualizarSelo();
  }

  function desligar() {
    ativo = false;
    fila = fila.filter((img) => {
      if (estado.get(img)?.manual) return true;
      estado.set(img, { fase: "nova" });
      return false;
    });
    aplicarTodas(); // volta às originais (as traduzidas uma a uma continuam)
    atualizarSelo();
  }

  async function lerConfig() {
    const c = await browser.storage.local.get({ botao: true, bloqueados: [] });
    botaoPermitido = !!c.botao && !bloqueado(c.bloqueados);
    if (!botaoPermitido) {
      if (ativo) desligar();
      avisoImagem.fechar();
      return esconder();
    }
    comecarObservar();
    procurarQuadrinho();
    // já ligou neste site nesta sessão do Firefox? (próximo capítulo) → liga sozinho
    let ligadoNaSessao = false;
    try { ligadoNaSessao = await browser.runtime.sendMessage({ tipo: "sessao", acao: "ver", host: HOST }); } catch (e) {}
    if (ligadoNaSessao && !ativo) ligar({ daquiPraBaixo: true });
    atualizarSelo();
  }

  browser.storage.onChanged.addListener((mud) => {
    if (mud.botao || mud.bloqueados) lerConfig();
    if (mud.idioma) {
      // idioma mudou: retraduz o que estava traduzido
      for (const img of document.images) {
        const e = estado.get(img);
        if (e && e.fase === "ok") {
          img.__tmTrocando = true; img.src = e.original; img.__tmTrocando = false;
          estado.set(img, { fase: "nova" });
          if (e.manual) enfileirar(img, true);
        }
      }
      if (ativo) reavaliarTudo();
    }
  });

  lerConfig();
})();
