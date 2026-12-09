globalThis.browser ??= globalThis.chrome; // Chrome: mesma API (com promessas no MV3)
// Tradutor de Manhwa — script da página.
//
// Tudo começa DESLIGADO. Em página com quadrinho (imagens altas) aparece uma
// chave liga/desliga discreta no canto:
//   • arrastar a bolinha p/ a direita → traduz a partir da página atual pra
//     baixo (e oferece traduzir o que já passou); toque solto não liga;
//   • ligada, toque → alterna original/traduzida; arrastar de volta → desliga;
//   • × → só esconde a chave nesta página (excluir o site: menu da extensão).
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
      // a imagem que está na tela (mesmo com o começo já lá em cima) vem primeiro;
      // depois as de baixo, pela distância; as que já ficaram pra trás por último
      const r = img.getBoundingClientRect();
      const dist = r.bottom <= 0 ? 1e9 + Math.abs(r.bottom) : Math.max(0, r.top);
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

  // ---------- chave liga/desliga (estilo iPhone) ----------
  // Desligada: trilho cinza, bolinha branca à esquerda (opacidade .5).
  // Liga só ARRASTANDO a bolinha p/ a direita (toque solto não liga: evita
  // gastar tradução sem querer). Ligada: verde e bem apagada (.25); a bolinha
  // mostra o progresso do capítulo e ✓ quando termina. Toque com ela ligada =
  // alterna original/traduzida. Arrastar de volta = desliga. × = esconde a
  // chave nesta página (a tradução segue como estava). Borda verde em volta da
  // chave = progresso do capítulo; enquanto traduz, ela fica um pouco mais visível.
  const NS = "http://www.w3.org/2000/svg";
  const LARG = 54, ALT = 32, BOLA = 26, CURSO = LARG - BOLA - 6;
  const OPAC_DESLIGADA = 0.5, OPAC_LIGADA = 0.25, OPAC_TRADUZINDO = 0.45;
  const VERDE = "#34c759";
  let selo, pilula, linha, trilho, bola, borda, bordaFundo, check, fechar, timerPilula = null;
  let escondidaNaPagina = false;
  let acaoPilula = null; // o que um toque na pílula faz
  let pilulaFixa = false; // erro / modo original: fica até resolver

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

  function posicionarBola(x, animar) {
    bola.style.transition = animar ? "transform .25s cubic-bezier(.3,.7,.4,1)" : "none";
    bola.style.transform = `translateX(${x}px)`;
  }

  function pintarChave(animar = true) {
    trilho.style.background = ativo ? "#34c759" : "rgba(120,120,128,.75)";
    posicionarBola(ativo ? CURSO : 0, animar);
  }

  function criarSelo() {
    if (selo) return;
    selo = document.createElement("div");
    Object.assign(selo.style, {
      position: "fixed", left: "14px", bottom: "18px", zIndex: 2147483647,
      display: "flex", flexDirection: "column", alignItems: "flex-start", gap: "10px",
      userSelect: "none", WebkitUserSelect: "none", transition: "opacity .4s ease",
      opacity: "0", pointerEvents: "none", WebkitTapHighlightColor: "transparent",
    });

    pilula = document.createElement("div");
    Object.assign(pilula.style, {
      font: "600 13px/1.25 system-ui, sans-serif", color: "#fff", padding: "9px 13px",
      borderRadius: "999px", boxShadow: "0 2px 8px rgba(0,0,0,.35)", display: "none",
      background: "rgba(20,20,24,.85)", maxWidth: "72vw", cursor: "pointer",
    });
    pilula.addEventListener("click", (ev) => {
      ev.preventDefault(); ev.stopPropagation();
      const f = acaoPilula; esconderPilula();
      if (f) f();
    });

    linha = document.createElement("div");
    linha.style.position = "relative";

    trilho = document.createElement("div");
    Object.assign(trilho.style, {
      position: "relative", width: LARG + "px", height: ALT + "px", borderRadius: "999px",
      boxShadow: "inset 0 0 0 1px rgba(0,0,0,.12)", transition: "background .25s ease",
      touchAction: "none", cursor: "pointer",
    });
    bola = document.createElement("div");
    Object.assign(bola.style, {
      position: "absolute", left: "3px", top: (ALT - BOLA) / 2 + "px", width: BOLA + "px",
      height: BOLA + "px", borderRadius: "50%", background: "#fff",
      boxShadow: "0 2px 5px rgba(0,0,0,.3)", display: "flex", alignItems: "center",
      justifyContent: "center",
    });
    // ✓ dentro da bolinha quando o capítulo termina
    const svg = el("svg", { width: "22", height: "22", viewBox: "0 0 22 22" });
    check = el("path", { d: "M6.8 11.4 l2.9 2.9 l5.6 -6.1", fill: "none", stroke: VERDE,
      "stroke-width": "2.5", "stroke-linecap": "round", "stroke-linejoin": "round" });
    check.style.transition = "opacity .25s ease";
    check.style.opacity = "0";
    svg.append(check);
    bola.appendChild(svg);
    trilho.appendChild(bola);

    // borda de progresso em volta da chave inteira (cresce conforme as páginas ficam prontas)
    const M = 5, W = LARG + 2 * M, H = ALT + 2 * M;
    const contorno = el("svg", { width: String(W), height: String(H), viewBox: `0 0 ${W} ${H}` });
    Object.assign(contorno.style, { position: "absolute", left: -M + "px", top: -M + "px",
      pointerEvents: "none", overflow: "visible" });
    const ret = { x: "1.5", y: "1.5", width: String(W - 3), height: String(H - 3), rx: String((H - 3) / 2),
      fill: "none", "stroke-width": "2.5", pathLength: "100" };
    bordaFundo = el("rect", { ...ret, stroke: "rgba(52,199,89,.25)" });
    borda = el("rect", { ...ret, stroke: VERDE, "stroke-linecap": "round",
      "stroke-dasharray": "100 100", "stroke-dashoffset": "100" });
    borda.style.transition = "stroke-dashoffset .4s ease, opacity .25s ease";
    contorno.append(bordaFundo, borda);

    // arrastar: só muda o estado se a bolinha passar do meio do caminho
    let inicioX = null, base = 0, arrastando = false;
    trilho.addEventListener("pointerdown", (ev) => {
      ev.preventDefault(); ev.stopPropagation();
      inicioX = ev.clientX; base = ativo ? CURSO : 0; arrastando = false;
      try { trilho.setPointerCapture(ev.pointerId); } catch (e) {}
      mostrar();
    });
    trilho.addEventListener("pointermove", (ev) => {
      if (inicioX === null) return;
      const dx = ev.clientX - inicioX;
      if (!arrastando && Math.abs(dx) < 6) return;
      arrastando = true;
      posicionarBola(Math.max(0, Math.min(CURSO, base + dx)), false);
    });
    const soltar = (ev) => {
      if (inicioX === null) return;
      const dx = ev.clientX - inicioX;
      inicioX = null;
      if (!arrastando) { tocar(); return; }
      const pos = Math.max(0, Math.min(CURSO, base + dx));
      const querLigada = pos > CURSO / 2;
      if (querLigada && !ativo) ligar({ daquiPraBaixo: true });
      else if (!querLigada && ativo) {
        desligar();
        // desligou de propósito: o próximo capítulo não liga sozinho
        browser.runtime.sendMessage({ tipo: "sessao", acao: "desligar", host: HOST }).catch(() => {});
      }
      pintarChave();
      atualizarSelo();
    };
    trilho.addEventListener("pointerup", soltar);
    trilho.addEventListener("pointercancel", () => { inicioX = null; pintarChave(); });
    trilho.addEventListener("click", (ev) => { ev.preventDefault(); ev.stopPropagation(); });

    // × pequeno no canto (área de toque maior que o desenho)
    fechar = document.createElement("div");
    Object.assign(fechar.style, {
      position: "absolute", right: "-18px", top: "-18px", width: "28px", height: "28px",
      display: "flex", alignItems: "center", justifyContent: "center", cursor: "pointer",
    });
    const xis = document.createElement("div");
    Object.assign(xis.style, {
      width: "16px", height: "16px", borderRadius: "50%", background: "rgba(20,20,24,.75)",
      color: "#fff", font: "700 12px/16px system-ui, sans-serif", textAlign: "center",
    });
    xis.textContent = "×";
    fechar.appendChild(xis);
    fechar.title = "Esconder a chave nesta página";
    fechar.addEventListener("pointerdown", (ev) => ev.stopPropagation());
    fechar.addEventListener("click", (ev) => {
      ev.preventDefault(); ev.stopPropagation();
      // só esconde a chave (a tradução continua como estava). Excluir o site é
      // no menu da extensão, com confirmação — nunca por um toque sem querer.
      escondidaNaPagina = true;
      linha.style.display = "none";
      mostrarPilula("Chave escondida nesta página. Para excluir o site: menu da extensão.", null, 3500);
    });

    linha.append(contorno, trilho, fechar);
    selo.append(pilula, linha);
    document.documentElement.appendChild(selo);
    pintarChave(false);
  }

  // toque (sem arrastar)
  function tocar() {
    if (!ativo) {
      // não liga: só ensina o gesto, com um empurrãozinho na bolinha
      posicionarBola(8, true);
      setTimeout(() => pintarChave(), 180);
      return mostrarPilula("Arraste a bolinha → para traduzir", null, 2200);
    }
    if (ultimoErro) { ultimoErro = ""; reavaliarTudo(); return atualizarSelo(); }
    mostrandoOriginal = !mostrandoOriginal;
    aplicarTodas();
    atualizarSelo();
  }

  function mostrarPilula(texto, acao, ms, fundo = "rgba(20,20,24,.85)", fixa = false) {
    criarSelo();
    clearTimeout(timerPilula); timerPilula = null;
    pilula.textContent = texto;
    pilula.style.background = fundo;
    pilula.style.display = "block";
    acaoPilula = acao;
    pilulaFixa = fixa;
    selo.style.opacity = "1";
    selo.style.pointerEvents = "auto";
    if (ms) timerPilula = setTimeout(() => { esconderPilula(); atualizarSelo(); }, ms);
  }

  function esconderPilula() {
    clearTimeout(timerPilula); timerPilula = null;
    if (pilula) pilula.style.display = "none";
    acaoPilula = null; pilulaFixa = false;
  }

  function mostrar(traduzindo = false) {
    selo.style.pointerEvents = "auto";
    selo.style.opacity = String(!ativo ? OPAC_DESLIGADA : traduzindo ? OPAC_TRADUZINDO : OPAC_LIGADA);
  }

  function esconder() {
    if (!selo) return;
    esconderPilula();
    selo.style.opacity = "0";
    selo.style.pointerEvents = "none";
  }

  // ligou no meio do capítulo: oferece traduzir também o que já passou
  function oferecerAnteriores() {
    const puladas = Array.from(document.images).filter((i) => estado.get(i)?.fase === "pulada");
    if (!puladas.length) return;
    mostrarPilula(`↑ Traduzir também o que já passou (${puladas.length})`, () => {
      for (const img of puladas) {
        if (estado.get(img)?.fase !== "pulada") continue;
        estado.set(img, { fase: "nova" });
        enfileirar(img);
      }
      atualizarSelo();
    }, 6000);
  }

  function atualizarSelo() {
    if (!botaoPermitido || (!ativo && !temQuadrinho)) return esconder();
    criarSelo();
    pintarChave();
    if (ativo && ultimoErro) {
      mostrarPilula("⚠ " + ultimoErro + " · toque p/ tentar de novo", () => {
        ultimoErro = ""; reavaliarTudo(); atualizarSelo();
      }, 0, "rgba(150,30,30,.9)", true);
      return;
    }
    if (ativo && mostrandoOriginal) {
      mostrarPilula("Original · toque p/ traduzir", () => {
        mostrandoOriginal = false; aplicarTodas(); atualizarSelo();
      }, 0, "rgba(20,20,24,.85)", true);
      return;
    }
    if (pilulaFixa) esconderPilula();       // erro/original resolvido
    if (pilula.style.display !== "none") return; // aviso temporário na tela: deixa terminar
    if (escondidaNaPagina) return esconder();
    if (!ativo) {
      mostrar();
      borda.style.opacity = "0"; bordaFundo.style.opacity = "0"; check.style.opacity = "0";
      trilho.title = "Arraste para traduzir daqui pra baixo";
      return;
    }
    trilho.title = "Toque: original/traduzida · arraste p/ desligar";
    const { total, ok } = paginasCapitulo();
    const p = total ? Math.min(1, ok / total) : 1;
    const pend = fila.length + (trabalhando ? 1 : 0);
    const pronto = p >= 1 && !pend;
    borda.setAttribute("stroke-dashoffset", String(100 * (1 - p)));
    borda.style.opacity = "1"; bordaFundo.style.opacity = "1";
    check.style.opacity = pronto ? "1" : "0";
    mostrar(!pronto && pend > 0);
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
    if (daquiPraBaixo) oferecerAnteriores();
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

  function avisarAberto() {
    if (document.visibilityState !== "visible") return;
    browser.runtime.sendMessage({ tipo: "aberto", host: HOST, padrao: bloqueado([]) }).catch(() => {});
  }
  document.addEventListener("visibilitychange", avisarAberto);
  window.addEventListener("focus", avisarAberto);
  avisarAberto();

  lerConfig();
})();
