// Fala com o servidor do Mac. Fica no background porque a página (https)
// não pode chamar um endereço http; a extensão pode.

const PADRAO = {
  servidor: "",  // ex.: http://IP-DO-MAC-NO-TAILSCALE:8765 (configurado no menu)
  token: "",
  idioma: "pt-BR",
  botao: true,       // botão flutuante nos sites (desligado = extensão quieta)
  bloqueados: [],    // sites onde o botão não aparece (escolhidos por você, ficam só no celular)
};

// Sites onde você ligou a tradução NESTA sessão do Firefox: só na memória,
// nunca vai pro disco. Fechou o Firefox, esquece. Serve p/ o próximo capítulo
// do mesmo site já abrir traduzindo.
const sessao = new Set();

// Site da aba que está na tela agora (só o nome, só na memória): o menu da
// extensão usa p/ oferecer "Excluir este site". Some ao fechar o Firefox.
let siteAberto = null;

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
  // devolve como texto (data: URL): passa entre as partes da extensão sem problema no Android
  const blob = await r.blob();
  const dataUrl = await new Promise((ok, erro) => {
    const fr = new FileReader();
    fr.onload = () => ok(fr.result);
    fr.onerror = () => erro(new Error("falha ao ler resposta"));
    fr.readAsDataURL(blob);
  });
  return {
    dataUrl,
    cache: r.headers.get("X-Cache"),
    tempo: r.headers.get("X-Tempo"),
    textos: r.headers.get("X-Textos"),
  };
}

async function saude() {
  const c = await config();
  if (!c.servidor) throw new Error("preencha o endereço do servidor");
  const r = await fetch(`${c.servidor.replace(/\/$/, "")}/saude`, {
    cache: "no-store", headers: { "X-Token": c.token || "-" },
  });
  return await r.json();
}

browser.runtime.onMessage.addListener((msg) => {
  if (msg.tipo === "traduzir") {
    return traduzir(msg).catch((e) => ({ erro: String(e.message || e) }));
  }
  if (msg.tipo === "sessao") {
    if (msg.acao === "ligar") sessao.add(msg.host);
    if (msg.acao === "desligar") sessao.delete(msg.host);
    return Promise.resolve(sessao.has(msg.host));
  }
  if (msg.tipo === "aberto") {
    siteAberto = { host: String(msg.host || ""), padrao: !!msg.padrao };
    return Promise.resolve(true);
  }
  if (msg.tipo === "qualSite") return Promise.resolve(siteAberto);
  if (msg.tipo === "saude") {
    return saude().catch((e) => ({ ok: false, erro: String(e.message || e) }));
  }
});

// limpa chaves de versões antigas ("sites" da 0.1.x, "ligado" da 0.2.x)
browser.storage.local.remove(["sites", "ligado"]);
