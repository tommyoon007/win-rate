# 🏆 승률표 (win-rate)

6개 주식·시장 앱의 **예측 기록과 실제 결과**를 한눈에 모아 보여 주는 통합 채점 PWA입니다.
"크래시 35 미만 + 섹터 맑음 + 풋 벽 지지 = 승률 몇 %?"처럼 **신호 조합별 성적**을 자동으로 뽑아 헛신호를 솎아냅니다.

- **라이브**: https://win-rate.pages.dev
- **구성**: 정적 PWA(`public/` — Cloudflare Pages) + 표준 라이브러리만 쓰는 Python 채점 스크립트(`scripts/score.py`) + 매일 15:30 KST 자동 갱신(GitHub Actions 무료, `.github/workflows/daily-score.yml`)
- **원칙**: 다른 6개 앱의 코드·데이터는 수정하지 않고, 이미 공개 배포된 JSON만 읽어옵니다.

## 화면 구성

1. **① 종합 승률 대시보드** — 파생 레이더(3·5거래일 적중률·Brier) / 예언자(섹터 예상 누적 건수·방향 적중률) / 크래시 레이더(위험지수·경보 상태·게이지) 비교 카드 + 기준선·베스트 조합 요약
   - **📈 누적·일별 승률 추이 그래프** — 결과 확정일 기준 일별 막대 + 누적 승률 라인·영역(50% 기준선 점선). 터치·호버로 날짜별 수치 확인, 기본은 `📍 최신`
   - **📊 승률 비교 그래프** — 단일 신호 vs 결합(2·3개 교차) 신호를 적중률순 가로 막대로 비교. 전체 평균 기준선 점선, 표본 `n`, 10건 미만은 빗금(참고용), 출처 앱별 현황 포함
2. **② 신호 조합 랭킹** — 만기·시장 / 거시·섹터 / 옵션·수급 / 확률 조건 20종의 3·5거래일 적중률 표.
   - 기준선(전체 종합) 대비 ▲/▼(%p) 표시, **채점 10건 이상만 랭킹 자격**
   - 그 미만은 `표본 축적 중(N건)`으로 솔직하게 표기
   - 예: `만기 3일 이상`, `크래시 35 미만 + 섹터 맑음 + 풋 벽 지지`, `풋 벽 지지 + 만기 3일 이상`, `초단기 만기`, `VIX 20 미만` …
3. **③ 최근 채점 내역** — 결과 필터(`전체 / 적중 / 오차 / 대기`) × 앱 필터(`전체 / 파생 레이더 / 예언자`), 기록 당시 크래시·섹터 컨텍스트 표시, 12건씩 더 보기
4. **④ 종목별 성적표** — 파생 레이더 27개 종목의 3·5거래일 적중률·채점 수 (적중률순 / 채점많은순)
   - **📏 중기 참고 성적표 (10·20거래일)** — 같은 카드 아래에 붙는 **참고용** 표(`참고용 · 기존 3·5거래일 집계 미포함` 배지). 전체 10·20거래일 방향 적중률·`1σ` 내 안착률·대기 건수와 종목별 10일/20일 표를 보여 줍니다. 근월 옵션 IV를 h/252로 환산한 별도 계산이며 기존 3·5거래일 점수·랭킹에는 전혀 넣지 않습니다.
5. **⑤ 현재 컨텍스트** — 크래시 위험지수 게이지·그룹 점수·7거래일 추이, 예언자 15섹터 기상판, 퀀트 선행 TOP, 종목 레이더 이평선 위치, MNAV(BTC·MVRV Z·mSTR mNAV), 파생 레이더 최신 스냅샷

- 모바일 375px 우선, 상단 탭·필터는 `flex-wrap` 줄바꿈(가로 스크롤·넘침 0)
- 다크 기본 + 라이트 테마(시스템 자동 + 헤더 🌙/☀️ 토글, `localStorage` 기억)
- 마지막에 본 섹션·필터 선택도 `localStorage`에 기억
- 안드로이드 홈 화면용 전용 아이콘: 홈 화면 둥근 마스킹에서 잘리지 않도록 트로피 로고가 캔버스 중앙 **약 58% 원형 안전권**(바깥 여백 넉넉) 안에 들어오게 제작

## 데이터 소스 (모두 공개·CORS 허용 JSON)

| 앱 | URL | 이 앱에서 쓰는 것 |
|---|---|---|
| 📡 파생 레이더 | `https://derivatives-radar.pages.dev/data/predictions.json` | 3·5거래일 예측 확률·경계·채점(`scores.h`), `scoreboard`, `macroContext` |
| 🔮 예언자 | `https://prophet-383.pages.dev/data/forecast_history.json` · `.../data/sectors.json` | 일일 섹터 예상 스냅샷(가격·기상·방향·기대수익률), 현재 15섹터 기상·`crash_radar`, `cross`(MNAV·종목 레이더 요약) |
| 🛡️ 크래시 레이더 | `https://tommyoon007.github.io/market-crash-alert/data.json` | 위험지수 원천 관측치 → `scripts/crash_radar.py`(app.js 공식 포트)로 0~100 재계산 |
| 📊 퀀트투자 | `https://tommyoon007.github.io/quant-investing/data/quant_data.json` | 현재 선행 TOP(퀄리티·모멘텀·어닝)·유니버스 크기(일별 예측 이력이 없어 채점 제외, 컨텍스트로만 표시) |
| 📈 종목 레이더 | `https://tommyoon007.github.io/stock-radar/data/radar.json` | 보유 29종목 150·300일선/주선 위 비율·지지 테스트·평균 RSI |
| 🪙 MNAV | `https://tommyoon007.github.io/mnav/data.json` (+ 예언자 `cross.mnav`) | BTC·MSTR 보유량, MVRV Z, mSTR mNAV, 주봉선 위치 |
| 🧩 미니앱 4종 | `https://prophet-383.pages.dev/data/miniapp_signals.json` | 예약 작업이 미니앱(🔌 반도체 가격 추적·📡 이평선 레이더·🗂️ 종목 뉴스_앨범·📈 매일 증시_브리핑)에서 내보낸 공개 시장 신호 4종 + 날짜별 `history` |
| 📏 중기 참고 성적표(10·20거래일) | (시세만 외부) Yahoo Finance chart 일봉 종가 · 네이버 금융 fchart 일봉 종가 | 파생 레이더 `predictions.json`의 `spot`·`sigma`·`asOf`·`bull/box/bear`와 h거래일 뒤 실제 종가로 10·20거래일 참고용 채점. 실패 시 `data/medium_term_cache.json` 캐시 폴백 |

## 채점 규칙

- **파생 레이더**: 예측일 종가 대비 3·5거래일 뒤 종가가 화면의 상·하단 경계를 벗어나면 `상방`/`하방`, 안이면 `박스`. 예측 화면의 **최대 확률 시나리오**와 실제 결과가 같으면 적중. Brier = `(p_bull−y_bull)² + (p_box−y_box)² + (p_bear−y_bear)²` (낮을수록 좋음, 3분류 균등 추측 기준 **0.6667**).
- **예언자**: `forecast_history.json`의 일일 섹터 스냅샷을 **3거래일 뒤 스냅샷**과 비교. `상향`은 +1% 이상, `하향`은 −1% 이하, `보합`은 ±1% 안이면 적중. 누적 예상 건수 = 스냅샷 일수 × 15섹터. 대표 ETF가 교체된 섹터(두 스냅샷의 `symbol` 이 다름)는 새 ETF의 `charts.json` 종가 시계열로 과거 기준가를 리베이스해 수익률을 계산하고(`rebased`), 시계열을 구할 수 없으면 가짜 수익률로 채점하지 않고 `excluded_rebase` 로 제외합니다. (현재 스냅샷이 1일분뿐이라 채점 0건 → `표본 축적 중(15건)` 정직 표기)
- **그래프 데이터(`dailyTrend` · `comparison`)**: `dailyTrend` 는 채점 완료 행을 결과 확정일(`gradedDate`) 기준으로 묶은 일별·누적 승률 시계열(일별 건수·적중·승률, 누적 건수·적중·승률), `comparison` 은 신호 조합을 단일(`single`)·결합(`combo`, `signalCount` 2·3, `apps`)으로 나눠 적중률순 정렬한 막대그래프용 목록과 출처 앱별 현황(`sources`)입니다.
- **신호 조합**: 파생 레이더 예측 레코드에 기록일 기준 크래시 위험지수·예언자 섹터 기상·옵션 벽·VIX·PCR·확률 특징을 붙여 조건별 부분집합의 **3·5거래일 합산(종합) 적중률**을 비교. 채점 표본 **10건 이상**만 랭킹, 미만은 `표본 축적 중(N건)`.
  - **2026-12-20 교차 신호 3종 추가(표본 0건이어도 항상 `표본 축적 중(0건)`으로 표시 — 수치를 지어내지 않음)**:
    - `⚠️ VIX 백워데이션 브레이크` — 기록일 `vixTermStructure.backwardation`(또는 `vixRatio ≥ 1.0`, VIX > VIX3M 패닉 역전)
    - `🧱 VPOC + 옵션벽 합류` — `vpoc.confluence.support/resistance`(현물 매매대 VPOC가 풋/콜 벽과 1% 안으로 겹침)
    - `📰↔📈 뉴스/주가 괴리` — 예언자 `forecast_history` 섹터 스냅샷의 `divergence.flag`(바닥 매집 의심 / 고점 물량 소화 주의)를 같은 날짜·섹터에 매핑
  - **2026-12-20 Pickle 미니앱 4종 교차 신호 추가(표본 0건이어도 `표본 축적 중`으로 항상 노출)**:
    - `🔌 반도체 현물가 상승` — 기록일 기준 🔌 반도체 가격 추적 현물가 추세 `상승`(3일 연속↑ 또는 5일 +3%↑)
    - `🧱 옵션벽 + 매물대 + 150/300일선 3중 합류` — 파생 레이더 `vpoc.confluence`(VPOC↔옵션 벽 1% 안) + 📡 이평선 레이더 150·300일선이 같은 가격대(±1.5%)에 합류
    - `📰 개별종목 뉴스 급증` — 기록일 당일 🗂️ 종목 뉴스_앨범에서 해당 종목 뉴스가 평소의 2배·3건 이상으로 급증
    - `📈 증시 브리핑 심리 긍정` — 기록일 이하 📈 매일 증시_브리핑 마감 브리핑 심리 톤 `긍정`
  - 미니앱 신호는 `miniapp_signals.json` 의 날짜별 `history`(반도체 28일·뉴스 45일·브리핑 20일·이평선 스냅샷 누적)에서 기록일(`asOf`) 이하 가장 최근 값으로 파생 레이더 예측 레코드에 붙여 채점합니다. 컨텍스트 섹션에 `🧩 미니앱 4종 신호` 카드가 추가되었습니다(디자인은 기존 `ctx-card`·`kv` 스타일 그대로).
  - **2026-12-27 확신도 배지·설명문 정정(하드 제외·점수 모델 변경 없음)**:
    - `예측 혼조 근접`(near_neutral) 설명문을 실제 정의에 맞게 `상승·하락 확률 차 ≤ 2%p (방향 거의 동률)`로 정정(기존 `최대-차순위 확률 차 ≤ 5%p`는 오기).
    - `⚠️ 저신뢰` 참고 배지 4종 — `크래시 35 이상` · `VIX 백워데이션 브레이크` · `VIX 20 이상` · `예측 혼조 근접`. 표본 부족·기간 교란으로 하드 제외 근거가 약해 집계는 그대로 두고, 조합 카드·비교 막대에 배지와 근거 1줄(`reliabilityNote`)만 표시합니다.
    - 확신도 2단 배지 — 표시 박스확률 **≥ 40% → `고확신`**, **< 40% → `저확신`**. ② 신호 조합 랭킹 확률 그룹에 별도 누적 줄(`박스확률 40% 이상` · `박스확률 40% 미만`)을 두고, ③ 최근 채점 내역의 각 파생 레이더 행에도 같은 배지를 붙입니다. `top2gap ≥ 11%p`(확률 1·2위 격차)는 백테스트에서 같은 방향으로 확인된 교차 축입니다. 근거: 읽기 전용 백테스트 `scratch/winrate-gate-bt/NOTES.md`(80거래일, 2026-09~12).
  - 예언자 카드에는 괴리 신호 추적 건수(🟢 바닥 매집 의심 · 🔴 고점 물량 소화)와 별도 채점 상태(`표본 축적 중`)가 표시되고, 파생 레이더 최신 스냅샷 카드에는 VIX 백워데이션·VPOC+벽 합류 건수가 표시됩니다.
  - 기록일 과거 위험지수는 `data.json` 관측값을 거래일 단위로 되돌려 같은 공식으로 재계산한 **근사치**입니다(최신일은 예언자 `crash_radar.score`와 일치 확인).
  - 섹터 기상은 `forecast_history` 스냅샷이 있는 날짜(현재 12-18)에만 붙어, 해당 조합은 대개 표본 축적 중으로 표시됩니다.
- **📏 중기 참고 성적표(10·20거래일 · 참고용)**: `mediumTerm` 최상위 키에만 담는 별도 통계로, 기존 `baseline`·`summary`·`combos`·`comparison`·`symbols` 계산에는 전혀 쓰지 않습니다. 경계 = `S × (1 ± 0.5 × σ × √(h/252))` (S = 예측일 화면 기준가 `spot`, σ = 기록된 근월 옵션 IV 연율 — 차월물·장기 IV와 다를 수 있는 근사). 예측일로부터 h거래일 뒤 종가가 경계 위면 `상방`, 아래면 `하방`, 안이면 `박스`로 판정하고, 화면 표시 최대 확률 시나리오와 같으면 적중. `1σ` 안착 = `|종가/S − 1| ≤ σ × √(h/252)`. σ가 없거나 기준일 봉·시세가 없으면 억지로 채우지 않고 제외 건수만 표기합니다. 시세는 미국 Yahoo Finance 일봉 종가, 한국 지수·종목은 네이버 금융 fchart 일봉 종가를 라이브로 읽고, 실패한 종목만 저장된 캐시(`data/medium_term_cache.json` — `score.py` 실행 시 갱신)로 폴백합니다.
- **크래시 레이더**: 현재 위험지수·10단계 밴드·4그룹 점수·7거래일 추이(근사 재계산).
- **퀀트투자·종목 레이더·MNAV**: 예측 이력이 없어 채점하지 않고 현재 컨텍스트 카드로만 표시.

## 로컬 실행

```bash
python3 scripts/score.py            # data/winrate.json · public/data/winrate.json 생성 (네트워크 필요)
python3 scripts/score.py --dry      # 파일 쓰지 않고 요약만 출력
python3 -m http.server 8765 -d public   # http://localhost:8765 에서 확인
```

네트워크 실패 시 같은 부모 폴더의 형제 레포(`../derivatives-radar`, `../prophet`, …)에 있는 사본으로 폴백합니다.

## 배포 (Cloudflare Pages · direct upload)

```bash
CLOUDFLARE_API_TOKEN=... python3 scripts/deploy_pages.py "deploy: 🏆 승률표"
# 프로젝트 이름 기본값: win-rate (CF_PROJECT 로 변경 가능) → https://win-rate.pages.dev
```

GitHub 저장소를 만든 뒤:
1. `.github/workflows/daily-score.yml` 이 매일 15:30 KST 채점·커밋·배포합니다.
2. 저장소 Settings → Secrets 에 `CLOUDFLARE_API_TOKEN`(Pages Edit 권한)을 넣으면 자동 배포까지 돕니다. (없으면 커밋만 하고 배포 단계는 건너뜀)

## 파일 구조

```
.github/workflows/daily-score.yml   매일 15:30 KST 자동 채점·배포
scripts/score.py                    통합 채점 → data/winrate.json · public/data/winrate.json
scripts/crash_radar.py              market-crash-alert 위험지수 공식 Python 포트 (예언자에서 이식)
scripts/deploy_pages.py             Cloudflare Pages direct-upload
public/index.html · styles.css · app.js   PWA 화면 (외부 라이브러리 0)
public/manifest.json · sw.js        PWA 설치·오프라인 껍데기
public/icon-192.png · icon-512.png · apple-touch-icon.png   전용 트로피 아이콘 (안드로이드 둥근 마스킹 안전권 준수)
data/winrate.json                   채점 원본 데이터(사본)
data/medium_term_cache.json         📏 중기 참고(10·20거래일) 시세 캐시(공개 일봉 종가)
```
