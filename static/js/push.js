/* Gestion de l'abonnement aux notifications Web Push sur le dashboard */

(function () {
  const btn = document.getElementById("push-toggle-btn");
  const label = document.getElementById("push-toggle-label");
  if (!btn || !label) return;

  function readVapidPublicKey() {
    const el = document.getElementById("vapid-public-key");
    if (!el) return "";
    try {
      const value = JSON.parse(el.textContent);
      return typeof value === "string" ? value.trim() : "";
    } catch (e) {
      return "";
    }
  }

  function urlBase64ToUint8Array(base64String) {
    const padding = "=".repeat((4 - (base64String.length % 4)) % 4);
    const base64 = (base64String + padding).replace(/-/g, "+").replace(/_/g, "/");
    const rawData = window.atob(base64);
    const outputArray = new Uint8Array(rawData.length);
    for (let i = 0; i < rawData.length; i += 1) {
      outputArray[i] = rawData.charCodeAt(i);
    }
    return outputArray;
  }

  function getCsrfToken() {
    const cookieMatch = document.cookie.match(/(?:^|;\s*)csrftoken=([^;]+)/);
    if (cookieMatch) {
      return decodeURIComponent(cookieMatch[1]);
    }
    const input = document.querySelector('input[name="csrfmiddlewaretoken"]');
    return input ? input.value : "";
  }

  function isPushSupported() {
    return (
      "serviceWorker" in navigator &&
      "PushManager" in window &&
      "Notification" in window &&
      window.isSecureContext
    );
  }

  function setButtonState(state, message) {
    btn.classList.remove("is-subscribed", "is-blocked");
    btn.disabled = false;
    btn.dataset.subscribed = "false";
    btn.setAttribute("aria-pressed", "false");

    if (state === "subscribed") {
      btn.classList.add("is-subscribed");
      btn.dataset.subscribed = "true";
      btn.setAttribute("aria-pressed", "true");
      label.textContent = "Notifications actives";
      btn.title = message || "Cliquez pour désactiver les notifications Web Push.";
    } else if (state === "blocked") {
      btn.classList.add("is-blocked");
      btn.disabled = true;
      label.textContent = "Notifications bloquées";
      btn.title = message || "Autorisez les notifications dans les paramètres du navigateur.";
    } else {
      label.textContent = "Activer les notifications";
      btn.title = message || "Recevoir les alertes de chaîne du froid dans ce navigateur.";
    }
  }

  async function postJson(url, payload) {
    const res = await fetch(url, {
      method: "POST",
      credentials: "same-origin",
      headers: {
        "Content-Type": "application/json",
        "X-CSRFToken": getCsrfToken(),
      },
      body: JSON.stringify(payload),
    });
    if (!res.ok) {
      throw new Error("HTTP " + res.status);
    }
    return res.json();
  }

  async function init() {
    const vapidPublicKey = readVapidPublicKey();
    // Masquer proprement le bouton si Push n'est pas supporté ou si la clé VAPID manque.
    if (!isPushSupported() || !vapidPublicKey) {
      btn.hidden = true;
      return;
    }

    let registration;
    try {
      registration = await navigator.serviceWorker.register("/sw.js", { scope: "/" });
    } catch (err) {
      console.warn("Impossible d'enregistrer le service worker Web Push :", err);
      btn.hidden = true;
      return;
    }

    let currentSub = null;
    try {
      currentSub = await registration.pushManager.getSubscription();
    } catch (err) {
      console.warn("Impossible de lire l'abonnement Web Push :", err);
    }

    if (Notification.permission === "denied") {
      setButtonState("blocked");
    } else if (currentSub) {
      setButtonState("subscribed");
    } else {
      setButtonState("idle");
    }
    btn.hidden = false;

    btn.addEventListener("click", async () => {
      if (btn.disabled) return;
      btn.disabled = true;

      try {
        const existingSub = await registration.pushManager.getSubscription();
        if (existingSub) {
          await postJson("/push/unsubscribe/", { endpoint: existingSub.endpoint });
          await existingSub.unsubscribe();
          setButtonState("idle", "Notifications Web Push désactivées.");
          return;
        }

        const permission = await Notification.requestPermission();
        if (permission !== "granted") {
          setButtonState(permission === "denied" ? "blocked" : "idle");
          return;
        }

        const newSub = await registration.pushManager.subscribe({
          userVisibleOnly: true,
          applicationServerKey: urlBase64ToUint8Array(vapidPublicKey),
        });
        try {
          await postJson("/push/subscribe/", newSub.toJSON());
        } catch (saveErr) {
          // Évite de laisser un abonnement actif côté navigateur non enregistré côté serveur.
          await newSub.unsubscribe().catch(() => {});
          throw saveErr;
        }
        setButtonState("subscribed");
      } catch (err) {
        console.warn("Erreur Web Push :", err);
        const stillSub = await registration.pushManager.getSubscription().catch(() => null);
        setButtonState(
          stillSub ? "subscribed" : "idle",
          "Échec de mise à jour de l'abonnement. Réessayez."
        );
      } finally {
        if (!btn.classList.contains("is-blocked")) {
          btn.disabled = false;
        }
      }
    });
  }

  init();
})();
