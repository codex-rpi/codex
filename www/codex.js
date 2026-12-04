/*
 * CODEX shared page script: interface language and the home page notice board.
 *
 * Language: each phone's own language is used when CODEX has it; the menu on the
 * home page changes it, and the choice is remembered on that device. Pages call
 * T("English text") for words they build in code; fixed words on the page are
 * swapped in automatically when it loads. Your content (articles, files, place
 * names) is never translated.
 *
 * To fix a translation, edit its line below. Keys are the English text exactly.
 */
(function () {
  const LANGS = { en: "English", es: "Español", fr: "Français", pt: "Português", de: "Deutsch" };

  // English text -> [Spanish, French, Portuguese, German]
  const STRINGS = {
    // Home page
    "Works offline": ["Funciona sin conexión", "Fonctionne hors ligne", "Funciona offline", "Funktioniert offline"],
    "Compact Offline Data Explorer": ["Explorador compacto de datos sin conexión", "Explorateur de données hors ligne compact",
      "Explorador compacto de dados offline", "Kompakter Offline-Datenexplorer"],
    "Reference material, maps and important files, stored on this device. No internet needed.": [
      "Material de consulta, mapas y archivos importantes, guardados en este dispositivo. No necesita internet.",
      "Documents de référence, cartes et fichiers importants, stockés sur cet appareil. Pas besoin d'internet.",
      "Material de referência, mapas e arquivos importantes, guardados neste dispositivo. Não precisa de internet.",
      "Nachschlagewerke, Karten und wichtige Dateien, auf diesem Gerät gespeichert. Kein Internet nötig."],
    "Search everything": ["Buscar en todo", "Tout rechercher", "Pesquisar em tudo", "Alles durchsuchen"],
    "Search": ["Buscar", "Rechercher", "Pesquisar", "Suchen"],
    "Files": ["Archivos", "Fichiers", "Arquivos", "Dateien"],
    "Documents, PDFs and records. Browse and download, no login needed.": [
      "Documentos, PDF y registros. Explora y descarga sin iniciar sesión.",
      "Documents, PDF et dossiers. Parcourez et téléchargez sans connexion.",
      "Documentos, PDFs e registros. Navegue e baixe sem login.",
      "Dokumente, PDFs und Unterlagen. Ansehen und herunterladen, ohne Anmeldung."],
    "Library": ["Biblioteca", "Bibliothèque", "Biblioteca", "Bibliothek"],
    "Wikipedia, medical references, repair guides, books and courses.": [
      "Wikipedia, referencias médicas, guías de reparación, libros y cursos.",
      "Wikipédia, références médicales, guides de réparation, livres et cours.",
      "Wikipédia, referências médicas, guias de reparo, livros e cursos.",
      "Wikipedia, medizinische Nachschlagewerke, Reparaturanleitungen, Bücher und Kurse."],
    "Maps": ["Mapas", "Cartes", "Mapas", "Karten"],
    "Street map of your region. Pan and zoom without internet.": [
      "Mapa de calles de tu región. Muévete y haz zoom sin internet.",
      "Plan des rues de votre région. Déplacez-vous et zoomez sans internet.",
      "Mapa de ruas da sua região. Mova e amplie sem internet.",
      "Straßenkarte Ihrer Region. Verschieben und zoomen ohne Internet."],
    "Checking…": ["Comprobando…", "Vérification…", "Verificando…", "Wird geprüft…"],
    "Ready": ["Listo", "Prêt", "Pronto", "Bereit"],
    "Not available": ["No disponible", "Indisponible", "Indisponível", "Nicht verfügbar"],
    "No libraries added yet": ["Aún no hay bibliotecas", "Aucune bibliothèque pour l'instant", "Nenhuma biblioteca ainda",
      "Noch keine Bibliotheken"],
    "No map added yet": ["Aún no hay mapa", "Aucune carte pour l'instant", "Nenhum mapa ainda", "Noch keine Karte"],
    "Connect to the": ["Conéctate a la red Wi-Fi", "Connectez-vous au Wi-Fi", "Conecte-se ao Wi-Fi", "Verbinden Sie sich mit dem WLAN"],
    "Wi-Fi, then open": ["y abre", "puis ouvrez", "e abra", "und öffnen Sie dann"],
    "(or": ["(o", "(ou", "(ou", "(oder"],
    "On the same Wi-Fi as CODEX, open": ["En la misma red Wi-Fi que CODEX, abre", "Sur le même Wi-Fi que CODEX, ouvrez",
      "Na mesma rede Wi-Fi do CODEX, abra", "Im selben WLAN wie CODEX öffnen Sie"],
    "). If your phone warns that the network has no internet, choose to stay connected.": [
      "). Si tu teléfono avisa que la red no tiene internet, elige seguir conectado.",
      "). Si votre téléphone signale que le réseau n'a pas d'internet, choisissez de rester connecté.",
      "). Se o seu celular avisar que a rede não tem internet, escolha continuar conectado.",
      "). Wenn Ihr Handy meldet, dass das Netz kein Internet hat, wählen Sie „Verbunden bleiben“."],
    "Admin": ["Administración", "Administration", "Administração", "Verwaltung"],
    "(password required).": ["(requiere contraseña).", "(mot de passe requis).", "(requer senha).", "(Passwort erforderlich)."],
    "Notice": ["Aviso", "Avis", "Aviso", "Hinweis"],
    "Updated {date}": ["Actualizado el {date}", "Mis à jour le {date}", "Atualizado em {date}", "Aktualisiert am {date}"],
    "Language": ["Idioma", "Langue", "Idioma", "Sprache"],

    // Search page
    "← Home": ["← Inicio", "← Accueil", "← Início", "← Start"],
    "Show only": ["Mostrar solo", "Afficher seulement", "Mostrar só", "Nur anzeigen"],
    "All": ["Todo", "Tout", "Tudo", "Alle"],
    "Places": ["Lugares", "Lieux", "Lugares", "Orte"],
    "Wiki": ["Wiki", "Wiki", "Wiki", "Wiki"],
    "Books": ["Libros", "Livres", "Livros", "Bücher"],
    "Medical": ["Médico", "Médical", "Médico", "Medizin"],
    "Your files": ["Tus archivos", "Vos fichiers", "Seus arquivos", "Ihre Dateien"],
    "File": ["Archivo", "Fichier", "Arquivo", "Datei"],
    "See all ›": ["Ver todo ›", "Tout voir ›", "Ver tudo ›", "Alle anzeigen ›"],
    "Show {n} more": ["Mostrar {n} más", "Afficher {n} de plus", "Mostrar mais {n}", "{n} weitere anzeigen"],
    "Showing results for": ["Mostrando resultados de", "Résultats pour", "Mostrando resultados para", "Ergebnisse für"],
    "Search for “{q}” instead": ["Buscar “{q}” en su lugar", "Rechercher plutôt « {q} »", "Pesquisar “{q}” em vez disso",
      "Stattdessen nach „{q}“ suchen"],
    "Did you mean": ["¿Quisiste decir", "Vouliez-vous dire", "Você quis dizer", "Meinten Sie"],
    "Searching…": ["Buscando…", "Recherche…", "Pesquisando…", "Suche läuft…"],
    "Nothing found for “{q}”.": ["No se encontró nada para “{q}”.", "Aucun résultat pour « {q} ».",
      "Nada encontrado para “{q}”.", "Nichts gefunden für „{q}“."],
    "Nothing found in {what} for “{q}”.": ["No se encontró nada en {what} para “{q}”.", "Aucun résultat dans {what} pour « {q} ».",
      "Nada encontrado em {what} para “{q}”.", "Nichts gefunden in {what} für „{q}“."],
    "Best matches": ["Mejores resultados", "Meilleurs résultats", "Melhores resultados", "Beste Treffer"],
    "Search isn't available right now.": ["La búsqueda no está disponible ahora.", "La recherche n'est pas disponible pour le moment.",
      "A pesquisa não está disponível agora.", "Die Suche ist gerade nicht verfügbar."],
    "open on map": ["abrir en el mapa", "ouvrir sur la carte", "abrir no mapa", "auf der Karte öffnen"],
    "in {folder}": ["en {folder}", "dans {folder}", "em {folder}", "in {folder}"],

    // File browser
    "Search this folder": ["Buscar en esta carpeta", "Rechercher dans ce dossier", "Pesquisar nesta pasta", "Diesen Ordner durchsuchen"],
    "Loading…": ["Cargando…", "Chargement…", "Carregando…", "Wird geladen…"],
    "Tap a file to open it, or ⬇ to save it to your device.": [
      "Toca un archivo para abrirlo, o ⬇ para guardarlo en tu dispositivo.",
      "Touchez un fichier pour l'ouvrir, ou ⬇ pour l'enregistrer sur votre appareil.",
      "Toque em um arquivo para abri-lo, ou em ⬇ para salvá-lo no seu dispositivo.",
      "Tippen Sie auf eine Datei, um sie zu öffnen, oder auf ⬇, um sie zu speichern."],
    "Nothing matches your search.": ["Nada coincide con tu búsqueda.", "Rien ne correspond à votre recherche.",
      "Nada corresponde à sua pesquisa.", "Nichts passt zu Ihrer Suche."],
    "This folder is empty.": ["Esta carpeta está vacía.", "Ce dossier est vide.", "Esta pasta está vazia.", "Dieser Ordner ist leer."],
    "Folder": ["Carpeta", "Dossier", "Pasta", "Ordner"],
    "Download {name}": ["Descargar {name}", "Télécharger {name}", "Baixar {name}", "{name} herunterladen"],
    "This folder is private.": ["Esta carpeta es privada.", "Ce dossier est privé.", "Esta pasta é privada.", "Dieser Ordner ist privat."],
    "Folder not found.": ["Carpeta no encontrada.", "Dossier introuvable.", "Pasta não encontrada.", "Ordner nicht gefunden."],
    "Couldn't load this folder.": ["No se pudo cargar esta carpeta.", "Impossible de charger ce dossier.",
      "Não foi possível carregar esta pasta.", "Dieser Ordner konnte nicht geladen werden."],

    // Map
    "Search places or addresses": ["Buscar lugares o direcciones", "Rechercher des lieux ou adresses",
      "Pesquisar lugares ou endereços", "Orte oder Adressen suchen"],
    "No places or addresses found.": ["No se encontraron lugares ni direcciones.", "Aucun lieu ni adresse trouvé.",
      "Nenhum lugar ou endereço encontrado.", "Keine Orte oder Adressen gefunden."],
    "Nearby": ["Cerca", "À proximité", "Por perto", "In der Nähe"],
    "⌖ Position": ["⌖ Posición", "⌖ Position", "⌖ Posição", "⌖ Position"],
    "+ Pin": ["+ Marcador", "+ Repère", "+ Marcador", "+ Markierung"],
    "closest to the crosshair": ["más cerca de la mira", "les plus proches du viseur", "mais perto da mira", "am nächsten zum Fadenkreuz"],
    "Hospital": ["Hospital", "Hôpital", "Hospital", "Krankenhaus"],
    "Clinic": ["Clínica", "Clinique", "Clínica", "Arztpraxis"],
    "Pharmacy": ["Farmacia", "Pharmacie", "Farmácia", "Apotheke"],
    "Defibrillator": ["Desfibrilador", "Défibrillateur", "Desfibrilador", "Defibrillator"],
    "Water": ["Agua", "Eau", "Água", "Wasser"],
    "Groceries": ["Comida", "Alimentation", "Mercado", "Lebensmittel"],
    "Fuel": ["Combustible", "Carburant", "Combustível", "Tankstelle"],
    "Police": ["Policía", "Police", "Polícia", "Polizei"],
    "Fire station": ["Bomberos", "Pompiers", "Bombeiros", "Feuerwehr"],
    "Shelter": ["Refugio", "Abri", "Abrigo", "Unterkunft"],
    "Toilets": ["Baños", "Toilettes", "Banheiros", "Toiletten"],
    "Pick what you're looking for.": ["Elige lo que buscas.", "Choisissez ce que vous cherchez.", "Escolha o que você procura.",
      "Wählen Sie, was Sie suchen."],
    "Couldn't reach CODEX.": ["No se pudo conectar con CODEX.", "Impossible de joindre CODEX.", "Não foi possível acessar o CODEX.",
      "CODEX ist nicht erreichbar."],
    "Nearby needs a newer place search. Ask the admin to update place search.": [
      "“Cerca” necesita una búsqueda de lugares más reciente. Pide al administrador que la actualice.",
      "« À proximité » nécessite une recherche de lieux plus récente. Demandez à l'administrateur de la mettre à jour.",
      "“Por perto” precisa de uma pesquisa de lugares mais recente. Peça ao administrador para atualizá-la.",
      "„In der Nähe“ braucht eine neuere Ortssuche. Bitten Sie die Verwaltung, sie zu aktualisieren."],
    "None found within 600 miles. Place search may not cover this area.": [
      "No se encontró nada a menos de 1000 km. Puede que la búsqueda de lugares no cubra esta zona.",
      "Rien à moins de 1000 km. La recherche de lieux ne couvre peut-être pas cette zone.",
      "Nada encontrado a menos de 1000 km. A pesquisa de lugares pode não cobrir esta área.",
      "Nichts im Umkreis von 1000 km. Die Ortssuche deckt dieses Gebiet vielleicht nicht ab."],
    "Position": ["Posición", "Position", "Posição", "Position"],
    "of the crosshair · tap a line to copy": ["de la mira · toca una línea para copiar", "du viseur · touchez une ligne pour copier",
      "da mira · toque numa linha para copiar", "des Fadenkreuzes · zum Kopieren antippen"],
    "Lat, Lon": ["Lat, Lon", "Lat, Lon", "Lat, Lon", "Breite, Länge"],
    "Copied": ["Copiado", "Copié", "Copiado", "Kopiert"],
    "Add a pin": ["Añadir un marcador", "Ajouter un repère", "Adicionar um marcador", "Markierung hinzufügen"],
    "Move the map so the crosshair is on the spot. Everyone using CODEX will see it. Needs the admin password.": [
      "Mueve el mapa para poner la mira en el lugar. Todos los que usan CODEX lo verán. Requiere la contraseña de administración.",
      "Déplacez la carte pour placer le viseur sur l'endroit. Tous les utilisateurs de CODEX le verront. Mot de passe d'administration requis.",
      "Mova o mapa para colocar a mira no local. Todos que usam o CODEX vão vê-lo. Requer a senha de administração.",
      "Verschieben Sie die Karte, bis das Fadenkreuz auf der Stelle liegt. Alle CODEX-Nutzer sehen sie. Verwaltungspasswort nötig."],
    "Pin here": ["Marcar aquí", "Placer ici", "Marcar aqui", "Hier markieren"],
    "Cancel": ["Cancelar", "Annuler", "Cancelar", "Abbrechen"],
    "Search CODEX for this ›": ["Buscar esto en CODEX ›", "Rechercher dans CODEX ›", "Pesquisar isto no CODEX ›", "In CODEX suchen ›"],
    "Saved pin": ["Marcador guardado", "Repère enregistré", "Marcador salvo", "Gespeicherte Markierung"],
    "Remove pin": ["Quitar marcador", "Supprimer le repère", "Remover marcador", "Markierung entfernen"],
    "Remove the pin “{name}” for everyone?": ["¿Quitar el marcador “{name}” para todos?", "Supprimer le repère « {name} » pour tout le monde ?",
      "Remover o marcador “{name}” para todos?", "Markierung „{name}“ für alle entfernen?"],
    "Removing pins needs the admin password.": ["Quitar marcadores requiere la contraseña de administración.",
      "Supprimer des repères nécessite le mot de passe d'administration.", "Remover marcadores requer a senha de administração.",
      "Zum Entfernen von Markierungen ist das Verwaltungspasswort nötig."],
    "Name for this pin (e.g. Family meeting point):": ["Nombre del marcador (p. ej., Punto de encuentro familiar):",
      "Nom du repère (ex. : Point de rendez-vous familial) :", "Nome do marcador (ex.: Ponto de encontro da família):",
      "Name der Markierung (z. B. Familientreffpunkt):"],
    "A note for it (optional):": ["Una nota (opcional):", "Une note (facultatif) :", "Uma nota (opcional):", "Eine Notiz (optional):"],
    "Adding pins needs the admin password.": ["Añadir marcadores requiere la contraseña de administración.",
      "Ajouter des repères nécessite le mot de passe d'administration.", "Adicionar marcadores requer a senha de administração.",
      "Zum Hinzufügen von Markierungen ist das Verwaltungspasswort nötig."],
    "Couldn't save the pin.": ["No se pudo guardar el marcador.", "Impossible d'enregistrer le repère.", "Não foi possível salvar o marcador.",
      "Die Markierung konnte nicht gespeichert werden."],
    "No map loaded yet": ["Aún no hay mapa", "Aucune carte chargée", "Nenhum mapa carregado", "Noch keine Karte geladen"],
  };

  const IDX = { es: 0, fr: 1, pt: 2, de: 3 };

  function pickLang() {
    try {
      const saved = localStorage.getItem("codex-lang");
      if (saved && LANGS[saved]) return saved;
    } catch (e) {}
    for (const l of navigator.languages || [navigator.language || "en"]) {
      const code = String(l).slice(0, 2).toLowerCase();
      if (LANGS[code]) return code;
    }
    return "en";
  }
  const lang = pickLang();

  function T(text, vars) {
    let out = text;
    if (lang !== "en" && STRINGS[text]) out = STRINGS[text][IDX[lang]] || text;
    if (vars) for (const k in vars) out = out.split("{" + k + "}").join(vars[k]);
    return out;
  }

  // Swap the fixed English words on a page. Content inside [data-no-i18n] is left alone.
  const ATTRS = ["placeholder", "aria-label", "title"];
  function translate(root) {
    if (lang === "en" || !root) return;
    const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT, {
      acceptNode: n => n.parentElement && !n.parentElement.closest("script, style, code, [data-no-i18n]")
        ? NodeFilter.FILTER_ACCEPT : NodeFilter.FILTER_REJECT
    });
    const nodes = [];
    while (walker.nextNode()) nodes.push(walker.currentNode);
    for (const n of nodes) {
      const raw = n.nodeValue, key = raw.trim();
      if (key && STRINGS[key]) n.nodeValue = raw.replace(key, T(key));
    }
    const els = root.querySelectorAll ? root.querySelectorAll(ATTRS.map(a => `[${a}]`).join(",")) : [];
    for (const el of els) for (const a of ATTRS) {
      const v = el.getAttribute(a);
      if (v && STRINGS[v.trim()]) el.setAttribute(a, T(v.trim()));
    }
  }

  // Home page: the language menu and the notice board.
  function languageMenu() {
    const wrap = document.createElement("label");
    wrap.className = "codex-lang";
    const sel = document.createElement("select");
    sel.setAttribute("aria-label", T("Language"));
    for (const [code, name] of Object.entries(LANGS)) {
      const o = document.createElement("option"); o.value = code; o.textContent = name; sel.append(o);
    }
    sel.value = lang;
    sel.addEventListener("change", () => {
      try { localStorage.setItem("codex-lang", sel.value); } catch (e) {}
      location.reload();
    });
    wrap.append(sel);
    document.body.append(wrap);
  }

  async function noticeBoard() {
    let d;
    try { d = await (await fetch("/api/notice", { cache: "no-store" })).json(); } catch (e) { return; }
    if (!d || !d.text) return;
    const box = document.createElement("section");
    box.className = "codex-notice"; box.setAttribute("data-no-i18n", "");
    const h = document.createElement("div"); h.className = "h"; h.textContent = T("Notice");
    const body = document.createElement("div"); body.className = "b"; body.textContent = d.text;
    box.append(h, body);
    if (d.updated) {
      const when = new Date(d.updated * 1000).toLocaleString(lang, { dateStyle: "medium", timeStyle: "short" });
      const u = document.createElement("div"); u.className = "u"; u.textContent = T("Updated {date}", { date: when });
      box.append(u);
    }
    const header = document.querySelector("main header") || document.querySelector("header");
    if (header) header.after(box); else (document.querySelector("main") || document.body).prepend(box);
  }

  // Home page: show this Pi's real name and address, whatever network it's on.
  async function whereAmI() {
    const spots = document.querySelectorAll("[data-codex]");
    if (!spots.length) return;
    let d;
    try { d = await (await fetch("/api/whereami", { cache: "no-store" })).json(); } catch (e) { return; }
    spots.forEach(el => {
      if (el.dataset.codex === "local" && d.local) el.textContent = d.local;
      if (el.dataset.codex === "ip" && d.ips && d.ips.length) el.textContent = d.ips[0];
    });
  }

  const css = `
    .codex-lang { position: absolute; top: 14px; right: 14px; z-index: 5; }
    .codex-lang select { font: 14px system-ui, sans-serif; color: var(--ink, #f4f4f4); background: var(--card, #2d3135);
      border: 1px solid var(--line, #41464c); border-radius: 999px; padding: 6px 10px; cursor: pointer; }
    .codex-notice { margin: 0 0 18px; padding: 14px 16px; border-radius: 14px; background: var(--card, #2d3135);
      border: 2px solid var(--accent, #f5923e); }
    .codex-notice .h { font-weight: 700; color: var(--accent, #f5923e); font-size: 13px; letter-spacing: .06em;
      text-transform: uppercase; margin-bottom: 4px; }
    .codex-notice .b { white-space: pre-wrap; overflow-wrap: anywhere; font-size: 16px; }
    .codex-notice .u { color: var(--muted, #aeb3b8); font-size: 12px; margin-top: 6px; }`;

  window.CODEX_LANG = lang;
  window.T = T;
  window.translatePage = translate;
  document.documentElement.lang = lang;

  document.addEventListener("DOMContentLoaded", () => {
    translate(document.body);
    // Words that pages set later, like a section's "Ready" status, are translated as they appear.
    const live = document.querySelectorAll(".status, [data-i18n-live]");
    if (live.length && lang !== "en") {
      const obs = new MutationObserver(ms => ms.forEach(m => translate(m.target.nodeType === 1 ? m.target : m.target.parentElement)));
      live.forEach(el => obs.observe(el, { childList: true, subtree: true, characterData: true }));
    }
    const home = location.pathname === "/" || location.pathname === "/index.html";
    if (home) {
      const st = document.createElement("style"); st.textContent = css; document.head.append(st);
      languageMenu();
      noticeBoard();
      whereAmI();
    }
  });
})();
