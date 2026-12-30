#!/usr/bin/env python3
"""🏆 승률표 — 6개 앱 공개 JSON을 읽어 통합 채점·신호 조합 승률을 계산한다.

  python3 scripts/score.py            → data/winrate.json · public/data/winrate.json 생성
  python3 scripts/score.py --dry      → 파일을 쓰지 않고 요약만 출력

읽어 오는 공개 JSON (모두 CORS 공개·인증 불필요)
  · derivatives-radar  data/predictions.json   파생 레이더 h3/h5 예측·채점(Brier)·macroContext
  · prophet            data/forecast_history.json  예언자 일일 섹터 예상 스냅샷
  · prophet            data/sectors.json          예언자 현재 15섹터 기상·기대수익률
  · market-crash-alert data.json                  크래시 위험지수 원천 관측치(0~100 공식 재계산)
  · quant-investing    data/quant_data.json       퀀트 선행 TOP·교차 컨텍스트(현재 스냅샷)
  · stock-radar        data/radar.json            보유 29종목 150·300일/주선 위치
  · mnav               data.json (+ forecast_history.cross.mnav)  BTC·MSTR mNAV 요약
  · prophet            data/miniapp_signals.json   🧩 Pickle 미니앱 4종 브리지(반도체 현물가·이평선 레이더·종목 뉴스 급증·증시 브리핑 심리)

채점 규칙은 README.md 에 공개한다. 한도 소모 0 — 표준 라이브러리만 사용.
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import re
import sys
import time
import urllib.request
import urllib.error
import urllib.parse
from collections import Counter
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))
import crash_radar as cr  # noqa: E402  (같은 폴더의 market-crash-alert 위험지수 Python 포트)

KST = dt.timezone(dt.timedelta(hours=9))
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36 win-rate-score/1.0")
TIMEOUT = 30
HORIZONS = (3, 5)
MIN_SAMPLE = 10          # 조합 랭킹 자격: 3·5거래일 합산 채점 표본 10건 이상
NEUTRAL_BAND_PCT = 1.0   # 예언자 '보합' 방향 적중 허용 밴드(3거래일 ±1%)
PROPHET_HORIZON = 3
REBASE_SUSPECT_PCT = 20.0  # 예언자 대표 ETF 교체 의심 임계값 — symbol 이 없는 구버전 스냅샷에서만 적용
PUT_WALL_SUPPORT_PCT = 5.0  # 풋 벽 지지: 현재가가 풋 벽 위 0~5%
CALL_WALL_ROOM_PCT = 3.0    # 콜 벽 여유: 현재가에서 콜 벽까지 3% 이상
TRIPLE_TOL_PCT = 1.5        # 3중 합류: VPOC·옵션벽 가격대 ±1.5% 안에 150·300일선이 함께 있는지
# ---------------------------------------------------------------------------
# 확신도 2단 배지 (2026-12-27 읽기 전용 백테스트 scratch/winrate-gate-bt/NOTES.md)
#   박스확률 ≥ 40% → 고확신, < 40% → 저확신. 하드 제외 없이 표시만 한다.
#   교차 확인 축: 확률 1·2위 격차 ≥ 11%p (top2gap), 같은 방향의 확신도 신호.
#   저신뢰 참고 배지 4종(crash≥35·vix_backwardation·vix≥20·near_neutral)은
#   표본 부족·기간 교란으로 하드 제외 근거가 약해 집계는 그대로 두고 배지·근거만 붙인다.
BOX_CONF_HIGH_PCT = 40.0
TOP2GAP_CONF_HIGH_PP = 11.0

SIBLINGS = ROOT.parent
SOURCES = {
    "derivatives": {
        "url": "https://derivatives-radar.pages.dev/data/predictions.json",
        "fallbacks": [SIBLINGS / "derivatives-radar" / "public" / "data" / "predictions.json",
                      SIBLINGS / "derivatives-radar" / "data" / "predictions.json"],
    },
    "prophet_history": {
        "url": "https://prophet-383.pages.dev/data/forecast_history.json",
        "fallbacks": [SIBLINGS / "prophet" / "public" / "data" / "forecast_history.json",
                      SIBLINGS / "prophet" / "data" / "forecast_history.json"],
    },
    "prophet_sectors": {
        "url": "https://prophet-383.pages.dev/data/sectors.json",
        "fallbacks": [SIBLINGS / "prophet" / "public" / "data" / "sectors.json",
                      SIBLINGS / "prophet" / "data" / "sectors.json"],
    },
    "crash": {
        "url": "https://tommyoon007.github.io/market-crash-alert/data.json",
        "fallbacks": [SIBLINGS / "market-crash-alert" / "data.json"],
    },
    "quant": {
        "url": "https://tommyoon007.github.io/quant-investing/data/quant_data.json",
        "fallbacks": [SIBLINGS / "quant-investing" / "data" / "quant_data.json"],
    },
    "radar": {
        "url": "https://tommyoon007.github.io/stock-radar/data/radar.json",
        "fallbacks": [SIBLINGS / "stock-radar" / "data" / "radar.json"],
    },
    "mnav": {
        "url": "https://tommyoon007.github.io/mnav/data.json",
        "fallbacks": [SIBLINGS / "mnav" / "data.json"],
    },
    "miniapp": {
        "url": "https://prophet-383.pages.dev/data/miniapp_signals.json",
        "fallbacks": [SIBLINGS / "prophet" / "public" / "data" / "miniapp_signals.json",
                      SIBLINGS / "prophet" / "data" / "miniapp_signals.json"],
    },
}

# 예언자 charts.json — 섹터별 대표 ETF 종가 시계열(현재 primary 기준). 대표 ETF 가 교체된 섹터의
# 과거 기준가를 새 ETF 시계열로 다시 잡는 리베이스 전용이라 sources 목록에는 넣지 않는다.
PROPHET_CHARTS_SRC = {
    "url": "https://prophet-383.pages.dev/data/charts.json",
    "fallbacks": [SIBLINGS / "prophet" / "public" / "data" / "charts.json",
                  SIBLINGS / "prophet" / "data" / "charts.json"],
}

APP_URLS = {
    "derivatives": "https://derivatives-radar.pages.dev/",
    "prophet": "https://prophet-383.pages.dev/",
    "crash": "https://tommyoon007.github.io/market-crash-alert/",
    "quant": "https://tommyoon007.github.io/quant-investing/",
    "radar": "https://tommyoon007.github.io/stock-radar/",
    "mnav": "https://tommyoon007.github.io/mnav/",
    "miniapp": "https://prophet-383.pages.dev/",
}

MARKET_LABEL = {"us": "미국", "kr": "한국"}
RESULT_LABEL = {"bull": "상방", "box": "박스", "bear": "하방"}
GROUP_LABEL = {"expiry": "만기·시장", "macro": "거시·섹터", "option": "옵션·수급", "prob": "확률"}
APP_META = {
    "derivatives": {"name": "파생 레이더", "emoji": "📡"},
    "crash": {"name": "크래시 레이더", "emoji": "🛡️"},
    "prophet": {"name": "예언자", "emoji": "🔮"},
    "quant": {"name": "퀀트투자", "emoji": "📊"},
    "radar": {"name": "종목 레이더", "emoji": "📈"},
    "mnav": {"name": "MNAV", "emoji": "🪙"},
    "miniapp": {"name": "미니앱 4종", "emoji": "🧩"},
}

# 파생 레이더 snapshot.mjs 의 종목 → 예언자 섹터 매핑(SECTOR_ALIAS)과 동일한 규칙
SECTOR_ALIAS = {
    "macro": ["SPY", "DIA", "IWM", "QQQ", "TLT", "^GSPC", "^DJI", "^IXIC", "^TNX", "^VIX", "CL=F", "DX-Y.NYB"],
    "korea": ["KS200", "KOSDAQ", "^KS11", "^KQ11", "EWY"],
    "semi-ai": ["NVDA", "AVGO", "TSM", "INTC", "AMSC", "SOXX", "SMH", "AMD", "MU", "ASML", "ARM", "QCOM",
                "TXN", "MRVL", "GFS", "ALAB", "WOLF", "SMCI", "005930", "000660", "005930.KS", "000660.KS"],
    "crypto": ["MSTR", "COIN", "BMNR", "XRPN", "IBIT", "BTC-USD", "MARA", "RIOT", "CLSK", "HUT", "BITF", "GLXY", "HOOD"],
    "tech": ["XLK", "MSFT", "AAPL", "PLTR", "NOW", "CRM", "SNOW", "CRWD", "PANW", "ORCL", "ADBE", "DELL", "HPE", "APP"],
    "comm": ["XLC", "META", "GOOGL", "GOOG", "DIS", "NFLX", "TTD"],
    "cons-disc": ["XLY", "AMZN", "TSLA", "HD", "NKE", "MCD", "SBUX", "DKNG"],
    "cons-stap": ["XLP", "WMT", "COST", "PG", "KO", "PEP"],
    "finance": ["XLF", "JPM", "BRK-B", "V", "MA", "AXP", "GS", "MS", "SOFI", "BAC", "WFC", "SCHW", "BLK"],
    "healthcare": ["XLV", "LLY", "UNH", "MRK", "JNJ", "PFE", "ABBV", "AMGN", "GILD", "ISRG"],
    "industrial": ["XLI", "ITA", "CAT", "GE", "BWXT", "RTX", "LMT", "NOC", "GD", "HON", "UPS", "BA", "DJT"],
    "energy": ["XLE", "XOM", "OXY", "CL=F", "CVX", "COP", "SLB", "EOG"],
    "materials": ["XLB", "REMX", "MP", "FCX", "NEM", "LIN", "ALB"],
    "utilities": ["XLU", "CEG", "VST", "NEE", "TLN", "NRG", "SO", "DUK", "AEP"],
    "realestate": ["XLRE", "VNQ", "MORT", "O", "AMT", "PLD", "SPG"],
}

SYMBOL_NAME_KR = {"KS200": "코스피200", "KOSDAQ": "코스닥", "005930": "삼성전자", "000660": "SK하이닉스"}


# ---------------------------------------------------------------------------
# 유틸
# ---------------------------------------------------------------------------
def now_kst_str() -> str:
    return dt.datetime.now(KST).strftime("%Y-%m-%d %H:%M KST")


def to_kst(iso_str) -> str | None:
    if not iso_str:
        return None
    s = str(iso_str)
    try:
        d = dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
        if d.tzinfo is None:
            d = d.replace(tzinfo=dt.timezone.utc)
        return d.astimezone(KST).strftime("%Y-%m-%d %H:%M KST")
    except Exception:  # noqa: BLE001
        return s


def r(v, n=2):
    if v is None:
        return None
    try:
        f = float(v)
        if f != f or f in (float("inf"), float("-inf")):
            return None
        return round(f, n)
    except (TypeError, ValueError):
        return None


def pct_of(hits: int, n: int):
    return round(hits / n * 100, 1) if n else None


def rate_of(hits: int, n: int):
    return round(hits / n, 4) if n else None


def fetch_json(key: str):
    spec = SOURCES[key]
    url = spec["url"]
    meta = {"key": key, "url": url, "live": False, "ok": False, "error": None, "fallback": None}
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json",
                                                   "Accept-Encoding": "identity", "Cache-Control": "no-cache"})
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        meta["live"] = True
        meta["ok"] = True
        return data, meta
    except Exception as e:  # noqa: BLE001
        meta["error"] = str(e)[:180]
    for fb in spec.get("fallbacks") or []:
        try:
            if Path(fb).exists():
                data = json.loads(Path(fb).read_text(encoding="utf-8"))
                meta["fallback"] = str(fb)
                meta["ok"] = True
                return data, meta
        except Exception:  # noqa: BLE001
            continue
    return None, meta


def fetch_prophet_charts():
    """예언자 charts.json(섹터별 종가 시계열) — 라이브 우선, 실패 시 로컬 대체. 없으면 None."""
    url = PROPHET_CHARTS_SRC["url"]
    try:
        req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json",
                                                   "Accept-Encoding": "identity", "Cache-Control": "no-cache"})
        with urllib.request.urlopen(req, timeout=TIMEOUT) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except Exception:  # noqa: BLE001
        pass
    for fb in PROPHET_CHARTS_SRC.get("fallbacks") or []:
        try:
            if Path(fb).exists():
                return json.loads(Path(fb).read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
    return None


def _chart_close(charts: dict, sid: str, date: str):
    """charts.json 섹터 차트에서 특정 날짜의 종가를 꺼낸다(없으면 None)."""
    ch = (charts or {}).get(sid)
    if not isinstance(ch, dict):
        return None
    dates, closes = ch.get("dates") or [], ch.get("close") or []
    try:
        idx = dates.index(date)
    except ValueError:
        return None
    if idx >= len(closes):
        return None
    v = closes[idx]
    return v if isinstance(v, (int, float)) and v > 0 else None


def stat_block(rows, h):
    """DR 예측 레코드 목록에서 해당 horizon 채점 통계."""
    scored = [(p.get("scores") or {}).get(str(h)) for p in rows]
    scored = [s for s in scored if s]
    n = len(scored)
    hits = sum(1 for s in scored if s.get("hit"))
    mean_brier = r(sum(float(s.get("brier") or 0) for s in scored) / n, 4) if n else None
    return {"n": n, "hits": hits, "hitRate": rate_of(hits, n), "pct": pct_of(hits, n), "meanBrier": mean_brier}


def pooled_block(rows):
    n = hits = 0
    briers = []
    for p in rows:
        for h in HORIZONS:
            s = (p.get("scores") or {}).get(str(h))
            if not s:
                continue
            n += 1
            hits += 1 if s.get("hit") else 0
            if s.get("brier") is not None:
                briers.append(float(s["brier"]))
    return {"n": n, "hits": hits, "hitRate": rate_of(hits, n), "pct": pct_of(hits, n),
            "meanBrier": r(sum(briers) / len(briers), 4) if briers else None}


def pred_top(p):
    probs = {"bull": p.get("bull"), "box": p.get("box"), "bear": p.get("bear")}
    ranked = sorted(probs.items(), key=lambda kv: (kv[1] if kv[1] is not None else -1), reverse=True)
    top_key, top_val = ranked[0]
    tops = [k for k, v in probs.items() if v == top_val]
    return top_key, tops, probs


# ---------------------------------------------------------------------------
# 크래시 레이더 (market-crash-alert 공식 Python 포트로 0~100 계산 + 과거일 근사)
# ---------------------------------------------------------------------------
def build_crash_section(crash_doc, sectors_doc):
    data = (crash_doc or {}).get("data") or {}

    def state_at(offset=0):
        st = cr.build_risk_state(data, offset=offset)
        sc = st.get("score")
        band = cr.overall_band(sc) if sc is not None else None
        return st, sc, band

    st, score, band = state_at(0)
    status = cr.overall_status(score)
    groups_raw = {k: (g.get("score") if g.get("score") is not None else None) for k, g in (st.get("groups") or {}).items()}
    groups = {k: {"score": v, "label": (cr.CRASH_GROUPS.get(k) or {}).get("label", k),
                  "weight": (cr.CRASH_GROUPS.get(k) or {}).get("weight")} for k, v in groups_raw.items()}

    def latest(ind_id):
        return r(cr._latest_obs(data.get(ind_id))[1])

    vix_obs = cr._clean_obs(data.get("VIXCLS"))
    date_off = {d: i for i, (d, _v) in enumerate(vix_obs)}
    history = []
    for d, off in list(date_off.items())[:12]:
        try:
            st_i = cr.build_risk_state(data, offset=off)
            sc_i = st_i.get("score")
            if sc_i is None:
                continue
            b_i = cr.overall_band(sc_i) or {}
            history.append({"date": d, "score": sc_i, "bandLabel": b_i.get("label"),
                            "status": cr.overall_status(sc_i)})
        except Exception:  # noqa: BLE001
            continue

    # 최근 7거래일(약 6거래일 전) 대비 변화
    change = None
    if len(history) >= 2:
        win = history[:7]
        old = win[-1]
        change = {"from": old["score"], "to": score, "delta": (score - old["score"]) if score is not None else None,
                  "fromDate": old["date"], "days": len(win) - 1}

    prophet_cr = (sectors_doc or {}).get("crash_radar") or {}
    payload = {
        "key": "crash", "name": "크래시 레이더", "emoji": "🛡️", "url": APP_URLS["crash"],
        "score": score, "status": status, "statusText": cr.STATUS_TEXT.get(status, "—"),
        "bandLabel": (band or {}).get("label"), "bandMeaning": (band or {}).get("meaning"),
        "groups": groups,
        "vix": latest("VIXCLS"), "vvix": latest("VVIX"), "hyOas": latest("BAMLH0A0HYM2"),
        "hyOasChg20": latest("HY_OAS_CHG20"), "hyg": latest("HYG"), "hygChg20": latest("HYG_CHG20"),
        "yieldSpread10y2y": latest("T10Y2Y"), "yieldSpread10y3m": latest("T10Y3M"),
        "sp500_200maGap": latest("SP500_200MA_GAP"), "kreChg20": latest("KRE_CHG20"),
        "momentum": r(st.get("momentum"), 2),
        "latestObservation": (crash_doc or {}).get("latest_observation"),
        "updatedAt": (crash_doc or {}).get("updated_at"),
        "updatedAtKst": to_kst((crash_doc or {}).get("updated_at")),
        "history": history,
        "change": change,
        "prophetScore": prophet_cr.get("score"),
        "prophetUpdatedAtKst": prophet_cr.get("updated_at_kst"),
        "formulaNote": "market-crash-alert app.js 의 19개 지표·4그룹 공식을 그대로 옮긴 예언자 crash_radar 포트로 계산. 과거일 위험지수는 data.json 관측값을 거래일 단위로 되돌려 같은 공식으로 재계산한 근사치입니다.",
    }
    crash_by_date = {h["date"]: h["score"] for h in history}
    band_by_date = {h["date"]: h["bandLabel"] for h in history}
    return payload, crash_by_date, band_by_date


# ---------------------------------------------------------------------------
# 예언자 섹터·예상 기록 채점
# ---------------------------------------------------------------------------
def build_prophet_section(sectors_doc, history_doc, charts_doc=None):
    meta = (sectors_doc or {}).get("meta") or {}
    sectors = []
    for s in (sectors_doc or {}).get("sectors") or []:
        w = s.get("weather") or {}
        cal = (s.get("future") or {}).get("calibrated") or {}
        present = s.get("present") or {}
        sectors.append({
            "id": s.get("id"), "name": s.get("name"), "icon": s.get("icon"),
            "weather": r(w.get("score"), 1), "emoji": w.get("emoji"), "label": w.get("label"),
            "tier": w.get("tier"), "direction": cal.get("direction"),
            "expected3mPct": r(cal.get("expected_3m_pct"), 2),
            "expected12mPct": r(cal.get("expected_12m_pct"), 2),
            "price": r(present.get("price"), 2),
            "rsi14": r(present.get("rsi14"), 1),
        })
    sec_meta = {s["id"]: s for s in sectors}
    # 섹터별 현재 대표 심볼(primary) — charts.json 차트가 어느 심볼의 시계열인지 판별하는 기준
    sec_primary = {s.get("id"): s.get("primary") for s in ((sectors_doc or {}).get("sectors") or [])
                   if isinstance(s, dict) and s.get("id")}
    charts = (charts_doc or {}).get("charts") if isinstance(charts_doc, dict) else {}
    if not isinstance(charts, dict):
        charts = {}

    records = history_doc if isinstance(history_doc, list) else []
    records = sorted([x for x in records if isinstance(x, dict)], key=lambda x: str(x.get("recorded_at") or ""))
    weather_by_date: dict[str, dict] = {}
    for rec in records:
        d = rec.get("data_asof")
        if d:
            weather_by_date[d] = {sid: v.get("weather_score") for sid, v in (rec.get("sectors") or {}).items()
                                  if isinstance(v, dict)}
    # 뉴스 vs 주가 괴리 신호 (예언자 forecast_history 섹터 스냅샷의 divergence.flag)
    divergence_by_date: dict[str, dict] = {}
    for rec in records:
        d = rec.get("data_asof")
        if not d:
            continue
        dm = {}
        for sid, cell in (rec.get("sectors") or {}).items():
            if not isinstance(cell, dict):
                continue
            dv = cell.get("divergence")
            if isinstance(dv, dict) and dv.get("flag"):
                dm[sid] = dv.get("flag")
        if not dm and isinstance(rec.get("divergence"), dict):
            for sid in rec["divergence"].get("accumulation") or []:
                dm[sid] = "accumulation"
            for sid in rec["divergence"].get("distribution") or []:
                dm[sid] = "distribution"
        divergence_by_date[d] = dm

    rows = []
    forecast_count = 0
    direction_counts = {}
    for i, rec in enumerate(records):
        later = records[i + PROPHET_HORIZON] if i + PROPHET_HORIZON < len(records) else None
        for sid, cell in (rec.get("sectors") or {}).items():
            if not isinstance(cell, dict):
                continue
            forecast_count += 1
            d = cell.get("direction") or "보합"
            info = sec_meta.get(sid) or {}
            dflag = None
            if isinstance(cell.get("divergence"), dict):
                dflag = cell["divergence"].get("flag")
            row = {
                "app": "prophet", "appLabel": "예언자",
                "symbol": info.get("name") or sid, "displayName": (info.get("icon") or "") + " " + (info.get("name") or sid),
                "sectorId": sid, "market": None, "marketLabel": None,
                "asOf": rec.get("data_asof"), "horizon": PROPHET_HORIZON,
                "top": d, "topLabel": d, "probs": None,
                "status": "pending", "result": None, "resultLabel": None,
                "price": r(cell.get("price"), 2), "weather": r(cell.get("weather_score"), 1),
                "retPct": None, "brier": None, "hit": None,
                "gradedDate": None, "snapshotAt": rec.get("recorded_at"),
                "divergenceFlag": dflag,
                "divergenceLabel": ("바닥 매집 의심" if dflag == "accumulation" else "고점 물량 소화 주의" if dflag == "distribution" else None),
                "note": f"{PROPHET_HORIZON}거래일 뒤 가격이 " + ("±1% 밖이면 상향/하향 적중, 안이면 보합 적중" if d != "보합" else "±1% 안이면 보합 적중"),
            }
            if later:
                lc = (later.get("sectors") or {}).get(sid) or {}
                p0, p1 = cell.get("price"), lc.get("price")
                if p0 and p1:
                    ret = (p1 / p0 - 1.0) * 100.0
                    sym0, sym1 = cell.get("symbol"), lc.get("symbol")
                    # 대표 ETF 교체 감지: 두 스냅샷의 symbol 이 다르거나, symbol 이 없는 구버전
                    # 스냅샷인데 수익률이 비정상(|ret| > 20%)이면 교체로 본다.
                    conflict = bool(sym0 and sym1 and sym0 != sym1)
                    if not conflict and not (sym0 and sym1) and abs(ret) > REBASE_SUSPECT_PCT:
                        conflict = True
                    rebase = None
                    if conflict:
                        target = sym1 or sec_primary.get(sid)
                        c0 = _chart_close(charts, sid, rec.get("data_asof"))
                        c1 = _chart_close(charts, sid, later.get("data_asof"))
                        # charts.json 차트는 '현재 primary' 의 시계열이므로, 나중 스냅샷의 심볼이
                        # 현재 primary 와 같을 때만 그 차트로 리베이스한다.
                        if target and target == sec_primary.get(sid) and c0 and c1:
                            rret = (c1 / c0 - 1.0) * 100.0
                            rebase = {"fromSymbol": sym0, "toSymbol": target, "fromPrice": r(c0, 2),
                                      "toPrice": r(c1, 2), "retPct": round(rret, 2), "source": "charts.json"}
                            ret = rret
                            row["price"] = r(c0, 2)       # 화면 표시용 기준가를 새 ETF 기준으로
                            row["sectorSymbol"] = target
                            row["rebased"] = True
                        else:
                            rebase = {"fromSymbol": sym0, "toSymbol": target, "excluded": True}
                    if rebase:
                        row["rebase"] = rebase
                    if rebase and rebase.get("excluded"):
                        # 시계열을 구할 수 없으면 가짜 수익률로 채점하지 않고 안전하게 제외
                        row.update({"status": "excluded", "result": "excluded_rebase",
                                    "resultLabel": "채점 제외(대표 ETF 교체)",
                                    "gradedDate": later.get("data_asof"),
                                    "note": (row.get("note") or "") + " · 대표 ETF 교체로 비교 불가 — 채점 제외"})
                    else:
                        if d == "상향":
                            hit = ret >= NEUTRAL_BAND_PCT
                        elif d == "하향":
                            hit = ret <= -NEUTRAL_BAND_PCT
                        else:
                            hit = abs(ret) < NEUTRAL_BAND_PCT
                        upd = {"status": "hit" if hit else "miss", "hit": hit,
                               "retPct": round(ret, 2), "gradedDate": later.get("data_asof")}
                        if rebase:
                            upd["note"] = (row.get("note") or "") + (
                                f" · 대표 ETF 교체({sym0 or '구'}→{rebase.get('toSymbol')}) — 새 ETF 종가 시계열로 리베이스")
                        row.update(upd)
            rows.append(row)

    for s in sectors:
        d = s.get("direction") or "보합"
        direction_counts[d] = direction_counts.get(d, 0) + 1
    graded = [x for x in rows if x["status"] in ("hit", "miss")]
    hits = sum(1 for x in graded if x.get("hit"))
    excluded_rebase = [x for x in rows if x["status"] == "excluded"]
    rebased_rows = [x for x in graded if x.get("rebased")]
    sunny = [s for s in sectors if (s.get("weather") or 0) >= 61]
    cloudy = [s for s in sectors if s.get("weather") is not None and s["weather"] <= 40]

    # 뉴스/주가 괴리 신호 추적 — 기록된 괴리 섹터의 3거래일 방향 적중을 따로 집계(표본 부족 시 표본 축적 중)
    def _div_block(flag=None):
        rs = [x for x in rows if x.get("divergenceFlag") and (flag is None or x["divergenceFlag"] == flag)]
        gs = [x for x in rs if x["status"] in ("hit", "miss")]
        hs = sum(1 for x in gs if x.get("hit"))
        ok = len(gs) >= MIN_SAMPLE
        return {"tracked": len(rs), "graded": len(gs), "hits": hs, "pct": pct_of(hs, len(gs)),
                "sampleOk": ok, "status": "ok" if ok else "accumulating",
                "statusText": (f"{pct_of(hs, len(gs))}% · {hs}/{len(gs)}" if ok else f"표본 축적 중({len(rs)}건)")}
    div_payload = _div_block()
    div_payload["accumulation"] = _div_block("accumulation")
    div_payload["distribution"] = _div_block("distribution")
    div_payload["rule"] = ("예언자 섹터의 뉴스 vs 주가 괴리 신호(🟢 바닥 매집 의심 = 악재 속 주가 버팀 / 🔴 고점 물량 소화 주의 = 호재 속 주가 둔화)가 "
                           "기록된 스냅샷이 3거래일 뒤 방향을 맞혔는지 따로 채점합니다. 채점 표본이 10건 미만이면 '표본 축적 중'으로 표시하며 수치를 지어내지 않습니다.")
    div_payload["note"] = ("forecast_history 스냅샷에 괴리 신호가 쌓이는 대로 자동 채점됩니다."
                           if div_payload["graded"] < MIN_SAMPLE else None)

    payload = {
        "key": "prophet", "name": "예언자", "emoji": "🔮", "url": APP_URLS["prophet"],
        "updatedAt": meta.get("updated_at"), "updatedAtKst": meta.get("updated_at_kst") or to_kst(meta.get("updated_at")),
        "dataAsof": meta.get("data_asof"),
        "sectorCount": len(sectors),
        "historyRecords": len(records),
        "firstRecordedAt": records[0].get("recorded_at") if records else None,
        "lastRecordedAt": records[-1].get("recorded_at") if records else None,
        "forecastCount": forecast_count,
        "graded": len(graded), "hits": hits, "hitRate": rate_of(hits, len(graded)),
        "pct": pct_of(hits, len(graded)), "pending": len([x for x in rows if x["status"] == "pending"]),
        "excludedRebase": len(excluded_rebase),
        "rebasedCount": len(rebased_rows),
        "rebaseNote": ("대표 ETF 가 교체된 섹터는 두 스냅샷의 symbol 이 다르면 새 ETF 의 실측 종가 시계열"
                       "(charts.json)로 과거 기준가를 다시 잡아 수익률을 계산하고, 시계열을 구할 수 없으면 "
                       "가짜 수익률로 채점하지 않고 excluded_rebase 로 제외합니다."),
        "rebasedRows": [{"sectorId": x.get("sectorId"), "asOf": x.get("asOf"), "gradedDate": x.get("gradedDate"),
                         "fromSymbol": (x.get("rebase") or {}).get("fromSymbol"),
                         "toSymbol": (x.get("rebase") or {}).get("toSymbol"),
                         "retPct": x.get("retPct"), "hit": x.get("hit")} for x in rebased_rows],
        "excludedRebaseRows": [{"sectorId": x.get("sectorId"), "asOf": x.get("asOf"),
                                "gradedDate": x.get("gradedDate"),
                                "fromSymbol": (x.get("rebase") or {}).get("fromSymbol"),
                                "toSymbol": (x.get("rebase") or {}).get("toSymbol")} for x in excluded_rebase],
        "directionCounts": direction_counts,
        "sunnyCount": len(sunny), "cloudyCount": len(cloudy),
        "sunnySectors": [{"id": s["id"], "name": s["name"], "icon": s["icon"], "weather": s["weather"]} for s in sunny],
        "sectors": sectors,
        "divergence": div_payload,
        "gradingRule": f"예언자 forecast_history.json 의 일일 스냅샷을 {PROPHET_HORIZON}거래일 뒤 스냅샷과 비교 — 상향은 +{NEUTRAL_BAND_PCT}% 이상, 하향은 −{NEUTRAL_BAND_PCT}% 이하, 보합은 그 안이면 적중. 누적 건수 = 스냅샷 일수 × 15섹터.",
        "note": ("아직 스냅샷이 1일분뿐이라 방향 채점 표본이 쌓이는 중입니다." if len(records) < PROPHET_HORIZON + 1 else None),
    }
    return payload, rows, weather_by_date, divergence_by_date


# ---------------------------------------------------------------------------
# 파생 레이더 예측·채점
# ---------------------------------------------------------------------------
def build_alias(sectors_doc):
    alias = {}
    for sid, arr in SECTOR_ALIAS.items():
        for t in arr:
            alias.setdefault(str(t).upper(), sid)
    for s in (sectors_doc or {}).get("sectors") or []:
        sid = s.get("id")
        for t in s.get("tickers") or []:
            key = str(t).upper()
            alias.setdefault(key, sid)
            alias.setdefault(key.split(".")[0], sid)
    return alias


def sector_for(market, symbol, alias):
    sym = str(symbol or "").upper()
    if market == "kr":
        if sym in ("KS200", "KOSDAQ"):
            return "korea"
        if sym in ("005930", "000660"):
            return "semi-ai"
    return alias.get(sym)


# ---------------------------------------------------------------------------
# 🧩 Pickle 미니앱 4종 브리지 — date별 히스토리 조회
# ---------------------------------------------------------------------------
def _mini_series(doc, key):
    h = (doc or {}).get("history") or {}
    arr = h.get(key) or []
    return sorted([e for e in arr if isinstance(e, dict) and e.get("date")], key=lambda e: str(e.get("date")))


def _date_diff_days(a, b):
    try:
        da = dt.date.fromisoformat(str(a)[:10])
        db = dt.date.fromisoformat(str(b)[:10])
        return (da - db).days
    except Exception:  # noqa: BLE001
        return None


def _mini_at(series, date, max_age=10):
    """date 이하 가장 최근 기록 1건. max_age일보다 오래된 기록이면 None."""
    if not series or not date:
        return None
    best = None
    for e in series:
        if str(e.get("date")) <= str(date):
            best = e
        else:
            break
    if not best:
        return None
    age = _date_diff_days(date, best.get("date"))
    if age is not None and age > max_age:
        return None
    return best


def _radar_cell(entry, symbol):
    if not entry:
        return None
    sym = str(symbol or "").upper()
    for k in ("tickers", "extra"):
        cell = (entry.get(k) or {}).get(sym)
        if cell is not None:
            return cell
    return None


def _radar_codes(cell):
    """{'c':[4코드],'ma':[4선가격]} 신형 또는 [4코드] 구형 히스토리 셀 → (codes, mas)."""
    if isinstance(cell, dict):
        return list(cell.get("c") or []), list(cell.get("ma") or [])
    if isinstance(cell, list):
        return list(cell), []
    return [], []


def build_derivatives_section(pred_doc, alias, crash_by_date, band_by_date, weather_by_date, sec_meta, divergence_by_date=None, miniapp_doc=None):
    preds = [p for p in (pred_doc or {}).get("predictions") or [] if isinstance(p, dict)]
    mini = {
        "radar": _mini_series(miniapp_doc, "radar"),
        "news": _mini_series(miniapp_doc, "news"),
        "semi": _mini_series(miniapp_doc, "semiconductor"),
        "briefing": _mini_series(miniapp_doc, "briefing"),
    }
    for p in preds:
        mc = p.get("macroContext") or {}
        crash = (mc.get("crash") or {}).get("score")
        if crash is None:
            crash = crash_by_date.get(p.get("asOf"))
        p["_crash"] = crash
        p["_crashBand"] = (mc.get("crash") or {}).get("bandLabel") or band_by_date.get(p.get("asOf"))
        sid = sector_for(p.get("market"), p.get("symbol"), alias)
        p["_sector"] = sid
        weather = (mc.get("sector") or {}).get("weather")
        if weather is None and sid:
            weather = (weather_by_date.get(p.get("asOf")) or {}).get(sid)
        p["_weather"] = r(weather, 1)
        spot, pw, cw = p.get("spot"), p.get("putWall"), p.get("callWall")
        p["_pw_dist"] = round((spot - pw) / spot * 100, 2) if (pw and spot and spot > pw) else None
        p["_cw_room"] = round((cw - spot) / spot * 100, 2) if (cw and spot) else None
        top_key, tops, probs = pred_top(p)
        p["_top"] = top_key
        p["_tops"] = tops
        p["_probs"] = probs
        # --- 2026-12-20 신규 교차 신호 ---
        # ⚠️ VIX 백워데이션 브레이크: vixTermStructure.backwardation 우선, 없으면 기록된 vixRatio ≥ 1.0 으로 판정
        vts = p.get("vixTermStructure")
        if isinstance(vts, dict) and vts.get("backwardation") is not None:
            p["_vix_back"] = bool(vts.get("backwardation"))
        else:
            p["_vix_back"] = bool(p.get("vixRatio") is not None and float(p.get("vixRatio")) >= 1.0)
        # 🧱 VPOC + 옵션벽 합류(콘크리트 지지/저항)
        conf = ((p.get("vpoc") or {}).get("confluence") or {}) if isinstance(p.get("vpoc"), dict) else {}
        p["_vpoc_support"] = bool(conf.get("support"))
        p["_vpoc_resist"] = bool(conf.get("resistance"))
        p["_vpoc_conf"] = bool(conf.get("support") or conf.get("resistance"))
        p["_vpoc_label"] = conf.get("label")
        # 📰↔📈 뉴스/주가 괴리 (예언자 섹터 스냅샷)
        p["_divergence"] = ((divergence_by_date or {}).get(p.get("asOf")) or {}).get(sid) if sid else None
        # 🧩 Pickle 미니앱 4종 교차 신호 (기록일 asOf 기준 히스토리 조회)
        # 📡 이평선 레이더 — 종목별 150·300일/주선 위치 + '옵션벽 + 매물대 + 150/300일선 3중 합류'
        ma_entry = _mini_at(mini["radar"], p.get("asOf"), 10)
        cell = _radar_cell(ma_entry, p.get("symbol")) if ma_entry else None
        codes, mas = _radar_codes(cell)
        p["_ma"] = {"date": (ma_entry or {}).get("date"), "codes": codes, "mas": mas} if cell is not None else None
        triple = False
        if p["_vpoc_conf"] and cell is not None:
            conf = ((p.get("vpoc") or {}).get("confluence") or {})
            wall = p.get("putWall") if conf.get("support") else (p.get("callWall") if conf.get("resistance") else None)
            try:
                wallf = float(wall) if wall else None
            except (TypeError, ValueError):
                wallf = None
            if wallf:
                for i in (0, 1):  # d150 · d300
                    m = mas[i] if i < len(mas) else None
                    try:
                        if m is not None and abs(float(m) / wallf - 1.0) * 100.0 <= TRIPLE_TOL_PCT:
                            triple = True
                            break
                    except (TypeError, ValueError, ZeroDivisionError):
                        continue
        p["_triple"] = bool(triple)
        # 🗂️ 종목 뉴스_앨범 — 기록일 당일 종목 뉴스 급증 플래그
        news_entry = _mini_at(mini["news"], p.get("asOf"), 0)
        nk = (((news_entry or {}).get("tickers") or {}).get(str(p.get("symbol") or "").upper())) if news_entry else None
        p["_news_surge"] = bool(isinstance(nk, dict) and nk.get("surge"))
        # 🔌 반도체 현물가 추세(기록일 기준, 7일 이내) · 📈 증시 브리핑 심리(기록일 기준, 7일 이내)
        p["_semi"] = (_mini_at(mini["semi"], p.get("asOf"), 7) or {}).get("signal")
        p["_briefing"] = _mini_at(mini["briefing"], p.get("asOf"), 7)

    def row_for(p, h):
        sc = (p.get("scores") or {}).get(str(h))
        symbol = str(p.get("symbol"))
        display = SYMBOL_NAME_KR.get(symbol, symbol) if p.get("market") == "kr" else symbol
        base = {
            "id": p.get("id"), "app": "derivatives", "appLabel": "파생 레이더",
            "symbol": symbol, "displayName": display,
            "market": p.get("market"), "marketLabel": MARKET_LABEL.get(p.get("market"), p.get("market")),
            "asOf": p.get("asOf"), "horizon": h,
            "top": p["_top"], "topLabel": RESULT_LABEL.get(p["_top"], p["_top"]),
            "probs": {k: v for k, v in p["_probs"].items()},
            "spot": r(p.get("spot"), 2), "upper": r(p.get("upper"), 2), "lower": r(p.get("lower"), 2),
            "snapshotAt": p.get("snapshotAt"),
            "context": {"crash": p["_crash"], "crashBand": p["_crashBand"], "sector": p["_sector"],
                        "sectorName": (sec_meta.get(p["_sector"]) or {}).get("name"),
                        "sectorIcon": (sec_meta.get(p["_sector"]) or {}).get("icon"),
                        "weather": p["_weather"],
                        "vixBackwardation": bool(p.get("_vix_back")),
                        "vpocLabel": p.get("_vpoc_label") if p.get("_vpoc_conf") else None,
                        "divergence": p.get("_divergence")},
        }
        if sc:
            base.update({
                "status": "hit" if sc.get("hit") else "miss", "hit": bool(sc.get("hit")),
                "result": sc.get("result"), "resultLabel": RESULT_LABEL.get(sc.get("result"), sc.get("result")),
                "close": r(sc.get("close"), 2), "retPct": r(sc.get("retPct"), 2),
                "brier": r(sc.get("brier"), 4), "gradedDate": sc.get("date"), "gradedAt": sc.get("gradedAt"),
            })
        else:
            base.update({"status": "pending", "hit": None, "result": None, "resultLabel": None,
                         "close": None, "retPct": None, "brier": None, "gradedDate": None, "gradedAt": None})
        return base

    recent_rows = []
    for p in preds:
        for h in HORIZONS:
            recent_rows.append(row_for(p, h))

    # 시장별 통계
    by_market = {}
    for mk in ("us", "kr"):
        rows = [p for p in preds if p.get("market") == mk]
        by_market[mk] = {"label": MARKET_LABEL.get(mk, mk), "nRecords": len(rows),
                         "h3": stat_block(rows, 3), "h5": stat_block(rows, 5), "pooled": pooled_block(rows)}

    # 종목별 성적표
    sym_map = {}
    for p in preds:
        key = f"{p.get('market')}:{p.get('symbol')}"
        sym_map.setdefault(key, []).append(p)
    symbols = []
    for key, rows in sym_map.items():
        p0 = rows[0]
        symbol = str(p0.get("symbol"))
        display = SYMBOL_NAME_KR.get(symbol, symbol) if p0.get("market") == "kr" else symbol
        h3, h5, pooled = stat_block(rows, 3), stat_block(rows, 5), pooled_block(rows)
        symbols.append({
            "key": key, "market": p0.get("market"), "marketLabel": MARKET_LABEL.get(p0.get("market")),
            "symbol": symbol, "displayName": display, "nRecords": len(rows),
            "graded": pooled["n"], "pending": len(rows) * len(HORIZONS) - pooled["n"],
            "h3": h3, "h5": h5, "pooled": pooled,
            "pct": pooled["pct"], "n": pooled["n"], "hits": pooled["hits"],
            "lastAsOf": max(str(r0.get("asOf")) for r0 in rows),
        })
    symbols.sort(key=lambda s: (0 if s["graded"] > 0 else 1,
                                -(s["pooled"]["hitRate"] if s["pooled"]["hitRate"] is not None else -1),
                                -s["graded"], -s["nRecords"], s["displayName"]))

    overall_h3, overall_h5, overall_pooled = stat_block(preds, 3), stat_block(preds, 5), pooled_block(preds)
    latest_asof = max(str(p.get("asOf")) for p in preds) if preds else None
    latest = [p for p in preds if str(p.get("asOf")) == latest_asof]
    latest_snap = {
        "asOf": latest_asof, "count": len(latest),
        "nearNeutral": sum(1 for p in latest if p.get("nearNeutral")),
        "gexPositive": sum(1 for p in latest if (p.get("gex") or {}).get("regime") == "positive"),
        "gexNegative": sum(1 for p in latest if (p.get("gex") or {}).get("regime") == "negative"),
        "withWalls": sum(1 for p in latest if p.get("putWall") is not None),
        "putWallSupport": sum(1 for p in latest if p["_pw_dist"] is not None and p["_pw_dist"] <= PUT_WALL_SUPPORT_PCT),
        "avgPcr": r(sum(p["pcr"] for p in latest if p.get("pcr") is not None) / max(1, sum(1 for p in latest if p.get("pcr") is not None)), 2),
        "vix": r(next((p.get("vix") for p in latest if p.get("vix") is not None), None), 2),
        "avgCrash": r(sum(p["_crash"] for p in latest if p["_crash"] is not None) / max(1, sum(1 for p in latest if p["_crash"] is not None)), 1),
        "vixBackwardation": sum(1 for p in latest if p.get("_vix_back")),
        "vixBackwardationKnown": sum(1 for p in latest if isinstance(p.get("vixTermStructure"), dict) or p.get("vixRatio") is not None),
        "vpocConfluence": (sum(1 for p in latest if p.get("_vpoc_conf")) if any(isinstance(p.get("vpoc"), dict) for p in latest) else None),
        "vpocKnown": sum(1 for p in latest if isinstance(p.get("vpoc"), dict)),
        "vpocSupport": sum(1 for p in latest if p.get("_vpoc_support")),
        "vpocResist": sum(1 for p in latest if p.get("_vpoc_resist")),
        "divergence": sum(1 for p in latest if p.get("_divergence")),
        "maTripleConfluence": sum(1 for p in latest if p.get("_triple")),
        "newsSurge": sum(1 for p in latest if p.get("_news_surge")),
    }

    graded_preds = sum(1 for p in preds if (p.get("scores") or {}).get("3") or (p.get("scores") or {}).get("5"))
    payload = {
        "key": "derivatives", "name": "파생 레이더", "emoji": "📡", "url": APP_URLS["derivatives"],
        "updatedAt": (pred_doc or {}).get("updatedAt"), "updatedAtKst": to_kst((pred_doc or {}).get("updatedAt")),
        "totalRecords": len(preds), "gradedPredictions": graded_preds,
        "pendingPredictions": len(preds) - graded_preds,
        "gradedRows": overall_pooled["n"], "pendingRows": len(recent_rows) - overall_pooled["n"],
        "h3": overall_h3, "h5": overall_h5, "pooled": overall_pooled,
        "byMarket": by_market, "latestSnapshot": latest_snap,
        "horizons": list(HORIZONS),
        "scoringRule": "예측일 종가 대비 3·5거래일 뒤 종가가 상·하단 경계를 벗어나면 상방/하방, 안이면 박스. 적중 = 화면 표시 최대 확률 시나리오와 실제 결과 일치. Brier = 세 시나리오 확률의 평균제곱오차(낮을수록 좋음, 3분류 균등 추측 기준 0.667).",
    }
    return payload, recent_rows, symbols, preds, overall_h3, overall_h5, overall_pooled


# ---------------------------------------------------------------------------
# 신호 조합 랭킹
# ---------------------------------------------------------------------------
def combo_defs():
    return [
        dict(id="dte_ge3", label="만기 3일 이상", group="expiry", detail="DTE ≥ 3일",
             apps=["derivatives"], signalCount=1,
             test=lambda p: (p.get("dteDays") or 0) >= 3),
        dict(id="dte_lt3", label="초단기 만기", group="expiry", detail="DTE < 3일",
             apps=["derivatives"], signalCount=1,
             test=lambda p: (p.get("dteDays") is not None and p.get("dteDays") < 3)),
        dict(id="us", label="미국 종목", group="expiry", detail="시장 = 미국",
             apps=["derivatives"], signalCount=1,
             test=lambda p: p.get("market") == "us"),
        dict(id="kr", label="한국 종목", group="expiry", detail="시장 = 한국",
             apps=["derivatives"], signalCount=1,
             test=lambda p: p.get("market") == "kr"),
        dict(id="dte_ge3_us", label="만기 3일 이상 + 미국", group="expiry", detail="DTE ≥ 3일 · 미국",
             apps=["derivatives"], signalCount=2,
             test=lambda p: (p.get("dteDays") or 0) >= 3 and p.get("market") == "us"),
        dict(id="crash_lt35", label="크래시 35 미만", group="macro", detail="기록일 위험지수 < 35",
             apps=["crash"], signalCount=1,
             test=lambda p: p.get("_crash") is not None and p["_crash"] < 35),
        dict(id="crash_ge35", label="크래시 35 이상", group="macro", detail="기록일 위험지수 ≥ 35",
             apps=["crash"], signalCount=1,
             reliability="low",
             reliabilityNote="위험지수 기록이 최근 12거래일(12/9~24)뿐 · 반도체 3종목은 반대로 위험지수≥35 쪽이 더 좋음(38.1% vs 28.7%)",
             test=lambda p: p.get("_crash") is not None and p["_crash"] >= 35),
        dict(id="crash_lt35_sunny", label="크래시 35 미만 + 섹터 맑음", group="macro",
             detail="위험지수 < 35 · 기상 61+",
             apps=["crash", "prophet"], signalCount=2,
             test=lambda p: p.get("_crash") is not None and p["_crash"] < 35 and (p.get("_weather") or 0) >= 61),
        dict(id="crash_lt35_sunny_putwall", label="크래시 35 미만 + 섹터 맑음 + 풋 벽 지지", group="macro",
             detail="위험지수 < 35 · 기상 61+ · 풋 벽 위 0~5%",
             apps=["crash", "prophet", "derivatives"], signalCount=3,
             test=lambda p: (p.get("_crash") is not None and p["_crash"] < 35 and (p.get("_weather") or 0) >= 61
                             and p.get("_pw_dist") is not None and p["_pw_dist"] <= PUT_WALL_SUPPORT_PCT)),
        dict(id="sector_sunny", label="섹터 맑음", group="macro", detail="예언자 기상 61+",
             apps=["prophet"], signalCount=1,
             test=lambda p: (p.get("_weather") or 0) >= 61),
        dict(id="sector_cloudy", label="섹터 흐림", group="macro", detail="예언자 기상 40 이하",
             apps=["prophet"], signalCount=1,
             test=lambda p: p.get("_weather") is not None and p["_weather"] <= 40),
        dict(id="vix_lt20", label="VIX 20 미만", group="macro", detail="기록일 VIX < 20",
             apps=["derivatives"], signalCount=1,
             test=lambda p: p.get("vix") is not None and p["vix"] < 20),
        dict(id="vix_ge20", label="VIX 20 이상", group="macro", detail="기록일 VIX ≥ 20",
             apps=["derivatives"], signalCount=1,
             reliability="low",
             reliabilityNote="11~12월에만 존재(기간 교란) · 11월 5거래일은 오히려 반대 · 기간 통째 제외보다 lift가 작음",
             test=lambda p: p.get("vix") is not None and p["vix"] >= 20),
        dict(id="put_wall_support", label="풋 벽 지지", group="option", detail="현재가가 풋 벽 위 0~5%",
             apps=["derivatives"], signalCount=1,
             test=lambda p: p.get("_pw_dist") is not None and p["_pw_dist"] <= PUT_WALL_SUPPORT_PCT),
        dict(id="call_wall_room", label="콜 벽까지 3% 이상 여유", group="option", detail="현재가 → 콜 벽 ≥ 3%",
             apps=["derivatives"], signalCount=1,
             test=lambda p: p.get("_cw_room") is not None and p["_cw_room"] >= CALL_WALL_ROOM_PCT),
        dict(id="gex_positive", label="GEX 양수", group="option", detail="딜러 헤지 안정 구간",
             apps=["derivatives"], signalCount=1,
             test=lambda p: bool((p.get("gex") or {}).get("regime") == "positive")),
        dict(id="pcr_lt1", label="PCR 1 미만", group="option", detail="풋/콜 거래량 비 < 1",
             apps=["derivatives"], signalCount=1,
             test=lambda p: p.get("pcr") is not None and p["pcr"] < 1),
        dict(id="box_top", label="박스 우세", group="prob", detail="박스 확률이 최대",
             apps=["derivatives"], signalCount=1,
             test=lambda p: p.get("_top") == "box"),
        dict(id="dir_top", label="방향성 우세", group="prob", detail="상방·하방 확률이 최대",
             apps=["derivatives"], signalCount=1,
             test=lambda p: p.get("_top") in ("bull", "bear")),
        dict(id="near_neutral", label="예측 혼조 근접", group="prob", detail="상승·하락 확률 차 ≤ 2%p (방향 거의 동률)",
             apps=["derivatives"], signalCount=1,
             reliability="low",
             reliabilityNote="5거래일에서만 약한 신호 · 12월 반전 · 3거래일은 신호 없음 (하드 제외 아님)",
             test=lambda p: bool(p.get("nearNeutral"))),
        # --- 2026-12-27 확신도 2단 (고확신/저확신) 별도 누적 줄: 박스확률 ≥ 40% 기준, 하드 제외 아님 ---
        dict(id="box_conf_high", label="박스확률 40% 이상", group="prob",
             detail="표시 박스 확률 ≥ 40% · 고확신 구간 (전진 검증 중)",
             apps=["derivatives"], signalCount=1, keepEmpty=True, confidence="high",
             test=lambda p: _box_prob(p) is not None and _box_prob(p) >= BOX_CONF_HIGH_PCT),
        dict(id="box_conf_low", label="박스확률 40% 미만", group="prob",
             detail="표시 박스 확률 < 40% · 저확신 구간 (하드 제외 아님)",
             apps=["derivatives"], signalCount=1, keepEmpty=True, confidence="low",
             test=lambda p: _box_prob(p) is not None and _box_prob(p) < BOX_CONF_HIGH_PCT),
        dict(id="put_wall_support_dte_ge3", label="풋 벽 지지 + 만기 3일 이상", group="option",
             detail="풋 벽 위 0~5% · DTE ≥ 3일",
             apps=["derivatives"], signalCount=2,
             test=lambda p: (p.get("_pw_dist") is not None and p["_pw_dist"] <= PUT_WALL_SUPPORT_PCT
                             and (p.get("dteDays") or 0) >= 3)),
        # --- 2026-12-20 신규 교차 신호 3종 (표본이 0건이어도 '표본 축적 중'으로 항상 노출) ---
        dict(id="vix_backwardation", label="VIX 백워데이션 브레이크", group="macro",
             detail="VIX > VIX3M (단기 패닉 역전 ≥ 1.0) · 상방 확률 억제",
             apps=["derivatives"], signalCount=1, keepEmpty=True,
             reliability="low",
             reliabilityNote="11~12월 고변동 11거래일치뿐 · 95% CI가 0을 포함(노이즈와 구분 불가) · VIX≥20의 부분집합",
             test=lambda p: bool(p.get("_vix_back"))),
        dict(id="vpoc_wall_confluence", label="VPOC + 옵션벽 합류", group="option",
             detail="현물 매물대 VPOC가 풋/콜 벽과 1% 안 겹침(콘크리트 지지/저항)",
             apps=["derivatives"], signalCount=2, keepEmpty=True,
             test=lambda p: bool(p.get("_vpoc_conf"))),
        dict(id="news_price_divergence", label="뉴스/주가 괴리", group="macro",
             detail="예언자 섹터 뉴스와 주가 엇갈림 (바닥 매집·고점 물량 소화)",
             apps=["prophet", "derivatives"], signalCount=2, keepEmpty=True,
             test=lambda p: bool(p.get("_divergence"))),
        # --- 2026-12-20 Pickle 미니앱 4종 교차 신호 (표본 0건이어도 '표본 축적 중'으로 항상 노출) ---
        dict(id="mini_semi_spot_up", label="반도체 현물가 상승", group="macro",
             detail="🔌 반도체 가격 추적: DDR5·DDR4·NAND 현물가 추세 '상승' (3일 연속↑ 또는 5일 +3%↑)",
             apps=["miniapp", "prophet"], signalCount=1, keepEmpty=True,
             test=lambda p: p.get("_semi") == "상승"),
        dict(id="triple_confluence", label="옵션벽 + 매물대 + 150/300일선 3중 합류", group="option",
             detail="VPOC가 풋/콜 벽과 1% 안 겹치고 같은 가격대(±1.5%)에 150·300일선 합류",
             apps=["miniapp", "derivatives"], signalCount=3, keepEmpty=True,
             test=lambda p: bool(p.get("_triple"))),
        dict(id="mini_news_surge", label="개별종목 뉴스 급증", group="macro",
             detail="🗂️ 종목 뉴스_앨범: 기록일 뉴스가 평소의 2배·3건 이상으로 급증",
             apps=["miniapp"], signalCount=1, keepEmpty=True,
             test=lambda p: bool(p.get("_news_surge"))),
        dict(id="mini_briefing_mood", label="증시 브리핑 심리 긍정", group="macro",
             detail="📈 매일 증시_브리핑: 기록일 미국장 마감 브리핑 심리 톤 '긍정'",
             apps=["miniapp"], signalCount=1, keepEmpty=True,
             test=lambda p: (p.get("_briefing") or {}).get("tone") == "긍정"),
    ]


def _box_prob(p):
    """예측 레코드의 표시 박스 확률(0~100). 없으면 None."""
    v = (p.get("_probs") or {}).get("box")
    try:
        return float(v) if v is not None else None
    except (TypeError, ValueError):
        return None


def build_combos(preds, baseline_pct):
    combos = []
    for spec in combo_defs():
        rows = [p for p in preds if spec["test"](p)]
        if not rows and not spec.get("keepEmpty"):
            continue
        h3, h5, pooled = stat_block(rows, 3), stat_block(rows, 5), pooled_block(rows)
        sample_ok = pooled["n"] >= MIN_SAMPLE and pooled["pct"] is not None
        if pooled["pct"] is not None:
            lift = round(pooled["pct"] - baseline_pct, 1) if baseline_pct is not None else None
        else:
            lift = None
        if sample_ok:
            status_text = f"종합 {pooled['pct']}% · {pooled['hits']}/{pooled['n']}"
        else:
            extra = f" · 채점 {pooled['n']}건" if 0 < pooled["n"] < MIN_SAMPLE else ""
            status_text = f"표본 축적 중({len(rows)}건{extra})"
        apps = spec.get("apps") or ["derivatives"]
        signal_count = spec.get("signalCount") or len(apps)
        combos.append({
            "id": spec["id"], "label": spec["label"], "group": spec["group"],
            "groupLabel": GROUP_LABEL.get(spec["group"], spec["group"]), "detail": spec["detail"],
            "apps": apps,
            "appLabels": [f"{APP_META[a]['emoji']} {APP_META[a]['name']}" for a in apps if a in APP_META],
            "signalCount": signal_count, "kind": "single" if signal_count <= 1 else "combo",
            "n_records": len(rows), "graded": pooled["n"], "pending": len(rows) * len(HORIZONS) - pooled["n"],
            "h3": h3, "h5": h5, "pooled": pooled, "liftPp": lift,
            "pct": pooled["pct"], "n": pooled["n"], "hits": pooled["hits"],
            "sampleOk": sample_ok, "minSample": MIN_SAMPLE,
            "status": "ok" if sample_ok else "accumulating", "statusText": status_text,
            "reliability": spec.get("reliability"),
            "reliabilityNote": spec.get("reliabilityNote"),
            "confidence": spec.get("confidence"),
            "rank": None,
        })
    ok = [c for c in combos if c["sampleOk"]]
    ok.sort(key=lambda c: (-(c["pooled"]["pct"] or 0), -c["pooled"]["n"], c["label"]))
    for i, c in enumerate(ok, 1):
        c["rank"] = i
    acc = [c for c in combos if not c["sampleOk"]]
    acc.sort(key=lambda c: (-c["n_records"], -(c["pooled"]["n"] or 0), c["label"]))
    return ok + acc


# ---------------------------------------------------------------------------
# 승률 그래프용: 일별·누적 추이 · 단일/결합 신호 비교
# ---------------------------------------------------------------------------
def build_daily_trend(rows):
    """채점 완료 행을 결과 확정일(gradedDate) 기준으로 묶어 일별·누적 승률 시계열을 만든다."""
    buckets = {}
    for row in rows:
        if row.get("status") not in ("hit", "miss"):
            continue
        date = row.get("gradedDate") or str(row.get("gradedAt") or "")[:10]
        if not date:
            continue
        b = buckets.setdefault(date, {"date": date, "scoredCount": 0, "hitCount": 0})
        b["scoredCount"] += 1
        b["hitCount"] += 1 if row.get("hit") else 0
    out = []
    cum_n = cum_h = 0
    for date in sorted(buckets):
        b = buckets[date]
        cum_n += b["scoredCount"]
        cum_h += b["hitCount"]
        out.append({
            "date": date,
            "scoredCount": b["scoredCount"],
            "hitCount": b["hitCount"],
            "dailyWinRate": pct_of(b["hitCount"], b["scoredCount"]),
            "cumulativeCount": cum_n,
            "cumulativeHits": cum_h,
            "cumulativeWinRate": pct_of(cum_h, cum_n),
        })
    return out


def build_comparison(combos, deriv_section, prophet_section, baseline_pooled, graded_rows, miniapp_section=None):
    """막대그래프용: 단일 신호 vs 결합 신호(2·3개 교차) 승률 + 출처 앱별 현황."""
    items, pending = [], []
    for c in combos:
        entry = {
            "id": c["id"], "label": c["label"], "detail": c["detail"],
            "kind": c["kind"], "signalCount": c["signalCount"],
            "apps": c["apps"], "appLabels": c["appLabels"],
            "pct": c["pooled"]["pct"], "n": c["pooled"]["n"], "hits": c["pooled"]["hits"],
            "liftPp": c["liftPp"], "sampleOk": c["sampleOk"], "rank": c["rank"],
            "reliability": c.get("reliability"), "reliabilityNote": c.get("reliabilityNote"),
            "confidence": c.get("confidence"),
            "h3Pct": c["h3"]["pct"], "h5Pct": c["h5"]["pct"],
        }
        if entry["n"] and entry["pct"] is not None:
            items.append(entry)
        else:
            pending.append(entry)
    items.sort(key=lambda x: (-(x["pct"] or 0), -(x["n"] or 0), x["label"]))
    pending.sort(key=lambda x: (0 if x["kind"] == "combo" else 1, -(x["signalCount"] or 0), x["label"]))

    d_h3, d_h5, d_po = deriv_section["h3"], deriv_section["h5"], deriv_section["pooled"]
    crash_rows = [r for r in graded_rows
                  if r.get("app") == "derivatives" and (r.get("context") or {}).get("crashBand")]
    crash_band_counts = {}
    for r in crash_rows:
        b = (r.get("context") or {}).get("crashBand")
        crash_band_counts[b] = crash_band_counts.get(b, 0) + 1
    crash_band_text = " · ".join(f"{k} {v}건" for k, v in crash_band_counts.items())
    crash_hits = sum(1 for r in crash_rows if r.get("hit"))

    p_graded = prophet_section.get("graded") or 0
    sources = [
        {"key": "derivatives", "emoji": "📡", "name": "파생 레이더", "label": "전체 3·5일 합산",
         "pct": d_po["pct"], "n": d_po["n"], "hits": d_po["hits"], "sampleOk": d_po["n"] >= MIN_SAMPLE,
         "isBaseline": True,
         "detail": f"3거래일 {d_h3['pct']}% ({d_h3['hits']}/{d_h3['n']}) · 5거래일 {d_h5['pct']}% ({d_h5['hits']}/{d_h5['n']})"},
        {"key": "crash", "emoji": "🛡️", "name": "크래시 레이더", "label": "위험지수 컨텍스트",
         "pct": pct_of(crash_hits, len(crash_rows)), "n": len(crash_rows), "hits": crash_hits,
         "sampleOk": len(crash_rows) >= MIN_SAMPLE,
         "detail": ("채점 표본 밴드: " + crash_band_text) if crash_band_text else "채점 표본 없음"},
        {"key": "prophet", "emoji": "🔮", "name": "예언자", "label": "섹터 방향 3거래일",
         "pct": prophet_section.get("pct"), "n": p_graded, "hits": prophet_section.get("hits") or 0,
         "sampleOk": p_graded >= MIN_SAMPLE,
         "detail": (f"3거래일 후 {prophet_section.get('pending', 0)}건 채점 예정 · 스냅샷 {prophet_section.get('historyRecords', 0)}일분"
                    if not p_graded else f"스냅샷 {prophet_section.get('historyRecords', 0)}일분")},
        {"key": "quant", "emoji": "📊", "name": "퀀트투자", "label": "퀄리티·모멘텀·어닝",
         "pct": None, "n": 0, "hits": 0, "sampleOk": False, "detail": "일별 예측 이력 없음 · 현재 스냅샷만"},
        {"key": "radar", "emoji": "📈", "name": "종목 레이더", "label": "150·300 이평선",
         "pct": None, "n": 0, "hits": 0, "sampleOk": False, "detail": "일별 예측 이력 없음 · 현재 스냅샷만"},
        {"key": "mnav", "emoji": "🪙", "name": "MNAV", "label": "BTC·MSTR 지표",
         "pct": None, "n": 0, "hits": 0, "sampleOk": False, "detail": "예측 이력 없음 · 현재 지표만"},
        {"key": "miniapp", "emoji": "🧩", "name": "미니앱 4종", "label": "반도체 현물·이평선·뉴스·브리핑",
         "pct": None, "n": 0, "hits": 0, "sampleOk": False,
         "detail": (miniapp_section or {}).get("briefDetail") or "신호 4종 추적 · 표본 축적 중"},
    ]
    return {
        "baseline": {"pct": baseline_pooled.get("pct"), "n": baseline_pooled.get("n"), "hits": baseline_pooled.get("hits")},
        "items": items, "pending": pending, "sources": sources,
        "singleCount": sum(1 for x in items if x["kind"] == "single"),
        "comboCount": sum(1 for x in items if x["kind"] == "combo"),
    }


# ---------------------------------------------------------------------------
# 교차 컨텍스트: 퀀트 · 종목 레이더 · MNAV
# ---------------------------------------------------------------------------
def build_quant_section(quant_doc):
    meta = (quant_doc or {}).get("meta") or {}
    return {
        "key": "quant", "name": "퀀트투자", "emoji": "📊", "url": APP_URLS["quant"],
        "generatedAtKst": meta.get("generated_at"), "asOf": meta.get("as_of"),
        "universe": meta.get("universe"), "count": meta.get("count"),
        "leaders": meta.get("leaders"),
        "hasPredictionHistory": False,
        "note": "퀀트투자는 일별 예측 이력을 저장하지 않는 현재 스냅샷 앱이라 채점 대상에서 제외하고, 현재 선행 TOP·교차 컨텍스트로만 표시합니다.",
    }


def build_radar_section(radar_doc):
    tickers = (radar_doc or {}).get("tickers") or {}
    lines = {}
    near = []
    rsi_vals = []
    for key, label in (("d150", "150일선"), ("d300", "300일선"), ("w150", "150주선"), ("w300", "300주선")):
        dists = []
        above = near_n = broken = 0
        for tk, row in tickers.items():
            ln = ((row or {}).get("lines") or {}).get(key) or {}
            d = ln.get("dist")
            try:
                d = float(d)
            except (TypeError, ValueError):
                continue
            dists.append(d)
            if d >= 0:
                above += 1
                if d <= 3.0:
                    near_n += 1
                    near.append({"ticker": tk, "line": key, "lineName": label, "distPct": r(d, 2)})
            else:
                broken += 1
        n = len(dists)
        lines[key] = {"label": label, "n": n, "above": above,
                      "abovePct": round(above / n * 100, 1) if n else None,
                      "nearSupport": near_n, "nearSupportPct": round(near_n / n * 100, 1) if n else None,
                      "broken": broken, "brokenPct": round(broken / n * 100, 1) if n else None,
                      "avgDistPct": round(sum(dists) / n, 2) if n else None}
    for tk, row in tickers.items():
        if isinstance(row, dict) and row.get("rsi14") is not None:
            try:
                rsi_vals.append(float(row["rsi14"]))
            except (TypeError, ValueError):
                pass
    near.sort(key=lambda x: (x["line"], x["distPct"]))
    return {
        "key": "radar", "name": "종목 레이더", "emoji": "📈", "url": APP_URLS["radar"],
        "generatedAtKst": (radar_doc or {}).get("generated_at_kst"),
        "count": (radar_doc or {}).get("count") or len(tickers),
        "lines": lines, "nearSupportTotal": len(near), "nearSupport": near[:12],
        "avgRsi": round(sum(rsi_vals) / len(rsi_vals), 1) if rsi_vals else None,
    }


def build_mnav_section(mnav_doc, prophet_history_doc):
    cross_mnav = None
    if isinstance(prophet_history_doc, list) and prophet_history_doc:
        last = sorted(prophet_history_doc, key=lambda x: str(x.get("recorded_at") or ""))[-1]
        cross_mnav = (last.get("cross") or {}).get("mnav")
    cm = cross_mnav or {}
    key_weekly = {}
    for k, v in (cm.get("key_weekly") or {}).items():
        key_weekly[k] = {"distPct": v.get("dist_pct"), "above": v.get("above"), "sma": v.get("sma")}
    return {
        "key": "mnav", "name": "MNAV", "emoji": "🪙", "url": APP_URLS["mnav"],
        "asOf": (mnav_doc or {}).get("asOf"), "updatedAt": (mnav_doc or {}).get("updatedAt"),
        "updatedAtKst": to_kst((mnav_doc or {}).get("updatedAt")),
        "btcHoldings": (mnav_doc or {}).get("btcHoldings"), "adso": (mnav_doc or {}).get("adso"),
        "fdso": (mnav_doc or {}).get("fdso"), "usdAssetsUsdB": (mnav_doc or {}).get("usdAssetsUsdB"),
        "debtUsdB": (mnav_doc or {}).get("debtUsdB"), "preferredUsdB": (mnav_doc or {}).get("preferredUsdB"),
        "mvrvZ": cm.get("mvrv_z"), "mvrvDate": cm.get("mvrv_date"),
        "btcPrice": cm.get("btc_price"), "realizedPrice": cm.get("realized_price"),
        "mstrMnav": cm.get("mstr_mnav"), "mstrMnavDate": cm.get("mstr_mnav_date"),
        "keyWeekly": key_weekly,
        "note": "BTC·MSTR 지표는 예언자 forecast_history.json 의 cross.mnav(12-20 13:09 스냅샷), 발행주식·보유량은 mnav/data.json 기준입니다.",
    }


def build_miniapp_section(doc):
    """🧩 Pickle 미니앱 4종 브리지 — 현재 신호 스냅샷(승률표 컨텍스트 카드용)."""
    d = doc or {}
    semi = d.get("semiconductor") or {}
    radar = d.get("moving_average_radar") or {}
    news = d.get("news_surge") or {}
    brief = d.get("market_briefing") or {}
    surges = []
    for tk, t in (news.get("tickers") or {}).items():
        if isinstance(t, dict) and t.get("surge_age_days") is not None and t["surge_age_days"] <= 3:
            surges.append({"ticker": tk, "date": t.get("last_surge_date"), "flag": t.get("last_surge_flag"),
                           "n": t.get("last_surge_n"), "tone": t.get("last_surge_tone")})
    hist = d.get("history") or {}
    return {
        "key": "miniapp", "name": "미니앱 4종", "emoji": "🧩", "url": APP_URLS["miniapp"],
        "updatedAtKst": d.get("updated_at_kst"),
        "semiconductor": {"asof": semi.get("asof"), "signal": semi.get("signal"), "score": semi.get("score"),
                          "summary": semi.get("summary")},
        "movingAverageRadar": {"dataDate": radar.get("data_date"), "count": radar.get("count"),
                               "extraCount": radar.get("extra_count"), "countsTickers": radar.get("counts_tickers"),
                               "summary": radar.get("summary")},
        "newsSurge": {"asof": news.get("asof"), "count": news.get("count"),
                      "recentSurges": surges, "summary": news.get("summary")},
        "marketBriefing": {"asof": brief.get("asof"), "tone": brief.get("tone"), "toneScore": brief.get("tone_score"),
                           "moodVsFlow": brief.get("mood_vs_flow"), "indexAvgPct": brief.get("index_avg_pct"),
                           "vixChgPct": brief.get("vix_chg_pct"), "macroFlowDirection": brief.get("macro_flow_direction"),
                           "summary": brief.get("summary")},
        "historyDates": {"semiconductor": len(hist.get("semiconductor") or []), "radar": len(hist.get("radar") or []),
                         "news": len(hist.get("news") or []), "briefing": len(hist.get("briefing") or [])},
        "briefDetail": (f"반도체 {semi.get('signal') or '—'} · 이평선 {radar.get('count') or '—'}종목 · "
                        f"뉴스 급증 {len(surges)}종목 · 브리핑 {brief.get('tone') or '—'}"),
        "note": "Pickle 미니앱 4종(🔌 반도체 가격 추적 · 📡 이평선 레이더 · 🗂️ 종목 뉴스_앨범 · 📈 매일 증시_브리핑)이 예약 작업으로 내보낸 공개 신호(prophet/data/miniapp_signals.json)입니다. 개인정보 없이 티커·가격·추세·건수·심리 톤만 담고, 기록일(asOf) 이하 가장 최근 히스토리로 파생 레이더 예측에 붙여 채점합니다.",
    }


# ---------------------------------------------------------------------------
# 📏 중기 참고 성적표 (10·20거래일) — 기존 3·5거래일 집계·랭킹과 완전 분리
#   · 입력: 파생 레이더 예측 레코드(preds)의 spot·sigma·bull/box/bear·asOf
#   · 시세: 미국 Yahoo Finance 일봉 종가 / 한국(지수·종목) 네이버 금융 fchart 일봉 종가
#   · 경계: S × (1 ± 0.5 × σ × √(h/252))  — 근월 옵션 IV(σ)를 h거래일로 환산한 참고용 밴드
#   · 1σ 안착: |종가/S − 1| ≤ σ × √(h/252)  (S = 예측일 화면 기준가 spot)
#   · 이 함수의 결과는 baseline·summary·combos·comparison·symbols 계산에 일절 쓰지 않는다.
# ---------------------------------------------------------------------------
MEDIUM_HORIZONS = (10, 20)
MEDIUM_BAND_MULT = 0.5
MEDIUM_YEAR_DAYS = 252
MEDIUM_CACHE_PATH = ROOT / "data" / "medium_term_cache.json"
MEDIUM_UA = "win-rate-score/1.0"   # Pickle 이름을 넣지 않는 일반 UA
MEDIUM_NOTE = "근월 옵션 IV를 h/252로 환산한 참고용 (차월물 IV와 다를 수 있음 · 기존 3·5일 집계와 완전 분리)"
MEDIUM_RULE = (
    "📏 중기 참고 성적표(10·20거래일) — 파생 레이더 예측 레코드의 근월 옵션 IV(σ)를 h/252로 환산한 "
    "참고용 (차월물 IV와 다를 수 있음 · 기존 3·5일 집계와 완전 분리). 경계 = S × (1 ± 0.5 × σ × √(h/252)) "
    "(S = 예측일 화면 기준가 spot, σ = 기록된 근월 IV 연율). 예측일로부터 h거래일 뒤 종가가 경계 위면 상방, "
    "아래면 하방, 안이면 박스로 판정합니다. 적중 = 화면 표시 최대 확률 시나리오와 실제 결과 일치, "
    "1σ 안착 = |종가/S − 1| ≤ σ × √(h/252). σ가 없거나 기준일 봉이 없는 레코드는 억지로 채우지 않고 제외 건수만 표기합니다. "
    "기록된 σ가 있으면 sigmaSource(옵션 ATM IV·ATM 스트래들·VIX 대체·실현변동성)와 무관하게 같은 기준으로 포함합니다."
)


def _clean_rows(raw):
    """[[date, close], ...] 정리 — 날짜 오름차순·중복 제거·유효값만."""
    out = {}
    for row in raw or []:
        if not isinstance(row, (list, tuple)) or len(row) < 2:
            continue
        d, c = str(row[0]), row[1]
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", d):
            continue
        try:
            cf = float(c)
        except (TypeError, ValueError):
            continue
        if cf != cf or cf <= 0:
            continue
        out[d] = round(cf, 4)
    return [[d, out[d]] for d in sorted(out)]


def _http_text(url: str, headers=None, timeout: int = TIMEOUT, tries: int = 2):
    last_err = None
    hdrs = {"User-Agent": MEDIUM_UA, "Accept": "application/json", "Accept-Encoding": "identity"}
    if headers:
        hdrs.update(headers)
    for i in range(tries):
        try:
            req = urllib.request.Request(url, headers=hdrs)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read().decode("utf-8", "replace")
        except Exception as e:  # noqa: BLE001
            last_err = e
            if i < tries - 1:
                time.sleep(1.2 * (i + 1))
    raise last_err


def fetch_yahoo_daily(symbol: str):
    """미국 종목 Yahoo Finance 일봉 종가 → [[YYYY-MM-DD, close], ...] (거래소 시간대 기준 날짜)."""
    url = ("https://query1.finance.yahoo.com/v8/finance/chart/" + urllib.parse.quote(symbol)
           + "?range=6mo&interval=1d")
    doc = json.loads(_http_text(url))
    res = ((doc.get("chart") or {}).get("result") or [None])[0]
    if not isinstance(res, dict) or not res.get("timestamp"):
        raise ValueError("yahoo chart empty")
    ts = res.get("timestamp") or []
    closes = (((res.get("indicators") or {}).get("quote") or [{}])[0] or {}).get("close") or []
    tz = (res.get("meta") or {}).get("exchangeTimezoneName") or "America/New_York"
    try:
        from zoneinfo import ZoneInfo
        zi = ZoneInfo(tz)
        fmt = lambda t: dt.datetime.fromtimestamp(t, zi).strftime("%Y-%m-%d")  # noqa: E731
    except Exception:  # noqa: BLE001
        fmt = lambda t: dt.datetime.fromtimestamp(t, dt.timezone.utc).strftime("%Y-%m-%d")  # noqa: E731
    raw = []
    for t, c in zip(ts, closes):
        if isinstance(c, (int, float)) and c == c and c > 0:
            raw.append([fmt(t), c])
    rows = _clean_rows(raw)
    if not rows:
        raise ValueError("yahoo chart empty")
    return rows


def fetch_naver_daily(symbol: str, count: int = 150):
    """한국 지수·종목 네이버 금융 fchart 일봉 종가 → [[YYYY-MM-DD, close], ...]."""
    code = {"KS200": "KPI200", "KOSDAQ": "KQI150"}.get(symbol, symbol)
    scale = 0.01 if code == "KQI150" else 1.0  # 코스닥150은 1/100 포인트 표기
    url = ("https://fchart.stock.naver.com/sise.nhn?symbol=" + urllib.parse.quote(code)
           + f"&timeframe=day&count={count}&requestType=0")
    text = _http_text(url, headers={"Referer": "https://finance.naver.com/", "Accept": "*/*"})
    raw = []
    for m in re.finditer(r'<item data="([^"]+)"', text):
        parts = m.group(1).split("|")
        if len(parts) < 5:
            continue
        d, c = parts[0], parts[4]
        if not re.fullmatch(r"\d{8}", d):
            continue
        try:
            cv = float(str(c).replace(",", "")) * scale
        except ValueError:
            continue
        if cv > 0:
            raw.append([f"{d[:4]}-{d[4:6]}-{d[6:]}", cv])
    rows = _clean_rows(raw)
    if not rows:
        raise ValueError("naver chart empty")
    return rows


def _load_medium_cache():
    try:
        doc = json.loads(MEDIUM_CACHE_PATH.read_text(encoding="utf-8"))
        syms = doc.get("symbols")
        return syms if isinstance(syms, dict) else {}
    except Exception:  # noqa: BLE001
        return {}


def load_medium_prices(preds):
    """종목별 일봉 종가 — 라이브(야후·네이버) 우선, 실패 시 캐시 폴백, 없으면 실패로 기록."""
    cache = _load_medium_cache()
    keys = sorted({(p.get("market"), str(p.get("symbol"))) for p in preds if isinstance(p, dict) and p.get("symbol")})
    prices = {}
    meta = {"total": len(keys), "live": 0, "cache": 0, "failed": 0, "failedKeys": [], "cacheDoc": {}}
    for idx, (market, symbol) in enumerate(keys):
        key = f"{market}:{symbol}"
        cached = cache.get(key) if isinstance(cache.get(key), dict) else None
        cached_rows = _clean_rows((cached or {}).get("rows"))
        live_rows = []
        try:
            live_rows = fetch_yahoo_daily(symbol) if market == "us" else fetch_naver_daily(symbol)
        except Exception:  # noqa: BLE001
            live_rows = []
        if live_rows and (not cached_rows or live_rows[-1][0] >= cached_rows[-1][0]):
            rows, source = live_rows, "live"
            prov = "yahoo" if market == "us" else "naver"
        elif cached_rows:
            rows, source = cached_rows, "cache"
            prov = (cached or {}).get("source") or ("yahoo" if market == "us" else "naver")
        else:
            rows, source, prov = [], None, None
        if rows:
            prices[key] = {"rows": rows, "source": source}
            meta["live" if source == "live" else "cache"] += 1
            meta["cacheDoc"][key] = {"source": prov, "rows": rows}
        else:
            meta["failed"] += 1
            meta["failedKeys"].append(key)
        if idx < len(keys) - 1:
            time.sleep(0.1)  # 공개 시세 서버 예의 — 순차·간격 요청
    return prices, meta


def _top_keys(p):
    probs = {"bull": p.get("bull"), "box": p.get("box"), "bear": p.get("bear")}
    vals = [v for v in probs.values() if isinstance(v, (int, float))]
    if len(vals) != 3:
        return None, probs
    m = max(vals)
    return [k for k, v in probs.items() if v == m], probs


def _brier_of(probs, result):
    return round(sum((float(probs[k]) / 100.0 - (1.0 if k == result else 0.0)) ** 2
                     for k in ("bull", "box", "bear")), 4)


def build_medium_term_section(preds, prices, price_meta):
    """10·20거래일 참고용 채점 — 기존 3·5거래일 집계에는 전혀 관여하지 않는 별도 최상위 블록."""
    preds = [p for p in (preds or []) if isinstance(p, dict)]
    excluded_reasons = {"missingSigma": 0, "missingProb": 0, "noSeries": 0, "noAsOfBar": 0}
    sigma_src = Counter()
    agg = {h: {"n": 0, "hits": 0, "brier": [], "w1": 0, "pending": 0,
               "res": {"bull": 0, "box": 0, "bear": 0}} for h in MEDIUM_HORIZONS}
    sym_map = {}
    for p in preds:
        key = f"{p.get('market')}:{p.get('symbol')}"
        sym_map.setdefault(key, []).append(p)

    def hblock_of(a):
        n = a["n"]
        return {
            "n": n, "hits": a["hits"], "hitRate": rate_of(a["hits"], n), "pct": pct_of(a["hits"], n),
            "meanBrier": r(sum(a["brier"]) / n, 4) if n else None,
            "within1Sigma": a["w1"], "within1SigmaRate": rate_of(a["w1"], n), "within1SigmaPct": pct_of(a["w1"], n),
            "pending": a["pending"], "resultCounts": dict(a["res"]),
        }

    symbols = []
    excluded_total = 0
    for key, rows in sym_map.items():
        market = rows[0].get("market")
        symbol = str(rows[0].get("symbol"))
        display = SYMBOL_NAME_KR.get(symbol, symbol) if market == "kr" else symbol
        series = ((prices.get(key) or {}).get("rows") or [])
        date_idx = {row[0]: i for i, row in enumerate(series)}
        sagg = {h: {"n": 0, "hits": 0, "brier": [], "w1": 0, "pending": 0} for h in MEDIUM_HORIZONS}
        sexcl = 0
        for p in rows:
            if p.get("sigmaSource") is not None:
                sigma_src[str(p.get("sigmaSource"))] += 1
            tops, probs = _top_keys(p)
            try:
                sigma = float(p.get("sigma")) if p.get("sigma") is not None else None
                spot = float(p.get("spot")) if p.get("spot") is not None else None
            except (TypeError, ValueError):
                sigma, spot = None, None
            reason = None
            if not sigma or sigma <= 0 or not spot or spot <= 0:
                reason = "missingSigma"
            elif not tops:
                reason = "missingProb"
            elif not series:
                reason = "noSeries"
            elif str(p.get("asOf")) not in date_idx:
                reason = "noAsOfBar"
            if reason:
                excluded_reasons[reason] += 1
                excluded_total += 1
                sexcl += 1
                continue
            i = date_idx[str(p.get("asOf"))]
            for h in MEDIUM_HORIZONS:
                j = i + h
                if j >= len(series):
                    agg[h]["pending"] += 1
                    sagg[h]["pending"] += 1
                    continue
                close = series[j][1]
                band = MEDIUM_BAND_MULT * sigma * math.sqrt(h / MEDIUM_YEAR_DAYS)
                one = sigma * math.sqrt(h / MEDIUM_YEAR_DAYS)
                move = close / spot - 1.0
                result = "bull" if move >= band else ("bear" if move <= -band else "box")
                hit = result in tops
                w1 = abs(move) <= one
                brier = _brier_of(probs, result)
                agg[h]["n"] += 1
                agg[h]["hits"] += 1 if hit else 0
                agg[h]["brier"].append(brier)
                agg[h]["w1"] += 1 if w1 else 0
                agg[h]["res"][result] += 1
                sagg[h]["n"] += 1
                sagg[h]["hits"] += 1 if hit else 0
                sagg[h]["brier"].append(brier)
                sagg[h]["w1"] += 1 if w1 else 0
        hd = {}
        for h in MEDIUM_HORIZONS:
            b = hblock_of({**sagg[h], "res": {"bull": 0, "box": 0, "bear": 0}})
            b.pop("resultCounts", None)
            hd[f"h{h}"] = b
        symbols.append({
            "key": key, "market": market, "marketLabel": MARKET_LABEL.get(market, market),
            "symbol": symbol, "displayName": display, "nRecords": len(rows),
            "graded": hd["h10"]["n"] + hd["h20"]["n"],
            "pending": hd["h10"]["pending"] + hd["h20"]["pending"],
            "excluded": sexcl, "h10": hd["h10"], "h20": hd["h20"],
            "lastAsOf": max(str(x.get("asOf")) for x in rows),
        })
    symbols.sort(key=lambda s: (0 if s["graded"] > 0 else 1,
                                -(s["h10"]["hitRate"] if s["h10"]["hitRate"] is not None else -1),
                                -s["h10"]["n"], -s["nRecords"], s["displayName"]))
    h10, h20 = hblock_of(agg[10]), hblock_of(agg[20])
    asofs = sorted({str(p.get("asOf")) for p in preds if p.get("asOf")})
    return {
        "title": "📏 중기 참고 성적표 (10·20거래일)",
        "badge": "참고용 · 기존 3·5거래일 집계 미포함",
        "referenceOnly": True,
        "includedInMain": False,
        "horizons": list(MEDIUM_HORIZONS),
        "note": MEDIUM_NOTE,
        "rule": MEDIUM_RULE,
        "formula": {"bandMult": MEDIUM_BAND_MULT, "yearDays": MEDIUM_YEAR_DAYS, "sigmaRef": "spot",
                    "band": "S × (1 ± 0.5 × σ × √(h/252))", "oneSigma": "S × (1 ± σ × √(h/252))"},
        "priceSource": "미국: Yahoo Finance 일봉 종가 · 한국(지수·종목): 네이버 금융 fchart 일봉 종가",
        "stats": {
            "totalRecords": len(preds),
            "gradedRecords": h10["n"] + h20["n"],
            "pendingRows": h10["pending"] + h20["pending"],
            "excludedRecords": excluded_total,
            "excludedReasons": excluded_reasons,
            "sigmaSources": dict(sigma_src),
            "priceSymbols": {"total": price_meta["total"], "live": price_meta["live"], "cache": price_meta["cache"],
                             "failed": price_meta["failed"], "failedKeys": price_meta["failedKeys"]},
            "asOf": {"from": asofs[0] if asofs else None, "to": asofs[-1] if asofs else None},
        },
        "summary": {"h10": h10, "h20": h20, "graded": h10["n"] + h20["n"],
                    "pending": h10["pending"] + h20["pending"], "excluded": excluded_total},
        "symbols": symbols,
    }


# ---------------------------------------------------------------------------
# 메인
# ---------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry", action="store_true", help="파일을 쓰지 않고 콘솔 요약만 출력")
    args = ap.parse_args()

    fetched = {}
    source_meta = []
    for key in SOURCES:
        data, meta = fetch_json(key)
        fetched[key] = data
        source_meta.append(meta)
        flag = "live" if meta["live"] else ("fallback" if meta["ok"] else "FAIL")
        print(f"[fetch] {key:16s} {flag:8s} {meta['url']}" + (f"  ({meta['error']})" if meta["error"] else ""))

    pred_doc = fetched.get("derivatives") or {}
    sectors_doc = fetched.get("prophet_sectors") or {}
    history_doc = fetched.get("prophet_history") or []
    crash_doc = fetched.get("crash") or {}
    quant_doc = fetched.get("quant") or {}
    radar_doc = fetched.get("radar") or {}
    mnav_doc = fetched.get("mnav") or {}
    miniapp_doc = fetched.get("miniapp") or {}

    crash_section, crash_by_date, band_by_date = build_crash_section(crash_doc, sectors_doc)
    charts_doc = fetch_prophet_charts()
    print(f"[fetch] prophet_charts   {'live' if charts_doc else 'FAIL'}     {PROPHET_CHARTS_SRC['url']}")
    prophet_section, prophet_rows, weather_by_date, divergence_by_date = build_prophet_section(sectors_doc, history_doc, charts_doc)
    alias = build_alias(sectors_doc)
    sec_meta = {s["id"]: s for s in prophet_section["sectors"]}
    (deriv_section, dr_rows, symbols, preds,
     overall_h3, overall_h5, overall_pooled) = build_derivatives_section(
        pred_doc, alias, crash_by_date, band_by_date, weather_by_date, sec_meta, divergence_by_date, miniapp_doc)

    # 📏 중기 참고 성적표(10·20거래일) — 기존 3·5거래일 계산과 완전히 별도(뒤의 어떤 집계에도 쓰지 않음)
    mt_prices, mt_price_meta = load_medium_prices(preds)
    medium_term = build_medium_term_section(preds, mt_prices, mt_price_meta)

    baseline_pct = overall_pooled.get("pct")
    combos = build_combos(preds, baseline_pct)
    best = next((c for c in combos if c.get("rank") == 1), None)

    recent = dr_rows + prophet_rows
    def sort_key(row):
        is_graded = row["status"] in ("hit", "miss")
        if is_graded:
            return (0, -_iso_key(row.get("gradedAt") or row.get("gradedDate")), 0, "")
        return (1, -_iso_key(row.get("asOf")), row.get("horizon") or 0, row.get("appLabel") or "")
    recent.sort(key=sort_key)
    daily_trend = build_daily_trend(recent)
    miniapp_section = build_miniapp_section(miniapp_doc)
    comparison = build_comparison(combos, deriv_section, prophet_section, overall_pooled,
                                  [r for r in recent if r["status"] in ("hit", "miss")], miniapp_section)

    quant_section = build_quant_section(quant_doc)
    radar_section = build_radar_section(radar_doc)
    mnav_section = build_mnav_section(mnav_doc, history_doc)

    generated_at = dt.datetime.now(KST)
    payload = {
        "version": 1,
        "app": "🏆 승률표",
        "generatedAt": generated_at.isoformat(timespec="seconds"),
        "generatedAtKst": generated_at.strftime("%Y-%m-%d %H:%M KST"),
        "baseline": {"pooledPct": baseline_pct, "pooled": overall_pooled,
                     "brierRandomBenchmark": 0.6667,
                     "minSample": MIN_SAMPLE},
        "summary": {
            "h3": overall_h3, "h5": overall_h5, "pooled": overall_pooled,
            "gradedRows": overall_pooled["n"], "pendingRows": len(recent) - overall_pooled["n"],
            "totalRows": len(recent),
            "bestCombo": ({"id": best["id"], "label": best["label"], "pct": best["pooled"]["pct"],
                           "n": best["pooled"]["n"], "hits": best["pooled"]["hits"],
                           "liftPp": best["liftPp"]} if best else None),
        },
        "apps": {
            "derivatives": deriv_section,
            "prophet": prophet_section,
            "crash": crash_section,
            "quant": quant_section,
            "radar": radar_section,
            "mnav": mnav_section,
            "miniapp": miniapp_section,
        },
        "combos": combos,
        "dailyTrend": daily_trend,
        "comparison": comparison,
        "recent": recent,
        "symbols": symbols,
        "mediumTerm": medium_term,
        "sources": source_meta,
        "rules": {
            "derivatives": deriv_section["scoringRule"],
            "prophet": prophet_section["gradingRule"],
            "combos": f"파생 레이더 예측 레코드에 기록일 기준 크래시 위험지수(근사)·예언자 섹터 기상(기록일 스냅샷)·옵션 벽·VIX·PCR·확률을 붙여 조건별로 나눈 뒤, 3·5거래일 합산(종합) 적중률을 비교합니다. 채점 {MIN_SAMPLE}건 이상만 랭킹 자격을 주고, 그 미만은 '표본 축적 중'으로 표시합니다. ⚠️ 저신뢰 배지는 2026-12-27 백테스트에서 하드 제외 근거가 약했던 조합(크래시 35 이상·VIX 백워데이션·VIX 20 이상·예측 혼조 근접)에 붙는 참고 표시이고, 고확신/저확신은 표시 박스확률 40% 기준 2단 표시(전진 검증용, 집계 제외 아님)입니다.",
            "crash": crash_section["formulaNote"],
            "quant": quant_section["note"],
            "mnav": mnav_section["note"],
            "miniapp": miniapp_section["note"],
            "mediumTerm": MEDIUM_RULE,
        },
    }

    out_text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    print("\n=== 🏆 승률표 요약 ===")
    print(f"생성: {payload['generatedAtKst']}")
    print(f"파생 레이더: 예측 {deriv_section['totalRecords']}건 · 채점 {deriv_section['gradedPredictions']}건 · 대기 {deriv_section['pendingPredictions']}건")
    print(f"  h3 {overall_h3['hits']}/{overall_h3['n']} ({overall_h3['pct']}%) Brier {overall_h3['meanBrier']}")
    print(f"  h5 {overall_h5['hits']}/{overall_h5['n']} ({overall_h5['pct']}%) Brier {overall_h5['meanBrier']}")
    print(f"  종합 {overall_pooled['hits']}/{overall_pooled['n']} ({overall_pooled['pct']}%) Brier {overall_pooled['meanBrier']} (균등 추측 기준 0.6667)")
    print(f"예언자: 스냅샷 {prophet_section['historyRecords']}일 × {prophet_section['sectorCount']}섹터 = {prophet_section['forecastCount']}건 · 채점 {prophet_section['graded']}건 · 방향 {prophet_section['directionCounts']}")
    print(f"  대표 ETF 교체 리베이스 {prophet_section['rebasedCount']}건 · 채점 제외 {prophet_section['excludedRebase']}건")
    dvp = prophet_section.get("divergence") or {}
    print(f"  뉴스/주가 괴리: 추적 {dvp.get('tracked', 0)}건 (🟢 바닥 매집 {dvp.get('accumulation', {}).get('tracked', 0)} · 🔴 고점 물량 {dvp.get('distribution', {}).get('tracked', 0)}) · 채점 {dvp.get('graded', 0)}건 → {dvp.get('statusText')}")
    print(f"크래시: {crash_section['score']} ({crash_section['bandLabel']}·{crash_section['statusText']}) · VIX {crash_section['vix']} · 6거래일 변화 {crash_section['change']}")
    print(f"종목 성적표: {len(symbols)}종목 · 최근 채점/대기 행 {len(recent)}개")
    mt10, mt20 = medium_term["summary"]["h10"], medium_term["summary"]["h20"]
    print(f"중기 참고(10·20거래일 · 기존 집계 미포함): 10일 {mt10['hits']}/{mt10['n']} ({mt10['pct']}%) · 1σ {mt10['within1SigmaPct']}% · 대기 {mt10['pending']} / "
          f"20일 {mt20['hits']}/{mt20['n']} ({mt20['pct']}%) · 1σ {mt20['within1SigmaPct']}% · 대기 {mt20['pending']} · 제외 {medium_term['stats']['excludedRecords']}건 · "
          f"시세 {mt_price_meta['live']}라이브/{mt_price_meta['cache']}캐시/{mt_price_meta['failed']}실패")
    mip = miniapp_section
    print(f"미니앱 4종: {mip['briefDetail']} · 추적 {mip['historyDates']}")
    if daily_trend:
        lt = daily_trend[-1]
        print(f"승률 추이: {len(daily_trend)}일 · 최신 {lt['date']} 일별 {lt['dailyWinRate']}% ({lt['hitCount']}/{lt['scoredCount']}) · 누적 {lt['cumulativeWinRate']}% ({lt['cumulativeHits']}/{lt['cumulativeCount']})")
    print(f"비교 차트: 단일 {comparison['singleCount']} · 결합 {comparison['comboCount']} · 축적 중 {len(comparison['pending'])}")
    print("\n[신호 조합 랭킹]")
    for c in combos:
        print(f"  {('#' + str(c['rank'])) if c['rank'] else '  ·'} {c['label']:28s} rec={c['n_records']:2d} "
              f"h3={c['h3']['hits']}/{c['h3']['n']} h5={c['h5']['hits']}/{c['h5']['n']} "
              f"종합={c['pooled']['hits']}/{c['pooled']['n']} ({c['pooled']['pct']}) → {c['statusText']}")
    print(f"\nJSON 크기: {len(out_text.encode('utf-8')) / 1024:.1f} KB")

    if args.dry:
        return
    for path in (ROOT / "data" / "winrate.json", ROOT / "public" / "data" / "winrate.json"):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
        print("wrote", path)
    # 중기 참고용 시세 캐시 — 다음 실행에서 라이브 시세 실패 시 폴백(공개 일봉 종가만 저장)
    cache_doc = {"version": 1, "updatedAt": generated_at.isoformat(timespec="seconds"),
                 "note": "📏 중기 참고 성적표(10·20거래일) 채점용 일봉 종가 캐시 — 미국 Yahoo·한국 네이버 fchart 공개 시세",
                 "symbols": mt_price_meta["cacheDoc"]}
    MEDIUM_CACHE_PATH.parent.mkdir(parents=True, exist_ok=True)
    MEDIUM_CACHE_PATH.write_text(json.dumps(cache_doc, ensure_ascii=False, separators=(",", ":")) + "\n", encoding="utf-8")
    print("wrote", MEDIUM_CACHE_PATH)


def _iso_key(v):
    """정렬용 타임스탬프 키(문자열 날짜/ISO 모두 숫자로)."""
    if not v:
        return 0
    s = str(v)
    try:
        d = dt.datetime.fromisoformat(s.replace("Z", "+00:00"))
        if d.tzinfo is None:
            d = d.replace(tzinfo=dt.timezone.utc)
        return d.timestamp()
    except Exception:  # noqa: BLE001
        try:
            return dt.datetime.strptime(s[:10], "%Y-%m-%d").replace(tzinfo=dt.timezone.utc).timestamp()
        except Exception:  # noqa: BLE001
            return 0


if __name__ == "__main__":
    main()
