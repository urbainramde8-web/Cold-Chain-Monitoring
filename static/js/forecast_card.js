// Carte et bandeau « Prévision à +2 h » ; diffuse les données au graphique.
(function () {
    const box = document.getElementById("forecast-box");
    if (!box) return;
    const select = document.getElementById("forecast-device");
    const el = id => document.getElementById(id);
    const time = ms => new Date(ms).toLocaleTimeString("fr-FR", { hour: "2-digit", minute: "2-digit" });

    function render(data) {
        const ok = data && data.available;
        el("forecast-temp").textContent = ok ? data.temp_plus_2h.toFixed(1) + " °C" : "-- °C";
        el("forecast-state").textContent = !ok ? "Prévision indisponible"
            : (data.breach_expected ? "Dépassement prévu" : "OK") + " · calculée à " + time(data.computed_at);
        const banner = el("forecast-banner");
        banner.hidden = !(ok && data.breach_expected);
        if (!banner.hidden) {
            banner.textContent = `Dépassement prévu dans environ ${data.breach_start_min} min, ` +
                `durée estimée ${data.breach_duration_min} min (dans l'horizon de 2 h), ` +
                `extrême ${data.breach_extreme} °C. Prévision non confirmée.`;
        }
    }

    async function refresh() {
        let data = null;
        try {
            if (select.value) {
                const res = await fetch(`/api/forecast/${encodeURIComponent(select.value)}/`);
                if (res.ok) data = await res.json();
            }
        } catch (e) {
            console.log("Erreur prévision :", e);
        }
        render(data);
        document.dispatchEvent(new CustomEvent("forecast", { detail: data }));
    }

    select.addEventListener("change", refresh);
    document.addEventListener("forecast-request", refresh);
    refresh();
    setInterval(refresh, 60000);
})();
