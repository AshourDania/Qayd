/* Reports page: draws the gold tables from /reports/data.
   Needs app.js first (escapeHtml, formatAmount). */

const reportEl = document.getElementById("report");
const metaEl = document.getElementById("meta");
document.getElementById("today").textContent = new Date().toLocaleDateString("en-GB");

const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];
const LANGUAGES = { ar: ["Arabic", "عربي"], en: ["English", "إنجليزي"] };
const SOURCES = { pdf: ["PDF", "PDF"], image: ["Scanned image", "صورة ممسوحة"] };

let report = null;
let currency = null;

const compact = new Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: 1 });
const whole = new Intl.NumberFormat("en-US");

function bi(en, ar) {
  return `${escapeHtml(en)} <span class="ar">${escapeHtml(ar)}</span>`;
}

function monthKey(isoDate) {
  return isoDate.slice(0, 7); // "2024-03"
}

function monthLabel(key) {
  const [year, month] = key.split("-");
  return `${MONTHS[Number(month) - 1]} ${year}`;
}

/* Every month from the first to the last, so a month without invoices
   shows as a gap instead of disappearing from the time axis. */
function fillMonths(rows) {
  if (!rows.length) return [];
  const byMonth = new Map(rows.map((row) => [monthKey(row.month), row]));
  const keys = [...byMonth.keys()].sort();
  let [year, month] = keys[0].split("-").map(Number);
  const [lastYear, lastMonth] = keys[keys.length - 1].split("-").map(Number);
  const filled = [];
  while (year < lastYear || (year === lastYear && month <= lastMonth)) {
    const key = `${year}-${String(month).padStart(2, "0")}`;
    filled.push({ key, row: byMonth.get(key) || null });
    month += 1;
    if (month > 12) { month = 1; year += 1; }
  }
  return filled;
}

function niceMax(value) {
  if (value <= 0) return 1;
  const power = 10 ** Math.floor(Math.log10(value));
  const step = [1, 2, 2.5, 5, 10].find((s) => s * power >= value);
  return step * power;
}

function section(number, en, ar, lead, body) {
  return `
    <section class="report-section">
      <h2><span class="no">§${number}</span>${bi(en, ar)}</h2>
      <p class="lead">${lead}</p>
      ${body}
    </section>`;
}

function renderSummary() {
  const vatRows = report.monthly_vat.filter((row) => row.currency === currency);
  const silver = report.silver_by_currency.find((row) => row.currency === currency) || {};
  const sum = (field) => vatRows.reduce((total, row) => total + (row[field] || 0), 0);
  const arabicImages = report.extraction_quality.find(
    (row) => row.language === "ar" && row.source_type === "image");
  return `
    <div class="tally">
      <div class="ok"><div class="n">${formatAmount(sum("vat_amount"))}</div><div class="t">VAT paid, ${escapeHtml(currency)} · <span class="ar">الضريبة المدفوعة</span></div></div>
      <div><div class="n">${formatAmount(sum("gross_amount"))}</div><div class="t">Spend incl. VAT · <span class="ar">الإنفاق شامل الضريبة</span></div></div>
      <div><div class="n">${whole.format(silver.invoices || 0)}</div><div class="t">Clean invoices · <span class="ar">فواتير نظيفة</span></div></div>
      <div class="rate"><div class="n">${arabicImages ? arabicImages.success_rate_pct.toFixed(1) + "%" : "—"}</div><div class="t">Arabic scans read · <span class="ar">قراءة الصور العربية</span></div></div>
    </div>`;
}

function renderVatChart() {
  const rows = report.monthly_vat.filter((row) => row.currency === currency);
  if (!rows.length) return '<p class="empty">No tax invoices in this currency.</p>';
  const months = fillMonths(rows);
  const top = niceMax(Math.max(...rows.map((row) => row.vat_amount)));
  const grid = [0, 0.5, 1].map((share) =>
    `<div class="grid" style="bottom:${share * 100}%"><span>${compact.format(top * share)}</span></div>`).join("");
  const columns = months.map(({ key, row }, index) => {
    const height = row ? (100 * row.vat_amount) / top : 0;
    return `<div class="col${row ? "" : " none"}" data-index="${index}">
      <div class="bar" style="height:${height}%"></div></div>`;
  }).join("");
  // Year labels under the first month of each year (and the very first month).
  // Labels closer than 9% of the width to the previous one are skipped so they never overlap.
  let lastLabel = -100;
  const labels = months.map(({ key }, index) => {
    if (index !== 0 && !key.endsWith("-01")) return "";
    const left = ((index + 0.5) / months.length) * 100;
    if (left - lastLabel < 9) return "";
    lastLabel = left;
    return `<span style="left:${left}%">${index === 0 ? monthLabel(key) : key.slice(0, 4)}</span>`;
  }).join("");

  const table = rows.map((row) => `
    <tr>
      <td class="mono">${monthLabel(monthKey(row.month))}</td>
      <td class="num">${whole.format(row.invoices)}</td>
      <td class="num">${formatAmount(row.net_amount)}</td>
      <td class="num">${formatAmount(row.vat_amount)}</td>
      <td class="num">${formatAmount(row.gross_amount)}</td>
      <td class="num">${(100 * row.effective_vat_rate).toFixed(1)}%</td>
    </tr>`).join("");

  return `
    <div class="chart" id="vat-chart">
      <div class="chart-body">
        <div class="plot">${grid}${columns}</div>
        <div class="xaxis">${labels}</div>
        <div class="tooltip hidden" id="tooltip"></div>
      </div>
    </div>
    <details class="table-view">
      <summary>Show the numbers as a table · <span class="ar">عرض الأرقام كجدول</span></summary>
      <div class="ledger static">
        <table class="list">
          <thead><tr>
            <th>Month<span class="ar">الشهر</span></th>
            <th class="num">Invoices<span class="ar">الفواتير</span></th>
            <th class="num">Net<span class="ar">قبل الضريبة</span></th>
            <th class="num">VAT<span class="ar">الضريبة</span></th>
            <th class="num">Gross<span class="ar">الإجمالي</span></th>
            <th class="num">Rate<span class="ar">النسبة</span></th>
          </tr></thead>
          <tbody>${table}</tbody>
        </table>
      </div>
    </details>`;
}

function wireVatChart() {
  const chart = document.getElementById("vat-chart");
  if (!chart) return;
  const rows = report.monthly_vat.filter((row) => row.currency === currency);
  const months = fillMonths(rows);
  const body = chart.querySelector(".chart-body");
  const plot = chart.querySelector(".plot");
  const tip = document.getElementById("tooltip");
  chart.querySelectorAll(".col").forEach((col) => {
    col.addEventListener("mouseenter", () => {
      const { key, row } = months[Number(col.dataset.index)];
      tip.innerHTML = row
        ? `<b>${monthLabel(key)}</b><br>VAT ${formatAmount(row.vat_amount)} ${escapeHtml(currency)}<br>${row.invoices} invoice${row.invoices === 1 ? "" : "s"}`
        : `<b>${monthLabel(key)}</b><br>No invoices`;
      const bar = col.querySelector(".bar");
      const left = col.offsetLeft + col.offsetWidth / 2;
      const top = plot.offsetTop + plot.offsetHeight - bar.offsetHeight;
      const edge = Math.min(Math.max(left, 70), body.offsetWidth - 70);
      tip.style.left = `${edge}px`;
      tip.style.top = `${top}px`;
      tip.classList.remove("hidden");
    });
    col.addEventListener("mouseleave", () => tip.classList.add("hidden"));
  });
}

function renderSuppliers() {
  const rows = report.top_suppliers.filter((row) => row.currency === currency);
  if (!rows.length) return '<p class="empty">No suppliers in this currency.</p>';
  const most = Math.max(...rows.map((row) => row.total_spend));
  const body = rows.map((row) => `
    <tr>
      <td class="mono rank">${row.spend_rank}</td>
      <td class="wrap" dir="auto">${escapeHtml(row.supplier)}</td>
      <td class="mono">${escapeHtml(row.supplier_tax_id || "—")}</td>
      <td class="num">${whole.format(row.invoices)}</td>
      <td class="num"><span class="inline-bar"><i style="width:${(100 * row.total_spend) / most}%"></i></span><span class="fig">${formatAmount(row.total_spend)}</span></td>
      <td class="num">${formatAmount(row.total_vat)}</td>
      <td class="mono">${escapeHtml(row.last_invoice || "")}</td>
    </tr>`).join("");
  return `
    <div class="ledger static">
      <table class="list">
        <thead><tr>
          <th>#<span class="ar">الترتيب</span></th>
          <th>Supplier<span class="ar">المورد</span></th>
          <th>VAT no.<span class="ar">الرقم الضريبي</span></th>
          <th class="num">Invoices<span class="ar">الفواتير</span></th>
          <th class="num spend">Spend<span class="ar">الإنفاق</span></th>
          <th class="num">VAT<span class="ar">الضريبة</span></th>
          <th>Last invoice<span class="ar">آخر فاتورة</span></th>
        </tr></thead>
        <tbody>${body}</tbody>
      </table>
    </div>`;
}

function renderQuality() {
  const body = report.extraction_quality.map((row) => {
    const [languageEn, languageAr] = LANGUAGES[row.language] || [row.language, ""];
    const [sourceEn, sourceAr] = SOURCES[row.source_type] || [row.source_type, ""];
    return `
    <tr>
      <td>${escapeHtml(languageEn)} · ${escapeHtml(sourceEn)}<span class="ar sub">${escapeHtml(languageAr)} · ${escapeHtml(sourceAr)}</span></td>
      <td class="num">${whole.format(row.files)}</td>
      <td class="num">${whole.format(row.parsed)}</td>
      <td class="num">${whole.format(row.validation_failed)}</td>
      <td class="num">${whole.format(row.extraction_failed)}</td>
      <td class="num"><span class="rate-bar"><i style="width:${row.success_rate_pct}%"></i></span><span class="fig">${row.success_rate_pct.toFixed(1)}%</span></td>
    </tr>`;
  }).join("");
  return `
    <div class="ledger static">
      <table class="list">
        <thead><tr>
          <th>Invoices<span class="ar">نوع الفواتير</span></th>
          <th class="num">Files<span class="ar">الملفات</span></th>
          <th class="num">Accepted<span class="ar">مقبولة</span></th>
          <th class="num">Check<span class="ar">تحتاج مراجعة</span></th>
          <th class="num">Unreadable<span class="ar">غير مقروءة</span></th>
          <th class="num spend">Success rate<span class="ar">نسبة النجاح</span></th>
        </tr></thead>
        <tbody>${body}</tbody>
      </table>
    </div>`;
}

function renderMeta() {
  const currencies = [...new Set(report.monthly_vat.map((row) => row.currency))].sort().reverse();
  const loaded = report.loaded_at ? new Date(report.loaded_at).toLocaleString("en-GB") : "unknown";
  const buttons = currencies.map((code) =>
    `<button type="button" data-currency="${escapeHtml(code)}" class="${code === currency ? "active" : ""}">${escapeHtml(code)}</button>`).join("");
  metaEl.innerHTML = `
    <span>Source <b>${escapeHtml(report.source)}</b></span>
    <span>Data as of <b>${escapeHtml(loaded)}</b></span>
    <span class="currency-pick">Currency <span class="currency">${buttons}</span></span>`;
  metaEl.querySelectorAll("button[data-currency]").forEach((button) =>
    button.addEventListener("click", () => { currency = button.dataset.currency; render(); }));
}

function render() {
  renderMeta();
  reportEl.innerHTML =
    renderSummary() +
    section(1, "VAT by month", "الضريبة الشهرية",
      `From <code>gold_monthly_vat</code>: VAT on tax invoices, per month, in ${escapeHtml(currency)}. Hover a bar for the month.`,
      renderVatChart()) +
    section(2, "Top suppliers", "أكبر الموردين",
      `From <code>gold_top_suppliers</code>: who we spend the most with, in ${escapeHtml(currency)}.`,
      renderSuppliers()) +
    section(3, "Reading quality", "جودة القراءة",
      "From <code>gold_extraction_quality</code>: how many invoices the pipeline could read, all currencies.",
      renderQuality());
  wireVatChart();
}

async function load() {
  try {
    const response = await fetch("/reports/data");
    const data = await response.json();
    if (!response.ok) {
      reportEl.innerHTML = `<div class="notice">${escapeHtml(data.detail || "The report could not be loaded.")}</div>`;
      return;
    }
    report = data;
    const currencies = report.monthly_vat.map((row) => row.currency);
    currency = currencies.includes("SAR") ? "SAR" : currencies[0] || "SAR";
    render();
  } catch (error) {
    reportEl.innerHTML = `<div class="notice">Could not reach the API: ${escapeHtml(error.message)}</div>`;
  }
}

load();
