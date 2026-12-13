import streamlit as st
import yfinance as yf
import pandas as pd
import numpy as np
import plotly.graph_objects as go
from datetime import datetime, timezone, timedelta
import json
import os
import io
import requests
import re
from html import unescape
from xml.etree import ElementTree

try:
    from pykrx import stock as krx_stock
except Exception:
    krx_stock = None


st.set_page_config(
    page_title="보조지표 골든크로스 분석기",
    page_icon="📈",
    layout="wide"
)


# -----------------------------
# 커스텀 디자인 (CSS)
# -----------------------------
st.markdown("""
<style>
@import url('https://fonts.googleapis.com/css2?family=Noto+Sans+KR:wght@400;500;700;900&display=swap');

html, body, [class*="css"]  {
    font-family: 'Noto Sans KR', sans-serif;
}

:root {
    --positive-color: #2E86C1;
    --positive-bg: #EAF4FB;
    --negative-color: #C0392B;
    --negative-bg: #FDEDEC;
    --neutral-color: #5D6D7E;
    --neutral-bg: #F4F6F7;
    --card-bg: #FFFFFF;
    --card-border: #E5E8EC;
}

/* 상단 히어로 배너 */
.app-hero {
    background: linear-gradient(135deg, #1B4F72 0%, #2E86C1 55%, #5DADE2 100%);
    padding: 26px 30px;
    border-radius: 16px;
    color: #FFFFFF;
    margin-bottom: 22px;
    box-shadow: 0 10px 28px rgba(46,134,193,0.28);
}
.app-hero h1 {
    margin: 0;
    font-size: 1.55rem;
    font-weight: 900;
    letter-spacing: -0.5px;
}
.app-hero p {
    margin: 8px 0 0 0;
    font-size: 0.92rem;
    opacity: 0.92;
}

/* 섹션 제목(###) 스타일 */
h3 {
    border-left: 5px solid #2E86C1;
    padding-left: 10px;
    font-weight: 700 !important;
    margin-top: 1.4rem !important;
}

h2 {
    border-bottom: 2px solid #D6EAF8;
    padding-bottom: 8px;
    font-weight: 800 !important;
}

/* 메트릭 카드 */
.metric-card {
    background: var(--card-bg);
    border: 1px solid var(--card-border);
    border-radius: 14px;
    padding: 14px 16px 12px 16px;
    box-shadow: 0 2px 8px rgba(15,40,70,0.05);
    height: 100%;
}
.metric-label {
    font-size: 0.78rem;
    color: #7B8794;
    font-weight: 600;
    margin-bottom: 4px;
}
.metric-value {
    font-size: 1.32rem;
    font-weight: 800;
    color: #1B2631;
    line-height: 1.3;
}
.metric-sub {
    margin-top: 6px;
}

/* 상태 배지 */
.status-badge {
    display: inline-block;
    padding: 3px 10px;
    border-radius: 999px;
    font-size: 0.76rem;
    font-weight: 700;
    white-space: nowrap;
}
.status-badge.positive { background: var(--positive-bg); color: var(--positive-color); }
.status-badge.negative { background: var(--negative-bg); color: var(--negative-color); }
.status-badge.neutral  { background: var(--neutral-bg); color: var(--neutral-color); }

/* 탭 */
div[data-testid="stTabs"] button[role="tab"] {
    font-weight: 700;
    font-size: 0.95rem;
}
div[data-testid="stTabs"] button[role="tab"][aria-selected="true"] {
    color: #1B4F72;
}

/* 표 / 알림창 라운드 처리 */
div[data-testid="stDataFrame"] {
    border-radius: 12px;
    overflow: hidden;
    border: 1px solid var(--card-border);
}
div[data-testid="stAlert"] {
    border-radius: 10px;
}

/* 사이드바 */
section[data-testid="stSidebar"] {
    border-right: 1px solid #EEF1F4;
}
</style>
""", unsafe_allow_html=True)


BASE_DIR = os.path.dirname(os.path.abspath(__file__))
RECENT_FILE = os.path.join(BASE_DIR, "recent_tickers.json")
MAX_RECENT = 20


# -----------------------------
# 한국 시간 / 기간 계산
# -----------------------------
def get_kst_today():
    return datetime.now(timezone(timedelta(hours=9))).date()


@st.cache_data(ttl=60 * 60)
def get_krx_base_date():
    """주말/공휴일에도 KRX 조회가 되도록 최근 영업일을 찾습니다."""
    if krx_stock is None:
        return get_kst_today().strftime("%Y%m%d")

    today = get_kst_today()

    for i in range(10):
        d = (today - timedelta(days=i)).strftime("%Y%m%d")
        try:
            tickers = krx_stock.get_market_ticker_list(d, market="KOSPI")
            if tickers:
                return d
        except Exception:
            pass

    return today.strftime("%Y%m%d")


def get_period_dates(period: str):
    end_date = get_kst_today()

    days_map = {
        "6mo": 220,
        "1y": 400,
        "2y": 800,
        "5y": 1900
    }

    start_date = end_date - timedelta(days=days_map.get(period, 400))
    return start_date.strftime("%Y%m%d"), end_date.strftime("%Y%m%d")


# -----------------------------
# 종목코드 처리
# -----------------------------
def normalize_ticker(ticker: str):
    return ticker.strip().upper().replace(" ", "")


def is_korean_ticker(ticker: str):
    ticker = normalize_ticker(ticker)

    return get_krx_code(ticker) is not None


def get_krx_code(ticker: str):
    ticker = normalize_ticker(ticker)

    if ticker.endswith(".KS") or ticker.endswith(".KQ"):
        base = ticker.split(".")[0]
    else:
        base = ticker

    if base.isdigit() and len(base) <= 6:
        return base.zfill(6)

    return None


def get_yfinance_candidates(ticker: str):
    ticker = normalize_ticker(ticker)

    if is_korean_ticker(ticker):
        krx_code = get_krx_code(ticker)

        if ticker.endswith(".KS") or ticker.endswith(".KQ"):
            suffix = ticker[-3:]
            other_suffix = ".KQ" if suffix == ".KS" else ".KS"
            return [f"{krx_code}{suffix}", f"{krx_code}{other_suffix}"]

        return [f"{krx_code}.KS", f"{krx_code}.KQ"]

    return [ticker]


# -----------------------------
# 최근 검색 종목 저장 / 불러오기
# -----------------------------
def load_recent_tickers():
    if not os.path.exists(RECENT_FILE):
        return []

    try:
        with open(RECENT_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)

        if isinstance(data, list):
            return data[:MAX_RECENT]

        return []
    except Exception:
        return []


def save_recent_tickers(tickers):
    tickers = tickers[:MAX_RECENT]

    with open(RECENT_FILE, "w", encoding="utf-8") as f:
        json.dump(tickers, f, ensure_ascii=False, indent=2)


def add_recent_ticker(ticker):
    ticker = normalize_ticker(ticker)

    if not ticker:
        return

    recent = load_recent_tickers()

    if ticker in recent:
        recent.remove(ticker)

    recent.insert(0, ticker)
    recent = recent[:MAX_RECENT]

    save_recent_tickers(recent)


def clear_recent_tickers():
    if os.path.exists(RECENT_FILE):
        os.remove(RECENT_FILE)


# -----------------------------
# 데이터 불러오기
# 국내는 네이버 금융 HTTPS 우선, 미국/해외는 Yahoo Finance 사용
# -----------------------------
def load_from_pykrx(ticker: str, period: str):
    if krx_stock is None:
        return pd.DataFrame(), "pykrx 미설치"

    krx_code = get_krx_code(ticker)

    if not krx_code:
        return pd.DataFrame(), "국내 종목 아님"

    start_date, end_date = get_period_dates(period)

    try:
        try:
            df = krx_stock.get_market_ohlcv_by_date(
                start_date,
                end_date,
                krx_code,
                adjusted=True
            )
        except TypeError:
            df = krx_stock.get_market_ohlcv_by_date(
                start_date,
                end_date,
                krx_code
            )

        if df.empty:
            return pd.DataFrame(), "pykrx 데이터 없음"

        df = df.reset_index()

        first_col = df.columns[0]
        df = df.rename(columns={
            first_col: "date",
            "시가": "open",
            "고가": "high",
            "저가": "low",
            "종가": "close",
            "거래량": "volume"
        })

        required_cols = ["date", "open", "high", "low", "close", "volume"]
        missing_cols = [col for col in required_cols if col not in df.columns]

        if missing_cols:
            return pd.DataFrame(), f"pykrx 컬럼 오류: {missing_cols}"

        df = df[required_cols].copy()
        df["date"] = pd.to_datetime(df["date"])

        for col in ["open", "high", "low", "close", "volume"]:
            df[col] = pd.to_numeric(df[col], errors="coerce")

        df = df.dropna()
        df = df.sort_values("date")

        return df, "pykrx"

    except Exception as e:
        return pd.DataFrame(), f"pykrx 오류: {str(e)[:80]}"


@st.cache_data(ttl=60 * 5)
def load_from_yfinance(ticker: str, period: str):
    candidates = get_yfinance_candidates(ticker)

    last_error = ""

    for yf_ticker in candidates:
        try:
            df = yf.download(
                yf_ticker,
                period=period,
                interval="1d",
                auto_adjust=True,
                progress=False,
                threads=False
            )

            if df.empty:
                ticker_obj = yf.Ticker(yf_ticker)
                df = ticker_obj.history(
                    period=period,
                    interval="1d",
                    auto_adjust=True
                )

            if df.empty:
                last_error = "데이터 없음"
                continue

            if isinstance(df.columns, pd.MultiIndex):
                df.columns = df.columns.get_level_values(0)

            df = df.reset_index()

            df = df.rename(columns={
                "Date": "date",
                "Datetime": "date",
                "Open": "open",
                "High": "high",
                "Low": "low",
                "Close": "close",
                "Volume": "volume"
            })

            required_cols = ["date", "open", "high", "low", "close", "volume"]
            missing_cols = [col for col in required_cols if col not in df.columns]

            if missing_cols:
                last_error = f"컬럼 누락: {missing_cols}"
                continue

            df = df[required_cols].copy()
            df["date"] = pd.to_datetime(df["date"], errors="coerce")

            try:
                if df["date"].dt.tz is not None:
                    df["date"] = df["date"].dt.tz_localize(None)
            except Exception:
                pass

            for col in ["open", "high", "low", "close", "volume"]:
                df[col] = pd.to_numeric(df[col], errors="coerce")

            df = df.dropna()
            df = df.sort_values("date")

            if not df.empty:
                return df, f"Yahoo Finance({yf_ticker})"

        except Exception as e:
            last_error = str(e)[:80]

    return pd.DataFrame(), f"Yahoo Finance 실패: {last_error}"


def load_from_naver_chart(ticker: str, period: str):
    """네이버 금융 일봉을 분석기가 사용하는 날짜·OHLCV 형식으로 변환합니다."""
    stock_code = get_krx_code(ticker)
    if stock_code is None:
        return pd.DataFrame(), "네이버 금융: 국내 종목코드 없음"

    start_date, end_date = get_period_dates(period)
    try:
        response = requests.get(
            "https://fchart.stock.naver.com/sise.nhn",
            params={
                "symbol": stock_code,
                "timeframe": "day",
                "count": (pd.Timestamp(end_date) - pd.Timestamp(start_date)).days + 1,
                "requestType": "0",
            },
            timeout=(3, 8),
        )
        response.raise_for_status()
        # 네이버 차트 XML은 EUC-KR이며, ElementTree는 멀티바이트 인코딩을 직접 파싱하지 못합니다.
        xml_text = response.content.decode("euc-kr", errors="replace")
        xml_text = re.sub(r"^\s*<\?xml[^>]*\?>", "", xml_text, count=1)
        root = ElementTree.fromstring(xml_text)
        rows = [item.get("data", "").split("|") for item in root.iter("item")]
        columns = ["date", "open", "high", "low", "close", "volume"]
        df = pd.DataFrame([row for row in rows if len(row) == len(columns)], columns=columns)
        if not df.empty:
            df["date"] = pd.to_datetime(df["date"], format="%Y%m%d", errors="coerce")
            for col in columns[1:]:
                df[col] = pd.to_numeric(df[col], errors="coerce")
            df = df.dropna()
            df = df.loc[df["date"].between(pd.Timestamp(start_date), pd.Timestamp(end_date))]
            df = df.drop_duplicates("date", keep="last").sort_values("date")
            if not df.empty:
                return df.reset_index(drop=True), "네이버 금융"

        return pd.DataFrame(), "네이버 금융: 조회 기간 내 일봉 없음"
    except (requests.RequestException, ElementTree.ParseError, ValueError) as exc:
        return pd.DataFrame(), f"네이버 금융 오류: {str(exc)[:100]}"


@st.cache_data(ttl=60 * 5)
def load_stock_data(ticker: str, period: str):
    ticker = normalize_ticker(ticker)

    if is_korean_ticker(ticker):
        naver_df, naver_source = load_from_naver_chart(ticker, period)
        if not naver_df.empty:
            return naver_df, naver_source

        df, source = load_from_pykrx(ticker, period)

        if not df.empty:
            return df, source

        yf_df, yf_source = load_from_yfinance(ticker, period)

        if not yf_df.empty:
            return yf_df, yf_source

        return pd.DataFrame(), f"국내 데이터 실패: {naver_source} / {source} / {yf_source}"

    df, source = load_from_yfinance(ticker, period)

    if not df.empty:
        return df, source

    return pd.DataFrame(), source


# -----------------------------
# 보조지표 계산
# -----------------------------
def add_indicators(df: pd.DataFrame):
    df = df.copy()

    # 이동평균선
    for ma in [5, 20, 60, 120]:
        df[f"ma{ma}"] = df["close"].rolling(ma).mean()

    # MACD
    ema12 = df["close"].ewm(span=12, adjust=False).mean()
    ema26 = df["close"].ewm(span=26, adjust=False).mean()
    df["macd"] = ema12 - ema26
    df["macd_signal"] = df["macd"].ewm(span=9, adjust=False).mean()
    df["macd_hist"] = df["macd"] - df["macd_signal"]

    # RSI 14
    delta = df["close"].diff()
    gain = delta.where(delta > 0, 0).rolling(14).mean()
    loss = -delta.where(delta < 0, 0).rolling(14).mean()
    rs = gain / loss
    df["rsi"] = 100 - (100 / (1 + rs))

    # 볼린저밴드 20
    df["bb_mid"] = df["close"].rolling(20).mean()
    df["bb_std"] = df["close"].rolling(20).std()
    df["bb_upper"] = df["bb_mid"] + df["bb_std"] * 2
    df["bb_lower"] = df["bb_mid"] - df["bb_std"] * 2
    df["bb_width"] = (df["bb_upper"] - df["bb_lower"]) / df["bb_mid"] * 100

    # 거래량 평균
    df["volume_ma20"] = df["volume"].rolling(20).mean()

    # OBV (On-Balance Volume)
    # 종가 상승일 거래량은 더하고, 하락일 거래량은 빼서 누적 수급 흐름을 봅니다.
    price_direction = np.sign(df["close"].diff()).fillna(0)
    df["obv"] = (price_direction * df["volume"].fillna(0)).cumsum()
    df["obv_ma20"] = df["obv"].rolling(20).mean()

    # CMF 20 (Chaikin Money Flow)
    # 고가·저가 범위 안에서 종가 위치와 거래량을 결합해 자금 유입/유출을 계산합니다.
    high_low_range = (df["high"] - df["low"]).replace(0, np.nan)
    money_flow_multiplier = (
        ((df["close"] - df["low"]) - (df["high"] - df["close"]))
        / high_low_range
    ).fillna(0)
    money_flow_volume = money_flow_multiplier * df["volume"].fillna(0)
    volume_sum_20 = df["volume"].rolling(20).sum().replace(0, np.nan)
    df["cmf"] = money_flow_volume.rolling(20).sum() / volume_sum_20

    # ADX 14
    adx_period = 14

    high = df["high"]
    low = df["low"]
    close = df["close"]
    prev_close = close.shift(1)

    tr1 = high - low
    tr2 = (high - prev_close).abs()
    tr3 = (low - prev_close).abs()

    true_range = pd.concat([tr1, tr2, tr3], axis=1).max(axis=1)

    up_move = high.diff()
    down_move = -low.diff()

    plus_dm = np.where(
        (up_move > down_move) & (up_move > 0),
        up_move,
        0
    )

    minus_dm = np.where(
        (down_move > up_move) & (down_move > 0),
        down_move,
        0
    )

    plus_dm = pd.Series(plus_dm, index=df.index)
    minus_dm = pd.Series(minus_dm, index=df.index)

    atr = true_range.ewm(alpha=1 / adx_period, adjust=False).mean()
    plus_dm_smooth = plus_dm.ewm(alpha=1 / adx_period, adjust=False).mean()
    minus_dm_smooth = minus_dm.ewm(alpha=1 / adx_period, adjust=False).mean()

    df["adx_pdi"] = 100 * (plus_dm_smooth / atr)
    df["adx_mdi"] = 100 * (minus_dm_smooth / atr)

    dx = 100 * (df["adx_pdi"] - df["adx_mdi"]).abs() / (df["adx_pdi"] + df["adx_mdi"])
    df["adx"] = dx.ewm(alpha=1 / adx_period, adjust=False).mean()

    df[["adx", "adx_pdi", "adx_mdi", "obv", "obv_ma20", "cmf"]] = df[[
        "adx", "adx_pdi", "adx_mdi", "obv", "obv_ma20", "cmf"
    ]].replace([np.inf, -np.inf], np.nan)

    return df


# -----------------------------
# 크로스 / 상태 계산
# -----------------------------
def is_golden_cross(short_now, short_prev, long_now, long_prev):
    return short_prev <= long_prev and short_now > long_now


def is_death_cross(short_now, short_prev, long_now, long_prev):
    return short_prev >= long_prev and short_now < long_now


def get_cross_status(df, short_col, long_col):
    if len(df) < 2:
        return "-"

    latest = df.iloc[-1]
    prev = df.iloc[-2]

    if pd.isna(latest[short_col]) or pd.isna(latest[long_col]):
        return "-"

    if pd.isna(prev[short_col]) or pd.isna(prev[long_col]):
        return "-"

    if is_golden_cross(
        latest[short_col],
        prev[short_col],
        latest[long_col],
        prev[long_col]
    ):
        return "골든크로스"

    if is_death_cross(
        latest[short_col],
        prev[short_col],
        latest[long_col],
        prev[long_col]
    ):
        return "데드크로스"

    if latest[short_col] > latest[long_col]:
        return "상방 유지"

    if latest[short_col] < latest[long_col]:
        return "하방 유지"

    return "동일"


def get_macd_status(df):
    if len(df) < 2:
        return "-"

    latest = df.iloc[-1]
    prev = df.iloc[-2]

    if pd.isna(latest["macd"]) or pd.isna(latest["macd_signal"]):
        return "-"

    if is_golden_cross(
        latest["macd"],
        prev["macd"],
        latest["macd_signal"],
        prev["macd_signal"]
    ):
        return "골든크로스"

    if is_death_cross(
        latest["macd"],
        prev["macd"],
        latest["macd_signal"],
        prev["macd_signal"]
    ):
        return "데드크로스"

    if latest["macd"] > latest["macd_signal"]:
        return "상승 우위"

    return "하락 우위"


def get_di_status(df):
    if len(df) < 2:
        return "-"

    latest = df.iloc[-1]
    prev = df.iloc[-2]

    if pd.isna(latest["adx_pdi"]) or pd.isna(latest["adx_mdi"]):
        return "-"

    if pd.isna(prev["adx_pdi"]) or pd.isna(prev["adx_mdi"]):
        return "-"

    if is_golden_cross(
        latest["adx_pdi"],
        prev["adx_pdi"],
        latest["adx_mdi"],
        prev["adx_mdi"]
    ):
        return "+DI 골든크로스"

    if is_death_cross(
        latest["adx_pdi"],
        prev["adx_pdi"],
        latest["adx_mdi"],
        prev["adx_mdi"]
    ):
        return "-DI 우위 전환"

    if latest["adx_pdi"] > latest["adx_mdi"]:
        return "+DI 우위"

    if latest["adx_pdi"] < latest["adx_mdi"]:
        return "-DI 우위"

    return "동일"


def get_adx_status(adx):
    if pd.isna(adx):
        return "-"

    if adx >= 40:
        return "매우 강한 추세"
    elif adx >= 25:
        return "강한 추세"
    elif adx >= 20:
        return "추세 형성"
    else:
        return "약한 추세"


def get_ma_array_status(latest):
    if all(pd.notna(latest[f"ma{x}"]) for x in [5, 20, 60, 120]):
        if latest["ma5"] > latest["ma20"] > latest["ma60"] > latest["ma120"]:
            return "정배열"
        elif latest["ma5"] < latest["ma20"] < latest["ma60"] < latest["ma120"]:
            return "역배열"
        else:
            return "혼조"

    return "-"


def get_rsi_status(rsi):
    if pd.isna(rsi):
        return "-"

    if rsi >= 70:
        return "과매수"
    elif rsi <= 30:
        return "과매도"
    elif 40 <= rsi <= 60:
        return "중립"
    elif rsi > 60:
        return "상승 강세"
    else:
        return "약세"


def get_volume_status(latest):
    if pd.isna(latest["volume_ma20"]):
        return "-"

    if latest["volume"] > latest["volume_ma20"] * 2:
        return "거래량 급증"
    elif latest["volume"] > latest["volume_ma20"] * 1.5:
        return "거래량 증가"
    elif latest["volume"] < latest["volume_ma20"] * 0.5:
        return "거래량 감소"
    else:
        return "보통"


def get_obv_status(df):
    """OBV와 OBV 20일 이동평균의 관계 및 최근 교차 상태를 반환합니다."""
    if len(df) < 2 or "obv" not in df.columns or "obv_ma20" not in df.columns:
        return "-"

    latest = df.iloc[-1]
    prev = df.iloc[-2]

    if any(pd.isna(v) for v in [latest["obv"], latest["obv_ma20"], prev["obv"], prev["obv_ma20"]]):
        return "-"

    if is_golden_cross(latest["obv"], prev["obv"], latest["obv_ma20"], prev["obv_ma20"]):
        return "OBV 골든크로스"

    if is_death_cross(latest["obv"], prev["obv"], latest["obv_ma20"], prev["obv_ma20"]):
        return "OBV 데드크로스"

    if latest["obv"] > latest["obv_ma20"]:
        return "매집 우위"

    if latest["obv"] < latest["obv_ma20"]:
        return "분산 우위"

    return "중립"


def get_cmf_status(cmf):
    """CMF 값으로 자금 유입·유출 강도를 구분합니다."""
    if pd.isna(cmf):
        return "-"

    if cmf >= 0.10:
        return "강한 자금 유입"
    if cmf > 0:
        return "자금 유입"
    if cmf <= -0.10:
        return "강한 자금 유출"
    if cmf < 0:
        return "자금 유출"
    return "중립"


def get_price_vs_ma(latest, ma_col):
    if pd.isna(latest[ma_col]):
        return "-"

    if latest["close"] > latest[ma_col]:
        return "위"
    elif latest["close"] < latest[ma_col]:
        return "아래"
    else:
        return "동일"


# -----------------------------
# 상방(저항) / 하방(지지) 레벨 탐지
# -----------------------------
SUPPORT_LINE_COLOR = "#2E86C1"     # 진한 파랑 (지지선)
RESISTANCE_LINE_COLOR = "#C0392B"  # 진한 빨강 (저항선)


def find_support_resistance(df: pd.DataFrame, lookback: int = 120, window: int = 5,
                             tolerance_pct: float = 1.5, max_levels: int = 3):
    """
    최근 lookback일 데이터에서 스윙 고점/저점(주변 window일보다 더 높거나 낮은 지점)을 찾고,
    가까운 가격대끼리 묶어(클러스터링) 터치 횟수가 많은 순으로 상위 레벨을 반환합니다.
    반환값: (지지선 리스트(낮은 가격순), 저항선 리스트(높은 가격순))
    """
    data = df.tail(lookback).reset_index(drop=True)
    n = len(data)

    if n < window * 2 + 1:
        return [], []

    swing_highs = []
    swing_lows = []

    for i in range(window, n - window):
        local_high = data["high"].iloc[i - window:i + window + 1]
        local_low = data["low"].iloc[i - window:i + window + 1]

        if data["high"].iloc[i] == local_high.max():
            swing_highs.append(float(data["high"].iloc[i]))

        if data["low"].iloc[i] == local_low.min():
            swing_lows.append(float(data["low"].iloc[i]))

    def cluster_levels(levels):
        if not levels:
            return []

        levels = sorted(levels)
        clusters = [[levels[0]]]

        for lvl in levels[1:]:
            if abs(lvl - clusters[-1][-1]) / clusters[-1][-1] * 100 <= tolerance_pct:
                clusters[-1].append(lvl)
            else:
                clusters.append([lvl])

        return [(float(np.mean(c)), len(c)) for c in clusters]

    resistance_clusters = cluster_levels(swing_highs)
    support_clusters = cluster_levels(swing_lows)

    top_resistance = sorted(resistance_clusters, key=lambda x: -x[1])[:max_levels]
    top_support = sorted(support_clusters, key=lambda x: -x[1])[:max_levels]

    resistance_levels = sorted([lvl for lvl, _ in top_resistance], reverse=True)
    support_levels = sorted([lvl for lvl, _ in top_support])

    return support_levels, resistance_levels


def get_support_resistance_status(latest_close: float, support_levels, resistance_levels,
                                   proximity_pct: float = 2.0):
    """
    현재 종가 기준으로 가장 가까운 지지선/저항선을 찾고,
    근접 여부에 따라 '상방 저항선 근접' / '하방 지지선 근접' / '중립 구간' 상태를 반환합니다.
    """
    nearest_resistance = None
    for r in resistance_levels:
        if r >= latest_close and (nearest_resistance is None or r < nearest_resistance):
            nearest_resistance = r

    nearest_support = None
    for s in support_levels:
        if s <= latest_close and (nearest_support is None or s > nearest_support):
            nearest_support = s

    status = "중립 구간"

    if nearest_resistance is not None:
        dist_pct = (nearest_resistance - latest_close) / latest_close * 100
        if dist_pct <= proximity_pct:
            status = "상방 저항선 근접"

    if nearest_support is not None:
        dist_pct = (latest_close - nearest_support) / latest_close * 100
        if dist_pct <= proximity_pct:
            status = "하방 지지선 근접"

    return status, nearest_support, nearest_resistance


# -----------------------------
# 볼린저밴드 폭(변동성) 상태 판단
# -----------------------------
def get_bb_width_status(df: pd.DataFrame, lookback: int = 120):
    """
    최근 lookback일 동안의 밴드 폭 분포(20·80 백분위)와 비교해
    현재 밴드 폭이 수축(스퀴즈)/확장/보통 구간인지 판단합니다.
    """
    if "bb_width" not in df.columns or pd.isna(df["bb_width"].iloc[-1]):
        return "-", None, None

    recent = df["bb_width"].tail(lookback).dropna()

    if recent.empty:
        return "-", None, None

    current = df["bb_width"].iloc[-1]
    low_ref = recent.quantile(0.2)
    high_ref = recent.quantile(0.8)

    if current <= low_ref:
        status = "밴드 수축(스퀴즈)"
    elif current >= high_ref:
        status = "밴드 확장"
    else:
        status = "보통"

    return status, low_ref, high_ref


# -----------------------------
# 색상 강조 스타일링 (긍정 = 옅은 파랑 / 부정 = 옅은 빨강)
# -----------------------------
POSITIVE_BG = "#D6EAF8"   # 옅은 파랑
NEGATIVE_BG = "#FADBD8"   # 옅은 빨강

POSITIVE_VALUES = {
    "골든크로스", "상방 유지", "정배열", "위", "긍정",
    "+DI 골든크로스", "+DI 우위", "상승 우위", "상승 강세",
    "과매도", "강함", "관심", "거래량 급증",
    "OBV 골든크로스", "매집 우위", "강한 자금 유입", "자금 유입",
    "하방 지지선 근접", "밴드 수축(스퀴즈)"
}

NEGATIVE_VALUES = {
    "데드크로스", "하방 유지", "역배열", "아래", "주의",
    "-DI 우위 전환", "-DI 우위", "하락 우위", "약세",
    "과매수", "OBV 데드크로스", "분산 우위", "강한 자금 유출", "자금 유출",
    "상방 저항선 근접", "밴드 확장"
}


# -----------------------------
# 카드형 메트릭 / 배지 렌더링 헬퍼
# -----------------------------
def badge_type_for(value):
    if value in POSITIVE_VALUES:
        return "positive"
    if value in NEGATIVE_VALUES:
        return "negative"
    return "neutral"


_BADGE_COLOR_MAP = {
    "positive": "var(--positive-color)",
    "negative": "var(--negative-color)",
    "neutral": "var(--neutral-color)"
}


def metric_card_html(label, value, badge=None, badge_type=None, color_value=False):
    badge_html = ""
    value_style = ""

    if color_value:
        bt = badge_type or badge_type_for(value)
        value_style = f' style="color:{_BADGE_COLOR_MAP[bt]};"'
    elif badge:
        bt = badge_type or badge_type_for(badge)
        badge_html = f'<div class="metric-sub"><span class="status-badge {bt}">{badge}</span></div>'

    return f"""<div class="metric-card">
<div class="metric-label">{label}</div>
<div class="metric-value"{value_style}>{value}</div>
{badge_html}
</div>"""


def render_metric_row(cards_html):
    cols = st.columns(len(cards_html))

    for col, html in zip(cols, cards_html):
        with col:
            st.markdown(html, unsafe_allow_html=True)


def apply_chart_theme(fig, height=None):
    """모든 plotly 차트에 통일된 폰트·배경·그리드 스타일을 적용합니다."""
    fig.update_layout(
        font=dict(family="Noto Sans KR, sans-serif", size=12, color="#2C3E50"),
        plot_bgcolor="rgba(0,0,0,0)",
        paper_bgcolor="rgba(0,0,0,0)",
        legend=dict(orientation="h", yanchor="bottom", y=1.02, xanchor="left", x=0),
        margin=dict(l=10, r=10, t=70, b=10),
        hovermode="x unified",
        title_font=dict(size=15, color="#1B2631")
    )
    fig.update_xaxes(showgrid=True, gridcolor="rgba(0,0,0,0.06)", zeroline=False)
    fig.update_yaxes(showgrid=True, gridcolor="rgba(0,0,0,0.06)", zeroline=False)

    if height:
        fig.update_layout(height=height)

    return fig


def _apply_subset(styler, func, subset):
    """pandas 버전에 따라 Styler.map / Styler.applymap 중 사용 가능한 것을 적용"""
    try:
        return styler.map(func, subset=subset)
    except AttributeError:
        return styler.applymap(func, subset=subset)


def _color_status_cell(val):
    if val in POSITIVE_VALUES:
        return f"background-color: {POSITIVE_BG}"
    if val in NEGATIVE_VALUES:
        return f"background-color: {NEGATIVE_BG}"
    return ""


def _color_score_status(val):
    if val == "긍정":
        return f"background-color: {POSITIVE_BG}"
    if val == "주의":
        return f"background-color: {NEGATIVE_BG}"
    return ""


def _color_change_rate(val):
    try:
        num = float(str(val).replace("%", "").replace(",", ""))
    except (TypeError, ValueError):
        return ""

    if num > 0:
        return f"background-color: {POSITIVE_BG}"
    if num < 0:
        return f"background-color: {NEGATIVE_BG}"
    return ""


def style_summary_table(df: pd.DataFrame):
    """최근 검색 요약표용 스타일링 (긍정/부정 컬럼 색상 강조)"""
    status_cols = [c for c in [
        "MACD", "이평배열", "5/20", "20/60", "60/120",
        "종가/20일선", "종가/120일선", "RSI상태", "DI방향",
        "OBV상태", "CMF상태"
    ] if c in df.columns]

    styler = df.style

    if status_cols:
        styler = _apply_subset(styler, _color_status_cell, status_cols)

    if "상태" in df.columns:
        styler = _apply_subset(styler, _color_score_status, ["상태"])

    if "등락률" in df.columns:
        styler = _apply_subset(styler, _color_change_rate, ["등락률"])

    return styler


def style_signal_table(df: pd.DataFrame):
    """최근 신호 분석표(강도 컬럼)용 스타일링"""
    if df.empty or "강도" not in df.columns:
        return df

    return _apply_subset(df.style, _color_status_cell, ["강도"])


def style_cross_table(df: pd.DataFrame):
    """크로스 이력표(신호 컬럼)용 스타일링"""
    if df.empty or "신호" not in df.columns:
        return df

    return _apply_subset(df.style, _color_status_cell, ["신호"])


# -----------------------------
# 최근 신호 분석
# -----------------------------
def analyze_latest_signal(df: pd.DataFrame):
    latest = df.iloc[-1]
    prev = df.iloc[-2]

    signals = []

    # MACD
    if is_golden_cross(
        latest["macd"],
        prev["macd"],
        latest["macd_signal"],
        prev["macd_signal"]
    ):
        signals.append({
            "구분": "MACD",
            "신호": "골든크로스",
            "해석": "MACD선이 시그널선을 상향 돌파했습니다. 단기 상승 모멘텀이 생긴 신호입니다.",
            "강도": "강함"
        })

    if is_death_cross(
        latest["macd"],
        prev["macd"],
        latest["macd_signal"],
        prev["macd_signal"]
    ):
        signals.append({
            "구분": "MACD",
            "신호": "데드크로스",
            "해석": "MACD선이 시그널선을 하향 이탈했습니다. 단기 조정 가능성을 볼 수 있습니다.",
            "강도": "주의"
        })

    # ADX DI
    if pd.notna(latest["adx_pdi"]) and pd.notna(latest["adx_mdi"]):
        if is_golden_cross(
            latest["adx_pdi"],
            prev["adx_pdi"],
            latest["adx_mdi"],
            prev["adx_mdi"]
        ):
            signals.append({
                "구분": "ADX DI",
                "신호": "+DI 골든크로스",
                "해석": "+DI가 -DI를 상향 돌파했습니다. 상승 방향성이 강해지는 신호입니다.",
                "강도": "긍정"
            })

        if is_death_cross(
            latest["adx_pdi"],
            prev["adx_pdi"],
            latest["adx_mdi"],
            prev["adx_mdi"]
        ):
            signals.append({
                "구분": "ADX DI",
                "신호": "-DI 우위 전환",
                "해석": "+DI가 -DI 아래로 내려갔습니다. 하락 방향성이 강해지는 신호입니다.",
                "강도": "주의"
            })

    # ADX 추세 강도
    if pd.notna(latest["adx"]):
        if latest["adx"] >= 40:
            signals.append({
                "구분": "ADX",
                "신호": "매우 강한 추세",
                "해석": f"ADX가 {latest['adx']:.1f}입니다. 방향과 관계없이 추세 강도가 매우 강한 구간입니다.",
                "강도": "강함"
            })
        elif latest["adx"] >= 25:
            signals.append({
                "구분": "ADX",
                "신호": "강한 추세",
                "해석": f"ADX가 {latest['adx']:.1f}입니다. 추세가 강하게 형성된 구간입니다.",
                "강도": "관심"
            })

    # 이동평균선
    ma_pairs = [
        (5, 20),
        (5, 60),
        (5, 120),
        (20, 60),
        (20, 120),
        (60, 120)
    ]

    for short, long in ma_pairs:
        short_col = f"ma{short}"
        long_col = f"ma{long}"

        if pd.notna(latest[short_col]) and pd.notna(latest[long_col]):
            if is_golden_cross(
                latest[short_col],
                prev[short_col],
                latest[long_col],
                prev[long_col]
            ):
                signals.append({
                    "구분": f"{short}일선 / {long}일선",
                    "신호": "골든크로스",
                    "해석": f"{short}일 이동평균선이 {long}일 이동평균선을 상향 돌파했습니다.",
                    "강도": "긍정"
                })

            if is_death_cross(
                latest[short_col],
                prev[short_col],
                latest[long_col],
                prev[long_col]
            ):
                signals.append({
                    "구분": f"{short}일선 / {long}일선",
                    "신호": "데드크로스",
                    "해석": f"{short}일 이동평균선이 {long}일 이동평균선을 하향 이탈했습니다.",
                    "강도": "주의"
                })

    # 이평선 배열
    if all(pd.notna(latest[f"ma{x}"]) for x in [5, 20, 60, 120]):
        if latest["ma5"] > latest["ma20"] > latest["ma60"] > latest["ma120"]:
            signals.append({
                "구분": "이동평균선 배열",
                "신호": "정배열",
                "해석": "5일선 > 20일선 > 60일선 > 120일선 구조입니다. 상승 추세가 비교적 강한 상태입니다.",
                "강도": "강함"
            })
        elif latest["ma5"] < latest["ma20"] < latest["ma60"] < latest["ma120"]:
            signals.append({
                "구분": "이동평균선 배열",
                "신호": "역배열",
                "해석": "5일선 < 20일선 < 60일선 < 120일선 구조입니다. 하락 추세가 이어지는 상태입니다.",
                "강도": "주의"
            })

    # RSI
    if pd.notna(latest["rsi"]):
        if latest["rsi"] >= 70:
            signals.append({
                "구분": "RSI",
                "신호": "과매수",
                "해석": f"RSI가 {latest['rsi']:.1f}입니다. 단기 과열 가능성이 있습니다.",
                "강도": "주의"
            })
        elif latest["rsi"] <= 30:
            signals.append({
                "구분": "RSI",
                "신호": "과매도",
                "해석": f"RSI가 {latest['rsi']:.1f}입니다. 단기 반등 가능성을 볼 수 있습니다.",
                "강도": "관심"
            })

    # 볼린저밴드
    if pd.notna(latest["bb_upper"]) and pd.notna(latest["bb_lower"]):
        if latest["close"] > latest["bb_upper"]:
            signals.append({
                "구분": "볼린저밴드",
                "신호": "상단 돌파",
                "해석": "종가가 볼린저밴드 상단을 돌파했습니다. 강한 상승 또는 단기 과열 신호입니다.",
                "강도": "주의"
            })
        elif latest["close"] < latest["bb_lower"]:
            signals.append({
                "구분": "볼린저밴드",
                "신호": "하단 이탈",
                "해석": "종가가 볼린저밴드 하단을 이탈했습니다. 과매도 또는 추가 하락 가능성을 함께 봐야 합니다.",
                "강도": "주의"
            })

    # 거래량
    if pd.notna(latest["volume_ma20"]):
        if latest["volume"] > latest["volume_ma20"] * 2:
            signals.append({
                "구분": "거래량",
                "신호": "거래량 급증",
                "해석": "오늘 거래량이 20일 평균 거래량의 2배 이상입니다. 수급 변화가 발생했을 가능성이 있습니다.",
                "강도": "관심"
            })

    # OBV / OBV 20일선 교차
    if all(pd.notna(v) for v in [latest["obv"], latest["obv_ma20"], prev["obv"], prev["obv_ma20"]]):
        if is_golden_cross(latest["obv"], prev["obv"], latest["obv_ma20"], prev["obv_ma20"]):
            signals.append({
                "구분": "OBV",
                "신호": "OBV 골든크로스",
                "해석": "OBV가 20일 이동평균선을 상향 돌파했습니다. 거래량 기반 매집 흐름이 강화되는 신호입니다.",
                "강도": "긍정"
            })
        elif is_death_cross(latest["obv"], prev["obv"], latest["obv_ma20"], prev["obv_ma20"]):
            signals.append({
                "구분": "OBV",
                "신호": "OBV 데드크로스",
                "해석": "OBV가 20일 이동평균선을 하향 이탈했습니다. 거래량 기반 분산 흐름에 주의할 구간입니다.",
                "강도": "주의"
            })

    # CMF 0선 교차
    if pd.notna(latest["cmf"]) and pd.notna(prev["cmf"]):
        if prev["cmf"] <= 0 < latest["cmf"]:
            signals.append({
                "구분": "CMF",
                "신호": "자금 유입 전환",
                "해석": f"CMF가 0선을 상향 돌파해 {latest['cmf']:.3f}입니다. 매수 자금 유입이 우세해지는 신호입니다.",
                "강도": "긍정"
            })
        elif prev["cmf"] >= 0 > latest["cmf"]:
            signals.append({
                "구분": "CMF",
                "신호": "자금 유출 전환",
                "해석": f"CMF가 0선을 하향 이탈해 {latest['cmf']:.3f}입니다. 매도 자금 유출이 우세해지는 신호입니다.",
                "강도": "주의"
            })

    return pd.DataFrame(signals)


# -----------------------------
# 최근 N일 크로스 이력
# -----------------------------
def find_recent_crosses(df: pd.DataFrame, lookback: int = 60):
    rows = []

    ma_pairs = [
        (5, 20),
        (5, 60),
        (5, 120),
        (20, 60),
        (20, 120),
        (60, 120)
    ]

    recent_df = df.tail(lookback).copy()

    for i in range(1, len(recent_df)):
        today = recent_df.iloc[i]
        yesterday = recent_df.iloc[i - 1]

        # MACD
        if is_golden_cross(
            today["macd"],
            yesterday["macd"],
            today["macd_signal"],
            yesterday["macd_signal"]
        ):
            rows.append({
                "날짜": today["date"].strftime("%Y-%m-%d"),
                "지표": "MACD",
                "신호": "골든크로스",
                "종가": round(today["close"], 2)
            })

        if is_death_cross(
            today["macd"],
            yesterday["macd"],
            today["macd_signal"],
            yesterday["macd_signal"]
        ):
            rows.append({
                "날짜": today["date"].strftime("%Y-%m-%d"),
                "지표": "MACD",
                "신호": "데드크로스",
                "종가": round(today["close"], 2)
            })

        # ADX DI
        if pd.notna(today["adx_pdi"]) and pd.notna(today["adx_mdi"]):
            if is_golden_cross(
                today["adx_pdi"],
                yesterday["adx_pdi"],
                today["adx_mdi"],
                yesterday["adx_mdi"]
            ):
                rows.append({
                    "날짜": today["date"].strftime("%Y-%m-%d"),
                    "지표": "ADX +DI/-DI",
                    "신호": "+DI 골든크로스",
                    "종가": round(today["close"], 2)
                })

            if is_death_cross(
                today["adx_pdi"],
                yesterday["adx_pdi"],
                today["adx_mdi"],
                yesterday["adx_mdi"]
            ):
                rows.append({
                    "날짜": today["date"].strftime("%Y-%m-%d"),
                    "지표": "ADX +DI/-DI",
                    "신호": "-DI 우위 전환",
                    "종가": round(today["close"], 2)
                })

        # 이동평균선
        for short, long in ma_pairs:
            short_col = f"ma{short}"
            long_col = f"ma{long}"

            if pd.notna(today[short_col]) and pd.notna(today[long_col]):
                if is_golden_cross(
                    today[short_col],
                    yesterday[short_col],
                    today[long_col],
                    yesterday[long_col]
                ):
                    rows.append({
                        "날짜": today["date"].strftime("%Y-%m-%d"),
                        "지표": f"{short}일선/{long}일선",
                        "신호": "골든크로스",
                        "종가": round(today["close"], 2)
                    })

                if is_death_cross(
                    today[short_col],
                    yesterday[short_col],
                    today[long_col],
                    yesterday[long_col]
                ):
                    rows.append({
                        "날짜": today["date"].strftime("%Y-%m-%d"),
                        "지표": f"{short}일선/{long}일선",
                        "신호": "데드크로스",
                        "종가": round(today["close"], 2)
                    })

    if not rows:
        return pd.DataFrame()

    return pd.DataFrame(rows).sort_values("날짜", ascending=False)


# -----------------------------
# 점수화
# -----------------------------
def calculate_score(df: pd.DataFrame):
    latest = df.iloc[-1]
    score = 50
    reasons = []

    if latest["macd"] > latest["macd_signal"]:
        score += 10
        reasons.append("MACD가 시그널선 위에 있어 상승 모멘텀이 우세합니다.")
    else:
        score -= 10
        reasons.append("MACD가 시그널선 아래에 있어 단기 모멘텀이 약합니다.")

    if pd.notna(latest["ma20"]):
        if latest["close"] > latest["ma20"]:
            score += 10
            reasons.append("종가가 20일선 위에 있습니다.")
        else:
            score -= 10
            reasons.append("종가가 20일선 아래에 있습니다.")

    if pd.notna(latest["ma120"]):
        if latest["close"] > latest["ma120"]:
            score += 10
            reasons.append("종가가 120일선 위에 있어 중장기 흐름이 양호합니다.")
        else:
            score -= 10
            reasons.append("종가가 120일선 아래에 있어 중장기 흐름은 아직 약합니다.")

    if all(pd.notna(latest[f"ma{x}"]) for x in [5, 20, 60, 120]):
        if latest["ma5"] > latest["ma20"] > latest["ma60"] > latest["ma120"]:
            score += 15
            reasons.append("5·20·60·120일선이 정배열입니다.")
        elif latest["ma5"] < latest["ma20"] < latest["ma60"] < latest["ma120"]:
            score -= 15
            reasons.append("5·20·60·120일선이 역배열입니다.")

    if pd.notna(latest["rsi"]):
        if 40 <= latest["rsi"] <= 60:
            score += 5
            reasons.append("RSI가 중립 구간입니다.")
        elif latest["rsi"] > 70:
            score -= 5
            reasons.append("RSI가 과매수 구간입니다.")
        elif latest["rsi"] < 30:
            score += 5
            reasons.append("RSI가 과매도 구간입니다.")

    if pd.notna(latest["adx"]):
        if latest["adx"] >= 25:
            score += 5
            reasons.append("ADX가 25 이상으로 추세 강도가 강한 구간입니다.")
        elif latest["adx"] < 20:
            score -= 5
            reasons.append("ADX가 20 미만으로 추세 강도가 약한 구간입니다.")

    if pd.notna(latest["adx_pdi"]) and pd.notna(latest["adx_mdi"]):
        if latest["adx_pdi"] > latest["adx_mdi"]:
            score += 5
            reasons.append("+DI가 -DI보다 높아 상승 방향성이 우세합니다.")
        else:
            score -= 5
            reasons.append("-DI가 +DI보다 높아 하락 방향성이 우세합니다.")

    score = max(0, min(100, score))
    return score, reasons


def get_score_status(score):
    if score >= 70:
        return "긍정"
    elif score >= 45:
        return "중립"
    else:
        return "주의"


# -----------------------------
# 최근 검색 20개 요약표 생성
# -----------------------------
def make_summary_row(ticker):
    try:
        df, source = load_stock_data(ticker, "1y")

        if df.empty:
            return {
                "종목명": get_display_name(ticker),
                "종목코드": ticker,
                "상태": "데이터 없음",
                "소스": source
            }

        df = add_indicators(df)

        if len(df) < 2:
            return {
                "종목명": get_display_name(ticker),
                "종목코드": ticker,
                "상태": "데이터 부족",
                "소스": source
            }

        latest = df.iloc[-1]
        prev = df.iloc[-2]

        latest_date = pd.to_datetime(latest["date"]).date()
        close = latest["close"]
        prev_close = prev["close"]

        change_rate = ((close - prev_close) / prev_close) * 100 if prev_close != 0 else np.nan

        score, _ = calculate_score(df)

        return {
            "종목명": get_display_name(ticker),
            "종목코드": ticker,
            "기준일": str(latest_date),
            "소스": source,
            "종가": f"{close:,.2f}" if not is_korean_ticker(ticker) else f"{close:,.0f}",
            "등락률": f"{change_rate:.2f}%",
            "점수": score,
            "상태": get_score_status(score),
            "MACD": get_macd_status(df),
            "이평배열": get_ma_array_status(latest),
            "5/20": get_cross_status(df, "ma5", "ma20"),
            "20/60": get_cross_status(df, "ma20", "ma60"),
            "60/120": get_cross_status(df, "ma60", "ma120"),
            "종가/20일선": get_price_vs_ma(latest, "ma20"),
            "종가/120일선": get_price_vs_ma(latest, "ma120"),
            "RSI": f"{latest['rsi']:.1f}" if pd.notna(latest["rsi"]) else "-",
            "RSI상태": get_rsi_status(latest["rsi"]),
            "ADX": f"{latest['adx']:.1f}" if pd.notna(latest["adx"]) else "-",
            "+DI": f"{latest['adx_pdi']:.1f}" if pd.notna(latest["adx_pdi"]) else "-",
            "-DI": f"{latest['adx_mdi']:.1f}" if pd.notna(latest["adx_mdi"]) else "-",
            "ADX상태": get_adx_status(latest["adx"]),
            "DI방향": get_di_status(df),
            "OBV상태": get_obv_status(df),
            "CMF": f"{latest['cmf']:.3f}" if pd.notna(latest["cmf"]) else "-",
            "CMF상태": get_cmf_status(latest["cmf"]),
            "거래량": get_volume_status(latest)
        }

    except Exception as e:
        return {
            "종목명": get_display_name(ticker),
            "종목코드": ticker,
            "상태": f"오류: {str(e)[:50]}"
        }


def build_recent_summary(tickers):
    rows = []

    for ticker in tickers:
        rows.append(make_summary_row(ticker))

    return pd.DataFrame(rows)


# -----------------------------
# 전체 종목 스크리닝 - 대상 종목 리스트 조회
# -----------------------------
@st.cache_data(ttl=60 * 60 * 6)
def get_naver_market_ticker_rows(market: str = "KOSPI"):
    """pykrx가 막히거나 실패할 때 사용하는 국내 종목 리스트 fallback입니다.
    네이버 시가총액 페이지에서 종목코드와 종목명을 함께 가져옵니다.
    """
    sosok_map = {"KOSPI": "0", "KOSDAQ": "1"}
    sosok = sosok_map.get(market)
    if sosok is None:
        return []

    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/124.0.0.0 Safari/537.36"
        )
    }

    rows = []
    seen = set()

    # page 수는 시장별로 바뀌므로 넉넉히 돌리되, 새 코드가 없는 페이지가 나오면 중단합니다.
    for page in range(1, 120):
        try:
            url = f"https://finance.naver.com/sise/sise_market_sum.naver?sosok={sosok}&page={page}"
            resp = requests.get(url, timeout=10, headers=headers)
            resp.raise_for_status()
            if resp.encoding is None or resp.encoding.lower() == "iso-8859-1":
                resp.encoding = "cp949"

            matches = re.findall(
                r'<a[^>]+href="/item/main\.naver\?code=(\d{6})"[^>]*>(.*?)</a>',
                resp.text,
                flags=re.S,
            )

            new_count = 0
            for code, raw_name in matches:
                if code in seen:
                    continue
                name = re.sub(r"<.*?>", "", raw_name)
                name = unescape(name).strip()
                if not name:
                    name = code
                seen.add(code)
                rows.append({"code": code, "name": name, "market": market})
                new_count += 1

            if new_count == 0:
                break

        except Exception:
            break

    return rows


@st.cache_data(ttl=60 * 60 * 6)
def get_naver_market_tickers(market: str = "KOSPI"):
    return [row["code"] for row in get_naver_market_ticker_rows(market)]


@st.cache_data(ttl=60 * 60 * 6)
def get_naver_code_name_map(market: str = "ALL"):
    markets = []
    if market in ("KOSPI", "ALL"):
        markets.append("KOSPI")
    if market in ("KOSDAQ", "ALL"):
        markets.append("KOSDAQ")

    code_name = {}
    for m in markets:
        for row in get_naver_market_ticker_rows(m):
            code_name[row["code"]] = row["name"]
    return code_name


@st.cache_data(ttl=60 * 60 * 6)
def get_krx_universe(market: str = "ALL", sort_by_cap: bool = True):
    """코스피/코스닥/코넥스 전체 종목코드 리스트.
    1순위 pykrx, 2순위 네이버 시가총액 페이지 fallback으로 가져옵니다.
    Streamlit Cloud에서 pykrx/KRX가 막히는 경우에도 국내 종목 리스트가 비지 않도록 보강했습니다.
    """
    today = get_krx_base_date()
    markets = []

    if market in ("KOSPI", "ALL", "ALL_KOREA"):
        markets.append("KOSPI")
    if market in ("KOSDAQ", "ALL", "ALL_KOREA"):
        markets.append("KOSDAQ")
    if market in ("KONEX", "ALL_KOREA"):
        markets.append("KONEX")

    tickers_by_market = {m: [] for m in markets}

    # 1차: pykrx
    if krx_stock is not None:
        for m in markets:
            try:
                tickers_by_market[m] = krx_stock.get_market_ticker_list(today, market=m)
            except Exception:
                try:
                    tickers_by_market[m] = krx_stock.get_market_ticker_list(market=m)
                except Exception:
                    tickers_by_market[m] = []

    # 2차: 네이버 시가총액 페이지 fallback (코스피/코스닥)
    for m in markets:
        if not tickers_by_market.get(m):
            tickers_by_market[m] = get_naver_market_tickers(m)

    tickers = []
    for m in markets:
        tickers.extend(tickers_by_market.get(m, []))

    tickers = list(dict.fromkeys(tickers))

    # pykrx 시가총액 데이터가 가능하면 시총순으로 정렬합니다.
    # 네이버 fallback으로 들어온 경우에는 이미 시총 페이지 순서를 따르므로 그대로 둡니다.
    if sort_by_cap and tickers and krx_stock is not None:
        cap_map = {}

        for m in markets:
            try:
                cap_df = krx_stock.get_market_cap_by_ticker(today, market=m)
                if "시가총액" in cap_df.columns:
                    cap_map.update(cap_df["시가총액"].to_dict())
            except Exception:
                continue

        if cap_map:
            tickers = sorted(tickers, key=lambda t: cap_map.get(t, 0), reverse=True)

    return tickers


@st.cache_data(ttl=60 * 60 * 6)
def get_sp500_tickers():
    """
    S&P500 구성 종목 티커를 가져옵니다.
    1순위: slickcharts.com (전용 금융 사이트, 깔끔한 HTML 테이블)
    2순위: GitHub CSV (BOM 처리 포함)
    3순위: 위키백과
    """
    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/124.0.0.0 Safari/537.36"
        )
    }

    # 1차: slickcharts.com — 전용 금융 사이트, HTML 테이블 구조 안정적
    try:
        resp = requests.get(
            "https://www.slickcharts.com/sp500",
            timeout=15, headers=headers
        )
        resp.raise_for_status()
        tables = pd.read_html(io.StringIO(resp.text))
        for t in tables:
            # Symbol 또는 Ticker 컬럼 탐지
            sym_col = next(
                (c for c in t.columns if str(c).strip().lower() in ("symbol", "ticker")),
                None
            )
            if sym_col is not None:
                syms = (
                    t[sym_col].dropna().astype(str)
                    .str.strip().str.upper()
                    .str.replace(".", "-", regex=False)
                )
                result = [s for s in syms if s and s != "NAN" and (s.isalpha() or "-" in s)]
                if len(result) > 400:
                    return result
    except Exception:
        pass

    # 2차: GitHub CSV (utf-8-sig으로 BOM 자동 제거)
    try:
        resp = requests.get(
            "https://raw.githubusercontent.com/datasets/s-and-p-500-companies/main/data/constituents.csv",
            timeout=15, headers=headers
        )
        resp.raise_for_status()
        text = resp.content.decode("utf-8-sig")
        df = pd.read_csv(io.StringIO(text))
        df.columns = [c.strip() for c in df.columns]
        sym_col = next(
            (c for c in df.columns if c.lower() in ("symbol", "ticker")),
            df.columns[0]
        )
        syms = (
            df[sym_col].dropna().astype(str)
            .str.strip().str.upper()
            .str.replace(".", "-", regex=False)
        )
        result = [s for s in syms if s and s != "NAN"]
        if result:
            return result
    except Exception:
        pass

    # 3차: 위키백과
    try:
        resp = requests.get(
            "https://en.wikipedia.org/wiki/List_of_S%26P_500_companies",
            timeout=15, headers=headers
        )
        resp.raise_for_status()
        tables = pd.read_html(io.StringIO(resp.text))
        syms = tables[0]["Symbol"].astype(str).str.replace(".", "-", regex=False)
        return syms.tolist()
    except Exception:
        pass

    return []


@st.cache_data(ttl=60 * 60 * 6)
def get_russell2000_tickers():
    """
    미국 나스닥·NYSE 전체 종목 근사 리스트.
    Nasdaq Trader 공식 심볼 파일(나스닥·NYSE 전체)에서
    ETF·워런트·유닛 등을 제거한 순수 주식만 추출합니다.
    러셀2000의 정확한 구성종목은 아니며, 미국 전체 종목 스크리닝용 근사 리스트입니다.
    """
    headers = {"User-Agent": "Mozilla/5.0"}
    all_tickers = []

    sources = [
        # (URL, 심볼 컬럼명)
        ("https://ftp.nasdaqtrader.com/dynamic/SymDir/nasdaqlisted.txt", "Symbol"),
        ("https://ftp.nasdaqtrader.com/dynamic/SymDir/otherlisted.txt", "ACT Symbol"),
    ]

    for url, sym_col_name in sources:
        try:
            resp = requests.get(url, timeout=15, headers=headers)
            resp.raise_for_status()
            text = resp.content.decode("utf-8-sig")
            df = pd.read_csv(io.StringIO(text), sep="|")
            df.columns = [c.strip() for c in df.columns]

            # 마지막 행(파일 생성일 메타데이터) 제거
            df = df[df.iloc[:, 0].astype(str).str.strip() != "File Creation Time"]

            # ETF 제거
            if "ETF" in df.columns:
                df = df[df["ETF"].astype(str).str.strip().str.upper() == "N"]

            # 심볼 컬럼 탐지
            col = sym_col_name if sym_col_name in df.columns else next(
                (c for c in df.columns if "symbol" in c.lower()), None
            )
            if col is None:
                continue

            syms = df[col].dropna().astype(str).str.strip().str.upper()
            # 알파벳 1~5자리만 (워런트·유닛·우선주 등 특수 심볼 제외)
            syms = syms[syms.str.match(r"^[A-Z]{1,5}$")]
            all_tickers.extend(syms.tolist())

        except Exception:
            continue

    # 중복 제거 (순서 유지)
    seen = set()
    result = []
    for t in all_tickers:
        if t not in seen:
            seen.add(t)
            result.append(t)

    return result

def build_screening_universe(universe_choice: str, custom_text: str = ""):
    if universe_choice == "코스피 전체":
        return get_krx_universe("KOSPI")
    elif universe_choice == "코스닥 전체":
        return get_krx_universe("KOSDAQ")
    elif universe_choice == "코스피+코스닥 전체":
        return get_krx_universe("ALL")
    elif universe_choice == "코넥스 전체":
        return get_krx_universe("KONEX")
    elif universe_choice == "국내 전체(코스피+코스닥+코넥스)":
        return get_krx_universe("ALL_KOREA")
    elif universe_choice == "미국 S&P500":
        return get_sp500_tickers()
    elif universe_choice == "미국 나스닥·NYSE 전체":
        return get_russell2000_tickers()
    elif universe_choice == "직접 입력":
        if not custom_text:
            return []
        return [normalize_ticker(t) for t in custom_text.split(",") if t.strip()]

    return []


# -----------------------------
# 전체 종목 스크리닝 - 조건 판정
# -----------------------------
def passes_screen_conditions(df: pd.DataFrame, cond: dict):
    """add_indicators가 적용된 df가 조건(cond)을 모두 만족하는지 판정합니다."""
    if len(df) < 2:
        return False

    latest = df.iloc[-1]
    prev = df.iloc[-2]

    if cond.get("rsi_enabled"):
        if pd.isna(latest["rsi"]):
            return False
        lo, hi = cond["rsi_range"]
        if not (lo <= latest["rsi"] <= hi):
            return False

    if cond.get("macd_golden") and not is_golden_cross(
        latest["macd"], prev["macd"], latest["macd_signal"], prev["macd_signal"]
    ):
        return False

    if cond.get("macd_bull"):
        if pd.isna(latest["macd"]) or pd.isna(latest["macd_signal"]):
            return False
        if not (latest["macd"] > latest["macd_signal"]):
            return False

    if cond.get("ma_align_up") and get_ma_array_status(latest) != "정배열":
        return False

    ma_cross_choice = cond.get("ma_cross_choice", "사용안함")
    if ma_cross_choice != "사용안함":
        mapping = {
            "5/20 골든크로스": ("ma5", "ma20", "골든크로스"),
            "20/60 골든크로스": ("ma20", "ma60", "골든크로스"),
            "60/120 골든크로스": ("ma60", "ma120", "골든크로스"),
            "5/20 데드크로스": ("ma5", "ma20", "데드크로스"),
            "20/60 데드크로스": ("ma20", "ma60", "데드크로스"),
        }
        short_col, long_col, want = mapping[ma_cross_choice]
        if get_cross_status(df, short_col, long_col) != want:
            return False

    price_ma_choice = cond.get("price_ma_choice", "사용안함")
    if price_ma_choice != "사용안함":
        mapping2 = {
            "종가 > 20일선": ("ma20", "위"),
            "종가 > 120일선": ("ma120", "위"),
            "종가 < 20일선": ("ma20", "아래"),
            "종가 < 120일선": ("ma120", "아래"),
        }
        ma_col, want = mapping2[price_ma_choice]
        if get_price_vs_ma(latest, ma_col) != want:
            return False

    if cond.get("adx_enabled"):
        if pd.isna(latest["adx"]) or latest["adx"] < cond["adx_threshold"]:
            return False

    if cond.get("di_positive"):
        if pd.isna(latest["adx_pdi"]) or pd.isna(latest["adx_mdi"]):
            return False
        if not (latest["adx_pdi"] > latest["adx_mdi"]):
            return False

    if cond.get("volume_surge") and get_volume_status(latest) != "거래량 급증":
        return False

    if cond.get("obv_bull"):
        if pd.isna(latest["obv"]) or pd.isna(latest["obv_ma20"]):
            return False
        if not (latest["obv"] > latest["obv_ma20"]):
            return False

    if cond.get("cmf_enabled"):
        if pd.isna(latest["cmf"]) or latest["cmf"] < cond.get("cmf_threshold", 0.0):
            return False

    bb_choice = cond.get("bb_choice", "사용안함")
    if bb_choice != "사용안함":
        if bb_choice == "상단 돌파":
            if pd.isna(latest["bb_upper"]) or not (latest["close"] > latest["bb_upper"]):
                return False
        elif bb_choice == "하단 이탈":
            if pd.isna(latest["bb_lower"]) or not (latest["close"] < latest["bb_lower"]):
                return False
        elif bb_choice == "스퀴즈(밴드 수축)":
            bb_status, _, _ = get_bb_width_status(df)
            if bb_status != "밴드 수축(스퀴즈)":
                return False

    if cond.get("score_enabled"):
        score, _ = calculate_score(df)
        if score < cond["score_threshold"]:
            return False

    return True


def build_screen_result_row(ticker: str, df: pd.DataFrame, source: str):
    latest = df.iloc[-1]
    prev = df.iloc[-2]

    latest_date = pd.to_datetime(latest["date"]).date()
    close = latest["close"]
    prev_close = prev["close"]
    change_rate = ((close - prev_close) / prev_close) * 100 if prev_close != 0 else np.nan

    score, _ = calculate_score(df)

    display_name = get_display_name(ticker)

    return {
        "종목명": display_name,
        "종목코드": ticker,
        "기준일": str(latest_date),
        "종가": f"{close:,.2f}" if not is_korean_ticker(ticker) else f"{close:,.0f}",
        "등락률": f"{change_rate:.2f}%",
        "점수": score,
        "상태": get_score_status(score),
        "MACD": get_macd_status(df),
        "이평배열": get_ma_array_status(latest),
        "RSI": f"{latest['rsi']:.1f}" if pd.notna(latest["rsi"]) else "-",
        "RSI상태": get_rsi_status(latest["rsi"]),
        "ADX": f"{latest['adx']:.1f}" if pd.notna(latest["adx"]) else "-",
        "DI방향": get_di_status(df),
        "OBV상태": get_obv_status(df),
        "CMF": f"{latest['cmf']:.3f}" if pd.notna(latest["cmf"]) else "-",
        "CMF상태": get_cmf_status(latest["cmf"]),
        "밴드폭": f"{latest['bb_width']:.2f}%" if pd.notna(latest["bb_width"]) else "-",
        "거래량": get_volume_status(latest),
        "소스": source
    }


# ----------------------------------------
# 종목명 검색 (한글/영문)
# ----------------------------------------
def search_stock_by_name(query: str, max_results: int = 10):
    """Yahoo Finance 검색 API로 종목명 → 티커 검색 (한글/영문 모두 지원)"""
    if not query or len(query.strip()) < 1:
        return []
    try:
        resp = requests.get(
            "https://query2.finance.yahoo.com/v1/finance/search",
            params={"q": query, "quotesCount": max_results, "newsCount": 0, "enableFuzzyQuery": "true"},
            headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36", "Accept": "application/json"},
            timeout=10
        )
        resp.raise_for_status()
        results = []
        for q in resp.json().get("quotes", []):
            if q.get("quoteType") == "EQUITY":
                sym  = q.get("symbol", "")
                name = q.get("shortname") or q.get("longname") or sym
                exch = q.get("exchDisp") or q.get("exchange", "")
                if sym:
                    results.append({"symbol": sym, "name": name, "exchange": exch})
        return results
    except Exception:
        return []


@st.cache_data(ttl=60 * 60 * 12)
def get_krx_code_name_map():
    """한국 종목코드 → 종목명 매핑.
    pykrx가 실패해도 네이버 시가총액 페이지로 코스피/코스닥 종목명을 보강합니다.
    """
    code_name = {}
    today = get_krx_base_date()

    if krx_stock is not None:
        for market in ["KOSPI", "KOSDAQ", "KONEX"]:
            try:
                tickers = krx_stock.get_market_ticker_list(today, market=market)
            except Exception:
                try:
                    tickers = krx_stock.get_market_ticker_list(market=market)
                except Exception:
                    tickers = []

            for t in tickers:
                try:
                    nm = krx_stock.get_market_ticker_name(t)
                    if nm:
                        code_name[str(t).zfill(6)] = nm
                except Exception:
                    continue

    # 네이버 fallback은 코스피/코스닥 지원
    try:
        naver_map = get_naver_code_name_map("ALL")
        for code, name in naver_map.items():
            code_name.setdefault(code, name)
    except Exception:
        pass

    return code_name


@st.cache_data(ttl=60 * 60 * 12)
def get_krx_name_map():
    """한국 종목명 → 종목코드 매핑. 종목명 검색용."""
    code_name = get_krx_code_name_map()
    return {name: code for code, name in code_name.items() if name and code}


@st.cache_data(ttl=60 * 60 * 12)
def get_sp500_name_map():
    """S&P500 종목코드 → 종목명 매핑."""
    headers = {"User-Agent": "Mozilla/5.0"}

    # 1차: slickcharts
    try:
        resp = requests.get("https://www.slickcharts.com/sp500", timeout=15, headers=headers)
        resp.raise_for_status()
        tables = pd.read_html(io.StringIO(resp.text))
        for df in tables:
            df.columns = [str(c).strip() for c in df.columns]
            sym_col = next((c for c in df.columns if c.lower() in ("symbol", "ticker")), None)
            name_col = next((c for c in df.columns if c.lower() in ("company", "name", "security")), None)
            if sym_col and name_col:
                out = {}
                for _, row in df[[sym_col, name_col]].dropna().iterrows():
                    sym = str(row[sym_col]).strip().upper().replace(".", "-")
                    name = str(row[name_col]).strip()
                    if sym and name:
                        out[sym] = name
                if len(out) > 400:
                    return out
    except Exception:
        pass

    # 2차: GitHub CSV
    try:
        resp = requests.get(
            "https://raw.githubusercontent.com/datasets/s-and-p-500-companies/main/data/constituents.csv",
            timeout=15,
            headers=headers,
        )
        resp.raise_for_status()
        df = pd.read_csv(io.StringIO(resp.content.decode("utf-8-sig")))
        df.columns = [str(c).strip() for c in df.columns]
        sym_col = next((c for c in df.columns if c.lower() in ("symbol", "ticker")), None)
        name_col = next((c for c in df.columns if c.lower() in ("name", "company", "security")), None)
        if sym_col and name_col:
            return {
                str(row[sym_col]).strip().upper().replace(".", "-"): str(row[name_col]).strip()
                for _, row in df[[sym_col, name_col]].dropna().iterrows()
            }
    except Exception:
        pass

    # 3차: 위키백과
    try:
        resp = requests.get("https://en.wikipedia.org/wiki/List_of_S%26P_500_companies", timeout=15, headers=headers)
        resp.raise_for_status()
        df = pd.read_html(io.StringIO(resp.text))[0]
        return {
            str(row["Symbol"]).strip().upper().replace(".", "-"): str(row["Security"]).strip()
            for _, row in df[["Symbol", "Security"]].dropna().iterrows()
        }
    except Exception:
        return {}


@st.cache_data(ttl=60 * 60 * 12)
def get_us_name_map():
    """미국 종목코드 → 종목명 매핑. S&P500 + Nasdaq Trader 파일 기반."""
    name_map = {}
    try:
        name_map.update(get_sp500_name_map())
    except Exception:
        pass

    headers = {"User-Agent": "Mozilla/5.0"}
    sources = [
        ("https://ftp.nasdaqtrader.com/dynamic/SymDir/nasdaqlisted.txt", "Symbol"),
        ("https://ftp.nasdaqtrader.com/dynamic/SymDir/otherlisted.txt", "ACT Symbol"),
    ]

    for url, sym_col_name in sources:
        try:
            resp = requests.get(url, timeout=15, headers=headers)
            resp.raise_for_status()
            df = pd.read_csv(io.StringIO(resp.content.decode("utf-8-sig")), sep="|")
            df.columns = [str(c).strip() for c in df.columns]
            df = df[df.iloc[:, 0].astype(str).str.strip() != "File Creation Time"]

            if "ETF" in df.columns:
                df = df[df["ETF"].astype(str).str.strip().str.upper() == "N"]

            sym_col = sym_col_name if sym_col_name in df.columns else next((c for c in df.columns if "symbol" in c.lower()), None)
            name_col = next((c for c in df.columns if c.lower() in ("security name", "company name", "name")), None)
            if not sym_col or not name_col:
                continue

            for _, row in df[[sym_col, name_col]].dropna().iterrows():
                sym = str(row[sym_col]).strip().upper()
                name = str(row[name_col]).strip()
                if re.match(r"^[A-Z]{1,5}$", sym) and name:
                    name_map.setdefault(sym, name)
        except Exception:
            continue

    return name_map


def get_display_name(ticker: str):
    """화면 표시용 종목명. 종목명을 못 찾으면 종목코드를 그대로 반환합니다."""
    t = normalize_ticker(ticker)

    if is_korean_ticker(t):
        code = get_krx_code(t)
        if code:
            return get_krx_code_name_map().get(code, code)
        return t

    return get_us_name_map().get(t, t)


def fuzzy_search_krx(query: str, name_map: dict, top_n: int = 8):
    """pykrx 이름 맵에서 difflib 유사 검색"""
    import difflib
    if not name_map or not query:
        return []
    names = list(name_map.keys())
    contains = [n for n in names if query in n]
    similar = difflib.get_close_matches(query, names, n=top_n, cutoff=0.4)
    merged = list(dict.fromkeys(contains + similar))[:top_n]
    return [{"symbol": name_map[n], "name": n, "exchange": "KRX"} for n in merged]


# ----------------------------------------
# 기업 정보 조회
# ----------------------------------------
@st.cache_data(ttl=60 * 30)
def get_company_data(ticker: str, is_korean: bool):
    candidates = (
        [f"{ticker.zfill(6)}.KS", f"{ticker.zfill(6)}.KQ"]
        if is_korean else [ticker]
    )
    for sym in candidates:
        try:
            t    = yf.Ticker(sym)
            info = t.info
            if not info:
                continue
            if not (info.get("longName") or info.get("shortName") or info.get("sector")):
                continue
            earnings = None
            quarterly = None
            try:
                earnings = t.earnings_dates
                if not isinstance(earnings, pd.DataFrame):
                    earnings = None
            except Exception:
                pass
            try:
                quarterly = t.quarterly_income_stmt
            except Exception:
                pass
            return {"symbol": sym, "info": info, "earnings": earnings, "quarterly": quarterly}
        except Exception:
            continue
    return None


def _fmt_large(val):
    if val is None or (isinstance(val, float) and np.isnan(val)):
        return "-"
    v = float(val)
    if v >= 1e12:
        return f"{v/1e12:.1f}조"
    if v >= 1e8:
        return f"{v/1e8:.0f}억"
    if v >= 1e6:
        return f"{v/1e6:.1f}M"
    return f"{v:,.0f}"


def draw_earnings_chart(earnings_df: pd.DataFrame):
    if earnings_df is None or earnings_df.empty:
        return
    sur_col = next((c for c in earnings_df.columns if "Surprise" in str(c)), None)
    rep_col = next((c for c in earnings_df.columns if "Reported" in str(c)), None)
    est_col = next((c for c in earnings_df.columns if "Estimate" in str(c)), None)
    valid_cols = [c for c in [sur_col, rep_col] if c]
    if not valid_cols:
        st.caption("어닝 서프라이즈 데이터가 없습니다.")
        return
    df = earnings_df.head(12).dropna(subset=[valid_cols[0]]).copy()
    if df.empty:
        st.caption("어닝 서프라이즈 데이터가 없습니다.")
        return
    try:
        dates = df.index.strftime("%Y-%m")
    except Exception:
        dates = df.index.astype(str)
    if sur_col:
        sur = pd.to_numeric(df[sur_col], errors="coerce").fillna(0)
        colors = [POSITIVE_BG if v >= 0 else NEGATIVE_BG for v in sur]
        border = [SUPPORT_LINE_COLOR if v >= 0 else RESISTANCE_LINE_COLOR for v in sur]
        fig = go.Figure()
        fig.add_trace(go.Bar(
            x=dates, y=sur, name="서프라이즈(%)",
            marker_color=colors, marker_line_color=border, marker_line_width=1.5,
            text=[f"{v:+.1f}%" for v in sur], textposition="outside"
        ))
        fig.add_hline(y=0, line_color="#95A5A6", line_width=1.2)
        fig.update_layout(title="어닝 서프라이즈 — 실제 EPS vs 추정 EPS (%)")
        st.plotly_chart(apply_chart_theme(fig, height=300), use_container_width=True)
    if rep_col and est_col:
        rep = pd.to_numeric(df[rep_col], errors="coerce")
        est = pd.to_numeric(df[est_col], errors="coerce")
        fig2 = go.Figure()
        fig2.add_trace(go.Scatter(x=dates, y=est, name="EPS 추정치", mode="lines+markers",
            line=dict(color="#95A5A6", dash="dash", width=1.5), marker=dict(size=6)))
        fig2.add_trace(go.Scatter(x=dates, y=rep, name="EPS 실적", mode="lines+markers",
            line=dict(color=SUPPORT_LINE_COLOR, width=2), marker=dict(size=8)))
        fig2.update_layout(title="EPS — 추정치 vs 실적")
        st.plotly_chart(apply_chart_theme(fig2, height=300), use_container_width=True)


def draw_quarterly_revenue_chart(quarterly_df):
    if quarterly_df is None or quarterly_df.empty:
        return
    rev_row = next((r for r in quarterly_df.index if "Revenue" in str(r) or "Sales" in str(r)), None)
    inc_row = next((r for r in quarterly_df.index if "Net Income" in str(r)), None)
    if not rev_row and not inc_row:
        st.caption("분기 재무 데이터가 없습니다.")
        return
    cols = quarterly_df.columns[:8]
    try:
        dates = [c.strftime("%Y-%m") for c in cols]
    except Exception:
        dates = [str(c)[:7] for c in cols]
    fig = go.Figure()
    if rev_row:
        rev = pd.to_numeric(quarterly_df.loc[rev_row, cols], errors="coerce") / 1e9
        fig.add_trace(go.Bar(x=dates, y=rev, name="매출(십억)", marker_color="#A9CCE3"))
    if inc_row:
        inc = pd.to_numeric(quarterly_df.loc[inc_row, cols], errors="coerce") / 1e9
        fig.add_trace(go.Scatter(x=dates, y=inc, name="순이익(십억)", mode="lines+markers",
            line=dict(color=SUPPORT_LINE_COLOR, width=2), marker=dict(size=7), yaxis="y2"))
        fig.update_layout(yaxis2=dict(overlaying="y", side="right", title="순이익(십억)", showgrid=False))
    fig.update_layout(title="분기별 매출·순이익 추이 (최근 8분기)")
    st.plotly_chart(apply_chart_theme(fig, height=340), use_container_width=True)


# -----------------------------
# 차트 함수
# -----------------------------
def draw_price_chart(df: pd.DataFrame, ticker: str, support_levels=None, resistance_levels=None):
    support_levels = support_levels or []
    resistance_levels = resistance_levels or []

    fig = go.Figure()

    # 볼린저밴드 (캔들 뒤에 옅게 표시)
    fig.add_trace(go.Scatter(
        x=df["date"],
        y=df["bb_upper"],
        mode="lines",
        name="BB 상단",
        line=dict(color="rgba(150,150,150,0.6)", width=1, dash="dot"),
        showlegend=True
    ))

    fig.add_trace(go.Scatter(
        x=df["date"],
        y=df["bb_lower"],
        mode="lines",
        name="BB 하단",
        line=dict(color="rgba(150,150,150,0.6)", width=1, dash="dot"),
        fill="tonexty",
        fillcolor="rgba(135,206,250,0.12)",
        showlegend=True
    ))

    fig.add_trace(go.Scatter(
        x=df["date"],
        y=df["bb_mid"],
        mode="lines",
        name="BB 중심선(MA20)",
        line=dict(color="rgba(150,150,150,0.8)", width=1, dash="dash"),
        showlegend=False
    ))

    fig.add_trace(go.Candlestick(
        x=df["date"],
        open=df["open"],
        high=df["high"],
        low=df["low"],
        close=df["close"],
        name="캔들",
        increasing_line_color="#C0392B",
        decreasing_line_color="#2E86C1",
        increasing_fillcolor="#E6B0AA",
        decreasing_fillcolor="#A9CCE3"
    ))

    ma_colors = {5: "#F39C12", 20: "#8E44AD", 60: "#16A085", 120: "#34495E"}

    for ma in [5, 20, 60, 120]:
        fig.add_trace(go.Scatter(
            x=df["date"],
            y=df[f"ma{ma}"],
            mode="lines",
            name=f"MA{ma}",
            line=dict(color=ma_colors[ma], width=1.4)
        ))

    # 상방(저항선) / 하방(지지선) 가로선
    for r in resistance_levels:
        fig.add_hline(
            y=r,
            line_dash="dash",
            line_color=RESISTANCE_LINE_COLOR,
            line_width=1.5,
            annotation_text=f"저항(상방) {r:,.0f}" if is_korean_ticker(ticker) else f"저항(상방) {r:,.2f}",
            annotation_position="top right",
            annotation_font_color=RESISTANCE_LINE_COLOR
        )

    for s in support_levels:
        fig.add_hline(
            y=s,
            line_dash="dash",
            line_color=SUPPORT_LINE_COLOR,
            line_width=1.5,
            annotation_text=f"지지(하방) {s:,.0f}" if is_korean_ticker(ticker) else f"지지(하방) {s:,.2f}",
            annotation_position="bottom right",
            annotation_font_color=SUPPORT_LINE_COLOR
        )

    fig.update_layout(
        title=f"{ticker} 가격 차트 + 이동평균선 + 볼린저밴드 + 지지/저항선",
        xaxis_title="날짜",
        yaxis_title="가격",
        xaxis_rangeslider_visible=False
    )

    fig = apply_chart_theme(fig, height=650)

    st.plotly_chart(fig, use_container_width=True)


def draw_macd_chart(df: pd.DataFrame):
    fig = go.Figure()

    fig.add_trace(go.Bar(
        x=df["date"],
        y=df["macd_hist"],
        name="Histogram",
        marker_color=np.where(df["macd_hist"] >= 0, "#A9CCE3", "#E6B0AA")
    ))

    fig.add_trace(go.Scatter(
        x=df["date"],
        y=df["macd"],
        mode="lines",
        name="MACD",
        line=dict(color="#2E86C1", width=1.6)
    ))

    fig.add_trace(go.Scatter(
        x=df["date"],
        y=df["macd_signal"],
        mode="lines",
        name="Signal",
        line=dict(color="#C0392B", width=1.6)
    ))

    fig.update_layout(
        title="MACD",
        xaxis_title="날짜",
        yaxis_title="MACD"
    )

    fig = apply_chart_theme(fig, height=380)

    st.plotly_chart(fig, use_container_width=True)


def draw_rsi_chart(df: pd.DataFrame):
    fig = go.Figure()

    fig.add_trace(go.Scatter(
        x=df["date"],
        y=df["rsi"],
        mode="lines",
        name="RSI",
        line=dict(color="#8E44AD", width=1.8)
    ))

    fig.add_hline(y=70, line_dash="dash", line_color=RESISTANCE_LINE_COLOR, annotation_text="과매수 70")
    fig.add_hline(y=30, line_dash="dash", line_color=SUPPORT_LINE_COLOR, annotation_text="과매도 30")

    fig.update_layout(
        title="RSI 14",
        xaxis_title="날짜",
        yaxis_title="RSI"
    )

    fig = apply_chart_theme(fig, height=320)

    st.plotly_chart(fig, use_container_width=True)


def draw_adx_chart(df: pd.DataFrame):
    fig = go.Figure()

    fig.add_trace(go.Scatter(
        x=df["date"],
        y=df["adx"],
        mode="lines",
        name="ADX",
        line=dict(color="#34495E", width=2)
    ))

    fig.add_trace(go.Scatter(
        x=df["date"],
        y=df["adx_pdi"],
        mode="lines",
        name="+DI",
        line=dict(color=SUPPORT_LINE_COLOR, width=1.4)
    ))

    fig.add_trace(go.Scatter(
        x=df["date"],
        y=df["adx_mdi"],
        mode="lines",
        name="-DI",
        line=dict(color=RESISTANCE_LINE_COLOR, width=1.4)
    ))

    fig.add_hline(y=25, line_dash="dash", line_color="#95A5A6", annotation_text="추세 강도 기준 25")
    fig.add_hline(y=20, line_dash="dash", line_color="#BDC3C7", annotation_text="약추세 기준 20")

    fig.update_layout(
        title="ADX / +DI / -DI",
        xaxis_title="날짜",
        yaxis_title="ADX"
    )

    fig = apply_chart_theme(fig, height=380)

    st.plotly_chart(fig, use_container_width=True)


def draw_obv_chart(df: pd.DataFrame):
    fig = go.Figure()

    fig.add_trace(go.Scatter(
        x=df["date"],
        y=df["obv"],
        mode="lines",
        name="OBV",
        line=dict(color="#2E86C1", width=1.8)
    ))

    fig.add_trace(go.Scatter(
        x=df["date"],
        y=df["obv_ma20"],
        mode="lines",
        name="OBV 20일선",
        line=dict(color="#C0392B", width=1.4, dash="dash")
    ))

    fig.update_layout(
        title="OBV / OBV 20일 이동평균",
        xaxis_title="날짜",
        yaxis_title="누적 거래량"
    )

    fig = apply_chart_theme(fig, height=360)
    st.plotly_chart(fig, use_container_width=True)


def draw_cmf_chart(df: pd.DataFrame):
    fig = go.Figure()

    fig.add_trace(go.Bar(
        x=df["date"],
        y=df["cmf"],
        name="CMF 20",
        marker_color=np.where(df["cmf"] >= 0, "#A9CCE3", "#E6B0AA")
    ))

    fig.add_hline(y=0, line_color="#34495E", line_width=1.2, annotation_text="0선")
    fig.add_hline(y=0.10, line_dash="dash", line_color=SUPPORT_LINE_COLOR, annotation_text="강한 유입 +0.10")
    fig.add_hline(y=-0.10, line_dash="dash", line_color=RESISTANCE_LINE_COLOR, annotation_text="강한 유출 -0.10")

    fig.update_layout(
        title="CMF 20 (Chaikin Money Flow)",
        xaxis_title="날짜",
        yaxis_title="CMF",
        yaxis_range=[-1, 1]
    )

    fig = apply_chart_theme(fig, height=340)
    st.plotly_chart(fig, use_container_width=True)


def draw_bb_width_chart(df: pd.DataFrame, low_ref=None, high_ref=None):
    fig = go.Figure()

    fig.add_trace(go.Scatter(
        x=df["date"],
        y=df["bb_width"],
        mode="lines",
        name="볼린저밴드 폭(%)",
        line=dict(color="#8E44AD", width=1.5)
    ))

    if low_ref is not None and pd.notna(low_ref):
        fig.add_hline(
            y=low_ref,
            line_dash="dash",
            line_color=SUPPORT_LINE_COLOR,
            annotation_text=f"수축 기준(20%ile) {low_ref:.2f}%"
        )

    if high_ref is not None and pd.notna(high_ref):
        fig.add_hline(
            y=high_ref,
            line_dash="dash",
            line_color=RESISTANCE_LINE_COLOR,
            annotation_text=f"확장 기준(80%ile) {high_ref:.2f}%"
        )

    fig.update_layout(
        title="볼린저밴드 폭 (밴드폭 = (상단-하단)/중심선 × 100)",
        xaxis_title="날짜",
        yaxis_title="밴드 폭 (%)"
    )

    fig = apply_chart_theme(fig, height=320)

    st.plotly_chart(fig, use_container_width=True)


# -----------------------------
# 화면 구성
# -----------------------------
st.markdown("""
<div class="app-hero">
  <h1>📈 보조지표 골든크로스 분석기</h1>
  <p>국내 종목은 네이버 금융을 우선 사용하고, 미국·해외 종목은 Yahoo Finance로 조회합니다.</p>
</div>
""", unsafe_allow_html=True)

recent_tickers = load_recent_tickers()

with st.sidebar:
    st.markdown("""
<div style="padding:4px 0 12px 0;">
  <div style="font-size:1.1rem; font-weight:800;">⚙️ 분석 설정</div>
  <div style="font-size:0.82rem; color:#7B8794; margin-top:2px;">종목코드와 조회 기간을 설정하세요</div>
</div>
""", unsafe_allow_html=True)

    st.markdown('<div style="font-size:0.82rem;font-weight:700;color:#1B4F72;margin-bottom:4px;">🔍 종목명 검색 (한글·영문)</div>', unsafe_allow_html=True)
    name_query = st.text_input("", placeholder="예: 삼성전자, NVIDIA, 카카오",
        label_visibility="collapsed", key="name_search_input")

    search_selected_ticker = None
    if name_query and len(name_query.strip()) >= 1:
        with st.spinner("검색 중..."):
            yf_results = search_stock_by_name(name_query)
            if any(ord(c) >= 0xAC00 for c in name_query):
                try:
                    nm_map = get_krx_name_map()
                    krx_local = fuzzy_search_krx(name_query, nm_map)
                    existing = {r["symbol"].split(".")[0].zfill(6) for r in yf_results}
                    for kr in krx_local:
                        if kr["symbol"].zfill(6) not in existing:
                            yf_results.insert(0, kr)
                except Exception:
                    pass
        if yf_results:
            labels = [f"{r['name']}  ({r['symbol']})  — {r['exchange']}" for r in yf_results]
            sel_label = st.selectbox("", labels, label_visibility="collapsed", key="search_sel")
            sel_idx = labels.index(sel_label)
            raw_sym = yf_results[sel_idx]["symbol"]
            if raw_sym.endswith(".KS") or raw_sym.endswith(".KQ"):
                search_selected_ticker = raw_sym.split(".")[0]
            else:
                search_selected_ticker = raw_sym
        else:
            st.caption("검색 결과가 없습니다.")

    st.markdown("---")

    if recent_tickers:
        recent_choice = st.selectbox("최근 검색 종목 불러오기", ["직접 입력"] + recent_tickers)
    else:
        recent_choice = "직접 입력"

    default_ticker = "005930"
    if search_selected_ticker:
        default_ticker = search_selected_ticker
    elif recent_choice != "직접 입력":
        default_ticker = recent_choice

    # 검색·최근 목록에서 새 종목을 선택할 때만 입력칸을 갱신합니다.
    selection = (name_query, search_selected_ticker, recent_choice)
    if st.session_state.get("ticker_selection") != selection:
        if search_selected_ticker or recent_choice != "직접 입력":
            st.session_state["ticker_input"] = default_ticker
        st.session_state["ticker_selection"] = selection
    st.session_state.setdefault("ticker_input", "005930")

    ticker = st.text_input(
        "종목코드",
        key="ticker_input",
        help="국내: 005930, 009150 / 미국: AAPL, TSLA, NVDA, MSFT, QQQ, SPY"
    )

    period = st.selectbox(
        "조회 기간",
        ["6mo", "1y", "2y", "5y"],
        index=1
    )

    lookback = st.slider(
        "최근 신호 조회 기간",
        min_value=20,
        max_value=180,
        value=60,
        step=10
    )

    sr_lookback = st.slider(
        "지지/저항(상방·하방) 분석 기간",
        min_value=60,
        max_value=250,
        value=120,
        step=10,
        help="이 기간 동안의 스윙 고점/저점을 묶어 지지선·저항선을 계산합니다."
    )

    run = st.button("분석하기")

    st.markdown("---")

    if st.button("최근 검색 목록 초기화"):
        clear_recent_tickers()
        st.cache_data.clear()
        st.success("최근 검색 목록을 초기화했습니다. 새로고침하면 반영됩니다.")


# -----------------------------
# 단일 종목 분석
# -----------------------------
def render_single_analysis(ticker, period, lookback, sr_lookback):
    ticker = normalize_ticker(ticker)

    df, source = load_stock_data(ticker, period)

    if df.empty:
        st.error(f"데이터를 불러오지 못했습니다. 종목코드를 다시 확인해주세요. 오류 내용: {source}")
        return

    df = add_indicators(df)

    if len(df) < 2:
        st.error("분석할 데이터가 부족합니다.")
        return

    if len(df) < 130:
        st.warning("120일선 분석을 위해서는 최소 120일 이상의 데이터가 필요합니다.")

    latest = df.iloc[-1]
    latest_date = pd.to_datetime(latest["date"]).date()
    kst_today = get_kst_today()

    st.markdown(f"""
<div style="display:flex; align-items:center; gap:10px; margin-bottom:4px;">
  <span style="font-size:1.25rem; font-weight:800;">🔎 종목 분석 결과 · {ticker}</span>
</div>
""", unsafe_allow_html=True)
    st.info(f"📌 분석 기준일: {latest_date} 종가 기준 / 데이터 소스: {source}")

    if is_korean_ticker(ticker):
        if latest_date != kst_today:
            st.warning(
                f"현재 데이터는 {latest_date} 종가 기준입니다. "
                f"오늘 날짜 데이터가 아직 반영되지 않았거나, 주말·공휴일·휴장일일 수 있습니다."
            )
        else:
            st.success("오늘 날짜 데이터가 반영된 상태입니다. 단, 장중에는 최종 종가가 아닐 수 있습니다.")
    else:
        st.info("미국·해외 종목은 Yahoo Finance 기준입니다. 날짜는 미국장 거래일 기준으로 표시됩니다.")

    close_format = f"{latest['close']:,.0f}" if is_korean_ticker(ticker) else f"{latest['close']:,.2f}"
    price_fmt = "{:,.0f}" if is_korean_ticker(ticker) else "{:,.2f}"

    # 공통 계산 (탭 전체에서 재사용)
    support_levels, resistance_levels = find_support_resistance(df, lookback=sr_lookback)
    sr_status, nearest_support, nearest_resistance = get_support_resistance_status(
        latest["close"], support_levels, resistance_levels
    )
    score, reasons = calculate_score(df)
    bb_width_status, bb_low_ref, bb_high_ref = get_bb_width_status(df, lookback=sr_lookback)
    signal_df = analyze_latest_signal(df)
    recent_crosses = find_recent_crosses(df, lookback=lookback)

    tab_summary, tab_sr, tab_company, tab_signal, tab_chart, tab_data = st.tabs(
        ["📊 요약", "🎯 상방/하방·변동성", "🏢 기업 소개", "🔔 신호·크로스 이력", "📈 차트", "🗂 원본 데이터"]
    )

    # ---------------- 탭 1: 요약 ----------------
    with tab_summary:
        render_metric_row([
            metric_card_html(f"{latest_date} 종가", close_format),
            metric_card_html("RSI", f"{latest['rsi']:.1f}" if pd.notna(latest["rsi"]) else "-",
                              badge=get_rsi_status(latest["rsi"])),
            metric_card_html("MACD", f"{latest['macd']:.2f}"),
            metric_card_html("Signal", f"{latest['macd_signal']:.2f}",
                              badge=get_macd_status(df))
        ])

        st.markdown("")

        render_metric_row([
            metric_card_html("ADX", f"{latest['adx']:.1f}" if pd.notna(latest["adx"]) else "-",
                              badge=get_adx_status(latest["adx"])),
            metric_card_html("+DI", f"{latest['adx_pdi']:.1f}" if pd.notna(latest["adx_pdi"]) else "-"),
            metric_card_html("-DI", f"{latest['adx_mdi']:.1f}" if pd.notna(latest["adx_mdi"]) else "-"),
            metric_card_html("DI 방향", get_di_status(df), color_value=True)
        ])

        st.markdown("")

        render_metric_row([
            metric_card_html("OBV", f"{latest['obv']:,.0f}" if pd.notna(latest["obv"]) else "-",
                              badge=get_obv_status(df)),
            metric_card_html("OBV 20일선", f"{latest['obv_ma20']:,.0f}" if pd.notna(latest["obv_ma20"]) else "-"),
            metric_card_html("CMF(20)", f"{latest['cmf']:.3f}" if pd.notna(latest["cmf"]) else "-",
                              badge=get_cmf_status(latest["cmf"])),
            metric_card_html("자금 흐름", get_cmf_status(latest["cmf"]), color_value=True)
        ])

        st.markdown("### 종합 점수")

        if score >= 70:
            st.success(f"기술적 흐름 점수: {score}점 / 100점 — 긍정적 흐름")
        elif score >= 45:
            st.info(f"기술적 흐름 점수: {score}점 / 100점 — 중립 구간")
        else:
            st.warning(f"기술적 흐름 점수: {score}점 / 100점 — 주의 구간")

        st.progress(score / 100)

        with st.expander("점수 산정 이유 보기"):
            for reason in reasons:
                st.write("- " + reason)

    # ---------------- 탭 2: 상방/하방 · 변동성 ----------------
    with tab_sr:
        st.markdown("### 상방(저항) / 하방(지지) 분석")

        render_metric_row([
            metric_card_html(
                "가장 가까운 저항선(상방)",
                price_fmt.format(nearest_resistance) if nearest_resistance is not None else "-"
            ),
            metric_card_html(
                "가장 가까운 지지선(하방)",
                price_fmt.format(nearest_support) if nearest_support is not None else "-"
            ),
            metric_card_html("현재 상태", sr_status, color_value=True)
        ])

        st.markdown("")

        if sr_status == "상방 저항선 근접":
            st.warning("종가가 저항선(상방) 근처에 있습니다. 돌파 시 추가 상승, 실패 시 되돌림 가능성을 함께 살펴보세요.")
        elif sr_status == "하방 지지선 근접":
            st.info("종가가 지지선(하방) 근처에 있습니다. 지지선이 버텨주는지, 이탈하는지 주의해서 보세요.")
        else:
            st.success("현재 종가는 주요 지지선·저항선 사이의 중립 구간에 있습니다.")

        if not resistance_levels and not support_levels:
            st.caption(f"최근 {sr_lookback}일 동안 뚜렷한 스윙 고점/저점을 찾지 못했습니다. 분석 기간을 늘려보세요.")

        st.markdown("---")
        st.markdown("### 볼린저밴드 폭 (변동성)")

        render_metric_row([
            metric_card_html(
                "현재 밴드 폭",
                f"{latest['bb_width']:.2f}%" if pd.notna(latest["bb_width"]) else "-"
            ),
            metric_card_html("밴드 폭 상태", bb_width_status, color_value=True),
            metric_card_html(
                "수축/확장 기준(20·80%ile)",
                f"{bb_low_ref:.2f}% / {bb_high_ref:.2f}%" if bb_low_ref is not None and bb_high_ref is not None else "-"
            )
        ])

        st.markdown("")

        if bb_width_status == "밴드 수축(스퀴즈)":
            st.info("밴드 폭이 좁아진 스퀴즈 구간입니다. 변동성이 낮아진 상태로, 이후 큰 방향성 움직임이 나올 가능성을 주시할 필요가 있습니다.")
        elif bb_width_status == "밴드 확장":
            st.warning("밴드 폭이 넓어진 확장 구간입니다. 변동성이 커진 상태이며, 추세의 끝자락이거나 강한 추세가 진행 중일 수 있습니다.")

        draw_bb_width_chart(df, low_ref=bb_low_ref, high_ref=bb_high_ref)

    # ---------------- 탭 3: 기업 소개 ----------------
    with tab_company:
        st.markdown("### 🏢 기업 소개")
        cd = get_company_data(ticker, is_korean_ticker(ticker))
        if cd is None:
            st.warning("야후 파이낸스에서 기업 정보를 불러오지 못했습니다. 국내 일부 종목은 정보가 제한적일 수 있습니다.")
        else:
            info = cd["info"]
            company_name = info.get("longName") or info.get("shortName") or ticker
            sector    = info.get("sector") or "-"
            industry  = info.get("industry") or "-"
            country   = info.get("country") or "-"
            employees = info.get("fullTimeEmployees")
            mkt_cap   = info.get("marketCap")
            website   = info.get("website") or ""
            pe        = info.get("trailingPE")
            pb        = info.get("priceToBook")
            eps       = info.get("trailingEps")
            div_yield = info.get("dividendYield")
            rev_growth  = info.get("revenueGrowth")
            earn_growth = info.get("earningsGrowth")

            site_link = f' &nbsp;<a href="{website}" target="_blank" style="font-size:0.85rem;">🔗 홈페이지</a>' if website else ""
            st.markdown(f'<h4 style="margin-bottom:4px;">{company_name}{site_link}</h4>', unsafe_allow_html=True)

            render_metric_row([
                metric_card_html("섹터", sector),
                metric_card_html("업종", industry),
                metric_card_html("국가", country),
                metric_card_html("임직원 수", f"{employees:,}명" if employees else "-")
            ])
            st.markdown("")
            render_metric_row([
                metric_card_html("시가총액", _fmt_large(mkt_cap)),
                metric_card_html("P/E", f"{pe:.1f}" if pe else "-"),
                metric_card_html("P/B", f"{pb:.2f}" if pb else "-"),
                metric_card_html("EPS", f"{eps:.2f}" if eps else "-"),
            ])
            st.markdown("")
            render_metric_row([
                metric_card_html("배당수익률", f"{div_yield*100:.2f}%" if div_yield else "-"),
                metric_card_html("매출 성장(YoY)",
                    f"{rev_growth*100:+.1f}%" if rev_growth is not None else "-",
                    badge=("상승 강세" if rev_growth and rev_growth > 0 else ("약세" if rev_growth and rev_growth < 0 else None))),
                metric_card_html("이익 성장(YoY)",
                    f"{earn_growth*100:+.1f}%" if earn_growth is not None else "-",
                    badge=("상승 강세" if earn_growth and earn_growth > 0 else ("약세" if earn_growth and earn_growth < 0 else None))),
                metric_card_html("", ""),
            ])

            summary = info.get("longBusinessSummary") or ""
            if summary:
                st.markdown("---")
                st.markdown("#### 📋 사업 소개")
                with st.expander("전체 내용 보기", expanded=True):
                    st.write(summary)
                if is_korean_ticker(ticker):
                    st.caption("※ 국내 종목 사업 소개는 야후 파이낸스 영문 데이터를 그대로 표시합니다.")

            if sector != "-" and industry != "-":
                st.markdown("---")
                st.markdown("#### 🗺 섹터 내 포지셔닝")
                pos = f"**{company_name}** 는 **{sector}** 섹터, **{industry}** 업종에 속합니다. "
                if mkt_cap:
                    if mkt_cap >= 2e11:
                        cap_tier = "대형주(Large Cap)"
                    elif mkt_cap >= 2e10:
                        cap_tier = "중형주(Mid Cap)"
                    else:
                        cap_tier = "소형주(Small Cap)"
                    pos += f"시가총액 기준 **{cap_tier}** 에 해당합니다. "
                if earn_growth is not None:
                    if earn_growth > 0.1:
                        pos += "최근 이익 성장률이 양호해 성장주적 성격을 보이고 있습니다."
                    elif earn_growth < -0.1:
                        pos += "최근 이익 성장률이 둔화되어 주의가 필요합니다."
                    else:
                        pos += "이익 성장률은 안정적인 수준을 유지하고 있습니다."
                st.markdown(pos)

            st.markdown("---")
            st.markdown("#### 📊 실적 vs 기대치 (어닝 서프라이즈)")
            earn_df = cd.get("earnings")
            if earn_df is not None and not earn_df.empty:
                sur_col = next((c for c in earn_df.columns if "Surprise" in str(c)), None)
                if sur_col:
                    recent_sur = pd.to_numeric(earn_df[sur_col].head(4), errors="coerce").dropna()
                    if not recent_sur.empty:
                        latest_sur = recent_sur.iloc[0]
                        beat_cnt = int((recent_sur > 0).sum())
                        if latest_sur > 0:
                            st.success(f"최근 분기: 어닝 서프라이즈 **+{latest_sur:.1f}%** (최근 4분기 중 {beat_cnt}회 상회)")
                        else:
                            st.warning(f"최근 분기: 어닝 쇼크 **{latest_sur:.1f}%** (최근 4분기 중 {beat_cnt}회 상회)")
                draw_earnings_chart(earn_df)
            else:
                st.info("어닝 서프라이즈 데이터가 없습니다. 국내 종목 또는 상장 기간이 짧은 종목은 지원되지 않을 수 있습니다.")

            st.markdown("---")
            st.markdown("#### 💰 분기별 매출·순이익 추이")
            draw_quarterly_revenue_chart(cd.get("quarterly"))

    # ---------------- 탭 4: 신호 · 크로스 이력 ----------------
    with tab_signal:
        st.markdown(f"### {latest_date} 기준 주요 신호")

        if signal_df.empty:
            st.info(f"{latest_date} 기준으로 뚜렷한 골든크로스 또는 데드크로스 신호는 없습니다.")
        else:
            st.dataframe(style_signal_table(signal_df), use_container_width=True)

        st.markdown("---")
        st.markdown(f"### 최근 {lookback}일 크로스 이력")

        if recent_crosses.empty:
            st.info(f"최근 {lookback}일 동안 감지된 크로스 신호가 없습니다.")
        else:
            st.dataframe(style_cross_table(recent_crosses), use_container_width=True)

    # ---------------- 탭 4: 차트 ----------------
    with tab_chart:
        draw_price_chart(df, ticker, support_levels=support_levels, resistance_levels=resistance_levels)
        draw_macd_chart(df)
        draw_rsi_chart(df)
        draw_adx_chart(df)
        draw_obv_chart(df)
        draw_cmf_chart(df)

    # ---------------- 탭 5: 원본 데이터 ----------------
    with tab_data:
        st.markdown("### 최근 데이터")

        show_cols = [
            "date",
            "close",
            "ma5",
            "ma20",
            "ma60",
            "ma120",
            "macd",
            "macd_signal",
            "rsi",
            "adx",
            "adx_pdi",
            "adx_mdi",
            "obv",
            "obv_ma20",
            "cmf",
            "volume"
        ]

        st.dataframe(
            df[show_cols].tail(30).sort_values("date", ascending=False),
            use_container_width=True
        )



# 분석하기 버튼은 누른 순간 한 번만 True가 되므로, 분석 조건을 session_state에 저장해
# 스크리닝 옵션 변경·다운로드 등 다른 위젯을 조작해도 결과가 사라지지 않도록 합니다.
if run:
    if not ticker or not ticker.strip():
        st.error("종목코드를 입력해주세요.")
    else:
        normalized = normalize_ticker(ticker)
        add_recent_ticker(normalized)
        st.session_state["analysis_params"] = {
            "ticker": normalized,
            "period": period,
            "lookback": lookback,
            "sr_lookback": sr_lookback,
        }

analysis_params = st.session_state.get("analysis_params")

if analysis_params:
    render_single_analysis(**analysis_params)

else:
    st.info("왼쪽에서 종목코드를 입력하고 분석하기 버튼을 눌러주세요.")


# -----------------------------
# 전체 종목 스크리닝
# -----------------------------
st.markdown("---")
st.markdown("## 🧭 전체 종목 스크리닝")
st.caption("원하는 보조지표 조건을 모두 만족하는 종목만 찾아냅니다. 스캔 대상이 많을수록 시간이 오래 걸립니다.")

with st.expander("스크리닝 대상 / 조건 설정", expanded=True):
    col_u1, col_u2, col_u3 = st.columns(3)

    with col_u1:
        universe_choice = st.selectbox(
            "스크리닝 대상",
            ["코스피 전체", "코스닥 전체", "코스피+코스닥 전체", "코넥스 전체", "국내 전체(코스피+코스닥+코넥스)", "미국 S&P500", "미국 나스닥·NYSE 전체", "직접 입력"]
        )

        custom_universe_text = ""
        if universe_choice == "직접 입력":
            custom_universe_text = st.text_area(
                "종목코드를 쉼표(,)로 구분 입력",
                value="005930, 000660, AAPL, TSLA"
            )

    with col_u2:
        scan_period = st.selectbox("스캔용 조회 기간", ["6mo", "1y", "2y"], index=1, key="scan_period")

        default_all_scan = universe_choice != "직접 입력"
        scan_all = st.checkbox(
            "선택한 대상 전체 스캔",
            value=default_all_scan,
            help="체크하면 코스피/코스닥/S&P500 등 선택한 대상의 전체 종목을 스캔합니다. 종목 수가 많으면 시간이 오래 걸릴 수 있습니다."
        )

        default_scan_limit_map = {
            "코스피 전체": 1000,
            "코스닥 전체": 1800,
            "코스피+코스닥 전체": 3000,
            "코넥스 전체": 300,
            "국내 전체(코스피+코스닥+코넥스)": 3500,
            "미국 S&P500": 600,
            "미국 나스닥·NYSE 전체": 1500,
            "직접 입력": 100,
        }
        max_scan = st.number_input(
            "전체 스캔 해제 시 최대 스캔 종목 수",
            min_value=20,
            max_value=6000,
            value=default_scan_limit_map.get(universe_choice, 500),
            step=50,
            disabled=scan_all,
            help="전체 스캔을 끄면 이 숫자만큼만 앞에서부터 스캔합니다."
        )

    with col_u3:
        st.markdown("**자주 쓰는 조합**")
        preset = st.selectbox(
            "프리셋 불러오기",
            ["사용안함", "단기 골든크로스 포착", "과매도 반등 후보", "추세 강한 정배열 종목"]
        )

    st.markdown("#### 조건 선택 (체크/선택한 조건을 모두 만족하는 종목만 표시)")

    preset_defaults = {
        "단기 골든크로스 포착": dict(macd_golden=True, ma_cross_choice="5/20 골든크로스"),
        "과매도 반등 후보": dict(rsi_enabled=True, rsi_range=(0, 30)),
        "추세 강한 정배열 종목": dict(ma_align_up=True, adx_enabled=True, adx_threshold=25)
    }
    pd_ = preset_defaults.get(preset, {})

    col_c1, col_c2, col_c3 = st.columns(3)

    with col_c1:
        cond_rsi_enabled = st.checkbox("RSI 범위 사용", value=pd_.get("rsi_enabled", False))
        rsi_range = st.slider("RSI 범위", 0, 100, pd_.get("rsi_range", (0, 30)), disabled=not cond_rsi_enabled)

        cond_macd_golden = st.checkbox("MACD 골든크로스(최근 발생)", value=pd_.get("macd_golden", False))
        cond_macd_bull = st.checkbox("MACD 상승 우위 (MACD > Signal)", value=pd_.get("macd_bull", False))

    with col_c2:
        cond_ma_align_up = st.checkbox("이동평균선 정배열", value=pd_.get("ma_align_up", False))

        ma_cross_options = ["사용안함", "5/20 골든크로스", "20/60 골든크로스", "60/120 골든크로스", "5/20 데드크로스", "20/60 데드크로스"]
        ma_cross_choice = st.selectbox(
            "이동평균 크로스",
            ma_cross_options,
            index=ma_cross_options.index(pd_.get("ma_cross_choice", "사용안함"))
        )

        price_ma_choice = st.selectbox(
            "종가 vs 이동평균선",
            ["사용안함", "종가 > 20일선", "종가 > 120일선", "종가 < 20일선", "종가 < 120일선"]
        )

    with col_c3:
        cond_adx_enabled = st.checkbox("ADX 추세강도 이상", value=pd_.get("adx_enabled", False))
        adx_threshold = st.slider("ADX 임계값", 0, 60, pd_.get("adx_threshold", 25), disabled=not cond_adx_enabled)

        cond_di_positive = st.checkbox("+DI 우위 (상승 방향성)")
        cond_volume_surge = st.checkbox("거래량 급증")
        cond_obv_bull = st.checkbox("OBV > OBV 20일선 (매집 우위)")

        cond_cmf_enabled = st.checkbox("CMF 기준 이상")
        cmf_threshold = st.slider(
            "CMF 임계값",
            min_value=-0.50,
            max_value=0.50,
            value=0.00,
            step=0.01,
            disabled=not cond_cmf_enabled,
            help="0 이상은 자금 유입 우위, +0.10 이상은 비교적 강한 유입으로 해석합니다."
        )

        bb_choice = st.selectbox("볼린저밴드 조건", ["사용안함", "상단 돌파", "하단 이탈", "스퀴즈(밴드 수축)"])

        cond_score_enabled = st.checkbox("종합 점수 이상")
        score_threshold = st.slider("점수 임계값", 0, 100, 70, disabled=not cond_score_enabled)

    run_screen = st.button("🔍 스크리닝 실행", type="primary")

if run_screen:
    screen_conditions = {
        "rsi_enabled": cond_rsi_enabled,
        "rsi_range": rsi_range,
        "macd_golden": cond_macd_golden,
        "macd_bull": cond_macd_bull,
        "ma_align_up": cond_ma_align_up,
        "ma_cross_choice": ma_cross_choice,
        "price_ma_choice": price_ma_choice,
        "adx_enabled": cond_adx_enabled,
        "adx_threshold": adx_threshold,
        "di_positive": cond_di_positive,
        "volume_surge": cond_volume_surge,
        "obv_bull": cond_obv_bull,
        "cmf_enabled": cond_cmf_enabled,
        "cmf_threshold": cmf_threshold,
        "bb_choice": bb_choice,
        "score_enabled": cond_score_enabled,
        "score_threshold": score_threshold,
        "scan_all": scan_all
    }

    has_any_condition = any([
        cond_rsi_enabled, cond_macd_golden, cond_macd_bull, cond_ma_align_up,
        ma_cross_choice != "사용안함", price_ma_choice != "사용안함",
        cond_adx_enabled, cond_di_positive, cond_volume_surge, cond_obv_bull,
        cond_cmf_enabled, bb_choice != "사용안함", cond_score_enabled
    ])

    if not has_any_condition:
        st.warning("최소 1개 이상의 조건을 선택해주세요.")
    else:
        with st.spinner("스크리닝 대상 종목 리스트를 불러오는 중입니다..."):
            universe = build_screening_universe(universe_choice, custom_universe_text)

        if not universe:
            if universe_choice in ("코스피 전체", "코스닥 전체", "코스피+코스닥 전체", "코넥스 전체", "국내 전체(코스피+코스닥+코넥스)"):
                st.error(
                    "국내 종목 리스트를 불러오지 못했습니다. "
                    "pykrx와 네이버 시가총액 fallback이 모두 실패했습니다. 잠시 후 다시 시도하거나 직접 입력을 사용해주세요."
                )
            elif universe_choice == "미국 S&P500":
                st.error("S&P500 종목 리스트를 불러오지 못했습니다.")
                st.code(
                    "# 터미널에서 아래 명령어로 네트워크 연결을 확인해보세요:\n"
                    'python -c "import requests; r=requests.get(\'https://raw.githubusercontent.com/datasets/s-and-p-500-companies/main/data/constituents.csv\', timeout=10); print(r.status_code, len(r.text))"',
                    language="bash"
                )
            elif universe_choice == "미국 나스닥·NYSE 전체":
                st.error("나스닥·NYSE 종목 리스트를 불러오지 못했습니다.")
                st.code(
                    "# 터미널에서 아래 명령어로 확인해보세요:\n"
                    'python -c "import requests; r=requests.get(\'https://ftp.nasdaqtrader.com/dynamic/SymDir/nasdaqlisted.txt\', timeout=10); print(r.status_code, len(r.text))"',
                    language="bash"
                )
            else:
                st.error("스크리닝 대상 종목 리스트를 불러오지 못했습니다. 입력하신 종목코드를 다시 확인해주세요.")
        else:
            total_universe_count = len(universe)
            if not scan_all:
                universe = universe[:int(max_scan)]

            st.caption(f"불러온 종목 리스트: {total_universe_count}개 / 실제 스캔 대상: {len(universe)}개")
            if scan_all and len(universe) > 1000:
                st.info("전체 스캔은 종목 수가 많아 시간이 오래 걸릴 수 있습니다. 중간에 멈추면 전체 스캔을 끄고 최대 스캔 종목 수를 줄여서 다시 실행해보세요.")

            progress_bar = st.progress(0)
            status_text = st.empty()
            matched_rows = []
            error_items = []
            scanned_count = 0
            error_count = 0

            for i, tk in enumerate(universe):
                tk = normalize_ticker(tk)
                display_name = get_display_name(tk)
                status_text.text(f"스캔 중... ({i + 1}/{len(universe)}) {display_name} ({tk})")
                progress_bar.progress((i + 1) / len(universe))

                try:
                    df_s, source_s = load_stock_data(tk, scan_period)

                    if df_s.empty or len(df_s) < 30:
                        continue

                    df_s = add_indicators(df_s)
                    scanned_count += 1

                    if passes_screen_conditions(df_s, screen_conditions):
                        matched_rows.append(build_screen_result_row(tk, df_s, source_s))

                except Exception as e:
                    error_count += 1
                    error_items.append({"종목명": display_name, "종목코드": tk, "오류": str(e)[:120]})
                    continue

            progress_bar.empty()
            status_text.empty()

            st.caption(f"총 {len(universe)}개 대상 중 {scanned_count}개 정상 스캔 / {error_count}개 오류 또는 데이터 부족")

            if error_items:
                with st.expander("오류 종목 보기"):
                    st.dataframe(pd.DataFrame(error_items), use_container_width=True)

            if matched_rows:
                result_df = pd.DataFrame(matched_rows)
                result_df = result_df.sort_values("점수", ascending=False)

                render_metric_row([
                    metric_card_html("스캔 대상", f"{len(universe)}개"),
                    metric_card_html("조건 충족 종목", f"{len(result_df)}개"),
                    metric_card_html("평균 점수", f"{result_df['점수'].mean():.1f}점")
                ])

                st.dataframe(style_summary_table(result_df), use_container_width=True)

                csv_screen = result_df.to_csv(index=False).encode("utf-8-sig")
                st.download_button(
                    "스크리닝 결과 CSV 다운로드",
                    data=csv_screen,
                    file_name="screening_result.csv",
                    mime="text/csv"
                )
            else:
                st.warning("조건에 맞는 종목을 찾지 못했습니다. 조건을 완화하거나 스캔 대상을 늘려보세요.")


# -----------------------------
# 최근 검색 20개 요약표
# -----------------------------
st.markdown("---")
st.markdown("## 최근 검색 20개 종목 요약표")

recent_tickers = load_recent_tickers()

if not recent_tickers:
    st.info("아직 저장된 최근 검색 종목이 없습니다. 종목을 검색하면 여기에 자동 저장됩니다.")
else:
    st.markdown("""
<span class="status-badge positive">긍정 신호</span>&nbsp;&nbsp;
<span class="status-badge negative">부정 신호</span>&nbsp;&nbsp;
<span class="status-badge neutral">중립</span>
""", unsafe_allow_html=True)
    st.caption("최근 검색한 종목 최대 20개를 저장하고, 각 종목의 주요 보조지표를 요약합니다.")

    if st.button("최근 20개 요약표 새로고침"):
        st.cache_data.clear()

    with st.spinner("최근 검색 종목 요약표를 불러오는 중입니다..."):
        summary_df = build_recent_summary(recent_tickers)

    st.dataframe(style_summary_table(summary_df), use_container_width=True)

    csv = summary_df.to_csv(index=False).encode("utf-8-sig")

    st.download_button(
        label="요약표 CSV 다운로드",
        data=csv,
        file_name="recent_stock_summary.csv",
        mime="text/csv"
    )


st.caption("※ 이 도구는 보조지표 기반 참고용 분석기이며, 매수·매도 추천이 아닙니다.")
