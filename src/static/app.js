// Shared helpers for the upload page and the invoice ledger.

// Field labels in English and Arabic, like a Saudi bilingual invoice.
const LABELS = {
  invoice_number: ["Invoice no.", "رقم الفاتورة"],
  invoice_date: ["Date", "التاريخ"],
  seller: ["Seller", "البائع"],
  client: ["Client", "العميل"],
  seller_tax_id: ["Seller VAT no.", "الرقم الضريبي للبائع"],
  client_tax_id: ["Client VAT no.", "الرقم الضريبي للعميل"],
  iban: ["IBAN", "الآيبان"],
  net_total: ["Net", "قبل الضريبة"],
  vat_total: ["VAT", "الضريبة"],
  gross_total: ["Total", "الإجمالي"],
  bill_to: ["Bill to", "فاتورة إلى"],
  ship_to: ["Ship to", "الشحن إلى"],
  ship_mode: ["Ship mode", "طريقة الشحن"],
  order_id: ["Order ID", "رقم الطلب"],
  subtotal: ["Subtotal", "المجموع الفرعي"],
  discount: ["Discount", "الخصم"],
  shipping: ["Shipping", "الشحن"],
  total: ["Total", "الإجمالي"],
  balance_due: ["Balance due", "الرصيد المستحق"],
};

// The fields each invoice layout has, in the order they are printed.
const LAYOUT_FIELDS = {
  ocr: [
    "invoice_number", "invoice_date", "seller", "client", "seller_tax_id",
    "client_tax_id", "iban", "net_total", "vat_total", "gross_total",
  ],
  superstore: [
    "invoice_number", "invoice_date", "bill_to", "ship_to", "ship_mode",
    "order_id", "subtotal", "discount", "shipping", "balance_due", "total",
  ],
};

const LAYOUT_NAMES = {
  ocr: ["Tax invoice", "فاتورة ضريبية"],
  superstore: ["Store invoice", "فاتورة متجر"],
};

const TOTAL_FIELDS = new Set(["gross_total", "total"]);
const AMOUNT_FIELDS = new Set(["net_total", "vat_total", "gross_total", "subtotal", "discount", "shipping", "total", "balance_due"]);

// What each status stamp says.
const STAMPS = {
  parsed: ["Accepted", "مقبولة"],
  duplicate: ["Copy", "نسخة مكررة"],
  validation_failed: ["Check", "تحتاج مراجعة"],
  extraction_failed: ["Unreadable", "غير مقروءة"],
};

function escapeHtml(value) {
  return String(value).replace(/[&<>"']/g, (character) => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;",
    '"': "&quot;", "'": "&#39;",
  })[character]);
}

function isEmpty(value) {
  return value === null || value === undefined || value === "";
}

function hasArabic(value) {
  return /[؀-ۿ]/.test(String(value));
}

function formatAmount(value) {
  return Number(value).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

function stamp(status, small = false) {
  const [en, ar] = STAMPS[status] || [status, ""];
  return `<span class="stamp ${escapeHtml(status)}${small ? " small" : ""}">${escapeHtml(en)}<span class="ar">${escapeHtml(ar)}</span></span>`;
}

// The original file, clipped to the desk: images inline, PDFs in the
// browser's PDF viewer.
function renderPreview(fileUrl, sourceFile) {
  if (!fileUrl) return '<div class="preview"><div class="empty">No file</div></div>';
  const url = escapeHtml(fileUrl);
  const isPdf = fileUrl.toLowerCase().endsWith(".pdf");
  const view = isPdf
    ? `<iframe src="${url}#navpanes=0&view=FitH" title="Original invoice"></iframe>`
    : `<img src="${url}" alt="Original invoice" />`;
  return `<div class="preview">
      <div class="preview-label"><span>ORIGINAL · <span class="ar">الأصل</span></span><span>${escapeHtml(sourceFile || "")}</span></div>
      ${view}
      <a class="open" href="${url}" target="_blank" rel="noopener">Open in a new tab &#8599;</a>
    </div>`;
}

// One printed line: label ...... value. Fields that were not found are
// printed in red so they are easy to check against the original.
function receiptLine(key, value) {
  const [en, ar] = LABELS[key];
  const missing = isEmpty(value);
  let shown = "not found";
  if (!missing) shown = AMOUNT_FIELDS.has(key) && !isNaN(Number(value)) ? formatAmount(value) : value;
  const classes = ["line", missing ? "missing" : "", TOTAL_FIELDS.has(key) ? "total" : ""].join(" ");
  const valueClass = !missing && hasArabic(value) ? "value text" : "value";
  return `<div class="${classes}">
      <span class="label">${escapeHtml(en)}<span class="ar">${escapeHtml(ar)}</span></span>
      <span class="dots"></span>
      <span class="${valueClass}" dir="auto">${escapeHtml(shown)}</span>
    </div>`;
}

// One invoice: the original on one side, the extracted data printed as
// a receipt with a status stamp on the other.
function renderInvoice({ status, layout, source_file, file_url, qr_decoded, errors, invoice, raw_text, extracted_at, raw_object_key }) {
  invoice = invoice || {};
  const [layoutEn, layoutAr] = LAYOUT_NAMES[layout] || ["Unknown layout", "نوع غير معروف"];
  const keys = LAYOUT_FIELDS[layout] || Object.keys(LABELS).filter((key) => !isEmpty(invoice[key]));
  const readAt = extracted_at ? new Date(extracted_at).toLocaleString("en-GB") : new Date().toLocaleString("en-GB");

  let receipt = `<div class="receipt">
      <div class="receipt-head">
        <div class="title">EXTRACTED DATA<span class="ar">البيانات المستخرجة</span></div>
        <div class="sub">${escapeHtml(layoutEn)} · <span class="ar">${escapeHtml(layoutAr)}</span></div>
        <div class="sub">READ ${escapeHtml(readAt)}</div>
        <div class="chips">${qr_decoded ? '<span class="chip qr">ZATCA QR ✓ رمز الاستجابة</span>' : ""}</div>
      </div>
      ${stamp(status)}`;

  if (errors && errors.length) {
    receipt += `<div class="errors-box"><b>Needs review · يحتاج مراجعة</b><ul>` +
      errors.map((error) => `<li>${escapeHtml(error)}</li>`).join("") + "</ul></div>";
  }

  receipt += keys.map((key) => receiptLine(key, invoice[key])).join("");

  const code = (raw_object_key || source_file || "").split("/").pop();
  receipt += `<div class="barcode"></div><div class="barcode-text">${escapeHtml(code)}</div>`;

  if (raw_text) {
    receipt += "<details><summary>Show the text OCR read · النص المقروء</summary>" +
      `<pre dir="auto">${escapeHtml(raw_text)}</pre></details>`;
  }
  receipt += "</div>";

  return `<div class="side-by-side">${renderPreview(file_url, source_file)}<div>${receipt}</div></div>`;
}
