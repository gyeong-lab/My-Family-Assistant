# My Family Assistant (우리 가족 정착도우미)

청년·신혼부부의 합리적인 정주 지역 선택을 돕기 위한 **공공데이터 기반 17개 시도 맞춤형 지역 분석·추천 대시보드**입니다.

- **라이브 데모**: https://myfamilyassistant.vercel.app/
- **GitHub 저장소**: https://github.com/gyeong-lab/My-Family-Assistant

---

## 1. 주요 기능

1. **청년 인구이동 현황 (탭 1)**
   - 대한민국 17개 시도 행정구역 지도(`sido_boundaries.geojson`) 기반 순유입·순유출 시각화
   - 연도·지역·연령대·성별 필터링 및 시계열 추이·전입사유·상관관계 분석
2. **지역별 정주 환경 비교 (탭 2)**
   - 2~5개 시도 선택 비교 (주거·육아·교육·의료·경제·생활·안전 7개 분야)
   - 레이더 차트, 주거비 막대그래프, 실제 지표 비교표 및 강점·약점 자동 요약
3. **우리 가족 맞춤형 지역 추천 (탭 3)**
   - 보유 자금, 은행 대출 가능 금액, 자녀 유무·연령대, 희망 주거 형태(매매/전세/월세) 입력
   - 8가지 가족 유형 프리셋 및 7개 분야 가중치 슬라이더(합계 자동 100% 정규화)
   - 고정 17개 시도 **극단값 완화 T-점수(평균 50, 표준편차 10, 20~80점 클리핑)** 기반 순위 산정 및 민감도 분석
4. **AI 데이터 질문봇 (우측 하단 위젯)**
   - Gemini 기반 대시보드 질의응답 및 **실시간 KOSIS OpenAPI 조회** 연동(예: `101/DT_1PE203` 등)

---

## 2. 7개 분야별 평가 지표 (+ 높을수록 유리 / - 낮을수록 유리)

| 분야 | 반영 지표 및 방향성 | 주요 원천 데이터 |
|---|---|---|
| **주거** | 주택종합 평균 전세(-), 평균 월세(-), 3억원 이하 주택 비중(+), 비노후 주택 비율(+) | 한국부동산원 · KOSIS (`DT_1YL202004`) |
| **육아** | 영유아 천명당 어린이집(+), **10㎢당 어린이집 밀집도(+)**, 영유아 천명당 유치원(+), **10㎢당 유치원 밀집도(+)**, 만명당 육아종합지원센터(+) | 국가데이터처 KOSIS (`DT_1YL20951 · DT_1YL21201 · DT_15407_NN010 · DT_1B08024`) |
| **교육** | **면적 10㎢당 학교 밀집도(+)**, 학급당 학생 수(-), 학령인구 천명당 사설학원(+), 사교육 참여율(+) | 나이스(NEIS) · KOSIS (`DT_1B08024 · DT_1YL15001 · DT_1YL21191 · DT_1PE107`) |
| **의료** | 인구 천명당 병상수(+), 인구 만명당 전체 의원 수(+), 아동 만명당 소아청소년과(+) | 국가데이터처(`DT_1YL20971`) · 건보공단(`DT_HIRA47`) |
| **경제** | 비교 가능 지역별 소득(신혼부부 중앙값, +) | 국가데이터처 KOSIS |
| **생활** | 도시공원면적(+), 도서관(+), 10분 대중교통(+), 대형소매점(+), 문화시설(+), 음식점(+) | 국토교통부 · 국가데이터처 KOSIS |
| **안전** | 공식 지역안전등급 평균(-), 아동 1만 명당 어린이 교통사고(-), 자동차 천대당 교통사고(-) | 행정안전부(`DT_1YL20341`) · 국가데이터처 KOSIS |

> **참고**: 교육·육아 분야는 학생·영유아 인구가 적은 지역의 '인구 대비 시설 수' 분모 편중을 보완하기 위해 **행정면적 10㎢당 밀집도 지표**를 함께 반영하고 있습니다.

---

## 3. 프로젝트 구조

```text
My-Family-Assistant/
├── api/
│   └── index.py            # Vercel Python 서버리스 진입점
├── api_fetcher.py          # KOSIS / NEIS / HIRA / MOLIT OpenAPI 수집기
├── app.py                  # Flask 서버, API 라우트 및 AI 질문봇 엔드포인트
├── data_collector.py       # 공공데이터 보조 수집 스크립트
├── data_processor.py       # 원자료·API 캐시 로딩, 정제 및 결합 파이프라인
├── analysis.py             # T-점수 정규화, 가중평균 추천, 상관/민감도 분석
├── vercel.json             # Vercel 배포 설정 (@vercel/python)
├── .vercelignore           # Vercel 배포 제외 목록
├── requirements.txt
├── .env.example            # API 키 환경 변수 예시
├── data/
│   ├── raw/                # 원자료 CSV 및 API 캐시(api_cache/)
│   └── processed/          # 전처리 완료 JSON 및 sido_boundaries.geojson
├── templates/
│   └── index.html          # 메인 3탭 UI + AI 데이터 질문봇 위젯
├── static/
│   ├── style.css           # 스타일시트
│   └── app.js              # 프론트엔드 로직, Leaflet 지도, Chart.js
├── submission/             # 점수 감사 및 분석 결과 엑셀 산출 스크립트
└── tests/
    └── test_analysis.py    # 단위 및 Flask API 통합 테스트
```

---

## 4. 로컬 실행 방법

1. **환경 변수 설정** (`.env.example`을 복사해 `.env` 생성 후 API 키 입력):
   - `KOSIS_API_KEY`, `GEMINI_API_KEY`, `NEIS_API_KEY`, `HIRA_HOSPITAL_API_KEY`, `MOLIT_APT_RENT_API_KEY`, `SGIS_CONSUMER_KEY`, `SGIS_CONSUMER_SECRET`
2. **가상환경 활성화 및 실행**:
   ```powershell
   .\venv\Scripts\activate
   python data_processor.py   # data/processed JSON 재생성 (선택)
   python app.py              # 기본 http://127.0.0.1:5001 접속
   ```

---

## 5. Vercel 배포

- GitHub `main` 브랜치와 Vercel이 연동되어 있으며, [vercel.json](vercel.json) 및 [api/index.py](api/index.py)를 통해 Flask 앱이 서버리스로 실행됩니다.
- 실시간 API 조회 및 AI 데이터 질문봇을 라이브 환경에서도 사용하려면 **Vercel Project Settings → Environment Variables**에 `.env`의 API 키들을 등록한 뒤 Redeploy하세요.

---

## 6. 테스트 실행

```powershell
.\venv\Scripts\pytest.exe -v
```
