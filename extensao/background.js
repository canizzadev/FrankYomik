// Fala com o servidor do Mac. Fica no background porque a página (https)
// não pode chamar um endereço http; a extensão pode.
// Mesmo arquivo no Firefox (página de fundo, MV2) e no Chrome (service worker, MV3).

globalThis.browser ??= globalThis.chrome; // Chrome: mesma API (com promessas no MV3)

const PADRAO = {
  servidor: "",  // ex.: http://IP-DO-MAC-NO-TAILSCALE:8765 (configurado no menu)
  token: "",
  idioma: "pt-BR",
  botao: true,       // botão flutuante nos sites (desligado = extensão quieta)
  bloqueados: [],    // sites onde o botão não aparece (escolhidos por você, ficam só no celular)
};

// Memória da sessão do navegador (nunca vai pro disco; fechou, esquece):
// - "sessao": sites onde você ligou a tradução → o próximo capítulo já abre traduzindo;
// - "siteAberto": site da aba na tela, p/ o menu oferecer "Excluir este site".
// storage.session fica só na memória e sobrevive ao service worker do Chrome
// "dormir"; sem ele (navegador antigo), usa variáveis comuns.
const memoria = browser.storage && browser.storage.session;
const _local = { sessao: [], siteAberto: null };
async function lerMem(chave) {
  if (!memoria) return _local[chave];
  const o = await memoria.get({ [chave]: _local[chave] });
  return o[chave];
}
async function gravarMem(chave, valor) {
  if (!memoria) { _local[chave] = valor; return; }
  await memoria.set({ [chave]: valor });
}
async function mexerSessao(acao, host) {
  let lista = await lerMem("sessao");
  if (acao === "ligar" && !lista.includes(host)) lista = lista.concat(host).slice(-50);
  if (acao === "desligar") lista = lista.filter((h) => h !== host);
  if (acao !== "ver") await gravarMem("sessao", lista);
  return lista.includes(host);
}

async function config() {
  const c = await browser.storage.local.get(PADRAO);
  return { ...PADRAO, ...c };
}

async function baixar(url) {
  const r = await fetch(url, { credentials: "include" });
  if (!r.ok) throw new Error(`imagem HTTP ${r.status}`);
  return await r.arrayBuffer();
}

async function traduzir({ url, capitulo, serie }) {
  const c = await config();
  if (!c.servidor) throw new Error("configure o endereço do servidor no menu da extensão");
  if (!c.token) throw new Error("configure a senha (token) no menu da extensão");
  const bytes = await baixar(url);
  // só códigos (hash) do capítulo e da série; o endereço do site nunca sai daqui
  const q = new URLSearchParams({ idioma: c.idioma, capitulo: capitulo || "", serie: serie || "" });
  const r = await fetch(`${c.servidor.replace(/\/$/, "")}/traduzir?${q}`, {
    method: "POST",
    headers: { "X-Token": c.token, "Content-Type": "application/octet-stream" },
    body: bytes,
  });
  if (r.status === 401) throw new Error("senha (token) errada");
  if (!r.ok) throw new Error(`servidor HTTP ${r.status}`);
  // devolve como texto (data: URL): passa entre as partes da extensão sem problema
  // no Android; feito sem FileReader porque o service worker do Chrome não tem
  const tipo = r.headers.get("Content-Type") || "image/webp";
  const dataUrl = `data:${tipo};base64,${base64(await r.arrayBuffer())}`;
  return {
    dataUrl,
    cache: r.headers.get("X-Cache"),
    tempo: r.headers.get("X-Tempo"),
    textos: r.headers.get("X-Textos"),
  };
}

function base64(buf) {
  const b = new Uint8Array(buf);
  let s = "";
  for (let i = 0; i < b.length; i += 0x8000) s += String.fromCharCode.apply(null, b.subarray(i, i + 0x8000));
  return btoa(s);
}

async function saude() {
  const c = await config();
  if (!c.servidor) throw new Error("preencha o endereço do servidor");
  const r = await fetch(`${c.servidor.replace(/\/$/, "")}/saude`, {
    cache: "no-store", headers: { "X-Token": c.token || "-" },
  });
  return await r.json();
}

// responde por sendResponse + "return true": funciona no Firefox e no Chrome
// (o Chrome não aceita devolver uma Promise direto do ouvinte)
async function atender(msg) {
  if (msg.tipo === "traduzir") return traduzir(msg).catch((e) => ({ erro: String(e.message || e) }));
  if (msg.tipo === "sessao") return mexerSessao(msg.acao, msg.host);
  if (msg.tipo === "aberto") {
    await gravarMem("siteAberto", { host: String(msg.host || ""), padrao: !!msg.padrao });
    return true;
  }
  if (msg.tipo === "qualSite") return lerMem("siteAberto");
  if (msg.tipo === "saude") return saude().catch((e) => ({ ok: false, erro: String(e.message || e) }));
  return undefined;
}

browser.runtime.onMessage.addListener((msg, _remetente, responder) => {
  atender(msg).then(responder, (e) => responder({ erro: String(e && e.message || e) }));
  return true;
});

// limpa chaves de versões antigas ("sites" da 0.1.x, "ligado" da 0.2.x)
browser.storage.local.remove(["sites", "ligado"]);
