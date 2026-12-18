#!/usr/bin/env python3
"""
台股選股小幫手 - 盤後公開資料抓取與指標計算腳本
資料來源：台灣證券交易所公開 API（TWSE OpenAPI）與 FinMind 公開資料
本腳本僅整理公開資訊，不涉及任何券商連線或下單行為。
"""

import json
import os
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

import requests

TZ_TAIPEI = timezone(timedelta(hours=8))
FINMIND_URL = "https://api.finmindtrade.com/api/v4/data"
FINMIND_TOKEN = os.environ.get("FINMIND_TOKEN", "").strip()

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36",
    "Accept": "application/json, text/plain, */*",
}


def safe_float(val: Any) -> Optional[float]:
    if val is None:
        return None
    if isinstance(val, (int, float)):
        return float(val)
    s = str(val).strip().replace(",", "").replace("+", "").replace("%", "")
    if not s or s in ("-", "--", "---", "N/A", "NaN", "X0.00"):
        return None
    try:
        return float(s)
    except ValueError:
        return None


def get_json(url: str, params: Optional[Dict[str, Any]] = None, timeout: int = 25) -> Any:
    try:
        resp = requests.get(url, params=params, headers=HEADERS, timeout=timeout)
        resp.raise_for_status()
        return resp.json()
    except requests.exceptions.SSLError:
        # 台灣證交所 OpenAPI 偶發憑證鏈問題時降級重試
        resp = requests.get(url, params=params, headers=HEADERS, timeout=timeout, verify=False)
        resp.raise_for_status()
        return resp.json()


def finmind_get(dataset: str, data_id: Optional[str] = None, start_date: str = "") -> List[Dict[str, Any]]:
    params: Dict[str, Any] = {"dataset": dataset}
    if data_id:
        params["data_id"] = data_id
    if start_date:
        params["start_date"] = start_date
    if FINMIND_TOKEN:
        params["token"] = FINMIND_TOKEN
    try:
        data = get_json(FINMIND_URL, params=params, timeout=30)
        time.sleep(0.35)  # 友善間隔，避免觸發免費版頻率限制
        if isinstance(data, dict) and data.get("status") == 200:
            return data.get("data", [])
    except Exception as e:
        print(f"[WARN] FinMind {dataset} ({data_id}) failed: {e}")
    return []


def compute_ma(values: List[float], period: int) -> List[Optional[float]]:
    out: List[Optional[float]] = []
    running = 0.0
    for i, v in enumerate(values):
        running += v
        if i >= period:
            running -= values[i - period]
        if i >= period - 1:
            out.append(round(running / period, 2))
        else:
            out.append(None)
    return out


def compute_kd(highs: List[float], lows: List[float], closes: List[float], period: int = 9):
    k_list: List[Optional[float]] = []
    d_list: List[Optional[float]] = []
    k = 50.0
    d = 50.0
    for i in range(len(closes)):
        if i < period - 1:
            k_list.append(None)
            d_list.append(None)
            continue
        h_n = max(highs[i - period + 1 : i + 1])
        l_n = min(lows[i - period + 1 : i + 1])
        if h_n == l_n:
            rsv = 50.0
        else:
            rsv = (closes[i] - l_n) / (h_n - l_n) * 100.0
        k = (2.0 / 3.0) * k + (1.0 / 3.0) * rsv
        d = (2.0 / 3.0) * d + (1.0 / 3.0) * k
        k_list.append(round(k, 1))
        d_list.append(round(d, 1))
    return k_list, d_list


def compute_backtest(dates: List[str], closes: List[float], ma5: List[Optional[float]], ma20: List[Optional[float]]):
    """近一年策略回測：5 日均線在 20 日均線上面就持有，跌到下面就空手（收盤確認、隔天起算）"""
    if len(dates) < 40:
        return None
    end_date = datetime.strptime(dates[-1], "%Y-%m-%d")
    start_cutoff = (end_date - timedelta(days=365)).strftime("%Y-%m-%d")

    start_idx = 0
    for i, dt in enumerate(dates):
        if dt >= start_cutoff and ma5[i] is not None and ma20[i] is not None:
            start_idx = i
            break
    else:
        return None

    if len(dates) - start_idx < 15:
        return None

    strat_eq = 1.0
    bh_eq = 1.0
    strat_peak = 1.0
    bh_peak = 1.0
    strat_mdd = 0.0
    bh_mdd = 0.0

    holding = False
    trades = 0
    hold_days = 0
    total_days = 0

    series = []
    for i in range(start_idx, len(dates)):
        if i > start_idx:
            total_days += 1
            prev_close = closes[i - 1]
            daily_ret = (closes[i] / prev_close - 1.0) if prev_close else 0.0
            bh_eq *= (1.0 + daily_ret)
            if holding:
                strat_eq *= (1.0 + daily_ret)
                hold_days += 1

            strat_peak = max(strat_peak, strat_eq)
            bh_peak = max(bh_peak, bh_eq)
            strat_mdd = min(strat_mdd, (strat_eq - strat_peak) / strat_peak * 100.0)
            bh_mdd = min(bh_mdd, (bh_eq - bh_peak) / bh_peak * 100.0)

        # 當日收盤確認訊號，隔日起生效
        sig = (ma5[i] is not None and ma20[i] is not None and ma5[i] > ma20[i])
        if i > start_idx and sig != holding:
            trades += 1
        elif i == start_idx and sig:
            trades += 1
        holding = sig

        series.append({
            "date": dates[i],
            "strategy_pct": round((strat_eq - 1.0) * 100.0, 2),
            "buy_hold_pct": round((bh_eq - 1.0) * 100.0, 2),
        })

    return {
        "start_date": dates[start_idx],
        "end_date": dates[-1],
        "trades": trades,
        "hold_ratio_pct": round((hold_days / total_days) * 100.0, 1) if total_days else 0.0,
        "strategy_return_pct": round((strat_eq - 1.0) * 100.0, 2),
        "strategy_mdd_pct": round(strat_mdd, 2),
        "buy_hold_return_pct": round((bh_eq - 1.0) * 100.0, 2),
        "buy_hold_mdd_pct": round(bh_mdd, 2),
        "series": series,
    }


def fetch_twse_overview() -> Dict[str, Any]:
    """抓取證交所大盤收盤、全市場當日行情與本益比/殖利率"""
    market_index = {}
    stock_quotes: Dict[str, Dict[str, Any]] = {}
    valuations: Dict[str, Dict[str, Any]] = {}

    # 1. 大盤每日收盤行情（FMTQIK）
    try:
        fmtqik = get_json("https://openapi.twse.com.tw/v1/exchangeReport/FMTQIK")
        if isinstance(fmtqik, list) and fmtqik:
            latest = fmtqik[-1]
            roc_date = str(latest.get("Date", "")).strip()  # e.g. "1151216"
            iso_date = ""
            if len(roc_date) == 7 and roc_date.isdigit():
                iso_date = f"{int(roc_date[:3]) + 1911:04d}-{roc_date[3:5]}-{roc_date[5:7]}"
            taiex = safe_float(latest.get("TAIEX"))
            change = safe_float(latest.get("Change"))
            trade_val = safe_float(latest.get("TradeValue"))  # 元
            prev = (taiex - change) if (taiex is not None and change is not None) else None
            chg_pct = round((change / prev) * 100.0, 2) if (prev and change is not None) else None
            market_index = {
                "date": iso_date,
                "close": taiex,
                "change": change,
                "change_pct": chg_pct,
                "turnover_billion": round(trade_val / 1e8, 0) if trade_val else None,
                "source": "證交所每日收盤行情（MI_INDEX / FMTQIK）",
            }
    except Exception as e:
        print(f"[WARN] TWSE FMTQIK failed: {e}")

    # 2. 全市場當日收盤價（STOCK_DAY_ALL）
    try:
        rows = get_json("https://openapi.twse.com.tw/v1/exchangeReport/STOCK_DAY_ALL")
        if isinstance(rows, list):
            for r in rows:
                code = str(r.get("Code", "")).strip()
                if not code:
                    continue
                close = safe_float(r.get("ClosingPrice"))
                change = safe_float(r.get("Change"))
                vol = safe_float(r.get("TradeVolume"))
                prev = (close - change) if (close is not None and change is not None) else None
                chg_pct = round((change / prev) * 100.0, 2) if (prev and prev > 0 and change is not None) else None
                stock_quotes[code] = {
                    "code": code,
                    "name": str(r.get("Name", "")).strip(),
                    "close": close,
                    "change": change,
                    "change_pct": chg_pct,
                    "volume_lots": round(vol / 1000.0) if vol is not None else None,
                }
    except Exception as e:
        print(f"[WARN] TWSE STOCK_DAY_ALL failed: {e}")

    # 3. 本益比與殖利率（BWIBBU_ALL）
    try:
        rows = get_json("https://openapi.twse.com.tw/v1/exchangeReport/BWIBBU_ALL")
        if isinstance(rows, list):
            for r in rows:
                code = str(r.get("Code", "")).strip()
                if not code:
                    continue
                valuations[code] = {
                    "pe": safe_float(r.get("PEratio")),
                    "yield": safe_float(r.get("DividendYield")),
                    "pb": safe_float(r.get("PBratio")),
                }
    except Exception as e:
        print(f"[WARN] TWSE BWIBBU_ALL failed: {e}")

    return {"market_index": market_index, "quotes": stock_quotes, "valuations": valuations}


def fetch_market_sentiment(start_date: str) -> Dict[str, Any]:
    """抓取大盤融資餘額與外資台指期未平倉（對應圖 1 盤後籌碼需求）"""
    sentiment: Dict[str, Any] = {
        "margin_balance_billion": None,
        "margin_diff_billion": None,
        "margin_date": None,
        "foreign_futures_oi": None,
        "foreign_futures_date": None,
    }

    # 大盤融資餘額（千元 -> 億元）
    margin_rows = finmind_get("TaiwanStockTotalMarginPurchaseShortSale", start_date=start_date)
    money_rows = [r for r in margin_rows if r.get("name") == "MarginPurchaseMoney"]
    if money_rows:
        last = money_rows[-1]
        today_bal = safe_float(last.get("TodayBalance"))
        yest_bal = safe_float(last.get("YesBalance"))
        if today_bal is not None:
            sentiment["margin_balance_billion"] = round(today_bal / 100000.0, 2)
            sentiment["margin_date"] = last.get("date")
            if yest_bal is not None:
                sentiment["margin_diff_billion"] = round((today_bal - yest_bal) / 100000.0, 2)

    # 外資台指期淨未平倉口數
    fut_rows = finmind_get("TaiwanFuturesInstitutionalInvestors", data_id="TX", start_date=start_date)
    foreign_rows = [
        r for r in fut_rows
        if "foreign" in str(r.get("institutional_investors", "")).lower()
        or "外資" in str(r.get("institutional_investors", ""))
    ]
    if foreign_rows:
        last = foreign_rows[-1]
        oi = safe_float(last.get("open_interest_balance_volume"))
        if oi is not None:
            sentiment["foreign_futures_oi"] = int(round(oi))
            sentiment["foreign_futures_date"] = last.get("date")

    return sentiment


def build_stock_detail(code: str, fallback_name: str, twse_quote: Dict[str, Any], twse_val: Dict[str, Any], now_taipei: datetime) -> Optional[Dict[str, Any]]:
    start_price = (now_taipei - timedelta(days=520)).strftime("%Y-%m-%d")
    start_inst = (now_taipei - timedelta(days=50)).strftime("%Y-%m-%d")
    start_eps = (now_taipei - timedelta(days=560)).strftime("%Y-%m-%d")

    price_rows = finmind_get("TaiwanStockPrice", data_id=code, start_date=start_price)
    if not price_rows:
        print(f"[WARN] No FinMind price data for {code}")
        return None

    # 確保依日期排序
    price_rows.sort(key=lambda x: x.get("date", ""))
    dates = [r["date"] for r in price_rows]
    opens = [safe_float(r.get("open")) or 0.0 for r in price_rows]
    highs = [safe_float(r.get("max")) or 0.0 for r in price_rows]
    lows = [safe_float(r.get("min")) or 0.0 for r in price_rows]
    closes = [safe_float(r.get("close")) or 0.0 for r in price_rows]
    vols = [round((safe_float(r.get("Trading_Volume")) or 0.0) / 1000.0) for r in price_rows]

    ma5 = compute_ma(closes, 5)
    ma20 = compute_ma(closes, 20)
    ma60 = compute_ma(closes, 60)
    k_vals, d_vals = compute_kd(highs, lows, closes, 9)

    latest_close = closes[-1]
    prev_close = closes[-2] if len(closes) >= 2 else latest_close
    latest_change = round(latest_close - prev_close, 2)
    latest_change_pct = round((latest_change / prev_close) * 100.0, 2) if prev_close else 0.0

    # 若證交所當日資料與 FinMind 最新日一致或更新，補齊名稱與評價
    name = twse_quote.get("name") or fallback_name or code
    pe = twse_val.get("pe")
    div_yield = twse_val.get("yield")

    # 近半年 K 線（約 125 個交易日）
    kline_count = min(130, len(dates))
    kline = []
    for i in range(len(dates) - kline_count, len(dates)):
        kline.append({
            "date": dates[i],
            "open": opens[i],
            "close": closes[i],
            "low": lows[i],
            "high": highs[i],
            "vol": vols[i],
            "ma20": ma20[i],
            "ma60": ma60[i],
        })

    # 三大法人近 20 個交易日買賣超（張）
    inst_rows = finmind_get("TaiwanStockInstitutionalInvestorsBuySell", data_id=code, start_date=start_inst)
    inst_by_date: Dict[str, Dict[str, float]] = {}
    for r in inst_rows:
        dt = r.get("date")
        if not dt:
            continue
        bucket = inst_by_date.setdefault(dt, {"foreign": 0.0, "trust": 0.0, "dealer": 0.0})
        net_lots = ((safe_float(r.get("buy")) or 0.0) - (safe_float(r.get("sell")) or 0.0)) / 1000.0
        inv_name = str(r.get("name", ""))
        if inv_name in ("Foreign_Investor", "Foreign_Dealer_Self"):
            bucket["foreign"] += net_lots
        elif inv_name == "Investment_Trust":
            bucket["trust"] += net_lots
        elif inv_name in ("Dealer_self", "Dealer_Hedging"):
            bucket["dealer"] += net_lots

    inst_dates = sorted(inst_by_date.keys())[-20:]
    inst_series = []
    for dt in inst_dates:
        b = inst_by_date[dt]
        inst_series.append({
            "date": dt,
            "foreign": int(round(b["foreign"])),
            "trust": int(round(b["trust"])),
            "dealer": int(round(b["dealer"])),
        })

    foreign_5d = sum(x["foreign"] for x in inst_series[-5:])
    foreign_20d = sum(x["foreign"] for x in inst_series)
    trust_20d = sum(x["trust"] for x in inst_series)
    dealer_20d = sum(x["dealer"] for x in inst_series)

    # 近四季 EPS
    eps_list = []
    if not code.startswith("00"):
        fin_rows = finmind_get("TaiwanStockFinancialStatements", data_id=code, start_date=start_eps)
        eps_rows = [r for r in fin_rows if r.get("type") == "EPS"]
        eps_rows.sort(key=lambda x: x.get("date", ""))
        for r in eps_rows[-4:]:
            dt = str(r.get("date", ""))
            eps_list.append({
                "period": dt[:7],
                "value": round(safe_float(r.get("value")) or 0.0, 2),
            })

    # 策略回測
    backtest = compute_backtest(dates, closes, ma5, ma20)

    latest_ma20 = ma20[-1]
    latest_ma60 = ma60[-1]
    latest_k = k_vals[-1]
    latest_d = d_vals[-1]
    below_ma60 = (latest_ma60 is not None and latest_close < latest_ma60)

    # 白話整理（只陳述客觀資料）
    summary = []
    if latest_ma60 is not None:
        pos = "跌破" if below_ma60 else "站上"
        ma20_txt = f"，20 日均線在 {latest_ma20:,.2f} 元" if latest_ma20 is not None else ""
        summary.append(f"{name}最新收盤 {latest_close:,.2f} 元，{pos} 60 日均線（季線 {latest_ma60:,.2f} 元）{ma20_txt}。")
    else:
        summary.append(f"{name}最新收盤 {latest_close:,.2f} 元。")

    f_dir = "買超" if foreign_20d >= 0 else "賣超"
    t_dir = "買超" if trust_20d >= 0 else "賣超"
    summary.append(f"近 {len(inst_series)} 個交易日外資合計{f_dir} {abs(foreign_20d):,} 張，投信合計{t_dir} {abs(trust_20d):,} 張。")

    if pe is not None and div_yield is not None:
        eps_sum = round(sum(x["value"] for x in eps_list), 2) if eps_list else None
        eps_txt = f"，近四季 EPS 合計 {eps_sum:.2f} 元" if eps_sum is not None else ""
        summary.append(f"本益比 {pe:.2f} 倍、殖利率 {div_yield:.2f}%{eps_txt}。")
    else:
        kd_txt = f"目前日 KD 的 K 值為 {latest_k:.1f}、D 值為 {latest_d:.1f}。" if (latest_k is not None and latest_d is not None) else ""
        summary.append(f"本檔為 ETF 或證交所未提供本益比／殖利率欄位。{kd_txt}")

    return {
        "code": code,
        "name": name,
        "date": dates[-1],
        "close": latest_close,
        "change": latest_change,
        "change_pct": latest_change_pct,
        "pe": pe,
        "yield": div_yield,
        "ma20": latest_ma20,
        "ma60": latest_ma60,
        "below_ma60": below_ma60,
        "k": latest_k,
        "d": latest_d,
        "foreign_5d": foreign_5d,
        "foreign_20d": foreign_20d,
        "trust_20d": trust_20d,
        "dealer_20d": dealer_20d,
        "eps": eps_list,
        "kline": kline,
        "institutional": inst_series,
        "summary": summary,
        "backtest": backtest,
    }


def main():
    now_taipei = datetime.now(TZ_TAIPEI)
    with open("config.json", "r", encoding="utf-8") as f:
        config = json.load(f)

    print(f"[INFO] Start updating Taiwan stock data at {now_taipei.strftime('%Y-%m-%d %H:%M:%S')} (Taipei)")
    twse = fetch_twse_overview()
    market_index = twse["market_index"]

    # 若證交所 FMTQIK 未取得大盤，改由 FinMind TAIEX 補齊
    if not market_index.get("close"):
        taiex_rows = finmind_get("TaiwanStockPrice", data_id="TAIEX", start_date=(now_taipei - timedelta(days=20)).strftime("%Y-%m-%d"))
        if taiex_rows:
            taiex_rows.sort(key=lambda x: x.get("date", ""))
            last = taiex_rows[-1]
            prev = taiex_rows[-2] if len(taiex_rows) >= 2 else last
            c = safe_float(last.get("close")) or 0.0
            p = safe_float(prev.get("close")) or c
            chg = round(c - p, 2)
            market_index = {
                "date": last.get("date"),
                "close": c,
                "change": chg,
                "change_pct": round((chg / p) * 100.0, 2) if p else 0.0,
                "turnover_billion": round((safe_float(last.get("Trading_money")) or 0.0) / 1e8, 0),
                "source": "FinMind 大盤行情（TAIEX）",
            }

    sentiment = fetch_market_sentiment((now_taipei - timedelta(days=25)).strftime("%Y-%m-%d"))

    tracked_details: Dict[str, Any] = {}
    for item in config.get("tracked_stocks", []):
        code = str(item["code"]).strip()
        name = item.get("name", code)
        print(f"[INFO] Fetching detail for {code} {name} ...")
        detail = build_stock_detail(
            code=code,
            fallback_name=name,
            twse_quote=twse["quotes"].get(code, {}),
            twse_val=twse["valuations"].get(code, {}),
            now_taipei=now_taipei,
        )
        if detail:
            tracked_details[code] = detail

    # 整理全市場簡易篩選池（結合 TWSE 當日收盤與本益比／殖利率）
    screener_pool = []
    for code, q in twse["quotes"].items():
        if q.get("close") is None:
            continue
        val = twse["valuations"].get(code, {})
        td = tracked_details.get(code)
        screener_pool.append({
            "code": code,
            "name": q["name"],
            "close": q["close"],
            "change_pct": q["change_pct"],
            "volume_lots": q["volume_lots"],
            "pe": val.get("pe"),
            "yield": val.get("yield"),
            "has_detail": td is not None,
            "below_ma60": td["below_ma60"] if td else None,
            "k": td["k"] if td else None,
            "foreign_5d": td["foreign_5d"] if td else None,
        })

    # 若證交所全市場當日未回傳（如維護時段），至少保留已追蹤個股
    if not screener_pool:
        for code, td in tracked_details.items():
            screener_pool.append({
                "code": code,
                "name": td["name"],
                "close": td["close"],
                "change_pct": td["change_pct"],
                "volume_lots": td["kline"][-1]["vol"] if td["kline"] else None,
                "pe": td["pe"],
                "yield": td["yield"],
                "has_detail": True,
                "below_ma60": td["below_ma60"],
                "k": td["k"],
                "foreign_5d": td["foreign_5d"],
            })

    # 依成交量排序，方便選股篩選預設呈現熱門標的
    screener_pool.sort(key=lambda x: (x.get("volume_lots") or 0), reverse=True)

    data_date = market_index.get("date")
    if not data_date and tracked_details:
        data_date = next(iter(tracked_details.values())).get("date")

    output = {
        "is_sample": False,
        "data_date": data_date or now_taipei.strftime("%Y-%m-%d"),
        "updated_at": now_taipei.strftime("%m/%d %H:%M（台北時間）"),
        "default_watchlist": config.get("default_watchlist", ["2330", "0050", "0056"]),
        "market_index": market_index,
        "sentiment": sentiment,
        "stocks": tracked_details,
        "screener_pool": screener_pool,
    }

    os.makedirs("data", exist_ok=True)
    with open("data/market_data.json", "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, separators=(",", ":"))

    print(f"[INFO] Done! Saved data/market_data.json with {len(tracked_details)} detailed stocks and {len(screener_pool)} screener rows.")


if __name__ == "__main__":
    main()
