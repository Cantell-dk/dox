"use strict";

const app = document.querySelector("#app");
const modal = document.querySelector("#modal");
const query = new URLSearchParams(location.search);
const today = new Intl.DateTimeFormat("sv-SE", {timeZone:"Europe/Copenhagen"}).format(new Date());
const currentVersion = today < "2027-01-01" ? "2025" : "2027";
const version = ["2025", "2027", "multimodal"].includes(query.get("version")) ? query.get("version") :
  (location.pathname === "/dokument" ? currentVersion : "2027");
const clean = value => String(value ?? "").replace(/[&<>"']/g, ch =>
  ({"&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;"}[ch]));
const fold = value => String(value).normalize("NFD").replace(/\p{Diacritic}/gu, "").toLowerCase();
const brand = '<a class="brand" href="/" aria-label="Cantell Dox, forside"><img src="/assets/logo.png" alt="Cantell, Part of Presto Group"><span>Dox</span></a>';
const adrSource = 'https://unece.org/adr-2025-files';
const dnaSource = 'https://www.brs.dk/da/nyheder-og-publikationer/publikationer2/alle-publikationer/2024/adr-konventionen---2025-udgaven/';
let currentUser, toastTimer, displayUrl;
let flushEditor = async () => {};

async function api(url, data) {
  const options = data === undefined ? {} : {
    method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(data)
  };
  const response = await fetch(url, options);
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || "Handlingen kunne ikke gennemføres.");
  return result;
}

function notify(message) {
  const toast = document.querySelector("#toast");
  toast.textContent = message;
  toast.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => {toast.hidden = true;}, 4400);
}

function bindForm(form, submit) {
  form.addEventListener("submit", async event => {
    event.preventDefault();
    const button = form.querySelector('[type="submit"]');
    const errorMessage = form.querySelector(".error");
    errorMessage.hidden = true;
    button.disabled = true;
    try {
      await submit(Object.fromEntries(new FormData(form)));
    } catch (error) {
      errorMessage.textContent = error.message;
      errorMessage.hidden = false;
    } finally {
      button.disabled = false;
    }
  });
}

function openModal(title, content, preview = false) {
  if (displayUrl) URL.revokeObjectURL(displayUrl);
  displayUrl = undefined;
  modal.classList.toggle("preview", preview);
  modal.innerHTML = `<header class="dialog-head"><h2 id="modal-title">${clean(title)}</h2>
    <button class="button secondary small" type="button" aria-label="Luk vindue">Luk</button></header>${content}`;
  modal.querySelector("header button").addEventListener("click", () => modal.close());
  if (!modal.open) modal.showModal();
}
modal.addEventListener("close", () => {
  if (displayUrl) URL.revokeObjectURL(displayUrl);
  displayUrl = undefined;
  modal.replaceChildren();
});

function showLogin() {
  app.innerHTML = `<main class="login">
    <section class="login-hero">
      <div>${brand}</div>
      <div class="hero-copy"><span class="eyebrow">Cantells transportportal</span>
        <h1>Cantell Dox</h1>
        <p>Slå stoffer op, udarbejd transportdokumenter og hent dem som PDF.</p></div>
      <p class="hero-footer">Transportdokumenter · ADR-stofopslag · Adressebog</p>
    </section>
    <section class="login-right" aria-labelledby="login-title">
      <div class="login-panel">
        <span class="eyebrow">Brugeradgang</span><h2 id="login-title">Log ind</h2>
        <p class="muted">Brug din konto til Cantell Dox.</p>
        <form class="stack" id="login">
          <label class="field">E-mail<input class="control" name="email" type="email" autocomplete="username" required></label>
          <div class="stack">
            <label class="field" for="login-password">Adgangskode</label>
            <div class="password-wrap">
              <input class="control" id="login-password" name="password" type="password" autocomplete="current-password" maxlength="128" required>
              <button type="button" class="button small secondary" id="show-password" aria-controls="login-password" aria-pressed="false">Vis</button>
            </div>
          </div>
          <p class="error" hidden role="alert"></p>
          <button type="submit" class="button">Log ind</button>
        </form>
      </div>
    </section>
  </main>`;
  const password = document.querySelector("#login-password");
  document.querySelector("#show-password").addEventListener("click", event => {
    const visible = password.type === "password";
    password.type = visible ? "text" : "password";
    event.currentTarget.textContent = visible ? "Skjul" : "Vis";
    event.currentTarget.setAttribute("aria-pressed", String(visible));
  });
  bindForm(document.querySelector("#login"), async data => {
    await api("/api/login", data);
    location.reload();
  });
}

const icons = {
  file:'<path d="M7 3h7l4 4v14H7z M14 3v5h4 M9.5 12h6 M9.5 16h6"/>',
  search:'<circle cx="10.5" cy="10.5" r="5.5"/><path d="m15 15 4 4"/>',
  ship:'<path d="M3 16l2 3h14l2-3-9-5z M7 14V7h10v7 M12 7V3 M3 22h18"/>'
};
function icon(name) {
  return `<div class="card-icon" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">${icons[name]}</svg></div>`;
}

function shell(content, editor = false) {
  const nav = [["/", "Oversigt"], ["/dokument", "Transportdokument"], ["/stoffer", "Stofliste"]];
  if (currentUser.role === "admin") nav.push(["/administration", "Administration"]);
  const initials = currentUser.name.trim().split(/\s+/).slice(0,2).map(name => [...name][0]).join("").toUpperCase();
  app.innerHTML = `<header class="topbar"><div class="topbar-inner">${brand}
    <nav class="nav" aria-label="Hovedmenu">${nav.map(([href,label]) =>
      `<a href="${href}${href === "/dokument" ? `?version=${currentVersion}` : ""}" ${location.pathname === href ? 'aria-current="page"' : ""}>${label}</a>`).join("")}</nav>
    <details class="account"><summary aria-label="Min konto"><span class="avatar">${clean(initials)}</span><span class="account-name">${clean(currentUser.name)}</span></summary>
      <div class="account-menu"><p>${clean(currentUser.email)}</p><button class="button secondary small" id="account-password">Skift adgangskode</button>
      <button class="button secondary small" id="logout">Log ud</button></div></details>
    </div></header><main class="shell ${editor ? "edit-shell" : ""}">${content}</main>`;
  document.querySelector("#logout").addEventListener("click", async event => {
    event.currentTarget.disabled = true;
    try {
      await flushEditor();
      await api("/api/logout", {});
      location.replace("/");
    } catch (error) {
      notify(error.message);
      document.querySelector("#logout").disabled = false;
    }
  });
  document.querySelector("#account-password").addEventListener("click", () => {
    document.querySelector(".account").open = false;
    openModal("Skift adgangskode", `<form class="stack">
      <label class="field">Nuværende adgangskode<input class="control" name="previous" type="password" autocomplete="current-password" required></label>
      ${newPasswordField("Ny adgangskode")}
      <p class="error" hidden role="alert"></p><button class="button" type="submit">Gem adgangskode</button>
    </form>`);
    bindForm(modal.querySelector("form"), async data => {
      await api("/api/password", data);
      modal.close();
      notify("Adgangskoden er opdateret.");
    });
  });
}

function home() {
  const cards = [
    ["file","Transportdokument","Udfyld et dokument til vejtransport. Gem kladden og hent den færdige PDF.",`/dokument?version=${currentVersion}`,"Åbn dokument"],
    ["search","ADR-stofliste","Find godsbetegnelser, faresedler, transportkategorier og særlige bestemmelser.", "/stoffer","Slå et stof op"],
    ["ship","Multimodalt dokument","Åbn den oprindelige multimodale formular til søtransport.","/dokument?version=multimodal","Åbn formular"]
  ];
  shell(`<section class="dash-hero"><div><p class="eyebrow">Vejtransport af farligt gods</p><h1>Cantell Dox</h1>
    <p>Transportdokumenter, stofopslag og gemte adresser.</p><a class="button" href="/dokument?version=${currentVersion}">Åbn transportdokument</a></div>
    <div class="adr-sign" aria-hidden="true"><div>ADR<small>2027</small></div></div></section>
    <section class="cards" aria-label="Værktøjer">${cards.map(([symbol,title,desc,href,label]) =>
      `<article class="card">${icon(symbol)}<h2>${title}</h2><p class="muted">${desc}</p><a class="button subtle" href="${href}">${label}</a></article>`).join("")}</section>
    <p class="note"><strong>ADR 2027</strong> træder i kraft 1. januar 2027. ADR 2025 kan som hovedregel anvendes til og med 30. juni 2027.</p>`);
}

function selector(path, multimodal = false) {
  const options = multimodal ? ["2025","2027","multimodal"] : ["2025","2027"];
  return `<nav class="segment" aria-label="Vælg udgave">${options.map(option =>
    `<a href="${path}?version=${option}" aria-current="${version === option}">${option === "multimodal" ? "Multimodal" : "ADR " + option}</a>`).join("")}</nav>`;
}

function editor() {
  const multimodal = version === "multimodal";
  const note = multimodal
    ? "Multimodal formular med den oprindelige stofliste. Bekræft godsbeskrivelsen og kravene i den relevante IMDG-udgave før brug."
    : version === "2027"
      ? "ADR 2027 gælder fra 1. januar 2027. Kontrollér forsendelsesspecifikke oplysninger og relevante særbestemmelser, før du udsteder dokumentet."
      : "ADR 2025 kan som hovedregel anvendes til og med 30. juni 2027. Kontrollér forsendelsen mod den valgte regeludgave.";
  shell(`<header class="intro"><p class="eyebrow">${multimodal ? "Søtransport" : "Vejtransport"}</p>
    <h1>${multimodal ? "Multimodalt transportdokument" : "Transportdokument"}</h1>
    <p class="muted">Udfyld kladden og gennemse PDF'en, før du downloader den.</p></header>
    <div class="toolbar">${selector("/dokument", true)}<a class="button secondary" href="/stoffer?version=${multimodal ? "2027" : version}">Slå stof op</a></div>
    <p class="note">${note}</p>
    <p class="status" id="save-status" role="status">Indlæser kladde…</p>
    <iframe class="editor-frame" id="editor" title="Transportdokumentets felter" sandbox="allow-scripts allow-downloads allow-modals"></iframe>`, true);

  const frame = document.querySelector("#editor");
  const status = document.querySelector("#save-status");
  let pending = [], timer, request, ready = false;
  let reset = false;
  let renderRequest;

  async function persist() {
    clearTimeout(timer);
    if (request) {
      await request;
      if (pending.length) return persist();
      return;
    }
    const chunks = new Map();
    const clearAt = pending.findLastIndex(change => change.length === 1 && change[0] === "clear");
    for (const change of pending.slice(clearAt + 1)) chunks.set(change[0],change);
    const batch = [...(clearAt >= 0 ? [["clear"]] : []),...chunks.values()];
    pending = [];
    if (!batch.length) return;
    status.textContent = "Gemmer kladde…";
    request = api("/api/draft", {slot:version, changes:batch});
    try {
      await request;
      status.textContent = "Kladde gemt på din konto";
      if (reset && !pending.length) {
        reset = false;
        startFrame(false);
      }
    } catch (error) {
      pending = [...batch,...pending];
      status.textContent = "Kladden blev ikke gemt. " + error.message;
      throw error;
    } finally {
      request = undefined;
    }
  }
  flushEditor = async () => {
    frame.contentWindow.postMessage({type:"cantell:save-now"}, "*");
    await new Promise(resolve => setTimeout(resolve, 125));
    await persist();
  };
  function startFrame(withSelection) {
    ready = false;
    const pick = withSelection ? query.get("pick") : "";
    frame.src = "/editor?version=" + version + (pick ? "&pick=" + encodeURIComponent(pick) : "");
  }
  addEventListener("message", event => {
    if (event.source !== frame.contentWindow || event.origin !== "null" || !event.data) return;
    const message = event.data;
    if (message.type === "cantell:height" && Number.isFinite(message.height)) {
      frame.style.height = Math.min(8500, Math.max(680, message.height + 8)) + "px";
      if (!ready) {
        ready = true;
        if (query.has("pick")) {
          query.delete("pick");
          history.replaceState(null,"",location.pathname + "?" + query.toString());
        }
        status.textContent = "Kladden gemmes automatisk på din konto";
      }
    } else if (message.type === "cantell:draft" && Array.isArray(message.changes)) {
      if (message.reset) reset = true;
      pending.push(...message.changes);
      clearTimeout(timer);
      timer = setTimeout(() => persist().catch(() => {}), reset ? 0 : 240);
    } else if (message.type === "cantell:render" && !renderRequest) {
      if (message.design !== (multimodal ? "multimodal" : "road") ||
          typeof message.html !== "string" || message.html.length > 3_000_000) {
        frame.contentWindow.postMessage({type:"cantell:pdf-result",error:"PDF-indholdet kunne ikke læses."},"*");
        return;
      }
      const renderer = document.createElement("iframe");
      renderer.className = "pdf-render-frame";
      renderer.title = "PDF-rendering";
      renderer.setAttribute("aria-hidden","true");
      renderer.tabIndex = -1;
      const id = Math.random().toString(36);
      const finish = error => {
        frame.contentWindow.postMessage({type:"cantell:pdf-result",error},"*");
        clearTimeout(renderRequest.timer);
        renderer.remove();
        renderRequest = undefined;
      };
      renderRequest = {name:String(message.name || "Transportdokument.pdf").slice(0,200),
        renderer,id,finish,timer:setTimeout(() => finish("PDF’en blev ikke oprettet inden for tidsgrænsen."),25000)};
      renderer.addEventListener("load", () => {
        renderer.contentWindow.postMessage({type:"cantell:render",id,html:message.html,design:message.design},location.origin);
      },{once:true});
      renderer.src = "/pdf-render";
      document.body.append(renderer);
    }
  });
  addEventListener("message", event => {
    const message = event.data;
    const job = renderRequest;
    if (!job || event.origin !== location.origin || event.source !== job.renderer.contentWindow ||
        message?.type !== "cantell:render-result" || message.id !== job.id) return;
    if (!(message.blob instanceof Blob) || message.blob.type !== "application/pdf") {
      job.finish("PDF’en kunne ikke oprettes.");
      return;
    }
    openModal("Gennemse transportdokument", `<iframe title="Forhåndsvisning af PDF"></iframe>
      <a class="button" download="${clean(job.name)}">Download PDF</a>`, true);
    displayUrl = URL.createObjectURL(message.blob);
    modal.querySelector("iframe").src = displayUrl;
    modal.querySelector("a").href = displayUrl;
    job.finish();
  });
  addEventListener("beforeunload", event => {
    if (!pending.length && !request) return;
    event.preventDefault();
    event.returnValue = "";
  });
  document.addEventListener("click", async event => {
    const link = event.target.closest("a[href^='/']");
    if (!link || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    try {
      await flushEditor();
      location.href = link.href;
    } catch (error) {
      notify(error.message);
    }
  });
  startFrame(true);
}

const fields = {
  "3b":"Klassifikationskode", "4":"Emballagegruppe", "5":"Faresedler", "6":"Særlige bestemmelser",
  "7a":"Begrænsede mængder", "7b":"Undtagne mængder", "8":"Emballeringsforskrifter",
  "9a":"Særlige emballeringsbestemmelser", "9b":"Sammenpakning", "10":"UN-tanke og bulkcontainere",
  "11":"Særlige bestemmelser for UN-tanke", "12":"ADR-tankkode", "13":"Særlige bestemmelser for ADR-tanke",
  "14":"Køretøj til tanktransport", "15":"Transportkategori og tunnelkode",
  "16":"Transport i kolli", "17":"Bulktransport", "18":"Pålæsning, aflæsning og håndtering",
  "19":"Transportens gennemførelse", "20":"Farenummer"
};

async function catalog() {
  const year = version === "multimodal" ? "2027" : version;
  shell(`<header class="intro"><p class="eyebrow">Tabel A · Kapitel 3.2</p><h1>ADR-stofliste</h1>
    <p class="muted">Søg på UN-nummer eller dansk og engelsk godsbetegnelse.</p></header>
    <div class="toolbar">${selector("/stoffer")}</div>
    <p class="note">${year === "2027" ? "Opdateret efter UNECE’s vedtagne ændringer. Nye og ændrede danske betegnelser er arbejdsoversættelser." :
      "Tabel A fra ADR 2025. De officielle kilder ligger nederst på siden."}</p>
    <section class="surface" aria-label="Stofopslag">
      <div class="filters">
        <label class="field">Søg i stoflisten<input type="search" class="control" id="search" placeholder="Fx 1203, benzin eller sodium ion"></label>
        <label class="field">Klasse<select class="control" id="class-filter"><option value="">Alle klasser</option>
          ${["1","2","3","4.1","4.2","4.3","5.1","5.2","6.1","6.2","7","8","9"].map(c => `<option value="${c}">Klasse ${c}</option>`).join("")}
        </select></label>
        ${year === "2027" ? '<label class="check"><input type="checkbox" id="changed"> Kun ændringer i tabel A</label>' : ""}
      </div>
      <div class="table-wrap">
        <table class="data-table"><thead><tr><th>UN-nr.</th><th>Godsbetegnelse og beskrivelse</th><th>Klasse</th><th>EG</th><th>Faresedler</th><th></th></tr></thead>
          <tbody id="results"></tbody>
        </table>
      </div>
      <div class="table-foot"><span class="muted" id="count" aria-live="polite">Indlæser stofliste…</span>
        <div class="pager"><button class="button secondary small" type="button" id="prev" disabled>Forrige</button>
        <button class="button secondary small" type="button" id="next" disabled>Næste</button></div></div>
    </section>
    <details class="source-list"><summary>Kilder og datagrundlag</summary><ul>
      <li><a href="${dnaSource}" target="_blank" rel="noopener">Færdselsstyrelsen og Beredskabsstyrelsen · Dansk ADR 2025</a></li>
      <li><a href="${adrSource}" target="_blank" rel="noopener">UNECE · ADR 2025 og ændringsdokumenterne til ADR 2027</a></li>
      <li><a href="https://treaties.un.org/doc/Publication/CN/2026/CN.395.2026-Frn.pdf" target="_blank" rel="noopener">FN’s notifikation om ikrafttræden</a></li>
    </ul></details>`);
  const results = document.querySelector("#results");
  const count = document.querySelector("#count");
  let rows;
  try {
    rows = await api("/api/catalog?version=" + year);
  } catch (error) {
    count.textContent = error.message;
    return;
  }
  const previous = document.querySelector("#prev"), next = document.querySelector("#next");
  const search = document.querySelector("#search"), classFilter = document.querySelector("#class-filter");
  const changed = document.querySelector("#changed");
  const searchable = rows.map(row => ({row, text:fold("UN " + row.un + " " + row.da + " " + row.en)}));
  const size = 25;
  let page = 0;
  let filtered = rows;
  function paint() {
    const start = page * size;
    results.innerHTML = filtered.slice(start,start+size).map(row =>
      `<tr><td class="un-number">UN ${row.un}</td><td><span class="entry">${clean(row.da)}</span></td>
       <td>${clean(row.cl)}</td><td>${clean(row.c["4"] || "–")}</td><td>${clean(row.c["5"] || "–")}</td>
       <td><button class="button secondary small" type="button" data-entry="${row.id}" aria-label="Vis UN ${row.un}">Vis</button></td></tr>`).join("");
    if (!filtered.length) results.innerHTML = '<tr><td colspan="6">Ingen poster matcher søgningen.</td></tr>';
    count.textContent = filtered.length ? `${start+1}–${Math.min(start+size,filtered.length)} af ${filtered.length.toLocaleString("da-DK")} poster` : "0 poster";
    previous.disabled = !page;
    next.disabled = start + size >= filtered.length;
  }
  function filter() {
    const words = fold(search.value.trim()).replace(/^un(?=\d)/, "un ").split(/\s+/);
    filtered = searchable.filter(item => (!classFilter.value || item.row.cl === classFilter.value)
      && (!changed?.checked || item.row.changed) && words.every(word => item.text.includes(word))).map(item => item.row);
    page = 0;
    paint();
  }
  search.addEventListener("input", filter);
  classFilter.addEventListener("change", filter);
  changed?.addEventListener("change", filter);
  previous.addEventListener("click", () => {page -= 1; paint();});
  next.addEventListener("click", () => {page += 1; paint();});
  const byId = new Map(rows.map(row => [row.id, row]));
  results.addEventListener("click", event => {
    const row = byId.get(event.target.closest("button")?.dataset.entry);
    if (!row) return;
    const detail = Object.entries(fields).filter(([key]) => row.c[key]).sort(([a],[b]) => Number.parseFloat(a)-Number.parseFloat(b))
      .map(([key,title]) => `<div><dt>${key} · ${title}</dt><dd>${clean(row.c[key])}</dd></div>`).join("");
    openModal(`UN ${row.un} · Klasse ${row.cl}`, `<p><strong>${clean(row.da)}</strong></p><p class="muted">${clean(row.en)}</p>
      ${row.note ? `<p class="note">${clean(row.note)}</p>` : ""}<dl class="detail-grid">${detail}</dl>
      ${row.names.length ? `<div class="modal-actions"><a class="button" href="/dokument?version=${year}&amp;pick=${row.id}">Brug i dokument</a></div>` : ""}`);
  });
  paint();
}

function newPasswordField(label) {
  return `<label class="field">${label}<input class="control" name="password" type="password" autocomplete="new-password" minlength="12" maxlength="128" required></label>`;
}

async function admin() {
  if (currentUser.role !== "admin") {
    shell('<h1>Administration</h1><p>Denne side kræver administratoradgang.</p>');
    return;
  }
  shell(`<header class="intro"><h1>Administration</h1><p class="muted">Opret brugere, tildel adgang og nulstil adgangskoder.</p></header>
    <div class="admin-grid"><section class="surface admin-form"><h2>Opret bruger</h2>
      <form class="stack" id="create-user"><label class="field">Navn<input class="control" name="name" maxlength="100" required></label>
        <label class="field">E-mail<input class="control" name="email" type="email" maxlength="250" required></label>
        <label class="field">Rolle<select class="control" name="role"><option value="user">Bruger</option><option value="admin">Administrator</option></select></label>
        ${newPasswordField("Adgangskode (mindst 12 tegn)")}
        <p class="error" hidden role="alert"></p><button class="button" type="submit">Opret bruger</button>
      </form></section>
      <section class="surface admin-table table-wrap" aria-label="Brugere">
        <table class="data-table"><thead><tr><th>Bruger</th><th>Rolle</th><th>Status</th><th>Handlinger</th></tr></thead>
        <tbody id="users"></tbody></table>
      </section></div>`);
  const list = document.querySelector("#users");
  let users;
  async function refresh() {
    ({users} = await api("/api/users"));
    list.innerHTML = users.map(user => `<tr><td><strong>${clean(user.name)}</strong><br><span class="muted">${clean(user.email)}</span></td>
     <td>${user.role === "admin" ? "Administrator" : "Bruger"}</td><td>${user.active ? "Aktiv" : "Deaktiveret"}</td>
     <td>${user.id === currentUser.id ? "Din konto" : `<div class="admin-actions">
       <button class="button secondary small" type="button" data-id="${user.id}" data-action="reset">Ny adgangskode</button>
       <button class="button secondary small" type="button" data-id="${user.id}" data-action="active">${user.active ? "Deaktiver" : "Aktivér"}</button></div>`}</td></tr>`).join("");
  }
  bindForm(document.querySelector("#create-user"), async data => {
    await api("/api/users", {...data, action:"create"});
    document.querySelector("#create-user").reset();
    await refresh();
    notify("Brugeren er oprettet.");
  });
  list.addEventListener("click", event => {
    const button = event.target.closest("button");
    const user = users.find(candidate => candidate.id === Number(button?.dataset.id));
    if (!user) return;
    const action = button.dataset.action;
    if (action === "reset") {
      openModal("Ny adgangskode", `<form class="stack"><p class="muted">${clean(user.email)}</p>
        ${newPasswordField("Ny adgangskode (mindst 12 tegn)")}<p class="error" hidden role="alert"></p>
        <button class="button" type="submit">Gem adgangskode</button></form>`);
      bindForm(modal.querySelector("form"), async data => {
        await api("/api/users", {...data, action, id:user.id});
        modal.close();
        notify("Adgangskoden er opdateret. Brugerens sessioner er afsluttet.");
      });
      return;
    }
    openModal(user.active ? "Deaktiver bruger" : "Aktivér bruger", `<form class="stack">
      <p>${clean(user.name)} ${user.active ? "vil blive logget ud og miste adgang til portalen." : "vil igen kunne logge ind i portalen."}</p>
      <p class="error" hidden role="alert"></p><button class="button" type="submit">${user.active ? "Deaktiver" : "Aktivér"}</button>
    </form>`);
    bindForm(modal.querySelector("form"), async () => {
      await api("/api/users", {action, id:user.id, active:!user.active});
      modal.close();
      await refresh();
      notify("Brugerens adgang er opdateret.");
    });
  });
  try {
    await refresh();
  } catch (error) {
    list.innerHTML = `<tr><td colspan="4">${clean(error.message)}</td></tr>`;
  }
}

async function start() {
  try {
    ({user:currentUser} = await api("/api/session"));
    if (!currentUser) return showLogin();
    if (location.pathname === "/dokument") return editor();
    if (location.pathname === "/stoffer") return await catalog();
    if (location.pathname === "/administration") return await admin();
    home();
  } catch (error) {
    app.textContent = "Portalen kunne ikke indlæses. Prøv at genindlæse siden.";
  }
}
start();
