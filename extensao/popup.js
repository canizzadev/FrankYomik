const $ = (id) => document.getElementById(id);
const PADRAO = { servidor: "", token: "", idioma: "pt-BR", ligado: false };

function status(txt, classe = "") {
  $("status").textContent = txt;
  $("status").className = classe;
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
  pintarBotao(c.ligado);
}

$("alternar").addEventListener("click", async () => {
  const { ligado = false } = await browser.storage.local.get({ ligado: false });
  await browser.storage.local.set({ ligado: !ligado });
  pintarBotao(!ligado);
});

$("idioma").addEventListener("change", () => browser.storage.local.set({ idioma: $("idioma").value }));

$("salvar").addEventListener("click", async () => {
  await browser.storage.local.set({
    servidor: $("servidor").value.trim(),
    token: $("token").value.replace(/\s+/g, ""),
    idioma: $("idioma").value,
  });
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

iniciar();
