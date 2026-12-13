
import json
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

BASE = "https://cdn.tsetmc.com/api"
WORKERS = 5
MAX_SYMBOLS = 700

HEADERS = {
    "User-Agent": "Mozilla/5.0",
    "Referer": "https://www.tsetmc.com/"
}


def get_json(url):
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=25) as response:
                return json.loads(response.read().decode("utf-8"))
        except Exception:
            if attempt == 2:
                raise
            time.sleep(2 * (attempt + 1))


def find_records(obj):
    found = []

    if isinstance(obj, list):
        for item in obj:
            if isinstance(item, dict):
                if "insCode" in item:
                    found.append(item)
                else:
                    found.extend(find_records(item))
            elif isinstance(item, list):
                found.extend(find_records(item))

    elif isinstance(obj, dict):
        for value in obj.values():
            if isinstance(value, (dict, list)):
                found.extend(find_records(value))

    return found


def get_symbol(item):
    for key in (
        "lVal18AFC",
        "lVal30",
        "lVal18",
        "lVal14",
        "lva",
        "lvc"
    ):
        value = item.get(key)

        if value and str(value).strip():
            return str(value).strip()

    return ""


def load_history(item):
    code = str(item.get("insCode", ""))

    try:
        history = get_json(
            BASE + "/ClosingPrice/GetClosingPriceDailyList/"
            + code + "/35"
        )

        rows = find_records(history)

        rows.sort(
            key=lambda row: int(row.get("dEven", 0) or 0),
            reverse=True
        )

        if len(rows) < 31:
            return None

        today = rows[0]

        today_volume = float(
            today.get("qTotTran5J", 0) or 0
        )

        turnover = float(
            today.get("qTotCap", 0) or 0
        )

        if today_volume <= 0 or turnover <= 0:
            return None

        past_volumes = [
            float(row.get("qTotTran5J", 0) or 0)
            for row in rows[1:31]
        ]

        average_volume = sum(past_volumes) / 30

        if average_volume <= 0:
            return None

        return {
            "item": item,
            "code": code,
            "symbol": get_symbol(item),
            "date": today.get("dEven"),
            "today_volume": today_volume,
            "average_volume": average_volume,
            "volume_ratio": today_volume / average_volume,
            "turnover": turnover,
            "closing_price": float(
                today.get("pClosing", 0) or 0
            )
        }

    except Exception as error:
        return {
            "error": code,
            "message": str(error)
        }


def add_client_metrics(candidate, client_map):

    client = client_map.get(candidate["code"])

    if not client:
        return None

    buy = float(client.get("buy_I_Volume", 0) or 0)
    sell = float(client.get("sell_I_Volume", 0) or 0)

    buy_count = float(client.get("buy_CountI", 0) or 0)
    sell_count = float(client.get("sell_CountI", 0) or 0)

    if buy_count <= 0 or sell_count <= 0 or sell <= 0:
        return None

    buyer_power = (
        (buy / buy_count) / (sell / sell_count)
    )

    net_volume = buy - sell

    if net_volume <= 0:
        return None

    net_money = (
        net_volume * candidate["closing_price"]
        / 10_000_000_000
    )

    if candidate["volume_ratio"] < 1.5:
        return None

    if buyer_power < 1:
        return None

    return {
        "symbol": candidate["symbol"],
        "insCode": candidate["code"],
        "date": candidate["date"],
        "volume_ratio": round(
            candidate["volume_ratio"], 2
        ),
        "net_real_volume": round(net_volume),
        "net_real_money": round(net_money, 3),
        "buyer_power": round(buyer_power, 2),
        "money_type": "ارزش ریالی تخمینی، میلیارد تومان"
    }


def main():

    print("دریافت فهرست بازار...")

    market = get_json(
        BASE + "/ClosingPrice/GetMarketWatch"
    )

    records = find_records(market)

    print("تعداد رکوردهای استخراج شده:", len(records))

    if records:
        print("کلیدهای اولین رکورد:", list(records[0].keys()))
        print("نمونه نام نماد:", get_symbol(records[0]))

    unique = {}

    for item in records:

        code = str(item.get("insCode", ""))
        symbol = get_symbol(item)

        if code and symbol:
            unique[code] = item

    instruments = list(unique.values())

    print("شناسه‌های یکتا:", len(instruments))
    print("بررسی سابقه معاملات...")

    candidates = []
    errors = 0

    with ThreadPoolExecutor(
        max_workers=WORKERS
    ) as pool:

        jobs = [
            pool.submit(load_history, item)
            for item in instruments
        ]

        for number, job in enumerate(
            as_completed(jobs), 1
        ):

            try:
                result = job.result()

                if result and "error" in result:
                    errors += 1

                elif result:
                    candidates.append(result)

            except Exception as error:
                errors += 1
                print("خطا:", error)

            if number % 100 == 0:
                print(
                    "بررسی:",
                    number,
                    "/",
                    len(jobs)
                )

    candidates.sort(
        key=lambda row: row["turnover"],
        reverse=True
    )

    selected = candidates[:MAX_SYMBOLS]

    print("نمادهای دارای سابقه:", len(candidates))
    print("نمادهای منتخب:", len(selected))

    print("دریافت اطلاعات حقیقی و حقوقی...")

    clients_data = get_json(
        BASE + "/ClientType/GetClientTypeAll"
    )

    clients = find_records(clients_data)

    client_map = {
        str(row["insCode"]): row
        for row in clients
        if row.get("insCode") is not None
    }

    results = []

    for candidate in selected:

        result = add_client_metrics(
            candidate,
            client_map
        )

        if result:
            results.append(result)

    results.sort(
        key=lambda row: (
            row["net_real_money"],
            row["buyer_power"]
        ),
        reverse=True
    )

    output = {
        "updated_at": time.strftime(
            "%Y-%m-%d %H:%M:%S"
        ),
        "universe_found": len(instruments),
        "active_with_history": len(candidates),
        "selected_for_scan": len(selected),
        "max_symbols": MAX_SYMBOLS,
        "scanned": len(selected),
        "matched": len(results),
        "errors": errors,
        "selection_method": (
            "۷۰۰ نماد دارای بیشترین ارزش معاملات"
        ),
        "stocks": results
    }

    with open(
        "data.json",
        "w",
        encoding="utf-8"
    ) as file:

        json.dump(
            output,
            file,
            ensure_ascii=False,
            indent=2
        )

    print("اسکن تمام شد.")
    print("نمادهای منتخب:", len(selected))
    print("نمادهای واجد شرایط:", len(results))
    print("خطاها:", errors)


if __name__ == "__main__":
    main()
