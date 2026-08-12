from datetime import datetime, time


def get_a_share_market_status() -> str:
    now = datetime.now().time()
    if time(9, 30) <= now < time(15, 0):
        return "交易中"

    return "已收盘"
