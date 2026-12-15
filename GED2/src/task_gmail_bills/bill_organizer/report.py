"""每月彙整：bills.html（帳單月報）與 bills.csv（Excel 可直接開啟）。

HTML 版面：
  刊頭（月份、各幣別合計）→ 廠商摘要卡（小計、占比）→ 明細帳（可篩選、搜尋）→ 待辦／缺件
內容全部在伺服端產生，JavaScript 只負責篩選；離線、列印都能正常顯示。
"""

from __future__ import annotations

import csv
from collections import defaultdict
from datetime import datetime
from decimal import Decimal
from html import escape
from pathlib import Path
from urllib.parse import quote

from .models import AWS, GCP, GITHUB, TWCONNECT, VENDOR_LABELS, WORKSPACE, Bill

VENDOR_ORDER = [AWS, WORKSPACE, GCP, GITHUB, TWCONNECT]
VENDOR_SLUG = {AWS: "aws", WORKSPACE: "gws", GCP: "gcp", TWCONNECT: "tw", GITHUB: "gh"}
CSV_COLUMNS = ["廠商", "日期", "類型", "編號", "幣別", "金額", "說明", "帳單期間", "檔名", "Gmail message ID"]


# ---- 金額 --------------------------------------------------------------

def _num(currency: str, amount: Decimal) -> str:
    if currency == "USD" or amount != amount.to_integral_value():
        return f"{amount:,.2f}"
    return f"{int(amount):,}"


def money(currency: str, amount: Decimal) -> str:
    return f"{currency} {_num(currency, amount)}"


def totals(bills: list[Bill]) -> dict[str, Decimal]:
    out: dict[str, Decimal] = defaultdict(Decimal)
    for b in bills:
        out[b.currency] += b.amount
    return dict(sorted(out.items(), key=lambda kv: (kv[0] != "USD", kv[0])))


def totals_text(t: dict[str, Decimal]) -> str:
    return " ＋ ".join(money(c, a) for c, a in t.items()) or "—"


# ---- CSV ---------------------------------------------------------------

def _sort_key(b: Bill):
    return (VENDOR_ORDER.index(b.vendor), b.date, b.account, b.number)


def write_csv(bills: list[Bill], path: Path) -> None:
    with path.open("w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(CSV_COLUMNS)
        for b in sorted(bills, key=_sort_key):
            w.writerow([VENDOR_LABELS[b.vendor], b.date.isoformat(), b.doc_type, b.number, b.currency,
                        str(b.amount), b.description, b.period, b.filename, b.message_id])


# ---- HTML 片段 -----------------------------------------------------------

def _amount_html(currency: str, amount: Decimal, cls: str = "amt") -> str:
    return (f'<span class="{cls}"><span class="cur">{escape(currency)}</span>'
            f'<span class="val">{escape(_num(currency, amount))}</span></span>')


def _subject(b: Bill) -> str:
    """明細帳中的主要說明：網域、帳戶或 Payer ID。"""
    if b.vendor == AWS:
        return f"帳戶 {b.account}"
    if b.vendor == GCP:
        return f"帳戶 {b.account}"
    if b.vendor == GITHUB:
        return f"帳號 {b.account}"
    if b.vendor == TWCONNECT:
        return f"LINE 官方帳號 {b.account}".strip()
    return b.account or VENDOR_LABELS[b.vendor]


def _period(b: Bill) -> str:
    if not b.period:
        return ""
    start, _, end = b.period.partition("~")
    return f"{start[5:].replace('-', '/')}–{end[5:].replace('-', '/')}"


def _notes_for(b: Bill) -> list[str]:
    if b.vendor == AWS:
        return [f"AWS {b.number}：此為 Invoice，非稅務發票；稅務發票需至 Billing Console 的 Bills 頁面下載。"]
    return []


def _masthead(month: str, bills: list[Bill], generated: str) -> str:
    year, _, mon = month.partition("-")
    t = totals(bills)
    vendors = len({b.vendor for b in bills})
    figures = "".join(
        f'<div class="figure"><dt>{escape(c)} 合計</dt><dd>{_amount_html(c, a, "big")}</dd></div>'
        for c, a in t.items()
    ) or '<div class="figure"><dt>合計</dt><dd class="big">—</dd></div>'
    return f"""
<header class="masthead">
  <div class="eyebrow"><span>帳單月報</span><span class="rule"></span><span>Bill Organizer</span></div>
  <div class="mast-grid">
    <h1><span class="yr">{escape(year)}</span><span class="mo">{escape(str(int(mon)) if mon.isdigit() else mon)}</span><span class="unit">月</span></h1>
    <dl class="figures">{figures}</dl>
  </div>
  <p class="lede">{len(bills)} 份文件・{vendors} 家廠商・產生於 {escape(generated)}・各幣別分開計算，未換匯</p>
</header>"""


def _vendor_cards(grouped: dict[str, list[Bill]], grand: dict[str, Decimal]) -> str:
    cards = []
    for v in VENDOR_ORDER:
        vb = grouped.get(v)
        if not vb:
            continue
        sub = totals(vb)
        lines = []
        for c, a in sub.items():
            share = float(a / grand[c] * 100) if grand.get(c) else 0
            lines.append(
                f'<div class="sub">{_amount_html(c, a)}'
                f'<span class="share" title="占 {escape(c)} 合計 {share:.0f}%">'
                f'<span class="bar" style="--w:{share:.1f}%"></span></span>'
                f'<span class="pct">{share:.0f}%</span></div>'
            )
        accounts = sorted({b.account for b in vb if b.account})
        acct = "、".join(accounts[:3]) + (f" 等 {len(accounts)} 個" if len(accounts) > 3 else "")
        cards.append(
            f'<article class="vcard" data-v="{VENDOR_SLUG[v]}">'
            f'<header><span class="dot"></span><h2>{escape(VENDOR_LABELS[v])}</h2>'
            f'<span class="count">{len(vb)} 份</span></header>'
            + "".join(lines)
            + (f'<p class="accts">{escape(acct)}</p>' if acct else "")
            + "</article>"
        )
    return f'<section class="vendors" aria-label="廠商摘要">{"".join(cards)}</section>'


def _ledger(grouped: dict[str, list[Bill]]) -> str:
    chips = ['<button class="chip" data-f="all" aria-pressed="true">全部</button>']
    body = []
    for v in VENDOR_ORDER:
        vb = grouped.get(v)
        if not vb:
            continue
        slug = VENDOR_SLUG[v]
        chips.append(f'<button class="chip" data-f="{slug}" aria-pressed="false">'
                     f'<span class="dot" data-v="{slug}"></span>{escape(VENDOR_LABELS[v])}</button>')
        for b in sorted(vb, key=_sort_key):
            search = " ".join([VENDOR_LABELS[v], b.doc_type, b.number, b.account, b.details, b.filename]).lower()
            file_cell = (f'<a class="file" href="{escape(quote(b.filename))}" title="{escape(b.filename)}">'
                         f'{"JSON" if b.filename.endswith(".json") else "PDF"}<span aria-hidden="true">↗</span></a>'
                         if b.filename else "")
            period = _period(b)
            body.append(
                f'<tr class="row" data-v="{slug}" data-s="{escape(search)}">'
                f'<td class="c-date" data-l="日期"><time datetime="{b.date.isoformat()}">{b.date:%m/%d}</time></td>'
                f'<td class="c-vendor" data-l="廠商"><span class="dot" data-v="{slug}"></span>{escape(VENDOR_LABELS[v])}</td>'
                f'<td class="c-desc" data-l="說明"><div class="subj">{escape(_subject(b))}</div>'
                f'<div class="detail">{escape(b.details)}</div></td>'
                f'<td class="c-doc" data-l="文件"><span class="doc">{escape(b.doc_type)}</span>'
                f'<span class="no">{escape(b.number)}</span></td>'
                f'<td class="c-period" data-l="期間">{escape(period) or "—"}</td>'
                f'<td class="c-amt" data-l="金額">{_amount_html(b.currency, b.amount)}</td>'
                f'<td class="c-file" data-l="檔案">{file_cell}</td></tr>'
            )
        sub = totals(vb)
        body.append(
            f'<tr class="subtotal" data-v="{slug}"><td colspan="5">{escape(VENDOR_LABELS[v])} 小計</td>'
            f'<td class="c-amt">{"<br>".join(_amount_html(c, a) for c, a in sub.items())}</td><td></td></tr>'
        )
    return f"""
<section class="ledger" aria-label="明細帳">
  <div class="ledger-head">
    <h2>明細帳</h2>
    <div class="tools">
      <div class="chips" role="group" aria-label="依廠商篩選">{"".join(chips)}</div>
      <label class="search"><span class="sr">搜尋</span>
        <input type="search" placeholder="搜尋編號、網域、帳戶…" autocomplete="off"></label>
    </div>
  </div>
  <div class="table-wrap">
  <table>
    <thead><tr><th>日期</th><th>廠商</th><th>說明</th><th>文件</th><th>期間</th><th class="r">金額</th><th class="r">檔案</th></tr></thead>
    <tbody>{"".join(body)}</tbody>
  </table>
  </div>
  <p class="empty" hidden>沒有符合的帳單。</p>
</section>"""


def _notes(bills: list[Bill]) -> str:
    notes = [n for b in sorted(bills, key=_sort_key) for n in _notes_for(b)]
    if not notes:
        return ""
    items = "".join(f"<li>{escape(n)}</li>" for n in notes)
    return f'<section class="notes" aria-label="待辦"><h2>待辦・缺件</h2><ul>{items}</ul></section>'


def write_html(bills: list[Bill], month: str, path: Path, generated: datetime | None = None) -> None:
    grouped: dict[str, list[Bill]] = defaultdict(list)
    for b in bills:
        grouped[b.vendor].append(b)
    when = (generated or datetime.now()).strftime("%Y-%m-%d %H:%M")
    content = (
        _masthead(month, bills, when)
        + _vendor_cards(grouped, totals(bills))
        + _ledger(grouped)
        + _notes(bills)
    )
    page = (_TEMPLATE
            .replace("%%TITLE%%", escape(f"帳單月報 {month}"))
            .replace("%%CONTENT%%", content))
    path.write_text(page, encoding="utf-8")


def write_month(bills: list[Bill], month: str, folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    write_html(bills, month, folder / "bills.html")
    write_csv(bills, folder / "bills.csv")


# ---- 版型 ---------------------------------------------------------------

_TEMPLATE = r"""<!doctype html>
<html lang="zh-Hant">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>%%TITLE%%</title>
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Noto+Serif+TC:wght@600;800&family=Noto+Sans+TC:wght@400;500;700&family=JetBrains+Mono:wght@400;500&display=swap" rel="stylesheet">
<style>
  :root {
    --paper: #f4f1ea;
    --sheet: #fbfaf6;
    --ink: #1c1b18;
    --ink-2: #4a4740;
    --muted: #8a857a;
    --rule: #d9d3c5;
    --rule-soft: #e8e3d7;
    --accent: #1f4e8c;
    --hl: #fff3c4;
    --aws: #c2570c;
    --gws: #1d7a4a;
    --gcp: #2457c5;
    --tw: #b0306a;
    --gh: #6639ba;
    --serif: "Noto Serif TC", "Songti TC", "PMingLiU", serif;
    --sans: "Noto Sans TC", -apple-system, BlinkMacSystemFont, "PingFang TC", sans-serif;
    --mono: "JetBrains Mono", ui-monospace, SFMono-Regular, Menlo, monospace;
  }
  @media (prefers-color-scheme: dark) {
    :root:not([data-theme="light"]) {
      --paper: #121210; --sheet: #1a1a17; --ink: #efece4; --ink-2: #c9c4b8; --muted: #8f8a7e;
      --rule: #34322c; --rule-soft: #282723; --accent: #8db4ff; --hl: #4a3f12;
      --aws: #f08a3c; --gws: #4fc283; --gcp: #7aa2ff; --tw: #f07aa8; --gh: #b392f0;
    }
  }
  :root[data-theme="dark"] {
    --paper: #121210; --sheet: #1a1a17; --ink: #efece4; --ink-2: #c9c4b8; --muted: #8f8a7e;
    --rule: #34322c; --rule-soft: #282723; --accent: #8db4ff; --hl: #4a3f12;
    --aws: #f08a3c; --gws: #4fc283; --gcp: #7aa2ff; --tw: #f07aa8; --gh: #b392f0;
  }
  [data-v="aws"] { --vc: var(--aws); } [data-v="gws"] { --vc: var(--gws); }
  [data-v="gcp"] { --vc: var(--gcp); } [data-v="tw"]  { --vc: var(--tw); } [data-v="gh"] { --vc: var(--gh); }

  * { box-sizing: border-box; }
  html { -webkit-text-size-adjust: 100%; }
  body { margin: 0; background: var(--paper); color: var(--ink); font: 15px/1.6 var(--sans);
         font-feature-settings: "palt"; }
  .sheet { max-width: 1080px; margin: 32px auto 64px; padding: 48px 56px 56px; background: var(--sheet);
           border: 1px solid var(--rule-soft); box-shadow: 0 1px 0 var(--rule-soft), 0 24px 48px -32px rgb(0 0 0 / .18); }
  .sr { position: absolute; width: 1px; height: 1px; overflow: hidden; clip: rect(0 0 0 0); }
  h2 { font: 700 13px/1.4 var(--sans); letter-spacing: .14em; color: var(--muted); margin: 0; }

  /* 刊頭 */
  .eyebrow { display: flex; align-items: center; gap: 14px; font: 500 12px/1 var(--sans);
             letter-spacing: .24em; text-transform: uppercase; color: var(--muted); }
  .eyebrow .rule { flex: 1; height: 1px; background: var(--rule); }
  .mast-grid { display: flex; justify-content: space-between; align-items: flex-end; gap: 32px; flex-wrap: wrap;
               padding: 28px 0 22px; border-bottom: 3px double var(--ink); }
  h1 { margin: 0; font-family: var(--serif); font-weight: 800; line-height: .9; display: flex; align-items: baseline; gap: 10px; }
  h1 .yr { font-size: 22px; font-weight: 600; color: var(--muted); letter-spacing: .08em; writing-mode: vertical-rl;
           align-self: center; margin-right: 4px; }
  h1 .mo { font-size: 112px; letter-spacing: -.04em; font-variant-numeric: lining-nums; }
  h1 .unit { font-size: 34px; }
  .figures { display: flex; gap: 40px; margin: 0; flex-wrap: wrap; }
  .figure dt { font-size: 12px; letter-spacing: .14em; color: var(--muted); margin-bottom: 6px; }
  .figure dd { margin: 0; }
  .big { font-family: var(--mono); font-size: 34px; font-weight: 500; letter-spacing: -.02em; white-space: nowrap; }
  .big .cur, .amt .cur { font-size: .5em; color: var(--muted); margin-right: .4em; letter-spacing: .06em; vertical-align: .35em; }
  .lede { margin: 12px 0 0; color: var(--muted); font-size: 13px; }

  /* 廠商摘要 */
  .vendors { display: grid; grid-template-columns: repeat(auto-fit, minmax(210px, 1fr)); gap: 0; margin: 36px 0 44px;
             border-top: 1px solid var(--rule); border-bottom: 1px solid var(--rule); }
  .vcard { padding: 18px 20px 16px; border-left: 1px solid var(--rule-soft); position: relative; }
  .vcard:first-child { border-left: 0; padding-left: 0; }
  .vcard header { display: flex; align-items: center; gap: 8px; margin-bottom: 12px; }
  .vcard h2 { color: var(--ink); letter-spacing: .04em; font-size: 14px; }
  .vcard .count { margin-left: auto; font-size: 12px; color: var(--muted); }
  .dot { width: 8px; height: 8px; border-radius: 2px; background: var(--vc); display: inline-block; flex: none; }
  .sub { display: grid; grid-template-columns: 1fr auto; align-items: center; gap: 6px 10px; margin-bottom: 8px; }
  .sub .amt { font-family: var(--mono); font-size: 20px; font-weight: 500; grid-column: 1 / -1; }
  .share { height: 4px; background: var(--rule-soft); border-radius: 2px; overflow: hidden; }
  .share .bar { display: block; height: 100%; width: var(--w); background: var(--vc); }
  .pct { font: 12px var(--mono); color: var(--muted); }
  .accts { margin: 6px 0 0; font-size: 12px; color: var(--muted); overflow-wrap: anywhere; }

  /* 明細帳 */
  .ledger-head { display: flex; justify-content: space-between; align-items: center; gap: 16px; flex-wrap: wrap; margin-bottom: 14px; }
  .tools { display: flex; gap: 12px; align-items: center; flex-wrap: wrap; }
  .chips { display: flex; gap: 6px; flex-wrap: wrap; }
  .chip { font: 500 13px var(--sans); color: var(--ink-2); background: transparent; border: 1px solid var(--rule);
          border-radius: 999px; padding: 4px 12px; cursor: pointer; display: inline-flex; align-items: center; gap: 6px; }
  .chip:hover { border-color: var(--ink-2); }
  .chip[aria-pressed="true"] { background: var(--ink); color: var(--sheet); border-color: var(--ink); }
  .chip:focus-visible, .search input:focus-visible, .file:focus-visible { outline: 2px solid var(--accent); outline-offset: 2px; }
  .search input { font: 14px var(--sans); color: var(--ink); background: transparent; border: 0; border-bottom: 1px solid var(--rule);
                  padding: 5px 2px; width: 210px; }
  .search input::placeholder { color: var(--muted); }
  .table-wrap { overflow-x: auto; }
  table { width: 100%; border-collapse: collapse; font-size: 14px; }
  thead th { font: 500 11px var(--sans); letter-spacing: .16em; color: var(--muted); text-align: left; padding: 0 10px 10px;
             border-bottom: 1px solid var(--ink); white-space: nowrap; }
  th.r { text-align: right; }
  td { padding: 14px 10px; border-bottom: 1px solid var(--rule-soft); vertical-align: top; }
  tr.row:hover td { background: color-mix(in srgb, var(--vc) 5%, transparent); }
  .c-date { font: 13px var(--mono); color: var(--ink-2); white-space: nowrap; padding-left: 0; }
  .c-vendor { white-space: nowrap; font-weight: 500; }
  .c-vendor .dot { margin-right: 8px; vertical-align: 1px; }
  .subj { font-weight: 500; overflow-wrap: anywhere; }
  .detail { color: var(--muted); font-size: 12.5px; margin-top: 2px; }
  .c-doc { white-space: nowrap; }
  .doc { display: block; font-size: 12px; color: var(--muted); }
  .no { font: 13px var(--mono); }
  .c-period { font: 13px var(--mono); color: var(--ink-2); white-space: nowrap; }
  .c-amt { text-align: right; white-space: nowrap; }
  .c-amt .amt { font: 500 15px var(--mono); font-variant-numeric: tabular-nums; }
  .c-file { text-align: right; padding-right: 0; }
  .file { font: 500 12px var(--mono); color: var(--accent); text-decoration: none; letter-spacing: .06em;
          border: 1px solid currentColor; border-radius: 4px; padding: 2px 7px; display: inline-flex; gap: 3px; }
  .file:hover { background: var(--accent); color: var(--sheet); }
  tr.subtotal td { border-bottom: 1px solid var(--rule); padding-top: 8px; padding-bottom: 16px; font-size: 12px;
                   letter-spacing: .1em; color: var(--muted); text-align: right; }
  tr.subtotal .c-amt .amt { font-size: 14px; color: var(--ink); border-top: 1px solid var(--ink); padding-top: 4px; display: inline-block; }
  mark { background: var(--hl); color: inherit; padding: 0 1px; }
  .empty { color: var(--muted); text-align: center; padding: 32px 0; margin: 0; }

  /* 待辦 */
  .notes { margin-top: 40px; padding: 18px 20px; border-left: 3px solid var(--aws); background: color-mix(in srgb, var(--aws) 6%, transparent); }
  .notes h2 { color: var(--aws); margin-bottom: 8px; }
  .notes ul { margin: 0; padding-left: 18px; color: var(--ink-2); font-size: 14px; }
  footer { margin-top: 40px; padding-top: 14px; border-top: 1px solid var(--rule); font-size: 12px; color: var(--muted);
           display: flex; justify-content: space-between; gap: 12px; flex-wrap: wrap; }

  /* 手機：表格改成卡片 */
  @media (max-width: 760px) {
    .sheet { margin: 0; padding: 28px 16px 40px; border: 0; box-shadow: none; }
    h1 .mo { font-size: 84px; }
    .big { font-size: 26px; }
    .figures { gap: 24px; }
    .vcard, .vcard:first-child { border-left: 0; padding-left: 0; border-top: 1px solid var(--rule-soft); }
    .vcard:first-child { border-top: 0; }
    .search input { width: 100%; }
    .tools, .search { width: 100%; }
    thead { display: none; }
    table, tbody { display: block; }
    tr.row { display: grid; grid-template-columns: auto 1fr auto; gap: 2px 12px; padding: 14px 0;
             border-bottom: 1px solid var(--rule-soft); }
    tr.row td { border: 0; padding: 0; }
    .c-date { grid-column: 1; grid-row: 1; }
    .c-vendor { grid-column: 2; grid-row: 1; }
    .c-amt { grid-column: 3; grid-row: 1; }
    .c-desc { grid-column: 1 / -1; grid-row: 2; padding-top: 6px !important; }
    .c-doc { grid-column: 1 / 3; grid-row: 3; display: flex; gap: 8px; align-items: baseline; }
    .c-doc .doc { display: inline; }
    .c-period { display: none; }
    .c-file { grid-column: 3; grid-row: 3; }
    tr.subtotal { display: flex; justify-content: space-between; align-items: center; padding: 8px 0 18px; }
    tr.subtotal td { border: 0; padding: 0; }
    tr.subtotal td:last-child { display: none; }
  }

  @media print {
    @page { size: A4; margin: 14mm; }
    body { background: #fff; color: #000; font-size: 11pt; }
    .sheet { margin: 0; padding: 0; border: 0; box-shadow: none; max-width: none; background: #fff; }
    .tools, .empty { display: none !important; }
    tr.row { break-inside: avoid; }
    tr.row[hidden], tr.subtotal[hidden] { display: table-row !important; }
    .file { border: 0; padding: 0; color: #000; }
    .file span { display: none; }
    .notes { background: none; }
  }
</style>
</head>
<body>
<main class="sheet">
%%CONTENT%%
<footer><span>由 bill_organizer 自動產生・金額依各廠商原始幣別</span><span>CSV：bills.csv</span></footer>
</main>
<script>
(function () {
  var rows = Array.prototype.slice.call(document.querySelectorAll('tr.row'));
  var subs = Array.prototype.slice.call(document.querySelectorAll('tr.subtotal'));
  var chips = Array.prototype.slice.call(document.querySelectorAll('.chip'));
  var input = document.querySelector('.search input');
  var empty = document.querySelector('.empty');
  var filter = 'all';
  function apply() {
    var q = (input && input.value || '').trim().toLowerCase();
    var shown = 0;
    rows.forEach(function (r) {
      var ok = (filter === 'all' || r.dataset.v === filter) && (!q || r.dataset.s.indexOf(q) !== -1);
      r.hidden = !ok; if (ok) shown++;
    });
    subs.forEach(function (s) { s.hidden = !!q || !(filter === 'all' || s.dataset.v === filter); });
    if (empty) empty.hidden = shown > 0;
  }
  chips.forEach(function (c) {
    c.addEventListener('click', function () {
      filter = c.dataset.f;
      chips.forEach(function (x) { x.setAttribute('aria-pressed', String(x === c)); });
      apply();
    });
  });
  if (input) input.addEventListener('input', apply);
})();
</script>
</body>
</html>
"""
