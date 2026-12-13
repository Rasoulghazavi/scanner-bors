
import json
import time
import urllib.request
import urllib.error
from concurrent.futures import ThreadPoolExecutor, as_completed

BASE = "https://cdn.tsetmc.com/api"
WORKERS = 5

HEADERS = {
    "User-Agent": "Mozilla/5.0",
    "Referer": "https://www.tsetmc.com/"
}

def get_json(url):
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=25) as r:
                return json.loads(r.read().decode("utf-8"))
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
            elif isinstance(item, (dict, list)):
                found.extend(find_records(item))

    elif isinstance(obj, dict):
        for value in obj.values():
            if isinstance(value, (dict, list)):
                found.extend(find_records(value))

    return found

def get_symbol(item):
    for key in ("lVal18AFC", "lVal30", "lVal18", "lVal14"):
        value = item.get(key)
        if value:
            return str(value).strip()
    return str(item.get("insCode", ""))

def scan_one(item, client_map):
    code = str(item["insCode"])

    try:
        history = get_json(
            BASE + "/ClosingPrice/GetClosingPriceDailyList/"
            + code + "/35"
        )

        rows = find_records(history)

        rows = sorted(
            rows,
            key=lambda x: int(x.get("dEven", 0) or 0),
            reverse=True
        )

        if len(rows) < 31:
            return None

        today = rows[0]

        volumes = [
            float(x.get("qTotTran5J", 0) or 0)
            for x in rows[1:31]
        ]

        average = sum(volumes) / 30
        today_volume = float(today.get("qTotTran5J", 0) or 0)

        if average <= 0:
            return None

        ratio = today_volume / average

        client = client_map.get(code)
        if not client:
            return None

        buy = float(client.get("buy_I_Volume", 0) or 0)
        sell = float(client.get("sell_I_Volume", 0) or 0)

        buy_count = float(client.get("buy_CountI", 0) or 0)
        sell_count = float(client.get("sell_CountI", 0) or 0)

        power = 0
        if buy_count > 0 and sell_count > 0 and sell > 0:
            power = (buy / buy_count) / (sell / sell_count)

        net_volume = buy - sell

        price = float(today.get("pClosing", 0) or 0)

        # تخمین میلیارد تومان؛ قیمت API بر حسب ریال فرض شده است
        net_money = net_volume * price / 10_000_000_000

        if ratio < 1.5 or net_volume <= 0 or power < 1:
            return None

        return {
            "symbol": get_symbol(item),
            "insCode": code,
            "date": today.get("dEven"),
            "volume_ratio": round(ratio, 2),
            "net_real_volume": round(net_volume),
            "net_real_money": round(net_money, 3),
            "buyer_power": round(power, 2),
            "money_type": "ارزش ریالی تخمینی، میلیارد تومان"
        }

    except Exception as e:
        return {"error": code, "message": str(e)}

def main():
    print("دریافت فهرست بازار...")
    market = get_json(BASE + "/ClosingPrice/GetMarketWatch")
    records = find_records(market)

    unique = {}
    for item in records:
        code = str(item.get("insCode", ""))
        if code:
            unique[code] = item

    instruments = list(unique.values())
    print("تعداد شناسه‌های دریافتی:", len(instruments))

    print("دریافت اطلاعات حقیقی و حقوقی...")
    clients_data = get_json(BASE + "/ClientType/GetClientTypeAll")
    clients = find_records(clients_data)

    client_map = {
        str(x["insCode"]): x
        for x in clients
        if x.get("insCode") is not None
    }

    print("شروع اسکن مرحله‌ای...")
    results = []
    errors = 0

    with ThreadPoolExecutor(max_workers=WORKERS) as pool:
        jobs = [
            pool.submit(scan_one, item, client_map)
            for item in instruments
        ]

        for number, job in enumerate(as_completed(jobs), 1):
            result = job.result()

            if result:
                if "error" in result:
                    errors += 1
                else:
                    results.append(result)

            if number % 100 == 0:
                print("بررسی:", number, "/", len(jobs))

    results.sort(
        key=lambda x: (
            x["net_real_money"],
            x["buyer_power"]
        ),
        reverse=True
    )

    output = {
        "updated_at": time.strftime("%Y-%m-%d %H:%M:%S"),
        "scanned": len(instruments),
        "matched": len(results),
        "errors": errors,
        "stocks": results
    }

    with open("data.json", "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)

    print("اسکن تمام شد.")
    print("تعداد بررسی شده:", len(instruments))
    print("تعداد نمادهای واجد شرایط:", len(results))
    print("تعداد خطاها:", errors)

if __name__ == "__main__":
    main()
