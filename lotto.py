"""
한국 로또 6/45 분석 & 번호 추천 프로그램
- 동행복권 공식 API에서 최근 N년(기본 5년) 당첨번호를 수집해 data/draws.csv 에 캐시
- 번호별 출현 빈도/확률, 균등성 검정(카이제곱), 핫/콜드, 미출현 기간,
  홀짝·고저·합계·연속번호·동반출현 패턴 분석
- 분석 결과를 가중치로 사용 + 역대 패턴 필터를 통과한 조합을 추천

사용법:
  python lotto.py update              # 데이터 수집/갱신
  python lotto.py analyze             # 분석 리포트
  python lotto.py recommend -n 5      # 추천 번호 5세트
  python lotto.py html                # 브라우저용 HTML 리포트(report.html) 생성
  python lotto.py                     # 갱신 + 분석 + 추천 한번에

※ 로또 추첨은 매 회 독립적인 무작위 시행입니다. 어떤 조합이든 1등 확률은
  1/8,145,060 으로 같으며, 이 프로그램은 '통계적으로 흔한 형태'의 조합을
  골라줄 뿐 당첨 확률을 높이지 않습니다.
"""

import argparse
import csv
import json
import math
import random
import sys
import time
import urllib.request
from collections import Counter
from datetime import date, datetime, timedelta
from itertools import combinations
from pathlib import Path

API_URL = "https://www.dhlottery.co.kr/lt645/selectPstLt645Info.do"
STORE_API_URL = "https://www.dhlottery.co.kr/wnprchsplcsrch/selectLtWnShp.do"
DATA_DIR = Path(__file__).parent / "data"
CSV_PATH = DATA_DIR / "draws.csv"
STORES_PATH = DATA_DIR / "winning_stores.json"   # {회차: [1등 판매점, ...]}
STORES2_PATH = DATA_DIR / "winning_stores_2.json"  # {회차: [2등 판매점, ...]} (최근 RANK2_ROUNDS회)
RANK2_ROUNDS = 52
FIELDS = ["round", "date", "n1", "n2", "n3", "n4", "n5", "n6", "bonus",
          "first_winners", "first_prize",
          "sales",                                   # 해당 회차 총 판매액(원)
          "first_auto", "first_manual", "first_semi",  # 1등 자동/수동/반자동 건수
          "second_winners", "second_prize"]
EXTRA_FIELDS = FIELDS[11:]   # 나중에 추가된 항목 (예전 CSV에는 없음)
NUMBERS = range(1, 46)
TOTAL_COMBOS = math.comb(45, 6)  # 8,145,060

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")


# ───────────────────────── 데이터 수집 ─────────────────────────
def get_list(url):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=15) as r:
                return json.loads(r.read().decode("utf-8"))["data"]["list"] or []
        except Exception:
            if attempt == 2:
                raise
            time.sleep(1.5)


def fetch_draw(round_no=None):
    """회차 결과 1건 조회. round_no=None 이면 최신 회차."""
    items = get_list(API_URL + (f"?srchLtEpsd={round_no}" if round_no else ""))
    if not items:
        return None
    d = items[0]
    ymd = d["ltRflYmd"]
    return {
        "round": d["ltEpsd"],
        "date": f"{ymd[:4]}-{ymd[4:6]}-{ymd[6:]}",
        **{f"n{i}": d[f"tm{i}WnNo"] for i in range(1, 7)},
        "bonus": d["bnsWnNo"],
        "first_winners": d["rnk1WnNope"],
        "first_prize": d["rnk1WnAmt"],
        "sales": d.get("rlvtEpsdSumNtslAmt"),
        "first_auto": d.get("winType1"),
        "first_manual": d.get("winType2"),
        "first_semi": d.get("winType3"),
        "second_winners": d.get("rnk2WnNope"),
        "second_prize": d.get("rnk2WnAmt"),
    }


def load_draws():
    if not CSV_PATH.exists():
        return []
    with CSV_PATH.open(encoding="utf-8") as f:
        rows = []
        for r in csv.DictReader(f):
            rows.append({k: (r.get(k) if k == "date" else
                             int(r[k]) if r.get(k) not in (None, "") else None) for k in FIELDS})
    return sorted(rows, key=lambda r: r["round"])


def save_draws(rows):
    DATA_DIR.mkdir(exist_ok=True)
    with CSV_PATH.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(sorted(rows, key=lambda r: r["round"]))


def update(years=5):
    latest = fetch_draw()
    if latest is None:
        sys.exit("최신 회차를 가져오지 못했습니다.")
    cutoff = datetime.strptime(latest["date"], "%Y-%m-%d").date() - timedelta(days=365 * years)
    # 매주 토요일 추첨 → 기간 내 첫 회차 추정
    first_round = max(1, latest["round"] - (365 * years) // 7 - 1)

    have = {r["round"]: r for r in load_draws()}
    have[latest["round"]] = latest
    # 새 회차 + 예전에 받아서 추가 항목(판매액 등)이 비어 있는 회차
    missing = [n for n in range(first_round, latest["round"])
               if n not in have or any(have[n].get(k) is None for k in EXTRA_FIELDS)]
    print(f"최신 {latest['round']}회 ({latest['date']}) · 수집 대상 {first_round}~{latest['round']}회 "
          f"· 새로 받을 회차 {len(missing)}개")
    for i, n in enumerate(missing, 1):
        d = fetch_draw(n)
        if d:
            have[n] = d
        if i % 20 == 0 or i == len(missing):
            print(f"  {i}/{len(missing)} 완료")
        time.sleep(0.15)  # 서버 부담 줄이기

    rows = [r for r in sorted(have.values(), key=lambda r: r["round"])
            if datetime.strptime(r["date"], "%Y-%m-%d").date() > cutoff]
    save_draws(rows)
    print(f"저장: {CSV_PATH} ({len(rows)}회차, {rows[0]['date'] if rows else '-'} ~ {latest['date']})")
    update_stores([r["round"] for r in rows])
    update_stores([r["round"] for r in rows][-RANK2_ROUNDS:], rank=2)
    return load_draws()


def fetch_stores(round_no, rank=1):
    """해당 회차 1등(또는 2등) 당첨 판매점 목록."""
    items = get_list(f"{STORE_API_URL}?srchWnShpRnk={rank}&srchLtEpsd={round_no}&srchShpLctn=")
    return [{
        "id": x.get("ltShpId"),
        "name": (x.get("shpNm") or "").strip(),
        "addr": (x.get("shpAddr") or x.get("rdnm") or "").strip(),
        "region": x.get("region") or "",
        "type": x.get("atmtPsvYnTxt") or "",   # 자동/수동/반자동
        "lat": x.get("shpLat"), "lng": x.get("shpLot"),
    } for x in items]


def load_stores(rank=1):
    path = STORES_PATH if rank == 1 else STORES2_PATH
    if path.exists():
        return {int(k): v for k, v in json.loads(path.read_text(encoding="utf-8")).items()}
    return {}


def update_stores(rounds, rank=1):
    have = load_stores(rank)
    missing = [n for n in rounds if n not in have]
    if missing:
        print(f"{rank}등 판매점: 새로 받을 회차 {len(missing)}개")
    for i, n in enumerate(missing, 1):
        try:
            have[n] = fetch_stores(n, rank)
        except Exception as e:
            print(f"  {n}회 판매점 조회 실패: {e}")
        if i % 20 == 0 or i == len(missing):
            print(f"  {i}/{len(missing)} 완료")
        time.sleep(0.15)
    keep = {n: have[n] for n in sorted(rounds) if n in have}   # 분석 기간 밖 회차는 정리
    DATA_DIR.mkdir(exist_ok=True)
    (STORES_PATH if rank == 1 else STORES2_PATH).write_text(json.dumps(keep, ensure_ascii=False), encoding="utf-8")
    return keep


# ───────────────────────── 분석 ─────────────────────────
def nums(r):
    return [r[f"n{i}"] for i in range(1, 7)]


def analyze(draws, recent=52):
    n = len(draws)
    all_nums = [x for r in draws for x in nums(r)]
    freq = Counter(all_nums)
    recent_freq = Counter(x for r in draws[-recent:] for x in nums(r))
    expected = n * 6 / 45
    chi2 = sum((freq[k] - expected) ** 2 / expected for k in NUMBERS)

    last_seen = {}
    for idx, r in enumerate(draws):
        for x in nums(r):
            last_seen[x] = idx
    gap = {k: (n - 1 - last_seen[k]) if k in last_seen else n for k in NUMBERS}

    sums = sorted(sum(nums(r)) for r in draws)
    odd = Counter(sum(x % 2 for x in nums(r)) for r in draws)
    low = Counter(sum(x <= 22 for x in nums(r)) for r in draws)
    consec = Counter(sum(1 for a, b in zip(sorted(nums(r)), sorted(nums(r))[1:]) if b - a == 1)
                     for r in draws)
    pairs = Counter(p for r in draws for p in combinations(sorted(nums(r)), 2))

    return {
        "n": n, "recent": min(recent, n), "freq": freq, "recent_freq": recent_freq,
        "expected": expected, "chi2": chi2, "gap": gap, "sums": sums,
        "odd": odd, "low": low, "consec": consec, "pairs": pairs,
        "past_combos": {tuple(sorted(nums(r))) for r in draws},
    }


def pct(sorted_vals, q):
    return sorted_vals[min(len(sorted_vals) - 1, int(q * len(sorted_vals)))]


def bar(v, vmax, width=24):
    return "█" * round(v / vmax * width) if vmax else ""


def print_report(draws, a):
    n = a["n"]
    print("\n" + "═" * 64)
    print(f" 로또 6/45 분석 리포트 — {draws[0]['round']}~{draws[-1]['round']}회 "
          f"({draws[0]['date']} ~ {draws[-1]['date']}, {n}회)")
    print("═" * 64)

    print("\n[1] 기본 확률 (이론값)")
    print(f"  1등(6개 일치)   1 / {TOTAL_COMBOS:,}  ({1 / TOTAL_COMBOS:.8%})")
    ways = {
        "2등(5개+보너스)": 6 * 1,
        "3등(5개)       ": 6 * 38,
        "4등(4개)       ": math.comb(6, 4) * math.comb(39, 2),
        "5등(3개)       ": math.comb(6, 3) * math.comb(39, 3),
    }
    for name, w in ways.items():
        print(f"  {name} 1 / {TOTAL_COMBOS / w:,.0f}")
    print(f"  특정 번호가 한 회차에 나올 확률 = 6/45 = {6 / 45:.2%}")

    print(f"\n[2] 번호별 출현 횟수 (기대값 {a['expected']:.1f}회)")
    vmax = max(a["freq"].values())
    for k in NUMBERS:
        f = a["freq"][k]
        print(f"  {k:2d} {f:3d}회 {f / n:6.2%} {bar(f, vmax)}")

    # 카이제곱 균등성 검정 (자유도 44, 유의수준 5% 임계값 ≈ 60.48)
    print(f"\n[3] 균등성 검정: χ² = {a['chi2']:.2f} (자유도 44, 5% 임계값 60.48)")
    if a["chi2"] < 60.48:
        print("  → 번호별 편차는 '무작위로 생기는 수준'입니다. 특정 번호가 유리하다는 근거 없음.")
    else:
        print("  → 통상적인 무작위 범위를 벗어나는 편차가 관측됩니다 (그래도 미래 예측 근거는 약함).")

    top = a["freq"].most_common()
    print("\n[4] 많이 나온 번호 TOP 7 :", ", ".join(f"{k}({v})" for k, v in top[:7]))
    print("    적게 나온 번호 TOP 7 :", ", ".join(f"{k}({v})" for k, v in top[::-1][:7]))
    rtop = a["recent_freq"].most_common(7)
    print(f"    최근 {a['recent']}회 핫 번호 :", ", ".join(f"{k}({v})" for k, v in rtop))
    overdue = sorted(NUMBERS, key=lambda k: -a["gap"][k])[:7]
    print("    오래 안 나온 번호    :", ", ".join(f"{k}({a['gap'][k]}회째)" for k in overdue))

    print("\n[5] 조합 패턴 분포")
    def dist(title, c, label):
        print(f"  {title}")
        for k in sorted(c):
            print(f"    {label(k):<10} {c[k]:3d}회 {c[k] / n:6.1%} {bar(c[k], max(c.values()), 20)}")
    dist("홀수 개수", a["odd"], lambda k: f"홀{k}:짝{6 - k}")
    dist("저번호(1~22) 개수", a["low"], lambda k: f"저{k}:고{6 - k}")
    dist("연속번호 쌍 개수", a["consec"], lambda k: f"{k}쌍")
    s = a["sums"]
    print(f"  번호 합계: 최소 {s[0]} / 평균 {sum(s) / n:.1f} / 최대 {s[-1]} "
          f"/ 중간 80% 구간 {pct(s, .1)}~{pct(s, .9)}")

    print("\n[6] 함께 자주 나온 번호쌍 TOP 5 :",
          ", ".join(f"{p[0]}-{p[1]}({c})" for p, c in a["pairs"].most_common(5)))


# ───────────────────────── 추천 ─────────────────────────
STRATEGIES = {
    #            장기빈도  최근추세  미출현
    "balanced": (0.4,     0.4,      0.2),
    "hot":      (0.3,     0.7,      0.0),
    "cold":     (0.2,     0.0,      0.8),
    "random":   (0.0,     0.0,      0.0),
}


def number_weights(a, strategy):
    wf, wr, wg = STRATEGIES[strategy]
    fmax = max(a["freq"].values()) or 1
    rmax = max(a["recent_freq"].values()) or 1
    gmax = max(a["gap"].values()) or 1
    # 기본 1.0 에 통계 점수를 더해 어떤 번호도 확률 0이 되지 않게 함
    return {k: 1.0 + wf * a["freq"][k] / fmax + wr * a["recent_freq"][k] / rmax
            + wg * a["gap"][k] / gmax for k in NUMBERS}


def passes_filters(combo, a):
    c = sorted(combo)
    odd = sum(x % 2 for x in c)
    low = sum(x <= 22 for x in c)
    consec = sum(1 for x, y in zip(c, c[1:]) if y - x == 1)
    s = sum(c)
    return (2 <= odd <= 4
            and 2 <= low <= 4
            and consec <= 1
            and pct(a["sums"], .1) <= s <= pct(a["sums"], .9)
            and len({x // 10 for x in c}) >= 3          # 최소 3개 번호대(1~9,10대,20대…)
            and len({x % 10 for x in c}) >= 5           # 끝자리 중복 최소화
            and tuple(c) not in a["past_combos"])       # 과거 1등 조합 제외


def weighted_pick(weights, rng):
    pool = dict(weights)
    picked = []
    for _ in range(6):
        total = sum(pool.values())
        r = rng.uniform(0, total)
        acc = 0.0
        for k, w in pool.items():
            acc += w
            if acc >= r:
                picked.append(k)
                del pool[k]
                break
    return tuple(sorted(picked))


def recommend(a, count=5, strategy="balanced", seed=None, fixed=(), exclude=()):
    rng = random.Random(seed)
    w = number_weights(a, strategy)
    for x in exclude:
        w.pop(x, None)
    fixed = sorted(set(fixed))
    results = []
    for _ in range(200000):
        if len(results) >= count:
            break
        pool = {k: v for k, v in w.items() if k not in fixed}
        rest = weighted_pick(pool, rng)[: 6 - len(fixed)]
        combo = tuple(sorted(fixed + list(rest)))
        if combo not in results and passes_filters(combo, a):
            # 세트 간 겹침이 너무 많으면 버려 다양성 확보
            if all(len(set(combo) & set(r)) <= 2 + len(fixed) for r in results):
                results.append(combo)
    return results


def print_recommendations(sets, a, strategy):
    print("\n" + "═" * 64)
    print(f" 추천 번호 (전략: {strategy})")
    print("═" * 64)
    for i, c in enumerate(sets, 1):
        odd = sum(x % 2 for x in c)
        print(f"  {chr(64 + i)}  " + "  ".join(f"{x:2d}" for x in c)
              + f"   | 합 {sum(c):3d} · 홀짝 {odd}:{6 - odd}"
              + f" · 장기출현 {sum(a['freq'][x] for x in c)}회")
    print("\n  필터: 홀짝 2~4개, 저고 2~4개, 연속쌍 ≤1, 합계 중간 80% 구간,"
          "\n        3개 이상 번호대, 끝자리 다양, 과거 당첨조합 제외")
    print("  ※ 모든 조합의 1등 확률은 동일(1/8,145,060)합니다. 재미로만 이용하세요.")


# ───────────────────────── 1등 판매점 ─────────────────────────
def top_stores(draws, limit=10):
    """분석 기간 동안 1등 배출 횟수 상위 판매점."""
    stores = load_stores()
    rounds = {r["round"] for r in draws}
    agg = {}
    for n, lst in stores.items():
        if n not in rounds:
            continue
        for x in lst:
            key = x["id"] or (x["name"] + x["addr"])
            a = agg.setdefault(key, {**x, "wins": 0, "auto": 0, "manual": 0, "semi": 0, "rounds": []})
            a["wins"] += 1
            a["rounds"].append(n)
            t = x["type"]
            a["auto" if t == "자동" else "manual" if t == "수동" else "semi"] += 1
    is_online = lambda a: "인터넷" in a["name"] or "dhlottery" in a["addr"]
    online = next((a for a in agg.values() if is_online(a)), None)
    ranked = sorted((a for a in agg.values() if not is_online(a)),
                    key=lambda a: (-a["wins"], -max(a["rounds"])))
    return {"covered": len([n for n in rounds if n in stores]),
            "totalWinners": sum(len(stores[n]) for n in rounds if n in stores),
            "online": online["wins"] if online else 0,
            "top": ranked[:limit]}


def map_data(draws):
    """지도용 압축 데이터: 판매점 사전 + 회차별 [판매점id, 자동/수동] 목록."""
    rounds = [r["round"] for r in draws]
    s1, s2 = load_stores(1), load_stores(2)
    shops, by_round = {}, {}
    tcode = {"자동": "A", "수동": "M", "반자동": "S"}
    for rank, src in ((1, s1), (2, s2)):
        for n in rounds:
            if n not in src:
                continue
            for x in src[n]:
                sid = str(x["id"] or (x["name"] + x["addr"]))
                lat, lng = x.get("lat"), x.get("lng")
                shops.setdefault(sid, [x["name"], x["addr"], x["region"],
                                       round(lat, 5) if lat else None, round(lng, 5) if lng else None])
                by_round.setdefault(str(n), {"1": [], "2": []})[str(rank)].append([sid, tcode.get(x["type"], "")])
    dates = {str(r["round"]): r["date"] for r in draws}
    return {"shops": shops, "rounds": by_round, "dates": dates,
            "rank2Rounds": sorted(int(n) for n in s2 if n in set(rounds))}


# ───────────────────────── HTML 리포트 ─────────────────────────
def write_html(draws, open_browser=True):
    template = (Path(__file__).parent / "report_template.html").read_text(encoding="utf-8")
    html = (template
            .replace("/*__DATA__*/[]", json.dumps(draws, ensure_ascii=False))
            .replace("/*__STORES__*/{}", json.dumps(top_stores(draws), ensure_ascii=False))
            .replace("/*__MAP__*/{}", json.dumps(map_data(draws), ensure_ascii=False, separators=(",", ":")))
            .replace("/*__GENERATED__*/", datetime.now().strftime("%Y-%m-%d %H:%M")))
    out = Path(__file__).parent / "report.html"
    out.write_text(html, encoding="utf-8")
    # GitHub Pages 배포용 사본 (docs/index.html)
    docs = Path(__file__).parent / "docs"
    docs.mkdir(exist_ok=True)
    (docs / "index.html").write_text(html, encoding="utf-8")
    (docs / ".nojekyll").touch()
    print(f"HTML 리포트 저장: {out}")
    if open_browser:
        import webbrowser
        webbrowser.open(out.resolve().as_uri())


# ───────────────────────── CLI ─────────────────────────
def get_draws(args):
    draws = load_draws()
    if not draws:
        print("저장된 데이터가 없어 먼저 수집합니다.")
        draws = update(args.years)
    return draws


def main():
    p = argparse.ArgumentParser(description="로또 6/45 분석 & 추천")
    p.add_argument("command", nargs="?", default="all",
                   choices=["update", "analyze", "recommend", "html", "all"])
    p.add_argument("--no-open", action="store_true", help="html 생성 후 브라우저를 열지 않음")
    p.add_argument("-y", "--years", type=int, default=5, help="분석 기간(년), 기본 5")
    p.add_argument("-n", "--count", type=int, default=5, help="추천 세트 수")
    p.add_argument("-s", "--strategy", default="balanced", choices=STRATEGIES)
    p.add_argument("--seed", type=int, help="같은 결과를 재현하고 싶을 때")
    p.add_argument("--fix", type=int, nargs="*", default=[], help="반드시 포함할 번호")
    p.add_argument("--exclude", type=int, nargs="*", default=[], help="제외할 번호")
    args = p.parse_args()

    if args.command in ("update", "all"):
        draws = update(args.years)
    else:
        draws = get_draws(args)
    if args.command == "update":
        return
    if args.command == "html":
        write_html(draws, not args.no_open)
        return
    a = analyze(draws)
    if args.command in ("analyze", "all"):
        print_report(draws, a)
    if args.command in ("recommend", "all"):
        if len(args.fix) > 5:
            sys.exit("--fix 는 최대 5개까지 가능합니다.")
        sets = recommend(a, args.count, args.strategy, args.seed, args.fix, args.exclude)
        print_recommendations(sets, a, args.strategy)


if __name__ == "__main__":
    main()
