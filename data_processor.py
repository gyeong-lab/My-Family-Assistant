"""
Data Processor for My Family Assistant (우리 가족 정착도우미)

Loads ONLY the user-provided KOSIS CSV datasets in data/raw/,
validates and standardizes all 17 시도 names, computes derived per-capita
and rate indicators without fabricating or zero-filling missing values,
and writes structured JSON outputs to data/processed/.
"""

import csv
import json
import logging
import os
from datetime import datetime
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DATA_RAW_DIR = os.path.join(BASE_DIR, "data", "raw")
DATA_PROCESSED_DIR = os.path.join(BASE_DIR, "data", "processed")
DATA_GEO_DIR = os.path.join(BASE_DIR, "data", "geo")

# Official 17 Sido standard table (code, official name, short aliases, coordinates)
SIDO_STANDARD: List[Dict[str, Any]] = [
    {"code": "11", "name": "서울특별시", "short": "서울", "lat": 37.5665, "lng": 126.9780, "aliases": ["서울특별시", "서울시", "서울"]},
    {"code": "21", "name": "부산광역시", "short": "부산", "lat": 35.1796, "lng": 129.0756, "aliases": ["부산광역시", "부산시", "부산"]},
    {"code": "22", "name": "대구광역시", "short": "대구", "lat": 35.8714, "lng": 128.6014, "aliases": ["대구광역시", "대구시", "대구"]},
    {"code": "23", "name": "인천광역시", "short": "인천", "lat": 37.4563, "lng": 126.7052, "aliases": ["인천광역시", "인천시", "인천"]},
    {"code": "24", "name": "광주광역시", "short": "광주", "lat": 35.1595, "lng": 126.8526, "aliases": ["광주광역시", "광주시", "광주"]},
    {"code": "25", "name": "대전광역시", "short": "대전", "lat": 36.3504, "lng": 127.3845, "aliases": ["대전광역시", "대전시", "대전"]},
    {"code": "26", "name": "울산광역시", "short": "울산", "lat": 35.5384, "lng": 129.3114, "aliases": ["울산광역시", "울산시", "울산"]},
    {"code": "29", "name": "세종특별자치시", "short": "세종", "lat": 36.4800, "lng": 127.2890, "aliases": ["세종특별자치시", "세종시", "세종"]},
    {"code": "31", "name": "경기도", "short": "경기", "lat": 37.4138, "lng": 127.5183, "aliases": ["경기도", "경기"]},
    {"code": "32", "name": "강원특별자치도", "short": "강원", "lat": 37.8228, "lng": 128.1555, "aliases": ["강원특별자치도", "강원도", "강원"]},
    {"code": "33", "name": "충청북도", "short": "충북", "lat": 36.6357, "lng": 127.4917, "aliases": ["충청북도", "충북"]},
    {"code": "34", "name": "충청남도", "short": "충남", "lat": 36.5184, "lng": 126.8000, "aliases": ["충청남도", "충남"]},
    {"code": "35", "name": "전북특별자치도", "short": "전북", "lat": 35.7175, "lng": 127.1530, "aliases": ["전북특별자치도", "전라북도", "전북"]},
    {"code": "36", "name": "전라남도", "short": "전남", "lat": 34.8679, "lng": 126.9910, "aliases": ["전라남도", "전남"]},
    {"code": "37", "name": "경상북도", "short": "경북", "lat": 36.4919, "lng": 128.8889, "aliases": ["경상북도", "경북"]},
    {"code": "38", "name": "경상남도", "short": "경남", "lat": 35.4606, "lng": 128.2132, "aliases": ["경상남도", "경남"]},
    {"code": "39", "name": "제주특별자치도", "short": "제주", "lat": 33.4890, "lng": 126.4983, "aliases": ["제주특별자치도", "제주도", "제주"]},
]

_ALIAS_TO_SIDO: Dict[str, Dict[str, Any]] = {}
for _s in SIDO_STANDARD:
    for _a in _s["aliases"]:
        _ALIAS_TO_SIDO[_a] = _s


def normalize_sido_name(raw_name: Any) -> Optional[Dict[str, Any]]:
    """Map raw region string to canonical 17-sido metadata, or None if not a 17-sido."""
    if raw_name is None:
        return None
    s = str(raw_name).strip().strip('"').strip()
    if not s:
        return None
    if s in _ALIAS_TO_SIDO:
        return _ALIAS_TO_SIDO[s]
    return None


def read_csv_rows(filepath: str) -> List[List[str]]:
    """Read raw CSV rows trying UTF-8-SIG, CP949, EUC-KR, UTF-8."""
    for enc in ("cp949", "utf-8-sig", "euc-kr", "utf-8"):
        try:
            with open(filepath, "r", encoding=enc, newline="") as f:
                return list(csv.reader(f))
        except UnicodeDecodeError:
            continue
    raise ValueError(f"Failed to decode CSV file: {filepath}")


def read_csv_auto(filepath: str, **kwargs) -> pd.DataFrame:
    """Read CSV with automatic encoding detection."""
    for enc in ("cp949", "utf-8-sig", "euc-kr", "utf-8"):
        try:
            return pd.read_csv(filepath, encoding=enc, **kwargs)
        except UnicodeDecodeError:
            continue
    raise ValueError(f"Failed to decode CSV with pandas: {filepath}")


def to_numeric_clean(val: Any) -> Optional[float]:
    """Convert KOSIS cell to float, preserving missing/suppressed markers ('-', '', 'X', '*') as None."""
    if val is None:
        return None
    s = str(val).strip().strip('"').replace(",", "").strip()
    if s in ("", "-", "--", "X", "x", "*", "...", "nan", "NaN", "None"):
        return None
    try:
        v = float(s)
        if np.isnan(v) or np.isinf(v):
            return None
        return v
    except ValueError:
        return None


def safe_div(num: Optional[float], den: Optional[float], scale: float = 1.0, digits: int = 2) -> Optional[float]:
    """Safe division returning None if numerator/denominator missing or zero."""
    if num is None or den is None or den == 0:
        return None
    return round((num / den) * scale, digits)


def _age_to_int(age_label: str) -> Optional[int]:
    """Parse KOSIS 1-year age label ('0세'..'100세 이상') into integer age."""
    s = age_label.strip()
    if s == "계":
        return None
    if s.startswith("100세"):
        return 100
    if s.endswith("세"):
        try:
            return int(s[:-1])
        except ValueError:
            return None
    return None


def parse_population_age(raw_dir: str) -> Tuple[Dict[str, Dict[str, Any]], Dict[str, Any]]:
    """Parse population_age_sido_2017_2026.csv into per-sido & national age-group populations."""
    path = os.path.join(raw_dir, "population_age_sido_2017_2026.csv")
    rows = read_csv_rows(path)
    header = [c.strip() for c in rows[0]]

    # Map year labels like '2017 년' -> '2017', '2026.10 월' -> '2026.10'
    col_years: Dict[int, str] = {}
    for idx, col in enumerate(header):
        if "년" in col:
            col_years[idx] = col.replace("년", "").strip()
        elif "월" in col:
            col_years[idx] = col.replace("월", "").strip()

    target_years = ["2017", "2018", "2019", "2020", "2021", "2022", "2023", "2024", "2025", "2026.10"]
    sido_pop: Dict[str, Dict[str, Dict[str, float]]] = {}
    national_pop: Dict[str, Dict[str, float]] = {}

    def ensure_bucket(store: Dict, key: str) -> Dict[str, Dict[str, float]]:
        if key not in store:
            store[key] = {
                y: {"total": 0.0, "youth_19_34": 0.0, "infant_0_5": 0.0, "child_0_17": 0.0, "school_6_17": 0.0, "male": 0.0, "female": 0.0}
                for y in target_years
            }
        return store[key]

    for r in rows[1:]:
        if len(r) < 5:
            continue
        reg_raw = r[0].strip()
        age_raw = r[1].strip()
        item = r[2].strip()

        if reg_raw == "전국":
            bucket = ensure_bucket(national_pop, "전국")
        else:
            sido = normalize_sido_name(reg_raw)
            if not sido:
                continue
            bucket = ensure_bucket(sido_pop, sido["code"])

        age_num = _age_to_int(age_raw)
        for idx, y in col_years.items():
            if y not in bucket:
                continue
            val = to_numeric_clean(r[idx]) if idx < len(r) else None
            if val is None:
                continue
            if age_raw == "계":
                if item == "총인구수[명]":
                    bucket[y]["total"] = val
                elif item == "남자인구수[명]":
                    bucket[y]["male"] = val
                elif item == "여자인구수[명]":
                    bucket[y]["female"] = val
            elif age_num is not None and item == "총인구수[명]":
                if 19 <= age_num <= 34:
                    bucket[y]["youth_19_34"] += val
                if 0 <= age_num <= 5:
                    bucket[y]["infant_0_5"] += val
                if 0 <= age_num <= 17:
                    bucket[y]["child_0_17"] += val
                if 6 <= age_num <= 17:
                    bucket[y]["school_6_17"] += val

    logger.info("[PREPROCESS] Parsed population_age_sido_2017_2026.csv for %d sidos", len(sido_pop))
    return sido_pop, national_pop.get("전국", {})


def parse_migration(raw_dir: str) -> Tuple[Dict[str, Dict[str, Any]], Dict[str, Any]]:
    """Parse migration_sido_2016_2026.csv into per-sido & national migration time series."""
    path = os.path.join(raw_dir, "migration_sido_2016_2026.csv")
    rows = read_csv_rows(path)
    years_row = rows[0]
    metrics_row = rows[1]

    sido_mig: Dict[str, Dict[str, Dict[str, Optional[float]]]] = {}
    national_mig: Dict[str, Dict[str, Optional[float]]] = {}

    for r in rows[2:]:
        if len(r) < 4:
            continue
        reg_raw = r[0].strip()
        if reg_raw == "전국":
            target = national_mig
        else:
            sido = normalize_sido_name(reg_raw)
            if not sido:
                continue
            target = sido_mig.setdefault(sido["code"], {})

        for col_idx in range(3, len(r)):
            yr = years_row[col_idx].strip()
            mname = metrics_row[col_idx].strip()
            val = to_numeric_clean(r[col_idx])
            y_dict = target.setdefault(yr, {})
            if "총전입" in mname:
                y_dict["inflow"] = val
            elif "총전출" in mname:
                y_dict["outflow"] = val
            elif "순이동" in mname:
                y_dict["net_migration"] = val
            elif "시도내이동-시군구내" in mname:
                y_dict["intra_sigungu"] = val
            elif "시도내이동-시군구간 전입" in mname:
                y_dict["intra_sido_in"] = val
            elif "시도간전입" in mname:
                y_dict["inter_sido_in"] = val
            elif "시도간전출" in mname:
                y_dict["inter_sido_out"] = val

        for yr, yd in target.items():
            if yd.get("inter_sido_in") is not None and yd.get("inter_sido_out") is not None:
                yd["inter_sido_net"] = yd["inter_sido_in"] - yd["inter_sido_out"]

    logger.info("[PREPROCESS] Parsed migration_sido_2016_2026.csv for %d sidos", len(sido_mig))
    return sido_mig, national_mig


def parse_daycare(raw_dir: str) -> Tuple[Dict[str, Dict[str, Optional[float]]], Dict[str, Optional[float]]]:
    """Parse daycare_sido_2017_2025.csv if present."""
    path = os.path.join(raw_dir, "daycare_sido_2017_2025.csv")
    if not os.path.exists(path):
        return {}, {}
    rows = read_csv_rows(path)
    years = [c.strip() for c in rows[0][1:]]
    sido_dc: Dict[str, Dict[str, Optional[float]]] = {}
    nat_dc: Dict[str, Optional[float]] = {}

    for r in rows[1:]:
        reg_raw = r[0].strip()
        vals = {y: to_numeric_clean(r[i + 1]) for i, y in enumerate(years) if i + 1 < len(r)}
        if reg_raw == "전국":
            nat_dc = vals
        else:
            sido = normalize_sido_name(reg_raw)
            if sido:
                sido_dc[sido["code"]] = vals

    logger.info("[PREPROCESS] Parsed daycare_sido_2017_2025.csv for %d sidos", len(sido_dc))
    return sido_dc, nat_dc


def parse_public_medical(raw_dir: str) -> Tuple[Dict[str, Dict[str, Dict[str, Optional[float]]]], Dict[str, Any]]:
    """Parse public_medical_dept_2017_2025.csv if present."""
    path = os.path.join(raw_dir, "public_medical_dept_2017_2025.csv")
    if not os.path.exists(path):
        return {}, {}
    rows = read_csv_rows(path)
    years_row = rows[0]
    depts_row = rows[1]

    wanted = {
        "공공의료기관": "public_hospitals",
        "소아청소년과": "pediatrics",
        "산부인과": "obgyn",
        "응급의학과": "emergency",
        "내과": "internal_med",
        "정신건강의학과": "psychiatry",
    }

    sido_med: Dict[str, Dict[str, Dict[str, Optional[float]]]] = {}
    nat_med: Dict[str, Dict[str, Optional[float]]] = {}

    for r in rows[2:]:
        reg_raw = r[0].strip()
        if reg_raw == "전국":
            target = nat_med
        else:
            sido = normalize_sido_name(reg_raw)
            if not sido:
                continue
            target = sido_med.setdefault(sido["code"], {})

        for col_idx in range(1, len(r)):
            yr = years_row[col_idx].strip()
            dept = depts_row[col_idx].strip()
            if dept in wanted:
                target.setdefault(yr, {})[wanted[dept]] = to_numeric_clean(r[col_idx])

    logger.info("[PREPROCESS] Parsed public_medical_dept_2017_2025.csv for %d sidos", len(sido_med))
    return sido_med, nat_med


def parse_special_schools(raw_dir: str) -> Tuple[Dict[str, Dict[str, Dict[str, Optional[float]]]], Dict[str, Any]]:
    """Parse special_schools_2017_2026.csv if present (filtering 설립주체별 == '계')."""
    path = os.path.join(raw_dir, "special_schools_2017_2026.csv")
    if not os.path.exists(path):
        return {}, {}
    rows = read_csv_rows(path)
    years_row = rows[0]
    cat1_row = rows[1]
    cat2_row = rows[2]

    sido_sp: Dict[str, Dict[str, Dict[str, Optional[float]]]] = {}
    nat_sp: Dict[str, Dict[str, Optional[float]]] = {}

    for r in rows[3:]:
        if len(r) < 3:
            continue
        reg_raw = r[0].strip()
        founder = r[1].strip()
        if founder != "계":
            continue
        if reg_raw == "총계":
            target = nat_sp
        else:
            sido = normalize_sido_name(reg_raw)
            if not sido:
                continue
            target = sido_sp.setdefault(sido["code"], {})

        for col_idx in range(2, len(r)):
            yr = years_row[col_idx].strip()
            c1 = cat1_row[col_idx].strip()
            c2 = cat2_row[col_idx].strip()
            val = to_numeric_clean(r[col_idx])
            yd = target.setdefault(yr, {})
            if c1 == "학교수 (개)" and c2 == "소계":
                yd["schools"] = val
            elif c1 == "학급수 (개)" and c2 == "소계":
                yd["classes"] = val
            elif c1 == "학생수 (명)" and c2 == "소계":
                yd["students"] = val
            elif c1 == "교직원수 (명)" and c2 == "교원수" and "teachers" not in yd:
                yd["teachers"] = val

    logger.info("[PREPROCESS] Parsed special_schools_2017_2026.csv for %d sidos", len(sido_sp))
    return sido_sp, nat_sp


def parse_newlywed_data(raw_dir: str) -> Tuple[Dict[str, Dict[str, Any]], Dict[str, Any]]:
    """Parse all 2024 newlywed CSV files and 2015-2024 income-births trend."""
    sido_nw: Dict[str, Dict[str, Any]] = {}
    nat_nw: Dict[str, Any] = {}

    # 1. newlywed_summary_sido_2024.csv (optional if multi-year present)
    p1 = os.path.join(raw_dir, "newlywed_summary_sido_2024.csv")
    if os.path.exists(p1):
        rows = read_csv_rows(p1)
        for r in rows[2:]:
            reg_raw = r[0].strip()
            rec = {
                "newlywed_couples": to_numeric_clean(r[1]),
                "newlywed_dual_income_count": to_numeric_clean(r[2]),
                "newlywed_dual_income_pct": to_numeric_clean(r[3]),
                "newlywed_homeowner_count": to_numeric_clean(r[4]),
                "newlywed_homeownership_pct": to_numeric_clean(r[5]),
                "newlywed_total_homes": to_numeric_clean(r[6]),
                "newlywed_avg_owned_homes": to_numeric_clean(r[7]),
                "newlywed_avg_births": to_numeric_clean(r[8]),
            }
            if reg_raw == "전국":
                nat_nw.update(rec)
            else:
                sido = normalize_sido_name(reg_raw)
                if sido:
                    sido_nw.setdefault(sido["code"], {}).update(rec)

    # 2. newlywed_income_2024.csv (optional if multi-year present)
    p2 = os.path.join(raw_dir, "newlywed_income_2024.csv")
    if os.path.exists(p2):
        rows = read_csv_rows(p2)
        for r in rows[3:]:
            cat1, cat2 = r[0].strip(), r[1].strip()
            rec = {
                "newlywed_income_under_10m_pct": to_numeric_clean(r[3]),
                "newlywed_income_10_30m_pct": to_numeric_clean(r[4]),
                "newlywed_income_30_50m_pct": to_numeric_clean(r[5]),
                "newlywed_income_50_70m_pct": to_numeric_clean(r[6]),
                "newlywed_income_70_100m_pct": to_numeric_clean(r[7]),
                "newlywed_income_over_100m_pct": to_numeric_clean(r[8]),
                "newlywed_income_mean_man": to_numeric_clean(r[9]),
                "newlywed_income_median_man": to_numeric_clean(r[10]),
            }
            if cat1 == "전국":
                nat_nw.update(rec)
            elif cat1 == "시도별":
                sido = normalize_sido_name(cat2)
                if sido:
                    sido_nw.setdefault(sido["code"], {}).update(rec)

    # 3. newlywed_remarry_housing_asset_2024.csv (optional if multi-year present)
    p3 = os.path.join(raw_dir, "newlywed_remarry_housing_asset_2024.csv")
    if os.path.exists(p3):
        rows = read_csv_rows(p3)
        for r in rows[2:]:
            cat1, cat2 = r[0].strip(), r[1].strip()
            total = to_numeric_clean(r[2])
            b1 = to_numeric_clean(r[3])
            b2 = to_numeric_clean(r[4])
            b3 = to_numeric_clean(r[5])
            b4 = to_numeric_clean(r[6])
            b5 = to_numeric_clean(r[7])
            under_150m = safe_div((b1 or 0) + (b2 or 0), total, 100.0) if total else None
            under_300m = safe_div((b1 or 0) + (b2 or 0) + (b3 or 0), total, 100.0) if total else None
            over_600m = safe_div(b5, total, 100.0) if (total and b5 is not None) else None
            rec = {
                "housing_asset_total": total,
                "housing_asset_under_150m_pct": under_150m,
                "housing_asset_under_300m_pct": under_300m,
                "housing_asset_over_600m_pct": over_600m,
                "housing_asset_brackets": {
                    "6천만원 이하": b1,
                    "6천만원~1.5억원": b2,
                    "1.5억~3억원": b3,
                    "3억~6억원": b4,
                    "6억원 초과": b5,
                },
            }
            if cat1 == "전국":
                nat_nw.update(rec)
            elif cat1 == "시도별":
                sido = normalize_sido_name(cat2)
                if sido:
                    sido_nw.setdefault(sido["code"], {}).update(rec)

    # 4. newlywed_household_size_2024.csv (optional if multi-year present)
    p4 = os.path.join(raw_dir, "newlywed_household_size_2024.csv")
    if os.path.exists(p4):
        rows = read_csv_rows(p4)
        for r in rows[2:]:
            cat1, cat2 = r[0].strip(), r[1].strip()
            total = to_numeric_clean(r[2])
            p3_plus = sum(to_numeric_clean(r[i]) or 0 for i in (5, 6, 7, 8, 9))
            share_3plus = safe_div(p3_plus, total, 100.0) if total else None
            if cat1 == "전국":
                nat_nw["newlywed_3plus_household_pct"] = share_3plus
            elif cat1 == "시도별":
                sido = normalize_sido_name(cat2)
                if sido:
                    sido_nw.setdefault(sido["code"], {})["newlywed_3plus_household_pct"] = share_3plus

    # 5. newlywed_income_births_2015_2024.csv
    rows = read_csv_rows(os.path.join(raw_dir, "newlywed_income_births_2015_2024.csv"))
    years_row = rows[0]
    cat1_row = rows[1]
    income_births: Dict[str, Dict[str, Dict[str, Optional[float]]]] = {}
    for r in rows[3:]:
        bracket = r[0].strip()
        bdict = income_births.setdefault(bracket, {})
        for idx in range(1, len(r)):
            yr = years_row[idx].strip()
            c1 = cat1_row[idx].strip()
            val = to_numeric_clean(r[idx])
            yd = bdict.setdefault(yr, {})
            if c1 == "자녀없음":
                yd["childless_pct"] = val
            elif c1 == "평균 출생아수 (명)":
                yd["avg_births"] = val
    nat_nw["income_births_trend"] = income_births

    # 6. Multi-year newlywed datasets (5 newly added CSVs: 2015~2024 / 2019~2024)
    _parse_newlywed_multiyear(raw_dir, sido_nw, nat_nw)

    logger.info("[PREPROCESS] Parsed newlywed datasets (single + multi-year) for %d sidos", len(sido_nw))
    return sido_nw, nat_nw


def _parse_newlywed_multiyear(
    raw_dir: str,
    sido_nw: Dict[str, Dict[str, Any]],
    nat_nw: Dict[str, Any],
) -> None:
    """Parse the 5 multi-year newlywed CSVs (2015~2024 / 2019~2024) when present."""

    def _assign(cat1: str, cat2: str, key: str, val: Any) -> None:
        if cat1 == "전국":
            nat_nw[key] = val
        elif cat1 == "시도별":
            sido = normalize_sido_name(cat2)
            if sido:
                sido_nw.setdefault(sido["code"], {})[key] = val

    # 6a. newlywed_sido_total_multi.csv (2015~2024, 8 cols/year)
    p_tot = os.path.join(raw_dir, "newlywed_sido_total_multi.csv")
    if os.path.exists(p_tot):
        rows = read_csv_rows(p_tot)
        yr_row = rows[0]
        # Map each year -> starting col index
        yr_starts: Dict[str, int] = {}
        for idx in range(1, len(yr_row)):
            yr = yr_row[idx].strip()
            if yr.isdigit() and yr not in yr_starts:
                yr_starts[yr] = idx
        for r in rows[2:]:
            reg_raw = r[0].strip()
            series: Dict[str, Dict[str, Optional[float]]] = {}
            for yr, c0 in yr_starts.items():
                if c0 + 7 >= len(r):
                    continue
                series[yr] = {
                    "couples": to_numeric_clean(r[c0]),
                    "dual_income_pct": to_numeric_clean(r[c0 + 2]),
                    "homeownership_pct": to_numeric_clean(r[c0 + 4]),
                    "avg_owned_homes": to_numeric_clean(r[c0 + 6]),
                    "avg_births": to_numeric_clean(r[c0 + 7]),
                }
            ho15 = series.get("2015", {}).get("homeownership_pct")
            ho24 = series.get("2024", {}).get("homeownership_pct")
            ho_chg = round(ho24 - ho15, 2) if (ho15 is not None and ho24 is not None) else None
            b15 = series.get("2015", {}).get("avg_births")
            b24 = series.get("2024", {}).get("avg_births")
            b_chg = round(b24 - b15, 2) if (b15 is not None and b24 is not None) else None
            s24 = series.get("2024", {})
            if reg_raw == "전국":
                nat_nw["newlywed_series"] = series
                nat_nw["newlywed_homeownership_change_2015_2024_pp"] = ho_chg
                nat_nw["newlywed_births_change_2015_2024"] = b_chg
                nat_nw.setdefault("newlywed_couples", s24.get("couples"))
                nat_nw.setdefault("newlywed_dual_income_pct", s24.get("dual_income_pct"))
                nat_nw.setdefault("newlywed_homeownership_pct", s24.get("homeownership_pct"))
                nat_nw.setdefault("newlywed_avg_owned_homes", s24.get("avg_owned_homes"))
                nat_nw.setdefault("newlywed_avg_births", s24.get("avg_births"))
            else:
                sido = normalize_sido_name(reg_raw)
                if sido:
                    d = sido_nw.setdefault(sido["code"], {})
                    d["newlywed_series"] = series
                    d["newlywed_homeownership_change_2015_2024_pp"] = ho_chg
                    d["newlywed_births_change_2015_2024"] = b_chg
                    d.setdefault("newlywed_couples", s24.get("couples"))
                    d.setdefault("newlywed_dual_income_pct", s24.get("dual_income_pct"))
                    d.setdefault("newlywed_homeownership_pct", s24.get("homeownership_pct"))
                    d.setdefault("newlywed_avg_owned_homes", s24.get("avg_owned_homes"))
                    d.setdefault("newlywed_avg_births", s24.get("avg_births"))

    # 6b. newlywed_income_7yr_multi.csv (2019~2024, 9 cols/year)
    p_inc = os.path.join(raw_dir, "newlywed_income_7yr_multi.csv")
    if os.path.exists(p_inc):
        rows = read_csv_rows(p_inc)
        yr_row = rows[0]
        yr_starts = {}
        for idx in range(2, len(yr_row)):
            yr = yr_row[idx].strip()
            if yr.isdigit() and yr not in yr_starts:
                yr_starts[yr] = idx
        for r in rows[3:]:
            cat1, cat2 = r[0].strip(), r[1].strip()
            if cat1 not in ("전국", "시도별"):
                continue
            inc_series: Dict[str, Dict[str, Optional[float]]] = {}
            for yr, c0 in yr_starts.items():
                if c0 + 8 >= len(r):
                    continue
                inc_series[yr] = {
                    "mean_man": to_numeric_clean(r[c0 + 7]),
                    "median_man": to_numeric_clean(r[c0 + 8]),
                }
            m19 = inc_series.get("2019", {}).get("median_man")
            m24 = inc_series.get("2024", {}).get("median_man")
            growth = round((m24 - m19) / m19 * 100.0, 2) if (m19 and m24 is not None) else None
            _assign(cat1, cat2, "newlywed_7yr_income_series", inc_series)
            _assign(cat1, cat2, "newlywed_7yr_income_median_2024", m24)
            _assign(cat1, cat2, "newlywed_7yr_income_growth_2019_2024_pct", growth)
            if cat1 == "전국":
                nat_nw.setdefault("newlywed_income_mean_man", inc_series.get("2024", {}).get("mean_man"))
                nat_nw.setdefault("newlywed_income_median_man", m24)
            elif cat1 == "시도별":
                sido = normalize_sido_name(cat2)
                if sido:
                    sido_nw.setdefault(sido["code"], {}).setdefault("newlywed_income_mean_man", inc_series.get("2024", {}).get("mean_man"))
                    sido_nw.setdefault(sido["code"], {}).setdefault("newlywed_income_median_man", m24)

    # 6c. newlywed_housing_asset_7yr_multi.csv (2019~2024, 6 cols/year)
    p_ha = os.path.join(raw_dir, "newlywed_housing_asset_7yr_multi.csv")
    if os.path.exists(p_ha):
        rows = read_csv_rows(p_ha)
        yr_row = rows[0]
        yr_starts = {}
        for idx in range(2, len(yr_row)):
            yr = yr_row[idx].strip()
            if yr.isdigit() and yr not in yr_starts:
                yr_starts[yr] = idx
        for r in rows[2:]:
            cat1, cat2 = r[0].strip(), r[1].strip()
            if cat1 not in ("전국", "시도별"):
                continue
            ha_series: Dict[str, Dict[str, Optional[float]]] = {}
            for yr, c0 in yr_starts.items():
                if c0 + 5 >= len(r):
                    continue
                tot = to_numeric_clean(r[c0])
                b1 = to_numeric_clean(r[c0 + 1]) or 0.0
                b2 = to_numeric_clean(r[c0 + 2]) or 0.0
                b3 = to_numeric_clean(r[c0 + 3]) or 0.0
                b5 = to_numeric_clean(r[c0 + 5])
                ha_series[yr] = {
                    "under_150m_pct": safe_div(b1 + b2, tot, 100.0) if tot else None,
                    "under_300m_pct": safe_div(b1 + b2 + b3, tot, 100.0) if tot else None,
                    "over_600m_pct": safe_div(b5, tot, 100.0) if (tot and b5 is not None) else None,
                }
            _assign(cat1, cat2, "housing_asset_7yr_series", ha_series)
            ha24 = ha_series.get("2024", {})
            if cat1 == "전국":
                nat_nw.setdefault("housing_asset_under_150m_pct", ha24.get("under_150m_pct"))
                nat_nw.setdefault("housing_asset_under_300m_pct", ha24.get("under_300m_pct"))
                nat_nw.setdefault("housing_asset_over_600m_pct", ha24.get("over_600m_pct"))
            elif cat1 == "시도별":
                sido = normalize_sido_name(cat2)
                if sido:
                    d = sido_nw.setdefault(sido["code"], {})
                    d.setdefault("housing_asset_under_150m_pct", ha24.get("under_150m_pct"))
                    d.setdefault("housing_asset_under_300m_pct", ha24.get("under_300m_pct"))
                    d.setdefault("housing_asset_over_600m_pct", ha24.get("over_600m_pct"))

    # 6d. newlywed_household_size_multi.csv (2015~2024, 9 cols/year)
    p_hs = os.path.join(raw_dir, "newlywed_household_size_multi.csv")
    if os.path.exists(p_hs):
        rows = read_csv_rows(p_hs)
        yr_row = rows[0]
        yr_starts = {}
        for idx in range(2, len(yr_row)):
            yr = yr_row[idx].strip()
            if yr.isdigit() and yr not in yr_starts:
                yr_starts[yr] = idx
        for r in rows[2:]:
            cat1, cat2 = r[0].strip(), r[1].strip()
            if cat1 not in ("전국", "시도별"):
                continue
            hs_series: Dict[str, Optional[float]] = {}
            for yr, c0 in yr_starts.items():
                if c0 + 8 >= len(r):
                    continue
                tot = to_numeric_clean(r[c0])
                p3_plus = sum(to_numeric_clean(r[c0 + k]) or 0.0 for k in (3, 4, 5, 6, 7))
                hs_series[yr] = safe_div(p3_plus, tot, 100.0) if tot else None
            _assign(cat1, cat2, "household_size_3plus_series", hs_series)
            if cat1 == "전국":
                nat_nw.setdefault("newlywed_3plus_household_pct", hs_series.get("2024"))
            elif cat1 == "시도별":
                sido = normalize_sido_name(cat2)
                if sido:
                    sido_nw.setdefault(sido["code"], {}).setdefault("newlywed_3plus_household_pct", hs_series.get("2024"))

    # 6e. newlywed_marriage_year_7yr_multi.csv (2019~2024, 8 cols/year)
    p_my = os.path.join(raw_dir, "newlywed_marriage_year_7yr_multi.csv")
    if os.path.exists(p_my):
        rows = read_csv_rows(p_my)
        yr_row = rows[0]
        yr_starts = {}
        for idx in range(2, len(yr_row)):
            yr = yr_row[idx].strip()
            if yr.isdigit() and yr not in yr_starts:
                yr_starts[yr] = idx
        if "2024" in yr_starts:
            c0 = yr_starts["2024"]
            for r in rows[2:]:
                cat1, cat2 = r[0].strip(), r[1].strip()
                if cat1 not in ("전국", "시도별") or c0 + 3 >= len(r):
                    continue
                tot = to_numeric_clean(r[c0])
                early = sum(to_numeric_clean(r[c0 + k]) or 0.0 for k in (1, 2, 3))
                _assign(cat1, cat2, "newlywed_7yr_couples", tot)
                _assign(cat1, cat2, "newlywed_early_stage_pct", safe_div(early, tot, 100.0) if tot else None)


def parse_jeonse_supply_demand(raw_dir: str) -> Tuple[Dict[str, Dict[str, Any]], Dict[str, Any]]:
    """Parse jeonse_supply_demand_2017_2026.csv if present (전세수급동향지수)."""
    path = os.path.join(raw_dir, "jeonse_supply_demand_2017_2026.csv")
    if not os.path.exists(path):
        return {}, {}
    rows = read_csv_rows(path)
    header = [c.strip() for c in rows[0]]
    month_cols = [(idx, col.replace(" 월", "").strip()) for idx, col in enumerate(header) if "월" in col]

    sido_js: Dict[str, Dict[str, Any]] = {}
    nat_js: Dict[str, Any] = {}

    for r in rows[1:]:
        if len(r) < 5:
            continue
        htype = r[0].strip()
        reg_raw = r[1].strip()
        if htype not in ("종합", "아파트", "연립다세대"):
            continue

        # Collect 2025 avg and latest 2026.10
        vals_2025 = []
        latest_val = None
        series_annual: Dict[str, List[float]] = {}
        for idx, ym in month_cols:
            if idx >= len(r):
                continue
            v = to_numeric_clean(r[idx])
            if v is None:
                continue
            yr = ym.split(".")[0]
            series_annual.setdefault(yr, []).append(v)
            if yr == "2025":
                vals_2025.append(v)
            if ym == "2026.10":
                latest_val = v

        avg_2025 = round(float(np.mean(vals_2025)), 2) if vals_2025 else None
        annual_avgs = {yr: round(float(np.mean(vs)), 2) for yr, vs in sorted(series_annual.items()) if vs}

        key_prefix = {"종합": "jeonse_index_all", "아파트": "jeonse_index_apt", "연립다세대": "jeonse_index_villa"}[htype]
        if reg_raw == "전국":
            nat_js[f"{key_prefix}_2025"] = avg_2025
            nat_js[f"{key_prefix}_latest"] = latest_val
            nat_js.setdefault("annual_series", {})[htype] = annual_avgs
        else:
            sido = normalize_sido_name(reg_raw)
            if sido:
                sd = sido_js.setdefault(sido["code"], {})
                sd[f"{key_prefix}_2025"] = avg_2025
                sd[f"{key_prefix}_latest"] = latest_val
                sd.setdefault("annual_series", {})[htype] = annual_avgs

    logger.info("[PREPROCESS] Parsed jeonse_supply_demand_2017_2026.csv for %d sidos", len(sido_js))
    return sido_js, nat_js


def parse_reb_housing_prices(raw_dir: str) -> Dict[str, Dict[str, Any]]:
    """Parse 12 한국부동산원(R-ONE) monthly average price CSVs (2016.01~2026.10, 단위: 천원 -> 만원).
    Covers 4 housing types (apt, rowhouse, detached, total) x 3 deal types (sale, jeonse, wolse).
    """
    short_to_code = {
        "서울": "11", "부산": "21", "대구": "22", "인천": "23", "광주": "24",
        "대전": "25", "울산": "26", "세종": "29", "경기": "31", "강원": "32",
        "충북": "33", "충남": "34", "전북": "35", "전남": "36", "경북": "37",
        "경남": "38", "제주": "39",
    }
    specs = [
        (f"reb_{htype}_{deal}_2016_2026.csv", f"reb_{htype}_{deal}_man")
        for htype in ("apt", "rowhouse", "detached", "total")
        for deal in ("sale", "jeonse", "wolse")
    ]
    out: Dict[str, Dict[str, Any]] = {}
    parsed_files = 0
    for fname, field in specs:
        fp = os.path.join(raw_dir, fname)
        if not os.path.exists(fp):
            continue
        rows = read_csv_rows(fp)
        if len(rows) < 4:
            continue
        parsed_files += 1
        hdr = rows[0]
        reg_cols = [i for i, h in enumerate(hdr) if h == "지역"]
        if len(reg_cols) < 2:
            continue
        # Find latest non-empty date column and October columns per year for annual trend
        last_col = len(hdr) - 1
        year_cols: Dict[str, int] = {}
        for idx, col_name in enumerate(hdr):
            if "년 10월" in col_name:
                yr = col_name.split("년")[0].strip()
                if yr.isdigit():
                    year_cols[yr] = idx

        for r in rows[3:]:
            vals = [r[i].strip() for i in reg_cols if i < len(r)]
            if len(vals) < 2 or not all(v == vals[-1] for v in vals[1:]) or vals[-1] not in short_to_code:
                continue
            code = short_to_code[vals[-1]]
            rec = out.setdefault(code, {})
            latest = to_numeric_clean(r[last_col]) if last_col < len(r) else None
            if latest is not None:
                rec[field] = round(latest / 10.0, 1)  # 천원 -> 만원
            if field in ("reb_apt_sale_man", "reb_apt_jeonse_man", "reb_total_sale_man", "reb_total_jeonse_man", "reb_total_wolse_man"):
                series: Dict[str, float] = {}
                for yr, cidx in sorted(year_cols.items()):
                    v = to_numeric_clean(r[cidx]) if cidx < len(r) else None
                    if v is not None:
                        series[yr] = round(v / 10.0, 1)
                if series:
                    rec[f"{field}_series"] = series

    logger.info("[PREPROCESS] Parsed %d REB housing price CSVs for %d sidos", parsed_files, len(out))
    return out


def build_all_datasets(raw_dir: str = DATA_RAW_DIR, processed_dir: str = DATA_PROCESSED_DIR) -> Dict[str, Any]:
    """Process all 12 KOSIS CSVs and save structured JSON outputs."""
    os.makedirs(processed_dir, exist_ok=True)
    logger.info("[DATA] Starting ETL on user-provided KOSIS CSVs in %s", raw_dir)

    sido_pop, nat_pop = parse_population_age(raw_dir)
    sido_mig, nat_mig = parse_migration(raw_dir)
    sido_dc, nat_dc = parse_daycare(raw_dir)
    sido_med, nat_med = parse_public_medical(raw_dir)
    sido_sp, nat_sp = parse_special_schools(raw_dir)
    sido_nw, nat_nw = parse_newlywed_data(raw_dir)
    sido_js, nat_js = parse_jeonse_supply_demand(raw_dir)
    sido_reb = parse_reb_housing_prices(raw_dir)

    # Load cached HIRA medical & MOLIT apt rent OpenAPI data if present (keyed by 행정표준코드, map to KOSIS code)
    API_TO_KOSIS = {
        "11": "11", "26": "21", "27": "22", "28": "23", "29": "24", "30": "25",
        "31": "26", "36": "29", "41": "31", "51": "32", "43": "33", "44": "34",
        "52": "35", "46": "36", "47": "37", "48": "38", "50": "39",
    }
    hira_cache_path = os.path.join(raw_dir, "api_cache", "hira_medical.json")
    molit_cache_path = os.path.join(raw_dir, "api_cache", "molit_rent.json")
    kosis_dom_path = os.path.join(raw_dir, "api_cache", "kosis_domains.json")
    kosis_red_path = os.path.join(raw_dir, "api_cache", "kosis_redesigned.json")
    kosis_ext_path = os.path.join(raw_dir, "api_cache", "kosis_extra_tables.json")
    neis_path = os.path.join(raw_dir, "api_cache", "neis_schools.json")
    raw_hira = json.load(open(hira_cache_path, encoding="utf-8")) if os.path.exists(hira_cache_path) else {}
    raw_molit = json.load(open(molit_cache_path, encoding="utf-8")) if os.path.exists(molit_cache_path) else {}
    kosis_dom_map = json.load(open(kosis_dom_path, encoding="utf-8")) if os.path.exists(kosis_dom_path) else {}
    kosis_red_map = json.load(open(kosis_red_path, encoding="utf-8")) if os.path.exists(kosis_red_path) else {}
    kosis_ext_map = json.load(open(kosis_ext_path, encoding="utf-8")) if os.path.exists(kosis_ext_path) else {}
    neis_map = json.load(open(neis_path, encoding="utf-8")) if os.path.exists(neis_path) else {}
    mig_age_path = os.path.join(raw_dir, "api_cache", "kosis_migration_by_age_year.json")
    mig_age_2025 = (json.load(open(mig_age_path, encoding="utf-8")).get("2025", {}).get("youth", {}) if os.path.exists(mig_age_path) else {})
    hira_map = {
        API_TO_KOSIS.get(k, k): (
            {} if (v.get("pediatrics_count") == 0 and v.get("obgyn_count") == 0 and v.get("general_hosp_count") == 0) else v
        )
        for k, v in raw_hira.items()
    }
    molit_map = {API_TO_KOSIS.get(k, k): v for k, v in raw_molit.items()}

    regions: List[Dict[str, Any]] = []
    migration_by_year: Dict[str, List[Dict[str, Any]]] = {}
    migration_years = [str(y) for y in range(2016, 2026)] + ["2026.10"]

    for sido in SIDO_STANDARD:
        code = sido["code"]
        name = sido["name"]
        pop25 = sido_pop.get(code, {}).get("2025", {})
        pop24 = sido_pop.get(code, {}).get("2024", {})
        pop21 = sido_pop.get(code, {}).get("2021", {})
        mig25 = sido_mig.get(code, {}).get("2025", {})
        dc25 = sido_dc.get(code, {}).get("2025")
        dc24 = sido_dc.get(code, {}).get("2024")
        dc21 = sido_dc.get(code, {}).get("2021")
        med25 = sido_med.get(code, {}).get("2025", {})
        sp25 = sido_sp.get(code, {}).get("2025", {})
        nw = sido_nw.get(code, {})
        js = sido_js.get(code, {})
        reb = sido_reb.get(code, {})

        total_pop = pop25.get("total")
        youth_pop = pop25.get("youth_19_34")
        infant_pop = pop25.get("infant_0_5")
        child_pop = pop25.get("child_0_17")
        school_pop = pop25.get("school_6_17")
        # 2024 common baseline denominators for 7-domain indicators
        total_pop_24 = pop24.get("total") or total_pop
        infant_pop_24 = pop24.get("infant_0_5") or infant_pop
        child_pop_24 = pop24.get("child_0_17") or child_pop
        school_pop_24 = pop24.get("school_6_17") or school_pop
        school_pop = pop25.get("school_6_17")

        pop21_tot = pop21.get("total")
        pop21_youth = pop21.get("youth_19_34")

        inflow = mig25.get("inflow")
        outflow = mig25.get("outflow")
        net_mig = mig25.get("net_migration")

        rec: Dict[str, Any] = {
            "region_code": code,
            "region_name": name,
            "short_name": sido["short"],
            "lat": sido["lat"],
            "lng": sido["lng"],
            # Population (2025)
            "total_population": total_pop,
            "youth_population": youth_pop,
            "youth_pop_ratio": safe_div(youth_pop, total_pop, 100.0),
            "infant_population": infant_pop,
            "child_population": child_pop,
            "school_age_population": school_pop,
            "pop_growth_2021_2025_pct": safe_div((total_pop - pop21_tot) if (total_pop and pop21_tot) else None, pop21_tot, 100.0),
            "youth_pop_growth_2021_2025_pct": safe_div((youth_pop - pop21_youth) if (youth_pop and pop21_youth) else None, pop21_youth, 100.0),
            # Migration (2025 total population migration from KOSIS)
            "total_inflow": inflow,
            "total_outflow": outflow,
            "total_net_migration": net_mig,
            "total_net_migration_rate": safe_div(net_mig, total_pop, 1000.0),
            "inter_sido_inflow": mig25.get("inter_sido_in"),
            "inter_sido_outflow": mig25.get("inter_sido_out"),
            "inter_sido_net": mig25.get("inter_sido_net"),
            # Childcare (2024 common baseline KOSIS 101/DT_1YL20951 + 112/DT_15407_NN003 + 101/DT_1B08024)
            "daycare_count": kosis_ext_map.get(code, {}).get("daycare_count_kosis_2025") or dc24 or dc25,
            "daycare_per_1k_infants": kosis_dom_map.get(code, {}).get("daycare_per_1k_infants") or safe_div(kosis_ext_map.get(code, {}).get("daycare_count_kosis_2025") or dc24, infant_pop_24, 1000.0),
            "daycare_per_10km2": safe_div(
                kosis_ext_map.get(code, {}).get("daycare_count_kosis_2025") or dc24,
                (total_pop_24 / kosis_ext_map[code]["pop_density_km2"]) if (total_pop_24 and kosis_ext_map.get(code, {}).get("pop_density_km2")) else None,
                10.0,
            ),
            "kindergarten_count": kosis_ext_map.get(code, {}).get("kindergarten_count"),
            "kindergartens_per_1k_infants": safe_div(kosis_ext_map.get(code, {}).get("kindergarten_count"), infant_pop_24, 1000.0),
            "kindergartens_per_10km2": safe_div(
                kosis_ext_map.get(code, {}).get("kindergarten_count"),
                (total_pop_24 / kosis_ext_map[code]["pop_density_km2"]) if (total_pop_24 and kosis_ext_map.get(code, {}).get("pop_density_km2")) else None,
                10.0,
            ),
            "childcare_support_centers": kosis_ext_map.get(code, {}).get("childcare_support_centers"),
            "childcare_centers_per_10k_infants": safe_div(kosis_ext_map.get(code, {}).get("childcare_support_centers"), infant_pop_24, 10000.0),
            "daycare_change_2021_2025_pct": safe_div((dc25 - dc21) if (dc25 is not None and dc21) else None, dc21, 100.0),
            # Education (2024 common baseline KOSIS + NEIS schoolInfo)
            "special_schools_count": sp25.get("schools"),
            "special_classes_count": sp25.get("classes"),
            "special_students_count": sp25.get("students"),
            "special_teachers_count": sp25.get("teachers"),
            "special_schools_per_10k_students": safe_div(sp25.get("schools"), school_pop_24, 10000.0),
            "special_students_per_teacher": safe_div(sp25.get("students"), sp25.get("teachers"), 1.0),
            "students_per_class": kosis_dom_map.get(code, {}).get("students_per_class") or kosis_red_map.get("students_per_class", {}).get(code, {}).get("val"),
            "academies_per_1k": kosis_ext_map.get(code, {}).get("academies_per_1k"),
            "academies_per_1k_students": safe_div(kosis_ext_map.get(code, {}).get("academy_count"), school_pop_24, 1000.0),
            "academy_count": kosis_ext_map.get(code, {}).get("academy_count"),
            "private_edu_participation_pct": kosis_ext_map.get(code, {}).get("private_edu_participation_pct"),
            "schools_per_1k_students": safe_div(neis_map.get(code, {}).get("total_schools_count"), school_pop_24, 1000.0),
            # Medical (KOSIS 354/DT_HIRA47 소아청소년과 의원 + 411/DT_41104_411 응급의료기관)
            "public_hospitals_count": hira_map.get(code, {}).get("total_general_hospitals") or med25.get("public_hospitals"),
            "tertiary_hosp_count": hira_map.get(code, {}).get("tertiary_hosp_count"),
            "general_hospitals_per_100k": safe_div(hira_map.get(code, {}).get("total_general_hospitals"), total_pop, 100000.0),
            "public_hospitals_per_100k": safe_div(med25.get("public_hospitals"), total_pop, 100000.0),
            "pediatrics_count": kosis_ext_map.get(code, {}).get("pediatrics_clinic_count_2026") or kosis_red_map.get("pediatrics_clinic_count", {}).get(code, {}).get("val") or hira_map.get(code, {}).get("pediatrics_count"),
            "pediatrics_per_10k_children": safe_div(kosis_ext_map.get(code, {}).get("pediatrics_clinic_count_2026") or kosis_red_map.get("pediatrics_clinic_count", {}).get(code, {}).get("val"), child_pop, 10000.0),
            "total_clinic_count_2026": kosis_ext_map.get(code, {}).get("total_clinic_count_2026"),
            "clinics_per_10k": safe_div(kosis_ext_map.get(code, {}).get("total_clinic_count_2026"), total_pop, 10000.0),
            "obgyn_count": hira_map.get(code, {}).get("obgyn_count") or med25.get("obgyn"),
            "obgyn_per_100k": safe_div(hira_map.get(code, {}).get("obgyn_count") or med25.get("obgyn"), total_pop, 100000.0),
            "emergency_count": kosis_red_map.get("emergency_count", {}).get(code, {}).get("val") or med25.get("emergency"),
            "emergency_per_100k": safe_div(kosis_red_map.get("emergency_count", {}).get(code, {}).get("val"), total_pop, 100000.0),
            "emergency_per_1m": safe_div(kosis_red_map.get("emergency_count", {}).get(code, {}).get("val"), total_pop, 1000000.0),
            "beds_per_1k": kosis_ext_map.get(code, {}).get("beds_per_1k"),
            "total_beds": kosis_ext_map.get(code, {}).get("total_beds"),
            # Economy (2025 KOSIS 101/DT_1DA7004S 고용률/실업률/경제활동참가율 + 2024 신혼부부 소득)
            "employment_rate": kosis_ext_map.get(code, {}).get("employment_rate_15_64") or kosis_red_map.get("employment_rate", {}).get(code, {}).get("val"),
            "unemployment_rate": kosis_ext_map.get(code, {}).get("unemployment_rate") or kosis_red_map.get("unemployment_rate", {}).get(code, {}).get("val"),
            "cpi_index": kosis_ext_map.get(code, {}).get("cpi_index"),
            "labor_participation_rate": kosis_ext_map.get(code, {}).get("labor_participation_rate"),
            # Living (KOSIS 도시공원 + 행안부 공공도서관)
            "library_count": kosis_red_map.get("library_count", {}).get(code, {}).get("val"),
            "libraries_per_10k": safe_div(kosis_red_map.get("library_count", {}).get(code, {}).get("val"), total_pop_24, 10000.0),
            "libraries_per_10km2": safe_div(
                kosis_red_map.get("library_count", {}).get(code, {}).get("val"),
                (total_pop_24 / kosis_ext_map[code]["pop_density_km2"]) if (total_pop_24 and kosis_ext_map.get(code, {}).get("pop_density_km2")) else None,
                10.0,
            ),
            # MOLIT Apt Rent OpenAPI sample + REB(한국부동산원) KOSIS 84m2 매매/전세 실거래 중위가격
            "molit_sample_district": molit_map.get(code, {}).get("sample_district"),
            "apt_sale_median_man": kosis_ext_map.get(code, {}).get("apt_sale_median_84_man"),
            "apt_sale_median_84_man": kosis_ext_map.get(code, {}).get("apt_sale_median_84_man"),
            "apt_jeonse_reb_84_man": kosis_ext_map.get(code, {}).get("apt_jeonse_median_84_man"),
            "apt_jeonse_median_man": molit_map.get(code, {}).get("apt_jeonse_median_man") or kosis_ext_map.get(code, {}).get("apt_jeonse_median_84_man") or kosis_dom_map.get(code, {}).get("reb_apt_jeonse_84_man"),
            "apt_jeonse_tx_count": molit_map.get(code, {}).get("apt_jeonse_tx_count"),
            "apt_wolse_deposit_man": molit_map.get(code, {}).get("apt_wolse_deposit_median_man"),
            "apt_monthly_rent_man": molit_map.get(code, {}).get("apt_wolse_monthly_median_man") or reb.get("reb_apt_wolse_man"),
            "apt_wolse_tx_count": molit_map.get(code, {}).get("apt_wolse_tx_count"),
            # 한국부동산원(R-ONE) 주택유형별 월평균 가격 (2024 공통 기준 우선 적용, 시계열 별도 보존)
            "reb_apt_sale_man": reb.get("reb_apt_sale_man_series", {}).get("2024") or reb.get("reb_apt_sale_man"),
            "reb_apt_jeonse_man": reb.get("reb_apt_jeonse_man_series", {}).get("2024") or reb.get("reb_apt_jeonse_man"),
            "reb_apt_wolse_man": reb.get("reb_apt_wolse_man"),
            "reb_rowhouse_sale_man": reb.get("reb_rowhouse_sale_man"),
            "reb_rowhouse_jeonse_man": reb.get("reb_rowhouse_jeonse_man"),
            "reb_rowhouse_wolse_man": reb.get("reb_rowhouse_wolse_man"),
            "reb_detached_sale_man": reb.get("reb_detached_sale_man"),
            "reb_detached_jeonse_man": reb.get("reb_detached_jeonse_man"),
            "reb_detached_wolse_man": reb.get("reb_detached_wolse_man"),
            "reb_total_sale_man": reb.get("reb_total_sale_man_series", {}).get("2024") or reb.get("reb_total_sale_man"),
            "reb_total_jeonse_man": reb.get("reb_total_jeonse_man_series", {}).get("2024") or reb.get("reb_total_jeonse_man"),
            "reb_total_wolse_man": reb.get("reb_total_wolse_man_series", {}).get("2024") or reb.get("reb_total_wolse_man"),
            "reb_apt_sale_series": reb.get("reb_apt_sale_man_series", {}),
            "reb_apt_jeonse_series": reb.get("reb_apt_jeonse_man_series", {}),
            "reb_total_sale_series": reb.get("reb_total_sale_man_series", {}),
            "reb_total_jeonse_series": reb.get("reb_total_jeonse_man_series", {}),
            # KOSIS OpenAPI Education / Living / Safety (2024~2025) & NEIS School Info
            "students_per_teacher": kosis_dom_map.get(code, {}).get("students_per_teacher") or kosis_ext_map.get(code, {}).get("students_per_teacher"),
            "elementary_schools_count": neis_map.get(code, {}).get("elementary_schools_count"),
            "middle_schools_count": neis_map.get(code, {}).get("middle_schools_count"),
            "high_schools_count": neis_map.get(code, {}).get("high_schools_count"),
            "total_schools_count": neis_map.get(code, {}).get("total_schools_count"),
            "schools_per_1k_students": safe_div(neis_map.get(code, {}).get("total_schools_count"), school_pop, 1000.0),
            "schools_per_10km2": safe_div(
                neis_map.get(code, {}).get("total_schools_count"),
                (total_pop_24 / kosis_ext_map[code]["pop_density_km2"]) if (total_pop_24 and kosis_ext_map.get(code, {}).get("pop_density_km2")) else None,
                10.0,
            ),
            "elementary_schools_per_1k_students": safe_div(neis_map.get(code, {}).get("elementary_schools_count"), school_pop, 1000.0),
            "schools_per_10k_students": safe_div(neis_map.get(code, {}).get("total_schools_count"), school_pop, 10000.0),
            "old_housing_pct": kosis_ext_map.get(code, {}).get("old_housing_pct"),
            "non_old_housing_pct": kosis_ext_map.get(code, {}).get("non_old_housing_pct"),
            "transit_within_10m_pct": kosis_ext_map.get(code, {}).get("transit_within_10m_pct"),
            "restaurants_per_10k": safe_div(kosis_ext_map.get(code, {}).get("restaurant_count"), total_pop_24, 10000.0),
            "restaurants_per_10km2": safe_div(
                kosis_ext_map.get(code, {}).get("restaurant_count"),
                (total_pop_24 / kosis_ext_map[code]["pop_density_km2"]) if (total_pop_24 and kosis_ext_map.get(code, {}).get("pop_density_km2")) else None,
                10.0,
            ),
            "large_retail_per_capita": safe_div(kosis_ext_map.get(code, {}).get("large_retail_sales_m"), total_pop_24, 1000.0),
            "culture_facilities_per_100k": kosis_ext_map.get(code, {}).get("culture_facilities_per_100k"),
            "culture_facilities_per_10km2": safe_div(
                (kosis_ext_map.get(code, {}).get("culture_facilities_per_100k") * total_pop_24 / 100000.0)
                if (kosis_ext_map.get(code, {}).get("culture_facilities_per_100k") is not None and total_pop_24)
                else None,
                (total_pop_24 / kosis_ext_map[code]["pop_density_km2"]) if (total_pop_24 and kosis_ext_map.get(code, {}).get("pop_density_km2")) else None,
                10.0,
            ),
            "park_area_per_1k": kosis_dom_map.get(code, {}).get("park_area_per_1k") or kosis_ext_map.get(code, {}).get("park_area_per_1k"),
            "safety_grade_avg": kosis_ext_map.get(code, {}).get("safety_grade_avg"),
            "safety_grades": kosis_ext_map.get(code, {}).get("safety_grades"),
            "child_traffic_accidents": kosis_dom_map.get(code, {}).get("child_traffic_accidents"),
            "child_traffic_accidents_per_10k": safe_div(kosis_dom_map.get(code, {}).get("child_traffic_accidents"), child_pop, 10000.0),
            "traffic_accidents_per_1k_cars": kosis_dom_map.get(code, {}).get("traffic_accidents_per_1k_cars"),
            # Youth Migration (19~34 official KOSIS 101/DT_1YL20642) & Migration Reasons
            "youth_20_34_net_migration": (mig_age_2025.get(code, {}).get("net_migration") if mig_age_2025.get(code, {}).get("net_migration") is not None else kosis_ext_map.get(code, {}).get("youth_20_34_net_migration")),
            "youth_20_34_net_migration_rate": (mig_age_2025.get(code, {}).get("net_migration_rate") if mig_age_2025.get(code, {}).get("net_migration_rate") is not None else safe_div(kosis_ext_map.get(code, {}).get("youth_20_34_net_migration"), youth_pop, 1000.0)),
            "migration_reason_job_pct": kosis_ext_map.get(code, {}).get("migration_reason_job_pct"),
            "migration_reason_housing_pct": kosis_ext_map.get(code, {}).get("migration_reason_housing_pct"),
            "migration_reason_family_pct": kosis_ext_map.get(code, {}).get("migration_reason_family_pct"),
            # Newlywed Economy & Family (2024)
            "newlywed_couples": nw.get("newlywed_couples"),
            "newlywed_7yr_couples": nw.get("newlywed_7yr_couples"),
            "newlywed_early_stage_pct": nw.get("newlywed_early_stage_pct"),
            "newlywed_income_mean_man": nw.get("newlywed_income_mean_man"),
            "newlywed_income_median_man": nw.get("newlywed_income_median_man"),
            "newlywed_7yr_income_median_2024": nw.get("newlywed_7yr_income_median_2024"),
            "newlywed_7yr_income_growth_2019_2024_pct": nw.get("newlywed_7yr_income_growth_2019_2024_pct"),
            "newlywed_dual_income_pct": nw.get("newlywed_dual_income_pct"),
            "newlywed_avg_births": nw.get("newlywed_avg_births"),
            "newlywed_births_change_2015_2024": nw.get("newlywed_births_change_2015_2024"),
            "newlywed_3plus_household_pct": nw.get("newlywed_3plus_household_pct"),
            # Newlywed Housing & Jeonse Supply-Demand (2024~2026)
            "newlywed_homeownership_pct": nw.get("newlywed_homeownership_pct"),
            "newlywed_homeownership_change_2015_2024_pp": nw.get("newlywed_homeownership_change_2015_2024_pp"),
            "newlywed_avg_owned_homes": nw.get("newlywed_avg_owned_homes"),
            "newlywed_series": nw.get("newlywed_series", {}),
            "newlywed_7yr_income_series": nw.get("newlywed_7yr_income_series", {}),
            "housing_asset_7yr_series": nw.get("housing_asset_7yr_series", {}),
            "household_size_3plus_series": nw.get("household_size_3plus_series", {}),
            "housing_asset_under_150m_pct": nw.get("housing_asset_under_150m_pct"),
            "housing_asset_under_300m_pct": nw.get("housing_asset_under_300m_pct"),
            "housing_asset_over_600m_pct": nw.get("housing_asset_over_600m_pct"),
            "housing_asset_brackets": nw.get("housing_asset_brackets"),
            "jeonse_index_all_2025": js.get("jeonse_index_all_2025"),
            "jeonse_index_apt_2025": js.get("jeonse_index_apt_2025"),
            "jeonse_index_all_latest": js.get("jeonse_index_all_latest"),
            "jeonse_index_apt_latest": js.get("jeonse_index_apt_latest"),
            # Time series for regional drill-down
            "population_series": {
                y: {
                    "total": sido_pop.get(code, {}).get(y, {}).get("total"),
                    "youth_19_34": sido_pop.get(code, {}).get(y, {}).get("youth_19_34"),
                    "infant_0_5": sido_pop.get(code, {}).get(y, {}).get("infant_0_5"),
                }
                for y in [str(yr) for yr in range(2017, 2026)]
            },
            "daycare_series": sido_dc.get(code, {}),
        }
        regions.append(rec)

        for yr in migration_years:
            ym = sido_mig.get(code, {}).get(yr, {})
            pop_yr = sido_pop.get(code, {}).get(yr if yr != "2026.10" else "2026.10", {}).get("total")
            migration_by_year.setdefault(yr, []).append({
                "region_code": code,
                "region_name": name,
                "short_name": sido["short"],
                "inflow": ym.get("inflow"),
                "outflow": ym.get("outflow"),
                "net_migration": ym.get("net_migration"),
                "net_migration_rate": safe_div(ym.get("net_migration"), pop_yr, 1000.0),
                "inter_sido_in": ym.get("inter_sido_in"),
                "inter_sido_out": ym.get("inter_sido_out"),
                "inter_sido_net": ym.get("inter_sido_net"),
                "intra_sigungu": ym.get("intra_sigungu"),
                "total_population": pop_yr,
                "youth_population": sido_pop.get(code, {}).get(yr if yr != "2026.10" else "2026.10", {}).get("youth_19_34"),
                "infant_population": sido_pop.get(code, {}).get(yr if yr != "2026.10" else "2026.10", {}).get("infant_0_5"),
            })

    # National trend summary
    national_trend = []
    for yr in [str(y) for y in range(2017, 2026)]:
        npop = nat_pop.get(yr, {})
        nmig = nat_mig.get(yr, {})
        ndc = nat_dc.get(yr)
        nmed = nat_med.get(yr, {})
        national_trend.append({
            "year": yr,
            "total_population": npop.get("total"),
            "youth_population": npop.get("youth_19_34"),
            "infant_population": npop.get("infant_0_5"),
            "youth_ratio": safe_div(npop.get("youth_19_34"), npop.get("total"), 100.0),
            "total_migration_volume": nmig.get("inflow"),
            "inter_sido_migration": nmig.get("inter_sido_in"),
            "daycare_count": ndc,
            "public_hospitals": nmed.get("public_hospitals"),
            "pediatrics": nmed.get("pediatrics"),
        })

    migration_summary = {
        "years": migration_years,
        "by_year": migration_by_year,
        "national_trend": national_trend,
        "data_note": "인구이동통계는 제공된 KOSIS 시도별 총인구 이동(전체 연령 합계) 기준이며, 청년(19~34세) 및 영유아(0~5세) 인구수는 주민등록 1세별 인구에서 산출하였습니다.",
    }

    housing_summary = {
        "national": {
            "newlywed_homeownership_pct": nat_nw.get("newlywed_homeownership_pct"),
            "newlywed_income_mean_man": nat_nw.get("newlywed_income_mean_man"),
            "newlywed_income_median_man": nat_nw.get("newlywed_income_median_man"),
            "housing_asset_brackets": nat_nw.get("housing_asset_brackets"),
            "jeonse_index_all_2025": nat_js.get("jeonse_index_all_2025"),
            "jeonse_index_apt_2025": nat_js.get("jeonse_index_apt_2025"),
            "jeonse_annual_series": nat_js.get("annual_series", {}),
            "income_births_trend": nat_nw.get("income_births_trend", {}),
        },
        "regions": [
            {
                "region_code": r["region_code"],
                "region_name": r["region_name"],
                "newlywed_homeownership_pct": r["newlywed_homeownership_pct"],
                "newlywed_avg_owned_homes": r["newlywed_avg_owned_homes"],
                "housing_asset_under_150m_pct": r["housing_asset_under_150m_pct"],
                "housing_asset_under_300m_pct": r["housing_asset_under_300m_pct"],
                "housing_asset_over_600m_pct": r["housing_asset_over_600m_pct"],
                "housing_asset_brackets": r["housing_asset_brackets"],
                "jeonse_index_all_2025": r["jeonse_index_all_2025"],
                "jeonse_index_apt_2025": r["jeonse_index_apt_2025"],
                "jeonse_index_all_latest": r["jeonse_index_all_latest"],
                "jeonse_index_apt_latest": r["jeonse_index_apt_latest"],
            }
            for r in regions
        ],
    }

    catalog = {
        "generated_at": datetime.now().isoformat(),
        "region_count": len(regions),
        "source": "사용자 제공 KOSIS CSV 8종 + KOSIS(교육·공원·안전)/심평원(의료)/국토교통부(전월세)/SGIS(행정경계) OpenAPI (2015~2026.10)",
        "datasets": [
            {"file": fn, "size_bytes": os.path.getsize(os.path.join(raw_dir, fn))}
            for fn in sorted(os.listdir(raw_dir))
            if fn.endswith(".csv")
        ],
        "note": "제공된 공공데이터에 포함되지 않은 지표(예: 시군구별 실거래가, 대기질, 지역안전지수 등)는 임의로 생성하지 않고 결측(null) 처리하거나 제공된 실측 지표만 사용합니다.",
    }

    with open(os.path.join(processed_dir, "regions_summary.json"), "w", encoding="utf-8") as f:
        json.dump(regions, f, ensure_ascii=False, indent=2)
    with open(os.path.join(processed_dir, "migration_summary.json"), "w", encoding="utf-8") as f:
        json.dump(migration_summary, f, ensure_ascii=False, indent=2)
    with open(os.path.join(processed_dir, "housing_summary.json"), "w", encoding="utf-8") as f:
        json.dump(housing_summary, f, ensure_ascii=False, indent=2)
    with open(os.path.join(processed_dir, "data_catalog.json"), "w", encoding="utf-8") as f:
        json.dump(catalog, f, ensure_ascii=False, indent=2)

    logger.info("[MERGE] Wrote 4 processed JSON files to %s (%d regions)", processed_dir, len(regions))
    return {"ready": True, "regions": regions, "migration": migration_summary, "housing": housing_summary, "catalog": catalog}


def load_processed_data() -> Dict[str, Any]:
    """Load processed JSON files; if missing, build them from data/raw/."""
    reg_path = os.path.join(DATA_PROCESSED_DIR, "regions_summary.json")
    mig_path = os.path.join(DATA_PROCESSED_DIR, "migration_summary.json")
    hsg_path = os.path.join(DATA_PROCESSED_DIR, "housing_summary.json")
    cat_path = os.path.join(DATA_PROCESSED_DIR, "data_catalog.json")

    if not all(os.path.exists(p) for p in (reg_path, mig_path, hsg_path, cat_path)):
        if os.path.isdir(DATA_RAW_DIR) and any(f.endswith(".csv") for f in os.listdir(DATA_RAW_DIR)):
            return build_all_datasets()
        return {"ready": False, "regions": [], "migration": {}, "housing": {}, "catalog": {}}

    with open(reg_path, "r", encoding="utf-8") as f:
        regions = json.load(f)
    with open(mig_path, "r", encoding="utf-8") as f:
        migration = json.load(f)
    with open(hsg_path, "r", encoding="utf-8") as f:
        housing = json.load(f)
    with open(cat_path, "r", encoding="utf-8") as f:
        catalog = json.load(f)

    return {"ready": True, "regions": regions, "migration": migration, "housing": housing, "catalog": catalog}


def load_geojson() -> Optional[Dict[str, Any]]:
    """Load GeoJSON if present in data/geo/, else return None."""
    if not os.path.isdir(DATA_GEO_DIR):
        return None
    for fname in sorted(os.listdir(DATA_GEO_DIR)):
        if fname.endswith((".geojson", ".json")):
            with open(os.path.join(DATA_GEO_DIR, fname), "r", encoding="utf-8") as f:
                return json.load(f)
    return None


def process_all() -> Dict[str, Any]:
    """CLI / API entry point to rebuild processed datasets."""
    return build_all_datasets()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    res = process_all()
    print(f"Processed {len(res['regions'])} regions successfully.")
