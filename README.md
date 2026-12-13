# 🥃 테이스팅 리포트

설문 엑셀을 올리면 노즈·팔레트·피니시·종합평가 분석과 그래프가 한 페이지에 나오는 Streamlit 앱.

## 파일
- `app.py` — 화면 (업로드 → 대시보드)
- `analysis.py` — 분석 로직. 엑셀 열 위치가 바뀌면 위쪽 **시트 구조 설정**만 고치면 됨
- `requirements.txt` — 파이썬 패키지
- `packages.txt` — 서버에 설치할 한글 폰트 (워드클라우드용, 지우면 안 됨)
- `.streamlit/config.toml` — 앱 설정

## 올리는 파일
- 엑셀(.xlsx) 1개: 시트 `nose`, `nose_sum`, `palate`, `palate_sum`, `finish`, `finish_sum`, `종합평가`
- 또는 시트별 CSV 여러 개: 파일 이름 끝을 시트 이름으로 (`맥15_nose.csv`, `맥15_nose_sum.csv`, …, `맥15_종합평가.csv`)

## 배포 (Streamlit Community Cloud)
1. GitHub에 새 저장소를 만들고 이 폴더의 파일을 그대로 올린다 (`.streamlit` 폴더 포함)
2. share.streamlit.io → **Create app** → 저장소 / 브랜치 `main` / 파일 `app.py` 선택 → Deploy

## 내 컴퓨터에서 실행
```
pip install -r requirements.txt
streamlit run app.py
```
