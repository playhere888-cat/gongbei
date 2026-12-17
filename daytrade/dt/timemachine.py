"""時光機：進場前蒙地卡羅模擬一萬次當日剩餘走勢，算先碰目標/停損/都沒碰的機率。
波動率用近 20 日日報酬標準差，隨機漫步 270 步（每分鐘一步），漂移 0。模擬不是預測。"""
import math
import random


def simulate(entry, stop, target, sigma_day, n=10000, steps=270, seed=42):
    if not entry or not stop or not target or not sigma_day:
        return None
    rng = random.Random(seed)
    sig_step = sigma_day / math.sqrt(steps)
    hit_t = hit_s = 0
    long_side = target > entry
    for _ in range(n):
        p = entry
        for _ in range(steps):
            p *= math.exp(rng.gauss(0, sig_step))
            if long_side:
                if p >= target:
                    hit_t += 1; break
                if p <= stop:
                    hit_s += 1; break
            else:
                if p <= target:
                    hit_t += 1; break
                if p >= stop:
                    hit_s += 1; break
    return {"target": round(hit_t / n * 100, 1), "stop": round(hit_s / n * 100, 1),
            "neither": round(100 - hit_t / n * 100 - hit_s / n * 100, 1), "n": n}


def sigma_from_closes(closes, days=20):
    cs = [c for c in closes if c][-days - 1:]
    if len(cs) < 6:
        return None
    rets = [math.log(cs[i] / cs[i - 1]) for i in range(1, len(cs))]
    m = sum(rets) / len(rets)
    return math.sqrt(sum((r - m) ** 2 for r in rets) / len(rets))
