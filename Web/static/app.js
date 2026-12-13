(() => {
  const PALETTE = ["#2fa37f", "#4f7cff", "#e0a43a", "#d9534f", "#9b6bdb", "#2bb3c9"];
  const eur = new Intl.NumberFormat("it-IT", { style: "currency", currency: "EUR", useGrouping: "always" });
  const money = (c) => eur.format((c || 0) / 100);
  const $ = (id) => document.getElementById(id);
  const PAGE = 25;
  let summary = null, charts = {}, offset = 0, total = 0;

  const parseDate = (s) => new Date(s.replace(" ", "T") + "Z");
  const fmtDateTime = (s) => parseDate(s).toLocaleString("it-IT", { timeZone: "Europe/Rome", day: "2-digit", month: "2-digit", year: "numeric", hour: "2-digit", minute: "2-digit" });
  const fmtMonth = (m) => new Date(m + "-01T12:00:00Z").toLocaleDateString("it-IT", { month: "short", year: "numeric", timeZone: "UTC" });
  const fmtDay = (d) => new Date(d + "T12:00:00Z").toLocaleDateString("it-IT", { day: "2-digit", month: "short", timeZone: "UTC" });

  function el(tag, props = {}, children = []) {
    const node = document.createElement(tag);
    for (const [k, v] of Object.entries(props)) {
      if (k === "class") node.className = v; else if (k === "text") node.textContent = v; else node.setAttribute(k, v);
    }
    for (const c of [].concat(children)) node.append(c);
    return node;
  }

  async function api(path) {
    const res = await fetch(path, { credentials: "same-origin" });
    if (res.status === 401) { location.href = "/login"; throw new Error("sessione scaduta"); }
    if (!res.ok) throw new Error("Errore " + res.status);
    return res.json();
  }

  const css = (name) => getComputedStyle(document.documentElement).getPropertyValue(name).trim();
  function chartDefaults() {
    Chart.defaults.color = css("--muted");
    Chart.defaults.borderColor = css("--border");
    Chart.defaults.font.family = css("--font");
  }
  function draw(id, config) {
    if (charts[id]) charts[id].destroy();
    charts[id] = new Chart($(id), config);
  }
  const moneyTick = (v) => eur.format(v / 100);

  function kpi(label, value, accent) {
    return el("div", { class: "kpi" + (accent ? " accent" : "") }, [el("span", { text: label }), el("strong", { text: value })]);
  }

  function renderOverview() {
    const acts = summary.activities;
    const sum = (k) => acts.reduce((a, x) => a + x[k], 0);
    const revenue = sum("revenue"), paid = sum("paid"), due = sum("due"), reports = sum("reports");
    $("kpis").replaceChildren(
      kpi("Fatturato totale", money(revenue), true), kpi("Tasse pagate", money(paid)),
      kpi("Tasse da pagare", money(due)), kpi("Report registrati", String(reports)));

    const cards = acts.map((a, i) => {
      const pct = a.paid + a.due ? Math.round((a.paid / (a.paid + a.due)) * 100) : 0;
      const bar = el("i"); bar.style.width = pct + "%";
      const dot = el("span", { class: "dot" }); dot.style.background = PALETTE[i % PALETTE.length];
      return el("article", { class: "act" }, [
        el("div", { class: "act-head" }, [dot, el("strong", { text: a.name }),
          el("span", { class: "pill " + (a.due > 0 ? "pill-warn" : "pill-ok"), text: a.due > 0 ? "Tasse da pagare" : (a.reports ? "In regola" : "Nessun dato") })]),
        el("div", { class: "act-revenue", text: money(a.revenue) }),
        el("dl", {}, [el("dt", { text: "Tasse pagate" }), el("dd", { text: money(a.paid) }),
          el("dt", { text: "Tasse da pagare" }), el("dd", { text: money(a.due) }),
          el("dt", { text: "Report" }), el("dd", { text: String(a.reports) })]),
        el("div", { class: "bar", title: pct + "% delle tasse pagato" }, [bar]),
        el("small", { text: a.last ? "Ultimo report: " + fmtDateTime(a.last) : "Nessun report registrato" }),
      ]);
    });
    $("activities").replaceChildren(...cards);

    chartDefaults();
    const months = [...new Set(summary.monthly.map((m) => m.month))].sort();
    $("empty-monthly").hidden = months.length > 0;
    $("chart-monthly").parentElement.hidden = months.length === 0;
    if (months.length) {
      draw("chart-monthly", {
        type: "bar",
        data: { labels: months.map(fmtMonth), datasets: acts.map((a, i) => ({
          label: a.name, backgroundColor: PALETTE[i % PALETTE.length], borderRadius: 4,
          data: months.map((m) => (summary.monthly.find((x) => x.month === m && x.id === a.id) || { revenue: 0 }).revenue) })) },
        options: { maintainAspectRatio: false, scales: { x: { stacked: true, grid: { display: false } }, y: { stacked: true, ticks: { callback: moneyTick } } },
          plugins: { legend: { position: "bottom", labels: { boxWidth: 10, usePointStyle: true } }, tooltip: { callbacks: { label: (c) => c.dataset.label + ": " + moneyTick(c.parsed.y) } } } },
      });
    } else if (charts["chart-monthly"]) { charts["chart-monthly"].destroy(); delete charts["chart-monthly"]; }

    const hasShare = revenue > 0;
    $("empty-share").hidden = hasShare; $("chart-share").parentElement.hidden = !hasShare;
    if (hasShare) {
      draw("chart-share", {
        type: "doughnut",
        data: { labels: acts.map((a) => a.name), datasets: [{ data: acts.map((a) => a.revenue), backgroundColor: PALETTE, borderColor: css("--surface"), borderWidth: 3 }] },
        options: { maintainAspectRatio: false, cutout: "66%", plugins: { legend: { position: "bottom", labels: { boxWidth: 10, usePointStyle: true } }, tooltip: { callbacks: { label: (c) => c.label + ": " + moneyTick(c.parsed) } } } },
      });
    } else if (charts["chart-share"]) { charts["chart-share"].destroy(); delete charts["chart-share"]; }

    const daily = summary.daily;
    $("empty-daily").hidden = daily.length > 0; $("chart-daily").parentElement.hidden = daily.length === 0;
    if (daily.length) {
      draw("chart-daily", {
        type: "line",
        data: { labels: daily.map((d) => fmtDay(d.day)), datasets: [
          { label: "Fatturato", data: daily.map((d) => d.revenue), borderColor: PALETTE[0], backgroundColor: PALETTE[0] + "22", fill: true, tension: .3, pointRadius: 3 },
          { label: "Tassa 5%", data: daily.map((d) => d.tax), borderColor: PALETTE[2], tension: .3, pointRadius: 3 }] },
        options: { maintainAspectRatio: false, scales: { x: { grid: { display: false } }, y: { ticks: { callback: moneyTick } } },
          plugins: { legend: { position: "bottom", labels: { boxWidth: 10, usePointStyle: true } }, tooltip: { callbacks: { label: (c) => c.dataset.label + ": " + moneyTick(c.parsed.y) } } } },
      });
    } else if (charts["chart-daily"]) { charts["chart-daily"].destroy(); delete charts["chart-daily"]; }
  }

  const filterQuery = () => {
    const p = new URLSearchParams();
    for (const [k, v] of new FormData($("filters"))) if (v) p.set(k, v);
    return p;
  };

  async function loadReports() {
    const q = filterQuery(); q.set("limit", PAGE); q.set("offset", offset);
    const data = await api("/api/reports?" + q);
    total = data.total;
    $("export").href = "/api/export.csv" + (filterQuery().toString() ? "?" + filterQuery() : "");
    $("report-sums").replaceChildren(kpi("Fatturato", money(data.sums.revenue)), kpi("Tasse pagate", money(data.sums.paid)), kpi("Tasse da pagare", money(data.sums.due)), kpi("Report trovati", String(total)));
    $("rows").replaceChildren(...data.rows.map((r) => el("tr", {}, [
      el("td", { text: "#" + r.id }), el("td", { text: fmtDateTime(r.created_at) }), el("td", { text: r.activity }),
      el("td", { class: "num", text: money(r.revenue) }), el("td", { class: "num", text: money(r.tax) }),
      el("td", {}, [el("span", { class: "pill " + (r.paid ? "pill-ok" : "pill-warn"), text: r.paid ? "Pagata" : "Da pagare" })]),
      el("td", { text: r.user })])));
    $("empty-rows").hidden = data.rows.length > 0;
    const from = total ? offset + 1 : 0, to = Math.min(offset + PAGE, total);
    $("pager-info").textContent = from + "–" + to + " di " + total;
    $("prev").disabled = offset === 0; $("next").disabled = offset + PAGE >= total;
  }

  async function loadSummary() {
    summary = await api("/api/summary");
    const sel = $("f-activity");
    if (sel.options.length === 1) for (const a of summary.activities) sel.append(new Option(a.name, a.id));
  }

  async function show() {
    const view = location.hash.startsWith("#/report") ? "reports" : "overview";
    document.querySelectorAll("[data-nav]").forEach((a) => a.classList.toggle("active", a.dataset.nav === view));
    $("view-overview").hidden = view !== "overview"; $("view-reports").hidden = view !== "reports";
    $("page-title").textContent = view === "overview" ? "Panoramica" : "Report";
    $("page-sub").textContent = view === "overview" ? "Fatturato e tasse di tutte le attività N&O" : "Tutti i report contabili registrati";
    try {
      if (!summary) await loadSummary();
      if (view === "overview") renderOverview(); else await loadReports();
      $("updated").textContent = "Aggiornato alle " + new Date().toLocaleTimeString("it-IT", { hour: "2-digit", minute: "2-digit", timeZone: "Europe/Rome" });
    } catch (e) { $("updated").textContent = e.message; }
  }

  $("refresh").addEventListener("click", async () => { summary = null; await show(); });
  $("filters").addEventListener("submit", (e) => { e.preventDefault(); offset = 0; loadReports(); });
  $("reset").addEventListener("click", () => setTimeout(() => { offset = 0; loadReports(); }));
  $("prev").addEventListener("click", () => { offset = Math.max(0, offset - PAGE); loadReports(); });
  $("next").addEventListener("click", () => { offset += PAGE; loadReports(); });
  window.addEventListener("hashchange", show);
  matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => summary && !$("view-overview").hidden && renderOverview());
  function renderAccount(m) {
    $("acc-name").textContent = m.name;
    $("acc-user").textContent = m.discord && m.username ? "@" + m.username : "Accesso con password";
    $("acc-role").textContent = m.role || "—";
    $("acc-exp").textContent = "fino alle " + new Date(m.expires * 1000).toLocaleTimeString("it-IT", { hour: "2-digit", minute: "2-digit", timeZone: "Europe/Rome" });
    const box = $("acc-avatar");
    const initial = () => { box.replaceChildren(document.createTextNode((m.name || "?").trim().charAt(0).toUpperCase())); };
    if (m.avatar) {
      const img = el("img", { alt: "", src: m.avatar, referrerpolicy: "no-referrer" });
      img.addEventListener("error", initial);
      box.replaceChildren(img);
    } else initial();
  }
  api("/api/me").then(renderAccount).catch(() => {});

  const THEMES = ["auto", "light", "dark"], LABEL = { auto: "Auto", light: "Chiaro", dark: "Scuro" };
  const currentTheme = () => document.documentElement.dataset.theme || "auto";
  const syncTheme = () => { $("theme").textContent = "◐ " + LABEL[currentTheme()]; };
  $("theme").addEventListener("click", () => {
    const next = THEMES[(THEMES.indexOf(currentTheme()) + 1) % THEMES.length];
    if (next === "auto") delete document.documentElement.dataset.theme; else document.documentElement.dataset.theme = next;
    try { next === "auto" ? localStorage.removeItem("no-theme") : localStorage.setItem("no-theme", next); } catch (e) {}
    syncTheme();
    if (summary && !$("view-overview").hidden) renderOverview();
  });
  syncTheme();
  show();
})();
