let tempChartInstance = null;

function getChartThemeColors() {
    const styles = getComputedStyle(document.documentElement);
    const isLight = document.documentElement.getAttribute("data-theme") === "light";
    return {
        grid: styles.getPropertyValue("--chart-grid").trim() || (isLight ? "rgba(15,23,42,0.08)" : "rgba(255,255,255,0.08)"),
        tick: styles.getPropertyValue("--chart-tick").trim() || (isLight ? "#4b5563" : "#9ca3af"),
        legend: styles.getPropertyValue("--chart-legend").trim() || (isLight ? "#111827" : "#e5e5e5"),
        line: isLight ? "#dc2626" : "#f87171",
        areaTop: isLight ? "rgba(220, 38, 38, 0.32)" : "rgba(248, 113, 113, 0.35)",
        areaBottom: isLight ? "rgba(220, 38, 38, 0.0)" : "rgba(248, 113, 113, 0.0)",
    };
}

function createAreaGradient(ctx, chartArea, topColor, bottomColor) {
    const gradient = ctx.createLinearGradient(0, chartArea.top, 0, chartArea.bottom);
    gradient.addColorStop(0, topColor);
    gradient.addColorStop(1, bottomColor);
    return gradient;
}

function applyChartTheme(chart) {
    if (!chart) return;
    const c = getChartThemeColors();
    chart.data.datasets[0].borderColor = c.line;
    chart.data.datasets[0].pointBackgroundColor = c.line;
    chart.options.plugins.legend.labels.color = c.legend;
    chart.options.scales.x.ticks.color = c.tick;
    chart.options.scales.x.grid.color = c.grid;
    chart.options.scales.y.ticks.color = c.tick;
    chart.options.scales.y.grid.color = c.grid;
    chart.update("none");
}

function buildQueryParams() {
    const start = document.getElementById("start-date").value;
    const end = document.getElementById("end-date").value;
    const params = new URLSearchParams();
    if (start) params.set("start", start);
    if (end) params.set("end", end);
    return { start, end, params };
}

function updateExportLink() {
    const { params } = buildQueryParams();
    const exportParams = new URLSearchParams(params);
    exportParams.set("metric", "temp");
    const link = document.getElementById("export-csv-btn");
    if (link) {
        link.href = "/export_csv/?" + exportParams.toString();
    }
}

function setStatus(message, isError = false) {
    const el = document.getElementById("chart-status");
    if (!el) return;
    el.textContent = message;
    el.classList.toggle("is-error", isError);
}

async function loadTempHistory() {
    const { start, end, params } = buildQueryParams();
    const canvas = document.getElementById("tempChart");
    const emptyState = document.getElementById("empty-state");

    if (start && end && start > end) {
        setStatus("La date de début doit être antérieure ou égale à la date de fin.", true);
        return;
    }

    updateExportLink();

    const url = params.toString() ? "/api?" + params.toString() : "/api";
    try {
        const res = await fetch(url);
        const json = await res.json();

        if (!res.ok) {
            setStatus(json.detail || "Erreur lors du chargement des données.", true);
            return;
        }

        const rows = (json.data || []).filter(row => row.temp !== null && row.temp !== undefined);

        if (tempChartInstance) {
            tempChartInstance.destroy();
            tempChartInstance = null;
        }

        if (rows.length === 0) {
            const chartWrap = document.getElementById("chart-wrap");
            if (chartWrap) chartWrap.hidden = true;
            if (canvas) canvas.hidden = true;
            if (emptyState) emptyState.hidden = false;
            setStatus("0 mesure affichée.");
            return;
        }

        const chartWrap = document.getElementById("chart-wrap");
        if (chartWrap) chartWrap.hidden = false;
        if (canvas) canvas.hidden = false;
        if (emptyState) emptyState.hidden = true;

        const labels = rows.map(row => {
            const d = new Date(row.dt);
            return d.toLocaleDateString() + " " + d.toLocaleTimeString();
        });
        const temps = rows.map(row => row.temp);

        const c = getChartThemeColors();
        tempChartInstance = new Chart(canvas, {
            type: "line",
            data: {
                labels: labels,
                datasets: [{
                    label: "Température (°C)",
                    data: temps,
                    borderColor: c.line,
                    borderWidth: 2,
                    pointRadius: 0,
                    pointHoverRadius: 4,
                    pointHitRadius: 12,
                    pointBackgroundColor: c.line,
                    fill: true,
                    backgroundColor(context) {
                        const { ctx, chartArea } = context.chart;
                        const theme = getChartThemeColors();
                        if (!chartArea) {
                            return theme.areaTop;
                        }
                        return createAreaGradient(ctx, chartArea, theme.areaTop, theme.areaBottom);
                    }
                }]
            },
            options: {
                responsive: true,
                maintainAspectRatio: false,
                interaction: {
                    mode: "index",
                    intersect: false
                },
                plugins: {
                    legend: {
                        labels: { color: c.legend }
                    }
                },
                scales: {
                    x: {
                        ticks: { color: c.tick },
                        grid: { color: c.grid }
                    },
                    y: {
                        ticks: { color: c.tick },
                        grid: { color: c.grid }
                    }
                }
            }
        });

        setStatus(rows.length + " mesure(s) affichée(s).");
    } catch (e) {
        console.log("Erreur API :", e);
        setStatus("Impossible de charger les données.", true);
    }
}

const filterForm = document.getElementById("filter-form");
if (filterForm) {
    filterForm.addEventListener("submit", (e) => {
        e.preventDefault();
        loadTempHistory();
    });
}

const resetBtn = document.getElementById("reset-btn");
if (resetBtn) {
    resetBtn.addEventListener("click", () => {
        document.getElementById("start-date").value = "";
        document.getElementById("end-date").value = "";
        loadTempHistory();
    });
}

document.getElementById("start-date")?.addEventListener("change", updateExportLink);
document.getElementById("end-date")?.addEventListener("change", updateExportLink);
document.addEventListener("themechange", () => applyChartTheme(tempChartInstance));

loadTempHistory();
