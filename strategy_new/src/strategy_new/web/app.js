const $ = (selector) => document.querySelector(selector);
const state = { items: [], selectedId: null, detail: null, runTimer: null, analysisTimer: null, searchTimer: null, syncMode: "range", logConsultationId: "", logReturnId: "", logSelectedId: null, logText: "" };

const civicPillars = {
  quality: { label: "Качество на предложението", criteria: {problem:"Проблем и базова ситуация",objectives:"Цели и измеримост",alternatives:"Алтернативи и сравнение",impacts:"Ползи, разходи и разпределение",implementation:"Изпълнение, мониторинг и съгласуваност"} },
  participation: { label: "Гражданско участие", criteria: {access:"Достъп, информация и срок",inclusion:"Обхват на засегнатите групи",contributions:"Конкретност и аргументи на становищата",feedback:"Отговор и проследимост на предложенията"} },
};
const riskTypes = {legal:"Правен риск",implementation:"Изпълнение и капацитет",financial:"Финансово въздействие",rights:"Права и неравенства",transparency:"Прозрачност и участие"};

function renderCivic(item) {
  const saved = item.civic_index?.content || {};
  const comments = item.comments || [];
  const authors = new Set(comments.map(c => c.author_url).filter(Boolean)).size;
  const formatScore = (n) => n == null ? "—" : Number(n).toLocaleString("bg-BG");
  const headline = [["Граждански индекс",saved.overall], ...Object.entries(civicPillars).map(([id,p]) => [p.label,saved.pillars?.[id]?.score])];
  const cards = headline.map(([label,score]) => `<div class="civic-score"><span>${escapeHtml(label)}</span><strong>${formatScore(score)}<small> / 100</small></strong></div>`).join("");
  const options = (min,max,value) => `<option value="">Няма данни</option>` + Array.from({length:max-min+1},(_,i) => i+min).map(n => `<option value="${n}" ${value === n ? 'selected' : ''}>${n}</option>`).join("");
  const pillars = Object.entries(civicPillars).map(([id,p]) => {
    const coverage = saved.pillars?.[id];
    return `<section class="civic-group"><h4>${p.label} <small>${coverage ? `${coverage.scored}/${coverage.total} оценени` : `0/${Object.keys(p.criteria).length} оценени`}</small></h4><div class="civic-rows">${Object.entries(p.criteria).map(([key,label]) => {
      const current = saved.assessments?.[id]?.[key] || {};
      return `<div class="civic-row"><label>${label}<select data-civic-pillar="${id}" data-civic-key="${key}" aria-label="Оценка: ${label}">${options(0,4,current.score)}</select></label><label>Източник и обосновка<textarea data-civic-evidence="${id}.${key}" rows="2" placeholder="Документ, раздел или ID на коментар и основание">${escapeHtml(current.evidence || "")}</textarea></label></div>`;
    }).join("")}</div></section>`;
  }).join("");
  const risks = Object.entries(riskTypes).map(([key,label]) => {
    const current=saved.risks?.[key] || {}, score=saved.risk_scores?.[key];
    return `<div class="risk-row"><div><b>${label}</b><strong>${formatScore(score)} / 100</strong></div><label>Вероятност<select data-risk="${key}" data-field="likelihood">${options(1,5,current.likelihood)}</select></label><label>Последица<select data-risk="${key}" data-field="impact">${options(1,5,current.impact)}</select></label><label>Източник и обосновка<textarea data-risk-evidence="${key}" rows="2" placeholder="Конкретен риск, засегната група и източник">${escapeHtml(current.evidence || "")}</textarea></label></div>`;
  }).join("");
  return `<section class="civic-dashboard"><div class="civic-intro"><div><div class="eyebrow">РАБОТНА МЕТОДИКА · ВЕРСИЯ 1.0</div><h3>Граждански индекс</h3><p>Оценява качеството на проектната обосновка и процеса на участие. Ефективността след приемане се измерва отделно с реални резултати.</p></div></div>
    ${item.civic_index?.stale ? '<div class="sync-alert">Източниците са променени след оценката. Прегледай показателите и запази нова версия.</div>' : ''}
    ${item.latest_analysis?.stale ? '<div class="sync-alert">Последният аналитичен доклад е изготвен преди последната промяна на източниците. Проверете обосновките по актуалните документи преди пълна оценка.</div>' : ''}
    <div class="civic-scores">${cards}</div><p class="civic-caption">Общ индекс = средно от двата индекса при пълно покритие. Оценката остава празна при липсващ показател; 0 означава установена липса, а не неизвестно.</p>
    <div class="civic-activity"><b>Регистрирана активност</b><span>${comments.length} локални коментара / ${Number(item.comment_count || 0)} обявени</span><span>${authors} различни локално записани профила</span><small>Профилите и броят становища не измерват представителност. Допълнителните становища във файлове може да не са включени.</small></div>
    <form id="civicForm"><p class="civic-caption"><b>Скала:</b> 0 — липсва; 1 — много слабо; 2 — частично; 3 — добре; 4 — убедително и проверимо. За всяка оценка посочи източник и обосновка.</p>${pillars}
    <section class="civic-group"><h4>Табло за риск</h4><p class="civic-caption">Вероятност и последица: 1 — ниска, 5 — много висока. Риск = (вероятност × последица − 1) / 24 × 100. Това е преценка, а не статистическа вероятност.</p><div class="risk-grid">${risks}</div></section>
    <div class="civic-actions"><button class="button primary" type="submit">Запази гражданския индекс</button><span id="civicMessage" aria-live="polite">${item.civic_index?.updated_at ? `Запазено: ${new Date(item.civic_index.updated_at).toLocaleString("bg-BG")}` : "Все още няма записана оценка."}</span></div></form>
    <p class="civic-caption">Броят коментари е показател за активност, не представителност. Сходни позиции не доказват лобизъм; конфликтите се описват по конкретни въпроси и източници.</p></section>`;
}

const fields = [
  ["problem", "Проблем и цел на предложението", "Какъв проблем се решава и какво трябва да се промени?"],
  ["affected_groups", "Засегнати групи", "Кои граждани, организации и институции ще бъдат засегнати?"],
  ["baseline", "Базова ситуация", "Какво се случва при запазване на сегашното положение?"],
  ["alternatives", "Алтернативи", "Какви реалистични варианти, включително ненамеса, са разгледани?"],
  ["expected_impacts", "Очаквани въздействия", "Ползи, разходи, разпределение на ефектите и непредвидени последици."],
  ["costs_and_benefits", "Разходи и ползи", "Какво е количествено измерено, а какво е качествено описано?"],
  ["implementation", "Изпълнение и капацитет", "Кой изпълнява мярката, с какви ресурси и срокове?"],
  ["indicators", "Показатели за резултат", "Как ще разберем дали мярката работи и кога ще я прегледаме?"],
  ["uncertainties", "Несигурност и рискове", "Кои допускания са несигурни и какво би променило извода?"],
  ["sources", "Източници и бележки", "Линкове към доказателства, страници и документи."],
];

const reportFields = [
  ["summary", "Резюме на проекта"], ["objectives", "Основни цели"],
  ["stakeholders", "Заинтересовани страни и интереси"], ["preliminary_quality", "Качество на предварителната оценка"],
  ["financial_quality", "Финансова обосновка и качество"], ["groups_at_risk", "Групи в риск"],
  ["comments_summary", "Обобщение на коментарите и позиции"], ["clusters", "Клъстери, влияние, пасивност и неразбиране"],
  ["overall", "Обща оценка на проекта"], ["recommend_admin", "Подобрения по административните документи"],
  ["recommend_comments", "Полезни предложения от гражданските коментари"], ["preserve", "Какво да се запази и защо"],
];

function renderReport(item) {
  const analysis = item.latest_analysis?.status === "complete" ? item.latest_analysis.result || {} : {};
  const assessment = item.assessment?.content || {};
  const notes = item.report?.content || {};
  const index = item.civic_index?.content || {};
  const comments = item.comments || [];
  const text = (value, fallback = "Няма записана оценка. Добави извод и източник в редактора по-долу.") => `<p class="report-prose${value ? '' : ' report-missing'}">${escapeHtml(value || fallback)}</p>`;
  const evidence = (value) => {
    const list = Array.isArray(value) ? value : value ? [value] : [];
    return list.length ? `<small class="report-evidence">Източници: ${escapeHtml(list.join("; "))}</small>` : "";
  };
  const findings = (items) => Array.isArray(items) && items.length ? `<ul class="report-findings">${items.map(entry => `<li>${escapeHtml(typeof entry === "string" ? entry : entry.finding || entry.label || "")}${typeof entry === "object" ? evidence(entry.evidence) : ""}</li>`).join("")}</ul>` : text("");
  const commentAnalysis = Array.isArray(analysis.comments) ? analysis.comments : [];
  const commentRows = commentAnalysis.length ? `<div class="report-comments">${commentAnalysis.map(row => {
    const original = comments.find(c => c.id === row.comment_id);
    return `<article><b>${escapeHtml(original?.author_label || row.comment_id || "Становище")}</b><span>${escapeHtml(row.stance || "Позицията не е уточнена")}</span>${row.argument ? `<p>${escapeHtml(row.argument)}</p>` : ""}${evidence(row.evidence || (row.comment_id ? [`Коментар ${row.comment_id}`] : []))}</article>`;
  }).join("")}</div>` : text("", `Няма записан обобщен анализ. В платформата има ${comments.length} от ${Number(item.comment_count || 0)} обявени коментара.`);
  const riskRows = Object.entries(riskTypes).filter(([key]) => index.risk_scores?.[key] != null).map(([key,label]) => {
    const risk = index.risks?.[key] || {};
    return `<li><b>${escapeHtml(label)} · ${escapeHtml(index.risk_scores[key])}/100</b><span>Вероятност ${escapeHtml(risk.likelihood)}/5 · последица ${escapeHtml(risk.impact)}/5</span>${evidence(risk.evidence)}</li>`;
  }).join("");
  const reportForm = reportFields.map(([key,label]) => `<label>${label}<textarea name="${key}" rows="3" placeholder="Извод, доказателства и източници">${escapeHtml(notes[key] || "")}</textarea></label>`).join("");
  const docLinks = (item.stored_documents || []).map(doc => `<li><a href="/api/consultations/${encodeURIComponent(item.id)}/documents/${encodeURIComponent(doc.id)}/file" target="_blank" rel="noreferrer">${escapeHtml(doc.title || doc.file_name)}</a> <small>${doc.extraction_status === "extracted" ? "Текстът е извлечен" : "Без извлечен текст"}</small></li>`).join("") || "<li>Няма локални файлове.</li>";
  const resultValue = value => value == null ? "—" : `${escapeHtml(value)} / 100`;
  return `<article class="report-page" id="fullReport"><header class="report-intro"><div><div class="report-kicker">ГРАЖДАНСКИ ПРЕГЛЕД · № ${escapeHtml(item.id)}</div><h3>Преглед на предложението</h3></div><button class="button quiet" id="printReport" type="button">Печат / PDF</button></header>
    ${item.latest_analysis?.stale ? '<div class="sync-alert"><b>Необходим е нов преглед.</b> Анализът е по-стар от наличните източници и част от изводите може да са неактуални.</div>' : ''}
    ${item.civic_index?.stale ? '<div class="sync-alert">Източниците са променени след оценката на Гражданския индекс.</div>' : ''}
    <div class="report-topline"><span>${escapeHtml(item.institution || "Институция не е посочена")}</span><span>${escapeHtml(formatDate(item.opened_on))} – ${escapeHtml(formatDate(item.closes_on))}</span><span>${escapeHtml(statusLabel(item.status))}</span><span>Анализ: ${escapeHtml(assessmentLabel(item.assessment?.updated_at ? item.assessment.status : ""))}</span></div>
    <div class="evidence-map"><div class="map-root"><b>Консултация № ${escapeHtml(item.id)}</b><small>Свързани материали</small></div><div class="map-branches"><button data-open-tab="overview">Документи · ${item.stored_documents.length}</button><button data-open-tab="comments">Коментари · ${comments.length}</button><button data-open-tab="dashboard">Показатели и рискове →</button></div></div>
    <details class="evidence-pair"><summary>Сравни официалните материали и нашата оценка</summary><div><section><h4>Локални документи</h4><ul class="report-sources">${docLinks}</ul></section><section><h4>Какво се променя</h4>${text(notes.summary || assessment.problem,"Очаква анализ.")}<h4>Кой поема разходите</h4>${text(notes.financial_quality || assessment.costs_and_benefits,"Все още няма финансова оценка.")}<h4>Кой е изложен на риск</h4>${text(notes.groups_at_risk,"Очаква анализ.")}</section></div></details>
    <section class="report-section"><div class="report-number">01</div><div><h3>Предложение и цели</h3><h4>Накратко</h4>${text(notes.summary || analysis.executive_summary || assessment.problem)}<h4>Цели</h4>${text(notes.objectives || assessment.problem)}<h4>Заинтересовани страни и интереси</h4>${text(notes.stakeholders || assessment.affected_groups)}</div></section>
    <section class="report-section"><div class="report-number">02</div><div><h3>Доказателства и въздействие</h3><h4>Качество на предварителната оценка</h4>${text(notes.preliminary_quality)}<h4>Основни рискове и пропуски в документите</h4>${findings(analysis.weaknesses)}<h4>Финансова обосновка</h4>${text(notes.financial_quality || assessment.costs_and_benefits)}<h4>Засегнати групи и групи в риск</h4>${text(assessment.affected_groups)}${text(notes.groups_at_risk, "Групите в риск не са оценени отделно в прегледа.")}</div></section>
    <section class="report-section"><div class="report-number">03</div><div><h3>Коментари и обществена позиция</h3><p class="report-caption">${comments.length} локално записани от ${Number(item.comment_count || 0)} обявени коментара. Броят не измерва представителност.</p><h4>Обобщение</h4>${text(notes.comments_summary || analysis.comments_review)}${commentRows}<h4>Клъстери и възможно влияние</h4>${text(notes.clusters || analysis.deformation_analysis?.interpretation, "Няма записан анализ на клъстерите и заявените позиции.")}<p class="report-caution">Сходните позиции и броят коментари сами по себе си не доказват лобизъм, координация, мотив или реално влияние. Пасивността и неразбирането също изискват отделни доказателства.</p><button class="report-link" data-open-tab="comments" type="button">Прегледай оригиналните коментари →</button></div></section>
    <section class="report-section"><div class="report-number">04</div><div><h3>Обща оценка и риск</h3><div class="report-scores"><div><span>Граждански индекс</span><strong>${resultValue(index.overall)}</strong></div><div><span>Качество на проекта</span><strong>${resultValue(index.pillars?.quality?.score)}</strong></div><div><span>Гражданско участие</span><strong>${resultValue(index.pillars?.participation?.score)}</strong></div></div>${text(notes.overall, "Няма записано общо заключение. Индексите са работни оценки, когато са попълнени изцяло.")}<h4>Силни страни</h4>${findings(analysis.strengths)}<h4>Оценени рискове</h4>${riskRows ? `<ul class="report-risk">${riskRows}</ul>` : text("", "Няма количествено оценени рискове. Това не означава, че няма риск.")}<button class="report-link" data-open-tab="dashboard" type="button">Към показателите и оценката на риска →</button></div></section>
    <section class="report-section"><div class="report-number">05</div><div><h3>Какво може да се подобри</h3><h4>По административните документи</h4>${text(notes.recommend_admin)}<h4>Полезни предложения от коментарите</h4>${text(notes.recommend_comments)}<h4>Какво да се запази и защо</h4>${text(notes.preserve, "Няма записана препоръка за запазване. Тя трябва да се основава на конкретни разпоредби и доказателства, включително при обществен натиск.")}</div></section>
    <section class="report-section"><div class="report-number">06</div><div><h3>Източници и ограничения</h3>${text(assessment.sources, "Няма записани бележки към източниците.")}${text(assessment.uncertainties, "Няма записан преглед на ограниченията.")}<ul class="report-sources">${docLinks}</ul></div></section>
    <details class="report-editor"><summary>Допълни и редактирай прегледа</summary><p>Тези бележки се показват в общия преглед. Посочвай документ, раздел или коментар към всеки извод.</p><form id="reportForm" class="assessment-form">${reportForm}<div class="report-editor-actions"><button class="button primary" type="submit">Запази прегледа</button><span id="reportMessage" aria-live="polite">${item.report?.updated_at ? `Запазено: ${new Date(item.report.updated_at).toLocaleString("bg-BG")}` : "Още няма запазени бележки."}</span></div></form></details>
  </article>`;
}

function escapeHtml(value) {
  return String(value ?? "").replace(/[&<>"']/g, (char) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;",
  })[char]);
}

function formatDate(value) {
  if (!value) return "Не е указан срок";
  const [year, month, day] = value.slice(0, 10).split("-");
  return `${day}.${month}.${year}`;
}

function statusLabel(status) {
  return status === "closed" ? "Приключила" : status === "active" ? "Активна" : "Неизвестен статус";
}

function assessmentLabel(status) {
  return status === "complete" ? "Оценката е готова" : status ? "Има работен проект" : "Без оценка";
}

async function api(url, options = {}) {
  const response = await fetch(url, {
    headers: { "Content-Type": "application/json", ...(options.headers || {}) },
    ...options,
  });
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || `Заявката завърши с код ${response.status}`);
  return data;
}

let refreshVersion = 0;
async function refresh() {
  const version = ++refreshVersion;
  const params = new URLSearchParams({ q: $("#searchInput").value, status: $("#statusFilter").value, assessment: $("#assessmentFilter").value });
  const [summary, items] = await Promise.all([api("/api/summary"), api(`/api/consultations?${params}`)]);
  if (version !== refreshVersion) return;
  state.items = items;
  $("#metricQueue").textContent = summary.queued.toLocaleString("bg-BG");
  $("#metricReviewed").textContent = summary.reviewed.toLocaleString("bg-BG");
  $("#metricDue").textContent = summary.closing_soon.toLocaleString("bg-BG");
  $("#metricAssessed").textContent = summary.assessed.toLocaleString("bg-BG");
  $("#statusAll").textContent = summary.total.toLocaleString("bg-BG");
  $("#statusActive").textContent = summary.active.toLocaleString("bg-BG");
  $("#statusClosed").textContent = summary.closed.toLocaleString("bg-BG");
  $("#statusUnknown").textContent = summary.unknown.toLocaleString("bg-BG");
  document.querySelectorAll("[data-status-choice]").forEach((button) => button.setAttribute("aria-pressed", String(button.dataset.statusChoice === $("#statusFilter").value)));
  $("#listCount").textContent = `${items.length} ${items.length === 1 ? "запис" : "записа"}`;
  renderList();
}

function drawTimeline(dates) {
  const peak = Math.max(1, ...dates.values());
  const bars = [...dates].sort(([a],[b]) => a.localeCompare(b)).map(([date,count]) => {
    const button = document.createElement("button");
    button.type = "button";
    button.style.setProperty("--bar", (count / peak * 58) + "px");
    button.textContent = count + " · " + formatDate(date);
    button.setAttribute("aria-pressed", String(state.openingDate === date));
    button.onclick = () => { state.openingDate = date; renderList(); };
    return button;
  });
  $("#timelineBars").replaceChildren(...(bars.length ? bars : ["Няма записи с дата в този подбор."]));
  $("#clearDate").hidden = !state.openingDate;
}

function exportSelection(format) {
  const rows = state.visibleItems.map(item => ({
    id:item.id, title:item.title, url:item.url, institution:item.institution, opened_on:item.opened_on,
    closes_on:item.closes_on, comments:item.comment_count, local_impact_file:Boolean(item.has_impact_file),
    significance:item.significance_score, civic_index:item.civic_score, assessment_status:item.assessment_status
  }));
  if (!rows.length) return;
  const cell = value => {
    let str = String(value ?? "");
    if (/^\s*[=+@-]/.test(str)) str = "'" + str;
    return '"' + str.replaceAll('"', '""') + '"';
  };
  const csv = format === "csv";
  const content = csv ? "\uFEFF" + [Object.keys(rows[0]), ...rows.map(Object.values)].map(row => row.map(cell).join(",")).join("\r\n") : JSON.stringify(rows,null,2);
  const url = URL.createObjectURL(new Blob([content], {type:csv ? "text/csv;charset=utf-8" : "application/json"}));
  const a = document.createElement("a");
  a.href = url;
  a.download = "consultations." + format;
  a.click();
  setTimeout(() => URL.revokeObjectURL(url), 2000);
}

function renderList() {
  const filter = $("#significanceFilter").value;
  const available = state.items.filter(item => {
    const score = item.significance_score;
    const bands = {all:true, unscored:score == null, stale:item.significance_stale,
      high:score >= 70, medium:score >= 40 && score < 70, low:score != null && score < 40};
    const evidence = $("#evidenceFilter").value;
    if (evidence === "missing" && item.has_impact_file) return false;
    if (evidence === "soon" && !(item.status === "active" && item.days_remaining != null && item.days_remaining <= 3)) return false;
    return bands[filter];
  });
  const dates = new Map();
  for (const item of available) if (item.opened_on) dates.set(item.opened_on, (dates.get(item.opened_on) || 0) + 1);
  if (!dates.has(state.openingDate)) state.openingDate = "";
  drawTimeline(dates);
  const items = available.filter(item => !state.openingDate || item.opened_on === state.openingDate);
  $("#listCount").textContent = `${items.length} ${items.length === 1 ? "запис" : "записа"}`;
  const mode = $("#sortSelect").value;
  if (mode === "closing") items.sort((a, b) => (a.closes_on || "9999").localeCompare(b.closes_on || "9999"));
  else if (mode === "oldest") items.sort((a, b) => (a.opened_on || "9999").localeCompare(b.opened_on || "9999"));
  else if (mode === "comments") items.sort((a,b) => b.comment_count - a.comment_count);
  else if (mode === "significance" || mode === "civic") { const key = mode === "significance" ? "significance_score" : "civic_score"; items.sort((a,b) => (b[key] ?? -1) - (a[key] ?? -1)); }
  else if (mode === "title") items.sort((a, b) => a.title.localeCompare(b.title, "bg"));
  else items.sort((a, b) => (b.opened_on || "").localeCompare(a.opened_on || "") || b.id.localeCompare(a.id));

  state.visibleItems = items;
  $("#exportJson").disabled = $("#exportCsv").disabled = !items.length;
  const target = $("#consultationList");
  if (!items.length) {
    const filtered = $("#searchInput").value.trim() || $("#statusFilter").value !== "all" || $("#assessmentFilter").value !== "all" || filter !== "all" || $("#evidenceFilter").value !== "all";
    target.innerHTML = `<div class="empty-state"><span class="empty-icon">◎</span><h3>${filtered ? "Няма съвпадащи теми" : "Още няма синхронизирани теми"}</h3><p>${filtered ? "Промени търсенето или избраните филтри." : "Избери период по-горе, за да заредиш консултациите от Strategy.bg."}</p></div>`;
    return;
  }
  target.innerHTML = items.map((item) => {
    const selected = item.id === state.selectedId ? " selected" : "";
    const status = item.status === "closed" ? "closed" : item.status === "active" ? "active" : "unknown";
    const assessment = item.assessment_status || "";
    const tagClass = assessment === "complete" ? "assessment-tag complete" : "assessment-tag";
    return `<article class="consultation-card${selected}" data-id="${escapeHtml(item.id)}">
      <div class="card-top"><span class="card-id">№ ${escapeHtml(item.id)}</span><span class="card-state ${status}">${statusLabel(item.status)}</span></div>
      <h3><button type="button" class="card-open" aria-label="Отвори ${escapeHtml(item.title)}">${escapeHtml(item.title)}</button></h3>
      <div class="card-meta"><span>◷ ${formatDate(item.opened_on)} — ${formatDate(item.closes_on)}</span><span>▤ ${escapeHtml(item.institution || "Институцията не е посочена")}</span></div>
      <div class="quick-scores"><span class="quick-score">Бърз индекс: <b>${item.significance_score == null ? "—" : `${item.significance_score} / 100`}</b>${item.significance_stale ? " · за преглед" : ""}</span><span>Граждански индекс: <b>${item.civic_score == null ? "—" : `${item.civic_score} / 100`}</b></span></div>
      <div class="card-bottom"><span>${escapeHtml(item.policy_area || "Обществена консултация")} · ${item.comment_count} коментара</span><span class="${tagClass}">${assessmentLabel(assessment)}</span></div>
      <button class="queue-quick ${item.analysis_pending ? "queued" : ""}" type="button" data-id="${escapeHtml(item.id)}" aria-pressed="${Boolean(item.analysis_pending)}">${item.analysis_pending ? "✓ Маркирана за оценка" : "+ Добави за оценка"}</button><span class="queue-message" aria-live="polite"></span>
    </article>`;
  }).join("");

  target.querySelectorAll(".consultation-card").forEach((card) => {
    const open = () => selectConsultation(card.dataset.id);
    card.addEventListener("click", open);
  });
  target.querySelectorAll(".queue-quick").forEach(button => button.addEventListener("click", async event => {
    event.stopPropagation();
    const item = state.items.find(entry => entry.id === button.dataset.id);
    button.disabled = true;
    try { await api(`/api/consultations/${encodeURIComponent(item.id)}/queue`, {method:"POST",body:JSON.stringify({marked:!item.analysis_pending})}); await refresh(); }
    catch (error) { button.disabled = false; button.nextElementSibling.textContent = error.message; }
  }));
}

async function selectConsultation(id) {
  clearInterval(state.analysisTimer);
  state.selectedId = id;
  document.body.classList.add("consultation-focused");
  renderList();
  try {
    state.detail = await api(`/api/consultations/${encodeURIComponent(id)}`);
    renderDetail();
  } catch (error) {
    $("#detailPanel").innerHTML = `<div class="detail-empty"><h3>Не успях да заредя записа</h3><p>${escapeHtml(error.message)}</p><button class="button quiet" id="focusLoadBack" type="button">← Всички консултации</button></div>`;
    $("#focusLoadBack").addEventListener("click", closeConsultationFocus);
  }
}

function closeConsultationFocus() {
  document.body.classList.remove("consultation-focused");
  state.selectedId = null;
  state.detail = null;
  renderList();
}

function renderDetail() {
  const item = state.detail;
  if (!item) return;
  const storedDocuments = item.stored_documents || [];
  const documents = storedDocuments.map((document) => {
    const extraction = document.extraction_status === "extracted" ? "Текстът е записан в базата"
      : document.extraction_status === "empty_or_scanned" ? "Няма извличаем текст; вероятно сканиран файл"
      : document.extraction_status === "pdf_extractor_unavailable" ? "Нужен е PDF екстрактор"
      : document.extraction_status === "unsupported_type" ? "Файлът е запазен; форматът още не се извлича"
      : "Извличането на текста не е завършило";
    return `<a class="document-link" href="/api/consultations/${encodeURIComponent(item.id)}/documents/${encodeURIComponent(document.id)}/file" target="_blank" rel="noreferrer"><span>↗</span><span><b>${escapeHtml(document.title || document.file_name)}</b><small>${escapeHtml(document.version_label || document.file_name)} · ${escapeHtml(extraction)}</small></span></a>`;
  }).join("") || `<div class="notice">Няма локално запазени файлове. Синхронизирай консултацията, за да заредиш новите материали.</div>`;
  const comments = item.comments || [];
  const problems = [...(item.sync_status?.errors || [])];
  if ((item.comment_count || 0) > comments.length) problems.push(`Коментари: ${comments.length} записани от ${item.comment_count} обявени. Извличането е непълно; провери експорта на коментарите и обнови отново.`);
  const unextracted = storedDocuments.filter((document) => document.extraction_status !== "extracted");
  if (unextracted.length) problems.push(`${unextracted.length} файла са запазени без извлечен текст: ${unextracted.map((document) => document.title || document.file_name).join(", ")}.`);
  const missingFiles = (item.documents || []).filter((document) => !storedDocuments.some((stored) => stored.source_url === document.url));
  if (missingFiles.length) problems.push(`Неизтеглени файлове: ${missingFiles.map((document) => document.title || document.url).join(", ")}.`);
  const commentsMarkup = comments.map((comment) => `<details class="comment-card">
    <summary><span class="comment-author">${escapeHtml(comment.author_label || "Авторът не е посочен")}</span><span class="comment-date">${escapeHtml((comment.published_at || "").replace("T", " ").slice(0, 16))}</span><span class="comment-context">${escapeHtml(comment.actor_context || "")}</span></summary>
    <div class="comment-body">${escapeHtml(comment.body)}</div>
  </details>`).join("") || `<div class="notice">Няма структурирани коментари в локалната база. Синхронизирай консултацията, за да добавиш новите.</div>`;
  const history = (item.history || []).map((event) => `<div class="history-item">${event.event_type === "discovered" ? "Открита тема" : "Промяна в източника"}<small>${new Date(event.created_at).toLocaleString("bg-BG")}</small></div>`).join("") || `<div class="notice">Историята ще се появи след следваща промяна.</div>`;
  const content = item.assessment?.content || {};
  const analysis = item.latest_analysis;
  const analysisStatus = !analysis ? "Няма стартиран локален AI анализ." : analysis.status === "running"
    ? "Локалният модел анализира данните…" : analysis.status === "complete"
      ? `Завършен ${new Date(analysis.finished_at).toLocaleString("bg-BG")} · ${escapeHtml(analysis.model_id)}`
      : `Неуспешен анализ: ${escapeHtml(analysis.error_text || "неизвестна грешка")}`;
  const analysisResult = analysis?.status === "complete"
    ? `<div class="analysis-files"><a href="/api/consultations/${encodeURIComponent(item.id)}/analyses/${analysis.id}/file/analysis.md">Свали анализа (.md)</a><a href="/api/consultations/${encodeURIComponent(item.id)}/analyses/${analysis.id}/file/analysis.json">Свали данните (.json)</a></div><details class="analysis-result"><summary>Покажи резултата · ${Number(analysis.input_chars || 0).toLocaleString("bg-BG")} знака в локалния пакет</summary><pre>${escapeHtml(JSON.stringify(analysis.result || {}, null, 2))}</pre><small>Размерът на пакета не означава, че всяка негова част е прегледана. Провери източниците и ограниченията в оценката.</small></details>` : "";
  const fieldsMarkup = fields.map(([key, label, placeholder]) => `<label>${label}<textarea name="${key}" placeholder="${placeholder}">${escapeHtml(content[key] || "")}</textarea></label>`).join("");
  const pending = item.analysis_queue?.status === "pending";
  const result = analysis?.status === "complete" ? analysis.result || {} : {};
  const indicators = Array.isArray(result.kpis) ? result.kpis : [];
  const renderFindings = (entries) => Array.isArray(entries) && entries.length ? entries.map((entry) => `<li>${escapeHtml(typeof entry === "string" ? entry : entry.finding || entry.label || "")} ${typeof entry === "object" && entry.evidence ? `<small>Източници: ${escapeHtml(Array.isArray(entry.evidence) ? entry.evidence.join(", ") : entry.evidence)}</small>` : ""}</li>`).join("") : "<li>Няма записана оценка.</li>";
  const kpis = indicators.map((kpi) => `<div class="kpi-card"><b>${escapeHtml(kpi.label || kpi.name || "Показател")}</b><strong>${escapeHtml(kpi.value ?? "—")}${escapeHtml(kpi.unit || "")}</strong><small>${escapeHtml(kpi.definition || "")} ${escapeHtml(Array.isArray(kpi.evidence) ? kpi.evidence.join(", ") : kpi.evidence || "")}</small></div>`).join("");

  $("#detailPanel").innerHTML = `
    <div class="detail-head">
      <div class="focus-actions">
        <button class="button quiet" id="backToConsultations" type="button">← Всички консултации</button>
        <button class="button primary" id="refreshConsultationButton" type="button">↻ Обнови тази консултация</button>
        <button class="button quiet" id="consultationSyncLogs" type="button">≡ Логове на консултацията</button>
        <a class="source-button" href="${escapeHtml(item.url)}" target="_blank" rel="noreferrer">Към оригиналната страница ↗</a>
      </div>
      <div class="focus-run-message" id="focusRunMessage" aria-live="polite"></div>
      ${problems.length ? `<div class="sync-alert" role="status"><strong>Проблеми с локалните данни</strong><ul>${problems.map(problem => `<li>${escapeHtml(problem)}</li>`).join("")}</ul><small>Провери съобщенията и обнови консултацията. Последната проверка: ${escapeHtml(item.sync_status?.checked_at ? new Date(item.sync_status.checked_at).toLocaleString("bg-BG") : "не е записана поотделно")}</small></div>` : ''}
      <div class="card-id"><span>№ ${escapeHtml(item.id)}</span><span class="card-state ${item.status === "closed" ? "closed" : "active"}">${statusLabel(item.status)}</span></div>
      <h2>${escapeHtml(item.title)}</h2>
      <div class="card-meta"><span>◷ ${formatDate(item.opened_on)} — ${formatDate(item.closes_on)}</span><span>◉ ${escapeHtml(item.institution || "Институцията не е посочена")}</span></div>
      <details class="significance-editor"><summary>Бърз индекс на значимост: ${item.significance_index ? `${item.significance_index.score} / 100${item.significance_index.stale ? " · за преглед" : ""}` : "няма оценка"}</summary><p>Ориентир по заглавие и описание; не е оценка на въздействието. По-висока стойност означава по-висок приоритет за преглед.</p><form id="significanceForm"><label>Индекс (0–100)<input name="score" type="number" min="0" max="100" step="1" required value="${escapeHtml(item.significance_index?.score ?? "")}"></label><label>Увереност<select name="confidence"><option value="low" ${item.significance_index?.confidence === "low" ? "selected" : ""}>Ниска</option><option value="medium" ${item.significance_index?.confidence === "medium" ? "selected" : ""}>Средна</option><option value="high" ${item.significance_index?.confidence === "high" ? "selected" : ""}>Висока</option></select></label><label class="significance-reason">Основание<textarea name="rationale" required maxlength="2000" rows="3">${escapeHtml(item.significance_index?.rationale || "")}</textarea></label><button class="button quiet" type="submit">Запази индекса</button><span id="significanceMessage" aria-live="polite">${item.significance_index ? `Източник: ${item.significance_index.author === "ai-chat" ? "оценка от ИИ в чата" : "ръчна редакция"} · ${escapeHtml(item.significance_index.updated_at)}` : "Може да поискаш първоначална оценка в чата."}</span></form></details>
    </div>
    <div class="detail-tabs"><button class="detail-tab active" data-tab="report">Пълен преглед</button><button class="detail-tab" data-tab="overview">Данни и файлове</button><button class="detail-tab" data-tab="comments">Коментари (${comments.length}${item.comment_count && item.comment_count > comments.length ? `/${item.comment_count}` : ""})</button><button class="detail-tab" data-tab="dashboard">KPI табло</button><button class="detail-tab" data-tab="impact">Оценка на въздействието</button></div>
    <section class="detail-content tab-pane active" data-pane="report">${renderReport(item)}</section>
    <section class="detail-content tab-pane" data-pane="overview">
      <h3 class="detail-section-title">Данни за консултацията</h3>
      <dl class="detail-kv"><dt>Област</dt><dd>${escapeHtml(item.policy_area || "—")}</dd><dt>Тип</dt><dd>${escapeHtml(item.consultation_type || "—")}</dd><dt>Коментари</dt><dd>${item.comment_count}</dd><dt>Проверена</dt><dd>${new Date(item.source_checked_at).toLocaleString("bg-BG")}</dd></dl>
      <h3 class="detail-section-title">Локално хранилище · ${storedDocuments.length} файла</h3><div class="document-list">${documents}</div>
      <h3 class="detail-section-title">Проследяване</h3><div class="history-list">${history}</div>
    </section>
    <section class="detail-content tab-pane" data-pane="comments">
      <div class="notice">${comments.length} коментара са записани локално; ${Math.max(0, (item.comment_count || 0) - comments.length)} липсват спрямо броя на страницата.</div>
      <div class="comments-list">${commentsMarkup}</div>
    </section>
    <section class="detail-content tab-pane" data-pane="dashboard">
      <div class="notice">Показатели за наличните данни и работни аналитични оценки. Липсващите данни не се броят за нула.</div>
      <div class="kpi-grid"><div class="kpi-card"><b>Локални коментари / обявени</b><strong>${comments.length} / ${Number(item.comment_count || 0)}</strong><small>Покритие по брой, без гаранция за пълен текст.</small></div><div class="kpi-card"><b>Локални документи</b><strong>${storedDocuments.length}</strong><small>Запазени файлове към консултацията.</small></div><div class="kpi-card"><b>Документи с извлечен текст</b><strong>${storedDocuments.filter(d => d.extraction_status === "extracted").length} / ${storedDocuments.length}</strong><small>По статуса в локалната база.</small></div>${kpis}</div>
      <div class="findings-grid"><div><h3>Силни страни</h3><ul>${renderFindings(result.strengths)}</ul></div><div><h3>Слаби страни и пропуски</h3><ul>${renderFindings(result.weaknesses)}</ul></div></div>
      ${renderCivic(item)}
      <p class="analysis-message">${analysis?.status === "complete" ? `Работна оценка · ${escapeHtml(analysis.model_id)} · ${escapeHtml(analysis.finished_at)}${analysis.stale ? " · Данните са променени след оценката; необходима е нова оценка." : ""}` : "Маркирай консултацията за оценка и поискай анализ в чата, за да попълним аналитичните показатели."}</p>
    </section>
    <section class="detail-content tab-pane" data-pane="impact">
      <div class="notice">Работен аналитичен шаблон. Всяко твърдение трябва да се свърже с източник; полетата не генерират автоматична правна оценка.</div>
      <div class="local-ai-panel">
        <h3>Оценка в чата · въздействие и деформации</h3>
        ${analysis?.stale ? '<div class="notice">Данните са променени след последния анализ. Маркирай консултацията за нова оценка.</div>' : ''}
        <p>Маркирай консултацията, после поискай в чата анализ на маркираните консултации. Оценката използва записаните в платформата данни.</p>
        <button class="button primary" id="queueAnalysis" type="button">${pending ? "Премахни маркера за оценка" : "◇ Маркирай за оценка"}</button>
        <div class="analysis-message" id="analysisMessage" aria-live="polite">${pending ? "Маркирана · очаква оценка в чата" : "Няма активен маркер за оценка."}</div>
        ${analysisResult}
      </div>
      <form class="assessment-form" id="assessmentForm">
        ${fieldsMarkup}
        <div class="assessment-actions"><label class="assessment-hint">Статус на анализа<select name="assessment_status"><option value="draft" ${item.assessment?.status === "complete" ? "" : "selected"}>Работен проект</option><option value="complete" ${item.assessment?.status === "complete" ? "selected" : ""}>Завършен</option></select></label><button class="button primary" type="submit">Запази оценката</button></div>
        <span class="assessment-hint" id="assessmentMessage">${item.assessment?.updated_at ? `Последно запазване: ${new Date(item.assessment.updated_at).toLocaleString("bg-BG")}` : "Оценката се пази локално."}</span>
      </form>
    </section>`;

  $("#significanceForm").addEventListener("submit", async event => {
    event.preventDefault();
    const form = event.currentTarget, message = $("#significanceMessage");
    try { state.detail.significance_index = await api(`/api/consultations/${encodeURIComponent(item.id)}/significance-index`, {method:"POST",body:JSON.stringify({score:Number(form.elements.score.value),confidence:form.elements.confidence.value,rationale:form.elements.rationale.value,author:"manual"})}); await refresh(); renderDetail(); $(".significance-editor").open = true; $("#significanceMessage").textContent = "Индексът е запазен."; }
    catch (error) { message.textContent = error.message; }
  });
  $("#detailPanel").querySelectorAll(".detail-tab").forEach((button) => {
    button.addEventListener("click", () => {
      $("#detailPanel").querySelectorAll(".detail-tab").forEach((tab) => tab.classList.toggle("active", tab === button));
      $("#detailPanel").querySelectorAll(".tab-pane").forEach((pane) => pane.classList.toggle("active", pane.dataset.pane === button.dataset.tab));
    });
  });
  $("#backToConsultations").addEventListener("click", closeConsultationFocus);
  $("#refreshConsultationButton").addEventListener("click", refreshFocusedConsultation);
  $("#consultationSyncLogs").addEventListener("click", () => openSyncLog({consultationId:item.id}));
  $("#queueAnalysis").addEventListener("click", async () => {
    try {
      await api(`/api/consultations/${encodeURIComponent(item.id)}/queue`, {method: "POST", body: JSON.stringify({marked: !pending})});
      state.detail = await api(`/api/consultations/${encodeURIComponent(item.id)}`);
      renderDetail();
      $("#detailPanel").querySelector('[data-tab="impact"]').click();
    } catch (error) { $("#analysisMessage").textContent = error.message; }
  });
  $("#assessmentForm").addEventListener("submit", saveAssessment);
  $("#civicForm").addEventListener("submit", saveCivicIndex);
  $("#reportForm").addEventListener("submit", saveReport);
  $("#printReport").addEventListener("click", () => window.print());
  $("#fullReport").querySelectorAll("[data-open-tab]").forEach(button => button.addEventListener("click", () => {
    $("#detailPanel").querySelector(`[data-tab="${button.dataset.openTab}"]`).click();
  }));
}

async function saveReport(event) {
  event.preventDefault();
  const form = event.currentTarget;
  const content = Object.fromEntries(reportFields.map(([key]) => [key, form.elements[key].value]));
  const message = $("#reportMessage");
  message.textContent = "Запазвам…";
  try {
    state.detail.report = await api(`/api/consultations/${encodeURIComponent(state.selectedId)}/report`, {method:"POST",body:JSON.stringify({content})});
    renderDetail();
    $(".report-editor").open = true;
    $("#reportMessage").textContent = "Прегледът е запазен.";
  } catch (error) { message.textContent = error.message; }
}

async function saveCivicIndex(event) {
  event.preventDefault();
  const form = event.currentTarget;
  const assessments = {}, risks = {};
  for (const [pillar,definition] of Object.entries(civicPillars)) {
    assessments[pillar] = {};
    for (const key of Object.keys(definition.criteria)) {
      const selected = form.querySelector(`[data-civic-pillar="${pillar}"][data-civic-key="${key}"]`).value;
      assessments[pillar][key] = { score:selected === "" ? null : Number(selected), evidence:form.querySelector(`[data-civic-evidence="${pillar}.${key}"]`).value };
    }
  }
  for (const key of Object.keys(riskTypes)) {
    const likelihood = form.querySelector(`[data-risk="${key}"][data-field="likelihood"]`).value;
    const impact = form.querySelector(`[data-risk="${key}"][data-field="impact"]`).value;
    risks[key] = { likelihood:likelihood === "" ? null : Number(likelihood), impact:impact === "" ? null : Number(impact), evidence:form.querySelector(`[data-risk-evidence="${key}"]`).value };
  }
  const message = $("#civicMessage");
  message.textContent = "Запазвам…";
  try {
    state.detail.civic_index = await api(`/api/consultations/${encodeURIComponent(state.selectedId)}/civic-index`, {method:"POST",body:JSON.stringify({assessments,risks})});
    renderDetail();
    $("#detailPanel").querySelector('[data-tab="dashboard"]').click();
    $("#civicMessage").textContent = "Оценката е запазена.";
  } catch (error) { message.textContent = error.message; }
}

async function startLocalAnalysis() {
  const checkbox = $("#aiAuthorization");
  const button = $("#runLocalAnalysis");
  const message = $("#analysisMessage");
  if (!checkbox.checked) {
    message.textContent = "Постави маркера, за да разрешиш този анализ.";
    return;
  }
  checkbox.disabled = true;
  button.disabled = true;
  message.textContent = "Изпращам наличните локални данни към локалния модел…";
  try {
    const result = await api(`/api/consultations/${encodeURIComponent(state.selectedId)}/analyze`, {
      method: "POST",
      body: JSON.stringify({ authorized: true, marker: "оцени въздействие и деформации" }),
    });
    pollAnalysis(result.run_id);
  } catch (error) {
    checkbox.disabled = false;
    button.disabled = false;
    message.textContent = error.message;
  }
}

function pollAnalysis(id) {
  clearInterval(state.analysisTimer);
  state.analysisTimer = setInterval(async () => {
    try {
      const run = await api(`/api/analysis-runs/${id}`);
      if (run.status === "running") return;
      clearInterval(state.analysisTimer);
      if (!state.selectedId || !document.body.classList.contains("consultation-focused")) return;
      state.detail = await api(`/api/consultations/${encodeURIComponent(state.selectedId)}`);
      renderDetail();
      $("#detailPanel").querySelector('[data-tab="impact"]').click();
      if (run.status === "failed") $("#analysisMessage").textContent = run.error_text || "Локалният AI анализ не завърши.";
    } catch (error) {
      clearInterval(state.analysisTimer);
      const message = $("#analysisMessage");
      if (message) message.textContent = `Не успях да проверя анализа: ${error.message}`;
    }
  }, 1500);
}

async function refreshFocusedConsultation() {
  const button = $("#refreshConsultationButton");
  const message = $("#focusRunMessage");
  button.disabled = true;
  message.textContent = "Стартирам обновяване само на тази консултация…";
  try {
    const result = await api("/api/sync", {
      method: "POST",
      body: JSON.stringify({ mode: "single", ids: [state.selectedId] }),
    });
    pollRun(result.run_id, button, message);
  } catch (error) {
    button.disabled = false;
    message.textContent = error.message;
  }
}

async function saveAssessment(event) {
  event.preventDefault();
  const form = event.currentTarget;
  const content = Object.fromEntries(fields.map(([key]) => [key, form.elements[key].value]));
  const status = form.elements.assessment_status.value;
  const message = $("#assessmentMessage");
  message.textContent = "Запазвам…";
  try {
    const result = await api(`/api/consultations/${encodeURIComponent(state.selectedId)}/assessment`, {
      method: "POST", body: JSON.stringify({ status, content }),
    });
    state.detail.assessment = result;
    message.textContent = `Запазено ${new Date(result.updated_at).toLocaleString("bg-BG")}`;
    await refresh();
    renderDetail();
    $("#detailPanel").querySelector('[data-tab="impact"]').click();
  } catch (error) {
    message.textContent = `Грешка: ${error.message}`;
  }
}

async function startSync(event) {
  event.preventDefault();
  const button = $("#syncButton");
  const message = $("#runMessage");
  button.disabled = true;
  message.textContent = "Стартирам синхронизация…";
  try {
    const body = state.syncMode === "single"
      ? { mode: "single", ids: parseConsultationInputs($("#singleConsultations").value) }
      : { mode: "range", start_date: $("#startDate").value, end_date: $("#endDate").value };
    if (state.syncMode === "single" && !body.ids.length) throw new Error("Добави поне едно ID или линк към консултация.");
    const result = await api("/api/sync", {
      method: "POST",
      body: JSON.stringify(body),
    });
    pollRun(result.run_id, button, message);
  } catch (error) {
    button.disabled = false;
    message.textContent = error.message;
  }
}

function parseConsultationInputs(value) {
  return [...new Set(value.split(/[\s,;]+/).filter(Boolean))];
}

function setSyncMode(mode) {
  state.syncMode = mode;
  const single = mode === "single";
  $("#rangeFields").hidden = single;
  $("#singleFields").hidden = !single;
  $("#startDate").required = !single;
  $("#endDate").required = !single;
  $("#singleConsultations").required = single;
  $("#syncDescription").textContent = single
    ? "Въведи номера или линкове към консултациите, които искаш да заредиш."
    : "Избери периода, в който са открити консултациите.";
  document.querySelectorAll(".mode-button").forEach((button) => {
    const active = button.dataset.mode === mode;
    button.classList.toggle("active", active);
    button.setAttribute("aria-pressed", String(active));
  });
}

function pollRun(id, triggerButton = $("#syncButton"), message = $("#runMessage")) {
  clearInterval(state.runTimer);
  state.runTimer = setInterval(async () => {
    try {
      const run = await api(`/api/runs/${id}`);
      if (run.status === "running") {
        $("#runMessage").textContent = `Проверени консултации: ${run.consultations.length}. Зареждането продължава…`;
        if (message !== $("#runMessage")) message.textContent = $("#runMessage").textContent;
        return;
      }
      clearInterval(state.runTimer);
      state.runTimer = null;
      triggerButton.disabled = false;
      renderSyncStatus(message, run);
      await refresh();
      if (document.body.classList.contains("consultation-focused") && state.selectedId) {
        state.detail = await api(`/api/consultations/${encodeURIComponent(state.selectedId)}`);
        renderDetail();
        renderSyncStatus($("#focusRunMessage"), run, state.selectedId);
      }
    } catch (error) {
      clearInterval(state.runTimer);
      state.runTimer = null;
      triggerButton.disabled = false;
      message.textContent = `Не успях да проверя синхронизацията: ${error.message}`;
    }
  }, 1500);
}

function renderSyncStatus(target, run, consultationId = "") {
  if (!target || !run) return;
  const stateText = run.status === "running" ? "Зареждането продължава…" : run.status === "failed" ? "Зареждането не успя." : run.status === "partial" || run.error_count ? "Има пропуски при зареждането." : "Зареждането приключи успешно.";
  target.replaceChildren();
  const label = document.createElement("span");
  label.textContent = stateText + " · " + logTime(run.finished_at || run.started_at);
  target.appendChild(label);
  if (run.status !== "running") {
    const link = document.createElement("button");
    link.type = "button";
    link.className = "inline-log-link";
    link.textContent = run.error_count || run.status === "failed" ? "Провери подробностите →" : "Виж историята →";
    link.addEventListener("click", () => openSyncLog({runId:run.id, consultationId}));
    target.appendChild(link);
  }
}

async function loadLatestSyncStatus() {
  try {
    const runs = await api("/api/runs");
    if (!runs.length) $("#runMessage").textContent = "Все още няма зареждания.";
    else if (!state.runTimer) {
      renderSyncStatus($("#runMessage"), runs[0]);
      if (runs[0].status === "running") pollRun(runs[0].id);
    }
  } catch (_) { $("#runMessage").textContent = "Историята е недостъпна."; }
}

function logTime(value) { return value ? new Date(value).toLocaleString("bg-BG") : "—"; }
function logStatus(status) { return ({running:"В процес",complete:"Успешна",partial:"С пропуски",failed:"Неуспешна"})[status] || status; }
function logScope(run) {
  if (run.mode === "single") {
    try { return `Избрани: ${JSON.parse(run.selected_ids || "[]").join(", ") || "—"}`; } catch (_) { return "Избрани консултации"; }
  }
  return `Открити от ${formatDate(run.start_date)} до ${formatDate(run.end_date)}`;
}

async function openSyncLog({runId = null, consultationId = ""} = {}) {
  state.logReturnId = document.body.classList.contains("consultation-focused") ? state.selectedId : "";
  state.logConsultationId = consultationId;
  document.body.classList.remove("consultation-focused");
  document.body.classList.add("sync-log-open");
  $("#syncLogScreen").hidden = false;
  $("#syncLogSubtitle").textContent = consultationId ? `История за консултация № ${consultationId}.` : "Избери синхронизация, за да видиш резултатите по консултация.";
  $("#syncRunList").innerHTML = '<div class="notice">Зареждам историята…</div>';
  $("#syncRunDetail").innerHTML = '<div class="notice">Избери синхронизация от списъка.</div>';
  window.scrollTo(0, 0);
  try {
    const params = consultationId ? `?consultation_id=${encodeURIComponent(consultationId)}` : "";
    const runs = await api(`/api/runs${params}`);
    if (!runs.length) {
      $("#syncRunList").innerHTML = '<div class="notice">Няма записана подробна история за тази консултация. Тя ще се появи след следващото ѝ обновяване.</div>';
      return;
    }
    $("#syncRunList").innerHTML = runs.map(run => `<button type="button" class="sync-run-card" data-run="${run.id}"><span class="sync-run-top"><b>${escapeHtml(logTime(run.started_at))}</b><span class="sync-run-badge ${escapeHtml(run.status)}">${escapeHtml(logStatus(run.status))}</span></span><span>${escapeHtml(logScope(run))}</span><small>${run.result_count} консултации · ${run.error_count} съобщения</small></button>`).join("");
    $("#syncRunList").querySelectorAll("[data-run]").forEach(button => button.addEventListener("click", () => showSyncRun(Number(button.dataset.run))));
    await showSyncRun(runId && runs.some(run => run.id === runId) ? runId : runs[0].id);
  } catch (error) { $("#syncRunList").innerHTML = `<div class="sync-alert">Не успях да заредя историята: ${escapeHtml(error.message)}</div>`; }
}

function closeSyncLog() {
  document.body.classList.remove("sync-log-open");
  $("#syncLogScreen").hidden = true;
  if (state.logReturnId) {
    const id = state.logReturnId;
    state.logReturnId = "";
    selectConsultation(id);
  }
}

function friendlyIssue(message) {
  if (/HTTP Error 404/i.test(message)) return "Файлът не беше намерен на посочения адрес (404).";
  if (/^Коментари:/i.test(message)) return message;
  if (/timed? out|timeout/i.test(message)) return "Връзката прекъсна поради изтичане на времето за изчакване.";
  return "Възникна проблем при извличането. Техническите подробности са по-долу.";
}

async function showSyncRun(runId) {
  try {
    const run = await api(`/api/runs/${runId}`);
    state.logSelectedId = runId;
    $("#syncRunList").querySelectorAll("[data-run]").forEach(button => button.classList.toggle("selected", Number(button.dataset.run) === runId));
    const issues = run.issues || [];
    const consults = run.consultations || [];
    const filter = state.logConsultationId;
    const visibleConsults = filter ? consults.filter(c => c.consultation_id === filter) : consults;
    const visibleIssues = filter ? issues.filter(i => i.consultation_id === filter) : issues;
    const grouped = new Map();
    for (const c of visibleConsults) grouped.set(c.consultation_id, { ...c, issues: [] });
    for (const issue of visibleIssues) {
      const key = issue.consultation_id || "_general";
      if (!grouped.has(key)) grouped.set(key, { consultation_id:issue.consultation_id, consultation_title:issue.consultation_title, status:"partial", issues:[] });
      grouped.get(key).issues.push(issue);
    }
    const list = [...grouped.values()].map(group => `<section class="sync-log-group"><div class="sync-log-group-head"><div><b>${group.consultation_id ? `Консултация № ${escapeHtml(group.consultation_id)}` : "Общ проблем"}</b><span>${escapeHtml(group.consultation_title || "")}</span></div><span class="sync-run-badge ${escapeHtml(group.status)}">${escapeHtml(logStatus(group.status))}</span></div>${group.issues.length ? group.issues.map(issue => `<div class="sync-log-issue"><p>${escapeHtml(friendlyIssue(issue.message))}</p><details><summary>Технически подробности</summary><pre>${escapeHtml(issue.message)}</pre><small>${escapeHtml(logTime(issue.created_at))}</small></details></div>`).join("") : '<p class="sync-log-ok">Няма отчетени проблеми.</p>'}${group.consultation_id ? `<button class="report-link sync-open-consultation" data-consultation="${escapeHtml(group.consultation_id)}" type="button">Отвори консултацията →</button>` : ""}</section>`).join("");
    const legacy = !issues.length && run.error_count && run.error_summary;
    let legacySingle = false;
    try { const ids = JSON.parse(run.selected_ids || "[]"); legacySingle = run.mode === "single" && ids.length === 1 && String(ids[0]) === filter; } catch (_) {}
    let details = list || (run.status === "running" ? '<div class="notice">Синхронизацията все още се изпълнява.</div>' : '<div class="notice">За тази по-стара синхронизация няма запис по всяка консултация.</div>');
    if (legacy && (!filter || legacySingle)) details += `<section class="sync-log-group"><b>Подробности от по-старата история</b><p>${legacySingle ? "Тази синхронизация е за една консултация." : "Тези съобщения не са били запазени по консултации."} Възможно е да са съхранени само първите 20.</p><pre>${escapeHtml(run.error_summary)}</pre></section>`;
    else if (legacy && filter) details += '<div class="notice">Подробностите от тази по-стара синхронизация не са разделени по консултации. Прегледай общата история.</div>';
    state.logText = [`Strategy New · лог на синхронизация № ${run.id}`,`Начало: ${run.started_at}`,`Край: ${run.finished_at || "—"}`,`Режим: ${logScope(run)}`,`Статус: ${logStatus(run.status)}`,`Консултации: ${run.result_count}; нови или променени: ${run.saved_count}; съобщения: ${run.error_count}`,filter ? `Филтър: консултация № ${filter}` : "", filter ? `Страница: https://www.strategy.bg/bg/public-consultations/${filter}` : "", "", ...[...grouped.values()].flatMap(group => [`${group.consultation_id ? `Консултация № ${group.consultation_id}` : "Общ проблем"} ${group.consultation_title || ""}`,group.consultation_id ? `Страница: https://www.strategy.bg/bg/public-consultations/${group.consultation_id}` : "",`Статус: ${logStatus(group.status)}`, ...group.issues.map(issue => `[${issue.created_at}] ${issue.message}`), ""]), ...(legacy && (!filter || legacySingle) ? ["По-стари подробности (възможно е съкращаване до 20 съобщения):",run.error_summary] : [])].filter(Boolean).join("\n");
    $("#syncRunDetail").innerHTML = `<div class="sync-detail-head"><div><div class="eyebrow">СИНХРОНИЗАЦИЯ № ${run.id}</div><h2>${escapeHtml(logStatus(run.status))}</h2><p>${escapeHtml(logTime(run.started_at))} · ${escapeHtml(logScope(run))}</p><p>${run.result_count} консултации · ${run.saved_count} нови или променени · ${run.error_count} съобщения</p></div><div class="sync-export"><button type="button" class="button quiet" id="copySyncLog">Копирай лога</button><button type="button" class="button quiet" id="downloadSyncLog">Свали .txt</button></div></div><div class="sync-export-message" id="syncExportMessage" aria-live="polite"></div>${details}`;
    $("#copySyncLog").addEventListener("click", async () => { try { await navigator.clipboard.writeText(state.logText); $("#syncExportMessage").textContent = "Логът е копиран. Прегледай го преди изпращане."; } catch (_) { $("#syncExportMessage").textContent = "Копирането не е достъпно. Използвай „Свали .txt“."; } });
    $("#downloadSyncLog").addEventListener("click", () => { const url=URL.createObjectURL(new Blob([state.logText],{type:"text/plain;charset=utf-8"})); const a=document.createElement("a"); a.href=url; a.download=`strategy-sync-${run.id}.txt`; a.click(); setTimeout(() => URL.revokeObjectURL(url),1000); });
    $("#syncRunDetail").querySelectorAll("[data-consultation]").forEach(button => button.addEventListener("click", () => { document.body.classList.remove("sync-log-open"); $("#syncLogScreen").hidden = true; state.logReturnId = ""; selectConsultation(button.dataset.consultation); }));
  } catch (error) { $("#syncRunDetail").innerHTML = `<div class="sync-alert">Не успях да заредя подробностите: ${escapeHtml(error.message)}</div>`; }
}

function setDefaultDates() {
  const end = new Date();
  const start = new Date(end);
  start.setDate(start.getDate() - 30);
  const localIso = (value) => `${value.getFullYear()}-${String(value.getMonth() + 1).padStart(2, "0")}-${String(value.getDate()).padStart(2, "0")}`;
  $("#startDate").value = localIso(start);
  $("#endDate").value = localIso(end);
}

$("#exportCsv").onclick = () => exportSelection("csv");
$("#exportJson").onclick = () => exportSelection("json");
$("#clearDate").onclick = () => { state.openingDate = ""; renderList(); };
$("#evidenceFilter").onchange = renderList;
$("#toggleSync").addEventListener("click", event => {
  const panel = $("#loadControls");
  panel.hidden = !panel.hidden;
  event.currentTarget.setAttribute("aria-expanded", String(!panel.hidden));
});
$("#queueNav").addEventListener("click", () => {
  document.body.classList.remove("sync-log-open");
  $("#syncLogScreen").hidden = true;
  closeConsultationFocus();
  state.openingDate = "";
  $("#evidenceFilter").value = $("#statusFilter").value = $("#significanceFilter").value = "all";
  $("#searchInput").value = "";
  $("#assessmentFilter").value = "pending";
  refresh().catch(error => { $("#runMessage").textContent = error.message; });
});
$("#syncForm").addEventListener("submit", startSync);
$("#openSyncLog").addEventListener("click", () => openSyncLog());
$("#closeSyncLog").addEventListener("click", closeSyncLog);
$("#syncLogNav").addEventListener("click", (event) => { event.preventDefault(); openSyncLog(); });
document.querySelector('a[href="#overview"]').addEventListener("click", () => { document.body.classList.remove("sync-log-open"); $("#syncLogScreen").hidden = true; closeConsultationFocus(); });
document.querySelectorAll(".mode-button").forEach((button) => button.addEventListener("click", () => setSyncMode(button.dataset.mode)));
$("#refreshButton").addEventListener("click", () => refresh().catch((error) => { $("#runMessage").textContent = error.message; }));
document.querySelector('a[href="#consultations"]').addEventListener("click", () => { document.body.classList.remove("sync-log-open"); $("#syncLogScreen").hidden = true; closeConsultationFocus(); });
$("#sortSelect").addEventListener("change", renderList);
$("#significanceFilter").addEventListener("change", renderList);
$("#statusFilter").addEventListener("change", () => refresh().catch((error) => { $("#runMessage").textContent = error.message; }));
$("#assessmentFilter").addEventListener("change", () => refresh().catch((error) => { $("#runMessage").textContent = error.message; }));
document.querySelectorAll("[data-status-choice]").forEach((button) => button.addEventListener("click", async () => {
  $("#statusFilter").value = button.dataset.statusChoice;
  try { await refresh(); document.querySelector("#consultations").scrollIntoView({behavior: "smooth"}); }
  catch (error) { $("#runMessage").textContent = error.message; }
}));
$("#searchInput").addEventListener("input", () => {
  clearTimeout(state.searchTimer);
  state.searchTimer = setTimeout(() => refresh().catch((error) => { $("#runMessage").textContent = error.message; }), 220);
});
setDefaultDates();
refresh().catch((error) => { $("#runMessage").textContent = `Не успях да заредя локалната база: ${error.message}`; });
loadLatestSyncStatus();
