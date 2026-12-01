"""Generate Week 14 Excel workbook (with real Excel formulas & chart) and print verified stats."""
import json
import os
import sys
from pathlib import Path

from openpyxl import Workbook
from openpyxl.chart import BarChart, Reference
from openpyxl.styles import Font, PatternFill, Alignment

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import analysis  # noqa: E402


def main():
    regions = json.loads((ROOT / "data" / "processed" / "regions_summary.json").read_text(encoding="utf-8"))
    mig = json.loads((ROOT / "data" / "processed" / "migration_summary.json").read_text(encoding="utf-8"))

    print("=== NET MIGRATION 2025 (17 SIDOS) ===")
    for r in sorted(regions, key=lambda x: x.get("total_net_migration") or 0, reverse=True):
        print(
            f"{r['region_name']}: net={r['total_net_migration']}, rate={r['total_net_migration_rate']}, "
            f"youth_ratio={r['youth_pop_ratio']}%, income_med={r['newlywed_income_median_man']}, "
            f"homeown={r['newlywed_homeownership_pct']}%, under300m={r['housing_asset_under_300m_pct']}%, "
            f"under150m={r['housing_asset_under_150m_pct']}%, dual={r['newlywed_dual_income_pct']}%, "
            f"births={r['newlywed_avg_births']}"
        )

    print("\n=== CORRELATIONS vs total_net_migration_rate ===")
    corr_rows = []
    for yk in [
        "newlywed_income_median_man",
        "newlywed_7yr_income_growth_2019_2024_pct",
        "newlywed_homeownership_pct",
        "newlywed_homeownership_change_2015_2024_pp",
        "housing_asset_under_300m_pct",
        "newlywed_avg_births",
        "newlywed_dual_income_pct",
        "youth_pop_ratio",
    ]:
        c = analysis.calc_correlation(regions, "total_net_migration_rate", yk)
        corr_rows.append((yk, c))
        print(f"{yk}: r={c.get('pearson_r'):.3f} (p={c.get('pearson_p'):.3f}), rho={c.get('spearman_r'):.3f}, n={c.get('n')}")

    print("\n=== RECOMMEND TOP 5 (BALANCED) ===")
    rec = analysis.recommend_regions(
        regions,
        {
            "monthly_income_man": 550,
            "own_funds_man": 15000,
            "housing_mode": "sale",
            "max_sale_man": 30000,
            "weights": analysis.FAMILY_PRESETS["balanced"]["weights"],
        },
    )
    for item in rec["top5"]:
        print(item["rank"], item["region_name"], item["final_score"], "cov:", item["data_coverage_pct"], "under300m:", item["budget"]["affordable_tx_ratio"])

    print("\n=== NATIONAL TREND ===")
    for t in mig["national_trend"]:
        print(t["year"], "total:", t["total_population"], "youth:", t["youth_population"], "infant:", t["infant_population"])

    # Build submission/week14_analysis.xlsx with real Excel formulas (8-CSV indicators only)
    wb = Workbook()
    ws1 = wb.active
    ws1.title = "17시도_정주지표_원자료"

    headers = [
        "시도코드", "시도명", "총인구(명)", "청년인구_19_34세(명)", "청년비중(%)",
        "총순이동(명)", "순이동률(‰)", "신혼부부소득중앙값(만원)", "신혼부부맞벌이비율(%)",
        "신혼부부주택소유율(%)", "3억이하주택비중(%)", "1.5억이하주택비중(%)",
        "3인이상가구비율(%)", "신혼부부평균출생아(명)"
    ]
    ws1.append(headers)
    header_fill = PatternFill("solid", fgColor="1B365D")
    header_font = Font(bold=True, color="FFFFFF")
    for cell in ws1[1]:
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center")

    for r in regions:
        ws1.append([
            r["region_code"],
            r["region_name"],
            r.get("total_population"),
            r.get("youth_population"),
            r.get("youth_pop_ratio"),
            r.get("total_net_migration"),
            r.get("total_net_migration_rate"),
            r.get("newlywed_income_median_man"),
            r.get("newlywed_dual_income_pct"),
            r.get("newlywed_homeownership_pct"),
            r.get("housing_asset_under_300m_pct"),
            r.get("housing_asset_under_150m_pct"),
            r.get("newlywed_3plus_household_pct"),
            r.get("newlywed_avg_births"),
        ])

    # Descriptive stats rows using real Excel formulas (rows 2..18)
    stat_specs = [
        ("평균 (MEAN)", "AVERAGE"),
        ("중앙값 (MEDIAN)", "MEDIAN"),
        ("표준편차 (STDEV.S)", "STDEV.S"),
        ("최솟값 (MIN)", "MIN"),
        ("최댓값 (MAX)", "MAX"),
    ]
    col_letters = ["C", "D", "E", "F", "G", "H", "I", "J", "K", "L", "M", "N"]
    for idx, (label, fn) in enumerate(stat_specs, start=20):
        ws1[f"B{idx}"] = label
        ws1[f"B{idx}"].font = Font(bold=True)
        for col in col_letters:
            ws1[f"{col}{idx}"] = f"={fn}({col}2:{col}18)"
            ws1[f"{col}{idx}"].number_format = "#,##0.00"

    # Embedded BarChart for Net Migration Rate
    chart = BarChart()
    chart.title = "2025년 시도별 총인구 순이동률 (‰)"
    chart.y_axis.title = "순이동률 (‰)"
    data_ref = Reference(ws1, min_col=7, min_row=1, max_row=18)
    cats_ref = Reference(ws1, min_col=2, min_row=2, max_row=18)
    chart.add_data(data_ref, titles_from_data=True)
    chart.set_categories(cats_ref)
    chart.width = 20
    chart.height = 11
    ws1.add_chart(chart, "P2")

    # Sheet 2: 추천 점수 및 상관관계 요약 (주거·육아·경제 3개 가용 분야 기준)
    ws2 = wb.create_sheet("맞춤추천_및_상관분석")
    ws2.append(["순위", "시도명", "주거점수", "육아점수", "경제점수", "가중합산점수(공식)", "데이터충족률(%)"])
    for cell in ws2[1]:
        cell.fill = header_fill
        cell.font = header_font

    for idx, item in enumerate(rec["recommended"], start=2):
        ds = item["domain_scores"]
        ws2.append([
            item["rank"],
            item["region_name"],
            ds.get("housing") or 0,
            ds.get("childcare") or 0,
            ds.get("economy") or 0,
            f"=C{idx}*0.40+D{idx}*0.30+E{idx}*0.30",
            item["data_coverage_pct"],
        ])

    ws2["I1"] = "지표 (vs 순이동률)"
    ws2["J1"] = "Pearson r"
    ws2["K1"] = "p-value"
    ws2["L1"] = "Spearman rho"
    for r_i, (yk, c) in enumerate(corr_rows, start=2):
        ws2[f"I{r_i}"] = yk
        ws2[f"J{r_i}"] = round(c["pearson_r"], 4) if c.get("pearson_r") is not None else None
        ws2[f"K{r_i}"] = round(c["pearson_p"], 4) if c.get("pearson_p") is not None else None
        ws2[f"L{r_i}"] = round(c["spearman_r"], 4) if c.get("spearman_r") is not None else None

    out_xlsx = ROOT / "submission" / "week14_analysis.xlsx"
    out_xlsx.parent.mkdir(parents=True, exist_ok=True)
    wb.save(out_xlsx)
    print(f"\nSaved Excel workbook: {out_xlsx}")


if __name__ == "__main__":
    main()
