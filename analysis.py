"""테이스팅 설문 분석 로직 (Colab 노트북을 함수로 정리하고 버그를 고친 버전).

엑셀 시트 구조는 기존 노트북과 같다고 가정한다.
열 위치가 바뀌면 아래 '시트 구조 설정'만 고치면 된다. (0부터 셈: A=0, B=1, ... AF=31)
"""
from __future__ import annotations

import hashlib
import io
import re
from pathlib import Path
from collections import Counter, defaultdict

import numpy as np
import pandas as pd

# 이 파일 내용의 지문. app.py가 파일이 바뀐 걸 알아채고 다시 불러오는 데 쓴다.
SOURCE_HASH = hashlib.md5(Path(__file__).read_bytes()).hexdigest()

# ─────────────────────────── 시트 구조 설정 ───────────────────────────
FLAVORS = [
    "herb", "floral", "fruits", "citrus", "natural sweets",
    "artificial sweet", "dairy", "berries", "cereal", "savory",
    "spice", "grassy", "peat", "woody", "chemical",
]  # 향미 번호 1~15 순서

# 그래프에서 보기 좋은 순서 + 계열 색상 (기존 노트북의 색상 그대로)
FLAVOR_ORDER = [
    "herb", "floral", "grassy", "fruits", "natural sweets", "artificial sweet", "berries",
    "citrus", "dairy", "cereal", "savory", "spice", "peat", "woody", "chemical",
]
FLAVOR_COLORS = {
    "herb": "#4CAF50", "floral": "#81C784", "grassy": "#2E7D32",
    "fruits": "#EF5350", "natural sweets": "#E57373", "artificial sweet": "#C62828", "berries": "#AD1457",
    "citrus": "#FFEB3B",
    "dairy": "#A1887F", "cereal": "#8D6E63", "savory": "#5D4037",
    "spice": "#616161", "peat": "#424242", "woody": "#212121", "chemical": "#000000",
}

TASTES = ["Sweetness", "Bitterness", "Saltiness", "Sourness", "Umami", "Spiciness", "Astringency"]
TASTE_KO = ["단맛", "쓴맛", "짠맛", "신맛", "감칠맛", "매운맛", "떫은맛"]

STAGES = {
    # pref: 선호도(B~P), comment: 향미 코멘트 열, taste: 7가지 맛 열 범위, extra: (열, 이름)
    "nose":   dict(label="노즈",   pref=(1, 16), comment=31, taste=None,     extra=None),
    "palate": dict(label="팔레트", pref=(1, 16), comment=39, taste=(31, 38), extra=(38, "바디감")),
    "finish": dict(label="피니시", pref=(1, 16), comment=39, taste=(32, 39), extra=(31, "피니시 길이")),
}
INTENSITY_COLS = (16, 31)  # *_sum 시트의 Q~AE열 (향미 강도)

EVAL_SHEET = "종합평가"
EVAL_SCORE_COLS = (1, 5)   # B~E: 노즈/팔레트/피니시/밸런스 점수
EVAL_DECISION_COL = 8      # I: 구매의사
EVAL_PRICE_COL = 9         # J: 구매희망가
EVAL_LIMIT_COL = 10        # K: 가격리미트

SHEET_NAMES = ["nose", "nose_sum", "palate", "palate_sum", "finish", "finish_sum", EVAL_SHEET]


# ─────────────────────────── 파일 읽기 ───────────────────────────
def _read_csv(data: bytes) -> pd.DataFrame:
    for enc in ("utf-8-sig", "cp949"):  # 한국어 엑셀에서 내보낸 CSV는 cp949인 경우가 많음
        try:
            return pd.read_csv(io.BytesIO(data), encoding=enc)
        except UnicodeDecodeError:
            continue
    raise ValueError("CSV 인코딩을 읽을 수 없어요 (UTF-8 / CP949 아님)")


def sheet_for_filename(filename: str) -> str | None:
    """'맥15_nose_sum.csv' → 'nose_sum'. 긴 이름부터 비교해서 nose와 nose_sum을 구분한다."""
    stem = re.sub(r"\.csv$", "", filename.strip(), flags=re.I).lower()
    for name in sorted(SHEET_NAMES, key=len, reverse=True):
        if stem.endswith(name.lower()):
            return name
    return None


def load_workbook(files: list[tuple[str, bytes]]) -> tuple[dict[str, pd.DataFrame], list[str]]:
    """업로드된 파일들을 {시트이름: DataFrame}으로. 엑셀 1개 또는 시트별 CSV 여러 개."""
    sheets: dict[str, pd.DataFrame] = {}
    notes: list[str] = []
    for name, data in files:
        if name.lower().endswith((".xlsx", ".xlsm", ".xls")):
            book = pd.read_excel(io.BytesIO(data), sheet_name=None)
            for s, df in book.items():
                if s.strip() in SHEET_NAMES:
                    sheets[s.strip()] = df
        elif name.lower().endswith(".csv"):
            s = sheet_for_filename(name)
            if s is None:
                notes.append(f"'{name}': 파일 이름 끝이 시트 이름({', '.join(SHEET_NAMES)})이 아니라 건너뜀")
                continue
            sheets[s] = _read_csv(data)
    missing = [s for s in SHEET_NAMES if s not in sheets]
    if missing:
        notes.append("없는 시트: " + ", ".join(missing) + " (해당 분석은 빠져요)")
    return sheets, notes


def _num(df: pd.DataFrame) -> pd.DataFrame:
    return df.apply(pd.to_numeric, errors="coerce")


# ─────────────────────────── 선호도 (1~5점, 0=무응답) ───────────────────────────
def preference_table(df: pd.DataFrame, stage: str) -> pd.DataFrame:
    a, b = STAGES[stage]["pref"]
    data = _num(df.iloc[:, a:b])
    data = data[(data >= 1) & (data <= 5)]
    out = pd.DataFrame({
        "향미": FLAVORS[: data.shape[1]],
        "응답 수": data.notna().sum().values,
        "긍정(4~5)": (data > 3).sum().values,
        "중립(3)": (data == 3).sum().values,
        "부정(1~2)": (data < 3).sum().values,
        "평균": data.mean().round(2).values,
    })
    return out


def preference_ratio(pref: pd.DataFrame) -> dict[str, float]:
    tot = pref[["긍정(4~5)", "중립(3)", "부정(1~2)"]].sum()
    n = tot.sum()
    return {k: (v / n * 100 if n else 0.0) for k, v in tot.items()} | {"전체 응답": int(n)}


# ─────────────────────────── 향미 강도 합계 ───────────────────────────
def intensity_sums(df_sum: pd.DataFrame) -> pd.Series:
    a, b = INTENSITY_COLS
    s = _num(df_sum.iloc[:, a:b]).sum()
    s.index = FLAVORS[: len(s)]
    return s


# ─────────────────────────── 맛 프로필 / 바디감 / 길이 ───────────────────────────
def _clean(values: pd.DataFrame, zero_is_blank: bool) -> pd.DataFrame:
    values = _num(values)
    return values.replace(0, np.nan) if zero_is_blank else values


def taste_profile(df: pd.DataFrame, stage: str, zero_is_blank: bool) -> pd.Series | None:
    rng = STAGES[stage]["taste"]
    if rng is None:
        return None
    vals = _clean(df.iloc[:, rng[0]:rng[1]], zero_is_blank).mean()
    vals.index = TASTES[: len(vals)]
    return vals


def extra_metric(df: pd.DataFrame, stage: str, zero_is_blank: bool) -> tuple[str, float, int] | None:
    ex = STAGES[stage]["extra"]
    if ex is None:
        return None
    col, label = ex
    v = _clean(df.iloc[:, [col]], zero_is_blank).iloc[:, 0]
    return label, float(v.mean()), int(v.notna().sum())


# ─────────────────────────── 코멘트 ───────────────────────────
def parse_comment_cell(cell) -> list[tuple[int, str]]:
    """'3_복숭아,15_아세톤' → [(3,'복숭아'), (15,'아세톤')]. 번호가 없는 조각은 버린다."""
    if pd.isna(cell):
        return []
    items = []
    for part in str(cell).split(","):
        if "_" not in part:
            continue
        key, text = part.split("_", 1)
        key, text = key.strip(), text.strip()
        if key.isdigit() and text and text != "-":
            items.append((int(key), text))
    return items


def comments_by_flavor(df: pd.DataFrame, stage: str) -> dict[int, list[str]]:
    col = STAGES[stage]["comment"]
    out: dict[int, list[str]] = defaultdict(list)
    if df.shape[1] <= col:
        return out
    for cell in df.iloc[:, col]:
        for k, text in parse_comment_cell(cell):
            out[k].append(text)
    return out


def comment_words(df: pd.DataFrame, stage: str) -> dict[str, tuple[int, str]]:
    """워드클라우드용: {코멘트: (등장 횟수, 가장 많이 달린 향미 이름)}.
    '마른 나무'처럼 띄어쓰기가 있어도 코멘트 하나를 한 단어로 센다."""
    counts: Counter = Counter()
    flavor_of: dict[str, Counter] = defaultdict(Counter)
    for num, texts in comments_by_flavor(df, stage).items():
        for t in texts:
            t = re.sub(r"\s+", " ", t).strip()
            counts[t] += 1
            flavor_of[t][num] += 1
    out = {}
    for t, n in counts.items():
        num = flavor_of[t].most_common(1)[0][0]
        out[t] = (n, FLAVORS[num - 1] if 1 <= num <= len(FLAVORS) else "")
    return out


def comments_table(sheets: dict[str, pd.DataFrame]) -> pd.DataFrame:
    rows = []
    per_stage = {s: comments_by_flavor(sheets[s], s) for s in STAGES if s in sheets}
    for i, flavor in enumerate(FLAVORS, start=1):
        row = {"번호": i, "향미": flavor}
        for s, d in per_stage.items():
            row[STAGES[s]["label"]] = " · ".join(d.get(i, []))
        rows.append(row)
    return pd.DataFrame(rows)


def negative_details(df: pd.DataFrame, stage: str) -> pd.DataFrame:
    """1~2점을 준 향미마다, 그 응답자가 '같은 번호'로 남긴 코멘트만 골라 붙인다."""
    a, b = STAGES[stage]["pref"]
    pref = _num(df.iloc[:, a:b])
    col = STAGES[stage]["comment"]
    comments = df.iloc[:, col] if df.shape[1] > col else pd.Series([np.nan] * len(df))
    rows = []
    for idx in range(len(df)):
        parsed = parse_comment_cell(comments.iloc[idx])
        for j in range(pref.shape[1]):
            v = pref.iat[idx, j]
            if pd.notna(v) and 1 <= v <= 2:
                num = j + 1
                related = [t for k, t in parsed if k == num]
                rows.append({
                    "단계": STAGES[stage]["label"],
                    "응답자": idx + 1,
                    "향미": FLAVORS[j],
                    "점수": int(v),
                    "그 향미에 남긴 코멘트": " · ".join(related) or "(코멘트 없음)",
                })
    return pd.DataFrame(rows)


# ─────────────────────────── 종합평가 ───────────────────────────
def purchase_point(resp) -> float | None:
    """구매의사 응답 → 점수. 산다/구매=1, 고민=0.7, 안산다=0, 그 외=None."""
    if pd.isna(resp):
        return None
    s = str(resp).replace(" ", "")
    if "고민" in s:
        return 0.7
    if "안" in s or "않" in s:   # 안산다, 구매안함, 사지않음
        return 0.0
    if "산다" in s or "구매" in s or "삼" in s:
        return 1.0
    return None


def evaluation_summary(df: pd.DataFrame) -> dict:
    a, b = EVAL_SCORE_COLS
    scores = _num(df.iloc[:, a:b]).mean()

    decisions = df.iloc[:, EVAL_DECISION_COL]
    points = decisions.apply(purchase_point)
    unknown = sorted({str(x) for x, p in zip(decisions, points) if pd.notna(x) and p is None})
    valid = points.dropna()
    purchase_ratio = float(valid.mean() * 100) if len(valid) else 0.0

    label = points.map({1.0: "산다", 0.7: "고민", 0.0: "안산다"}).fillna("기타/무응답")
    dist = label.value_counts().reindex(["산다", "고민", "안산다", "기타/무응답"], fill_value=0)

    # 0원은 '응답 안 함'으로 보고 제외 (기존 셀 33 버그 수정)
    price = pd.to_numeric(df.iloc[:, EVAL_PRICE_COL], errors="coerce").replace(0, np.nan)
    limit = pd.to_numeric(df.iloc[:, EVAL_LIMIT_COL], errors="coerce").replace(0, np.nan)
    not_no = points != 0.0   # '안산다'가 아닌 사람 (정확히 일치하는 문자열 대신 점수로 판단)

    def stat(s: pd.Series) -> dict:
        return {"응답 수": int(s.notna().sum()), "최소": s.min(), "최대": s.max(), "평균": s.mean()}

    price_table = pd.DataFrame(
        [
            {"구분": "구매희망가 (전체)", **stat(price)},
            {"구분": "구매희망가 ('안산다' 제외)", **stat(price[not_no])},
            {"구분": "가격 리미트 (전체)", **stat(limit)},
            {"구분": "가격 리미트 ('안산다' 제외)", **stat(limit[not_no])},
        ]
    )
    return {
        "scores": scores,
        "total": float(scores.sum()),   # 항목별 평균의 합 (한 항목을 비운 응답자 때문에 총점이 깎이지 않게)
        "purchase_ratio": purchase_ratio,
        "purchase_n": int(len(valid)),
        "decision_dist": dist,
        "unknown_decisions": unknown,
        "price_table": price_table,
        "respondents": int(len(df)),
        "people": pd.DataFrame({"응답자": range(1, len(df) + 1), "구매의사": label.values,
                                "희망가": price.values, "리미트": limit.values}),
        "demand": demand_curve(limit),
    }


def demand_curve(limit: pd.Series, step: int = 5000) -> dict | None:
    """가격별로 '리미트가 그 가격 이상인 응답자' 비율, 그리고 가격 × 비율이 최대인 가격."""
    lim = limit.dropna()
    if lim.empty:
        return None
    prices = np.arange(0, lim.max() * 1.1 + step, step)
    pct = np.array([(lim >= p).mean() * 100 for p in prices])
    best = int(np.argmax(prices * pct))
    return {"prices": prices, "pct": pct, "best_price": float(prices[best]),
            "best_pct": float(pct[best]), "n": int(len(lim))}


# ─────────────────────────── 전체 실행 ───────────────────────────
def run_all(sheets: dict[str, pd.DataFrame], zero_is_blank: bool = False) -> dict:
    res: dict = {"stages": {}, "intensity": {}}
    for s in STAGES:
        if s in sheets:
            df = sheets[s]
            pref = preference_table(df, s)
            res["stages"][s] = {
                "pref": pref,
                "ratio": preference_ratio(pref),
                "taste": taste_profile(df, s, zero_is_blank),
                "extra": extra_metric(df, s, zero_is_blank),
                "negatives": negative_details(df, s),
                "words": comment_words(df, s),
            }
        if f"{s}_sum" in sheets:
            res["intensity"][s] = intensity_sums(sheets[f"{s}_sum"])
    if res["intensity"]:
        res["intensity_df"] = pd.DataFrame(res["intensity"]).fillna(0)
    res["comments"] = comments_table(sheets)
    if EVAL_SHEET in sheets:
        res["eval"] = evaluation_summary(sheets[EVAL_SHEET])
    return res


def results_to_excel(res: dict) -> bytes:
    """분석 결과를 엑셀 한 파일로 (기존 CSV 덮어쓰기 버그 대신)."""
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as xw:
        if "eval" in res:
            ev = res["eval"]
            pd.concat([ev["scores"], pd.Series({"총점": ev["total"]})]).rename("평균").to_frame() \
                .to_excel(xw, sheet_name="종합점수")
            ev["decision_dist"].rename("인원").to_frame().to_excel(xw, sheet_name="구매의사")
            ev["price_table"].to_excel(xw, sheet_name="가격", index=False)
        if "intensity_df" in res:
            d = res["intensity_df"].copy()
            d["합계"] = d.sum(axis=1)
            d.to_excel(xw, sheet_name="향미강도")
        for s, r in res["stages"].items():
            lbl = STAGES[s]["label"]
            r["pref"].to_excel(xw, sheet_name=f"선호도_{lbl}", index=False)
            if r["taste"] is not None:
                r["taste"].rename("평균").to_frame().to_excel(xw, sheet_name=f"맛프로필_{lbl}")
        neg = [r["negatives"] for r in res["stages"].values() if len(r["negatives"])]
        if neg:
            pd.concat(neg).to_excel(xw, sheet_name="부정응답", index=False)
        res["comments"].to_excel(xw, sheet_name="코멘트", index=False)
    return buf.getvalue()
