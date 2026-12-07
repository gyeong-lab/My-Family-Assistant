"""
analysis.py
경영통계 분석 및 맞춤형 지역 추천 엔진 (My Family Assistant)

구현된 통계 및 계산 기능:
- 기술통계: 산술평균, 중앙값, 표준편차, 사분위수(Q1, Q3), 거래건수
- 인구이동 분석: 순이동자 수, 순이동률, 청년 인구 비율, 증감률
- 주거비 및 예산 분석: 월평균 대출이자(만기일시/원리금균등), 자체 주거비 부담률, 예산 충족 거래 비율
- 최소-최대 정규화(긍정/부정 지표, max==min 중립점수 50 처리)
- 가중평균 기반 분야별 점수 및 최종 지역 적합도 점수(0~100)
- 데이터 충족률 검증 및 예산 미충족 지역 분리
- 상관관계 분석(Pearson, Spearman) 및 민감도 분석
- NaN/Infinity JSON 안전 변환
"""
import logging
import math
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from scipy import stats

logger = logging.getLogger("my_family_assistant.analysis")

# 7개 기본 정주환경 비교 분야 및 지표 방향성 (True=긍정지표, False=부정지표)
# - 시설의 절대 개수가 아닌 대상 인구/규모 대비 비율 지표만 사용
# - 신혼부부 주택소유율·신혼부부 수·출생아 수·청년 순이동률은 별도 참고지표로 분리
# - 17개 시도 공통 데이터가 확보된 지표만 포함 (결측치 임의 대체 금지)
DOMAIN_METRICS: Dict[str, List[Tuple[str, str, bool]]] = {
    "housing": [
        ("reb_total_jeonse_man", "주택종합 평균 전세가격(만원)", False),
        ("reb_total_wolse_man", "주택종합 평균 월세가격(만원)", False),
        ("housing_asset_under_300m_pct", "예산(3억원 이하) 충족 가능 주택 비중(%)", True),
        ("non_old_housing_pct", "[신] 비노후(30년 미만) 주택 비율(%)", True),
    ],
    "childcare": [
        ("daycare_per_1k_infants", "영유아 1,000명당 어린이집 수(개)", True),
        ("daycare_per_10km2", "생활권 면적 10㎢당 어린이집 밀집도(개)", True),
        ("kindergartens_per_1k_infants", "영유아 1,000명당 유치원 수(개)", True),
        ("kindergartens_per_10km2", "생활권 면적 10㎢당 유치원 밀집도(개)", True),
        ("childcare_centers_per_10k_infants", "영유아 1만 명당 육아종합지원센터 수(개)", True),
    ],
    "education": [
        ("schools_per_10km2", "생활권 면적 10㎢당 초·중·고 학교 밀집도(개)", True),
        ("students_per_class", "학급당 학생 수(명)", False),
        ("academies_per_1k_students", "학령인구 1,000명당 사설학원 수(개)", True),
        ("private_edu_participation_pct", "초·중·고 사교육 참여율(%)", True),
    ],
    "medical": [
        ("beds_per_1k", "인구 천명당 의료기관 병상수(병상)", True),
        ("clinics_per_10k", "인구 1만 명당 전체 의원 수(개)", True),
        ("pediatrics_per_10k_children", "아동 1만 명당 소아청소년과 의원 수(개)", True),
    ],
    "economy": [
        ("newlywed_income_median_man", "비교 가능 지역별 소득(신혼부부 중앙값, 만원)", True),
        ("employment_rate", "15~64세 고용률(%)", True),
        ("cpi_index", "소비자물가지수 총지수(2020=100, 낮을수록 물가부담↓)", False),
    ],
    "living": [
        ("park_area_per_1k", "인구 천명당 도시공원 조성면적(천㎡)", True),
        ("libraries_per_10km2", "생활권 면적 10㎢당 공공도서관 밀집도(개)", True),
        ("transit_within_10m_pct", "[역] 10분 이내 대중교통 접근 비율(%)", True),
        ("large_retail_per_capita", "인구 1인당 대형소매점(백화점·대형마트) 규모(천원)", True),
        ("culture_facilities_per_10km2", "생활권 면적 10㎢당 문화기반시설 밀집도(개)", True),
        ("restaurants_per_10km2", "생활권 면적 10㎢당 음식점 밀집도(개)", True),
    ],
    "safety": [
        ("safety_grade_avg", "공식 지역안전등급 평균(1~5등급, 낮을수록 안전)", False),
        ("child_traffic_accidents_per_10k", "아동 1만 명당 어린이 교통사고 발생건수(건)", False),
        ("traffic_accidents_per_1k_cars", "자동차 천대당 교통사고 발생건수(건)", False),
    ],
}

METRIC_METADATA: Dict[str, Dict[str, str]] = {
    "reb_total_jeonse_man": {"raw_name": "주택종합 월평균 전세가격(시도)", "source": "한국부동산원 R-ONE", "year": "2024", "unit": "만원"},
    "reb_total_wolse_man": {"raw_name": "주택종합 월평균 월세가격(시도)", "source": "한국부동산원 R-ONE", "year": "2024", "unit": "만원"},
    "apt_jeonse_median_man": {"raw_name": "아파트 전월세 실거래가 / 전세 실거래 중위가격", "source": "국토교통부 OpenAPI · 한국부동산원(408/DT_KAB_11672_S26)", "year": "2024", "unit": "만원"},
    "housing_asset_under_300m_pct": {"raw_name": "7년이내 신혼부부 주택자산 가액별 분포(3억원 이하 비중)", "source": "국가데이터처 KOSIS", "year": "2024", "unit": "%"},
    "daycare_per_1k_infants": {"raw_name": "유아 천명당 보육시설수(시도)", "source": "국가데이터처 KOSIS (101/DT_1YL20951 · 112/DT_15407_NN003)", "year": "2024", "unit": "개/천명"},
    "daycare_per_10km2": {"raw_name": "어린이집 수 ÷ 행정면적(인구÷인구밀도)×10", "source": "보건복지부·국가데이터처 KOSIS (112/DT_15407_NN003 · 101/DT_1B08024)", "year": "2024", "unit": "개/10㎢"},
    "kindergartens_per_1k_infants": {"raw_name": "유치원 수 ÷ 영유아(0~5세) 인구×1,000", "source": "국가데이터처 KOSIS (101/DT_1YL21201)", "year": "2024", "unit": "개/천명"},
    "kindergartens_per_10km2": {"raw_name": "유치원 수 ÷ 행정면적(인구÷인구밀도)×10", "source": "국가데이터처 KOSIS (101/DT_1YL21201 · 101/DT_1B08024)", "year": "2024", "unit": "개/10㎢"},
    "childcare_centers_per_10k_infants": {"raw_name": "육아종합지원센터(시도+시군구) ÷ 영유아(0~5세)×10,000", "source": "교육부·보건복지부 KOSIS (112/DT_15407_NN010)", "year": "2024", "unit": "개/만명"},
    "schools_per_10km2": {"raw_name": "초·중·고 학교 수 ÷ 시도 면적(㎢)×10", "source": "나이스(NEIS) schoolInfo · KOSIS 인구밀도(101/DT_1B08024)", "year": "2024 (학교수 현행)", "unit": "개/10㎢"},
    "students_per_class": {"raw_name": "학급당 학생수(시도)", "source": "국가데이터처 KOSIS (101/DT_1YL15001)", "year": "2024", "unit": "명"},
    "academies_per_1k_students": {"raw_name": "사설학원 수 ÷ 학령인구(6~17세)×1,000", "source": "국가데이터처 KOSIS (101/DT_1YL21191)", "year": "2024", "unit": "개/천명"},
    "private_edu_participation_pct": {"raw_name": "학교급 및 시도별 사교육 참여율(평균)", "source": "국가데이터처 KOSIS (101/DT_1PE107)", "year": "2024", "unit": "%"},
    "beds_per_1k": {"raw_name": "인구 천명당 의료기관병상수(시도)", "source": "국가데이터처 KOSIS (101/DT_1YL20971)", "year": "2024", "unit": "병상/천명"},
    "clinics_per_10k": {"raw_name": "시도별 전체 의원 수 ÷ 총인구×10,000", "source": "국민건강보험공단 KOSIS (354/DT_HIRA47)", "year": "2024.4Q", "unit": "개/만명"},
    "pediatrics_per_10k_children": {"raw_name": "시도별 표시과목별 의원(소아청소년과) ÷ 0~17세 인구×10,000", "source": "국민건강보험공단 KOSIS (354/DT_HIRA47)", "year": "2024.4Q", "unit": "개/만명"},
    "emergency_per_100k": {"raw_name": "응급의료기관 및 응급실 운영기관 수 ÷ 총인구×100,000", "source": "국립중앙의료원 KOSIS (411/DT_41104_411)", "year": "2024", "unit": "개/10만명"},
    "employment_rate": {"raw_name": "15~64세 고용률(시도)", "source": "국가데이터처 KOSIS (101/DT_1DA7004S)", "year": "2024", "unit": "%"},
    "unemployment_rate": {"raw_name": "실업률(시도)", "source": "국가데이터처 KOSIS (101/DT_1DA7004S)", "year": "2024", "unit": "%"},
    "newlywed_income_median_man": {"raw_name": "초혼 신혼부부 소득 중앙값", "source": "국가데이터처 KOSIS", "year": "2024", "unit": "만원"},
    "cpi_index": {"raw_name": "소비자물가지수(총지수, 2020=100)", "source": "국가데이터처 KOSIS (101/DT_1J22003)", "year": "2024", "unit": "지수"},
    "non_old_housing_pct": {"raw_name": "100 - 30년 이상 노후주택비율(시도)", "source": "국가데이터처 KOSIS (101/DT_1YL202004)", "year": "2024", "unit": "%"},
    "elementary_schools_per_1k_students": {"raw_name": "초등학교 수 ÷ 학령인구(6~17세)×1,000", "source": "나이스(NEIS) schoolInfo · 행정안전부 주민등록인구", "year": "2024 (학교수 현행)", "unit": "개/천명"},
    "transit_within_10m_pct": {"raw_name": "대중교통 10분 이내(5분미만+5~10분) 접근 비율(시도)", "source": "국토교통부 KOSIS (116/DT_MLTM_5721)", "year": "2024", "unit": "%"},
    "large_retail_per_capita": {"raw_name": "대형소매점(백화점·대형마트) 판매액 ÷ 총인구", "source": "국가데이터처 KOSIS (101/DT_1K41005)", "year": "2024.12", "unit": "천원/인"},
    "culture_facilities_per_10km2": {"raw_name": "문화기반시설 수 ÷ 행정면적(인구÷인구밀도)×10", "source": "국가데이터처 KOSIS (101/DT_1YL20931 · 101/DT_1B08024)", "year": "2024", "unit": "개/10㎢"},
    "restaurants_per_10km2": {"raw_name": "음식점업 사업체 수 ÷ 행정면적(인구÷인구밀도)×10", "source": "국가데이터처 KOSIS (101/DT_3KB9020 · 101/DT_1B08024)", "year": "2024", "unit": "개/10㎢"},
    "park_area_per_1k": {"raw_name": "인구 천명당 도시공원조성면적(시도)", "source": "국가데이터처 KOSIS (101/DT_1YL21281)", "year": "2024", "unit": "천㎡/천명"},
    "libraries_per_10km2": {"raw_name": "공공도서관 수 ÷ 행정면적(인구÷인구밀도)×10", "source": "행정안전부·국가데이터처 KOSIS (110/DT_110001_A033 · 101/DT_1B08024)", "year": "2024", "unit": "개/10㎢"},
    "safety_grade_avg": {"raw_name": "지역안전등급현황 6개 분야(교통·화재·범죄·생활안전·자살·감염병) 평균 등급", "source": "행정안전부 KOSIS (101/DT_1YL20341)", "year": "2024", "unit": "등급"},
    "child_traffic_accidents_per_10k": {"raw_name": "어린이 교통사고건수 ÷ 0~17세 인구×10,000", "source": "국가데이터처 KOSIS (101/DT_1YL202107)", "year": "2024", "unit": "건/만명"},
    "traffic_accidents_per_1k_cars": {"raw_name": "자동차 천대당 교통사고발생건수(시도)", "source": "국가데이터처 KOSIS (101/DT_1YL21051)", "year": "2024", "unit": "건/천대"},
}

REFERENCE_METRICS: List[Tuple[str, str, str]] = [
    ("newlywed_homeownership_pct", "신혼부부 주택 소유율", "%"),
    ("newlywed_couples", "신혼부부 수(초혼 5년이내)", "쌍"),
    ("newlywed_avg_births", "신혼부부 평균 출생아 수", "명"),
    ("total_net_migration_rate", "총인구 순이동률(참고)", "‰"),
    ("youth_20_34_net_migration_rate", "청년(19~34세) 순이동률", "‰"),
    ("youth_pop_ratio", "청년(19~34세) 인구 비중", "%"),
    ("apt_sale_median_84_man", "아파트 매매 실거래 중위가격(84㎡)", "만원"),
    ("reb_total_sale_man", "주택종합 평균 매매가격(2024)", "만원"),
    ("reb_total_jeonse_man", "주택종합 평균 전세가격(2024)", "만원"),
    ("reb_rowhouse_jeonse_man", "연립다세대 평균 전세가격(2026.10 참고)", "만원"),
    ("reb_detached_jeonse_man", "단독주택 평균 전세가격(2026.10 참고)", "만원"),
    ("migration_reason_job_pct", "직업 사유 전입 비중", "%"),
    ("migration_reason_housing_pct", "주택 사유 전입 비중", "%"),
]

DOMAIN_LABELS: Dict[str, str] = {
    "housing": "주거 환경",
    "childcare": "육아 환경",
    "education": "교육 환경",
    "medical": "의료 환경",
    "economy": "경제 환경",
    "living": "생활 환경",
    "safety": "안전 환경",
}

FAMILY_PRESETS: Dict[str, Dict[str, Any]] = {
    "balanced": {
        "label": "균형형",
        "description": "7개 정주 환경 분야를 고르게 고려하는 예시 설정입니다.",
        "weights": {"housing": 20, "childcare": 15, "education": 15, "medical": 15, "economy": 15, "living": 10, "safety": 10},
    },
    "budget_saver": {
        "label": "주거비 절약형",
        "description": "주거비 부담 완화와 경제 여건을 우선하는 예시 설정입니다.",
        "weights": {"housing": 50, "childcare": 10, "education": 5, "medical": 5, "economy": 15, "living": 5, "safety": 10},
    },
    "infant_care": {
        "label": "영유아 육아 중심형",
        "description": "영유아 보육시설과 소아·응급 의료 접근성을 중시하는 예시 설정입니다.",
        "weights": {"housing": 10, "childcare": 50, "education": 5, "medical": 20, "economy": 5, "living": 5, "safety": 5},
    },
    "education_focus": {
        "label": "교육환경 중심형",
        "description": "학령기 자녀의 교육 인프라와 안전한 통학·생활 환경을 중시하는 예시 설정입니다.",
        "weights": {"housing": 10, "childcare": 5, "education": 50, "medical": 10, "economy": 10, "living": 5, "safety": 10},
    },
    "medical_focus": {
        "label": "의료환경 중심형",
        "description": "소아청소년과 및 응급의료 인프라를 우선하는 예시 설정입니다.",
        "weights": {"housing": 10, "childcare": 15, "education": 5, "medical": 50, "economy": 5, "living": 5, "safety": 10},
    },
    "job_focus": {
        "label": "일자리 중심형",
        "description": "지역 고용 여건과 가계 소득 수준을 우선하는 예시 설정입니다.",
        "weights": {"housing": 15, "childcare": 5, "education": 5, "medical": 5, "economy": 55, "living": 10, "safety": 5},
    },
    "living_focus": {
        "label": "생활 편의 중심형",
        "description": "공원, 도서관 등 생활·환경 쾌적성을 중시하는 예시 설정입니다.",
        "weights": {"housing": 10, "childcare": 5, "education": 10, "medical": 5, "economy": 10, "living": 50, "safety": 10},
    },
    "safety_focus": {
        "label": "안전 중심형",
        "description": "교통·생활 안전 지표를 최우선하는 예시 설정입니다.",
        "weights": {"housing": 10, "childcare": 10, "education": 10, "medical": 5, "economy": 10, "living": 5, "safety": 50},
    },
}


def sanitize_for_json(obj: Any) -> Any:
    """NaN, Infinity, numpy 스칼라 등을 JSON 직렬화 가능한 안전한 값(None 등)으로 변환합니다."""
    if isinstance(obj, dict):
        return {k: sanitize_for_json(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [sanitize_for_json(v) for v in obj]
    if isinstance(obj, (np.integer,)):
        return int(obj)
    if isinstance(obj, (np.floating, float)):
        val = float(obj)
        if math.isnan(val) or math.isinf(val):
            return None
        return round(val, 4)
    if isinstance(obj, np.ndarray):
        return sanitize_for_json(obj.tolist())
    return obj


def safe_float(val: Any) -> Optional[float]:
    if val is None:
        return None
    try:
        f = float(val)
        if math.isnan(f) or math.isinf(f):
            return None
        return f
    except (TypeError, ValueError):
        return None


def calc_growth_rate(current: Any, previous: Any) -> Optional[float]:
    """증감률(%) = (현재 - 이전) / 이전 * 100. 이전 값이 0이거나 결측이면 None 반환."""
    c = safe_float(current)
    p = safe_float(previous)
    if c is None or p is None or p == 0:
        return None
    return (c - p) / p * 100.0


def calc_net_migration(inflow: Any, outflow: Any) -> Optional[float]:
    i = safe_float(inflow)
    o = safe_float(outflow)
    if i is None or o is None:
        return None
    return i - o


def calc_net_migration_rate(net_migration: Any, base_pop: Any) -> Optional[float]:
    """순이동률(%) = 순이동자 수 / 기준인구 * 100"""
    nm = safe_float(net_migration)
    bp = safe_float(base_pop)
    if nm is None or bp is None or bp <= 0:
        return None
    return nm / bp * 100.0


def calc_descriptive_stats(values: List[float]) -> Dict[str, Any]:
    """산술평균, 중앙값, 표준편차, Q1, Q3, 최솟값, 최댓값, 건수를 계산합니다."""
    clean = [float(v) for v in values if safe_float(v) is not None]
    n = len(clean)
    if n == 0:
        return {"count": 0, "mean": None, "median": None, "std": None, "q1": None, "q3": None, "min": None, "max": None}
    arr = np.array(clean, dtype=float)
    return {
        "count": n,
        "mean": float(np.mean(arr)),
        "median": float(np.median(arr)),
        "std": float(np.std(arr, ddof=1)) if n > 1 else 0.0,
        "q1": float(np.percentile(arr, 25)),
        "q3": float(np.percentile(arr, 75)),
        "min": float(np.min(arr)),
        "max": float(np.max(arr)),
    }


def calc_monthly_loan_interest(loan_amount_man: float, annual_rate_pct: float,
                               repayment_type: str = "interest_only", years: int = 30) -> float:
    """
    월평균 대출이자 및 상환액 계산 (단위: 만원).
    - interest_only: 만기일시상환 단순 이자 모델 = 필요 대출금액 * 연이율 / 12
    - equal_principal_interest: 원리금균등상환 월 상환액
    """
    if loan_amount_man <= 0 or annual_rate_pct < 0:
        return 0.0
    r_month = (annual_rate_pct / 100.0) / 12.0
    if repayment_type == "equal_principal_interest" and r_month > 0:
        n = years * 12
        factor = (r_month * (1 + r_month) ** n) / ((1 + r_month) ** n - 1)
        return loan_amount_man * factor
    return loan_amount_man * r_month


def analyze_housing_budget(
    region: Dict[str, Any],
    monthly_income_man: float,
    own_funds_man: float,
    housing_mode: str = "jeonse",
    max_sale_man: Optional[float] = None,
    max_jeonse_man: Optional[float] = None,
    max_wolse_deposit_man: Optional[float] = None,
    max_wolse_monthly_man: Optional[float] = None,
    annual_rate_pct: float = 3.8,
    max_loan_man: Optional[float] = None,
    max_burden_ratio_pct: Optional[float] = None,
    transactions: Optional[List[Dict[str, Any]]] = None,
) -> Dict[str, Any]:
    """
    사용자의 경제 조건 및 주거 예산에 기반하여 지역의 예산 충족 여부,
    예상 월 주거비, 자체 주거비 부담률(%), 예산 충족 거래 비율(%)을 계산합니다.
    """
    housing_mode = housing_mode if housing_mode in ("sale", "jeonse", "wolse") else "jeonse"

    # 지역 대표 주거비 추출 (단일 고가 자치구 표본 편향을 피하기 위해 시도 전체 주택종합 중위·평균 수준 우선 사용)
    sale_med = safe_float(region.get("reb_total_sale_man")) or safe_float(region.get("apt_sale_median_man"))
    jeonse_med = safe_float(region.get("reb_total_jeonse_man")) or safe_float(region.get("apt_jeonse_median_man"))
    wolse_dep_med = safe_float(region.get("apt_wolse_deposit_man"))
    wolse_mon_med = safe_float(region.get("reb_total_wolse_man")) or safe_float(region.get("apt_monthly_rent_man"))

    expected_price_man = None
    needed_loan_man = 0.0
    expected_monthly_cost_man = None
    budget_limit_man = None
    budget_met = None

    if housing_mode == "sale":
        expected_price_man = sale_med
        budget_limit_man = max_sale_man
        if expected_price_man is not None:
            needed_loan_man = max(0.0, expected_price_man - own_funds_man)
            expected_monthly_cost_man = calc_monthly_loan_interest(needed_loan_man, annual_rate_pct, "interest_only")
            if budget_limit_man is not None:
                budget_met = expected_price_man <= budget_limit_man
    elif housing_mode == "jeonse":
        expected_price_man = jeonse_med
        budget_limit_man = max_jeonse_man
        if expected_price_man is not None:
            needed_loan_man = max(0.0, expected_price_man - own_funds_man)
            expected_monthly_cost_man = calc_monthly_loan_interest(needed_loan_man, annual_rate_pct, "interest_only")
            if budget_limit_man is not None:
                budget_met = expected_price_man <= budget_limit_man
    else:  # wolse
        expected_price_man = wolse_mon_med
        budget_limit_man = max_wolse_monthly_man
        if wolse_mon_med is not None:
            dep = wolse_dep_med or 0.0
            needed_loan_man = max(0.0, dep - own_funds_man)
            loan_int = calc_monthly_loan_interest(needed_loan_man, annual_rate_pct, "interest_only")
            expected_monthly_cost_man = wolse_mon_med + loan_int
            dep_ok = (max_wolse_deposit_man is None) or (dep <= max_wolse_deposit_man)
            mon_ok = (max_wolse_monthly_man is None) or (wolse_mon_med <= max_wolse_monthly_man)
            if max_wolse_deposit_man is not None or max_wolse_monthly_man is not None:
                budget_met = dep_ok and mon_ok

    burden_ratio_pct = None
    if expected_monthly_cost_man is not None and monthly_income_man > 0:
        burden_ratio_pct = (expected_monthly_cost_man / monthly_income_man) * 100.0
        if max_burden_ratio_pct is not None and burden_ratio_pct > max_burden_ratio_pct:
            budget_met = False

    # 예산 충족 거래 비율(%) 계산 (실거래 원자료 리스트 또는 신혼부부 주택자산 가액 구간 분포 활용)
    affordable_tx_ratio = None
    affordable_tx_count = None
    total_tx_count = None
    if transactions:
        total_tx_count = len(transactions)
        met_cnt = 0
        for tx in transactions:
            if housing_mode == "sale" and max_sale_man is not None:
                p = safe_float(tx.get("price_man"))
                if p is not None and p <= max_sale_man:
                    met_cnt += 1
            elif housing_mode == "jeonse" and max_jeonse_man is not None:
                d = safe_float(tx.get("deposit_man"))
                if d is not None and d <= max_jeonse_man:
                    met_cnt += 1
            elif housing_mode == "wolse":
                d = safe_float(tx.get("deposit_man")) or 0.0
                m = safe_float(tx.get("monthly_man"))
                if m is not None:
                    d_ok = max_wolse_deposit_man is None or d <= max_wolse_deposit_man
                    m_ok = max_wolse_monthly_man is None or m <= max_wolse_monthly_man
                    if d_ok and m_ok:
                        met_cnt += 1
        if total_tx_count > 0:
            affordable_tx_count = met_cnt
            affordable_tx_ratio = (met_cnt / total_tx_count) * 100.0
    elif housing_mode == "sale" and max_sale_man is not None:
        if max_sale_man <= 15000:
            affordable_tx_ratio = safe_float(region.get("housing_asset_under_150m_pct"))
        elif max_sale_man <= 30000:
            affordable_tx_ratio = safe_float(region.get("housing_asset_under_300m_pct"))
        elif max_sale_man <= 60000:
            over600 = safe_float(region.get("housing_asset_over_600m_pct"))
            if over600 is not None:
                affordable_tx_ratio = round(100.0 - over600, 2)
        else:
            affordable_tx_ratio = 100.0

    over_budget_man = None
    if expected_price_man is not None and budget_limit_man is not None and expected_price_man > budget_limit_man:
        over_budget_man = round(expected_price_man - budget_limit_man, 0)

    return sanitize_for_json({
        "housing_mode": housing_mode,
        "expected_price_man": expected_price_man,
        "budget_limit_man": budget_limit_man,
        "over_budget_man": over_budget_man,
        "needed_loan_man": needed_loan_man,
        "expected_monthly_cost_man": expected_monthly_cost_man,
        "burden_ratio_pct": burden_ratio_pct,
        "budget_met": budget_met,
        "affordable_tx_count": affordable_tx_count,
        "total_tx_count": total_tx_count,
        "affordable_tx_ratio": affordable_tx_ratio,
    })


def normalize_metrics_across_regions(
    all_regions: List[Dict[str, Any]]
) -> Tuple[Dict[str, Dict[str, Optional[float]]], Dict[str, Dict[str, Any]]]:
    """
    고정된 전체 지역 집합(all_regions)을 기준으로 Z-점수 기반 T-점수(50 + 12×Z, 15~90점 클리핑) 표준화를 수행합니다.
    - 단순 Min-Max(0~100)에서 1~2개 극단값 때문에 0점·100점이 속출하는 극단적 쏠림을 통계적으로 완화합니다.
    - 긍정 지표: Z = (x - μ) / σ,  부정 지표: Z = (μ - x) / σ
    - T = clip(50 + 12 * Z, 15, 90)
    - 결측치(None)는 0점이나 50점으로 임의 대체하지 않고 None으로 유지합니다.
    """
    logger.info(f"[NORMALIZE] 고정 기준 지역 {len(all_regions)}개 대상 극단값 완화 T-점수(50+12Z, 15~90) 수행")
    metric_bounds: Dict[str, Dict[str, Any]] = {}
    normalized_by_region: Dict[str, Dict[str, Optional[float]]] = {
        r["region_code"]: {} for r in all_regions
    }

    for domain, metrics in DOMAIN_METRICS.items():
        for key, label, is_positive in metrics:
            vals = [safe_float(r.get(key)) for r in all_regions]
            valid = [v for v in vals if v is not None]
            if not valid:
                metric_bounds[key] = {"min": None, "max": None, "mean": None, "std": None, "count": 0, "discriminative": False, "is_positive": is_positive, "label": label}
                for r in all_regions:
                    normalized_by_region[r["region_code"]][key] = None
                continue

            vmin, vmax = min(valid), max(valid)
            mean_v = float(np.mean(valid))
            std_v = float(np.std(valid, ddof=1)) if len(valid) > 1 else 0.0
            discriminative = (vmax > vmin) and (std_v > 1e-12)
            metric_bounds[key] = {
                "min": vmin,
                "max": vmax,
                "mean": round(mean_v, 3),
                "std": round(std_v, 3),
                "count": len(valid),
                "discriminative": discriminative,
                "is_positive": is_positive,
                "label": label,
            }

            for r in all_regions:
                v = safe_float(r.get(key))
                if v is None:
                    normalized_by_region[r["region_code"]][key] = None
                elif not discriminative:
                    normalized_by_region[r["region_code"]][key] = 50.0
                else:
                    z = (v - mean_v) / std_v if is_positive else (mean_v - v) / std_v
                    score = max(15.0, min(90.0, 50.0 + 12.0 * z))
                    normalized_by_region[r["region_code"]][key] = round(score, 2)

    return normalized_by_region, metric_bounds


def build_score_breakdown(
    region: Dict[str, Any],
    norm_metrics: Dict[str, Optional[float]],
    domain_scores: Dict[str, Optional[float]],
    metric_bounds: Dict[str, Dict[str, Any]],
    baseline_count: int,
) -> List[Dict[str, Any]]:
    """각 분야별 원자료, 출처, 기준연도, 관측값, Min/Max, 정규화 점수, 세부 가중치 및 누락 여부를 생성합니다."""
    breakdown: List[Dict[str, Any]] = []
    for domain, metrics in DOMAIN_METRICS.items():
        d_score = domain_scores.get(domain)
        m_list: List[Dict[str, Any]] = []
        valid_count = sum(1 for k, _, _ in metrics if norm_metrics.get(k) is not None)
        sub_w = round(100.0 / valid_count, 1) if valid_count > 0 else 0.0
        for key, label, is_positive in metrics:
            meta = METRIC_METADATA.get(key, {})
            obs = safe_float(region.get(key))
            ns = norm_metrics.get(key)
            b = metric_bounds.get(key, {})
            m_list.append({
                "key": key,
                "label": label,
                "raw_name": meta.get("raw_name", label),
                "source": meta.get("source", "KOSIS"),
                "year": meta.get("year", "-"),
                "unit": meta.get("unit", ""),
                "observed_value": round(obs, 2) if obs is not None else None,
                "is_positive": is_positive,
                "direction_label": "긍정(+)" if is_positive else "부정(-)",
                "baseline_scope": f"전국 {baseline_count}개 시도",
                "min_val": round(b["min"], 2) if b.get("min") is not None else None,
                "max_val": round(b["max"], 2) if b.get("max") is not None else None,
                "normalized_score": round(ns, 2) if ns is not None else None,
                "sub_weight_pct": sub_w if ns is not None else 0.0,
                "missing": obs is None or ns is None,
            })
        breakdown.append({
            "domain": domain,
            "domain_label": DOMAIN_LABELS.get(domain, domain),
            "domain_score": round(d_score, 2) if d_score is not None else None,
            "status": "산출 완료" if d_score is not None else "평가 불가",
            "metrics": m_list,
        })
    return breakdown


def build_reference_indicators(region: Dict[str, Any]) -> List[Dict[str, Any]]:
    """정주환경 점수에 포함되지 않는 별도 참고지표(주택소유율, 신혼부부수, 출생아수, 순이동률 등)를 반환합니다."""
    return [
        {"key": k, "label": lbl, "value": region.get(k), "unit": unit}
        for k, lbl, unit in REFERENCE_METRICS
    ]


def compute_domain_scores(
    norm_metrics: Dict[str, Optional[float]]
) -> Tuple[Dict[str, Optional[float]], float]:
    """
    각 분야 내부의 유효 지표들을 가중평균하여 분야별 점수(0~100)를 계산합니다.
    육아 분야는 생활권 면적 밀집도(어린이집 20%·유치원 20% = 40%), 영유아 수 대비 공급 여유도(어린이집 20%·유치원 20% = 40%),
    공공 육아종합지원센터(20%)를 균형 있게 동일 비율(각 20%)로 반영합니다.
    전체 필수 지표 대비 확보된 지표 비율(데이터 충족률 %)도 함께 반환합니다.
    """
    metric_weights: Dict[str, float] = {
        "daycare_per_10km2": 1.0,
        "kindergartens_per_10km2": 1.0,
        "childcare_centers_per_10k_infants": 1.0,
        "daycare_per_1k_infants": 1.0,
        "kindergartens_per_1k_infants": 1.0,
    }
    domain_scores: Dict[str, Optional[float]] = {}
    total_possible = 0
    total_available = 0

    for domain, metrics in DOMAIN_METRICS.items():
        weighted_sum = 0.0
        weight_sum = 0.0
        for key, _, _ in metrics:
            total_possible += 1
            s = norm_metrics.get(key)
            if s is not None:
                total_available += 1
                w = metric_weights.get(key, 1.0)
                weighted_sum += s * w
                weight_sum += w
        domain_scores[domain] = (weighted_sum / weight_sum) if weight_sum > 0 else None

    coverage_pct = (total_available / total_possible * 100.0) if total_possible > 0 else 0.0
    return domain_scores, coverage_pct


def normalize_user_weights(raw_weights: Dict[str, Any]) -> Tuple[Optional[Dict[str, float]], Optional[str]]:
    """
    사용자가 입력한 가중치를 합계 1.0(100%)으로 정규화합니다.
    모든 가중치가 0 이하이면 (None, 오류메시지)를 반환합니다.
    """
    cleaned: Dict[str, float] = {}
    for domain in DOMAIN_METRICS.keys():
        val = safe_float(raw_weights.get(domain, 0))
        if val is None or val < 0:
            return None, f"{DOMAIN_LABELS[domain]} 중요도는 0 이상의 숫자여야 합니다."
        cleaned[domain] = val

    total = sum(cleaned.values())
    if total <= 0:
        return None, "모든 분야의 중요도가 0입니다. 하나 이상의 분야를 1 이상으로 설정해주세요."

    norm = {k: v / total for k, v in cleaned.items()}
    logger.info(f"[WEIGHT] 사용자 가중치 정규화 완료 (합계={total:.2f})")
    return norm, None


def generate_strengths_weaknesses(
    region: Dict[str, Any],
    domain_scores: Dict[str, Optional[float]],
) -> Tuple[List[str], List[str]]:
    """실제 정규화 점수와 원자료 수치를 기반으로 객관적인 강점·약점 문구를 생성합니다."""
    valid_domains = [(d, s) for d, s in domain_scores.items() if s is not None]
    valid_domains.sort(key=lambda x: x[1], reverse=True)

    strengths = []
    for d, s in valid_domains[:2]:
        if s >= 55:
            strengths.append(f"{DOMAIN_LABELS[d]} 분야 상대점수 {s:.1f}점 (상위권)")

    weaknesses = []
    for d, s in reversed(valid_domains[-2:]):
        if s < 50:
            weaknesses.append(f"{DOMAIN_LABELS[d]} 분야 상대점수 {s:.1f}점 (보완 필요)")

    if not strengths and valid_domains:
        d, s = valid_domains[0]
        strengths.append(f"{DOMAIN_LABELS[d]} 분야 상대점수 {s:.1f}점 (지역 내 최고 분야)")
    if not weaknesses and valid_domains:
        d, s = valid_domains[-1]
        weaknesses.append(f"{DOMAIN_LABELS[d]} 분야 상대점수 {s:.1f}점 (지역 내 최저 분야)")

    return strengths, weaknesses


def recommend_regions(
    all_regions: List[Dict[str, Any]],
    user_input: Dict[str, Any],
    min_coverage_pct: float = 30.0,
) -> Dict[str, Any]:
    """
    사용자 경제 조건, 주거 예산, 가족 구성, 가중치를 반영하여 지역을 평가하고
    예산 충족 지역과 예산 미충족/데이터 부족 지역을 구분하여 추천 순위를 산출합니다.
    """
    if not all_regions:
        return {"error": "분석 가능한 지역 데이터가 아직 로드되지 않았습니다."}

    # 입력 검증
    monthly_income = safe_float(user_input.get("monthly_income_man"))
    own_funds = safe_float(user_input.get("own_funds_man"))
    if monthly_income is None or monthly_income < 0:
        return {"error": "부부 합산 월 실수령액은 0 이상의 숫자여야 합니다."}
    if own_funds is None or own_funds < 0:
        return {"error": "보유 주거 자금은 0 이상의 숫자여야 합니다."}

    for bkey in ("max_sale_man", "max_jeonse_man", "max_wolse_deposit_man", "max_wolse_monthly_man", "max_loan_man"):
        bv = user_input.get(bkey)
        if bv is not None and bv != "":
            fbv = safe_float(bv)
            if fbv is None or fbv < 0:
                return {"error": f"예산 및 대출 입력값({bkey})은 0 이상이어야 합니다."}

    raw_w = dict(user_input.get("weights") or {})
    child_count = int(safe_float(user_input.get("child_count")) or 0)
    child_age_group = str(user_input.get("child_age_group") or "infant")
    if child_count >= 2 and raw_w:
        raw_w["childcare"] = (safe_float(raw_w.get("childcare")) or 0.0) * (1.0 + 0.15 * min(child_count - 1, 4))
        raw_w["medical"] = (safe_float(raw_w.get("medical")) or 0.0) * (1.0 + 0.10 * min(child_count - 1, 4))
    if child_count >= 1 and raw_w:
        if child_age_group == "elementary":
            raw_w["education"] = (safe_float(raw_w.get("education")) or 0.0) * 1.15
        elif child_age_group == "teen":
            raw_w["education"] = (safe_float(raw_w.get("education")) or 0.0) * 1.25
    norm_weights, err = normalize_user_weights(raw_w)
    if err:
        return {"error": err}

    preferred_zone = str(user_input.get("preferred_zone") or "all")
    capital_codes = {"11", "23", "31"}
    def _is_capital(reg: Dict[str, Any]) -> bool:
        return reg.get("region_code") in capital_codes or any(k in str(reg.get("region_name", "")) for k in ("서울", "인천", "경기"))

    if preferred_zone == "capital":
        pool_regions = [r for r in all_regions if _is_capital(r)]
    elif preferred_zone == "non_capital":
        pool_regions = [r for r in all_regions if not _is_capital(r)]
    else:
        pool_regions = list(all_regions)

    if not pool_regions:
        return {"error": "선택한 거주 권역에 해당하는 분석 대상 지역이 없습니다."}

    target_codes = user_input.get("target_region_codes") or []
    norm_by_region, bounds = normalize_metrics_across_regions(pool_regions)

    housing_mode = user_input.get("housing_mode", "jeonse")
    annual_rate = safe_float(user_input.get("annual_rate_pct"))
    if annual_rate is None:
        annual_rate = 3.8

    results_met: List[Dict[str, Any]] = []
    results_unmet: List[Dict[str, Any]] = []
    results_insufficient: List[Dict[str, Any]] = []

    for region in pool_regions:
        code = region["region_code"]
        if target_codes and code not in target_codes:
            continue

        d_scores, coverage_pct = compute_domain_scores(norm_by_region[code])

        # 유효 가중평균 계산 (결측 분야는 가중치 재분배하되 데이터 충족률 명시)
        weighted_sum = 0.0
        active_weight = 0.0
        weighted_contributions: Dict[str, Optional[float]] = {}
        for d, w in norm_weights.items():
            ds = d_scores.get(d)
            if ds is not None:
                contrib = ds * w
                weighted_sum += contrib
                active_weight += w
                weighted_contributions[d] = round(contrib, 2)
            else:
                weighted_contributions[d] = None

        final_score = (weighted_sum / active_weight) if active_weight > 0 else None

        budget_info = analyze_housing_budget(
            region=region,
            monthly_income_man=monthly_income,
            own_funds_man=own_funds,
            housing_mode=housing_mode,
            max_sale_man=safe_float(user_input.get("max_sale_man")),
            max_jeonse_man=safe_float(user_input.get("max_jeonse_man")),
            max_wolse_deposit_man=safe_float(user_input.get("max_wolse_deposit_man")),
            max_wolse_monthly_man=safe_float(user_input.get("max_wolse_monthly_man")),
            annual_rate_pct=annual_rate,
            max_loan_man=safe_float(user_input.get("max_loan_man")),
            max_burden_ratio_pct=safe_float(user_input.get("max_burden_ratio_pct")),
        )

        strengths, weaknesses = generate_strengths_weaknesses(region, d_scores)

        item = {
            "region_code": code,
            "region_name": region.get("region_name"),
            "final_score": round(final_score, 2) if final_score is not None else None,
            "data_coverage_pct": round(coverage_pct, 1),
            "domain_scores": d_scores,
            "score_breakdown": build_score_breakdown(region, norm_by_region[code], d_scores, bounds, len(pool_regions)),
            "reference_indicators": build_reference_indicators(region),
            "weighted_contributions": weighted_contributions,
            "budget": budget_info,
            "strengths": strengths,
            "weaknesses": weaknesses,
            "key_metrics": {
                "youth_net_migration": region.get("youth_net_migration"),
                "youth_net_migration_rate": region.get("youth_net_migration_rate"),
                "apt_sale_median_man": region.get("apt_sale_median_man"),
                "apt_jeonse_median_man": region.get("apt_jeonse_median_man"),
                "apt_monthly_rent_man": region.get("apt_monthly_rent_man"),
                "daycare_count": region.get("daycare_count"),
                "national_public_daycare_ratio": region.get("national_public_daycare_ratio"),
                "pediatrics_per_10k_children": region.get("pediatrics_per_10k_children"),
                "employment_rate": region.get("employment_rate"),
            },
        }

        if final_score is None or coverage_pct < min_coverage_pct:
            results_insufficient.append(item)
        elif budget_info.get("budget_met") is False:
            results_unmet.append(item)
        else:
            results_met.append(item)

    results_met.sort(key=lambda x: x["final_score"] or -1, reverse=True)
    results_unmet.sort(key=lambda x: x["final_score"] or -1, reverse=True)

    for idx, item in enumerate(results_met, start=1):
        item["rank"] = idx

    combined_ranked = sorted(results_met + results_unmet, key=lambda x: x["final_score"], reverse=True)
    top5_items = []
    for idx, item in enumerate(combined_ranked[:5], start=1):
        entry = dict(item)
        entry["rank"] = idx
        top5_items.append(entry)

    logger.info(
        f"[RECOMMEND] 추천 산출 완료: 예산충족={len(results_met)}개, "
        f"예산미충족={len(results_unmet)}개, 데이터부족={len(results_insufficient)}개"
    )

    calc_logs = [
        f"[1. 가중치 정규화] 자녀수={child_count}명(연령대={child_age_group}) 보정 반영 -> "
        + ", ".join(f"{DOMAIN_LABELS[k]} {round(v*100,1)}%" for k, v in norm_weights.items()),
        f"[2. 표준화] 전국 {len(pool_regions)}개 시도 기준 T-점수(50+12Z, 15~90점) 산출 완료",
        f"[3. 예산·부담률 필터] 주거형태={housing_mode}, 예산충족={len(results_met)}개, 예산초과={len(results_unmet)}개, 데이터부족={len(results_insufficient)}개",
    ]
    for item in top5_items:
        contribs = ", ".join(
            f"{DOMAIN_LABELS[d]}={item['weighted_contributions'][d]}"
            for d in DOMAIN_METRICS.keys()
            if item["weighted_contributions"].get(d) is not None
        )
        budget_tag = "" if item.get("budget", {}).get("budget_met", True) else " [예산조건 미충족]"
        calc_logs.append(f"[4. TOP {item['rank']} {item['region_name']}{budget_tag}] 최종 {item['final_score']}점 ({contribs})")

    return sanitize_for_json({
        "preferred_zone": preferred_zone,
        "pool_count": len(pool_regions),
        "normalized_weights": {k: round(v * 100, 1) for k, v in norm_weights.items()},
        "recommended": results_met,
        "top5": top5_items,
        "budget_unmet": results_unmet,
        "insufficient_data": results_insufficient,
        "metric_bounds": bounds,
        "calc_logs": calc_logs,
        "disclaimer": (
            "추천 점수는 사용자의 가중치와 확보된 공식 공공데이터를 기반으로 산출한 상대적 비교 지표이며, "
            "실제 삶의 만족도나 이주 성공 확률을 의미하지 않습니다."
        ),
    })


def calc_correlation(
    all_regions: List[Dict[str, Any]],
    x_key: str,
    y_key: str,
) -> Dict[str, Any]:
    """두 지역 지표 간 Pearson 및 Spearman 상관계수를 계산합니다(표본 수 3 미만 시 분석 불가 반환)."""
    pairs = []
    for r in all_regions:
        xv = safe_float(r.get(x_key))
        yv = safe_float(r.get(y_key))
        if xv is not None and yv is not None:
            pairs.append({"region_name": r.get("region_name"), "x": xv, "y": yv})

    n = len(pairs)
    if n < 3:
        return {
            "error": f"상관관계 분석을 위한 유효 표본 수가 부족합니다 (현재 {n}개, 최소 3개 필요).",
            "n": n,
        }

    xs = np.array([p["x"] for p in pairs], dtype=float)
    ys = np.array([p["y"] for p in pairs], dtype=float)

    if np.std(xs) == 0 or np.std(ys) == 0:
        return {"error": "한쪽 지표의 모든 지역 값이 동일하여 상관계수를 계산할 수 없습니다.", "n": n}

    pearson_r, pearson_p = stats.pearsonr(xs, ys)
    spearman_r, spearman_p = stats.spearmanr(xs, ys)

    logger.info(f"[ANALYSIS] 상관관계 분석 ({x_key} vs {y_key}, n={n}): r={pearson_r:.3f}")
    return sanitize_for_json({
        "x_key": x_key,
        "y_key": y_key,
        "n": n,
        "pearson_r": pearson_r,
        "pearson_p": pearson_p,
        "spearman_r": spearman_r,
        "spearman_p": spearman_p,
        "points": pairs,
        "note": "상관관계는 통계적 연관성을 나타내며, 특정 인프라가 인구이동의 직접적 원인이라는 인과관계를 의미하지 않습니다.",
    })


def analyze_sensitivity(
    all_regions: List[Dict[str, Any]],
    base_input: Dict[str, Any],
    alt_input: Dict[str, Any],
) -> Dict[str, Any]:
    """기준 입력과 변경 입력 간의 지역 추천 순위 및 점수 변화를 비교합니다."""
    base_res = recommend_regions(all_regions, base_input)
    alt_res = recommend_regions(all_regions, alt_input)

    if "error" in base_res:
        return {"error": f"기준 조건 오류: {base_res['error']}"}
    if "error" in alt_res:
        return {"error": f"변경 조건 오류: {alt_res['error']}"}

    base_w = base_res.get("normalized_weights", {})
    alt_w = alt_res.get("normalized_weights", {})
    domain_ko = {
        "housing": "주거",
        "childcare": "육아",
        "education": "교육",
        "medical": "의료",
        "economy": "경제",
        "living": "생활",
        "safety": "안전",
    }
    weight_changes = []
    for d, label in domain_ko.items():
        bw = float(base_w.get(d, 0.0))
        aw = float(alt_w.get(d, 0.0))
        diff = round(aw - bw, 1)
        if abs(diff) >= 0.5:
            weight_changes.append({
                "domain": d,
                "label": label,
                "base_pct": bw,
                "alt_pct": aw,
                "diff_pp": diff,
            })
    weight_changes.sort(key=lambda x: abs(x["diff_pp"]), reverse=True)

    base_map = {item["region_code"]: item for item in base_res["recommended"]}
    alt_map = {item["region_code"]: item for item in alt_res["recommended"]}

    comparisons = []
    for code, b_item in base_map.items():
        a_item = alt_map.get(code)
        rank_diff = (b_item["rank"] - a_item["rank"]) if (a_item and a_item.get("rank")) else None
        score_diff = (
            round(a_item["final_score"] - b_item["final_score"], 2)
            if (a_item and a_item.get("final_score") is not None and b_item.get("final_score") is not None)
            else None
        )
        # Identify top contributing domain to the score change
        reason = "변동 없음"
        if a_item and score_diff is not None and abs(score_diff) >= 0.01 and weight_changes:
            d_scores = a_item.get("domain_scores", {})
            contribs = []
            for wc in weight_changes:
                d = wc["domain"]
                sc = d_scores.get(d)
                if sc is not None:
                    contribs.append((wc["label"], wc["diff_pp"], round((wc["diff_pp"] / 100.0) * sc, 2)))
            if contribs:
                best = max(contribs, key=lambda x: abs(x[2]))
                sign_w = "+" if best[1] > 0 else ""
                sign_c = "+" if best[2] > 0 else ""
                reason = f"{best[0]} 비중 {sign_w}{best[1]}%p ({sign_c}{best[2]}점 기여)"
        elif base_input.get("housing_mode") != alt_input.get("housing_mode"):
            reason = f"주거형태 변경 ({base_input.get('housing_mode')} → {alt_input.get('housing_mode')})"
        elif score_diff == 0 or score_diff is None:
            reason = "조건 동일" if not weight_changes else "상쇄로 변동 미미"

        comparisons.append({
            "region_code": code,
            "region_name": b_item["region_name"],
            "base_rank": b_item.get("rank"),
            "base_score": b_item.get("final_score"),
            "alt_rank": a_item.get("rank") if a_item else None,
            "alt_score": a_item.get("final_score") if a_item else None,
            "rank_diff": rank_diff,
            "score_diff": score_diff,
            "reason": reason,
        })

    comparisons.sort(key=lambda x: (x.get("alt_rank") if x.get("alt_rank") is not None else 999, x.get("base_rank") or 999))

    # Build dynamic natural-language explanation
    cond_notes = []
    if base_input.get("housing_mode") != alt_input.get("housing_mode"):
        mode_ko = {"jeonse": "전세", "sale": "매매", "wolse": "월세"}
        cond_notes.append(f"주거형태({mode_ko.get(base_input.get('housing_mode'), '')} → {mode_ko.get(alt_input.get('housing_mode'), '')})")
    if base_input.get("child_count") != alt_input.get("child_count") or base_input.get("child_age_group") != alt_input.get("child_age_group"):
        cond_notes.append("자녀 조건 변경에 따른 자동 가중치 보정")

    if weight_changes:
        up_list = [f"{w['label']}(+{w['diff_pp']}%p)" for w in weight_changes if w["diff_pp"] > 0]
        dn_list = [f"{w['label']}({w['diff_pp']}%p)" for w in weight_changes if w["diff_pp"] < 0]
        parts = []
        if up_list:
            parts.append(f"{', '.join(up_list)} 중요도가 높아지고")
        if dn_list:
            parts.append(f"{', '.join(dn_list)} 비중이 낮아지면서")
        risers = [c for c in comparisons if (c.get("rank_diff") or 0) > 0]
        risers.sort(key=lambda x: (x["rank_diff"], x.get("score_diff") or 0), reverse=True)
        fallers = [c for c in comparisons if (c.get("rank_diff") or 0) < 0]
        fallers.sort(key=lambda x: (x["rank_diff"], x.get("score_diff") or 0))
        top1 = alt_res["top5"][0] if alt_res.get("top5") else None
        msg = " ".join(parts)
        if cond_notes:
            msg = f"[{', '.join(cond_notes)}] " + msg
        if risers:
            r_txt = ", ".join(f"{r['region_name']}(+{r['rank_diff']}위, {r['score_diff']:+.2f}점)" for r in risers[:2])
            msg += f" {r_txt} 순위가 상승했습니다."
        elif top1:
            msg += f" 1위 지역은 {top1['region_name']}({top1['final_score']}점)입니다."
        if fallers:
            f_txt = ", ".join(f"{f['region_name']}({f['rank_diff']}위, {f['score_diff']:+.2f}점)" for f in fallers[:2])
            msg += f" 반면 {f_txt} 등은 하락했습니다."
        explanation = msg.strip()
    elif cond_notes:
        explanation = f"{', '.join(cond_notes)} 조건이 반영되어 추천 순위가 재계산되었습니다."
    else:
        explanation = "이전 조건과 중요도·예산 조건이 동일하여 순위 및 점수 변동이 없습니다."

    return sanitize_for_json({
        "base_top5": base_res["top5"],
        "alt_top5": alt_res["top5"],
        "comparisons": comparisons,
        "weight_changes": weight_changes,
        "explanation": explanation,
    })
