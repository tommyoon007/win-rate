/* 🏆 승률표 — 정적 data/winrate.json 로드 + 필요 시 라이브 보충(예언자 forecast_history.json) */
(function () {
  'use strict';

  const DATA_URL = './data/winrate.json';
  const LIVE_URL = 'https://prophet-383.pages.dev/data/forecast_history.json';
  const LS = {
    theme: 'winrate:theme',
    combo: 'winrate:comboFilter',
    status: 'winrate:recentStatus',
    app: 'winrate:recentApp',
    sort: 'winrate:symSort',
    section: 'winrate:section'
  };
  const RECENT_PAGE = 12;
  const APP_EMOJI = { derivatives: '📡', crash: '🛡️', prophet: '🔮', quant: '📊', radar: '📈', mnav: '🪙', miniapp: '🧩' };

  const state = {
    data: null,
    comboFilter: 'all',
    recentStatus: 'all',
    recentApp: 'all',
    recentLimit: RECENT_PAGE,
    symbolSort: 'rate',
    compareFilter: 'all',
    trendIdx: -1,
    trendPts: [],
    trendGeo: null,
    trendUid: 0,
    live: null,
    loading: false,
    tsLimit: 3
  };

  const $ = (sel, el) => (el || document).querySelector(sel);
  const $$ = (sel, el) => Array.prototype.slice.call((el || document).querySelectorAll(sel));
  const esc = (v) => String(v == null ? '' : v).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const num = (v, d) => (v == null || isNaN(Number(v)) ? '—' : Number(v).toFixed(d == null ? 2 : d));
  const pct = (v, d) => (v == null || isNaN(Number(v)) ? '—' : Number(v).toFixed(d == null ? 1 : d) + '%');
  const signed = (v, d) => (v == null || isNaN(Number(v)) ? '—' : (Number(v) > 0 ? '+' : '') + Number(v).toFixed(d == null ? 2 : d));
  const flag = (m) => (m === 'kr' ? '🇰🇷' : m === 'us' ? '🇺🇸' : '');
  const comma = (v) => (v == null || isNaN(Number(v)) ? '—' : Number(v).toLocaleString('en-US'));
  const shortDate = (s) => (s ? String(s).slice(5, 10) : '—');

  /* 확신도 2단 배지 — 표시 박스확률 ≥40% 고확신 / <40% 저확신 (2026-12-27 백테스트, 하드 제외 아님) */
  const CONF_BOX_HIGH = 40;
  const CONF_TITLE = {
    high: '고확신 구간 — 표시 박스확률 ≥40% · 2026-12-27 백테스트(80거래일): 3일 47.9% · 5일 40.1% (전진 검증 중)',
    low: '저확신 구간 — 표시 박스확률 <40% · 백테스트: 3일 37.9% · 5일 32.5% · 하드 제외 아님, 참고 표시'
  };
  function confTier(boxPct) {
    if (boxPct == null || isNaN(Number(boxPct))) return null;
    return Number(boxPct) >= CONF_BOX_HIGH ? 'high' : 'low';
  }
  function confBadge(tier) {
    if (!tier) return '';
    return '<span class="conf-badge ' + tier + '" title="' + esc(CONF_TITLE[tier] || '') + '">' + (tier === 'high' ? '고확신' : '저확신') + '</span>';
  }
  function relBadge(c) {
    if (!c || c.reliability !== 'low') return '';
    return '<span class="rel-badge low" title="' + esc(c.reliabilityNote || '') + '">⚠️ 저신뢰</span>';
  }
  function confOf(c) { return c && (c.confidence === 'high' || c.confidence === 'low') ? c.confidence : null; }

  function lsGet(k) { try { return window.localStorage.getItem(k); } catch (e) { return null; } }
  function lsSet(k, v) { try { window.localStorage.setItem(k, v); } catch (e) { /* ignore */ } }

  let toastTimer = null;
  function toast(msg) {
    const el = $('#toast');
    if (!el) return;
    el.textContent = msg;
    el.classList.add('show');
    clearTimeout(toastTimer);
    toastTimer = setTimeout(() => el.classList.remove('show'), 2200);
  }

  function rateCls(p, baseline) {
    if (p == null) return 'dim';
    const b = baseline == null ? 28.8 : baseline;
    if (p >= 50) return 'good';
    if (p >= Math.max(b, 35)) return 'gold';
    if (p >= b) return '';
    return 'neg';
  }

  function crashCls(score) {
    if (score == null) return '';
    if (score >= 62) return 'neg';
    if (score >= 48) return 'warn';
    if (score >= 34) return 'gold';
    return 'good';
  }

  function dirHtml(d) {
    if (d === '상향') return '<span class="sector-dir dir-up">▲ 상향</span>';
    if (d === '하향') return '<span class="sector-dir dir-down">▼ 하향</span>';
    return '<span class="sector-dir dir-flat">▬ 보합</span>';
  }

  /* ---------------- 🥇🥈🥉 신뢰도 메달 (서버 medals: 실제 표본·적중률 기준 통과 시에만) ---------------- */
  function medalOf(key) {
    return (state.data && state.data.medals && state.data.medals.apps && state.data.medals.apps[key]) || null;
  }
  function medalBadge(key) {
    const m = medalOf(key);
    if (!m) return '';
    return '<span class="medal-badge ' + esc(m.medal || 'na') + '" title="' + esc(m.title || m.why || '') + '">' + esc(m.label || '') + '</span>';
  }
  function medalRowHtml(key) {
    const m = medalOf(key);
    if (!m) return '';
    return '<div class="medal-row">' + medalBadge(key) + '<span class="medal-why">' + esc(m.why || '') + '</span></div>';
  }
  function renderMedalGuide() {
    const el = $('#medalGuide');
    if (!el) return;
    const md = state.data && state.data.medals;
    if (!md) { el.innerHTML = ''; return; }
    el.innerHTML = '<b>' + esc(md.guide || '') + '</b>' + (md.guideSub ? '<span class="mg-sub">' + esc(md.guideSub) + '</span>' : '');
  }

  /* ---------------- header / meta ---------------- */
  function renderMeta() {
    const d = state.data;
    const el = $('#metaRow');
    if (!d) return;
    const okCount = (d.sources || []).filter((s) => s.ok).length;
    const liveCount = (d.sources || []).filter((s) => s.live).length;
    const bits = [];
    bits.push('<span class="pill ok"><i class="dot"></i>기준 ' + esc(d.generatedAtKst) + '</span>');
    bits.push('<span class="pill">' + liveCount + '/' + okCount + '개 소스 라이브 수집</span>');
    bits.push('<span class="pill">채점 ' + esc(d.summary.gradedRows) + '행 · 대기 ' + esc(d.summary.pendingRows) + '행</span>');
    if (state.live) {
      bits.push('<span class="pill live"><i class="dot accent"></i>라이브 확인 ' + esc(state.live.atLabel) +
        (state.live.crashRisk != null ? ' · 크래시 ' + esc(state.live.crashRisk) : '') + '</span>');
    }
    el.innerHTML = bits.join('');
  }

  /* ---------------- ① dashboard ---------------- */
  function renderDash() {
    const d = state.data;
    const s = d.summary;
    const base = d.baseline.pooledPct;
    const h3 = s.h3, h5 = s.h5, po = s.pooled;
    const dr = d.apps.derivatives;

    $('#heroStats').innerHTML = [
      '<div class="hero-stat">',
      '  <div class="hero-lbl">3거래일 적중률</div>',
      '  <div class="hero-num ' + (h3.pct == null ? 'dim' : rateCls(h3.pct, base)) + '">' + pct(h3.pct) + '</div>',
      '  <div class="hero-sub">' + h3.hits + '/' + h3.n + ' 적중 · Brier ' + num(h3.meanBrier, 4) + '</div>',
      '</div>',
      '<div class="hero-stat">',
      '  <div class="hero-lbl">5거래일 적중률</div>',
      '  <div class="hero-num ' + (h5.pct == null ? 'dim' : rateCls(h5.pct, base)) + '">' + pct(h5.pct) + '</div>',
      '  <div class="hero-sub">' + h5.hits + '/' + h5.n + ' 적중 · Brier ' + num(h5.meanBrier, 4) + '</div>',
      '</div>',
      '<div class="hero-stat">',
      '  <div class="hero-lbl">전체 종합 <span class="dim">(3·5일 합산 · 참고)</span></div>',
      '  <div class="hero-num">' + pct(po.pct) + '</div>',
      '  <div class="hero-sub">' + po.hits + '/' + po.n + ' · 표본 겹침 · 평균 Brier ' + num(po.meanBrier, 4) + '</div>',
      '</div>'
    ].join('');

    const brier = po.meanBrier;
    const bench = d.baseline.brierRandomBenchmark || 0.6667;
    let brierLine = '';
    if (brier != null) {
      brierLine = brier > bench
        ? '전체 합산 평균 Brier <b>' + num(brier, 4) + '</b>은 3분류 균등 추측 기준(<b>' + num(bench, 3) + '</b>, 낮을수록 좋음)보다 아직 조금 높습니다 — 확률값 자체의 보정은 더 지켜볼 구간이에요.'
        : '전체 합산 평균 Brier <b>' + num(brier, 4) + '</b>은 3분류 균등 추측 기준(<b>' + num(bench, 3) + '</b>, 낮을수록 좋음)보다 낮지만 균등 추측은 약한 기준입니다 — 실제 기준은 아래 기저율(항상 박스) 기준선입니다.';
    }
    const best = s.bestCombo;
    const bestLine = best
      ? ' 현재 가장 강한 조합은 <b>' + esc(best.label) + '</b> — 종합 <b class="good">' + pct(best.pct) + '</b> (' + best.hits + '/' + best.n + ', 기준선 대비 ' + signed(best.liftPp, 1) + '%p).'
      : '';
    const sk = dr.skill || {};
    const skOk = !!(sk.h3 && sk.h5 && sk.h3.alwaysBox && sk.h5.alwaysBox);
    const baseLine = skOk
      ? '기저율 기준선(항상 박스만 예측): 3거래일 <b>' + pct(sk.h3.alwaysBox.alwaysBoxPct) + '</b> · Brier <b>' + num(sk.h3.alwaysBox.baseRateBrier, 4) + '</b> / 5거래일 <b>' + pct(sk.h5.alwaysBox.alwaysBoxPct) + '</b> · Brier <b>' + num(sk.h5.alwaysBox.baseRateBrier, 4) + '</b>' +
        ' — 모델 Brier 우위(기저율−모델) 3일 <b class="' + (sk.h3.brierDelta > 0 ? 'good' : 'neg') + '">' + signed(sk.h3.brierDelta, 4) + '</b> (BSS ' + signed(sk.h3.bss == null ? null : sk.h3.bss * 100, 2) + '%) · 5일 <b class="' + (sk.h5.brierDelta > 0 ? 'good' : 'neg') + '">' + signed(sk.h5.brierDelta, 4) + '</b> (BSS ' + signed(sk.h5.bss == null ? null : sk.h5.bss * 100, 2) + '%)' +
        (sk.h5.brierDelta < 0 ? ' — 5거래일 확률은 기저율보다 <b class="neg">못합니다</b>.' : '')
      : '';
    $('#heroNote').innerHTML = '기준선(전체 종합) <b>' + pct(base) + '</b> · 파생 레이더 예측 <b>' + dr.totalRecords + '</b>건 중 <b>' + dr.gradedPredictions + '</b>건 채점 완료.' + bestLine + '<br>' + brierLine + (baseLine ? '<br>' + baseLine : '') + (s.horizonNote ? '<br>' + esc(s.horizonNote) : '');

    const cr = d.apps.crash;
    const pr = d.apps.prophet;
    const drUs = dr.byMarket && dr.byMarket.us;
    const drKr = dr.byMarket && dr.byMarket.kr;
    const liveCrash = state.live && state.live.crashRisk != null ? state.live.crashRisk : null;
    const crashScore = liveCrash != null ? liveCrash : cr.score;
    const dc = cr.change;
    const dir = pr.directionCounts || {};

    $('#appGrid').innerHTML = [
      /* 파생 레이더 */
      '<div class="app-card">',
      '  <div class="app-top"><div class="app-name">📡 파생 레이더</div><a class="app-link" href="' + esc(dr.url) + '" target="_blank" rel="noopener">열기 ↗</a></div>',
      '  <div class="app-sub">미국·한국 옵션 확률 예측 · ' + esc(dr.updatedAtKst || '—') + ' 갱신</div>',
      medalRowHtml('derivatives'),
      '  <div class="kpi-row">',
      '    <div class="kpi"><div class="kpi-num ' + rateCls(h3.pct, base) + '">' + pct(h3.pct) + '<small>3일</small></div><div class="kpi-lbl">' + h3.hits + '/' + h3.n + ' 적중</div></div>',
      '    <div class="kpi-sep"></div>',
      '    <div class="kpi"><div class="kpi-num ' + rateCls(h5.pct, base) + '">' + pct(h5.pct) + '<small>5일</small></div><div class="kpi-lbl">' + h5.hits + '/' + h5.n + ' 적중</div></div>',
      '  </div>',
      '  <div class="hbar"><span>3일</span><div class="bar-track"><div class="bar-fill" style="width:' + (h3.pct || 0) + '%"></div></div><span>' + pct(h3.pct) + '</span></div>',
      '  <div class="hbar"><span>5일</span><div class="bar-track"><div class="bar-fill accent" style="width:' + (h5.pct || 0) + '%"></div></div><span>' + pct(h5.pct) + '</span></div>',
      '  <div class="bar-cap"><span>Brier 3일 ' + num(h3.meanBrier, 3) + ' · 5일 ' + num(h5.meanBrier, 3) + '</span><span>기준 ' + pct(base) + '</span></div>',
      (skOk ? '  <div class="bar-cap"><span>기저율 기준선(항상 박스) 3일 ' + pct(sk.h3.alwaysBox.alwaysBoxPct) + ' · Brier ' + num(sk.h3.alwaysBox.baseRateBrier, 3) + ' / 5일 ' + pct(sk.h5.alwaysBox.alwaysBoxPct) + ' · Brier ' + num(sk.h5.alwaysBox.baseRateBrier, 3) + '</span><span>모델 Brier 우위 ' + signed(sk.h3.brierDelta, 4) + ' / ' + signed(sk.h5.brierDelta, 4) + '</span></div>' : ''),
      '  <div class="app-facts">',
      '    <span class="fact">예측 ' + dr.totalRecords + '건</span><span class="fact">채점 ' + dr.gradedPredictions + '건</span><span class="fact">대기 ' + dr.pendingPredictions + '건</span>',
      drKr && drKr.h3.n ? '    <span class="fact">🇰🇷 3일 ' + pct(drKr.h3.pct) + '</span>' : '',
      drUs && drUs.h3.n ? '    <span class="fact">🇺🇸 3일 ' + pct(drUs.h3.pct) + '</span>' : '',
      (dr.byOrigin && dr.byOrigin.measured ? '    <span class="fact">실측 ' + comma(dr.byOrigin.measured.records) + '건 · 3일 ' + pct((dr.byOrigin.measured.h3 || {}).pct) + ' · 5일 ' + pct((dr.byOrigin.measured.h5 || {}).pct) + '</span>' : ''),
      (dr.byOrigin && dr.byOrigin.backfill ? '    <span class="fact">백필 ' + comma(dr.byOrigin.backfill.records) + '건 · 3일 ' + pct((dr.byOrigin.backfill.h3 || {}).pct) + ' · 5일 ' + pct((dr.byOrigin.backfill.h5 || {}).pct) + '</span>' : ''),
      '  </div>',
      '</div>',

      /* 예언자 */
      '<div class="app-card">',
      '  <div class="app-top"><div class="app-name">🔮 예언자</div><a class="app-link" href="' + esc(pr.url) + '" target="_blank" rel="noopener">열기 ↗</a></div>',
      '  <div class="app-sub">' + (pr.sectorCount || 15) + '개 글로벌 섹터 기상·기대수익률 · ' + esc(pr.updatedAtKst || '—') + ' 갱신</div>',
      medalRowHtml('prophet'),
      '  <div class="kpi-row">',
      '    <div class="kpi"><div class="kpi-num">' + pr.forecastCount + '<small>건</small></div><div class="kpi-lbl">누적 섹터 예상 (' + pr.historyRecords + '일 × ' + pr.sectorCount + '섹터)</div></div>',
      '    <div class="kpi-sep"></div>',
      '    <div class="kpi"><div class="kpi-num ' + (pr.graded ? rateCls(pr.pct, base) : 'dim') + '">' + (pr.graded ? pct(pr.pct) : '—') + '</div><div class="kpi-lbl">방향 적중률</div></div>',
      '  </div>',
      '  <div class="app-facts">',
      pr.graded ? '' : '    <span class="tag warn">표본 축적 중(' + pr.pending + '건)</span>',
      '    <span class="fact">▲ 상향 ' + (dir['상향'] || 0) + '</span><span class="fact">▬ 보합 ' + (dir['보합'] || 0) + '</span><span class="fact">▼ 하향 ' + (dir['하향'] || 0) + '</span>',
      '    <span class="fact">☀️ 맑음 ' + pr.sunnyCount + '섹터</span><span class="fact">🌧️ 흐림 ' + pr.cloudyCount + '섹터</span>',
      (pr.divergence ? '    <span class="fact">🟢 매집 의심 ' + ((pr.divergence.accumulation || {}).tracked || 0) + '</span><span class="fact">🔴 물량 소화 ' + ((pr.divergence.distribution || {}).tracked || 0) + '</span>' : ''),
      (pr.gradedDays ? '    <span class="fact">실제 채점일 ' + pr.gradedDays + '일 · 독립 창 약 ' + pr.independentWindows + '개(창 겹침)</span>' : ''),
      '  </div>',
      '  <div class="bar-cap"><span>방향 채점: 기록 후 3거래일 가격 ±1% 기준' + (pr.altBoundary && pr.altBoundary.graded ? ' · 예언자 자체 경계 ±' + pr.altBoundary.bandPct + '% 적용 시 ' + pct(pr.altBoundary.pct) + ' (' + pr.altBoundary.hits + '/' + pr.altBoundary.graded + ')' : '') + '</span></div>',
      (pr.boundaryNote ? '  <div class="bar-cap"><span>' + esc(pr.boundaryNote) + '</span></div>' : ''),
      (pr.alwaysNeutral && pr.alwaysNeutral.n ? '  <div class="bar-cap"><span>기저율 기준선(항상 보합): ' + pct(pr.alwaysNeutral.pct) + ' (' + pr.alwaysNeutral.hits + '/' + pr.alwaysNeutral.n + ') · 모델 ' + pct(pr.pct) + ' → 차이 ' + signed(pr.alwaysNeutral.pctDelta, 1) + '%p</span></div>' : ''),
      '</div>',

      /* 크래시 레이더 */
      '<div class="app-card">',
      '  <div class="app-top"><div class="app-name">🛡️ 크래시 레이더</div><a class="app-link" href="' + esc(cr.url) + '" target="_blank" rel="noopener">열기 ↗</a></div>',
      '  <div class="app-sub">미국 증시 폭락 조기경보 위험지수(0~100) · ' + esc(cr.updatedAtKst || '—') + '</div>',
      medalRowHtml('crash'),
      '  <div class="kpi-row">',
      '    <div class="kpi"><div class="kpi-num ' + crashCls(crashScore) + '">' + (crashScore == null ? '—' : crashScore) + '<small>/100</small></div><div class="kpi-lbl">' + esc(cr.bandLabel || '—') + ' · ' + esc(cr.statusText || '—') + '</div></div>',
      '    <div class="kpi-sep"></div>',
      dc ? '    <div class="kpi"><div class="kpi-num ' + (dc.delta <= 0 ? 'good' : 'neg') + '" style="font-size:19px">' + (dc.delta <= 0 ? '▼' : '▲') + ' ' + Math.abs(dc.delta) + '</div><div class="kpi-lbl">' + dc.days + '거래일 전 ' + dc.from + ' → 오늘</div></div>' : '',
      '  </div>',
      '  <div class="gauge">',
      '    <div class="gauge-track">',
      '      <div class="gauge-seg g-seg-0"></div><div class="gauge-seg g-seg-1"></div><div class="gauge-seg g-seg-2"></div><div class="gauge-seg g-seg-3"></div><div class="gauge-seg g-seg-4"></div>',
      '    </div>',
      '    <div class="gauge-mark" style="left:calc(' + Math.max(0, Math.min(100, crashScore || 0)) + '% - 1px)"></div>',
      '    <div class="gauge-scale"><span>0 매우 낮음</span><span>관심</span><span>경계</span><span>고위험</span><span>위기 100</span></div>',
      '  </div>',
      '  <div class="app-facts">',
      '    <span class="fact">VIX ' + num(cr.vix, 2) + '</span><span class="fact">VVIX ' + num(cr.vvix, 2) + '</span><span class="fact">HY OAS ' + num(cr.hyOas, 2) + '%</span>',
      '    <span class="fact">신용 ' + num(cr.groups.credit && cr.groups.credit.score, 0) + '</span><span class="fact">시장 ' + num(cr.groups.market && cr.groups.market.score, 0) + '</span>',
      liveCrash != null ? '    <span class="tag pos">라이브 ' + liveCrash + '</span>' : '',
      '  </div>',
      '</div>'
    ].join('');
  }

  /* ---------------- ② combos ---------------- */
  const COMBO_GROUPS = [['all', '전체'], ['expiry', '만기·시장'], ['macro', '거시·섹터'], ['option', '옵션·수급'], ['prob', '확률']];

  function comboRateCell(st, c, base) {
    if (!st || !st.n) {
      return '<div class="rate-none">—</div><div class="rate-sub">' + (c.sampleOk ? '채점 없음' : '채점 대기') + '</div>';
    }
    const cls = c.sampleOk ? rateCls(st.pct, base) : 'muted';
    return '<div class="rate-main ' + cls + '">' + pct(st.pct) + '</div><div class="rate-sub">' + st.hits + '/' + st.n + (c.sampleOk ? '' : ' 참고') + '</div>';
  }

  function renderCombos() {
    const d = state.data;
    const base = d.baseline.pooledPct;
    const minN = d.baseline.minSample || 10;
    $('#comboLead').innerHTML = '기준선은 <b>전체 종합 ' + pct(base) + '</b> (' + d.baseline.pooled.hits + '/' + d.baseline.pooled.n + '). 조합이 기준선보다 높으면 <b class="good">▲</b>, 낮으면 <b class="neg">▼</b>로 표시합니다. 채점 <b>' + minN + '건</b> 이상만 랭킹 자격을 주고, 그 미만은 <b class="warn">표본 축적 중</b>으로 솔직하게 남깁니다. 하드 제외 근거가 약한 조합에는 <b class="warn">⚠️ 저신뢰</b> 참고 배지, 표시 박스확률 <b>{40}%</b> 기준 확신도 2단(<b class="good">고확신</b>/<b>저확신</b>)은 별도 누적 줄로 표시합니다. 표의 <b>3거래일</b>·<b>5거래일</b> 열이 각 호라이즌 성적이고, 종합(pooled)은 3·5거래일을 합산한 참고값입니다(같은 예측이라 표본 겹침).'.replace('{40}', CONF_BOX_HIGH);

    const counts = {};
    d.combos.forEach((c) => { counts[c.group] = (counts[c.group] || 0) + 1; });
    $('#comboChips').innerHTML = COMBO_GROUPS.map(([g, label]) => {
      const n = g === 'all' ? d.combos.length : (counts[g] || 0);
      if (!n) return '';
      return '<button class="chip' + (state.comboFilter === g ? ' is-on' : '') + '" type="button" data-group="' + g + '" role="tab" aria-selected="' + (state.comboFilter === g) + '">' + esc(label) + ' ' + n + '</button>';
    }).join('');

    const best = d.combos.find((c) => c.rank === 1);
    const bestBox = $('#bestBox');
    if (best) {
      bestBox.classList.add('on');
      bestBox.innerHTML = [
        '<div class="best-top">🏅 현재 가장 강한 조합 <span class="dim">· 채점 ' + minN + '건 이상</span></div>',
        '<div class="best-title">' + esc(best.label) + ' <span class="dim" style="font-weight:600;font-size:11.5px">(' + esc(best.detail) + ')</span></div>',
        '<div class="best-meta">종합 <b class="good">' + pct(best.pooled.pct) + '</b> (' + best.pooled.hits + '/' + best.pooled.n + ') · 기준선 대비 <b class="good">' + signed(best.liftPp, 1) + '%p</b> · 원본 ' + best.n_records + '예측 · 3일 ' + pct(best.h3.pct) + ' (' + best.h3.hits + '/' + best.h3.n + ') · 5일 ' + pct(best.h5.pct) + ' (' + best.h5.hits + '/' + best.h5.n + ')</div>'
      ].join('');
    } else {
      bestBox.classList.remove('on');
      bestBox.innerHTML = '';
    }

    const list = state.comboFilter === 'all' ? d.combos : d.combos.filter((c) => c.group === state.comboFilter);
    $('#comboBody').innerHTML = list.map((c) => {
      const rankCls = c.rank ? (c.rank <= 3 ? ' r' + c.rank : '') : ' none';
      const rankTx = c.rank ? String(c.rank) : '·';
      let sub = '';
      if (c.sampleOk) {
        const lift = c.liftPp;
        const liftHtml = lift == null ? '' : lift > 0
          ? '<span class="lift-up">▲ +' + num(lift, 1) + '%p</span>'
          : lift < 0 ? '<span class="lift-down">▼ ' + num(lift, 1) + '%p</span>' : '<span class="dim">– 0%p</span>';
        sub = '종합 <b>' + pct(c.pooled.pct) + '</b> (' + c.pooled.hits + '/' + c.pooled.n + ') ' + liftHtml + ' · 원본 ' + c.n_records + '건';
      } else {
        const pendingTxt = c.statusText || ('표본 축적 중(' + c.n_records + '건)');
        const ref = c.pooled && c.pooled.n ? ' · 참고 ' + pct(c.pooled.pct) + ' (' + c.pooled.hits + '/' + c.pooled.n + ')' : '';
        sub = '<span class="acc">' + esc(pendingTxt) + '</span>' + ref;
      }
      return [
        '<tr>',
        '  <td class="c-cond">',
        '    <div class="combo-cond">',
        '      <span class="rank-badge' + rankCls + '">' + rankTx + '</span>',
        '      <div class="combo-text">',
        '        <div class="combo-label">' + esc(c.label) + (relBadge(c) || confOf(c) ? ' <span class="combo-badges">' + relBadge(c) + confBadge(confOf(c)) + '</span>' : '') + '</div>',
        '        <div class="combo-detail">' + esc(c.detail) + ' · ' + esc(c.groupLabel) + '</div>',
        (c.reliability === 'low' && c.reliabilityNote ? '        <div class="combo-caveat">⚠️ ' + esc(c.reliabilityNote) + '</div>' : ''),
        '        <div class="combo-sub">' + sub + '</div>',
        '      </div>',
        '    </div>',
        '  </td>',
        '  <td class="c-rate">' + comboRateCell(c.h3, c, base) + '</td>',
        '  <td class="c-rate">' + comboRateCell(c.h5, c, base) + '</td>',
        '</tr>'
      ].join('');
    }).join('');

    $('#comboNote').innerHTML = '※ ' + esc(d.rules.combos) + ' 과거 기록일의 크래시 위험지수는 관측값을 거래일 단위로 되돌려 재계산한 근사치이고, 섹터 기상은 forecast_history 스냅샷이 있는 날짜(현재 ' + esc(d.apps.prophet.dataAsof || '—') + ')에만 붙습니다.';
  }

  /* ---------------- ③ recent ---------------- */
  function recentFiltered() {
    const rows = (state.data.recent || []).filter((r) => {
      if (state.recentStatus !== 'all' && r.status !== state.recentStatus) return false;
      if (state.recentApp !== 'all' && r.app !== state.recentApp) return false;
      return true;
    });
    return rows;
  }

  function recentRowHtml(r) {
    const stLabel = r.status === 'hit' ? '✅ 적중' : r.status === 'miss' ? '❌ 오차' : '⏳ 대기';
    const appBadge = r.app === 'prophet'
      ? '<span class="badge pr">🔮 예언자</span>'
      : '<span class="badge dr">📡 파생 레이더</span>';
    const mkt = r.market ? '<span class="row-mkt">' + flag(r.market) + ' ' + esc(r.marketLabel || '') + '</span>' : '';
    const sym = '<b class="row-sym">' + esc(r.displayName || r.symbol || '—') + '</b>';
    const isGraded = r.status === 'hit' || r.status === 'miss';
    let mid;
    if (isGraded) {
      if (r.app === 'prophet') {
        mid = '기준 ' + esc(r.asOf) + ' → ' + r.horizon + '거래일 후(' + esc(r.gradedDate || '—') + ') · 가격 ' + num(r.price, 2) + ' → <span class="' + (r.retPct >= 0 ? 'good' : 'neg') + '">' + signed(r.retPct, 2) + '%</span>';
      } else {
        mid = '기준 ' + esc(r.asOf) + ' → <b>' + r.horizon + '거래일 후</b>(' + esc(r.gradedDate || '—') + ') · 종가 <b>' + num(r.close, 2) + '</b> <span class="' + (r.retPct >= 0 ? 'good' : 'neg') + '">' + signed(r.retPct, 2) + '%</span> · 실제 <b>' + esc(r.resultLabel || '—') + '</b>';
      }
    } else {
      mid = '기준 ' + esc(r.asOf) + ' → <b>' + r.horizon + '거래일 후</b> 채점 대기' + (r.app === 'derivatives' && r.spot != null ? ' · 기준가 ' + num(r.spot, 2) : '');
    }

    let probs = '';
    if (r.app === 'prophet') {
      probs = '<div class="row-probs"><span class="prob top">' + esc(r.topLabel || '—') + ' 예상</span>' +
        '<span class="prob">기상 ' + num(r.weather, 1) + '</span>' +
        (r.brier != null ? '<span class="prob">Brier ' + num(r.brier, 4) + '</span>' : '') + '</div>';
    } else if (r.probs) {
      const p = r.probs;
      probs = '<div class="row-probs">' +
        '<span class="prob bull' + (r.top === 'bull' ? ' top' : '') + '">상방 ' + p.bull + '%</span>' +
        '<span class="prob box' + (r.top === 'box' ? ' top' : '') + '">박스 ' + p.box + '%</span>' +
        '<span class="prob bear' + (r.top === 'bear' ? ' top' : '') + '">하방 ' + p.bear + '%</span>' +
        (r.brier != null ? '<span class="prob">Brier ' + num(r.brier, 4) + '</span>' : '') +
        confBadge(confTier(p.box)) +
        '</div>';
    }

    let ctx = '';
    if (r.app === 'derivatives' && r.context) {
      const c = r.context;
      const bits = [];
      if (c.crash != null) bits.push('🛡️ ' + c.crash + (c.crashBand ? '(' + esc(c.crashBand) + ')' : ''));
      if (c.sectorName) bits.push((c.sectorIcon || '') + ' ' + esc(c.sectorName) + (c.weather != null ? ' ' + num(c.weather, 0) : ''));
      if (c.vixBackwardation) bits.push('⚠️ VIX 백워데이션');
      if (c.vpocLabel) bits.push('🧱 ' + esc(c.vpocLabel));
      if (c.divergence) bits.push(c.divergence === 'accumulation' ? '🟢 바닥 매집 의심' : '🔴 고점 물량 소화');
      if (bits.length) ctx = '<div class="row-ctx">기록 당시 ' + bits.join(' · ') + '</div>';
    } else if (r.app === 'prophet') {
      ctx = '<div class="row-ctx">' + esc(r.note || '') + '</div>';
    } else {
      ctx = '';
    }

    return [
      '<div class="row-card ' + esc(r.status) + '">',
      '  <div class="row-top">',
      appBadge, sym, mkt,
      '    <span class="st ' + esc(r.status) + '">' + stLabel + '</span>',
      '  </div>',
      '  <div class="row-mid">' + mid + '</div>',
      probs,
      ctx,
      '</div>'
    ].join('');
  }

  function renderRecent() {
    const d = state.data;
    const all = d.recent || [];
    const count = { all: all.length, hit: 0, miss: 0, pending: 0, derivatives: 0, prophet: 0 };
    all.forEach((r) => {
      if (count[r.status] != null) count[r.status] += 1;
      if (count[r.app] != null) count[r.app] += 1;
    });

    const statuses = [['all', '전체'], ['hit', '✅ 적중'], ['miss', '❌ 오차'], ['pending', '⏳ 대기']];
    $('#recentStatusChips').innerHTML = statuses.map(([k, label]) =>
      '<button class="chip' + (state.recentStatus === k ? ' is-on' : '') + '" type="button" data-status="' + k + '">' + label + ' ' + count[k] + '</button>'
    ).join('');
    const apps = [['all', '전체 앱'], ['derivatives', '📡 파생 레이더'], ['prophet', '🔮 예언자']];
    $('#recentAppChips').innerHTML = apps.map(([k, label]) =>
      '<button class="chip' + (state.recentApp === k ? ' is-on' : '') + '" type="button" data-app="' + k + '">' + label + ' ' + count[k] + '</button>'
    ).join('');

    const rows = recentFiltered();
    const shown = rows.slice(0, state.recentLimit);
    $('#recentCount').textContent = rows.length + '건 중 ' + shown.length + '건 표시';
    $('#recentList').innerHTML = shown.length ? shown.map(recentRowHtml).join('') : '<div class="empty">조건에 맞는 채점 내역이 없습니다.</div>';
    const more = $('#recentMore');
    if (rows.length > state.recentLimit) {
      more.style.display = '';
      more.disabled = false;
      more.textContent = '더 보기 (' + shown.length + '/' + rows.length + ')';
    } else {
      more.style.display = 'none';
    }
  }

  /* ---------------- ④ symbols ---------------- */
  function renderSymbols() {
    const d = state.data;
    const base = d.baseline.pooledPct;
    let list = (d.symbols || []).slice();
    if (state.symbolSort === 'graded') {
      list.sort((a, b) => (b.graded - a.graded) || ((b.pooled.pct == null ? -1 : b.pooled.pct) - (a.pooled.pct == null ? -1 : a.pooled.pct)) || (b.nRecords - a.nRecords));
    } else {
      list.sort((a, b) => (b.pooled.pct == null ? -1 : b.pooled.pct) - (a.pooled.pct == null ? -1 : a.pooled.pct) || (b.graded - a.graded) || (b.nRecords - a.nRecords));
    }
    const cell = (st) => {
      if (!st || !st.n) return '<span class="tiny-empty">대기</span>';
      const cls = st.n < 3 ? 'muted' : rateCls(st.pct, base);
      return '<div class="rate-main ' + cls + '">' + pct(st.pct) + '</div><div class="rate-sub">' + st.hits + '/' + st.n + '</div>';
    };
    $('#symBody').innerHTML = list.map((s) => {
      const codeBits = [];
      if (s.symbol !== s.displayName) codeBits.push(s.symbol);
      codeBits.push(shortDate(s.lastAsOf) + ' 기준');
      return [
        '<tr>',
        '  <td><div class="sym-cell"><span class="sym-flag">' + flag(s.market) + '</span><div class="sym-tx">',
        '    <div class="sym-name">' + esc(s.displayName || s.symbol) + '</div>',
        '    <div class="sym-code">' + esc(codeBits.join(' · ')) + '</div>',
        '  </div></div></td>',
        '  <td class="c-rate">' + cell(s.h3) + '</td>',
        '  <td class="c-rate">' + cell(s.h5) + '</td>',
        '  <td class="c-num"><span class="sym-n">' + s.graded + '건</span></td>',
        '</tr>'
      ].join('');
    }).join('');
    $$('#symbolSort .chip').forEach((ch) => ch.classList.toggle('is-on', ch.dataset.sort === state.symbolSort));
  }

  /* ---------------- ④-b 📏 중기 참고 성적표 (10·20거래일 · 참고용) ---------------- */
  function renderMediumTerm() {
    const mt = state.data && state.data.mediumTerm;
    const card = $('#mtCard');
    if (!card) return;
    if (!mt || !mt.summary) { card.hidden = true; return; }
    card.hidden = false;
    const base = state.data.baseline ? state.data.baseline.pooledPct : null;
    if ($('#mtBadge')) $('#mtBadge').textContent = mt.badge || '참고용 · 기존 3·5거래일 집계 미포함';
    if ($('#mtLead')) {
      $('#mtLead').innerHTML = esc(mt.note || '') +
        '<br>근월 옵션 IV(σ)를 10·20거래일로 환산한 밴드 S×(1±0.5×σ×√(h/252))로 상방/박스/하방을 판정합니다. 기존 3·5거래일 점수·랭킹에는 포함되지 않습니다.';
    }
    const st = mt.stats || {};
    const sum = mt.summary || {};
    const statCard = (key, label) => {
      const s = sum[key] || {};
      const cls = rateCls(s.pct, base);
      return [
        '<div class="mt-stat">',
        '  <div class="mt-h">' + esc(label) + ' · 방향 적중률</div>',
        '  <div class="mt-big ' + cls + '">' + pct(s.pct) + '</div>',
        '  <div class="mt-sub">' + esc(s.hits == null ? '—' : s.hits) + '/' + esc(s.n == null ? '—' : s.n) + ' 적중 · 채점 ' + esc(s.n == null ? '—' : s.n) + '건</div>',
        '  <div class="mt-line"><span>1σ 내 안착률</span><b>' + pct(s.within1SigmaPct) + '</b></div>',
        '  <div class="mt-line"><span>1σ 안착</span><span>' + esc(s.within1Sigma == null ? '—' : s.within1Sigma) + '/' + esc(s.n == null ? '—' : s.n) + '</span></div>',
        '  <div class="mt-line"><span>대기</span><span>' + esc(s.pending == null ? '—' : s.pending) + '건</span></div>',
        '</div>'
      ].join('');
    };
    $('#mtSummary').innerHTML = statCard('h10', '10거래일') + statCard('h20', '20거래일');

    const list = (mt.symbols || []).slice();
    const cell = (s) => {
      if (!s || !s.n) return '<span class="tiny-empty">대기</span>';
      const cls = s.n < 3 ? 'muted' : rateCls(s.pct, base);
      return '<div class="rate-main ' + cls + '">' + pct(s.pct) + '</div>' +
        '<div class="rate-sub">' + s.hits + '/' + s.n + '</div>' +
        '<div class="rate-sub2">1σ ' + pct(s.within1SigmaPct, 0) + '</div>';
    };
    $('#mtBody').innerHTML = list.length ? list.map((s) => {
      const codeBits = [];
      if (s.symbol !== s.displayName) codeBits.push(s.symbol);
      codeBits.push(shortDate(s.lastAsOf) + ' 기준');
      if (s.excluded) codeBits.push('제외 ' + s.excluded);
      return [
        '<tr>',
        '  <td><div class="sym-cell"><span class="sym-flag">' + flag(s.market) + '</span><div class="sym-tx">',
        '    <div class="sym-name">' + esc(s.displayName || s.symbol) + '</div>',
        '    <div class="sym-code">' + esc(codeBits.join(' · ')) + '</div>',
        '  </div></div></td>',
        '  <td class="c-rate">' + cell(s.h10) + '</td>',
        '  <td class="c-rate">' + cell(s.h20) + '</td>',
        '  <td class="c-num"><span class="sym-n">' + esc(s.graded == null ? '—' : s.graded) + '건</span></td>',
        '</tr>'
      ].join('');
    }).join('') : '<tr><td colspan="4"><div class="empty">아직 중기 참고 채점 데이터가 없습니다.</div></td></tr>';

    const reasons = st.excludedReasons || {};
    const excBits = [];
    if (reasons.missingSigma) excBits.push('σ 없음 ' + reasons.missingSigma);
    if (reasons.missingProb) excBits.push('확률 없음 ' + reasons.missingProb);
    if (reasons.noSeries) excBits.push('시세 없음 ' + reasons.noSeries);
    if (reasons.noAsOfBar) excBits.push('기준일 봉 없음 ' + reasons.noAsOfBar);
    const ps = st.priceSymbols || {};
    const asOf = st.asOf || {};
    $('#mtNote').innerHTML = '방향 적중률 = 화면 표시 최대 확률 시나리오와 실제 상방/박스/하방 일치 · 1σ = |종가/기준가 − 1| ≤ σ√(h/252) 안착률 · 채점 3건 미만 종목은 참고용' +
      '<br>제외 ' + esc(st.excludedRecords == null ? 0 : st.excludedRecords) + '건' + (excBits.length ? ' (' + esc(excBits.join(' · ')) + ')' : '') +
      ' · 대기 ' + esc(st.pendingRows == null ? '—' : st.pendingRows) + '행(결과 확정 전)' +
      '<br>시세: ' + esc(mt.priceSource || '—') + ' · ' + esc(ps.live == null ? '—' : ps.live) + '/' + esc(ps.total == null ? '—' : ps.total) + '종목 라이브' +
      (ps.cache ? ' · 캐시 ' + esc(ps.cache) : '') +
      (ps.failed ? ' · 실패 ' + esc(ps.failed) + (ps.failedKeys && ps.failedKeys.length ? ' (' + esc(ps.failedKeys.join(', ')) + ')' : '') : '') +
      (asOf.from ? ' · 기록일 ' + esc(asOf.from) + ' ~ ' + esc(asOf.to) : '');
  }

  /* ---------------- ⑥ 🏝️ 보물섬 시황 자동 TOP 5 (2분류 실전 추적 · 기존 3분류 집계 미포함) ---------------- */
  function fmtRR(rr) {
    if (rr == null || isNaN(Number(rr))) return '—';
    const v = Number(rr);
    return '1:' + (v >= 10 ? v.toFixed(0) : v.toFixed(1));
  }
  function tsCls(p, n) {
    if (p == null) return 'dim';
    if (n < 10) return 'muted';
    return p >= 50 ? 'good' : 'neg';
  }
  function tsRateCell(st) {
    if (!st || !st.n) {
      if (st && st.pending) return '<span class="tiny-empty">대기</span><div class="rate-sub2">' + st.pending + '행</div>';
      return '<span class="tiny-empty">—</span>';
    }
    return '<div class="rate-main ' + tsCls(st.pct, st.n) + '">' + pct(st.pct) + '</div>' +
      '<div class="rate-sub">' + st.wins + '/' + st.n + ' 상승</div>' +
      '<div class="rate-sub2">평균 ' + (st.avgRet == null ? '—' : signed(st.avgRet, 2) + '%') + '</div>';
  }
  function tsPickHtml(p) {
    const z = p.zero ? ('0자리 ' + p.zero.lb + ' ' + signed(p.zero.v, 2) + '% ' + (p.zero.up ? '▲지지' : '▼저항')) : '';
    const lts = [];
    if (p.rankScore) lts.push('<span class="ts-lt score">점수 #' + p.rankScore + '</span>');
    if (p.rankRR) lts.push('<span class="ts-lt rr">손익비 #' + p.rankRR + '</span>');
    const meta = ['$' + num(p.p, 2), '보물 ' + Math.round(Number(p.sc)) + '점', 'R:R ' + fmtRR(p.rr),
      'S' + (p.stage == null ? '—' : p.stage), z].filter(Boolean).join(' · ');
    const res = [5, 10, 20].map((h) => {
      const v = p['r' + h];
      if (!v) return '<span class="ts-res">' + h + '일 대기</span>';
      return '<span class="ts-res ' + (v.win ? 'win' : 'lose') + '">' + h + '일 ' + signed(v.ret, 2) + '% ' + (v.win ? '▲' : '▼') + '</span>';
    }).join('');
    return '<div class="ts-pick">' +
      '<div class="ts-pick-top"><b class="ts-tk">' + esc(p.t) + '</b><span class="ts-nm">' + esc(p.n || '') + '</span>' + lts.join('') + '</div>' +
      '<div class="ts-pick-meta">' + esc(meta) + '</div>' +
      '<div class="ts-pick-res">' + res + '</div>' +
      '</div>';
  }
  function tsDayHtml(d) {
    const picks = d.picks || [];
    const due = d.due || {};
    return '<div class="ts-day">' +
      '<div class="ts-day-top"><span class="ts-day-date">' + esc(d.date) + ' (' + esc(weekdayShort(d.date)) + ')</span>' +
      '<span class="tag gold">' + esc(d.regimeLabel || d.regime || '') + '</span>' +
      '<span class="ts-day-meta">갱신 ' + esc(d.sourceUpdatedAtKst || '—') + ' · 후보 ' + (d.candidates == null ? '—' : d.candidates) + '종목</span></div>' +
      (d.regimeSummary ? '<div class="ts-day-sum">시황: ' + esc(d.regimeSummary) + '</div>' : '') +
      '<div class="ts-day-due">채점 예정일 — 5거래일 ' + esc(due['5'] || '—') + ' · 10거래일 ' + esc(due['10'] || '—') + ' · 20거래일 ' + esc(due['20'] || '—') + (d.intraday ? ' · ⚠️ 장중 스냅샷' : '') + '</div>' +
      (picks.length ? picks.map(tsPickHtml).join('') : '<div class="ts-pick"><span class="tiny-empty">이날은 프리셋 조건을 통과한 후보가 없었습니다.</span></div>') +
      '</div>';
  }
  function renderTreasure() {
    const ti = state.data && state.data.treasureIsland;
    const card = $('#tsCard');
    if (!card) return;
    if (!ti) { card.hidden = true; return; }
    card.hidden = false;
    const st = ti.status || {};
    const sum = ti.summary || {};
    if ($('#tsBadge')) $('#tsBadge').textContent = ti.badge || '2분류 · 50% 기준선 · 기존 3분류 집계 미포함';
    if ($('#tsLead')) {
      $('#tsLead').innerHTML = esc(ti.note || '') +
        '<br>수익률 = h거래일 뒤 종가 ÷ 기록일 종가 − 1 (%) · <b>수익률 &gt; 0 = 상승 적중</b> (2분류 · 무작위 <b>50%</b> 기준선). 기존 3분류(33.3%) 집계와 섞지 않습니다.';
    }
    if ($('#tsMedal')) $('#tsMedal').innerHTML = medalBadge('treasureIsland') + '<span class="medal-why">' + esc((medalOf('treasureIsland') || {}).why || '') + '</span>';
    const stEl = $('#tsStatus');
    if (stEl) {
      stEl.className = 'ts-status' + (st.gradedRows ? '' : ' pending');
      const subBits = [];
      if (st.snapshotDays) subBits.push('기록 ' + st.snapshotDays + '일 (' + (st.firstDate || '—') + ')');
      subBits.push('채점 ' + (st.gradedRows || 0) + '행 · 대기 ' + (st.pendingRows || 0) + '행');
      if (st.firstFiveDue) subBits.push('첫 5거래일 채점 예정일 ' + st.firstFiveDue);
      stEl.innerHTML = esc(st.headline || '') + '<span class="ts-status-sub">' + esc(subBits.join(' · ')) + '</span>';
    }

    const groups = [['score', '점수순 TOP 5'], ['rr', '손익비순 TOP 5'], ['all', '전체 (중복 제거)']];
    $('#tsSummaryBody').innerHTML = groups.map(([k, label]) => {
      const g = sum[k] || {};
      return '<tr><td><div class="ts-rowname">' + esc(label) + '</div><div class="ts-rowsub">' + (g.days || 0) + '일 기록 · ' + (g.picks || 0) + '종목</div></td>' +
        '<td class="c-rate">' + tsRateCell(g.h5) + '</td>' +
        '<td class="c-rate">' + tsRateCell(g.h10) + '</td>' +
        '<td class="c-rate">' + tsRateCell(g.h20) + '</td></tr>';
    }).join('');

    const regs = [['bull', '📈 상승장'], ['pullback', '📉 조정·눌림목'], ['crash', '🚨 공포·급락']];
    $('#tsRegimeBody').innerHTML = regs.map(([k, fallback]) => {
      const g = (ti.byRegime || {})[k] || {};
      const noDays = !g.snapshotDays;
      const head = '<td><div class="ts-rowname">' + esc(g.label || fallback) + '</div><div class="ts-rowsub">' + (g.snapshotDays || 0) + '일 · ' + (g.picks || 0) + '종목' + (noDays ? ' — 기록 없음' : '') + '</div></td>';
      if (noDays) return '<tr>' + head + '<td class="c-rate" colspan="3"><span class="tiny-empty">기록 없음</span></td></tr>';
      return '<tr>' + head +
        '<td class="c-rate">' + tsRateCell(g.h5) + '</td>' +
        '<td class="c-rate">' + tsRateCell(g.h10) + '</td>' +
        '<td class="c-rate">' + tsRateCell(g.h20) + '</td></tr>';
    }).join('');

    const days = (ti.days || []).slice();
    const limit = state.tsLimit || 3;
    if ($('#tsDaysCount')) $('#tsDaysCount').textContent = '기록 ' + days.length + '일 · 최신순';
    $('#tsDays').innerHTML = days.length ? days.slice(0, limit).map(tsDayHtml).join('') : '<div class="empty">아직 기록된 스냅샷이 없습니다.</div>';
    const more = $('#tsMore');
    if (more) {
      more.hidden = days.length <= limit;
      more.disabled = days.length <= limit;
    }

    const pm = ti.priceMeta || {};
    $('#tsNote').innerHTML = '기준선 50%(동전 던지기) · 수익률 > 0 = 상승 적중, 0% 이하는 미적중 · 5·10·20거래일이 지나지 않은 항목은 가짜 값 없이 “대기”로 둡니다.' +
      '<br>기록 ' + (st.snapshotDays || 0) + '일 (' + esc(st.firstDate || '—') + ' ~ ' + esc(st.lastDate || '—') + ') · 채점 ' + (st.gradedRows || 0) + '행 · 대기 ' + (st.pendingRows || 0) + '행' +
      ' · 시세: ' + esc(ti.priceSource || '—') + ' ' + (pm.live == null ? '—' : pm.live) + '/' + (pm.total == null ? '—' : pm.total) + '종목 라이브' +
      (pm.cache ? ' · 캐시 ' + pm.cache : '') +
      (pm.failed ? ' · 실패 ' + pm.failed + (pm.failedKeys && pm.failedKeys.length ? ' (' + esc(pm.failedKeys.join(', ')) + ')' : '') : '') +
      '<br>추출 기준: 보물섬 🤖 지금 장세 자동 프리셋 · 🏆 TOP 5만 · 보유 종목 제외 스위치 기본 OFF(보유 포함) · 정렬 점수순/손익비순. 중복 종목은 한 번만 채점(list 태그 score/rr/both).';
  }

  /* ---------------- ⑤ context ---------------- */
  function renderContext() {
    const d = state.data;
    const cr = d.apps.crash;
    const pr = d.apps.prophet;
    const qu = d.apps.quant;
    const rd = d.apps.radar;
    const mn = d.apps.mnav;
    const dr = d.apps.derivatives;
    const mi = d.apps.miniapp || {};
    const base = d.baseline.pooledPct;
    const liveCrash = state.live && state.live.crashRisk != null ? state.live.crashRisk : null;
    const crashScore = liveCrash != null ? liveCrash : cr.score;
    const hist = (cr.history || []).slice(0, 7).reverse();

    const crashCard = [
      '<div class="ctx-card">',
      '  <div class="ctx-head"><div class="ctx-title">🛡️ 크래시 레이더</div><span class="ctx-date">' + esc(cr.updatedAtKst || '—') + '</span></div>',
      '  <div class="ctx-big"><span class="ctx-score ' + crashCls(crashScore) + '">' + (crashScore == null ? '—' : crashScore) + '<small>/100</small></span>',
      '    <span class="ctx-band ' + crashCls(crashScore) + '">' + esc(cr.bandLabel || '—') + ' · ' + esc(cr.statusText || '—') + '</span>',
      dcLine(cr.change), '</div>',
      '  <div class="gauge"><div class="gauge-track"><div class="gauge-seg g-seg-0"></div><div class="gauge-seg g-seg-1"></div><div class="gauge-seg g-seg-2"></div><div class="gauge-seg g-seg-3"></div><div class="gauge-seg g-seg-4"></div></div>',
      '    <div class="gauge-mark" style="left:calc(' + Math.max(0, Math.min(100, crashScore || 0)) + '% - 1px)"></div>',
      '    <div class="gauge-scale"><span>0</span><span>20</span><span>40</span><span>60</span><span>80</span><span>100</span></div></div>',
      '  <div class="ctx-meaning">' + esc(cr.bandMeaning || '') + ' · 기준일 ' + esc(cr.latestObservation || '—') + (liveCrash != null ? ' · <b class="accent">라이브 확인 ' + liveCrash + '</b>' : '') + '</div>',
      '  <div class="groups">',
      ['credit', 'market', 'financial', 'recession'].map((k) => {
        const g = (cr.groups || {})[k] || {};
        const v = g.score == null ? 0 : g.score;
        return '<div class="grp"><div class="grp-top"><span>' + esc(g.label || k) + '</span><span class="grp-num">' + (g.score == null ? '—' : g.score) + '</span></div>' +
          '<div class="bar-track" style="margin-top:4px"><div class="bar-fill' + (v >= 50 ? ' neg' : '') + '" style="width:' + Math.min(100, v) + '%"></div></div></div>';
      }).join(''),
      '  </div>',
      '  <div class="metric-grid">',
      '    <div class="metric"><div class="metric-l">VIX</div><div class="metric-v">' + num(cr.vix, 2) + '</div></div>',
      '    <div class="metric"><div class="metric-l">VVIX</div><div class="metric-v">' + num(cr.vvix, 1) + '</div></div>',
      '    <div class="metric"><div class="metric-l">HY OAS</div><div class="metric-v">' + num(cr.hyOas, 2) + '%</div></div>',
      '    <div class="metric"><div class="metric-l">10Y−2Y</div><div class="metric-v">' + num(cr.yieldSpread10y2y, 2) + '</div></div>',
      '    <div class="metric"><div class="metric-l">10Y−3M</div><div class="metric-v">' + num(cr.yieldSpread10y3m, 2) + '</div></div>',
      '    <div class="metric"><div class="metric-l">S&amp;P 200일 이격</div><div class="metric-v">' + signed(cr.sp500_200maGap, 1) + '%</div></div>',
      '  </div>',
      hist.length ? '  <div class="hist-bars">' + hist.map((h) =>
        '<div class="hist-col"><span class="hist-val">' + h.score + '</span><div class="hist-bar' + (h.score < 35 ? ' low' : '') + '" style="height:' + Math.max(4, Math.min(46, Math.round(h.score * 0.46))) + 'px"></div><span class="hist-date">' + esc(shortDate(h.date)) + '</span></div>'
      ).join('') + '</div>' : '',
      '  <div class="src-note">' + esc(cr.formulaNote || '') + '</div>',
      '</div>'
    ].join('');

    function dcLine(change) {
      if (!change) return '';
      return '<span class="tag ' + (change.delta <= 0 ? 'pos' : 'neg') + '">' + (change.delta <= 0 ? '▼' : '▲') + ' ' + Math.abs(change.delta) + ' <span class="dim">(' + change.days + '거래일 전 ' + change.from + ')</span></span>';
    }

    const sectors = pr.sectors || [];
    const pdv = pr.divergence || null;
    const prophetCard = [
      '<div class="ctx-card">',
      '  <div class="ctx-head"><div class="ctx-title">🔮 예언자 ' + (pr.sectorCount || 15) + '섹터</div><span class="ctx-date">' + esc(pr.updatedAtKst || '—') + '</span></div>',
      '  <div class="app-facts" style="margin-bottom:8px">',
      '    <span class="fact">누적 예상 ' + pr.forecastCount + '건</span><span class="fact">채점 ' + pr.graded + '건</span>',
      '    <span class="fact">▲ 상향 ' + ((pr.directionCounts || {})['상향'] || 0) + '</span><span class="fact">▬ 보합 ' + ((pr.directionCounts || {})['보합'] || 0) + '</span><span class="fact">▼ 하향 ' + ((pr.directionCounts || {})['하향'] || 0) + '</span>',
      '  </div>',
      pdv ? '  <div class="app-facts" style="margin-bottom:8px">' +
        '<span class="fact">🟢 바닥 매집 의심 ' + ((pdv.accumulation || {}).tracked || 0) + '건</span>' +
        '<span class="fact">🔴 고점 물량 소화 ' + ((pdv.distribution || {}).tracked || 0) + '건</span>' +
        (pdv.sampleOk ? '<span class="fact">괴리 적중 ' + pct(pdv.pct) + ' (' + pdv.hits + '/' + pdv.graded + ')</span>'
          : '<span class="tag warn">괴리 표본 축적 중(' + (pdv.tracked || 0) + '건)</span>') + '</div>' : '',
      '  <div class="sector-grid">',
      sectors.map((s) => {
        const w = s.weather;
        const cls = w == null ? '' : w >= 61 ? 'good' : w <= 40 ? 'neg' : 'muted';
        return '<div class="sector-chip" title="' + esc((s.label || '') + ' · 기대 3개월 ' + signed(s.expected3mPct, 2) + '%') + '">' +
          '<div class="sector-top"><span class="sector-ic">' + esc(s.icon || '') + '</span><span class="sector-nm">' + esc(s.name || s.id) + '</span></div>' +
          '<div class="sector-bot"><span class="sector-temp ' + cls + '">' + num(w, 0) + '</span>' + dirHtml(s.direction) + '</div></div>';
      }).join(''),
      '  </div>',
      '  <div class="src-note">' + esc(pr.gradingRule || '') + (pr.note ? ' ' + esc(pr.note) : '') + '</div>',
      '</div>'
    ].join('');

    const leaders = qu.leaders || {};
    const leaderLabels = { quality: '퀄리티', momentum: '모멘텀', earnings: '어닝' };
    const quantCard = [
      '<div class="ctx-card">',
      '  <div class="ctx-head"><div class="ctx-title">📊 퀀트투자</div><span class="ctx-date">' + esc(qu.generatedAtKst || '—') + ' · 기준 ' + esc(qu.asOf || '—') + '</span></div>',
      '  <div>',
      Object.keys(leaderLabels).map((k) => {
        const l = leaders[k];
        if (!l) return '';
        return '<div class="leader-row"><div class="leader-l"><span class="leader-tag">' + leaderLabels[k] + '</span><span class="leader-name">' + esc(l.ticker) + ' <span class="dim small">' + esc(l.sector || '') + '</span></span></div><span class="leader-score">' + num(l.score, 1) + '</span></div>';
      }).join(''),
      '  </div>',
      '  <div class="app-facts"><span class="fact">유니버스 ' + comma(qu.universe) + '종목</span><span class="fact">분석 ' + comma(qu.count) + '종목</span><span class="fact">선행 TOP 1위</span></div>',
      '  <div class="src-note">' + esc(qu.note || '') + '</div>',
      '</div>'
    ].join('');

    const lines = rd.lines || {};
    const radarCard = [
      '<div class="ctx-card">',
      '  <div class="ctx-head"><div class="ctx-title">📈 종목 레이더</div><span class="ctx-date">' + esc(rd.generatedAtKst || '—') + '</span></div>',
      '  <div>',
      ['d150', 'd300', 'w150', 'w300'].map((k) => {
        const l = lines[k];
        if (!l) return '';
        const p = l.abovePct == null ? 0 : l.abovePct;
        return '<div class="line-row"><span class="line-lbl">' + esc(l.label) + '</span><div class="line-bar"><div class="bar-track"><div class="bar-fill' + (p < 40 ? ' neg' : '') + '" style="width:' + Math.min(100, p) + '%"></div></div></div>' +
          '<span class="line-pct ' + (p >= 50 ? 'good' : 'muted') + '">' + l.above + '/' + l.n + ' (' + pct(l.abovePct) + ')</span></div>';
      }).join(''),
      '  </div>',
      '  <div class="app-facts"><span class="fact">보유 ' + rd.count + '종목</span><span class="fact">지지 테스트 ' + rd.nearSupportTotal + '건</span><span class="fact">평균 RSI ' + num(rd.avgRsi, 1) + '</span></div>',
      '  <div class="src-note">150·300일선 · 150·300주선 위에 있는 비율 · 지지 테스트 = 선 위 0~3% 이내</div>',
      '</div>'
    ].join('');

    const kw = mn.keyWeekly || {};
    const mnavCard = [
      '<div class="ctx-card">',
      '  <div class="ctx-head"><div class="ctx-title">🪙 MNAV · 비트코인</div><span class="ctx-date">' + esc(mn.updatedAtKst || '—') + '</span></div>',
      '  <div class="kv">',
      '    <div class="kv-cell"><div class="kv-l">BTC 현재가</div><div class="kv-v">$' + comma(Math.round(mn.btcPrice || 0)) + '</div></div>',
      '    <div class="kv-cell"><div class="kv-l">MVRV Z <span class="dim">(' + esc(mn.mvrvDate || '—') + ')</span></div><div class="kv-v ' + (Number(mn.mvrvZ) < 0 ? 'good' : '') + '">' + signed(mn.mvrvZ, 3) + '</div></div>',
      '    <div class="kv-cell"><div class="kv-l">MSTR mNAV <span class="dim">(' + esc(mn.mstrMnavDate || '—') + ')</span></div><div class="kv-v">' + num(mn.mstrMnav, 2) + '</div></div>',
      '    <div class="kv-cell"><div class="kv-l">BTC 보유</div><div class="kv-v">' + comma(mn.btcHoldings) + '</div></div>',
      kw['150'] ? '    <div class="kv-cell"><div class="kv-l">150주선</div><div class="kv-v ' + (kw['150'].above ? 'good' : 'neg') + '">' + signed(kw['150'].distPct, 1) + '%</div></div>' : '',
      kw['480'] ? '    <div class="kv-cell"><div class="kv-l">480주선</div><div class="kv-v ' + (kw['480'].above ? 'good' : 'neg') + '">' + signed(kw['480'].distPct, 1) + '%</div></div>' : '',
      '  </div>',
      '  <div class="src-note">' + esc(mn.note || '') + '</div>',
      '</div>'
    ].join('');

    const ls = dr.latestSnapshot || {};
    const derivSnapCard = [
      '<div class="ctx-card">',
      '  <div class="ctx-head"><div class="ctx-title">📡 파생 레이더 최신 스냅샷</div><span class="ctx-date">기준 ' + esc(ls.asOf || '—') + '</span></div>',
      '  <div class="kv">',
      '    <div class="kv-cell"><div class="kv-l">기록 종목</div><div class="kv-v">' + (ls.count != null ? ls.count : '—') + '종목</div></div>',
      '    <div class="kv-cell"><div class="kv-l">예측 혼조 근접</div><div class="kv-v">' + (ls.nearNeutral != null ? ls.nearNeutral : '—') + ' / ' + (ls.count != null ? ls.count : '—') + '</div></div>',
      '    <div class="kv-cell"><div class="kv-l">GEX 양수 / 음수</div><div class="kv-v"><span class="good">' + (ls.gexPositive != null ? ls.gexPositive : '—') + '</span> / <span class="neg">' + (ls.gexNegative != null ? ls.gexNegative : '—') + '</span></div></div>',
      '    <div class="kv-cell"><div class="kv-l">풋 벽 지지</div><div class="kv-v">' + (ls.putWallSupport != null ? ls.putWallSupport : '—') + ' / ' + (ls.withWalls != null ? ls.withWalls : '—') + '</div></div>',
      '    <div class="kv-cell"><div class="kv-l">평균 PCR</div><div class="kv-v">' + num(ls.avgPcr, 2) + '</div></div>',
      '    <div class="kv-cell"><div class="kv-l">당시 VIX · 크래시</div><div class="kv-v">' + num(ls.vix, 1) + ' · ' + num(ls.avgCrash, 0) + '</div></div>',
      '    <div class="kv-cell"><div class="kv-l">⚠️ VIX 백워데이션</div><div class="kv-v">' + (ls.vixBackwardationKnown ? ls.vixBackwardation + ' / ' + ls.vixBackwardationKnown : '—') + '</div></div>',
      '    <div class="kv-cell"><div class="kv-l">🧱 VPOC+벽 합류</div><div class="kv-v">' + (ls.vpocConfluence != null ? ls.vpocConfluence + ' / ' + (ls.vpocKnown != null ? ls.vpocKnown : ls.count) : '—') + '</div></div>',
      '  </div>',
      '  <div class="src-note">기준일 ' + esc(ls.asOf || '—') + ' 예측들은 3거래일 뒤부터 순차 채점됩니다. 풋 벽 지지 = 현재가가 풋 벽 위 0~5% 안. VIX 백워데이션은 VIX > VIX3M, VPOC+벽 합류는 현물 매물대 VPOC가 풋/콜 벽과 1% 안으로 겹친 예측 수입니다(신규 필드는 다음 스냅샷부터 채워집니다).</div>',
      '</div>'
    ].join('');

    const mSemi = mi.semiconductor || {};
    const mRad = mi.movingAverageRadar || {};
    const mNews = mi.newsSurge || {};
    const mBrief = mi.marketBriefing || {};
    const mCnt = mRad.countsTickers || {};
    const c150 = mCnt.d150 || {}, c300 = mCnt.d300 || {};
    const mHist = mi.historyDates || {};
    const surgeTxt = (mNews.recentSurges || []).map((s) => s.ticker + (s.flag ? ' ' + s.flag.replace(' 급증', '').replace('뉴스 ', '') : '')).join(' · ') || '없음';
    const moodTxt = String(mBrief.moodVsFlow || '—').replace('브리핑 ', '').replace('실제 지수 ', '지수 ').replace('실제 흐름', '실제 흐름');
    const miniCard = [
      '<div class="ctx-card">',
      '  <div class="ctx-head"><div class="ctx-title">🧩 미니앱 4종 신호</div><span class="ctx-date">' + esc(mi.updatedAtKst || '—') + '</span></div>',
      '  <div class="kv">',
      '    <div class="kv-cell"><div class="kv-l">🔌 반도체 현물가 <span class="dim">(' + esc(mSemi.asof || '—') + ')</span></div><div class="kv-v ' + (mSemi.signal === '상승' ? 'good' : mSemi.signal === '하락' ? 'neg' : '') + '">' + esc(mSemi.signal || '—') + ' <span class="dim">' + signed(mSemi.score, 2) + '</span></div></div>',
      '    <div class="kv-cell"><div class="kv-l">📡 150일선 근접 <span class="dim">(' + esc(mRad.dataDate || '—') + ')</span></div><div class="kv-v">상승근접 ' + (c150.S || 0) + ' · 하락근접 ' + (c150.H || 0) + '</div></div>',
      '    <div class="kv-cell"><div class="kv-l">📡 300일선 근접</div><div class="kv-v">상승근접 ' + (c300.S || 0) + ' · 하락근접 ' + (c300.H || 0) + '</div></div>',
      '    <div class="kv-cell"><div class="kv-l">🗂️ 뉴스 급증 <span class="dim">(' + esc(mNews.asof || '—') + ')</span></div><div class="kv-v">' + esc(surgeTxt) + '</div></div>',
      '    <div class="kv-cell"><div class="kv-l">📈 증시 브리핑 심리 <span class="dim">(' + esc(mBrief.asof || '—') + ')</span></div><div class="kv-v ' + (mBrief.tone === '긍정' ? 'good' : mBrief.tone === '부정' ? 'neg' : '') + '">' + esc(mBrief.tone || '—') + ' <span class="dim">' + signed(mBrief.toneScore, 2) + '</span></div></div>',
      '    <div class="kv-cell"><div class="kv-l">브리핑 vs 실제 흐름</div><div class="kv-v">' + esc(moodTxt) + '</div></div>',
      '  </div>',
      '  <div class="app-facts"><span class="fact">이평선 ' + (mRad.count || '—') + '종목(+지수 ' + (mRad.extraCount || 0) + ')</span><span class="fact">히스토리 반도체 ' + (mHist.semiconductor || 0) + '일 · 뉴스 ' + (mHist.news || 0) + '일 · 브리핑 ' + (mHist.briefing || 0) + '일</span></div>',
      '  <div class="src-note">' + esc(mi.briefDetail || '') + ' · 개인정보 없는 공개 시장 신호만 사용</div>',
      '</div>'
    ].join('');

    $('#ctxGrid').innerHTML = crashCard + prophetCard + quantCard + radarCard + mnavCard + derivSnapCard + miniCard;
  }

  /* ---------------- footer: rules & sources ---------------- */
  function renderRules() {
    const d = state.data;
    const r = d.rules || {};
    const labels = { derivatives: '📡 파생 레이더 채점', prophet: '🔮 예언자 방향 채점', combos: '🎯 신호 조합', crash: '🛡️ 크래시 위험지수', quant: '📊 퀀트투자', mnav: '🪙 MNAV', miniapp: '🧩 미니앱 4종 교차', mediumTerm: '📏 중기 참고(10·20거래일 · 기존 집계 미포함)', treasureIsland: '🏝️ 보물섬 시황 자동 TOP 5(2분류 · 기존 3분류 집계 미포함)' };
    $('#rulesBox').innerHTML = Object.keys(labels).filter((k) => r[k]).map((k) =>
      '<div class="rule-item"><b>' + labels[k] + '</b> — ' + esc(r[k]) + '</div>'
    ).join('');

    const srcLabels = { derivatives: '파생 레이더 predictions', prophet_history: '예언자 forecast_history', prophet_sectors: '예언자 sectors', crash: 'market-crash-alert data', quant: '퀀트투자 quant_data', radar: '종목 레이더 radar', mnav: 'MNAV data', miniapp: '예언자 miniapp_signals(미니앱 4종)', treasure: '🏝️ 보물섬 data(시황 자동 TOP 5)' };
    $('#srcList').innerHTML = (d.sources || []).map((s) => {
      const cls = s.live ? 'ok' : s.ok ? 'warn' : 'neg';
      const stateTxt = s.live ? '라이브' : s.ok ? '로컬 대체' : '실패';
      return '<li><span class="pill ' + (s.ok ? 'ok' : 'warn') + '" style="padding:1px 6px;font-size:10px"><i class="dot ' + (s.live ? '' : 'warn') + '"></i>' + stateTxt + '</span>' +
        '<span>' + esc(srcLabels[s.key] || s.key) + '</span><code>' + esc(s.url) + '</code></li>';
    }).join('');
  }

  /* ---------------- charts: 승률 추이 · 비교 ---------------- */
  function mmdd(dateStr) {
    if (!dateStr) return '';
    const s2 = String(dateStr);
    return s2.length >= 10 ? s2.slice(5, 10) : s2;
  }
  function weekdayShort(dateStr) {
    try {
      const d = new Date(String(dateStr).slice(0, 10) + 'T00:00:00+09:00');
      return ['일', '월', '화', '수', '목', '금', '토'][d.getDay()];
    } catch (e) { return ''; }
  }

  function trendReadoutHtml(idx) {
    const pts = state.trendPts || [];
    if (!pts.length) return '';
    const i = Math.max(0, Math.min(pts.length - 1, idx));
    const p = pts[i];
    const isLatest = i === pts.length - 1;
    const base = state.data.baseline.pooledPct;
    const dayCls = rateCls(p.dailyWinRate, base);
    const cumCls = rateCls(p.cumulativeWinRate, base);
    const wd = weekdayShort(p.date);
    return [
      '<div class="tr-cell is-sel">',
      '  <span class="tr-k">' + (isLatest ? '📍 최신' : '👆 선택') + ' · ' + esc(mmdd(p.date)) + (wd ? ' (' + wd + ')' : '') + '</span>',
      '  <span class="tr-v">' + esc(p.scoredCount) + '건<small>채점</small></span>',
      '  <span class="tr-sub">' + esc(p.hitCount) + '건 적중</span>',
      '</div>',
      '<div class="tr-cell">',
      '  <span class="tr-k">일별 승률</span>',
      '  <span class="tr-v ' + dayCls + '">' + pct(p.dailyWinRate) + '</span>',
      '  <span class="tr-sub">' + esc(p.hitCount) + '/' + esc(p.scoredCount) + ' · 그날 확정</span>',
      '</div>',
      '<div class="tr-cell">',
      '  <span class="tr-k">누적 승률</span>',
      '  <span class="tr-v ' + cumCls + '">' + pct(p.cumulativeWinRate) + '</span>',
      '  <span class="tr-sub">' + esc(p.cumulativeHits) + '/' + esc(p.cumulativeCount) + ' · 전체</span>',
      '</div>'
    ].join('');
  }

  function applyTrendMarker(idx) {
    const g = state.trendGeo;
    if (!g) return;
    const i = Math.max(0, Math.min(g.n - 1, idx));
    state.trendIdx = i;
    const svg = $('#trendChart svg');
    if (svg) {
      const x = g.xs[i], y = g.cumY[i];
      const line = svg.querySelector('.trm-line');
      const ring = svg.querySelector('.trm-ring');
      if (line) { line.setAttribute('x1', x.toFixed(1)); line.setAttribute('x2', x.toFixed(1)); }
      if (ring) { ring.setAttribute('cx', x.toFixed(1)); ring.setAttribute('cy', y.toFixed(1)); }
    }
    const ro = $('#trendReadout');
    if (ro) ro.innerHTML = trendReadoutHtml(i);
  }

  function renderTrend(keepIdx) {
    const box = $('#trendChart');
    const ro = $('#trendReadout');
    if (!box || !ro) return;
    const pts = (state.data && state.data.dailyTrend) || [];
    state.trendPts = pts;
    if (!pts.length) {
      box.innerHTML = '<div class="empty">아직 채점 결과가 확정된 예측이 없어 추이를 그릴 수 없습니다.</div>';
      ro.innerHTML = '';
      state.trendGeo = null;
      return;
    }
    const W = Math.max(260, Math.round(box.clientWidth || 320));
    const H = W < 520 ? 200 : 236;
    const padL = 34, padR = 12, padT = 12, padB = 24;
    const plotW = W - padL - padR, plotH = H - padT - padB;
    const n = pts.length;
    const xAt = (i) => (n === 1 ? padL + plotW / 2 : padL + (plotW * i) / (n - 1));
    const yAt = (v) => padT + plotH * (1 - Math.max(0, Math.min(100, Number(v) || 0)) / 100);
    const xs = pts.map((_, i) => xAt(i));
    const cumY = pts.map((p) => yAt(p.cumulativeWinRate));
    const dayY = pts.map((p) => yAt(p.dailyWinRate));

    state.trendUid = (state.trendUid || 0) + 1;
    const uid = 'tr' + state.trendUid;
    const parts = [];
    parts.push('<svg viewBox="0 0 ' + W + ' ' + H + '" width="' + W + '" height="' + H + '" role="img" aria-label="일별·누적 승률 추이 그래프" preserveAspectRatio="xMidYMid meet">');
    parts.push('<defs>');
    parts.push('<linearGradient id="' + uid + 'a" x1="0" y1="0" x2="0" y2="1">' +
      '<stop offset="0%" stop-color="var(--gold)" stop-opacity=".30"/>' +
      '<stop offset="100%" stop-color="var(--gold)" stop-opacity="0"/></linearGradient>');
    parts.push('<linearGradient id="' + uid + 'b" x1="0" y1="0" x2="0" y2="1">' +
      '<stop offset="0%" stop-color="var(--accent)" stop-opacity=".55"/>' +
      '<stop offset="100%" stop-color="var(--accent)" stop-opacity=".10"/></linearGradient>');
    parts.push('</defs>');

    [0, 25, 50, 75, 100].forEach((v) => {
      const y = yAt(v);
      const is50 = v === 50;
      parts.push('<line x1="' + padL + '" y1="' + y.toFixed(1) + '" x2="' + (W - padR) + '" y2="' + y.toFixed(1) + '" stroke="' + (is50 ? 'var(--muted)' : 'var(--line)') + '" stroke-width="' + (is50 ? '1.2' : '1') + '"' + (is50 ? ' stroke-dasharray="4 4"' : '') + ' opacity="' + (is50 ? '.75' : '.9') + '"/>');
      parts.push('<text x="' + (padL - 6) + '" y="' + (y + 3.2).toFixed(1) + '" text-anchor="end" font-size="9.5" fill="' + (is50 ? 'var(--muted)' : 'var(--faint)') + '" font-weight="' + (is50 ? '700' : '500') + '">' + v + '%</text>');
    });

    const slot = n === 1 ? plotW : plotW / (n - 1);
    const bw = Math.max(5, Math.min(18, slot * 0.34));
    pts.forEach((p, i) => {
      const x = xs[i] - bw / 2;
      const y = dayY[i];
      const h = Math.max(2, yAt(0) - y);
      parts.push('<rect x="' + x.toFixed(1) + '" y="' + y.toFixed(1) + '" width="' + bw.toFixed(1) + '" height="' + h.toFixed(1) + '" rx="' + Math.min(4, bw / 2).toFixed(1) + '" fill="url(#' + uid + 'b)"/>');
    });

    const linePts = pts.map((p, i) => xs[i].toFixed(1) + ',' + cumY[i].toFixed(1)).join(' ');
    const areaPath = 'M ' + xs[0].toFixed(1) + ' ' + (padT + plotH).toFixed(1) +
      ' L ' + pts.map((p, i) => xs[i].toFixed(1) + ' ' + cumY[i].toFixed(1)).join(' L ') +
      ' L ' + xs[n - 1].toFixed(1) + ' ' + (padT + plotH).toFixed(1) + ' Z';
    parts.push('<path d="' + areaPath + '" fill="url(#' + uid + 'a)"/>');
    if (n > 1) {
      parts.push('<polyline points="' + linePts + '" fill="none" stroke="var(--gold)" stroke-width="2.4" stroke-linejoin="round" stroke-linecap="round"/>');
    }
    pts.forEach((p, i) => {
      parts.push('<circle cx="' + xs[i].toFixed(1) + '" cy="' + cumY[i].toFixed(1) + '" r="3.6" fill="var(--surface)" stroke="var(--gold)" stroke-width="2.2"/>');
    });

    const step = n <= 7 ? 1 : Math.ceil(n / 6);
    pts.forEach((p, i) => {
      const show = i === 0 || i === n - 1 || i % step === 0;
      if (!show) return;
      if (step > 1 && i === n - 2) return;
      const isLast = n > 1 && i === n - 1;
      const tx = isLast ? (W - 1) : xs[i];
      const anchor = isLast ? 'end' : 'middle';
      parts.push('<text x="' + tx.toFixed(1) + '" y="' + (H - 7) + '" text-anchor="' + anchor + '" font-size="9.5" fill="var(--faint)">' + esc(mmdd(p.date)) + '</text>');
    });

    parts.push('<g class="tr-marker">' +
      '<line class="trm-line" x1="0" y1="' + padT + '" x2="0" y2="' + (padT + plotH) + '" stroke="var(--text)" stroke-width="1" stroke-dasharray="3 3" opacity=".45"/>' +
      '<circle class="trm-ring" cx="0" cy="0" r="6.5" fill="none" stroke="var(--text)" stroke-width="2" opacity=".85"/>' +
      '</g>');
    parts.push('<rect class="tr-hit" x="' + padL + '" y="' + padT + '" width="' + plotW + '" height="' + plotH + '" fill="transparent"/>');
    parts.push('</svg>');
    box.innerHTML = parts.join('');

    state.trendGeo = { W: W, H: H, padL: padL, padR: padR, padT: padT, padB: padB, plotW: plotW, plotH: plotH, xs: xs, cumY: cumY, dayY: dayY, n: n };
    let idx = (typeof keepIdx === 'number' && keepIdx >= 0) ? Math.min(keepIdx, n - 1) : (state.trendIdx >= 0 ? Math.min(state.trendIdx, n - 1) : n - 1);
    applyTrendMarker(idx);
  }

  function bindTrendEvents() {
    const box = $('#trendChart');
    if (!box) return;
    const pick = (clientX) => {
      const g = state.trendGeo;
      const svg = box.querySelector('svg');
      if (!g || !svg) return;
      const rect = svg.getBoundingClientRect();
      if (!rect.width) return;
      const x = (clientX - rect.left) * (g.W / rect.width);
      let best = 0, bestD = Infinity;
      g.xs.forEach((px, i) => { const d = Math.abs(px - x); if (d < bestD) { bestD = d; best = i; } });
      if (best !== state.trendIdx) applyTrendMarker(best);
    };
    box.addEventListener('pointermove', (e) => pick(e.clientX));
    box.addEventListener('pointerdown', (e) => pick(e.clientX));
    box.addEventListener('touchstart', (e) => { if (e.touches && e.touches[0]) pick(e.touches[0].clientX); }, { passive: true });
    box.addEventListener('touchmove', (e) => { if (e.touches && e.touches[0]) pick(e.touches[0].clientX); }, { passive: true });
    box.addEventListener('contextmenu', (e) => e.preventDefault());
  }

  function kindBadge(it) {
    const sc = it.signalCount || 2;
    const label = it.kind === 'combo' ? ('결합 ' + sc) : '단일';
    const cls = it.kind === 'combo' ? (sc >= 3 ? 'k-combo3' : 'k-combo') : 'k-single';
    return '<span class="kind-badge ' + cls + '">' + label + '</span>';
  }

  function compareRowHtml(it, base) {
    const rc = rateCls(it.pct, base);
    const cls = it.sampleOk ? rc : 'muted';
    const fillCls = it.sampleOk
      ? (rc === 'good' ? ' is-good' : rc === 'gold' ? ' is-gold' : rc === 'neg' ? ' is-neg' : '')
      : ' hatched';
    const emojis = (it.apps || []).map((a) => APP_EMOJI[a] || '').join('');
    const lift = it.liftPp;
    const liftHtml = lift == null ? '' : lift > 0
      ? '<span class="lift-up">▲ +' + num(lift, 1) + '%p</span>'
      : lift < 0 ? '<span class="lift-down">▼ ' + num(lift, 1) + '%p</span>' : '<span class="dim">– 0%p</span>';
    const w = Math.max(0, Math.min(100, Number(it.pct) || 0));
    const refTag = it.sampleOk ? '' : '<span class="ref-tag">표본 ' + it.n + '건 · 참고</span>';
    return [
      '<div class="cmp-row' + (it.sampleOk ? '' : ' is-ref') + '">',
      '  <div class="cmp-top">',
      kindBadge(it),
      relBadge(it),
      confBadge(confOf(it)),
      '    <span class="cmp-label">' + esc(it.label) + '</span>',
      '    <span class="cmp-val ' + cls + '">' + pct(it.pct) + '</span>',
      '    <span class="cmp-n">' + it.hits + '/' + it.n + '</span>',
      '  </div>',
      '  <div class="cmp-track"><div class="cmp-fill' + fillCls + '" style="width:' + w + '%"></div><div class="cmp-base" style="left:' + Math.max(0, Math.min(100, Number(base) || 0)) + '%"></div></div>',
      '  <div class="cmp-sub">',
      '    <span>' + (emojis ? emojis + ' ' : '') + esc(it.detail || '') + (it.reliability === 'low' && it.reliabilityNote ? ' <span class="cmp-caveat">⚠️ ' + esc(it.reliabilityNote) + '</span>' : '') + '</span>',
      '    <span>' + liftHtml + refTag + '</span>',
      '  </div>',
      '</div>'
    ].join('');
  }

  function renderCompare() {
    const d = state.data;
    const cmp = d.comparison;
    const bars = $('#compareBars');
    if (!cmp || !bars) return;
    const base = d.baseline.pooledPct;
    const items = cmp.items || [];
    const pend = cmp.pending || [];
    const f = state.compareFilter;
    const counts = {
      all: items.length,
      single: items.filter((x) => x.kind === 'single').length,
      combo: items.filter((x) => x.kind === 'combo').length
    };
    $('#compareChips').innerHTML = [['all', '전체'], ['single', '단일 신호'], ['combo', '결합 신호']].map(([k, label]) =>
      '<button class="chip' + (f === k ? ' is-on' : '') + '" type="button" data-kind="' + k + '" role="tab" aria-selected="' + (f === k) + '">' + label + ' ' + (counts[k] || 0) + '</button>'
    ).join('');

    $('#compareLead').innerHTML = '기준선(전체 평균)은 <b>' + pct(base) + '</b> (' + d.baseline.pooled.hits + '/' + d.baseline.pooled.n + '). 막대가 점선보다 길면 평균을 웃도는 신호입니다. ' +
      '<span class="kind-badge k-single">단일</span> 신호와 <span class="kind-badge k-combo">결합</span> 교차 신호를 적중률 순으로 비교합니다.';

    const list = f === 'all' ? items : items.filter((x) => x.kind === f);
    bars.innerHTML = list.length ? list.map((it) => compareRowHtml(it, base)).join('')
      : '<div class="empty">조건에 맞는 채점 완료 신호가 아직 없습니다.</div>';

    const pendFiltered = f === 'all' ? pend : pend.filter((x) => x.kind === f);
    const pendCombos = pendFiltered.filter((x) => x.kind === 'combo');
    const pendSingles = pendFiltered.filter((x) => x.kind === 'single');
    let pendHtml = '';
    if (pendCombos.length || pendSingles.length) {
      pendHtml += '<div class="cmp-pending-title">⏳ 표본 축적 중 (채점 0건)</div>';
      if (pendCombos.length) {
        pendHtml += '<div class="cmp-pend-chips">' + pendCombos.map((it) =>
          '<span class="pend-chip">' + kindBadge(it) + ' <span>' + esc(it.label) + '</span></span>'
        ).join('') + '</div>';
      }
      if (pendSingles.length) {
        pendHtml += '<div class="pend-singles">단일: ' + pendSingles.map((it) => esc(it.label)).join(' · ') + '</div>';
      }
    }
    $('#comparePending').innerHTML = pendHtml;

    const src = cmp.sources || [];
    $('#compareSources').innerHTML = src.map((s) => {
      const hasPct = s.pct != null;
      return '<span class="src-pill' + (s.isBaseline ? ' is-base' : '') + '" title="' + esc(s.label + ' · ' + s.detail) + '">' +
        '<span>' + esc(s.emoji + ' ' + s.name) + '</span>' +
        (hasPct ? '<b class="' + rateCls(s.pct, base) + '">' + pct(s.pct) + '</b><span class="dim">(' + s.hits + '/' + s.n + ')</span>'
          : '<span class="warn">' + (s.key === 'prophet' ? '채점 전' : '채점 제외') + '</span>') +
        '<span class="sp-detail">' + esc(s.detail) + '</span></span>';
    }).join('');

    $('#compareNote').innerHTML = '※ 단일 = 조건 1개, 결합 = 조건 2·3개 교차(📡 파생 레이더 · 🛡️ 크래시 레이더 · 🔮 예언자 섹터 기상 · 옵션 벽 · 🧩 미니앱 4종). 채점 ' +
      esc(d.baseline.minSample || 10) + '건 이상만 진한 막대, 미만은 빗금(참고용)입니다. 세부 표는 ② 신호 조합 랭킹에 있습니다. 막대 길이와 기준선은 3·5거래일 합산(참고) 기준이고, 신호별 3일·5일 성적은 출처 줄의 괄호를 보세요.';
  }

  /* ---------------- render all ---------------- */
  function renderAll() {
    if (!state.data) return;
    renderMeta();
    renderDash();
    renderTrend();
    renderCompare();
    renderCombos();
    renderRecent();
    renderSymbols();
    renderMediumTerm();
    renderContext();
    renderTreasure();
    renderMedalGuide();
    renderRules();
  }

  /* ---------------- 맨 위·섹션 이동 & 플로팅 ↑ 버튼 ---------------- */
  function snapToTop() {
    const root = document.documentElement;
    const prev = root.style.scrollBehavior;
    root.style.scrollBehavior = 'auto';
    window.scrollTo(0, 0);
    root.style.scrollBehavior = prev;
  }
  function scrollToTopSmooth() {
    const reduce = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    if (reduce) { snapToTop(); return; }
    try { window.scrollTo({ top: 0, left: 0, behavior: 'smooth' }); }
    catch (e) { window.scrollTo(0, 0); }
  }

  /* ---------------- events ---------------- */
  function bindEvents() {
    // nav tabs
    const tabs = $$('#navTabs .tab');
    function setActiveTab(id) { tabs.forEach((t) => t.classList.toggle('is-active', t.dataset.target === id)); }
    tabs.forEach((t) => t.addEventListener('click', () => {
      const id = t.dataset.target;
      setActiveTab(id);
      lsSet(LS.section, id);
      if (id === 'secDash') { scrollToTopSmooth(); return; }
      const sec = document.getElementById(id);
      if (sec) sec.scrollIntoView({ behavior: 'smooth', block: 'start' });
    }));
    let raf = null;
    window.addEventListener('scroll', () => {
      if (raf) return;
      raf = requestAnimationFrame(() => {
        raf = null;
        const secs = $$('.sec');
        const y = window.scrollY + 150;
        let cur = secs.length ? secs[0].id : '';
        secs.forEach((s) => { if (s.offsetTop <= y) cur = s.id; });
        if (cur) setActiveTab(cur);
      });
    }, { passive: true });

    // ↑ 맨 위 플로팅 버튼 — 320px 이상 내려가면 표시, 누르면 맨 위로(① 종합 승률)
    const toTopBtn = $('#toTopBtn');
    if (toTopBtn) {
      const SHOW_AT = 320;
      let toTopRaf = null;
      let toTopTimer = null;
      let hiding = false;
      const applyTopState = () => {
        const show = !hiding && window.scrollY > SHOW_AT;
        toTopBtn.classList.toggle('is-show', show);
        toTopBtn.setAttribute('aria-hidden', show ? 'false' : 'true');
        toTopBtn.tabIndex = show ? 0 : -1;
      };
      window.addEventListener('scroll', () => {
        if (hiding && window.scrollY <= SHOW_AT) hiding = false;
        if (toTopRaf) return;
        toTopRaf = requestAnimationFrame(() => { toTopRaf = null; applyTopState(); });
      }, { passive: true });
      toTopBtn.addEventListener('click', () => {
        hiding = true;
        setActiveTab('secDash');
        lsSet(LS.section, 'secDash');
        applyTopState();
        scrollToTopSmooth();
        clearTimeout(toTopTimer);
        toTopTimer = setTimeout(() => { hiding = false; applyTopState(); }, 900);
      });
      applyTopState();
    }

    // chart: compare chips + trend pointer
    const cmpChips = $('#compareChips');
    if (cmpChips) cmpChips.addEventListener('click', (e) => {
      const b = e.target.closest('.chip');
      if (!b) return;
      state.compareFilter = b.dataset.kind || 'all';
      renderCompare();
    });
    bindTrendEvents();
    let resizeTimer = null;
    window.addEventListener('resize', () => {
      clearTimeout(resizeTimer);
      resizeTimer = setTimeout(() => {
        if (state.data && $('#trendChart')) renderTrend(state.trendIdx);
      }, 150);
    });

    // combo chips
    $('#comboChips').addEventListener('click', (e) => {
      const b = e.target.closest('.chip');
      if (!b) return;
      state.comboFilter = b.dataset.group || 'all';
      lsSet(LS.combo, state.comboFilter);
      renderCombos();
    });

    // recent chips
    $('#recentStatusChips').addEventListener('click', (e) => {
      const b = e.target.closest('.chip');
      if (!b) return;
      state.recentStatus = b.dataset.status || 'all';
      state.recentLimit = RECENT_PAGE;
      lsSet(LS.status, state.recentStatus);
      renderRecent();
    });
    $('#recentAppChips').addEventListener('click', (e) => {
      const b = e.target.closest('.chip');
      if (!b) return;
      state.recentApp = b.dataset.app || 'all';
      state.recentLimit = RECENT_PAGE;
      lsSet(LS.app, state.recentApp);
      renderRecent();
    });
    $('#recentMore').addEventListener('click', () => {
      state.recentLimit += RECENT_PAGE;
      renderRecent();
    });

    // 🏝️ 보물섬 TOP 5 기록 스냅샷 더 보기
    const tsMore = $('#tsMore');
    if (tsMore) tsMore.addEventListener('click', () => {
      state.tsLimit = (state.tsLimit || 3) + 3;
      renderTreasure();
    });

    // symbol sort
    $('#symbolSort').addEventListener('click', (e) => {
      const b = e.target.closest('.chip');
      if (!b) return;
      state.symbolSort = b.dataset.sort || 'rate';
      lsSet(LS.sort, state.symbolSort);
      renderSymbols();
    });

    // refresh
    $('#refreshBtn').addEventListener('click', async () => {
      if (state.loading) return;
      const btn = $('#refreshBtn');
      btn.classList.add('busy');
      try {
        await loadData();
        toast('최신 요약으로 갱신했습니다 · ' + state.data.generatedAtKst);
        fetchLive();
      } catch (e) {
        toast('불러오지 못했습니다. 잠시 뒤 다시 시도해 주세요.');
      } finally {
        btn.classList.remove('busy');
      }
    });

    // theme
    $('#themeBtn').addEventListener('click', () => {
      const cur = document.documentElement.getAttribute('data-theme') === 'light' ? 'light' : 'dark';
      const next = cur === 'light' ? 'dark' : 'light';
      setTheme(next);
      lsSet(LS.theme, next);
      toast(next === 'light' ? '라이트 모드' : '다크 모드');
    });
  }

  function setTheme(t) {
    document.documentElement.setAttribute('data-theme', t === 'light' ? 'light' : 'dark');
    const btn = $('#themeBtn');
    if (btn) btn.textContent = t === 'light' ? '☀️' : '🌙';
    const meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.setAttribute('content', t === 'light' ? '#f4f6fb' : '#070b12');
  }

  function initTheme() {
    const saved = lsGet(LS.theme);
    if (saved === 'light' || saved === 'dark') { setTheme(saved); return; }
    const prefersLight = window.matchMedia && window.matchMedia('(prefers-color-scheme: light)').matches;
    setTheme(prefersLight ? 'light' : 'dark');
  }

  function initFilters() {
    const c = lsGet(LS.combo); if (c && ['all', 'expiry', 'macro', 'option', 'prob'].indexOf(c) >= 0) state.comboFilter = c;
    const s = lsGet(LS.status); if (s && ['all', 'hit', 'miss', 'pending'].indexOf(s) >= 0) state.recentStatus = s;
    const a = lsGet(LS.app); if (a && ['all', 'derivatives', 'prophet'].indexOf(a) >= 0) state.recentApp = a;
    const so = lsGet(LS.sort); if (so === 'graded' || so === 'rate') state.symbolSort = so;
  }

  /* ---------------- data ---------------- */
  async function loadData() {
    state.loading = true;
    try {
      const res = await fetch(DATA_URL + '?t=' + Date.now(), { cache: 'no-store' });
      if (!res.ok) throw new Error('HTTP ' + res.status);
      const data = await res.json();
      state.data = data;
      renderAll();
    } catch (e) {
      const meta = $('#metaRow');
      if (meta) meta.innerHTML = '<span class="pill warn"><i class="dot warn"></i>요약 데이터를 불러오지 못했습니다</span>';
      throw e;
    } finally {
      state.loading = false;
    }
  }

  function kstTimeLabel(d) {
    try {
      return new Intl.DateTimeFormat('ko-KR', { timeZone: 'Asia/Seoul', hour: '2-digit', minute: '2-digit', hour12: false }).format(d) + ' KST';
    } catch (e) { return ''; }
  }

  async function fetchLive() {
    if (!window.fetch) return;
    try {
      const ctl = typeof AbortController !== 'undefined' ? new AbortController() : null;
      const timer = ctl ? setTimeout(() => ctl.abort(), 6000) : null;
      const res = await fetch(LIVE_URL + '?t=' + Date.now(), ctl ? { signal: ctl.signal, cache: 'no-store' } : { cache: 'no-store' });
      if (timer) clearTimeout(timer);
      if (!res.ok) return;
      const arr = await res.json();
      const last = Array.isArray(arr) && arr.length ? arr[arr.length - 1] : null;
      if (!last || last.crash_risk == null) return;
      const prev = state.live ? state.live.crashRisk : null;
      state.live = { crashRisk: last.crash_risk, recordedAt: last.recorded_at, atLabel: kstTimeLabel(new Date()) };
      if (state.data) {
        renderMeta();
        if (prev !== state.live.crashRisk) { renderDash(); renderContext(); }
      }
    } catch (e) {
      /* 라이브 보충 실패는 조용히 무시 — 정적 요약은 그대로 표시 */
    }
  }

  function init() {
    initTheme();
    initFilters();
    bindEvents();
    snapToTop();
    // 첫 진입·새로고침 시 항상 맨 위(① 종합 승률)에서 시작 — 저장된 섹션으로 자동 점프하지 않는다
    loadData()
      .then(() => { snapToTop(); fetchLive(); })
      .catch(() => { toast('요약 데이터를 불러오지 못했습니다'); });
    window.addEventListener('load', snapToTop);
    if ('serviceWorker' in navigator) {
      window.addEventListener('load', () => {
        navigator.serviceWorker.register('/sw.js').catch(() => { /* 설치 조건용 SW — 실패해도 앱 동작에는 영향 없음 */ });
      });
    }
  }

  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init);
  else init();
})();
