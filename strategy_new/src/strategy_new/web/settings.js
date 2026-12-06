(() => {
  const el = id => document.getElementById(id);
  const dialog = el("settingsDialog");
  const status = el("settingsStatus");
  let profile;
  function showFields() {
    const mode = el("provider").value;
    const keyed = mode === "openai" || mode === "claude";
    el("providerKey").value = "";
    el("keyField").hidden = !keyed;
    el("endpointField").hidden = mode !== "mcp";
    el("removeKey").hidden = !(keyed && profile?.configured[mode]);
    el("profileHint").textContent = keyed
      ? (profile?.configured[mode] ? "Има записан ключ. Въведи нов за подмяна." : "Въведи ключ за този доставчик.")
      : mode === "manual" ? "Избираш консултации и възлагаш анализа в чата." : "Запази адреса за HTTP връзка към MCP сървър.";
  }
  async function open(help) {
    status.textContent = "";
    el("providerForm").hidden = true;
    el("commandHelp").hidden = !help;
    el("dialogTitle").textContent = help ? "Команди за AI" : "Настройки за AI";
    dialog.showModal();
    if (help) return;
    try {
      profile = await api("/api/settings");
      el("provider").value = profile.mode;
      el("endpoint").value = profile.endpoint;
      showFields();
      el("providerForm").hidden = false;
    } catch (error) { status.textContent = error.message; }
  }
  async function save(remove) {
    const mode = el("provider").value;
    status.textContent = "Записвам…";
    try {
      profile = await api("/api/settings", {method:"POST", body:JSON.stringify({
        mode, remove, key:el("providerKey").value, endpoint:el("endpoint").value
      })});
      el("provider").value = profile.mode;
      showFields();
      status.textContent = "Профилът е запазен.";
    } catch (error) { status.textContent = error.message; }
  }
  el("provider").addEventListener("change", showFields);
  el("providerForm").onsubmit = event => { event.preventDefault(); save(false); };
  el("removeKey").onclick = () => save(true);
  el("aiSettings").onclick = () => open(false);
  el("aiHelp").onclick = () => open(true);
  el("closeDialog").onclick = () => dialog.close();
  dialog.onclose = () => { el("providerKey").value = ""; };
  for (const command of [
    "Покажи маркираните консултации и какви документи и коментари са налични за всяка.",
    "Оцени маркираните консултации по локалните данни, запиши резултатите в таблата и върни файловете.",
    "Изчисли бързия индекс по заглавие и описание за новите и променените консултации.",
    "Провери последната синхронизация и посочи кои файлове или коментари трябва да заредя."
  ]) {
    const row = document.createElement("p");
    row.append(command, " ");
    const button = document.createElement("button");
    button.className = "button quiet";
    button.textContent = "Копирай";
    button.onclick = async () => {
      try { await navigator.clipboard.writeText(command); status.textContent = "Командата е копирана."; }
      catch { status.textContent = "Избери текста на командата и го копирай."; }
    };
    row.append(button);
    el("commandList").append(row);
  }
})();
