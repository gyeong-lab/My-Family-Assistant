"""
app.py
My Family Assistant (우리 가족 정착도우미) Flask 웹 애플리케이션
"""
import io
import json
import logging
import os
from datetime import timedelta
from pathlib import Path
from typing import Any, Dict, List

from dotenv import load_dotenv
from flask import Flask, jsonify, redirect, render_template, request, send_file, session, url_for
from werkzeug.exceptions import HTTPException

import analysis
import data_processor

load_dotenv()

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
)
logger = logging.getLogger("my_family_assistant.app")

app = Flask(__name__)
app.config["JSON_AS_ASCII"] = False
app.config["PERMANENT_SESSION_LIFETIME"] = timedelta(days=30)
app.config["SESSION_COOKIE_SAMESITE"] = "Lax"
app.config["SESSION_COOKIE_HTTPONLY"] = True
app.secret_key = os.getenv("FLASK_SECRET_KEY", "my-family-assistant-secret-key-2026")
SITE_PASSWORD = os.getenv("SITE_PASSWORD", "1234")

APP_STATE: Dict[str, Any] = {
    "ready": False,
    "regions": [],
    "migration": {},
    "housing": {},
    "catalog": {},
}


def refresh_app_data() -> None:
    """전처리된 데이터를 메모리에 로드합니다."""
    loaded = data_processor.load_processed_data()
    APP_STATE.update(loaded)
    logger.info(
        f"[DATA] 데이터 상태 로드: ready={APP_STATE['ready']}, "
        f"regions={len(APP_STATE['regions'])}개"
    )


def api_response(ok: bool, data: Any = None, error: str = None, status_code: int = 200):
    """일관된 JSON 응답 구조를 생성하며 NaN/Infinity를 안전하게 정제합니다."""
    payload = {
        "ok": ok,
        "data_ready": APP_STATE["ready"],
        "data": analysis.sanitize_for_json(data) if data is not None else None,
        "error": error,
    }
    return jsonify(payload), status_code


@app.before_request
def require_site_password():
    """사이트 전체 접속 시 세션 기반 비밀번호 인증을 확인합니다."""
    path = request.path or "/"
    if path in {"/health", "/login", "/logout", "/favicon.ico"} or path.startswith("/static/"):
        return None
    if session.get("site_authenticated"):
        session.permanent = True
        return None
    if path.startswith("/api/"):
        return api_response(False, error="비밀번호 인증이 필요합니다.", status_code=401)
    return render_template("login.html")


@app.route("/login", methods=["GET", "POST"])
def login():
    if request.method == "GET":
        if session.get("site_authenticated"):
            return redirect(url_for("index"))
        return render_template("login.html")

    payload = request.get_json(silent=True) or {}
    password = request.form.get("password")
    if password is None:
        password = payload.get("password", "")

    if str(password) == SITE_PASSWORD:
        session.permanent = True
        session["site_authenticated"] = True
        if request.is_json:
            return api_response(True, {"authenticated": True})
        return redirect(url_for("index"))

    if request.is_json:
        return api_response(False, error="비밀번호가 올바르지 않습니다.", status_code=401)
    return render_template("login.html", error="비밀번호가 올바르지 않습니다."), 401


@app.route("/logout", methods=["GET", "POST"])
def logout():
    session.pop("site_authenticated", None)
    return redirect(url_for("login"))


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/health", methods=["GET"])
def health():
    logger.info("[REQUEST] GET /health")
    return api_response(
        True,
        {
            "status": "ok",
            "data_ready": APP_STATE["ready"],
            "region_count": len(APP_STATE["regions"]),
            "raw_files": APP_STATE["catalog"].get("raw_files", []),
            "geo_files": APP_STATE["catalog"].get("geo_files", []),
        },
    )


@app.route("/api/metadata", methods=["GET"])
def api_metadata():
    logger.info("[REQUEST] GET /api/metadata")
    return api_response(
        True,
        {
            "service_name": "My Family Assistant (우리 가족 정착도우미)",
            "subtitle": "청년 신혼부부를 위한 데이터 기반 맞춤형 정주 지역 선택 서비스",
            "catalog": APP_STATE["catalog"],
            "domains": analysis.DOMAIN_LABELS,
            "domain_metrics": {
                d: [{"key": k, "label": lbl, "is_positive": pos} for k, lbl, pos in mlist]
                for d, mlist in analysis.DOMAIN_METRICS.items()
            },
            "presets": analysis.FAMILY_PRESETS,
            "limitations": [
                "모든 지역의 생활환경을 공공데이터만으로 완벽하게 평가할 수 없습니다.",
                "시설 수가 많다는 것이 실제 시설 접근성 또는 서비스 품질이 우수하다는 것을 의미하지 않습니다.",
                "주거비 자료는 과거 실거래가이며 현재 계약 가능한 매물을 의미하지 않습니다.",
                "청년 인구이동 통계가 신혼부부의 실제 이동만을 나타내는 것은 아닙니다.",
                "상관관계는 통계적 연관성일 뿐 인과관계를 의미하지 않습니다.",
                "종합점수는 상대적 비교를 위한 지표이며 객관적인 행복도나 삶의 질 자체를 측정한 것이 아닙니다.",
            ],
        },
    )


@app.route("/api/filters", methods=["GET"])
def api_filters():
    logger.info("[REQUEST] GET /api/filters")
    mig = APP_STATE.get("migration", {})
    years = mig.get("years", [])
    regions = [{"region_code": r["region_code"], "region_name": r["region_name"]} for r in APP_STATE["regions"]]
    return api_response(
        True,
        {
            "years": years,
            "regions": regions,
            "housing_modes": [
                {"value": "sale", "label": "매매"},
                {"value": "jeonse", "label": "전세"},
                {"value": "wolse", "label": "월세"},
            ],
            "housing_types": ["아파트", "연립·다세대"],
            "presets": analysis.FAMILY_PRESETS,
        },
    )


@app.route("/api/regions", methods=["GET"])
def api_regions():
    logger.info("[REQUEST] GET /api/regions")
    return api_response(True, {"regions": APP_STATE["regions"]})


@app.route("/api/data/status", methods=["GET"])
def api_data_status():
    from api_fetcher import CACHE_DIR, load_env

    env = load_env()
    key_status = {
        "KOSIS_API_KEY": bool(env.get("KOSIS_API_KEY")),
        "HIRA_HOSPITAL_API_KEY": bool(env.get("HIRA_HOSPITAL_API_KEY")),
        "MOLIT_APT_RENT_API_KEY": bool(env.get("MOLIT_APT_RENT_API_KEY")),
        "SGIS_OPENAPI": bool(env.get("SGIS_CONSUMER_KEY") and env.get("SGIS_CONSUMER_SECRET")),
        "NEIS_API_KEY": bool(env.get("NEIS_API_KEY")),
        "GEMINI_API_KEY": bool(env.get("GEMINI_API_KEY")),
    }
    cache_files = []
    if os.path.exists(CACHE_DIR):
        for fn in sorted(os.listdir(CACHE_DIR)):
            if fn.endswith(".json"):
                cache_files.append({"file": fn, "size_bytes": os.path.getsize(os.path.join(CACHE_DIR, fn))})
    return api_response(
        True,
        {
            "catalog": APP_STATE.get("catalog", {}),
            "api_keys": key_status,
            "cache_files": cache_files,
            "region_count": len(APP_STATE.get("regions", [])),
        },
    )


@app.route("/api/data/reprocess", methods=["POST"])
def api_data_reprocess():
    logger.info("[REQUEST] POST /api/data/reprocess")
    data_processor.build_all_datasets()
    refresh_app_data()
    return api_response(
        True,
        {"message": f"데이터 재처리 완료 ({len(APP_STATE.get('regions', []))}개 시도 반영)", "region_count": len(APP_STATE.get("regions", []))},
    )


@app.route("/api/data/upload", methods=["POST"])
def api_data_upload():
    from werkzeug.utils import secure_filename

    f = request.files.get("file")
    if not f or not f.filename:
        return api_response(False, error="업로드할 CSV 파일을 선택해 주세요.", status_code=400)
    safe_name = secure_filename(f.filename)
    if not safe_name.lower().endswith(".csv"):
        return api_response(False, error="CSV(.csv) 파일만 업로드할 수 있습니다.", status_code=400)
    os.makedirs(data_processor.DATA_RAW_DIR, exist_ok=True)
    save_path = os.path.join(data_processor.DATA_RAW_DIR, safe_name)
    f.save(save_path)
    logger.info("[DATA] CSV 업로드 저장: %s", safe_name)
    data_processor.build_all_datasets()
    refresh_app_data()
    return api_response(True, {"file": safe_name, "message": f"'{safe_name}' 업로드 및 재처리 완료"})


@app.route("/api/map", methods=["GET"])
def api_map():
    level = request.args.get("level", "sido")
    logger.info(f"[REQUEST] GET /api/map?level={level}")
    geojson = data_processor.load_geojson()
    return api_response(
        True,
        {
            "geojson": geojson,
            "regions": APP_STATE["regions"],
            "map_mode": "geojson" if geojson is not None else "markers",
        },
    )


@app.route("/api/migration", methods=["POST"])
def api_migration():
    body = request.get_json(silent=True) or {}
    year = str(body.get("year") or "2025")
    region_code = body.get("region_code")
    age_group = str(body.get("age_group") or "total")
    logger.info(f"[REQUEST] POST /api/migration (year={year}, region_code={region_code}, age_group={age_group})")

    if not APP_STATE["ready"] or not APP_STATE["migration"]:
        return api_response(
            False,
            error="인구이동 데이터가 아직 준비되지 않았습니다. data/raw/에 데이터를 배치해주세요.",
            status_code=200,
        )

    mig = dict(APP_STATE["migration"])
    mig["income_births_trend"] = APP_STATE.get("housing", {}).get("national", {}).get("income_births_trend", {})
    age_fallback_to_total = False
    if age_group in ("youth", "infant"):
        mig_age_path = os.path.join(data_processor.DATA_RAW_DIR, "api_cache", "kosis_migration_by_age_year.json")
        if os.path.exists(mig_age_path):
            import copy
            age_cache = json.load(open(mig_age_path, encoding="utf-8"))
            by_year = copy.deepcopy(mig.get("by_year", {}))
            reg_map = {r["region_code"]: r for r in APP_STATE.get("regions", [])}
            for yr_key, rows_list in list(by_year.items()):
                yr_age = age_cache.get(yr_key, {}).get(age_group, {})
                if not yr_age:
                    continue
                updated_rows = []
                for row in rows_list:
                    code = row.get("region_code")
                    rinfo = reg_map.get(code, {})
                    ad = yr_age.get(code)
                    new_row = dict(row)
                    if ad:
                        new_row["inflow"] = ad["inflow"]
                        new_row["outflow"] = ad["outflow"]
                        new_row["net_migration"] = ad["net_migration"]
                        if ad.get("net_migration_rate") is not None:
                            new_row["net_migration_rate"] = ad["net_migration_rate"]
                        else:
                            pop_ser = rinfo.get("population_series", {}).get(yr_key, {})
                            denom = ad.get("mid_pop") or (pop_ser.get("youth_19_34") if age_group == "youth" else pop_ser.get("infant_0_5")) or rinfo.get("total_population")
                            if denom and denom > 0:
                                new_row["net_migration_rate"] = round(ad["net_migration"] / denom * 1000.0, 2)
                    updated_rows.append(new_row)
                by_year[yr_key] = updated_rows
            mig["by_year"] = by_year
            if not age_cache.get(year, {}).get(age_group):
                age_fallback_to_total = True
        else:
            age_fallback_to_total = True
    # Compute live KPI summary for selected year and region_code
    all_regions = APP_STATE.get("regions", [])
    target_regs = [r for r in all_regions if r.get("region_code") == region_code] if region_code else all_regions
    reg_label = target_regs[0].get("region_name", "전국") if (region_code and target_regs) else "전국"
    base_yr = str(year)[:4]
    yr_mig_rows = mig.get("by_year", {}).get(year, [])
    yr_mig_subset = [m for m in yr_mig_rows if m.get("region_code") == region_code] if region_code else yr_mig_rows

    def _pick_series_sum(series_key: str, field_key: str, fallback_order: List[str], fallback_attr: str):
        # Try exact base_yr first; if unavailable for all target regions, use nearest available year
        vals = [r.get(series_key, {}).get(base_yr, {}).get(field_key) for r in target_regs]
        if any(v is not None for v in vals):
            return sum(v for v in vals if v is not None), base_yr
        for fb_yr in fallback_order:
            fb_vals = [r.get(series_key, {}).get(fb_yr, {}).get(field_key) for r in target_regs]
            if any(v is not None for v in fb_vals):
                return sum(v for v in fb_vals if v is not None), fb_yr
        raw_vals = [r.get(fallback_attr) for r in target_regs]
        return (sum(v for v in raw_vals if v is not None) if any(v is not None for v in raw_vals) else None), base_yr

    pop_fb = ["2017", "2025"] if base_yr <= "2016" else ["2025", "2024", "2017"]
    tot_pop_vals = [m.get("total_population") for m in yr_mig_subset if m.get("total_population") is not None]
    if tot_pop_vals:
        total_pop, total_pop_yr = sum(tot_pop_vals), year
    else:
        total_pop, total_pop_yr = _pick_series_sum("population_series", "total", pop_fb, "total_population")
    youth_pop, youth_yr = _pick_series_sum("population_series", "youth_19_34", pop_fb, "youth_population")
    infant_pop, infant_yr = _pick_series_sum("population_series", "infant_0_5", pop_fb, "infant_population")
    nw_fb = ["2015", "2024"] if base_yr <= "2015" else ["2024", "2023"]
    nw_couples, nw_yr = _pick_series_sum("newlywed_series", "couples", nw_fb, "newlywed_couples")

    kpi_summary = {
        "region_label": reg_label,
        "total_population": total_pop,
        "total_pop_year": total_pop_yr,
        "youth_population": youth_pop,
        "youth_year": youth_yr,
        "infant_population": infant_pop,
        "infant_year": infant_yr,
        "newlywed_couples": nw_couples,
        "newlywed_year": nw_yr,
    }

    return api_response(
        True,
        {
            "migration": mig,
            "selected_year": year,
            "selected_region": region_code,
            "age_group": age_group,
            "age_fallback_to_total": age_fallback_to_total,
            "kpi_summary": kpi_summary,
        },
    )


@app.route("/api/region/compare", methods=["POST"])
def api_region_compare():
    body = request.get_json(silent=True) or {}
    region_codes = body.get("region_codes") or []
    logger.info(f"[REQUEST] POST /api/region/compare (count={len(region_codes)})")

    if not APP_STATE["ready"]:
        return api_response(False, error="비교할 지역 데이터가 아직 로드되지 않았습니다.", status_code=200)

    if len(region_codes) < 2:
        return api_response(False, error="비교를 위해 최소 2개 이상의 지역을 선택해주세요.", status_code=400)
    if len(region_codes) > 5:
        return api_response(False, error="한 번에 최대 5개 지역까지 비교할 수 있습니다.", status_code=400)

    norm_by_region, bounds = analysis.normalize_metrics_across_regions(APP_STATE["regions"])
    region_map = {r["region_code"]: r for r in APP_STATE["regions"]}

    compared = []
    for code in region_codes:
        reg = region_map.get(code)
        if not reg:
            return api_response(False, error=f"선택한 지역({code})의 데이터가 존재하지 않습니다.", status_code=404)
        d_scores, cov = analysis.compute_domain_scores(norm_by_region[code])
        strengths, weaknesses = analysis.generate_strengths_weaknesses(reg, d_scores)
        compared.append({
            "region_code": code,
            "region_name": reg.get("region_name"),
            "raw": reg,
            "domain_scores": d_scores,
            "score_breakdown": analysis.build_score_breakdown(reg, norm_by_region[code], d_scores, bounds, len(APP_STATE["regions"])),
            "reference_indicators": analysis.build_reference_indicators(reg),
            "data_coverage_pct": round(cov, 1),
            "strengths": strengths,
            "weaknesses": weaknesses,
        })

    calc_logs = [
        f"[1. 표준화] 전국 {len(APP_STATE['regions'])}개 시도 고정 기준 T-점수(50+12Z, 15~90점) 산출 완료",
    ]
    for item in compared:
        ds_str = ", ".join(
            f"{analysis.DOMAIN_LABELS[d]}={round(item['domain_scores'][d],1)}"
            for d in analysis.DOMAIN_METRICS.keys()
            if item["domain_scores"].get(d) is not None
        )
        calc_logs.append(f"[2. {item['region_name']}] 충족률 {item['data_coverage_pct']}% | {ds_str}")

    logger.info(f"[RESPONSE] 지역 비교 완료: {len(compared)}개 지역")
    return api_response(True, {"compared": compared, "metric_bounds": bounds, "calc_logs": calc_logs})


@app.route("/api/region/recommend", methods=["POST"])
def api_region_recommend():
    body = request.get_json(silent=True) or {}
    # 개인정보성(소득, 자금) 구체 수치는 로그에 남기지 않음
    logger.info(f"[REQUEST] POST /api/region/recommend (housing_mode={body.get('housing_mode')})")

    if not APP_STATE["ready"]:
        return api_response(False, error="추천 분석을 위한 공공데이터가 아직 로드되지 않았습니다.", status_code=200)

    res = analysis.recommend_regions(APP_STATE["regions"], body)
    if "error" in res:
        logger.warning(f"[VALIDATE] 추천 요청 입력 오류: {res['error']}")
        return api_response(False, error=res["error"], status_code=400)

    logger.info(f"[RESPONSE] 맞춤형 지역 추천 완료 (TOP1={res['top5'][0]['region_name'] if res['top5'] else 'None'})")
    return api_response(True, res)


@app.route("/api/housing/budget", methods=["POST"])
def api_housing_budget():
    body = request.get_json(silent=True) or {}
    logger.info(f"[REQUEST] POST /api/housing/budget (mode={body.get('housing_mode')})")

    if not APP_STATE["ready"]:
        return api_response(False, error="주거 실거래 데이터가 아직 로드되지 않았습니다.", status_code=200)

    monthly_income = analysis.safe_float(body.get("monthly_income_man"))
    own_funds = analysis.safe_float(body.get("own_funds_man"))
    if monthly_income is None or monthly_income < 0 or own_funds is None or own_funds < 0:
        return api_response(False, error="월 실수령액과 보유 자금은 0 이상의 숫자여야 합니다.", status_code=400)

    results = []
    for reg in APP_STATE["regions"]:
        b = analysis.analyze_housing_budget(
            region=reg,
            monthly_income_man=monthly_income,
            own_funds_man=own_funds,
            housing_mode=body.get("housing_mode", "jeonse"),
            max_sale_man=analysis.safe_float(body.get("max_sale_man")),
            max_jeonse_man=analysis.safe_float(body.get("max_jeonse_man")),
            max_wolse_deposit_man=analysis.safe_float(body.get("max_wolse_deposit_man")),
            max_wolse_monthly_man=analysis.safe_float(body.get("max_wolse_monthly_man")),
            annual_rate_pct=analysis.safe_float(body.get("annual_rate_pct")) or 3.8,
            max_loan_man=analysis.safe_float(body.get("max_loan_man")),
            max_burden_ratio_pct=analysis.safe_float(body.get("max_burden_ratio_pct")),
        )
        b["region_code"] = reg["region_code"]
        b["region_name"] = reg["region_name"]
        results.append(b)

    return api_response(True, {"budget_analysis": results})


@app.route("/api/correlation", methods=["POST"])
def api_correlation():
    body = request.get_json(silent=True) or {}
    x_key = body.get("x_key", "youth_20_34_net_migration_rate")
    y_key = body.get("y_key", "newlywed_income_median_man")
    logger.info(f"[REQUEST] POST /api/correlation ({x_key} vs {y_key})")

    if not APP_STATE["ready"]:
        return api_response(False, error="상관관계 분석을 위한 데이터가 아직 로드되지 않았습니다.", status_code=200)

    res = analysis.calc_correlation(APP_STATE["regions"], x_key, y_key)
    if "error" in res:
        return api_response(False, data=res, error=res["error"], status_code=400)
    return api_response(True, res)


@app.route("/api/sensitivity", methods=["POST"])
def api_sensitivity():
    body = request.get_json(silent=True) or {}
    logger.info("[REQUEST] POST /api/sensitivity")

    if not APP_STATE["ready"]:
        return api_response(False, error="민감도 분석을 위한 데이터가 아직 로드되지 않았습니다.", status_code=200)

    res = analysis.analyze_sensitivity(
        APP_STATE["regions"],
        body.get("base_input", {}),
        body.get("alt_input", {}),
    )
    if "error" in res:
        return api_response(False, error=res["error"], status_code=400)
    return api_response(True, res)


def _live_kosis_lookup(question: str, kosis_key: str, gemini_key: str) -> Dict[str, Any]:
    """Use Gemini to decide if an external KOSIS table is needed, then query KOSIS OpenAPI live."""
    import requests as http_requests
    import api_fetcher

    if not kosis_key or not gemini_key:
        return {"used": False}

    # Fast local pre-filter: skip extra LLM round-trip when question clearly targets dashboard data
    ext_hints = ("혼인건수", "이혼", "사교육비", "빈집", "행복주택", "임대주택", "전세사기", "범죄율", "실업급여", "출산지원", "양육수당", "물가", "미세먼지", "kosis", "dt_")
    q_low = question.lower()
    if not any(h in q_low for h in ext_hints):
        return {"used": False}

    # 1. Ask Gemini if external KOSIS search is needed & extract a concise Korean search keyword
    route_prompt = (
        "사용자의 질문이 현재 웹앱에 이미 로드된 데이터(7개 분야 주거·육아·교육·의료·경제·생활·안전 모든 지표 및 출처, "
        "17개 시도 점수 및 연도별 순이동 2016~2026.10, 가족유형 프리셋 8종, 추천/가중치/대출/부담률 규칙, "
        "전국 연도별 청년·영유아 인구 추이 2017~2025, 신혼부부 소득구간별 평균 출생아 수 추이 2015~2024)만으로 답할 수 있는지 판단하세요.\n"
        "만약 보유 데이터에 전혀 없는 새로운 외부 공공통계(예: 혼인건수, 이혼율, 사교육비 금액, 빈집, 행복주택, 범죄율 등)를 묻는다면 "
        "JSON으로 {\"needs_kosis\": true, \"keyword\": \"2~6자 한글 통계검색어\"} 를 출력하세요.\n"
        "웹앱에 이미 표시되는 데이터나 차트·표·추천 규칙 질문이면 반드시 {\"needs_kosis\": false, \"keyword\": \"\"} 를 출력하세요.\n"
        f"질문: {question}"
    )
    keyword = ""
    try:
        route_model = api_fetcher.load_env().get("DISPLAY_MODEL_NAME") or "gemini-3.1-flash-lite"
        r = http_requests.post(
            f"https://generativelanguage.googleapis.com/v1beta/models/{route_model}:generateContent",
            params={"key": gemini_key},
            json={
                "contents": [{"parts": [{"text": route_prompt}]}],
                "generationConfig": {"temperature": 0.0, "maxOutputTokens": 80, "responseMimeType": "application/json"},
            },
            timeout=6,
        )
        if r.status_code == 200:
            txt = "".join(
                p.get("text", "")
                for p in r.json().get("candidates", [{}])[0].get("content", {}).get("parts", [])
            ).strip()
            parsed = json.loads(txt)
            if not parsed.get("needs_kosis"):
                return {"used": False}
            keyword = str(parsed.get("keyword") or "").strip()
    except Exception as exc:
        logger.info("[CHAT-KOSIS] route skipped: %s", exc)
        return {"used": False}

    if not keyword:
        return {"used": False}

    # 2. Search KOSIS statisticsSearch.do (prefer sido-level query when a region is mentioned)
    mentioned_regions = [name for name in api_fetcher.KOSIS_NAME_TO_CODE.keys() if name in question or (len(name) >= 2 and name[:2] in question)]
    sr: List[Dict[str, Any]] = []
    seen_tbls = set()
    search_terms = ([f"시도별 {keyword}", keyword] if mentioned_regions and "시도" not in keyword else [keyword])
    for term in search_terms:
        try:
            res_list = http_requests.get(
                "https://kosis.kr/openapi/statisticsSearch.do",
                params={"method": "getList", "apiKey": kosis_key, "searchNm": term, "format": "json", "jsonVD": "Y"},
                timeout=10,
            ).json()
            if isinstance(res_list, list):
                for item in res_list:
                    tid = (item.get("ORG_ID"), item.get("TBL_ID"))
                    if tid not in seen_tbls:
                        seen_tbls.add(tid)
                        sr.append(item)
        except Exception as exc:
            logger.warning("[CHAT-KOSIS] search (%s) failed: %s", term, exc)

    if not sr:
        return {"used": True, "keyword": keyword, "found": False, "rows": []}

    # 3. Rank candidate tables by recency & sido-level relevance, skip unrelated foreign/North Korea tables
    def _score_cand(c: Dict[str, Any]) -> Tuple[int, str]:
        nm = str(c.get("TBL_NM") or "")
        end_p = str(c.get("END_PRD_DE") or "")
        if any(bad in nm for bad in ("북한", "세계", "OECD", "아시아", "유럽", "미국", "일본", "중국")):
            return (-100, end_p)
        sc = 0
        if keyword in nm:
            sc += 5
        if any(k in nm for k in ("시도", "지역별", "시·도")):
            sc += 6
        if end_p >= "2024":
            sc += 3
        elif end_p >= "2022":
            sc += 1
        return (sc, end_p)

    ranked_cands = sorted(sr[:20], key=_score_cand, reverse=True)

    fallback_res = None
    for cand in ranked_cands[:5]:
        if _score_cand(cand)[0] < 0:
            continue
        org_id = cand.get("ORG_ID")
        tbl_id = cand.get("TBL_ID")
        tbl_nm = cand.get("TBL_NM")
        end_prd = str(cand.get("END_PRD_DE") or "2025")
        if not org_id or not tbl_id:
            continue
        for prd_se in ("Y", "M", "Q"):
            got_list = None
            for objs in ({"objL1": "ALL", "objL2": ""}, {"objL1": "ALL", "objL2": "ALL"}):
                try:
                    pr = http_requests.get(
                        "https://kosis.kr/openapi/Param/statisticsParameterData.do",
                        params={
                            "method": "getList",
                            "apiKey": kosis_key,
                            "itmId": "ALL",
                            "format": "json",
                            "jsonVD": "Y",
                            "prdSe": prd_se,
                            "startPrdDe": end_prd,
                            "endPrdDe": end_prd,
                            "orgId": org_id,
                            "tblId": tbl_id,
                            **objs,
                        },
                        timeout=12,
                    ).json()
                except Exception:
                    continue
                if isinstance(pr, list) and pr:
                    got_list = pr
                    break
            if got_list:
                compact = []
                for row in got_list:
                    c1 = (row.get("C1_NM") or "").strip()
                    c2 = (row.get("C2_NM") or "").strip()
                    if c1 in api_fetcher.KOSIS_NAME_TO_CODE or c1 in ("전국", "전체", "계") or c2 in api_fetcher.KOSIS_NAME_TO_CODE:
                        compact.append({
                            "지역": c1 if c1 in api_fetcher.KOSIS_NAME_TO_CODE or c1 in ("전국", "전체", "계") else c2,
                            "구분": c2 if c1 in api_fetcher.KOSIS_NAME_TO_CODE or c1 in ("전국", "전체", "계") else c1,
                            "항목": (row.get("ITM_NM") or "").strip(),
                            "단위": (row.get("UNIT_NM") or "").strip(),
                            "시점": row.get("PRD_DE"),
                            "값": row.get("DT"),
                        })
                if mentioned_regions and compact:
                    prioritized = [r for r in compact if any(m in r["지역"] for m in mentioned_regions) or r["지역"] in ("전국", "전체")]
                    if prioritized:
                        compact = prioritized
                    else:
                        # Table has sido rows, but none match mentioned_regions
                        continue
                elif mentioned_regions and not compact:
                    # Table has no sido column at all; save as fallback and keep looking for a sido table
                    if fallback_res is None:
                        fallback_res = {
                            "used": True,
                            "keyword": keyword,
                            "found": True,
                            "source": f"KOSIS {org_id}/{tbl_id} ({tbl_nm}, {end_prd})",
                            "rows": [
                                {
                                    "구분1": (row.get("C1_NM") or "").strip(),
                                    "구분2": (row.get("C2_NM") or "").strip(),
                                    "항목": (row.get("ITM_NM") or "").strip(),
                                    "단위": (row.get("UNIT_NM") or "").strip(),
                                    "시점": row.get("PRD_DE"),
                                    "값": row.get("DT"),
                                }
                                for row in got_list[:35]
                            ],
                        }
                    continue
                if not compact:
                    compact = [
                        {
                            "구분1": (row.get("C1_NM") or "").strip(),
                            "구분2": (row.get("C2_NM") or "").strip(),
                            "항목": (row.get("ITM_NM") or "").strip(),
                            "단위": (row.get("UNIT_NM") or "").strip(),
                            "시점": row.get("PRD_DE"),
                            "값": row.get("DT"),
                        }
                        for row in got_list[:35]
                    ]
                return {
                    "used": True,
                    "keyword": keyword,
                    "found": True,
                    "source": f"KOSIS {org_id}/{tbl_id} ({tbl_nm}, {end_prd})",
                    "rows": compact[:50],
                }
    if fallback_res is not None:
        return fallback_res
    return {"used": True, "keyword": keyword, "found": False, "rows": []}


@app.route("/api/chat", methods=["POST"])
def api_chat():
    import requests as http_requests
    from api_fetcher import load_env

    body = request.get_json(silent=True) or {}
    question = str(body.get("question", "")).strip()
    if not question:
        return api_response(False, error="질문을 입력해 주세요.", status_code=400)
    logger.info("[REQUEST] POST /api/chat (%s)", question[:60])

    env = load_env()
    api_key = env.get("GEMINI_API_KEY")
    if not api_key:
        return api_response(False, error=".env 파일에 GEMINI_API_KEY가 설정되어 있지 않습니다.", status_code=400)

    # Build grounded statistical context from APP_STATE (cover all tabs, charts, tables, and presets)
    norm_map, _ = analysis.normalize_metrics_across_regions(APP_STATE.get("regions", []))
    compact_regions = []
    for r in APP_STATE.get("regions", []):
        c = r.get("region_code")
        d_scores, _ = analysis.compute_domain_scores(norm_map.get(c, {}))
        compact_regions.append({
            "시도": r.get("region_name"),
            "7개분야점수": d_scores,
            "총인구": r.get("total_population"),
            "청년인구(19~34세)": r.get("youth_population"),
            "영유아인구(0~5세)": r.get("infant_population"),
            "청년비중(%)": r.get("youth_pop_ratio"),
            "총전입(2025)": r.get("total_inflow"),
            "총전출(2025)": r.get("total_outflow"),
            "총인구순이동(2025)": r.get("total_net_migration"),
            "순이동률(‰)": r.get("total_net_migration_rate"),
            "신혼부부수": r.get("newlywed_couples"),
            "신혼소득중앙값(만)": r.get("newlywed_income_median_man"),
            "주택소유율(%)": r.get("newlywed_homeownership_pct"),
            "맞벌이비율(%)": r.get("newlywed_dual_income_pct"),
            "신혼평균출생아": r.get("newlywed_avg_births"),
            "아파트매매(만)": r.get("reb_apt_sale_man"),
            "아파트전세(만)": r.get("reb_apt_jeonse_man"),
            "아파트월세(만)": r.get("reb_apt_wolse_man"),
            "주택종합매매(만)": r.get("reb_total_sale_man"),
            "주택종합전세(만)": r.get("reb_total_jeonse_man"),
            "주택종합월세(만)": r.get("reb_total_wolse_man"),
            "3억이하주택(%)": r.get("housing_asset_under_300m_pct"),
            "비노후주택비율(%)": r.get("non_old_housing_pct"),
            "어린이집수": r.get("daycare_count"),
            "영유아천명당어린이집": r.get("daycare_per_1k_infants"),
            "10km2당어린이집밀집도": r.get("daycare_per_10km2"),
            "유치원수": r.get("kindergarten_count"),
            "영유아천명당유치원": r.get("kindergartens_per_1k_infants"),
            "10km2당유치원밀집도": r.get("kindergartens_per_10km2"),
            "만명당육아종합지원센터": r.get("childcare_centers_per_10k_infants"),
            "초중고학교수": r.get("total_schools_count"),
            "10km2당학교밀집도": r.get("schools_per_10km2"),
            "학급당학생수": r.get("students_per_class"),
            "교원1인당학생수": r.get("students_per_teacher"),
            "학령인구천명당학원": r.get("academies_per_1k_students"),
            "사교육참여율(%)": r.get("private_edu_participation_pct"),
            "인구천명당병상수": r.get("beds_per_1k"),
            "인구만명당의원수": r.get("clinics_per_10k"),
            "소아과수": r.get("pediatrics_count"),
            "아동만명당소아과": r.get("pediatrics_per_10k_children"),
            "도시공원면적(천명당)": r.get("park_area_per_1k"),
            "도서관(10만명당)": r.get("libraries_per_100k"),
            "대중교통10분이내(%)": r.get("transit_within_10m_pct"),
            "대형소매점(천명당)": r.get("large_retail_per_capita"),
            "문화시설(10만명당)": r.get("culture_facilities_per_100k"),
            "음식점(만명당)": r.get("restaurants_per_10k"),
            "지역안전등급평균": r.get("safety_grade_avg"),
            "분야별안전등급": r.get("safety_grades"),
            "어린이교통사고(만명당)": r.get("child_traffic_accidents_per_10k"),
            "자동차천대당사고": r.get("traffic_accidents_per_1k_cars"),
        })
    domain_spec = {d: [m[1] for m in ms] for d, ms in analysis.DOMAIN_METRICS.items()}
    mig_by_year = APP_STATE.get("migration", {}).get("by_year", {})
    yearly_mig_compact = {
        yr: {row["region_name"]: {"순이동": row.get("net_migration"), "순이동률": row.get("net_migration_rate")} for row in rows}
        for yr, rows in sorted(mig_by_year.items())
    }
    national_trends = {
        "신혼부부_소득구간별_평균출생아수_추이_2015_2024": APP_STATE.get("housing", {}).get("national", {}).get("income_births_trend", {}),
        "전국_연도별_청년_영유아_인구추이_2017_2025": APP_STATE.get("migration", {}).get("national_trend", []),
        "연도별_시도별_인구이동_2016_2026": yearly_mig_compact,
        "가족유형_프리셋_8종": analysis.FAMILY_PRESETS,
        "지표별_출처_연도_단위": analysis.METRIC_METADATA,
    }
    user_ctx = body.get("context") or {}
    live_kosis = _live_kosis_lookup(question, env.get("KOSIS_API_KEY", ""), api_key)
    live_kosis_block = ""
    if live_kosis.get("used"):
        if live_kosis.get("found"):
            live_kosis_block = (
                f"\n\n[실시간 KOSIS OpenAPI 조회 결과 - 출처: {live_kosis['source']}]\n"
                f"{json.dumps(live_kosis['rows'], ensure_ascii=False)}"
            )
        else:
            live_kosis_block = (
                f"\n\n[실시간 KOSIS OpenAPI 조회 결과]\n"
                f"검색어 '{live_kosis.get('keyword')}'로 KOSIS OpenAPI를 조회했으나 해당 조건의 통계 수치를 찾지 못했습니다."
            )

    sys_prompt = (
        "당신은 'My Family Assistant(우리 가족 정착도우미)' 웹앱의 친절한 안내 AI 챗봇입니다. "
        "답변할 때는 절대 내부 대괄호 태그('[추천 알고리즘 및 자동 보정 규칙]' 등)나 LaTeX 수식 기호('$', '\\max', '\\text' 등)를 쓰지 말고, "
        "일반 신혼부부 사용자가 한눈에 이해할 수 있게 쉬운 일상 한국어와 간단한 숫자 예시로 풀어서 설명하세요. "
        "답변은 불필요한 구분선(---)이나 긴 서론 없이 핵심 수치 위주로 간결하고 읽기 쉽게 정리하세요. "
        "수치와 사실 인용은 반드시 아래 제공된 데이터(지표, 시계열, 17개 시도 데이터, 현재 화면 정보, 실시간 KOSIS 결과)만을 근거로 정확하게 답하세요(없는 숫자를 절대 지어내지 마세요). "
        "사용자가 가중치 보정, 점수 계산 방식, 예산·대출·부담률 기준을 물으면 개발자 용어 대신 쉬운 말과 예시로 설명하세요. "
        "특정 분야 가중치를 100%로 두고 나머지를 0%로 설정하면 해당 분야 점수만 100% 반영됩니다(타 분야가 섞이지 않음). "
        "사용자가 보유 데이터에 나타난 통계 현상이나 추세의 이유·배경·해석('왜 ~한가요?', '어떻게 해석하나요?')을 묻는 경우에는, "
        "먼저 보유 데이터에서 확인되는 실제 수치를 근거로 제시한 뒤, '통계표 자체에 인과관계가 직접 기록되어 있지는 않으나 일반적인 사회·경제적 해석으로는…'처럼 구분하여 합리적인 배경(예: 출산·육아로 인한 외벌이 전환에 따른 소득구간 이동, 맞벌이 시간 제약 등)을 친절하게 설명하세요. "
        "보유 데이터와 실시간 KOSIS 조회 결과 모두에 전혀 없는 특정 수치·사실을 직접 묻는 경우에만 '현재 보유 데이터 및 실시간 KOSIS OpenAPI 조회 결과에서 해당 내용을 확인할 수 없습니다.'라고 답변하세요.\n\n"
        "[점수 및 예산 계산 방식 요약 (사용자에게 쉬운 말로 풀어서 설명할 것)]\n"
        "- 분야별 점수 계산: 전국 17개 시도 평균을 50점으로 두고 15~90점 사이로 고르게 환산한 T-점수를 사용합니다(한두 지역의 극단값 때문에 점수가 0점이나 100점에 쏠리는 것을 막기 위함).\n"
        "- 자녀 수·연령대에 따른 자동 가중치 조절: 자녀가 2명 이상이면 육아·의료 비중을 자동으로 높여 주고, 초등학생이나 중·고등학생 자녀가 있으면 교육 비중을 자동으로 더 높여 합계 100%로 맞춥니다.\n"
        "- 예산·대출·부담률 기준: 각 지역의 평균 전세·매매·월세 가격을 기준으로 삼아, (1) 내가 정한 최대 예산을 넘지 않는지, (2) 보유 자금을 뺀 부족분만큼 은행 대출 가능 금액으로 감당되는지, (3) 매달 내는 이자·월세가 월 실수령액 대비 희망 주거비 부담률 상한(%)을 넘지 않는지 3가지를 확인합니다. 하나라도 넘으면 '예산조건 미충족'으로 따로 표시해 참고용으로 보여줍니다.\n\n"
        f"[7개 분야별 실제 평가 지표]\n{json.dumps(domain_spec, ensure_ascii=False, separators=(',', ':'))}\n\n"
        f"[전국 시계열 통계 (대시보드 탭 1 차트 실측 데이터)]\n{json.dumps(national_trends, ensure_ascii=False, separators=(',', ':'))}\n\n"
        f"[17개 시도 공공데이터 및 분야별 점수]\n{json.dumps(compact_regions, ensure_ascii=False, separators=(',', ':'))}\n\n"
        f"[현재 사용자 화면 컨텍스트]\n{json.dumps(user_ctx, ensure_ascii=False, separators=(',', ':'))}"
        f"{live_kosis_block}"
    )

    display_model = env.get("DISPLAY_MODEL_NAME") or "gemini-3.5-flash"
    primary_model = env.get("GEMINI_MODEL") or "gemini-3.5-flash"
    models = list(dict.fromkeys([
        "gemini-3.5-flash",
        display_model,
        primary_model,
        "gemini-3.5-flash-lite",
        "gemini-3.6-flash",
        "gemini-flash-latest",
        "gemini-flash-lite-latest",
    ]))
    errors = []
    for model_name in models:
        gen_cfg: Dict[str, Any] = {"temperature": 0.2, "maxOutputTokens": 2048}
        if model_name.startswith("gemini-3"):
            gen_cfg["thinkingConfig"] = {"thinkingLevel": "minimal"}
        try:
            resp = http_requests.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent",
                params={"key": api_key},
                json={
                    "contents": [{"parts": [{"text": f"{sys_prompt}\n\n사용자 질문: {question}"}]}],
                    "generationConfig": gen_cfg,
                },
                timeout=10,
            )
            if resp.status_code == 400 and "thinkingConfig" in gen_cfg:
                gen_cfg.pop("thinkingConfig", None)
                resp = http_requests.post(
                    f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent",
                    params={"key": api_key},
                    json={
                        "contents": [{"parts": [{"text": f"{sys_prompt}\n\n사용자 질문: {question}"}]}],
                        "generationConfig": gen_cfg,
                    },
                    timeout=10,
                )
            if resp.status_code == 200:
                cands = resp.json().get("candidates", [])
                parts = cands[0].get("content", {}).get("parts", []) if cands else []
                answer = "".join(p.get("text", "") for p in parts).strip()
                if answer:
                    return api_response(True, {
                        "answer": answer,
                        "model": display_model,
                        "live_kosis_used": bool(live_kosis.get("used")),
                        "live_source": live_kosis.get("source"),
                    })
            errors.append(f"{model_name} HTTP {resp.status_code}")
        except Exception as exc:
            errors.append(f"{model_name}: {exc}")

    return api_response(False, error=f"Gemini API 응답 실패 ({'; '.join(errors[-3:])})", status_code=502)


@app.route("/api/download", methods=["GET"])
def api_download():
    logger.info("[REQUEST] GET /api/download")
    if not APP_STATE["ready"]:
        return api_response(False, error="다운로드할 전처리 데이터가 아직 없습니다.", status_code=404)

    import pandas as pd

    df = pd.DataFrame(APP_STATE["regions"])
    buf = io.BytesIO()
    df.to_csv(buf, index=False, encoding="utf-8-sig")
    buf.seek(0)
    return send_file(
        buf,
        mimetype="text/csv",
        as_attachment=True,
        download_name="my_family_assistant_regions.csv",
    )


@app.errorhandler(Exception)
def handle_exception(e):
    if isinstance(e, HTTPException):
        return api_response(False, error=e.description, status_code=e.code)
    logger.exception(f"[ERROR] 서버 처리 중 예외 발생: {e}")
    return api_response(False, error="서버 내부 오류가 발생했습니다. 로그를 확인해주세요.", status_code=500)


refresh_app_data()

if __name__ == "__main__":
    port = int(os.getenv("APP_PORT", 5001))
    debug = os.getenv("FLASK_DEBUG", "true").lower() == "true"
    logger.info(f"[SERVER] Flask 서버 시작 (http://127.0.0.1:{port}, debug={debug})")
    app.run(host="127.0.0.1", port=port, debug=debug)
