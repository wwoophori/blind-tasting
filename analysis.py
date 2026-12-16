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
    # summary: 맛 요약 서술 열 (없으면 None)
    "nose":   dict(label="노즈",   pref=(1, 16), comment=31, taste=None,     extra=None,             summary=None),
    "palate": dict(label="팔레트", pref=(1, 16), comment=39, taste=(31, 38), extra=(38, "바디감"),      summary=40),
    "finish": dict(label="피니시", pref=(1, 16), comment=39, taste=(32, 39), extra=(31, "피니시 길이"), summary=40),
}
INTENSITY_COLS = (16, 31)  # *_sum 시트의 Q~AE열 (향미 강도)

EVAL_SHEET = "종합평가"
EVAL_SCORE_COLS = (1, 5)   # B~E: 노즈/팔레트/피니시/밸런스 점수
EVAL_DECISION_COL = 8      # I: 구매의사
EVAL_PRICE_COL = 9         # J: 구매희망가
EVAL_LIMIT_COL = 10        # K: 가격리미트
EVAL_TEXT_COLS = {"장점": 5, "단점": 6, "총평": 7}   # F, G, H
# L~N열 = 건의사항·캐스크 추정·숙성 연수 추정. 예전 엑셀은 열 이름이 한 칸씩 밀려 있어서(예전 CSV의 열 순서 때문)
# 이름이나 위치 대신 내용으로 어느 열이 무엇인지 찾는다 (eval_guess_cols).
EVAL_GUESS_COLS = (11, 12, 13)
CASK_WORDS = r"셰리|쉐리|버번|sherry|bourbon|px|올로로소|피노|와인|포트|럼|캐스크|오크"

# 점수 만점 (기존 대본 기준)
SCORE_MAX = {"nose": 30, "palate": 30, "finish": 30, "balance": 10}

FLAVORS_KO = ["허브", "플로럴", "과일", "시트러스", "천연당류", "가공당류", "유제품", "베리",
              "시리얼", "세이버리", "향신료", "그래시", "피트", "우디", "케미컬"]

# 있으면 쓰는 시트: 단계별로 '느꼈다(1)/못 느꼈다(0)' 표시 (시트 이름 오타 plate_bool 포함)
BOOL_SHEETS = {"nose": ["nose_bool"], "palate": ["palate_bool", "plate_bool"], "finish": ["finish_bool"]}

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
            optional = {n for names in BOOL_SHEETS.values() for n in names}
            for s, df in book.items():
                if s.strip() in SHEET_NAMES or s.strip() in optional:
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


def _pref_value(v):
    """선호도 칸 값. 같은 향미를 두 칸에 고르면 '2,3'처럼 들어오는데, 한 사람 한 응답으로 보고 평균(2.5)을 쓴다."""
    if isinstance(v, str) and "," in v:
        nums = pd.to_numeric(pd.Series([p.strip() for p in v.split(",")]), errors="coerce").dropna()
        nums = nums[nums > 0]
        return float(nums.mean()) if len(nums) else np.nan
    return pd.to_numeric(v, errors="coerce")


def _pref(df: pd.DataFrame) -> pd.DataFrame:
    return df.apply(lambda col: col.map(_pref_value)).astype(float)


def _num(df: pd.DataFrame) -> pd.DataFrame:
    return df.apply(pd.to_numeric, errors="coerce")


# ─────────────────────────── 선호도 (1~5점, 0=무응답) ───────────────────────────
def preference_table(df: pd.DataFrame, stage: str) -> pd.DataFrame:
    a, b = STAGES[stage]["pref"]
    data = _pref(df.iloc[:, a:b])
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
    pref = _pref(df.iloc[:, a:b])
    col = STAGES[stage]["comment"]
    comments = df.iloc[:, col] if df.shape[1] > col else pd.Series([np.nan] * len(df))
    rows = []
    for idx in range(len(df)):
        parsed = parse_comment_cell(comments.iloc[idx])
        for j in range(pref.shape[1]):
            v = pref.iat[idx, j]
            if pd.notna(v) and 1 <= v < 3:   # 부정 = 3점 미만 (두 번 고른 향미의 평균 2.5도 포함)
                num = j + 1
                related = [t for k, t in parsed if k == num]
                rows.append({
                    "단계": STAGES[stage]["label"],
                    "응답자": idx + 1,
                    "향미": FLAVORS[j],
                    "점수": int(v) if float(v).is_integer() else round(float(v), 1),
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


# ─────────────────────────── AI용 분석 결과(JSON) ───────────────────────────
def _r(v, nd=2):
    """JSON에 넣을 숫자 정리 (NaN → None, numpy → 파이썬 숫자)."""
    if v is None:
        return None
    try:
        if pd.isna(v):
            return None
    except (TypeError, ValueError):
        pass
    if isinstance(v, (np.integer,)):
        return int(v)
    if isinstance(v, (float, np.floating)):
        f = round(float(v), nd)
        return int(f) if f.is_integer() and nd == 0 else f
    return v


def _text(v) -> str | None:
    if v is None or (not isinstance(v, str) and pd.isna(v)):
        return None
    t = str(v).strip()
    return t or None


def _col(df: pd.DataFrame, idx: int) -> pd.Series:
    return df.iloc[:, idx] if df is not None and df.shape[1] > idx else pd.Series([None] * (0 if df is None else len(df)))


def _bool_sheet(sheets: dict, stage: str) -> pd.DataFrame | None:
    for name in BOOL_SHEETS.get(stage, []):
        if name in sheets:
            return sheets[name]
    return None


def eval_guess_cols(ev_df: pd.DataFrame) -> dict[str, int | None]:
    """종합평가 L~N열 중 캐스크 추정·숙성 연수 추정 열을 내용으로 찾는다."""
    cols = [c for c in EVAL_GUESS_COLS if ev_df is not None and ev_df.shape[1] > c]
    if not cols:
        return {"cask": None, "age": None}

    def ratio(c, pattern):
        v = ev_df.iloc[:, c].dropna().astype(str)
        return v.str.contains(pattern, case=False, regex=True).mean() if len(v) else 0.0

    cask = max(cols, key=lambda c: ratio(c, CASK_WORDS))
    rest = [c for c in cols if c != cask]
    age = max(rest, key=lambda c: ratio(c, r"^\s*\d+\s*(?:년|y|yo|years?)?")) if rest else None
    return {"cask": cask if ratio(cask, CASK_WORDS) > 0.3 else None,
            "age": age if age is not None and ratio(age, r"\d") > 0.5 else None}


def build_facts(res: dict, sheets: dict[str, pd.DataFrame], whisky: str = "") -> dict:
    """다른 AI가 대본 검수·인사이트 작성에 그대로 쓸 수 있는 분석 결과.
    숫자는 모두 여기서 계산해 둔다 (AI가 직접 계산하지 않아도 되게)."""
    ev_df = sheets.get(EVAL_SHEET)
    n = int(len(ev_df)) if ev_df is not None else max((len(sheets[s]) for s in STAGES if s in sheets), default=0)
    facts: dict = {
        "meta": {
            "whisky": whisky or None,
            "respondents": n,
            "respondent_id_rule": "응답자 번호 = 엑셀 행 순서(1부터)",
            "rules": {
                "preference": "향미 선호도는 1~5점. 4~5=긍정, 3=중립, 1~2=부정. 0은 무응답으로 제외.",
                "intensity": "향미 강도 합계는 *_sum 시트의 강도 점수를 응답자 전체에 대해 더한 값.",
                "taste": "맛 강도(0~5)·바디감·피니시 길이의 0은 '느끼지 못함 = 0점'으로 평균에 포함. pct = 평균/5×100.",
                "scores": "점수 만점: 노즈 30, 팔레트 30, 피니시 30, 밸런스 10, 총점 100. pct = 평균/만점×100.",
                "purchase_score": "구매의사 점수 = 산다 1, 고민 0.7, 안산다 0의 평균 × 100.",
                "price": "구매희망가·가격 리미트의 0원은 무응답으로 제외.",
                "stage_ratio_average": "종합 호불호 비율은 세 단계 비율의 단순 평균 (pooled는 전체 응답을 합친 비율).",
            },
        },
    }

    # ── 종합 평가
    if "eval" in res:
        ev = res["eval"]
        sc = ev["scores"]
        keys = ["nose", "palate", "finish", "balance"]
        score_raw = _num(ev_df.iloc[:, EVAL_SCORE_COLS[0]:EVAL_SCORE_COLS[1]])
        totals = score_raw.sum(axis=1, min_count=1)
        people = ev["people"]
        overall = {
            "scores": {k: {"mean": _r(v), "max": SCORE_MAX[k], "pct": _r(v / SCORE_MAX[k] * 100),
                           "min": _r(score_raw.iloc[:, i].min()), "max_given": _r(score_raw.iloc[:, i].max())}
                       for i, (k, v) in enumerate(zip(keys, sc.values))},
            "total": {"mean": _r(ev["total"]), "max": 100, "respondent_min": _r(totals.min()),
                      "respondent_max": _r(totals.max())},
            "total_by_decision": {d: _r(totals[people["구매의사"] == d].mean())
                                  for d in ["산다", "고민", "안산다"] if (people["구매의사"] == d).any()},
        }
        facts["overall"] = overall
        dm = ev["demand"]
        lim = people["리미트"]
        facts["purchase"] = {
            "decision_counts": {k: int(v) for k, v in ev["decision_dist"].items()},
            "purchase_score_pct": _r(ev["purchase_ratio"]),
            "price_stats": [{k: _r(v, 0) if k in ("최소", "최대", "평균") else v for k, v in row.items()}
                            for row in ev["price_table"].to_dict("records")],
            "buyers_only_mean": {"희망가": _r(people.loc[people["구매의사"] == "산다", "희망가"].mean(), 0),
                                 "리미트": _r(people.loc[people["구매의사"] == "산다", "리미트"].mean(), 0)},
            "limit_at_or_above": {f"{p:,}원": int((lim >= p).sum()) for p in range(50000, 350001, 10000)},
            "revenue_max_price": _r(dm["best_price"], 0) if dm else None,
            "revenue_max_buyers_pct": _r(dm["best_pct"]) if dm else None,
        }

    # ── 단계별
    stages = {}
    pooled = []
    for s, r in res["stages"].items():
        df = sheets[s]
        pref = r["pref"].copy()
        pref.insert(1, "향미_ko", FLAVORS_KO[: len(pref)])
        pooled.append(pref)
        st: dict = {
            "label": STAGES[s]["label"],
            "preference_ratio_pct": {k: _r(v) for k, v in r["ratio"].items()},
            "preference": [{k: _r(v) for k, v in row.items()} for row in pref.to_dict("records")],
        }
        if s in res["intensity"]:
            inten = res["intensity"][s]
            sum_df = sheets[f"{s}_sum"]
            det = (_num(sum_df.iloc[:, INTENSITY_COLS[0]:INTENSITY_COLS[1]]) > 0).sum()
            st["intensity"] = [{"향미": f, "향미_ko": FLAVORS_KO[i], "합계": _r(inten.iloc[i]),
                                "강도를_적은_사람": int(det.iloc[i])}
                               for i, f in enumerate(inten.index)]
            st["intensity_total"] = _r(inten.sum())
            st["flavors_picked_per_person"] = _r(float(det.sum()) / n if n else None)
        bdf = _bool_sheet(sheets, s)
        if bdf is not None:
            flags = _num(bdf.iloc[:, 1:16]) > 0
            st["felt_count"] = {FLAVORS_KO[i]: int(flags.iloc[:, i].sum()) for i in range(flags.shape[1])}
        if r["taste"] is not None:
            st["taste"] = {ko: {"mean": _r(v), "pct": _r(v / 5 * 100)}
                           for ko, v in zip(TASTE_KO, r["taste"].values)}
        if r["extra"]:
            label, mean, cnt = r["extra"]
            col = STAGES[s]["extra"][0]
            dist = _num(df.iloc[:, [col]]).iloc[:, 0].value_counts().sort_index()
            st["extra"] = {"name": label, "mean": _r(mean), "pct": _r(mean / 5 * 100), "n": cnt,
                           "distribution": {str(int(k)): int(v) for k, v in dist.items()}}
        comments = defaultdict(list)
        for idx, cell in enumerate(_col(df, STAGES[s]["comment"])):
            for k, t in parse_comment_cell(cell):
                comments[FLAVORS_KO[k - 1] if 1 <= k <= 15 else str(k)].append({"응답자": idx + 1, "코멘트": t})
        st["comments_by_flavor"] = dict(comments)
        stages[s] = st
    facts["stages"] = stages

    if stages:
        ratios = [st["preference_ratio_pct"] for st in stages.values()]
        allp = pd.concat(pooled)
        tot = allp[["긍정(4~5)", "중립(3)", "부정(1~2)"]].sum()
        facts["preference_overall"] = {
            "stage_average_pct": {k: _r(np.mean([r[k] for r in ratios])) for k in ["긍정(4~5)", "중립(3)", "부정(1~2)"]},
            "pooled_pct": {k: _r(v / tot.sum() * 100) for k, v in tot.items()},
        }
        # 향미별 세 단계 합산 선호도
        raw = []
        for s in stages:
            a, b = STAGES[s]["pref"]
            d = _pref(sheets[s].iloc[:, a:b])
            raw.append(d[(d >= 1) & (d <= 5)].set_axis(FLAVORS_KO[: d.shape[1]], axis=1))
        allraw = pd.concat(raw)
        facts["flavor_preference_all_stages"] = sorted(
            [{"향미_ko": f, "응답": int(allraw[f].notna().sum()), "평균": _r(allraw[f].mean()),
              "긍정": int((allraw[f] > 3).sum()), "부정": int((allraw[f] < 3).sum())}
             for f in allraw.columns if allraw[f].notna().any()],
            key=lambda x: -x["평균"])
        if "intensity_df" in res:
            facts["intensity_all_stages"] = {FLAVORS_KO[FLAVORS.index(f)]: _r(v)
                                             for f, v in res["intensity_df"].sum(axis=1).sort_values(ascending=False).items()}

    # ── 응답자별 원자료 (누가 무엇을 썼는지 근거로 쓰기 위해)
    gc = eval_guess_cols(ev_df) if ev_df is not None else {"cask": None, "age": None}
    rows = []
    for i in range(n):
        row: dict = {"응답자": i + 1}
        if ev_df is not None:
            p = res["eval"]["people"].iloc[i]
            row.update({"구매의사": p["구매의사"], "구매희망가": _r(p["희망가"], 0), "가격리미트": _r(p["리미트"], 0)})
            row["점수"] = {k: _r(v) for k, v in zip(["nose", "palate", "finish", "balance"],
                                                   _num(ev_df.iloc[[i], EVAL_SCORE_COLS[0]:EVAL_SCORE_COLS[1]]).iloc[0])}
            for name, col in EVAL_TEXT_COLS.items():
                row[name] = _text(_col(ev_df, col).iloc[i])
            row["캐스크_추정"] = _text(ev_df.iloc[i, gc["cask"]]) if gc["cask"] is not None else None
            row["숙성연수_추정"] = _text(ev_df.iloc[i, gc["age"]]) if gc["age"] is not None else None
        for s in STAGES:
            if s in sheets and i < len(sheets[s]):
                df = sheets[s]
                row[f"{STAGES[s]['label']}_코멘트"] = [
                    f"{FLAVORS_KO[k - 1] if 1 <= k <= 15 else k}: {t}"
                    for k, t in parse_comment_cell(_col(df, STAGES[s]["comment"]).iloc[i])]
                if STAGES[s]["summary"] is not None:
                    row[f"{STAGES[s]['label']}_요약"] = _text(_col(df, STAGES[s]["summary"]).iloc[i])
        rows.append(row)
    facts["respondents"] = rows

    # ── 블라인드 추정 (캐스크 / 숙성 연수)
    if gc["cask"] is not None and gc["age"] is not None:
        cask = ev_df.iloc[:, gc["cask"]].astype(str)
        sherry = cask.str.contains("셰리|쉐리|sherry|px|PX|올로로소|피노", case=False, regex=True)
        bourbon = cask.str.contains("버번|bourbon", case=False, regex=True)
        ages = pd.to_numeric(ev_df.iloc[:, gc["age"]].astype(str).str.extract(r"(\d+)")[0], errors="coerce")
        facts["blind_guess"] = {
            "cask_mentions": {"셰리_언급": int(sherry.sum()), "버번만": int((bourbon & ~sherry).sum()),
                              "응답": int(cask.replace("nan", np.nan).notna().sum())},
            "age_guess": {"응답": int(ages.notna().sum()), "평균": _r(ages.mean(), 1), "중앙값": _r(ages.median(), 1),
                          "최빈": [int(v) for v in ages.mode().tolist()],
                          "분포": {str(int(k)): int(v) for k, v in ages.value_counts().sort_index().items()}},
        }

    # ── 향미를 평가한 사람의 구매의사 분포 (호불호가 구매에 미친 영향 참고용)
    if ev_df is not None and stages:
        dec = res["eval"]["people"]["구매의사"]
        by = {}
        for fi, f in enumerate(FLAVORS_KO):
            rated = np.zeros(n, dtype=bool)
            for s in stages:
                a, _ = STAGES[s]["pref"]
                v = _pref(sheets[s].iloc[:, [a + fi]]).iloc[:, 0]
                rated |= ((v >= 1) & (v <= 5)).fillna(False).to_numpy()
            if rated.any():
                by[f] = {"평가한_사람": int(rated.sum()), **{d: int(((dec == d).to_numpy() & rated).sum())
                                                         for d in ["산다", "고민", "안산다"]}}
        facts["flavor_raters_by_decision"] = by
    return facts


def facts_to_json(facts: dict) -> str:
    import json
    return json.dumps(facts, ensure_ascii=False, indent=2, default=lambda o: _r(o) if not isinstance(o, str) else o)
