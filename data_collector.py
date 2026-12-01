"""
data_collector.py
공식 공공데이터 수집 모듈 (My Family Assistant)
로그인/API Key 없이 공식 기관에서 직접 제공하는 CSV, Excel, GeoJSON, PDF 원자료를 다운로드하여 data/raw 및 data/geo에 저장합니다.
"""
import os
import logging
import requests
from pathlib import Path

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger("data_collector")

BASE_DIR = Path(__file__).resolve().parent
RAW_DIR = BASE_DIR / "data" / "raw"
GEO_DIR = BASE_DIR / "data" / "geo"
RAW_DIR.mkdir(parents=True, exist_ok=True)
GEO_DIR.mkdir(parents=True, exist_ok=True)

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
    )
}


def download_file(url: str, dest: Path, method: str = "GET", data: dict = None,
                  headers: dict = None, session: requests.Session = None,
                  min_bytes: int = 1000, force: bool = False) -> bool:
    if dest.exists() and dest.stat().st_size >= min_bytes and not force:
        logger.info(f"[COLLECT] 이미 존재함 (건너뜀): {dest.name} ({dest.stat().st_size:,} bytes)")
        return True

    s = session or requests.Session()
    req_headers = dict(HEADERS)
    if headers:
        req_headers.update(headers)

    try:
        if method.upper() == "POST":
            r = s.post(url, data=data, headers=req_headers, timeout=60)
        else:
            r = s.get(url, headers=req_headers, timeout=60)
        if r.status_code == 200 and len(r.content) >= min_bytes:
            dest.write_bytes(r.content)
            logger.info(f"[COLLECT] 다운로드 완료: {dest.name} ({len(r.content):,} bytes)")
            return True
        else:
            logger.warning(f"[COLLECT] 다운로드 실패 또는 크기 미달: {dest.name} (status={r.status_code}, size={len(r.content)})")
            return False
    except Exception as e:
        logger.error(f"[ERROR] 다운로드 오류 ({dest.name}): {e}")
        return False


def collect_geojson():
    logger.info("[SOURCE] 행정구역 공간정보(GeoJSON): southkorea/southkorea-maps (통계청 KOSTAT 기반)")
    base_url = "https://raw.githubusercontent.com/southkorea/southkorea-maps/master/kostat/2018/json"
    files = {
        "skorea-provinces-2018-geo.json": f"{base_url}/skorea-provinces-2018-geo.json",
        "skorea-municipalities-2018-geo.json": f"{base_url}/skorea-municipalities-2018-geo.json",
    }
    for fname, url in files.items():
        download_file(url, GEO_DIR / fname, min_bytes=10000)


def collect_mois_population():
    logger.info("[SOURCE] 주민등록인구현황: 행정안전부 주민등록 인구통계 (https://jumin.mois.go.kr)")
    s = requests.Session()
    s.headers.update(HEADERS)
    s.get("https://jumin.mois.go.kr/ageStatMonth.do", timeout=15)

    for year in [2021, 2022, 2023, 2024, 2025]:
        dest = RAW_DIR / f"mois_pop_{year}12_age1.csv"
        payload = {
            "sltOrgType": "1",
            "sltOrgLvl1": "A",
            "sltOrgLvl2": "",
            "gender": "gender",
            "sum": "sum",
            "sltUndefType": "",
            "searchYearStart": str(year),
            "searchMonthStart": "12",
            "searchYearEnd": str(year),
            "searchMonthEnd": "12",
            "sltOrderType": "1",
            "sltOrderValue": "ASC",
            "sltArgTypes": "1",
            "sltArgTypeA": "0",
            "sltArgTypeB": "100",
            "category": "month",
            "state": "3",
        }
        download_file(
            "https://jumin.mois.go.kr/downloadCsvAge.do?searchYearMonth=month&xlsStats=3",
            dest,
            method="POST",
            data=payload,
            session=s,
            min_bytes=50000,
        )


def collect_kdi_official_releases():
    logger.info("[SOURCE] KDI 경제정보센터 정부 공식 보도자료 및 통계표 (https://eiec.kdi.re.kr)")
    s = requests.Session()
    s.headers.update(HEADERS)

    kdi_files = [
        ("kdi_2025_migration.xlsx", "https://eiec.kdi.re.kr/policy/callDownload.do?num=276443&filenum=2"),
        ("kdi_2025_employment.pdf", "https://eiec.kdi.re.kr/policy/callDownload.do?num=275886&filenum=1"),
        ("kdi_2024_income.pdf", "https://eiec.kdi.re.kr/policy/callDownload.do?num=275164&filenum=1"),
        ("kdi_2025_education.pdf", "https://eiec.kdi.re.kr/policy/callDownload.do?num=270346&filenum=1"),
        ("kdi_2025_safety.pdf", "https://eiec.kdi.re.kr/policy/callDownload.do?num=275834&filenum=1"),
    ]
    for fname, url in kdi_files:
        download_file(url, RAW_DIR / fname, session=s, min_bytes=10000)


def collect_kicece_childcare():
    logger.info("[SOURCE] 보육통계: 한국영유아보육·교육진흥원 2025년 12월말 기준 보육통계 Raw Data (https://www.kicece.or.kr)")
    url = (
        "https://www.kicece.or.kr/upload/board/"
        "812451774932644958_%EB%B6%99%EC%9E%84%204.%202025%EB%85%84%2012%EC%9B%94%EB%A7%90%20%EA%B8%B0%EC%A4%80%20%EB%B3%B4%EC%9C%A1%ED%86%B5%EA%B3%84%20Raw%20Data(%EC%88%98%EC%A0%95).xlsx"
    )
    download_file(url, RAW_DIR / "kicece_202512_childcare_raw.xlsx", min_bytes=10000)


def collect_molit_real_estate():
    logger.info("[SOURCE] 주택 실거래가: 국토교통부 실거래가 공개시스템 (https://rt.molit.go.kr)")
    s = requests.Session()
    s.headers.update(HEADERS)
    s.get("https://rt.molit.go.kr/pt/xls/xls.do?mobileAt=", timeout=15)

    # 2025년 4분기 (10, 11, 12월 - 월별 1건씩 요청해야 대용량 제한 없이 다운로드됨)
    months = [
        ("202510", "2025-10-01", "2025-10-31"),
        ("202511", "2025-11-01", "2025-11-30"),
        ("202512", "2025-12-01", "2025-12-31"),
    ]
    types = [
        ("apt_sale", "A", "1"),
        ("apt_rent", "A", "2"),
        ("row_sale", "B", "1"),
        ("row_rent", "B", "2"),
    ]
    targets = [
        (f"{t_name}_{ym}", thing_no, delng_secd, dt_from, dt_to)
        for ym, dt_from, dt_to in months
        for t_name, thing_no, delng_secd in types
    ]
    for tag, thing_no, delng_secd, dt_from, dt_to in targets:
        dest = RAW_DIR / f"molit_{tag}.csv"
        payload = {
            "srhThingNo": thing_no,
            "srhDelngSecd": delng_secd,
            "srhAddrGbn": "1",
            "srhLfstsSecd": "1",
            "sidoNm": "전체",
            "sggNm": "전체",
            "emdNm": "전체",
            "loadNm": "",
            "areaNm": "",
            "hsmpNm": "",
            "mobileAt": "",
            "srhFromDt": dt_from,
            "srhToDt": dt_to,
            "srhNewRonSecd": "",
            "srhSidoCd": "",
            "srhSggCd": "",
            "srhEmdCd": "",
            "srhRoadNm": "",
            "srhLoadCd": "",
            "srhHsmpCd": "",
            "srhArea": "",
            "srhFromAmount": "",
            "srhToAmount": "",
            "srhLrArea": "",
        }
        download_file(
            "https://rt.molit.go.kr/pt/xls/ptXlsCSVDown.do",
            dest,
            method="POST",
            data=payload,
            headers={"Referer": "https://rt.molit.go.kr/pt/xls/xls.do?mobileAt="},
            session=s,
            min_bytes=10000,
        )


def collect_all():
    logger.info("[COLLECT] === 전체 공공데이터 수집 시작 ===")
    collect_geojson()
    collect_mois_population()
    collect_kdi_official_releases()
    collect_kicece_childcare()
    collect_molit_real_estate()
    logger.info("[COLLECT] === 전체 공공데이터 수집 완료 ===")


if __name__ == "__main__":
    collect_all()
