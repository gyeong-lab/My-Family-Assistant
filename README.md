# My Family Assistant (우리 가족 정착도우미)

청년 신혼부부를 위한 공공데이터 기반 맞춤형 정주 지역 선택 서비스

## 1. 주요 기능

1. **청년 인구이동 현황 (탭 1)**
   - 대한민국 행정구역 지도 기반 순유입·순유출 시각화
   - 연도·지역·연령대·성별 필터링 및 추이·전입사유·상관관계 분석
2. **지역별 정주 환경 비교 (탭 2)**
   - 2~5개 지역 선택 비교 (주거, 육아, 교육, 의료, 경제, 생활, 안전)
   - 레이더 차트, 주거비 막대그래프, 실제 지표 비교표 및 강점·약점 요약
3. **우리 가족 맞춤형 지역 추천 (탭 3)**
   - 부부 소득, 보유 자금, 자녀 조건, 주거 형태(매매/전세/월세) 및 예산 입력
   - 8가지 가족 유형 프리셋 및 7개 분야 가중치 슬라이더(자동 100% 정규화)
   - 예산 충족/미충족 및 데이터 부족 지역 구분, 민감도 분석(순위 변화 비교)

## 2. 프로젝트 구조

```text
my-family-assistant/
├── app.py                  # Flask 서버 및 API 라우트
├── data_collector.py       # 공공데이터 수집 스크립트
├── data_processor.py       # 원자료 로딩, 정제 및 결합 파이프라인
├── analysis.py             # 통계 계산, 정규화, 가중평균 추천, 상관/민감도 분석
├── requirements.txt
├── .env / .env.example
├── data/
│   ├── raw/                # 사용자 제공 원자료 배치 폴더
│   ├── processed/          # 전처리 완료 JSON 저장 폴더
│   └── geo/                # 행정구역 GeoJSON 배치 폴더
├── templates/
│   └── index.html          # 메인 3탭 UI
├── static/
│   ├── style.css           # 스타일시트
│   └── app.js              # 프론트엔드 로직, Leaflet 지도, Chart.js
└── tests/
    └── test_analysis.py    # 단위 및 API 통합 테스트
```

## 3. 실행 방법

```powershell
cd C:\AI-study\my-family-assistant
.\venv\Scripts\activate
python data_processor.py   # data/raw에 원자료 배치 후 실행
python app.py              # http://127.0.0.1:5000 접속
```

## 4. 테스트 실행

```powershell
.\venv\Scripts\pytest.exe -v
```
