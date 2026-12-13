
import json
import re
import time
import os
import urllib.request
import urllib.error
from concurrent.futures import ThreadPoolExecutor, as_completed

BASE = "https://cdn.tsetmc.com/api"
MAX_SYMBOLS = 700
WORKERS = 16
TIMEOUT = 12
RETRIES = 1

HEADERS = {
    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/130 Safari/537.36",
    "Referer": "https://www.tsetmc.com/",
    "Accept": "application/json, text/plain, */*"
}


def log(*args):
    print(*args, flush=True)


def get_json(url):
    last_error = None

    for attempt in range(RETRIES + 1):
        try:
            req = urllib.request.Request(url, headers=HEADERS)

            with urllib.request.urlopen(req, timeout=TIMEOUT) as response:
                return json.loads(response.read().decode("utf-8"))

        except Exception as error:
            last_error = error
            if attempt < RETRIES:
                time.sleep(0.7)

    raise last_error


def find_records(data, required_fields):
    """پیدا کردن فهرست رکوردها بدون وابستگی به نام کلید API."""

    found = []

    def walk(obj):
        if isinstance(obj, dict):
            for value in obj.values():
                walk(value)

        elif isinstance(obj, list):
            if obj and isinstance(obj[0], dict):
                sample = obj[:10]
                if any(
                    all(field in row for field in required_fields)
                    for row in sample
                ):
                    found.extend(obj)
                    return

            for value in obj:
                walk(value)

    walk(data)
    return found


def number(value):
    try:
        return float(str(value or 0).replace(",", ""))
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
    s = re.sub(r"[\u200c\s]+", "", str(symbol or ""))
    s = s.replace("ي", "ی").replace("ك", "ک")

    if s.startswith("ض"):
        return True

    if s.startswith("ط") and re.search(r"\d+$", s):
        return True

    if re.search(r"ح\d*$", s):
        return True

    return False


def load_history(item):
    code = str(item.get("insCode", "")).strip()

    if not code:
        return {"error": "شناسه خالی"}

    try:
        data = get_json(
            BASE + "/ClosingPrice/GetClosingPriceDailyList/"
            + code + "/35"
        )

        rows = find_records(
            data,
            ["dEven", "qTotTran5J", "pClosing"]
        )

        if not rows:
            return None

        rows.sort(
            key=lambda row: int(number(row.get("dEven"))),
            reverse=True
        )

        if len(rows) < 31:
            return None

        today = rows[0]

        volume = number(today.get("qTotTran5J"))
        turnover = number(today.get("qTotCap"))
        close = number(today.get("pClosing"))

        if volume <= 0 or close <= 0:
            return None

        previous = [
            number(row.get("qTotTran5J"))
            for row in rows[1:31]
        ]

        average = sum(previous) / len(previous)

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
        return {
            "error": code,
            "message": str(error)[:150]
        }


def main():
    start = time.time()

    log("شروع اسکن بورس ایران")

    # مرحله اول: دریافت فهرست بازار
    log("1- دریافت فهرست بازار...")

    market_url = (
        BASE + "/ClosingPrice/GetMarketWatch"
        "?market=0&paperTypes[0]=1&paperTypes[1]=2"
        "&paperTypes[2]=3&paperTypes[3]=4"
        "&paperTypes[4]=5&paperTypes[5]=6"
        "&paperTypes[6]=7&paperTypes[7]=8"
        "&paperTypes[8]=9&showTraded=false"
        "&withBestLimits=false&hEven=0&RefID=0"
    )

    market_data = get_json(market_url)

    records = (
        market_data.get("marketwatch", [])
        if isinstance(market_data, dict)
        else market_data
    )

    if not isinstance(records, list) or not records:
        raise RuntimeError(
            "فهرست بازار خالی است؛ فایل قبلی حفظ شد."
        )

    log("تعداد رکوردهای بازار:", len(records))

    # مرحله دوم: حذف موارد غیرمجاز و انتخاب 700 نماد
    unique = {}
    excluded = 0

    for item in records:
        code = str(item.get("insCode", "")).strip()
        symbol = get_symbol(item)

        turnover = number(
            item.get("qtc") or item.get("qTotCap")
        )

        if not code or not symbol or turnover <= 0:
            continue

        if is_right_or_option(symbol):
            excluded += 1
            continue

        item["_turnover"] = turnover
        unique[code] = item

    instruments = list(unique.values())

    instruments.sort(
        key=lambda item: item["_turnover"],
        reverse=True
    )

    selected = instruments[:MAX_SYMBOLS]

    log("حق‌تقدم و اختیار حذف‌شده:", excluded)
    log("نمادهای باقی‌مانده:", len(instruments))
    log("نمادهای منتخب:", len(selected))

    if not selected:
        raise RuntimeError(
            "نماد منتخب وجود ندارد؛ فایل قبلی حفظ شد."
        )

    # مرحله سوم: دریافت تاریخچه به صورت موازی
    log("2- دریافت تاریخچه معاملات...")

    candidates = []
    errors = 0
    completed = 0

    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        futures = [
            pool.submit(load_history, item)
            for item in selected
        ]

        for future in as_completed(futures):
            completed += 1

            try:
                result = future.result()

                if result and "error" in result:
                    errors += 1

                elif result:
                    candidates.append(result)

            except Exception:
                errors += 1

            if completed % 50 == 0 or completed == len(selected):
                elapsed = int(time.time() - start)
                log(
                    "پیشرفت:",
                    completed,
                    "/",
                    len(selected),
                    "| دارای سابقه:",
                    len(candidates),
                    "| خطا:",
                    errors,
                    "| زمان:",
                    elapsed,
                    "ثانیه"
                )

    log("3- دریافت اطلاعات حقیقی و حقوقی...")

    # مرحله چهارم: دریافت یک‌باره اطلاعات مشتریان
    client_data = get_json(
        BASE + "/ClientType/GetClientTypeAll"
    )

    clients = find_records(
        client_data,
        [
            "buy_I_Volume",
            "sell_I_Volume",
            "buy_CountI",
            "sell_CountI"
        ]
    )

    if not clients:
        raise RuntimeError(
            "ساختار اطلاعات حقیقی و حقوقی شناسایی نشد؛ "
            "فایل قبلی حفظ شد."
        )

    client_map = {}

    for row in clients:
        code = str(row.get("insCode", "")).strip()
        if code:
            client_map[code] = row

    log("تعداد اطلاعات حقیقی/حقوقی:", len(client_map))

    # مرحله پنجم: محاسبه فیلترها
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

        buyer_power = (
            (buy / buy_count) / (sell / sell_count)
        )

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
        key=lambda row: (
            row["net_real_money"],
            row["buyer_power"]
        ),
        reverse=True
    )

    # مرحله ششم: ذخیره امن خروجی
    output = {
        "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "universe_found": len(instruments),
        "active_with_history": len(candidates),
        "selected_for_scan": len(selected),
        "max_symbols": MAX_SYMBOLS,
        "scanned": completed,
        "matched": len(results),
        "errors": errors,
        "excluded_rights_and_options": True,
        "funds_included": True,
        "workers": WORKERS,
        "elapsed_seconds": round(time.time() - start),
        "selection_method": (
            "700 نماد با بیشترین ارزش معاملات؛ "
            "حفظ صندوق‌ها؛ حذف حق‌تقدم و اختیار"
        ),
        "stocks": results
    }

    temporary_file = "data.tmp"

    with open(temporary_file, "w", encoding="utf-8") as file:
        json.dump(output, file, ensure_ascii=False, indent=2)

    os.replace(temporary_file, "data.json")

    log("--------------------------------")
    log("اسکن تمام شد")
    log("نمادهای منتخب:", len(selected))
    log("دارای سابقه:", len(candidates))
    log("واجد شرایط:", len(results))
    log("خطاها:", errors)
    log("زمان کل:", round(time.time() - start), "ثانیه")


if __name__ == "__main__":
    main()
