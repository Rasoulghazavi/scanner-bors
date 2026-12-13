
import json
import re
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

BASE = "https://cdn.tsetmc.com/api"
MAX_SYMBOLS = 700
WORKERS = 8

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/130 Safari/537.36",
    "Referer": "https://www.tsetmc.com/",
    "Accept": "application/json, text/plain, */*"
}


def get_json(url):
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=30) as r:
                return json.loads(r.read().decode("utf-8"))
        except Exception:
            if attempt == 2:
                raise
            time.sleep(2 * (attempt + 1))


def get_list(data, key):
    if isinstance(data, dict):
        value = data.get(key, [])
        return value if isinstance(value, list) else []
    return data if isinstance(data, list) else []


def number(value):
    try:
        return float(value or 0)
    except (ValueError, TypeError):
        return 0.0


def get_symbol(item):
    return str(
        item.get("lva")
        or item.get("lVal18AFC")
        or item.get("lvc")
        or ""
    ).strip()


def is_right_or_option(symbol):
    """
    حذف حق‌تقدم و اختیار معامله
    صندوق‌ها حذف نمی‌شوند.
    """
    s = re.sub(r"[\u200c\s]+", "", str(symbol or ""))
    s = s.replace("ي", "ی").replace("ك", "ک")

    # اختیار معامله
    if s.startswith("ض"):
        return True

    if s.startswith("ط") and re.search(r"\d+$", s):
        return True

    # حق‌تقدم
    if re.search(r"ح\d*$", s):
        return True

    return False


def load_history(item):
    code = str(item.get("insCode", ""))

    try:
        data = get_json(
            BASE + "/ClosingPrice/GetClosingPriceDailyList/"
            + code + "/35"
        )

        rows = get_list(data, "closingPriceDaily")

        if not rows:
            return None

        rows.sort(
            key=lambda x: int(x.get("dEven", 0) or 0),
            reverse=True
        )

        if len(rows) < 31:
            return None

        today = rows[0]

        volume = number(today.get("qTotTran5J"))
        turnover = number(today.get("qTotCap"))
        close = number(today.get("pClosing"))

        if volume <= 0 or turnover <= 0 or close <= 0:
            return None

        previous = [
            number(row.get("qTotTran5J"))
            for row in rows[1:31]
        ]

        average = sum(previous) / 30

        if average <= 0:
            return None

        return {
            "symbol": get_symbol(item),
            "code": code,
            "date": today.get("dEven"),
            "volume_ratio": volume / average,
            "turnover": turnover,
            "closing_price": close
        }

    except Exception as error:
        return {"error": code, "message": str(error)}


def main():
    print("دریافت فهرست بازار...")

    market_data = get_json(
        BASE + "/ClosingPrice/GetMarketWatch"
        "?market=0&paperTypes[0]=1&paperTypes[1]=2"
        "&paperTypes[2]=3&paperTypes[3]=4"
        "&paperTypes[4]=5&paperTypes[5]=6"
        "&paperTypes[6]=7&paperTypes[7]=8"
        "&paperTypes[8]=9&showTraded=false"
        "&withBestLimits=false&hEven=0&RefID=0"
    )

    records = get_list(market_data, "marketwatch")

    print("کل رکوردهای بازار:", len(records))

    unique = {}
    excluded = 0

    for item in records:
        code = str(item.get("insCode", "")).strip()
        symbol = get_symbol(item)
        turnover = number(item.get("qtc"))

        if turnover <= 0:
            turnover = number(item.get("qTotCap"))

        if not code or not symbol or turnover <= 0:
            continue

        # حذف حق‌تقدم و اختیار معامله
        if is_right_or_option(symbol):
            excluded += 1
            continue

        # صندوق‌ها در فهرست باقی می‌مانند
        item["_turnover"] = turnover
        unique[code] = item

    instruments = list(unique.values())

    print("حق‌تقدم و اختیار حذف‌شده:", excluded)
    print("نمادهای باقی‌مانده:", len(instruments))

    # انتخاب ۷۰۰ نماد با بیشترین ارزش معاملات
    instruments.sort(
        key=lambda x: x["_turnover"],
        reverse=True
    )

    selected = instruments[:MAX_SYMBOLS]

    print("نمادهای منتخب:", len(selected))
    print("دریافت سابقه معاملات...")

    candidates = []
    errors = 0

    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        jobs = [
            pool.submit(load_history, item)
            for item in selected
        ]

        for i, job in enumerate(as_completed(jobs), 1):
            try:
                result = job.result()

                if result and "error" in result:
                    errors += 1
                elif result:
                    candidates.append(result)

            except Exception as error:
                errors += 1
                print("خطا:", error)

            if i % 100 == 0:
                print("بررسی سابقه:", i, "/", len(selected))

    print("نمادهای دارای سابقه:", len(candidates))
    print("دریافت اطلاعات حقیقی و حقوقی...")

    client_data = get_json(
        BASE + "/ClientType/GetClientTypeAll"
    )

    clients = get_list(client_data, "clientTypeAllDto")

    client_map = {
        str(row.get("insCode")): row
        for row in clients
        if row.get("insCode") is not None
    }

    results = []

    for stock in candidates:
        client = client_map.get(stock["code"])

        if not client:
            continue

        buy = number(client.get("buy_I_Volume"))
        sell = number(client.get("sell_I_Volume"))
        buy_count = number(client.get("buy_CountI"))
        sell_count = number(client.get("sell_CountI"))

        if min(buy_count, sell_count, sell) <= 0:
            continue

        buyer_power = (buy / buy_count) / (sell / sell_count)
        net_volume = buy - sell

        if net_volume <= 0:
            continue

        if stock["volume_ratio"] < 1.5:
            continue

        if buyer_power < 1:
            continue

        net_money = (
            net_volume * stock["closing_price"]
            / 10_000_000_000
        )

        results.append({
            "symbol": stock["symbol"],
            "insCode": stock["code"],
            "date": stock["date"],
            "volume_ratio": round(stock["volume_ratio"], 2),
            "net_real_volume": round(net_volume),
            "net_real_money": round(net_money, 3),
            "buyer_power": round(buyer_power, 2),
            "money_type": "میلیارد تومان، تخمینی"
        })

    results.sort(
        key=lambda x: (
            x["net_real_money"],
            x["buyer_power"]
        ),
        reverse=True
    )

    output = {
        "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "universe_found": len(instruments),
        "active_with_history": len(candidates),
        "selected_for_scan": len(selected),
        "max_symbols": MAX_SYMBOLS,
        "scanned": len(selected),
        "matched": len(results),
        "errors": errors,
        "excluded_rights_and_options": True,
        "funds_included": True,
        "selection_method": "۷۰۰ نماد با بیشترین ارزش معاملات؛ حذف حق‌تقدم و اختیار معامله؛ حفظ صندوق‌ها",
        "stocks": results
    }

    with open("data.json", "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)

    print("--------------------------------")
    print("اسکن تمام شد")
    print("نمادهای بازار:", len(instruments))
    print("نمادهای منتخب:", len(selected))
    print("دارای سابقه:", len(candidates))
    print("واجد شرایط:", len(results))
    print("خطاها:", errors)


if __name__ == "__main__":
    main()
