/* Meridian Ops — Apache ECharts Builders (Calm Notion Minimalist Palette) */
(function () {
  "use strict";

  const PALETTE = ["#4f6d7a", "#2e6f5e", "#9a6324", "#a63d2f", "#7c8594"];
  const instances = {};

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
    const months = rows.map((r) => r.month);
    const ordered = rows.map((r) => Number(r.ordered_revenue_eur || 0));
    const shipped = rows.map((r) => Number(r.shipped_revenue_eur || 0));
    const ma3 = rows.map((r) => Number(r.ma3_revenue_eur || 0));

    chart.setOption({
      animationDuration: 300,
      color: PALETTE,
      tooltip: {
        trigger: "axis",
        valueFormatter: (v) => eurShort(v),
      },
      legend: { bottom: 0, textStyle: { color: "#5e6268", fontSize: 11 } },
      grid: { top: 20, right: 16, bottom: 48, left: 56 },
      xAxis: {
        type: "category",
        data: months,
        axisLabel: { color: "#5e6268", fontSize: 10.5 },
        axisLine: { lineStyle: { color: "#e9e9e7" } },
      },
      yAxis: {
        type: "value",
        axisLabel: { color: "#5e6268", fontSize: 10.5, formatter: (v) => eurShort(v) },
        splitLine: { lineStyle: { color: "#f0efeb" } },
      },
      series: [
        { name: "Ordered", type: "bar", data: ordered, barMaxWidth: 16, itemStyle: { color: "#c9d6dc", borderRadius: [3, 3, 0, 0] } },
        { name: "Shipped", type: "bar", data: shipped, barMaxWidth: 16, itemStyle: { color: "#4f6d7a", borderRadius: [3, 3, 0, 0] } },
        { name: "3-Mo MA", type: "line", data: ma3, smooth: true, symbolSize: 5, lineStyle: { width: 2, color: "#2e6f5e" }, itemStyle: { color: "#2e6f5e" } },
      ],
    });
  }

  function renderAbcXyz(rows) {
    const chart = getChart("chartAbcXyz");
    if (!chart || !rows) return;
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
      animationDuration: 300,
      tooltip: {
        formatter: (p) => {
          const cls = yCats[p.data[1]] + xCats[p.data[0]];
          return `<strong>Class ${cls}</strong><br/>SKUs: ${p.data[2]}<br/>Revenue: ${eurShort(p.data[3])}`;
        },
      },
      grid: { top: 18, right: 20, bottom: 42, left: 48 },
      xAxis: {
        type: "category",
        data: ["X (Steady)", "Y (Moderate)", "Z (Lumpy)"],
        axisLabel: { color: "#5e6268", fontSize: 11 },
        axisLine: { lineStyle: { color: "#e9e9e7" } },
      },
      yAxis: {
        type: "category",
        data: ["C (Tail)", "B (Mid)", "A (Core)"],
        axisLabel: { color: "#5e6268", fontSize: 11 },
        axisLine: { lineStyle: { color: "#e9e9e7" } },
      },
      visualMap: {
        min: 0,
        max: maxCount,
        show: false,
        inRange: { color: ["#f7f6f3", "#dbe7ec", "#8fa9b4", "#4f6d7a"] },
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
            color: "#2f3437",
            fontSize: 11,
            fontFamily: "Inter, sans-serif",
            lineHeight: 15,
          },
          itemStyle: { borderColor: "#ffffff", borderWidth: 3, borderRadius: 4 },
        },
      ],
    });
  }

  function renderOtif(rows) {
    const chart = getChart("chartOtif");
    if (!chart || !rows) return;
    const sorted = [...rows].sort((a, b) => Number(a.otif_pct) - Number(b.otif_pct));
    const alertPct = sorted.length ? Number(sorted[0].otif_alert_pct || 88) : 88;
    chart.setOption({
      animationDuration: 300,
      tooltip: {
        trigger: "axis",
        axisPointer: { type: "shadow" },
        formatter: (items) => {
          const idx = items[0].dataIndex;
          const r = sorted[idx];
          return `<strong>${r.supplier_id}</strong><br/>OTIF: ${r.otif_pct}%<br/>Threshold: ${alertPct}%`;
        },
      },
      grid: { top: 18, right: 26, bottom: 28, left: 130 },
      xAxis: {
        type: "value",
        min: 0,
        max: 100,
        axisLabel: { color: "#5e6268", fontSize: 10.5, formatter: "{value}%" },
        splitLine: { lineStyle: { color: "#f0efeb" } },
      },
      yAxis: {
        type: "category",
        data: sorted.map((r) => r.supplier_name.split(" ").slice(0, 2).join(" ")),
        axisLabel: { color: "#494e54", fontSize: 10.5 },
        axisLine: { lineStyle: { color: "#e9e9e7" } },
      },
      series: [
        {
          type: "bar",
          barMaxWidth: 14,
          data: sorted.map((r) => ({
            value: Number(r.otif_pct || 0),
            itemStyle: {
              color: Number(r.is_below_otif_alert) ? "#a63d2f" : "#2e6f5e",
              borderRadius: [0, 3, 3, 0],
            },
          })),
          markLine: {
            symbol: "none",
            silent: true,
            lineStyle: { color: "#9a6324", type: "dashed", width: 1.5 },
            label: { formatter: `${alertPct}%`, color: "#835018", fontSize: 10, position: "end" },
            data: [{ xAxis: alertPct }],
          },
        },
      ],
    });
  }

  function renderHubs(rows) {
    const chart = getChart("chartHubs");
    if (!chart || !rows) return;
    const hubs = rows.map((r) => r.hub_code);
    chart.setOption({
      animationDuration: 300,
      tooltip: { trigger: "axis" },
      legend: { bottom: 0, textStyle: { color: "#5e6268", fontSize: 11 } },
      grid: { top: 36, right: 62, bottom: 48, left: 54 },
      xAxis: {
        type: "category",
        data: hubs,
        axisLabel: { color: "#2f3437", fontSize: 11.5, fontWeight: 600 },
        axisLine: { lineStyle: { color: "#e9e9e7" } },
      },
      yAxis: [
        {
          type: "value",
          name: "Fill %",
          min: 80,
          max: 100,
          axisLabel: { color: "#5e6268", fontSize: 10.5, formatter: "{value}%" },
          splitLine: { lineStyle: { color: "#f0efeb" } },
        },
        {
          type: "value",
          name: "WC (€)",
          axisLabel: { color: "#5e6268", fontSize: 10.5, formatter: (v) => eurShort(v) },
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
          itemStyle: { color: "#c9d6dc", borderRadius: [4, 4, 0, 0] },
        },
        {
          name: "Fill Rate %",
          type: "bar",
          yAxisIndex: 0,
          barMaxWidth: 34,
          data: rows.map((r) => Number(r.fill_rate_pct || 0)),
          itemStyle: { color: "#4f6d7a", borderRadius: [4, 4, 0, 0] },
        },
      ],
    });
  }

  function resizeAll() {
    Object.values(instances).forEach((c) => {
      if (c && typeof c.resize === "function") c.resize();
    });
  }

  window.addEventListener("resize", () => {
    clearTimeout(window.__meridianResizeTimer);
    window.__meridianResizeTimer = setTimeout(resizeAll, 120);
  });

  window.MeridianCharts = {
    renderAll(bi) {
      if (!bi) return;
      renderMonthly(bi.monthly_trend);
      renderAbcXyz(bi.abc_xyz);
      renderOtif(bi.supplier_otif);
      renderHubs(bi.hub_performance);
    },
    resizeAll,
  };
})();
