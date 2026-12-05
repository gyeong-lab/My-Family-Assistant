"""Fetch live public data from HIRA, MOLIT, and SGIS OpenAPIs using keys in .env."""
from __future__ import annotations

import json
import logging
import math
import os
import statistics
import urllib.parse
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Dict, List, Optional, Tuple

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

logger = logging.getLogger(__name__)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
ENV_PATH = os.path.join(BASE_DIR, ".env")
CACHE_DIR = os.path.join(BASE_DIR, "data", "raw", "api_cache")
GEOJSON_OUT = os.path.join(BASE_DIR, "data", "processed", "sido_boundaries.geojson")

# 17개 시도별 HIRA sidoCd 및 대표 시군구 LAWD_CD (국토부 아파트 전월세 실거래 표본)
SIDO_API_MAP: List[Dict[str, str]] = [
    {"code": "11", "name": "서울특별시", "hira": "110000", "lawd": "11680", "lawd_name": "강남구"},
    {"code": "26", "name": "부산광역시", "hira": "210000", "lawd": "26350", "lawd_name": "해운대구"},
    {"code": "27", "name": "대구광역시", "hira": "230000", "lawd": "27260", "lawd_name": "수성구"},
    {"code": "28", "name": "인천광역시", "hira": "220000", "lawd": "28185", "lawd_name": "연수구"},
    {"code": "29", "name": "광주광역시", "hira": "240000", "lawd": "29200", "lawd_name": "광산구"},
    {"code": "30", "name": "대전광역시", "hira": "250000", "lawd": "30200", "lawd_name": "유성구"},
    {"code": "31", "name": "울산광역시", "hira": "260000", "lawd": "31140", "lawd_name": "남구"},
    {"code": "36", "name": "세종특별자치시", "hira": "410000", "lawd": "36110", "lawd_name": "세종시"},
    {"code": "41", "name": "경기도", "hira": "310000", "lawd": "41135", "lawd_name": "성남시 분당구"},
    {"code": "51", "name": "강원특별자치도", "hira": "320000", "lawd": "51110", "lawd_name": "춘천시"},
    {"code": "43", "name": "충청북도", "hira": "330000", "lawd": "43111", "lawd_name": "청주시 상당구"},
    {"code": "44", "name": "충청남도", "hira": "340000", "lawd": "44131", "lawd_name": "천안시 동남구"},
    {"code": "52", "name": "전북특별자치도", "hira": "350000", "lawd": "52111", "lawd_name": "전주시 완산구"},
    {"code": "46", "name": "전라남도", "hira": "360000", "lawd": "46110", "lawd_name": "목포시"},
    {"code": "47", "name": "경상북도", "hira": "370000", "lawd": "47111", "lawd_name": "포항시 남구"},
    {"code": "48", "name": "경상남도", "hira": "380000", "lawd": "48121", "lawd_name": "창원시 의창구"},
    {"code": "50", "name": "제주특별자치도", "hira": "390000", "lawd": "50110", "lawd_name": "제주시"},
]

# SGIS adm_cd (2-digit) is already KOSIS standard code (11, 21, 22, 23, 24, 25, 26, 29, 31..39)
SGIS_TO_STD_CODE = {}


def load_env(path: str = ENV_PATH) -> Dict[str, str]:
    env: Dict[str, str] = {}
    for k in ("KOSIS_API_KEY", "HIRA_HOSPITAL_API_KEY", "MOLIT_APT_RENT_API_KEY", "SGIS_CONSUMER_KEY", "SGIS_CONSUMER_SECRET", "GEMINI_API_KEY", "GEMINI_MODEL", "DISPLAY_MODEL_NAME", "NEIS_API_KEY"):
        v = os.environ.get(k, "").strip()
        if v:
            env[k] = v
    if not os.path.exists(path):
        return env
    with open(path, "r", encoding="utf-8") as f:
        for line in f:
            s = line.strip()
            if s and not s.startswith("#") and "=" in s:
                k, v = s.split("=", 1)
                val = v.strip()
                if val and not val.startswith("여기에_"):
                    env[k.strip()] = val
    return env


def _decode_key(key: str) -> str:
    return urllib.parse.unquote(key) if "%" in key else key


def _utmk_to_wgs84(x: float, y: float) -> List[float]:
    """Convert Korea 2000 UTM-K (EPSG:5179) [x, y] to WGS84 [lon, lat]."""
    a = 6378137.0
    f = 1.0 / 298.257222101
    e2 = 2 * f - f * f
    ep2 = e2 / (1.0 - e2)
    k0 = 0.9996
    lat0 = math.radians(38.0)
    lon0 = math.radians(127.5)
    x0, y0 = 1000000.0, 2000000.0

    m0 = a * (
        (1 - e2 / 4 - 3 * e2**2 / 64 - 5 * e2**3 / 256) * lat0
        - (3 * e2 / 8 + 3 * e2**2 / 32 + 45 * e2**3 / 1024) * math.sin(2 * lat0)
        + (15 * e2**2 / 256 + 45 * e2**3 / 1024) * math.sin(4 * lat0)
        - (35 * e2**3 / 3072) * math.sin(6 * lat0)
    )
    m = m0 + (y - y0) / k0
    mu = m / (a * (1 - e2 / 4 - 3 * e2**2 / 64 - 5 * e2**3 / 256))
    e1 = (1 - math.sqrt(1 - e2)) / (1 + math.sqrt(1 - e2))

    phi1 = (
        mu
        + (3 * e1 / 2 - 27 * e1**3 / 32) * math.sin(2 * mu)
        + (21 * e1**2 / 16 - 55 * e1**4 / 32) * math.sin(4 * mu)
        + (151 * e1**3 / 96) * math.sin(6 * mu)
        + (1097 * e1**4 / 512) * math.sin(8 * mu)
    )
    sin_p = math.sin(phi1)
    cos_p = math.cos(phi1)
    tan_p = math.tan(phi1)

    n1 = a / math.sqrt(1 - e2 * sin_p**2)
    t1 = tan_p**2
    c1 = ep2 * cos_p**2
    r1 = a * (1 - e2) / ((1 - e2 * sin_p**2) ** 1.5)
    d = (x - x0) / (n1 * k0)

    lat = phi1 - (n1 * tan_p / r1) * (
        d**2 / 2
        - (5 + 3 * t1 + 10 * c1 - 4 * c1**2 - 9 * ep2) * d**4 / 24
        + (61 + 90 * t1 + 298 * c1 + 45 * t1**2 - 252 * ep2 - 3 * c1**2) * d**6 / 720
    )
    lon = lon0 + (
        d
        - (1 + 2 * t1 + c1) * d**3 / 6
        + (5 - 2 * c1 + 28 * t1 - 3 * c1**2 + 8 * ep2 + 24 * t1**2) * d**5 / 120
    ) / cos_p

    return [round(math.degrees(lon), 6), round(math.degrees(lat), 6)]


def _transform_coords(coords: Any, step: int = 3) -> Any:
    if isinstance(coords, list) and coords and isinstance(coords[0], (int, float)):
        return _utmk_to_wgs84(float(coords[0]), float(coords[1]))
    if isinstance(coords, list) and coords and isinstance(coords[0], list) and coords[0] and isinstance(coords[0][0], (int, float)):
        # Ring of points: thin slightly to keep GeoJSON fast in Leaflet while preserving shape
        thinned = coords[::step]
        if thinned[-1] != coords[-1]:
            thinned.append(coords[-1])
        return [_utmk_to_wgs84(float(p[0]), float(p[1])) for p in thinned]
    return [_transform_coords(c, step=step) for c in coords]


def _build_session() -> requests.Session:
    s = requests.Session()
    retry = Retry(total=2, backoff_factor=0.4, status_forcelist=[429, 500, 502, 503, 504])
    adapter = HTTPAdapter(max_retries=retry, pool_connections=16, pool_maxsize=16)
    s.mount("https://", adapter)
    s.mount("http://", adapter)
    return s


def fetch_hira_medical(api_key: str) -> Dict[str, Dict[str, Any]]:
    """Fetch 17-sido counts of pediatrics, obgyn, and general hospitals from HIRA."""
    url = "https://apis.data.go.kr/B551182/hospInfoServicev2/getHospBasisList"
    key = _decode_key(api_key)
    session = _build_session()
    queries = [
        ("pediatrics_count", {"dgsbjtCd": "11"}),
        ("obgyn_count", {"dgsbjtCd": "10"}),
        ("general_hosp_count", {"clCd": "11"}),
        ("tertiary_hosp_count", {"clCd": "01"}),
    ]

    def _fetch_one(s: Dict[str, str]) -> Tuple[str, Dict[str, Any]]:
        rec: Dict[str, Any] = {}
        for field, extra in queries:
            params = {
                "serviceKey": key,
                "sidoCd": s["hira"],
                "numOfRows": 1,
                "pageNo": 1,
                "_type": "json",
                **extra,
            }
            try:
                r = session.get(url, params=params, timeout=8)
                if r.status_code == 200:
                    total = r.json().get("response", {}).get("body", {}).get("totalCount")
                    rec[field] = int(total) if total is not None else None
                else:
                    rec[field] = None
            except Exception as exc:
                logger.warning("[HIRA] %s %s failed: %s", s["name"], field, exc)
                rec[field] = None
        gen = rec.get("general_hosp_count") or 0
        ter = rec.get("tertiary_hosp_count") or 0
        if rec.get("general_hosp_count") is not None or rec.get("tertiary_hosp_count") is not None:
            rec["total_general_hospitals"] = gen + ter
        return s["code"], rec

    out: Dict[str, Dict[str, Any]] = {}
    with ThreadPoolExecutor(max_workers=6) as ex:
        for code, rec in ex.map(_fetch_one, SIDO_API_MAP):
            out[code] = rec
    return out


def fetch_molit_rent(api_key: str, deal_ymd: str = "202501") -> Dict[str, Dict[str, Any]]:
    """Fetch sample apartment jeonse/wolse transactions per sido representative sigungu."""
    url = "https://apis.data.go.kr/1613000/RTMSDataSvcAptRent/getRTMSDataSvcAptRent"
    key = _decode_key(api_key)
    session = _build_session()

    def _fetch_one(s: Dict[str, str]) -> Tuple[str, Dict[str, Any]]:
        params = {
            "serviceKey": key,
            "LAWD_CD": s["lawd"],
            "DEAL_YMD": deal_ymd,
            "numOfRows": 200,
            "pageNo": 1,
        }
        jeonse_deps: List[float] = []
        wolse_deps: List[float] = []
        wolse_mons: List[float] = []
        try:
            r = session.get(url, params=params, timeout=10)
            if r.status_code == 200:
                root = ET.fromstring(r.text)
                for item in root.findall(".//item"):
                    dep_txt = (item.findtext("deposit") or "").replace(",", "").strip()
                    mon_txt = (item.findtext("monthlyRent") or "").replace(",", "").strip()
                    if not dep_txt:
                        continue
                    dep = float(dep_txt)
                    mon = float(mon_txt) if mon_txt else 0.0
                    if mon == 0:
                        jeonse_deps.append(dep)
                    else:
                        wolse_deps.append(dep)
                        wolse_mons.append(mon)
        except Exception as exc:
            logger.warning("[MOLIT] %s (%s) failed: %s", s["name"], s["lawd_name"], exc)

        return s["code"], {
            "sample_district": f"{s['name']} {s['lawd_name']} ({deal_ymd})",
            "apt_jeonse_median_man": round(statistics.median(jeonse_deps), 0) if jeonse_deps else None,
            "apt_jeonse_tx_count": len(jeonse_deps),
            "apt_wolse_deposit_median_man": round(statistics.median(wolse_deps), 0) if wolse_deps else None,
            "apt_wolse_monthly_median_man": round(statistics.median(wolse_mons), 0) if wolse_mons else None,
            "apt_wolse_tx_count": len(wolse_mons),
        }

    out: Dict[str, Dict[str, Any]] = {}
    with ThreadPoolExecutor(max_workers=6) as ex:
        for code, rec in ex.map(_fetch_one, SIDO_API_MAP):
            out[code] = rec
    return out


def fetch_sgis_geojson(consumer_key: str, consumer_secret: str) -> Optional[Dict[str, Any]]:
    """Fetch 17-sido administrative boundaries from SGIS and convert UTM-K to WGS84."""
    auth_r = requests.get(
        "https://sgisapi.kostat.go.kr/OpenAPI3/auth/authentication.json",
        params={"consumer_key": consumer_key, "consumer_secret": consumer_secret},
        timeout=12,
    )
    if auth_r.status_code != 200:
        return None
    token = auth_r.json().get("result", {}).get("accessToken")
    if not token:
        return None

    geo_r = requests.get(
        "https://sgisapi.kostat.go.kr/OpenAPI3/boundary/hadmarea.geojson",
        params={"accessToken": token, "year": "2024", "low_search": "1"},
        timeout=25,
    )
    if geo_r.status_code != 200:
        return None
    raw_gj = geo_r.json()
    features = []
    for feat in raw_gj.get("features", []):
        props = feat.get("properties", {})
        adm_cd = str(props.get("adm_cd", "")).strip()
        std_code = SGIS_TO_STD_CODE.get(adm_cd, adm_cd)
        geom = feat.get("geometry", {})
        new_coords = _transform_coords(geom.get("coordinates", []), step=4)
        features.append({
            "type": "Feature",
            "properties": {
                "region_code": std_code,
                "adm_cd": adm_cd,
                "adm_nm": props.get("adm_nm", ""),
            },
            "geometry": {
                "type": geom.get("type"),
                "coordinates": new_coords,
            },
        })
    return {"type": "FeatureCollection", "features": features}


# KOSIS C1_NM -> 2-digit KOSIS sido code
KOSIS_NAME_TO_CODE = {
    "서울특별시": "11", "부산광역시": "21", "대구광역시": "22", "인천광역시": "23",
    "광주광역시": "24", "대전광역시": "25", "울산광역시": "26", "세종특별자치시": "29",
    "경기도": "31", "강원특별자치도": "32", "강원도": "32", "충청북도": "33",
    "충청남도": "34", "전북특별자치도": "35", "전라북도": "35", "전라남도": "36",
    "경상북도": "37", "경상남도": "38", "제주특별자치도": "39", "제주도": "39",
    "서울": "11", "부산": "21", "대구": "22", "인천": "23",
    "광주": "24", "대전": "25", "울산": "26", "세종": "29",
    "경기": "31", "강원": "32", "충북": "33", "충남": "34",
    "전북": "35", "전남": "36", "경북": "37", "경남": "38", "제주": "39",
}


def fetch_kosis_domain_indicators(api_key: str) -> Dict[str, Dict[str, Any]]:
    """Fetch 17-sido education (DT_1YL21171), living (DT_1YL21281), and safety (DT_1YL202107, DT_1YL21051) from KOSIS."""
    session = _build_session()
    url = "https://kosis.kr/openapi/Param/statisticsParameterData.do"
    specs = [
        ("DT_1YL21171", "students_per_teacher", lambda itm: "교원1인당 학생수" in itm),
        ("DT_1YL21281", "park_area_per_1k", lambda itm: "도시공원조성면적" in itm and "인구천명당" in itm),
        ("DT_1YL202107", "child_traffic_accidents", lambda itm: itm.strip() == "사고건수"),
        ("DT_1YL21051", "traffic_accidents_per_1k_cars", lambda itm: "자동차 천대당" in itm),
    ]
    out: Dict[str, Dict[str, Any]] = {}
    for tbl_id, field, itm_pred in specs:
        try:
            r = session.get(
                url,
                params={
                    "method": "getList",
                    "apiKey": api_key,
                    "itmId": "ALL",
                    "objL1": "ALL",
                    "objL2": "",
                    "objL3": "",
                    "format": "json",
                    "jsonVD": "Y",
                    "prdSe": "Y",
                    "startPrdDe": "2024",
                    "endPrdDe": "2024",
                    "orgId": "101",
                    "tblId": tbl_id,
                },
                timeout=15,
            )
            rows = r.json() if r.status_code == 200 else []
            if not isinstance(rows, list):
                continue
            # Prefer latest period (2025 if available, else 2024) per sido
            best: Dict[str, Tuple[str, float]] = {}
            for row in rows:
                c1 = (row.get("C1_NM") or "").strip()
                code = KOSIS_NAME_TO_CODE.get(c1)
                if not code:
                    continue
                itm = row.get("ITM_NM") or ""
                if not itm_pred(itm):
                    continue
                prd = str(row.get("PRD_DE") or "")
                try:
                    val = float(str(row.get("DT")).replace(",", ""))
                except Exception:
                    continue
                if code not in best or prd > best[code][0]:
                    best[code] = (prd, val)
            for code, (prd, val) in best.items():
                out.setdefault(code, {})[field] = val
                out[code][f"{field}_year"] = prd
        except Exception as exc:
            logger.warning("[KOSIS] %s failed: %s", tbl_id, exc)
    return out


def fetch_kosis_10_tables(api_key: str) -> Dict[str, Dict[str, Any]]:
    """Fetch 10 requested KOSIS OpenAPI tables across 17 sidos:
    DT_1B26001_A04, DT_1B26B23, DT_KAB_11672_S16, DT_KAB_11672_S26,
    DT_15407_NN003, DT_HIRA47, DT_1YL21171, DT_1DA7004S, DT_1YL21281, DT_1YL20341.
    """
    session = _build_session()
    url = "https://kosis.kr/openapi/Param/statisticsParameterData.do"
    out: Dict[str, Dict[str, Any]] = {}

    def _query(org: str, tbl: str, prd_se: str, start: str, end: str, objs: Dict[str, str]) -> List[Dict[str, Any]]:
        params = {
            "method": "getList",
            "apiKey": api_key,
            "itmId": "ALL",
            "format": "json",
            "jsonVD": "Y",
            "prdSe": prd_se,
            "startPrdDe": start,
            "endPrdDe": end,
            "orgId": org,
            "tblId": tbl,
        }
        params.update(objs)
        try:
            r = session.get(url, params=params, timeout=20)
            data = r.json() if r.status_code == 200 else []
            return data if isinstance(data, list) else []
        except Exception as exc:
            logger.warning("[KOSIS-10] %s/%s failed: %s", org, tbl, exc)
            return []

    def _f(val: Any) -> Optional[float]:
        try:
            return float(str(val).replace(",", ""))
        except Exception:
            return None

    # 1. DT_1B26001_A04: 시도/성/연령(5세)별 이동자수 (20~34세 청년층 순이동, 2025)
    youth_ages = {"20 - 24세", "25 - 29세", "30 - 34세"}
    for row in _query("101", "DT_1B26001_A04", "Y", "2025", "2025", {"objL1": "ALL", "objL2": "ALL", "objL3": "ALL"}):
        if (row.get("C2_NM") or "").strip() != "계":
            continue
        if (row.get("C3_NM") or "").strip() not in youth_ages:
            continue
        code = KOSIS_NAME_TO_CODE.get((row.get("C1_NM") or "").strip())
        if not code:
            continue
        val = _f(row.get("DT"))
        if val is None:
            continue
        itm = (row.get("ITM_NM") or "").strip()
        rec = out.setdefault(code, {})
        if itm == "순이동":
            rec["youth_20_34_net_migration"] = (rec.get("youth_20_34_net_migration") or 0.0) + val
        elif itm == "총전입":
            rec["youth_20_34_inflow"] = (rec.get("youth_20_34_inflow") or 0.0) + val
        elif itm == "총전출":
            rec["youth_20_34_outflow"] = (rec.get("youth_20_34_outflow") or 0.0) + val

    # 2. DT_1B26B23: 시도/전입사유별 이동건수 (2025)
    reason_map = {
        "계": "migration_reason_total",
        "직업": "migration_reason_job",
        "주택": "migration_reason_housing",
        "가족": "migration_reason_family",
        "교육": "migration_reason_edu",
        "주거환경": "migration_reason_living",
    }
    for row in _query("101", "DT_1B26B23", "Y", "2025", "2025", {"objL1": "ALL", "objL2": "ALL"}):
        if (row.get("ITM_NM") or "").strip() != "총전입(건)":
            continue
        code = KOSIS_NAME_TO_CODE.get((row.get("C1_NM") or "").strip())
        c2 = (row.get("C2_NM") or "").strip()
        if not code or c2 not in reason_map:
            continue
        val = _f(row.get("DT"))
        if val is not None:
            out.setdefault(code, {})[reason_map[c2]] = val
    for code, rec in out.items():
        tot = rec.get("migration_reason_total")
        if tot and tot > 0:
            for k in ("job", "housing", "family", "edu", "living"):
                v = rec.get(f"migration_reason_{k}")
                if v is not None:
                    rec[f"migration_reason_{k}_pct"] = round(v / tot * 100.0, 2)

    # 3 & 4. DT_KAB_11672_S16 (매매), DT_KAB_11672_S26 (전세) 아파트 실거래 중위가격 (만원/㎡ -> 84㎡ 환산)
    for tbl, prefix in [("DT_KAB_11672_S16", "apt_sale_median"), ("DT_KAB_11672_S26", "apt_jeonse_median")]:
        best: Dict[str, Tuple[str, float]] = {}
        for row in _query("408", tbl, "M", "202607", "202610", {"objL1": "ALL", "objL2": ""}):
            code = KOSIS_NAME_TO_CODE.get((row.get("C1_NM") or "").strip())
            val = _f(row.get("DT"))
            prd = str(row.get("PRD_DE") or "")
            if code and val is not None and (code not in best or prd > best[code][0]):
                best[code] = (prd, val)
        for code, (prd, val) in best.items():
            rec = out.setdefault(code, {})
            rec[f"{prefix}_per_m2"] = round(val, 2)
            rec[f"{prefix}_84_man"] = round(val * 84.0, 1)
            rec[f"{prefix}_period"] = prd

    # 5. DT_15407_NN003: 어린이집 현황(시·도) (2024)
    for row in _query("112", "DT_15407_NN003", "Y", "2024", "2024", {"objL1": "ALL", "objL2": ""}):
        code = KOSIS_NAME_TO_CODE.get((row.get("C1_NM") or "").strip())
        val = _f(row.get("DT"))
        if code and val is not None:
            out.setdefault(code, {})["daycare_count_kosis_2025"] = int(val)

    # 6. DT_HIRA47: 시도별 표시과목별 의원 현황 (2024.4Q)
    best_hira: Dict[Tuple[str, str], Tuple[str, float]] = {}
    for row in _query("354", "DT_HIRA47", "Q", "202404", "202404", {"objL1": "ALL", "objL2": "ALL"}):
        code = KOSIS_NAME_TO_CODE.get((row.get("C2_NM") or "").strip())
        subj = (row.get("C1_NM") or "").strip()
        val = _f(row.get("DT"))
        prd = str(row.get("PRD_DE") or "")
        if not code or subj not in ("계", "소아청소년과") or val is None:
            continue
        key_pair = (code, subj)
        if key_pair not in best_hira or prd > best_hira[key_pair][0]:
            best_hira[key_pair] = (prd, val)
    for (code, subj), (prd, val) in best_hira.items():
        rec = out.setdefault(code, {})
        if subj == "소아청소년과":
            rec["pediatrics_clinic_count_2026"] = int(val)
        elif subj == "계":
            rec["total_clinic_count_2026"] = int(val)
        rec["clinics_period"] = prd

    # 7 & 9. DT_1YL21171 (교원1인당 학생수), DT_1YL21281 (인구천명당 도시공원조성면적)
    for tbl, field, itm_kw in [
        ("DT_1YL21171", "students_per_teacher", "교원1인당 학생수"),
        ("DT_1YL21281", "park_area_per_1k", "인구천명당 도시공원조성면적"),
    ]:
        best_y: Dict[str, Tuple[str, float]] = {}
        for row in _query("101", tbl, "Y", "2024", "2024", {"objL1": "ALL", "objL2": ""}):
            code = KOSIS_NAME_TO_CODE.get((row.get("C1_NM") or "").strip())
            itm = row.get("ITM_NM") or ""
            val = _f(row.get("DT"))
            prd = str(row.get("PRD_DE") or "")
            if code and itm_kw in itm and val is not None and (code not in best_y or prd > best_y[code][0]):
                best_y[code] = (prd, val)
        for code, (prd, val) in best_y.items():
            out.setdefault(code, {})[field] = round(val, 2)
            out[code][f"{field}_year"] = prd

    # 8. DT_1DA7004S: 시도별 경제활동인구 (2025)
    emp_map = {
        "15-64세 고용률": "employment_rate_15_64",
        "고용률": "employment_rate_15plus",
        "실업률": "unemployment_rate",
        "경제활동참가율": "labor_participation_rate",
    }
    for row in _query("101", "DT_1DA7004S", "Y", "2024", "2024", {"objL1": "ALL", "objL2": ""}):
        code = KOSIS_NAME_TO_CODE.get((row.get("C1_NM") or "").strip())
        itm = (row.get("ITM_NM") or "").strip()
        val = _f(row.get("DT"))
        if code and itm in emp_map and val is not None:
            out.setdefault(code, {})[emp_map[itm]] = round(val, 2)

    # 10. DT_1YL20341: 지역안전등급현황 (6개 분야 평균 등급, 2024)
    safety_grades: Dict[str, Dict[str, float]] = {}
    for row in _query("101", "DT_1YL20341", "Y", "2023", "2024", {"objL1": "ALL", "objL2": "ALL"}):
        code = KOSIS_NAME_TO_CODE.get((row.get("C1_NM") or "").strip())
        c2 = (row.get("C2_NM") or "").strip()
        val = _f(row.get("DT"))
        prd = str(row.get("PRD_DE") or "")
        if not code or not c2 or val is None:
            continue
        # Prefer 2024 over 2023
        if prd == "2024" or c2 not in safety_grades.get(code, {}):
            safety_grades.setdefault(code, {})[c2] = val
    for code, grades in safety_grades.items():
        if grades:
            rec = out.setdefault(code, {})
            rec["safety_grades"] = grades
            rec["safety_grade_avg"] = round(sum(grades.values()) / len(grades), 2)

    # 11. DT_1YL20971: 인구 천명당 의료기관병상수 (2024)
    for row in _query("101", "DT_1YL20971", "Y", "2024", "2024", {"objL1": "ALL", "objL2": ""}):
        code = KOSIS_NAME_TO_CODE.get((row.get("C1_NM") or "").strip())
        itm = row.get("ITM_NM") or ""
        val = _f(row.get("DT"))
        if not code or val is None:
            continue
        rec = out.setdefault(code, {})
        if "인구 천명당" in itm:
            rec["beds_per_1k"] = round(val, 2)
        elif "총병상수" in itm:
            rec["total_beds"] = int(val)

    # 12. DT_1YL202004: 노후주택비율 (30년 이상 노후주택 비율 -> 비노후 신축·준신축 비율, 2024)
    for row in _query("101", "DT_1YL202004", "Y", "2024", "2024", {"objL1": "ALL", "objL2": ""}):
        code = KOSIS_NAME_TO_CODE.get((row.get("C1_NM") or "").strip())
        itm = row.get("ITM_NM") or ""
        val = _f(row.get("DT"))
        if code and "노후주택비율" in itm and val is not None:
            rec = out.setdefault(code, {})
            rec["old_housing_pct"] = round(val, 2)
            rec["non_old_housing_pct"] = round(100.0 - val, 2)

    # 13. DT_MLTM_5721: 시도별 대중교통 접근시간 (10분 이내 접근 비율 = 역세권·대중교통 접근성, 2024)
    for row in _query("116", "DT_MLTM_5721", "Y", "2024", "2024", {"objL1": "ALL", "objL2": ""}):
        code = KOSIS_NAME_TO_CODE.get((row.get("C1_NM") or "").strip())
        itm = (row.get("ITM_NM") or "").strip()
        val = _f(row.get("DT"))
        if code and itm in ("5분미만", "5분~10분") and val is not None:
            rec = out.setdefault(code, {})
            rec["transit_within_10m_pct"] = round((rec.get("transit_within_10m_pct") or 0.0) + val, 2)

    # 14. DT_3KB9020: 음식점업 사업체 수 (2024)
    for row in _query("101", "DT_3KB9020", "Y", "2024", "2024", {"objL1": "ALL", "objL2": "ALL", "objL3": ""}):
        code = KOSIS_NAME_TO_CODE.get((row.get("C1_NM") or "").strip())
        c2 = (row.get("C2_NM") or "").strip()
        itm = (row.get("ITM_NM") or "").strip()
        val = _f(row.get("DT"))
        if code and c2 == "음식점업" and itm == "사업체수" and val is not None:
            out.setdefault(code, {})["restaurant_count"] = int(val)

    # 15. DT_1K41005: 시도별 대형소매점(백화점·대형마트) 판매액 (2024.12, 백만원)
    for row in _query("101", "DT_1K41005", "M", "202412", "202412", {"objL1": "ALL", "objL2": ""}):
        code = KOSIS_NAME_TO_CODE.get((row.get("C1_NM") or "").strip())
        itm = (row.get("ITM_NM") or "").strip()
        val = _f(row.get("DT"))
        if code and "대형소매점" in itm and val is not None:
            out.setdefault(code, {})["large_retail_sales_m"] = round(val, 1)

    # 16. DT_1YL20931: 인구 십만명당 문화기반시설수 (2024)
    for row in _query("101", "DT_1YL20931", "Y", "2024", "2024", {"objL1": "ALL", "objL2": ""}):
        code = KOSIS_NAME_TO_CODE.get((row.get("C1_NM") or "").strip())
        itm = (row.get("ITM_NM") or "").strip()
        val = _f(row.get("DT"))
        if code and "인구십만명당" in itm and val is not None:
            out.setdefault(code, {})["culture_facilities_per_100k"] = round(val, 2)

    # 17. DT_1YL21191: 인구 천명당 사설학원수 (2024)
    for row in _query("101", "DT_1YL21191", "Y", "2024", "2024", {"objL1": "ALL", "objL2": ""}):
        code = KOSIS_NAME_TO_CODE.get((row.get("C1_NM") or "").strip())
        itm = row.get("ITM_NM") or ""
        val = _f(row.get("DT"))
        if not code or val is None:
            continue
        rec = out.setdefault(code, {})
        if "천명당" in itm:
            rec["academies_per_1k"] = round(val, 2)
        elif "사설학원수" in itm:
            rec["academy_count"] = int(val)

    # 18. DT_1YL21201: 유치원 수 (2024)
    best_kg: Dict[str, Tuple[str, int]] = {}
    for row in _query("101", "DT_1YL21201", "Y", "2024", "2024", {"objL1": "ALL", "objL2": ""}):
        code = KOSIS_NAME_TO_CODE.get((row.get("C1_NM") or "").strip())
        val = _f(row.get("DT"))
        prd = str(row.get("PRD_DE") or "")
        if code and val is not None and (code not in best_kg or prd > best_kg[code][0]):
            best_kg[code] = (prd, int(val))
    for code, (prd, val) in best_kg.items():
        out.setdefault(code, {})["kindergarten_count"] = val
        out[code]["kindergarten_year"] = prd

    # 19. DT_15407_NN010: 육아종합지원센터 (시도+시군구 합계, 2024)
    cc_map = {**KOSIS_NAME_TO_CODE, "경기 남부": "31", "경기 북부": "31"}
    for row in _query("112", "DT_15407_NN010", "Y", "2024", "2024", {"objL1": "ALL", "objL2": ""}):
        c1 = (row.get("C1_NM") or "").strip()
        code = cc_map.get(c1)
        val = _f(row.get("DT"))
        if code and val is not None:
            rec = out.setdefault(code, {})
            rec["childcare_support_centers"] = int((rec.get("childcare_support_centers") or 0) + val)

    # 20. DT_1PE107: 학교급 및 시도별 사교육 참여율 (2024, 평균)
    for row in _query("101", "DT_1PE107", "Y", "2024", "2024", {"objL1": "ALL", "objL2": ""}):
        code = KOSIS_NAME_TO_CODE.get((row.get("C1_NM") or "").strip())
        itm = (row.get("ITM_NM") or "").replace(" ", "")
        val = _f(row.get("DT"))
        if code and itm == "평균" and val is not None:
            out.setdefault(code, {})["private_edu_participation_pct"] = round(val, 2)

    # 21. DT_1B08024: 인구밀도 (명/㎢, 2024 -> 시도별 면적 및 학교/어린이집 밀집도 산출)
    for row in _query("101", "DT_1B08024", "Y", "2024", "2024", {"objL1": "ALL", "objL2": ""}):
        code = KOSIS_NAME_TO_CODE.get((row.get("C1_NM") or "").strip())
        val = _f(row.get("DT"))
        if code and val is not None:
            out.setdefault(code, {})["pop_density_km2"] = round(val, 2)

    # 22. DT_1J22003: 시도별 소비자물가지수 총지수 (2020=100, 2024)
    for row in _query("101", "DT_1J22003", "Y", "2024", "2024", {"objL1": "ALL", "objL2": ""}):
        code = KOSIS_NAME_TO_CODE.get((row.get("C1_NM") or "").strip())
        val = _f(row.get("DT"))
        if code and val is not None:
            out.setdefault(code, {})["cpi_index"] = round(val, 2)

    return out


def fetch_kosis_migration_multiyear(api_key: str) -> Dict[str, Dict[str, Dict[str, Dict[str, float]]]]:
    """Fetch 2016~2025 migration by sido, year, and age group (youth 20-34, infant 0-4) from 101/DT_1B26001_A04."""
    session = _build_session()
    url = "https://kosis.kr/openapi/Param/statisticsParameterData.do"
    out: Dict[str, Dict[str, Dict[str, Dict[str, float]]]] = {}
    youth_ages = {"20 - 24세", "25 - 29세", "30 - 34세"}
    infant_ages = {"0 - 4세"}
    chunks = [("2016", "2017"), ("2018", "2019"), ("2020", "2021"), ("2022", "2023"), ("2024", "2025")]

    for s_yr, e_yr in chunks:
        try:
            r = session.get(
                url,
                params={
                    "method": "getList",
                    "apiKey": api_key,
                    "itmId": "ALL",
                    "objL1": "ALL",
                    "objL2": "ALL",
                    "objL3": "ALL",
                    "format": "json",
                    "jsonVD": "Y",
                    "prdSe": "Y",
                    "startPrdDe": s_yr,
                    "endPrdDe": e_yr,
                    "orgId": "101",
                    "tblId": "DT_1B26001_A04",
                },
                timeout=25,
            )
            rows = r.json() if r.status_code == 200 else []
            if not isinstance(rows, list):
                continue
            for row in rows:
                if (row.get("C2_NM") or "").strip() != "계":
                    continue
                age_nm = (row.get("C3_NM") or "").strip()
                grp = "youth" if age_nm in youth_ages else ("infant" if age_nm in infant_ages else None)
                if not grp:
                    continue
                code = KOSIS_NAME_TO_CODE.get((row.get("C1_NM") or "").strip())
                yr = str(row.get("PRD_DE") or "").strip()
                itm = (row.get("ITM_NM") or "").strip()
                if not code or not yr:
                    continue
                try:
                    val = float(str(row.get("DT")).replace(",", ""))
                except Exception:
                    continue
                rec = out.setdefault(yr, {}).setdefault(grp, {}).setdefault(code, {"inflow": 0.0, "outflow": 0.0, "net_migration": 0.0})
                if itm == "총전입":
                    rec["inflow"] += val
                elif itm == "총전출":
                    rec["outflow"] += val
                elif itm == "순이동":
                    rec["net_migration"] += val
        except Exception as exc:
            logger.warning("[KOSIS-MIG] chunk %s-%s failed: %s", s_yr, e_yr, exc)

    # Override youth (19~34) net_migration and official mid-year denominator from 101/DT_1YL20642
    try:
        r_yl = session.get(
            url,
            params={
                "method": "getList",
                "apiKey": api_key,
                "itmId": "ALL",
                "objL1": "ALL",
                "objL2": "ALL",
                "format": "json",
                "jsonVD": "Y",
                "prdSe": "Y",
                "startPrdDe": "2016",
                "endPrdDe": "2025",
                "orgId": "101",
                "tblId": "DT_1YL20642",
            },
            timeout=30,
        )
        yl_rows = r_yl.json() if r_yl.status_code == 200 else []
        if isinstance(yl_rows, list):
            for row in yl_rows:
                code = KOSIS_NAME_TO_CODE.get((row.get("C1_NM") or "").strip())
                yr = str(row.get("PRD_DE") or "").strip()
                c2 = (row.get("C2_NM") or "").strip()
                if not code or not yr:
                    continue
                try:
                    val = float(str(row.get("DT")).replace(",", ""))
                except Exception:
                    continue
                rec = out.setdefault(yr, {}).setdefault("youth", {}).setdefault(code, {"inflow": 0.0, "outflow": 0.0, "net_migration": 0.0})
                if c2 == "청년순이동(19~34세)":
                    rec["net_migration"] = val
                elif c2 == "청년연앙인구(19~34세)":
                    rec["mid_pop"] = val
                elif c2 == "청년순이동률(19~34세)":
                    rec["official_rate_pct"] = val
            # Compute precise per-1,000 rate using official 19~34 mid-year pop (or official_rate_pct * 10)
            for yr, grp_map in out.items():
                for code, rec in grp_map.get("youth", {}).items():
                    mp = rec.get("mid_pop")
                    if mp and mp > 0:
                        rec["net_migration_rate"] = round(rec["net_migration"] / mp * 1000.0, 2)
                    elif rec.get("official_rate_pct") is not None:
                        rec["net_migration_rate"] = round(rec["official_rate_pct"] * 10.0, 2)
    except Exception as exc:
        logger.warning("[KOSIS-MIG] DT_1YL20642 failed: %s", exc)

    return out


# 17개 시도교육청 코드 -> KOSIS 시도코드
NEIS_SIDO_CODES: List[Tuple[str, str, str]] = [
    ("11", "B10", "서울특별시"), ("21", "C10", "부산광역시"), ("22", "D10", "대구광역시"),
    ("23", "E10", "인천광역시"), ("24", "F10", "광주광역시"), ("25", "G10", "대전광역시"),
    ("26", "H10", "울산광역시"), ("29", "I10", "세종특별자치시"), ("31", "J10", "경기도"),
    ("32", "K10", "강원특별자치도"), ("33", "M10", "충청북도"), ("34", "N10", "충청남도"),
    ("35", "P10", "전북특별자치도"), ("36", "Q10", "전라남도"), ("37", "R10", "경상북도"),
    ("38", "S10", "경상남도"), ("39", "T10", "제주특별자치도"),
]


def fetch_neis_schools(api_key: str) -> Dict[str, Dict[str, Any]]:
    """Fetch 17-sido elementary, middle, and high school counts from NEIS schoolInfo API."""
    url = "https://open.neis.go.kr/hub/schoolInfo"
    session = _build_session()
    kinds = [
        ("elementary_schools_count", "초등학교"),
        ("middle_schools_count", "중학교"),
        ("high_schools_count", "고등학교"),
    ]

    def _fetch_one(item: Tuple[str, str, str]) -> Tuple[str, Dict[str, Any]]:
        kosis_code, atpt, name = item
        rec: Dict[str, Any] = {}
        for field, kind_nm in kinds:
            try:
                r = session.get(
                    url,
                    params={
                        "KEY": api_key,
                        "Type": "json",
                        "pIndex": 1,
                        "pSize": 1,
                        "ATPT_OFCDC_SC_CODE": atpt,
                        "SCHUL_KND_SC_NM": kind_nm,
                    },
                    timeout=10,
                )
                head = r.json().get("schoolInfo", [{}])[0].get("head", []) if r.status_code == 200 else []
                cnt = head[0].get("list_total_count") if head else None
                rec[field] = int(cnt) if cnt is not None else None
            except Exception as exc:
                logger.warning("[NEIS] %s %s failed: %s", name, kind_nm, exc)
                rec[field] = None
        vals = [rec.get(k) for k, _ in kinds if rec.get(k) is not None]
        rec["total_schools_count"] = sum(vals) if vals else None
        return kosis_code, rec

    out: Dict[str, Dict[str, Any]] = {}
    with ThreadPoolExecutor(max_workers=6) as ex:
        for code, rec in ex.map(_fetch_one, NEIS_SIDO_CODES):
            out[code] = rec
    return out


def run_all() -> Dict[str, Any]:
    os.makedirs(CACHE_DIR, exist_ok=True)
    env = load_env()
    summary: Dict[str, Any] = {}

    if env.get("HIRA_HOSPITAL_API_KEY"):
        hira = fetch_hira_medical(env["HIRA_HOSPITAL_API_KEY"])
        with open(os.path.join(CACHE_DIR, "hira_medical.json"), "w", encoding="utf-8") as f:
            json.dump(hira, f, ensure_ascii=False, indent=2)
        summary["hira_regions"] = len(hira)
        logger.info("[API] Saved HIRA medical data for %d sidos", len(hira))

    if env.get("MOLIT_APT_RENT_API_KEY"):
        molit = fetch_molit_rent(env["MOLIT_APT_RENT_API_KEY"], deal_ymd="202501")
        with open(os.path.join(CACHE_DIR, "molit_rent.json"), "w", encoding="utf-8") as f:
            json.dump(molit, f, ensure_ascii=False, indent=2)
        summary["molit_regions"] = len(molit)
        logger.info("[API] Saved MOLIT apt rent data for %d sidos", len(molit))

    if env.get("SGIS_CONSUMER_KEY") and env.get("SGIS_CONSUMER_SECRET"):
        gj = fetch_sgis_geojson(env["SGIS_CONSUMER_KEY"], env["SGIS_CONSUMER_SECRET"])
        if gj and gj.get("features"):
            os.makedirs(os.path.dirname(GEOJSON_OUT), exist_ok=True)
            with open(GEOJSON_OUT, "w", encoding="utf-8") as f:
                json.dump(gj, f, ensure_ascii=False)
            summary["sgis_features"] = len(gj["features"])
            logger.info("[API] Saved SGIS WGS84 GeoJSON (%d features)", len(gj["features"]))

    if env.get("KOSIS_API_KEY"):
        kosis_dom = fetch_kosis_domain_indicators(env["KOSIS_API_KEY"])
        with open(os.path.join(CACHE_DIR, "kosis_domains.json"), "w", encoding="utf-8") as f:
            json.dump(kosis_dom, f, ensure_ascii=False, indent=2)
        summary["kosis_domain_regions"] = len(kosis_dom)
        logger.info("[API] Saved KOSIS education/living/safety data for %d sidos", len(kosis_dom))

        kosis_10 = fetch_kosis_10_tables(env["KOSIS_API_KEY"])
        with open(os.path.join(CACHE_DIR, "kosis_extra_tables.json"), "w", encoding="utf-8") as f:
            json.dump(kosis_10, f, ensure_ascii=False, indent=2)
        summary["kosis_extra_regions"] = len(kosis_10)
        logger.info("[API] Saved KOSIS 10 extra tables for %d sidos", len(kosis_10))

        kosis_mig = fetch_kosis_migration_multiyear(env["KOSIS_API_KEY"])
        with open(os.path.join(CACHE_DIR, "kosis_migration_by_age_year.json"), "w", encoding="utf-8") as f:
            json.dump(kosis_mig, f, ensure_ascii=False, indent=2)
        summary["kosis_mig_years"] = len(kosis_mig)
        logger.info("[API] Saved KOSIS multi-year age migration (%d years)", len(kosis_mig))

    if env.get("NEIS_API_KEY"):
        neis = fetch_neis_schools(env["NEIS_API_KEY"])
        with open(os.path.join(CACHE_DIR, "neis_schools.json"), "w", encoding="utf-8") as f:
            json.dump(neis, f, ensure_ascii=False, indent=2)
        summary["neis_regions"] = len(neis)
        logger.info("[API] Saved NEIS school counts for %d sidos", len(neis))

    return summary


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    res = run_all()
    print("API fetch summary:", res)
