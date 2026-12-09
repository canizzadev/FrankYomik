globalThis.browser ??= globalThis.chrome; // Chrome: mesma API (com promessas no MV3)
const $ = (id) => document.getElementById(id);
const PADRAO = { servidor: "", token: "", idioma: "pt-BR", botao: true, bloqueados: [] };

function status(txt, classe = "") {
  $("status").textContent = txt;
  $("status").className = classe;
}

function lerBloqueados() {
  const vistos = new Set();
  return $("bloqueados").value.split(/[\s,]+/)
    .map((s) => s.trim().toLowerCase().replace(/^https?:\/\//, "").replace(/^www\./, "").replace(/\/.*$/, ""))
    .filter((s) => s && !vistos.has(s) && vistos.add(s));
}

function pintarBotao(ligado) {
  $("alternar").textContent = ligado ? "Ligado" : "Desligado";
  $("alternar").className = ligado ? "on" : "off";
}

async function iniciar() {
  const c = { ...PADRAO, ...(await browser.storage.local.get(PADRAO)) };
  $("idioma").value = c.idioma;
  $("servidor").value = c.servidor;
  $("token").value = c.token;
  $("bloqueados").value = (c.bloqueados || []).join("\n");
  pintarBotao(c.botao);
}

$("alternar").addEventListener("click", async () => {
  const { botao = true } = await browser.storage.local.get({ botao: true });
  await browser.storage.local.set({ botao: !botao });
  pintarBotao(!botao);
});

$("idioma").addEventListener("change", () => browser.storage.local.set({ idioma: $("idioma").value }));

$("salvar").addEventListener("click", async () => {
  await browser.storage.local.set({
    servidor: $("servidor").value.trim(),
    token: $("token").value.replace(/\s+/g, ""),
    idioma: $("idioma").value,
    bloqueados: lerBloqueados(),
  });
  $("bloqueados").value = lerBloqueados().join("\n");
  status("Salvo.", "ok");
});

$("testar").addEventListener("click", async () => {
  await browser.storage.local.set({ servidor: $("servidor").value.trim(), token: $("token").value.replace(/\s+/g, "") });
  status("Testando…");
  const r = await browser.runtime.sendMessage({ tipo: "saude" });
  if (r && r.ok && r.token_ok === false) status("Servidor ok, mas a SENHA está errada.", "erro");
  else if (r && r.ok) status(`Conectado ✓ senha certa (servidor ${r.versao}, fila ${r.fila})`, "ok");
  else if (r && r.versao) status("Servidor ligado, mas ainda carregando os modelos…");
  else status(`Sem conexão: ${r?.erro || "servidor desligado?"} — o Mac está ligado e no Tailscale?`, "erro");
});

// ---------- "Este site": excluir / incluir de novo ----------
let siteAtual = null;

async function mostrarEsteSite() {
  let info = null;
  try { info = await browser.runtime.sendMessage({ tipo: "qualSite" }); } catch (e) {}
  if (!info || !info.host) return;
  siteAtual = info.host;
  const { bloqueados = [] } = await browser.storage.local.get({ bloqueados: [] });
  const naLista = bloqueados.includes(siteAtual);
  $("nomeSite").textContent = siteAtual;
  $("esteSite").style.display = "block";
  const bt = $("excluirSite");
  if (info.padrao) {
    $("situacaoSite").textContent = "Já fica de fora por padrão (buscador, vídeo ou rede social).";
    bt.style.display = "none";
  } else if (naLista) {
    $("situacaoSite").textContent = "Excluído: a chave não aparece aqui.";
    bt.textContent = "Incluir de novo na tradução automática";
    bt.className = "incluir";
    bt.style.display = "";
  } else {
    $("situacaoSite").textContent = "A chave aparece aqui quando a página tem quadrinho.";
    bt.textContent = "Excluir este site da tradução automática";
    bt.className = "";
    bt.style.display = "";
  }
}

function abrirModal() {
  $("detalheModal").textContent = `${siteAtual} vai para a lista de sites excluídos. Dá para desfazer aqui no menu.`;
  $("modal").style.display = "flex";
  $("cancelar").focus();
}
function fecharModal() { $("modal").style.display = "none"; }

$("excluirSite").addEventListener("click", async () => {
  if (!siteAtual) return;
  const { bloqueados = [] } = await browser.storage.local.get({ bloqueados: [] });
  if (bloqueados.includes(siteAtual)) {
    // incluir de novo não gasta nada: sem confirmação
    const nova = bloqueados.filter((s) => s !== siteAtual);
    await browser.storage.local.set({ bloqueados: nova });
    $("bloqueados").value = nova.join("\n");
    status(`${siteAtual} incluído de novo.`, "ok");
    return mostrarEsteSite();
  }
  abrirModal();
});
$("cancelar").addEventListener("click", fecharModal);
$("modal").addEventListener("click", (ev) => { if (ev.target === $("modal")) fecharModal(); });
$("confirmar").addEventListener("click", async () => {
  fecharModal();
  const { bloqueados = [] } = await browser.storage.local.get({ bloqueados: [] });
  if (!bloqueados.includes(siteAtual)) {
    const nova = bloqueados.concat(siteAtual);
    await browser.storage.local.set({ bloqueados: nova });
    $("bloqueados").value = nova.join("\n");
  }
  status(`${siteAtual} removido da tradução automática.`, "ok");
  mostrarEsteSite();
});

iniciar();
mostrarEsteSite();
