"use strict";

const app = document.querySelector("#app");
const modal = document.querySelector("#modal");
const query = new URLSearchParams(location.search);

const clean = value => String(value ?? "").replace(/[&<>"']/g, ch =>
  ({"&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;"}[ch]));
const fold = value => String(value).normalize("NFD").replace(/\p{Diacritic}/gu, "").toLowerCase();
const hazardLabels = value => value.replace(/\s*\+\s*/g, " + ");
const brand = '<a class="brand" href="/" aria-label="Cantell Dox, forside"><img src="/assets/logo-dark.webp" alt="Cantell, Part of Presto Group"><span>Dox</span></a>';
const tagline = "Opret transportdokumenter og gem transportdokumentation";
const adrSource = 'https://unece.org/adr-2025-files';
const dnaSource = 'https://www.brs.dk/da/nyheder-og-publikationer/publikationer2/alle-publikationer/2024/adr-konventionen---2025-udgaven/';
let currentUser, toastTimer, displayUrl;
let previewUrls = [];
function releasePreview() {
  if (displayUrl) URL.revokeObjectURL(displayUrl);
  displayUrl = undefined;
  for (const url of previewUrls) URL.revokeObjectURL(url);
  previewUrls = [];
}
let flushEditor = async () => {};

async function api(url, data, keepalive = false) {
  const options = data === undefined ? {} : {
    method:"POST", headers:{"Content-Type":"application/json"}, body:JSON.stringify(data), keepalive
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

function openModal(title, content, preview = false, checkout = false) {
  releasePreview();
  modal.classList.toggle("preview", preview);
  modal.classList.toggle("checkout-dialog", checkout);
  modal.innerHTML = `<header class="dialog-head"><h2 id="modal-title">${clean(title)}</h2>
    <button class="button secondary small${checkout?" checkout-close":""}" type="button" aria-label="Luk vindue">${checkout?'<span aria-hidden="true">×</span>':"Luk"}</button></header>${content}`;
  modal.querySelector("header button").addEventListener("click", () => modal.close());
  if (checkout) modal.setAttribute("tabindex","-1");
  else modal.removeAttribute("tabindex");
  if (!modal.open) modal.showModal();
  if (checkout) modal.focus({preventScroll:true});
}
modal.addEventListener("close", () => {
  releasePreview();
  modal.replaceChildren();
  modal.classList.remove("checkout-dialog");
  modal.removeAttribute("tabindex");
});

function accessPage(title, content) {
  app.innerHTML = `<main class="login">
    <section class="login-hero">
      <div>${brand}</div>
      <div class="hero-copy"><h1>Cantell Dox</h1>
        <p>${tagline}</p></div>
    </section>
    <section class="login-right" aria-labelledby="login-title">
      <div class="login-panel">
        <span class="eyebrow">Brugeradgang</span><h2 id="login-title">${clean(title)}</h2>
        ${content}
      </div>
    </section>
  </main>`;
}

function showLogin() {
  accessPage("Log ind", `<p class="muted">Brug din konto til Cantell Dox.</p>
        <form class="stack" id="login">
          <label class="field">E-mail<input class="control" name="email" type="email" autocomplete="username" required></label>
          <div class="field">
            <label for="login-password">Adgangskode</label>
            <div class="password-wrap">
              <div class="password-input-area">
                <input class="control" id="login-password" name="password" type="password" autocomplete="current-password" maxlength="128" required>
              </div>
              <button type="button" class="password-toggle" id="show-password" aria-controls="login-password" aria-label="Vis adgangskode" aria-pressed="false" title="Vis adgangskode">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" focusable="false">
                  <path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7-10-7-10-7z"/>
                  <circle cx="12" cy="12" r="3"/>
                  <path class="password-eye-slash" d="M4 4l16 16"/>
                </svg>
              </button>
            </div>
          </div>
          <p class="error" hidden role="alert"></p>
          <button type="submit" class="button">Log ind</button>
        </form>
        <p><a href="/opret">Opret bruger</a></p>`);
  const password = document.querySelector("#login-password");
  const toggle = document.querySelector("#show-password");
  const login = document.querySelector("#login");
  let revealTimer;
  function setPasswordVisible(visible) {
    clearTimeout(revealTimer);
    password.type = visible ? "text" : "password";
    toggle.setAttribute("aria-pressed", String(visible));
    toggle.title = visible ? "Skjul adgangskode" : "Vis adgangskode";
    if (visible) revealTimer = setTimeout(() => setPasswordVisible(false), 20000);
  }
  toggle.addEventListener("click", () => setPasswordVisible(password.type === "password"));
  window.addEventListener("blur", () => setPasswordVisible(false));
  login.addEventListener("submit", () => setPasswordVisible(false));
  bindForm(login, async data => {
    await api("/api/login", data);
    location.reload();
  });
}

const registrationProfiles = {
  "/opret": {profile:"standard", title:"Opret bruger"},
  "/politi": {profile:"politi", title:"Opret politiprofil", domain:"politi.dk"},
  "/admin": {profile:"admin", title:"Opret administrator", domain:"cantell.dk"}
};

async function showRegistration() {
  const confirm = location.pathname === "/opret/bekraeft";
  const token = location.hash.slice(1);
  if (confirm && !/^[A-Za-z0-9_-]{43}$/.test(token)) {
    accessPage("Bekræft e-mail", '<p>Åbn det fulde link i bekræftelsesmailen.</p><a href="/">Log ind</a>');
    return;
  }
  const {profile, title, domain} = registrationProfiles[location.pathname] || {};
  let verifyEmail=false;
  if(!confirm && !domain) {
    try {verifyEmail=(await api("/api/registration-policy")).verifyEmail===true;}
    catch(e){accessPage("Opret bruger",'<p>Brugeroprettelse er midlertidigt utilgængelig. Prøv igen.</p><a href="/">Log ind</a>');return;}
  }
  accessPage(confirm ? "Færdiggør brugeroprettelsen" : title, `
    ${domain ? `<p class="muted">Vi sender et bekræftelseslink til din arbejdsmail på @${domain}.</p>` : ""}
    <form class="stack" id="register">
      ${confirm ? "" : '<label class="field">E-mail<input class="control" name="email" type="email" autocomplete="email" maxlength="250" required></label>'}
      <fieldset class="stack" id="registration-details">
        <label class="field">Navn<input class="control" name="name" autocomplete="name" maxlength="100" required></label>
        ${newPasswordField("Adgangskode")}
      </fieldset>
      <p class="error" hidden role="alert"></p>
      <button class="button" type="submit">Opret bruger</button>
    </form><p><a href="/">Log ind</a></p>`);
  const form = document.querySelector("#register");
  const details = form.querySelector("fieldset");
  const submit = form.querySelector("button");
  const email = form.elements.email;
  function paint() {
    const emailDomain = email?.value.trim().toLowerCase().split("@")[1];
    const verify = !confirm && (verifyEmail || domain || Object.values(registrationProfiles).some(p => p.domain && p.domain === emailDomain));
    details.disabled = details.hidden = Boolean(verify);
    submit.textContent = verify ? "Send bekræftelseslink" : "Opret bruger";
  }
  email?.addEventListener("input", paint);
  paint();
  bindForm(form, async data => {
    if (details.disabled) {
      await api("/api/registration-links", {profile, email:data.email});
      accessPage("Tjek din indbakke", `<p>Vi har sendt et link til ${clean(data.email)}. Åbn det inden for 30 minutter for at vælge navn og adgangskode.</p>
        <p><a href="${location.pathname}">Bestil nyt link</a></p>`);
      return;
    }
    await api("/api/register", confirm ? {...data, token} : data);
    location.replace("/?oprettet=1");
  });
}

const icons = {
  stats:'<path d="M3 3v18h18M8 16v-5m5 5V5m5 11V8"/>',
  file:'<path d="M7 3h7l4 4v14H7z M14 3v5h4 M9.5 12h6 M9.5 16h6"/>',
  search:'<circle cx="10.5" cy="10.5" r="5.5"/><path d="m15 15 4 4"/>',
  products:'<path d="M4 7l8-4 8 4v10l-8 4-8-4z M4 7l8 4 8-4 M12 11v10 M8 5l8 4"/>',
  ship:'<path d="M3 16l2 3h14l2-3-9-5z M7 14V7h10v7 M12 7V3 M3 22h18"/>'
};
function icon(name) {
  return `<div class="card-icon" aria-hidden="true"><svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">${icons[name]}</svg></div>`;
}

function shell(content, editor = false) {
  const nav = [["/", "Oversigt"], ["/dokument", "Transportdokument"], ["/stoffer", "Stofliste"], ["/produkter", "Produktliste"], ["/statistik","Statistik"], ["/mit-team","Mit team"], ["/abonnement","Mit abonnement"]];
  if (currentUser.role === "admin") nav.push(["/administration", "Administration"]);
  const initials = currentUser.name.trim().split(/\s+/).slice(0,2).map(name => [...name][0]).join("").toUpperCase();
  app.innerHTML = `<header class="topbar"><div class="topbar-inner">${brand}
    <nav class="nav" aria-label="Hovedmenu">${nav.map(([href,label]) =>
      `<a href="${href}" ${location.pathname === href || (href === "/administration" && location.pathname.startsWith(href + "/")) ? 'aria-current="page"' : ""}>${label}</a>`).join("")}</nav>
    <details class="account"><summary aria-label="Min konto"><span class="avatar">${clean(initials)}</span><span class="account-name">${clean(currentUser.name)}</span></summary>
      <div class="account-menu"><p>${clean(currentUser.email)}</p><a class="button secondary small" href="/indstillinger">Indstillinger</a>
      <button class="button secondary small" id="account-password">Skift adgangskode</button>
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

function previewPdf(blob, name, previewUrl, onDownload, pages = [], allowHide = false) {
  openModal("Gennemse transportdokument", `
    <div class="modal-actions preview-actions">
    ${onDownload ? '<button type="button" class="button" id="save-preview">Download og gem</button>' :
      `<a class="button" download="${clean(name)}">Download kopi</a>`}</div>
    ${allowHide ? '<label><input type="checkbox" id="hide-from-team"> Skjul dokumentet for teamet</label>' : ""}
    ${onDownload ? '<p role="status" id="preview-save-status" hidden></p>' : ""}
    ${pages.length ? '<div class="pdf-preview-pages" aria-label="Forhåndsvisning af PDF"></div>' :
      (onDownload ? '<p class="muted">Forhåndsvisningen kunne ikke vises. Du kan fortsat vælge Download og gem.</p>' : '<iframe title="Forhåndsvisning af PDF"></iframe>')}`, true);
  if (blob) displayUrl = URL.createObjectURL(blob);
  if (pages.length) {
    const preview = modal.querySelector(".pdf-preview-pages");
    pages.forEach((page,index) => {
      const image = document.createElement("img");
      image.alt = `PDF · Side ${index+1} af ${pages.length}`;
      image.src = URL.createObjectURL(page);
      previewUrls.push(image.src);
      preview.append(image);
    });
  } else if (!onDownload) modal.querySelector("iframe").src = previewUrl || displayUrl;
  if (onDownload) {
    const button = modal.querySelector("#save-preview");
    const status = modal.querySelector("#preview-save-status");
    button.addEventListener("click", async () => {
      button.disabled = true;
      const tab = window.open("about:blank","_blank");
      if (tab) tab.opener = null;
      try {
        status.hidden = false;
        status.textContent = "Gemmer dokumentet…";
        const pdfUrl = await onDownload(Boolean(modal.querySelector("#hide-from-team")?.checked));
        status.textContent = "Gemt i dokumenthistorikken.";
        if (tab && !tab.closed) {
          tab.location.replace(pdfUrl);
        } else {
          const link = document.createElement("a");
          link.href = pdfUrl;
          link.target = "_blank";
          link.rel = "noopener";
          link.textContent = "Åbn det gemte dokument";
          status.append(" ",link);
        }
      } catch (error) {
        if (tab && !tab.closed) tab.close();
        status.textContent = "Dokumentet kunne ikke gemmes. " + error.message;
      } finally {
        button.disabled = false;
      }
    });
    return;
  }
  const download = modal.querySelector("[download]");
  download.href = displayUrl;
}

function readDataUrl(blob, errorMessage) {
  return new Promise((resolve,reject) => {
    const reader = new FileReader();
    reader.addEventListener("load", () => resolve(reader.result));
    reader.addEventListener("error", () => reject(new Error(errorMessage)));
    reader.readAsDataURL(blob);
  });
}

async function readPdf(blob) {
  return (await readDataUrl(blob,"PDF-filen kunne ikke læses.")).split(",")[1];
}

async function settings() {
  shell(`<header class="intro"><h1>Indstillinger</h1>
    <p class="muted">Dine standardoplysninger indsættes i nye transportdokumenter.</p></header>
    <section class="surface admin-form settings-panel" aria-label="Dokumentstandarder">
      <p class="muted" role="status">Indlæser indstillinger…</p>
    </section>`);
  const panel = document.querySelector(".settings-panel");
  let defaults;
  try {
    defaults = await api("/api/settings");
  } catch (error) {
    panel.querySelector("[role=status]").textContent = error.message;
    return;
  }
  const fields = [
    ["issuer","Udstedende virksomhed"], ["issuerName","Udstedt af"],
    ["issuerPlace","Udstedelsessted"], ["issuerRole","Stilling"], ["emergencyPhone","Nødtelefonnummer"]
  ];
  const images = [["logo","Standardlogo"], ["signature","Standardsignatur"]];
  panel.innerHTML = `<form class="stack">
    <fieldset class="settings-fields stack">
      <div class="settings-grid">${fields.map(([name,label]) =>
        `<label class="field">${label}<input class="control" name="${name}" value="${clean(defaults[name])}" maxlength="150"></label>`).join("")}</div>
      <div class="settings-grid">${images.map(([key,label]) =>
        `<div class="stack" data-image="${key}">
          <label class="field">${label}<input class="image-upload" type="file" accept="image/png,image/jpeg,image/webp"></label>
          <div class="settings-image"><img hidden alt="${label}"><button type="button" class="button secondary small" hidden>Fjern ${label.toLowerCase()}</button></div>
        </div>`).join("")}</div>
      <p class="muted">PNG, JPG eller WebP · Højst 700 kB pr. billede</p>
    </fieldset>
    <p class="error" hidden role="alert"></p>
    <div><button class="button" type="submit">Gem indstillinger</button></div>
  </form>`;
  const form = panel.querySelector("form");
  const fieldsGroup = form.querySelector("fieldset");
  const imageControls = images.map(([key]) => {
    const area = form.querySelector(`[data-image="${key}"]`);
    const input = area.querySelector("input");
    const preview = area.querySelector("img");
    const remove = area.querySelector("button");
    let saved = defaults[key] || "";
    let url = "";
    const paint = () => {
      if (url) URL.revokeObjectURL(url);
      let blob = input.files[0];
      if (!blob && saved) {
        const [header,data] = saved.split(",");
        const bytes = Uint8Array.from(atob(data), byte => byte.charCodeAt(0));
        blob = new Blob([bytes], {type:header.slice(5,header.indexOf(";"))});
      }
      url = blob ? URL.createObjectURL(blob) : "";
      if (url) preview.src = url;
      else preview.removeAttribute("src");
      preview.hidden = remove.hidden = preview.parentElement.hidden = !url;
    };
    input.addEventListener("change", () => {
      const file = input.files[0];
      const error = form.querySelector(".error");
      error.hidden = true;
      if (file && (!/^image\/(png|jpeg|webp)$/.test(file.type) || file.size > 700_000)) {
        error.textContent = "Vælg en PNG-, JPG- eller WebP-fil på højst 700 kB.";
        error.hidden = false;
        input.value = "";
      }
      paint();
    });
    remove.addEventListener("click", () => {
      saved = "";
      input.value = "";
      paint();
    });
    paint();
    return {
      key,
      read: () => input.files[0] ? readDataUrl(input.files[0],"Billedet kunne ikke læses.") : saved,
      store(value) {saved = value; input.value = ""; paint();}
    };
  });
  bindForm(form, async data => {
    fieldsGroup.disabled = true;
    try {
      for (const control of imageControls) data[control.key] = await control.read();
      await api("/api/settings", data);
      for (const control of imageControls) control.store(data[control.key]);
      notify("Indstillingerne er gemt.");
    } finally {
      fieldsGroup.disabled = false;
    }
  });
}

async function teamPage() {
  const {team} = await api("/api/team");
  const heading = '<header class="intro"><h1>Mit team</h1></header>';
  if (!team) {
    const form = (action,title,label,input,button) => `<form class="card stack" data-team="${action}">
      <h2>${title}</h2><label class="field">${label}<input class="control" ${input} required></label>
      <p class="error" role="alert" hidden></p><button class="button" type="submit">${button}</button></form>`;
    shell(heading + '<p>Opret et team med ubegrænset antal medlemmer uden ekstra betaling pr. medlem. Teamet deler dokumentkvoten, saldoen og produktlisten. Du vælger selv, hvem der kan se eller redigere dine gemte dokumenter.</p><div class="team-forms">' +
      form("create","Opret et team","Teamnavn",'name="name" maxlength="80"',"Opret team") +
      form("join","Bliv medlem","Teamnøgle",'name="key" autocomplete="off" spellcheck="false"',"Tilslut team") + '</div>');
    for (const form of app.querySelectorAll("[data-team]")) bindForm(form,async data => {
      await api("/api/team",{action:form.dataset.team,...data});
      await teamPage();
    });
    return;
  }
  const members = team.members.map(member => {
    const isCurrentUser = member.id === currentUser.id;
    const initials = member.name.trim().split(/\s+/u).slice(0, 2)
      .map(part => Array.from(part)[0] || "").join("").toLocaleUpperCase("da-DK");
    return `<li class="team-member">
      <div class="team-identity">
        <span class="team-avatar" aria-hidden="true">${clean(initials)}</span>
        <div>
          <strong>${clean(member.name)}${isCurrentUser ? ' <span class="team-self">Dig</span>' : ""}</strong>
          <span class="team-email">${clean(member.email)}</span>
        </div>
      </div>
      ${isCurrentUser ? "" : `<label class="field team-access">
        <span>Adgang til mine dokumenter</span>
        <select class="control" data-member="${member.id}" aria-label="Adgang til mine dokumenter for ${clean(member.name)}">
          ${[["none","Ingen adgang"],["read","Læseadgang"],["write","Skriveadgang"]].map(([value,label]) =>
            `<option value="${value}" ${value === (member.granted || "none") ? "selected" : ""}>${label}</option>`).join("")}
        </select>
      </label>`}
      ${member.received ? `<button class="button secondary team-documents" data-documents="${member.id}">Vis dokumenter</button>` : ""}
    </li>`;
  }).join("");
  shell(heading + `<div class="team-page">
    <section class="surface team-summary">
      <div>
        <h2>${clean(team.name)}</h2>
        <p>Alle i teamet deler <a href="/abonnement">dokumentkvoten og saldoen</a> og kan tilføje, redigere og slette produkter på den fælles <a href="/produkter">produktliste</a>.</p>
      </div>
      <label class="field team-key">Teamnøgle<textarea class="control" rows="2" readonly spellcheck="false">${clean(team.key)}</textarea></label>
    </section>
    <section class="surface team-directory" aria-labelledby="team-members-heading">
      <header class="team-directory-header"><h2 id="team-members-heading">Medlemmer <span class="team-count">(${team.members.length})</span></h2></header>
      <div class="team-column-heading" aria-hidden="true"><span>Navn</span><span>Adgang til mine dokumenter</span></div>
      <ul class="team-members" role="list">${members}</ul>
    </section>
    <div><button type="button" class="button secondary" id="leave-team">Forlad team</button></div>
    <div id="team-history"></div>
  </div>`);
  const leaveButton = app.querySelector("#leave-team");
  leaveButton.addEventListener("click", async () => {
    const ownership = team.isOwner
      ? (team.members.length > 1 ? " Et andet medlem overtager teamet og får en ny teamnøgle." : " Teamet lukkes, hvis du er det sidste medlem.")
      : "";
    if (!confirm(`Vil du forlade ${team.name}? Deling af produkter og dokumenter mellem dig og teamet ophører. Dine egne produkter og dokumenter bliver på din konto.${ownership}`)) return;
    leaveButton.disabled = true;
    try {
      await api("/api/team", {action:"leave"});
      await teamPage();
      notify("Du har forladt teamet.");
    } catch (error) {
      notify(error.message);
    } finally {
      leaveButton.disabled = false;
    }
  });
  for (const select of app.querySelectorAll("[data-member]")) select.addEventListener("change",async () => {
    const member = team.members.find(m => m.id === Number(select.dataset.member));
    select.disabled = true;
    try {
      await api("/api/team",{action:"grant",member:member.id,access:select.value});
      member.granted = select.value;
      notify("Dokumentadgangen er opdateret.");
    } catch (error) {
      select.value = member.granted || "none";
      notify(error.message);
    } finally { select.disabled = false; }
  });
  for (const button of app.querySelectorAll("[data-documents]")) button.addEventListener("click",() => {
    const member = team.members.find(m => m.id === Number(button.dataset.documents));
    document.querySelector("#team-history").innerHTML = documentHistoryPanel("Dokumenter fra " + clean(member.name));
    documentHistory(undefined,member);
    document.querySelector("#team-history").scrollIntoView({block:"start"});
  });
}

function documentHistory(adminUserId, member) {
  const adminView = adminUserId !== undefined;
  const overview = !adminView && !member;
  const endpoint = adminView ? `/api/admin/users/${encodeURIComponent(adminUserId)}/documents` : member ? `/api/team/${member.id}/documents` : "/api/documents";
  const panel = document.querySelector("#documents");
  const list = panel.querySelector("tbody");
  const status = panel.querySelector("[role=status]");
  const date = new Intl.DateTimeFormat("da-DK",{dateStyle:"medium",timeStyle:"short",timeZone:"Europe/Copenhagen"});
  const previous = panel.querySelector("#history-prev");
  const next = panel.querySelector("#history-next");
  let page = 1;
  let documents = [];
  async function load() {
    previous.disabled = true;
    next.disabled = true;
    try {
      const result = await api(endpoint + "?page=" + page + (overview ? "&scope=team" : ""));
      documents = result.documents;
      if (!documents.length && page > 1) {page--; return load();}
      if (adminView) {
        const {name, email, generated, saved} = result.usage;
        const format = new Intl.NumberFormat("da-DK");
        document.querySelector("#usage-name").textContent = name;
        document.querySelector("#usage-email").textContent = email;
        document.querySelector("#usage-generated").textContent = format.format(generated);
        document.querySelector("#usage-saved").textContent = format.format(saved);
        document.querySelector("#usage-summary").hidden = false;
      }
      list.innerHTML = documents.map((doc,index) => {
        const sharedOwner = member?.id || (doc.access && doc.access !== "owner" ? doc.owner_id : null);
        const access = member?.received || doc.access;
        const mode = {adr:"ADR",rid:"RID",multimodal:"Multimodal",iata:"IATA"}[doc.mode];
        const id = encodeURIComponent(doc.id);
        const parties = [doc.sender,doc.recipient].map(address => String(address || "").trim().split(/\r?\n/,1)[0].trim()).filter(Boolean);
        const title = parties.join(" - ") || doc.name.replace(/\.pdf$/i,"").replace(/(?:^| - )\d{4}-\d{2}-\d{2} - (?:ADR|Multimodal|IATA)$/i,"") || "Transportdokument";
        return `<tr data-row="${index}"><td>${clean(title)}</td><td>${clean(doc.reference || "—")}</td><td>${mode}</td>
          <td>${date.format(doc.created * 1000)}</td><td>${clean(doc.issuer || "—")}</td><td><div class="history-actions">
          ${adminView || !doc.hasSds ? "" : `<a class="button secondary small" href="/api/tracking/zip?id=${id}${sharedOwner ? "&amp;user="+sharedOwner : ""}" title="Transportdokument og aktuelle SDS på alle sprog">PDF + SDS (ZIP)</a>`}
          <button type="button" class="button secondary small" data-pdf="${id}">Se PDF</button>
          ${adminView || (sharedOwner && access !== "write") ? "" : `<a class="button secondary small" href="/dokument?history=${id}${sharedOwner ? "&amp;owner="+sharedOwner : ""}${doc.mode === "adr" ? "" : "&amp;version=" + encodeURIComponent(doc.mode)}">Genåbn og ret</a>`}
          ${adminView ? "" : `<button type="button" class="button secondary small" data-copy="${id}">Opret tilsvarende</button>`}
          ${adminView || sharedOwner ? "" : `<button type="button" class="button secondary small" data-statistics>${doc.stats_excluded ? "Medtag i statistik" : "Udelad fra statistik"}</button>
          <button type="button" class="button secondary small" data-visibility>${doc.hidden ? "Vis for teamet" : "Skjul for teamet"}</button>
          <button type="button" class="button secondary small" data-delete="${id}">Slet</button>`}
          </div></td></tr>`;
      }).join("");
      panel.querySelector(".table-wrap").hidden = !documents.length;
      status.textContent = documents.length ? "Side " + page :
        (adminView || member ? "Brugeren har ingen gemte transportdokumenter." : "Ingen gemte dokumenter at vise.");
      next.disabled = !result.more;
    } catch (error) {
      status.textContent = error.message;
    } finally { previous.disabled = page === 1; }
  }
  previous.addEventListener("click", () => {page--; load();});
  next.addEventListener("click", () => {page++; load();});
  list.addEventListener("click", async event => {
    const button = event.target.closest("button[data-pdf],button[data-copy],button[data-delete],button[data-visibility],button[data-statistics]");
    if (!button) return;
    const doc = documents[Number(button.closest("tr").dataset.row)];
    if (!doc) return;
    if (button.dataset.delete && !confirm(`Vil du slette ${doc.name} fra historikken?`)) return;
    button.disabled = true;
    try {
      if (button.hasAttribute("data-statistics")) {
        await api("/api/documents/statistics",{id:doc.id,excluded:!doc.stats_excluded});
        await load();
        notify(doc.stats_excluded ? "Dokumentet tæller igen med i statistik og Excel." : "Dokumentet er udeladt fra statistik og Excel.");
        return;
      }
      if (button.hasAttribute("data-visibility")) {
        await api("/api/documents/visibility",{id:doc.id,hidden:!doc.hidden});
        await load();
        return;
      }
      if (button.dataset.copy) {
        const {id,mode} = await api("/api/documents/copy",{id:doc.id,sourceOwner:member?.id || doc.owner_id});
        location.assign("/dokument?" + new URLSearchParams({copy:id,version:mode}));
        return;
      }
      if (button.dataset.delete) {
        await api("/api/documents/delete", {id:doc.id});
        await load();
        notify("Dokumentet er slettet fra historikken.");
        return;
      }
      const pdfBase = overview && doc.access !== "owner" ? `/api/team/${doc.owner_id}/documents` : endpoint;
      const url = pdfBase + "/" + encodeURIComponent(doc.id) + "/pdf";
      const response = await fetch(url);
      if (!response.ok) throw new Error("PDF’en kunne ikke åbnes.");
      previewPdf(await response.blob(), doc.name, url);
    } catch (error) { notify(error.message); }
    finally {button.disabled = false;}
  });
  addEventListener("pageshow",event => { if (event.persisted && panel.isConnected) load(); });
  load();
}

function documentHistoryPanel(title) {
  return `<section class="surface history" id="documents" aria-labelledby="history-heading">
      <h2 id="history-heading">${title}</h2>
      <div class="table-wrap" hidden><table class="data-table">
        <thead><tr><th>Dokument</th><th>Forsendelsesreference</th><th>Type</th><th>Genereret</th><th>Udstedt af</th><th>Handlinger</th></tr></thead><tbody></tbody>
      </table></div>
      <div class="table-foot"><span class="muted" role="status">Indlæser historik…</span>
        <div class="pager"><button class="button secondary small" id="history-prev" disabled>Forrige</button>
          <button class="button secondary small" id="history-next" disabled>Næste</button></div></div>
    </section>`;
}

function home() {
  const cards = [
    ["file","Transportdokument","Lav transportdokumenter til vej, sø og luft, og hent den færdige PDF.","/dokument","Opret dokument"],
    ["search","Opslag i stoflisten","Find godsbetegnelser, faresedler, transportkategorier og særlige bestemmelser.", "/stoffer","Slå et stof op"],
    ["products","Produktliste","Gem produkter med deres klassificering og emballage, så du kan genbruge dem i transportdokumenter.","/produkter","Åbn produktlisten"],
    ["stats","Statistik","Se, hvor meget farligt gods der er registreret, og følg udviklingen over tid.","/statistik","Åbn statistik"],
  ];
  shell(`<section class="dash-hero"><div><h1>Cantell Dox</h1>
    <p>${tagline}</p></div></section>
    <section class="cards" aria-label="Værktøjer">${cards.map(([symbol,title,desc,href,label]) =>
      `<article class="card">${icon(symbol)}<h2>${title}</h2><p class="muted">${desc}</p><a class="button subtle" href="${href}">${label}</a></article>`).join("")}</section>
    ${documentHistoryPanel("Historik over genererede transportdokumenter")}`);
  documentHistory();
}

async function editor() {
  let historyId = query.get("history"), copyId = query.get("copy");
  const owner = query.has("owner") ? Number(query.get("owner")) : null;
  let revision, historySave, productTimer;
  let mode = ["rid","multimodal","iata"].includes(query.get("version")) ? query.get("version") : "adr";
  shell(`<header class="intro"><h1>Transportdokument</h1>
    <p class="muted">${historyId ? "Klik på »Download og gem« for at opdatere dokumentet i historikken." : "Transportdokumentet gemmes i historikken, når du vælger »Download og gem«."}</p></header>
    <div class="toolbar"><fieldset class="segment" id="document-mode">
      <legend class="sr-only">Dokumenttype</legend>
      <label><input type="radio" name="document-mode" value="adr" aria-label="ADR" title="ADR"> <span aria-hidden="true">🚛 ADR</span></label>
      <label><input type="radio" name="document-mode" value="rid" aria-label="RID" title="RID"> <span aria-hidden="true">🚆 RID</span></label>
      <label><input type="radio" name="document-mode" value="multimodal" aria-label="Multimodalt transportdokument" title="Multimodalt transportdokument"> <span aria-hidden="true">🚢 Multimodal</span></label>
      <label><input type="radio" name="document-mode" value="iata" aria-label="IATA Shipper’s Declaration" title="IATA Shipper’s Declaration"> <span aria-hidden="true">✈️ IATA</span></label>
    </fieldset><div class="billing-toolbar"><a id="billing-meter" href="/abonnement" hidden></a><a class="button secondary" id="adr-lookup" href="/stoffer">Slå stof op</a></div></div>
    <p class="status" id="save-status" role="status">Indlæser kladde…</p>
    <iframe class="editor-frame" id="editor" title="Transportdokumentets felter" sandbox="allow-scripts allow-downloads allow-modals"></iframe>
    <div class="floating-document-actions" aria-label="Dokumenthandlinger">
      <p class="floating-editor-status" role="status" hidden></p>
      <button type="button" class="button secondary small" data-editor-action="reset" disabled>Ryd indhold</button>
      <button type="button" class="button secondary small" data-editor-action="add" disabled>+ Tilføj godslinje</button>
      <button type="button" class="button small" data-editor-action="pdf" disabled>Gennemse PDF</button>
    </div>
    <dialog id="reset-modal" aria-labelledby="reset-title" aria-describedby="reset-description">
      <form method="dialog">
        <h2 id="reset-title">Ryd indholdet</h2>
        <p id="reset-description">En ny kladde åbnes med dine gemte standardoplysninger. Adressebogen bevares.</p>
        <div class="modal-actions">
          <button type="submit" class="button secondary" value="cancel" autofocus>Annuller</button>
          <button type="submit" class="button" value="reset">Ryd indhold</button>
        </div>
      </form>
    </dialog>`, true);

  const frame = document.querySelector("#editor");
  const resetDialog = document.querySelector("#reset-modal");
  const status = document.querySelector("#save-status");
  const modeControl = document.querySelector("#document-mode");
  const actions = document.querySelector(".floating-document-actions");
  const actionButtons = Object.fromEntries([...actions.querySelectorAll("button")].map(button => [button.dataset.editorAction,button]));
  const editorStatus = actions.querySelector(".floating-editor-status");
  function confirmReset() {
    if (resetDialog.open) return;
    resetDialog.returnValue = "";
    resetDialog.showModal();
  }
  resetDialog.addEventListener("close", () => {
    if (resetDialog.returnValue === "reset") {
      frame.contentWindow.postMessage({type:"cantell:editor-action",action:"reset"},"*");
    }
  });
  actions.addEventListener("click", event => {
    const action = event.target.closest("button")?.dataset.editorAction;
    if (action === "reset") confirmReset();
    else if (action) frame.contentWindow.postMessage({type:"cantell:editor-action",action},"*");
  });
  function paintMode() {

    modeControl.querySelector(`input[value="${mode}"]`).checked = true;
    frame.contentWindow?.postMessage({type:"cantell:mode",mode}, "*");
  }
  modeControl.addEventListener("change", event => {
    mode = event.target.value;
    if (mode !== "adr") query.set("version", mode);
    else query.delete("version");
    const params = query.toString();
    history.replaceState(null,"",location.pathname + (params ? "?" + params : ""));
    paintMode();
  });
  paintMode();
  let pending = [], timer, loadTimeout, request, ready = false;
  let reset = false;
  let renderRequest;
  const serverPdf=(await api("/api/billing/status")).serverPdf;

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
    request = api("/api/draft", {slot:"adr", changes:batch, historyId, copyId, owner, revision});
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
    for (const button of Object.values(actionButtons)) button.disabled = true;
    status.textContent = "Indlæser kladde…";
    clearTimeout(loadTimeout);
    loadTimeout = setTimeout(() => {
      if (!ready) status.textContent = "Kladden kunne ikke indlæses. Genindlæs siden for at prøve igen.";
    }, 12000);
    const params = new URLSearchParams({mode});
    if (historyId) params.set("history",historyId);
    if (copyId) params.set("copy",copyId);
    if (owner !== null) params.set("owner",owner);
    for (const key of ["pick","pickProduct","pickAir","pickAirEdition"]) {
      if (withSelection && query.has(key)) params.set(key,query.get(key));
    }
    frame.src = "/editor" + (params.size ? "?" + params : "");
  }
  addEventListener("message", event => {
    if (event.source !== frame.contentWindow || event.origin !== "null" || !event.data) return;
    const message = event.data;
    if (message.type === "cantell:sheets" && /^[a-f0-9]{32}$/.test(message.product)) {
      productFiles(message.product).catch(e=>notify(e.message));
      return;
    }
    if (message.type === "cantell:team-products" && !productTimer) {
      const refresh = async () => {
        if (document.hidden || !ready) return;
        try {
          const {products} = await api("/api/products");
          frame.contentWindow.postMessage({type:"cantell:products",products},"*");
        } catch { /* Retry when the editor regains focus or at the next refresh. */ }
      };
      addEventListener("focus", refresh);
      productTimer = setInterval(refresh,30000);
    }
    if (message.type === "cantell:revision") revision = message.revision;
    if (message.type === "cantell:height" && Number.isFinite(message.height)) {
      frame.style.height = Math.max(680, message.height + 8) + "px";
      if (!ready) {
        ready = true;
        clearTimeout(loadTimeout);
        paintMode();
        if (["pick","pickProduct","pickAir","pickAirEdition"].some(key => query.has(key))) {
          query.delete("pick");
          query.delete("pickProduct");
          query.delete("pickAir");
          query.delete("pickAirEdition");
          history.replaceState(null,"",location.pathname + (query.size ? "?" + query.toString() : ""));
        }
        status.textContent = "Kladden gemmes automatisk på din konto";
      }
    } else if (message.type === "cantell:actions") {
      actionButtons.reset.disabled = false;
      actionButtons.add.disabled = !message.canAdd;
      actionButtons.pdf.disabled = !message.canPreview;
    } else if (message.type === "cantell:confirm-reset") {
      confirmReset();
    } else if (message.type === "cantell:editor-status" && typeof message.text === "string") {
      editorStatus.textContent = message.text;
      editorStatus.classList.toggle("error",Boolean(message.error));
      editorStatus.hidden = !message.text;
    } else if (message.type === "cantell:draft" && Array.isArray(message.changes)) {
      if (message.reset) reset = true;
      pending.push(...message.changes);
      clearTimeout(timer);
      timer = setTimeout(() => persist().catch(() => {}), reset ? 0 : 240);
    } else if (message.type === "cantell:render" && !renderRequest) {
      if (!["road","rid","multimodal","iata"].includes(message.design) ||
          typeof message.html !== "string" || message.html.length > 4_500_000 ||
          typeof message.snapshot !== "string" || message.snapshot.length > 3_000_000 ||
          !/^[a-f0-9]{32}$/.test(message.transportId)) {
        frame.contentWindow.postMessage({type:"cantell:pdf-result",error:"PDF-indholdet kunne ikke læses."},"*");
        return;
      }
      if (serverPdf) {
        const job={active:true};
        renderRequest=job;
        (async()=>{
          try {
            await persist();
            const result=await api("/api/documents/preview",{mode:message.design==="road"?"adr":message.design,
              snapshot:message.snapshot, historyId,copyId,owner,revision});
            const pages=result.pages.map(encoded=>new Blob([Uint8Array.from(atob(encoded),c=>c.charCodeAt(0))],{type:"image/jpeg"}));
            previewPdf(null,result.name,undefined,async hideFromTeam=>{
              const saved=await api("/api/documents",{previewToken:result.token,hideFromTeam});
              if(!historyId){historyId=saved.id;copyId=null;query.delete("copy");query.set("history",historyId);
                history.replaceState(null,"",location.pathname+"?"+query);}
              revision=saved.revision;
              refreshBillingMeter(saved.billing);
              return `${owner ? "/api/team/"+owner+"/documents" : "/api/documents"}/${encodeURIComponent(saved.id)}/pdf`;
            },pages,!owner&&!historyId);
            frame.contentWindow.postMessage({type:"cantell:pdf-result"},"*");
          } catch(error) {
            frame.contentWindow.postMessage({type:"cantell:pdf-result",error:error.message},"*");
          } finally {renderRequest=undefined;}
        })();
        return;
      }
      const renderer = document.createElement("iframe");
      renderer.className = "pdf-render-frame";
      renderer.title = "PDF-rendering";
      renderer.setAttribute("aria-hidden","true");
      renderer.tabIndex = -1;
      const id = [...crypto.getRandomValues(new Uint8Array(16))].map(byte => byte.toString(16).padStart(2,"0")).join("");
      const finish = error => {
        frame.contentWindow.postMessage({type:"cantell:pdf-result",error},"*");
        clearTimeout(renderRequest.timer);
        renderer.remove();
        renderRequest = undefined;
      };
      renderRequest = {name:message.name === null ? null : String(message.name || "Transportdokument.pdf").slice(0,200),
        renderer,id,finish,transportId:message.transportId,snapshot:message.snapshot,mode:message.design === "road" ? "adr" : message.design,timer:setTimeout(() => finish("PDF’en blev ikke oprettet inden for tidsgrænsen."),25000)};
      renderer.addEventListener("load", () => {
        renderer.contentWindow.postMessage({type:"cantell:render",id,html:message.html,design:message.design},location.origin);
      },{once:true});
      renderer.src = "/pdf-render";
      document.body.append(renderer);
    }
  });
  addEventListener("message", async event => {
    const message = event.data;
    const job = renderRequest;
    if (!job || event.origin !== location.origin || event.source !== job.renderer.contentWindow ||
        message?.type !== "cantell:render-result" || message.id !== job.id) return;
    if (!(message.blob instanceof Blob) || message.blob.type !== "application/pdf") {
      job.finish(typeof message.error === "string" ? message.error : "PDF’en kunne ikke oprettes.");
      return;
    }
    clearTimeout(job.timer);
    api("/api/documents/generations", {id:job.id}, true)
      .catch(() => notify("PDF’en er oprettet, men genereringen kunne ikke registreres."));
    const pages = Array.isArray(message.pages) ? message.pages.filter(page =>
      page instanceof Blob && page.type === "image/jpeg") : [];
    previewPdf(message.blob, job.name, undefined, hideFromTeam => {
      const queued = (historySave || Promise.resolve()).then(async () => {
        if (copyId) await persist();
        if (message.blob.size > 9_000_000) throw new Error("PDF-filen er for stor til historikken.");
        const id = historyId || copyId || job.transportId;
        const result = await api("/api/documents", {id,historyId,copyId,owner,revision,hideFromTeam,generationId:job.id,name:job.name,mode:job.mode,
          snapshot:job.snapshot,pdf:await readPdf(message.blob)});
        if (copyId) {
          historyId = copyId;
          copyId = null;
          query.delete("copy");
          query.set("history",historyId);
          history.replaceState(null,"",location.pathname + "?" + query);
        }
        if (historyId) revision = result.revision;
        refreshBillingMeter(result.billing);
        notify("Transportdokumentet er gemt i historikken.");
        const base = owner ? `/api/team/${owner}/documents` : "/api/documents";
        return `${base}/${encodeURIComponent(id)}/pdf`;
      })
        .finally(() => {if (historySave === queued) historySave = undefined;});
      historySave = queued;
      return queued;
    }, pages, !owner && !historyId);
    job.finish();
  });
  addEventListener("beforeunload", event => {
    if (!pending.length && !request && !renderRequest && !historySave) return;
    event.preventDefault();
    event.returnValue = "";
  });
  document.addEventListener("click", async event => {
    const link = event.target.closest("a[href^='/']");
    if (!link || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    try {
      await flushEditor();
      await historySave;
      location.href = link.href;
    } catch (error) {
      notify(error.message);
    }
  });
  refreshBillingMeter();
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

async function productList(police = false) {
  const title = police ? "Politiets produktliste" : "Produktliste";
  if (police && currentUser.role !== "admin") {
    shell(`<h1>${title}</h1><p>Denne side kræver administratoradgang.</p>`);
    return;
  }
  const productApi = police ? "/api/admin/police-products" : "/api/products";
  shell(`<header class="intro"><h1>${title}</h1>
    <p class="muted">${police ? "Standardprodukter for alle brugere med Politi-profil." :
      "Gem dine egne produkter med ADR-klassifikation, standardemballage og vægte til transportdokumenter."}</p></header>
    <section class="surface products-surface" aria-label="${title}">
      <div class="product-toolbar">
        <label class="field">Søg efter produkt<input class="control" id="product-search" type="search"></label>
        <button type="button" class="button" id="product-add" disabled>Tilføj produkt</button>
        <p class="muted" id="product-status" role="status">Indlæser produktlisten…</p>
      </div>
      <div class="table-wrap" id="product-table" hidden>
        <table class="data-table products-table" role="table"><thead role="rowgroup"><tr role="row">
          <th scope="col">Produktnavn</th><th scope="col">Klassifikation</th><th scope="col">Standarder</th><th scope="col">Handlinger</th>
        </tr></thead>
          <tbody id="product-rows" role="rowgroup"></tbody></table>
      </div>
    </section>`);
  const body = document.querySelector("#product-rows");
  const status = document.querySelector("#product-status");
  const search = document.querySelector("#product-search");
  const add = document.querySelector("#product-add");
  const table = document.querySelector("#product-table");
  const singlePackage = (name = "") => name.replace(/\([^()]+\)$/, "");
  let attachments = [], today, products = [], packages, classified, environmentalClassifications;
  const kg = (value,label) => value ? label + ": " + Number(value).toLocaleString("da-DK",{maximumFractionDigits:9}) + " kg" : "";
  function paint() {
    const term = fold(search.value.trim());
    const filtered = products.filter(product => fold([product.name,product.sku,product.supplier].join(" ")).includes(term));
    table.hidden = !filtered.length;
    body.innerHTML = filtered.map(product => {
      const classification = classified.get(`${product.classification}:${product.nameIndex ?? 0}`);
      const standards = [singlePackage(product.packaging),kg(product.net,"Netto"),kg(product.gross,"Brutto"),
        kg(product.nem,"NEM"),product.nemFactor && "NEM-faktor " + Number(product.nemFactor).toLocaleString("da-DK",{maximumFractionDigits:9}),
        product.firework && "Fyrværkerireference " + product.firework,
        (product.environmental || environmentalClassifications.has(product.classification)) && "Miljøfarligt"]
        .filter(Boolean);
      return `<tr role="row"><td role="cell"><strong>${clean(product.name)}</strong>
        <div class="muted">${clean([product.sku,product.supplier].filter(Boolean).join(" · "))}</div>
        ${police || product.police ? "" : attachmentStatus(attachments,product.id,today)}</td>
        <td role="cell"><span class="product-cell-label" aria-hidden="true">Klassifikation</span>${clean(classification?.label || "Vælg en ny klassifikation")}</td>
        <td role="cell"><span class="product-cell-label" aria-hidden="true">Standarder</span>${standards.length ? standards.map(clean).join("<br>") : "—"}</td>
        <td role="cell"><div class="history-actions">
          ${police ? "" : `<a class="button secondary small" href="/dokument?pickProduct=${encodeURIComponent(product.id)}">Brug i dokument</a>`}
          ${police || !product.police ? `
          ${police ? "" : `<button type="button" class="button secondary small" data-files="${clean(product.id)}">SDS og bilag</button>`}
          <button type="button" class="button secondary small" data-edit="${clean(product.id)}">Rediger</button>
          <button type="button" class="button secondary small" data-delete="${clean(product.id)}">Slet</button>` : ""}
        </div></td></tr>`;
    }).join("");
    status.textContent = filtered.length ? `${filtered.length} ${filtered.length === 1 ? "produkt" : "produkter"}` :
      (term ? "Ingen produkter matcher søgningen." : "Produktlisten er tom.");
  }
  async function reload() {
    ({products, files:attachments=[],today} = await api(productApi));
    paint();
  }
  function edit(product) {
    const numberField = (field,label,max = "") => `<label class="field">${label}
      <input class="control" name="${field}" type="number" step="any" min="0.000000001" ${max ? 'max="' + max + '"' : ""}
        inputmode="decimal" value="${clean(product?.[field])}"></label>`;
    const radFields = {radNuclide:"Radionuklid(er)",radForm:"Fysisk og kemisk form (engelsk)",radActivity:"Aktivitet pr. kolli med enhed",
      ti:"Transportindeks (TI)",dimensions:"Kolliets dimensioner med enhed",radCert:"Godkendelsescertifikat",radFissile:"CSI / fissil undtagelse"};
    openModal(product ? "Rediger produkt" : "Tilføj produkt", `<form class="stack">
      <label class="field">Eget produktnavn<input class="control" name="name" maxlength="150" value="${clean(product?.name)}" required></label>
      ${police ? "" : productMetadata(product)}
      <div class="classification-picker">
        <label class="field" for="classification-search">Klassifikation</label>
        <input type="search" class="control" id="classification-search" role="combobox" aria-autocomplete="list"
          aria-controls="classification-results" aria-expanded="false" autocomplete="off" placeholder="Søg på UN-nummer eller godsbetegnelse" required>
        <div class="classification-results" id="classification-results" role="listbox" aria-label="Klassifikationer" hidden></div>
        <p class="muted classification-empty" role="status" hidden>Ingen klassifikationer matcher søgningen.</p>
      </div>
      <label class="field">Standardemballage<select class="control" name="packaging" aria-label="Standardemballage">
        <option value="">Ingen standardemballage</option>${Object.keys(packages).map(key =>
          `<option value="${clean(key)}">${clean(singlePackage(key))}</option>`).join("")}</select></label>
      <p class="error" role="alert" hidden></p>
      <fieldset class="stack" data-product-inner><legend>Indvendige emballager pr. papkasse</legend><div class="stack" data-inner-rows></div>
        <button type="button" class="button secondary" data-inner-add>Tilføj indvendig emballage</button></fieldset>
      <fieldset class="stack" data-product-rad><legend>Standardoplysninger for klasse 7</legend>
        ${Object.entries(radFields).map(([key,label]) => `<label class="field">${label}<input class="control" name="${key}" maxlength="118" value="${clean(product?.radiation?.[key])}"></label>`).join("")}
        <label class="field">Kollikategori<select class="control" name="category"><option value="">Angiv i dokumentet</option>
          <option value="I-WHITE">I-HVID</option><option value="II-YELLOW">II-GUL</option><option value="III-YELLOW">III-GUL</option></select></label></fieldset>
      <fieldset class="stack" data-product-tech><legend>Teknisk betegnelse</legend>
        ${[["techDa","Dansk"],["techEn","Engelsk"]].map(([key,label]) => `<label class="field">${label}<input class="control" name="${key}" maxlength="160" value="${clean(product?.[key])}"></label>`).join("")}</fieldset>
      <div class="product-weights">
        ${numberField("net","Standardnettovægt pr. kolli (kg)")}
        ${numberField("gross","Standardbruttovægt pr. kolli (kg)")}
      </div>
      <label class="check"><input type="checkbox" name="environmental"> Miljøfarligt</label>
      <fieldset class="stack product-nem" hidden>
        <legend>NEM</legend>
        <label class="field">Beregningsmetode<select class="control" name="nemMethod" aria-label="Beregningsmetode">
          <option value="">Angiv NEM i dokumentet</option><option value="fixed">Fast NEM pr. kolli</option>
          <option value="factor">Omregningsfaktor fra nettovægt</option></select></label>
        ${numberField("nem","Standard-NEM pr. kolli (kg)")}
        ${numberField("nemFactor","NEM-faktor (fx 0,25 for 25 % af nettovægten)","1")}
      </fieldset>
      <label class="field product-firework" hidden>Standardfyrværkerireference
        <input class="control" name="firework" maxlength="160" placeholder="Fx DK/…" value="${clean(product?.firework)}"></label>
      <button type="submit" class="button">Gem produkt</button>
    </form>`);
    const form = modal.querySelector("form");
    const lookup = form.querySelector("#classification-search");
    const results = form.querySelector("#classification-results");
    const noMatches = form.querySelector(".classification-empty");
    let selected = classified.get(`${product?.classification}:${product?.nameIndex ?? 0}`);
    let matches = [], activeIndex = -1;
    form.elements.packaging.value = product?.packaging || "";
    form.elements.category.value = product?.radiation?.category || "";
    const innerPanel = form.querySelector("[data-product-inner]");
    const innerRows = innerPanel.querySelector("[data-inner-rows]");
    function addInner(item = {}) {
      const row = document.createElement("div");
      row.className = "product-weights";
      row.innerHTML = `<label>Antal<input class="control" data-key="count" type="number" min="1" step="1" required></label>
        <label>Emballagetype<select class="control" data-key="type" required><option value="">Vælg type</option>
        ${[...innerTypes.keys()].map(key => '<option value="' + clean(key) + '">' + clean(singlePackage(key)) + '</option>').join("")}
        <option value="other">Anden type</option></select></label>
        <label>Betegnelse (engelsk)<input class="control" data-key="custom" maxlength="70"></label>
        <label>Mængde pr. stk.<input class="control" data-key="amount" type="number" min="0.000000001" step="any" required></label>
        <label>Enhed<select class="control" data-key="unit"><option>mL</option><option>L</option><option>g</option><option>kg</option></select></label>
        <button type="button" class="button secondary">Fjern</button>`;
      for (const input of row.querySelectorAll("[data-key]")) input.value = item[input.dataset.key] || (input.dataset.key === "unit" ? "mL" : "");
      const type = row.querySelector("[data-key=type]"), custom = row.querySelector("[data-key=custom]");
      const showCustom = () => {custom.closest("label").hidden = custom.disabled = type.value !== "other"; custom.required = !custom.disabled;};
      type.onchange = showCustom;
      showCustom();
      row.querySelector("button").onclick = () => row.remove();
      innerRows.append(row);
    }
    for (const item of product?.innerPackages || []) addInner(item);
    innerPanel.querySelector("[data-inner-add]").onclick = () => addInner();
    form.elements.packaging.onchange = () => {
      innerPanel.hidden = innerPanel.disabled = !/(?:^| )Papkasse\(r\)$/.test(form.elements.packaging.value);
    };
    form.elements.packaging.onchange();
    const {environmental,nemMethod,nem,nemFactor,firework} = form.elements;
    let manualEnvironmental = Boolean(product?.environmental) && !environmentalClassifications.has(product?.classification);
    nemMethod.value = product?.nemFactor ? "factor" : product?.nem ? "fixed" : "";
    function paintStandards() {
      const row = selected?.row;
      const rad = form.querySelector("[data-product-rad]");
      rad.hidden = rad.disabled = row?.cl !== "7";
      const tech = form.querySelector("[data-product-tech]");
      tech.hidden = tech.disabled = !row || !/\b(?:274|318)\b/.test(row.c["6"] || "") && !/n\.o\.s\./i.test(row.en);
      const isClassOne = row?.cl === "1";
      const automatic = environmentalClassifications.has(row?.id);
      environmental.disabled = automatic;
      environmental.checked = automatic || manualEnvironmental;
      form.querySelector(".product-nem").hidden = !isClassOne;
      for (const [input,type] of [[nem,"fixed"],[nemFactor,"factor"]]) {
        input.disabled = !isClassOne || nemMethod.value !== type;
        input.required = !input.disabled;
        input.closest("label").hidden = input.disabled;
      }
      firework.disabled = !/^033[3-7]$/.test(row?.un);
      firework.closest("label").hidden = firework.disabled;
    }
    environmental.addEventListener("change", () => {manualEnvironmental = environmental.checked;});
    nemMethod.addEventListener("change", paintStandards);
    function closeClassifications() {
      activeIndex = -1;
      results.hidden = noMatches.hidden = true;
      lookup.setAttribute("aria-expanded","false");
      lookup.removeAttribute("aria-activedescendant");
    }
    function showClassifications() {
      const term = selected ? selected.row.un : lookup.value.trim();
      const words = fold(term).replace(/^un(?=\d)/,"un ").split(/\s+/).filter(Boolean);
      matches = [...classified.values()].filter(item => words.every(word => item.text.includes(word))).slice(0,30);
      activeIndex = -1;
      lookup.removeAttribute("aria-activedescendant");
      results.innerHTML = matches.map((item,index) =>
        `<div id="classification-option-${index}" data-index="${index}" role="option" aria-selected="false">${clean(item.label)}</div>`).join("");
      results.hidden = !matches.length;
      noMatches.hidden = Boolean(matches.length);
      lookup.setAttribute("aria-expanded",String(!results.hidden));
    }
    function chooseClass(item) {
      selected = item;
      lookup.value = item?.label || "";
      lookup.setCustomValidity(item ? "" : "Vælg en klassifikation fra listen.");
      closeClassifications();
      paintStandards();
    }
    chooseClass(selected);
    lookup.addEventListener("focus", showClassifications);
    lookup.addEventListener("click", () => {if (results.hidden) showClassifications();});
    lookup.addEventListener("blur", closeClassifications);
    lookup.addEventListener("input", () => {
      selected = undefined;
      lookup.setCustomValidity("Vælg en klassifikation fra listen.");
      paintStandards();
      showClassifications();
    });
    results.addEventListener("mousedown", event => event.preventDefault());
    results.addEventListener("click", event => {
      const option = event.target.closest("[data-index]");
      if (option) chooseClass(matches[Number(option.dataset.index)]);
    });
    lookup.addEventListener("keydown", event => {
      if (event.key === "Escape" && (!results.hidden || !noMatches.hidden)) {
        event.preventDefault();
        event.stopPropagation();
        closeClassifications();
      } else if (event.key === "Enter" && !results.hidden && activeIndex >= 0) {
        event.preventDefault();
        chooseClass(matches[activeIndex]);
      } else if (event.key === "ArrowDown" || event.key === "ArrowUp") {
        event.preventDefault();
        if (results.hidden) showClassifications();
        if (!matches.length) return;
        results.children[activeIndex]?.setAttribute("aria-selected","false");
        activeIndex = event.key === "ArrowDown" ? Math.min(activeIndex + 1,matches.length - 1) :
          (activeIndex <= 0 ? matches.length - 1 : activeIndex - 1);
        const option = results.children[activeIndex];
        option.setAttribute("aria-selected","true");
        lookup.setAttribute("aria-activedescendant",option.id);
        option.scrollIntoView({block:"nearest"});
      }
    });
    bindForm(form, async data => {
      const radiation = {};
      if (selected.row.cl === "7") {
        for (const key of ["category",...Object.keys(radFields)]) radiation[key] = form.elements[key].value.trim();
      }
      const innerPackages = innerPanel.disabled ? [] : [...innerRows.children].map(row =>
        Object.fromEntries([...row.querySelectorAll("[data-key]")].map(input => [input.dataset.key,input.value])));
      await api(productApi, {...data, radiation, innerPackages, classification:selected.row.id, nameIndex:selected.index,
        environmental:environmental.checked,
        action:product ? "update" : "create", id:product?.id});
      await reload();
      modal.close();
      notify("Produktet er gemt.");
    });
  }
  search.addEventListener("input", paint);
  add.addEventListener("click", () => edit());
  body.addEventListener("click", async event => {
    const button = event.target.closest("button");
    if (button?.dataset.files) return productFiles(button.dataset.files,reload).catch(e=>notify(e.message));
    const product = products.find(item => item.id === (button?.dataset.edit || button?.dataset.delete));
    if (!product) return;
    if (button.dataset.edit) return edit(product);
    if (!confirm(`Vil du slette ${product.name} fra produktlisten og slette alle tilhørende bilagsversioner?`)) return;
    button.disabled = true;
    try {
      await api(productApi, {action:"delete",id:product.id});
      await reload();
      notify("Produktet er slettet.");
    } catch (error) {
      notify(error.message);
    } finally {button.disabled = false;}
  });
  try {
    const [listing,rows] = await Promise.all([api(productApi),api("/api/catalog")]);
    products = listing.products;
    attachments = listing.files || []; today = listing.today;
    if (listing.team) {
      app.querySelector(".intro p").textContent = "Teamets fælles produktliste. Ændringer deles med alle medlemmer.";
      const refresh = () => {
        if (!document.hidden && !modal.open) reload().catch(error => notify(error.message));
      };
      addEventListener("focus",refresh);
      setInterval(refresh,30000);
    }
    packages = listing.packaging;
    environmentalClassifications = new Set(listing.environmentalClassifications);
    const labels = new Map();
    const entries = rows.flatMap(row => row.names.map(([da,en],index) => {
      const qualifier = row.da.startsWith(da) ? row.da.slice(da.length).replace(/^[, ]+/,"").trim() : "";
      const primary = row.cl === "1" ? row.c["3b"] : hazardLabels(row.c["5"] || row.cl);
      const translatedVariant = row.names.some(([other],position) => other === da && position !== index) && en;
      const label = [`UN ${row.un} ${da}`,/^eller\s/i.test(qualifier) ? "" : qualifier,translatedVariant,
        primary,row.c["4"],["1950","2037"].includes(row.un) && row.c["3b"]].filter(Boolean).join(" · ");
      labels.set(label,(labels.get(label) || 0)+1);
      return {row,index,label,text:fold([label,en].join(" "))};
    }));
    classified = new Map(entries.map(item => {
      if (labels.get(item.label) > 1) {
        const c = item.row.c;
        item.label += " · " + (c["6"]?.match(/\b640[A-Z]\b/)?.[0] || c["15"] || c["8"] || item.row.id);
      }
      return [`${item.row.id}:${item.index}`,item];
    }));
    add.disabled = false;
    paint();
  } catch (error) {
    status.textContent = error.message;
  }
}

async function catalog() {
  shell(`<header class="intro"><p class="eyebrow">ADR · IMDG · IATA</p><h1>Opslag i stoflisten</h1>
    <p class="muted">Søg på UN- eller ID-nummer og på danske eller engelske godsbetegnelser.</p></header>
    <section class="surface" aria-label="Stofopslag">
      <div class="filters">
        <label class="field">Søg i stoflisten<input type="search" class="control" id="search" placeholder="Fx 1203, benzin eller lithiumionbatteri"></label>
        <label class="field">Klasse<select class="control" id="class-filter"><option value="">Alle klasser</option>
          ${["1","2","3","4.1","4.2","4.3","5.1","5.2","6.1","6.2","7","8","9"].map(c => `<option value="${c}">Klasse ${c}</option>`).join("")}
        </select></label>
      </div>
      <div class="table-wrap">
        <table class="data-table"><thead><tr><th>UN-nr.</th><th>Godsbetegnelse og beskrivelse</th><th>Klasse</th><th><abbr title="Emballagegruppe">PG</abbr></th><th>Faresedler</th><th></th></tr></thead>
          <tbody id="results"></tbody>
        </table>
      </div>
      <div class="table-foot"><span class="muted" id="count" aria-live="polite">Indlæser stofliste…</span>
        <div class="pager"><button class="button secondary small" type="button" id="prev" disabled>Forrige</button>
        <button class="button secondary small" type="button" id="next" disabled>Næste</button></div></div>
    </section>
    <details class="source-list"><summary>Kilder og datagrundlag</summary><ul>
      <li><a href="${dnaSource}" target="_blank" rel="noopener">Færdselsstyrelsen og Beredskabsstyrelsen · Dansk grundudgave</a></li>
      <li><a href="${adrSource}" target="_blank" rel="noopener">UNECE · Grundudgave og vedtagne ADR-ændringer</a></li>
      <li><a href="https://wwwcdn.imo.org/localresources/en/KnowledgeCentre/IndexofIMOResolutions/MSCResolutions/MSC.556%28108%29.pdf" target="_blank" rel="noopener">IMO · IMDG-koden, ændring 42-24</a></li>
      <li><a href="https://treaties.un.org/doc/Publication/CN/2026/CN.395.2026-Frn.pdf" target="_blank" rel="noopener">FN’s notifikation om ikrafttræden</a></li>
    </ul></details>`);
  const results = document.querySelector("#results");
  const count = document.querySelector("#count");
  let rows, seaByUn, seaPacking, seaDefaults, seaCodes, airByNumber, edition, iataDerived;
  try {
    const data = await api("/api/catalog?view=lookup");
    rows = [...data.rows];
    seaCodes = imdgSegregationIndex(data.segregation);
    seaPacking = data.seaPacking || {};
    seaDefaults = new Map(data.seaDefaults.flatMap(([ems,flags,ids]) =>
      ids.split(" ").map(id => [id,{ems,marine:Boolean(flags & 1)}])));
    seaByUn = new Map(imdgSupplementRows(rows,data.imdg).map(row => [row.un,row]));
    const numbers = new Set(rows.map(row => "UN " + row.un));
    for (const [un,row] of seaByUn) {
      if (!numbers.has("UN " + un)) rows.push({...row, lookupMode:"IMDG"});
      numbers.add("UN " + un);
    }
    edition = data.iata.edition;
    iataDerived = Boolean(data.iata.catalogStatus && data.iata.verifiedAgainstDgr !== true);
    if (iataDerived && data.iata.attribution) {
      const sources = document.querySelector(".source-list ul");
      const li = document.createElement("li");
      li.textContent = [data.iata.attribution.BAM, data.iata.attribution.license, data.iata.attribution.dataset].filter(Boolean).join(" · ");
      sources.append(li);
    }

    airByNumber = new Map();
    for (const record of data.iata.entries) {
      if (!airByNumber.has(record.number)) airByNumber.set(record.number,[]);
      if (["UN 2031","UN 1835"].includes(record.number) && airByNumber.get(record.number).some(r =>
        r.name === record.name && r.qualifier === record.qualifier && JSON.stringify(r.options) === JSON.stringify(record.options))) continue;
      airByNumber.get(record.number).push(record);
      if (numbers.has(record.number)) continue;
      numbers.add(record.number);
      rows.push({id:"air-" + record.id, un:record.number.split(" ")[1], number:record.number,
        da:record.nameDa || record.name, en:record.name, cl:record.hazard.split(" ")[0],
        c:{},names:[],lookupMode:"IATA"});
    }
    rows.sort((a,b) => a.un.localeCompare(b.un));
  } catch (error) {
    count.textContent = error.message;
    return;
  }
  const previous = document.querySelector("#prev"), next = document.querySelector("#next");
  const search = document.querySelector("#search"), classFilter = document.querySelector("#class-filter");
  const searchable = rows.map(row => ({row, text:fold([row.number || "UN " + row.un,row.da,row.en,...(airByNumber.get(row.number || "UN " + row.un) || []).map(r => r.name)].join(" "))}));
  const size = 25;
  let page = 0;
  let filtered = rows;
  function paint() {
    const start = page * size;
    results.innerHTML = filtered.slice(start,start+size).map(row =>
      `<tr><td class="un-number">${clean(row.number || "UN " + row.un)}</td><td><span class="entry">${clean(row.da)}</span>
       ${row.lookupMode || !row.names.length ? `<small class="muted">${clean(row.lookupMode || adrNoteText(row.note))}</small>` : ""}</td>
       <td>${clean(row.cl)}</td><td>${clean(row.c["4"] || "–")}</td><td>${clean(hazardLabels(row.c["5"] || "–"))}</td>
       <td><button class="button secondary small" type="button" data-entry="${row.id}" aria-label="Vis ${clean(row.number || "UN " + row.un)}">Vis</button></td></tr>`).join("");
    if (!filtered.length) results.innerHTML = '<tr><td colspan="6">Ingen poster matcher søgningen.</td></tr>';
    count.textContent = filtered.length ? `${start+1}–${Math.min(start+size,filtered.length)} af ${filtered.length.toLocaleString("da-DK")} poster` : "0 poster";
    previous.disabled = !page;
    next.disabled = start + size >= filtered.length;
  }
  function filter() {
    const words = fold(search.value.trim()).replace(/^un(?=\d)/, "un ").split(/\s+/);
    const available = classFilter.value ? searchable.filter(item => item.row.cl === classFilter.value) : searchable;
    filtered = catalogMatches(available, words.filter(Boolean)).map(item => item.row);
    page = 0;
    paint();
  }
  search.addEventListener("input", filter);
  classFilter.addEventListener("change", filter);
  previous.addEventListener("click", () => {page -= 1; paint();});
  next.addEventListener("click", () => {page += 1; paint();});
  const byId = new Map(rows.map(row => [row.id, row]));
  results.addEventListener("click", event => {
    const row = byId.get(event.target.closest("button")?.dataset.entry);
    if (!row) return;
    const detail = Object.entries(fields).filter(([key]) => row.c[key]).sort(([a],[b]) => Number.parseFloat(a)-Number.parseFloat(b))
      .map(([key,title]) => `<div><dt>${key} · ${title}</dt><dd>${clean(key === "5" ? hazardLabels(row.c[key]) : adrFieldText(key, row.c[key]))}</dd></div>`).join("");
    const note = adrNoteText(row.note);
    const number = row.number || "UN " + row.un;
    const sea = number.startsWith("UN ") && seaByUn.get(row.un);
    const air = airByNumber.get(number) || [];
    const defaults = seaDefaults.get(row.id);
    const packing = seaPacking[row.id] || {};
    const signature = number.startsWith("UN ") ? seaCodes.get(row.un) : undefined;
    const panel = (heading,content,action="") => `<section class="lookup-panel"><h3>${heading}</h3>
      <div class="lookup-body">${content}${action ? '<div class="lookup-action">' + action + '</div>' : ''}</div></section>`;
    const fact = (label,value) => value ? `<div><dt>${label}</dt><dd>${clean(value)}</dd></div>` : "";
    const link = (href,label) => `<a class="button secondary small" href="${href}">${label}</a>`;
    const adrInfo = !row.lookupMode ? panel("ADR · Vejtransport og RID · Jernbanetransport",
      (note ? '<p class="note">' + clean(note) + '</p>' : '') + (detail ? '<dl class="detail-grid">' + detail + '</dl>' : ''),
      row.names.length ? link("/dokument?pick=" + encodeURIComponent(row.id),"Brug i ADR-dokument") + link("/dokument?version=rid&amp;pick=" + encodeURIComponent(row.id),"Brug i RID-dokument") : "") : "";
    const seaFacts = [
      fact("Klasse og sekundærfarer",signature?.filter(code => /^\d/.test(code)).join(" + ") || sea?.c["5"]),
      fact("Emballagegruppe",sea?.c["4"]),fact("EmS",defaults?.ems),
      fact("Havforurenende",defaults?.marine && "Ja"),fact("Adskillelse · kolonne 16b",signature?.filter(code => code.startsWith("SG")).join(", ")),
      fact("Emballeringsforskrifter",packing.packageInstruction || (sea?.c["8"] && adrFieldText("8",sea.c["8"]))),
      fact("Særlige emballeringsbestemmelser",packing.packingCodes),fact("IBC",packing.ibcInstruction),fact("Anden IMDG-variant",packing.alternateDa),fact("Begrænsede mængder",sea?.c["7a"])
    ].join("");
    const seaInfo = (sea || defaults || signature) ? panel("IMDG · Søtransport",
      (sea?.names.length ? '<p><strong>' + clean(sea.names.map(name => name[1]).join(" / ")) + '</strong></p>' : '') +
      (sea?.note ? '<p class="note">' + clean(sea.note) + '</p>' : '') +
      (seaFacts ? '<dl class="detail-grid">' + seaFacts + '</dl>' : ''),
      (sea ? sea.names.length : row.names.length && defaults) ? link("/dokument?version=multimodal&amp;pick=" + encodeURIComponent(sea?.id || row.id),"Brug i multimodalt dokument") : "") : "";
    const airInfo = air.length ? panel("IATA · Lufttransport · DGR " + clean(edition),
      air.map(r => {
        const labels = {lq:"Begrænset mængde",pax:"Passager- og fragtfly",cao:"Kun fragtfly","cao-ia":"Kun fragtfly","cao-ib":"Kun fragtfly"};
        const instructions = r.options.map(([type,pi,max,unit,limit]) => fact(labels[type] || type,
          ["PI " + iataInstructionLabel(type,pi),max && unit ? max + " " + unit + " pr. kolli" : limit].filter(Boolean).join(" · "))).join("");
        return `<div class="lookup-variant"><strong>${clean(r.name)}</strong>${r.qualifierDa ? " · " + clean(r.qualifierDa) : ""}<p>Klasse ${clean(r.hazard)}${r.group ? " · PG " + clean(r.group) : ""}</p>
          ${r.ergCode ? '<p>ERG ' + clean(r.ergCode) + '</p>' : ''}
          ${r.specialProvisions ? '<p>Særbestemmelser: ' + clean(r.specialProvisions) + '</p>' : ''}
          ${r.note || r.allForbidden ? '<p class="note">' + clean(r.note || "Forbudt for passager- og fragtfly.") + '</p>' : ''}
          ${instructions ? '<dl class="detail-grid">' + instructions + '</dl>' : r.note || r.allForbidden ? '' : '<p>Ingen pakkeinstruktion angivet.</p>'}</div>`;
      }).join(""),link("/dokument?version=iata&amp;" + (row.names.length ? "pick=" + encodeURIComponent(row.id) : "pickAir=" + encodeURIComponent(air[0].id)) + "&amp;pickAirEdition=" + encodeURIComponent(edition),"Vis i IATA-dokumentet")) : "";
    openModal(`${number} · Klasse ${row.cl}`, `<div class="lookup-names"><strong>${clean(row.da)}</strong>
      ${row.en && row.en !== row.da ? '<p class="muted">' + clean(row.en) + '</p>' : ''}</div>${adrInfo}${seaInfo}${airInfo}`);
  });
  filter();
}

function newPasswordField(label) {
  const minimumLength = 6;
  return `<label class="field">${label} (mindst ${minimumLength} tegn)<input class="control" name="password" type="password" autocomplete="new-password" minlength="${minimumLength}" maxlength="128" required></label>`;
}

// Generate a uniformly distributed six-digit code with the browser's
// cryptographic random source; leading zeroes are part of the password.
function generateSixDigitCode() {
  const values = new Uint32Array(1);
  const bound = Math.floor(2 ** 32 / 1000000) * 1000000;
  do { crypto.getRandomValues(values); } while (values[0] >= bound);
  return String(values[0] % 1000000).padStart(6,"0");
}

async function copyGeneratedCode(input) {
  try {
    await navigator.clipboard.writeText(input.value);
    notify("Koden er kopieret.");
  } catch (_) {
    input.focus();
    input.select();
    notify("Koden er markeret og kan kopieres.");
  }
}

async function admin() {
  if (currentUser.role !== "admin") {
    shell('<h1>Administration</h1><p>Denne side kræver administratoradgang.</p>');
    return;
  }
  if (query.has("bruger")) {
    const userId = query.get("bruger");
    shell(`<header class="intro">
      <a class="button secondary small" href="/administration">Tilbage til Administration</a>
      <h1 id="usage-name">Brugerens dokumentbrug</h1><p class="muted" id="usage-email"></p></header>
      <section id="usage-summary" hidden aria-label="Dokumentbrug">
        <dl class="usage-counts">
          <div class="surface admin-form"><dt>Genererede PDF’er</dt><dd><span id="usage-generated"></span>
            <small class="muted">Tælles fra funktionens indførelse, også uden download.</small></dd></div>
          <div class="surface admin-form"><dt>Gemt lige nu</dt><dd id="usage-saved"></dd></div>
        </dl>
      </section>
      ${documentHistoryPanel("Gemte transportdokumenter")}`);
    documentHistory(userId);
    return;
  }
  shell(`<header class="intro"><h1>Administration</h1><p class="muted">Opret brugere, tildel adgang og nulstil adgangskoder.</p>
    <div class="billing-actions"><a class="button secondary" href="/administration/abonnementer">Abonnementer og dokumentkøb</a><a class="button secondary" href="/administration/politiets-produktliste">Politiets produktliste</a></div></header>
    <div class="admin-grid"><section class="surface admin-form"><h2>Opret bruger</h2>
      <form class="stack" id="create-user"><label class="field">Navn<input class="control" name="name" maxlength="100" required></label>
        <label class="field">E-mail<input class="control" name="email" type="email" maxlength="250" required></label>
        <label class="field">Rolle<select class="control" name="role"><option value="user">Standard</option><option value="admin">Administrator</option></select></label>
        <label class="check"><input name="police" type="checkbox"> Politi-profil</label>
        <label class="check"><input name="pilot" type="checkbox"> Pilot (gratis adgang)</label>
        <fieldset class="create-password-options"><legend>Adgangskode</legend>
          <label class="create-password-choice"><input type="radio" name="passwordMode" value="generated"> Automatisk kode (6 cifre)</label>
          <label class="create-password-choice"><input type="radio" name="passwordMode" value="manual" checked> Selvvalgt kode</label>
        </fieldset>
        <div id="manual-password">${newPasswordField("Adgangskode")}</div>
        <div id="auto-password" class="generated-code" hidden>
          <label class="field">Genereret kode<input class="control" name="password" id="generated-password" type="text" inputmode="numeric" autocomplete="off" readonly disabled></label>
          <div class="generated-code-actions"><button class="button secondary small" type="button" id="copy-generated">Kopiér kode</button><button class="button secondary small" type="button" id="regenerate-password">Ny kode</button></div>
          <p class="muted">Anbefal brugeren at vælge en længere adgangskode efter første login.</p>
        </div>
        <p class="error" hidden role="alert"></p><button class="button" type="submit">Opret bruger</button>
      </form></section>
      <section class="surface admin-table table-wrap" aria-label="Brugere">
        <table class="data-table"><thead><tr><th>Bruger</th><th>Rolle</th><th>Status</th><th>Profil</th><th>Handlinger</th></tr></thead>
        <tbody id="users"></tbody></table>
      </section></div>`);
  const list = document.querySelector("#users");
  let users;
  async function refresh() {
    ({users} = await api("/api/users"));
    list.innerHTML = users.map(user => `<tr><td><strong>${clean(user.name)}</strong><br><span class="muted">${clean(user.email)}</span></td>
     <td><button class="button secondary small" type="button" data-id="${user.id}" data-action="role"
       aria-pressed="${user.role === "admin"}" ${user.id === currentUser.id ? 'disabled title="En anden administrator skal ændre din rolle."' : ""}>${user.role === "admin" ? "Administrator" : "Standard"}</button></td><td>${user.active ? "Aktiv" : "Deaktiveret"}</td>
     <td><button class="button secondary small" type="button" data-id="${user.id}" data-action="police"
       aria-pressed="${Boolean(user.police)}">${user.police ? "Politi" : "Standard"}</button>
       <button class="button secondary small" type="button" data-id="${user.id}" data-action="pilot" aria-pressed="${Boolean(user.pilot)}">${user.pilot ? "Pilot · aktiv" : "Pilot"}</button>
       ${user.grandfathered ? '<small class="muted">Eksisterende · gratis</small>' : ""}</td>
     <td><div class="admin-actions">
       <a class="button secondary small" href="/administration?bruger=${user.id}" aria-label="Se brug for ${clean(user.name)}">Se brug</a>
       ${user.id === currentUser.id ? '<span class="muted">Din konto</span>' : `
       <button class="button secondary small" type="button" data-id="${user.id}" data-action="reset">Ny adgangskode</button>
       <button class="button secondary small" type="button" data-id="${user.id}" data-action="active">${user.active ? "Deaktiver" : "Aktivér"}</button>
       <button class="button secondary small" type="button" data-id="${user.id}" data-action="delete">Slet bruger</button>`}</div></td></tr>`).join("");
  }
  const createForm = document.querySelector("#create-user");
  const manual = createForm.querySelector("#manual-password");
  const automatic = createForm.querySelector("#auto-password");
  const customPassword = manual.querySelector("input");
  const generatedPassword = automatic.querySelector("input");
  function syncCreatePassword() {
    const auto = createForm.elements.passwordMode.value === "generated";
    manual.hidden = auto;
    customPassword.disabled = auto;
    automatic.hidden = !auto;
    generatedPassword.disabled = !auto;
    if (auto && !generatedPassword.value) generatedPassword.value = generateSixDigitCode();
    if (!auto) generatedPassword.value = "";
  }
  createForm.querySelectorAll('input[name="passwordMode"]').forEach(radio => radio.addEventListener("change",syncCreatePassword));
  createForm.querySelector("#regenerate-password").addEventListener("click",() => {generatedPassword.value = generateSixDigitCode();});
  createForm.querySelector("#copy-generated").addEventListener("click",() => copyGeneratedCode(generatedPassword));
  syncCreatePassword();
  bindForm(createForm, async data => {
    const {passwordMode,...details} = data;
    await api("/api/users", {...details, police: data.police === "on", pilot: data.pilot === "on", action:"create"});
    createForm.reset();
    syncCreatePassword();
    if (passwordMode === "generated") {
      openModal("Brugeren er oprettet", `<div class="stack generated-code"><p>Den nye bruger kan logge ind med denne kode. Kopiér den, inden du lukker vinduet.</p><label class="field">Adgangskode<input class="control" id="created-password" type="text" autocomplete="off" readonly></label><div class="generated-code-actions"><button type="button" class="button secondary" id="copy-created">Kopiér kode</button><button type="button" class="button" id="done-created">Færdig</button></div></div>`);
      const created = modal.querySelector("#created-password");
      created.value = details.password;
      modal.querySelector("#copy-created").addEventListener("click",() => copyGeneratedCode(created));
      modal.querySelector("#done-created").addEventListener("click",() => modal.close());
    } else {
      notify("Brugeren er oprettet.");
    }
    await refresh().catch(() => notify("Brugeren er oprettet, men listen kunne ikke opdateres."));
  });
  list.addEventListener("click", async event => {
    const button = event.target.closest("button");
    const user = users.find(candidate => candidate.id === Number(button?.dataset.id));
    if (!user) return;
    const action = button.dataset.action;
    if (action === "pilot") {
      const enable = !user.pilot;
      openModal(enable?"Tildel Pilot-profil":"Fjern Pilot-profil", `<form class="stack"><p>${clean(user.name)} ${enable?"får gratis adgang via Pilot-profilen.":"mister Pilot-fritagelsen. Administratorer, politiprofiler og eksisterende brugere bevarer deres øvrige gratis adgang."}</p><p class="error" hidden role="alert"></p><button class="button" type="submit">Bekræft</button></form>`);
      bindForm(modal.querySelector("form"), async () => {
        await api("/api/users",{action,id:user.id,pilot:enable}); await refresh(); modal.close(); notify("Pilot-profilen er opdateret.");
      }); return;
    }
    if (action === "role" || action === "police") {
      const roleChange = action === "role";
      const enable = roleChange ? user.role !== "admin" : !user.police;
      const title = roleChange ? (enable ? "Gør til administrator" : "Skift til standardbruger") :
        (enable ? "Aktivér Politi-profil" : "Slå Politi-profil fra");
      const change = roleChange ? (enable ? "får administratoradgang." : "mister administratoradgangen.") :
        (enable ? "får Politiets standardprodukter i produktlisten." : "får den almindelige produktliste.");
      openModal(title, `<form class="stack"><p>${clean(user.name)} ${change}</p>
        <p class="error" hidden role="alert"></p><button class="button" type="submit">${title}</button></form>`);
      bindForm(modal.querySelector("form"), async () => {
        const update = roleChange ? {role:enable ? "admin" : "user"} : {police:enable};
        await api("/api/users", {action, id:user.id, ...update});
        await refresh();
        modal.close();
        notify(roleChange ? "Brugerens rolle er opdateret." : "Brugerens profil er opdateret.");
      });
      return;
    }
    if (action === "delete") {
      let plan;
      try {
        plan = await api(`/api/admin/users/${user.id}/deletion`);
      } catch (error) {
        notify(error.message);
        return;
      }
      openModal("Slet bruger", `<form class="stack">
        <p>Slet <strong>${clean(user.name)}</strong> (${clean(user.email)}) permanent?</p>
        <p>Brugerens kladder, ${plan.deleteDocuments} dokumenter og ${plan.deleteProducts} produkter slettes.</p>
        ${plan.needsRecipient ? `<p>${plan.transferDocuments} teamdelte dokumenter og ${plan.transferProducts} produkter overføres.</p>
          <label>Modtager i teamet<select name="recipient" required><option value="">Vælg medlem</option>
          ${plan.recipients.map(m => `<option value="${m.id}">${clean(m.name)} (${clean(m.email)})</option>`).join("")}</select></label>
          ${plan.recipients.length ? "" : "<p>Teamet skal have et andet aktivt medlem, før brugeren kan slettes.</p>"}` : ""}
        <p class="error" hidden role="alert"></p><button class="button" type="submit"
          ${plan.needsRecipient && !plan.recipients.length ? "disabled" : ""}>Slet bruger permanent</button></form>`);
      bindForm(modal.querySelector("form"), async data => {
        await api("/api/users",{action,id:user.id,email:user.email,plan,recipient:Number(data.recipient) || null});
        modal.close();
        await refresh();
        notify("Brugeren er slettet.");
      });
      return;
    }
    if (action === "reset") {
      openModal("Ny adgangskode", `<form class="stack"><p class="muted">${clean(user.email)}</p>
        ${newPasswordField("Ny adgangskode")}<p class="error" hidden role="alert"></p>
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
    list.innerHTML = `<tr><td colspan="5">${clean(error.message)}</td></tr>`;
  }
}

async function start() {
  try {
    ({user:currentUser} = await api("/api/session"));
    if (!currentUser) {
      if (registrationProfiles[location.pathname] || location.pathname === "/opret/bekraeft") return showRegistration();
      showLogin();
      if (query.get("oprettet") === "1") notify("Din bruger er oprettet. Du kan nu logge ind.");
      return;
    }
    if (location.pathname === "/dokument") return editor();
    if (location.pathname === "/stoffer") return await catalog();
    if (location.pathname === "/mit-team") return await teamPage();
    if (location.pathname === "/statistik") return await statistics();
    if (location.pathname === "/produkter") return await productList();
    if (location.pathname === "/indstillinger") return await settings();
    if (location.pathname === "/abonnement") return await billingCustomer();
    if (location.pathname === "/administration/abonnementer") return await billingAdmin();
    if (location.pathname === "/administration") return await admin();
    if (location.pathname === "/administration/politiets-produktliste") return await productList(true);
    home();
  } catch (error) {
    app.textContent = "Portalen kunne ikke indlæses. Prøv at genindlæse siden.";
  }
}
start();
