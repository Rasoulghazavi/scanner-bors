import json
import time
import urllib.request
import urllib.error

BASE = "https://cdn.tsetmc.com/api"

HEADERS = {
    "User-Agent": "Mozilla/5.0",
    "Referer": "https://www.tsetmc.com/"
}

def get_json(url):
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.loads(r.read().decode("utf-8"))

def find_list(obj):
    if isinstance(obj, list):
        if obj and isinstance(obj[0], dict):
            return obj
        for item in obj:
            result = find_list(item)
            if result:
                return result
    elif isinstance(obj, dict):
        for value in obj.values():
            result = find_list(value)
            if result:
                return result
    return []

def main():
    print("دریافت فهرست نمادها...")
    market = get_json(BASE + "/ClosingPrice/GetMarketWatch")
    symbols = find_list(market)

    print("تعداد رکوردها:", len(symbols))

    print("دریافت اطلاعات حقیقی و حقوقی...")
    clients = get_json(BASE + "/ClientType/GetClientTypeAll")
    client_list = find_list(clients)

    client_map = {
        str(x.get("insCode")): x
        for x in client_list
        if x.get("insCode") is not None
    }

    results = []

    for item in symbols[:30]:
        code = item.get("insCode")
        if code is None:
            continue

        try:
            history = get_json(
                BASE + "/ClosingPrice/GetClosingPriceDailyList/"
                + str(code) + "/35"
            )

            rows = find_list(history)
            rows = sorted(
                rows,
                key=lambda x: x.get("dEven", 0),
                reverse=True
            )

            if len(rows) < 31:
                continue

            today = float(rows[0].get("qTotTran5J", 0) or 0)
            previous = [
                float(x.get("qTotTran5J", 0) or 0)
                for x in rows[1:31]
            ]

            avg = sum(previous) / len(previous)
            if avg <= 0:
                continue

            ratio = today / avg

            c = client_map.get(str(code))
            if not c:
                continue

            buy = float(c.get("buy_I_Volume", 0) or 0)
            sell = float(c.get("sell_I_Volume", 0) or 0)
            buy_count = float(c.get("buy_CountI", 0) or 0)
            sell_count = float(c.get("sell_CountI", 0) or 0)

            money = buy - sell

            power = 0
            if buy_count > 0 and sell_count > 0 and sell > 0:
                power = (buy / buy_count) / (sell / sell_count)

            if ratio >= 1.5 and money > 0 and power >= 1:
                results.append({
                    "symbol": str(item.get("lVal18AFC", code)),
                    "volume_ratio": round(ratio, 2),
                    "net_real_money": round(money),
                    "buyer_power": round(power, 2),
                    "money_type": "حجم خالص حقیقی، نه ارزش ریالی"
                })

            time.sleep(0.3)

        except Exception as e:
            print("خطا در نماد", code, str(e))

    with open("data.json", "w", encoding="utf-8") as f:
        json.dump(
            {"stocks": results},
            f,
            ensure_ascii=False,
            indent=2
        )

    print("تعداد نمادهای پیدا شده:", len(results))
    print("فایل data.json ساخته شد.")

if __name__ == "__main__":
    main()
