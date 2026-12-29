let lastTimestampMs = null;
let activeIncidentDebutMs = null;

function readJsonScript(id, fallback) {
  const el = document.getElementById(id);
  if (!el) return fallback;
  try {
    return JSON.parse(el.textContent);
  } catch (e) {
    return fallback;
  }
}

const hasProfil = readJsonScript("has-profil", false);

function formatDuration(diffSec) {
  const total = Math.max(0, Math.round(diffSec));
  if (total < 60) {
    return total + " s";
  }
  const days = Math.floor(total / 86400);
  const hours = Math.floor((total % 86400) / 3600);
  const mins = Math.floor((total % 3600) / 60);
  const secs = total % 60;
  const parts = [];
  if (days > 0) parts.push(days + "j");
  if (hours > 0 || days > 0) parts.push(hours + "h");
  parts.push(mins + "m");
  parts.push(secs + "s");
  return parts.join(" ");
}

function updateAges() {
  if (lastTimestampMs !== null) {
    const diffSec = Math.max(0, Math.round((Date.now() - lastTimestampMs) / 1000));
    const dateStr = new Date(lastTimestampMs).toLocaleTimeString();
    const label = "âge : " + formatDuration(diffSec) + " (" + dateStr + ")";
    const tempTimeEl = document.getElementById("temp-time");
    const humTimeEl = document.getElementById("hum-time");
    if (tempTimeEl) tempTimeEl.textContent = label;
    if (humTimeEl) humTimeEl.textContent = label;
  }

  const incidentAgeEl = document.getElementById("incident-age");
  if (incidentAgeEl) {
    incidentAgeEl.classList.remove("age-ok", "age-alert");
    if (activeIncidentDebutMs !== null) {
      const diffSec = Math.max(0, (Date.now() - activeIncidentDebutMs) / 1000);
      incidentAgeEl.textContent = formatDuration(diffSec);
      if (diffSec < 3600) {
        incidentAgeEl.classList.add("age-ok");
      } else {
        incidentAgeEl.classList.add("age-alert");
      }
    } else {
      incidentAgeEl.textContent = "—";
    }
  }
}

function setAckBox(id, checked) {
  const el = document.getElementById(id);
  if (!el) return;
  if (checked) {
    el.classList.add("checked");
    el.textContent = "✓";
  } else {
    el.classList.remove("checked");
    el.textContent = "";
  }
}

function updateAckForm(incident) {
  const form = document.getElementById("ack-form");
  const checkbox = document.getElementById("ack-checkbox");
  const textarea = document.getElementById("ack-message");
  const submitBtn = document.getElementById("ack-submit");
  const note = document.getElementById("ack-status-note");
  if (!form || !checkbox || !textarea || !submitBtn || !note) return;

  note.classList.remove("is-done", "is-error");

  if (!hasProfil) {
    form.action = "#";
    checkbox.disabled = true;
    textarea.disabled = true;
    submitBtn.disabled = true;
    note.textContent = "Profil opérateur requis pour acquitter.";
    return;
  }

  if (!incident) {
    form.action = "#";
    checkbox.checked = false;
    checkbox.disabled = true;
    textarea.disabled = true;
    submitBtn.disabled = true;
    note.textContent = "Aucun incident en cours à acquitter.";
    return;
  }

  form.action = "/incidents/" + incident.id + "/ack/";

  if (incident.deja_acquitte) {
    checkbox.checked = true;
    checkbox.disabled = true;
    textarea.disabled = true;
    submitBtn.disabled = true;
    note.textContent = "Déjà acquitté pour votre rôle.";
    note.classList.add("is-done");
    return;
  }

  checkbox.disabled = false;
  textarea.disabled = false;
  submitBtn.disabled = false;
  if (checkbox.checked) {
    note.textContent = "Prêt à valider votre acquittement.";
  } else {
    note.textContent = "Cochez ACK pour valider votre acquittement.";
  }
}

function updateIncidentPanel(incident) {
  const statusBar = document.getElementById("incident-status-bar");
  const statusText = document.getElementById("incident-status-text");
  const idBadge = document.getElementById("incident-id-badge");
  const tempMaxEl = document.getElementById("incident-temp-max");
  const tempMinEl = document.getElementById("incident-temp-min");
  const compteurEl = document.getElementById("incident-compteur");
  const commentsEl = document.getElementById("incident-comments");

  if (!incident) {
    activeIncidentDebutMs = null;
    if (statusBar) statusBar.classList.remove("is-active");
    if (statusText) statusText.textContent = "Pas d'incident";
    if (idBadge) idBadge.hidden = true;
    if (tempMaxEl) tempMaxEl.textContent = "—";
    if (tempMinEl) tempMinEl.textContent = "—";
    if (compteurEl) compteurEl.textContent = "0";
    setAckBox("ack1-box", false);
    setAckBox("ack2-box", false);
    setAckBox("ack3-box", false);
    if (commentsEl) {
      commentsEl.innerHTML = "";
      const li = document.createElement("li");
      li.className = "comments-empty";
      li.textContent = "Aucun incident en cours.";
      commentsEl.appendChild(li);
    }
    updateAckForm(null);
    updateAges();
    return;
  }

  activeIncidentDebutMs = incident.debut ? new Date(incident.debut).getTime() : null;
  if (statusBar) statusBar.classList.add("is-active");
  if (statusText) statusText.textContent = "Incident en cours";
  if (idBadge) {
    idBadge.textContent = "#" + incident.id;
    idBadge.hidden = false;
  }
  if (tempMaxEl) tempMaxEl.textContent = incident.temperature_max + " °C";
  if (tempMinEl) tempMinEl.textContent = incident.temperature_min + " °C";
  if (compteurEl) compteurEl.textContent = String(incident.compteur ?? 0);

  setAckBox("ack1-box", Boolean(incident.ack1));
  setAckBox("ack2-box", Boolean(incident.ack2));
  setAckBox("ack3-box", Boolean(incident.ack3));

  if (commentsEl) {
    commentsEl.innerHTML = "";
    const commentaires = incident.commentaires || [];
    if (commentaires.length === 0) {
      const li = document.createElement("li");
      li.className = "comments-empty";
      li.textContent = "Aucun commentaire pour le moment.";
      commentsEl.appendChild(li);
    } else {
      commentaires.forEach(c => {
        const li = document.createElement("li");
        li.className = "comment-item";
        const strong = document.createElement("strong");
        strong.textContent = c.auteur + " : ";
        li.appendChild(strong);
        li.appendChild(document.createTextNode(c.message));
        commentsEl.appendChild(li);
      });
    }
  }

  updateAckForm(incident);
  updateAges();
}

function setupAckValidation() {
  const form = document.getElementById("ack-form");
  const checkbox = document.getElementById("ack-checkbox");
  const note = document.getElementById("ack-status-note");
  if (!form || !checkbox || !note) return;

  form.addEventListener("submit", (e) => {
    if (checkbox.disabled || !checkbox.checked) {
      e.preventDefault();
      note.textContent = "Veuillez cocher la case ACK avant de valider.";
      note.classList.remove("is-done");
      note.classList.add("is-error");
    }
  });

  checkbox.addEventListener("change", () => {
    if (checkbox.checked && !checkbox.disabled) {
      note.classList.remove("is-error");
      note.textContent = "Prêt à valider votre acquittement.";
    }
  });
}

async function loadLatest() {
  try {
    const res = await fetch("/latest/");
    if (!res.ok) return;
    const data = await res.json();

    const tempEl = document.getElementById("temp");
    const humEl = document.getElementById("hum");
    if (tempEl) {
      tempEl.textContent = data.temperature !== null && data.temperature !== undefined
        ? data.temperature + " °C"
        : "-- °C";
    }
    if (humEl) {
      humEl.textContent = data.humidity !== null && data.humidity !== undefined
        ? data.humidity + " %"
        : "-- %";
    }

    if (data.timestamp) {
      lastTimestampMs = new Date(data.timestamp).getTime();
    }

    if ("incident" in data) {
      updateIncidentPanel(data.incident);
    } else {
      updateAges();
    }
  } catch (e) {
    console.log("Erreur API :", e);
  }
}

// Initialisation à partir des données serveur (pas de flash vide)
const initialTs = readJsonScript("initial-timestamp", null);
if (initialTs) {
  lastTimestampMs = new Date(initialTs).getTime();
}

const initialIncident = readJsonScript("initial-incident", null);
updateIncidentPanel(initialIncident);

setupAckValidation();
updateAges();

loadLatest();
setInterval(loadLatest, 5000);
setInterval(updateAges, 1000);
