/* AI 리서치 화면: 추천 회차 · 종목 보고서 · 리서치 탭(Claude 에게 보낼 문장과 지난 조사). 첫 화면 포트폴리오에 붙는 안내와 추천 성적도 여기서 만든다
   데이터: data/research/index.json(회차 목록) · data/research/{회차}.json. 만드는 쪽은 research/run.py
   이 사이트는 Claude 를 부르지 않는다. 주인이 Claude 앱에서 물어보면 .claude/skills/stock-research 대로 조사해 저장소에 올린다.
   글은 모두 AI 가 쓴 것이라 반드시 esc() 로 넣고, 링크는 http(s) 주소만 건다. */
"use strict";
const Research = ({ $app, esc, isNum, sgn, won, usd, flag, fold, state, stockOf, search, indexNow, upNext, inUse }) => {
  const seg = location.pathname.split("/").filter(Boolean)[0], deployed = location.hostname.endsWith("github.io") && seg;
  const repo = deployed ? `${location.hostname.split(".")[0]}/${seg}` : "hunyam15-ux/club-stock-ranker";
  const EDS = {}, PICK = {};
  let INDEX = [], GRADES = {};
  const PARTS = [["earn", "실적 전망"], ["price", "가격 부담"], ["risk", "위험"], ["plan", "앞으로의 일정"]];      // collector/aipicks.py 의 PARTS

  // ------------------------------------------------------------ 데이터
  async function read(url, ms) {
    const c = new AbortController(), t = setTimeout(() => c.abort(), ms);
    try { const r = await fetch(url, { cache: "no-store", signal: c.signal }); return r.ok ? await r.json() : null; } catch (e) { return null; } finally { clearTimeout(t); }
  }
  // 조사가 끝나면 main 브랜치에 바로 올라간다. 거기서 먼저 읽어 사이트를 다시 배포하지 않아도 보이게 하고, 못 읽으면 배포된 파일을 쓴다
  const get = async (name) => (deployed && await read(`https://raw.githubusercontent.com/${repo}/main/site/data/research/${name}`, 5000)) || read(`data/research/${name}`, 20000);
  async function init() { const [a, b] = await Promise.all([get("index.json"), get("grades.json")]); INDEX = (a || {}).editions || []; GRADES = (b || {}).stocks || {}; }      // grades.json: 네 항목을 보고서에 함께 적기 전의 조사를 나중에 채점한 것
  const edition = async (id) => EDS[id] || (EDS[id] = await get(`${id}.json`));

  // ------------------------------------------------------------ 표기
  const ACT = { split: ["ok", "나눠서 사기"], wait: ["wt", "기다리기"] }, CONV = { high: "확신 높음", mid: "확신 보통", low: "확신 낮음" };
  const STANCE = { buy: ["ok", "사도 좋음"], wait: ["wt", "기다리기"], avoid: ["no", "피하기"] };
  const VOTE = { support: ["ok", "찬성"], conditional: ["wt", "조건부 찬성"], oppose: ["no", "반대"] };
  const CHECK = { data: ["ok", "받은 자료와 숫자 일치"], page: ["ok", "원문에서 숫자 확인"], link: ["", "출처만 표시"], nofind: ["no", "원문에서 숫자를 못 찾음"] };
  const badge = ([cls, text]) => `<span class="ac ${cls}">${text}</span>`;
  const day = (s) => {
    const m = /^(\d{4})-(\d\d)-(\d\d)/.exec(s || "");
    if (m) return `${m[1]}.${+m[2]}.${+m[3]}`;
    const d = new Date(s || NaN);
    return isNaN(d) ? String(s || "") : `${d.getFullYear()}.${d.getMonth() + 1}.${d.getDate()}`;
  };
  const model = (m) => { const x = /^claude-([a-z]+)-(\d+)(?:-(\d+))?$/.exec(m || ""); return x ? `Claude ${x[1][0].toUpperCase()}${x[1].slice(1)} ${x[2]}${x[3] ? "." + x[3] : ""}` : String(m || "AI"); };
  const models = (e) => e.made_by.models.map(model).join(" · ") || "AI";
  const price = (market, v) => (market === "US" ? usd(v) : won(v));
  const link = (url, text, title) => {
    let u; try { u = new URL(url); } catch (e) { return esc(text); }
    return /^https?:$/.test(u.protocol) ? `<a href="${esc(u.href)}" target="_blank" rel="noopener noreferrer"${title ? ` title="${esc(title)}"` : ""}>${esc(text)}</a>` : esc(text);
  };
  const host = (url) => { try { return new URL(url).hostname.replace(/^www\./, ""); } catch (e) { return "출처"; } };
  const n0 = (v) => Number(v || 0).toLocaleString("ko-KR");
  const list = (rows) => `<ul class="blist">${rows.map((t) => `<li>${esc(t)}</li>`).join("")}</ul>`;
  const loose = (L) => ((L || []).length ? `<p class="tiny ai-loose">이 글에서 근거를 확인하지 못한 숫자: ${esc(L.join(", "))}</p>` : "");
  const num = (e) => e.checks.data + e.checks.page + e.checks.nofind;      // 숫자가 든 근거

  // 추천가와 지금 가격. 액면분할처럼 주식 수가 크게 바뀌었으면 견줄 수 없다
  function since(p, end) {       // end: 뺀 날의 가격과 주식 수. 없으면 지금
    const s = end || stockOf(p.market, p.code);
    if (!s || !isNum(s.price) || !isNum(p.price)) return null;
    const r = isNum(s.shares) && isNum(p.shares) ? s.shares / p.shares : 1;
    return { now: s.price, pct: r > 1.3 || r < 0.77 ? null : (s.price / p.price - 1) * 100 };
  }
  const sinceText = (p, word = "추천") => { const x = since(p); return !x ? `${word} 때 ${esc(p.price_text)}` : x.pct === null ? "주식 수가 바뀌어 비교하지 않음" : `${word} 뒤 ${sgn(x.pct, 1)}`; };
  const nowPrice = (p) => { const x = since(p); return x ? price(p.market, x.now) : esc(p.price_text); };
  const mark = (e, p) => { PICK[`${e.id}|${p.code}`] = p; return `${esc(e.id)}|${esc(p.code)}`; };
  function refresh() {        // 장중 시세가 오면 가격만 바꾼다
    $app.querySelectorAll("[data-now]").forEach((el) => { el.innerHTML = nowPrice(PICK[el.dataset.now]); });
    $app.querySelectorAll("[data-since]").forEach((el) => { el.innerHTML = sinceText(PICK[el.dataset.since], el.dataset.word); });
  }
  const bindFolds = () => $app.querySelectorAll("details[data-fold]").forEach((d) => d.addEventListener("toggle", () => { d.open ? state.open.add(d.dataset.fold) : state.open.delete(d.dataset.fold); }));

  // ------------------------------------------------------------ 추천 회차
  function pickCard(e, p, i) {
    const k = mark(e, p), act = ACT[p.action] || ACT.wait, c = (e.stocks[p.code] || {}).conflict, used = inUse(), x = used && used.id === e.id && used.picks.find((q) => q.code === p.code);
    return `<article class="pick ai">
      <div class="pick-h"><div class="pick-title"><span class="rkb">${i + 1}</span><div><h3>${esc(p.name)}</h3><span class="tiny muted">${flag(p.market)}${esc(p.sector)}</span></div></div>
        <div class="pick-price"><b data-now="${k}">${nowPrice(p)}</b><span class="tiny muted" data-since="${k}" data-word="추천">${sinceText(p)}</span></div></div>
      <div class="ai-tags">${badge(act)}<span class="tag">${CONV[p.conviction] || ""}</span><span class="tag">${esc(p.horizon)}</span>${isNum(p.rank) ? `<span class="tag">점수표 ${n0(p.rank)}위 · ${p.score.toFixed(0)}점</span>` : ""}${x && x.weight ? `<span class="tag">기본형 ${x.weight.toFixed(1)}%</span>` : ""}</div>
      <p class="ai-one">${esc(p.one_line)}</p>
      <dl class="ai-dl"><dt>고른 이유</dt><dd>${esc(p.why)}</dd><dt>걱정</dt><dd>${esc(p.worry)}</dd><dt>${p.action === "split" ? "사는 방법" : "살 조건"}</dt><dd>${esc(p.entry)}</dd></dl>${loose(p.unchecked)}
      ${c ? '<p class="tiny muted ai-con">앤트로픽(Claude를 만든 회사) 지분이 있거나 사기로 한 회사입니다.</p>' : ""}
      <a class="more" href="#/ai/${esc(e.id)}/${esc(p.code)}">근거와 출처 보기</a></article>`;
  }
  const row = (href, name, text, tag = "") => `<a class="ai-row" href="${esc(href)}"><b>${esc(name)}</b><span>${tag}${esc(text)}</span><i></i></a>`;
  const stockHref = (x) => `#/${x.market === "US" ? "us" : "stock"}/${x.code}`;

  const when = (e) => Date.parse(e.at.replace(" KST", "+09:00").replace(" ", "T"));
  const newest = () => INDEX.find((e) => e.kind === "picks" && !e.ask);
  // 기본형에 쓰는 추천이 아직 안 들어갔거나 오래됐을 때의 안내. used: 포트폴리오를 계산할 때 쓴 추천
  function notice(used) {
    const e = newest(), age = e && Math.floor((Date.now() - when(e)) / 864e5), again = '<a href="#/ai?new">새로 뽑기</a>';
    const text = !e ? "" : !used || used.id !== e.id ? `${day(e.at)}에 새로 뽑은 추천은 다음 갱신 때 점수에 반영됩니다. <a href="#/ai/${esc(e.id)}">먼저 보기</a>`
      : used.old ? `AI 추천은 조사한 지 ${age}일이 지나 점수에서 뺐습니다. ${again}`
      : age >= 10 ? `AI 추천은 조사한 지 ${age}일이 지났습니다. 그 사이 나온 실적과 뉴스는 들어 있지 않습니다. ${again}` : "";
    return text && `<div class="banner" style="margin:0 0 14px">${text}</div>`;
  }
  // 조사할 종목을 정한 방법. 2027-01-01 회차까지는 여섯 기준으로 추린 뒤 Claude 가 골랐고(shortlist), 그 뒤로는 점수표 위에서부터 차례로 들어간다
  function chosen(e) {
    const F = e.funnel, all = `국내 ${n0(F.kr)}종목과 미국 ${n0(F.us)}종목`;
    if (isNum(F.shortlist)) return {
      lead: `${all}의 숫자를 견줘 ${n0(F.shortlist)}개를 추리고, 그중 ${F.deep}개는 실적 발표와 뉴스를 찾아 읽었습니다.`,
      path: `${n0(F.kr + F.us)}종목 → ${n0(F.shortlist)} → ${F.deep} → ${F.picks}`, out: "처음에 뺀 종목",
      steps: [["숫자로 추리기", `${all} 가운데 크기·적자 같은 기본 조건을 통과한 ${n0(F.eligible)}종목${e.ask ? "을 모두 후보로 둡니다. 주제가 있으면 여섯 기준으로 거르지 않습니다." : `에서, 아래 여섯 기준의 상위 ${(e.previous || []).length ? "종목과 지난 추천을 합쳐 " : ""}${F.shortlist}종목을 남깁니다. 여기까지는 계산만 합니다.`}`],
        ["조사할 종목 정하기", `Claude가 ${F.shortlist}종목의 숫자를 견줘 ${F.deep}종목과 꼭 확인할 질문을 정합니다.`]] };
    const line = ["점수로 줄 세우기", `${all}을 같은 기준의 점수로 한 줄로 세웁니다. 작은 회사도 함께 들어 있습니다.`], path = `${n0(F.kr + F.us)}종목 → 점수 순서로 ${F.deep} → ${F.picks}`, out = "주제에 맞지만 넘긴 종목";
    if (e.ask) return { lead: `${all}을 점수 순서로 세우고, 위에서부터 주제에 맞는 ${F.deep}종목의 실적 발표와 뉴스를 찾아 읽었습니다.`, path, out,
      steps: [line, ["조사할 종목 정하기", `Claude가 위에서부터 ${n0(F.listed)}종목을 보며 주제에 맞는 종목을 차례로 고르고, 꼭 확인할 질문을 정합니다.`]] };
    return { lead: `${all}을 점수 순서로 세우고, 위에서부터 ${F.top}종목${F.again ? `과 지난 추천 ${F.again}종목` : ""}${F.deep < F.top + (F.again || 0) ? ` 가운데 ${F.deep}종목` : ""}의 실적 발표와 뉴스를 찾아 읽었습니다.`, path, out,
      steps: [line, ["조사할 종목 정하기", `위에서부터 ${F.fresh ? "아직 조사하지 않은 " : ""}${F.top}종목${F.again ? `에, 그 안에 없는 지난 추천 ${F.again}종목을 더합니다` : "을 차례로 정합니다"}. 같은 그룹은 점수가 가장 높은 하나만 봅니다. Claude는 종목을 고르지 않고 확인할 질문만 정합니다.`]] };
  }
  function editionHtml(e) {
    const F = e.funnel, M = e.market, top = (newest() || {}).id === e.id, C = chosen(e);
    const how = `<ol class="steps4 six">
        ${C.steps.map(([t, d], i) => `<li><b>${i + 1}. ${t}</b><span>${d}</span></li>`).join("")}
        <li><b>3. 찾아 읽기</b><span>종목마다 실적 발표·공시·뉴스를 검색해 사야 할 이유와 사면 안 될 이유를 모두 씁니다.</span></li>
        <li><b>4. 따로 검토하기</b><span>검토자 역할을 맡은 Claude가 가장 약한 근거와 빠뜨린 위험을 지적합니다.</span></li>
        <li><b>5. 최종 결정</b><span>조사와 검토를 모두 읽고 고릅니다. 살 만한 종목이 적으면 적게 고릅니다.</span></li>
        <li><b>6. 숫자 대조</b><span>코드가 출처를 다시 열어 숫자가 정말 있는지 확인합니다. 근거가 없는 주장은 지웁니다.</span></li></ol>
      ${e.ask || !e.lenses ? "" : `<div class="memo-t" style="margin-top:20px">숫자로 추릴 때 본 여섯 기준</div>
      <dl class="ai-dl wide">${Object.values(e.lenses).map((l) => `<dt>${esc(l.name)}</dt><dd>${esc(l.desc)}</dd>`).join("")}</dl>`}
      <div class="memo-t" style="margin-top:20px">이번 회차의 기록</div>${madeBy(e)}`;
    const old = e.previous || [], out = (e.passed || []).filter((x) => x.why);
    return `<section class="ai-top"><div class="kick">${esc(models(e))}이 고른 종목 · ${day(e.at)} 조사</div>
        ${e.ask ? `<p class="ai-ask">요청한 주제: ${esc(e.ask)}</p>` : ""}<h1>${esc(e.headline)}</h1>
        <p>${C.lead} 숫자가 든 근거 ${num(e)}건은 코드가 출처와 다시 대조했습니다.</p></section>
      ${top ? notice(inUse()) : ""}
      <div class="picks">${e.picks.map((p, i) => pickCard(e, p, i)).join("")}</div>
      ${e.picks.length ? "" : '<div class="card sec"><p class="muted">이번에는 살 만하다고 볼 종목을 찾지 못했습니다.</p></div>'}
      ${old.length ? `<div class="sec-h"><h2>지난 추천은 어떻게 됐나</h2></div><div class="ai-rows">${old.map((x) => row(e.stocks[x.code] ? `#/ai/${e.id}/${x.code}` : stockHref(x), x.name, x.why, badge(x.verdict === "keep" ? ["ok", "유지"] : ["no", "뺌"]))).join("")}</div>` : ""}
      ${e.dropped.length ? `<div class="sec-h"><h2>조사했지만 고르지 않은 종목</h2></div><div class="ai-rows">${e.dropped.map((x) => row(e.stocks[x.code] ? `#/ai/${e.id}/${x.code}` : stockHref(x), x.name, x.why)).join("")}</div>` : ""}
      <div class="folds" style="margin-top:20px">
        ${top ? recordFold() : ""}
        ${fold("ai-how", "어떻게 골랐나", C.path, how)}
        ${fold("ai-mkt", "시장은 이렇게 봤습니다", M.kospi ? esc(M.kospi.text.split(", ").slice(2, 3).map((t) => "코스피 " + t).join("")) : "", `<p class="ai-p">${esc(e.market_read)}</p><p class="ai-p"><b>함께 흔들리는 종목</b> ${esc(e.overlap)}</p>
          <dl class="ai-dl wide">${Object.values(M).map((x) => `<dt>${esc(x.label)}</dt><dd>${esc(x.text)}</dd>`).join("")}</dl>`)}
        ${(e.gaps || []).length ? fold("ai-gap", "확인하지 못한 것", `${e.gaps.length}가지`, list(e.gaps)) : ""}
        ${out.length ? fold("ai-out", C.out, `${out.length}종목과 이유`, `<div class="ai-rows in">${out.map((x) => row(stockHref(x), x.name, x.why)).join("")}</div>`) : ""}
      </div>`;
  }
  function madeBy(e) {
    const m = e.made_by, c = e.checks;
    return list([`${models(e)}, 웹 검색 ${n0(m.searches)}번. 주가와 재무 숫자는 ${e.data_at} 기준입니다.`,
      `근거 ${num(e) + c.link}건 가운데 받은 자료와 숫자가 맞은 것 ${c.data}건, 원문을 열어 숫자를 확인한 것 ${c.page}건, 출처만 표시한 것 ${c.link}건, 원문에서 숫자를 못 찾은 것 ${c.nofind}건입니다. 근거가 없어 지운 주장은 ${c.dropped.length}건입니다.`,
      m.separate_review ? "독립 검토는 조사 과정을 보지 않은 다른 Claude가 자료와 조사서만 읽고 했습니다." : "독립 검토는 조사한 Claude가 역할만 바꿔 했습니다. 남이 한 검토보다 너그러울 수 있습니다.",
      "Claude를 만든 앤트로픽은 추천과 조사에서 뺍니다. 앤트로픽 지분이 있거나 사기로 한 회사는 보고서에 그렇다고 적습니다.",
      "코드는 숫자가 출처에 있는지만 봅니다. 해석이 맞는지는 출처를 열어 직접 확인하세요."]);
  }

  // ------------------------------------------------------------ 성적: 추천한 날부터 지금까지를 같은 기간 지수와 비교
  function recordFold() {
    const E = INDEX.filter((e) => e.kind === "picks" && !e.ask);
    if (!E.length) return "";
    const R = E.flatMap((e, i) => e.picks.map((p) => {
      const gone = (x) => (x.previous || []).find((q) => q.code === p.code && q.verdict === "drop" && isNum(q.price));
      const cut = E.slice(0, i).reverse().find(gone), b = e.bench[p.market], last = cut ? (cut.bench[p.market] || {}).value : indexNow(p.market);
      return { e, p, x: since(p, cut && gone(cut)), b: b && isNum(last) ? (last / b.value - 1) * 100 : null, cut };
    }));
    const B = R.filter((r) => r.p.action === "split" && r.x && isNum(r.x.pct) && isNum(r.b)), avg = (f) => B.reduce((a, r) => a + f(r), 0) / B.length;
    const fresh = E.length === 1 && Date.now() - when(E[0]) < 7 * 864e5;
    const sub = fresh ? "첫 회차라 아직 이릅니다" : B.length ? `나눠서 사기 ${B.length}건 평균 ${sgn(avg((r) => r.x.pct), 1)} · 같은 기간 지수 ${sgn(avg((r) => r.b), 1)}` : "아직 없습니다";
    return fold("ai-rec", "AI 추천 성적", sub, `<div class="tblwrap"><table class="mini bt fit"><thead><tr><th>종목</th><th class="mh">추천한 날</th><th>추천가</th><th>지금·뺀 날</th><th>수익</th><th>지수</th></tr></thead><tbody>
      ${R.map(({ e, p, x, b, cut }) => `<tr><td><a href="#/ai/${esc(e.id)}/${esc(p.code)}">${esc(p.name)}</a>${p.action === "split" ? "" : ' <span class="tiny muted">기다리기</span>'}${cut ? ` <span class="tiny muted">${day(cut.at)}에 뺌</span>` : ""}</td><td class="num mh">${day(e.at)}</td><td class="num">${esc(p.price_text)}</td>
        <td class="num">${x ? price(p.market, x.now) : "-"}</td><td class="num">${x && isNum(x.pct) ? sgn(x.pct, 1) : "-"}</td><td class="num">${isNum(b) ? sgn(b, 1) : "-"}</td></tr>`).join("")}</tbody></table></div>
      <ul class="blist small" style="margin-top:10px"><li>추천가는 조사한 날 받은 마지막 가격입니다. 지수는 국내 종목이면 코스피, 미국 종목이면 S&P500입니다.</li><li>'기다리기'는 사라고 한 것이 아니라 평균에서 뺐습니다. 뺀 종목은 뺀 날 가격까지만 계산합니다. 환율·배당·수수료·세금은 계산하지 않았습니다.</li>
        <li>한 번 올린 추천은 고치거나 지우지 않습니다. <a href="https://github.com/${esc(repo)}/commits/main/site/data/research" target="_blank" rel="noopener">GitHub 기록</a>에서 확인할 수 있습니다.</li></ul>`);
  }

  // ------------------------------------------------------------ 종목 보고서
  function refs(c, facts) {
    const k = CHECK[c.check], web = (c.web || []).map((w) => link(w.url, `${host(w.url)}${w.age ? " " + day(w.age) : ""}`, w.title)), data = (c.data || []).filter((d) => facts[d]).map((d) => `<span>${esc(facts[d].label)} ${esc(facts[d].text)}</span>`);
    return k ? `<div class="ai-src"><i class="${k[0]}">${k[1]}</i>${[...web, ...data].join("")}</div>` : "";
  }
  // 네 항목의 점수. own: 독립 검토자가 보고서와 함께 매긴 것, late: 나중에 보고서만 읽고 매긴 것
  function gradesHtml(own, late) {
    const g = own || late;
    return !g ? "" : `<div class="card sec ai-gap"><h2>네 항목 점수 <span class="muted">3점이 보통, 높을수록 좋은 쪽</span></h2><div class="gr4">${PARTS.filter(([k]) => g[k]).map(([k, l]) => { const n = Number(g[k].n) || 0; return `<div class="${n > 3 ? "hi" : n < 3 ? "lo" : ""}"><span>${l}</span><b>${n}<small> / 5</small></b><i>${[1, 2, 3, 4, 5].map((i) => `<u class="${i <= n ? "on" : ""}"></u>`).join("")}</i><p>${esc(g[k].why)}</p></div>`; }).join("")}</div>
      <p class="tiny muted" style="margin:12px 0 0">${own ? "독립 검토에서 보고서를 읽고 매긴 점수입니다." : "이 보고서가 나온 뒤에 Claude가 보고서 내용만 다시 읽고 매긴 점수입니다."} 점수표의 AI 점수에 들어갑니다.</p></div>`;
  }
  async function report(id, code) {
    const at = location.hash;
    $app.innerHTML = '<p class="loading">보고서를 불러오는 중…</p>';
    const e = await edition(id), s = e && e.stocks[code];
    if (location.hash !== at) return;
    if (!s) { $app.innerHTML = `<div class="card sec" style="margin-top:16px"><p class="muted">조사 보고서를 찾지 못했습니다. <a href="#/ai">지난 조사 목록</a></p></div>`; return; }
    const d = s.dossier, r = s.review, pick = e.picks.find((p) => p.code === code), no = (e.dropped || []).find((x) => x.code === code), k = mark(e, s), word = pick ? "추천" : "조사";
    const claims = (L, none) => (L.length ? `<div class="ai-claims">${L.map((c) => `<div><h3>${esc(c.title)}</h3><p>${esc(c.text)}</p>${refs(c, s.facts)}</div>`).join("")}</div>` : `<p class="muted small">${none}</p>`);
    const verdict = pick ? `${badge(ACT[pick.action] || ACT.wait)}<span class="tag">${CONV[pick.conviction] || ""}</span><span class="tag">${esc(pick.horizon)}</span>` : badge(no ? ["no", "고르지 않음"] : STANCE[d.stance] || STANCE.wait);
    const more = e.kind === "stock" ? Object.entries(e.stocks).filter(([c]) => c !== code) : [], miss = e.kind === "stock" ? e.dropped || [] : [];
    $app.innerHTML = `<a class="back" href="${e.kind === "picks" ? `#/ai/${esc(id)}` : "#/ai"}">← ${e.kind === "picks" ? `${day(e.at)} 조사` : "리서치"}</a>
      ${more.length ? `<div class="ai-names"><small>함께 조사한 종목</small>${more.map(([c, x]) => `<a href="#/ai/${esc(id)}/${esc(c)}">${esc(x.name)}</a>`).join("")}</div>` : ""}
      ${miss.length ? `<div class="banner" style="margin:0 0 14px">${miss.map((x) => `${esc(x.name)}: ${esc(x.why)}`).join("<br>")}</div>` : ""}
      <div class="card"><div class="dhead"><div><h1>${esc(s.name)}</h1><div class="meta">${esc(code)} · ${s.market === "US" ? "미국" : "국내"} ${esc(s.exchange)} · ${esc(s.sector)}${isNum(s.rank) ? ` · 조사할 때 점수표 ${n0(s.rank)}위(${s.score.toFixed(0)}점)` : ""}</div></div>
          <div class="dprice"><div class="p" data-now="${k}">${nowPrice(s)}</div><div class="small muted" data-since="${k}" data-word="${word}">${sinceText(s, word)}</div></div></div>
        <div class="ai-verdict"><div class="ai-tags">${verdict}</div><p class="ai-one">${esc(d.conclusion)}</p>
          ${pick ? `<dl class="ai-dl"><dt>고른 이유</dt><dd>${esc(pick.why)}</dd><dt>걱정</dt><dd>${esc(pick.worry)}</dd><dt>${pick.action === "split" ? "사는 방법" : "살 조건"}</dt><dd>${esc(pick.entry)}</dd></dl>` : no ? `<dl class="ai-dl"><dt>뺀 이유</dt><dd>${esc(no.why)}</dd></dl>` : ""}${loose([...new Set([...(d.unchecked || []), ...((pick || {}).unchecked || [])])])}</div></div>
      ${s.conflict ? '<div class="banner">알려 드립니다. 이 회사는 앤트로픽의 지분이 있거나 사기로 한 회사입니다. 앤트로픽은 이 조사를 쓴 Claude를 만든 회사라서, 좋은 평가가 나와도 그 점을 감안해서 보세요.</div>' : ""}
      ${gradesHtml((r || {}).grades, (GRADES[id] || {})[code])}
      <div class="card sec ai-gap"><h2>어떤 회사인가</h2><p class="ai-p">${esc(d.business)}</p></div>
      <div class="grid2"><div class="card sec"><h2 class="good">살 이유</h2>${claims(d.bull, "확인된 근거가 없습니다.")}</div><div class="card sec"><h2 class="bad">사지 않을 이유</h2>${claims(d.bear, "확인된 근거가 없습니다.")}</div></div>
      <div class="grid2"><div class="card sec"><h2>지금 값은 싼가</h2>${d.valuation ? `<p class="ai-p">${esc(d.valuation.text)}</p>${refs(d.valuation, s.facts)}` : '<p class="muted small">확인된 근거가 없습니다.</p>'}</div>
        <div class="card sec"><h2>조사하며 답한 질문</h2><div class="ai-claims">${d.answers.map((a) => `<div><h3>${esc(a.q)}</h3><p>${esc(a.a)}</p>${refs(a, s.facts)}</div>`).join("")}</div></div></div>
      <div class="grid2"><div class="card sec"><h2>앞으로 볼 일정</h2>${d.catalysts.length ? `<div class="ai-claims">${d.catalysts.map((c) => `<div><h3>${esc(c.when)}</h3><p>${esc(c.what)}</p>${refs(c, s.facts)}</div>`).join("")}</div>` : '<p class="muted small">날짜가 정해진 일정을 찾지 못했습니다.</p>'}</div>
        <div class="card sec"><h2>이렇게 되면 생각을 바꿉니다</h2>${list(d.breakers)}${d.unknown.length ? `<h2 style="margin-top:22px">확인하지 못한 것</h2>${list(d.unknown)}` : ""}</div></div>
      ${r ? `<div class="card sec ai-gap"><h2>독립 검토 <span class="muted">조사와 다른 역할을 맡은 Claude의 지적</span></h2><div class="ai-tags" style="margin-top:0">${badge(VOTE[r.stance] || VOTE.conditional)}<span class="tag">조사 신뢰도 ${Number(r.reliability) || "-"} / 5</span></div>
        <dl class="ai-dl wide"><dt>가장 약한 근거</dt><dd>${esc(r.hole)}</dd><dt>빠뜨린 위험</dt><dd>${esc(r.missed)}</dd><dt>${r.stance === "conditional" ? "찬성 조건" : "의견"}</dt><dd>${esc(r.condition)}</dd></dl></div>` : ""}
      <div class="folds" style="margin-top:12px">${fold("ai-facts", "Claude가 받은 숫자 자료", `${Object.keys(s.facts).length}가지 · ${esc(e.data_at)}`, `<dl class="ai-dl wide">${Object.values(s.facts).map((f) => `<dt>${esc(f.label)}</dt><dd>${esc(f.text)}</dd>`).join("")}</dl>`)}
        ${fold("ai-made", "이 보고서를 만든 방법", esc(models(e)), madeBy(e))}</div>
      <p class="hlinks" style="margin-bottom:26px"><a href="${stockHref(s)}">차트와 재무 보기</a><a href="#/ai?${esc(code)}">다시 물어보기</a></p>`;
    bindFolds();
  }

  // ------------------------------------------------------------ 리서치 탭: Claude 에게 보낼 문장 + 지난 조사
  const sentence = (theme, sel, text) => (theme ? `추천 종목을 새로 뽑아서 매수 레이더에 올려줘.${text && `\n주제: ${text}`}`
    : `다음 종목을 조사해서 매수 레이더에 올려줘: ${sel.map((s) => `${s.name}(${s.code})`).join(", ")}${text && `\n궁금한 점: ${text}`}`);
  function names(e, label, picked) {
    const L = e.studied.filter((s) => e.picks.some((p) => p.code === s.code) === picked);
    return L.length ? `<div class="ai-names">${label ? `<small>${label}</small>` : ""}${L.map((s) => `<a href="#/ai/${esc(e.id)}/${esc(s.code)}">${esc(s.name)}</a>`).join("")}</div>` : "";
  }
  // 주제 없이 새로 뽑으면 조사할 종목을 미리 보여 준다
  function nextHtml() {
    const N = upNext((newest() || {}).picks || []), name = (x) => `<a href="${esc(stockHref(x))}">${esc(x.name)}${isNum(x.score) ? ` <span class="muted">${x.score.toFixed(0)}점</span>` : ""}</a>`;
    return !N || !N.top.length ? "" : `<div class="ai-names next"><small>지금 새로 뽑으면 조사할 종목: 아직 조사하지 않은 종목 가운데 점수가 높은 ${N.top.length}종목</small>${N.top.map(name).join("")}</div>
      ${N.again.length ? `<div class="ai-names next"><small>그리고 지난 추천을 다시 봅니다</small>${N.again.map(name).join("")}</div>` : ""}`;
  }
  async function page(pre) {       // pre: 미리 골라 둘 종목코드, 또는 new(새로 뽑기)
    const first = pre && (stockOf("KR", pre) || stockOf("US", pre)), sel = first ? [{ code: first.code, name: first.name }] : [];
    let theme = pre === "new";
    $app.innerHTML = `<section class="ai-top"><div class="kick">리서치</div><h1>궁금한 종목을 Claude에게 물어보세요</h1>
        <p>추천과 같은 방식으로 실적 발표와 뉴스를 찾아 읽고, 살 이유와 사지 않을 이유를 출처와 함께 정리해 여기에 올립니다.</p></section>
      <div class="card sec ai-form"><div class="chips seg"><button class="chip" data-t="0">종목 조사</button><button class="chip" data-t="1">새로 뽑기</button></div><div id="aif"></div></div>
      <div class="sec-h"><h2>지난 조사</h2><span class="muted small">${INDEX.length}건</span></div>
      <div class="ai-hist">${INDEX.map((e) => `<div class="card sec"><div class="ai-tags" style="margin-top:0"><span class="ac bk">${e.kind === "picks" ? (e.ask ? "주제 추천" : "추천") : "종목 조사"}</span><span class="tag">${day(e.at)}</span></div>
          <h3>${esc(e.headline)}</h3>${e.ask ? `<p class="small muted">${e.kind === "picks" ? "주제" : "질문"}: ${esc(e.ask)}</p>` : ""}
          ${names(e, "고른 종목", true)}${names(e, e.kind === "picks" ? "조사만 한 종목" : "", false)}${e.kind === "picks" ? `<p class="hlinks"><a href="#/ai/${esc(e.id)}">이 회차 전체 보기</a></p>` : ""}</div>`).join("") || '<div class="card sec"><p class="muted">아직 조사한 기록이 없습니다.</p></div>'}</div>`;
    const box = document.getElementById("aif");
    const draw = () => {
      $app.querySelectorAll("[data-t]").forEach((b) => b.classList.toggle("on", !!+b.dataset.t === theme));
      box.innerHTML = (theme ? `<label>주제 <span class="muted">적지 않으면 점수에 반영할 추천을 새로 뽑습니다</span><input id="aiw" maxlength="200" placeholder="예: 배당을 많이 주는 국내 종목"></label>${nextHtml()}<p class="small muted">주제를 적으면 점수표 위에서부터 주제에 맞는 종목을 골라 조사합니다.</p>`
        : `<label>종목 이름이나 코드 <span class="muted">최대 3개</span><input id="aiq" type="search" autocomplete="off" placeholder="예: SK하이닉스, MU"></label><div id="ais"></div><div class="ai-names" id="aic"></div>
           <label>궁금한 점 <span class="muted">적지 않아도 됩니다</span><input id="aiw" maxlength="300" placeholder="예: 메모리 가격이 꺾였나?"></label>`)
        + `<div class="ai-say"><small>Claude에게 보낼 문장</small><p id="aisay"></p></div><button class="chip on" id="aigo"></button>
          <ol class="steps4 six"><li><b>1. 문장 복사</b><span>문장을 고치거나 직접 말로 물어봐도 됩니다.</span></li>
            <li><b>2. Claude에 붙여 넣기</b><span>PC의 Claude 앱에서 Code 탭을 누르고, club-stock-ranker 폴더를 골라 보냅니다.</span></li>
            <li><b>3. 결과 보기</b><span>Claude가 조사해서 GitHub에 올리면, 몇 분 뒤 아래 목록에 나타납니다. ${theme ? "주제 없이 뽑은 추천은 30분쯤 뒤 첫 화면의 점수와 포트폴리오에도 반영됩니다." : "결론은 30분쯤 뒤 점수와 포트폴리오에도 반영됩니다."}</span></li></ol>
          <p class="small muted">${theme ? "새로 뽑기는 여러 종목을 조사하므로 오래 걸리고 Claude 사용량도 많이 씁니다. " : ""}API 요금은 없고, 쓰고 있는 Claude 요금제의 사용량을 씁니다. 결과는 사이트 주인의 Claude에서만 올라가고, ${theme ? "주제" : "궁금한 점"}에 쓴 글도 함께 공개됩니다.</p>`;
      const go = document.getElementById("aigo"), say = document.getElementById("aisay"), w = document.getElementById("aiw"), q = document.getElementById("aiq"), hits = document.getElementById("ais");
      const update = () => {
        const ok = theme || sel.length > 0;
        say.textContent = ok ? sentence(theme, sel, w.value.trim()) : "종목을 고르면 여기에 문장이 나타납니다.";
        say.classList.toggle("muted", !ok);
        go.disabled = !ok;
        go.textContent = "문장 복사";
        if (theme) return;
        document.getElementById("aic").innerHTML = sel.map((s, i) => `<button data-x="${i}">${esc(s.name)} ✕</button>`).join("");
        document.querySelectorAll("[data-x]").forEach((b) => b.addEventListener("click", () => { sel.splice(+b.dataset.x, 1); update(); }));
      };
      w.addEventListener("input", update);
      go.addEventListener("click", async () => {
        try { await navigator.clipboard.writeText(say.textContent); go.textContent = "복사했습니다"; } catch (e) {     // 복사를 막은 브라우저에서는 글을 선택해 준다
          getSelection().selectAllChildren(say);
          go.textContent = "선택한 문장을 복사해 주세요";
        }
      });
      if (q) q.addEventListener("input", () => {
        const L = search(q.value).filter((s) => !sel.some((x) => x.code === s.code)).slice(0, 6);
        hits.innerHTML = L.map((s, i) => `<button data-i="${i}">${flag(s.market)}<b>${esc(s.name)}</b> <span class="muted">${esc(s.code)}</span></button>`).join("") || (q.value.trim() ? '<p class="small muted">자료에 있는 종목이 아닙니다.</p>' : "");
        hits.querySelectorAll("[data-i]").forEach((b) => b.addEventListener("click", () => { if (sel.length < 3) sel.push(L[+b.dataset.i]); q.value = ""; hits.innerHTML = ""; update(); q.focus(); }));
      });
      update();
    };
    $app.querySelectorAll("[data-t]").forEach((b) => b.addEventListener("click", () => { theme = !!+b.dataset.t; draw(); }));
    draw();
  }
  async function old(id) {
    const at = location.hash;
    $app.innerHTML = '<p class="loading">불러오는 중…</p>';
    const e = await edition(id);
    if (location.hash !== at) return;
    if (e && e.kind === "stock") { location.replace(`#/ai/${id}/${Object.keys(e.stocks)[0]}`); return; }
    $app.innerHTML = `<a class="back" href="#/ai">← 지난 조사</a>${e ? editionHtml(e) : '<div class="card sec"><p class="muted">이 회차를 찾지 못했습니다.</p></div>'}`;
    bindFolds();
  }
  // 종목 화면에 붙는 안내: 조사한 적이 있으면 AI 의 결론과 보고서로, 없으면 물어볼 문장을 만드는 화면으로
  function badgeFor(code) {
    const e = INDEX.find((x) => x.studied.some((s) => s.code === code));
    if (!e) return `<a class="ai-link" href="#/ai?${esc(code)}"><b>Claude에게 물어보기</b> 실적 발표와 뉴스를 찾아 보고서를 만듭니다</a>`;
    const p = e.picks.find((x) => x.code === code), v = p ? ACT[p.action] || ACT.wait : e.kind === "picks" ? ["no", "고르지 않음"] : null;
    return `<a class="ai-link" href="#/ai/${esc(e.id)}/${esc(code)}"><b>AI 조사 보고서</b> ${v ? badge(v) : ""} ${day(e.at)}</a>
      <p class="tiny muted" style="margin:6px 0 0">점수에는 이 조사의 결론이 절반 들어 있습니다. 좋은 점과 조심할 점은 숫자로만 쓴 글이라 보고서와 다를 수 있습니다.</p>`;
  }
  function route(hash) {        // 이 파일이 맡는 주소면 그리고 true
    const m = /^#\/ai(?:\/([0-9A-Za-z.-]+))?(?:\/([0-9A-Za-z.-]+))?(?:\?([0-9A-Za-z.-]+))?$/.exec(hash);
    if (!m) return false;
    if (m[2]) report(m[1], m[2]); else if (m[1]) old(m[1]); else page(m[3]);
    return true;
  }
  const studied = (code) => INDEX.some((x) => x.studied.some((s) => s.code === code));
  return { init, route, refresh, badgeFor, studied, notice, recordFold, CONV, PARTS };
};
