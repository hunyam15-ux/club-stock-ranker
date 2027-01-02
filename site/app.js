/* 매수 레이더 — 정적 SPA (해시 라우팅)
   데이터: data/latest.json (전 종목 요약), data/stock/{code}.json (종목 상세 + 1년 일봉)
   리서치 탭과 AI 조사 보고서는 research.js */
(() => {
  "use strict";
  const $app = document.getElementById("app");
  const $status = document.getElementById("status");
  let DATA = null;
  const detailCache = {};
  const state = { sort: "rank", dir: 1, sector: "", market: "", grades: new Set(), mcap: "", q: "", club: false, ai: false, shown: 30, open: new Set(["board"]), mode: "base", setup: "breakout", themes: 10 };
  try { state.mode = localStorage.getItem("mode") || "base"; } catch (e) { /* 저장이 막힌 브라우저 */ }
  
  // ------------------------------------------------------------ 포맷
  const NA = '<span class="na">N/A</span>';
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
  const isNum = (v) => typeof v === "number" && isFinite(v);
  const eul = (w) => { const c = String(w).split("(")[0].trim().slice(-1), n = c.charCodeAt(0) - 0xac00; return n >= 0 && n < 11172 ? (n % 28 ? "을" : "를") : /[lmnr1378]/i.test(c) ? "을" : "를"; };   // 을·를
  const won = (v) => (isNum(v) ? Math.round(v).toLocaleString("ko-KR") + "원" : NA);
  const n0 = (v) => (isNum(v) ? Math.round(v).toLocaleString("ko-KR") : NA);
  const x1 = (v, suf = "배") => (isNum(v) ? v.toFixed(1) + suf : NA);
  const perf = (v) => (isNum(v) && v <= 0 ? '<span class="muted">적자</span>' : x1(v));
  const p1 = (v) => (isNum(v) ? v.toFixed(1) + "%" : NA);
  const sgn = (v, d = 1) => {
    if (!isNum(v)) return NA;
    if (Math.abs(v) < 0.5 * Math.pow(10, -d)) v = 0;
    const cls = v > 0 ? "up" : v < 0 ? "down" : "";
    return `<span class="${cls}">${v > 0 ? "+" : ""}${v.toFixed(d)}%</span>`;
  };
  const eok = (v) => {
    if (!isNum(v)) return NA;
    if (Math.abs(v) >= 10000) return (v / 10000).toFixed(v >= 100000 || v % 10000 === 0 ? 0 : 1) + "조";
    return Math.round(v).toLocaleString("ko-KR") + "억";
  };
  const GRADE = { green: "🟢 매수 후보", yellow: "🟡 관심", white: "⚪ 관망", red: "🔴 비쌈" };
  const scoreOf = (s) => s.score || s;              // 점수와 등급이 국내는 score 안에, 해외와 내 보유 종목은 바로 들어 있다
  const gradeText = (s) => { const c = scoreOf(s); return c.grade_label ? `${c.grade_emoji} ${esc(c.grade_label)}` : GRADE[c.grade] || ""; };
  const gradeBadge = (s) => `<span class="g g-${scoreOf(s).grade}">${gradeText(s)}</span>`;
  const bar = (v) => `<span class="bar"><i style="width:${isNum(v) ? Math.max(0, Math.min(100, v)) : 0}%"></i></span>`;
  const tlabel = (src) => ({ "컨센서스": "컨센서스 목표가", "보수적 목표가": "목표가(10% 깎음)", "내재가치": "내재가치", "모델 적정가": "모델 적정가", "모임": "모임 목표가" }[src] || "목표가");
  const li = (arr, empty) => (arr && arr.length ? `<ul class="blist">${arr.map((t) => `<li>${esc(t)}</li>`).join("")}</ul>` : `<p class="muted small">${empty}</p>`);
  const clubTag = (s) => (s.club ? `<span class="tag club">모임 발표</span>` : "");

  // ------------------------------------------------------------ 데이터
  async function load() {
    [DATA, US] = await Promise.all([getJ("data/latest.json"), getJ("data/us.json")]);
    if (!DATA) {
      $status.innerHTML = "";
      $app.innerHTML = `<div class="card sec" style="margin-top:16px"><h2>아직 수집된 데이터가 없습니다</h2>
        <p class="muted">GitHub 저장소의 <b>Actions → 데이터 갱신 및 배포 → Run workflow</b>를 실행하면 데이터가 채워집니다.</p></div>`;
      return false;
    }
    // 상장 주식 수(추천 뒤 액면분할이 있었는지 볼 때 쓴다). 장중 시세가 가격을 덮어쓰기 전에 계산한다
    DATA.stocks.forEach((s) => { s._sh = isNum(s.mcap_eok) && s.price ? s.mcap_eok * 1e8 / s.price : null; });
    ((US && US.stocks) || []).forEach((s) => { s._sh = isNum(s.mcap_usd) && s.price ? s.mcap_usd / s.price : null; });
    // 국내와 미국을 한 줄로 세운 점수 순위. AI 가 조사하러 들어가는 순서(research/facts.py 의 rank)와 같게 센다. extra: 초고수익형 표 때문에 받아 둔 작은 회사
    BOARD = [...DATA.stocks.map((s) => ({ s, market: "KR" })), ...((US && US.stocks) || []).filter((s) => !s.extra).map((s) => ({ s, market: "US" }))].filter((x) => x.s.price && x.s.pick)
      .sort((a, b) => b.s.pick.score - a.s.pick.score || (a.s.code < b.s.code ? -1 : 1));
    BOARD.forEach((x, i) => { x.s._all = i + 1; });
    return true;
  }
  let BOARD = [];                      // [{ s: 종목, market }] 점수가 높은 순서
  let US = null;                       // 해외 종목(달러)
  const usd = (v) => (isNum(v) ? "$" + v.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 }) : NA);
  const bigUsd = (v) => (isNum(v) ? (v >= 1e12 ? (v / 1e12).toFixed(2) + "조 달러" : Math.round(v / 1e8).toLocaleString("ko-KR") + "억 달러") : NA);
  const toWon = (v) => (US && US.fx && isNum(v) ? won(v * US.fx.usdkrw) : NA);
  const krStock = (c) => DATA.stocks.find((s) => s.code === c);
  const stockLink = (market, code) => `#/${market === "US" ? "us" : "stock"}/${esc(code)}`;
  const usStock = (c) => ((US && US.stocks) || []).find((s) => s.code === c);
  const flag = (m) => `<i class="mk ${m === "US" ? "us" : "kr"}">${m === "US" ? "미국" : "한국"}</i>`;
  async function detail(code) {
    if (detailCache[code]) return detailCache[code];
    const r = await fetch(`data/stock/${code}.json`, { cache: "no-store" });
    if (!r.ok) throw new Error("no detail");
    return (detailCache[code] = await r.json());
  }

  // ------------------------------------------------------------ 상단 요약
  const fold = (id, title, sub, body) => `<details class="fold" data-fold="${id}" ${state.open.has(id) ? "open" : ""}><summary><span class="ft">${title}</span><span class="fs">${sub}</span></summary><div class="fb">${body}</div></details>`;

  // ------------------------------------------------------------ 첫 화면: 기본형·고수익형·초고수익형 포트폴리오
  const onHome = () => ["", "#", "#/"].includes(location.hash);
  function renderHome() {
    const m = DATA.meta, c = m.cash || {}, port = m.portfolio || {}, IS = m.index_series || {};
    let warn = "";
    if (m.demo) warn += `<div class="banner err">⚠️ 화면 확인용 <b>데모 데이터</b>입니다. 실제 시세가 아닙니다.</div>`;
    const ix = (sym, label) => {
      const x = IS[sym] || {}, rows = x.rows || [], last = rows.length ? rows[rows.length - 1] : null;
      return `<span class="ixs">${label} <b>${last ? last[1].toLocaleString("ko-KR", { maximumFractionDigits: 0 }) : "N/A"}</b> ${sgn(x.change_pct, 2)}</span>`;
    };
    const mk = m.market || {}, steps = (c.steps || []).map((x) => x.label.split(":")[0]).slice(1);
    const MODES = [["base", "기본형", true], ["aggr", "고수익형", !!m.aggr], ["hot", "초고수익형", "hot" in m]].filter((x) => x[2]);
    const mode = MODES.some((x) => x[0] === state.mode) ? state.mode : "base";
    const modeSeg = MODES.length > 1 ? `<div class="chips seg mode">${MODES.map(([k, n]) => `<button class="chip ${mode === k ? "on" : ""}" data-mode="${k}">${n}</button>`).join("")}</div>` : "";
    if (mode === "aggr") { renderAggr(warn + modeSeg); return; }
    if (mode === "hot") { renderHot(warn + modeSeg); return; }
    const nAI = aiHeld(port).length;
    $app.innerHTML = `${warn}${modeSeg}${portfolioTop()}
      <div class="folds">
        ${fold("board", "점수표", `국내와 미국 ${n0(BOARD.length)}종목 · 기본점수와 AI 점수를 반반`, boardHtml(port))}
        ${fold("why", "점수와 고르는 기준", "기본점수 · AI 점수 · 담는 순서", rulesHtml(port) + riskLine(port))}
        ${AI.recordFold()}
        ${fold("mkt", "시장과 현금 비중", `${ix("KOSPI", "코스피")}${IS.SPX ? ix("SPX", "S&P500") : ix("KOSDAQ", "코스닥")}`, `<div class="hgrid two">${idxCard("KOSPI", "코스피")}${idxCard("KOSDAQ", "코스닥")}${IS.SPX ? idxCard("SPX", "S&P500") : ""}${US && US.fx ? `<div class="hcard idx"><div class="hk">원/달러 환율</div><div class="hv"><b>${US.fx.usdkrw.toLocaleString("ko-KR")}원</b> ${sgn(US.fx.change_pct, 2)}</div><div class="hs">달러가 내리면 해외 주식의 원화 수익도 줄어듭니다</div></div>` : ""}</div><div class="macro2">${macroHtml(m)}</div>`)}
        ${fold("bt", nAI ? "점수로 고르는 방식, 과거에 통했나" : "이 방식, 과거에 통했나", `<span id="btsum">백테스트 확인 중…</span>`, `${nAI ? '<p class="small muted" style="margin:0 2px 12px">AI 점수는 과거로 돌아가 시험할 수 없어 빠져 있습니다. 기본점수로만 골랐을 때의 결과입니다.</p>' : ""}<div id="btbox"></div>`)}
      </div>`;
    bindModes();
    Viz.bindRing($app);
    $app.querySelector("[data-more]")?.addEventListener("click", (e) => {
      const on = $app.querySelector(".board").classList.toggle("all");
      on ? state.open.add("board50") : state.open.delete("board50");
      e.target.textContent = moreText(on);
    });
    const drawIdx = () => $app.querySelectorAll(".ich").forEach((el) => Viz.indexChart(el, (IS[el.dataset.sym] || {}).rows, { height: window.innerWidth < 720 ? 70 : 96 }));
    $app.querySelectorAll("details[data-fold]").forEach((d) => d.addEventListener("toggle", () => {
      d.open ? state.open.add(d.dataset.fold) : state.open.delete(d.dataset.fold);
      if (d.open && d.dataset.fold === "mkt") drawIdx();
      if (d.open && d.dataset.fold === "bt") mountBacktest();
    }));
    $app.querySelectorAll("details.hold").forEach((d) => d.addEventListener("toggle", () => { d.open ? state.open.add(d.dataset.c) : state.open.delete(d.dataset.c); }));
    if (state.open.has("mkt")) drawIdx();
    mountBacktest();
  }
  // ------------------------------------------------------------ 고수익형
  let LEV = null;
  async function renderAggr(top) {
    if (LEV === null) LEV = await getJ("data/backtest_lev.json");
    if (!onHome()) return;
    const m = DATA.meta, A = m.aggr, port = m.portfolio || {}, S = A.signal.ndx, W = A.weights;
    const mix = LEV && LEV.mix, V = (LEV && LEV.variants) || {}, L2 = V.ndx2r;
    const wn = W.ndx2r * 100, ws = W.stocks * 100;
    const all = [...(port.sectors || []), ...((port.us || {}).sectors || [])].filter((d) => !d.etf).flatMap((d) => d.stocks.map((x) => ({ ...x, market: d.market || "KR", sector: d.sector })));
    const tot = all.reduce((a, x) => a + x.pct, 0) || 1;
    const P = all.map((x) => ({ ...x, w: x.pct / tot * ws })).sort((a, b) => b.w - a.w);
    const byCode = Object.fromEntries(DATA.stocks.map((s) => [s.code, s]));
    const man = (v) => Math.round(v * 1000).toLocaleString("ko-KR") + "만 원";
    const parts = [{ key: "ndx", label: S.hold ? "나스닥100 2배" : "현금 대기(나스닥 몫)", value: wn, color: S.hold ? "#8b7cf6" : "#4a4f5b" },
      ...P.map((x, i) => ({ key: "a" + x.code, label: x.name, value: x.w, color: SEC_PAL[i % SEC_PAL.length], href: `#/${x.market === "US" ? "us" : "stock"}/${x.code}` }))];
    const eq = (S.hold ? wn : 0) + (all.length ? ws : 0);
    const ring = Viz.ring(parts, { size: 196, thick: 22, center: { value: eq.toFixed(0) + "%", label: "지금 투자 중" } });
    const stat = (k, v, s) => `<div><span>${k}</span><b>${v}</b><em>${s}</em></div>`;
    const last = mix ? mix.aggr.nav[mix.aggr.nav.length - 1] : null, lastB = mix ? mix.base.nav[mix.base.nav.length - 1] : null;
    const y0 = mix ? mix.months[0].slice(0, 4) : "";
    const rows = P.map((x, i) => {
      const us = x.market === "US", s = (us ? usStock(x.code) : byCode[x.code]) || {};
      return `<a class="hold etf lk" data-k="a${esc(x.code)}" href="#/${us ? "us" : "stock"}/${esc(x.code)}"><i class="dot" style="background:${SEC_PAL[i % SEC_PAL.length]}"></i>
        <span class="hn"><b>${esc(x.name)}</b><em>${flag(x.market)}${x.bucket === AI_SEAT ? '<i class="mk ai">AI 추천</i>' : ""}${us ? usd(s.price) : won(s.price)} ${sgn(s.change_pct, 2)} · ${esc(x.sector)}</em></span><span class="hpct">${x.w.toFixed(1)}%</span></a>`;
    }).join("");
    const etf = (A.etf || []).map((e) => `${esc(e.name)} ${won(e.price)}`).join(" · ");
    $app.innerHTML = `${top}<section class="home"><div class="home-h"><h1>고수익형 포트폴리오</h1><span class="tmuted">${esc(String(m.generated_at || "").replace(" KST", ""))} 기준</span></div>
      <p class="small muted" style="margin:-4px 4px 14px">${ws.toFixed(0)}%는 AI 조사를 반영한 기본형 종목입니다. ${wn.toFixed(0)}%는 미국 대형 기술주 100곳에 하루 움직임의 2배로 투자하는 상품(나스닥100 2배 ETF) 몫입니다. 종목 고르기만으로는 과거에 나스닥100을 이기지 못해 이쪽을 크게 잡았습니다.${S.hold ? "" : " 지금은 지수가 약해서 이 몫을 사지 않고 현금으로 둡니다."}</p>
      ${L2 ? `<div class="conc"><b>크게 잃을 수 있는 구성</b> 나스닥 2배 몫은 1986년 이후 가장 나빴을 때 ${p1(L2.usd.mdd)}까지 빠졌고, 고점을 되찾는 데 ${L2.usd.under_years.toFixed(0)}년 걸린 적이 있습니다.</div>` : ""}
      ${mix ? `<div class="stat3">${stat("과거 연수익", sgn(mix.aggr.cagr, 1), `기본형 ${mix.base.cagr > 0 ? "+" : ""}${mix.base.cagr.toFixed(1)}%`)}
        ${stat("1,000만 원이", man(last), `${y0}년부터 · 기본형 ${man(lastB)}`)}
        ${stat("가장 나빴던 해", sgn(mix.aggr.worst_year[1], 0), `${mix.aggr.worst_year[0]}년 · 최대 손실 ${mix.aggr.mdd.toFixed(0)}%`)}</div>
      ${aiHeld(port).length ? '<p class="tiny muted" style="margin:-10px 4px 18px">종목을 모두 기본점수로 골랐다고 보고 과거를 계산한 값입니다. AI 점수를 섞은 뒤의 성적은 아닙니다.</p>' : ""}` : ""}
      <div class="home-g" data-ring><div class="home-l">${ring}
          <div class="split"><div class="lrow" data-k="ndx"><i style="background:${S.hold ? "#8b7cf6" : "#4a4f5b"}"></i><span>${S.hold ? "나스닥100 2배" : "현금 대기"}</span><b>${wn.toFixed(0)}%</b></div>
            <div class="lrow"><i style="background:#3182f6"></i><span>기본형과 같은 종목</span><b>${ws.toFixed(0)}%</b></div></div></div>
        <div class="home-r">
          <details class="hold" data-c="ndx" ${state.open.has("ndx") ? "open" : ""}><summary data-k="ndx"><i class="dot" style="background:${S.hold ? "#8b7cf6" : "#4a4f5b"}"></i>
              <span class="hn"><b>나스닥100 2배</b><em>지수가 200일 평균 위일 때만 보유</em></span>
              <span class="hw">${S.hold ? `<span class="pg">보유 중</span>${S.above ? "" : `<span class="pb">이번 달 말에 매도 예정</span>`}` : `<span class="pb">지금은 사지 않고 현금</span>${S.above ? `<span class="pg">이번 달 말에 매수 예정</span>` : ""}`}</span>
              <span class="hp"><b>${S.close.toLocaleString("en-US", { maximumFractionDigits: 0 })}</b><em>200일선 ${sgn(S.gap_pct, 0)}</em></span>
              <span class="hpct">${wn.toFixed(0)}%</span></summary>
            <div class="hbody"><div class="hcols"><div><div class="box-t">규칙</div><ul class="blist"><li>매달 마지막 거래일에 나스닥100이 200일 평균 위면 한 달 보유, 아래면 전부 현금</li><li>마지막 확인 ${esc(S.checked)} · 지금 지수 ${S.close.toLocaleString("en-US")} · 200일 평균 ${S.ma200.toLocaleString("en-US")}</li></ul></div>
              <div><div class="box-t">왜 이 몫이 큰가</div><ul class="blist"><li>닷컴 붕괴와 2008년이 들어간 40년 자료로 확인한 유일한 쪽입니다</li><li>종목 고르기는 과거에 지수를 못 이겨 ${ws.toFixed(0)}%로 묶었습니다</li></ul></div>
              <div><div class="box-t">상품 예시</div><ul class="blist"><li>미국 상장: QLD</li>${etf ? `<li>국내 상장: ${etf}</li>` : ""}<li>레버리지 상품은 처음 살 때 사전교육과 기본예탁금 1,000만 원이 필요합니다</li></ul></div></div></div></details>
          ${rows || '<p class="muted small">오늘은 담을 종목이 없습니다.</p>'}</div></div>
        <p class="tiny muted" style="margin:12px 4px 10px">단타 몫은 넣지 않았습니다. 과거 자료에서 비용을 빼고도 남는 단타 매매법을 찾지 못했습니다(<a href="#/day">단타 탭</a>).</p></section>
      <div class="folds">
        ${LEV ? fold("lev", "더 올리면 어떻게 되나", "1배·2배·3배를 1986년부터 비교", levHtml(LEV)) : ""}
        ${mix ? fold("yr", "해마다 성적", `${y0}~ 기본형·나스닥100과 비교`, yearsHtml(mix)) : ""}
      </div>`;
    bindModes();
    Viz.bindRing($app);
    const draw = () => {
      const a = $app.querySelector("#levch"), b = $app.querySelector("#mixch"), h = window.innerWidth < 720 ? 210 : 260;
      if (a && state.open.has("lev")) Viz.lines(a, [["ndx2", "#ff8f6b", 1.2], ["ndx1", "#8b8f98", 1.4], ["ndx2r", "#8b7cf6", 2.2]].map(([k, c, w]) => ({ name: V[k].name, color: c, x: V[k].months, y: V[k].nav, width: w })), { height: h });
      if (b && state.open.has("yr")) Viz.lines(b, [["base", "#ffc342", 1.4], ["ndx1", "#8b8f98", 1.4], ["aggr", "#8b7cf6", 2.2]].map(([k, c, w]) => ({ name: mix[k].name, color: c, x: mix.months, y: mix[k].nav, width: w })), { height: h });
    };
    $app.querySelectorAll("details[data-fold], details.hold").forEach((d) => d.addEventListener("toggle", () => { const k = d.dataset.fold || d.dataset.c; d.open ? state.open.add(k) : state.open.delete(k); draw(); }));
    draw();
  }
  function levHtml(L) {
    const V = L.variants, K = ["ndx1", "ndx1r", "ndx2r", "ndx2", "ndx3r", "ndx3"];
    const z = V.ndx2r;
    return `<div id="levch"></div><div class="btleg"><span><i style="background:#8b7cf6"></i>2배 + 200일 규칙(고수익형이 쓰는 것)</span><span><i style="background:#8b8f98"></i>1배 보유</span><span><i style="background:#ff8f6b"></i>2배 보유</span></div>
      <div class="tblwrap"><table class="mini bt fit"><thead><tr><th>나스닥100</th><th>연수익</th><th>최대 손실</th><th>2000년대</th><th class="mh">2010년~</th><th>5년 들고 손실</th></tr></thead><tbody>
      ${K.map((k) => { const v = V[k]; return `<tr class="${k === "ndx2r" ? "hl" : ""}"><td>${esc(v.name.replace("나스닥100 ", "").replace("보유", "그냥 보유").replace(/^\+ /, "1배 + ").replace(/^그냥/, "1배 그냥"))}</td><td class="num">${sgnPlain(v.usd.cagr)}</td><td class="num">${p1(v.usd.mdd)}</td><td class="num">${sgnPlain(v.eras["2000~2009"].cagr)}</td><td class="num mh">${sgnPlain(v.eras["2010~"].cagr)}</td><td class="num">${v.usd.roll["5"].loss.toFixed(0)}%</td></tr>`; }).join("")}</tbody></table></div>
      <ul class="blist small" style="margin-top:10px"><li>같은 규칙으로 3배까지 올리면 연수익은 ${(V.ndx3r.usd.cagr - z.usd.cagr).toFixed(1)}%p 늘고, 최대 손실은 ${p1(z.usd.mdd)}에서 ${p1(V.ndx3r.usd.mdd)}로 커집니다. 크게 떨어지면 원금이 줄어든 채로 다시 올라야 하기 때문입니다.</li>
        <li>'5년 들고 손실'은 아무 날에나 사서 5년 뒤에 손실이었을 확률입니다.</li>
        <li>200일 규칙을 매달이 아니라 매주·매일 확인하면 2배의 연수익은 ${z.freq["매주"].cagr.toFixed(0)}~${z.freq["매일"].cagr.toFixed(0)}%로 달라집니다.</li></ul>
      <details class="smore"><summary>계산 방법 (${esc(L.from.slice(0, 7))}~${esc(L.to.slice(0, 7))})</summary><ul class="blist small"><li>나스닥100 가격지수의 하루 수익률을 2배·3배 해서 이어 붙이고, 보수 연 ${L.fee.toFixed(2)}%와 빌린 돈의 이자를 뺐습니다. 달러 기준이고 배당·세금·환율은 뺐습니다.</li>
        ${L.check && L.check.QLD ? `<li>실제 2배 ETF(QLD)는 2010년부터 연 ${L.check.QLD.actual}%, 같은 기간 이 계산은 연 ${L.check.QLD.sim}%였습니다.</li>` : ""}
        <li>신호는 그날 종가로 보고 다음 거래일 종가에 바꾸는 것으로 계산했습니다. 현금은 미국 단기국채 금리를 받습니다.</li></ul></details>`;
  }
  function yearsHtml(mix) {
    const ys = Object.keys(mix.aggr.years);
    return `<div id="mixch"></div><div class="btleg"><span><i style="background:#8b7cf6"></i>고수익형</span><span><i style="background:#ffc342"></i>기본형</span><span><i style="background:#8b8f98"></i>나스닥100만 보유</span></div>
      <div class="tblwrap"><table class="mini bt fit"><thead><tr><th>해</th><th>고수익형</th><th>기본형</th><th>나스닥100만</th></tr></thead><tbody>
      ${ys.map((y) => `<tr><td>${y}${y === mix.months[0].slice(0, 4) ? " (봄~)" : ""}</td>${["aggr", "base", "ndx1"].map((k) => `<td class="num">${sgnPlain(mix[k].years[y])}</td>`).join("")}</tr>`).join("")}
      <tr class="hl"><td>연평균</td>${["aggr", "base", "ndx1"].map((k) => `<td class="num">${sgnPlain(mix[k].cagr)}</td>`).join("")}</tr>
      <tr><td>최대 손실(월말)</td>${["aggr", "base", "ndx1"].map((k) => `<td class="num">${p1(mix[k].mdd)}</td>`).join("")}</tr></tbody></table></div>
      <p class="tiny muted" style="margin:8px 2px 0">이 10년은 나스닥이 유난히 좋았던 때입니다. 위의 1986년부터 비교한 표를 함께 보세요. 배당·세금·환율은 뺐습니다.</p>`;
  }

  // ------------------------------------------------------------ 초고수익형
  let HOT = null;
  const WD = "일월화수목금토";
  function usSession(hol) {      // 뉴욕 정규장: 지금 열려 있나, 아니면 다음에 언제(한국 시간) 여나
    const parts = (d) => Object.fromEntries(new Intl.DateTimeFormat("en-CA", { timeZone: "America/New_York", year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hourCycle: "h23" }).formatToParts(d).map((x) => [x.type, x.value]));
    const p = parts(new Date()), m = +p.hour * 60 + +p.minute, off = new Set(hol || []);
    const day0 = Date.UTC(+p.year, +p.month - 1, +p.day);
    for (let k = 0; k < 12; k++) {
      const d = new Date(day0 + k * 864e5), iso = d.toISOString().slice(0, 10), w = d.getUTCDay();
      if (w === 0 || w === 6 || off.has(iso) || (k === 0 && m >= 960)) continue;
      const summer = parts(new Date(iso + "T14:30:00Z")).hour === "10";
      if (k === 0 && m >= 570) return { open: true, close: summer ? "새벽 5시" : "새벽 6시" };
      return { open: false, text: `${d.getUTCMonth() + 1}월 ${d.getUTCDate()}일(${WD[w]}) 밤 ${summer ? 10 : 11}시 30분`, close: summer ? "새벽 5시" : "새벽 6시" };
    }
    return { open: false, text: "" };
  }
  async function renderHot(top) {
    if (HOT === null) HOT = await getJ("data/backtest_hot.json");
    if (!onHome()) return;
    if (document.activeElement && document.activeElement.id === "hamt") return;      // 금액을 적는 중이면 다시 그리지 않는다
    const m = DATA.meta, h = m.hot, B = HOT && HOT.base ? HOT : null;
    const ym = (x) => `${x.slice(0, 4)}년 ${+x.slice(5, 7)}월`, md = (x) => `${+x.slice(5, 7)}월 ${+x.slice(8, 10)}일`;
    const stat = (k, v, s) => `<div><span>${k}</span><b>${v}</b><em>${s}</em></div>`;
    if (!h) {
      $app.innerHTML = `${top}<section class="home"><div class="home-h"><h1>초고수익형</h1></div><p class="muted small" style="margin:6px 4px 14px">이번 갱신에서 미국 시세를 받지 못했습니다. 다음 갱신 때 다시 표시합니다.</p></section>`;
      bindModes(); return;
    }
    const C = ["#ff8f6b", "#ffc342", "#8b7cf6"], R = h.rows, buy = R.filter((x) => x.act === "buy"), skip = R.filter((x) => x.act === "skip" && x.up), nxt = R.find((x) => x.code === h.next[0]);
    const q = (x) => { const s = usStock(x.code); return s && isNum(s.price) ? { p: s.price, c: s.change_pct } : { p: x.price, c: x.change_pct }; };
    const S = usSession(h.holidays), fx = (US && US.fx && US.fx.usdkrw) || h.fx;
    let amt = 1000;
    try { amt = +localStorage.getItem("hotamt") || 1000; } catch (e) { /* 저장이 막힌 브라우저 */ }
    const money = (w) => amt * w / 100, wonMan = (v) => (v >= 10000 ? (v / 10000).toFixed(1).replace(/\.0$/, "") + "억 원" : Math.round(v).toLocaleString("ko-KR") + "만 원");
    const share = (x) => { const n = fx ? money(x.w) * 1e4 / (q(x).p * fx) : null; return isNum(n) ? (n >= 100 ? Math.round(n).toLocaleString("ko-KR") : n.toFixed(1)) + "주" : "-"; };
    const jumpNews = (x) => { const d = (k) => new Date(Date.parse(x.jump[0]) + k * 864e5).toISOString().slice(0, 10); return "https://news.google.com/search?q=" + encodeURIComponent(`${x.eng || x.code} stock after:${d(-2)} before:${d(3)}`) + "&hl=en-US&gl=US&ceid=US:en"; };
    const caseOf = (x) => B && B.cases.gap.find((g) => x.gap200 >= g.lo && (g.hi == null || x.gap200 < g.hi));
    const row = (x, i) => {
      const y = q(x), g = caseOf(x), s = usStock(x.code);
      return `<details class="hold hb" data-c="h${esc(x.code)}" ${state.open.has("h" + x.code) ? "open" : ""}><summary data-k="h${esc(x.code)}">
          <i class="dot" style="background:${C[i % 3]}"></i>
          <span class="hn"><b>${esc(x.name)}${x.new ? '<i class="mk val">새로</i>' : ""}${x.half ? '<i class="mk val">AI 기다리기 · 절반만</i>' : AI.studied(x.code) ? '<i class="mk ai">AI 조사함</i>' : ""}</b><em>${usd(y.p)} ${sgn(y.c, 2)} · ${esc(x.sector)}</em></span>
          <span class="hpct">${x.w}%<em data-won="${x.w}">${wonMan(money(x.w))}</em></span>
          <span class="hs1"><i>이유</i>${esc(x.tag)}</span>
          ${x.care && x.care[0] ? `<span class="hs1 no"><i>조심</i>${esc(x.care[0].split(". ")[0])}</span>` : ""}</summary>
        <div class="hbody">
          <div class="buybox"><div><span>살 수량</span><b data-sh="${esc(x.code)}">${share(x)}</b></div><div><span>손절</span><b class="down">${usd(y.p * (1 - h.stop_pct / 100))}</b></div><div><span>실적 발표</span><b>${x.earn ? md(x.earn) + (x.earn_est ? "쯤" : "") : "-"}</b></div></div>
          ${x.note ? `<div class="hnote"><div class="box-t">왜 올랐나 <span class="muted tiny">${md(x.note.at)} 조사</span></div><p>${esc(x.note.why)}</p><p><b>지켜볼 것</b> ${esc(x.note.watch)}</p><p class="tiny muted">${x.note.src.map((n) => `<a href="${esc(n.url)}" target="_blank" rel="noopener">${esc(n.name)}</a>`).join(" · ")}</p></div>` : ""}
          <div class="hcols two"><div><div class="box-t">${x.note ? "숫자로 본 이유" : "왜 사나"}</div>${li(x.why, "")}</div><div><div class="box-t">조심할 점</div>${li(x.care, "데이터상 큰 신호 없음")}</div></div>
          ${x.about && !x.note ? `<p class="small muted" style="margin:0 0 14px">${esc(x.about)}</p>` : ""}
          ${x.half ? `<p class="small" style="margin:12px 0 0">${esc(x.ai.why)}</p>` : ""}
          ${x.w < x.seat ? `<p class="small" style="margin:12px 0 0">원래 ${x.seat}% 자리인데 ${[x.vol > h.vcap ? `1년 변동성이 ${x.vol}%` : "", x.half ? "AI의 의견이 기다리기" : ""].filter(Boolean).join("이고 ")}라서 ${x.w}%만 삽니다. 남는 돈은 현금으로 둡니다.</p>` : ""}
          ${g ? `<p class="small" style="margin:12px 0 0">과거에 지금처럼 200일 평균보다 ${g.hi == null ? g.lo + "% 넘게" : `${g.lo}~${g.hi}%`} 높을 때 산 ${g.n.toLocaleString("ko-KR")}번은 석 달 뒤 ${g.win3}%가 올랐습니다. 가운데는 ${sgn(g.med3, 0)}, 잘된 10%는 ${sgn(g.hi3, 0)} 이상, 나빴던 10%는 ${sgn(g.lo3, 0)} 이하였습니다.</p>` : ""}
          ${AI.badgeFor(x.code)}
          <p class="hlinks">${s ? `<a href="#/us/${esc(x.code)}">실적·차트</a>` : ""}<a href="https://m.stock.naver.com/worldstock/stock/${encodeURIComponent(x.rcode || x.code)}/total" target="_blank" rel="noopener">네이버 증권 뉴스</a>${Math.abs(x.jump[1]) >= 25 ? `<a href="${jumpNews(x)}" target="_blank" rel="noopener">${md(x.jump[0])} ${x.jump[1] > 0 ? "+" : ""}${x.jump[1].toFixed(0)}% 때 기사 찾기</a>` : ""}</p></div></details>`;
    };
    const tips = [];
    const dear = buy.filter((x) => x.dear);
    if (dear.length) tips.push(`값이 아니라 오르는 힘만 보고 고릅니다. <b>${dear.map((x) => esc(x.name)).join(" · ")}</b>는 증권사 목표가보다 이미 비쌉니다.${nxt && nxt.ai ? ` 다음 순위 <b>${esc(nxt.name)}</b>도 AI가 조사해 기다리기로 한 종목입니다.` : nxt ? ` 부담되면 빼고 다음 순위 <b>${esc(nxt.name)}</b>${eul(nxt.name)} 사면 됩니다.` : ""}`);
    if (h.same) tips.push(`${h.same[1].map(esc).join(" · ")}는 같은 ${esc(h.same[0])}라 함께 오르내리기 쉽습니다.`);
    if (B && isNum(h.spx_gap200)) {
      const k = B.cases.mkt[h.spx_gap200 < 0 ? "down" : "up"], o = B.cases.mkt[h.spx_gap200 < 0 ? "up" : "down"];
      if (k && o) tips.push(`지금은 시장이 ${h.spx_gap200 < 0 ? "약한" : "좋은"} 때입니다. S&P500이 200일 평균보다 ${Math.abs(h.spx_gap200).toFixed(1)}% ${h.spx_gap200 < 0 ? "아래" : "위"}인데, 과거 이런 때 산 종목은 석 달 뒤 ${k.win3}%가 올랐고 가운데는 ${sgn(k.med3, 0)}였습니다. 반대인 때는 ${o.win3}%, ${sgn(o.med3, 0)}였습니다.`);
    }
    if (skip.length || buy.some((x) => x.half)) tips.push("아래 과거 성적은 순위대로만 샀을 때의 값입니다. AI 의견으로 줄이거나 뺀 지금 목록의 성적은 아닙니다.");
    if (h.gone.length) tips.push(`지난주 목록에 있던 ${h.gone.map(esc).join(" · ")}는 순위가 밀려 팔 차례입니다.`);
    const act = { buy: '<b class="up">사기·보유</b>', keep: "보유만", sell: '<span class="down">팔기</span>', skip: "새로 사지 않음" };
    const held = `<p class="small muted" style="margin:0 2px 10px">산 값보다 ${h.stop_pct}% 넘게 떨어졌으면 순위와 상관없이 팝니다. 이 표에 없는 종목도 팝니다.</p>
      <div class="tblwrap"><table class="mini bt fit"><thead><tr><th>순위</th><th>9~13개월</th><th>200일 평균보다</th><th>갖고 있다면</th></tr></thead><tbody>
      ${R.map((x) => `<tr class="${x.act === "buy" ? "hl" : ""}"><td>${x.rank}. ${usStock(x.code) ? `<a href="#/us/${esc(x.code)}">${esc(x.name)}</a>` : esc(x.name)}</td><td class="num">+${x.mom}%</td><td class="num">${sgn(x.gap200, 0)}</td><td class="num">${act[x.act]}</td></tr>`).join("")}</tbody></table></div>
      <ul class="blist small" style="margin-top:10px"><li>${h.keep}위 안이면 계속 갖고 갑니다. 200일 평균 아래인 종목은 갖고 있던 사람만 들고 가고 새로 사지는 않습니다.</li></ul>`;
    const how = `<ol class="steps4"><li><b>살 때</b><span>위 ${buy.length}종목을 적힌 비중대로 한 번에 삽니다. 과거 계산은 목록이 나온 다음 장의 종가에 산 것으로 했습니다. 똑같이 하려면 장이 끝나기 직전(${S.close || "새벽 6시"} 무렵)에 삽니다.</span></li>
      <li><b>손절</b><span>종가가 산 값보다 ${h.stop_pct}% 낮으면 다음 장에 팝니다. 증권사 앱에 가격 알림이나 자동 매도를 걸어 두세요. 판 돈은 다음 확인 날까지 현금으로 둡니다.</span></li>
      <li><b>매주 한 번</b><span>요일을 하나 정해 이 화면을 봅니다. 갖고 있는 종목이 '팔기'면 팔고, '지금 살 종목' 중 없는 것을 삽니다. 그때만 비중을 다시 맞춥니다.</span></li>
      <li><b>세금</b><span>한 해에 번 돈에서 250만 원을 뺀 금액의 22%를 이듬해 5월에 냅니다.</span></li></ol>`;
    $app.innerHTML = `${top}<section class="home"><div class="home-h"><h1>지금 살 종목</h1><span class="tmuted">${md(h.last)} 미국 종가로 고름</span></div>
      <p class="small muted" style="margin:-4px 4px 14px">미국에서 가장 많이 거래되는 ${h.pool}종목 가운데 1년 가까이 가장 많이 오른 순서로 고릅니다. 회사의 값이나 실적은 보지 않는 순서라서, AI가 조사해 '기다리기'로 한 종목은 절반만 담고 '피하기'로 한 종목은 뺍니다.</p>
      <div class="hotbar"><label>넣을 돈 <input id="hamt" type="number" inputmode="numeric" min="10" step="100" value="${amt}"> 만 원</label><span>${S.open ? `<b class="pg">지금 장이 열려 있음</b> ${S.close}까지` : `다음 장 ${S.text}`}</span></div>
      ${buy.length ? buy.map(row).join("") : '<p class="muted small" style="margin:12px 4px">200일 평균 위에 있는 종목이 없어 지금은 사지 않습니다.</p>'}
      ${h.cash_pct > 0 ? `<div class="hold etf"><i class="dot" style="background:#4a4f5b"></i><span class="hn"><b>현금</b><em>${buy.length < h.k ? (skip.length ? "AI가 뺀 자리를 채울 종목이 10위 안에 없음" : "조건에 맞는 종목이 모자람") : buy.some((x) => x.half) ? "AI가 기다리자고 하거나 크게 흔들려 덜 산 몫" : "크게 흔들리는 종목을 덜 사고 남긴 돈"}</em></span><span class="hpct">${h.cash_pct}%<em data-won="${h.cash_pct}">${wonMan(money(h.cash_pct))}</em></span></div>` : ""}
      ${skip.length ? `<div class="hnote"><div class="box-t">순위에는 들었지만 AI가 조사하고 뺀 종목</div>${skip.map((x) => `<p><a href="#/us/${esc(x.code)}"><b>${esc(x.name)}</b></a> ${x.rank}위 · ${esc(x.ai.why)}</p>`).join("")}</div>` : ""}
      ${tips.length ? `<ul class="blist small tips">${tips.map((t) => `<li>${t}</li>`).join("")}</ul>` : ""}
      ${B ? `<div class="conc"><b>원금 대부분을 잃을 수 있습니다</b> 고점에 넣은 1,000만 원이 ${ym(B.recent.mdd_at)}에는 ${Math.round(1000 * (1 + B.recent.mdd / 100)).toLocaleString("ko-KR")}만 원, ${ym(B.all.mdd_at)}에는 ${Math.round(1000 * (1 + B.all.mdd / 100)).toLocaleString("ko-KR")}만 원까지 줄었습니다.</div>
      <div class="stat3">${stat(`${B.recent.from.slice(0, 4)}년부터`, "연 " + sgn(B.recent.cagr, 1), `S&P500 ${sgn(B.recent.spx.cagr, 0)}`)}
        ${stat(`${B.from.slice(0, 4)}년부터`, "연 " + sgn(B.all.cagr, 1), `S&P500 ${sgn(B.all.spx.cagr, 0)}`)}
        ${stat("1년 갖고 있으면", `${B.roll.y1.win}% 이익`, `나쁜 10%는 ${sgn(B.roll.y1.lo, 0)}`)}</div>` : ""}</section>
      <div class="folds">
        ${fold("hheld", "이미 갖고 있다면", `${h.keep}위까지 보유 · 나머지는 팔기`, held)}
        ${fold("hhow", "언제 사고 언제 파나", `매주 한 번 확인 · 손절 −${h.stop_pct}%`, how)}
        ${B ? fold("hyr", "과거 성적", `최대 손실 ${B.recent.mdd.toFixed(0)}% · 해마다 · 최근 매매`, hotYears(B)) : ""}
        ${B ? fold("htrust", "이 숫자, 얼마나 믿을 수 있나", `조건을 바꾼 ${B.search.new.n.toLocaleString("ko-KR")}가지의 가운데 연 ${B.search.new.mid.toFixed(0)}%`, hotTrust(B)) : ""}</div>`;
    bindModes();
    const inp = document.getElementById("hamt");
    inp.addEventListener("input", () => {
      amt = Math.max(0, +inp.value || 0);
      try { localStorage.setItem("hotamt", amt || 1000); } catch (e) { /* 저장이 막힌 브라우저 */ }
      $app.querySelectorAll("[data-won]").forEach((e) => { e.textContent = wonMan(money(+e.dataset.won)); });
      $app.querySelectorAll("[data-sh]").forEach((e) => { e.textContent = share(buy.find((x) => x.code === e.dataset.sh)); });
    });
    const draw = () => {
      const b = $app.querySelector("#hotch");
      if (b && state.open.has("hyr")) Viz.lines(b, [["S&P500", "#8b8f98", 1.4, B.spx_nav], ["초고수익형", "#ff8f6b", 2.2, B.nav]].map(([n, c, w, y]) => ({ name: n, color: c, x: B.months, y, width: w })), { height: window.innerWidth < 720 ? 220 : 280 });
    };
    $app.querySelectorAll("details[data-fold], details.hold").forEach((d) => d.addEventListener("toggle", () => { const k = d.dataset.fold || d.dataset.c; d.open ? state.open.add(k) : state.open.delete(k); if (d.dataset.fold) draw(); }));
    draw();
  }
  function bindModes() {
    $app.querySelectorAll("[data-mode]").forEach((b) => b.addEventListener("click", () => { state.mode = b.dataset.mode; try { localStorage.setItem("mode", state.mode); } catch (e) { /* 저장이 막힌 브라우저 */ } renderHome(); }));
  }
  function hotYears(B) {
    const ys = Object.keys(B.years), T = B.trades, d = (x) => (x ? x.slice(2).replace(/-/g, ".") : "보유 중");
    return `<div id="hotch"></div><div class="btleg"><span><i style="background:#ff8f6b"></i>초고수익형</span><span><i style="background:#8b8f98"></i>S&P500</span></div>
      <div class="tblwrap"><table class="mini bt fit"><thead><tr><th>기간</th><th>연수익</th><th>최대 손실</th><th>S&P500</th></tr></thead><tbody>
      ${B.eras.map((e) => `<tr><td>${esc(e.name)}</td><td class="num">${sgnPlain(e.cagr)}</td><td class="num">${p1(e.mdd)}</td><td class="num">${sgnPlain(e.spx)}</td></tr>`).join("")}
      <tr class="hl"><td>전체</td><td class="num">${sgnPlain(B.all.cagr)}</td><td class="num">${p1(B.all.mdd)}</td><td class="num">${sgnPlain(B.all.spx.cagr)}</td></tr></tbody></table></div>
      <ul class="blist small" style="margin-top:12px"><li>한 번 산 종목이 이익으로 끝난 것은 ${T.win}%뿐입니다. 이길 때 평균 ${sgn(T.gain, 0)}, 질 때 평균 ${sgn(T.loss, 0)}라서 크게 오른 몇 종목이 수익을 만듭니다. 손절을 건너뛰면 이 구조가 깨집니다.</li>
        <li>한 해에 ${T.per_year.toFixed(0)}번쯤 새로 사고, 보통 ${Math.round(T.days / 5)}주쯤 갖고 있습니다. ${T.stopped}%는 손절로 끝났습니다.</li>
        <li>아무 날에나 시작해 3년을 채웠다면 ${B.roll.y3.win}%가 이익이었고, 가운데는 ${sgn(B.roll.y3.mid, 0)}입니다.</li></ul>
      <details class="smore"><summary>최근 매매</summary><div class="tblwrap"><table class="mini bt fit wr"><thead><tr><th>종목</th><th>산 날</th><th>판 날</th><th>수익</th></tr></thead><tbody>
      ${B.log.slice().reverse().map((x) => `<tr><td>${esc(x.name.split("(")[0])}</td><td class="num">${d(x.in)}</td><td class="num">${d(x.out)}${x.stop ? ' <span class="tiny muted">손절</span>' : ""}</td><td class="num">${sgnPlain(x.r)}</td></tr>`).join("")}</tbody></table></div><p class="tiny muted" style="margin:8px 2px 0">매주 ${esc(B.rule.day)}요일 종가로 확인했을 때의 기록입니다. 손절은 다음 날 종가에 판 것으로 계산해 20%보다 더 잃을 수 있습니다.</p></details>
      <details class="smore"><summary>해마다 보기</summary><div class="tblwrap"><table class="mini bt fit"><thead><tr><th>해</th><th>초고수익형</th><th>S&P500</th></tr></thead><tbody>
      ${ys.map((y, i) => `<tr><td>${y}${i ? "" : " (하반기)"}</td><td class="num">${sgnPlain(B.years[y])}</td><td class="num">${sgnPlain(B.spx_years[y])}</td></tr>`).reverse().join("")}</tbody></table></div></details>`;
  }
  function hotTrust(B) {
    const S = B.search, R = B.recent, N = S.new, O = S.before, n = (v) => v.toLocaleString("ko-KR"), gs = [...new Set(B.table.map((x) => x.group))];
    return `<p class="small" style="margin:0 2px 10px">위의 연 ${R.cagr.toFixed(1)}%는 매주 ${esc(B.rule.day)}요일에 확인했을 때입니다. 요일만 바꿔도 ${R.range[0].toFixed(0)}~${R.range[1].toFixed(0)}%로 달라져서, 조건을 조금씩 바꾼 ${n(N.n)}가지를 모두 돌려 봤습니다.</p>
      <div class="tblwrap"><table class="mini bt fit"><thead><tr><th>${R.from.slice(0, 4)}년부터</th><th>가운데</th><th>80%가 든 범위</th><th>최대 손실</th></tr></thead><tbody>
      <tr class="hl"><td>지금 규칙(매주)</td><td class="num">${sgnPlain(N.mid)}</td><td class="num">${N.lo.toFixed(0)}~${N.hi.toFixed(0)}%</td><td class="num">${p1(N.mdd)}</td></tr>
      <tr><td>지난번 규칙(매달)</td><td class="num">${sgnPlain(O.mid)}</td><td class="num">${O.lo.toFixed(0)}~${O.hi.toFixed(0)}%</td><td class="num">${p1(O.mdd)}</td></tr></tbody></table></div>
      <ul class="blist small" style="margin-top:12px"><li>지난번에 적었던 연 44%는 월말에 바꿨을 때만 나온 값입니다. 바꾸는 날과 조건을 흔들면 가운데는 ${O.mid.toFixed(0)}%였습니다.</li>
        <li>2021년까지는 연 ${R.half[0].toFixed(0)}%, 2022년부터는 연 ${R.half[1].toFixed(0)}%입니다. 2020년 한 해(${sgnPlain(B.years["2020"])})를 빼면 연 ${R.without_2020.toFixed(0)}%, 해마다 양도소득세 22%를 내면 연 ${R.after_tax.toFixed(0)}%입니다.</li>
        <li>1999~2017년에는 같은 규칙이 연 ${N.old.toFixed(0)}% 안팎이었습니다. 최근 10년은 미국 기술주가 유난히 좋았던 때입니다.</li>
        <li>지금도 상장된 회사만 들어 있습니다. 망하거나 인수된 회사가 빠져 있어 실제로는 이보다 낮았을 가능성이 큽니다.</li>
        <li>규칙은 결과를 본 뒤에 정했습니다. 앞으로의 수익은 이보다 낮게 보는 편이 맞습니다.</li></ul>
      <details class="smore"><summary>조건을 하나씩 바꾸면</summary><div class="tblwrap"><table class="mini bt fit wr"><thead><tr><th></th><th>${R.from.slice(0, 4)}년부터 연수익</th><th>1999~ 2017</th><th>최대 손실</th></tr></thead><tbody>
      ${gs.map((g) => `<tr class="grp"><td colspan="4">${esc(g)}</td></tr>` + B.table.filter((x) => x.group === g).map((x) => `<tr class="${x.now ? "hl" : ""}"><td>${esc(x.label)}</td><td class="num">${x.mid.toFixed(0)}% <span class="tiny muted">${x.lo.toFixed(0)}~${x.hi.toFixed(0)}</span></td><td class="num">${x.old.toFixed(0)}%</td><td class="num">${x.mdd.toFixed(0)}%</td></tr>`).join("")).join("")}</tbody></table></div>
        <p class="tiny muted" style="margin:8px 2px 0">후보 40·50·60종목과 확인 요일 다섯 가지를 섞은 15번의 가운데 값입니다. 색칠한 줄이 지금 규칙입니다.</p></details>
      <details class="smore"><summary>계산 방법</summary><ul class="blist small"><li>야후 파이낸스 일봉 ${n(B.n_stocks)}종목. 60일 거래대금 상위 ${B.rule.pool}종목을 최근 한 달을 뺀 9·10·11·12·13개월 상승률로 각각 줄 세워 순위를 평균합니다.</li>
        <li>신호는 그날 종가, 매매는 다음 거래일 종가이고 비용은 살 때와 팔 때 각각 ${B.rule.cost}%를 뺐습니다. 한 해에 ${(B.turnover_ann / 100).toFixed(1)}번 통째로 바꾸는 셈입니다.</li>
        <li>1년 변동성이 연 ${B.rule.vcap}%를 넘는 종목은 넘는 만큼 덜 삽니다. 빈자리와 남는 돈은 연 2.5% 현금입니다.</li>
        <li>달러 기준이고 배당과 환율은 뺐습니다.</li></ul></details>`;
  }

  // ------------------------------------------------------------ 테마·단타
  let DAY = null, DAYBT = null, DAYLOG = null;
  const SETUP_ORDER = ["breakout", "pullback", "bounce", "limitup"];
  async function renderDay() {
    if (DAY === null) [DAY, DAYBT, DAYLOG] = await Promise.all([getJ("data/day.json"), getJ("data/backtest_day.json"), getJ("data/day_log.json")]);
    if (!location.hash.startsWith("#/day")) return;
    if (!DAY) { $app.innerHTML = '<h1 class="page">테마·단타</h1><div class="card sec"><p class="muted">아직 자료가 없습니다. 다음 갱신 뒤에 표시됩니다.</p></div>'; return; }
    const LD = LIVE.data && LIVE.data.day && LIVE.data.at.slice(0, 16).replace("T", " ") > DAY.at.slice(0, 16) ? LIVE.data.day : null;
    const at = LD ? LIVE.data.at.slice(0, 16).replace("T", " ") : DAY.at.replace(" KST", "");
    const fresh = LD && LIVE.data.at.slice(0, 10) !== DAY.date;      // 오늘 마감 목록이 이미 나왔으면 그쪽을 쓴다
    const opened = LD && String(LIVE.data.status || "").toUpperCase() === "OPEN";
    const byNo = Object.fromEntries(DAY.themes.map((t) => [t.no, t])), card0 = {};
    DAY.themes.forEach((t) => t.top.forEach((c) => { card0[c.c] = c; }));
    Object.values(DAY.cands).forEach((x) => x.list.forEach((c) => { card0[c.c] = { ...(card0[c.c] || {}), ...c }; }));
    const arr = (r) => {      // 장중 값으로 바꾸고 5일 수익률도 지금 가격에 맞춘다
      const o = card0[r[0]] || {}, r5 = isNum(o.r5) && o.p ? ((1 + o.r5 / 100) * r[2] / o.p - 1) * 100 : null;
      return { ...o, c: r[0], n: r[1], p: r[2], chg: r[3], tv: r[4], vr: r[5], r5, hot: o.hot || (isNum(r5) && r5 >= 60) };
    };
    const T = LD ? LD.themes.map((t) => ({ ...t, r5: (byNo[t.no] || {}).r5, r20: (byNo[t.no] || {}).r20, top: t.top.map(arr) })) : DAY.themes;
    const known = new Set(DATA.stocks.map((s) => s.code));
    const lk = (c) => (known.has(c) ? `href="#/stock/${esc(c)}"` : `href="https://m.stock.naver.com/domestic/stock/${esc(c)}" target="_blank" rel="noopener"`);
    const hot = `<i class="hot" data-tip="거래소 투자경고 지정 기준의 상승률(5일 60% 또는 15일 100%)에 닿은 종목. 실제 지정 여부는 증권사 앱에서 확인하세요.">과열</i>`;
    const srow = (x, extra) => `<a class="drow" ${lk(x.c)}><span class="hn"><b>${esc(x.n)}${x.hot ? hot : ""}</b><em>${extra}</em></span>
      <span class="hp"><b>${n0(x.p)}</b><em>${sgn(x.chg, 1)}</em></span></a>`;
    const money = (x) => `거래대금 ${eok(x.tv)}${isNum(x.vr) ? ` · 거래량 평소 ${x.vr.toFixed(1)}배` : ""}${isNum(x.r5) ? ` · 5일 ${x.r5 > 0 ? "+" : ""}${x.r5.toFixed(0)}%` : ""}`;
    const themes = T.slice(0, state.themes).map((t, i) => `<details class="hold th" data-c="t${t.no}" ${state.open.has("t" + t.no) ? "open" : ""}><summary>
        <span class="un">${i + 1}</span><span class="hn"><b>${esc(t.name)}</b><em>${t.up}/${t.n}종목 상승${isNum(t.r5) ? ` · 5일 ${t.r5 > 0 ? "+" : ""}${t.r5.toFixed(0)}%` : ""}${isNum(t.r20) ? ` · 20일 ${t.r20 > 0 ? "+" : ""}${t.r20.toFixed(0)}%` : ""}</em></span>
        <span class="hw">${t.top.slice(0, 2).map((x) => `<span>${esc(x.n)} ${sgn(x.chg, 1)}</span>`).join("")}</span><span class="hpct">${sgn(t.chg, 1)}</span></summary>
        <div class="tbody">${t.top.map((x) => srow(x, money(x))).join("") || '<p class="muted small">오른 종목이 없습니다.</p>'}</div></details>`).join("");
    const B = (DAYBT && DAYBT.setups) || {}, k = state.setup, bt = B[k], C = DAY.cands[k] || { list: [], total: 0 };
    const liveList = fresh && LD[k] ? LD[k].map(arr) : null, list = liveList || C.list;
    const pc = (v, d = 1) => (isNum(v) ? `<span class="${v > 0 ? "up" : v < 0 ? "down" : ""}">${v > 0 ? "+" : ""}${v.toFixed(d)}%</span>` : "-");
    const chips = SETUP_ORDER.map((s) => `<button class="chip ${s === k ? "on" : ""}" data-setup="${s}">${esc(DAY.setups[s].name)} ${fresh && LD[s] ? LD[s].length : (DAY.cands[s] || {}).total ?? 0}</button>`).join("");
    const lost = SETUP_ORDER.filter((s) => B[s] && B[s].all.avg < 0).length, R = DAY.rules;
    const S = (DAYLOG && DAYLOG.sum) || {}, done = S.all;
    $app.innerHTML = `<div class="home-h" style="margin:22px 0 12px"><h1 class="page" style="margin:0">테마·단타</h1><span class="tmuted">${esc(at)}${opened ? " 장중" : " 기준"}</span></div>
      ${DAYBT ? `<div class="conc"><b>추천이 아니라 관찰용입니다</b> 많이 쓰는 단타 매매법 ${SETUP_ORDER.length}가지를 ${DAYBT.from.slice(0, 4)}년부터 전 종목에 돌려 보니 ${lost === SETUP_ORDER.length ? "모두" : lost + "가지가"} 손실이었습니다. 어디에 돈이 몰리는지 보는 용도로 쓰세요.</div>` : ""}
      <section class="home"><div class="home-h"><h1>오늘 강한 테마</h1><span class="tmuted">평균 등락률 순</span></div>${themes || '<p class="muted small">표시할 테마가 없습니다.</p>'}
        ${T.length > state.themes ? '<div class="morebar"><button class="chip" id="tmore">10개 더 보기</button></div>' : ""}</section>
      <section class="home"><div class="home-h"><h1>단타 관찰 목록</h1><span class="tmuted">${liveList ? "장중 조건 충족" : `${esc(DAY.date)} 마감 기준`}</span></div>
        <div class="chips">${chips}</div>
        <div class="sethead"><p>${esc(DAY.setups[k].desc)}</p>${bt && isNum(bt.all.win) ? `<div class="stat3">
          <div><span>한 번 살 때마다</span><b>${pc(bt.all.avg)}</b><em>비용 뺀 평균</em></div>
          <div><span>이긴 비율</span><b>${bt.all.win.toFixed(0)}%</b><em>${bt.all.n.toLocaleString("ko-KR")}번 중</em></div>
          <div><span>2022년부터는</span><b>${pc(bt.valid.avg)}</b><em>한 번 평균</em></div></div>` : ""}</div>
        ${list.map((x) => srow(x, `${x.theme ? esc(x.theme) + " · " : ""}${!liveList && isNum(x.day) ? `그날 ${x.day > 0 ? "+" : ""}${x.day.toFixed(1)}% · ` : ""}${money(x)}${!liveList && isNum(x.stop) ? `<br>손절 ${n0(x.stop)} · 익절 ${n0(x.tp)}` : ""}`)).join("") || '<p class="muted small" style="padding:10px 0">조건에 맞는 종목이 없습니다.</p>'}
        <p class="tiny muted" style="margin:10px 2px 8px">검증에 쓴 규칙: 다음 날 시가에 사서 ${R.stop}% 떨어지면 손절, ${R.target}% 오르면 익절, 아니면 ${R.days}일째 종가에 매도. 화면의 손절·익절가는 신호 난 날 종가로 계산한 값입니다.</p></section>
      <div class="folds">${DAYBT ? fold("dbt", "단타로 벌 수 있었나", `${DAYBT.n_stocks.toLocaleString("ko-KR")}종목 · ${DAYBT.from.slice(0, 4)}~${DAYBT.to.slice(0, 4)}년`, dayBtHtml(DAYBT)) : ""}
        ${fold("dlog", "이 목록의 실제 성적", done ? `${done.n}번 · 이긴 비율 ${done.win}% · 평균 ${done.avg > 0 ? "+" : ""}${done.avg}%` : `${esc((DAYLOG && DAYLOG.start) || DAY.date)}부터 기록 중`, dayLogHtml(DAYLOG))}</div>`;
    $app.querySelectorAll("[data-setup]").forEach((b) => b.addEventListener("click", () => { state.setup = b.dataset.setup; const y = window.scrollY; renderDay().then(() => window.scrollTo(0, y)); }));
    const mo = $app.querySelector("#tmore");
    if (mo) mo.addEventListener("click", () => { state.themes += 10; const y = window.scrollY; renderDay().then(() => window.scrollTo(0, y)); });
    $app.querySelectorAll("details[data-fold], details.hold").forEach((d) => d.addEventListener("toggle", () => { const q = d.dataset.fold || d.dataset.c; d.open ? state.open.add(q) : state.open.delete(q); }));
  }
  function dayBtHtml(D) {
    const S = D.setups, R = D.rules, c = (v, d = 1) => (isNum(v) ? `<span class="${v > 0 ? "up" : v < 0 ? "down" : ""}">${v > 0 ? "+" : ""}${v.toFixed(d)}%</span>` : "-");
    return `<div class="tblwrap"><table class="mini bt fit"><thead><tr><th>매매법</th><th>한 번 평균</th><th>이긴 비율</th><th class="mh">~2021</th><th class="mh">2022~</th><th>수수료·세금만</th><th>계속했다면(연)</th></tr></thead><tbody>
      ${[...SETUP_ORDER, "random"].filter((k) => S[k]).map((k) => { const x = S[k]; return `<tr class="${k === "random" ? "bm" : ""}"><td>${esc(x.name)}</td><td class="num">${c(x.all.avg, 2)}</td><td class="num">${isNum(x.all.win) ? x.all.win.toFixed(0) + "%" : "-"}</td><td class="num mh">${c(x.design.avg, 2)}</td><td class="num mh">${c(x.valid.avg, 2)}</td><td class="num">${c(x.no_slip, 2)}</td><td class="num">${c(x.sim.cagr, 0)}</td></tr>`; }).join("")}</tbody></table></div>
      <ul class="blist small" style="margin-top:10px"><li>한 번 사고팔 때 약 ${R.cost}%가 비용으로 나갑니다(수수료·거래세·밀리는 가격). 며칠마다 반복하면 이것만으로 원금이 빠르게 줄어듭니다.</li>
        <li>'수수료·세금만'은 원하는 가격에 그대로 체결됐다고 유리하게 가정한 값입니다.</li>
        ${S.breakout && S.breakout.overnight ? `<li>종가에 사서 다음 날 시가에 파는 방식도 돌파 종목 기준 비용 전 ${S.breakout.overnight.gross > 0 ? "+" : ""}${S.breakout.overnight.gross}%, 비용을 빼면 ${S.breakout.overnight.net > 0 ? "+" : ""}${S.breakout.overnight.net}%였습니다.</li>` : ""}
        <li>'계속했다면'은 돈을 ${R.slots}칸으로 나눠 신호가 나올 때마다 한 칸씩 산 결과입니다. 지금 상장된 종목만 써서 상장폐지된 종목이 빠졌으니 실제는 이보다 나빴을 수 있습니다.</li>
        <li>테마 순위는 과거 기록을 구할 수 없어 검증하지 못했습니다. 그래서 ${esc((DAYLOG && DAYLOG.start) || DAY.date)}부터 이 목록의 성적을 그대로 쌓습니다.</li></ul>`;
  }
  function dayLogHtml(G) {
    const L = ((G && G.trades) || []).slice().reverse(), S = (G && G.sum) || {};
    if (!L.length) return '<p class="muted small">아직 기록이 없습니다.</p>';
    const c = (v) => (isNum(v) ? `<span class="${v > 0 ? "up" : v < 0 ? "down" : ""}">${v > 0 ? "+" : ""}${v.toFixed(1)}%</span>` : "-");
    const nm = (k) => (DAY.setups[k] || {}).name || k;
    return `${S.all ? `<div class="tblwrap"><table class="mini bt fit"><thead><tr><th>매매법</th><th>끝난 매매</th><th>이긴 비율</th><th>한 번 평균</th></tr></thead><tbody>${SETUP_ORDER.filter((k) => S[k]).map((k) => `<tr><td>${esc(nm(k))}</td><td class="num">${S[k].n}</td><td class="num">${S[k].win}%</td><td class="num">${c(S[k].avg)}</td></tr>`).join("")}</tbody></table></div>` : ""}
      <div class="tblwrap"><table class="mini bt fit"><thead><tr><th>신호 난 날</th><th>종목</th><th>매매법</th><th>결과</th></tr></thead><tbody>
      ${L.slice(0, 40).map((t) => `<tr><td>${esc(t.d.slice(5))}</td><td class="num">${esc(t.n)}</td><td class="num">${esc(nm(t.s))}</td><td class="num">${t.st === 0 ? c(t.r) : t.st === 1 ? "못 삼" : "진행 중"}</td></tr>`).join("")}</tbody></table></div>
      <p class="tiny muted" style="margin:8px 2px 0">매매법마다 거래대금 큰 순으로 하루 5종목까지, 비용을 빼고 기록합니다. 지난 기록은 고치거나 지우지 않습니다.</p>`;
  }

  function idxCard(sym, label) {
    const x = (DATA.meta.index_series || {})[sym] || {}, rows = x.rows || [], last = rows.length ? rows[rows.length - 1] : null;
    const y1 = rows.length ? (last[1] / rows[0][1] - 1) * 100 : null;
    return `<div class="hcard idx"><div class="hk">${label}</div>
      <div class="hv"><b>${last ? last[1].toLocaleString("ko-KR", { minimumFractionDigits: 2, maximumFractionDigits: 2 }) : "N/A"}</b> ${sgn(x.change_pct, 2)}</div>
      <div class="hs">1년 ${sgn(y1, 1)} · <span style="color:#ffc342">60일선</span> · <span style="color:#a78bfa">120일선</span></div>
      <div class="ich" data-sym="${sym}"></div></div>`;
  }

  const SEC_PAL = ["#3182f6", "#22b8cf", "#8b7cf6", "#4dabf7", "#3fd0a4", "#b197fc", "#5c7cfa", "#66d9e8"];
  const NONSTOCK = { etf: "#63e6be", us_etf: "#20c997", short_bond: "#ffc342", gov_bond: "#ff922b", cash: "#5a6070" };
  function lighten(hex, t) {
    const n = hex.match(/\w\w/g).map((h) => parseInt(h, 16));
    return "#" + n.map((x) => Math.round(x + (255 - x) * t).toString(16).padStart(2, "0")).join("");
  }

  const PICK_PARTS = [["quality", "퀄리티"], ["value", "가치"], ["growth", "성장"], ["flow", "주가 흐름"]];
  function pickLine(p) {   // 강점 두 개, 약점 하나를 말로
    if (!p) return "";
    const L = PICK_PARTS.map(([k, l]) => [l, p[k]]).filter((x) => isNum(x[1])).sort((x, y) => y[1] - x[1]);
    const good = L.filter((x) => x[1] >= 60).slice(0, 2).map((x) => x[0]), bad = L.filter((x) => x[1] < 35).slice(-1).map((x) => x[0]);
    return [good.length ? `<span class="pg">${good.join("·")} 강함</span>` : "", bad.length ? `<span class="pb">${bad[0]} 약함</span>` : ""].filter(Boolean).join(" ");
  }
  const barCol = (v) => (v >= 60 ? "#2fca73" : v >= 35 ? "#3182f6" : "#ff8f6b");
  const pt = (v) => String(+v.toFixed(1));
  const byWeight = (W) => PICK_PARTS.slice().sort((a, b) => ((W || {})[b[0]] || 0) - ((W || {})[a[0]] || 0));
  const cutLine = (p) => ((p && p.minus) || []).map((x) => `${x.note} −${pt(x.pts)}점`);
  const cuts = (p) => (p && p.minus ? `<ul class="cuts">${p.minus.map((x) => `<li><span>${esc(x.note)}</span><b>−${pt(x.pts)}점</b></li>`).join("")}</ul>` : "");      // 조건을 벗어나 깎인 점수
  function pickBars(p) {
    if (!p) return "";
    return `<div class="pbars">${byWeight(DATA.meta.config.strategy.selection.weights).map(([k, l]) => `<div><span>${l}</span><i><u style="width:${p[k] ?? 0}%;background:${barCol(p[k])}"></u></i><b>${p[k] ?? "-"}</b></div>`).join("")}</div>${cuts(p)}${mixHtml(p)}`;
  }
  // 기본점수와 AI 점수를 섞은 과정. 점수표에 나오는 점수가 어디서 왔는지 끝까지 보여 준다
  const AI_ACT = { high: "추천(확신 높음)", mid: "추천(확신 보통)", low: "추천(확신 낮음)", buy: "사도 됨", wait: "기다리기 · 추천에서 뺌", avoid: "피하기" };
  const plus = (v) => (v > 0 ? `+${pt(v)}` : v < 0 ? `−${pt(-v)}` : "0");
  function mixHtml(p) {
    const M = DATA.meta.config.strategy.selection.ai, a = p.ai, step = DATA.meta.config.strategy.ai_picks.part_step;
    if (!M || !isNum(p.base)) return "";
    const L = a ? [["AI의 결론", AI_ACT[a.act] || "", pt(a.base)], ...AI.PARTS.filter(([k]) => a.grades[k]).map(([k, l]) => [l, `5점 중 ${a.grades[k]}점`, plus((a.grades[k] - 3) * step)]), ["독립 검토", "", plus(a.add.review)], ["근거의 질", "", plus(a.add.evidence)]] : [];
    return `<dl class="mix"><div><dt>기본점수</dt><dd>${pt(p.base)}점</dd></div><div><dt>AI 점수${a ? "" : " <em>아직 조사하지 않음</em>"}</dt><dd>${pt(a ? a.score : M.blank)}점</dd></div>
      ${L.map(([l, x, v]) => `<div class="in"><dt>${l}${x ? ` <em>${x}</em>` : ""}</dt><dd>${v}</dd></div>`).join("")}
      <div class="sum"><dt>점수 <em>${M.weight === 0.5 ? "둘의 평균" : `AI ${Math.round(M.weight * 100)}%`}</em></dt><dd>${pt(p.score)}점</dd></div></dl>`;
  }

  // 점수를 깎는 조건마다 이 종목이 벗어나 깎인 점수(collector/thesis.py 의 process). 마지막 줄은 담는 기준 점수
  const condHtml = (rows) => (!(rows || []).length ? "" : `<div class="card sec" style="margin-top:12px"><h2>점수에 걸린 조건 <span class="muted">벗어나도 빼지 않고, 벗어난 만큼만 깎습니다</span></h2>
      <div class="proc" style="--n:${rows.length}">${rows.map((p) => `<div class="pstep ${p.ok ? "ok" : "no"}"><div class="pn">${p.ok ? "✓" : p.pts ? `−${pt(p.pts)}점` : "✕"} ${esc(p.name)}</div><div class="tiny">${esc(p.note || "")}</div></div>`).join("")}</div></div>`);

  // ------------------------------------------------------------ 기본형의 한 줄: AI 가 고른 종목도 점수로 고른 종목도 같은 점수표의 점수와 순위를 보여 준다
  const AI_SEAT = "AI 추천", AI_WAIT = "AI 기다리기";            // collector/aipicks.py 의 SEAT, WAIT. 등급 자리에 적혀 온다
  const aiHeld = (port) => [...(port.sectors || []), ...((port.us || {}).sectors || [])].flatMap((d) => d.stocks || []).filter((x) => x.bucket === AI_SEAT);
  const byAI = (s) => /^AI/.test(scoreOf(s).grade_label || "");
  const aiTag = (s) => (byAI(s) ? `<i class="mk ${{ [AI_SEAT]: "ai", [AI_WAIT]: "val" }[scoreOf(s).grade_label] || "no"}">${esc(scoreOf(s).grade_label)}</i>` : "");
  // x: 담은 종목(비중·색). 없으면 아직 담지 않은 추천. p: AI 추천이면 조사한 내용
  function holdRow(x, p) {
    const { code, name, market } = x || p, isUS = market === "US", s = (isUS ? usStock(code) : krStock(code)) || {}, k = s.pick || {}, pl = s.plan || {}, t = s.thesis || {}, M = isUS ? usd : won;
    const port = DATA.meta.portfolio, pts = isNum(k.score) ? `${k.score.toFixed(0)}점` : "", rank = s._all ? `${n0(s._all)}위` : "";
    return `<details class="hold ${p ? "ai" : ""}" data-c="${esc(code)}" ${state.open.has(code) ? "open" : ""}><summary data-k="c${esc(code)}">
        <i class="dot" style="background:${x ? x.color : "#4a4f5b"}"></i>
        <span class="hn"><b>${esc(name)}</b><em>${flag(market)}${aiTag(s) || (p ? '<i class="mk ai">AI 추천</i>' : "")}${esc((x || s).sector || "")} · 시총 ${isUS ? bigUsd(s.mcap_usd) : eok(s.mcap_eok)}</em></span>
        <span class="hw"><span class="ps">${pts}</span><span>${rank}</span>${p ? `<span>${AI.CONV[p.conviction] || ""}</span>` : pickLine(k)}</span>
        <span class="hp"><b>${isUS ? usd(s.price) : n0(s.price)}</b><em>${sgn(s.change_pct, 2)}</em></span>
        ${x ? `<span class="hpct">${x.pct.toFixed(1)}%</span>` : '<span class="hpct wait">대기</span>'}
        ${p ? `<span class="hs1">${x ? esc(p.one_line) : p.off ? `<i>담지 않은 이유</i>${esc(p.off)}` : `<i>살 조건</i>${esc(p.entry)}`}</span>` : ""}</summary>
      <div class="hbody">
        <div class="hcols">${p ? `<div><div class="box-t">고른 이유</div><p>${esc(p.why)}</p><div class="box-t next">${p.action === "split" ? "사는 방법" : "살 조건"}</div><p>${esc(p.entry)}</p>${x ? `<p class="muted">${x.pct.toFixed(0)}%는 나머지까지 다 샀을 때의 비중입니다.</p>` : ""}</div>
          <div><div class="box-t">걱정</div><p>${esc(p.worry)}</p></div>`
        : `<div><div class="box-t">왜 담았나</div>${li((t.ideas || []).slice(0, 3), "뚜렷한 근거가 데이터상 부족합니다.")}</div>
          <div><div class="box-t">조심할 점</div>${li((t.risks || []).slice(0, 2), "데이터상 큰 신호 없음")}</div>`}
          <div><div class="box-t">${pts || "점수"}${rank ? ` · 점수표 ${rank}` : ""}</div>${pickBars(s.pick)}</div></div>
        <div class="hplan">${x ? `<span>1차 매수 <b>${M(pl.entry1)}</b></span><span>손절 <b class="down">${M(pl.stop)}</b></span>${goal(s, scoreOf(s), M)}` : ""}
          <span class="go">${k.ai || p ? `<a href="#/ai/${esc(k.ai ? k.ai.id : port.ai.id)}/${esc(code)}">보고서와 출처</a>` : ""}<a href="${stockLink(market, code)}">${p ? "차트와 재무" : "자세히 보기"} →</a></span></div>
      </div></details>`;
  }
  const reached = (sc) => isNum(sc.upside_pct) && sc.upside_pct <= 0;      // 10% 깎은 목표가보다 이미 비쌈
  const goal = (s, sc, M) => (reached(sc) ? "<span>목표가 <b>이미 닿음</b></span>" : `<span>목표가 <b class="up">${M(s.target)}</b> ${sgn(sc.upside_pct, 0)}</span>`);

  function portfolioTop() {
    const m = DATA.meta, port = m.portfolio || {}, alloc = port.allocation || [];
    if (!alloc.length) return "";
    const secs = [...(port.sectors || []), ...((port.us || {}).sectors || [])].filter((d) => !d.etf), etf = port.index_etf_pct || 0, uetf = (port.us || {}).index_etf_pct || 0;
    const P = [];
    secs.forEach((d, i) => d.stocks.forEach((x, j) => P.push({ ...x, sector: d.sector, market: d.market || "KR", color: lighten(SEC_PAL[i % SEC_PAL.length], j * Math.min(0.35, 0.65 / Math.max(1, d.stocks.length - 1))) })));
    const non = alloc.filter((a) => ["short_bond", "gov_bond", "cash"].includes(a.key)), nonTot = non.reduce((a, x) => a + x.pct, 0);
    const parts = P.map((x) => ({ key: "c" + x.code, label: x.name, value: x.pct, color: x.color, href: `#/${x.market === "US" ? "us" : "stock"}/${x.code}` }));
    if (etf > 0) parts.push({ key: "etf", label: "코스피200 ETF", value: etf, color: NONSTOCK.etf });
    if (uetf > 0) parts.push({ key: "uetf", label: "S&P500 ETF", value: uetf, color: NONSTOCK.us_etf });
    const stockKeys = parts.map((p) => p.key), eq = parts.reduce((a, p) => a + p.value, 0);
    parts.push({ key: "non", label: "채권·현금", value: nonTot, color: "#4a4f5b" });
    const ring = Viz.ring(parts, { size: 196, thick: 22, center: { value: eq.toFixed(0) + "%", label: "주식" }, bracket: { keys: stockKeys, color: "#3182f6" } });

    const at = (x) => ((x.market === "US" ? usStock(x.code) : krStock(x.code)) || {})._all || 1e9;
    P.sort((a, b) => b.pct - a.pct || at(a) - at(b));      // 비중이 같으면 점수표 순서
    const used = port.ai || { picks: [] }, wait = used.picks.filter((p) => !p.weight), nAI = P.filter((x) => ((x.market === "US" ? usStock(x.code) : krStock(x.code)) || {}).pick?.ai).length;
    const hold = P.map((x) => holdRow(x, x.bucket === AI_SEAT ? used.picks.find((p) => p.code === x.code) : null)).join("")
      + (wait.length ? `<div class="hgrp"><b>아직 담지 않은 AI 추천</b></div>${wait.map((p) => holdRow(null, p)).join("")}` : "");
    const lead = nAI ? `점수가 높은 순서로 담았습니다. 점수는 숫자로 잰 기본점수와 AI가 조사한 점수를 반반 섞은 것입니다. ${P.length}종목 중 ${nAI}종목은 AI가 조사했습니다.${used.id ? ` <a href="#/ai/${esc(used.id)}">AI 조사 내용 보기</a>` : ""}` : "점수표에서 점수가 높은 순서로 담았습니다.";

    return `<section class="home"><div class="home-h"><h1>기본형 포트폴리오</h1><span class="tmuted">${esc(String(m.generated_at || "").replace(" KST", ""))} 기준</span></div>
      <p class="home-sub">${lead}</p>
      ${port.concentration && (port.concentration.of_equity >= 50 || port.concentration.top_pct >= 25) ? `<div class="conc"><b>집중 투자 주의</b> ${port.concentration.of_equity >= 50 ? `주식의 ${port.concentration.of_equity}%가 ${esc(port.concentration.theme)}입니다. ` : ""}${port.concentration.top_pct >= 25 ? `${esc(port.concentration.top)} 한 종목이 전체의 ${port.concentration.top_pct.toFixed(0)}%입니다. ` : ""}${isNum(port.risk?.vol_pct_total) ? `예상 변동성은 연 ${port.risk.vol_pct_total.toFixed(0)}%입니다.` : ""}</div>` : ""}${AI.notice(port.ai)}
      <div class="home-g" data-ring>
        <div class="home-l">${ring}
          <div class="split">${port.us ? ((k) => `<div class="lrow"><i style="background:#3182f6"></i><span>국내 주식</span><b>${k("stocks", "etf")}%</b></div><div class="lrow"><i style="background:#8b7cf6"></i><span>해외 주식</span><b>${k("us_stocks", "us_etf")}%</b></div>`)((...ks) => alloc.filter((a) => ks.includes(a.key)).reduce((q, a) => q + a.pct, 0).toFixed(0)) : ""}
            <div class="lrow" data-k="non"><i style="background:#4a4f5b"></i><span>채권·현금</span><b>${nonTot.toFixed(0)}%</b></div>
            ${non.map((a) => `<div class="lsub"><span>${esc(a.label)}</span><b>${a.pct.toFixed(0)}%</b></div>`).join("")}</div></div>
        <div class="home-r">${hold}
          ${etf > 0 ? `<div class="hold etf" data-k="etf"><i class="dot" style="background:${NONSTOCK.etf}"></i><span class="hn"><b>코스피200 ETF</b><em>${port.rules.min_score}점이 넘는 종목이 모자라 남은 몫</em></span><span class="hpct">${etf.toFixed(1)}%</span></div>` : ""}
          ${uetf > 0 ? `<div class="hold etf" data-k="uetf"><i class="dot" style="background:${NONSTOCK.us_etf}"></i><span class="hn"><b>S&P500 ETF</b><em>${port.us.error ? "해외 자료를 못 받아 오늘은 지수로 대체" : "해외 몫에서 남은 부분"}</em></span><span class="hpct">${uetf.toFixed(1)}%</span></div>` : ""}
          ${!P.length ? '<p class="muted small">기준을 통과한 종목이 없어 주식 몫은 지수 ETF로 채웁니다.</p>' : ""}</div>
      </div></section>`;
  }

  function riskLine(port) {
    const r = port.risk || {};
    if (!isNum(r.vol_pct_total)) return "";
    return `<div class="riskline"><span class="tmuted">비중 산정</span> <b>${esc(r.method)}</b>
      <span class="rk">예상 변동성(연) <b>${r.vol_pct_total}%</b> <em>총자산 · 주식만 ${r.vol_pct_equity}%</em></span>
      ${isNum(r.div_ratio) ? `<span class="rk">분산 효과 <b>${r.div_ratio}배</b> <em>따로 들 때 변동성 합 ÷ 함께 들 때</em></span>` : ""}
      ${port.hold_bonus ? `<span class="rk">보유 유지 가산 <b>+${port.hold_bonus}점</b> <em>잦은 교체 억제</em></span>` : ""}</div>`;
  }

  // ------------------------------------------------------------ 점수표: 국내와 미국을 한 줄로 세우고 AI 의 의견을 함께 적는다
  const SHOW = 15, moreText = (on) => (on ? `${SHOW}위까지만 보기` : "50위까지 보기");
  function boardHtml(port) {
    const all = state.open.has("board50"), parts = byWeight((port.rules || {}).weights);
    const twin = Object.fromEntries([...(port.log || []), ...((port.us || {}).log || [])].filter((e) => e.status === "out" && /그룹/.test(e.why)).map((e) => [e.code, e.why]));
    const keep = ({ s }) => s.weight_pct > 0 || [AI_SEAT, AI_WAIT].includes(scoreOf(s).grade_label);
    const row = (x, i) => {
      const { s, market } = x, k = s.pick, ai = byAI(s);
      const why = [...cutLine(k), scoreOf(s).grade === "white" && ai ? scoreOf(s).why : twin[s.code]].filter(Boolean);
      return `<a class="brow${i >= SHOW && !keep(x) ? " xr" : ""}" href="${stockLink(market, s.code)}"><span class="un">${s._all}</span>
        <span class="hn"><b>${esc(s.name)}</b><em>${flag(market)}${aiTag(s)}${esc(s.sector)} · ${market === "US" ? bigUsd(s.mcap_usd) : eok(s.mcap_eok) + " 원"}</em><em class="bm">기본 ${k.base?.toFixed(0) ?? "-"} · AI ${k.ai ? k.ai.score.toFixed(0) : "조사 전"}</em>${why.length ? `<em class="bw">${esc(why.join(" · "))}</em>` : ""}</span>
        ${parts.map(([p]) => `<span class="bp bq ${k[p] >= 70 ? "pg" : k[p] <= 30 ? "pb" : ""}">${k[p]}</span>`).join("")}<span class="bp">${k.base?.toFixed(0) ?? "-"}</span><span class="bp">${k.ai ? k.ai.score.toFixed(0) : "-"}</span><b>${k.score.toFixed(0)}</b><span class="bh">${s.weight_pct > 0 ? s.weight_pct.toFixed(1) + "%" : "-"}</span></a>`;
    };
    return `<div class="board ${all ? "all" : ""}"><div class="brow cap"><span>순위</span><span>종목</span>${parts.map(([, l]) => `<span class="bp bq">${l}</span>`).join("")}<span class="bp">기본점수</span><span class="bp">AI 점수</span><span>점수</span><span>기본형</span></div>
        ${BOARD.map((x, i) => (i < 50 || keep(x) ? row(x, i) : "")).join("")}</div>
      <div class="morebar"><button class="chip" data-more>${moreText(all)}</button><a class="chip" href="#/rank">국내 전체</a><a class="chip" href="#/rank/us">미국 전체</a></div>
      <p class="tiny muted" style="margin:10px 2px 0">기본형 칸이 빈 종목은 점수가 더 높은 종목으로 자리가 찼거나, 이름 아래에 적은 이유로 담지 않은 것입니다. AI 점수가 빈 종목은 아직 조사하지 않아 ${DATA.meta.config.strategy.selection.ai?.blank ?? 50}점으로 셈했고, 이 표 위에서부터 차례로 조사합니다. <a href="#/ai?new">다음에 조사할 종목 보기</a></p>`;
  }

  function rulesHtml(port) {
    const R = port.rules || {}, U = (port.us || {}).rules || {}, K = R.minus || {}, us = (U.minus || {}).size, C = DATA.meta.config.strategy, P = C.ai_picks, M = C.selection.ai || { weight: 0, blank: 50 }, F = C.selection.flow, n = (m) => n0(BOARD.filter((x) => x.market === m).length);
    const steps = [
      ["1. 후보", `국내 시총 ${eok(DATA.meta.universe.filters.min_mcap_eok)} 원 이상 ${n("KR")}종목${U.pool_n ? `, 미국 시총 ${U.min_mcap_busd * 10}억 달러 이상 ${n("US")}종목` : ""}입니다.`],
      ["2. 기본점수", `${weightLine(R.weights)}. 숫자로만 계산합니다. 큰 회사끼리 세운 줄에서 어디쯤인지가 점수이고, 작은 회사는 그 줄에 끼워 넣어 잰 뒤 크기만큼 깎습니다.`],
      ["3. AI 점수", `AI가 실적 발표와 뉴스를 찾아 읽고 낸 결론을 점수로 바꿉니다. 조사하지 않은 종목은 ${M.blank}점으로 둡니다. 조사한 지 ${P.max_age_days}일이 지나도 ${M.blank}점으로 돌아갑니다.`],
      ["4. 점수", M.weight === 0.5 ? "기본점수와 AI 점수를 반반 섞습니다. 화면의 순위와 포트폴리오가 모두 이 점수 하나를 씁니다." : `기본점수에 AI 점수를 ${Math.round(M.weight * 100)}% 섞습니다.`],
      ["5. 담는 순서", `점수가 높은 순서로 ${R.core_size}종목까지 담습니다. ${R.min_score}점이 안 되면 담지 않고, 같은 그룹은 한 종목만 담습니다.${R.focus ? ` 점수가 ${R.focus.temperature}점 앞설 때마다 비중이 약 2.7배가 되고, ${R.focus.min_pct}%가 안 되는 몫은 담지 않습니다.` : ""} AI가 기다리기나 피하기로 했거나 조사하고 뺀 종목은 건너뜁니다.`],
      ["6. AI가 조사하는 순서", "아직 조사하지 않은 종목을 점수표 위에서부터 차례로 조사하고, 지난 추천도 다시 봅니다."],
    ];
    const B = P.base, rows = [
      K.size && ["작은 회사", `시총이 국내 ${eok(K.size.big)} 원${us ? `, 미국 ${us.big}억 달러` : ""}보다 작으면, 절반으로 작아질 때마다 기본점수에서 ${K.size.per}점을 깎습니다(최대 ${K.size.max}점). 다른 이유로는 깎지 않습니다`],
    ].filter(Boolean), ai = [
      ["AI의 결론", `추천은 확신이 높으면 ${B.high}, 보통 ${B.mid}, 낮으면 ${B.low}점. 사도 됨 ${B.buy}점, 기다리기와 추천에서 뺀 종목 ${B.wait}점, 피하기 ${B.avoid}점에서 시작합니다`],
      ["네 항목", `실적 전망 · 가격 부담 · 위험 · 앞으로의 일정을 1~5점으로 매깁니다. 3점이 보통이고 높을수록 좋은 쪽입니다. 1점 벗어날 때마다 ${P.part_step}점을 더하거나 뺍니다`],
      ["독립 검토", `독립 검토가 찬성하면 ${plus(P.review.support)}점, 반대하면 ${plus(P.review.oppose)}점`],
      ["근거의 질", `회사 발표와 공시로 확인된 것이 많으면 ${plus(P.evidence.good)}점, 확인되지 않은 것이 많으면 ${plus(P.evidence.weak)}점`],
    ];
    return `<ol class="steps4 six">${steps.map(([t, d]) => `<li><b>${t}</b><span>${esc(d)}</span></li>`).join("")}</ol>
      ${rows.length ? `<div class="memo-t" style="margin:22px 0 10px">기본점수에서 깎는 것</div><dl class="ai-dl wide">${rows.map(([t, d]) => `<dt>${t}</dt><dd>${esc(d)}</dd>`).join("")}</dl>` : ""}
      ${P.enabled ? `<div class="memo-t" style="margin:22px 0 10px">AI 점수를 매기는 법</div><dl class="ai-dl wide">${ai.map(([t, d]) => `<dt>${t}</dt><dd>${esc(d)}</dd>`).join("")}</dl>` : ""}
      <div class="memo-t" style="margin:22px 0 10px">기본점수의 항목마다 보는 것</div><dl class="ai-dl wide"><dt>성장</dt><dd>국내는 증권사 이익 전망과 최근 실적·수주, 미국은 최근 분기 매출과 다음 해 매출·이익 전망</dd><dt>주가 흐름</dt><dd>최근 한 달을 뺀 1년 수익률과 최근 석 달 수익률${F ? `(${Math.round(F.trend / (F.trend + F.low_vol) * 100)}%)` : ""}, 주가가 덜 흔들리는 정도${F ? `(${Math.round(F.low_vol / (F.trend + F.low_vol) * 100)}%)` : ""}</dd><dt>퀄리티</dt><dd>재무 점검표(대가 기준, F-스코어)와 자기자본이익률</dd><dt>가치</dt><dd>이익·자산·현금흐름에 비한 가격과 목표가까지 남은 폭</dd></dl>
      <p class="tiny muted" style="margin:16px 2px 0">자료가 없는 항목은 30점으로 봅니다. 국내와 미국은 각각 자기 시장의 큰 회사와 견준 점수라, 국내 80점과 미국 80점이 똑같은 뜻은 아닙니다. 기본점수에는 업황 전망이나 뉴스가 들어 있지 않고, AI 점수에만 들어 있습니다. AI 점수의 크기는 사람이 정한 것이라 과거 자료로 확인하지 못했습니다.</p>`;
  }

  // ------------------------------------------------------------ 해외 순위·상세
  const seg = (on) => `<div class="chips seg">${[["kr", "국내", "#/rank"], ["us", "해외", "#/rank/us"]].map(([k, l, go]) => `<button class="chip ${on === k ? "on" : ""}" data-go="${go}">${l}</button>`).join("")}</div>`;
  const bindSeg = () => $app.querySelectorAll("[data-go]").forEach((b) => b.addEventListener("click", () => { location.hash = b.dataset.go; }));
  const aiChip = () => (BOARD.some((x) => byAI(x.s)) ? `<div class="chips"><button class="chip ${state.ai ? "on" : ""}" id="aichip">AI가 조사한 종목</button></div>` : "");
  const bindAiChip = (draw) => $app.querySelector("#aichip")?.addEventListener("click", (e) => { state.ai = !state.ai; e.target.classList.toggle("on"); draw(); });
  function renderUsRank() {
    const L = (US && US.stocks) || [];
    $app.innerHTML = `<div class="sec-h"><h2>해외 순위</h2><span class="muted small" id="uc"></span></div>${seg("us")}
      <p class="small muted" style="margin:8px 2px 0">기본점수와 AI 점수를 반반 섞어 한 줄로 세웁니다. 아직 조사하지 않은 종목의 AI 점수는 가운데 값으로 둡니다. 가격은 달러입니다.</p>
      <div class="filters"><input id="uq" type="search" placeholder="종목명·티커·업종 검색">${aiChip()}</div>
      <div class="card" id="ul"></div><div class="morebar"><button class="chip" id="um">50개 더 보기</button></div>`;
    bindSeg();
    let q = "", n = 50;
    const draw = () => {
      const V = L.map((s, i) => ({ s, i: i + 1 })).filter(({ s }) => (!state.ai || byAI(s)) && (!q || [s.name, s.eng, s.code, s.sector, s.industry].join(" ").toLowerCase().includes(q)));
      document.getElementById("uc").textContent = L.length ? `${V.length}종목` : "";
      document.getElementById("ul").innerHTML = V.slice(0, n).map(({ s, i }) => `<a class="urow" href="#/us/${esc(s.code)}"><span class="un">${i}</span>
        <span class="hn"><b>${esc(s.name)}</b><em>${esc(s.code)} · ${esc(s.industry || s.sector)} · ${bigUsd(s.mcap_usd)}</em>${cutLine(s.pick).length ? `<em class="bw">${esc(cutLine(s.pick).join(" · "))}</em>` : ""}</span><span class="uw">${gradeBadge(s)}</span>
        <span class="hp"><b>${usd(s.price)}</b><em>${sgn(s.change_pct, 2)}</em></span><span class="us">${isNum(s.pick?.score) ? s.pick.score.toFixed(0) : "-"}점</span></a>`).join("")
        || `<p class="sec muted">${L.length ? "조건에 맞는 종목이 없습니다." : "해외 자료를 아직 받지 못했습니다."}</p>`;
      document.getElementById("um").style.display = V.length > n ? "" : "none";
    };
    draw();
    bindAiChip(() => { n = 50; draw(); });
    $app.querySelector("#uq").addEventListener("input", (e) => { q = e.target.value.trim().toLowerCase(); n = 50; draw(); });
    $app.querySelector("#um").addEventListener("click", () => { n += 50; draw(); });
  }
  const CUR = { USD: "달러", EUR: "유로", TWD: "대만달러", JPY: "엔", GBP: "파운드", CHF: "스위스프랑", CNY: "위안", CAD: "캐나다달러", DKK: "덴마크크로네", BRL: "헤알", INR: "루피" };
  const bigCur = (v) => (isNum(v) ? (Math.abs(v) >= 1e12 ? (v / 1e12).toFixed(2) + "조" : Math.round(v / 1e8).toLocaleString("ko-KR") + "억") : NA);
  function renderUs(code) {
    const s = usStock(code);
    if (!s) { $app.innerHTML = '<div class="card sec" style="margin-top:16px"><p class="muted">해외 자료에 없는 종목입니다.</p></div>'; return; }
    const hx = ((DATA.meta.hot || {}).rows || []).find((r) => r.code === s.code);
    const p = s.plan || {}, t = s.thesis || {}, kv = (k, v, x) => `<div><div class="k">${k}</div><div class="v">${v}</div>${x ? `<div class="x">${x}</div>` : ""}</div>`;
    const x = (v, d = 1) => (isNum(v) ? v.toFixed(d) + "배" : NA), pc = (v) => (isNum(v) ? v.toFixed(1) + "%" : NA), g = (v, d = 0) => (isNum(v) ? sgn(v * 100, d) : NA);
    $app.innerHTML = `<div class="sec-h" style="margin-top:16px"><h2>${esc(s.name)}</h2><span class="muted small">${esc(s.code)} · ${s.exchange === "NYSE" ? "뉴욕" : "나스닥"} · ${esc(s.industry || s.sector)}</span></div>
      <div class="card sec"><div class="uprice"><b>${usd(s.price)}</b> ${sgn(s.change_pct, 2)} <span class="muted small">약 ${toWon(s.price)} · 시총 ${bigUsd(s.mcap_usd)}</span></div>
        ${s.summary ? `<p class="small muted" style="margin:10px 0 0">${esc(s.summary)}</p>` : ""}
        <p class="small" style="margin:12px 0 0">${gradeBadge(s)} <b style="margin-left:4px">${isNum(s.pick?.score) ? s.pick.score.toFixed(0) + "점" : ""}</b>${s._all ? ` · 점수표 ${n0(s._all)}위` : ""}${s.weight_pct > 0 ? ` · 기본형 <b>${s.weight_pct.toFixed(1)}%</b>` : ""}${s.why ? `<span class="muted" style="display:block;margin-top:6px">${esc(s.why)}</span>` : ""}</p>
        ${AI.badgeFor(s.code)}
        ${hx ? `<p class="small" style="margin:10px 0 0">초고수익형에서는 <b>${hx.act === "buy" ? `지금 사는 종목(${hx.w}%)` : hx.act === "keep" ? "갖고 있으면 보유" : hx.act === "skip" ? "AI가 조사하고 담지 않는 종목" : "팔 종목"}</b>입니다(순위 ${hx.rank}위).${hx.act === "buy" && s.grade === "red" ? " 초고수익형은 값이 아니라 오르는 힘만 보기 때문에 기본형 등급과 다를 수 있습니다." : ""}</p>` : ""}
        <div class="ich" id="uch" style="margin-top:14px"></div><div class="tiny muted" id="uchl">최근 3개월 가격</div></div>
      <div class="card sec hcols"><div><div class="box-t">좋은 점</div>${li(t.ideas, "뚜렷한 근거가 데이터상 부족합니다.")}</div><div><div class="box-t">조심할 점</div>${li(t.risks, "")}</div>
        <div><div class="box-t">점수 ${isNum(s.pick?.score) ? s.pick.score.toFixed(0) + "점" : ""}</div>${pickBars(s.pick)}</div></div>
      <div id="ucond"></div>
      ${s.est_at ? `<div class="card sec"><div class="box-t">앞으로의 예상</div><div class="kv">${kv("내년 매출", g(s.fwd_rev_g))}${kv("내년 주당순이익", g(s.fwd_eps_g), isNum(s.fwd_eps_g) ? "" : "올해가 적자라 계산하지 않음")}
        ${kv("이익 추정치 변화", g(s.rev90, 1), "3개월 전보다")}${kv("내년 이익 기준 PER", x(s.fwd_per))}</div><p class="tiny muted">애널리스트 ${s.n_est ?? "-"}명의 평균 추정치입니다. 회계연도 기준이라 회사마다 '내년'의 시작 달이 다릅니다. 야후 파이낸스, ${esc(s.est_at)}.</p></div>` : ""}
      <div class="card sec"><div class="box-t">매매 계획</div>${s.grade === "red" || s.grade === "white" ? `<div class="banner" style="margin:0 0 12px">${gradeText(s)} · 기본형에서는 지금 새로 사지 않는 종목입니다.</div>` : ""}<div class="kv">${(p.entries || []).map((e, i) => kv(`${i + 1}차 매수 (${Math.round(e.ratio * 100)}%)`, usd(e.price))).join("")}
        ${kv("손절", `<span class="down">${usd(p.stop)}</span>`)}${reached(s) ? kv("목표가", "이미 닿음") : kv("절반 익절", `<span class="up">${usd(p.tp1)}</span>`) + kv("목표가", `<span class="up">${usd(p.tp2)}</span> ${sgn(s.upside_pct, 0)}`)}</div>
        <p class="tiny muted">목표가는 애널리스트 평균 ${usd(s.consensus)}에서 10%를 깎은 값입니다${s.cons_date ? ` (${esc(s.cons_date)} 기준)` : ""}.</p></div>
      <div class="card sec"><div class="box-t">숫자</div><div class="kv">${kv("PER", x(s.per))}${kv("PBR", x(s.pbr))}${kv("ROE", pc(s.roe))}${kv("영업이익률", pc(s.margin))}
        ${kv("최근 분기 매출", isNum(s.q_rev_g) ? sgn(s.q_rev_g * 100, 1) : NA, "1년 전보다")}${kv("최근 분기 이익", isNum(s.q_g) ? sgn(s.q_g * 100, 1) : NA, "1년 전보다")}${kv("잉여현금 수익률", isNum(s.fcfy) ? pc(s.fcfy * 100) : NA, "3년 평균 ÷ 시총")}${kv("부채비율", isNum(s.debt_ratio) ? Math.round(s.debt_ratio) + "%" : NA)}
        ${kv("F-스코어", s.fscore ? `${s.fscore[0]} / ${s.fscore[1]}` : NA)}${kv("대가 기준 충족", s.masters ? `${s.masters[0]} / ${s.masters[1]}` : NA)}${kv("12개월 수익률", sgn(s.ret_12m, 1))}${kv("변동성(연)", pc(s.vol_annual))}</div></div>
      <div id="ufin"></div>`;
    const el = document.getElementById("uch"), sp = s.spark || [];
    el.innerHTML = sp.length > 2 ? Viz.sparkline(sp, 320, 80) : "";
    loadUsDetail(s).then((d) => {
      if (!d || !document.body.contains(el)) return;
      document.getElementById("ucond").innerHTML = condHtml(d.process);
      const C = d.chart || [];
      if (C.length > 60) {
        const ma = (i, n) => (i >= n - 1 ? C.slice(i - n + 1, i + 1).reduce((a, r) => a + r[4], 0) / n : null);
        Viz.indexChart(el, C.map((r, i) => [r[0], r[4], ma(i, 60), ma(i, 200)]), { height: window.innerWidth < 720 ? 150 : 190, labels: ["60일선", "200일선"] });
        document.getElementById("uchl").innerHTML = '최근 1년 가격 · <span style="color:#ffc342">60일선</span> · <span style="color:#a78bfa">200일선</span>';
      }
      const F = (d.fin || []).slice(-5), src = d.fin_src === "SEC" ? "SEC 공시" : "야후 파이낸스";
      document.getElementById("ufin").innerHTML = `${F.length ? `<div class="card sec"><div class="box-t">해마다 얼마나 벌었나 <span class="muted tiny">${src} · 단위 ${CUR[d.fin_cur] || esc(d.fin_cur || "")}</span></div>
        <div class="tblwrap"><table class="mini"><thead><tr><th></th>${F.map((r) => `<th>${r.year}</th>`).join("")}</tr></thead><tbody>
        ${[["매출", (r) => r.revenue], ["영업이익", (r) => r.op], ["순이익", (r) => r.ni_parent], ["잉여현금흐름", (r) => (isNum(r.ocf) && isNum(r.capex) ? r.ocf - r.capex : null)]].map(([l, f]) => `<tr><td>${l}</td>${F.map((r) => `<td class="${f(r) < 0 ? "down" : ""}">${bigCur(f(r))}</td>`).join("")}</tr>`).join("")}</tbody></table></div></div>` : ""}
        ${d.masters || d.fscore ? `<details class="card sec ufold"><summary class="box-t">투자 대가 점검표 자세히 보기</summary>${mastersHtml(d, { src: `${src} ${d.masters ? d.masters.years.join("~") : ""}` })}</details>` : ""}`;
    });
  }
  const usDetail = {};
  async function loadUsDetail(s) {
    if (!(s.code in usDetail)) usDetail[s.code] = await getJ(`data/us/${s.code.toUpperCase().replace(/[ ./]+/g, "-")}.json`);
    return usDetail[s.code];
  }

  function macroHtml(m) {
    const mc = m.macro || {}, c = m.cash || {}, mk = m.market || {}, cm = (DATA.meta.config.cash || {}).macro || {};
    const item = (k, lab, warnAt) => {
      const x = mc[k] || {};
      if (!isNum(x.value)) return `<div class="mg"><div class="mgh"><span>${lab}</span><b class="na">N/A</b></div></div>`;
      const ch = isNum(x.chg_1m) ? `<span class="${x.chg_1m > 0 ? "up" : x.chg_1m < 0 ? "down" : ""}">${x.chg_1m > 0 ? "+" : ""}${x.chg_1m.toFixed(2)}%p</span>` : "";
      const hot = isNum(warnAt) && x.value >= warnAt;
      return `<div class="mg ${hot ? "hot" : ""}"><div class="mgh"><span>${lab}</span><b>${x.value.toFixed(2)}%</b>${ch}</div>
        ${Viz.rangeBar(x.low_1y, x.high_1y, x.value, { loLabel: "1년 저 " + (x.low_1y ?? 0).toFixed(2), hiLabel: "고 " + (x.high_1y ?? 0).toFixed(2), cls: hot ? "hot" : "",
          marks: isNum(warnAt) ? [{ v: warnAt, color: "#ff6b6b", label: "경고선 " + warnAt + "%" }] : [] })}</div>`;
    };
    const steps = (c.steps || []).map((s) => `<span class="stp" data-tip="${esc(s.label)}">${esc(s.label.split(":")[0].split("(")[0].trim())} <b class="${s.adj > 0 ? "up" : s.adj < 0 ? "down" : ""}">${s.adj > 0 ? "+" : ""}${s.adj}</b></span>`).join("");
    return `<div class="mhead"><span class="mt">불안요소 체크</span><span class="tmuted">${c.fixed ? `시장 신호대로라면 ${c.signal_pct}%` : "현금 비중 계산"}</span><div class="steps">${steps}<span class="stp eq">= <b>${c.cash_pct}%</b></span></div></div>
      <div class="mgrid">${item("hy_spread", "하이일드 스프레드", cm.hy_spread_high)}${item("us10y", "미국 10년물", cm.us10y_high)}${item("kr10y", "한국 10년물(월)")}
        <div class="mg"><div class="mgh"><span>코스피 12개월</span><b class="${(mk.ret_12m || 0) >= 0 ? "up" : "down"}">${isNum(mk.ret_12m) ? (mk.ret_12m > 0 ? "+" : "") + mk.ret_12m.toFixed(1) + "%" : "N/A"}</b></div>
          <div class="tmuted" style="font-size:12px;margin-top:8px">${isNum(mk.ret_12m) && mk.ret_12m < 0 ? "절대모멘텀 음수 → 현금 확대 신호" : "절대모멘텀 양수"}</div></div></div>`;
  }

  // ------------------------------------------------------------ 메인
  const MCAP = [["", "시총 전체"], ["10000-1e12", "시총 1조 이상"], ["50000-1e12", "5조 이상"], ["10000-50000", "1조~5조"], ["3000-10000", "3천억~1조"], ["0-3000", "3천억 미만"]];
  const COLS = [["rank", "순위", "l"], ["name", "종목", "l"], ["grade", "등급", "l"], ["total", "점수"], ["price", "현재가"], ["ret_3m", "3개월"],
    ["upside", "업사이드"], ["per", "PER"], ["pbr", "PBR"], ["mcap", "시총"]];
  const gOrder = { green: 0, yellow: 1, white: 2, red: 3 };
  const sortVal = {
    rank: (s) => s.rank, name: (s) => s.name, grade: (s) => gOrder[s.score.grade] * 1000 - (s.score.total ?? 0),
    total: (s) => s.score.total, price: (s) => s.price, upside: (s) => s.score.upside_pct, per: (s) => s.per,
    pbr: (s) => s.pbr, fwd_per: (s) => s.fwd_per, mcap: (s) => s.mcap_eok, reason: (s) => s.score.reason, ret_3m: (s) => s.ret_3m,
  };

  function filtered() {
    let L = DATA.stocks.slice();
    if (state.sector) L = L.filter((s) => s.sector === state.sector);
    if (state.market) L = L.filter((s) => s.market === state.market);
    if (state.club) L = L.filter((s) => s.club);
    if (state.ai) L = L.filter(byAI);
    if (state.grades.size) L = L.filter((s) => state.grades.has(s.score.grade));
    if (state.mcap) {
      const [a, b] = state.mcap.split("-").map(Number);
      L = L.filter((s) => isNum(s.mcap_eok) && s.mcap_eok >= a && s.mcap_eok < b);
    }
    if (state.q) {
      const q = state.q.toLowerCase();
      L = L.filter((s) => (s.name + s.code + s.sector).toLowerCase().includes(q));
    }
    const f = sortVal[state.sort];
    L.sort((x, y) => {
      const a = f(x), b = f(y);
      const an = a === null || a === undefined, bn = b === null || b === undefined;
      if (an && bn) return x.rank - y.rank;
      if (an) return 1;
      if (bn) return -1;
      return (typeof a === "string" ? a.localeCompare(b, "ko") : a - b) * state.dir;
    });
    return L;
  }

  const weightLine = (W) => { const t = Object.values(W || {}).reduce((a, x) => a + x, 0) || 1; return byWeight(W).map(([k, l]) => `${l} ${Math.round((W[k] || 0) / t * 100)}`).join(" · "); };
  function renderRank() {
    const SEL = DATA.meta.config.strategy.selection;
    const sectors = [...new Set(DATA.stocks.map((s) => s.sector))].sort((a, b) => a.localeCompare(b, "ko"));
    const clubN = DATA.stocks.filter((s) => s.club).length;
    $app.innerHTML = `
      <div class="sec-h" id="all"><h2>국내 순위</h2><span class="muted small" id="count"></span></div>${seg("kr")}
      <p class="small muted" style="margin:8px 2px 0">기본점수(${weightLine(SEL.weights)})와 AI 점수를 반반 섞어 한 줄로 세웁니다. 아직 조사하지 않은 종목의 AI 점수는 가운데 값으로 둡니다.</p>
      <div class="filters">
        <input id="q" type="search" placeholder="종목명·코드·업종 검색" value="${esc(state.q)}">
        <select id="sector"><option value="">업종 전체</option>${sectors.map((s) => `<option ${s === state.sector ? "selected" : ""}>${esc(s)}</option>`).join("")}</select>
        <select id="market"><option value="">시장 전체</option>${["코스피", "코스닥"].map((m) => `<option ${m === state.market ? "selected" : ""}>${m}</option>`).join("")}</select>
        <select id="mcap">${MCAP.map(([v, l]) => `<option value="${v}" ${v === state.mcap ? "selected" : ""}>${l}</option>`).join("")}</select>
        <div class="chips">${["green", "yellow", "white", "red"].map((g) => `<button class="chip ${state.grades.has(g) ? "on" : ""}" data-g="${g}">${GRADE[g]}</button>`).join("")}
          ${clubN ? `<button class="chip ${state.club ? "on" : ""}" id="clubchip">모임 발표 ${clubN}</button>` : ""}</div>${aiChip()}
      </div>
      <div class="card"><div class="tbl-wrap"><table class="rank"><thead><tr>
        ${COLS.map(([k, l, a]) => `<th class="${a || ""}" data-k="${k}">${l} <span class="arr">${state.sort === k ? (state.dir > 0 ? "▲" : "▼") : ""}</span></th>`).join("")}
      </tr></thead><tbody id="tb"></tbody></table></div><div class="mlist" id="ml"></div></div>
      <div class="morebar"><button class="chip" id="showmore">50개 더 보기</button></div>
      <p class="tiny muted">업사이드는 증권사 평균 목표가에서 10%를 깎은 값까지 남은 폭입니다(지주사는 20% 더 깎음). 증권사 목표가가 없으면 예상 이익에 업종 평균 PER을 곱해 어림합니다.</p>`;
    $app.querySelectorAll(".pick").forEach((el) => el.addEventListener("click", (e) => {
      if (e.target.closest("a")) return;
      location.hash = `#/stock/${el.dataset.code}`;
    }));
    bindSeg();
    const draw = () => {
      const L = filtered();
      const V = L.slice(0, state.shown);
      document.getElementById("count").textContent = `${L.length}종목 중 ${V.length}개 표시`;
      document.getElementById("tb").innerHTML = V.map((s, i) => rowHtml(s, i + 1)).join("") || `<tr><td colspan="12" class="l muted">조건에 맞는 종목이 없습니다.</td></tr>`;
      document.getElementById("ml").innerHTML = V.map((s, i) => cardHtml(s, i + 1)).join("") || `<p class="sec muted">조건에 맞는 종목이 없습니다.</p>`;
      document.getElementById("showmore").style.display = L.length > V.length ? "" : "none";
    };
    const reset = () => { state.shown = 30; draw(); };
    draw();
    bindAiChip(reset);
    $app.addEventListener("redraw", () => { if (document.getElementById("tb")) draw(); });
    $app.querySelector("#q").addEventListener("input", (e) => { state.q = e.target.value.trim(); reset(); });
    $app.querySelector("#sector").addEventListener("change", (e) => { state.sector = e.target.value; reset(); });
    $app.querySelector("#market").addEventListener("change", (e) => { state.market = e.target.value; reset(); });
    $app.querySelector("#mcap").addEventListener("change", (e) => { state.mcap = e.target.value; reset(); });
    $app.querySelector("#clubchip")?.addEventListener("click", (e) => { state.club = !state.club; e.target.classList.toggle("on"); reset(); });
    $app.querySelector("#showmore").addEventListener("click", () => { state.shown += 50; draw(); });
    $app.querySelectorAll(".chip[data-g]").forEach((b) => b.addEventListener("click", () => {
      const g = b.dataset.g; state.grades.has(g) ? state.grades.delete(g) : state.grades.add(g);
      b.classList.toggle("on"); reset();
    }));
    $app.querySelectorAll("th").forEach((th) => th.addEventListener("click", () => {
      const k = th.dataset.k;
      if (state.sort === k) state.dir *= -1;
      else { state.sort = k; state.dir = ["total", "upside", "mcap"].includes(k) ? -1 : 1; }
      const y = window.scrollY; renderRank(); window.scrollTo(0, y);
    }));
    $app.querySelector("#tb").addEventListener("click", (e) => {
      const tr = e.target.closest("tr[data-code]"); if (tr) location.hash = `#/stock/${tr.dataset.code}`;
    });
    if (state.jumpAll) { state.jumpAll = false; document.getElementById("all").scrollIntoView(); }
  }

  function rowHtml(s, n) {
    const sc = s.score;
    return `<tr data-code="${esc(s.code)}">
      <td class="l rk ${n <= 3 ? "rk1" : ""}">${n}</td>
      <td class="l nm">${esc(s.name)} ${clubTag(s)}<small>${esc(s.code)} · ${esc(s.sector)}</small>${cutLine(s.pick).map((t) => `<small class="bw">${esc(t)}</small>`).join("")}</td>
      <td class="l">${gradeBadge(s)}</td>
      <td><span class="score"><b>${isNum(sc.total) ? sc.total.toFixed(0) : "N/A"}</b>${bar(sc.total)}</span></td>
      <td>${won(s.price)}<div class="tiny">${sgn(s.change_pct, 2)}</div></td>
      <td class="sp">${Viz.sparkline(s.spark, 72, 24)}<div class="tiny">${sgn(s.ret_3m, 0)}</div></td>
      <td>${sgn(sc.upside_pct, 0)}</td>
      <td>${perf(s.per)}</td><td>${x1(s.pbr, "")}</td><td>${eok(s.mcap_eok)}</td></tr>`;
  }

  function cardHtml(s, n) {
    const sc = s.score;
    return `<a class="mcard" href="#/stock/${esc(s.code)}">
      <div class="mrow"><div class="mname"><span class="rk ${n <= 3 ? "rk1" : ""}">${n}</span>
          <div><b>${esc(s.name)}</b><span class="tiny">${esc(s.sector)} · ${esc(s.code)}</span></div></div>
        <div class="mprice">${Viz.sparkline(s.spark, 56, 22, { area: false })}<div><b>${won(s.price)}</b><span class="tiny">${sgn(s.change_pct, 2)}</span></div></div></div>
      <div class="mstats">${gradeBadge(s)}${clubTag(s)}<span>점수 <b>${isNum(sc.total) ? sc.total.toFixed(0) : "N/A"}</b></span>
        <span>업사이드 ${sgn(sc.upside_pct, 0)}</span><span>시총 <b>${eok(s.mcap_eok)}</b></span></div>${cutLine(s.pick).length ? `<div class="tiny bw">${esc(cutLine(s.pick).join(" · "))}</div>` : ""}</a>`;
  }

  // ------------------------------------------------------------ 상세
  async function renderStock(code) {
    $app.innerHTML = `<p class="loading">불러오는 중…</p>`;
    let s;
    try { s = await detail(code); } catch (e) {
      $app.innerHTML = `<p class="loading">종목 데이터를 찾을 수 없습니다. <a href="#/rank">순위로</a></p>`; return;
    }
    const sc = s.score, c = sc.components, est = s.est || {}, pl = s.plan, t = s.thesis || {};
    const yr = est.year, all = (krStock(s.code) || {})._all;
    const W = DATA.meta.config.strategy.selection.weights;
    const dart = s.dart || {}, dil = dart.dilution, fin = dart.financials || {};
    const yrow = (label, key, unit) => {
      const cell = (o) => (o && isNum(o[key]) ? (unit === "won" ? n0(o[key]) : eok(o[key])) : NA);
      return `<tr><td>${label}</td><td>${cell(est.prev)}</td><td>${cell(est.cur)}</td>
        <td>${sgn(est[key + "_g_cur"], 0)}</td><td>${cell(est.next)}</td><td>${sgn(est[key + "_g_next"], 0)}</td></tr>`;
    };
    const tag = (o) => (o && Object.keys(o).length ? (o.estimate ? '<span class="pill">E</span>' : '<span class="pill">확정</span>') : "");
    const sh = s.sheet || {};

    $app.innerHTML = `
      <a class="back" href="#/rank">← 국내 순위</a>
      <div class="card">
        <div class="dhead">
          <div><h1>${esc(s.name)} ${clubTag(s)}</h1>
            <div class="meta">${esc(s.code)} · ${esc(s.market || "")} · ${esc(s.sector)} · 국내 ${n0(DATA.stocks.length)}종목 중 ${s.rank}위${all ? ` · 미국까지 합친 점수표 ${n0(all)}위` : ""}</div></div>
          <div class="dprice"><div class="p">${won(s.price)}</div>
            <div>${sgn(s.change_pct, 2)} <span class="tiny muted">${esc(String(s.price_time || "").replace("T", " ").slice(0, 16))}</span></div>
            <div id="dlive" class="dlive">${(() => { const q = LIVE.data && genTime() && new Date(LIVE.data.at) > genTime() && LIVE.data.q[s.code]; return q ? `<b>${won(q[0])}</b> ${sgn(q[1], 2)} <span class="tiny muted">장중</span>` : ""; })()}</div></div>
        </div>
        <div class="verdict">${gradeBadge(s)}<span class="tot">${isNum(sc.total) ? sc.total.toFixed(0) : "N/A"}점</span>${s.weight_pct > 0 ? `<span class="ac ok">기본형 ${s.weight_pct.toFixed(1)}%</span>` : ""}<span class="why">${esc(sc.reason)}</span></div>
        <div style="padding:0 24px 22px;margin-top:-10px">${AI.badgeFor(s.code)}</div>
      </div>
      ${priceMapHtml(s)}
      ${condHtml(s.process)}

      <div class="boxes big">
        <section class="box"><div class="box-t">🏢 어떤 회사?</div>
          <div class="chips-s"><span class="tag">${esc(s.sector)}</span><span class="tag">${esc(s.market || "")}</span><span class="tag">시총 ${eok(s.mcap_eok)}</span></div>
          ${s.summary && s.summary.length ? `<ul class="blist">${s.summary.map((x) => `<li>${esc(x)}</li>`).join("")}</ul>` : '<p class="muted small">회사 소개 정보 없음</p>'}</section>
        <section class="box good"><div class="box-t">💡 왜 사야 하나 <span class="muted tiny">투자아이디어</span></div>${li(t.ideas, "뚜렷한 매수 근거가 데이터상 부족합니다.")}</section>
        <section class="box bad"><div class="box-t">⚠️ 리스크 <span class="muted tiny">Risk</span></div>${li(t.risks, "데이터상 큰 리스크 신호 없음 (공시·뉴스는 직접 확인)")}</section>
        <section class="box"><div class="box-t">🎯 목표가 근거</div>
          <div class="tp"><div><span class="k">${esc(tlabel(s.target_source))}</span><b>${won(s.target)}</b><span>${sgn(sc.upside_pct, 1)}</span></div></div>
          ${li(t.target_basis, "목표가 산출 불가")}</section>
        <section class="box"><div class="box-t">🔍 체크포인트 <span class="muted tiny">주가희석요소 · 경영진</span></div>${li(t.checks, "")}
          ${s.orders?.items?.length ? `<div class="memo-t" style="margin-top:10px">최근 수주 공시 (단일판매·공급계약)</div><table class="mini"><thead><tr><th>공시일</th><th>매출 대비</th><th>계약금액</th></tr></thead><tbody>
            ${s.orders.items.map((o) => `<tr><td><a href="https://dart.fss.or.kr/dsaf001/main.do?rcpNo=${esc(o.rcept_no)}" target="_blank" rel="noopener">${esc(o.date)}</a></td><td>${p1(o.pct_of_sales)}</td><td>${isNum(o.amount_won) ? eok(o.amount_won / 1e8) : NA}</td></tr>`).join("")}</tbody></table>` : ""}
          ${dil?.events?.length ? `<table class="mini" style="margin-top:8px"><thead><tr><th>공시일</th><th>종류</th><th>주식총수 대비</th></tr></thead><tbody>
            ${dil.events.slice(0, 6).map((e) => `<tr><td><a href="https://dart.fss.or.kr/dsaf001/main.do?rcpNo=${esc(e.rcept_no)}" target="_blank" rel="noopener">${esc(e.date)}</a></td><td>${esc(e.type)}</td><td>${p1(e.pct_of_shares)}</td></tr>`).join("")}</tbody></table>` : ""}</section>
        <section class="box"><div class="box-t">📊 점수 구성 <span class="muted tiny">시총 1조 이상 종목과 비교한 순위 점수</span></div>
          <div class="scoreviz"><div class="gwrap">${Viz.gauge(sc.total, 150, { green: "#2fca73", yellow: "#ffc342", white: "#9aa1ad", red: "#ff6b6b" }[sc.grade])}</div>
            <div><div class="pbars">${byWeight(W).map(([k, l]) => `<div><span>${l} <em>×${W[k]}</em></span><i><u style="width:${s.pick?.[k] ?? 0}%;background:${barCol(s.pick?.[k])}"></u></i><b>${s.pick?.[k] ?? "-"}</b></div>`).join("")}</div>${cuts(s.pick)}${s.pick ? mixHtml(s.pick) : ""}</div></div>
          <div class="tiny muted" style="margin-top:8px">100이면 가장 좋은 쪽입니다. 성장에는 이익 전망(${isNum(c.growth?.score) ? c.growth.score.toFixed(0) : "자료 없음"})과 최근 실적·수주(${isNum(c.alpha?.score) ? c.alpha.score.toFixed(0) : "자료 없음"})가 들어갑니다. 자료가 없는 항목은 30점으로 봅니다.</div></section>
      </div>

      <div class="card sec" style="margin-top:12px"><h2>주요 지표</h2>
        <div class="kv">
          <div><div class="k">PER (Trailing)</div><div class="v">${perf(s.per)}</div><div class="x">업종 ${x1(s.bench?.per)} · ${esc(s.bench?.per_src || "")}</div></div>
          <div><div class="k">PBR</div><div class="v">${x1(s.pbr, "배")}</div><div class="x">업종 ${x1(s.bench?.pbr)} · ${esc(s.bench?.pbr_src || "")}</div></div>
          <div><div class="k">Forward PER</div><div class="v">${perf(s.fwd_per)}</div><div class="x">${esc(s.fwd_basis || "")}</div></div>
          <div><div class="k">ROE</div><div class="v">${p1(s.roe)}</div><div class="x">최근 연간</div></div>
          <div><div class="k">배당수익률</div><div class="v">${p1(s.div_yield)}</div></div>
          <div><div class="k">52주 고가 / 저가</div><div class="v">${n0(s.high52)} / ${n0(s.low52)}</div><div class="x">범위 내 위치 ${isNum(s.range_pos) ? (s.range_pos * 100).toFixed(0) + "%" : "N/A"}</div></div>
          <div><div class="k">수익률 1M · 3M</div><div class="v small">${sgn(s.ret_1m)} · ${sgn(s.ret_3m)}</div><div class="x">6M ${sgn(s.ret_6m)} · 12M ${sgn(s.ret_12m)}</div></div>
          <div><div class="k">부채비율</div><div class="v">${p1(s.debt_ratio)}</div><div class="x">${esc(s.debt_basis || "")}${s.is_financial ? " · 금융업은 감점 제외" : ""}</div></div>
          <div><div class="k">변동성(60일)</div><div class="v">${p1(s.vol_annual)}</div></div>
          <div><div class="k">컨센서스 변화</div><div class="v">${sgn(s.revision_pct)}</div><div class="x">${esc(s.revision_basis || "과거 스냅샷 누적 중")}</div></div>
          <div><div class="k">최대주주 지분</div><div class="v">${p1(dart.holder?.pct)}</div><div class="x">${esc(dart.holder?.basis || (dart.enabled ? "상위 종목만 조회" : ""))}</div></div>
          <div><div class="k">컨센서스 목표가</div><div class="v">${won(s.target_cons)}</div><div class="x">${s.target_cons ? esc(s.cons_date || "") : "커버리지 없음"}</div></div>
        </div>
      </div>

      ${s.masters || s.fscore ? `<details class="card sec ufold" style="margin-top:12px"><summary class="box-t">투자 대가 점검표 자세히 보기</summary>${s.gate ? `<p class="small muted" style="margin:10px 0 0">재무에서 걸리는 점: ${esc(s.gate)}. 점수의 퀄리티 항목에만 반영합니다.</p>` : ""}${mastersHtml(s, { src: `DART 사업보고서 ${s.masters ? s.masters.years.join("~") : ""}` })}</details>` : ""}
      <div class="card sec" style="margin-top:12px"><h2>52주 차트 <span class="muted">일봉 · 상승 빨강 / 하락 파랑</span></h2>
        <div class="chart-box" id="chart"></div>
        <div class="legend"><span><i style="border-color:#2fca73;border-top-style:dashed"></i>목표가</span><span><i style="border-color:#d1d6db"></i>분할매수가</span>
          <span><i style="border-color:#8fb8ff;border-top-style:dashed"></i>손절가</span><span><i style="border-color:#6b7280;border-top-style:dotted"></i>52주 고·저</span></div>
      </div>

      ${sensHtml(s)}
      ${quarterHtml(s)}
      <div class="card sec" style="margin-top:12px"><h2>실적 · 컨센서스 <span class="muted">억원, EPS 원 · 네이버 증권</span></h2>
        <table class="mini"><thead><tr><th></th><th>${yr - 1} ${tag(est.prev)}</th><th>${yr} ${tag(est.cur)}</th><th>성장률</th><th>${yr + 1} ${tag(est.next)}</th><th>성장률</th></tr></thead>
          <tbody>${yrow("매출액", "revenue")}${yrow("영업이익", "op_income")}${yrow("EPS", "eps", "won")}</tbody></table>
        ${fin.annual ? `<p class="tiny muted" style="margin:8px 0 0">DART 확정 (${fin.annual.year} 사업보고서, ${esc(fin.annual.fs)}): 매출 ${eok(fin.annual.revenue)} · 영업이익 ${eok(fin.annual.op_income)} · 순이익 ${eok(fin.annual.net_income)}</p>` : ""}
      </div>

      <div class="card sec" style="margin-top:12px"><h2>매매 전략 <span class="muted">포트폴리오 비중 ${(s.weight_pct || 0).toFixed(1)}%</span></h2>
        ${pl ? planHtml(s, pl) : '<p class="muted">시세 데이터가 없어 전략을 산출하지 못했습니다.</p>'}
      </div>

      ${s.club ? `<div class="card sec" style="margin-top:12px"><h2>모임 발표 기록</h2>
        <table class="mini"><thead><tr><th>발표일</th><th>발표자</th><th>발표일 주가</th><th>목표가</th><th>이후 수익률</th></tr></thead><tbody>
          ${(s.pitches || []).map((p) => `<tr><td>${esc(p.date || "N/A")}</td><td>${esc(p.presenter || "N/A")}</td><td>${won(p.price_at_pitch)}</td>
            <td>${p.target ? won(p.target) : esc(p.target_raw || "N/A")}</td><td>${sgn(p.return_since, 1)}</td></tr>`).join("")}</tbody></table>
        <div class="grid2" style="margin-top:12px">
          <div><div class="memo-t">투자아이디어</div><pre class="memo">${esc(sh.idea || "—")}</pre>
            <div class="memo-t">목표가 근거</div><pre class="memo">${esc(sh.basis || "—")}</pre></div>
          <div><div class="memo-t">Risk</div><pre class="memo">${esc(sh.risk || "—")}</pre>
            <div class="memo-t">비고 · 희석요소 및 경영진 Check</div><pre class="memo">${esc(sh.note || "—")}</pre></div>
        </div></div>` : ""}
      ${s.errors?.length ? `<p class="errs">수집 실패 항목: ${esc(s.errors.join(" / "))}</p>` : ""}`;
    if (s.chart) drawChart(document.getElementById("chart"), s.chart, s);
    else document.getElementById("chart").innerHTML = `<p class="muted small">차트 데이터 N/A</p>`;
  }

  function priceMapHtml(s) {
    const pl = s.plan || {}, ent = pl.entries || [];
    const pts = [
      { v: s.low52, label: "52주 저가", color: "#6b7280" }, { v: pl.stop, label: "손절가", color: "#8fb8ff" },
      ...ent.map((e) => ({ v: e.price, label: `${e.step}차 매수`, color: "#d1d6db" })),
      { v: s.price, label: "현재가", color: "#ffffff", main: true }, { v: s.intrinsic, label: "내재가치", color: "#a78bfa" },
      { v: s.target, label: "목표가", color: "#2fca73" }, { v: s.target_cons, label: "컨센서스", color: "#5fdc97" },
      { v: s.high52, label: "52주 고가", color: "#6b7280" }].filter((p) => isNum(p.v));
    if (pts.length < 3) return "";
    const lo = Math.min(...pts.map((p) => p.v)) * 0.97, hi = Math.max(...pts.map((p) => p.v)) * 1.03;
    const X = (v) => ((v - lo) / (hi - lo)) * 100;
    const up = s.score.upside_pct;
    return `<div class="card sec" style="margin-top:12px"><h2>🎯 가격 지도 <span class="muted">현재가 → 목표가까지 ${sgn(up, 1)} · 손절까지 ${sgn(isNum(pl.stop) ? (pl.stop / s.price - 1) * 100 : null, 1)}</span></h2>
      <div class="pmap"><div class="pline"></div>
        ${isNum(s.target) ? `<div class="pzone up" style="left:${X(Math.min(s.price, s.target))}%;width:${Math.abs(X(s.target) - X(s.price))}%"></div>` : ""}
        ${isNum(pl.stop) ? `<div class="pzone dn" style="left:${X(pl.stop)}%;width:${X(s.price) - X(pl.stop)}%"></div>` : ""}
        ${(() => {
          // 라벨 겹침 방지: 위·아래 여러 줄 중 빈 자리에 배치
          const lanes = { hi: [-1e9, -1e9, -1e9], lo: [-1e9, -1e9, -1e9] }, gap = window.innerWidth < 720 ? 22 : 11;
          return pts.slice().sort((a, b) => a.v - b.v).map((p) => {
            const x = X(p.v);
            let side = null, row = 0;
            outer: for (const r of [0, 1, 2]) for (const sd of p.main ? ["lo", "hi"] : ["hi", "lo"]) if (x - lanes[sd][r] >= gap) { side = sd; row = r; break outer; }
            if (!side) {  // 빈 자리가 없으면 가장 덜 겹치는 줄
              let best = 1e9;
              for (const r of [0, 1, 2]) for (const sd of ["hi", "lo"]) if (lanes[sd][r] < best) { best = lanes[sd][r]; side = sd; row = r; }
            }
            lanes[side][row] = x;
            return `<div class="pp ${p.main ? "main" : ""} ${side}" style="left:${x}%;--row:${row}" data-tip="${p.label} ${Math.round(p.v).toLocaleString("ko-KR")}원 (${p.v >= s.price ? "+" : ""}${((p.v / s.price - 1) * 100).toFixed(1)}%)">
              <i style="background:${p.color}"></i><span>${p.label}<b>${Math.round(p.v).toLocaleString("ko-KR")}</b></span></div>`;
          }).join("");
        })()}
      </div></div>`;
  }

  function sensHtml(s) {
    const t = s.sensitivity;
    if (!t) return "";
    const cell = (u) => {
      const a = Math.min(1, Math.abs(u) / 80);
      const bg = u >= 0 ? `rgba(240,68,82,${0.1 + a * 0.45})` : `rgba(49,130,246,${0.1 + a * 0.45})`;
      return `style="background:${bg}"`;
    };
    return `<div class="card sec" style="margin-top:12px"><h2>📐 밸류에이션 민감도 <span class="muted">목표가 = ${esc(t.basis || "예상")} EPS × (1 − 감익) × PER · 현재가 ${won(t.price)}</span></h2>
      <table class="mini sens"><thead><tr><th>EPS 감익 \\ PER</th>${t.pers.map((p) => `<th>${p.toFixed(1)}배</th>`).join("")}</tr></thead><tbody>
      ${t.rows.map((r) => `<tr><td>${r.eps_cut}%</td>${r.values.map((v, i) => `<td ${cell(r.upside[i])}>${n0(v)}<div class="tiny">${r.upside[i] > 0 ? "+" : ""}${r.upside[i].toFixed(0)}%</div></td>`).join("")}</tr>`).join("")}
      </tbody></table><p class="tiny muted" style="margin:8px 0 0">PER 열은 업종 중앙 PER의 ${DATA.meta.config.target.sensitivity_per_mults.map((m) => m + "배").join("·")} · 빨강=현재가 대비 상승, 파랑=하락</p></div>`;
  }

  function quarterHtml(s) {
    const Q = s.quarters || {};
    const ks = Object.keys(Q).sort();
    if (!ks.length) return "";
    return `<div class="card sec" style="margin-top:12px"><h2>분기 실적 <span class="muted">억원 · E=컨센서스${isNum(s.surprise_pct) ? ` · ${esc(s.surprise_q)} 서프라이즈 ${s.surprise_pct > 0 ? "+" : ""}${s.surprise_pct.toFixed(1)}%` : " · 서프라이즈는 발표 전 컨센서스가 저장된 분기부터 계산"}</span></h2>
      <table class="mini"><thead><tr><th></th>${ks.map((k) => `<th>${esc(k)}${Q[k].estimate ? ' <span class="pill">E</span>' : ""}</th>`).join("")}</tr></thead><tbody>
      <tr><td>매출액</td>${ks.map((k) => `<td>${eok(Q[k].revenue)}</td>`).join("")}</tr>
      <tr><td>영업이익</td>${ks.map((k) => `<td>${eok(Q[k].op_income)}</td>`).join("")}</tr></tbody></table>
      <p class="tiny muted" style="margin:8px 0 0">최근 분기 영업이익 YoY ${sgn(s.q_op_yoy, 0)} · QoQ ${sgn(s.q_op_qoq, 0)}</p></div>`;
  }

  function planHtml(s, pl) {
    const st = DATA.meta.config.strategy;
    const fr = (f) => Math.round(f * 100) + "%";
    const rel = (p) => (isNum(p) && isNum(s.price) ? sgn((p / s.price - 1) * 100, 1) : "");
    const notBuy = s.score.grade === "red" || s.score.grade === "white";
    return `${notBuy ? `<div class="banner" style="margin:0 0 10px">${gradeText(s)} · 지금은 새로 사지 않는 종목입니다. ${esc(s.score.why || "")}</div>` : ""}
      <div class="plan-steps">${pl.entries.map((e) => `<div class="step"><div class="k">${e.step}차 매수 · ${fr(e.fraction)}</div>
        <div class="v">${won(e.price)}</div><div class="x">${esc(e.basis)} ${rel(e.price)}</div></div>`).join("")}</div>
      <table class="mini" style="margin-top:12px"><tbody>
        <tr><td>평균 진입가(예상)</td><td>${won(pl.avg_entry)}</td><td class="muted small">3회 모두 체결 시</td></tr>
        <tr><td><b>손절</b></td><td class="down"><b>${won(pl.stop)}</b> ${rel(pl.stop)}</td><td class="muted small">${esc(pl.stop_basis)} · 또는 투자 논리 훼손 시 즉시</td></tr>
        <tr><td><b>1차 익절</b></td><td class="up"><b>${won(pl.tp1)}</b> ${rel(pl.tp1)}</td><td class="muted small">${pl.tp1 ? `목표가까지 상승여력의 ${Math.round(st.take_profit_1_progress * 100)}% 도달 → 보유분 ${Math.round(st.take_profit_1_fraction * 100)}% 매도` : esc(pl.note || "")}</td></tr>
        <tr><td><b>2차 익절</b></td><td class="up"><b>${won(pl.tp2)}</b> ${rel(pl.tp2)}</td><td class="muted small">목표가 도달 → 잔량 대부분 매도, 일부는 추적 손절로 보유</td></tr>
        <tr><td>추적 손절</td><td>고점 대비 ${pl.trailing_pct}%</td><td class="muted small">1차 익절 이후 종가 기준 최고가에서 적용</td></tr>
      </tbody></table>`;
  }

  // ------------------------------------------------------------ 차트(SVG 캔들)
  function drawChart(box, rows, s) {
    if (!rows || !rows.length) { box.innerHTML = '<p class="muted small">차트 데이터 N/A</p>'; return; }
    const W = Math.max(340, Math.round(box.clientWidth || 900)), H = W < 600 ? 250 : 330;
    const padL = 6, padR = 58, padT = 12, padB = 26;
    const lines = [];
    if (isNum(s.target)) lines.push([s.target, "#2fca73", "6 4", "목표"]);
    if (s.plan) {
      s.plan.entries.forEach((e) => lines.push([e.price, "#d1d6db", "", `${e.step}차`]));
      lines.push([s.plan.stop, "#8fb8ff", "6 4", "손절"]);
    }
    const hi = Math.max(...rows.map((r) => r[2])), lo = Math.min(...rows.map((r) => r[3]));
    lines.push([hi, "#6b7280", "2 3", "52주 고"], [lo, "#6b7280", "2 3", "52주 저"]);
    const all = [hi, lo, ...lines.map((l) => l[0]).filter(isNum)];
    let ymax = Math.max(...all), ymin = Math.min(...all);
    const pad = (ymax - ymin) * 0.05; ymax += pad; ymin -= pad;
    const n = rows.length, cw = (W - padL - padR) / n;
    const X = (i) => padL + cw * (i + 0.5);
    const VH = Math.round(H * 0.16);
    const Y = (v) => padT + (H - padT - padB - VH - 4) * (1 - (v - ymin) / (ymax - ymin));
    let g = "";
    // 거래량 막대(하단)
    const vmax = Math.max(...rows.map((r) => r[5] || 0)) || 1;
    rows.forEach((r, i) => {
      const vh = ((r[5] || 0) / vmax) * VH, up = r[4] >= r[1];
      g += `<rect x="${X(i) - Math.max(1, cw * 0.62) / 2}" y="${H - padB - vh}" width="${Math.max(1, cw * 0.62)}" height="${vh}" fill="${up ? "#f04452" : "#3182f6"}" opacity=".35"/>`;
    });
    // 격자
    for (let k = 0; k <= 4; k++) {
      const v = ymin + ((ymax - ymin) * k) / 4, y = Y(v);
      g += `<line x1="${padL}" x2="${W - padR}" y1="${y}" y2="${y}" stroke="#25252c"/><text x="${W - padR + 6}" y="${y + 4}" font-size="11" fill="#7d818b">${Math.round(v).toLocaleString("ko-KR")}</text>`;
    }
    // 월 라벨
    let lastM = "";
    rows.forEach((r, i) => {
      const m = r[0].slice(0, 7);
      if (m !== lastM && i > 3 && (W >= 600 || +m.slice(5) % 2 === 1)) g += `<text x="${X(i)}" y="${H - 8}" font-size="11" fill="#7d818b" text-anchor="middle">${m.slice(2).replace("-", ".")}</text>`;
      lastM = m;
    });
    // 캔들
    rows.forEach((r, i) => {
      const [, o, h, l, c] = r, up = c >= o, col = up ? "#f04452" : "#3182f6";
      const x = X(i), bw = Math.max(1, cw * 0.62);
      g += `<line x1="${x}" x2="${x}" y1="${Y(h)}" y2="${Y(l)}" stroke="${col}" stroke-width="1"/>`;
      const y1 = Y(Math.max(o, c)), y2 = Y(Math.min(o, c));
      g += `<rect x="${x - bw / 2}" y="${y1}" width="${bw}" height="${Math.max(1, y2 - y1)}" fill="${col}"/>`;
    });
    // 기준선
    // 기준선 + 라벨(겹치지 않게 세로로 밀어냄)
    const labs = [];
    lines.forEach(([v, col, dash, lab]) => {
      if (!isNum(v)) return;
      const y = Y(v);
      g += `<line x1="${padL}" x2="${W - padR}" y1="${y}" y2="${y}" stroke="${col}" stroke-width="1.2" ${dash ? `stroke-dasharray="${dash}"` : ""} opacity=".85"/>`;
      labs.push({ y: y - 3, col, t: `${lab} ${Math.round(v).toLocaleString("ko-KR")}` });
    });
    labs.sort((a, b) => a.y - b.y);
    if (labs.length) labs[0].y = Math.max(labs[0].y, padT + 9);
    for (let k = 1; k < labs.length; k++) if (labs[k].y < labs[k - 1].y + 12) labs[k].y = labs[k - 1].y + 12;
    const over = labs.length ? labs[labs.length - 1].y - (H - padB - VH - 6) : 0;
    if (over > 0) labs.forEach((l) => (l.y -= over));
    labs.forEach((l) => { g += `<text x="${padL + 4}" y="${l.y}" font-size="10.5" fill="${l.col}" paint-order="stroke" stroke="#1c1c21" stroke-width="3">${l.t}</text>`; });
    box.innerHTML = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="52주 일봉 차트">${g}<line id="xh" y1="${padT}" y2="${H - padB}" stroke="#d1d6db" stroke-width=".6" opacity="0"/></svg><div class="tip" id="tip"></div>`;
    const svg = box.querySelector("svg"), tip = box.querySelector("#tip"), xh = box.querySelector("#xh");
    const move = (ev) => {
      const pt = ev.touches ? ev.touches[0] : ev;
      const rc = svg.getBoundingClientRect();
      const sx = ((pt.clientX - rc.left) / rc.width) * W;
      const i = Math.max(0, Math.min(n - 1, Math.floor((sx - padL) / cw)));
      const r = rows[i];
      xh.setAttribute("x1", X(i)); xh.setAttribute("x2", X(i)); xh.setAttribute("opacity", ".5");
      const prev = i > 0 ? rows[i - 1][4] : r[1];
      const ch = (r[4] / prev - 1) * 100;
      tip.innerHTML = `${r[0]}<br>시 ${Math.round(r[1]).toLocaleString()} 고 ${Math.round(r[2]).toLocaleString()}<br>저 ${Math.round(r[3]).toLocaleString()} 종 <b>${Math.round(r[4]).toLocaleString()}</b> (${ch >= 0 ? "+" : ""}${ch.toFixed(2)}%)<br>거래량 ${Math.round(r[5] || 0).toLocaleString()}`;
      tip.style.display = "block";
      const left = ((X(i) / W) * rc.width);
      tip.style.left = Math.min(rc.width - tip.offsetWidth - 4, Math.max(4, left + 10)) + "px";
      tip.style.top = "6px";
    };
    svg.addEventListener("mousemove", move);
    svg.addEventListener("touchmove", move, { passive: true });
    svg.addEventListener("mouseleave", () => { tip.style.display = "none"; xh.setAttribute("opacity", "0"); });
  }


  // ------------------------------------------------------------ 마켓맵
  const MAP = { market: "코스피", period: "change_pct", color: "change", sel: null };
  const PERIODS = [["change_pct", "1일", 3], ["ret_1w", "1주", 7], ["ret_1m", "1개월", 12], ["ret_3m", "3개월", 25], ["ret_6m", "6개월", 40], ["ret_12m", "1년", 60]];

  function renderMap() {
    const seg = (arr, cur, key) => arr.map(([v, l]) => `<button class="sg ${cur === v ? "on" : ""}" data-${key}="${v}">${l}</button>`).join("");
    $app.innerHTML = `<div class="sec-h"><h2>마켓맵</h2><a class="chip monly" href="#/sectors">업종별로 보기</a><span class="muted small">크기 = 시가총액 · 색 = ${MAP.color === "change" ? "등락률" : "매수 점수"} · 분석 대상 ${n0(DATA.stocks.length)}종목</span></div>
      <div class="mapbar">
        <div class="segs big">${seg([["코스피", "코스피"], ["코스닥", "코스닥"], ["전체", "전체"]], MAP.market, "mk")}</div>
        <div class="segs">${seg(PERIODS.map(([k, l]) => [k, l]), MAP.period, "pd")}</div>
        <div class="segs">${seg([["change", "등락률"], ["score", "매수 점수"]], MAP.color, "cl")}</div>
      </div>
      <div class="mapwrap"><div class="tmap" id="tmap"></div></div>
      <div class="maplegend" id="mlegend"></div>
      <div class="grid2" style="margin-top:14px">
        <div class="card sec"><h2>업종별 등락 <span class="muted" id="sbt"></span></h2><div id="secbars"></div></div>
        <div class="card sec"><h2>시장 체온 <span class="muted">상승·하락 종목 수 · 등급 분포</span></h2><div id="breadth"></div></div>
      </div>`;
    $app.querySelectorAll("[data-mk]").forEach((b) => b.addEventListener("click", () => { MAP.market = b.dataset.mk; renderMap(); }));
    $app.querySelectorAll("[data-pd]").forEach((b) => b.addEventListener("click", () => { MAP.period = b.dataset.pd; renderMap(); }));
    $app.querySelectorAll("[data-cl]").forEach((b) => b.addEventListener("click", () => { MAP.color = b.dataset.cl; renderMap(); }));
    drawMap();
  }

  function mapStocks() {
    return DATA.stocks.filter((s) => (MAP.market === "전체" || s.market === MAP.market) && isNum(s.mcap_eok) && s.mcap_eok > 0);
  }

  function drawMap() {
    const box = document.getElementById("tmap");
    if (!box) return;
    const L = mapStocks(), pd = PERIODS.find((p) => p[0] === MAP.period), range = pd[2];
    const W = box.clientWidth, mobile = W < 700, H = mobile ? Math.round(W * 1.5) : Math.min(720, Math.round(W * 0.58));
    box.style.height = H + "px";
    const val = (s) => s[MAP.period];
    const colorOf = (s) => (MAP.color === "change" ? Viz.changeColor(val(s), range) : Viz.scoreColor(s.score.total));
    const groups = {};
    L.forEach((s) => (groups[s.sector] = groups[s.sector] || []).push(s));
    const secs = Object.entries(groups).map(([name, arr]) => ({ name, arr: arr.sort((a, b) => b.mcap_eok - a.mcap_eok), value: arr.reduce((a, s) => a + s.mcap_eok, 0) }))
      .sort((a, b) => b.value - a.value);
    const rects = Viz.squarify(secs, 0, 0, W, H);
    let html = "";
    rects.forEach(({ item: sec, x, y, w, h }) => {
      const head = w > 54 && h > 46 ? 17 : 0;
      html += `<div class="tsec" style="left:${x}px;top:${y}px;width:${w}px;height:${h}px" data-sec="${esc(sec.name)}">${head ? `<div class="tsh">${esc(sec.name)}</div>` : ""}</div>`;
      Viz.squarify(sec.arr.map((s) => ({ ...s, value: s.mcap_eok })), x + 1, y + head + 1, w - 2, h - head - 2).forEach(({ item: s, x: tx, y: ty, w: tw, h: th }) => {
        const area = tw * th, fs = Math.max(9, Math.min(34, Math.sqrt(area) / 5.2));
        const showName = tw > 34 && th > 20, showPct = th > fs * 2.3 && tw > 30;
        const v = MAP.color === "change" ? val(s) : s.score.total;
        const lab = MAP.color === "change" ? (isNum(v) ? `${v > 0 ? "+" : ""}${v.toFixed(2)}%` : "–") : (isNum(v) ? `${v.toFixed(0)}점` : "–");
        html += `<a class="tile ${MAP.sel === s.code ? "sel" : ""}" href="#/stock/${esc(s.code)}" data-code="${esc(s.code)}"
          style="left:${tx}px;top:${ty}px;width:${Math.max(0, tw - 1)}px;height:${Math.max(0, th - 1)}px;background:${colorOf(s)}">
          ${showName ? `<span class="tn" style="font-size:${fs}px">${esc(s.name)}</span>` : ""}${showPct ? `<span class="tp" style="font-size:${Math.max(9, fs * 0.72)}px">${lab}</span>` : ""}</a>`;
      });
    });
    box.innerHTML = html;
    const by = Object.fromEntries(L.map((s) => [s.code, s]));
    const tipHtml = (s) => {
      const v = val(s), sc = s.score;
      return `<div class="tt-h"><b>${esc(s.name)}</b><span class="tmuted">${esc(s.sector)} · ${esc(s.code)}</span></div>
        <div class="tt-p"><b>${won(s.price)}</b> ${sgn(s.change_pct, 2)}</div>
        ${Viz.sparkline(s.spark, 200, 44)}
        <div class="tt-g"><span>${pd[1]} ${sgn(v, 2)}</span><span>시총 ${eok(s.mcap_eok)}</span></div>
        <div class="tt-g"><span class="g g-${sc.grade}">${sc.grade_emoji} ${esc(sc.grade_label)}</span><span>점수 <b>${isNum(sc.total) ? sc.total.toFixed(0) : "N/A"}</b> · 업사이드 ${sgn(sc.upside_pct, 0)}</span></div>
        <div class="tmuted tt-r">${esc(sc.reason)}</div><div class="tmuted tt-c">${matchMedia("(hover: none)").matches ? "한 번 더 누르면 상세" : "클릭하면 상세"}</div>`;
    };
    box.onmousemove = (e) => {
      const t = e.target.closest(".tile");
      box.querySelectorAll(".tile.hov").forEach((x) => x !== t && x.classList.remove("hov"));
      box.querySelectorAll(".tsec.hov").forEach((x) => x.classList.remove("hov"));
      if (!t) { Viz.Tip.hide(); box.classList.remove("dim"); return; }
      t.classList.add("hov"); box.classList.add("dim");
      const sec = [...box.querySelectorAll(".tsec")].find((el) => el.dataset.sec === by[t.dataset.code].sector);
      if (sec) sec.classList.add("hov");
      Viz.Tip.show(e.clientX, e.clientY, tipHtml(by[t.dataset.code]));
    };
    box.onmouseleave = () => { Viz.Tip.hide(); box.classList.remove("dim"); box.querySelectorAll(".hov").forEach((x) => x.classList.remove("hov")); };
    box.onclick = (e) => {
      const t = e.target.closest(".tile");
      if (!t) return;
      if (matchMedia("(hover: none)").matches && MAP.sel !== t.dataset.code) {
        e.preventDefault(); MAP.sel = t.dataset.code;
        box.querySelectorAll(".tile.sel").forEach((x) => x.classList.remove("sel")); t.classList.add("sel");
        const r = t.getBoundingClientRect(); Viz.Tip.show(r.left + r.width / 2, r.top + r.height / 2, tipHtml(by[t.dataset.code]));
      }
    };
    // 범례
    const steps = [-1, -0.66, -0.33, 0, 0.33, 0.66, 1];
    document.getElementById("mlegend").innerHTML = MAP.color === "change"
      ? steps.map((k) => `<span style="background:${Viz.changeColor(k * range, range)}">${k === 0 ? "0%" : (k > 0 ? "+" : "") + (k * range).toFixed(range < 10 ? 1 : 0) + "%"}</span>`).join("")
      : [20, 35, 45, 55, 65, 75, 90].map((v) => `<span style="background:${Viz.scoreColor(v)}">${v}점</span>`).join("");
    // 업종별 등락 (시총 가중)
    const sa = secs.map((sc) => {
      const vs = sc.arr.filter((s) => isNum(val(s)));
      const wsum = vs.reduce((a, s) => a + s.mcap_eok, 0);
      return { name: sc.name, n: sc.arr.length, v: wsum ? vs.reduce((a, s) => a + val(s) * s.mcap_eok, 0) / wsum : null };
    }).filter((x) => isNum(x.v)).sort((a, b) => b.v - a.v);
    const mx = Math.max(1, ...sa.map((x) => Math.abs(x.v)));
    const show = sa.length > 16 ? [...sa.slice(0, 8), null, ...sa.slice(-8)] : sa;
    document.getElementById("sbt").textContent = `${pd[1]} · 시총 가중 · 상위·하위 8개`;
    document.getElementById("secbars").innerHTML = show.map((x) => x === null ? `<div class="sbsep">⋯</div>` :
      `<div class="sbr" data-tip="${esc(x.name)} ${x.n}종목 · ${x.v > 0 ? "+" : ""}${x.v.toFixed(2)}%"><span class="sbn">${esc(x.name)}</span>
        <div class="sbt"><div class="sbh neg">${x.v < 0 ? `<i style="width:${(-x.v / mx) * 100}%"></i>` : ""}</div><div class="sbh pos">${x.v > 0 ? `<i style="width:${(x.v / mx) * 100}%"></i>` : ""}</div></div>
        <b class="${x.v > 0 ? "up" : x.v < 0 ? "down" : ""}">${x.v > 0 ? "+" : ""}${x.v.toFixed(1)}%</b></div>`).join("");
    // 시장 체온
    const upN = L.filter((s) => val(s) > 0).length, dnN = L.filter((s) => val(s) < 0).length, flat = L.length - upN - dnN;
    const gc = { green: 0, yellow: 0, white: 0, red: 0 };
    L.forEach((s) => gc[s.score.grade]++);
    const gcol = { green: "#2fca73", yellow: "#ffc342", white: "#6b7280", red: "#ff6b6b" };
    document.getElementById("breadth").innerHTML = `
      <div class="bth"><span class="up">상승 <b>${upN}</b></span><span class="muted">보합 ${flat}</span><span class="down">하락 <b>${dnN}</b></span></div>
      <div class="gstack big"><i style="flex:${upN || 0.01};background:${Viz.UP}" data-tip="상승 ${upN}"></i><i style="flex:${flat || 0.01};background:#4e5968" data-tip="보합 ${flat}"></i><i style="flex:${dnN || 0.01};background:${Viz.DOWN}" data-tip="하락 ${dnN}"></i></div>
      <div class="bth" style="margin-top:18px"><span>매수 등급 (${esc(MAP.market)})</span></div>
      <div class="gstack big">${Object.keys(gc).map((g) => `<i style="flex:${gc[g] || 0.01};background:${gcol[g]}" data-tip="${GRADE[g]} ${gc[g]}"></i>`).join("")}</div>
      <div class="glegend">${Object.keys(gc).map((g) => `<span><i style="background:${gcol[g]}"></i>${GRADE[g].slice(GRADE[g].indexOf(" ") + 1)} <b>${gc[g]}</b></span>`).join("")}</div>
      <div class="hs" style="margin-top:14px">${pd[1]} 기준 ${upN > dnN ? "상승 종목이 더 많습니다" : upN < dnN ? "하락 종목이 더 많습니다" : "상승·하락이 비슷합니다"} (상승 비율 ${L.length ? ((upN / L.length) * 100).toFixed(0) : 0}%).</div>`;
  }
  let _rz;
  window.addEventListener("resize", () => { clearTimeout(_rz); _rz = setTimeout(() => { if ((location.hash || "").startsWith("#/map")) drawMap(); }, 150); });

  // ------------------------------------------------------------ 업종
  function renderSectors() {
    const secs = Object.entries(DATA.sectors).sort((a, b) => b[1].n - a[1].n || a[0].localeCompare(b[0], "ko"));
    const bySec = {};
    DATA.stocks.forEach((s) => (bySec[s.sector] = bySec[s.sector] || []).push(s));
    $app.innerHTML = `<h1 class="page">업종 뷰</h1>
      <p class="small muted" style="margin:4px 0 0">네이버 업종 분류 기준. PER·PBR 중앙값(평균)은 양수인 종목만으로 계산하며, 각 종목의 밸류에이션 비교 기준이 됩니다.</p>
      <div class="secgrid">${secs.map(([name, st]) => {
        const L = (bySec[name] || []).sort((a, b) => a.rank - b.rank);
        const g = L.filter((s) => s.score.grade === "green").length;
        return `<div class="card"><h3>${esc(name)} <span class="tiny muted">${st.n}종목 · 🟢 ${g}</span></h3>
          <div class="kv"><div><div class="k">PER 중앙값 (평균)</div><div class="v">${x1(st.per_median)} <span class="tiny muted">(${x1(st.per_mean)})</span></div></div>
            <div><div class="k">PBR 중앙값 (평균)</div><div class="v">${x1(st.pbr_median, "배")} <span class="tiny muted">(${x1(st.pbr_mean, "배")})</span></div></div></div>
          ${L.slice(0, 5).map((s) => `<a class="mrow" href="#/stock/${esc(s.code)}"><span><b>${esc(s.name)}</b> <span class="tiny muted">${s.rank}위</span></span>
            <span>${gradeText(s)} · 업사이드 ${sgn(s.score.upside_pct, 0)}</span></a>`).join("")}
          ${L.length > 5 ? `<a class="mrow more-s" href="#/rank" data-sector="${esc(name)}"><span class="muted">전체 ${L.length}종목 보기 →</span><span></span></a>` : ""}
        </div>`;
      }).join("")}</div>`;
    $app.querySelectorAll("[data-sector]").forEach((a) => a.addEventListener("click", () => {
      state.sector = a.dataset.sector; state.mcap = "";
    }));
  }

  // ------------------------------------------------------------ 매매 원칙
  // ------------------------------------------------------------ 장중 시세 (live 브랜치의 live.json, 약 10분 간격)
  const LIVE = { data: null, at: null, timer: null };
  function liveURL() {
    const h = location.hostname, seg = location.pathname.split("/").filter(Boolean)[0];
    if (h.endsWith("github.io") && seg) return `https://raw.githubusercontent.com/${h.split(".")[0]}/${seg}/live/live.json`;
    return "data/live.json";
  }
  function genTime() {
    const g = String(DATA.meta.generated_at || "").replace(" KST", "").replace(" ", "T");
    return g ? new Date(g + ":00+09:00") : null;
  }
  async function pollLive(first) {
    try {
      const r = await fetch(liveURL() + "?t=" + Date.now(), { cache: "no-store" });
      if (!r.ok) throw new Error(r.status);
      const L = await r.json();
      if (LIVE.at === L.at && !first) return;
      const at = new Date(L.at), g = genTime();
      LIVE.data = L; LIVE.at = L.at;
      if (g && at <= g) { liveBadge(L, false); return; }   // 장 마감 데이터가 더 최신
      applyLive(L);
      liveBadge(L, true);
      if (!first) refreshView();
    } catch (e) { liveBadge(null, false); }
  }
  function applyLive(L) {
    for (const s of DATA.stocks) {
      const q = L.q[s.code];
      if (!q) continue;
      if (s._close == null) s._close = s.price;
      s.price = q[0]; s.change_pct = q[1]; s.live = true;
      if (isNum(s.target) && s.score) s.score.upside_pct = (s.target / s.price - 1) * 100;
    }
    const uq = (L.us || {}).q || {};
    for (const s of (US && US.stocks) || []) {
      const q = uq[s.code];
      if (!q || !isNum(q[0])) continue;
      s.price = q[0]; s.change_pct = q[1];
      if (isNum(s.target)) s.upside_pct = (s.target / s.price - 1) * 100;
    }
    const IS = DATA.meta.index_series || {};
    for (const sym of ["KOSPI", "KOSDAQ"]) {
      const x = IS[sym], q = (L.idx || {})[sym];
      if (!x || !q || !isNum(q.value)) continue;
      const d = String(L.at).slice(0, 10), rows = x.rows || [];
      const lastRow = rows[rows.length - 1];
      if (lastRow && lastRow[0] === d) lastRow[1] = q.value; else if (lastRow) rows.push([d, q.value, lastRow[2], lastRow[3]]);
      x.change_pct = q.chg_pct;
    }
  }
  function liveBadge(L, on) {
    const el = document.getElementById("livebadge");
    if (!el) return;
    if (!L) { el.className = "livebadge off"; el.textContent = "시세: 장 마감 기준"; el.title = "장중 시세를 불러오지 못했습니다"; return; }
    const t = new Date(L.at), hm = t.toLocaleTimeString("ko-KR", { hour: "2-digit", minute: "2-digit", timeZone: "Asia/Seoul" });
    const op = (x) => String(x || "").toUpperCase() === "OPEN", open = op(L.status) || op((L.us || {}).status);
    el.className = "livebadge" + (on && open ? " on" : "");
    el.innerHTML = on ? `<i></i>${op(L.status) ? "장중" : open ? "미국 장중" : "시세"} ${hm} 기준` : `<i></i>장 마감 기준`;
    el.title = "가격만 약 10~20분 간격으로 갱신 (점수·순위는 장 마감 후 하루 1번)";
  }
  function refreshView() {
    const y = window.scrollY, h = location.hash || "#/";
    Viz.Tip.hide();
    if (h.startsWith("#/ai")) AI.refresh();
    else if (onHome()) renderHome();
    else if (h.startsWith("#/rank")) $app.querySelector("#q") && $app.dispatchEvent(new Event("redraw"));
    else if (h.startsWith("#/day")) { renderDay().then(() => window.scrollTo(0, y)); return; }
    else if (h.startsWith("#/map")) drawMap();
    else if (h.startsWith("#/my")) renderMy();
    else if (h.startsWith("#/sectors")) renderSectors();
    else if (h.startsWith("#/stock/")) {
      const m = h.match(/^#\/stock\/([0-9A-Z]{6})/), q = m && LIVE.data && LIVE.data.q[m[1]], el = document.getElementById("dlive");
      if (q && el) el.innerHTML = `<b>${won(q[0])}</b> ${sgn(q[1], 2)} <span class="tiny muted">장중</span>`;
    }
    window.scrollTo(0, y);
  }

  // ------------------------------------------------------------ 백테스트
  let BT = null, BTU = null;
  const getJ = async (u) => { try { const r = await fetch(u, { cache: "no-store" }); return r.ok ? await r.json() : false; } catch (e) { return false; } };
  async function loadBT() {
    if (BT === null) [BT, BTU] = await Promise.all([getJ("data/backtest.json"), getJ("data/backtest_us.json")]);
    return BT;
  }
  const BT_COL = { now: "#3182f6", before: "#ff8f6b", hold: "#ffc342" };
  // 고르는 규칙을 바꾸면 다음 계산(토요일) 전까지는 바꾸기 전 규칙의 성적이 남아 있다
  const btRules = (us) => { const p = DATA.meta.portfolio || {}; return (us ? (p.us || {}).rules : p.rules) || {}; };
  const isOld = (bt, us) => !!bt && (bt.version || null) !== (btRules(us).version || null);
  const btName = (bt, us, k) => (k === "now" && isOld(bt, us) ? "바꾸기 전 방식" : bt.variants[k].name);
  async function mountBacktest() {
    const box = document.getElementById("btbox");
    if (!box) return;
    await loadBT();
    const sum = document.getElementById("btsum");
    if (!BT && !BTU) { if (sum) sum.textContent = "매주 토요일 자동 계산"; box.innerHTML = '<p class="muted small">아직 결과가 없습니다.</p>'; return; }
    const L = [[BT, "국내", "코스피", isOld(BT)], [BTU, "미국", "S&P500", isOld(BTU, true)]].filter((x) => x[0]), old = L.length > 0 && L.every((x) => x[3]);
    if (sum) sum.innerHTML = (old ? "바꾸기 전 규칙으로 " : "") + L.map(([b, l, n, o]) => `${l} 연 <b>${b.variants.now.stats.cagr.toFixed(1)}%</b> (${n} ${b.benchmark.stats.cagr.toFixed(1)}%${o && !old ? ", 바꾸기 전 규칙" : ""})`).join(" · ");
    if (!state.open.has("bt")) return;
    const us = BTU && (state.btm === "us" || !BT), bt = us ? BTU : BT;
    box.innerHTML = `${BT && BTU ? `<div class="chips seg"><button class="chip ${us ? "" : "on"}" data-btm="kr">국내</button><button class="chip ${us ? "on" : ""}" data-btm="us">미국</button></div>` : ""}${backtestHtml(bt, us)}`;
    box.querySelectorAll("[data-btm]").forEach((b) => b.addEventListener("click", () => { state.btm = b.dataset.btm; mountBacktest(); }));
    const V = bt.variants, B = bt.benchmark;
    Viz.lines(box.querySelector(".btchart"), [{ name: B.name, color: "#8b8f98", x: B.months, y: B.nav, width: 1.4 },
      ...["hold", isOld(bt, us) ? "" : "before", "now"].filter((k) => V[k]).map((k) => ({ name: btName(bt, us, k), color: BT_COL[k], x: V[k].months, y: V[k].nav, width: k === "now" ? 2.2 : 1.5 }))],
      { height: window.innerWidth < 720 ? 210 : 260, cut: (bt.assumptions?.split || "").match(/~(\d{4}-\d{2})/)?.[1] });
  }
  function bigHtml(L) {
    return `<div class="box-t" style="margin-top:20px">큰 변곡점에서 어떻게 됐나</div>
      <p class="small muted" style="margin:0 0 8px">한 종목만 그냥 들고 있을 때와, 200일 평균 아래로 내려가면 팔고 올라서면 다시 살 때(매달 말 확인)를 비교했습니다.</p>
      <div class="tblwrap"><table class="mini bt"><thead><tr><th>종목</th><th>보유 연수익</th><th>규칙 연수익</th><th>보유 최대손실</th><th>규칙 최대손실</th><th>가장 큰 하락</th><th>규칙이 판 시점</th></tr></thead><tbody>
      ${L.map((x) => `<tr><td>${esc(x.name)}</td><td class="num">${sgnPlain(x.hold.cagr)}</td><td class="num">${sgnPlain(x.rule.cagr)}</td><td class="num">${p1(x.hold.mdd)}</td><td class="num">${p1(x.rule.mdd)}</td><td class="num">${esc(x.peak)}→${esc(x.trough)}</td><td class="num">${x.exit ? `${esc(x.exit)} (고점 ${x.exit_drop.toFixed(0)}%)` : "못 피함"}</td></tr>`).join("")}</tbody></table></div>
      <p class="tiny muted" style="margin:8px 2px 0">지금 크게 성공한 회사만 모은 표라 '그냥 보유'가 실제보다 좋아 보입니다. 2017년에는 이들이 이길지 알 수 없었습니다.</p>`;
  }
  function backtestHtml(bt, us) {
    const V = bt.variants, B = bt.benchmark, old = isOld(bt, us), nm = (k) => btName(bt, us, k), bn = us ? "S&P500" : "코스피";
    const st = (x) => x.stats || {}, sp = (x, k) => (x.split || {})[k] || {};
    const order = (old ? ["now", "quarterly", "yearly", "hold", "pool"] : ["now", "before", "weekly", "quarterly", "yearly", "hold", "trend", "pool", "no_cash"]).filter((k) => V[k]);
    const row = (name, x, cls = "") => `<tr class="${cls}"><td>${esc(name)}</td><td class="num">${sgnPlain(st(x).cagr)}${x.range && !x.beat ? `<div class="tiny muted">${Math.round(x.range[0]) || 0}~${Math.round(x.range[1]) || 0}%</div>` : ""}</td><td class="num">${p1(st(x).mdd)}</td>
      <td class="num">${sgnPlain(sp(x, "설계 기간").cagr)}</td><td class="num">${sgnPlain(sp(x, "검증 기간").cagr)}</td><td class="num">${isNum(x.turnover_ann) ? (x.turnover_ann / 100).toFixed(1) + "번" : "-"}</td></tr>`;
    const now = V.now, d = st(now).cagr - st(B).cagr, H = now.holds;
    return `<div class="btcard flat">${old ? `<div class="banner" style="margin:0 0 10px">고르는 규칙을 바꾸기 전에 계산한 성적입니다(${esc(bt.generated_at || "")}). 바뀐 규칙의 성적은 토요일에 다시 계산합니다.</div>` : ""}
      <div class="btv ${d >= 0 ? "ok" : "no"}">${nm("now")} 연 ${st(now).cagr.toFixed(1)}% vs ${bn} ${st(B).cagr.toFixed(1)}% · 최대 손실 ${p1(st(now).mdd)} vs ${p1(st(B).mdd)}</div>
      <div class="btchart"></div>
      <div class="btleg">${["now", old ? "" : "before", "hold"].filter((k) => V[k]).map((k) => `<span><i style="background:${BT_COL[k]}"></i>${esc(nm(k))}</span>`).join("")}<span><i style="background:#8b8f98"></i>${bn}</span></div>
      <div class="tblwrap"><table class="mini bt"><thead><tr><th>방식</th><th>연수익률</th><th>최대 손실</th><th>~2021</th><th>2022~</th><th>1년에 교체</th></tr></thead><tbody>
        ${order.map((k) => row(nm(k), V[k], k === "now" ? "hl" : "")).join("")}${row(B.name, B, "bm")}</tbody></table></div>
      <p class="tiny muted" style="margin:6px 2px 0">작은 숫자는 시작 달을 바꿔 가며 돌렸을 때의 최저~최고입니다. 폭이 넓으면 실력보다 운의 영향이 큽니다.</p>
      ${V.hold?.beat ? `<p class="small muted" style="margin:10px 2px 0">2017~2019년 사이 아무 달에나 골라 그대로 뒀다면 ${V.hold.beat[1]}번 중 ${V.hold.beat[0]}번은 매달 갈아탄 쪽보다 나았습니다(연 ${V.hold.range[0].toFixed(0)}~${V.hold.range[1].toFixed(0)}%, 가운데 ${V.hold.median.toFixed(0)}%).</p>` : ""}
      ${old ? "" : minusHtml(V, row) + studyHtml(bt, us)}
      ${us && bt.big ? bigHtml(bt.big) : ""}
      ${H ? `<details class="smore"><summary>해마다 어떤 종목을 들고 있었나</summary><dl class="ai-dl wide" style="margin-top:8px">${Object.keys(H).sort().map((y) => `<dt>${y}년 말</dt><dd>${(H[y] || []).map(esc).join(", ") || "없음"}</dd>`).join("")}</dl></details>` : ""}
      ${(bt.warnings || []).length ? `<p class="tiny muted" style="margin:10px 2px">${bt.warnings.map(esc).join("<br>")}</p>` : ""}
      <details class="smore"><summary>계산 방법·가정 보기 (${esc(bt.generated_at || "")})</summary><ul class="blist small">${Object.values(bt.assumptions || {}).map((v) => `<li>${esc(v)}</li>`).join("")}
        <li>${order.map((k) => `<b>${esc(nm(k))}</b> ${esc(V[k].desc || "")}`).join(" · ")}</li>
        <li>과거 성과가 미래를 보장하지 않습니다.</li></ul></details></div>`;
  }
  // 점수를 깎는 기준을 바꿔 보면
  function minusHtml(V, row) {
    const K = ["now", "before", "big", "nosize", "ma", "dear", "gate40", "g_accel", "g_yoy"].filter((k) => V[k]), c = (k) => `연 ${V[k].stats.cagr.toFixed(1)}%`;
    if (!V.big || !V.nosize) return "";
    return `<details class="smore"><summary>점수를 깎는 기준을 바꾸면 성적이 어떻게 달라지나</summary>
      <p class="small" style="margin:6px 2px 8px">작은 회사도 담을 수 있게 하되 크기만큼 점수를 깎는 지금 방식은 ${c("now")}입니다. 큰 회사만 담으면 ${c("big")}, 크기를 아예 안 보면 ${c("nosize")}입니다.${V.ma ? ` 200일 평균 아래인 종목까지 깎으면 ${c("ma")}입니다.` : ""}${V.dear || V.gate40 ? ` 비싼 종목까지 깎으면 ${c(V.dear ? "dear" : "gate40")}입니다.` : ""}</p>
      <div class="tblwrap"><table class="mini bt"><thead><tr><th>방식</th><th>연수익률</th><th>최대 손실</th><th>~2021</th><th>2022~</th><th>1년에 교체</th></tr></thead><tbody>${K.map((k) => row(V[k].name, V[k], k === "now" ? "hl" : "")).join("")}</tbody></table></div>
      <p class="tiny muted" style="margin:6px 2px 0">8종목만 담은 결과라 운의 영향이 큽니다. 몇 %포인트 차이는 실력 차이로 보기 어렵습니다.</p></details>`;
  }
  // 200일선 아래의 싼 종목을 사면 어땠나 (후보 전 종목을 묶음별로)
  function studyHtml(bt, us) {
    const G = bt.study && bt.study.groups, K = (btRules(us).minus || {}).trend, c = (g, h) => (g.h[h] ? sgnPlain(g.h[h].ex) : "-");
    if (!G) return "";
    return `<details class="smore"><summary>200일선 아래로 떨어진 싼 종목을 사면 어땠나</summary>
      <p class="small muted" style="margin:6px 2px 8px">매달 후보 전체를 '싸고 재무가 튼튼한 종목'과 나머지로, 다시 200일 평균 위와 아래로 나눠 그 뒤 수익률을 쟀습니다. 숫자는 같은 달 후보 평균보다 얼마나 나았는지입니다.${K ? ` 지금은 200일 평균 아래여도 빼지 않고 최대 ${K.max}점을 깎습니다.` : ""}</p>
      <div class="tblwrap"><table class="mini bt wr"><thead><tr><th>묶음</th><th>3개월 뒤</th><th>6개월 뒤</th><th>12개월 뒤</th></tr></thead><tbody>
      ${G.map((g) => `<tr class="${g.id === "cheap_down" ? "hl" : ""}"><td>${esc(g.name)}</td>${["3", "6", "12"].map((h) => `<td class="num">${c(g, h)}</td>`).join("")}</tr>`).join("")}</tbody></table></div></details>`;
  }
  const sgnPlain = (v) => { if (!isNum(v)) return "-"; const r = +v.toFixed(1) || 0; return `<span class="${r > 0 ? "up" : r < 0 ? "down" : ""}">${r > 0 ? "+" : ""}${r.toFixed(1)}%</span>`; };

  // ------------------------------------------------------------ 대가 점검표 (그레이엄·버핏·린치) + F-스코어
  function mastersHtml(s, o = {}) {
    const M = s.masters, F = s.fscore;
    if (!M && !F) return "";
    const blk = (k, title, sub) => {
      const x = M && M[k];
      if (!x) return "";
      const known = x.met + x.not_met;
      return `<div class="mst"><div class="mst-h"><b>${title}</b><span class="tmuted">${sub}</span><span class="mst-n">${x.met}<em>/${known}</em></span></div>
        ${k === "lynch" && x.kind ? `<div class="tiny muted" style="margin:-2px 0 6px">유형: ${esc(x.kind)}</div>` : ""}
        <ul class="mlist">${x.items.map((c) => `<li class="${c.ok === true ? "ok" : c.ok === false ? "no" : "na"}"><span class="mi">${c.ok === true ? "✓" : c.ok === false ? "✕" : "–"}</span>
          <span class="ml"><b>${esc(c.label)}</b> <span class="tiny muted">${esc(c.rule)}</span><br><span class="tiny">${esc(c.value)}</span>${c.note ? ` <span class="tiny muted">· ${esc(c.note)}</span>` : ""}</span></li>`).join("")}</ul></div>`;
    };
    const fs = F ? `<div class="mst"><div class="mst-h"><b>F-스코어</b><span class="tmuted">피오트로스키 · ${F.year} vs 전년</span><span class="mst-n">${F.score}<em>/${F.known}</em></span></div>
      <ul class="mlist">${F.tests.map((t) => `<li class="${t.ok === true ? "ok" : t.ok === false ? "no" : "na"}"><span class="mi">${t.ok === true ? "✓" : t.ok === false ? "✕" : "–"}</span><span class="ml">${esc(t.name)}</span></li>`).join("")}</ul></div>` : "";
    return `<div style="margin-top:12px"><p class="tiny muted" style="margin:0">${esc(o.src)} · 기준은 day-trader-skill-kr</p><div class="mstgrid">${blk("graham", "그레이엄", "방어적 투자자")}${blk("buffett", "버핏", "해자·자본효율")}${blk("lynch", "린치", "성장 대비 가격")}${fs}</div>
      <p class="tiny muted">매수·매도 신호가 아니라 '몇 개 기준을 충족하나'입니다. 금융업은 유동비율 등이 없어 '–'(자료 없음)가 많습니다.</p></div>`;
  }

  // ------------------------------------------------------------ 내 포트폴리오 (4번 탭)
  let GURUS = null;
  async function loadGurus() {
    if (GURUS !== null) return GURUS;
    try { const r = await fetch("data/gurus.json", { cache: "no-store" }); GURUS = r.ok ? await r.json() : false; } catch (e) { GURUS = false; }
    return GURUS;
  }
  const wonC = (v) => {
    if (!isNum(v)) return NA;
    const a = Math.abs(v), sg = v < 0 ? "-" : "";
    if (a >= 1e8) return sg + (a / 1e8).toFixed(a >= 1e10 ? 0 : 2) + "억원";
    if (a >= 1e4) return sg + Math.round(a / 1e4).toLocaleString("ko-KR") + "만원";
    return sg + Math.round(a).toLocaleString("ko-KR") + "원";
  };
  const lvChip = { high: '<span class="lv high">높음</span>', mid: '<span class="lv mid">주의</span>', low: '<span class="lv low">참고</span>' };
  async function renderMy() {
    const M = DATA.meta.my, port = DATA.meta.portfolio || {};
    const byCode = Object.fromEntries(DATA.stocks.map((s) => [s.code, s]));
    const L = LIVE.data && genTime() && new Date(LIVE.data.at) > genTime() ? LIVE.data.q : null;
    let body;
    if (!M || !M.holdings || !M.holdings.length) {
      body = `<div class="card"><h2>아직 등록된 보유 종목이 없습니다</h2>
        <p class="muted">저장소의 <code>site/data/my_portfolio.json</code> 에 종목코드·수량·평균단가를 적으면 다음 갱신부터 이 탭에 평가액·손익·기본형과의 차이·리스크 점검이 나옵니다. (이 사이트는 공개 페이지라 누구나 볼 수 있습니다.)</p>
        <pre class="code">{ "updated": "2026-12-25", "cash_krw": 5000000,
  "holdings": [ {"code": "005930", "qty": 10, "avg_price": 71000},
                {"name": "KODEX 200", "qty": 20, "avg_price": 35000} ] }</pre></div>`;
    } else {
      const H = M.holdings.map((h) => {
        const q = L && L[h.code], price = q ? q[0] : h.price, val = isNum(price) ? price * h.qty : null;
        return { ...h, price, chg: q ? q[1] : (byCode[h.code] || {}).change_pct, value: val,
          pnl: isNum(val) && isNum(h.cost) ? val - h.cost : null, pnl_pct: isNum(val) && isNum(h.cost) && h.cost ? (val / h.cost - 1) * 100 : null };
      });
      const stockVal = H.reduce((a, h) => a + (h.value || 0), 0), total = stockVal + (M.cash_krw || 0);
      const cost = H.reduce((a, h) => a + (h.cost || 0), 0), pnl = H.reduce((a, h) => a + (h.pnl || 0), 0);
      H.forEach((h) => { h.w = total ? (h.value || 0) / total * 100 : 0; });
      const cashPct = total ? (M.cash_krw || 0) / total * 100 : 0;
      // 섹터 링: 내 것 vs 추천
      const sec = {};
      H.forEach((h) => { sec[h.sector] = (sec[h.sector] || 0) + h.w; });
      const secArr = Object.entries(sec).sort((a, b) => b[1] - a[1]);
      const myParts = secArr.map(([k, v], i) => ({ key: "m" + i, label: k, value: v, color: SEC_PAL[i % SEC_PAL.length],
        tip: `<b>${esc(k)}</b> ${v.toFixed(1)}%<br>${H.filter((h) => h.sector === k).map((h) => esc(h.name)).join(", ")}` }));
      if (cashPct > 0) myParts.push({ key: "mc", label: "현금", value: cashPct, color: NONSTOCK.cash });
      const recSecs = [...(port.sectors || []), ...((port.us || {}).sectors || [])];
      const recParts = recSecs.map((d, i) => ({ key: "r" + i, label: d.sector, value: d.pct, color: d.etf ? NONSTOCK.etf : SEC_PAL[i % SEC_PAL.length] }))
        .concat((port.allocation || []).filter((a) => ["short_bond", "gov_bond", "cash"].includes(a.key)).map((a) => ({ key: "r" + a.key, label: a.label, value: a.pct, color: NONSTOCK[a.key] })));
      const eqMine = 100 - cashPct, eqRec = recSecs.reduce((a, d) => a + d.pct, 0);
      const ringMine = Viz.ring(myParts, { center: { value: eqMine.toFixed(0) + "%", label: "내 주식 비중" }, bracket: { keys: myParts.filter((p) => p.key !== "mc").map((p) => p.key) } });
      const ringRec = Viz.ring(recParts, { center: { value: eqRec.toFixed(0) + "%", label: "주식 비중" }, bracket: { keys: recParts.filter((p) => !p.key.startsWith("r") || /^r\d/.test(p.key)).map((p) => p.key) } });
      const R = M.risk || {};
      const kpi = (k, v, sub) => `<div class="kpi"><div class="hk">${k}</div><div class="kv">${v}</div><div class="hs">${sub || ""}</div></div>`;
      const flags = M.flags || [];
      body = `<div class="kpis">
          ${kpi("총 평가액", wonC(total), `주식 ${wonC(stockVal)} · 현금 ${wonC(M.cash_krw || 0)}`)}
          ${kpi("평가 손익", `${isNum(pnl) && cost ? `<span class="${pnl >= 0 ? "up" : "down"}">${pnl >= 0 ? "+" : ""}${wonC(pnl)}</span>` : NA}`, cost ? sgn((stockVal / cost - 1) * 100, 1) + " (평단 대비)" : "평단을 적으면 계산")}
          ${kpi("현금 비중", `${cashPct.toFixed(0)}%`, `권장 ${M.rec_cash_pct ?? "-"}%`)}
          ${kpi("실질 종목 수", isNum(M.eff_n) ? M.eff_n.toFixed(1) + "개" : NA, `최대 비중 ${p1(M.top1_pct)}`)}
          ${kpi("1년 변동성", isNum(R.vol_pct) ? R.vol_pct + "%" : NA, `기본형 ${M.rec_vol_pct ?? "-"}% · 베타 ${R.beta ?? "-"}`)}
          ${kpi("1년 최대 낙폭", isNum(R.mdd_pct) ? R.mdd_pct + "%" : NA, `지금 비중을 1년 들었다면 · 수익 ${isNum(R.ret_1y_pct) ? sgn(R.ret_1y_pct, 1) : "-"} (코스피 ${isNum(R.kospi_ret_1y_pct) ? sgn(R.kospi_ret_1y_pct, 1) : "-"})`)}
        </div>
        <div class="pgrid" style="margin-top:12px">
          <div class="pcol" data-ring><div class="pt">내 자산 배분 <span class="tmuted">섹터별 · 현금</span></div><div class="prow2">${ringMine}<div class="plegend"><div class="lgrp">
            ${myParts.map((p) => `<div class="lrow" data-k="${p.key}"><i style="background:${p.color}"></i><span>${esc(p.label)}</span><b>${p.value.toFixed(1)}%</b></div>`).join("")}</div></div></div></div>
          <div class="pcol" data-ring><div class="pt">기본형 포트폴리오 <span class="tmuted">자산 배분</span></div><div class="prow2">${ringRec}<div class="plegend"><div class="lgrp">
            ${recParts.map((p) => `<div class="lrow" data-k="${p.key}"><i style="background:${p.color}"></i><span>${esc(p.label)}</span><b>${p.value.toFixed(1)}%</b></div>`).join("")}</div></div></div></div>
        </div>
        <div class="card sec" style="margin-top:12px"><h2>⚠️ 리스크 점검 <span class="tmuted">${flags.length}건 · 기본형 규칙 기준</span></h2>
          ${flags.length ? `<ul class="flist">${flags.map((f) => `<li>${lvChip[f.level]}<b>${esc(f.title)}</b><span>${f.code ? `<a href="#/stock/${esc(f.code)}">${esc(f.text)}</a>` : esc(f.text)}</span></li>`).join("")}</ul>` : '<p class="muted">규칙에 걸리는 항목이 없습니다.</p>'}
          ${R.top_corr && R.top_corr.length ? `<p class="tiny muted" style="margin-top:8px">같이 움직이는 쌍(1년 일간 상관): ${R.top_corr.map((c) => `${esc(c.a)}↔${esc(c.b)} ${c.corr}`).join(" · ")}</p>` : ""}</div>
        <div class="card sec" style="margin-top:12px"><h2>📋 보유 종목 <span class="tmuted">${L ? "장중 가격 반영" : "장 마감 가격"} · ${esc(M.updated || "")} 기준 수량</span></h2>
          <div class="tblwrap"><table class="rank my"><thead><tr><th class="l">종목</th><th>내 비중</th><th>기본형</th><th>평가액</th><th>손익</th><th class="l">등급·점수</th><th>손절 / 1차 익절</th></tr></thead><tbody>
          ${H.map((h) => `<tr data-code="${esc(h.code)}"><td class="l"><a href="${h.in_universe ? `#/stock/${esc(h.code)}` : `https://m.stock.naver.com/domestic/stock/${esc(h.code)}`}" ${h.in_universe ? "" : 'target="_blank" rel="noopener"'}><b>${esc(h.name)}</b></a><div class="tiny muted">${esc(h.sector)} · ${n0(h.qty)}주 · 평단 ${isNum(h.avg_price) ? n0(h.avg_price) : "-"} · 현재 ${n0(h.price)} ${sgn(h.chg, 2)}</div></td>
            <td class="num">${h.w.toFixed(1)}%</td><td class="num">${h.rec_weight ? h.rec_weight.toFixed(1) + "%" : '<span class="muted">0%</span>'}</td>
            <td class="num">${won(h.value)}</td><td class="num">${isNum(h.pnl) ? `<span class="${h.pnl >= 0 ? "up" : "down"}">${h.pnl >= 0 ? "+" : ""}${Math.round(h.pnl).toLocaleString("ko-KR")}</span><div class="tiny">${sgn(h.pnl_pct, 1)}</div>` : NA}</td>
            <td class="l">${h.grade ? `${gradeText(h)} <span class="tiny">${isNum(h.total) ? h.total.toFixed(0) + "점" : ""}${h.rank ? ` · ${h.rank}위` : ""}</span>` : `<span class="muted tiny">${h.is_etf ? "ETF" : "분석 대상 밖"}</span>`}</td>
            <td class="num tiny">${isNum(h.stop) ? `<span class="${isNum(h.price) && h.price < h.stop ? "down" : ""}">${n0(h.stop)}</span>` : "-"} / ${isNum(h.tp1) ? n0(h.tp1) : "-"}</td></tr>`).join("")}</tbody></table></div></div>
        <div class="card sec" style="margin-top:12px"><h2>🔀 기본형과 다른 점</h2>
          <div class="cmpgrid"><div><div class="memo-t">섹터 비중 (총자산 대비) <span class="tmuted">내 것 − 기본형</span></div>
            ${(M.sectors || []).slice(0, 10).map((x) => { const mx = Math.max(...(M.sectors || []).map((y) => Math.max(y.mine, y.rec)), 1);
              return `<div class="dbar"><span class="dl">${esc(x.sector)}</span><span class="dtrack"><i class="m" style="width:${x.mine / mx * 100}%"></i><i class="r" style="width:${x.rec / mx * 100}%"></i></span><span class="dv ${x.diff > 0 ? "up" : x.diff < 0 ? "down" : ""}">${x.diff > 0 ? "+" : ""}${x.diff.toFixed(1)}%p</span></div>`; }).join("")}
            <div class="tiny muted" style="margin-top:6px"><i class="sw m"></i>내 것 <i class="sw r"></i>기본형</div></div>
          <div><div class="memo-t">기본형에는 있는데 내게 없는 종목</div>${(M.missing || []).length ? `<ul class="blist">${M.missing.map((x) => `<li><a href="#/stock/${esc(x.code)}">${esc(x.name)}</a> <span class="tiny muted">${esc(x.sector)} · ${(x.rec_weight || 0).toFixed(1)}%</span></li>`).join("")}</ul>` : '<p class="muted small">기본형 종목을 모두 들고 있습니다.</p>'}
            <div class="memo-t" style="margin-top:10px">겹치는 종목</div><p class="small">${(M.overlap || []).map((c) => esc((byCode[c] || {}).name || c)).join(", ") || '<span class="muted">없음</span>'}</p></div></div></div>`;
    }
    $app.innerHTML = `<h1 class="page">내 포트폴리오</h1>${body}
      <div class="card sec" style="margin-top:12px"><h2>키움증권으로 따라 사기</h2>
        <p class="small muted" style="margin:0 0 10px">내 PC에서 돌리는 프로그램이 기본형의 국내 종목을 모의투자 계좌에서 알아서 사고팝니다. 실제 돈은 주문표를 보고 직접 승인해야만 나갑니다.</p>
        <a class="chip" href="https://github.com/hunyam15-ux/club-stock-ranker/tree/main/trader#readme" target="_blank" rel="noopener">설치 방법 보기</a></div><div id="gurubox"></div>`;
    Viz.bindRing($app);
    const g = await loadGurus();
    const gb = document.getElementById("gurubox");
    if (gb) gb.innerHTML = gurusHtml(g, M);
  }
  function gurusHtml(g, M) {
    if (!g || !g.gurus || !g.gurus.length) return `<div class="card sec" style="margin-top:12px"><h2>🧓 현인들의 포트폴리오</h2><p class="muted small">SEC 13F 공시를 아직 받지 못했습니다(다음 갱신 때 자동).</p></div>`;
    const myTop5 = M && M.holdings ? M.holdings.slice(0, 5).reduce((a, h) => a + (h.weight || 0), 0) : null;
    return `<div class="card sec" style="margin-top:12px"><h2>🧓 현인들의 포트폴리오 <span class="tmuted">참고용 · SEC 13F 공시(분기, 약 45일 늦게 공개) · 미국 상장 주식만</span></h2>
      ${isNum(myTop5) ? `<p class="small">집중도 비교: 내 상위 5종목 <b>${myTop5.toFixed(0)}%</b> · ${g.gurus.filter((x) => isNum(x.top5)).map((x) => `${esc(x.name)} ${x.top5.toFixed(0)}%`).join(" · ")}</p>` : ""}
      <div class="gurus">${g.gurus.map((x) => x.error ? `<div class="guru"><div class="gh"><b>${esc(x.name)}</b><span class="tmuted">${esc(x.fund)}</span></div><p class="muted tiny">불러오지 못함</p></div>` : `
        <div class="guru"><div class="gh"><b>${esc(x.name)}</b><span class="tmuted">${esc(x.fund)}</span></div>
          <div class="tiny muted">${esc(x.style)}</div>
          <div class="gs"><span>${esc(x.period)} 기준</span><span>${x.n}종목</span><span>1위 ${x.top1}%</span><span>상위5 ${x.top5}%</span></div>
          <ul class="ghold">${x.holdings.slice(0, 8).map((h) => `<li><span class="gn">${esc(h.name)}</span><span class="gbar"><i style="width:${Math.min(100, h.pct / Math.max(1, x.top1) * 100)}%"></i></span><b>${h.pct.toFixed(1)}%</b><span class="gc ${/신규|추가/.test(h.change) ? "up" : /축소/.test(h.change) ? "down" : "muted"}">${esc(h.change)}</span></li>`).join("")}</ul>
          ${x.sold && x.sold.length ? `<div class="tiny muted">전량 매도: ${x.sold.map(esc).join(", ")}</div>` : ""}
          ${x.note ? `<div class="tiny muted">※ ${esc(x.note)}</div>` : ""}
          <a class="tiny" href="${esc(x.url)}" target="_blank" rel="noopener">${x.seed ? "출처(13F 공시 집계) →" : "EDGAR 원문 →"}</a></div>`).join("")}</div>
      ${g.gurus.some((x) => x.seed) ? `<p class="tiny muted" style="margin-top:8px">※ GitHub 서버에서 SEC 접속이 막혀, 2026년 3분기 13F 값을 옮긴 집계 사이트로 확인한 값을 씁니다(2026-12-25 확인). 다음 분기 공시(2월 중순) 후 갱신이 필요합니다.</p>` : ""}</div>`;
  }

  // ------------------------------------------------------------ 라우터
  function setNav(k) {
    document.querySelectorAll("[data-nav]").forEach((a) => a.classList.toggle("on", a.dataset.nav === k));
  }
  const stockOf = (market, code) => { const s = market === "US" ? usStock(code) : DATA.stocks.find((x) => x.code === code); return s ? { code, name: s.name, price: s.price, shares: s._sh } : null; };
  function search(q) {        // 국내·해외 통틀어 이름과 코드로 찾기: 정확히 같은 것, 앞이 같은 것, 시총이 큰 것 순
    q = q.trim().toLowerCase();
    if (!q) return [];
    const at = (s) => Math.min(...[s.code, s.name, s.eng].filter(Boolean).map((x) => { x = String(x).toLowerCase(); return x === q ? 0 : x.startsWith(q) ? 1 : x.includes(q) ? 2 : 9; }));
    const all = [...DATA.stocks.map((s) => [s, "KR", s.mcap_eok || 0]), ...((US && US.stocks) || []).map((s) => [s, "US", (s.mcap_usd || 0) * ((US.fx && US.fx.usdkrw) || 1300) / 1e8])];
    return all.map(([s, market, cap]) => ({ code: s.code, name: s.name, market, cap, at: at(s) })).filter((x) => x.at < 9).sort((a, b) => a.at - b.at || b.cap - a.cap);
  }
  const indexNow = (market) => { const rows = ((DATA.meta.index_series || {})[market === "US" ? "SPX" : "KOSPI"] || {}).rows || []; return rows.length ? rows[rows.length - 1][1] : null; };
  // 지금 새로 뽑으면 AI 가 조사할 종목(research/run.py 의 up_next 와 같은 차례): 아직 조사하지 않은 종목을 점수표 위에서부터, 같은 그룹은 하나만. 그 안에 없는 지난 추천은 따로
  function upNext(old) {
    const R = DATA.meta.research, seen = new Set(), top = [];
    if (!R) return null;
    BOARD.forEach(({ s, market }) => {
      const g = market === "KR" && s.group;
      if (top.length >= R.top || s.pick.ai || R.skip.includes(s.code) || (g && seen.has(g))) return;
      top.push({ code: s.code, name: s.name, market, score: s.pick.score });
      if (g) seen.add(g);
    });
    return { top, again: old.filter((p) => !top.some((x) => x.code === p.code) && stockOf(p.market, p.code)) };
  }
  const AI = Research({ $app, esc, isNum, sgn, won, usd, flag, fold, state, stockOf, search, indexNow, upNext, inUse: () => (DATA.meta.portfolio || {}).ai });

  function route() {
    const h = location.hash || "#/";
    Viz.Tip.hide();
    const m = h.match(/^#\/stock\/([0-9A-Z]{6})/);
    if (!state.jumpAll) window.scrollTo(0, 0);
    if (onHome()) { setNav("home"); renderHome(); return; }
    if (AI.route(h)) { setNav("ai"); return; }
    if (m) { setNav("rank"); renderStock(m[1]); return; }
    if (h.startsWith("#/sectors")) { setNav("sectors"); renderSectors(); return; }
    if (h.startsWith("#/day")) { setNav("day"); renderDay(); return; }
    if (h.startsWith("#/map")) { setNav("map"); renderMap(); return; }
    if (h.startsWith("#/my") || h.startsWith("#/rules")) { setNav("my"); renderMy(); return; }
    const u = h.match(/^#\/us\/([A-Z0-9.]+)/i);
    if (u) { setNav("rank"); renderUs(decodeURIComponent(u[1])); return; }
    if (h.startsWith("#/rank/us")) { setNav("rank"); renderUsRank(); return; }
    if (h.startsWith("#/rank")) { setNav("rank"); renderRank(); return; }
    location.hash = "#/";
  }

  load().then(async (ok) => {
    if (!ok) return;
    await Promise.all([pollLive(true), AI.init()]);
    window.addEventListener("hashchange", route);
    route();
    LIVE.timer = setInterval(() => { if (!document.hidden) pollLive(false); }, 60000);
    document.addEventListener("visibilitychange", () => { if (!document.hidden) pollLive(false); });
  });
})();
