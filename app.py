"""
app.py
My Family Assistant (우리 가족 정착도우미) Flask 웹 애플리케이션
"""
import io
import json
import logging
import os
from pathlib import Path
from typing import Any, Dict

from dotenv import load_dotenv
from flask import Flask, jsonify, render_template, request, send_file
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
    year = body.get("year")
    region_code = body.get("region_code")
    logger.info(f"[REQUEST] POST /api/migration (year={year}, region_code={region_code})")

    if not APP_STATE["ready"] or not APP_STATE["migration"]:
        return api_response(
            False,
            error="인구이동 데이터가 아직 준비되지 않았습니다. data/raw/에 데이터를 배치해주세요.",
            status_code=200,
        )

    mig = dict(APP_STATE["migration"])
    mig["income_births_trend"] = APP_STATE.get("housing", {}).get("national", {}).get("income_births_trend", {})
    return api_response(True, {"migration": mig, "selected_year": year, "selected_region": region_code})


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
    x_key = body.get("x_key", "total_net_migration_rate")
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

    # Build grounded statistical context from APP_STATE (no hallucinated numbers)
    norm_map, _ = analysis.normalize_metrics_across_regions(APP_STATE.get("regions", []))
    compact_regions = []
    for r in APP_STATE.get("regions", []):
        c = r.get("region_code")
        d_scores, _ = analysis.compute_domain_scores(norm_map.get(c, {}))
        compact_regions.append({
            "시도": r.get("region_name"),
            "7개분야점수": d_scores,
            "총인구순이동": r.get("total_net_migration"),
            "순이동률(‰)": r.get("total_net_migration_rate"),
            "청년비중(%)": r.get("youth_pop_ratio"),
            "신혼소득중앙값(만)": r.get("newlywed_income_median_man"),
            "주택종합평균전세(만)": r.get("reb_total_jeonse_man"),
            "주택종합평균월세(만)": r.get("reb_total_wolse_man"),
            "3억이하주택(%)": r.get("housing_asset_under_300m_pct"),
            "비노후주택비율(%)": r.get("non_old_housing_pct"),
            "인구천명당병상수": r.get("beds_per_1k"),
            "인구만명당의원수": r.get("clinics_per_10k"),
            "아동만명당소아과": r.get("pediatrics_per_10k_children"),
            "대중교통10분이내(%)": r.get("transit_within_10m_pct"),
            "지역안전등급평균": r.get("safety_grade_avg"),
        })
    domain_spec = {d: [m[1] for m in ms] for d, ms in analysis.DOMAIN_METRICS.items()}
    user_ctx = body.get("context") or {}
    sys_prompt = (
        "당신은 'My Family Assistant(우리 가족 정착도우미)' 웹앱의 경영통계·공공데이터 해설 AI 질문봇입니다. "
        "반드시 아래 [추천 알고리즘 및 자동 보정 규칙], [7개 분야별 실제 평가 지표], [17개 시도 공공데이터 및 분야별 점수], [현재 사용자 화면 컨텍스트]를 근거로 한국어로 간결하고 정확하게 답변하세요. "
        "사용자가 가중치 자동 보정, 표준화 방식, 예산·대출 필터 규칙을 질문하면 아래 [추천 알고리즘 및 자동 보정 규칙]을 그대로 명확히 설명하세요. "
        "특정 분야 가중치를 100%로 두고 나머지를 0%로 설정하면 해당 분야 점수만 100% 반영됩니다(타 분야가 섞이지 않음). "
        "아래 데이터·규칙에 없는 수치나 전망은 지어내지 마세요.\n\n"
        "[추천 알고리즘 및 자동 보정 규칙]\n"
        "- 표준화: 전국 17개 시도 고정 기준 T-점수 = clip(50 + 12×Z, 15, 90)\n"
        "- 자녀 수·연령대 자동 가중치 보정: 자녀 2명 이상이면 육아 가중치 ×(1 + 0.15×min(자녀수-1,4)), 의료 가중치 ×(1 + 0.10×min(자녀수-1,4)) 상향. "
        "자녀 1명 이상일 때 자녀 연령대가 '초등 학령기(elementary)'면 교육 가중치 ×1.15배, '청소년(teen)'이면 교육 가중치 ×1.25배 자동 반영 후 합계 100% 정규화.\n"
        "- 예산·대출·부담률 필터: 대표 주거비(시도별 주택종합 평균 전세·매매·월세) 기준으로 예산 상한, 은행 대출 가능 금액(필요 대출금 = max(0, 대표주거비 - 보유자금)), 희망 주거비 부담률 상한(%) 초과 시 '예산 미충족'으로 분리.\n\n"
        f"[7개 분야별 실제 평가 지표]\n{json.dumps(domain_spec, ensure_ascii=False)}\n\n"
        f"[17개 시도 공공데이터 및 분야별 점수]\n{json.dumps(compact_regions, ensure_ascii=False)}\n\n"
        f"[현재 사용자 화면 컨텍스트]\n{json.dumps(user_ctx, ensure_ascii=False)}"
    )

    models = ["gemini-flash-lite-latest", "gemini-flash-latest", "gemini-pro-latest"]
    last_err = ""
    for model_name in models:
        try:
            resp = http_requests.post(
                f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:generateContent",
                params={"key": api_key},
                json={
                    "contents": [{"parts": [{"text": f"{sys_prompt}\n\n사용자 질문: {question}"}]}],
                    "generationConfig": {"temperature": 0.3, "maxOutputTokens": 600},
                },
                timeout=20,
            )
            if resp.status_code == 200:
                cands = resp.json().get("candidates", [])
                parts = cands[0].get("content", {}).get("parts", []) if cands else []
                answer = "".join(p.get("text", "") for p in parts).strip()
                if answer:
                    return api_response(True, {"answer": answer, "model": model_name})
            last_err = f"{model_name} HTTP {resp.status_code}"
        except Exception as exc:
            last_err = f"{model_name}: {exc}"

    return api_response(False, error=f"Gemini API 응답 실패 ({last_err})", status_code=502)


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
