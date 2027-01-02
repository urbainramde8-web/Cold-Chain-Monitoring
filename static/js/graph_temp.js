let tempChartInstance = null;
let forecast = null;

const formatTime = ms => new Date(ms).toLocaleString("fr-FR", { dateStyle: "short", timeStyle: "short" });
const selectedDevice = () => document.getElementById("forecast-device")?.value;
// La prévision n'a pas de sens sur une période passée
const showForecast = () => {
    const end = document.getElementById("end-date").value;
    return !end || new Date(end + "T23:59:59") >= new Date();
};

// Seuils, ligne « Maintenant » et zones de dépassement prévu
const forecastOverlay = {
    id: "forecastOverlay",
    afterDatasetsDraw(chart) {
        if (!forecast || !showForecast()) return;
        const { ctx, chartArea: a, scales: { x, y } } = chart;
        const [low, high] = forecast.limits;
        const line = (x1, y1, x2, y2, color, text) => {
            ctx.strokeStyle = color;
            ctx.fillStyle = color;
            ctx.beginPath();
            ctx.moveTo(x1, y1);
            ctx.lineTo(x2, y2);
            ctx.stroke();
            ctx.fillText(text, Math.min(x1 + 4, a.right - 60), y1 + (x1 === x2 ? 12 : -4));
        };
        ctx.save();
        ctx.beginPath();
        ctx.rect(a.left, a.top, a.width, a.height);
        ctx.clip();
        const points = forecast.points || [];
        points.forEach((p, i) => {
            if (p.y >= low && p.y <= high) return;
            const previous = i ? points[i - 1].x : forecast.measured_at;
            ctx.fillStyle = "rgba(245, 158, 11, 0.22)";
            ctx.fillRect(x.getPixelForValue(previous), a.top,
                x.getPixelForValue(p.x) - x.getPixelForValue(previous), a.height);
        });
        line(a.left, y.getPixelForValue(low), a.right, y.getPixelForValue(low), "#3b82f6", "Seuil min");
        line(a.left, y.getPixelForValue(high), a.right, y.getPixelForValue(high), "#ef4444", "Seuil max");
        const now = x.getPixelForValue(Date.now());
        line(now, a.top, now, a.bottom, "#9ca3af", "Maintenant");
        ctx.restore();
    }
};

function updateForecastLayer(chart) {
    if (!chart) return;
    const visible = forecast && showForecast();
    const measured = chart.data.datasets[0].data;
    let curve = [];
    if (visible) {
        const last = measured.length ? measured[measured.length - 1].x : 0;
        forecast.measures.filter(m => m.x > last).forEach(m => measured.push(m));
        if (forecast.available) {
            const anchor = measured.find(m => Math.abs(m.x - forecast.measured_at) < 1000);
            curve = (anchor ? [anchor] : []).concat(forecast.points);
        }
    }
    chart.data.datasets[1].data = curve;
    const [low, high] = visible ? forecast.limits : [undefined, undefined];
    chart.options.scales.y.suggestedMin = low;
    chart.options.scales.y.suggestedMax = high;
    chart.options.scales.x.max = curve.length ? Math.max(curve[curve.length - 1].x, Date.now()) : undefined;
    chart.update("none");
}

document.addEventListener("forecast", e => {
    forecast = e.detail;
    updateForecastLayer(tempChartInstance);
});
document.getElementById("forecast-device")?.addEventListener("change", () => loadTempHistory());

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
        const contentType = res.headers.get("content-type") || "";
        const json = contentType.includes("application/json") ? await res.json() : {};

        if (!res.ok) {
            setStatus(json.detail || "Erreur lors du chargement des données (HTTP " + res.status + ").", true);
            return;
        }
        if (!contentType.includes("application/json")) {
            setStatus("Session expirée ou réponse invalide du serveur. Veuillez vous reconnecter.", true);
            return;
        }

        const device = selectedDevice();
        const rows = (json.data || []).filter(row => row.temp !== null && row.temp !== undefined
            && (!device || (row.device_id || "default") === device));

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

        const temps = rows.map(row => ({ x: Date.parse(row.dt), y: row.temp }));

        const c = getChartThemeColors();
        tempChartInstance = new Chart(canvas, {
            type: "line",
            data: {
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
                }, {
                    label: "Prévision (°C)",
                    data: [],
                    borderColor: "#a855f7",
                    borderDash: [6, 4],
                    borderWidth: 2,
                    pointRadius: 2
                }]
            },
            plugins: [forecastOverlay],
            options: {
                responsive: true,
                maintainAspectRatio: false,
                interaction: {
                    mode: "nearest",
                    axis: "x",
                    intersect: false
                },
                plugins: {
                    tooltip: {
                        callbacks: { title: items => items.length ? formatTime(items[0].parsed.x) : "" }
                    },
                    legend: {
                        labels: { color: c.legend }
                    }
                },
                scales: {
                    x: {
                        type: "linear",
                        ticks: { color: c.tick, maxTicksLimit: 8, callback: value => formatTime(value) },
                        grid: { color: c.grid }
                    },
                    y: {
                        ticks: { color: c.tick },
                        grid: { color: c.grid }
                    }
                }
            }
        });

        updateForecastLayer(tempChartInstance);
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
