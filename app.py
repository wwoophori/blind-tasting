"""테이스팅 설문 분석 대시보드 — 파일을 올리면 결과가 한 페이지에 모두 나온다."""
import re

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import analysis as A

st.set_page_config(page_title="테이스팅 리포트", page_icon="🥃", layout="wide")

STAGE_COLORS = {"nose": "#C9A227", "palate": "#B5532F", "finish": "#5B3A29"}


@st.cache_data(show_spinner="분석 중…")
def analyze(files: tuple, zero_is_blank: bool):
    sheets, notes = A.load_workbook(list(files))
    return A.run_all(sheets, zero_is_blank), notes, sorted(sheets)


def won(v) -> str:
    return "—" if pd.isna(v) else f"{v:,.0f}원"


def show(fig, height=380, margin=None):
    fig.update_layout(height=height, margin=margin or dict(l=10, r=10, t=70, b=10),
                      title=dict(y=0.98, yanchor="top"),
                      legend=dict(orientation="h", y=1.0, yanchor="bottom", x=0, traceorder="normal"))
    st.plotly_chart(fig, width="stretch", config={"displayModeBar": False})


# ─────────────────────────── 사이드바: 업로드 ───────────────────────────
with st.sidebar:
    st.header("🥃 설문 파일 올리기")
    uploads = st.file_uploader(
        "엑셀(.xlsx) 1개, 또는 시트별 CSV 여러 개",
        type=["xlsx", "xlsm", "csv"],
        accept_multiple_files=True,
        help="CSV는 파일 이름 끝이 시트 이름이어야 해요. 예: 맥15_nose.csv, 맥15_nose_sum.csv, 맥15_종합평가.csv",
    )
    default_name = ""
    if uploads:
        default_name = re.sub(r"(_?(nose|palate|finish)(_sum)?|_?종합평가)?\.(xlsx|xlsm|csv)$", "",
                              uploads[0].name, flags=re.I)
    whisky = st.text_input("위스키 이름", value=default_name)
    zero_is_blank = st.toggle(
        "맛·바디감·길이에서 0을 무응답으로 보기", value=False,
        help="선호도는 항상 0을 무응답으로 빼요. 맛 프로필·바디감·피니시 길이에서도 0이 '안 적음'이라면 켜세요.",
    )

if not uploads:
    st.title("🥃 테이스팅 리포트")
    st.info("왼쪽에서 설문 엑셀 파일을 올리면 분석 결과가 이 페이지에 한 번에 나와요.")
    st.markdown(
        "**필요한 시트:** `nose`, `nose_sum`, `palate`, `palate_sum`, `finish`, `finish_sum`, `종합평가`  \n"
        "시트가 일부 없으면 그 부분만 빼고 보여줘요."
    )
    st.stop()

files = tuple((f.name, f.getvalue()) for f in uploads)
try:
    res, notes, found = analyze(files, zero_is_blank)
except Exception as e:  # 파일 형식이 예상과 다를 때 화면에 원인을 보여줌
    st.error(f"파일을 분석하지 못했어요: {e}")
    st.stop()

st.title(f"🥃 {whisky or '테이스팅'} 리포트")
for n in notes:
    st.warning(n)

with st.sidebar:
    st.divider()
    st.download_button("📥 결과 전체를 엑셀로 받기", A.results_to_excel(res),
                       file_name=f"{whisky or 'tasting'}_분석결과.xlsx", width="stretch")
    st.caption("읽은 시트: " + ", ".join(found))

stages = res["stages"]

# ─────────────────────────── 1. 종합평가 ───────────────────────────
if "eval" in res:
    ev = res["eval"]
    st.subheader("종합평가")
    st.caption(f"응답자 {ev['respondents']}명")
    sc = ev["scores"]
    cols = st.columns(len(sc) + 1)
    for c, (k, v) in zip(cols, sc.items()):
        c.metric(str(k).replace("_score", "").replace("_", " "), f"{v:.1f}")
    cols[-1].metric("구매의사 점수", f"{ev['purchase_ratio']:.1f}%",
                    help="산다=1, 고민=0.7, 안산다=0 으로 계산한 평균")

    left, right = st.columns([1, 1.4])
    with left:
        d = ev["decision_dist"]
        d = d[d > 0]
        fig = go.Figure(go.Bar(
            x=d.values, y=d.index, orientation="h", text=d.values, textposition="outside",
            marker_color=[{"산다": "#2E7D32", "고민": "#F9A825", "안산다": "#C62828"}.get(i, "#9E9E9E") for i in d.index],
        ))
        fig.update_layout(title="구매의사", yaxis=dict(autorange="reversed"), xaxis_title="인원")
        show(fig, 260)
    with right:
        pt = ev["price_table"].copy()
        for c in ["최소", "최대", "평균"]:
            pt[c] = pt[c].map(won)
        st.markdown("**가격** (0원은 무응답으로 제외)")
        st.dataframe(pt, hide_index=True, width="stretch")
    if ev["unknown_decisions"]:
        st.warning("구매의사에서 산다/고민/안산다로 분류 못 한 응답: " + ", ".join(ev["unknown_decisions"]))

# ─────────────────────────── 2. 향미 강도 ───────────────────────────
if "intensity_df" in res:
    st.divider()
    st.subheader("향미 강도 합계")
    idf = res["intensity_df"].reindex(A.FLAVOR_ORDER)
    fig = go.Figure()
    for s in idf.columns:
        fig.add_bar(x=idf.index, y=idf[s], name=A.STAGES[s]["label"], marker_color=STAGE_COLORS[s])
    total = idf.sum(axis=1)
    fig.add_scatter(x=idf.index, y=total, mode="text", text=[f"{v:.0f}" for v in total],
                    textposition="top center", showlegend=False, hoverinfo="skip")
    fig.update_layout(barmode="stack", title="전체 (노즈 + 팔레트 + 피니시)",
                      yaxis=dict(range=[0, total.max() * 1.15 if total.max() else 1]))
    show(fig, 420)

    cols = st.columns(len(idf.columns))
    for c, s in zip(cols, idf.columns):
        with c:
            v = idf[s]
            fig = go.Figure(go.Bar(x=v.index, y=v.values, text=[f"{x:.0f}" for x in v.values],
                                   textposition="outside",
                                   marker_color=[A.FLAVOR_COLORS[f] for f in v.index]))
            fig.update_layout(title=A.STAGES[s]["label"], xaxis_tickangle=-60,
                              yaxis=dict(range=[0, v.max() * 1.2 if v.max() else 1]))
            show(fig, 340)

# ─────────────────────────── 3. 맛 프로필 ───────────────────────────
taste_stages = {s: r for s, r in stages.items() if r["taste"] is not None}
if taste_stages:
    st.divider()
    st.subheader("맛 프로필")
    left, right = st.columns([1.3, 1])
    with left:
        fig = go.Figure()
        for s, r in taste_stages.items():
            t = r["taste"]
            labels = [f"{ko}" for ko in A.TASTE_KO[: len(t)]]
            fig.add_scatterpolar(r=list(t.values) + [t.values[0]], theta=labels + [labels[0]],
                                 fill="toself", name=A.STAGES[s]["label"], opacity=0.55,
                                 line_color=STAGE_COLORS[s])
        fig.update_layout(polar=dict(radialaxis=dict(range=[0, 5], dtick=1, angle=90, tickfont_size=10),
                                     angularaxis=dict(rotation=90, direction="clockwise")))
        show(fig, 460, margin=dict(l=60, r=60, t=50, b=40))
        st.caption("평균 점수 (0~5)")
    with right:
        for s, r in stages.items():
            if r["extra"]:
                label, mean, n = r["extra"]
                st.metric(f"{A.STAGES[s]['label']} · {label}", f"{mean:.2f}", help=f"응답 {n}개 평균")
        tdf = pd.DataFrame({A.STAGES[s]["label"]: r["taste"].values for s, r in taste_stages.items()},
                           index=A.TASTE_KO[:7]).round(2)
        st.dataframe(tdf, width="stretch")
        if not zero_is_blank:
            st.caption("0도 점수로 넣어 평균을 냈어요. 0이 '안 적음'이면 사이드바 토글을 켜세요.")

# ─────────────────────────── 4. 향미 선호도 ───────────────────────────
if stages:
    st.divider()
    st.subheader("향미 선호도")
    st.caption("1~5점 응답만 집계 (0은 무응답). 칸 안 숫자는 평균, 괄호는 응답 수예요. 응답 수가 적은 칸은 참고만 하세요.")
    left, right = st.columns([1.5, 1])
    with left:
        mean = pd.DataFrame({A.STAGES[s]["label"]: r["pref"].set_index("향미")["평균"] for s, r in stages.items()})
        cnt = pd.DataFrame({A.STAGES[s]["label"]: r["pref"].set_index("향미")["응답 수"] for s, r in stages.items()})
        mean, cnt = mean.reindex(A.FLAVOR_ORDER), cnt.reindex(A.FLAVOR_ORDER)
        text = [[("" if pd.isna(m) else f"{m:.1f} ({int(n)})") for m, n in zip(mr, nr)]
                for mr, nr in zip(mean.values, cnt.values)]
        fig = go.Figure(go.Heatmap(
            z=mean.values, x=mean.columns, y=mean.index, text=text, texttemplate="%{text}",
            colorscale="RdYlGn", zmin=1, zmax=5, xgap=2, ygap=2,
            colorbar=dict(title="평균", tickvals=[1, 2, 3, 4, 5]),
            hovertemplate="%{y} · %{x}<br>%{text}<extra></extra>",
        ))
        fig.update_layout(title="향미별 평균 점수", yaxis=dict(autorange="reversed"))
        show(fig, 560)
    with right:
        fig = go.Figure()
        labels = [A.STAGES[s]["label"] for s in stages]
        for key, color in [("긍정(4~5)", "#2E7D32"), ("중립(3)", "#BDBDBD"), ("부정(1~2)", "#C62828")]:
            vals = [stages[s]["ratio"][key] for s in stages]
            fig.add_bar(y=labels, x=vals, name=key, orientation="h", marker_color=color,
                        text=[f"{v:.0f}%" for v in vals], textposition="inside")
        fig.update_layout(barmode="stack", title="긍정 / 중립 / 부정 비율",
                          xaxis=dict(range=[0, 100], ticksuffix="%"), yaxis=dict(autorange="reversed"))
        show(fig, 300)
        st.caption(" · ".join(f"{A.STAGES[s]['label']} {stages[s]['ratio']['전체 응답']}개"
                              for s in stages) + " 응답 기준")

    with st.expander("단계별 선호도 표 보기"):
        cols = st.columns(len(stages))
        for c, (s, r) in zip(cols, stages.items()):
            c.markdown(f"**{A.STAGES[s]['label']}**")
            c.dataframe(r["pref"], hide_index=True, width="stretch", height=565)

# ─────────────────────────── 5. 코멘트 ───────────────────────────
st.divider()
st.subheader("코멘트")
neg = [r["negatives"] for r in stages.values() if len(r["negatives"])]
if neg:
    st.markdown("**낮은 점수(1~2점)를 준 향미와 그 향미에 남긴 코멘트**")
    neg = pd.concat(neg)
    if st.checkbox("코멘트를 남긴 것만 보기", value=True):
        neg = neg[neg["그 향미에 남긴 코멘트"] != "(코멘트 없음)"]
    st.dataframe(neg, hide_index=True, width="stretch")

ct = res["comments"]
text_cols = [c for c in ct.columns if c not in ("번호", "향미")]
ct = ct[(ct[text_cols] != "").any(axis=1)] if text_cols else ct
if len(ct):
    with st.expander("향미별 전체 코멘트", expanded=True):
        st.dataframe(ct, hide_index=True, width="stretch")
