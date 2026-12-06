"""
tests/test_analysis.py
통계 계산 공식, 예외 입력 처리, JSON 안전 직렬화 및 Flask API 검증 테스트
"""
import math
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import analysis
import app as flask_app


SAMPLE_TEST_REGIONS = [
    {
        "region_code": "R1",
        "region_name": "테스트지역A",
        "apt_sale_median_man": 40000,
        "apt_jeonse_median_man": 25000,
        "reb_total_jeonse_man": 20000,
        "reb_total_wolse_man": 70,
        "non_old_housing_pct": 75.0,
        "elementary_schools_per_1k_students": 1.2,
        "transit_within_10m_pct": 65.0,
        "large_retail_per_capita": 100.0,
        "culture_facilities_per_100k": 5.0,
        "culture_facilities_per_10km2": 1.2,
        "libraries_per_10km2": 0.4,
        "restaurants_per_10k": 130.0,
        "restaurants_per_10km2": 150.0,
        "apt_monthly_rent_man": 90,
        "apt_wolse_deposit_man": 3000,
        "newlywed_homeownership_pct": 45.0,
        "housing_asset_under_300m_pct": 60.0,
        "jeonse_index_apt_2025": 98.0,
        "daycare_per_1k_infants": 12.0,
        "daycare_per_10km2": 5.0,
        "kindergartens_per_1k_infants": 5.0,
        "kindergartens_per_10km2": 1.5,
        "childcare_centers_per_10k_infants": 1.2,
        "daycare_change_2021_2025_pct": -10.0,
        "newlywed_avg_births": 0.75,
        "newlywed_income_median_man": 6500,
        "employment_rate": 69.0,
        "cpi_index": 114.0,
        "newlywed_income_mean_man": 7200,
        "newlywed_dual_income_pct": 55.0,
        "youth_pop_ratio": 20.0,
        "total_net_migration": 1500,
        "total_net_migration_rate": 1.5,
        "daycare_count": 120,
        "schools_per_10km2": 2.5,
        "academies_per_1k_students": 18.0,
        "private_edu_participation_pct": 74.0,
        "beds_per_1k": 12.5,
        "clinics_per_10k": 7.5,
        "pediatrics_per_10k_children": 4.2,
    },
    {
        "region_code": "R2",
        "region_name": "테스트지역B",
        "apt_sale_median_man": 70000,
        "apt_jeonse_median_man": 45000,
        "reb_total_jeonse_man": 40000,
        "reb_total_wolse_man": 120,
        "non_old_housing_pct": 70.0,
        "elementary_schools_per_1k_students": 1.0,
        "transit_within_10m_pct": 70.0,
        "large_retail_per_capita": 150.0,
        "culture_facilities_per_100k": 4.0,
        "culture_facilities_per_10km2": 4.5,
        "libraries_per_10km2": 1.5,
        "restaurants_per_10k": 150.0,
        "restaurants_per_10km2": 600.0,
        "apt_monthly_rent_man": 140,
        "apt_wolse_deposit_man": 5000,
        "newlywed_homeownership_pct": 35.0,
        "housing_asset_under_300m_pct": 40.0,
        "jeonse_index_apt_2025": 103.0,
        "daycare_per_1k_infants": 18.0,
        "daycare_per_10km2": 15.0,
        "kindergartens_per_1k_infants": 6.5,
        "kindergartens_per_10km2": 5.0,
        "childcare_centers_per_10k_infants": 1.8,
        "daycare_change_2021_2025_pct": -15.0,
        "newlywed_avg_births": 0.65,
        "newlywed_income_median_man": 7500,
        "employment_rate": 71.0,
        "cpi_index": 115.0,
        "newlywed_income_mean_man": 8500,
        "newlywed_dual_income_pct": 60.0,
        "youth_pop_ratio": 22.0,
        "total_net_migration": -800,
        "total_net_migration_rate": -0.8,
        "daycare_count": 200,
        "schools_per_10km2": 15.0,
        "academies_per_1k_students": 21.5,
        "private_edu_participation_pct": 80.0,
        "beds_per_1k": 16.0,
        "clinics_per_10k": 9.0,
        "pediatrics_per_10k_children": 6.0,
    },
    {
        "region_code": "R3",
        "region_name": "테스트지역C",
        "apt_sale_median_man": 30000,
        "apt_jeonse_median_man": 20000,
        "apt_monthly_rent_man": 70,
        "apt_wolse_deposit_man": 2000,
        "newlywed_homeownership_pct": 52.0,
        "housing_asset_under_300m_pct": 75.0,
        "jeonse_index_apt_2025": 95.0,
        "daycare_per_1k_infants": 15.0,
        "daycare_change_2021_2025_pct": -12.0,
        "newlywed_avg_births": 0.85,
        "newlywed_income_median_man": 6000,
        "newlywed_income_mean_man": 6700,
        "newlywed_dual_income_pct": 52.0,
        "youth_pop_ratio": 18.0,
        "total_net_migration": 500,
        "total_net_migration_rate": 0.5,
        "daycare_count": 90,
        "pediatrics_per_10k_children": 3.5,
    },
]


def test_migration_and_growth_formulas():
    assert analysis.calc_net_migration(1200, 1000) == 200
    assert analysis.calc_net_migration_rate(200, 10000) == pytest.approx(2.0)
    assert analysis.calc_net_migration_rate(200, 0) is None
    assert analysis.calc_growth_rate(110, 100) == pytest.approx(10.0)
    assert analysis.calc_growth_rate(110, 0) is None


def test_descriptive_stats():
    st = analysis.calc_descriptive_stats([10, 20, 30, 40, 50])
    assert st["count"] == 5
    assert st["mean"] == pytest.approx(30.0)
    assert st["median"] == pytest.approx(30.0)
    assert st["q1"] == pytest.approx(20.0)
    assert st["q3"] == pytest.approx(40.0)


def test_zero_weights_rejected():
    norm, err = analysis.normalize_user_weights({d: 0 for d in analysis.DOMAIN_METRICS})
    assert norm is None
    assert err is not None


def test_negative_budget_and_zero_income():
    res_neg = analysis.recommend_regions(
        SAMPLE_TEST_REGIONS,
        {"monthly_income_man": 500, "own_funds_man": 10000, "max_jeonse_man": -100, "weights": {"housing": 1}},
    )
    assert "error" in res_neg

    res_zero_inc = analysis.recommend_regions(
        SAMPLE_TEST_REGIONS,
        {"monthly_income_man": 0, "own_funds_man": 10000, "housing_mode": "jeonse", "max_jeonse_man": 30000, "weights": {"housing": 1}},
    )
    assert "error" not in res_zero_inc
    assert res_zero_inc["top5"][0]["budget"]["burden_ratio_pct"] is None


def test_budget_filtering_and_max_eq_min():
    # max == min 인 경우 중립점수 50점 처리 확인
    same_regions = [dict(SAMPLE_TEST_REGIONS[0], region_code="S1"), dict(SAMPLE_TEST_REGIONS[0], region_code="S2")]
    norm_map, bounds = analysis.normalize_metrics_across_regions(same_regions)
    assert bounds["reb_total_jeonse_man"]["discriminative"] is False
    assert norm_map["S1"]["reb_total_jeonse_man"] == 50.0

    # 예산 30,000만원 전세 시 R2(45,000만원)는 budget_unmet으로 분리되어야 함
    res = analysis.recommend_regions(
        SAMPLE_TEST_REGIONS,
        {
            "monthly_income_man": 500,
            "own_funds_man": 10000,
            "housing_mode": "jeonse",
            "max_jeonse_man": 30000,
            "weights": {"housing": 40, "childcare": 30, "economy": 30},
        },
    )
    unmet_codes = [r["region_code"] for r in res["budget_unmet"]]
    assert "R2" in unmet_codes


def test_correlation_insufficient_samples():
    res = analysis.calc_correlation(SAMPLE_TEST_REGIONS[:2], "total_net_migration_rate", "apt_jeonse_median_man")
    assert "error" in res

    res_ok = analysis.calc_correlation(SAMPLE_TEST_REGIONS, "total_net_migration_rate", "apt_jeonse_median_man")
    assert "pearson_r" in res_ok
    assert res_ok["n"] == 3


def test_sanitize_for_json():
    dirty = {"a": float("nan"), "b": float("inf"), "c": [1.23456, float("-inf")]}
    clean = analysis.sanitize_for_json(dirty)
    assert clean["a"] is None
    assert clean["b"] is None
    assert clean["c"][1] is None


def test_flask_routes_awaiting_data():
    client = flask_app.app.test_client()
    r_health = client.get("/health")
    assert r_health.status_code == 200
    assert r_health.get_json()["ok"] is True

    # 비인증 상태에서는 API가 401을 반환하고, "/"는 로그인 화면을 렌더링해야 함
    r_meta_unauth = client.get("/api/metadata")
    assert r_meta_unauth.status_code == 401

    r_home_login = client.get("/")
    assert r_home_login.status_code == 200
    assert "접속 비밀번호" in r_home_login.get_data(as_text=True)

    # 잘못된 비밀번호는 401
    r_bad_login = client.post("/login", data={"password": "0000"})
    assert r_bad_login.status_code == 401

    # 올바른 비밀번호(1234) 입력 후 인증 성공
    r_login = client.post("/login", data={"password": "1234"}, follow_redirects=False)
    assert r_login.status_code == 302

    r_meta = client.get("/api/metadata")
    assert r_meta.status_code == 200
    assert "presets" in r_meta.get_json()["data"]

    r_home = client.get("/")
    assert r_home.status_code == 200
    assert "우리 가족 정착도우미" in r_home.get_data(as_text=True)
