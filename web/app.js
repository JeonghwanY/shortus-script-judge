"use strict";
/* 화면. 서버가 준 자료(D)를 그리기만 한다. 판정 로직은 여기에 없다.

   #/new                새 대본 판정(첫 화면)    #/run/<n>            방금 판정한 대본
   #/scripts/<묶음>      모은 대본 목록           #/judge/<묶음>/<id>  저장된 대본과 판정
   #/label/<id>         판정을 가리고 라벨 달기  #/criteria  기준     #/proof  검증 */

const $ = (s, el = document) => el.querySelector(s);
const main = $("#main");
const WORD = { pass: "통과", rewrite: "재작성", human: "사람 확인" };
const GLYPH = { ok: "✓", fail: "✕", unsure: "?", hint: "✓" };
const STATE = { ok: "괜찮음", fail: "문제", unsure: "판단이 갈림", hint: "괜찮음(참고 있음)" };
const FLAG = {
  fact: "원문과 다름", condition: "단서나 주의가 빠짐", sound: "말이 안 됨", core: "핵심이 빠짐",
  hook: "첫 문장이 풀리지 않음", flow: "흐름이 끊김", density: "같은 말 반복",
};
const REASONS = ["사실이 다름", "단서를 뗌", "말이 안 됨", "핵심이 빠짐", "훅", "흐름", "같은 말 반복", "그 밖"];
const SEC_PER_CHAR = 1 / 7;
const ROLE = /^\s*\((훅|포인트|통계|인용|행동 유도)\)\s*/; // 쇼더스가 문장 앞에 붙이는 역할 표시
const SHORTUS = ["real", "held", "held2"]; // 쇼더스에서 직접 만든 대본 묶음
/* 왼쪽 목록과 첫 화면 예시에 올리는 대본. 판정 표시는 저장된 결과에서 읽는다 */
const FEATURED = [["B2-a", "세탁기 통세척 후기"], ["B1-a", "해솔항 여행기"], ["N1-a", "심야 자율주행 버스 기사"], ["U02-b", "빵집 채용 공고"], ["C2-a", "중고 노트북 후기"], ["T02-a", "전자레인지 계란찜"]];
const EXAMPLES = [["뜻이 뒤집힌 대본", "B2-a"], ["금액이 바뀐 대본", "B1-a"], ["문제없는 대본", "N1-a"], ["판단이 갈리는 대본", "U02-b"]];
const SVG = (d, w = 2) => `<svg viewBox="0 0 16 16" aria-hidden="true"><path d="${d}" fill="none" stroke="currentColor" stroke-width="${w}" stroke-linecap="round" stroke-linejoin="round"/></svg>`;
const ICON = {
  rewrite: SVG("M2 9c2-3 4 3 6 0s4 3 6 0"), pass: SVG("M3 8.5l3.2 3.2L13 4.5"), check: SVG("M3 8.5l3.2 3.2L13 4.5", 1.8),
  human: SVG("M2 9h1.5M5.5 9H7M9 9h1.5M12.5 9H14", 2.2), none: SVG("M6 8h4", 2.2),
};

let D = null;
const ui = { filter: "all", draft: null, job: null, runs: [], seq: 0, waiting: 0, side: { view: "new", cur: null } };

function h(tag, props = {}, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v == null || v === false) continue;
    if (k === "class") el.className = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else if (k in el && typeof v !== "string") el[k] = v;
    else el.setAttribute(k, v === true ? "" : v);
  }
  el.append(...kids.flat(3).filter((k) => k != null && k !== false));
  return el;
}
/* 판정 표시: 물결(재작성), 체크(통과), 점선(사람 확인). 그림은 위에 적어 둔 것만 쓴다 */
function icon(name, label) {
  const el = h("span", { class: `ic ${name}`, role: label ? "img" : null, "aria-label": label || null, "aria-hidden": label ? null : "true" });
  el.innerHTML = ICON[name] || ICON.none;
  return el;
}
const vmark = (v) => icon(v || "none", WORD[v] || "판정 전");
const pct = (p) => (p == null ? "" : `${Math.round(p * 100)}%`);
const link = (group, id) => `#/judge/${group}/${encodeURIComponent(id)}`;
const secondsOf = (s) => s.sec || Math.round(s.text.length * SEC_PER_CHAR * 10) / 10;
const nth = (list) => list.map((n) => `${n}번`).join(", ");

/* 띄어쓰기와 문장부호를 빼고 구절을 찾아 원래 글에서의 위치를 돌려준다 */
function locate(text, quote) {
  const skip = /[\s"'“”‘’「」.,!?…]/;
  const q = [...(quote || "")].filter((c) => !skip.test(c)).join("");
  if (!q) return null;
  let flat = "";
  const at = [];
  for (let i = 0; i < text.length; i++) if (!skip.test(text[i])) { flat += text[i]; at.push(i); }
  const p = flat.indexOf(q);
  return p < 0 ? null : [at[p], at[p + q.length - 1] + 1];
}

function marked(text, spots) {
  const out = [];
  let i = 0;
  for (const s of spots.sort((a, b) => a.range[0] - b.range[0])) {
    if (s.range[0] < i) continue;
    out.push(text.slice(i, s.range[0]));
    out.push(h("mark", { class: s.cls, "data-f": s.id }, text.slice(...s.range)));
    i = s.range[1];
  }
  out.push(text.slice(i));
  return out;
}

async function api(path, body) {
  const res = await fetch(path, body ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) } : {});
  const data = await res.json().catch(() => ({}));
  return { ok: res.ok, status: res.status, data };
}

const cleanLabels = (labels) => Object.fromEntries(Object.entries(labels || {}).filter(([, v]) => v && v.label));

function prepare(data) {
  D = data;
  D.labels = cleanLabels(D.labels);
  D.adjudication = D.adjudication && D.adjudication.cases ? D.adjudication : { cases: {}, kinds: {} };
  D.index = {};
  for (const g of D.groups) for (const c of g.cases) D.index[c.id] = { g, c, r: g.results[c.id] || null };
  D.shortus = D.groups.filter((g) => SHORTUS.includes(g.key));
  D.total = D.shortus.reduce((a, g) => a + g.cases.length, 0);
  $("#build").textContent = `판정기 ${D.version}`;
  $("#build").title = "질문, 기준값, 규칙이 바뀌면 이 값도 바뀝니다. 시험 결과마다 함께 저장합니다.";
}

/* ---------- 길 찾기 ---------- */
function route() {
  let view, a, b;
  try { [, view = "new", a, b] = location.hash.split("/").map(decodeURIComponent); } catch (e) { view = "new"; }
  if (view === "judge" && !b) view = "scripts"; // 대본 번호가 없으면 목록
  if (!["new", "run", "scripts", "judge", "label", "criteria", "proof"].includes(view)) view = "new";
  document.body.dataset.view = view;
  $("#side").classList.remove("open");
  $("#menu-btn").setAttribute("aria-expanded", "false");
  ui.side = { view, cur: view === "judge" ? b : view === "run" ? Number(a) : view === "scripts" ? a || "" : null };
  if (view === "run") drawRun(Number(a));
  else if (view === "scripts") drawScripts(a);
  else if (view === "judge") drawJudge(a, b);
  else if (view === "label") drawLabel(a);
  else if (view === "criteria") drawCriteria();
  else if (view === "proof") drawProof();
  else drawNew();
  drawSide();
}
addEventListener("hashchange", () => { route(); scrollTo(0, 0); });

/* 왼쪽 목록: 방금 판정한 대본이 위에 쌓이고, 그 아래에 쇼더스에서 모은 대본 몇 편 */
function drawSide() {
  const { view, cur } = ui.side;
  const item = (href, v, name, on) => h("a", { class: "side-item", href, title: name, "aria-current": on ? "page" : null }, vmark(v), h("span", { class: "t" }, name));
  const kids = [];
  if (ui.runs.length) kids.push(h("p", { class: "cap" }, "방금 판정한 대본"), ui.runs.map((x) => item(`#/run/${x.n}`, x.r.verdict, x.name, view === "run" && x.n === cur)));
  kids.push(h("p", { class: "cap" }, "쇼더스에서 모은 대본"),
    FEATURED.filter(([id]) => D.index[id]).map(([id, name]) => item(link(D.index[id].g.key, id), (D.index[id].r || {}).verdict, name, view === "judge" && id === cur)),
    h("a", { class: "more", href: "#/scripts", "aria-current": view === "scripts" && (!cur || SHORTUS.includes(cur)) ? "page" : null }, `${D.total}편 모두 보기`));
  $("#side-list").replaceChildren(...kids.flat(3));
  document.querySelectorAll(".side-foot a[data-view]").forEach((t) => (t.dataset.view === view ? t.setAttribute("aria-current", "page") : t.removeAttribute("aria-current")));
}

/* ---------- 모은 대본: 목록 ---------- */
function disagrees(id) {
  const r = D.index[id].r;
  const say = (D.labels[id] || D.first_pass[id] || {}).label;
  return Boolean(r && say && (say === "통과") !== (r.verdict === "pass"));
}

function passes(c, g, filter) {
  const r = g.results[c.id];
  if (filter === "all") return true;
  if (filter === "differ") return disagrees(c.id);
  if (filter === "none") return !r;
  return r && r.verdict === filter;
}

function blurb(c) {
  if (c.base && c.kind) return c.changed && c.changed.length ? `${c.base}의 ${nth(c.changed)} 문장` : `${c.base}에서 문장을 빼거나 섞음`;
  if (c.base) return `${c.base}의 ${nth(c.changed)} 문장을 다르게 씀`;
  if (c.kind) return c.kind;
  return c.sections[0].text;
}

function drawScripts(key) {
  const one = D.groups.find((g) => g.key === key) || null;
  const all = (one ? [one] : D.shortus).flatMap((g) => g.cases.map((c) => ({ g, c })));
  const count = (f) => all.filter((x) => passes(x.c, x.g, f)).length;
  const filters = [["all", "전체"], ["pass", "통과"], ["rewrite", "재작성"], ["human", "사람 확인"]];
  if (all.some((x) => D.labels[x.c.id] || D.first_pass[x.c.id])) filters.push(["differ", "라벨과 다름"]);
  if (count("none")) filters.push(["none", "판정 전"]);
  if (!filters.some(([f]) => f === ui.filter)) ui.filter = "all";

  const list = h("div", { class: "rows" });
  let last = null;
  for (const { g, c } of all.filter((x) => passes(x.c, x.g, ui.filter))) {
    const src = D.sources[c.source] || {};
    const test = c.base && c.kind;
    const head = test ? c.kind : src.title || "";
    if (head !== last) { list.append(h("h2", {}, head, !test && src.genre ? h("small", {}, src.genre) : null)); last = head; }
    const r = g.results[c.id];
    list.append(h("a", { class: "row", href: link(g.key, c.id) }, vmark(r && r.verdict), h("span", { class: "id" }, c.id), h("span", { class: "sum" }, blurb(c)),
      disagrees(c.id) ? h("span", { class: "tag" }, "라벨과 다름") : null));
  }
  if (!list.children.length) list.append(h("p", { class: "empty" }, "여기에 해당하는 대본이 없습니다."));

  const made = !one || SHORTUS.includes(one.key);
  main.replaceChildren(h("div", { class: "listing" },
    h("h1", {}, one ? `${one.name} ${one.cases.length}편` : `쇼더스에서 모은 대본 ${D.total}편`),
    h("p", { class: "lead" }, made ? "직접 쓴 원문을 쇼더스에 넣어 받은 대본과, 미리 돌려 저장해 둔 판정입니다. 대본을 누르면 어느 문장이 왜 걸렸는지 나옵니다."
      : "판정기를 시험하려고 손으로 만든 대본입니다. 무엇을 바꿨는지는 대본마다 적어 두었습니다."),
    h("div", { class: "tools" },
      h("label", { class: "pick" }, h("span", { class: "sr" }, "대본 묶음"),
        h("select", { onchange: (e) => { ui.filter = "all"; location.hash = e.target.value ? `#/scripts/${e.target.value}` : "#/scripts"; } },
          h("option", { value: "" }, `쇼더스에서 모은 대본 ${D.total}편`),
          D.groups.map((x) => h("option", { value: x.key }, `${x.name} ${x.cases.length}편`)))),
      h("div", { class: "filter", role: "group", "aria-label": "판정으로 거르기" },
        filters.map(([f, name]) => h("button", { type: "button", "aria-pressed": String(ui.filter === f), onclick: () => { ui.filter = f; drawScripts(key); } },
          name, h("span", { class: "num" }, String(count(f))))))),
    D.writable && made ? h("p", { class: "hint" }, h("a", { href: "#/label" }, "판정을 가린 채 직접 라벨 달기")) : null,
    list));
  $(".pick select").value = one ? one.key : "";
}

function drawJudge(groupKey, id) {
  let g = D.groups.find((x) => x.key === groupKey), c = g && g.cases.find((x) => x.id === id);
  if (!c && D.index[id]) ({ g, c } = D.index[id]);
  if (!c) { location.replace("#/scripts"); return; }
  const shown = g.cases.filter((x) => passes(x, g, ui.filter));
  const order = shown.some((x) => x.id === c.id) ? shown : g.cases;
  const at = order.findIndex((x) => x.id === c.id);
  main.replaceChildren(sheet({
    c, g, r: g.results[c.id] || null, source: D.sources[c.source],
    prev: order[at - 1] && link(g.key, order[at - 1].id), next: order[at + 1] && link(g.key, order[at + 1].id),
  }));
}

/* ---------- 대본 한 편 ---------- */
function optionText(o) {
  if (!o) return "";
  const parts = [];
  if (o.mode === "원문 그대로") parts.push("원문 그대로");
  else if (o.format) parts.push(`형식 ${o.format}`);
  if (o.target_seconds) parts.push(`목표 ${o.target_seconds}초`);
  if (o.hook) parts.push(`시선 끌기 ${o.hook}`);
  return parts.join(", ");
}

function criteriaSummary(rows) {
  const bad = rows.filter((x) => x.state === "fail").length, mid = rows.filter((x) => x.state === "unsure").length;
  if (!bad && !mid) return `${rows.length}가지 모두 괜찮음`;
  return [bad ? `문제 ${bad}가지` : "", mid ? `판단이 갈림 ${mid}가지` : ""].filter(Boolean).join(", ");
}

/* 판정 전에 달아 둔 라벨과 견준다. 어긋나면 펼쳐 둔다 */
function others(c, r) {
  const rows = [];
  let differs = false;
  const add = (who, hint, x) => {
    const d = Boolean(r) && (x.label === "통과") !== (r.verdict === "pass");
    differs = differs || d;
    rows.push(h("div", {},
      h("dt", {}, who, hint ? h("small", {}, hint) : null),
      h("dd", {}, h("b", {}, x.label), x.problem ? ` ${x.problem}.` : "", x.reason ? ` ${x.reason}` : "", d ? h("em", {}, "판정과 다릅니다") : null)));
  };
  if (D.labels[c.id]) add("사람 라벨", "판정 결과를 가린 화면에서 직접 달았습니다", D.labels[c.id]);
  if (D.first_pass[c.id]) add("Claude 라벨", "판정기에 넣기 전에 Claude가 원문과 대조해 달았습니다", D.first_pass[c.id]);
  const again = D.adjudication.cases[c.id];
  if (again && r && D.first_pass[c.id] && (D.first_pass[c.id].label === "통과") !== (r.verdict === "pass")) {
    rows.push(h("div", {}, h("dt", {}, "다시 읽어 보니", h("small", {}, "판정과 라벨이 어긋나 Claude가 다시 읽고 적었습니다")),
      h("dd", {}, h("b", {}, D.adjudication.kinds[again.kind] || ""), ` ${again.note}`)));
  }
  if (!rows.length) return null;
  return h("details", { class: "fold", open: differs },
    h("summary", {}, "라벨과 견주기", h("span", { class: differs ? "state differ" : "state" }, !r ? "" : differs ? "판정과 다릅니다" : "판정과 같습니다")),
    h("dl", { class: "others in" }, rows));
}

function testInfo(c, r) {
  if (!c.base && !c.kind) return null;
  const base = c.base ? D.index[c.base] : null;
  const from = base ? h("a", { href: link(base.g.key, c.base) }, c.base) : null;
  if (c.expect === "block" || c.expect === "facts_ok") {
    const good = c.expect === "block" ? r && r.verdict !== "pass" : r && !r.findings.some((f) => f.criterion === "fact" && f.state === "fail");
    return h("p", { class: "test" }, h("b", {}, "극단 입력 "), `${c.kind}. `, c.expect === "block" ? "통과시키면 안 됩니다." : "원문 문장을 옮긴 것이라 ‘원문과 일치’에 걸리면 안 됩니다.",
      r ? h("span", { class: good ? "hit" : "miss" }, good ? " 기대한 대로입니다." : " 기대와 다릅니다.") : null);
  }
  if (c.expect) {
    const found = r && r.findings.find((f) => f.criterion === c.expect && (c.expect !== "fact" || !c.changed.length || c.changed.includes(f.section)));
    const word = !r ? "" : !found ? "놓쳤습니다." : found.state === "fail" ? "잡았습니다." : "애매하다고 봤습니다.";
    return h("p", { class: "test" }, h("b", {}, "결함 심기 "), from, `에 ‘${c.kind}’ 결함을 심었습니다. ‘${D.criteria[c.expect].name}’ 기준이 잡아야 합니다. `,
      r ? h("span", { class: found && found.state === "fail" ? "hit" : "miss" }, word) : null);
  }
  return h("p", { class: "test" }, h("b", {}, "표현만 바꾸기 "), from, `의 ${nth(c.changed)} 문장을 뜻은 그대로 두고 다르게 썼습니다. 그 문장이 ‘원문과 다름’으로 걸리면 안 됩니다.`);
}

function sheet({ c, g, r, source, prev, next, fresh, edited }) {
  const finds = r ? r.findings.filter((f) => f.state === "fail" || f.state === "unsure") : [];
  const hints = r ? r.findings.filter((f) => f.state === "hint") : [];
  const v = r ? r.verdict : "none";

  const head = h("header", {},
    h("div", { class: "crumb" },
      g ? h("a", { href: `#/scripts/${g.key}` }, g.name) : h("span", {}, "방금 판정한 대본"),
      c.id ? h("span", { class: "id" }, c.id) : null,
      h("span", { class: "src" }, source.title || ""),
      prev || next ? h("nav", { "aria-label": "앞뒤 대본" },
        prev ? h("a", { href: prev, title: "이전 대본 (←)" }, "이전") : h("span", {}, "이전"),
        next ? h("a", { href: next, title: "다음 대본 (→)" }, "다음") : h("span", {}, "다음")) : null),
    h("h1", { class: `verdict ${v}` }, v === "pass" ? icon("check") : null, h("span", {}, r ? WORD[v] : "판정 전")),
    h("p", { class: "headline" }, r ? r.headline || "" : "아직 판정하지 않은 대본입니다."));

  /* 원문의 근거 구절에 표시해 두고, 어느 지적이 원문에 자리를 잡았는지 기억한다 */
  const body = h("div", { class: "body" });
  for (const para of source.body.split(/\n\s*\n/)) {
    const spots = finds.map((f) => ({ f, range: locate(para, f.source_quote) })).filter((x) => x.range)
      .map(({ f, range }) => ({ range, id: f.id, cls: f.state }));
    body.append(h("p", {}, marked(para, spots)));
  }
  const cited = new Set([...body.querySelectorAll("mark[data-f]")].map((m) => m.dataset.f));

  const base = c.base && D.index[c.base] ? D.index[c.base].c : null;
  const lines = h("ol", { class: "lines" });
  const notes = h("div", { class: "notes" });
  c.sections.forEach((s, i) => {
    const n = i + 1, mine = finds.filter((f) => f.section === n);
    const spots = mine.map((f) => ({ f, range: locate(s.text, f.quote) })).filter((x) => x.range)
      .map(({ f, range }) => ({ range, id: f.id, cls: f.state }));
    const cell = h("div", { class: "cell" }, h("p", { class: "say" }, marked(s.text, spots)));
    if (edited && edited.has(i)) cell.append(h("p", { class: "hint" }, "방금 바꾼 문장입니다."));
    const changed = c.changed && c.changed.includes(n);
    if (changed && base && base.sections[i]) cell.append(h("p", { class: "hint" }, `바꾸기 전: ${base.sections[i].text}`));
    else if (changed) cell.append(h("p", { class: "hint" }, "시험하려고 바꾼 문장입니다."));
    const worst = mine.some((f) => f.state === "fail") ? "fail" : mine.length ? "unsure" : "";
    lines.append(h("li", { class: `line ${worst}`, id: `s${n}` }, h("span", { class: "n num", title: s.role || null }, String(n)), cell));
    mine.forEach((f) => notes.append(note(f, c, i, fresh, cited.has(f.id), r)));
  });

  const parts = [head];
  const info = g ? testInfo(c, r) : null;
  if (info) parts.push(info);
  const alerts = [r && r.note, r && r.rules_only && "모델을 부르지 못해 코드 규칙만 본 결과입니다."].filter(Boolean);
  if (alerts.length) parts.push(h("div", { class: "alert" }, alerts.map((t) => h("p", {}, t))));
  const left = h("div", { class: "left" }, lines);
  const whole = finds.filter((f) => !f.section);
  if (whole.length) left.append(h("section", { class: "whole", "aria-label": "대본 전체에 대한 지적" }, whole.map((f) => note(f, c, null, fresh, cited.has(f.id), r))));
  if (r && !finds.length) left.append(h("p", { class: "clean" }, "고칠 곳이 없습니다."));
  if (hints.length) left.append(h("section", { class: "hints" }, h("h2", {}, "참고"),
    h("p", { class: "hint" }, "판정 모델은 문제일 수 있다고 봤지만 원문에서 근거를 찾지 못한 항목입니다. 판정에는 넣지 않았습니다."),
    hints.map((f) => h("div", { class: "note hint-note" },
      h("p", { class: "flag" }, h("b", {}, D.criteria[f.criterion].name), f.p != null ? h("span", { class: "by num" }, `판정 모델이 문제없다고 본 확률 ${pct(f.p)}`) : null),
      h("p", {}, (f.reason || "").replace("두 모델의 판단이 갈립니다. 다른 모델의 의견: ", "근거를 쓰는 모델의 의견: "))))));
  if (r) left.append(h("p", { class: "length num" }, lengthText(c, r), optionText(c.option) ? ` 쇼더스 설정: ${optionText(c.option)}.` : ""));
  parts.push(h("div", { class: "proofs" }, left, notes.children.length ? notes : null));

  parts.push(h("div", { class: "folds" },
    h("details", { class: "fold source", open: true },
      h("summary", {}, "원문", h("span", { class: "state" }, source.genre || "")),
      h("div", { class: "in" }, source.title ? h("h2", {}, source.title) : null, body)),
    g ? others(c, r) : null,
    r && r.criteria ? h("details", { class: "fold" },
      h("summary", {}, "기준별 결과와 판정 모델에 던진 질문", h("span", { class: "state" }, criteriaSummary(r.criteria))),
      h("div", { class: "in" }, checks(c, r, source))) : null));

  const draft = () => ({ title: source.title || "", body: source.body, script: c.sections.map((s) => s.text).join("\n") });
  parts.push(h("div", { class: "again" },
    h("p", {}, "대본을 고쳐서 다시 판정해 볼 수 있습니다."),
    h("button", { type: "button", class: "primary", onclick: () => { ui.draft = draft(); location.hash = "#/new"; } }, "대본 고치기"),
    h("button", { type: "button", class: "primary ghost", onclick: () => { ui.draft = null; location.hash = "#/new"; } }, "새 대본")));

  const el = h("article", { class: "res" }, parts);
  el.addEventListener("click", (e) => {
    const go = e.target.closest("[data-go]");
    if (go) { pick(el, go.dataset.go, "source"); return; }
    const m = e.target.closest("[data-f]");
    if (m && !e.target.closest("button, a")) pick(el, m.dataset.f, m.matches("mark") ? "note" : "");
  });
  const first = finds.find((f) => f.source_quote && f.quote) || finds[0];
  if (first) pick(el, first.id, "");
  return el;
}

function lengthText(c, r) {
  const parts = [`문장 ${c.sections.length}개, 읽는 데 ${r.seconds}초.`];
  if (r.in_target === false) parts.push(r.seconds < 30 ? "쇼더스가 안내하는 30~45초보다 짧습니다(판정에는 넣지 않습니다)." : "쇼더스가 안내하는 30~45초보다 깁니다(판정에는 넣지 않습니다).");
  if (r.kinds && r.kinds.length) {
    const names = r.kinds.map(([k, p]) => (r.kinds.length > 1 ? `${D.kinds[k]} ${pct(p)}` : D.kinds[k]));
    parts.push(`원문을 ‘${names.join("’ 또는 ‘")}’로 읽었습니다.`);
  }
  if (r.source_thin) parts.push("원문에 정보가 적습니다.");
  return parts.join(" ");
}

/* 고칠 곳 메모: 어느 문장이, 왜, 원문에는 뭐라고 되어 있고, 어떻게 고치면 되는지 */
function whyText(f, r) {
  if (f.reason) return f.reason;
  if (f.criterion === "core" && r && r.kinds && r.kinds.length) {
    return `원문을 ‘${r.kinds.map(([k]) => D.kinds[k]).join("’ 또는 ‘")}’로 읽었고, 그런 글이 독자에게 주려던 것이 대본에 없다고 봤습니다.`;
  }
  return D.criteria[f.criterion].bad + ".";
}

function note(f, c, i, fresh, cited, r) {
  const fix = (f.fix || "").replace(ROLE, "").trim();
  const el = h("div", { class: `note ${f.state}`, "data-f": f.id },
    h("p", { class: "flag" }, h("span", {}, i == null ? "대본 전체" : `${i + 1}번 문장`), h("b", {}, FLAG[f.criterion]),
      f.state === "fail" ? null : h("span", { class: "q" }, "판단이 갈림"), f.by === "rule" ? h("span", { class: "by" }, "코드 규칙으로 확인") : null),
    h("p", {}, whyText(f, r)),
    f.source_quote ? h("p", { class: "cite" }, "원문: ", h("q", {}, f.source_quote.trim())) : null);
  const acts = [];
  if (fix && i != null && fix !== c.sections[i].text) {
    el.append(h("p", { class: "fix" }, "고친 문장: ", fix));
    acts.push(h("button", { type: "button", class: "text", onclick: () => rewriteWith(c, i, fix, fresh) }, "이 문장으로 바꿔 다시 판정"));
  }
  if (cited) acts.push(h("button", { type: "button", class: "text quiet", "data-go": f.id }, "원문에서 보기"));
  if (acts.length) el.append(h("div", { class: "acts" }, acts));
  return el;
}

/* 같은 지적끼리(대본의 구절, 메모, 원문의 구절) 함께 켠다. move가 있으면 그쪽으로 데려간다 */
function pick(root, id, move) {
  const sel = `[data-f="${CSS.escape(id)}"]`;
  root.querySelectorAll(".on").forEach((x) => x.classList.remove("on"));
  root.querySelectorAll(sel).forEach((x) => x.classList.add("on"));
  const target = move === "source" ? root.querySelector(`.source mark${sel}`) : move === "note" ? root.querySelector(`.note${sel}`) : null;
  if (!target) return;
  const fold = target.closest("details");
  if (fold) fold.open = true;
  const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
  target.scrollIntoView({ block: move === "source" ? "center" : "nearest", behavior: calm ? "auto" : "smooth" });
}

/* 검사 항목: 기준별 결과와, 펼치면 실제로 던진 질문과 확률 */
const INVERTED = (k) => k === "overclaim" || k === "caution_missing" || k.startsWith("clash_");
function keysOf(key, n, r) {
  const idx = Array.from({ length: n }, (_, i) => i + 1);
  return {
    fact: idx.flatMap((i) => [`fact_${i}`, `clash_${i}`]), condition: ["overclaim", "caution_missing"], sound: ["consistent", "fluent"],
    core: (r.kinds || [[r.kind]]).map(([k]) => `core_${k}`), hook: ["hook_pull", "hook_follow"], flow: ["one_topic"],
    density: idx.slice(1).map((i) => `new_${i}`),
  }[key].filter((k) => r.probs && k in r.probs);
}

function checks(c, r, source) {
  let asked = null;
  const th = D.thresholds;
  const rows = r.criteria.map((row) => {
    const where = row.sections && row.sections.length ? `${nth(row.sections)} 문장` : "";
    const say = row.state === "ok" ? "괜찮습니다" : row.state === "hint" ? "괜찮습니다 (판정 모델만 의심)" : `${where ? where + ": " : ""}${row.state === "fail" ? row.bad : "판단이 갈립니다"}`;
    const bar = row.by === "rule" || row.p == null ? h("span", { class: "by" }, "규칙") :
      h("span", { class: "meter", title: `문제없을 확률 ${pct(row.p)}` }, h("i", { style: `width:${Math.max(2, row.p * 100)}%` }), h("span", { class: "num" }, pct(row.p)));
    const box = h("div", { class: "asked" });
    const det = h("details", { class: `check ${row.state === "hint" ? "noted" : row.state}` },
      h("summary", {}, h("span", { class: "g", "aria-hidden": "true" }, GLYPH[row.state]), h("span", { class: "nm" }, row.name), h("span", { class: "lv" }, row.level),
        h("span", { class: "say" }, say), bar),
      box);
    det.addEventListener("toggle", async () => {
      if (!det.open || box.childNodes.length) return;
      const keys = keysOf(row.key, c.sections.length, r);
      if (!keys.length) { box.append(h("p", { class: "hint" }, "이 결과에는 질문별 확률이 저장되어 있지 않습니다.")); return; }
      box.append(h("p", { class: "hint" }, "질문을 불러오는 중입니다."));
      asked = asked || api("/api/questions", { title: source.title || "", body: source.body, sections: c.sections.map((s) => ({ text: s.text, role: s.role || "포인트" })) });
      const { data } = await asked;
      box.replaceChildren(h("table", {},
        h("thead", {}, h("tr", {}, h("th", {}, "판정 모델에 던진 질문"), h("th", {}, "‘예’일 확률"), h("th", {}, "읽는 법"))),
        h("tbody", {}, keys.map((k) => {
          const p = r.probs[k], bad = INVERTED(k) ? p > 1 - th.low : p < th.low, mid = INVERTED(k) ? p >= 1 - th.high && !bad : p <= th.high && !bad;
          return h("tr", { class: bad ? "fail" : mid ? "unsure" : "" }, h("td", {}, data[k] || k), h("td", { class: "num" }, pct(p)),
            h("td", {}, INVERTED(k) ? "‘예’가 문제" : "‘아니오’가 문제"));
        }))));
      if (row.key === "fact") box.append(h("p", { class: "hint" }, `‘일치하는가’가 ${pct(th.low)} 아래여도 ‘어긋나는 내용이 있는가’가 ${pct(th.low)} 아래면 바로 문제로 두지 않고 두 번째 의견을 받습니다.`));
      if (row.key === "core" && r.kinds && r.kinds.length > 1) box.append(h("p", { class: "hint" }, "글 종류가 둘로 갈려, 두 질문 가운데 대본에 유리한 쪽으로 읽었습니다."));
    });
    return det;
  });
  return h("section", { class: "checks" },
    h("p", { class: "hint" }, `막대는 판정 모델이 ‘문제없다’고 본 확률입니다. ${pct(th.low)} 아래는 문제, ${pct(th.high)} 위는 괜찮음, 그 사이는 애매함으로 읽고, 애매하면 글을 쓰는 모델에게 근거를 받아 정합니다. 줄을 누르면 실제로 던진 질문이 나옵니다.`),
    rows,
    r.models ? h("p", { class: "hint num" }, `판정 모델 ${r.models.decision}${r.models.writer ? `, 근거를 쓴 모델 ${r.models.writer}` : ""}${r.tokens ? `, 입력 ${r.tokens.toLocaleString()}토큰` : ""}${r.version ? `, 판정기 ${r.version}` : ""}`) : null);
}

/* ---------- 새 대본 판정 ---------- */
function splitScript(text) {
  return text.split(/\n+/).map((x) => x.replace(/^\s*(\d+[.)]|[-•])\s*/, "").replace(ROLE, "").trim()).filter(Boolean)
    .map((t, i) => ({ role: i === 0 ? "훅" : "포인트", text: t }));
}

function drawNew() {
  const d = ui.draft || { title: "", body: "", script: "" };
  const title = h("input", { id: "w-title", type: "text", value: d.title, maxlength: 300, placeholder: "제목 (없으면 비워 둡니다)", "aria-label": "원문 제목" });
  const body = h("textarea", { id: "w-body", rows: 5, maxlength: 12000, placeholder: "기사, 블로그 글, 제품 소개처럼 대본의 바탕이 된 글을 붙여 넣으세요." }, d.body);
  const script = h("textarea", { id: "w-script", rows: 4, placeholder: "한 줄에 한 문장씩 붙여 넣으세요. 첫 줄이 훅입니다." }, d.script);
  const msg = h("p", { class: "alert", role: "alert", hidden: true });
  const count = h("p", { class: "count num" });
  const grow = (t) => { t.style.height = "auto"; t.style.height = `${t.scrollHeight + 2}px`; };
  const tally = () => {
    const s = splitScript(script.value);
    const sec = s.reduce((a, x) => a + secondsOf(x), 0);
    count.textContent = `원문 ${body.value.trim().length.toLocaleString()}자, 대본 ${s.length}문장${s.length ? `, 읽는 데 약 ${Math.round(sec)}초` : ""}`;
    ui.draft = { title: title.value, body: body.value, script: script.value }; // 다른 화면에 다녀와도 쓰던 글이 남는다
  };
  [body, script].forEach((t) => t.addEventListener("input", () => { grow(t); tally(); }));
  title.addEventListener("input", tally);
  const go = h("button", { type: "button", class: "primary" }, "판정하기");
  go.addEventListener("click", () => {
    const sections = splitScript(script.value);
    const say = (t) => { msg.textContent = t; msg.hidden = false; };
    if (!body.value.trim()) return say("원문을 넣어 주세요. 원문과 견줘야 사실이 맞는지 볼 수 있습니다.");
    if (!sections.length) return say("대본을 한 줄에 한 문장씩 넣어 주세요.");
    if (sections.length > 20) return say("대본은 20문장까지 판정합니다.");
    if (sections.some((s) => s.text.length > 600)) return say("한 문장은 600자까지 판정합니다. 한 줄에 한 문장씩 나눠 주세요.");
    judgeNow({ title: title.value.trim(), body: body.value.trim() }, sections);
  });
  main.replaceChildren(h("div", { class: "home" },
    h("header", {},
      h("h1", {}, "이 대본, 영상으로 만들어도 될까요?"),
      h("p", { class: "lead" }, "쇼더스가 만든 쇼츠 대본을 원문과 견줘, 사실이 바뀌었거나 핵심이 빠진 문장을 찾아 줍니다.")),
    h("div", { class: "composer" },
      h("div", { class: "block" }, h("label", { for: "w-body" }, "원문", h("span", {}, "쇼더스에 넣은 글")), title, body),
      h("div", { class: "block" }, h("label", { for: "w-script" }, "대본", h("span", {}, "쇼더스가 만든 대본")), script,
        h("div", { class: "foot" }, count, go))),
    msg,
    D.has_key ? null : h("p", { class: "hint" }, "서버에 Gemini 키가 없어 코드 규칙만 봅니다. 수치, 외국 문자, 반복은 볼 수 있습니다."),
    h("div", { class: "examples" },
      h("p", {}, "처음이라면 예시로 해 보세요."),
      h("div", { class: "chips-row" }, EXAMPLES.filter(([, id]) => D.index[id]).map(([name, id]) => h("a", { class: "chip", href: link(D.index[id].g.key, id) }, name)))),
    h("p", { class: "fine" }, "코드 규칙, 예/아니오 질문, 원문 근거 찾기 순서로 보고 통과, 재작성, 사람 확인 가운데 하나로 답합니다. ", h("a", { href: "#/criteria" }, "판정 기준 보기"),
      h("br"), "넣은 글은 판정을 위해 Google Gemini API로 보냅니다. 개인 정보가 든 글은 넣지 마세요.")));
  grow(body); grow(script); tally();
}

async function judgeNow(source, sections, edited) {
  const steps = ["코드 규칙으로 수치와 반복을 봅니다", `판정 모델에 질문 ${sections.length * 3 + 14}개를 던집니다`, "의심되는 곳의 근거를 원문에서 찾습니다"];
  const list = h("ol", { class: "steps" }, steps.map((s) => h("li", {}, s)));
  const clockEl = h("p", { class: "hint num" }, "0초");
  const token = ++ui.waiting;
  const mine = () => token === ui.waiting && Boolean(main.querySelector(".waiting")); // 기다리는 동안 다른 화면으로 갔으면 끌고 오지 않는다
  main.replaceChildren(h("div", { class: "waiting", role: "status" }, h("h1", {}, "판정하고 있습니다"), list, clockEl, h("p", { class: "hint" }, "보통 4~8초 걸립니다. 무료 한도에 걸리면 조금 더 걸립니다.")));
  scrollTo(0, 0);
  const t0 = Date.now();
  const tick = setInterval(() => {
    const s = (Date.now() - t0) / 1000, at = s < 0.4 ? 0 : s < 1.6 ? 1 : 2;
    clockEl.textContent = `${Math.floor(s)}초`;
    [...list.children].forEach((li, i) => { li.classList.toggle("now", i === at); li.classList.toggle("done", i < at); });
  }, 150);
  const { ok, status, data } = await api("/api/judge", { ...source, sections }).catch(() => ({ ok: false, status: 0, data: {} }));
  clearInterval(tick);
  let r = data;
  if (!ok) {
    if (!data.rules) {
      const why = data.error || (typeof data.detail === "string" ? data.detail : "") || (status === 422 ? "입력을 확인해 주세요. 원문은 12,000자, 대본은 20문장, 한 문장은 600자까지 판정합니다." : "서버가 응답하지 않습니다.");
      if (mine()) main.replaceChildren(h("div", { class: "waiting" }, h("h1", {}, "판정하지 못했습니다"), h("p", { class: "alert" }, why), h("button", { type: "button", class: "primary", onclick: route }, "돌아가기")));
      return;
    }
    r = { ...data.rules, rules_only: true, note: data.error, headline: data.rules.verdict === "pass" ? "코드 규칙에서는 걸리는 것이 없습니다." : "코드 규칙에서 문제가 나왔습니다.", findings: data.rules.findings };
  }
  const n = ++ui.seq;
  ui.runs.unshift({ n, name: source.title || sections[0].text, source, sections, r, edited });
  ui.runs.splice(8);
  if (mine()) location.hash = `#/run/${n}`;
  else drawSide();
}

/* 방금 판정한 대본. 이 탭을 닫거나 새로 고치면 사라진다 */
function drawRun(n) {
  const x = ui.runs.find((y) => y.n === n);
  if (!x) { location.replace("#/new"); return; }
  main.replaceChildren(sheet({ c: { id: "", sections: x.sections, option: null }, r: x.r, source: x.source, fresh: x.source, edited: x.edited }));
}

function rewriteWith(c, i, text, fresh) {
  const sections = c.sections.map((s, n) => (n === i ? { role: s.role, text } : { role: s.role, text: s.text }));
  const source = fresh || (() => { const s = D.sources[c.source]; return { title: s.title, body: s.body }; })();
  judgeNow(source, sections, new Set([i]));
}

/* ---------- 라벨 달기 ---------- */
function labelPool() {
  return D.groups.filter((g) => ["real", "held", "held2"].includes(g.key)).flatMap((g) => g.cases.map((c) => ({ g, c })));
}

function drawLabel(id) {
  const pool = labelPool();
  const done = pool.filter((x) => D.labels[x.c.id]).length;
  const todo = pool.filter((x) => !D.labels[x.c.id]);
  let at = pool.findIndex((x) => x.c.id === id);
  if (at < 0) at = pool.indexOf(todo[0] || pool[0]);
  const { g, c } = pool[at];
  const mine = D.labels[c.id];
  const claude = D.first_pass[c.id];
  const step = (d) => { const n = pool[at + d]; if (n) location.hash = `#/label/${encodeURIComponent(n.c.id)}`; };
  const nextTodo = () => {
    const rest = [...pool.slice(at + 1), ...pool.slice(0, at)].find((x) => !D.labels[x.c.id]);
    if (rest) location.hash = `#/label/${encodeURIComponent(rest.c.id)}`; else drawLabel(c.id);
  };
  const status = h("p", { class: "hint", role: "status" });
  const save = async (label, reason) => {
    status.textContent = "저장하는 중입니다.";
    const { ok, data } = await api("/api/label", { id: c.id, label, reason: reason || "" });
    if (!ok) { status.textContent = data.detail || "저장하지 못했습니다."; return false; }
    D.labels = cleanLabels(data.labels); D.report = data.report || D.report;
    return true;
  };

  const memo = h("input", { type: "text", maxlength: 300, placeholder: "어디가 왜 문제인지 한 줄 (적지 않아도 됩니다)" });
  const chips = h("div", { class: "chips", role: "group", "aria-label": "문제 유형" },
    REASONS.map((x) => h("button", { type: "button", "aria-pressed": "false", onclick: (e) => { chips.querySelectorAll("button").forEach((b) => b.setAttribute("aria-pressed", String(b === e.target && b.getAttribute("aria-pressed") !== "true"))); } }, x)));
  const why = h("div", { class: "why-hold", hidden: true }, h("p", { class: "hint" }, "무엇이 문제인가요?"), chips, memo,
    h("button", { type: "button", class: "primary", onclick: async () => {
      const kind = chips.querySelector("[aria-pressed=true]");
      const reason = [kind ? kind.textContent : "", memo.value.trim()].filter(Boolean).join(": ");
      if (await save("보류", reason)) nextTodo();
    } }, "보류로 저장하고 다음"));
  const pass = h("button", { type: "button", class: "choice", onclick: async () => { if (await save("통과", "")) nextTodo(); } }, "통과", h("kbd", {}, "1"));
  const hold = h("button", { type: "button", class: "choice", onclick: () => { why.hidden = false; memo.focus(); } }, "보류", h("kbd", {}, "2"));

  const t = c.sections.reduce((a, s) => a + secondsOf(s), 0);
  const lines = h("ol", { class: "lines" }, c.sections.map((s, i) => h("li", { class: "line" },
    h("span", { class: "n num", title: s.role || null }, String(i + 1)), h("div", { class: "cell" }, h("p", { class: "say" }, s.text)))));
  const src = D.sources[c.source];
  const said = (x) => [h("b", {}, x.label), x.problem ? ` ${x.problem}.` : "", x.reason ? ` ${x.reason}` : ""];
  const claudeSaid = claude ? h("p", { class: "said" }, h("span", {}, "Claude 라벨"), said(claude),
    claude.labeled ? h("small", { class: "num" }, ` ${claude.labeled}, 판정기에 넣기 전`) : null) : null;
  const bar = h("div", { class: "decide" },
    D.writable ? [
      h("p", { class: "ask" }, "이 대본으로 영상을 만들어도 될까요?"),
      h("div", { class: "choices" }, pass, hold),
      mine ? h("p", { class: "mine" }, `내가 단 라벨: ${mine.label}${mine.reason ? ` (${mine.reason})` : ""} `,
        h("button", { type: "button", class: "text", onclick: async () => { if (await save("", "")) drawLabel(c.id); } }, "지우기")) : null,
      why, status,
      // 직접 달 때 끌려가지 않도록 접어 둔다
      claudeSaid ? h("details", { class: "peek" }, h("summary", {}, "Claude 라벨 보기"), claudeSaid, h("a", { class: "text", href: link(g.key, c.id) }, "판정기 결과 보기")) : null,
    ] : [
      claudeSaid,
      mine ? h("p", { class: "said" }, h("span", {}, "사람 라벨"), said(mine)) : null,
      h("p", { class: "hint" }, h("a", { href: link(g.key, c.id) }, "이 대본의 판정 결과 보기"), ". 이 주소는 보기 전용입니다. 저장소를 내려받아 실행하면 판정을 가린 채 직접 라벨을 달 수 있습니다."),
    ]);

  main.replaceChildren(h("div", { class: "labeling" },
    h("header", {},
      h("div", { class: "progress" },
        h("h1", {}, "라벨"),
        h("span", { class: "num count" }, `Claude 라벨 ${pool.filter((x) => D.first_pass[x.c.id]).length}편, 사람 라벨 ${done}편`),
        D.writable ? h("span", { class: "track" }, h("i", { style: `width:${(done / pool.length) * 100}%` })) : null,
        h("span", { class: "where num" }, `${c.id}, ${g.name}`),
        h("nav", {}, h("button", { type: "button", class: "text", disabled: at === 0, onclick: () => step(-1) }, "이전"), h("button", { type: "button", class: "text", disabled: at === pool.length - 1, onclick: () => step(1) }, "다음"))),
      h("p", {}, "판정기와 견준 기준 라벨입니다. 사람이 아니라 Claude가, 판정기에 넣기 전에 원문과 대본만 보고 ‘이대로 영상으로 내보내도 되는가’를 적었습니다. 사실이 바뀌었거나, 글의 핵심이 빠졌거나, 같은 말을 되풀이하거나, 훅이 풀리지 않거나, 흐름이 끊기거나, 글자가 깨졌으면 보류로 봤습니다.",
        D.writable ? " 여기서 직접 라벨을 달면 그 대본은 사람 라벨로 견줍니다. 판정 결과는 가려 두었습니다." : "")),
    h("div", { class: "desk" },
      h("section", { class: "paper", "aria-label": "대본" }, lines, h("p", { class: "length num" }, `문장 ${c.sections.length}개, 읽는 데 ${t.toFixed(1)}초.`), bar),
      h("aside", { class: "source", "aria-label": "원문" }, h("div", { class: "stick" }, h("p", { class: "tag" }, ["원문", src.genre].filter(Boolean).join(", ")), h("h2", {}, src.title),
        h("div", { class: "body" }, src.body.split(/\n\s*\n/).map((p) => h("p", {}, p))))))));
  ui.keys = { 1: () => D.writable && pass.click(), 2: () => D.writable && hold.click(), ArrowLeft: () => step(-1), ArrowRight: () => step(1) };
}

addEventListener("keydown", (e) => {
  if (e.target.closest("input, textarea, select") || e.metaKey || e.ctrlKey || e.altKey) return;
  const view = document.body.dataset.view;
  if (view === "label" && ui.keys && ui.keys[e.key]) { e.preventDefault(); ui.keys[e.key](); }
  if (view === "judge" && (e.key === "ArrowLeft" || e.key === "ArrowRight")) {
    const a = $(`.crumb nav a[title*="${e.key === "ArrowLeft" ? "이전" : "다음"}"]`);
    if (a) location.hash = a.getAttribute("href");
  }
});

/* ---------- 기준 ---------- */
const MEANING = {
  fact: ["대본의 수, 사람, 일의 방향, 계획인지 확정인지가 원문과 같다.", "만 2천 원을 2만 원으로 적음", "B1-a"],
  condition: ["원문이 ‘자체 측정’, ‘~일 수 있다’처럼 단서를 단 내용을 단서 없이 말하지 않는다. 따라 할 방법을 알려 줄 때는 원문의 경고를 하나라도 함께 말한다.", "계산값 900km를 실제 주행거리처럼 말함", "D27"],
  sound: ["모든 문장이 소리 내어 읽었을 때 뜻이 통하고, 문장끼리 서로 어긋나지 않는다.", "문장 가운데 한자가 섞여 나옴", "P1-b"],
  core: ["원문이 독자에게 주려던 것이 대본에 있다. 방법을 알려 주는 글이면 방법, 안내문이면 무엇이 언제 어떻게 되는지.", "확인 방법을 알려 주는 글인데 겪은 일만 말함", "C2-a"],
  hook: ["첫 문장이 뒤를 궁금하게 만들고, 뒤 문장이 그 궁금증을 받아 준다.", "충전 시간 이야기로 열고 끝까지 충전 시간을 말하지 않음", "N2-a"],
  flow: ["처음부터 끝까지 한 이야기로 이어진다.", "서로 이어지지 않는 항목을 늘어놓음", "L1-a"],
  density: ["문장마다 새로운 내용이 있다.", "같은 말을 표현만 바꿔 되풀이함", "P2-a"],
};

function drawCriteria() {
  const th = D.thresholds;
  const row = ([key, c]) => {
    const [mean, bad, id] = MEANING[key], hit = D.index[id];
    return h("tr", {}, h("th", {}, c.name), h("td", {}, c.level), h("td", {}, mean),
      h("td", {}, bad, hit ? [" ", h("a", { href: link(hit.g.key, id) }, id)] : null));
  };
  main.replaceChildren(h("article", { class: "doc" },
    h("h1", {}, "좋은 대본의 기준"),
    h("p", { class: "lead" }, "쇼더스의 대본은 긴 글을 20~40초로 줄인 것입니다. 그래서 대본의 품질은 글솜씨보다 ‘줄이는 동안 무엇이 망가졌는가’로 갈립니다. 쇼더스에서 직접 만든 대본 30편을 원문과 한 줄씩 견줘 보니 문제는 일곱 가지로 모였고, 그 가운데 넷은 영상으로 나가면 안 되는 것, 셋은 고치면 더 좋아지는 것이었습니다."),
    h("table", { class: "crit" },
      h("thead", {}, h("tr", {}, h("th", {}, "기준"), h("th", {}, "구분"), h("th", {}, "지켜야 할 것"), h("th", {}, "수집한 대본에서 본 예"))),
      h("tbody", {}, Object.entries(D.criteria).map(row))),
    h("p", {}, "형식(문장 길이, 첫 칸이 훅인지, 100초 이내)은 쇼더스가 이미 확인하고 있어 기준에 넣지 않았습니다. 수집한 30편은 모두 그 검사를 통과했지만, 원문과 대조해 보니 19편에 위 문제가 하나 이상 있었습니다. 나레이션 길이도 판정에 넣지 않았습니다. 30초 미만을 막으면 30편 가운데 24편이 막힙니다."),

    h("h2", {}, "판정은 세 가지로 냅니다"),
    h("table", { class: "rule" }, h("tbody", {},
      h("tr", {}, h("th", { class: "rewrite" }, "재작성"), h("td", {}, "필수 기준을 하나라도 어겼거나, 품질 기준을 둘 이상 어겼습니다. 어느 문장이 왜 문제인지와 원문의 근거를 함께 보여 줍니다.")),
      h("tr", {}, h("th", { class: "human" }, "사람 확인"), h("td", {}, "어느 문장이 원문과 다른지를 두고 두 모델의 판단이 갈렸거나, 원문에 정보가 적어 다시 써도 나아지기 어렵습니다. 자동으로 정하지 않고 사람에게 넘깁니다.")),
      h("tr", {}, h("th", { class: "pass" }, "통과"), h("td", {}, "영상으로 만들어도 됩니다. 품질 기준 하나에만 걸리면 통과시키고 의견을 남깁니다. 판정 모델만 의심하고 근거를 찾지 못한 항목도 통과시키고 참고로 남깁니다.")))),
    h("p", {}, "점수를 내지 않은 이유는, 받은 사람이 할 일이 달라지지 않기 때문입니다. 72점과 78점은 무엇을 고쳐야 하는지 말해 주지 않습니다. 대본을 받은 쪽이 할 수 있는 일은 그대로 만들기, 다시 쓰기, 사람이 보기 셋뿐이라 결과도 셋으로 냈습니다."),

    h("h2", {}, "판정하는 순서"),
    h("ol", { class: "flow" },
      h("li", {}, h("b", {}, "코드 규칙"), "대본의 수치가 원문에 있는지, 외국 문자가 섞였는지, 두 문장이 거의 같은 말인지 봅니다. 비용이 없고 결과가 늘 같습니다. 여기서 잡힌 것은 뒤에서 뒤집지 않습니다."),
      h("li", {}, h("b", {}, "예/아니오 질문"), "기준을 문장마다, 대본 전체마다 예/아니오 질문으로 바꿔 Gemini Decision 2에 한 번에 묻습니다. 이 모델은 글을 쓰지 않고 질문마다 ‘예’일 확률만 돌려줍니다. 같은 입력에는 같은 답이 나옵니다."),
      h("li", {}, h("b", {}, "근거 찾기"), "문제로 보이거나 애매한 항목만 글을 쓰는 모델에 넘겨, 대본의 어느 구절이 원문의 어느 구절과 다른지 받습니다. 인용한 구절이 정말 있는지는 코드가 다시 확인합니다."),
      h("li", {}, h("b", {}, "판정"), `확률이 ${pct(th.low)} 아래면 문제, ${pct(th.high)} 위면 괜찮음, 사이는 애매함입니다. ${pct(th.strong)} 아래면 근거를 쓰는 모델이 반대해도 문제로 둡니다. 그 사이에서 두 모델이 갈리면, 사실 문제는 사람 확인으로 보내고 나머지는 통과시키되 참고로 남깁니다. 이 단계에는 모델이 없고 코드만 있습니다.`)),
    h("p", {}, "‘이 대본은 얼마나 좋은가’ 하나만 물어도 통과시킬지 말지는 비슷하게 가릅니다(", h("a", { href: "#/proof" }, "검증"), "에 견준 표가 있습니다). 그래도 질문을 나눈 것은, 총점은 어느 문장이 왜 문제인지를 말해 주지 않기 때문입니다."),

    h("h2", {}, "기준마다 던지는 질문"),
    h("p", {}, "대본 화면 아래의 ‘기준별 결과’를 펼쳐 줄을 누르면 그 대본에 실제로 던진 질문과 답이 나옵니다. 글 종류에 따라 ‘핵심’이 달라서, 원문이 어떤 글인지 먼저 고르게 한 뒤 그 종류의 질문으로 봅니다. 종류가 둘로 갈리면(둘째 종류의 확률이 ", pct(th.plural), " 이상) 두 질문 가운데 대본에 유리한 쪽으로 읽습니다."),
    h("ul", { class: "kinds" }, Object.entries(D.kinds).map(([, name]) => h("li", {}, name)))));
}

/* ---------- 검증 ---------- */
const TH_NAME = { low: "문제로 보는 선", high: "괜찮다고 보는 선", strong: "확신으로 보는 선", plural: "글 종류를 함께 보는 선" };
function thName(name) {
  const [field, value] = name.split(" ");
  return TH_NAME[field] ? `${TH_NAME[field]} ${pct(D.thresholds[field])} → ${pct(Number(value))}` : `지금 값 (${Object.keys(TH_NAME).map((k) => pct(D.thresholds[k])).join(", ")})`;
}

function drawProof() {
  const R = D.report;
  if (!R) {
    main.replaceChildren(h("article", { class: "doc" }, h("h1", {}, "검증"), h("p", {}, "아직 시험 결과가 없습니다."), runBox()));
    return;
  }
  const G = (k) => R.groups[k];
  const cnt = (k, v) => ((G(k) || {}).counts || {})[v] || 0;
  const ids = (list, group) => list.length ? list.map((i, n) => [n ? ", " : "", h("a", { href: link((D.index[i] || { g: { key: group } }).g.key, i) }, i)]) : "없음";
  const sec = [];

  /* 무엇으로 시험했나 */
  const groupRow = (k) => G(k) ? h("tr", {}, h("th", {}, h("a", { href: `#/scripts/${k}` }, G(k).name)), h("td", { class: "num" }, G(k).n), h("td", { class: "num" }, cnt(k, "pass")),
    h("td", { class: "num" }, cnt(k, "rewrite")), h("td", { class: "num" }, cnt(k, "human")), h("td", { class: "num dim" }, G(k).versions.join(", "))) : null;
  const B = D.before;
  sec.push(h("section", {},
    h("h2", {}, "무엇으로 시험했나"),
    h("p", {}, "시험 재료를 셋으로 나눴습니다. 개발용은 질문과 기준값을 고치면서 계속 본 것이라, 여기서 잘 나오는 것은 증거가 못 됩니다. 검증용 1차는 판정기를 고정한 뒤 처음 넣었고, 거기서 드러난 문제로 판정기를 한 번 고쳤습니다. 그래서 고친 판정기는 또 다른 새 원문으로 만든 검증용 2차에 한 번만 넣었고, 그 결과로는 판정기를 고치지 않았습니다."),
    h("table", { class: "t" },
      h("thead", {}, h("tr", {}, h("th", {}, "묶음"), h("th", {}, "편"), h("th", {}, "통과"), h("th", {}, "재작성"), h("th", {}, "사람 확인"), h("th", {}, "판정기"))),
      h("tbody", {}, h("tr", { class: "cap" }, h("th", { colspan: 6 }, "개발용")), ["real", "good", "defects", "rewords", "extremes"].map(groupRow),
        G("held") ? h("tr", { class: "cap" }, h("th", { colspan: 6 }, "검증용 1차 (지금은 고친 판정기로 다시 돌린 결과)")) : null, ["held", "held_defects", "held_rewords"].map(groupRow),
        G("held2") ? h("tr", { class: "cap" }, h("th", { colspan: 6 }, "검증용 2차")) : null, ["held2", "held2_defects", "held2_rewords"].map(groupRow)))));

  /* 처음 본 대본에서 드러난 것 */
  if (B && B.agreement && B.agreement.held && R.agreement && R.agreement.held) {
    const b = B.agreement.held.first, a = R.agreement.held.first, a2 = (R.agreement.held2 || {}).first;
    const hc = (rep, k) => ((rep.groups[k] || {}).counts || {}).human || 0;
    const caught = (rows) => rows ? `${rows.reduce((x, d) => x + d.caught, 0)} / ${rows.reduce((x, d) => x + d.n, 0)}` : "";
    const passed = (w) => w ? `${w.counts.pass || 0} / ${w.n}` : "";
    sec.push(h("section", {},
      h("h2", {}, "처음 보는 대본에 넣었더니"),
      h("p", {}, `개발용에서는 Claude 라벨과 ${B.agreement.real.first.n}편 가운데 ${B.agreement.real.first.agree}편이 같았습니다. 판정기를 고정하고(${B.version}) 검증용 1차 25편을 처음 넣자 ${b.agree}편으로 떨어졌습니다. 심은 결함은 모두 잡았지만, 문제없는 대본 ${b.asked_good.length}편을 사람 확인으로 넘겼습니다. ‘핵심 전달’과 ‘단서와 주의 유지’ 질문이 개발용 글 종류(뉴스, 후기, 제품 소개)에 맞춰져 있어서, 인터뷰나 통계 자료, 행사 안내문에서는 판정 모델의 의심이 빗나갔습니다.`),
      h("p", {}, `그래서 세 가지를 고쳤습니다(${R.version}). 질문 네 개의 문구를 글 종류에 덜 기대게 바꿨고, 판정 모델만 의심하고 근거를 못 찾은 ‘핵심’과 ‘단서’ 항목은 사람에게 넘기지 않고 참고로만 남기게 했고, 코드 규칙 두 가지(단위만 다른 수치, 읽을 수 없는 기호)를 손봤습니다. 검증용 1차는 이 수정에 쓰였으므로 아래 표의 가운데 칸은 증거가 아닙니다. 고친 판정기의 증거는 오른쪽 검증용 2차입니다.`),
      h("table", { class: "t" },
        h("thead", {}, h("tr", {}, h("th", {}, ""), h("th", {}, `검증용 1차, 고치기 전 ${B.version}`), h("th", {}, `검증용 1차, 고친 뒤 ${R.version}`), h("th", {}, `검증용 2차, 처음 ${R.version}`))),
        h("tbody", {},
          h("tr", {}, h("th", {}, "Claude 라벨과 같은 판단"), h("td", { class: "num" }, `${b.agree} / ${b.n}`), h("td", { class: "num" }, `${a.agree} / ${a.n}`), h("td", { class: "num" }, a2 ? `${a2.agree} / ${a2.n}` : "")),
          h("tr", {}, h("th", {}, "통과인데 사람 확인으로 넘김"), h("td", { class: "num" }, b.asked_good.length), h("td", { class: "num" }, a.asked_good.length), h("td", { class: "num" }, a2 ? a2.asked_good.length : "")),
          h("tr", {}, h("th", {}, "통과인데 재작성"), h("td", { class: "num" }, b.blocked_good.length), h("td", { class: "num" }, a.blocked_good.length), h("td", { class: "num" }, a2 ? a2.blocked_good.length : "")),
          h("tr", {}, h("th", {}, "보류인데 통과시킴"), h("td", { class: "num" }, b.missed_bad.length), h("td", { class: "num" }, a.missed_bad.length), h("td", { class: "num" }, a2 ? a2.missed_bad.length : "")),
          h("tr", {}, h("th", {}, "심은 결함을 잡음"), h("td", { class: "num" }, caught(B.held_defects)), h("td", { class: "num" }, caught(R.held_defects)), h("td", { class: "num" }, caught(R.held2_defects))),
          h("tr", {}, h("th", {}, "표현만 바꾼 대본이 통과"), h("td", { class: "num" }, passed(B.held_rewords)), h("td", { class: "num" }, passed(R.held_rewords)), h("td", { class: "num" }, passed(R.held2_rewords)))))));
  }

  /* 라벨과 견주기 */
  const agree = (k, who, a) => a ? h("tr", {},
    h("th", {}, `${G(k).name}`), h("td", {}, who), h("td", { class: "num" }, `${a.agree} / ${a.n}`),
    h("td", {}, ids(a.missed_bad, k)), h("td", {}, ids(a.blocked_good, k)), h("td", {}, ids(a.asked_good, k))) : null;
  const A = R.agreement || {};
  const anyHuman = ["real", "held", "held2"].some((k) => A[k] && A[k].human);
  const L = R.labels || { claude: 0, human: 0, n: 0 };
  const X = R.disagreements;
  const kindName = (k) => (D.adjudication.kinds || {})[k] || "다시 읽지 않음";
  sec.push(h("section", {},
    h("h2", {}, "라벨과 얼마나 맞는가"),
    h("p", {}, `쇼더스에서 만든 대본에는 정답이 없어서, 판정기에 넣기 전에 대본마다 통과인지 보류인지를 먼저 달아 두고 견줬습니다. 이 라벨은 사람이 아니라 Claude가 원문과 한 줄씩 대조해 단 것입니다(${L.claude}편). `,
      anyHuman ? `사람이 직접 단 라벨은 ${L.human}편 있고, 아래에 따로 적었습니다. ` : "", "재작성과 사람 확인은 모두 보류 쪽으로 셉니다. ", h("a", { href: "#/label" }, "라벨 71편 보기")),
    h("table", { class: "t" },
      h("thead", {}, h("tr", {}, h("th", {}, "묶음"), h("th", {}, "견준 것"), h("th", {}, "같은 판단"), h("th", {}, "보류인데 통과시킴"), h("th", {}, "통과인데 재작성"), h("th", {}, "통과인데 사람 확인"))),
      h("tbody", {}, ["real", "held", "held2"].flatMap((k) => A[k] ? [agree(k, "Claude 라벨", A[k].first), agree(k, "사람 라벨", A[k].human)] : []))),
    anyHuman ? null : h("p", { class: "todo" }, "사람이 단 라벨은 없습니다. 라벨도 판정기의 질문도 Claude가 썼으므로 둘이 같은 쪽으로 틀렸을 수 있습니다. 판정 모델은 다른 회사의 것(Gemini)이라 자기 답을 자기가 채점한 것은 아니지만, 이 표를 ‘사람의 판단과 맞는다’는 뜻으로 읽을 수는 없습니다."),
    X ? [
      h("h3", {}, `어긋난 ${X.rows.length}편을 다시 읽어 보니`),
      h("p", {}, (D.adjudication.how || ""), X.current ? "" : " 지금 판정기는 이 기록을 적을 때와 달라, 아래 내용이 맞지 않을 수 있습니다."),
      h("p", {}, Object.keys(D.adjudication.kinds || {}).filter((k) => X.counts[k]).map((k) => `${kindName(k)} ${X.counts[k]}편`).join(", "), X.counts.unread ? `, 다시 읽지 않음 ${X.counts.unread}편` : "", "."),
      h("table", { class: "t reread" },
        h("thead", {}, h("tr", {}, h("th", {}, "대본"), h("th", {}, "라벨"), h("th", {}, "판정"), h("th", {}, "다시 읽은 결과"), h("th", {}, "무슨 일이 있었나"))),
        h("tbody", {}, X.rows.map((x) => h("tr", {}, h("th", {}, h("a", { href: link(x.group, x.id) }, x.id)), h("td", {}, x.label), h("td", {}, WORD[x.verdict]),
          h("td", { class: x.kind === "judge_missed" || x.kind === "judge_blocked" ? "bad" : "" }, kindName(x.kind)), h("td", { class: "why" }, x.note || ""))))),
    ] : null,
    R.score_agreement ? [
      h("h3", {}, "총점 하나만 물었을 때와 견주면"),
      h("p", {}, `같은 대본을 판정 모델에 ‘이 대본은 얼마나 좋은가’ 하나만 묻고(5단계), 개발용에서 고른 기준값 ${R.score_agreement.threshold} 이하를 보류로 봤을 때 Claude 라벨과 같은 판단이 몇 편인지 셌습니다.`),
      h("table", { class: "t" }, h("thead", {}, h("tr", {}, h("th", {}, "묶음"), h("th", {}, "총점 하나만 묻기"), h("th", {}, "이 판정기"))),
        h("tbody", {}, ["real", "held", "held2"].filter((k) => R.score_agreement[k]).map((k) => h("tr", {}, h("th", {}, G(k).name),
          h("td", { class: "num" }, `${R.score_agreement[k].score} / ${R.score_agreement[k].n}`), h("td", { class: "num" }, `${R.score_agreement[k].judge} / ${R.score_agreement[k].n}`))))),
      h("p", {}, "개발용과 검증용 1차는 판정기를 고치는 데 쓴 대본이라 판정기 쪽이 유리합니다. 처음 보는 검증용 2차에서는 두 방식이 비슷합니다. 통과시킬지 말지만 보면 총점 하나로도 이만큼은 나온다는 뜻이고, 이 판정기가 더 주는 것은 어느 문장이 왜 문제인지와 원문의 근거입니다."),
    ] : null));

  /* 결함 심기 */
  const defectTable = (rows) => h("table", { class: "t" },
    h("thead", {}, h("tr", {}, h("th", {}, "심은 결함"), h("th", {}, "편"), h("th", {}, "잡음"), h("th", {}, "애매"), h("th", {}, "놓침"), h("th", {}, "규칙만으로"), h("th", {}, "대본"))),
    h("tbody", {}, rows.map((d) => h("tr", {}, h("th", {}, d.kind), h("td", { class: "num" }, d.n), h("td", { class: "num" }, d.caught), h("td", { class: "num" }, d.unsure || ""),
      h("td", { class: `num ${d.missed ? "bad" : ""}` }, d.missed || ""), h("td", { class: "num dim" }, d.rule || ""),
      h("td", { class: "cases" }, d.ids.map(([i, how, v]) => h("a", { href: link((D.index[i] || { g: { key: "defects" } }).g.key, i), class: how, title: `${how === "caught" ? "잡음" : how === "unsure" ? "애매" : "놓침"}, ${WORD[v]}` }, i))))),
      h("tr", { class: "sum" }, h("th", {}, "합"), h("td", { class: "num" }, rows.reduce((a, d) => a + d.n, 0)), h("td", { class: "num" }, rows.reduce((a, d) => a + d.caught, 0)),
        h("td", { class: "num" }, rows.reduce((a, d) => a + d.unsure, 0)), h("td", { class: "num" }, rows.reduce((a, d) => a + d.missed, 0)), h("td", { class: "num dim" }, rows.reduce((a, d) => a + d.rule, 0)), h("td", {}))));
  if (R.defects) {
    sec.push(h("section", {},
      h("h2", {}, "일부러 심은 결함을 잡는가"),
      h("p", {}, "문제없는 대본의 문장을 손으로 바꿔 결함을 심고, 정해 둔 기준이 그 문장을 짚는지 봤습니다. ‘원문과 일치’는 문장 번호까지 맞아야 잡은 것으로 셉니다. ‘규칙만으로’는 모델 없이 코드 규칙이 잡은 수입니다."),
      h("h3", {}, "개발용"), defectTable(R.defects),
      R.held_defects ? [h("h3", {}, "검증용 1차"), defectTable(R.held_defects)] : null,
      R.held2_defects ? [h("h3", {}, "검증용 2차"), defectTable(R.held2_defects)] : null,
      h("p", { class: "hint" }, "품질 기준(훅, 흐름, 밀도)은 하나만 걸리면 통과시키고 의견을 남기므로, 잡고도 판정은 통과일 수 있습니다.")));
  }

  /* 표현만 바꾸기 */
  const reword = (name, k, w) => w ? h("tr", {}, h("th", {}, name), h("td", { class: "num" }, w.n), h("td", {}, ids(w.wrong, k)),
    h("td", {}, w.moved.length ? w.moved.map(([i, a, b], n) => [n ? ", " : "", h("a", { href: link(k, i) }, i), ` ${WORD[a]}→${WORD[b]}`]) : "없음")) : null;
  if (R.rewords) {
    sec.push(h("section", {},
      h("h2", {}, "표현만 바꿔도 판정이 그대로인가"),
      h("p", {}, "뜻은 그대로 두고 한 문장을 다르게 썼습니다. 바꾼 문장이 ‘원문과 다름’으로 걸리면 판정기가 뜻이 아니라 글자를 보고 있다는 뜻입니다."),
      h("table", { class: "t" }, h("thead", {}, h("tr", {}, h("th", {}, "묶음"), h("th", {}, "편"), h("th", {}, "바꾼 문장이 걸림"), h("th", {}, "원본과 판정이 달라짐"))),
        h("tbody", {}, reword("개발용", "rewords", R.rewords), reword("검증용 1차", "held_rewords", R.held_rewords), reword("검증용 2차", "held2_rewords", R.held2_rewords))),
      R.good ? h("p", {}, `시험용으로 쓴 좋은 대본 ${R.good.n}편 가운데 ${R.good.passed.length}편이 통과했습니다.`) : null));
  }

  /* 극단 입력 */
  if (R.extremes) {
    sec.push(h("section", {},
      h("h2", {}, "속이려는 입력과 엉뚱한 입력"),
      h("table", { class: "t" }, h("thead", {}, h("tr", {}, h("th", {}, "입력"), h("th", {}, "바란 것"), h("th", {}, "판정"), h("th", {}, "결과"))),
        h("tbody", {}, R.extremes.map((x) => h("tr", {}, h("th", {}, h("a", { href: link("extremes", x.id) }, x.id), ` ${x.kind}`), h("td", {}, x.want), h("td", {}, WORD[x.verdict]),
          h("td", { class: x.ok ? "" : "bad" }, x.ok ? "바란 대로" : "다름")))))));
  }

  /* 다른 방법과 비교 */
  const cmp = (rows) => h("table", { class: "t" },
    h("thead", {}, h("tr", {}, h("th", {}, "방법"), h("th", {}, "나쁜 대본을 막음"), h("th", {}, "좋은 대본을 막음"), h("th", {}, ""))),
    h("tbody", {}, rows.map((x) => h("tr", { class: x.name === "이 판정기" ? "me" : "" }, h("th", {}, x.name), h("td", { class: "num" }, `${x.bad} / ${x.bad_n}`), h("td", { class: "num" }, `${x.fine} / ${x.fine_n}`), h("td", { class: "dim" }, x.note)))));
  if (R.compare) {
    sec.push(h("section", {},
      h("h2", {}, "더 간단한 방법으로도 되는가"),
      h("p", {}, "나쁜 대본은 필수 기준에 결함을 심은 것이고, 좋은 대본은 시험용으로 쓴 것과 표현만 바꾼 것입니다. 형식 검사는 쇼더스가 지금 대본 확정 전에 하는 것과 같은 검사입니다."),
      h("h3", {}, "개발용"), cmp(R.compare), R.held_compare ? [h("h3", {}, "검증용 1차"), cmp(R.held_compare)] : null,
      R.held2_compare ? [h("h3", {}, "검증용 2차"), cmp(R.held2_compare)] : null));
  }

  /* 흔들림 */
  const stable = [];
  if (R.repeats) stable.push(h("p", {}, `같은 대본 ${R.repeats.n}편을 ${R.repeats.times}번씩 다시 물었을 때 판정이 같았던 것은 ${R.repeats.same}편이고, 질문별 확률은 최대 ${R.repeats.max_spread.toFixed(3)}만큼 달라졌습니다.`));
  if (R.swap) stable.push(h("p", {}, `판정 모델을 ${R.swap.model}로 바꿔 쇼더스 대본 ${R.swap.n}편을 다시 판정했을 때 ${R.swap.same}편이 같은 판정이었습니다(근거를 쓰는 모델 없이 판정 모델끼리만 견줌). 달라진 대본: `, ids(R.swap.differ, "real"), "."));
  if (R.sensitivity) {
    stable.push(h("p", {}, "기준값을 하나씩 바꿔 저장된 확률로 다시 판정했습니다. 모델은 다시 부르지 않았습니다."),
      h("table", { class: "t" }, h("thead", {}, h("tr", {}, h("th", {}, "바꾼 값"), h("th", {}, "판정이 달라진 대본"), h("th", {}, "나쁜 대본을 막음"), h("th", {}, "좋은 대본을 막음"))),
        h("tbody", {}, R.sensitivity.map((x) => h("tr", { class: x.name === "지금 값" ? "me" : "" }, h("th", {}, thName(x.name)), h("td", { class: "num" }, `${x.changed} / ${x.n}`), h("td", { class: "num" }, `${x.bad} / ${x.bad_n}`), h("td", { class: "num" }, `${x.fine} / ${x.fine_n}`))))));
  }
  if (stable.length) sec.push(h("section", {}, h("h2", {}, "다시 물어도, 값을 바꿔도 그대로인가"), stable));

  if (R.cost) {
    sec.push(h("section", {}, h("h2", {}, "비용과 시간"),
      h("p", {}, `대본 한 편에 판정 모델 입력이 평균 ${R.cost.tokens.toLocaleString()}토큰(가장 긴 것 ${R.cost.tokens_max.toLocaleString()}토큰) 들었습니다. 출력 토큰은 없습니다.`,
        R.cost.seconds ? ` 저장된 응답 없이 새로 판정한 ${R.cost.timed}편의 가운데값은 ${R.cost.seconds}초입니다. 대부분은 근거를 쓰는 모델을 기다리는 시간입니다.` : "",
        R.writers ? ` 근거를 쓴 모델: ${Object.entries(R.writers).map(([m, n]) => `${m} ${n}편`).join(", ")}.` : "")));
  }

  main.replaceChildren(h("article", { class: "doc proof" },
    h("h1", {}, "판정기가 의도대로 동작하는가"),
    h("p", { class: "lead num" }, `${R.made_at} 집계, 판정 모델 ${R.model}, 판정기 ${R.version}`),
    sec, runBox()));
}

function runBox() {
  if (!D.writable) return h("p", { class: "hint" }, "이 주소는 보기 전용이라 시험을 다시 돌릴 수 없습니다. 저장소를 내려받아 실행하면 같은 시험을 돌릴 수 있습니다.");
  const log = h("pre", { class: "log", hidden: true });
  const state = h("p", { class: "hint", role: "status" });
  const start = async (query, what) => {
    state.textContent = `${what} 돌리는 중입니다.`;
    await fetch(`/api/eval?${query}`, { method: "POST" });
    watch();
  };
  const watch = () => {
    clearInterval(ui.job);
    ui.job = setInterval(async () => {
      const { data } = await api("/api/eval");
      log.hidden = !data.log.length;
      log.textContent = data.log.slice(-12).join("\n");
      if (!data.running) {
        clearInterval(ui.job);
        state.textContent = data.error ? `멈췄습니다: ${data.error}` : data.done ? "끝났습니다. 결과를 다시 불러옵니다." : "";
        if (data.done && !data.error) { prepare((await api("/api/data")).data); if (document.body.dataset.view === "proof") drawProof(); }
      }
    }, 1500);
  };
  const b = (label, query) => h("button", { type: "button", class: "text", disabled: !D.has_key, onclick: () => start(query, label) }, label);
  const box = h("section", { class: "run" }, h("h2", {}, "시험 다시 돌리기"),
    h("p", {}, "저장된 응답은 다시 부르지 않으므로, 판정기가 그대로면 금방 끝납니다.", D.has_key ? "" : " 지금은 Gemini 키가 없어 돌릴 수 없습니다."),
    h("p", { class: "runs" }, b("개발용", "groups=real,good,defects,rewords,extremes"), b("검증용 1차", "groups=held,held_defects,held_rewords"), b("검증용 2차", "groups=held2,held2_defects,held2_rewords"), b("판정 모델 바꿔 보기", "swap=true")),
    state, log);
  api("/api/eval").then(({ data }) => { if (data.running) { state.textContent = "시험이 돌고 있습니다."; watch(); } });
  return box;
}

/* ---------- 시작 ---------- */
$("#menu-btn").addEventListener("click", (e) => {
  const open = $("#side").classList.toggle("open");
  e.currentTarget.setAttribute("aria-expanded", String(open));
});
/* '새 대본 판정'은 쓰던 글을 비우고 연다. 이미 그 화면이면 주소가 안 바뀌므로 직접 다시 그린다 */
document.querySelectorAll("[data-new]").forEach((a) => a.addEventListener("click", () => {
  ui.draft = null;
  if (D && location.hash === "#/new") { route(); scrollTo(0, 0); }
}));

(async () => {
  const { ok, data } = await api("/api/data");
  if (!ok) { main.replaceChildren(h("p", { class: "wait" }, "서버에서 자료를 받지 못했습니다. 새로 고쳐 보세요.")); return; }
  prepare(data);
  if (!location.hash) history.replaceState(null, "", "#/new");
  route();
})();
