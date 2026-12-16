"""구글폼 응답 CSV → 분석용 시트 (기존 preprocessing_navi_gui_ver2 프로그램을 그대로 옮긴 것).

ver2와 결과가 같도록 옮겼고, 바꾼 점은 세 가지다.
- 응답자 구분 번호(pid)는 행 번호로 만든다. (ver2는 98번째 열을 썼는데, 구글폼에 '점수' 열이 생긴 뒤로 그 열이 비어 있어 멈췄다)
- 향미 선택지는 문구 전체가 아니라 앞 번호("1.", "2." …)로 맞춘다. 선택지 문구를 조금 고쳐도 돌아간다.
- sklearn·tkinter 없이 pandas만 쓴다.
"""
from __future__ import annotations

import io
import re

import numpy as np
import pandas as pd

CATEGORIES = [
    "1. 허브계 (블랙티, 그린티, 페퍼민트, 티트리, 솔, 유칼립투스, 팬낼 등)",
    "2. 플로럴계 (캐모마일, 자스민, 히비스커스, 백합, 바이올렛,엘더플라워, 베르가뭇  등)",
    "3. 과일계 (망고, 수박, 파파야, 파인애플, 복숭아, 살구, 무화과, 사과, 모과,  등)",
    "4. 시트러스계 (자몽, 오랜지, 만다린 등)",
    "5. 천연당류계 (꿀, 바닐라, 카카오 등)",
    "6. 가공당류계 (메이플시럽, 흑설탕, 초콜렛 등)",
    "7. 유제품계 (치즈, 요거트, 버터,생크림, 마요네즈, 연유, 발효취 등 )",
    "8. 베리계 (베리, 포도, 블랙커런트 등)",
    "9. 시리얼계 (몰트, 옥수수, 피스타치오, 잣, 땅콩, 호두, 고구마, 참기름 등)",
    "10. 세이버리계 (스모크, 훈제고기, 베이컨 구이, 육포,  구운양파,  건어물, 머스크, 엠버 등 )",
    "11. 향신료계 (감초, 팔각, 육두구, 정향, 큐민, 담배, 고수씨 등)",
    "12. 그래시계 (풀, 녹색채소, 오이, 파프리카, 호박, 올리브, 인삼, 감자 등)",
    "13. 피트계 ( 흙, 해조류, 숯, 재, 정로환, 치과크레졸  등)",
    "14. 우디계 (마른목각, 젖은나무, 목단향, 버섯 등)",
    "15. 케미컬계 ( 고무, 매니큐어, 레진, 비누, 곰팡내, 메니큐어리무버 등)",
]
NAMES = ["1허브", "2플로럴", "3과일", "4시트러스", "5천연당류", "6가공당류", "7유제품", "8베리",
         "9시리얼", "10세이버리", "11향신료", "12그래시", "13피트", "14우디", "15케미컬"]

# 구글폼 CSV 열 위치 (0부터). ver2와 같다.
EMAIL, TEST_NO = 1, 2
NOSE_SLOTS = [(3 + 4 * i, 4 + 4 * i, 5 + 4 * i, 6 + 4 * i) for i in range(7)]      # (선택, 서술, 긍정/부정, 강도)
NOSE_EXTRA = 31
PALATE_TASTE = list(range(32, 40))   # 단·쓴·짠·신·감칠·매운·떫은·바디감
PALATE_SUMMARY, PALATE_EXTRA = 40, 57
PALATE_SLOTS = [(41 + 4 * i, 42 + 4 * i, 43 + 4 * i, 44 + 4 * i) for i in range(4)]
FINISH_TASTE = list(range(58, 66))   # 길이·단·쓴·짠·신·감칠·매운·떫은
FINISH_SUMMARY, FINISH_EXTRA = 66, 83
FINISH_SLOTS = [(67 + 4 * i, 68 + 4 * i, 69 + 4 * i, 70 + 4 * i) for i in range(4)]
COMPOSITE = list(range(84, 97))
COMPOSITE_NAMES = ["nose_score", "palate_score", "finish_score", "balance_score", "장점", "단점", "총평",
                   "구매희망여부", "구매희망가", "가격_limit", "설문개선건의사항", "추정 캐스크 타입", "추정 숙성 년수"]
PALATE_TASTE_NAMES = ["p_단맛", "p_쓴맛", "p_짠맛", "p_신맛", "p_감칠맛", "p_매운맛", "p_떫은맛", "p_볼륨감(바디감)"]
FINISH_TASTE_NAMES = ["f_길이", "f_단맛", "f_쓴맛", "f_짠맛", "f_신맛", "f_감칠맛", "f_매운맛", "f_떫은맛"]
KEYS = ["email", "test_no", "pid"]


def is_form_csv(df: pd.DataFrame) -> bool:
    """구글폼 원본 CSV인지 (열 97개 이상, 3번째 열이 TEST No.)."""
    return df.shape[1] >= 97 and "test" in str(df.columns[TEST_NO]).lower()


def read_form_csv(data: bytes) -> pd.DataFrame:
    for enc in ("utf-8-sig", "cp949"):
        try:
            return pd.read_csv(io.BytesIO(data), encoding=enc)
        except UnicodeDecodeError:
            continue
    raise ValueError("CSV 인코딩을 읽을 수 없어요 (UTF-8 / CP949 아님)")


def _category_number(v) -> int | None:
    m = re.match(r"\s*(\d+)", str(v))
    return int(m.group(1)) if m else None


def _fmt(v: float) -> str:
    f = float(v)
    return str(int(f)) if f.is_integer() else str(f)


def _encode(df: pd.DataFrame, slots, t: str) -> pd.DataFrame:
    """칸(슬롯)들을 세로로 쌓고 향미 15개로 원핫 (ver2 process_and_encode)."""
    summ = f"{t}_incense_summary"
    parts = []
    for c, s, pn, st in slots:
        part = pd.DataFrame({"email": df.iloc[:, EMAIL], "test_no": df.iloc[:, TEST_NO], t: df.iloc[:, c],
                             summ: df.iloc[:, s], "pn": df.iloc[:, pn], "st": df.iloc[:, st], "pid": df["pid"]})
        parts.append(part)
    x = pd.concat(parts, axis=0, ignore_index=True)
    x = x.dropna(subset=[c for c in x.columns if c != summ], how="any").reset_index(drop=True)
    x[summ] = x[summ].astype(object).where(x[summ].notna(), "-")
    num = x[t].map(_category_number)
    bad = sorted(set(x.loc[num.isna() | ~num.between(1, 15), t].astype(str)))
    if bad:
        raise ValueError(f"향미 선택지를 알아볼 수 없어요: {bad[:3]}")
    x[summ] = num.astype(int).astype(str) + "_" + x[summ].astype(str)
    for i, cat in enumerate(CATEGORIES, start=1):
        x[f"{t}_{cat}"] = (num == i).astype(float)
    return x.drop(columns=[t])


def _group(x: pd.DataFrame, t: str, mode: str) -> pd.DataFrame:
    """응답자별로 묶기. mode='list' → 'nose' 시트 (값을 쉼표로 나열),
    mode='sum' → 'nose_sum' 시트 (긍정/부정은 평균 반올림, 강도는 합)."""
    summ = f"{t}_incense_summary"
    cats = [f"{t}_{c}" for c in CATEGORIES]
    x = x.copy()
    x[summ] = x[summ].astype(str)
    x[summ] = x.groupby(KEYS)[summ].transform(lambda s: ",".join(s))
    results = []
    for scalar in ["pn", "st"]:
        w = x[KEYS + cats].copy()
        w[cats] = w[cats].multiply(pd.to_numeric(x[scalar], errors="coerce"), axis=0)
        if mode == "list":
            w = w.groupby(KEYS).agg(lambda s: ",".join(_fmt(v) for v in s[s != 0]) if (s != 0).any() else "0")
        elif scalar == "pn":
            w = w.groupby(KEYS).mean().round()
        else:
            w = w.groupby(KEYS).sum()
        w.columns = [f"{n}_{scalar}" for n in NAMES]
        results.append(w)
    g = x.groupby(KEYS).first().reset_index()[KEYS + [summ]]
    for r in results:
        g = g.merge(r.reset_index(), on=KEYS, how="left")
    return g


def _counts(x: pd.DataFrame, t: str) -> pd.DataFrame:
    cats = [f"{t}_{c}" for c in CATEGORIES]
    return x[KEYS + cats].groupby(KEYS).sum().reset_index()


def _move_before_last(df: pd.DataFrame, col: str, n_last: int) -> pd.DataFrame:
    """열을 빼서 맨 뒤 n_last개 열 바로 앞에 넣는다 (ver2의 '가독성 좋게 열 순서 변경')."""
    s = df.pop(col)
    df.insert(len(df.columns) - n_last, col, s)
    return df


def convert(raw: pd.DataFrame) -> dict[str, pd.DataFrame]:
    """구글폼 CSV 전체 → ver2와 같은 시트 10장 (모든 품목 포함)."""
    df = raw.iloc[:, :97].copy()
    df["pid"] = np.arange(len(df))
    key_df = pd.DataFrame({"email": df.iloc[:, EMAIL], "test_no": df.iloc[:, TEST_NO], "pid": df["pid"]})
    sheets = {}

    # ── 노즈
    x = _encode(df, NOSE_SLOTS, "n")
    ex = key_df.assign(extra_nose=df.iloc[:, NOSE_EXTRA].values)
    ex = ex[["email", "test_no", "extra_nose", "pid"]]
    nose = _group(x, "n", "list").merge(ex, on=KEYS, how="right")
    nose_sum = _group(x, "n", "sum").merge(ex, on=KEYS, how="right")
    nose_bool = _counts(x, "n").merge(ex, on=KEYS, how="right").drop(columns=["extra_nose"])
    nose = _move_before_last(nose, "n_incense_summary", 1)
    nose_sum = _move_before_last(nose_sum, "n_incense_summary", 1)
    sheets.update(nose=nose, nose_sum=nose_sum, nose_bool=nose_bool)

    # ── 팔레트 / 피니시
    for t, slots, taste_cols, taste_names, summary_col, extra_col, name, bool_name in [
        ("p", PALATE_SLOTS, PALATE_TASTE, PALATE_TASTE_NAMES, PALATE_SUMMARY, PALATE_EXTRA, "palate", "plate_bool"),
        ("f", FINISH_SLOTS, FINISH_TASTE, FINISH_TASTE_NAMES, FINISH_SUMMARY, FINISH_EXTRA, "finish", "finish_bool"),
    ]:
        x = _encode(df, slots, t)
        ex = key_df[["email", "test_no"]].copy()
        for col, nm in zip(taste_cols, taste_names):
            ex[nm] = df.iloc[:, col].values
        ex[f"{t}_taste_summary"] = df.iloc[:, summary_col].values
        ex[f"{t}_extra_nose"] = df.iloc[:, extra_col].values
        ex["pid"] = df["pid"].values
        full = _group(x, t, "list").merge(ex, on=KEYS, how="right")
        full_sum = _group(x, t, "sum").merge(ex, on=KEYS, how="right")
        me = _counts(x, t).merge(ex, on=KEYS, how="right").drop(columns=[f"{t}_taste_summary", f"{t}_extra_nose"])
        for d in (full, full_sum):   # 향 고르기를 안 한 응답자는 0으로 (ver2와 같음)
            for c in d.columns[4:34]:
                d[c] = d[c].astype(object).where(d[c].notna(), 0)
        me.iloc[:, 3:] = me.iloc[:, 3:].fillna(0)
        me.iloc[:, 3:] = np.where(me.iloc[:, 3:] > 0, 1, 0)
        full = _move_before_last(full, f"{t}_incense_summary", 2)
        full_sum = _move_before_last(full_sum, f"{t}_incense_summary", 2)
        sheets.update({name: full, f"{name}_sum": full_sum, bool_name: me})

    # ── 종합평가
    comp = pd.DataFrame({"test_no": df.iloc[:, TEST_NO]})
    for col, nm in zip(COMPOSITE, COMPOSITE_NAMES):
        comp[nm] = df.iloc[:, col].values
    for nm in ["구매희망가", "가격_limit"]:   # 15 → 150,000원 (만원 단위로 적은 응답)
        v = pd.to_numeric(comp[nm], errors="coerce")
        comp[nm] = v.where(~((v > 0) & (v < 1000)), v * 10000)
    sheets["종합평가"] = comp

    order = ["nose", "nose_sum", "nose_bool", "palate", "palate_sum", "plate_bool",
             "finish", "finish_sum", "finish_bool", "종합평가"]
    return {k: sheets[k].drop(columns=["email", "pid"], errors="ignore") for k in order}


def test_numbers(sheets: dict[str, pd.DataFrame]) -> pd.Series:
    """품목 번호별 응답자 수 (CSV 순서대로)."""
    tn = sheets["종합평가"]["test_no"].astype(str)
    return tn.value_counts().reindex(list(dict.fromkeys(tn)))


def slice_test(sheets: dict[str, pd.DataFrame], test_no: str) -> dict[str, pd.DataFrame]:
    """한 품목 번호의 행만 잘라낸다 (예전에 손으로 하던 단계)."""
    return {k: v[v["test_no"].astype(str) == str(test_no)].reset_index(drop=True) for k, v in sheets.items()}


def to_excel(sheets: dict[str, pd.DataFrame]) -> bytes:
    buf = io.BytesIO()
    with pd.ExcelWriter(buf, engine="openpyxl") as xw:
        for k, v in sheets.items():
            v.to_excel(xw, sheet_name=k, index=False)
    return buf.getvalue()
