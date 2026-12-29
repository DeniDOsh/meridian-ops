/* Meridian Ops — Apache ECharts Builders (Theme-Reactive: Notion Minimalist & DDG Colorful) */
(function () {
  "use strict";

  const THEMES = {
    notion: {
      palette: ["#4f6d7a", "#2e6f5e", "#9a6324", "#a63d2f", "#7c8594"],
      barLight: "#c9d6dc",
      barMain: "#4f6d7a",
      lineMa: "#2e6f5e",
      ok: "#2e6f5e",
      crit: "#a63d2f",
      warn: "#9a6324",
      heat: ["#f7f6f3", "#dbe7ec", "#8fa9b4", "#4f6d7a"],
      ink: "#2f3437",
      muted: "#5e6268",
      grid: "#f0efeb",
      axis: "#e9e9e7",
    },
    ddg: {
      palette: ["#de5833", "#3969ef", "#1e9e89", "#f5a623", "#7b61ff"],
      barLight: "#bfd1ff",
      barMain: "#3969ef",
      lineMa: "#de5833",
      ok: "#1e9e89",
      crit: "#d63b30",
      warn: "#c97a00",
      heat: ["#f4f5f7", "#ffe1d8", "#f59d84", "#de5833"],
      ink: "#22252a",
      muted: "#525864",
      grid: "#edf0f5",
      axis: "#e1e4ea",
    },
  };

  let activeTheme = "notion";
  let lastBi = null;
  let lastWhatIf = null;
  const instances = {};
  const FONT_STACK = '-apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif';

  function t() {
    return THEMES[activeTheme] || THEMES.notion;
  }

  function getChart(id) {
    const el = document.getElementById(id);
    if (!el) return null;
    if (typeof window.echarts === "undefined") {
      el.textContent = "";
      const fb = document.createElement("div");
      fb.className = "chart-fallback";
      fb.textContent = "Chart renderer unavailable (CDN offline). Data remains accessible in SQL Workbench.";
      el.appendChild(fb);
      return null;
    }
    if (!instances[id]) {
      instances[id] = window.echarts.init(el, null, { renderer: "canvas" });
    }
    return instances[id];
  }

  function eurShort(val) {
    const n = Number(val || 0);
    if (Math.abs(n) >= 1_000_000) return `€${(n / 1_000_000).toFixed(2)}M`;
    if (Math.abs(n) >= 1_000) return `€${(n / 1_000).toFixed(0)}k`;
    return `€${n.toFixed(0)}`;
  }

  function renderMonthly(rows) {
    const chart = getChart("chartMonthly");
    if (!chart || !rows) return;
    const c = t();
    chart.setOption({
      animationDuration: 280,
      color: c.palette,
      tooltip: { trigger: "axis", valueFormatter: (v) => eurShort(v) },
      legend: { bottom: 0, textStyle: { color: c.muted, fontSize: 11, fontFamily: FONT_STACK } },
      grid: { top: 20, right: 16, bottom: 48, left: 56 },
      xAxis: {
        type: "category",
        data: rows.map((r) => r.month),
        axisLabel: { color: c.muted, fontSize: 10.5 },
        axisLine: { lineStyle: { color: c.axis } },
      },
      yAxis: {
        type: "value",
        axisLabel: { color: c.muted, fontSize: 10.5, formatter: (v) => eurShort(v) },
        splitLine: { lineStyle: { color: c.grid } },
      },
      series: [
        { name: "Ordered", type: "bar", data: rows.map((r) => Number(r.ordered_revenue_eur || 0)), barMaxWidth: 16, itemStyle: { color: c.barLight, borderRadius: [3, 3, 0, 0] } },
        { name: "Shipped", type: "bar", data: rows.map((r) => Number(r.shipped_revenue_eur || 0)), barMaxWidth: 16, itemStyle: { color: c.barMain, borderRadius: [3, 3, 0, 0] } },
        { name: "3-Mo MA", type: "line", data: rows.map((r) => Number(r.ma3_revenue_eur || 0)), smooth: true, symbolSize: 5, lineStyle: { width: 2.2, color: c.lineMa }, itemStyle: { color: c.lineMa } },
      ],
    }, true);
  }

  function renderAbcXyz(rows) {
    const chart = getChart("chartAbcXyz");
    if (!chart || !rows) return;
    const c = t();
    const xCats = ["X", "Y", "Z"];
    const yCats = ["C", "B", "A"];
    const lookup = {};
    let maxCount = 1;
    for (const r of rows) {
      lookup[r.abc_xyz_class] = r;
      if (r.sku_count > maxCount) maxCount = r.sku_count;
    }
    const data = [];
    for (let yi = 0; yi < yCats.length; yi++) {
      for (let xi = 0; xi < xCats.length; xi++) {
        const key = yCats[yi] + xCats[xi];
        const row = lookup[key];
        data.push([xi, yi, row ? Number(row.sku_count) : 0, row ? Number(row.revenue_eur) : 0]);
      }
    }
    chart.setOption({
      animationDuration: 280,
      tooltip: {
        formatter: (p) => {
          const cls = yCats[p.data[1]] + xCats[p.data[0]];
          return `<strong>Class ${cls}</strong><br/>SKUs: ${p.data[2]}<br/>Revenue: ${eurShort(lookup[cls] ? lookup[cls].revenue_eur : 0)}`;
        },
      },
      grid: { top: 18, right: 20, bottom: 42, left: 56 },
      xAxis: {
        type: "category",
        data: ["X (Steady)", "Y (Moderate)", "Z (Lumpy)"],
        axisLabel: { color: c.muted, fontSize: 11 },
        axisLine: { lineStyle: { color: c.axis } },
      },
      yAxis: {
        type: "category",
        data: ["C (Tail)", "B (Mid)", "A (Core)"],
        axisLabel: { color: c.muted, fontSize: 11 },
        axisLine: { lineStyle: { color: c.axis } },
      },
      visualMap: {
        min: 0,
        max: maxCount,
        show: false,
        inRange: { color: c.heat },
      },
      series: [
        {
          type: "heatmap",
          data: data.map((d) => [d[0], d[1], d[2]]),
          label: {
            show: true,
            formatter: (p) => {
              const cls = yCats[p.data[1]] + xCats[p.data[0]];
              const row = lookup[cls];
              return row ? `${cls}\n${row.sku_count} SKUs` : `${cls}\n0`;
            },
            color: c.ink,
            fontSize: 11,
            fontFamily: FONT_STACK,
            lineHeight: 15,
          },
          itemStyle: { borderColor: "#ffffff", borderWidth: 3, borderRadius: 4 },
        },
      ],
    }, true);
  }

  function renderOtif(rows) {
    const chart = getChart("chartOtif");
    if (!chart || !rows) return;
    const c = t();
    const sorted = [...rows].sort((a, b) => Number(a.otif_pct) - Number(b.otif_pct));
    const alertPct = sorted.length ? Number(sorted[0].otif_alert_pct || 88) : 88;
    chart.setOption({
      animationDuration: 280,
      tooltip: {
        trigger: "axis",
        axisPointer: { type: "shadow" },
        formatter: (items) => {
          const r = sorted[items[0].dataIndex];
          return `<strong>${r.supplier_id}</strong><br/>OTIF: ${r.otif_pct}%<br/>Threshold: ${alertPct}%`;
        },
      },
      grid: { top: 18, right: 28, bottom: 28, left: 132 },
      xAxis: {
        type: "value",
        min: 0,
        max: 100,
        axisLabel: { color: c.muted, fontSize: 10.5, formatter: "{value}%" },
        splitLine: { lineStyle: { color: c.grid } },
      },
      yAxis: {
        type: "category",
        data: sorted.map((r) => r.supplier_name.split(" ").slice(0, 2).join(" ")),
        axisLabel: { color: c.ink, fontSize: 10.5 },
        axisLine: { lineStyle: { color: c.axis } },
      },
      series: [
        {
          type: "bar",
          barMaxWidth: 14,
          data: sorted.map((r) => ({
            value: Number(r.otif_pct || 0),
            itemStyle: {
              color: Number(r.is_below_otif_alert) ? c.crit : c.ok,
              borderRadius: [0, 3, 3, 0],
            },
          })),
          markLine: {
            symbol: "none",
            silent: true,
            lineStyle: { color: c.warn, type: "dashed", width: 1.5 },
            label: { formatter: `${alertPct}%`, color: c.warn, fontSize: 10, position: "end" },
            data: [{ xAxis: alertPct }],
          },
        },
      ],
    }, true);
  }

  function renderHubs(rows) {
    const chart = getChart("chartHubs");
    if (!chart || !rows) return;
    const c = t();
    chart.setOption({
      animationDuration: 280,
      tooltip: { trigger: "axis" },
      legend: { bottom: 0, textStyle: { color: c.muted, fontSize: 11, fontFamily: FONT_STACK } },
      grid: { top: 36, right: 62, bottom: 48, left: 54 },
      xAxis: {
        type: "category",
        data: rows.map((r) => r.hub_code),
        axisLabel: { color: c.ink, fontSize: 11.5, fontWeight: 600 },
        axisLine: { lineStyle: { color: c.axis } },
      },
      yAxis: [
        {
          type: "value",
          name: "Fill %",
          min: 80,
          max: 100,
          axisLabel: { color: c.muted, fontSize: 10.5, formatter: "{value}%" },
          splitLine: { lineStyle: { color: c.grid } },
        },
        {
          type: "value",
          name: "WC (€)",
          axisLabel: { color: c.muted, fontSize: 10.5, formatter: (v) => eurShort(v) },
          splitLine: { show: false },
        },
      ],
      series: [
        {
          name: "Working Capital (€)",
          type: "bar",
          yAxisIndex: 1,
          barMaxWidth: 34,
          data: rows.map((r) => Number(r.working_capital_eur || 0)),
          itemStyle: { color: c.barLight, borderRadius: [4, 4, 0, 0] },
        },
        {
          name: "Fill Rate %",
          type: "bar",
          yAxisIndex: 0,
          barMaxWidth: 34,
          data: rows.map((r) => Number(r.fill_rate_pct || 0)),
          itemStyle: { color: c.barMain, borderRadius: [4, 4, 0, 0] },
        },
      ],
    }, true);
  }

  function renderWhatIfChart(rows) {
    lastWhatIf = rows;
    const chart = getChart("chartWhatIf");
    if (!chart || !rows) return;
    const c = t();
    const top = rows.slice(0, 8);
    chart.setOption({
      animationDuration: 260,
      tooltip: { trigger: "axis", valueFormatter: (v) => eurShort(v) },
      legend: { bottom: 0, textStyle: { color: c.muted, fontSize: 11 } },
      grid: { top: 20, right: 20, bottom: 48, left: 60 },
      xAxis: {
        type: "category",
        data: top.map((r) => `${r.sku_id} (${r.hub_code})`),
        axisLabel: { color: c.muted, fontSize: 10, rotate: 18 },
        axisLine: { lineStyle: { color: c.axis } },
      },
      yAxis: {
        type: "value",
        axisLabel: { color: c.muted, fontSize: 10.5, formatter: (v) => eurShort(v) },
        splitLine: { lineStyle: { color: c.grid } },
      },
      series: [
        { name: "Baseline Risk (€)", type: "bar", barMaxWidth: 20, data: top.map((r) => Number(r.baseline_risk_eur || 0)), itemStyle: { color: c.barLight, borderRadius: [3, 3, 0, 0] } },
        { name: "Scenario Risk (€)", type: "bar", barMaxWidth: 20, data: top.map((r) => Number(r.stressed_risk_eur || 0)), itemStyle: { color: c.crit, borderRadius: [3, 3, 0, 0] } },
      ],
    }, true);
  }

  function resizeAll() {
    Object.values(instances).forEach((ch) => {
      if (ch && typeof ch.resize === "function") ch.resize();
    });
  }

  window.addEventListener("resize", () => {
    clearTimeout(window.__meridianResizeTimer);
    window.__meridianResizeTimer = setTimeout(resizeAll, 120);
  });

  window.MeridianCharts = {
    setTheme(themeName) {
      activeTheme = themeName === "ddg" ? "ddg" : "notion";
      if (lastBi) {
        renderMonthly(lastBi.monthly_trend);
        renderAbcXyz(lastBi.abc_xyz);
        renderOtif(lastBi.supplier_otif);
        renderHubs(lastBi.hub_performance);
      }
      if (lastWhatIf) {
        renderWhatIfChart(lastWhatIf);
      }
    },
    renderAll(bi) {
      if (!bi) return;
      lastBi = bi;
      renderMonthly(bi.monthly_trend);
      renderAbcXyz(bi.abc_xyz);
      renderOtif(bi.supplier_otif);
      renderHubs(bi.hub_performance);
    },
    renderWhatIfChart,
    resizeAll,
  };
})();
