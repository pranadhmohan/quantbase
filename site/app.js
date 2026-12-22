"use strict";
// QuantBase site. Reads data/companies.json and data/patterns.json.
// Event row: [date, timing, raw 1/3/7/30, vs market 1/3/7/30, result] (moves in %). No raw estimates: see README.
const MOVE = 2; // index of the first move
const $ = (id) => document.getElementById(id);
const esc = (s) => String(s).replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
const DAYS = [1, 3, 7, 30];
const COLOR = { beat: "var(--beat)", miss: "var(--miss)", met: "var(--met)" };
const WORD = { beat: "Beat", miss: "Missed", met: "Matched" };
const TIMING = { b: "before the open", d: "during trading", a: "after the close" };
const QUICK = ["AAPL", "NVDA", "TSLA", "NFLX", "NKE", "DIS", "WMT"];

const pct = (v, d = 1) => { // signed percent; a value that rounds to zero shows as 0.0%, never −0.0%
  if (v == null) return "–";
  const r = v.toFixed(d);
  return +r === 0 ? (0).toFixed(d) + "%" : (v > 0 ? "+" : "") + r.replace("-", "−") + "%";
};
const size = (v, d = 1) => Math.abs(v).toFixed(d) + "%";
const int = (v) => v.toLocaleString("en-US");
const mean = (a) => a.reduce((s, v) => s + v, 0) / a.length;
const median = (a) => { const s = [...a].sort((x, y) => x - y), m = s.length >> 1; return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2; };
const day = (iso, o = { month: "short", day: "numeric", year: "numeric" }) => { const [y, m, d] = iso.split("-"); return new Date(y, m - 1, d).toLocaleDateString("en-US", o); };
const result = (e) => e[10];
const short = (n) => n.replace(/,? (Inc\.?|Company|\(The\)|\(Class A\)|Corporation)(?= |$).*/, "");

let companies = [], patterns, current, win = 0, mode = 0;

/* ---------- small chart helpers ---------- */
function ticks(lo, hi, want = 5) {
  const raw = (hi - lo) / want, p = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 5, 10].map((k) => k * p).find((s) => s >= raw), out = [];
  for (let v = Math.ceil(lo / step) * step; v <= hi + 1e-9; v += step) out.push(+v.toFixed(6));
  return out;
}
function tooltip(box) {
  const t = document.createElement("div");
  t.className = "tip"; t.hidden = true; box.append(t);
  return {
    show(html, x, y) {
      const first = t.hidden; t.innerHTML = html; t.hidden = false;
      const left = Math.max(0, Math.min(x - t.offsetWidth / 2, box.clientWidth - t.offsetWidth)), top = Math.max(0, y - t.offsetHeight - 12);
      if (first) { t.style.transition = "none"; t.style.transform = `translate(${left}px,${top}px)`; t.offsetWidth; t.style.transition = ""; }
      t.style.transform = `translate(${left}px,${top}px)`; t.classList.add("on");
    },
    hide() { t.classList.remove("on"); t.hidden = true; },
  };
}
const drawers = new Map();
const resize = new ResizeObserver((list) => list.forEach((r) => drawers.get(r.target)?.()));
function chart(id, draw) { // redraws whenever its box changes width
  const box = $(id); let last = 0;
  const run = (force) => { if (box.clientWidth && (force || box.clientWidth !== last)) { last = box.clientWidth; box.textContent = ""; draw(box, last); } };
  drawers.set(box, () => run(false)); resize.observe(box); run(true);
}

/* ---------- company page ---------- */
function drawCompany(box, W) {
  const ev = current.e, H = Math.max(300, Math.min(460, W * 0.42)), L = 44, B = 30, T = 10;
  const vals = ev.map((e) => e[MOVE + mode * 4 + win]);
  const ok = vals.filter((v) => v != null), lo = Math.min(0, ...ok), hi = Math.max(0, ...ok), pad = (hi - lo) * 0.06 || 1;
  const y = (v) => T + (hi + pad - v) / (hi - lo + 2 * pad) * (H - T - B), cw = (W - L) / ev.length;
  let s = `<rect id="hov" y="${T}" height="${H - T - B}" width="${cw}" rx="4" fill="var(--ink)" opacity=".06" visibility="hidden"/>`;
  s += ticks(lo, hi).filter((v) => v).map((v) => `<line x1="${L}" x2="${W}" y1="${y(v)}" y2="${y(v)}" stroke="var(--line)" stroke-dasharray="2 4"/><text x="${L - 10}" y="${y(v) + 4}" text-anchor="end">${pct(v, 0)}</text>`).join("");
  s += `<text x="${L - 10}" y="${y(0) + 4}" text-anchor="end">0%</text>`;
  let lastX = -99;
  ev.forEach((e, i) => {
    const x = L + i * cw, yr = e[0].slice(0, 4);
    if ((!i || yr !== ev[i - 1][0].slice(0, 4)) && x - lastX > 40) { s += `<line x1="${x}" x2="${x}" y1="${H - B + 2}" y2="${H - B + 7}" stroke="var(--line)"/><text x="${x}" y="${H - 6}">${yr}</text>`; lastX = x; }
    if (vals[i] == null) return;
    const a = y(0), b = y(vals[i]);
    const gap = Math.min(cw * 0.22, 6);
    s += `<rect class="bar" data-i="${i}" style="transform-origin:50% ${vals[i] < 0 ? 0 : 100}%;animation-delay:${Math.min(i * 6, 260)}ms" x="${x + gap / 2}" width="${Math.max(1, cw - gap)}" y="${Math.min(a, b)}" height="${Math.max(1.5, Math.abs(a - b))}" rx="${Math.min(3, cw / 5)}" fill="${COLOR[result(e)]}"/>`;
  });
  s += `<line x1="${L}" x2="${W}" y1="${y(0)}" y2="${y(0)}" stroke="var(--ink)" stroke-width="1.2"/>`;
  const grow = box.dataset.grow === "1"; delete box.dataset.grow;
  box.innerHTML = `<svg class="${grow ? "grow" : ""}" height="${H}" role="img" aria-label="Bar chart of the stock's move after each report. The table below has every value.">${s}</svg>`;
  const tip = tooltip(box), hov = box.querySelector("#hov"), bars = new Map([...box.querySelectorAll(".bar")].map((r) => [+r.dataset.i, r]));
  let on = -1;
  const move = (p) => {
    const i = Math.floor((p.clientX - box.getBoundingClientRect().left - L) / cw), e = ev[i];
    if (!e) return leave();
    if (i !== on) { bars.get(on)?.classList.remove("on"); bars.get(i)?.classList.add("on"); on = i; box.classList.add("hovering"); }
    hov.setAttribute("x", L + i * cw); hov.setAttribute("visibility", "visible");
    tip.show(`<b>${pct(vals[i])}</b>${day(e[0])}, ${TIMING[e[1]]}<br>${WORD[result(e)]} the estimate`, L + (i + 0.5) * cw, y(Math.max(0, vals[i] ?? 0)));
  };
  const leave = () => { tip.hide(); hov.setAttribute("visibility", "hidden"); box.classList.remove("hovering"); bars.get(on)?.classList.remove("on"); on = -1; };
  box.onpointermove = move; box.onpointerdown = move; box.onpointerleave = leave;
}

function headline(c) {
  const beats = c.e.filter((e) => result(e) === "beat"), fell = beats.filter((e) => e[MOVE] < 0).length;
  const a = `${short(c.n)} beat expectations in ${beats.length === c.e.length ? `all ${beats.length}` : `${beats.length} of ${c.e.length}`} reports.`;
  if (!beats.length) return a;
  return a + (fell ? ` The stock still fell after ${fell} of ${beats.length === 1 ? "it" : "those beats"}.` : " The stock never fell after a beat.");
}

function renderCompany() {
  const c = current, k = MOVE + mode * 4 + win, when = win ? `${DAYS[win]} trading days after` : "first trading day";
  $("co-ticker").textContent = c.t;
  $("who").textContent = `${c.s} · ${c.e.length} reports from ${day(c.e[0][0], { month: "short", year: "numeric" })} to ${day(c.e.at(-1)[0], { month: "short", year: "numeric" })}`;
  $("headline").textContent = headline(c);
  // Be upfront when a company's record is thin or stops early.
  const lastDay = c.e.at(-1)[0], dataEnd = patterns.last, warn = [];
  if (c.e.length < 8) warn.push(`Only ${c.e.length} report${c.e.length === 1 ? "" : "s"} on file, so these averages say little.`);
  if (new Date(dataEnd) - new Date(lastDay) > 400 * 864e5) warn.push(`The data has no reports for ${esc(short(c.n))} after ${day(lastDay, { month: "long", year: "numeric" })}.`);
  $("caution").textContent = warn.join(" "); $("caution").hidden = !warn.length;
  const kinds = ["beat", "miss", "met"].filter((r) => c.e.some((e) => result(e) === r));
  $("ckey").innerHTML = kinds.map((r) => `<span style="--c:${COLOR[r]}">${WORD[r]} expectations</span>`).join("");
  $("cchart").dataset.grow = "1"; // bars grow in on a new company or setting, not on resize
  chart("cchart", drawCompany);
  const got = c.e.filter((e) => e[k] != null), best = got.reduce((a, b) => b[k] > a[k] ? b : a), worst = got.reduce((a, b) => b[k] < a[k] ? b : a);
  const peers = companies.filter((o) => o.s === c.s).flatMap((o) => o.e).map((e) => e[k]).filter((v) => v != null).map(Math.abs);
  const fig = (lab, n, t, c) => `<div><span class="lab">${c ? `<i style="--c:${c}"></i>` : ""}${lab}</span><span class="num">${n}</span><small>${t}</small></div>`;
  const avg = (r, w) => { const a = got.filter((e) => result(e) === r).map((e) => e[k]); return fig(w === "miss" ? "After misses" : "After beats", a.length ? pct(mean(a)) : "None", a.length ? `average after ${a.length === 1 ? `its 1 ${w}` : `its ${a.length} ${w === "miss" ? "misses" : "beats"}`}` : `No ${w === "miss" ? "misses" : "beats"} on file`, COLOR[r]); };
  $("cfigs").innerHTML = fig("Typical move", size(median(got.map((e) => Math.abs(e[k])))), `up or down (${when}). ${esc(c.s)} typical: ${size(median(peers))}`)
    + avg("beat", "beat") + avg("miss", "miss")
    + fig("Best", pct(best[k]), `after the ${day(best[0])} report`) + fig("Worst", pct(worst[k]), `after the ${day(worst[0])} report`);
  const left = c.e.length - got.length;
  $("cnote").textContent = `${int(got.length)} reports${left ? `, plus ${left} too recent to have a ${DAYS[win]}-day move yet` : ""}. Point at a bar to see its date and result.`;
  $("tnote").textContent = mode ? "Moves are the stock’s change minus the S&P 500’s over the same days." : "Moves start from the last close before the report.";
  $("ctable").innerHTML = `<thead><tr><th>Reported</th><th class="l">Result</th>${DAYS.map((d) => `<th>${d} day${d > 1 ? "s" : ""}</th>`).join("")}</tr></thead><tbody>`
    + [...c.e].reverse().map((e) => { const r = result(e); return `<tr><td>${day(e[0])}</td><td class="l"><span class="dot" style="--c:${COLOR[r]}">${WORD[r]}</span></td>${DAYS.map((_, i) => `<td>${pct(e[MOVE + mode * 4 + i])}</td>`).join("")}</tr>`; }).join("") + "</tbody>";
}

/* ---------- search ---------- */
let hits = [], sel = 0;
function search(q) {
  q = q.trim().toLowerCase();
  if (!q) return [];
  const score = (c) => { const t = c.t.toLowerCase(), n = c.n.toLowerCase(); return t === q ? 0 : n.startsWith(q) ? 1 : t.startsWith(q) ? 2 : n.split(/[\s.(&-]+/).some((w) => w.startsWith(q)) ? 3 : n.includes(q) ? 4 : 9; };
  return companies.map((c) => [score(c), c]).filter((x) => x[0] < 9).sort((a, b) => a[0] - b[0] || a[1].n.localeCompare(b[1].n)).slice(0, 7).map((x) => x[1]);
}
const mark = (text, q) => { // the typed part shown in bold, the rest plain
  const i = text.toLowerCase().indexOf(q.toLowerCase());
  return i < 0 || !q ? esc(text) : esc(text.slice(0, i)) + `<mark>${esc(text.slice(i, i + q.length))}</mark>` + esc(text.slice(i + q.length));
};
let lastQ = null;
function openHits(open) { $("hits").classList.toggle("open", open); $("search").setAttribute("aria-expanded", open); }
function showHits() {
  const box = $("search"), q = box.value.trim();
  const open = !!q && document.activeElement === box && !(current && q === current.t && box.dataset.shown === q);
  if (q !== lastQ) { // rebuild only when the text changed, so arrow keys don't redraw the list
    hits = search(q); lastQ = q;
    $("hits").innerHTML = hits.length
      ? hits.map((c, i) => `<li id="hit${i}" role="option" data-i="${i}" style="--d:${i * 18}ms"><span class="hit-name"><span>${mark(c.n, q)}</span><small>${esc(c.s)}</small></span><span class="hit-t">${mark(c.t, q)}</span></li>`).join("")
      : `<li class="soft none">No S&amp;P 500 company matches that</li>`;
  }
  $("hits").querySelectorAll("[data-i]").forEach((li) => li.setAttribute("aria-selected", +li.dataset.i === sel));
  openHits(open);
  if (open && hits.length) box.setAttribute("aria-activedescendant", `hit${sel}`); else box.removeAttribute("aria-activedescendant");
}
function choose(c) {
  const box = $("search");
  box.value = c.t; box.dataset.shown = c.t; // keep the ticker in the box after choosing
  openHits(false); box.blur();
  location.hash = `co-${c.t.toLowerCase()}`;
}

/* ---------- patterns page ---------- */
function drawSize(box, W) {
  const rows = patterns.surprise_size.rows, narrow = W < 620, L = narrow ? 8 : 170, R = 8, rh = narrow ? 52 : 40, H = rows.length * rh + 26;
  const lo = Math.min(...rows.map((r) => r.lo)) * 100, hi = Math.max(...rows.map((r) => r.hi)) * 100, room = narrow ? 1.1 : 0.7;
  const x = (v) => L + (v - lo + room) / (hi - lo + 2 * room) * (W - L - R);
  let s = ticks(lo, hi).map((v) => `<line x1="${x(v)}" x2="${x(v)}" y1="0" y2="${H - 22}" stroke="var(${v ? "--line" : "--ink"})"/><text x="${x(v)}" y="${H - 4}" text-anchor="middle">${pct(v, 0)}</text>`).join("");
  rows.forEach((r, i) => {
    const m = r.mean * 100, top = i * rh + (narrow ? 22 : 8), h = 22, c = r.label.startsWith("Beat") ? COLOR.beat : r.label.startsWith("Miss") ? COLOR.miss : COLOR.met;
    s += narrow ? `<text class="lab" x="${m < 0 ? x(0) + 6 : x(0) - 6}" y="${top + 15}" text-anchor="${m < 0 ? "start" : "end"}">${r.label}</text>` : `<text class="lab" x="0" y="${top + 16}">${r.label}</text>`;
    s += `<rect x="${Math.min(x(0), x(m))}" y="${top}" width="${Math.abs(x(m) - x(0))}" height="${h}" rx="3" fill="${c}"/>`;
    s += `<line x1="${x(r.lo * 100)}" x2="${x(r.hi * 100)}" y1="${top + h / 2}" y2="${top + h / 2}" stroke="var(--ink)" stroke-width="1.5"/>`;
    s += m < 0 ? `<text class="lab" x="${x(r.lo * 100) - 6}" y="${top + 16}" text-anchor="end">${pct(m, 1)}</text>` : `<text class="lab" x="${x(r.hi * 100) + 6}" y="${top + 16}">${pct(m, 1)}</text>`;
  });
  box.innerHTML = `<svg height="${H}" role="img" aria-label="${rows.map((r) => `${r.label}: ${pct(r.mean * 100)}`).join(". ")}">${s}</svg>`;
  const tip = tooltip(box);
  box.onpointermove = box.onpointerdown = (p) => {
    const b = box.getBoundingClientRect(), i = Math.floor((p.clientY - b.top) / rh), r = rows[i];
    r ? tip.show(`<b>${pct(r.mean * 100, 2)}</b>${r.label}<br>95% range ${pct(r.lo * 100, 2)} to ${pct(r.hi * 100, 2)}<br>${int(r.n)} reports`, p.clientX - b.left, i * rh) : tip.hide();
  };
  box.onpointerleave = tip.hide;
}
function drawPath(box, W) {
  const { days, beat, miss } = patterns.paths, H = Math.max(260, Math.min(420, W * 0.38)), L = 46, R = 14, T = 14, B = 44;
  const all = [...beat, ...miss].map((v) => v * 100), lo = Math.min(...all) - 0.3, hi = Math.max(...all) + 0.3;
  const x = (d) => L + (d + 5) / 35 * (W - L - R), y = (v) => T + (hi - v) / (hi - lo) * (H - T - B);
  const line = (a, c) => `<path d="${a.map((v, i) => `${i ? "L" : "M"}${x(days[i]).toFixed(1)},${y(v * 100).toFixed(1)}`).join("")}" fill="none" stroke="${c}" stroke-width="3" stroke-linejoin="round"/>`;
  let s = ticks(lo, hi, 6).map((v) => `<line x1="${L}" x2="${W - R}" y1="${y(v)}" y2="${y(v)}" stroke="${v ? "var(--strip-line)" : "var(--onstrip)"}"/><text x="${L - 8}" y="${y(v) + 4}" text-anchor="end" style="fill:var(--onstrip-soft)">${pct(v, 0)}</text>`).join("");
  s += [-5, 1, 7, 15, 30].map((d) => `<text x="${x(d)}" y="${H - 24}" text-anchor="${d === 30 ? "end" : "middle"}" style="fill:var(--onstrip-soft)">${String(d).replace("-", "−")}</text>`).join("") + `<text x="${W - R}" y="${H - 4}" text-anchor="end" style="fill:var(--onstrip-soft)">Trading days from the report</text>`;
  s += `<line x1="${x(0)}" x2="${x(0)}" y1="${T}" y2="${H - B}" stroke="var(--onstrip)" stroke-dasharray="4 4"/><text x="${x(0) - 6}" y="${T + 10}" text-anchor="end" style="fill:var(--onstrip)">Report</text>`;
  s += line(beat, "var(--beat-on-dark)") + line(miss, "var(--miss-on-dark)") + `<line id="cross" y1="${T}" y2="${H - B}" stroke="var(--onstrip)" visibility="hidden"/>`;
  box.innerHTML = `<svg height="${H}" role="img" aria-label="Average path compared with the S&P 500. After a beat: ${pct(beat[6] * 100)} on day 1, ${pct(beat[35] * 100)} by day 30. After a miss: ${pct(miss[6] * 100)} on day 1, ${pct(miss[35] * 100)} by day 30.">${s}</svg>`;
  const tip = tooltip(box), cross = box.querySelector("#cross");
  box.onpointermove = box.onpointerdown = (p) => {
    const i = Math.max(0, Math.min(35, Math.round((p.clientX - box.getBoundingClientRect().left - L) / (W - L - R) * 35))), d = days[i];
    cross.setAttribute("x1", x(d)); cross.setAttribute("x2", x(d)); cross.setAttribute("visibility", "visible");
    tip.show(`<b>${d === 0 ? "Last close before" : d < 0 ? `${-d} day${d < -1 ? "s" : ""} before that` : `Day ${d}`}</b>After a beat: ${pct(beat[i] * 100, 2)}<br>After a miss: ${pct(miss[i] * 100, 2)}`, x(d), y(0) + 60);
  };
  box.onpointerleave = () => { tip.hide(); cross.setAttribute("visibility", "hidden"); };
}
function renderThoughts() {
  const p = patterns, t = p.thoughts, z = p.surprise_size.rows, f = p.good_news_falls, s = p.stick_or_reverse, b = p.consistent;
  const row = (l) => z.find((r) => r.label === l), range = (m) => `95% range ${pct(m.lo * 100)} to ${pct(m.hi * 100)}, ${int(m.n)} reports`;
  const fig = (m, text) => `<p><span class="num">${pct(m.mean * 100)}</span><br>${text} <span class="soft">(${range(m)})</span></p>`;
  const head = `<h4>What the data shows</h4>`;
  const small = row("Beat by up to 5%"), huge = row("Beat by over 20%"), met = row("Matched");
  $("t1").innerHTML = head +
    `<p><span class="num">${Math.round(t.beat_share * 100)}%</span><br>of all ${int(t.n)} reports beat the estimate.</p>` +
    fig(small, "Average first-day move, compared with the market, after beats of up to 5%.") +
    `<p>Matching the estimate averaged ${pct(met.mean * 100)}. It took beats of more than 20% to average ${pct(huge.mean * 100)}.</p>`;
  const [c2, c10, cbig] = t.miss_by_usd;
  $("t2").innerHTML = head +
    fig(t.miss_big, "after misses of more than 10%.") + fig(t.miss_small, "after misses of up to 10%.") +
    `<p>Measured in dollars instead of percent, bigger misses did hurt more: ${pct(c2.mean * 100)} for misses of up to 2 cents a share (${int(c2.n)}), ${pct(c10.mean * 100)} for 2 to 10 cents (${int(c10.n)}) and ${pct(cbig.mean * 100)} for over 10 cents (${int(cbig.n)}).</p>`;
  $("t3").innerHTML = head +
    `<p><span class="num">${Math.round(f.beat_fell * 100)}%</span><br>of beats were followed by a drop the next trading day: ${int(Math.round(f.beat_fell * f.beats))} of ${int(f.beats)}.</p>` +
    (p.revenue ? revenueTest(p.revenue) : `<p>This data only has profit per share. It can’t yet say whether weak sales or a weak outlook was behind those drops. Adding sales surprise is how to test it.</p>`);
  const up = s.after_beat_30, dn = s.after_miss_30, drift = up.lo > 0;
  $("t4").innerHTML = head +
    `<p><span class="num">${Math.round(t.same_side_30 * 100)}%</span><br>of stocks were still on the same side of the market on day 30 as on day 1 (${int(t.n_30)} reports).</p>` +
    (drift ? fig(up, "more after beats, from day 1 to day 30. They kept drifting up a little, a pattern known as post-earnings drift.")
           : fig(up, "more after beats, from day 1 to day 30. That’s too small to call a drift.")) +
    `<p>After misses there was no clear drift either way: ${pct(dn.mean * 100)} <span class="soft">(${range(dn)})</span>.</p>`;
  $("t5").innerHTML = head +
    `<p><span class="num">${b.perfect}</span><br>of the ${int(b.companies)} companies with at least 30 reports beat the estimate every time.</p>` +
    fig(t.always_beat, "Their average first-day move, compared with the market.") + opinionTest(t.reward_over_time);
}
function renderDeparted(d, n) {
  if (!d || !n) return;
  $("departed-note").textContent =
    `Of the ${int(n.departures)} companies that left the index since 2016, ${int(n.no_estimates)} couldn’t be measured: once a company is bought out, taken private or goes bankrupt, its earnings estimates drop out of the sources used here. Those likely include the worst failures. ` +
    `The ${n.measured} that could be measured did worse than today’s members, most of all after missing estimates. Adding them moves the overall figures only a little. ` +
    `(${n.with_estimates - n.measured} more had estimates but were left out: a second share class of the same company, or no prices.) ` +
    `Only group averages are shown for these companies, and some of their prices come from Tiingo rather than Yahoo Finance.`;
  const cols = [d.today, d.with, d.departed], share = (v) => `${(v * 100).toFixed(1)}%`, mv = (m) => pct(m.mean * 100, 2);
  const rows = [
    ["Reports", (x) => int(x.reports)], ["Companies", (x) => int(x.companies)],
    ["Reports that beat", (x) => share(x.beat_share)], ["Beats followed by a drop", (x) => share(x.beat_fell)],
    ["First day after beats", (x) => mv(x.beat)], ["First day after misses", (x) => mv(x.miss)],
    ["After beats of up to 5%", (x) => mv(x.small_beat)], ["After beats of over 20%", (x) => mv(x.big_beat)],
    ["After beats, day 1 to day 30", (x) => mv(x.drift)],
  ];
  $("departed-table").innerHTML = `<table><caption class="soft small">Moves are compared with the S&amp;P 500.</caption>` +
    `<thead><tr><th></th><th>Today’s members</th><th>With those that left</th><th>Only those that left</th></tr></thead><tbody>` +
    rows.map(([label, f]) => `<tr><td>${label}</td>${cols.map((x) => `<td>${f(x)}</td>`).join("")}</tr>`).join("") + `</tbody></table>`;
}
function revenueTest(r) {
  const sh = (m) => `${Math.round(m.fell.mean * 100)}%`, pair = (g) => `${sh(g.slowed)} against ${sh(g.sped_up)}`;
  const rng = (m) => `<span class="soft">(95% range ${Math.round(m.lo * 100)}% to ${Math.round(m.hi * 100)}%, ${int(m.n)} beats)</span>`;
  const b = r.beats, [h1, h2] = Object.keys(r.halves), e = r.explained;
  return `<h4 style="margin-top:20px">Tested with revenue growth from SEC filings</h4>` +
    `<p>Revenue growth, compared with the same quarter a year earlier, was found for ${int(r.matched)} of ${int(r.events)} reports. ` +
    `When growth slowed from the quarter before, the stock fell after <b>${sh(b.slowed)}</b> of beats ${rng(b.slowed.fell)}. When it sped up, after <b>${sh(b.sped_up)}</b> ${rng(b.sped_up.fell)}. ` +
    `The average first-day move was ${pct(b.slowed.move.mean * 100)} against ${pct(b.sped_up.move.mean * 100)}, compared with the market.</p>` +
    `<p>The gap holds for small and big beats alike: ${pair(r.small_beats)} for beats of up to 5%, and ${pair(r.big_beats)} for bigger ones. It holds in both periods too: ${pair(r.halves[h1])} in ${h1.replace("-", "–")}, and ${pair(r.halves[h2])} in ${h2.replace("-", "–")}.</p>` +
    `<p>But it explains only part of it. If beats with slowing growth had fallen as often as the rest, about ${int(Math.round(e.extra_falls))} fewer would have fallen, out of ${int(e.beats_fell)} beats that fell: ${Math.round(e.share * 100)}%.</p>` +
    `<p class="soft small">This is actual revenue growth, not a revenue surprise: there’s no free record of what analysts expected sales to be, and they often expect growth to slow. It says nothing about guidance.</p>`;
}
function opinionTest(o) {
  const num = (v) => pct(v * 100, 2).replace("%", ""), pts = (v) => num(v) + " points", yrs = (y) => y.replace("-", "–");
  const rng = (r) => `<span class="soft">(95% range ${num(r.lo)} to ${num(r.hi)})</span>`;
  const often = o.often, all = o.all_beats.reward, always = o.always.reward, r = often.reward;
  const unsure = always.lo < 0 && always.hi > 0;
  return `<h4 style="margin-top:20px">Testing part of my opinion</h4>` +
    `<p>Did the market react less, over time, to companies that keep beating? Not in size. The ${often.companies} companies that beat in at least 90% of their reports moved ${often.size_early.toFixed(2)} times as much as the average stock in ${yrs(o.early_years)}, and ${often.size_late.toFixed(2)} times as much in ${yrs(o.late_years)}.</p>` +
    `<p>What shrank was the reward. Their average first-day move went from ${pct(r.early * 100)} to ${pct(r.late * 100)}, a change of ${pts(r.change)} ${rng(r)}. Across all beats the change was ${pts(all.change)} ${rng(all)}. ` +
    `The ${o.always.companies} that beat every time went from ${pct(always.early * 100)} to ${pct(always.late * 100)}${unsure ? ", but with only " + int(always.n_early + always.n_late) + " reports that could be chance" : ""} ${rng(always)}.</p>` +
    `<p class="soft small">Who counts as a frequent beater is decided using every year, including the later ones, and companies that left the S&amp;P 500 are missing. So this fits the opinion but doesn’t prove it.</p>`;
}
function renderPatterns() {
  const p = patterns, z = p.surprise_size.rows, f = p.good_news_falls, s = p.stick_or_reverse, b = p.consistent, o = p.open_vs_close, c = p.checks;
  const small = z.find((r) => r.label === "Beat by up to 5%"), r = p.by_result;
  $("p-intro").textContent = `Across ${int(p.events)} reports from ${p.companies} companies, stocks that beat estimates by up to 5% did slightly worse than the market the next trading day. It took a bigger beat to get a real lift.`;
  chart("c-size", drawSize);
  $("p-size").textContent = `Beating is normal: companies did it in ${Math.round(p.result_counts.beat / p.events * 100)}% of reports, so a small beat (${int(small.n)} of them) may already be baked into the price. Misses cost more than beats pay: ${pct(r.miss.mean * 100)} on average against ${pct(r.beat.mean * 100)}.`;
  const down = f.beat_fell * 100, up = f.miss_rose * 100;
  $("p-fall").textContent = `The stock fell the next trading day after ${down.toFixed(0)}% of beats. It also worked the other way: ${up.toFixed(0)}% of misses were followed by a gain.`;
  const split = (t, v, c, n, w) => `<h3>${t}</h3><div class="split"><div style="width:${v}%;background:${c};color:#fff">${v.toFixed(0)}%</div><div style="flex:1;background:var(--bg)"></div></div><p class="soft small">${w} (${int(n)} reports)</p>`;
  $("c-fall").innerHTML = `<div class="split-grid"><div>${split("Beat expectations, stock fell", down, "var(--beat-solid)", f.beats, "Share of all beats")}</div><div>${split("Missed expectations, stock rose", up, "var(--miss-solid)", f.misses, "Share of all misses")}</div></div>`;
  $("p-path").textContent = `The gap opens on the first trading day and then mostly holds. After that day it’s close to a coin flip: ${(s.reversed_7 * 100).toFixed(0)}% of stocks had turned back against their first move by day 7. Beats did keep edging up, by another ${(s.after_beat_30.mean * 100).toFixed(1)} points on average by day 30.`;
  chart("c-path", drawPath);
  const sec = p.sectors, top = sec[0], bot = sec.at(-1), mx = top.typical;
  $("p-sector").textContent = `A typical tech stock moves ${size(top.typical * 100)} on earnings, about ${(top.typical / bot.typical).toFixed(1)} times as much as a utility. Moves of more than 10% followed ${(top.big * 100).toFixed(0)}% of tech reports and ${(bot.big * 100).toFixed(0)}% of utility reports.`;
  $("c-sector").innerHTML = sec.map((x) => `<div><span>${esc(x.sector)} <small>(${int(x.n)})</small></span><i style="width:${x.typical / mx * 100}%"></i><b>${size(x.typical * 100)}</b></div>`).join("");
  $("p-best").textContent = `${b.perfect} companies with at least 30 reports on file beat the estimate every single time. That doesn’t guarantee a jump, though. The ${b.rows.length} listed here gained ${size(b.top_avg_day1 * 100)} more than the market on an average first day.`;
  $("c-best").innerHTML = `<thead><tr><th>Company</th><th>Beats</th><th>Average first day vs market</th></tr></thead><tbody>` + b.rows.map((x) => `<tr><td style="white-space:normal"><a href="#co-${esc(x.ticker.toLowerCase())}">${esc(x.name)}</a></td><td>${x.beats} of ${x.n}</td><td>${pct(x.avg_day1 * 100)}</td></tr>`).join("") + "</tbody>";
  const big = (id, v, t) => { $(id).innerHTML = `<b>${v}</b><small>${t}</small>`; };
  const yr = (d) => d.slice(0, 4), t = p.thoughts;
  big("f1-big", pct(small.mean * 100), `after beats of up to 5%, compared with the market (${int(small.n)} reports)`);
  big("f3-big", `${Math.round(t.same_side_30 * 100)}%`, `of stocks were still on the same side of the market on day 30 as on day 1 (${int(t.n_30)} reports)`);
  big("f4-big", `${(top.typical / bot.typical).toFixed(1)}×`, `how much more a typical tech stock moves than a utility`);
  big("f5-big", `${b.perfect}`, `of the ${int(b.companies)} companies with at least 30 reports beat the estimate every time`);
  $("c-size-note").textContent += ` ${int(z.reduce((a, x) => a + x.n, 0))} reports.`;
  $("c-path-note").textContent = `Average path compared with the S&P 500: ${int(p.paths.n_beat)} beats and ${int(p.paths.n_miss)} misses.`;
  const stat = (v, l) => `<div><span class="num">${v}</span><small>${l}</small></div>`;
  $("p-stats").innerHTML = stat(int(p.events), `reports from ${p.companies} companies, ${yr(p.first)} to ${yr(p.last)}`)
    + stat(`${Math.round(p.result_counts.beat / p.events * 100)}%`, `of reports beat analysts’ estimates`)
    + stat(pct(r.beat.mean * 100), `average first-day move after a beat, compared with the market (${int(r.beat.n)})`)
    + stat(pct(r.miss.mean * 100), `after a miss (${int(r.miss.n)})`);
  $("hero-lede").textContent = `${int(p.events)} reports from ${p.companies} companies, ${yr(p.first)} to ${day(p.last, { month: "long", year: "numeric" })}. Look up a company to see whether each report beat or missed analysts’ estimates, and what the stock did over the next ${DAYS.slice(0, -1).join(", ")} and ${DAYS.at(-1)} trading days.`;
  $("hero-finding").innerHTML = `<p class="eyebrow">A finding from the data</p><span class="big-num">${down.toFixed(0)}%</span>`
    + `<p>of reports that beat estimates were followed by a drop the next trading day.</p>`
    + `<p class="small">${int(Math.round(f.beat_fell * f.beats))} of ${int(f.beats)} beats, ${yr(p.first)} to ${yr(p.last)}.</p><a href="#patterns">See the big patterns →</a>`;
  $("hero-finding").hidden = false;
  const ex = patterns.example;
  if (ex) { $("ex-open").textContent = pct(ex.from_open * 100); $("ex-close").textContent = pct(ex.from_close * 100); }
  $("p-open").textContent = `Across the ${int(o.n)} reports where a stock moved at least 5%, about ${Math.round(o.share_overnight * 100)}% of the move came before the opening bell. Starting from the open would even get the direction wrong in ${Math.round(o.wrong_sign_from_open * 100)}% of them.`;
  const n = p.build, li = [
    n && n.date_conflict ? `Report dates were compared with SEC filings where one was on file. ${int(n.date_conflict)} reports were thrown out because the two disagreed by more than a day.` : `Report dates were compared with SEC filings where one was on file.`,
    `In ${Math.round(c.volume_peak * 100)}% of reports, trading volume peaked on the day QuantBase calls day 1, compared with the day before and after. That’s a sign the timing is right.`,
    `Keeping only the ${int(c.strict_n)} reports that pass both checks exactly gives the same picture: ${pct(c.strict.beat * 100)} after beats and ${pct(c.strict.miss * 100)} after misses.`,
    ...(c.sec_unchecked ? [`${int(c.sec_unchecked)} reports had no SEC filing date to compare with, so they weren’t checked this way.`] : []),
    ...(p.update && p.update.stored ? [`${int(p.update.in_data ?? p.update.stored)} reports from ${day(p.update.from, { month: "long", year: "numeric" })} onward came straight from Yahoo Finance through yfinance, after the bulk files ended. None of them have been compared with SEC filings yet.`] : []),
    `The pattern holds in both halves of the data. Beats: ${pct(c.by_half["2016-2020"].beat * 100)} then ${pct(c.by_half["2021-2025"].beat * 100)}. Misses: ${pct(c.by_half["2016-2020"].miss * 100)} then ${pct(c.by_half["2021-2025"].miss * 100)}.`,
  ];
  $("p-checks").innerHTML = li.map((t) => `<li>${t}</li>`).join("");
  renderDeparted(p.departed, p.departed_counts);
  $("asof").textContent = `Covers reports through ${day(p.last, { month: "long", year: "numeric" })}.`;
}

/* ---------- routing and start ---------- */
let lastView = null;
function route(first) {
  const h = location.hash.slice(1), view = h === "thoughts" ? "patterns" : ["patterns", "method"].includes(h) ? h : "lookup";
  document.title = { patterns: "Big patterns · QuantBase", method: "How it works · QuantBase" }[view] || "QuantBase";
  for (const v of ["lookup", "patterns", "method"]) $(`view-${v}`).hidden = v !== view;
  document.querySelectorAll(".top nav a").forEach((a) => a.hash === `#${view}` ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current"));
  if (view === "lookup" && companies.length) {
    const t = h.startsWith("co-") ? h.slice(3).toUpperCase() : null;
    const was = current;
    current = companies.find((c) => c.t === t) || current || companies.find((c) => c.t === "NKE") || companies[0];
    if (was && was !== current && first !== true) { const co = $("company"); co.classList.remove("swap"); co.offsetWidth; co.classList.add("swap"); }
    const box = $("search");
    if (document.activeElement !== box) { box.value = current.t; box.dataset.shown = current.t; }
    renderCompany();
    document.title = `${short(current.n)} (${current.t}) after earnings · QuantBase`;
  }
  if (h === "thoughts") requestAnimationFrame(() => $("thoughts").scrollIntoView({ behavior: "instant" }));
  else if (first === true) {}
  else if (view === "lookup" && h.startsWith("co-")) // a chosen company: glide down to it, or jump there from another page
    requestAnimationFrame(() => document.querySelector(".co-head").scrollIntoView({ behavior: lastView === "lookup" ? "smooth" : "instant" }));
  else scrollTo({ top: 0, behavior: "instant" });
  lastView = view;
}
function segment(id, name, labels, set) {
  $(id).innerHTML = labels.map((l, i) => `<label><input type="radio" id="${name}${i}" name="${name}" ${i ? "" : "checked"}>${l}</label>`).join("");
  $(id).addEventListener("change", (e) => { set(+e.target.id.slice(name.length)); renderCompany(); });
}
segment("win", "win", DAYS, (i) => { win = i; });
segment("mode", "mode", ["Stock’s move", "Minus the market"], (i) => { mode = i; });
$("search").addEventListener("input", () => { sel = 0; delete $("search").dataset.shown; showHits(); });
$("search").addEventListener("focus", () => { $("search").select(); showHits(); }); // typing replaces the ticker
$("search").addEventListener("blur", () => openHits(false));
$("search").addEventListener("keydown", (e) => {
  if (e.key === "ArrowDown" || e.key === "ArrowUp") { e.preventDefault(); if (hits.length) sel = (sel + (e.key === "ArrowDown" ? 1 : -1) + hits.length) % hits.length; showHits(); }
  else if (e.key === "Enter" && hits[sel]) choose(hits[sel]);
  else if (e.key === "Escape") openHits(false);
});
$("hits").addEventListener("pointerdown", (e) => { const li = e.target.closest("[data-i]"); e.preventDefault(); if (li) choose(hits[li.dataset.i]); });
addEventListener("hashchange", route);
addEventListener("keydown", (e) => { // "/" jumps to the search box, as on many sites
  if (e.key !== "/" || e.metaKey || e.ctrlKey || e.altKey || /^(INPUT|TEXTAREA|SELECT)$/.test(e.target.tagName)) return;
  e.preventDefault();
  if (!$("view-lookup").hidden) $("search").focus(); else { location.hash = "lookup"; requestAnimationFrame(() => $("search").focus()); }
});
route(true);
(async () => {
  const get = async (f) => { const r = await fetch(f); if (!r.ok) throw new Error(`${f}: ${r.status}`); return r.json(); };
  try {
    [companies, patterns] = await Promise.all([get("data/companies.json"), get("data/patterns.json")]);
  } catch (e) {
    $("status").textContent = location.protocol === "file:" ? "Open this through a local server: run python -m quantbase serve, then go to http://localhost:8000." : "The data didn’t load. Refresh the page to try again.";
    return;
  }
  $("status").hidden = true; $("company").hidden = false;
  $("quick").innerHTML = QUICK.map((t) => companies.find((c) => c.t === t)).filter(Boolean).map((c) => `<button type="button" data-t="${c.t}">${esc(short(c.n))}</button>`).join("");
  $("quick").onclick = (e) => { const b = e.target.closest("button"); if (b) location.hash = `co-${b.dataset.t.toLowerCase()}`; };
  renderPatterns(); renderThoughts(); route(true);
})();
