/* app.js - My Family Assistant (우리 가족 정착도우미) */

const APP = {
  ready: false,
  regions: [],
  presets: {},
  domains: {},
  selectedCompareCodes: [],
  previousRecommendInput: null,
  map: null,
  geoLayer: null,
  charts: {},
};

const DOMAIN_ORDER = ["housing", "childcare", "education", "medical", "economy", "living", "safety"];
const DOMAIN_LABELS = {
  housing: "주거 환경",
  childcare: "육아 환경",
  education: "교육 환경",
  medical: "의료 환경",
  economy: "경제 환경",
  living: "생활 환경",
  safety: "안전 환경",
};
const PALETTE = ["#E11D48", "#2563EB", "#16A34A", "#F59E0B", "#9333EA", "#0891B2", "#DB2777"];

function fmtNum(v, suffix = "") {
  if (v === null || v === undefined || Number.isNaN(v)) return "-";
  return `${Number(v).toLocaleString("ko-KR", { maximumFractionDigits: 1 })}${suffix}`;
}

function scrollToElementWithNavOffset(elId) {
  const el = document.getElementById(elId);
  if (!el) return;
  const navEl = document.querySelector(".tab-nav");
  const offset = (navEl ? navEl.offsetHeight : 56) + 14;
  const targetTop = el.getBoundingClientRect().top + window.scrollY - offset;
  window.scrollTo({ top: Math.max(0, targetTop), behavior: "smooth" });
}

function formatPeriodLabel(yr) {
  const s = String(yr || "").trim();
  if (/^\d{4}\.\d{1,2}$/.test(s)) {
    const [y, m] = s.split(".");
    return `${y}.${m}월`;
  }
  return s.endsWith("년") ? s : `${s}년`;
}

async function fetchJson(url, options = {}) {
  const res = await fetch(url, {
    credentials: "same-origin",
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  if (res.status === 401) {
    window.location.href = "/login";
  }
  return res.json();
}

function destroyChart(id) {
  if (APP.charts[id]) {
    APP.charts[id].destroy();
    delete APP.charts[id];
  }
}

/* ==================== 초기화 ==================== */
document.addEventListener("DOMContentLoaded", async () => {
  console.log("[PAGE] My Family Assistant 페이지 로드 시작");
  setupTabs();
  setupEventListeners();
  await loadInitialData();
});

function setupTabs() {
  const btns = document.querySelectorAll(".tab-btn");
  btns.forEach((btn) => {
    btn.addEventListener("click", () => {
      const targetId = btn.dataset.tab;
      btns.forEach((b) => b.classList.remove("active"));
      document.querySelectorAll(".tab-panel").forEach((p) => p.classList.remove("active"));
      btn.classList.add("active");
      document.getElementById(targetId).classList.add("active");
      console.log(`[TAB] 탭 전환: ${targetId}`);
      if (targetId === "tab-migration" && APP.map) {
        setTimeout(() => APP.map.invalidateSize(), 120);
      } else if (targetId === "tab-data") {
        loadDataManagementView();
      }
      const navEl = document.querySelector(".tab-nav");
      const mainEl = document.querySelector("main.container");
      if (navEl && mainEl) {
        const tabTop = Math.max(0, mainEl.getBoundingClientRect().top + window.scrollY - navEl.offsetHeight);
        if (window.scrollY > tabTop + 4 || window.scrollY < tabTop - 4) {
          window.scrollTo({ top: tabTop, behavior: "smooth" });
        }
      }
    });
  });
}

function setupEventListeners() {
  document.getElementById("btnResetMigrationFilters").addEventListener("click", () => {
    console.log("[FILTER] 인구이동 필터 초기화");
    document.getElementById("migRegion").value = "";
    document.getElementById("migAgeGroup").value = "total";
    loadMigrationView();
  });

  ["migYear", "migRegion", "migAgeGroup"].forEach((id) => {
    document.getElementById(id).addEventListener("change", () => {
      console.log(`[FILTER] 분석 조건 변경 (${id})`);
      loadMigrationView();
    });
  });

  document.getElementById("corrMetricSelect").addEventListener("change", () => {
    console.log("[FILTER] 상관관계 지표 변경");
    loadCorrelation();
  });

  document.getElementById("compareSearch").addEventListener("input", renderCompareRegionPool);
  document.getElementById("btnRunCompare").addEventListener("click", runRegionCompare);

  document.getElementById("recHousingMode").addEventListener("change", toggleHousingInputs);
  ["recFunds", "recMaxLoan"].forEach((id) => {
    document.getElementById(id)?.addEventListener("input", syncHousingBudgetFromFundsAndLoan);
  });
  document.getElementById("recPreset").addEventListener("change", () => {
    applyPresetWeights();
    if (APP.ready) runRecommendation();
  });
  document.getElementById("recChildAge").addEventListener("change", applyChildAgeSuggestion);
  document.getElementById("btnToggleManualMode")?.addEventListener("click", () => {
    const manualEl = document.getElementById("manualSlidersView");
    const willShow = manualEl ? manualEl.classList.contains("hidden") : true;
    setManualModeVisible(willShow);
    if (willShow) {
      const presetSel = document.getElementById("recPreset");
      if (presetSel) presetSel.value = "custom";
      updatePresetSummaryBox();
    }
  });
  document.getElementById("btnRestartQuiz")?.addEventListener("click", restartQuiz);
  document.getElementById("btnQuizPrev")?.addEventListener("click", () => {
    if (QUIZ_STATE.step > 0) {
      QUIZ_STATE.step -= 1;
      renderQuizStep();
    }
  });
  document.getElementById("btnApplyManualRecommend")?.addEventListener("click", async () => {
    await runRecommendation();
    scrollToElementWithNavOffset("recommendTop5Card");
  });
  document.getElementById("btnRunRecommend").addEventListener("click", async () => {
    await runRecommendation();
    scrollToElementWithNavOffset("recommendTop5Card");
  });
  document.getElementById("btnResetRecommend").addEventListener("click", resetRecommendForm);

  document.getElementById("btnReprocessData")?.addEventListener("click", async () => {
    const msgEl = document.getElementById("dataMgmtStatusMsg");
    msgEl.textContent = "원천 데이터를 재처리하고 있습니다...";
    const res = await fetchJson("/api/data/reprocess", { method: "POST" });
    msgEl.textContent = res.ok ? res.data.message : `오류: ${res.error}`;
    if (res.ok) await bootstrapApp();
  });

  document.getElementById("btnUploadCsv")?.addEventListener("click", async () => {
    const inp = document.getElementById("csvUploadInput");
    const msgEl = document.getElementById("dataMgmtStatusMsg");
    if (!inp?.files?.length) {
      msgEl.textContent = "업로드할 CSV 파일을 먼저 선택해 주세요.";
      return;
    }
    const fd = new FormData();
    fd.append("file", inp.files[0]);
    msgEl.textContent = "CSV 파일을 업로드하고 재처리 중입니다...";
    const r = await fetch("/api/data/upload", { method: "POST", body: fd });
    const res = await r.json();
    msgEl.textContent = res.ok ? res.data.message : `오류: ${res.error}`;
    if (res.ok) {
      inp.value = "";
      await bootstrapApp();
    }
  });
}

async function loadInitialData() {
  try {
    console.log("[DATA] 메타데이터 및 필터 로딩");
    const [metaRes, filtersRes, regionsRes] = await Promise.all([
      fetchJson("/api/metadata"),
      fetchJson("/api/filters"),
      fetchJson("/api/regions"),
    ]);

    APP.ready = Boolean(metaRes.data_ready);
    APP.presets = metaRes.data?.presets || {};
    APP.domains = metaRes.data?.domains || DOMAIN_LABELS;
    APP.regions = regionsRes.data?.regions || [];

    updateDataStatusUI();
    populateMigrationFilters(filtersRes.data || {});
    renderCompareRegionPool();
    populateRecommendPresets();
    buildWeightSliders();
    initMap();

    if (APP.ready) {
      await Promise.allSettled([loadMigrationView(), loadCorrelation(), loadDataManagementView()]);
    } else {
      await loadDataManagementView();
    }
  } catch (err) {
    console.error("[ERROR] 초기 데이터 로딩 실패:", err);
  }
}

function updateDataStatusUI() {
  const badge = document.getElementById("dataStatusBadge");
  const alertBox = document.getElementById("awaitingDataAlert");
  if (APP.ready) {
    badge.textContent = `공공데이터 연동 완료 (${APP.regions.length}개 지역)`;
    badge.className = "status-badge status-ok";
    alertBox.classList.add("hidden");
  } else {
    badge.textContent = "데이터 대기 중 (data/raw 비어 있음)";
    badge.className = "status-badge status-wait";
    alertBox.classList.remove("hidden");
  }
}

/* ==================== TAB 1: 청년 인구이동 ==================== */
function populateMigrationFilters(filters) {
  const yearSel = document.getElementById("migYear");
  const years = filters.years && filters.years.length ? filters.years : ["2025"];
  yearSel.innerHTML = years.map((y) => `<option value="${y}">${y}</option>`).join("");
  if (years.map(String).includes("2025")) yearSel.value = "2025";

  const regSel = document.getElementById("migRegion");
  regSel.innerHTML = `<option value="">전국 전체</option>` +
    APP.regions.map((r) => `<option value="${r.region_code}">${r.region_name}</option>`).join("");
}

function initMap() {
  const mapEl = document.getElementById("migrationMap");
  if (!mapEl || APP.map) return;
  APP.map = L.map("migrationMap", { zoomControl: true }).setView([36.35, 127.85], 6.4);
  L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
    attribution: "&copy; OpenStreetMap contributors",
    maxZoom: 14,
  }).addTo(APP.map);
  loadMapGeoJSON();
}

async function loadMapGeoJSON() {
  try {
    const res = await fetchJson("/api/map?level=sido");
    if (!res.ok) return;
    APP.geojson = res.data?.geojson || null;
    const regions = res.data?.regions || APP.regions || [];
    renderKoreaMap(regions);
  } catch (err) {
    console.error("[ERROR] 지도 렌더링 오류:", err);
  }
}

function renderKoreaMap(regions) {
  if (!APP.map || !regions) return;
  try {
    const regionMap = {};
    const regionByCode = {};
    regions.forEach((r) => {
      regionMap[r.region_name] = r;
      regionByCode[r.region_code] = r;
    });

    if (APP.geoLayer) APP.map.removeLayer(APP.geoLayer);

    if (APP.geojson) {
      APP.geoLayer = L.geoJSON(APP.geojson, {
        style: (feat) => {
          const code = feat.properties?.region_code || feat.properties?.adm_cd || "";
          const name = feat.properties?.adm_nm || feat.properties?.name || "";
          const reg = regionByCode[code] || regionMap[name];
          const net = reg?.total_net_migration;
          let fillColor = "#cbd5e1";
          if (net !== null && net !== undefined) {
            fillColor = net >= 0 ? "#2b6cb0" : "#e53e3e";
          }
          return { color: "#ffffff", weight: 1.5, fillColor, fillOpacity: 0.65 };
        },
        onEachFeature: (feat, layer) => {
          const code = feat.properties?.region_code || feat.properties?.adm_cd || "";
          const name = feat.properties?.adm_nm || feat.properties?.name || "지역";
          const reg = regionByCode[code] || regionMap[name];
          if (reg) {
            layer.bindTooltip(`${reg.region_name}: 순이동 ${fmtNum(reg.total_net_migration, "명")} (${fmtNum(reg.total_net_migration_rate, "‰")})`, { sticky: true });
          }
          layer.on("click", () => showMapDetail(reg, name));
        },
      }).addTo(APP.map);
      console.log("[MAP] SGIS 행정구역 GeoJSON 지도 렌더링 완료");
      return;
    }

    // GeoJSON 미제공 시 17개 시도 좌표 기반 인터랙티브 원형 마커 렌더링
    const markerGroup = L.layerGroup();
    regions.forEach((reg) => {
      if (reg.lat == null || reg.lng == null) return;
      const net = reg.total_net_migration ?? 0;
      const color = net >= 0 ? "#2b6cb0" : "#e53e3e";
      const radius = Math.max(8, Math.min(22, 8 + Math.sqrt(Math.abs(net)) / 25));
      const marker = L.circleMarker([reg.lat, reg.lng], {
        radius,
        color: "#ffffff",
        weight: 2,
        fillColor: color,
        fillOpacity: 0.78,
      });
      marker.bindTooltip(`${reg.region_name}: 순이동 ${fmtNum(reg.total_net_migration, "명")}`, { direction: "top" });
      marker.on("click", () => showMapDetail(reg, reg.region_name));
      markerGroup.addLayer(marker);
    });
    APP.geoLayer = markerGroup.addTo(APP.map);
    console.log("[MAP] 17개 시도 좌표 기반 마커 지도 렌더링 완료");
  } catch (err) {
    console.error("[ERROR] 지도 렌더링 오류:", err);
  }
}

function showMapDetail(reg, fallbackName) {
  const detail = document.getElementById("mapSelectedDetail");
  if (reg) {
    detail.innerHTML = `
      <strong>${reg.region_name}</strong> |
      순이동: ${fmtNum(reg.total_net_migration, "명")} (${fmtNum(reg.total_net_migration_rate, "‰")}) |
      청년 비중: ${fmtNum(reg.youth_pop_ratio, "%")} |
      신혼 소득 중앙값: ${fmtNum(reg.newlywed_income_median_man, "만원")} |
      주택 소유율: ${fmtNum(reg.newlywed_homeownership_pct, "%")} |
      소아과: ${fmtNum(reg.pediatrics_count, "개")} |
      교원1인당 학생: ${fmtNum(reg.students_per_teacher, "명")} |
      도시공원: ${fmtNum(reg.park_area_per_1k, "천㎡")}
    `;
  } else {
    detail.textContent = `${fallbackName} (세부 통계 데이터 대기 중)`;
  }
}

async function loadMigrationView() {
  console.log("[MIGRATION] 인구이동 분석 요청");
  const selectedYear = document.getElementById("migYear").value || "2025";
  const selectedRegion = document.getElementById("migRegion").value || "";
  const ageGroup = document.getElementById("migAgeGroup").value || "total";
  const payload = {
    year: selectedYear,
    region_code: selectedRegion,
    age_group: ageGroup,
  };
  const res = await fetchJson("/api/migration", { method: "POST", body: JSON.stringify(payload) });
  if (!res.ok || !res.data?.migration) return;

  const mig = res.data.migration;
  const ageFallback = Boolean(res.data.age_fallback_to_total);
  const kpi = res.data.kpi_summary || {};
  const yearRows = (mig.by_year && mig.by_year[selectedYear]) ? mig.by_year[selectedYear] : APP.regions;
  const filteredRows = selectedRegion ? yearRows.filter((r) => r.region_code === selectedRegion) : yearRows;

  const regionSubset = selectedRegion ? APP.regions.filter((r) => r.region_code === selectedRegion) : APP.regions;
  const regName = kpi.region_label || ((selectedRegion && regionSubset[0]?.region_name) ? regionSubset[0].region_name : "전국");

  const youthVal = kpi.youth_population ?? regionSubset.reduce((acc, r) => acc + (r.youth_population || 0), 0);
  const infantVal = kpi.infant_population ?? regionSubset.reduce((acc, r) => acc + (r.infant_population || 0), 0);
  const totalPopVal = kpi.total_population ?? regionSubset.reduce((acc, r) => acc + (r.total_population || 0), 0);
  const newlywedVal = kpi.newlywed_couples ?? regionSubset.reduce((acc, r) => acc + (r.newlywed_couples || 0), 0);

  const yrTag = (actualYr) => (actualYr ? ` (${actualYr})` : ` (${selectedYear})`);
  const youthLbl = document.getElementById("kpiYouthLabel");
  if (youthLbl) youthLbl.textContent = `${regName} 청년(19~34세) 인구${yrTag(kpi.youth_year)}`;
  document.getElementById("kpiYouthNet").textContent = fmtNum(youthVal, "명");

  const infantLbl = document.getElementById("kpiInfantLabel");
  if (infantLbl) infantLbl.textContent = `${regName} 영유아(0~5세) 인구${yrTag(kpi.infant_year)}`;
  const infantEl = document.getElementById("kpiInfantNet");
  if (infantEl) infantEl.textContent = fmtNum(infantVal, "명");

  const totalPopLbl = document.getElementById("kpiTotalPopLabel");
  if (totalPopLbl) totalPopLbl.textContent = `${regName} 주민등록인구${yrTag(kpi.total_pop_year)}`;
  const totalPopEl = document.getElementById("kpiTotalPop");
  if (totalPopEl) totalPopEl.textContent = fmtNum(totalPopVal, "명");

  const nwLbl = document.getElementById("kpiNewlywedLabel");
  if (nwLbl) nwLbl.textContent = `${regName} 신혼부부 수${yrTag(kpi.newlywed_year)}`;
  const nwEl = document.getElementById("kpiNewlywed");
  if (nwEl) nwEl.textContent = fmtNum(newlywedVal, "쌍");

  const effectiveAge = ageFallback ? "total" : ageGroup;
  const ageLabel = effectiveAge === "youth"
    ? "청년층(19~34세)"
    : (effectiveAge === "infant" ? "영유아(0~4세)" : (ageFallback ? `전체 연령 (${selectedYear} 월간은 연령별 미제공)` : "전체 연령"));
  const inLbl = document.getElementById("kpiTopInflowLabel");
  const outLbl = document.getElementById("kpiTopOutflowLabel");
  if (inLbl) inLbl.textContent = `${ageLabel} 순유입 최상위`;
  if (outLbl) outLbl.textContent = `${ageLabel} 순유출 최상위`;

  const validNet = yearRows.filter((r) => r.net_migration !== null && r.net_migration !== undefined);
  if (validNet.length) {
    const sorted = [...validNet].sort((a, b) => b.net_migration - a.net_migration);
    document.getElementById("kpiTopInflow").textContent = `${sorted[0].region_name} (${fmtNum(sorted[0].net_migration, "명")})`;
    const last = sorted[sorted.length - 1];
    document.getElementById("kpiTopOutflow").textContent = `${last.region_name} (${fmtNum(last.net_migration, "명")})`;
  }

  renderMigrationCharts(mig, filteredRows, yearRows, selectedRegion, ageFallback);
  renderTab1SummaryTable(regionSubset);
  // 지도도 선택 연도·지역에 맞춰 함께 갱신
  const mapSource = regionSubset.map((r) => {
    const yr = yearRows.find((y) => y.region_code === r.region_code);
    return yr ? { ...r, total_net_migration: yr.net_migration, total_net_migration_rate: yr.net_migration_rate } : r;
  });
  renderKoreaMap(mapSource);
}

function renderTab1SummaryTable(regions) {
  const el = document.getElementById("tab1SummaryTable");
  if (!el || !regions?.length) return;
  const sorted = [...regions].sort((a, b) => (b.total_net_migration ?? -9e9) - (a.total_net_migration ?? -9e9));
  el.innerHTML = `
    <table class="data-table">
      <thead>
        <tr>
          <th>시도</th><th>총인구</th><th>청년비중</th><th>총전입(2025)</th><th>총전출(2025)</th><th>순이동(2025)</th><th>순이동률</th>
          <th>신혼부부수</th><th>소득중앙값</th><th>주택소유율</th><th>대표전세중앙값</th>
          <th>소아과수</th><th>교원1인당학생</th><th>도시공원(천명당)</th><th>어린이사고(만명당)</th>
        </tr>
      </thead>
      <tbody>
        ${sorted.map((r) => {
          const net = r.total_net_migration;
          const netColor = net > 0 ? "#1d4ed8" : net < 0 ? "#dc2626" : "inherit";
          const netText = net !== null && net !== undefined ? `${net > 0 ? "+" : ""}${fmtNum(net, "명")}` : "-";
          return `
          <tr>
            <td><strong>${r.region_name}</strong></td>
            <td>${fmtNum(r.total_population, "명")}</td>
            <td>${fmtNum(r.youth_pop_ratio, "%")}</td>
            <td>${fmtNum(r.total_inflow, "명")}</td>
            <td>${fmtNum(r.total_outflow, "명")}</td>
            <td style="color:${netColor}; font-weight:700;">${netText}</td>
            <td>${fmtNum(r.total_net_migration_rate, "‰")}</td>
            <td>${fmtNum(r.newlywed_couples, "쌍")}</td>
            <td>${fmtNum(r.newlywed_income_median_man, "만")}</td>
            <td>${fmtNum(r.newlywed_homeownership_pct, "%")}</td>
            <td>${fmtNum(r.apt_jeonse_median_man, "만")}</td>
            <td>${fmtNum(r.pediatrics_count, "개")}</td>
            <td>${fmtNum(r.students_per_teacher, "명")}</td>
            <td>${fmtNum(r.park_area_per_1k, "천㎡")}</td>
            <td>${fmtNum(r.child_traffic_accidents_per_10k, "건")}</td>
          </tr>
        `;
        }).join("")}
      </tbody>
    </table>
  `;
}

function renderMigrationCharts(mig, filteredRows, allYearRows, selectedRegion = "", ageFallback = false) {
  console.log("[CHART] 인구이동 차트 업데이트");
  // 1. 순이동률 순위 (지역 필터 반영)
  const sortedRate = [...filteredRows]
    .filter((r) => r.net_migration_rate !== null && r.net_migration_rate !== undefined)
    .sort((a, b) => b.net_migration_rate - a.net_migration_rate);

  const selectedYear = document.getElementById("migYear")?.value || "2025";
  const ageGrp = document.getElementById("migAgeGroup")?.value || "total";
  const effectiveAge = ageFallback ? "total" : ageGrp;
  const ageLabel = effectiveAge === "youth"
    ? "청년층(19~34세)"
    : (effectiveAge === "infant" ? "영유아(0~4세)" : (ageFallback ? `전체 연령 (${selectedYear} 월간은 연령별 미제공)` : "전체 연령"));
  const nrTitleEl = document.getElementById("netRateChartTitle");

  destroyChart("netRate");
  if (selectedRegion && mig.by_year) {
    const years = Object.keys(mig.by_year).sort();
    const series = years
      .map((yr) => {
        const found = (mig.by_year[yr] || []).find((r) => r.region_code === selectedRegion);
        return found && found.net_migration_rate !== null && found.net_migration_rate !== undefined
          ? { year: yr, rate: found.net_migration_rate, net: found.net_migration, name: found.region_name }
          : null;
      })
      .filter(Boolean);
    const regName = series[0]?.name || APP.regions.find((r) => r.region_code === selectedRegion)?.region_name || "선택 지역";
    if (nrTitleEl) nrTitleEl.textContent = `${regName} ${ageLabel} 연도별 순이동률 추이 (천명당, ‰)`;
    const fmtNet = (n) => (n !== null && n !== undefined ? `${n >= 0 ? "+" : ""}${Math.round(n).toLocaleString()}명` : "-");
    APP.charts.netRate = new Chart(document.getElementById("chartNetRate"), {
      type: "bar",
      data: {
        labels: series.map((s) => [formatPeriodLabel(s.year), fmtNet(s.net)]),
        datasets: [{
          label: `${regName} ${ageLabel} 순이동률 (‰) / 순이동 (명)`,
          data: series.map((s) => s.rate),
          backgroundColor: series.map((s) => {
            const pos = s.rate >= 0;
            if (s.year === selectedYear) return pos ? "#1d4ed8" : "#dc2626";
            return pos ? "rgba(43, 108, 176, 0.45)" : "rgba(229, 62, 62, 0.45)";
          }),
          borderColor: series.map((s) => (s.year === selectedYear ? "#0f172a" : "transparent")),
          borderWidth: series.map((s) => (s.year === selectedYear ? 1.5 : 0)),
          borderRadius: 6,
          maxBarThickness: 36,
        }],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          legend: { display: true },
          tooltip: {
            callbacks: {
              label: (ctx) => {
                const item = series[ctx.dataIndex];
                if (!item) return "";
                const rSign = item.rate >= 0 ? "+" : "";
                return `순이동률: ${rSign}${item.rate}‰ | 순이동: ${fmtNet(item.net)}`;
              },
            },
          },
        },
        scales: {
          x: { ticks: { font: { size: 10 }, maxRotation: 0 } },
          y: { grid: { color: "rgba(148,163,184,0.2)" } },
        },
      },
    });
  } else {
    if (nrTitleEl) nrTitleEl.textContent = `지역별 ${ageLabel} 순이동률 순위 (천명당, ‰)`;
    const isMobile = window.innerWidth <= 640;
    const fmtNetFull = (n) => (n !== null && n !== undefined ? `${n >= 0 ? "+" : ""}${Math.round(n).toLocaleString()}명` : "-");
    const fmtNetCompact = (n) => {
      if (n === null || n === undefined) return "-";
      const sign = n >= 0 ? "+" : "-";
      const abs = Math.abs(n);
      if (abs >= 10000) return `${sign}${(abs / 10000).toFixed(1)}만`;
      return `${sign}${Math.round(abs).toLocaleString()}`;
    };
    APP.charts.netRate = new Chart(document.getElementById("chartNetRate"), {
      type: "bar",
      data: {
        labels: sortedRate.map((r) => isMobile
          ? `${r.short_name || r.region_name} (${fmtNetCompact(r.net_migration)})`
          : `${r.region_name} (${fmtNetFull(r.net_migration)})`),
        datasets: [{
          label: `${ageLabel} 순이동률 (천명당, ‰)`,
          data: sortedRate.map((r) => r.net_migration_rate),
          backgroundColor: sortedRate.map((r) => (r.net_migration_rate >= 0 ? "#2b6cb0" : "#e53e3e")),
          borderRadius: 5,
          barPercentage: 0.72,
        }],
      },
      options: {
        indexAxis: "y",
        responsive: true,
        maintainAspectRatio: false,
        plugins: {
          tooltip: {
            callbacks: {
              label: (ctx) => {
                const r = sortedRate[ctx.dataIndex];
                if (!r) return "";
                const rSign = r.net_migration_rate >= 0 ? "+" : "";
                return `순이동률: ${rSign}${r.net_migration_rate}‰ | 순이동: ${fmtNetFull(r.net_migration)}`;
              },
            },
          },
        },
        scales: {
          y: { ticks: { autoSkip: false, font: { size: isMobile ? 10 : 11 } } },
          x: { grid: { color: "rgba(148,163,184,0.2)" } },
        },
      },
    });
  }

  // 2. 연도별 청년(19~34세) · 영유아(0~5세) 인구 추이 (지역 선택 시 해당 시도 추이 표시)
  const selRegObj = selectedRegion ? APP.regions.find((r) => r.region_code === selectedRegion) : null;
  if (selRegObj && selRegObj.population_series) {
    const yrs = Object.keys(selRegObj.population_series).sort();
    destroyChart("migTrend");
    APP.charts.migTrend = new Chart(document.getElementById("chartMigTrend"), {
      type: "line",
      data: {
        labels: yrs,
        datasets: [
          {
            label: `${selRegObj.region_name} 청년 인구(19~34세, 만명)`,
            data: yrs.map((y) => selRegObj.population_series[y]?.youth_19_34 ? +(selRegObj.population_series[y].youth_19_34 / 10000).toFixed(1) : null),
            borderColor: "#1b365d",
            tension: 0.25,
          },
          {
            label: `${selRegObj.region_name} 영유아 인구(0~5세, 만명)`,
            data: yrs.map((y) => selRegObj.population_series[y]?.infant_0_5 ? +(selRegObj.population_series[y].infant_0_5 / 10000).toFixed(1) : null),
            borderColor: "#3a7d6b",
            tension: 0.25,
          },
        ],
      },
      options: { responsive: true, maintainAspectRatio: false },
    });
  } else if (mig.national_trend && mig.national_trend.length) {
    destroyChart("migTrend");
    APP.charts.migTrend = new Chart(document.getElementById("chartMigTrend"), {
      type: "line",
      data: {
        labels: mig.national_trend.map((t) => t.year),
        datasets: [
          {
            label: "전국 청년 인구(19~34세, 만명)",
            data: mig.national_trend.map((t) => t.youth_population ? +(t.youth_population / 10000).toFixed(1) : null),
            borderColor: "#1b365d",
            tension: 0.25,
          },
          {
            label: "전국 영유아 인구(0~5세, 만명)",
            data: mig.national_trend.map((t) => t.infant_population ? +(t.infant_population / 10000).toFixed(1) : null),
            borderColor: "#3a7d6b",
            tension: 0.25,
          },
        ],
      },
      options: { responsive: true, maintainAspectRatio: false },
    });
  }

  // 3. 전입·전출 막대 (단일 지역 선택 시 연도별 추이로 표시해 막대 비대화 방지)
  destroyChart("inOut");
  if (selectedRegion && mig.by_year) {
    const years = Object.keys(mig.by_year).sort();
    const inOutSeries = years
      .map((yr) => {
        const found = (mig.by_year[yr] || []).find((r) => r.region_code === selectedRegion);
        return found ? { year: yr, inflow: found.inflow, outflow: found.outflow } : null;
      })
      .filter(Boolean);
    APP.charts.inOut = new Chart(document.getElementById("chartInOut"), {
      type: "bar",
      data: {
        labels: inOutSeries.map((s) => formatPeriodLabel(s.year)),
        datasets: [
          { label: "총전입(명)", data: inOutSeries.map((s) => s.inflow), backgroundColor: "#3a7d6b", borderRadius: 5, maxBarThickness: 28 },
          { label: "총전출(명)", data: inOutSeries.map((s) => s.outflow), backgroundColor: "#a0aec0", borderRadius: 5, maxBarThickness: 28 },
        ],
      },
      options: { responsive: true, maintainAspectRatio: false },
    });
  } else {
    const sortedRows = [...filteredRows].sort((a, b) => (b.inflow ?? 0) - (a.inflow ?? 0));
    APP.charts.inOut = new Chart(document.getElementById("chartInOut"), {
      type: "bar",
      data: {
        labels: sortedRows.map((r) => r.region_name),
        datasets: [
          { label: "총전입(명)", data: sortedRows.map((r) => r.inflow), backgroundColor: "#3a7d6b", borderRadius: 4, maxBarThickness: 32 },
          { label: "총전출(명)", data: sortedRows.map((r) => r.outflow), backgroundColor: "#a0aec0", borderRadius: 4, maxBarThickness: 32 },
        ],
      },
      options: {
        responsive: true,
        maintainAspectRatio: false,
        scales: { x: { ticks: { autoSkip: false, font: { size: 10 }, maxRotation: 45 } } },
      },
    });
  }

  // 4. 신혼부부 소득구간별 평균 출생아 수 추이 (2015~2024)
  const ib = mig.income_births_trend;
  if (ib && ib["합계"]) {
    const years = Object.keys(ib["합계"]).sort();
    const targetBrackets = [
      "합계",
      "1,000~3,000만원 미만",
      "3,000~5,000만원 미만",
      "5,000~7,000만원 미만",
      "7,000~10,000만원 미만",
      "10,000만원이상",
    ].filter((k) => ib[k]);
    destroyChart("reason");
    APP.charts.reason = new Chart(document.getElementById("chartReason"), {
      type: "line",
      data: {
        labels: years,
        datasets: targetBrackets.map((b, idx) => ({
          label: b === "합계" ? "전체 평균 출생아 수" : b,
          data: years.map((y) => ib[b][y]?.avg_births ?? null),
          borderColor: PALETTE[idx % PALETTE.length],
          tension: 0.25,
        })),
      },
      options: { responsive: true, maintainAspectRatio: false },
    });
  }
}

async function loadCorrelation() {
  const yKey = document.getElementById("corrMetricSelect").value;
  const res = await fetchJson("/api/correlation", {
    method: "POST",
    body: JSON.stringify({ x_key: "youth_20_34_net_migration_rate", y_key: yKey }),
  });
  const summaryEl = document.getElementById("corrSummary");
  if (!res.ok || !res.data?.points) {
    summaryEl.textContent = res.error || "상관관계 데이터를 불러올 수 없습니다.";
    return;
  }
  const d = res.data;
  const ySel = document.getElementById("corrMetricSelect");
  const yLabel = ySel ? ySel.options[ySel.selectedIndex].text : "선택 지표";
  const rDisp = d.pearson_r !== null && d.pearson_r !== undefined ? d.pearson_r.toFixed(3) : "-";
  const pDisp = d.pearson_p !== null && d.pearson_p !== undefined ? d.pearson_p.toFixed(3) : "-";
  const spDisp = d.spearman_r !== null && d.spearman_r !== undefined ? d.spearman_r.toFixed(3) : "-";
  const rAbs = Math.abs(d.pearson_r ?? 0);
  const strengthText = (d.pearson_p ?? 1) < 0.05
    ? `${(d.pearson_r ?? 0) >= 0 ? "뚜렷한 양(+)의" : "뚜렷한 음(-)의"} 상관관계`
    : (rAbs >= 0.3 ? "약한 경향 (통계적 유의성 부족)" : "뚜렷한 직선 관계 없음");
  summaryEl.textContent = `${strengthText} | 상관계수 r = ${rDisp} (p=${pDisp}), Spearman ρ = ${spDisp}, n = ${d.n}`;

  const metricHints = {
    newlywed_income_median_man: "초혼 신혼부부 가구의 연간 소득 중앙값(만원, KOSIS 2024)으로, 지역별 가계 소득 수준을 나타냅니다.",
    newlywed_7yr_income_growth_2019_2024_pct: "2019~2024년 7년 이내 신혼부부 소득 중앙값 증가율(%, KOSIS)로, 최근 5년간 소득 성장세를 나타냅니다.",
    newlywed_homeownership_pct: "초혼 신혼부부 중 주택을 소유한 가구 비율(%, KOSIS 2024)입니다(집값이 높은 수도권은 낮고 지방은 높은 경향).",
    newlywed_homeownership_change_2015_2024_pp: "2015~2024년 신혼부부 주택 소유율 변화폭(%p, KOSIS)으로, 장기 내집마련 여건 변화를 보여줍니다.",
    housing_asset_under_300m_pct: "7년 이내 신혼부부 중 주택자산 가액 3억 원 이하 비중(%, KOSIS 2024)으로, 초기 자금 진입 여지를 나타냅니다.",
    apt_jeonse_median_man: "시도별 대표 아파트 전세가격(만원, 국토부·한국부동산원)으로, 전세 주거비 부담 수준을 나타냅니다.",
    pediatrics_per_10k_children: "0~17세 아동 1만 명당 소아청소년과 의원 수(개, 심평원·KOSIS 2026)로, 소아 의료 접근성을 나타냅니다.",
    students_per_teacher: "교원 1인당 학생 수(명, KOSIS 2025)로, 숫자가 낮을수록 교육 여건이 쾌적함을 뜻합니다.",
    park_area_per_1k: "인구 1,000명당 도시공원 조성면적(천㎡, KOSIS 2025)으로, 녹지·생활 쾌적성을 나타냅니다.",
    traffic_accidents_per_1k_cars: "자동차 1,000대당 교통사고 발생건수(건, KOSIS 2025)로, 숫자가 낮을수록 교통 안전성이 높습니다.",
    newlywed_avg_births: "초혼 신혼부부 평균 출생아 수(명, KOSIS 2024)로, 지역별 출산 수준을 보여줍니다.",
    newlywed_dual_income_pct: "초혼 신혼부부 중 맞벌이 가구 비율(%, KOSIS 2024)로, 경제활동 참여 및 보육 수요를 보여줍니다.",
    youth_pop_ratio: "전체 주민등록인구 대비 청년(19~34세) 인구 비중(%, 행안부 2025)으로, 청년층 밀집도를 나타냅니다.",
  };

  const guideEl = document.getElementById("corrDetailGuide");
  if (guideEl) {
    const rVal = d.pearson_r ?? 0;
    const pVal = d.pearson_p ?? 1;
    let meaning = "";
    if (pVal < 0.05) {
      meaning = rVal >= 0
        ? `통계적으로 유의한 <strong>양(+)의 상관관계</strong>가 나타나, 순유입률이 높은 지역일수록 <strong>${yLabel}</strong>도 높은 경향을 보입니다.`
        : `통계적으로 유의한 <strong>음(-)의 상관관계</strong>가 나타나, 순유입률이 높은 지역일수록 <strong>${yLabel}</strong>는 낮은 경향을 보입니다.`;
    } else {
      meaning = `유의수준 5%(p &lt; 0.05) 기준으로 <strong>${yLabel}</strong> 단일 지표만으로는 청년층(19~34세) 순이동률과 뚜렷한 직선형 상관관계가 확인되지 않습니다 (여러 정주·고용·주거 요인이 복합 작용).`;
    }
    const pts = (d.points || []).slice().sort((a, b) => b.y - a.y);
    const extremeNote = pts.length >= 2
      ? ` (최고: <strong>${pts[0].region_name}</strong> ${pts[0].y}, 최저: <strong>${pts[pts.length - 1].region_name}</strong> ${pts[pts.length - 1].y})`
      : "";
    guideEl.innerHTML = `
      <div><strong>선택 지표 설명:</strong> ${metricHints[yKey] || yLabel}${extremeNote}</div>
      <div style="margin-top:4px;"><strong>이 그래프가 말하는 내용:</strong> 점들이 오른쪽 위로 향하면 양(+)의 관계, 오른쪽 아래로 향하면 음(-)의 관계입니다. ${meaning}</div>
      <div style="margin-top:4px;"><strong>가로축(X축 · 열):</strong> 청년층(19~34세) 순이동률(‰) = (청년 전입 − 청년 전출) ÷ 청년 인구 × 1,000 (0 이상 순유입 / 0 미만 순유출) &nbsp;|&nbsp; <strong>세로축(Y축 · 행):</strong> ${yLabel} &nbsp;|&nbsp; <strong>각 점:</strong> 전국 17개 시·도 각각 1개</div>
    `;
  }

  const shortRegionName = (nm) => {
    const map = {
      "서울특별시": "서울", "부산광역시": "부산", "대구광역시": "대구", "인천광역시": "인천",
      "광주광역시": "광주", "대전광역시": "대전", "울산광역시": "울산", "세종특별자치시": "세종",
      "경기도": "경기", "강원특별자치도": "강원", "충청북도": "충북", "충청남도": "충남",
      "전북특별자치도": "전북", "전라남도": "전남", "경상북도": "경북", "경상남도": "경남",
      "제주특별자치도": "제주",
    };
    return map[nm] || nm;
  };
  const inflowPts = d.points.filter((p) => p.x >= 0).map((p) => ({ x: p.x, y: p.y, label: p.region_name, shortLabel: shortRegionName(p.region_name) }));
  const outflowPts = d.points.filter((p) => p.x < 0).map((p) => ({ x: p.x, y: p.y, label: p.region_name, shortLabel: shortRegionName(p.region_name) }));

  const scatterRegionLabelsPlugin = {
    id: "scatterRegionLabels",
    afterDatasetsDraw(chart) {
      const { ctx, chartArea, scales } = chart;
      ctx.save();
      // 0 기준선 (순유입/순유출 경계)
      if (scales.x && scales.x.min <= 0 && scales.x.max >= 0) {
        const x0 = scales.x.getPixelForValue(0);
        ctx.beginPath();
        ctx.setLineDash([4, 4]);
        ctx.strokeStyle = "rgba(100, 116, 139, 0.5)";
        ctx.lineWidth = 1.2;
        ctx.moveTo(x0, chartArea.top);
        ctx.lineTo(x0, chartArea.bottom);
        ctx.stroke();
        ctx.setLineDash([]);
      }
      // 각 점 위에 지역명 라벨 표기
      ctx.font = "600 11px 'Noto Sans KR', sans-serif";
      ctx.textAlign = "center";
      ctx.textBaseline = "bottom";
      chart.data.datasets.forEach((ds, dsIdx) => {
        if (ds.type === "line") return;
        const meta = chart.getDatasetMeta(dsIdx);
        meta.data.forEach((pt, i) => {
          const raw = ds.data[i];
          if (!raw) return;
          const lbl = raw.shortLabel || raw.label;
          if (!lbl) return;
          const x = pt.x;
          const y = pt.y - 8;
          ctx.fillStyle = "rgba(255, 255, 255, 0.85)";
          const w = ctx.measureText(lbl).width + 4;
          ctx.fillRect(x - w / 2, Math.max(chartArea.top + 1, y - 12), w, 13);
          ctx.fillStyle = dsIdx === 0 ? "#1D4ED8" : "#BE123C";
          ctx.fillText(lbl, x, Math.max(chartArea.top + 13, y));
        });
      });
      ctx.restore();
    },
  };

  const ptsAll = d.points || [];
  let trendDataset = null;
  if (ptsAll.length >= 2) {
    const meanX = ptsAll.reduce((s, p) => s + p.x, 0) / ptsAll.length;
    const meanY = ptsAll.reduce((s, p) => s + p.y, 0) / ptsAll.length;
    const num = ptsAll.reduce((s, p) => s + (p.x - meanX) * (p.y - meanY), 0);
    const den = ptsAll.reduce((s, p) => s + (p.x - meanX) ** 2, 0);
    if (den > 0) {
      const slope = num / den;
      const intercept = meanY - slope * meanX;
      const minX = Math.min(...ptsAll.map((p) => p.x));
      const maxX = Math.max(...ptsAll.map((p) => p.x));
      trendDataset = {
        type: "line",
        label: `추세선 (r = ${rDisp})`,
        data: [
          { x: minX, y: +(slope * minX + intercept).toFixed(2) },
          { x: maxX, y: +(slope * maxX + intercept).toFixed(2) },
        ],
        borderColor: "#7c3aed",
        borderWidth: 2.2,
        borderDash: [6, 4],
        pointRadius: 0,
        fill: false,
      };
    }
  }

  const corrDatasets = [
    {
      label: "순유입 지역 (+)",
      data: inflowPts,
      backgroundColor: "#2563EB",
      borderColor: "#ffffff",
      borderWidth: 1.5,
      pointRadius: 6.5,
      pointHoverRadius: 8.5,
    },
    {
      label: "순유출 지역 (-)",
      data: outflowPts,
      backgroundColor: "#E11D48",
      borderColor: "#ffffff",
      borderWidth: 1.5,
      pointRadius: 6.5,
      pointHoverRadius: 8.5,
    },
  ];
  if (trendDataset) corrDatasets.push(trendDataset);

  destroyChart("correlation");
  APP.charts.correlation = new Chart(document.getElementById("chartCorrelation"), {
    type: "scatter",
    data: { datasets: corrDatasets },
    plugins: [scatterRegionLabelsPlugin],
    options: {
      responsive: true,
      maintainAspectRatio: false,
      layout: { padding: { top: 18, right: 14 } },
      scales: {
        x: { title: { display: true, text: "가로축(X): 청년층(19~34세) 순이동률 (‰)" } },
        y: { title: { display: true, text: `세로축(Y): ${yLabel}` } },
      },
      plugins: {
        tooltip: {
          callbacks: {
            label: (ctx) => {
              if (ctx.dataset.type === "line") return ctx.dataset.label;
              return `${ctx.raw.label}: (청년 순이동률 ${ctx.raw.x}‰, ${ctx.raw.y})`;
            },
          },
        },
      },
    },
  });
}

/* ==================== TAB 2: 지역별 비교 ==================== */
function renderCompareRegionPool() {
  const pool = document.getElementById("compareRegionPool");
  const q = (document.getElementById("compareSearch").value || "").trim();
  const filtered = APP.regions.filter((r) => !q || r.region_name.includes(q));
  if (!filtered.length) {
    pool.innerHTML = `<span class="muted-note">표시할 지역이 없습니다.</span>`;
    return;
  }
  pool.innerHTML = filtered.map((r) => {
    const sel = APP.selectedCompareCodes.includes(r.region_code) ? "selected" : "";
    return `<button type="button" class="region-chip ${sel}" data-code="${r.region_code}">${r.region_name}</button>`;
  }).join("");

  pool.querySelectorAll(".region-chip").forEach((chip) => {
    chip.addEventListener("click", () => {
      const code = chip.dataset.code;
      if (APP.selectedCompareCodes.includes(code)) {
        APP.selectedCompareCodes = APP.selectedCompareCodes.filter((c) => c !== code);
      } else if (APP.selectedCompareCodes.length < 5) {
        APP.selectedCompareCodes.push(code);
      } else {
        showBanner("compareError", "최대 5개 지역까지 선택할 수 있습니다.");
        return;
      }
      hideBanner("compareError");
      renderCompareRegionPool();
    });
    if (chip.classList.contains("selected")) {
      chip.addEventListener("mouseenter", () => highlightCompareRadar(chip.textContent.trim()));
      chip.addEventListener("mouseleave", () => highlightCompareRadar(null));
    }
  });
}

function highlightCompareRadar(targetLabelOrIdx, chart = APP.charts.compareRadar) {
  if (!chart || !chart.data?.datasets?.length) return;
  const datasets = chart.data.datasets;
  datasets.forEach((ds, idx) => {
    const col = ds._baseColor || PALETTE[idx % PALETTE.length];
    ds._baseColor = col;
    if (targetLabelOrIdx === null || targetLabelOrIdx === undefined) {
      ds.borderColor = col;
      ds.backgroundColor = col + "1F";
      ds.borderWidth = 2.8;
      ds.pointRadius = 4.5;
      ds.pointBackgroundColor = col;
    } else {
      const isMatch = typeof targetLabelOrIdx === "number" ? idx === targetLabelOrIdx : ds.label === targetLabelOrIdx;
      ds.borderColor = isMatch ? col : col + "33";
      ds.backgroundColor = isMatch ? col + "4D" : col + "08";
      ds.borderWidth = isMatch ? 4.5 : 1.2;
      ds.pointRadius = isMatch ? 6.5 : 2;
      ds.pointBackgroundColor = isMatch ? col : col + "44";
    }
  });
  chart.update("none");
}

async function runRegionCompare() {
  console.log("[COMPARE] 지역 비교 요청:", APP.selectedCompareCodes);
  const res = await fetchJson("/api/region/compare", {
    method: "POST",
    body: JSON.stringify({ region_codes: APP.selectedCompareCodes }),
  });
  if (!res.ok) {
    showBanner("compareError", res.error || "지역 비교 중 오류가 발생했습니다.");
    return;
  }
  hideBanner("compareError");
  const compared = res.data.compared || [];
  renderCompareCharts(compared);
  renderScoreAudit(compared);
  renderCompareTable(compared);
  renderCompareCards(compared);
  appendCalcLogs("지역 비교", res.data.calc_logs || []);
  scrollToElementWithNavOffset("compareResultsStart");
}

function renderScoreAudit(compared) {
  const el = document.getElementById("scoreAuditContainer");
  if (!el) return;
  if (!compared?.length) {
    el.innerHTML = `<p class="muted-note">비교할 지역이 없습니다.</p>`;
    return;
  }
  const btn = document.getElementById("btnToggleScoreAudit");
  if (btn && !btn.dataset.bound) {
    btn.dataset.bound = "1";
    btn.addEventListener("click", () => el.classList.toggle("hidden"));
  }
  el.innerHTML = compared.map((c) => `
    <div style="margin-bottom: 18px;">
      <h4 style="margin: 8px 0; color: var(--navy);">${c.region_name} (데이터 충족률: ${c.data_coverage_pct}%)</h4>
      <table class="data-table">
        <thead>
          <tr>
            <th>분야</th><th>세부지표(원자료 명칭)</th><th>공식 출처</th><th>기준연도</th>
            <th>관측값</th><th>방향</th><th>기준지역</th><th>최솟값~최댓값</th>
            <th>정규화 점수</th><th>세부가중치</th><th>분야 최종점수</th><th>상태</th>
          </tr>
        </thead>
        <tbody>
          ${(c.score_breakdown || []).map((dom) =>
            (dom.metrics || []).map((m, idx) => `
              <tr>
                ${idx === 0 ? `<td rowspan="${dom.metrics.length}"><strong>${dom.domain_label}</strong></td>` : ""}
                <td>${m.label}<br><span class="muted-note">${m.raw_name}</span></td>
                <td>${m.source}</td>
                <td>${m.year}</td>
                <td>${m.observed_value != null ? `${m.observed_value.toLocaleString()} ${m.unit}` : "-"}</td>
                <td>${m.direction_label}</td>
                <td>${m.baseline_scope}</td>
                <td>${m.min_val != null ? `${m.min_val.toLocaleString()} ~ ${m.max_val.toLocaleString()}` : "-"}</td>
                <td><strong>${m.normalized_score != null ? `${m.normalized_score}점` : "-"}</strong></td>
                <td>${m.sub_weight_pct}%</td>
                ${idx === 0 ? `<td rowspan="${dom.metrics.length}"><strong>${dom.domain_score != null ? `${dom.domain_score}점` : "평가 불가"}</strong></td>` : ""}
                <td>${m.missing ? "누락" : "정상"}</td>
              </tr>
            `).join("")
          ).join("")}
        </tbody>
      </table>
    </div>
  `).join("");
}

function renderCompareCharts(compared) {
  console.log("[CHART] 지역 비교 차트 업데이트");
  destroyChart("compareRadar");
  APP.charts.compareRadar = new Chart(document.getElementById("chartCompareRadar"), {
    type: "radar",
    data: {
      labels: DOMAIN_ORDER.map((d) => DOMAIN_LABELS[d]),
      datasets: compared.map((c, idx) => {
        const col = PALETTE[idx % PALETTE.length];
        return {
          label: c.region_name,
          data: DOMAIN_ORDER.map((d) => c.domain_scores[d] ?? 0),
          borderColor: col,
          backgroundColor: col + "1F",
          borderWidth: 2.8,
          pointBackgroundColor: col,
          pointBorderColor: "#ffffff",
          pointBorderWidth: 1.5,
          pointRadius: 4.5,
          pointHoverRadius: 6.5,
        };
      }),
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      scales: {
        r: {
          min: 0,
          max: 100,
          ticks: { stepSize: 20, backdropColor: "rgba(255,255,255,0.85)" },
          pointLabels: { font: { size: 12, weight: "600" }, color: "#1e293b" },
        },
      },
      plugins: {
        legend: {
          onHover: (e, legendItem, legend) => {
            if (e?.native?.target) e.native.target.style.cursor = "pointer";
            highlightCompareRadar(legendItem.datasetIndex, legend?.chart);
          },
          onLeave: (e, _legendItem, legend) => {
            if (e?.native?.target) e.native.target.style.cursor = "default";
            highlightCompareRadar(null, legend?.chart);
          },
        },
      },
    },
  });

  const reasonEl = document.getElementById("radarReasonSummary");
  if (reasonEl) {
    const lines = compared.map((c) => {
      const doms = (c.score_breakdown || []).filter((d) => d.domain_score != null);
      const sorted = [...doms].sort((a, b) => b.domain_score - a.domain_score);
      const best = sorted[0];
      const worst = sorted[sorted.length - 1];
      const fmtDomReason = (d) => {
        if (!d) return "-";
        const m = d.metrics?.[0];
        const obs = m && m.observed_value != null ? ` (${m.label}: ${m.observed_value.toLocaleString()}${m.unit})` : "";
        return `${d.domain_label} ${d.domain_score}점${obs}`;
      };
      return `<div><strong>${c.region_name}</strong> — ▲ 최고: ${fmtDomReason(best)} · ▼ 최저: ${fmtDomReason(worst)}</div>`;
    });
    reasonEl.innerHTML = `
      <div style="margin-bottom:4px;"><strong>📌 점수 산출 요약:</strong> 전국 17개 시도 평균=50점 기준 <code>T = 50 + 12×Z</code> (15~90점, 인구 보정 비율 지표 사용 · 상세 수치는 아래 산출 근거 표 참조)</div>
      ${lines.join("")}
    `;
  }

  destroyChart("compareHousing");
  APP.charts.compareHousing = new Chart(document.getElementById("chartCompareHousing"), {
    type: "bar",
    data: {
      labels: compared.map((c) => c.region_name),
      datasets: [
        { label: "신혼부부 주택 소유율(%)", data: compared.map((c) => c.raw.newlywed_homeownership_pct), backgroundColor: "#1b365d" },
        { label: "3억원 이하 주택 비중(%)", data: compared.map((c) => c.raw.housing_asset_under_300m_pct), backgroundColor: "#3a7d6b" },
      ],
    },
    options: { indexAxis: "y", responsive: true, maintainAspectRatio: false },
  });
}

function renderCompareTable(compared) {
  const table = document.getElementById("compareTable");
  const head = `<tr><th>비교 지표</th>${compared.map((c) => `<th>${c.region_name}</th>`).join("")}</tr>`;
  const rowsSpec = [
    ["데이터 충족률(%)", (c) => fmtNum(c.data_coverage_pct, "%")],
    ["[주거] 주택종합 평균 전세가격", (c) => fmtNum(c.raw.reb_total_jeonse_man, "만원")],
    ["[주거] 주택종합 평균 월세가격", (c) => fmtNum(c.raw.reb_total_wolse_man, "만원")],
    ["[주거] 비노후(30년 미만) 주택 비율(2024)", (c) => fmtNum(c.raw.non_old_housing_pct, "%")],
    ["[주거] 아파트 전세 중위가격(참고)", (c) => fmtNum(c.raw.apt_jeonse_median_man, "만원")],
    ["[주거] 3억원 이하 주택 비중", (c) => fmtNum(c.raw.housing_asset_under_300m_pct, "%")],
    ["[육아] 영유아 천명당 어린이집 수", (c) => fmtNum(c.raw.daycare_per_1k_infants, "개")],
    ["[육아] 생활권 10㎢당 어린이집 밀집도", (c) => fmtNum(c.raw.daycare_per_10km2, "개")],
    ["[육아] 영유아 천명당 유치원 수(2024)", (c) => fmtNum(c.raw.kindergartens_per_1k_infants, "개")],
    ["[육아] 생활권 10㎢당 유치원 밀집도", (c) => fmtNum(c.raw.kindergartens_per_10km2, "개")],
    ["[육아] 영유아 만명당 육아종합지원센터", (c) => fmtNum(c.raw.childcare_centers_per_10k_infants, "개")],
    ["[교육] 면적 10㎢당 학교 밀집도", (c) => fmtNum(c.raw.schools_per_10km2, "개")],
    ["[교육] 학급당 학생 수", (c) => fmtNum(c.raw.students_per_class, "명")],
    ["[교육] 학령인구 천명당 사설학원 수(2024)", (c) => fmtNum(c.raw.academies_per_1k_students, "개")],
    ["[교육] 초·중·고 사교육 참여율(2024)", (c) => fmtNum(c.raw.private_edu_participation_pct, "%")],
    ["[의료] 인구 천명당 의료기관 병상수(2024)", (c) => fmtNum(c.raw.beds_per_1k, "병상")],
    ["[의료] 인구 만명당 전체 의원 수(2024)", (c) => fmtNum(c.raw.clinics_per_10k, "개")],
    ["[의료] 아동 만명당 소아청소년과(2024)", (c) => fmtNum(c.raw.pediatrics_per_10k_children, "개")],
    ["[경제] 신혼부부 소득 중앙값(2024)", (c) => fmtNum(c.raw.newlywed_income_median_man, "만원")],
    ["[경제] 15~64세 고용률(2024)", (c) => fmtNum(c.raw.employment_rate, "%")],
    ["[경제] 소비자물가지수(2020=100, 2024)", (c) => fmtNum(c.raw.cpi_index, "")],
    ["[생활] 인구 천명당 도시공원면적", (c) => fmtNum(c.raw.park_area_per_1k, "천㎡")],
    ["[생활] 생활권 10㎢당 공공도서관 밀집도", (c) => fmtNum(c.raw.libraries_per_10km2, "개")],
    ["[생활] 10분 이내 대중교통 접근 비율(2024)", (c) => fmtNum(c.raw.transit_within_10m_pct, "%")],
    ["[생활] 1인당 대형소매점(백화점·마트)", (c) => fmtNum(c.raw.large_retail_per_capita, "천원")],
    ["[생활] 생활권 10㎢당 문화기반시설 밀집도", (c) => fmtNum(c.raw.culture_facilities_per_10km2, "개")],
    ["[생활] 생활권 10㎢당 음식점 밀집도", (c) => fmtNum(c.raw.restaurants_per_10km2, "개")],
    ["[안전] 공식 지역안전등급 평균", (c) => fmtNum(c.raw.safety_grade_avg, "등급")],
    ["[안전] 아동 만명당 어린이 교통사고", (c) => fmtNum(c.raw.child_traffic_accidents_per_10k, "건")],
    ["[안전] 자동차 천대당 교통사고", (c) => fmtNum(c.raw.traffic_accidents_per_1k_cars, "건")],
    ["[참고] 신혼부부 주택 소유율(점수 제외)", (c) => fmtNum(c.raw.newlywed_homeownership_pct, "%")],
    ["[참고] 신혼부부 수(점수 제외)", (c) => fmtNum(c.raw.newlywed_couples, "쌍")],
    ["[참고] 신혼부부 평균 출생아(점수 제외)", (c) => fmtNum(c.raw.newlywed_avg_births, "명")],
    ["[참고] 총인구 순이동률(점수 제외)", (c) => fmtNum(c.raw.total_net_migration_rate, "‰")],
  ];
  const body = rowsSpec.map(([lbl, fn]) =>
    `<tr><td><strong>${lbl}</strong></td>${compared.map((c) => `<td>${fn(c)}</td>`).join("")}</tr>`
  ).join("");
  table.querySelector("thead").innerHTML = head;
  table.querySelector("tbody").innerHTML = body;
}

function renderCompareCards(compared) {
  const grid = document.getElementById("compareCardsGrid");
  grid.innerHTML = compared.map((c) => `
    <div class="card">
      <div class="card-header"><h3>${c.region_name}</h3><span class="badge-note">충족률 ${c.data_coverage_pct}%</span></div>
      <p><strong>강점:</strong> ${(c.strengths || []).join(" / ") || "-"}</p>
      <p><strong>약점:</strong> ${(c.weaknesses || []).join(" / ") || "-"}</p>
    </div>
  `).join("");
}

/* ==================== TAB 3: 맞춤형 지역 추천 ==================== */
function populateRecommendPresets() {
  const sel = document.getElementById("recPreset");
  sel.innerHTML = Object.entries(APP.presets)
    .map(([k, v]) => `<option value="${k}">${v.label}</option>`)
    .join("") + `<option value="custom">직접 설정</option>`;
}

function updatePresetSummaryBox() {
  const box = document.getElementById("presetDescBox");
  if (!box) return;
  const key = document.getElementById("recPreset")?.value || "balanced";
  const preset = APP.presets?.[key];
  const currentWeights = DOMAIN_ORDER.map((d) => {
    const v = document.getElementById(`wSlider_${d}`)?.value ?? 0;
    return `${DOMAIN_LABELS[d]} <strong>${v}%</strong>`;
  }).join(" · ");
  if (preset) {
    box.innerHTML = `<div style="margin-bottom:4px;"><strong>${preset.label}:</strong> ${preset.description}</div><div style="color:var(--navy);">${currentWeights}</div>`;
  } else {
    box.innerHTML = `<div style="margin-bottom:4px;"><strong>사용자 직접 조절:</strong> 아래 슬라이더로 각 분야 중요도를 조절했습니다.</div><div style="color:var(--navy);">${currentWeights}</div>`;
  }
}

function buildWeightSliders() {
  const container = document.getElementById("weightSliders");
  const defaultWeights = APP.presets.balanced?.weights || {
    housing: 20, childcare: 15, education: 15, medical: 15, economy: 15, living: 10, safety: 10,
  };
  container.innerHTML = DOMAIN_ORDER.map((d) => `
    <div class="slider-item">
      <div class="slider-head">
        <span>${DOMAIN_LABELS[d]}</span>
        <strong id="wVal_${d}" style="color:var(--sage); font-size:0.9rem;">${defaultWeights[d] ?? 15}%</strong>
      </div>
      <input type="range" id="wSlider_${d}" min="0" max="100" value="${defaultWeights[d] ?? 15}" data-domain="${d}" />
    </div>
  `).join("");

  container.querySelectorAll("input[type='range']").forEach((sl) => {
    sl.addEventListener("input", () => {
      document.getElementById(`wVal_${sl.dataset.domain}`).textContent = `${sl.value}%`;
      document.getElementById("recPreset").value = "custom";
      updatePresetSummaryBox();
      console.log(`[WEIGHT] 가중치 변경: ${sl.dataset.domain}=${sl.value}`);
    });
  });
  updatePresetSummaryBox();
  renderQuizStep();
}

const QUIZ_STEPS = [
  {
    key: "priority",
    shortLabel: "정착 목표",
    title: "이번 지역선정에서 가장 중요한 목표는 무엇인가요?",
    options: [
      { value: "budget_saver", icon: "🏠", title: "집값 · 주거비 절약", desc: "전세·매매 부담이 적고 경제 여건이 안정적인 곳이 좋아요" },
      { value: "infant_care", icon: "👶", title: "영유아 보육 · 돌봄", desc: "어린이집·유치원·소아과 등 육아 인프라가 중요해요" },
      { value: "education_focus", icon: "🎓", title: "자녀 학군 · 교육 환경", desc: "학교·학원 등 교육 인프라와 안전한 통학 환경이 우선이에요" },
      { value: "balanced", icon: "⚖️", title: "균형 잡힌 밸런스", desc: "주거·육아·교육·생활이 고루 좋은 지역을 찾고 싶어요" },
    ],
  },
  {
    key: "family",
    shortLabel: "가족 구성",
    title: "현재 자녀 계획 또는 양육 단계는 어떤가요?",
    options: [
      { value: "none", icon: "💍", title: "신혼 · 출산 예정", desc: "곧 출산을 준비하고 있어 보육·의료 여건을 함께 보고 싶어요" },
      { value: "infant", icon: "🍼", title: "영유아 양육 중 (0~5세)", desc: "어린이집·소아청소년과 접근성이 특히 중요해요" },
      { value: "school", icon: "🎒", title: "학령기 자녀 (6세 이상)", desc: "초·중·고 교육 환경과 안전한 생활권이 중요해요" },
      { value: "dink", icon: "🥂", title: "자녀 계획 없음 (2인 가구)", desc: "부부의 일자리·생활 편의·문화 인프라가 더 중요해요" },
    ],
  },
  {
    key: "lifestyle",
    shortLabel: "생활 스타일",
    title: "선호하는 생활 분위기는 무엇인가요?",
    options: [
      { value: "convenience", icon: "☕", title: "문화 · 상권 · 교통 편리", desc: "대중교통이 편하고 문화시설·상권이 가까운 활기찬 곳" },
      { value: "safety", icon: "🛡️", title: "조용하고 안전한 치안 · 의료", desc: "지역안전등급이 우수하고 병원 접근성이 좋은 곳" },
      { value: "economy", icon: "💼", title: "일자리 · 소득 여건 중심", desc: "고용률이 높고 물가 대비 소득 여건이 탄탄한 곳" },
      { value: "neutral", icon: "🌐", title: "특정 분위기 무관", desc: "기본 균형 그대로 전체 지표를 고르게 반영할래요" },
    ],
  },
  {
    key: "zone",
    shortLabel: "희망 권역",
    title: "희망하는 거주 권역이 정해져 있나요?",
    options: [
      { value: "all", icon: "🇰🇷", title: "전국 전체 (17개 시도)", desc: "수도권과 지방을 가리지 않고 가장 잘 맞는 곳을 찾아요" },
      { value: "capital", icon: "🏙️", title: "수도권 (서울 · 인천 · 경기)", desc: "직주근접과 수도권 인프라 안에서 비교해 보고 싶어요" },
      { value: "non_capital", icon: "🏡", title: "비수도권 (지방 14개 시도)", desc: "주거비 부담이 낮고 쾌적한 지방 정주 지역을 찾아요" },
      { value: "all_keep", icon: "🤷", title: "아직 미정 (전국 비교)", desc: "일단 전국 기준으로 추천 결과를 먼저 살펴볼래요" },
    ],
  },
];

const QUIZ_STATE = { step: 0, answers: {}, completed: false };

function setManualModeVisible(showManual) {
  const wizardEl = document.getElementById("quizWizardView");
  const doneEl = document.getElementById("quizDoneView");
  const manualEl = document.getElementById("manualSlidersView");
  const btn = document.getElementById("btnToggleManualMode");
  if (!manualEl || !btn) return;

  manualEl.classList.toggle("hidden", !showManual);
  if (showManual) {
    wizardEl?.classList.add("hidden");
    doneEl?.classList.add("hidden");
    btn.textContent = "🧭 단계별 설정으로 돌아가기";
  } else {
    if (QUIZ_STATE.completed) {
      wizardEl?.classList.add("hidden");
      doneEl?.classList.remove("hidden");
    } else {
      wizardEl?.classList.remove("hidden");
      doneEl?.classList.add("hidden");
    }
    btn.textContent = "🎚️ 직접 수치 조절";
  }
}

function renderQuizStep() {
  const total = QUIZ_STEPS.length;
  const idx = Math.min(Math.max(QUIZ_STATE.step, 0), total - 1);
  const stepObj = QUIZ_STEPS[idx];

  const stepperEl = document.getElementById("quizStepper");
  const titleEl = document.getElementById("quizQuestionTitle");
  const gridEl = document.getElementById("quizOptionsGrid");
  const prevBtn = document.getElementById("btnQuizPrev");

  if (stepperEl) {
    stepperEl.innerHTML = QUIZ_STEPS.map((st, i) => {
      const isActive = i === idx;
      const isDone = i < idx;
      const cls = isActive ? "active" : (isDone ? "done" : "");
      return `
        <button type="button" class="quiz-step-pill ${cls}" data-step="${i}" ${isDone ? "" : "disabled"}>
          <span class="quiz-step-num">${isDone ? "✓" : i + 1}</span>
          <span>${st.shortLabel}</span>
        </button>
      `;
    }).join("");
    stepperEl.querySelectorAll(".quiz-step-pill.done").forEach((pill) => {
      pill.addEventListener("click", () => {
        QUIZ_STATE.step = Number(pill.dataset.step);
        renderQuizStep();
      });
    });
  }

  if (titleEl) titleEl.textContent = `${idx + 1}단계. ${stepObj.title}`;
  if (prevBtn) prevBtn.classList.toggle("hidden", idx === 0);

  if (gridEl) {
    const selectedVal = QUIZ_STATE.answers[stepObj.key];
    gridEl.innerHTML = stepObj.options
      .map((opt) => `
        <button type="button" class="quiz-opt-card ${selectedVal === opt.value ? "selected" : ""}" data-value="${opt.value}">
          <span class="quiz-opt-badge" aria-hidden="true">${opt.icon}</span>
          <span class="quiz-opt-body">
            <span class="quiz-opt-title">${opt.title}</span>
            <span class="quiz-opt-desc">${opt.desc}</span>
          </span>
          <span class="quiz-opt-arrow" aria-hidden="true">→</span>
        </button>
      `)
      .join("");
    gridEl.querySelectorAll(".quiz-opt-card").forEach((btn) => {
      btn.addEventListener("click", () => selectQuizOption(stepObj.key, btn.dataset.value));
    });
  }
}

function selectQuizOption(key, value) {
  QUIZ_STATE.answers[key] = value;
  if (QUIZ_STATE.step < QUIZ_STEPS.length - 1) {
    QUIZ_STATE.step += 1;
    renderQuizStep();
  } else {
    applyQuizAnswers();
  }
}

function restartQuiz() {
  QUIZ_STATE.step = 0;
  QUIZ_STATE.completed = false;
  document.getElementById("btnRestartQuiz")?.classList.add("hidden");
  setManualModeVisible(false);
  renderQuizStep();
}

function applyQuizAnswers() {
  const priority = QUIZ_STATE.answers.priority || "balanced";
  const family = QUIZ_STATE.answers.family || "none";
  const lifestyle = QUIZ_STATE.answers.lifestyle || "neutral";
  const zoneRaw = QUIZ_STATE.answers.zone || "all";
  const zone = zoneRaw === "all_keep" ? "all" : zoneRaw;

  const base = { ...(APP.presets?.[priority]?.weights || APP.presets?.balanced?.weights || {
    housing: 20, childcare: 15, education: 15, medical: 15, economy: 15, living: 10, safety: 10,
  }) };

  if (family === "none") {
    base.childcare += 5;
    base.medical += 5;
  } else if (family === "infant") {
    base.childcare += 10;
    base.medical += 5;
    base.housing -= 5;
  } else if (family === "school") {
    base.education += 10;
    base.safety += 5;
    base.childcare -= 5;
  } else if (family === "dink") {
    base.living += 10;
    base.economy += 5;
    base.childcare -= 10;
  }

  if (lifestyle === "convenience") {
    base.living += 10;
    base.housing -= 5;
  } else if (lifestyle === "safety") {
    base.safety += 10;
    base.medical += 5;
    base.living -= 5;
  } else if (lifestyle === "economy") {
    base.economy += 10;
    base.housing += 5;
    base.living -= 5;
  }

  DOMAIN_ORDER.forEach((d) => {
    base[d] = Math.max(5, Number(base[d] || 5));
  });
  const total = DOMAIN_ORDER.reduce((acc, d) => acc + base[d], 0);
  const normalized = {};
  let sumNorm = 0;
  let maxKey = DOMAIN_ORDER[0];
  DOMAIN_ORDER.forEach((d) => {
    normalized[d] = Math.round((base[d] / total) * 100);
    sumNorm += normalized[d];
    if (normalized[d] > normalized[maxKey]) maxKey = d;
  });
  normalized[maxKey] += 100 - sumNorm;

  const presetSel = document.getElementById("recPreset");
  if (presetSel) presetSel.value = "custom";
  const zoneSel = document.getElementById("recPreferredZone");
  if (zoneSel) zoneSel.value = zone;

  DOMAIN_ORDER.forEach((d) => {
    const val = normalized[d];
    const sl = document.getElementById(`wSlider_${d}`);
    const vl = document.getElementById(`wVal_${d}`);
    if (sl) sl.value = val;
    if (vl) vl.textContent = `${val}%`;
  });
  updatePresetSummaryBox();

  QUIZ_STATE.completed = true;
  document.getElementById("btnRestartQuiz")?.classList.remove("hidden");
  const doneSummary = document.getElementById("quizDoneSummary");
  if (doneSummary) {
    const summaryStr = DOMAIN_ORDER.map((d) => `${DOMAIN_LABELS[d]} <strong>${normalized[d]}%</strong>`).join(" · ");
    doneSummary.innerHTML = `<strong>✓ 성향 진단 완료!</strong> 답변에 맞춰 가중치와 희망 권역이 자동 반영되었습니다.<div style="margin-top:4px; color:var(--navy);">${summaryStr}</div>`;
  }
  setManualModeVisible(false);

  if (APP.ready) runRecommendation();
}

function applyPresetWeights() {
  const key = document.getElementById("recPreset").value;
  const preset = APP.presets[key];
  if (!preset) {
    updatePresetSummaryBox();
    return;
  }
  DOMAIN_ORDER.forEach((d) => {
    const val = preset.weights[d] ?? 0;
    const sl = document.getElementById(`wSlider_${d}`);
    const vl = document.getElementById(`wVal_${d}`);
    if (sl) sl.value = val;
    if (vl) vl.textContent = `${val}%`;
  });
  updatePresetSummaryBox();
  console.log(`[WEIGHT] 프리셋 적용: ${preset.label}`);
}

function applyChildAgeSuggestion() {
  const age = document.getElementById("recChildAge").value;
  if (age === "infant") document.getElementById("recPreset").value = "infant_care";
  else if (age === "elementary") document.getElementById("recPreset").value = "education_focus";
  else document.getElementById("recPreset").value = "balanced";
  applyPresetWeights();
}

function syncHousingBudgetFromFundsAndLoan() {
  const funds = Number(document.getElementById("recFunds")?.value || 0);
  const loan = Number(document.getElementById("recMaxLoan")?.value || 0);
  const total = Math.max(0, funds + loan);
  const jeonseEl = document.getElementById("recMaxJeonse");
  const saleEl = document.getElementById("recMaxSale");
  if (jeonseEl) jeonseEl.value = total;
  if (saleEl) saleEl.value = total;
}

function toggleHousingInputs() {
  const mode = document.getElementById("recHousingMode").value;
  document.getElementById("grpMaxJeonse").classList.toggle("hidden", mode !== "jeonse");
  document.getElementById("grpMaxSale").classList.toggle("hidden", mode !== "sale");
  document.getElementById("grpMaxWolse").classList.toggle("hidden", mode !== "wolse");
}

function collectRecommendInput() {
  const weights = {};
  DOMAIN_ORDER.forEach((d) => {
    weights[d] = Number(document.getElementById(`wSlider_${d}`).value);
  });
  const optNum = (id) => {
    const v = document.getElementById(id)?.value;
    return v === "" || v === undefined || v === null ? null : Number(v);
  };
  return {
    monthly_income_man: Number(document.getElementById("recIncome").value || 0),
    own_funds_man: Number(document.getElementById("recFunds").value || 0),
    max_loan_man: optNum("recMaxLoan"),
    preferred_zone: document.getElementById("recPreferredZone")?.value || "all",
    housing_mode: document.getElementById("recHousingMode").value,
    max_jeonse_man: optNum("recMaxJeonse"),
    max_sale_man: optNum("recMaxSale"),
    max_wolse_deposit_man: optNum("recMaxWolseDep"),
    max_wolse_monthly_man: optNum("recMaxWolseMon"),
    annual_rate_pct: optNum("recRate") ?? 3.8,
    max_burden_ratio_pct: optNum("recBurdenLimit"),
    child_count: Number(document.getElementById("recChildCount")?.value || 0),
    child_age_group: document.getElementById("recChildAge")?.value || "infant",
    weights,
  };
}

async function runRecommendation() {
  const input = collectRecommendInput();
  console.log("[RECOMMEND] 맞춤형 지역 추천 요청");
  const res = await fetchJson("/api/region/recommend", {
    method: "POST",
    body: JSON.stringify(input),
  });
  if (!res.ok) {
    showBanner("recommendError", res.error || "추천 계산 중 오류가 발생했습니다.");
    return;
  }
  hideBanner("recommendError");
  const data = res.data;
  APP.lastRecommendResult = data;
  renderRecommendResults(data);
  appendCalcLogs("맞춤형 추천", data.calc_logs || []);

  if (APP.previousRecommendInput) {
    const sensRes = await fetchJson("/api/sensitivity", {
      method: "POST",
      body: JSON.stringify({ base_input: APP.previousRecommendInput, alt_input: input }),
    });
    if (sensRes.ok) renderSensitivityTable(sensRes.data);
  }
  APP.previousRecommendInput = input;
}

function renderRecommendResults(data) {
  const zoneTag = data.preferred_zone === "capital"
    ? "[수도권(서울·인천·경기) 내 상대 비교] "
    : (data.preferred_zone === "non_capital" ? "[비수도권(14개 시도) 내 상대 비교] " : "[전국 17개 시도 비교] ");
  const wStr = Object.entries(data.normalized_weights || {})
    .map(([k, v]) => `${DOMAIN_LABELS[k]} ${v}%`)
    .join(" · ");
  document.getElementById("recWeightSummary").textContent = zoneTag + wStr;

  const top5 = data.top5 || [];
  const top5El = document.getElementById("top5Container");
  if (!top5.length) {
    top5El.innerHTML = `<p class="muted-note">예산 조건을 충족하는 지역이 없습니다. 아래 예산 미충족 지역을 참고하세요.</p>`;
  } else {
    top5El.innerHTML = top5.map((item) => {
      const unmet = item.budget?.budget_met === false;
      const unmetBadge = unmet
        ? `<span style="display:inline-block; margin-left:6px; padding:2px 8px; border-radius:999px; background:#fee2e2; color:#dc2626; font-size:0.74rem; font-weight:700;">예산조건 미충족</span>`
        : "";
      const unmetNote = unmet
        ? `<div class="rank-meta" style="color:#b91c1c; font-weight:600;">※ ${item.budget?.over_budget_man ? `예산 초과 +${fmtNum(item.budget.over_budget_man, "만원")}` : "주거비 부담률 상한 초과"}</div>`
        : "";
      return `
      <div class="rank-card rank-${item.rank}"${unmet ? ' style="border-color:#fca5a5; background:#fffafa;"' : ""}>
        <div style="display:flex; align-items:center; flex-wrap:wrap; gap:4px;">
          <span class="rank-badge">추천 ${item.rank}위</span>${unmetBadge}
        </div>
        <h4 class="rank-title">${item.region_name}</h4>
        <div class="rank-score">${fmtNum(item.final_score, "점")}</div>
        <div class="rank-meta">예상 주거비: ${fmtNum(item.budget?.expected_price_man, "만원")} · 월 부담률: ${fmtNum(item.budget?.burden_ratio_pct, "%")}</div>
        ${unmetNote}
        <div class="rank-meta">데이터 충족률: ${item.data_coverage_pct}%</div>
        <ul class="sw-list">
          ${(item.strengths || []).map((s) => `<li>${s}</li>`).join("")}
        </ul>
      </div>
    `;
    }).join("");
  }

  // Stacked bar chart
  destroyChart("recStacked");
  APP.charts.recStacked = new Chart(document.getElementById("chartRecStacked"), {
    type: "bar",
    data: {
      labels: top5.map((r) => r.region_name),
      datasets: DOMAIN_ORDER.map((d, idx) => ({
        label: DOMAIN_LABELS[d],
        data: top5.map((r) => r.weighted_contributions[d] ?? 0),
        backgroundColor: PALETTE[idx % PALETTE.length],
      })),
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      scales: { x: { stacked: true }, y: { stacked: true, max: 100 } },
    },
  });

  // Radar TOP 3
  destroyChart("recRadar");
  APP.charts.recRadar = new Chart(document.getElementById("chartRecRadar"), {
    type: "radar",
    data: {
      labels: DOMAIN_ORDER.map((d) => DOMAIN_LABELS[d]),
      datasets: top5.slice(0, 3).map((r, idx) => {
        const col = PALETTE[idx % PALETTE.length];
        return {
          label: r.region_name,
          data: DOMAIN_ORDER.map((d) => r.domain_scores[d] ?? 0),
          borderColor: col,
          backgroundColor: col + "1F",
          borderWidth: 2.8,
          pointBackgroundColor: col,
          pointBorderColor: "#ffffff",
          pointBorderWidth: 1.5,
          pointRadius: 4.5,
          pointHoverRadius: 6.5,
        };
      }),
    },
    options: {
      responsive: true,
      maintainAspectRatio: false,
      scales: {
        r: {
          min: 0,
          max: 100,
          ticks: { stepSize: 20, backdropColor: "rgba(255,255,255,0.85)" },
          pointLabels: { font: { size: 12, weight: "600" }, color: "#1e293b" },
        },
      },
      plugins: {
        legend: {
          onHover: (e, legendItem, legend) => {
            if (e?.native?.target) e.native.target.style.cursor = "pointer";
            highlightCompareRadar(legendItem.datasetIndex, legend?.chart);
          },
          onLeave: (e, _legendItem, legend) => {
            if (e?.native?.target) e.native.target.style.cursor = "default";
            highlightCompareRadar(null, legend?.chart);
          },
        },
      },
    },
  });

  // Unmet / insufficient
  const unmet = data.budget_unmet || [];
  const insuff = data.insufficient_data || [];
  const unmetEl = document.getElementById("unmetRegionsContainer");
  unmetEl.innerHTML = `
    <p class="muted-note">예산 미충족: ${unmet.length}개 지역 | 데이터 부족: ${insuff.length}개 지역 (※ 대표 시군구 중위가격 기준 초과이며, 하위 가격대 비중이 있는 지역은 세부 시군구·평형 조정 시 진입 가능합니다.)</p>
    <div class="table-wrap"><table class="data-table">
      <thead><tr><th>지역</th><th>구분</th><th>종합점수</th><th>대표 주거비</th><th>예산 초과분</th><th>예상 월 부담률</th><th>진입 여지(3억이하 등)</th><th>데이터 충족률</th></tr></thead>
      <tbody>
        ${unmet.map((r) => `
          <tr>
            <td><strong>${r.region_name}</strong></td>
            <td>예산 초과</td>
            <td>${fmtNum(r.final_score, "점")}</td>
            <td>${fmtNum(r.budget?.expected_price_man, "만원")}</td>
            <td>${r.budget?.over_budget_man != null ? `+${fmtNum(r.budget.over_budget_man, "만원")}` : "부담률 초과"}</td>
            <td>${fmtNum(r.budget?.burden_ratio_pct, "%")}</td>
            <td>${fmtNum(r.budget?.affordable_tx_ratio, "%")}</td>
            <td>${r.data_coverage_pct}%</td>
          </tr>
        `).join("")}
        ${insuff.map((r) => `
          <tr>
            <td><strong>${r.region_name}</strong></td>
            <td>데이터 부족</td>
            <td>${fmtNum(r.final_score, "점")}</td>
            <td>${fmtNum(r.budget?.expected_price_man, "만원")}</td>
            <td>-</td>
            <td>${fmtNum(r.budget?.burden_ratio_pct, "%")}</td>
            <td>${fmtNum(r.budget?.affordable_tx_ratio, "%")}</td>
            <td>${r.data_coverage_pct}%</td>
          </tr>
        `).join("")}
      </tbody>
    </table></div>
  `;
}

function renderSensitivityTable(sens) {
  const el = document.getElementById("sensitivityContainer");
  const rows = [...(sens.comparisons || [])].sort(
    (a, b) => (a.alt_rank ?? 999) - (b.alt_rank ?? 999) || (a.base_rank ?? 999) - (b.base_rank ?? 999)
  );
  const explanation = sens.explanation || "";
  const wChanges = sens.weight_changes || [];
  const weightChips = wChanges.length
    ? `<div style="display:flex; flex-wrap:wrap; gap:6px; margin-bottom:8px;">` +
      wChanges.map((w) => {
        const up = w.diff_pp > 0;
        const bg = up ? "#eff6ff" : "#fef2f2";
        const fg = up ? "#1d4ed8" : "#dc2626";
        const sign = up ? "+" : "";
        return `<span style="font-size:0.78rem; padding:3px 9px; border-radius:999px; background:${bg}; color:${fg}; font-weight:600;">${w.label} ${sign}${w.diff_pp}%p (${w.base_pct}%→${w.alt_pct}%)</span>`;
      }).join("") +
      `</div>`
    : "";
  const summaryBox = explanation
    ? `<div class="detail-strip" style="margin:0 0 12px; line-height:1.5;">${weightChips}<strong>변동 원인 요약:</strong> ${explanation}</div>`
    : "";

  el.innerHTML = `
    ${summaryBox}
    <table class="data-table">
      <thead><tr><th>지역</th><th>이전 순위</th><th>현재 순위</th><th>순위 변화</th><th>점수 변화</th><th>주요 변동 요인</th></tr></thead>
      <tbody>
        ${rows.slice(0, 8).map((r) => `
          <tr>
            <td><strong>${r.region_name}</strong></td>
            <td>${r.base_rank ?? "-"}</td>
            <td>${r.alt_rank ?? "-"}</td>
            <td>${r.rank_diff > 0 ? `+${r.rank_diff} 상승` : r.rank_diff < 0 ? `${r.rank_diff} 하락` : "변동 없음"}</td>
            <td>${r.score_diff !== null ? (r.score_diff >= 0 ? `+${r.score_diff}` : r.score_diff) : "-"}</td>
            <td><small class="muted-note">${r.reason || "-"}</small></td>
          </tr>
        `).join("")}
      </tbody>
    </table>
  `;
}

function resetRecommendForm() {
  document.getElementById("recIncome").value = 550;
  document.getElementById("recFunds").value = 15000;
  if (document.getElementById("recMaxLoan")) document.getElementById("recMaxLoan").value = 40000;
  if (document.getElementById("recPreferredZone")) document.getElementById("recPreferredZone").value = "all";
  document.getElementById("recHousingMode").value = "jeonse";
  syncHousingBudgetFromFundsAndLoan();
  if (document.getElementById("recBurdenLimit")) document.getElementById("recBurdenLimit").value = 40;
  document.getElementById("recPreset").value = "balanced";
  restartQuiz();
  toggleHousingInputs();
  applyPresetWeights();
  APP.previousRecommendInput = null;
  hideBanner("recommendError");
}

function showBanner(id, msg) {
  const el = document.getElementById(id);
  el.textContent = msg;
  el.classList.remove("hidden");
}

function hideBanner(id) {
  document.getElementById(id).classList.add("hidden");
}

function appendCalcLogs(tag, logs) {
  if (!logs || !logs.length) return;
  const ts = new Date().toLocaleTimeString();
  const block = `[${ts}] === ${tag} ===\n` + logs.join("\n");
  console.log(block);
  const el = document.getElementById("calcLogOutput");
  if (el) {
    el.textContent = block + (el.textContent.startsWith("[") ? "\n\n" + el.textContent : "");
  }
}

async function loadDataManagementView() {
  const res = await fetchJson("/api/data/status");
  if (!res.ok) return;
  const d = res.data;
  const cat = d.catalog || {};
  const msgEl = document.getElementById("dataMgmtStatusMsg");
  if (msgEl) {
    msgEl.textContent = `데이터 출처: ${cat.source || "-"} | 분석 지역: ${d.region_count}개 시도 | 생성 시각: ${cat.generated_at ? cat.generated_at.slice(0, 19).replace("T", " ") : "-"}`;
  }
  const keyLabels = {
    KOSIS_API_KEY: "KOSIS 국가통계포털 OpenAPI",
    HIRA_HOSPITAL_API_KEY: "건강보험심사평가원 병원정보서비스",
    MOLIT_APT_RENT_API_KEY: "국토교통부 아파트 전월세 실거래",
    SGIS_OPENAPI: "통계지리정보서비스(SGIS) 행정경계",
    NEIS_API_KEY: "나이스(NEIS) 학교기본정보",
    GEMINI_API_KEY: "Google Gemini AI 질문봇",
  };
  const apiKeyEl = document.getElementById("apiKeyStatusContainer");
  if (apiKeyEl) {
    apiKeyEl.innerHTML = `<table class="data-table"><thead><tr><th>API 서비스</th><th>연동 상태</th></tr></thead><tbody>` +
      Object.entries(d.api_keys || {}).map(([k, ok]) =>
        `<tr><td>${keyLabels[k] || k}</td><td><strong>${ok ? "✅ 연동 완료" : "⚠️ 미설정"}</strong></td></tr>`
      ).join("") + `</tbody></table>`;
  }
  const cacheEl = document.getElementById("apiCacheContainer");
  if (cacheEl) {
    cacheEl.innerHTML = `<table class="data-table"><thead><tr><th>캐시 파일</th><th>크기</th></tr></thead><tbody>` +
      (d.cache_files || []).map((f) => `<tr><td>${f.file}</td><td>${(f.size_bytes / 1024).toFixed(1)} KB</td></tr>`).join("") +
      `</tbody></table>`;
  }
  const csvs = cat.datasets || [];
  const badge = document.getElementById("csvCountBadge");
  if (badge) badge.textContent = `${csvs.length}종`;
  const csvEl = document.getElementById("rawCsvTableContainer");
  if (csvEl) {
    const csvDescMap = {
      "migration_sido_2016_2026.csv": "시도별 국내인구이동 통계 (2016~2026.10)",
      "population_age_sido_2017_2026.csv": "시도별·연령별 주민등록인구 통계 (2017~2026)",
      "newlywed_sido_total_multi.csv": "시도별 초혼 신혼부부 총괄 현황 (주택소유율·맞벌이·출생아수, 2015~2024)",
      "newlywed_income_7yr_multi.csv": "7년 이내 신혼부부 소득 수준 현황 (2019~2024)",
      "newlywed_housing_asset_7yr_multi.csv": "7년 이내 신혼부부 주택자산 가액 분포 (2019~2024)",
      "newlywed_income_births_2015_2024.csv": "신혼부부 소득구간별 평균 출생아 수 추이 (2015~2024)",
      "newlywed_household_size_multi.csv": "신혼부부 가구원수별 현황 (2015~2024)",
      "newlywed_marriage_year_7yr_multi.csv": "7년 이내 신혼부부 혼인연차별 현황",
      "reb_apt_jeonse_2016_2026.csv": "한국부동산원(R-ONE) 아파트 전세가격 (2016~2026)",
      "reb_apt_sale_2016_2026.csv": "한국부동산원(R-ONE) 아파트 매매가격 (2016~2026)",
      "reb_apt_wolse_2016_2026.csv": "한국부동산원(R-ONE) 아파트 월세가격 (2016~2026)",
      "reb_detached_jeonse_2016_2026.csv": "한국부동산원(R-ONE) 단독주택 전세가격 (2016~2026)",
      "reb_detached_sale_2016_2026.csv": "한국부동산원(R-ONE) 단독주택 매매가격 (2016~2026)",
      "reb_detached_wolse_2016_2026.csv": "한국부동산원(R-ONE) 단독주택 월세가격 (2016~2026)",
      "reb_rowhouse_jeonse_2016_2026.csv": "한국부동산원(R-ONE) 연립다세대 전세가격 (2016~2026)",
      "reb_rowhouse_sale_2016_2026.csv": "한국부동산원(R-ONE) 연립다세대 매매가격 (2016~2026)",
      "reb_rowhouse_wolse_2016_2026.csv": "한국부동산원(R-ONE) 연립다세대 월세가격 (2016~2026)",
      "reb_total_jeonse_2016_2026.csv": "한국부동산원(R-ONE) 주택종합 전세가격 (2016~2026)",
      "reb_total_sale_2016_2026.csv": "한국부동산원(R-ONE) 주택종합 매매가격 (2016~2026)",
      "reb_total_wolse_2016_2026.csv": "한국부동산원(R-ONE) 주택종합 월세가격 (2016~2026)",
    };
    csvEl.innerHTML = `<table class="data-table"><thead><tr><th>#</th><th>CSV 파일명</th><th>데이터 내용</th><th>크기</th><th>상태</th></tr></thead><tbody>` +
      csvs.map((f, i) => `<tr><td>${i + 1}</td><td>${f.file}</td><td>${csvDescMap[f.file] || "사용자 업로드 원천 CSV"}</td><td>${(f.size_bytes / 1024).toFixed(1)} KB</td><td>정상 로드</td></tr>`).join("") +
      `</tbody></table>`;
  }
}

// ==================== AI 질문봇 ====================
(function initAiChat() {
  const toggle = document.getElementById("aiChatToggle");
  const panel = document.getElementById("aiChatPanel");
  const closeBtn = document.getElementById("aiChatClose");
  const form = document.getElementById("aiChatForm");
  const input = document.getElementById("aiChatInput");
  const msgs = document.getElementById("aiChatMessages");
  if (!toggle || !panel || !form) return;

  toggle.addEventListener("click", () => panel.classList.toggle("hidden"));
  closeBtn.addEventListener("click", () => panel.classList.add("hidden"));

  const formatAiMarkdown = (raw) => {
    const escaped = String(raw || "")
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;");
    return escaped
      .replace(/\n{3,}/g, "\n\n")
      .split("\n")
      .map((line) => {
        if (/^\s*---+\s*$/.test(line)) {
          return '<hr style="border:none;border-top:1px solid #e5dcfa;margin:7px 0;">';
        }
        const hMatch = line.match(/^\s*#{1,4}\s+(.+)$/);
        if (hMatch) {
          const title = hMatch[1].replace(/\*\*(.+?)\*\*/g, "<strong>$1</strong>");
          return `<div style="font-weight:800;color:#241046;margin:6px 0 2px;">${title}</div>`;
        }
        let formatted = line
          .replace(/^\s{2,}[*-]\s+/, "  ◦ ")
          .replace(/^\s*[*-]\s+/, "• ")
          .replace(/\*\*(.+?)\*\*/g, '<strong style="color:#241046;">$1</strong>');
        return formatted;
      })
      .join("\n")
      .replace(/(<\/div>|<hr[^>]*>)\n/g, "$1");
  };

  const appendMsg = (role, text) => {
    const div = document.createElement("div");
    div.className = `ai-msg ${role}`;
    if (role === "bot" && text) {
      div.innerHTML = formatAiMarkdown(text);
    } else {
      div.textContent = text;
    }
    msgs.appendChild(div);
    msgs.scrollTop = msgs.scrollHeight;
    return div;
  };

  async function sendQuestion(q) {
    if (!q.trim()) return;
    const sendBtn = document.getElementById("aiChatSend");
    if (sendBtn) sendBtn.disabled = true;
    appendMsg("user", q);
    const pending = appendMsg("bot", "");
    const setStatus = (msg) => {
      pending.innerHTML = `<span class="ai-loading"><span class="ai-spinner"></span>${msg}</span>`;
      msgs.scrollTop = msgs.scrollHeight;
    };
    setStatus("데이터를 조회·분석 중입니다...");
    const t1 = setTimeout(() => setStatus("실시간 KOSIS 공공데이터 API를 검색·조회 중입니다..."), 2000);
    const t2 = setTimeout(() => setStatus("조회된 데이터를 바탕으로 답변을 정리 중입니다 (잠시만 기다려주세요)..."), 5000);
    try {
      const ctx = APP.lastRecommendResult ? {
        top5: APP.lastRecommendResult.top5?.map((r) => ({ region: r.region_name, score: r.final_score })),
        budget_unmet: APP.lastRecommendResult.budget_unmet?.map((r) => ({ region: r.region_name, score: r.final_score, price: r.budget?.expected_price_man })),
      } : {};
      const res = await fetchJson("/api/chat", {
        method: "POST",
        body: JSON.stringify({ question: q, context: ctx }),
      });
      if (res.ok) {
        const src = res.data?.live_source ? `\n\n[실시간 API 조회: ${res.data.live_source}]` : "";
        pending.innerHTML = formatAiMarkdown((res.data?.answer || "답변을 생성하지 못했습니다.") + src);
      } else {
        pending.textContent = `오류: ${res.error || "요청 실패"}`;
      }
      msgs.scrollTop = msgs.scrollHeight;
    } catch (err) {
      pending.textContent = `오류: ${err.message}`;
    } finally {
      clearTimeout(t1);
      clearTimeout(t2);
      if (sendBtn) sendBtn.disabled = false;
    }
  }

  form.addEventListener("submit", (e) => {
    e.preventDefault();
    const q = input.value;
    input.value = "";
    sendQuestion(q);
  });

  document.querySelectorAll(".ai-chip").forEach((btn) => {
    btn.addEventListener("click", () => sendQuestion(btn.dataset.q || btn.textContent));
  });
})();
