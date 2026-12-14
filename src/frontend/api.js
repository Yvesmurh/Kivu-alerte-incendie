/* Unified API client, token persistence, and SSE real-time stream connector. */
const API_BASE =
  window.location.port === "8000"
    ? "http://127.0.0.1:5000/api"
    : window.location.origin + "/api";

function obtenirAppareil() {
  try {
    let id = localStorage.getItem("appareil_id");
    if (!id) {
      id = (window.crypto && crypto.randomUUID)
        ? crypto.randomUUID()
        : Date.now() + "-" + Math.random().toString(16).slice(2);
      localStorage.setItem("appareil_id", id);
    }
    return id;
  } catch (_err) {
    return "anonyme-" + Math.random().toString(16).slice(2);
  }
}

function lireToken() {
  try {
    return localStorage.getItem("kivu_auth_token") || "";
  } catch (_err) {
    return "";
  }
}

function sauverToken(token) {
  try {
    if (token) {
      localStorage.setItem("kivu_auth_token", token);
    } else {
      localStorage.removeItem("kivu_auth_token");
    }
  } catch (_err) {}
}

async function appel(chemin, methode = "GET", corps = null) {
  const headers = {
    "X-Appareil": obtenirAppareil(),
  };
  const token = lireToken();
  if (token) {
    headers["Authorization"] = "Bearer " + token;
  }
  const options = { method: methode, headers };
  if (corps !== null) {
    headers["Content-Type"] = "application/json";
    options.body = JSON.stringify(corps);
  }

  const reponse = await fetch(API_BASE + chemin, options);
  const text = await reponse.text();
  let donnees = {};
  try {
    donnees = text ? JSON.parse(text) : {};
  } catch (_err) {
    donnees = { erreur: "Réponse invalide du serveur." };
  }
  return { ok: reponse.ok, status: reponse.status, donnees };
}

function connecterFluxSSE(onEvent) {
  if (!window.EventSource) return null;
  const token = lireToken();
  const url = API_BASE + "/stream" + (token ? "?token=" + encodeURIComponent(token) : "");
  const source = new EventSource(url);
  const types = [
    "connected",
    "alert_created",
    "alert_updated",
    "intervention_updated",
    "chief_updated",
    "notification_created",
    "sensor_reading",
  ];
  types.forEach(type => {
    source.addEventListener(type, evt => {
      let data = {};
      try {
        data = evt.data ? JSON.parse(evt.data) : {};
      } catch (_err) {}
      onEvent(type, data);
    });
  });
  return source;
}
