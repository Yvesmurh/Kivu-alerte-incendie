/* Application unifiée Kivu Alerte Incendie — Vue 3 + Leaflet/MapLibre + SSE */
const CLE_MAPTILER = "";
const ORDRE_COMMUNES = ["Ibanda", "Kadutu", "Bagira"];
const LANGUES = [{ code: "fr", court: "FR" }, { code: "sw", court: "SW" }];
const FLAMME = "M12 2c1 3.5-1 5-2.5 7C8 11 7 12.5 7 14.5a5 5 0 0 0 10 0c0-2-1-3.3-2-4.5-.5 1.3-1.3 2-2.3 2.2C13.5 9 13 5 12 2z";

const LIBELLES_CAUSES = {
  electrical_fault: "Défaut électrique / Court-circuit",
  cooking_gas_charcoal: "Gaz / Brasero (Mbabula)",
  candle_open_flame: "Bougie / Flamme nue",
  flammable_storage: "Matières inflammables",
  arson_suspected: "Suspicion d'incendie volontaire",
  unknown_under_investigation: "En cours d'investigation",
  non_investigue: "Non encore investigué",
  other: "Autre cause",
};

function lireLangue() {
  try {
    const l = localStorage.getItem("langue");
    if (l === "fr" || l === "sw") return l;
  } catch (_err) {}
  return "fr";
}

function htmlPin(gravite, confirme) {
  return '<div class="pin ' + gravite + (confirme ? "" : " a-confirmer") + '">' +
    '<span class="pin-onde"></span>' +
    '<svg class="pin-forme" viewBox="0 0 34 42"><path d="M17 0C7.6 0 0 7.4 0 16.6 0 29 17 42 17 42s17-13 17-25.4C34 7.4 26.4 0 17 0z"/></svg>' +
    '<svg class="pin-flamme" viewBox="0 0 24 24"><path d="' + FLAMME + '"/></svg>' +
    "</div>";
}

Vue.createApp({
  data() {
    return {
      langue: lireLangue(),
      langues: LANGUES,
      vue: "carte",
      quartiers: [],
      communesList: [],
      alertes: [],
      emergencyServices: [],
      conseils: { fr: { prevention: [], evacuation: [] }, sw: { prevention: [], evacuation: [] } },
      stats: { total: 0, en_cours: 0, duree_moyenne_minutes: null, par_quartier: [], par_gravite: [] },
      detail: null,
      ouvertSignaler: false,
      quartierId: "",
      gravite: "moyen",
      description: "",
      envoi: false,
      connecte: true,
      message: "",
      typeMessage: "ok",
      fond: "plan",
      afficherQuartiers: true,

      // Auth & Notifications
      utilisateur: null,
      ouvertAuth: false,
      modeAuth: "login",
      authForm: { identifier: "", password: "" },
      regForm: { full_name: "", email: "", phone: "", password: "" },
      ouvertNotifs: false,
      notifications: [],

      // Firefighter
      ongletPompier: "actives",
      interventions: [],
      ivAResoudre: null,
      resForm: {
        cause_category: "electrical_fault",
        report: "",
        damage_summary: "",
        casualties_reported: 0,
      },

      // Neighborhood Chief
      alertesChef: [],

      // Household Head
      monMenage: { household: null, sensors: [], alerts: [] },

      // Analytics
      analytique: null,
      filtresAnalytique: { date_from: "", date_to: "", commune_id: "", source: "", status: "" },

      // Admin & Simulator
      ongletAdmin: "simulateur",
      adminUsers: [],
      adminHouseholds: [],
      adminSensors: [],
      adminServices: [],
      adminNotifs: [],
      simForm: { device_id: "SENSOR-001", steps: 2 },
      simCustom: { temperature: 75, smoke_level: 850, gas_level: 700 },
      simResultat: null,
      nouveauMenage: { code: "", quartier_id: "", address_label: "", contact_phone: "" },
      nouveauCapteur: { device_id: "", household_id: "", temp_threshold: 55, smoke_threshold: 600, consecutive_required: 2 },
      nouvelUtilisateur: { full_name: "", email: "", role: "citizen", quartier_id: null, password: "" },
    };
  },

  computed: {
    gravites() {
      return ["petit", "moyen", "grave"];
    },
    estRoleCommande() {
      return this.utilisateur && ["firefighter", "admin"].includes(this.utilisateur.role);
    },
    estVueLarge() {
      return ["pompiers", "analytique", "admin"].includes(this.vue);
    },
    texteUrgence() {
      if (!this.emergencyServices.length) return "Configuration administrateur requise";
      return this.emergencyServices.map(s => `${s.name}: ${s.phone}`).join(" · ");
    },
    conseilsActifs() {
      return this.conseils[this.langue] || this.conseils.fr;
    },
    nonLues() {
      return this.notifications.filter(n => !n.read_at).length;
    },
    interventionsActives() {
      return this.interventions.filter(iv => iv.status !== "resolved");
    },
    interventionsHistorique() {
      return this.interventions.filter(iv => iv.status === "resolved");
    },
    interventionsAffichees() {
      return this.ongletPompier === "actives" ? this.interventionsActives : this.interventionsHistorique;
    },
    ongletsVisibles() {
      const role = this.utilisateur ? this.utilisateur.role : "citizen";
      if (role === "neighborhood_chief") {
        return [
          { id: "chef", label: this.t("onglet_chef"), icone: "i-shield", badge: this.alertesChef.length },
          { id: "carte", label: this.t("onglet_carte"), icone: "i-map", badge: 0 },
          { id: "securite", label: this.t("onglet_securite"), icone: "i-bell", badge: 0 },
        ];
      }
      if (role === "firefighter") {
        return [
          { id: "pompiers", label: this.t("onglet_pompiers"), icone: "i-truck", badge: this.interventionsActives.length },
          { id: "carte", label: this.t("onglet_carte"), icone: "i-map", badge: 0 },
          { id: "alertes", label: this.t("onglet_alertes"), icone: "i-bell", badge: this.alertes.length },
          { id: "analytique", label: this.t("onglet_analytique"), icone: "i-chart", badge: 0 },
        ];
      }
      if (role === "household_head") {
        return [
          { id: "menage", label: this.t("onglet_menage"), icone: "i-home", badge: 0 },
          { id: "carte", label: this.t("onglet_carte"), icone: "i-map", badge: 0 },
          { id: "alertes", label: this.t("onglet_alertes"), icone: "i-bell", badge: this.alertes.length },
          { id: "securite", label: this.t("onglet_securite"), icone: "i-shield", badge: 0 },
        ];
      }
      if (role === "admin") {
        return [
          { id: "analytique", label: this.t("onglet_analytique"), icone: "i-chart", badge: 0 },
          { id: "admin", label: this.t("onglet_admin"), icone: "i-sliders", badge: 0 },
          { id: "pompiers", label: this.t("onglet_pompiers"), icone: "i-truck", badge: this.interventionsActives.length },
          { id: "carte", label: this.t("onglet_carte"), icone: "i-map", badge: 0 },
          { id: "alertes", label: this.t("onglet_alertes"), icone: "i-bell", badge: this.alertes.length },
        ];
      }
      return [
        { id: "carte", label: this.t("onglet_carte"), icone: "i-map", badge: 0 },
        { id: "alertes", label: this.t("onglet_alertes"), icone: "i-bell", badge: this.alertes.length },
        { id: "stats", label: this.t("onglet_stats"), icone: "i-chart", badge: 0 },
        { id: "securite", label: this.t("onglet_securite"), icone: "i-shield", badge: 0 },
      ];
    },
    communes() {
      return ORDRE_COMMUNES.map(nom => ({
        nom,
        quartiers: this.quartiers
          .filter(q => q.commune === nom)
          .sort((a, b) => a.nom.localeCompare(b.nom)),
      })).filter(c => c.quartiers.length > 0);
    },
    maxQuartier() {
      return Math.max(1, ...this.stats.par_quartier.map(q => q.total));
    },
    maxGravite() {
      return Math.max(1, ...this.stats.par_gravite.map(g => g.total));
    },
    maxCauseAnalytique() {
      if (!this.analytique || !this.analytique.by_cause.length) return 1;
      return Math.max(1, ...this.analytique.by_cause.map(c => c.total));
    },
    maxMoisAnalytique() {
      if (!this.analytique || !this.analytique.trends.monthly.length) return 1;
      return Math.max(1, ...this.analytique.trends.monthly.map(m => m.reported));
    },
    evenementsTries() {
      if (!this.detail) return [];
      return [...this.detail.evenements].sort((a, b) => new Date(b.date) - new Date(a.date));
    },
  },

  async mounted() {
    document.documentElement.lang = this.langue;
    await this.$nextTick();

    this.initialiserCarte();
    await Promise.all([
      this.chargerQuartiers(),
      this.chargerCommunes(),
      this.chargerServicesUrgence(),
      this.chargerConseils(),
    ]);
    this.dessinerQuartiers();
    this.cadrerSurLaVille();
    await this.restaurerSession();
    await this.actualiser();
    this.carte.invalidateSize();
    this.demarrerTempsReel();

    setInterval(() => {
      if (!document.hidden) this.actualiser();
    }, 20000);
  },

  methods: {
    t(cle, params) {
      let texte = (TEXTES[this.langue] && TEXTES[this.langue][cle]) || TEXTES.fr[cle] || cle;
      if (params) {
        Object.keys(params).forEach(nom => {
          texte = texte.split("{" + nom + "}").join(params[nom]);
        });
      }
      return texte;
    },

    changerLangue(code) {
      this.langue = code;
      document.documentElement.lang = code;
      try { localStorage.setItem("langue", code); } catch (_err) {}
    },

    texteCompteur() {
      const n = this.alertes.length;
      if (n === 0) return this.t("compteur_0");
      if (n === 1) return this.t("compteur_1");
      return this.t("compteur_n", { n });
    },

    erreurTexte(donnees) {
      const cle = "err_" + (donnees.cle || "");
      const traduit = this.t(cle);
      return traduit !== cle ? traduit : (donnees.erreur || this.t("msg_serveur"));
    },

    afficher(texte, type = "ok") {
      this.message = texte;
      this.typeMessage = type;
      clearTimeout(this.minuteur);
      this.minuteur = setTimeout(() => { this.message = ""; }, 4200);
    },

    libelleCause(code) {
      return LIBELLES_CAUSES[code] || code;
    },

    communeIdParNom(nom) {
      const found = this.communesList.find(c => c.nom === nom);
      return found ? found.id : "";
    },

    /* ----- Authentification & Sessions ----- */
    async restaurerSession() {
      if (!lireToken()) return;
      const { ok, donnees } = await appel("/auth/me");
      if (ok && donnees.user) {
        this.utilisateur = donnees.user;
        this.dirigerSelonRole();
        await this.chargerDonneesRole();
      } else {
        sauverToken("");
        this.utilisateur = null;
      }
    },

    dirigerSelonRole() {
      const role = this.utilisateur ? this.utilisateur.role : "citizen";
      const mapVue = {
        firefighter: "pompiers",
        neighborhood_chief: "chef",
        household_head: "menage",
        admin: "analytique",
        citizen: "carte",
      };
      this.changerVue(mapVue[role] || "carte");
    },

    async seConnecter() {
      const { ok, donnees } = await appel("/auth/login", "POST", this.authForm);
      if (ok) {
        sauverToken(donnees.access_token);
        this.utilisateur = donnees.user;
        this.ouvertAuth = false;
        this.afficher("Connecté : " + donnees.user.full_name);
        this.dirigerSelonRole();
        this.demarrerTempsReel();
        await this.actualiser();
      } else {
        this.afficher(this.erreurTexte(donnees), "erreur");
      }
    },

    async connexionDemo(email) {
      this.authForm.identifier = email;
      this.authForm.password = "DemoPassword2026!";
      await this.seConnecter();
    },

    async sinscrire() {
      const { ok, donnees } = await appel("/auth/register", "POST", this.regForm);
      if (ok) {
        sauverToken(donnees.access_token);
        this.utilisateur = donnees.user;
        this.ouvertAuth = false;
        this.afficher("Compte citoyen créé !");
        this.demarrerTempsReel();
        await this.actualiser();
      } else {
        this.afficher(this.erreurTexte(donnees), "erreur");
      }
    },

    seDeconnecter() {
      sauverToken("");
      this.utilisateur = null;
      this.notifications = [];
      this.interventions = [];
      this.alertesChef = [];
      this.ouvertAuth = false;
      this.changerVue("carte");
      this.demarrerTempsReel();
    },

    /* ----- Temps réel SSE ----- */
    demarrerTempsReel() {
      if (this.sseSource) {
        this.sseSource.close();
        this.sseSource = null;
      }
      this.sseSource = connecterFluxSSE((eventType, _data) => {
        if (eventType === "connected") {
          this.connecte = true;
          return;
        }
        this.actualiser();
      });
    },

    /* ----- Navigation ----- */
    changerVue(nom) {
      this.vue = nom;
      this.$nextTick(() => {
        if (nom === "carte" && this.carte) this.carte.invalidateSize();
        if (nom === "pompiers") this.synchroniserCartePompier();
        if (nom === "analytique") this.synchroniserCarteHotspots();
      });
    },

    async ouvrirDetail(id) {
      try {
        const { ok, donnees } = await appel("/alertes/" + id);
        if (ok) this.detail = donnees;
        else this.afficher(this.erreurTexte(donnees), "erreur");
      } catch (_err) {
        this.afficher(this.t("msg_serveur"), "erreur");
      }
    },

    fermerDetail() {
      this.detail = null;
    },

    async rechargerDetail() {
      if (!this.detail) return;
      try {
        const { ok, donnees } = await appel("/alertes/" + this.detail.id);
        if (ok) this.detail = donnees;
      } catch (_err) {}
    },

    voirSurCarte(alerte) {
      this.detail = null;
      this.changerVue("carte");
      setTimeout(() => {
        if (this.carte) {
          this.carte.invalidateSize();
          this.carte.flyTo([alerte.latitude, alerte.longitude], 16, { duration: 1.0 });
        }
      }, 150);
    },

    /* ----- Carte Principale ----- */
    creerCouchesCarte() {
      let plan;
      if (window.maplibregl && L.maplibreGL) {
        plan = L.maplibreGL({
          style: "https://tiles.openfreemap.org/styles/liberty",
          attribution: "OpenFreeMap © OpenStreetMap",
        });
      } else {
        plan = L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", {
          maxZoom: 19,
          attribution: "© OpenStreetMap",
        });
      }
      const sat = L.tileLayer(
        CLE_MAPTILER
          ? "https://api.maptiler.com/tiles/satellite-v2/{z}/{x}/{y}.jpg?key=" + CLE_MAPTILER
          : "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
        { maxZoom: 19, attribution: "© Esri" }
      );
      return { plan, satellite: sat };
    },

    initialiserCarte() {
      this.carte = L.map("carte", { zoomControl: false, attributionControl: false }).setView([-2.505, 28.86], 13);
      L.control.attribution({ position: "bottomleft", prefix: false }).addTo(this.carte);
      this.couches = this.creerCouchesCarte();
      this.couches.plan.addTo(this.carte);
      this.marqueurs = L.layerGroup().addTo(this.carte);
      this.etiquettes = L.layerGroup().addTo(this.carte);
    },

    changerFond(nom) {
      if (nom === this.fond) return;
      this.carte.removeLayer(this.couches[this.fond]);
      this.fond = nom;
      this.couches[nom].addTo(this.carte);
      if (this.couches[nom].bringToBack) this.couches[nom].bringToBack();
      this.carte.getContainer().classList.toggle("fond-satellite", nom === "satellite");
    },

    cadrerSurLaVille() {
      if (this.quartiers.length === 0) return;
      const limites = L.latLngBounds(this.quartiers.map(q => [q.latitude, q.longitude]));
      this.carte.fitBounds(limites, { padding: [60, 60] });
    },

    dessinerQuartiers() {
      this.etiquettes.clearLayers();
      this.quartiers.forEach(q => {
        const texte = document.createElement("span");
        texte.className = "etiquette";
        texte.textContent = q.nom;
        L.marker([q.latitude, q.longitude], {
          icon: L.divIcon({ className: "", html: texte, iconSize: [0, 0] }),
          interactive: false,
          keyboard: false,
        }).addTo(this.etiquettes);
      });
    },

    basculerQuartiers() {
      this.afficherQuartiers = !this.afficherQuartiers;
      if (this.afficherQuartiers) this.etiquettes.addTo(this.carte);
      else this.carte.removeLayer(this.etiquettes);
    },

    localiser() {
      if (!navigator.geolocation) {
        this.afficher(this.t("msg_position"), "erreur");
        return;
      }
      navigator.geolocation.getCurrentPosition(
        pos => {
          const pt = [pos.coords.latitude, pos.coords.longitude];
          if (this.position) this.carte.removeLayer(this.position);
          this.position = L.circleMarker(pt, {
            radius: 8, color: "#ffffff", weight: 3, fillColor: "#1a73e8", fillOpacity: 1,
          }).addTo(this.carte);
          this.carte.flyTo(pt, 16, { duration: 1 });
        },
        () => this.afficher(this.t("msg_position"), "erreur"),
        { enableHighAccuracy: true, timeout: 10000 }
      );
    },

    dessinerCarte() {
      const signature = JSON.stringify(this.alertes.map(a => [a.id, a.gravite, a.statut]));
      if (signature === this.signatureCarte) return;
      this.signatureCarte = signature;

      this.marqueurs.clearLayers();
      this.alertes.forEach(a => {
        const icone = L.divIcon({
          className: "",
          html: htmlPin(a.gravite, a.statut === "confirme"),
          iconSize: [34, 42],
          iconAnchor: [17, 42],
          popupAnchor: [0, -38],
        });
        L.marker([a.latitude, a.longitude], { icon: icone })
          .bindPopup(() => this.construirePopup(a), { closeButton: false })
          .addTo(this.marqueurs);
      });
    },

    construirePopup(a) {
      const boite = document.createElement("div");
      boite.className = "popup";
      const titre = document.createElement("h4");
      titre.textContent = a.quartier + " (" + a.commune + ")";
      const date = document.createElement("p");
      date.className = "popup-date";
      date.textContent = this.t("signale") + " " + this.ilYA(a.debut);
      const statut = document.createElement("div");
      statut.className = "popup-statut " + a.statut;
      statut.textContent = (a.statut === "confirme" ? this.t("statut_confirme") : this.t("statut_a_confirmer")) +
        " · " + this.t("gravite_" + a.gravite);
      const bouton = document.createElement("button");
      bouton.className = "popup-bouton";
      bouton.textContent = this.t("voir_complet");
      bouton.addEventListener("click", () => {
        this.carte.closePopup();
        this.ouvrirDetail(a.id);
      });
      boite.append(titre, date, statut, bouton);
      return boite;
    },

    /* ----- Chargement des données ----- */
    async actualiser() {
      await Promise.all([this.chargerAlertes(), this.chargerStats(), this.chargerDonneesRole()]);
      await this.rechargerDetail();
    },

    async chargerDonneesRole() {
      if (!this.utilisateur) return;
      const role = this.utilisateur.role;
      await this.chargerNotifications();
      if (role === "firefighter" || role === "admin") {
        await this.chargerInterventions();
        await this.chargerAnalytique();
      }
      if (role === "neighborhood_chief") {
        await this.chargerAlertesChef();
      }
      if (role === "household_head") {
        await this.chargerMonMenage();
      }
      if (role === "admin") {
        await this.chargerAdminDonnees();
      }
    },

    async chargerQuartiers() {
      try {
        const { donnees } = await appel("/quartiers");
        this.quartiers = Array.isArray(donnees) ? donnees : [];
      } catch (_err) {
        this.connecte = false;
      }
    },

    async chargerCommunes() {
      try {
        const { donnees } = await appel("/communes");
        this.communesList = Array.isArray(donnees) ? donnees : [];
      } catch (_err) {}
    },

    async chargerServicesUrgence() {
      try {
        const { donnees } = await appel("/emergency-services");
        this.emergencyServices = Array.isArray(donnees) ? donnees : [];
      } catch (_err) {}
    },

    async chargerConseils() {
      try {
        const { donnees } = await appel("/safety-guidance");
        if (donnees && donnees.fr) this.conseils = donnees;
      } catch (_err) {}
    },

    async chargerAlertes() {
      try {
        const { ok, donnees } = await appel("/alertes/actives");
        if (ok) {
          this.alertes = donnees;
          this.connecte = true;
          this.dessinerCarte();
        }
      } catch (_err) {
        this.connecte = false;
      }
    },

    async chargerStats() {
      try {
        const { ok, donnees } = await appel("/stats");
        if (ok) this.stats = donnees;
      } catch (_err) {}
    },

    async chargerNotifications() {
      const { ok, donnees } = await appel("/notifications");
      if (ok) this.notifications = donnees;
    },

    async ouvrirNotifications() {
      this.ouvertNotifs = true;
      await this.chargerNotifications();
    },

    async marquerNotifLue(n) {
      if (n.read_at) return;
      const { ok } = await appel("/notifications/" + n.id + "/read", "PATCH");
      if (ok) await this.chargerNotifications();
    },

    async toutMarquerLu() {
      const { ok } = await appel("/notifications/read-all", "POST", {});
      if (ok) await this.chargerNotifications();
    },

    /* ----- Actions Citoyen ----- */
    async signaler() {
      if (!this.quartierId) {
        this.afficher(this.t("msg_choisir_quartier"), "erreur");
        return;
      }
      this.envoi = true;
      try {
        const { ok, donnees } = await appel("/alertes", "POST", {
          quartier_id: this.quartierId,
          gravite: this.gravite,
          description: this.description,
        });
        if (ok) {
          const quartier = this.quartiers.find(q => q.id === this.quartierId);
          this.afficher(this.t("msg_envoyee"));
          this.description = "";
          this.ouvertSignaler = false;
          this.changerVue("carte");
          await this.actualiser();
          if (quartier && this.carte) {
            this.carte.flyTo([quartier.latitude, quartier.longitude], 15, { duration: 1.2 });
          }
        } else {
          this.afficher(this.erreurTexte(donnees), "erreur");
        }
      } catch (_err) {
        this.afficher(this.t("msg_serveur"), "erreur");
      }
      this.envoi = false;
    },

    async confirmer(id) {
      const { ok, donnees } = await appel("/alertes/" + id + "/confirmer", "POST");
      if (ok) {
        this.afficher(this.t("msg_merci_confirmation"));
        await this.actualiser();
      } else {
        this.afficher(this.erreurTexte(donnees), "erreur");
      }
    },

    async eteindre(alerte) {
      const annulation = alerte.mienne && alerte.statut !== "confirme";
      if (!confirm(this.t(annulation ? "q_annuler" : "q_eteint"))) return;
      const { ok, donnees } = await appel("/alertes/" + alerte.id + "/eteint", "PATCH");
      if (ok) {
        this.afficher(this.t(donnees.statut === "eteint" ? "msg_clos" : "msg_extinction"));
        await this.actualiser();
      } else {
        this.afficher(this.erreurTexte(donnees), "erreur");
      }
    },

    /* ----- Actions Pompiers ----- */
    async chargerInterventions() {
      const { ok, donnees } = await appel("/interventions");
      if (ok) {
        this.interventions = donnees;
        if (this.vue === "pompiers") this.synchroniserCartePompier();
      }
    },

    synchroniserCartePompier() {
      const el = document.getElementById("cartePompiers");
      if (!el) return;
      if (!this.cartePompiers) {
        this.cartePompiers = L.map("cartePompiers").setView([-2.505, 28.855], 13);
        L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", { maxZoom: 19 }).addTo(this.cartePompiers);
        this.marqueursPompiers = L.layerGroup().addTo(this.cartePompiers);
      }
      this.cartePompiers.invalidateSize();
      this.marqueursPompiers.clearLayers();
      this.interventionsActives.forEach(iv => {
        if (!iv.location.latitude || !iv.location.longitude) return;
        const icone = L.divIcon({
          className: "",
          html: htmlPin(iv.alert.gravite || "grave", true),
          iconSize: [34, 42],
          iconAnchor: [17, 42],
        });
        L.marker([iv.location.latitude, iv.location.longitude], { icon: icone })
          .bindPopup(`<strong>${iv.location.quartier}</strong><br>${iv.household ? iv.household.address_label : iv.alert.description}`)
          .addTo(this.marqueursPompiers);
      });
    },

    centrerCartePompier(iv) {
      if (this.cartePompiers && iv.location.latitude && iv.location.longitude) {
        this.cartePompiers.flyTo([iv.location.latitude, iv.location.longitude], 16, { duration: 0.8 });
      }
    },

    async accepterIntervention(id) {
      const { ok, donnees } = await appel(`/interventions/${id}/accept`, "POST", {});
      if (ok) {
        this.afficher("Intervention acceptée.");
        await this.actualiser();
      } else {
        this.afficher(this.erreurTexte(donnees), "erreur");
      }
    },

    async rejeterIntervention(id) {
      const reason = prompt("Motif du rejet :") || "";
      const { ok, donnees } = await appel(`/interventions/${id}/reject`, "POST", { reason });
      if (ok) {
        this.afficher("Intervention rejetée.");
        await this.actualiser();
      } else {
        this.afficher(this.erreurTexte(donnees), "erreur");
      }
    },

    async majStatutIntervention(id, status) {
      const { ok, donnees } = await appel(`/interventions/${id}/status`, "PATCH", { status });
      if (ok) {
        this.afficher("Statut mis à jour : " + this.t("st_" + status));
        await this.actualiser();
      } else {
        this.afficher(this.erreurTexte(donnees), "erreur");
      }
    },

    ouvrirResolution(iv) {
      this.ivAResoudre = iv;
      this.resForm = {
        cause_category: "electrical_fault",
        report: "",
        damage_summary: "",
        casualties_reported: 0,
      };
    },

    async confirmerResolution() {
      if (!this.ivAResoudre) return;
      const { ok, donnees } = await appel(`/interventions/${this.ivAResoudre.id}/status`, "PATCH", {
        status: "resolved",
        ...this.resForm,
      });
      if (ok) {
        this.ivAResoudre = null;
        this.afficher("Intervention clôturée et enregistrée !");
        await this.actualiser();
      } else {
        this.afficher(this.erreurTexte(donnees), "erreur");
      }
    },

    /* ----- Actions Chef de Quartier ----- */
    async chargerAlertesChef() {
      const { ok, donnees } = await appel("/chief/alerts");
      if (ok) this.alertesChef = donnees;
    },

    async chefConfirmerReception(alertId) {
      const { ok, donnees } = await appel(`/chief/alerts/${alertId}/acknowledge`, "POST", {});
      if (ok) {
        this.afficher(this.t("chef_recu_ok"));
        await this.actualiser();
      } else {
        this.afficher(this.erreurTexte(donnees), "erreur");
      }
    },

    async chefAssistance(alertId) {
      const { ok, donnees } = await appel(`/chief/alerts/${alertId}/community-assistance`, "POST", {
        notes: "Assistance communautaire organisée par le chef de quartier",
      });
      if (ok) {
        this.afficher(this.t("chef_assistance_ok"));
        await this.actualiser();
      } else {
        this.afficher(this.erreurTexte(donnees), "erreur");
      }
    },

    /* ----- Actions Chef de Ménage ----- */
    async chargerMonMenage() {
      const { ok, donnees } = await appel("/households/me");
      if (ok) this.monMenage = donnees;
    },

    async signalerMenage() {
      if (!confirm("Déclarer une urgence incendie pour votre ménage ?")) return;
      const { ok, donnees } = await appel("/households/me/alerts", "POST", {
        gravite: "grave",
        description: "Alerte manuelle déclenchée par le chef de ménage",
      });
      if (ok) {
        this.afficher("Alerte transmise aux pompiers et au chef de quartier !");
        await this.actualiser();
      } else {
        this.afficher(this.erreurTexte(donnees), "erreur");
      }
    },

    /* ----- Analytique ----- */
    async chargerAnalytique() {
      const params = new URLSearchParams();
      Object.entries(this.filtresAnalytique).forEach(([k, v]) => {
        if (v !== "" && v !== null) params.set(k, v);
      });
      const qs = params.toString();
      const { ok, donnees } = await appel("/analytics/overview" + (qs ? "?" + qs : ""));
      if (ok) {
        this.analytique = donnees;
        if (this.vue === "analytique") {
          this.$nextTick(() => this.synchroniserCarteHotspots());
        }
      }
    },

    synchroniserCarteHotspots() {
      const el = document.getElementById("carteHotspots");
      if (!el || !this.analytique) return;
      if (!this.carteHotspots) {
        this.carteHotspots = L.map("carteHotspots").setView([-2.505, 28.855], 13);
        L.tileLayer("https://tile.openstreetmap.org/{z}/{x}/{y}.png", { maxZoom: 19 }).addTo(this.carteHotspots);
        this.coucheHotspots = L.layerGroup().addTo(this.carteHotspots);
      }
      this.carteHotspots.invalidateSize();
      this.coucheHotspots.clearLayers();
      this.analytique.hotspots.forEach(h => {
        const color = h.status === "resolved" ? "#1b7a3d" : h.status === "false_alarm" ? "#64748b" : "#c8102e";
        L.circleMarker([h.latitude, h.longitude], {
          radius: 7 + h.weight * 4,
          color,
          fillColor: color,
          fillOpacity: 0.45,
          weight: 2,
        })
          .bindPopup(`<strong>${h.quartier}</strong> (${h.commune})<br>Source: ${h.source} · ${h.status}`)
          .addTo(this.coucheHotspots);
      });
    },

    /* ----- Administration & Simulateur ----- */
    async chargerAdminDonnees() {
      const [uRes, hRes, sRes, svcRes, nRes] = await Promise.all([
        appel("/admin/users"),
        appel("/households"),
        appel("/sensors"),
        appel("/admin/emergency-services"),
        appel("/notifications?all=1"),
      ]);
      if (uRes.ok) this.adminUsers = uRes.donnees;
      if (hRes.ok) this.adminHouseholds = hRes.donnees;
      if (sRes.ok) this.adminSensors = sRes.donnees;
      if (svcRes.ok) this.adminServices = svcRes.donnees;
      if (nRes.ok) this.adminNotifs = nRes.donnees;
    },

    async simulerCapteur(deviceId, scenario, steps) {
      const { ok, donnees } = await appel("/simulator/trigger", "POST", {
        device_id: deviceId,
        scenario,
        steps,
      });
      if (ok) {
        this.simResultat = donnees;
        this.afficher(`Simulation ${scenario} (${steps}x) exécutée sur ${deviceId}`);
        await this.actualiser();
      } else {
        this.afficher(this.erreurTexte(donnees), "erreur");
      }
    },

    async envoyerMesureManuelle() {
      const { ok, donnees } = await appel("/sensors/readings", "POST", {
        device_id: this.simForm.device_id,
        ...this.simCustom,
      });
      if (ok) {
        this.simResultat = donnees;
        this.afficher("Mesure capteur enregistrée (" + donnees.evaluation.risk_level + ")");
        await this.actualiser();
      } else {
        this.afficher(this.erreurTexte(donnees), "erreur");
      }
    },

    async creerMenageAdmin() {
      const { ok, donnees } = await appel("/households", "POST", this.nouveauMenage);
      if (ok) {
        this.nouveauMenage = { code: "", quartier_id: "", address_label: "", contact_phone: "" };
        this.afficher("Ménage enregistré !");
        await this.chargerAdminDonnees();
      } else {
        this.afficher(this.erreurTexte(donnees), "erreur");
      }
    },

    async creerCapteurAdmin() {
      const { ok, donnees } = await appel("/sensors", "POST", this.nouveauCapteur);
      if (ok) {
        this.nouveauCapteur = { device_id: "", household_id: "", temp_threshold: 55, smoke_threshold: 600, consecutive_required: 2 };
        this.afficher("Capteur enregistré !");
        await this.chargerAdminDonnees();
      } else {
        this.afficher(this.erreurTexte(donnees), "erreur");
      }
    },

    async creerUtilisateurAdmin() {
      const { ok, donnees } = await appel("/admin/users", "POST", this.nouvelUtilisateur);
      if (ok) {
        this.nouvelUtilisateur = { full_name: "", email: "", role: "citizen", quartier_id: null, password: "" };
        this.afficher("Utilisateur créé !");
        await this.chargerAdminDonnees();
      } else {
        this.afficher(this.erreurTexte(donnees), "erreur");
      }
    },

    async basculerActifUser(u) {
      const { ok } = await appel("/admin/users/" + u.id, "PATCH", { is_active: !u.is_active });
      if (ok) await this.chargerAdminDonnees();
    },

    async majServiceAdmin(s) {
      const { ok } = await appel("/admin/emergency-services/" + s.id, "PATCH", {
        name: s.name,
        phone: s.phone,
      });
      if (ok) {
        this.afficher("Numéro d'urgence mis à jour.");
        await this.chargerServicesUrgence();
      }
    },

    /* ----- Formatage ----- */
    texteStatut(a) {
      if (a.statut === "confirme") return this.t("statut_confirme");
      if (a.statut === "eteint") return this.t("statut_eteint");
      return this.t("statut_a_confirmer");
    },

    texteEteint(a) {
      if (a.mienne && a.statut !== "confirme") return this.t("annuler_alerte");
      if (a.deja_eteint) return this.t("extinction_ok");
      return this.t("eteint", { a: a.extinctions, b: a.extinctions_requises });
    },

    texteEvenement(e) {
      if (e.type === "signale") return this.t("ev_signale") + " · " + this.t("gravite_" + e.gravite);
      return this.t("ev_" + e.type);
    },

    pourcentage(a) {
      return Math.min(100, Math.round((a.confirmations / a.confirmations_requises) * 100));
    },

    ilYA(iso) {
      if (!iso) return "–";
      const minutes = Math.max(0, Math.round((Date.now() - new Date(iso + "Z").getTime()) / 60000));
      if (minutes < 1) return this.t("a_linstant");
      if (minutes < 60) return this.t("il_y_a_min", { n: minutes });
      if (minutes < 1440) return this.t("il_y_a_h", { n: Math.floor(minutes / 60) });
      return this.t("il_y_a_j", { n: Math.floor(minutes / 1440) });
    },

    duree(minutes) {
      if (minutes === null || minutes === undefined) return "–";
      if (minutes < 60) return this.t("duree_min", { n: minutes });
      return this.t("duree_h", { h: Math.floor(minutes / 60), m: minutes % 60 });
    },

    largeur(valeur, maximum) {
      return Math.round((valeur / Math.max(1, maximum)) * 100);
    },
  },
}).mount("#app");
