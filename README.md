# 🥃 테이스팅 리포트

블라인드 테이스팅 구글폼 응답 CSV를 올리고 품목 번호를 고르면 분석 대시보드가 나오고, 대본(.docx)까지 올리면 AI가 분석 결과와 대조해 첨삭해 주는 Streamlit 앱.

## 올리는 파일
- **구글폼 응답 CSV (권장)**: 내려받은 그대로 올리고 사이드바에서 품목 번호(TEST No.)를 고른다.
  예전 변환 프로그램(preprocessing_navi_gui_ver2)과 같은 규칙으로 변환되며, 사이드바 '변환된 엑셀 받기'로 같은 형식의 엑셀도 받을 수 있다.
- 예전처럼 변환된 엑셀(.xlsx)이나 시트별 CSV를 올려도 된다.

## 산출물 (페이지 맨 위 '📦 산출물 받기')
1. **분석 결과 JSON** — 다른 AI에 그대로 넣어 쓰는 용도. 응답자별 코멘트·장단점·추정, 계산 기준 설명 포함
2. **시각화 ZIP** — 영상용 1920×1080 PNG + 확대·저장 가능한 HTML 리포트
3. **첨삭 대본 (.docx)** — 원본 대본에 변경 내용 추적 + 근거 메모 + 맨 아래 파란 '추가적인 인사이트'
4. **촬영용 대본 (.docx / .md)** — 첨삭과 인사이트를 반영한 최종 대본
5. **Canva 데이터 (.json)** — 영상 자료 덱 1·4~7·11~13쪽에 넣을 숫자와 글자. Claude에게 주면 지난 덱을 복제한 사본에 반영한다. 추천/비추천·한줄평·별점은 비워 두고, 2~3쪽 노트 사진·8~9쪽 E-NOSE·10쪽 주성분분석은 포함하지 않는다.

3·4번은 AI 키가 필요하다.

## AI 키 설정 (3·4번)
Streamlit Cloud → 앱 **Manage app → Settings → Secrets** 에 하나를 넣는다.
```toml
ANTHROPIC_API_KEY = "sk-ant-..."   # Claude (기본 모델 claude-sonnet-5-5)
# 또는
GEMINI_API_KEY = "AIza..."         # Gemini (기본 모델 gemini-3.6-flash)

# 선택: 둘 다 있을 때 고르기 / 모델 바꾸기
# LLM_PROVIDER = "gemini"
# CLAUDE_MODEL = "claude-opus-5-5"
# GEMINI_MODEL = "gemini-3.7-flash"
```
로컬에서는 같은 내용을 `.streamlit/secrets.toml`에 넣는다 (이 파일은 GitHub에 올라가지 않게 `.gitignore`에 들어 있음).

## 파일
- `app.py` — 화면
- `forms.py` — 구글폼 CSV → 분석용 시트 변환 (ver2 프로그램을 옮긴 것, 906행 전체 대조 시 한 칸도 다르지 않음)
- `analysis.py` — 분석 로직, AI용 JSON. 엑셀 열 위치가 바뀌면 위쪽 **시트 구조 설정**만 고치면 됨
- `canva.py` — Canva 덱에 넣을 값 묶음 (쪽별 글자·막대 비율, 향미 순서·색)
- `charts.py` — 그래프 (앱 화면과 영상용 PNG가 같이 씀)
- `review.py` — 대본 검수: AI 지시문, Word 변경 추적·메모, 촬영용 대본 Word 변환
- `llm.py` — Claude / Gemini 호출
- `requirements.txt` — 파이썬 패키지
- `packages.txt` — 서버에 설치할 것: 한글 폰트(워드클라우드·PNG), chromium(그래프 PNG 변환). 지우면 안 됨
- `.streamlit/config.toml` — 앱 설정

## 계산 기준
- 향미 선호도(1~5점): 0은 무응답으로 제외. 같은 향미를 두 칸에 고르면('2,3') 한 사람 한 응답으로 보고 평균(2.5)을 쓴다
- 맛 강도·바디감·피니시 길이: 0은 '느끼지 못함 = 0점'으로 평균에 포함
- 구매희망가·가격 리미트: 0원은 무응답으로 제외
- 종합평가 L~N열(건의사항·캐스크 추정·숙성 연수 추정)은 예전 엑셀에서 이름이 한 칸씩 밀려 있는 경우가 있어서, 내용을 보고 어느 열인지 찾음

## 엑셀 시트
`nose`, `nose_sum`, `palate`, `palate_sum`, `finish`, `finish_sum`, `종합평가` (+ 있으면 `nose_bool`, `plate_bool`, `finish_bool`)
