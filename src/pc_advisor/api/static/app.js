"use strict";

const SEVERITY = {
  info: { icon: "info", label: "Informação" },
  warn: { icon: "warn", label: "Atenção" },
  blocker: { icon: "blocker", label: "Impede o upgrade" },
};
const COMPONENT = {
  cpu: "Processador", gpu: "Placa de vídeo", ram: "Memória RAM",
  storage: "Armazenamento", motherboard: "Placa-mãe", psu: "Fonte",
};
const TIER_COINS = { "$": 1, "$$": 2, "$$$": 3 };
const TIERS = {
  "$": "$ (econômica)", "$$": "$$ (intermediária)", "$$$": "$$$ (topo)",
};

const MISSING_LABELS = {
  "cpu.model": "modelo do processador",
  "cpu.cores": "núcleos do processador",
  "cpu.threads": "threads do processador",
  "memory.total_gb": "total de memória",
  "memory.modules": "pentes de memória (requer root)",
  "memory.speed_mhz": "velocidade da memória (requer root)",
  "memory.channels": "canais de memória (requer root)",
  "board.vendor": "fabricante da placa-mãe",
  "board.model": "modelo da placa-mãe",
  gpus: "placa de vídeo",
  storage: "armazenamento (SSD/HD)",
};
const PSU_KEY = "psu_watts";

// Ícones: caminhos SVG próprios (24x24, traço), montados com createElementNS.
const ICONS = {
  cpu: ["M7 6h10a1 1 0 0 1 1 1v10a1 1 0 0 1-1 1H7a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1z",
    "M9.5 9.5h5v5h-5z", "M9 2v4M15 2v4M9 18v4M15 18v4M2 9h4M2 15h4M18 9h4M18 15h4"],
  gpu: ["M3 7h18a1 1 0 0 1 1 1v8a1 1 0 0 1-1 1H3a1 1 0 0 1-1-1V8a1 1 0 0 1 1-1z",
    "M9 9.2a2.8 2.8 0 1 0 0 5.6 2.8 2.8 0 0 0 0-5.6z", "M16.5 10.5a1.5 1.5 0 1 0 0 3 1.5 1.5 0 0 0 0-3z",
    "M5 17v3"],
  ram: ["M3 8h18a1 1 0 0 1 1 1v6a1 1 0 0 1-1 1H3a1 1 0 0 1-1-1V9a1 1 0 0 1 1-1z",
    "M6 11v2M10 11v2M14 11v2M18 11v2", "M5 16v2M9 16v2M13 16v2M17 16v2"],
  storage: ["M5 4h14a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2z",
    "M12 9.5a2.5 2.5 0 1 0 0 5 2.5 2.5 0 0 0 0-5z", "M7 7.5h.01"],
  motherboard: ["M5 3h14a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2z",
    "M7 7h4v4H7z", "M14 7h3M14 11h3M7 15h10"],
  psu: ["M13 2 4 14h7l-1 8 9-12h-7z"],
  logo: ["M13 2 4 14h7l-1 8 9-12h-7z"],
  info: ["M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18z", "M12 11v5", "M12 8h.01"],
  warn: ["M12 3 2 20h20z", "M12 10v4", "M12 17h.01"],
  blocker: ["M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18z", "M9 9l6 6M15 9l-6 6"],
  ok: ["M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18z", "M8 12.5l3 3 5-6"],
  up: ["M12 19V5", "M6 11l6-6 6 6"],
};
const SVG_NS = "http://www.w3.org/2000/svg";

function icon(name) {
  const svg = document.createElementNS(SVG_NS, "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("fill", "none");
  svg.setAttribute("stroke", "currentColor");
  svg.setAttribute("stroke-width", "1.8");
  svg.setAttribute("stroke-linecap", "round");
  svg.setAttribute("stroke-linejoin", "round");
  svg.setAttribute("aria-hidden", "true");
  for (const d of ICONS[name] || []) {
    const path = document.createElementNS(SVG_NS, "path");
    path.setAttribute("d", d);
    svg.appendChild(path);
  }
  return svg;
}

function missingLabel(key) {
  return Object.prototype.hasOwnProperty.call(MISSING_LABELS, key) ? MISSING_LABELS[key] : key;
}

function el(tag, className, text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined) node.textContent = text;
  return node;
}

function clear(node) {
  while (node.firstChild) node.removeChild(node.firstChild);
}

function formatDate(iso) {
  const [y, m, d] = String(iso).split("-");
  return d && m && y ? d + "/" + m + "/" + y : String(iso);
}

let report = null;
let selected = null;
let activeTab = null;

function tabsFor(rec) {
  const tabs = [];
  if (rec.best_now) tabs.push({ id: "best", label: "Melhor agora", options: [rec.best_now] });
  if (rec.longevity) tabs.push({ id: "long", label: "Para durar anos", options: [rec.longevity] });
  if (rec.alternatives.length) {
    tabs.push({ id: "alt", label: "Outras opções (" + rec.alternatives.length + ")", options: rec.alternatives });
  }
  return tabs;
}

function renderDependencies(deps) {
  const list = el("ul", "deps");
  if (!deps.length) {
    const li = el("li", "sev-ok");
    li.appendChild(icon("ok"));
    li.appendChild(el("span", "", "Nenhuma dependência conhecida na base."));
    list.appendChild(li);
    return list;
  }
  for (const dep of deps) {
    const key = SEVERITY[dep.severity] ? dep.severity : "info";
    const sev = SEVERITY[key];
    const li = el("li", "sev-" + key);
    const mark = icon(sev.icon);
    mark.setAttribute("aria-label", sev.label);
    mark.removeAttribute("aria-hidden");
    li.appendChild(mark);
    const body = el("span", "", dep.message_pt);
    if (dep.suggest && dep.suggest.length) {
      body.appendChild(el("em", "suggest", "Sugestão: " + dep.suggest.join(", ") + "."));
    }
    li.appendChild(body);
    list.appendChild(li);
  }
  return list;
}

function row(label, value) {
  const wrap = el("div", "row");
  wrap.appendChild(el("dt", "", label));
  const dd = el("dd");
  if (typeof value === "string") dd.textContent = value;
  else dd.appendChild(value);
  wrap.appendChild(dd);
  return wrap;
}

function renderOption(opt) {
  const box = el("div", "panel");
  box.appendChild(el("h3", "", opt.name));
  const rows = el("dl", "rows");
  const price = el("span");
  const coins = el("span", "coins");
  coins.setAttribute("aria-label", "Faixa de preço " + (TIERS[opt.price_tier] || opt.price_tier));
  const filled = TIER_COINS[opt.price_tier] || 0;
  for (let i = 0; i < 3; i++) coins.appendChild(el("span", i < filled ? "coin on" : "coin"));
  price.appendChild(coins);
  price.appendChild(document.createTextNode(TIERS[opt.price_tier] || opt.price_tier));
  rows.appendChild(row("Faixa de preço", price));
  rows.appendChild(row("Ganho esperado", opt.expected_gain));
  rows.appendChild(row("O que precisa junto", renderDependencies(opt.dependencies)));
  box.appendChild(rows);
  return box;
}

function renderTiles() {
  if (viewer) viewer.select(selected);
  const tiles = document.getElementById("tiles");
  clear(tiles);
  for (const rec of report.recommendations) {
    const item = el("button", "nav");
    item.type = "button";
    item.setAttribute("aria-pressed", String(rec.component === selected));
    item.appendChild(icon(rec.component));
    item.appendChild(el("span", "", COMPONENT[rec.component] || rec.component));
    const has = rec.best_now || rec.longevity || rec.alternatives.length;
    const dot = el("span", has ? "dot" : "dot none");
    dot.title = has ? "Há opções de troca" : "Sem upgrade melhor";
    item.appendChild(dot);
    item.addEventListener("click", () => {
      selected = rec.component;
      activeTab = null;
      renderTiles();
      renderDetail();
    });
    tiles.appendChild(item);
  }
}

function renderDetail() {
  const box = document.getElementById("detail");
  clear(box);
  const rec = report.recommendations.find((r) => r.component === selected);
  if (!rec) return;
  document.getElementById("title").textContent = COMPONENT[rec.component] || rec.component;
  document.getElementById("subtitle").textContent = rec.current_note;

  const tabs = tabsFor(rec);
  if (!tabs.length) {
    box.style.display = "block";
    box.appendChild(el("p", "empty", "Nenhum upgrade a sugerir para esta peça."));
    return;
  }
  box.style.display = "";
  if (!tabs.some((t) => t.id === activeTab)) activeTab = tabs[0].id;
  const bar = el("div", "subnav");
  bar.setAttribute("role", "tablist");
  for (const tab of tabs) {
    const btn = el("button", "tab", tab.label);
    btn.type = "button";
    btn.setAttribute("role", "tab");
    btn.setAttribute("aria-selected", String(tab.id === activeTab));
    btn.addEventListener("click", () => {
      activeTab = tab.id;
      renderDetail();
    });
    bar.appendChild(btn);
  }
  box.appendChild(bar);
  const opts = el("div", "opts");
  const current = tabs.find((t) => t.id === activeTab);
  for (const opt of current.options) opts.appendChild(renderOption(opt));
  box.appendChild(opts);
}

function render(data) {
  report = data;
  const status = document.getElementById("status");
  status.hidden = false;
  status.className = "chip";
  status.textContent = "Base de dados de " + formatDate(data.db_updated);

  const missing = document.getElementById("missing");
  clear(missing);
  const unreadable = data.missing.filter((key) => key !== PSU_KEY).map(missingLabel);
  const psuMissing = data.missing.includes(PSU_KEY);
  missing.hidden = !unreadable.length && !psuMissing;
  if (unreadable.length) {
    const line = el("p", "");
    line.appendChild(el("strong", "", "Peças que não consegui ler: "));
    line.appendChild(document.createTextNode(unreadable.join(", ") + "."));
    missing.appendChild(line);
  }
  if (psuMissing) {
    missing.appendChild(el("p", "", "Potência da fonte não informada."));
  }

  const bn = document.getElementById("bottlenecks");
  clear(bn);
  bn.hidden = !data.bottlenecks.length;
  for (const text of data.bottlenecks) {
    const row = el("div", "bn");
    row.appendChild(icon("warn"));
    row.appendChild(el("span", "", text));
    bn.appendChild(row);
  }

  const known = data.recommendations.map((r) => r.component);
  if (!known.includes(selected)) {
    const first = data.recommendations.find((r) => r.best_now) || data.recommendations[0];
    selected = first ? first.component : null;
    activeTab = null;
  }
  renderTiles();
  renderDetail();
}

function showError(message) {
  const status = document.getElementById("status");
  status.hidden = false;
  status.className = "chip error";
  status.textContent = message;
}

let inflight = null;

async function load() {
  if (inflight) inflight.abort();
  const controller = new AbortController();
  inflight = controller;
  const scenario = document.getElementById("scenario").value;
  const watts = document.getElementById("psu-watts").value.trim();
  const params = new URLSearchParams({ scenario });
  if (watts) params.set("psu_watts", watts);
  const maxTier = document.getElementById("max-tier").value;
  if (maxTier) params.set("max_tier", maxTier);
  const gpuVendor = document.getElementById("gpu-vendor").value;
  if (gpuVendor) params.set("gpu_vendor", gpuVendor);
  if (document.getElementById("only-compatible").checked) params.set("only_compatible", "true");
  const status = document.getElementById("status");
  status.hidden = false;
  status.className = "chip";
  status.textContent = "Analisando o seu PC…";
  try {
    const res = await fetch("/api/report?" + params.toString(), { signal: controller.signal });
    if (inflight !== controller) return;
    if (!res.ok) {
      showError(
        res.status === 422
          ? "Valor inválido. A potência da fonte deve ficar entre 200 e 2000 W."
          : "Não foi possível gerar o relatório (erro " + res.status + ").",
      );
      return;
    }
    const data = await res.json();
    if (inflight !== controller) return;
    render(data);
  } catch (error) {
    if (error && error.name === "AbortError") return;
    showError("Não foi possível falar com o PC Advisor. Ele ainda está rodando?");
  }
}

let viewer = null;
async function startViewer() {
  const holder = document.getElementById("viewer");
  try {
    const mod = await import("/pc3d.js");
    viewer = mod.createViewer(holder, (name) => {
      selected = name;
      activeTab = null;
      renderTiles();
      renderDetail();
    });
  } catch (error) {
    viewer = null;
  }
  if (!viewer) {
    holder.appendChild(el("p", "viewer-fallback", "Não consegui abrir a visão 3D neste navegador."));
    return;
  }
  viewer.select(selected);
  const btn = document.getElementById("explode");
  btn.addEventListener("click", () => {
    const on = btn.getAttribute("aria-pressed") !== "true";
    btn.setAttribute("aria-pressed", String(on));
    btn.textContent = on ? "Juntar peças" : "Separar peças";
    viewer.setExploded(on);
  });
}

document.getElementById("logo").appendChild(icon("logo"));
document.getElementById("controls").addEventListener("submit", (event) => {
  event.preventDefault();
  load();
startViewer();
});
for (const id of ["scenario", "max-tier", "gpu-vendor", "only-compatible"]) {
  document.getElementById(id).addEventListener("change", load);
}
document.getElementById("psu-watts").addEventListener("change", load);
load();
startViewer();
