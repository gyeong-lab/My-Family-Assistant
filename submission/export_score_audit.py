"""Export full 17-sido raw data, indicator normalized scores, 7 domain scores, and independent verification for Seoul, Jeju, and Daegu."""
import json
import sys
from pathlib import Path

import numpy as np
from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from scipy.stats import rankdata

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import analysis  # noqa: E402


def main():
    regions = json.loads((ROOT / "data" / "processed" / "regions_summary.json").read_text(encoding="utf-8"))
    norm_by_reg, bounds = analysis.normalize_metrics_across_regions(regions)

    wb = Workbook()
    header_fill = PatternFill("solid", fgColor="0B6BCB")
    header_font = Font(bold=True, color="FFFFFF")

    all_metrics = [(dom, key, lbl, pos) for dom, ms in analysis.DOMAIN_METRICS.items() for key, lbl, pos in ms]

    # Sheet 1: 17시도 원자료
    ws1 = wb.active
    ws1.title = "17시도_원자료"
    ws1.append(["시도코드", "시도명"] + [lbl for _, _, lbl, _ in all_metrics])
    for cell in ws1[1]:
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center")
    for r in regions:
        ws1.append([r["region_code"], r["region_name"]] + [r.get(k) for _, k, _, _ in all_metrics])

    # Sheet 2: 개별 지표 정규화 점수 (Min-Max 0~100)
    ws2 = wb.create_sheet("개별지표_정규화점수")
    ws2.append(["시도코드", "시도명"] + [f"{lbl} (점수)" for _, _, lbl, _ in all_metrics])
    for cell in ws2[1]:
        cell.fill = header_fill
        cell.font = header_font
    for r in regions:
        c = r["region_code"]
        ws2.append([c, r["region_name"]] + [norm_by_reg[c].get(k) for _, k, _, _ in all_metrics])

    # Sheet 3: 7개 분야 최종 점수
    ws3 = wb.create_sheet("7개분야_최종점수")
    dom_order = list(analysis.DOMAIN_METRICS.keys())
    ws3.append(["시도코드", "시도명"] + [analysis.DOMAIN_LABELS[d] for d in dom_order] + ["7분야 산술평균", "데이터충족률(%)"])
    for cell in ws3[1]:
        cell.fill = header_fill
        cell.font = header_font

    backend_domains = {}
    for r in regions:
        c = r["region_code"]
        d_scores, cov = analysis.compute_domain_scores(norm_by_reg[c])
        backend_domains[c] = d_scores
        valid_ds = [d_scores[d] for d in dom_order if d_scores[d] is not None]
        avg_d = round(sum(valid_ds) / len(valid_ds), 2) if valid_ds else None
        ws3.append(
            [c, r["region_name"]]
            + [round(d_scores[d], 2) if d_scores[d] is not None else "평가불가" for d in dom_order]
            + [avg_d, round(cov, 1)]
        )

    # Sheet 4: Min-Max vs 백분위 순위 비교 (서울 11, 대구 22, 제주 39)
    ws4 = wb.create_sheet("정규화방식_비교_서울대구제주")
    ws4.append(["시도", "분야", "Min-Max 점수", "백분위 순위 점수", "차이(MinMax-백분위)"])
    for cell in ws4[1]:
        cell.fill = header_fill
        cell.font = header_font

    # Independent calculation check for Seoul(11), Daegu(22), Jeju(39)
    print("=== INDEPENDENT VERIFICATION (SEOUL=11, DAEGU=22, JEJU=39) ===")
    for code, name in [("11", "서울특별시"), ("22", "대구광역시"), ("39", "제주특별자치도")]:
        reg = next(r for r in regions if r["region_code"] == code)
        for d in dom_order:
            ms = analysis.DOMAIN_METRICS[d]
            ind_scores = []
            pct_scores = []
            for key, _, pos in ms:
                vals = [float(x[key]) for x in regions if x.get(key) is not None]
                mean_v = float(np.mean(vals))
                std_v = float(np.std(vals, ddof=1))
                v = float(reg[key])
                z = (v - mean_v) / std_v if pos else (mean_v - v) / std_v
                t_val = max(15.0, min(90.0, 50.0 + 12.0 * z))
                ind_scores.append(round(t_val, 2))
                arr = np.array(vals)
                rk = rankdata(arr if pos else -arr, method="average")
                idx = [x["region_code"] for x in regions].index(code)
                pct_scores.append(float((rk[idx] - 1) / (len(vals) - 1) * 100.0))
            ind_dom = round(sum(ind_scores) / len(ind_scores), 2)
            pct_dom = round(sum(pct_scores) / len(pct_scores), 2)
            be_dom = round(backend_domains[code][d], 2)
            assert abs(ind_dom - be_dom) <= 0.02, f"Mismatch {name} {d}: {ind_dom} vs {be_dom}"
            ws4.append([name, analysis.DOMAIN_LABELS[d], be_dom, pct_dom, round(be_dom - pct_dom, 2)])
            print(f"  {name} | {analysis.DOMAIN_LABELS[d]}: MinMax={be_dom}, Independent={ind_dom}, Percentile={pct_dom}")

    out_path = ROOT / "submission" / "score_audit_17sidos.xlsx"
    wb.save(out_path)
    print(f"Saved audit workbook: {out_path}")


if __name__ == "__main__":
    main()
