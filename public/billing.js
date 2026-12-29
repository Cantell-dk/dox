"use strict";

const billingMoney = ore => new Intl.NumberFormat("da-DK",{style:"currency",currency:"DKK",maximumFractionDigits:2}).format(ore/100);
const billingDate = stamp => new Intl.DateTimeFormat("da-DK",{dateStyle:"medium",timeZone:"Europe/Copenhagen"}).format(new Date(stamp*1000));
const billingModes = {pilot:"Åben adgang",pending:"Afventer aktivering",monthly:"Abonnement",credits:"Dokumentkreditter",unlimited:"Ubegrænset",paused:"Sat på pause"};
const billingMethods = {manual:"Manuel",card:"Betalingskort",invoice:"Faktura"};
const billingStatuses = {pending:"Afventer",approved:"Godkendt",rejected:"Afvist",cancelled:"Annulleret"};
const billingTitle = a => a.exempt ? ({administrator:"Administrator · gratis",politi:"Politi · gratis",pilot:"Pilot · gratis",existing:"Eksisterende bruger · gratis"}[a.freeProfile] || "Gratis adgang") : a.mode === "monthly" ? a.planName : billingModes[a.mode];
const billingAvailable = a => a.mode === "monthly" ? a.remaining+a.creditBalance : a.mode === "credits" ? a.creditBalance : 0;
const billingRequestId = () => Array.from(crypto.getRandomValues(new Uint8Array(16)),b=>b.toString(16).padStart(2,"0")).join("");
const billingError = '<p class="error" hidden role="alert"></p>';
const billingSelect = (items,selected) => items.map(([id,label])=>`<option value="${clean(id)}"${id===selected?" selected":""}>${clean(label)}</option>`).join("");
const billingBtn = (label,attribute,value) => `<button class="button secondary small" type="button" ${attribute}="${clean(value)}">${clean(label)}</button>`;

async function refreshBillingMeter(account) {
  const meter = document.querySelector("#billing-meter");
  if (!meter) return;
  try {
    account = account || await api("/api/billing/status");
    if (account.exempt || ["pilot","unlimited"].includes(account.mode)) {meter.hidden=true;return;}
    meter.textContent = ["paused","pending"].includes(account.mode) ? billingModes[account.mode] : `${billingAvailable(account)} dokumenter tilbage`;
    meter.classList.toggle("billing-empty",billingAvailable(account)===0);
    meter.hidden=false;
  } catch (_) {meter.hidden=true;}
}

function billingAccountSummary(a) {
  const monthly = !a.exempt && a.mode==="monthly";
  const active = !a.exempt && (monthly || a.mode==="credits");
  return `<section class="surface billing-summary">
    <div><p class="muted billing-kicker">${a.scope==="team"?"Team · "+clean(a.name):"Personlig konto"}</p>
    <h2>${clean(billingTitle(a))}</h2>
    <p class="muted">${a.exempt?"Du har gratis, ubegrænset adgang til transportdokumenter.":a.mode==="pilot"?"Du har fortsat åben adgang. Et abonnement er frivilligt, indtil det aktiveres.":a.mode==="unlimited"?"Din konto har ubegrænset adgang.":a.mode==="pending"?"Kontakt Cantell eller anmod om en ny pakke.":a.mode==="paused"?"Nye dokumenter er midlertidigt sat på pause.":monthly?`Fornyes ${new Intl.DateTimeFormat("da-DK",{day:"numeric",month:"long",year:"numeric",timeZone:"UTC"}).format(new Date(a.renewal+"T12:00:00Z"))}`:"Købte dokumenter kan bruges, når du har brug for dem."}</p></div>
    ${monthly?`<div class="billing-usage"><strong>${a.monthlyUsed} af ${a.allowance} dokumenter brugt</strong><progress aria-label="Månedligt dokumentforbrug" max="${a.allowance}" value="${Math.min(a.monthlyUsed,a.allowance)}"></progress><span class="muted">${a.remaining} tilbage i denne måned</span></div>`:""}
    <div class="billing-count"><strong>${active ? billingAvailable(a) : a.totalUsed}</strong><span>${active?"Dokumenter tilbage":"Dokumenter gemt denne måned"}</span>${a.creditBalance?`<small class="muted">Heraf ${a.creditBalance} ekstrakreditter</small>`:""}</div>
  </section>`;
}
function billingOrderTable(orders,admin=false,cardConnected=false) {
  if (!orders.length) return '<p class="muted billing-padding">Ingen anmodninger endnu.</p>';
  return `<div class="table-wrap"><table class="data-table billing-table"><thead><tr>${admin?"<th>Konto</th>":""}<th>Pakke</th><th>Beløb ekskl. moms</th><th>Betalingsønske</th><th>Status</th><th></th></tr></thead><tbody>
  ${orders.map(o=>`<tr>${admin?`<td>${clean(o.account_name)}</td>`:""}<td><strong>${clean(o.plan_name)}</strong><small>${o.quantity*o.allowance} dokumenter${o.kind==="subscription"?" / md.":""} · ${billingDate(o.created)}</small></td><td>${billingMoney(o.price_ore*o.quantity)}</td><td>${clean(billingMethods[o.payment_method])}</td><td><span class="billing-status ${clean(o.status)}">${clean(billingStatuses[o.status])}</span></td><td>${admin?billingBtn(o.status==="pending"?"Behandl":"Vis","data-billing-order",o.id):o.status==="pending"?(cardConnected&&o.payment_method==="card"?billingBtn("Betal med kort","data-billing-checkout",o.id):(o.payment_state==="order_queued"?"":billingBtn("Annuller","data-billing-cancel",o.id))):""}</td></tr>`).join("")}</tbody></table></div>`;
}
async function billingCustomer() {
  shell('<header class="intro"><h1>Mit abonnement</h1></header><div id="billing-body" role="status">Indlæser abonnement…</div>');
  const body = document.querySelector("#billing-body");
  async function render(model) {
    try {model=model || await api("/api/billing");} catch(error){body.textContent=error.message;return;}
    const a=model.account;
    body.innerHTML=`${billingAccountSummary(a)}
      <p class="billing-notice">${model.cardConnected||model.invoiceConnected?[model.cardConnected?"Kortbetaling sker hos Stripe.":"Kortbetaling er endnu ikke tilsluttet.",model.invoiceConnected?"Fakturakøb aktiveres, når salgsordren er oprettet i Uniconta.":"Uniconta er endnu ikke tilsluttet."].join(" "):"Kortbetaling og fakturering er endnu ikke tilsluttet. Du kan sende en ikke-bindende anmodning til Cantell. Der trækkes ikke penge automatisk."}</p>
      <header class="billing-section-heading"><h2>Vælg abonnement eller køb dokumenter</h2><p class="muted">Alle priser er ekskl. moms. Kladder, forhåndsvisning og rettelser af gemte dokumenter er gratis.</p></header>
      ${a.canManage&&model.orders.some(o=>o.kind==="subscription"&&o.status==="approved"&&o.provider&&o.payment_state!=="cancelled")?'<button type="button" class="button secondary" id="manage-subscription">Administrer eller opsig abonnement</button>':""}
      ${a.canManage?"":'<p class="muted">Teamets ejer administrerer den fælles dokumentkvote og kan anmode om køb.</p>'}
      <div class="billing-plans">${model.plans.map(p=>`<article class="surface billing-plan${a.planId===p.id?" current":""}"><h3>${clean(p.name)}</h3><div class="billing-price">${billingMoney(p.price_ore)}<small>${p.kind==="subscription"?"/ måned":"/ køb"}</small></div><p>${p.allowance} ${p.allowance===1?"dokument":"dokumenter"}${p.kind==="subscription"?" pr. måned":""}</p>
       ${a.canManage&&(!a.exempt||a.scope==="team")?`<button type="button" class="button ${a.planId===p.id?"secondary":""}" data-billing-plan="${clean(p.id)}">${a.planId===p.id?"Anmod om igen":"Anmod om "+(p.kind==="subscription"?"abonnement":"køb")}</button>`:""}</article>`).join("")}</div>
       ${a.canManage?`<header class="billing-section-heading"><h2>Mine anmodninger</h2></header><section class="surface">${billingOrderTable(model.orders,false,model.cardConnected)}</section>`:""}`;
    const manage=body.querySelector("#manage-subscription");
    if(manage)manage.onclick=async()=>{
      if(a.paymentMethod==="invoice"&&!confirm("Vil du stoppe kommende fakturafornyelser? Du beholder den nuværende periode."))return;
      manage.disabled=true;
      try{const response=await api("/api/billing",{action:"manageSubscription"});if(response.checkoutUrl)location.assign(response.checkoutUrl);else await render(response);}
      catch(e){notify(e.message);manage.disabled=false;}
    };
    body.querySelectorAll("[data-billing-plan]").forEach(b=>b.onclick=()=>orderModal(model.plans.find(p=>p.id===b.dataset.billingPlan),a,render,model.cardConnected,model.invoiceConnected));
    body.querySelectorAll("[data-billing-checkout]").forEach(b=>b.onclick=async()=>{
      b.disabled=true;
      try{const response=await api("/api/billing",{action:"checkout",id:b.dataset.billingCheckout}); location.assign(response.checkoutUrl);}
      catch(e){notify(e.message);b.disabled=false;}
    });
    body.querySelectorAll("[data-billing-cancel]").forEach(b=>b.onclick=async()=>{
      if (!confirm("Vil du annullere anmodningen?")) return;
      b.disabled=true;
      try{await render(await api("/api/billing",{action:"cancel",id:b.dataset.billingCancel}));notify("Anmodningen er annulleret.");}
      catch(e){notify(e.message);b.disabled=false;}
    });
  }
  await render();
}
function orderModal(p,a,render,cardConnected=false,invoiceConnected=false) {
  const id=billingRequestId(), live=cardConnected||invoiceConnected;
  openModal(p.name,`<form class="stack"><p class="muted">${live?"Kortbetaling sker hos Stripe. Ved fakturakøb opretter Dox straks en salgsordre i Uniconta; adgang aktiveres, når den er bekræftet.":"Anmodningen er ikke bindende. Cantell behandler den manuelt; ingen automatisk betaling."}</p>
    ${p.kind==="credit"?'<label class="field">Antal pakker<input class="control" type="number" min="1" max="100" step="1" name="quantity" value="1" required></label>':""}
    <p id="billing-order-total"></p>
    <label class="field">Betalingsmetode<select class="control" name="paymentMethod">${cardConnected||!live?`<option value="card">Betalingskort${cardConnected?"":" (senere)"}</option>`:""}${invoiceConnected||!live?`<option value="invoice">Faktura${invoiceConnected?"":" (senere)"}</option>`:""}</select></label>
    <div class="stack" id="billing-company">
      <label class="field">Virksomhed<input class="control" maxlength="150" name="company" value="${a.scope==="team"?clean(a.name):""}"></label>
      <label class="field">CVR<input class="control" inputmode="numeric" name="cvr" pattern="[0-9]{8}" maxlength="8"></label>
    </div>
    <div class="stack" id="billing-invoice" hidden>
      ${invoiceConnected?'<label class="field">Fakturaadresse<input class="control" name="address" maxlength="150"></label><label class="field">Postnummer<input class="control" name="postcode" inputmode="numeric" pattern="[0-9]{4}" maxlength="4"></label><label class="field">By<input class="control" name="city" maxlength="100"></label><p class="muted">Kun danske fakturaadresser. Kontakt Cantell ved EAN-fakturering.</p>':'<label class="field">EAN (valgfrit)<input class="control" inputmode="numeric" name="ean" pattern="[0-9]{13}" maxlength="13"></label>'}
      <label class="field">Faktura-e-mail<input class="control" type="email" name="invoiceEmail" maxlength="250" value="${clean(currentUser.email)}"></label>
      <label class="field">Rekvisition (valgfrit)<input class="control" maxlength="150" name="reference"></label>
    </div>${live?`<label class="check"><input type="checkbox" name="acceptOrder" required> Jeg bekræfter købet og er bemyndiget til at bestille. ${p.kind==="subscription"?"Abonnementet fornyes hver måned, indtil det opsiges.":""}</label>`:""}${billingError}<button type="submit" class="button">${live?"Bestil":"Send anmodning"}</button></form>`);
  const form=modal.querySelector("form"), fields=form.querySelector("#billing-invoice"), company=form.querySelector("#billing-company");
  const change=()=>{
    const invoice=form.elements.paymentMethod.value==="invoice";
    fields.hidden=!invoice; fields.querySelectorAll("input").forEach(i=>i.disabled=!invoice);
    company.hidden=!invoice&&!cardConnected; company.querySelectorAll("input").forEach(i=>i.disabled=company.hidden);
    form.elements.company.required=invoice;form.elements.invoiceEmail.required=invoice;
    form.elements.cvr.required=invoice&&invoiceConnected;
    if(invoiceConnected)for(const key of ["address","postcode","city"])form.elements[key].required=invoice;
    const qty=Number(form.elements.quantity?.value||1), subtotal=p.price_ore*qty;
    form.querySelector("#billing-order-total").textContent=`${p.allowance*qty} dokumenter${p.kind==="subscription"?" pr. måned":""} · ${billingMoney(subtotal)} ekskl. moms · ${billingMoney(Math.round(subtotal*1.25))} inkl. moms`;
    form.querySelector('[type="submit"]').textContent=live?(invoice?"Bestil med faktura":"Gå til kortbetaling"):"Send anmodning";
  };
  form.addEventListener("input",change);change();
  bindForm(form,async data=>{
    const model=await api("/api/billing",{...data,acceptOrder:data.acceptOrder==="on",action:"request",planId:p.id,requestId:id,quantity:Number(data.quantity||1)});
    modal.close();await render(model);
    if(cardConnected&&data.paymentMethod==="card"){const response=await api("/api/billing",{action:"checkout",id});location.assign(response.checkoutUrl);}
    else if(invoiceConnected&&data.paymentMethod==="invoice"){
      const o=model.orders.find(o=>o.id===id);
      if(o?.status==="approved")notify("Salgsordren er oprettet. Du har nu adgang.");
      else {notify("Salgsordren behandles. Vent på bekræftelse; bestil ikke igen.");
        for(let n=0;n<12;n++){await new Promise(r=>setTimeout(r,3000));const fresh=await api("/api/billing");await render(fresh);if(fresh.orders.find(x=>x.id===id)?.status==="approved"){notify("Salgsordren er oprettet. Du har nu adgang.");break;}}
      }
    }else notify("Anmodningen er sendt.");
  });
}

async function billingAdmin() {
  if (currentUser.role!=="admin") {shell("<h1>Administration</h1><p>Kræver administratoradgang.</p>");return;}
  shell('<header class="intro"><a class="button secondary small billing-back" href="/administration">Tilbage til Administration</a><h1>Abonnementer og dokumentkøb</h1></header><div id="billing-admin">Indlæser…</div>');
  const body=document.querySelector("#billing-admin");
  let activeTab="accounts",search="",model;
  async function refresh(){try{model=await api("/api/admin/billing");draw();}catch(e){if(model)notify(e.message);else body.textContent=e.message;}}
  async function save(data){await api("/api/admin/billing",data);modal.close();await refresh();notify("Ændringen er gemt.");}
  function draw(){
    const pending=model.orders.filter(o=>o.status==="pending").length;
    body.innerHTML=`<div class="billing-stats">
      <div class="surface"><span class="muted">Månedlig abonnementssum</span><strong>${billingMoney(model.monthlyValueOre)}</strong><small class="muted">Ekskl. moms · ikke faktureret omsætning</small></div>
      <div class="surface"><span class="muted">Gemte dokumenter i måneden</span><strong>${model.monthlyDocuments}</strong><small class="muted">Aktuelle konti</small></div>
      <div class="surface"><span class="muted">Anmodninger til behandling</span><strong>${pending}</strong></div></div>
      <p class="billing-notice">${model.cardConnected||model.invoiceConnected?"Betaling: "+(model.cardConnected?"Stripe tilkoblet":"Stripe ikke tilkoblet")+" · "+(model.invoiceConnected?"Uniconta tilkoblet":"Uniconta ikke tilkoblet"):"Manuel drift · Kortbetaling og Uniconta er ikke tilkoblet. Godkendelse tildeler adgang eller kreditter, men registrerer ikke en betaling eller udsteder en faktura."}</p>
      <div class="billing-actions billing-tabs" aria-label="Abonnementsadministration">${[["accounts","Konti"],["orders",`Anmodninger (${pending})`],["plans","Pakker og priser"],["invoices","Salgsordrer"]].map(([key,label])=>`<button type="button" class="button ${activeTab===key?"":"secondary"}" data-billing-tab="${key}" aria-pressed="${activeTab===key}">${label}</button>`).join("")}</div>
      <section class="surface" id="billing-admin-panel"></section>`;
    body.querySelectorAll("[data-billing-tab]").forEach(b=>b.onclick=()=>{activeTab=b.dataset.billingTab;draw();});
    const panel=body.querySelector("#billing-admin-panel");
    if(activeTab==="accounts"){
      panel.innerHTML=`<div class="billing-padding"><label class="field">Søg efter konto<input class="control" id="billing-search" placeholder="Navn eller e-mail" value="${clean(search)}"></label></div><div class="table-wrap"><table class="data-table billing-table"><thead><tr><th>Konto</th><th>Adgang</th><th>Forbrug i måneden</th><th>Ekstrakreditter</th><th>Handlinger</th></tr></thead><tbody id="billing-accounts-list"></tbody></table></div>`;
      function rows(){
        const matches=model.accounts.filter(a=>fold(a.name+" "+a.email).includes(fold(search)));
        panel.querySelector("tbody").innerHTML=matches.map(a=>`<tr><td><strong>${clean(a.name)}</strong><small>${a.scope==="team"?`Team · ${a.members} medlemmer`:clean(a.email)}${a.dormant?" · Ikke aktiv kvotekonto":""}</small></td><td>${clean(billingTitle(a))}${a.mode==="monthly"?`<small>${billingMoney(a.priceOre)} / md.</small>`:''}</td><td>${a.mode==="monthly"?`${a.monthlyUsed} / ${a.allowance}` : a.totalUsed}</td><td>${a.creditBalance}</td><td><div class="billing-actions">${billingBtn("Rediger","data-billing-config",a.scope+":"+a.subject)}${billingBtn("+ Kreditter","data-billing-grant",a.scope+":"+a.subject)}</div></td></tr>`).join("")||'<tr><td colspan="5">Ingen match.</td></tr>';
        panel.querySelectorAll("[data-billing-config],[data-billing-grant]").forEach(b=>b.onclick=()=>{
          const key=b.dataset.billingConfig||b.dataset.billingGrant;
          const a=matches.find(x=>x.scope+":"+x.subject===key);
          if(b.dataset.billingConfig)configModal(a,model.plans,save);else grantModal(a,save);
        });
      }
      panel.querySelector("input").oninput=e=>{search=e.target.value;rows();};rows();
    }else if(activeTab==="orders"){
      panel.innerHTML=billingOrderTable(model.orders,true);
      panel.querySelectorAll("[data-billing-order]").forEach(b=>b.onclick=()=>reviewModal(model.orders.find(o=>o.id===b.dataset.billingOrder),save,model));
    }else if(activeTab==="invoices"){
      panel.innerHTML=model.salesOrderJobs?.length?`<div class="table-wrap"><table class="data-table"><thead><tr><th>Pakke</th><th>Betaling</th><th>Periode</th><th>Status</th><th>Salgsordre</th><th>Kontrol</th></tr></thead><tbody>${model.salesOrderJobs.map(j=>`<tr><td>${clean(j.plan_name)}</td><td>${j.source==="stripe"?"Betalt via Stripe":"Faktura"}</td><td>${clean(j.period)}</td><td>${clean(({queued:"Afventer",processing:"Oprettes",ordered:"Oprettet",review:"Kræver kontrol",cancelled:"Annulleret"})[j.state]||j.state)}</td><td>${clean(j.sales_order_number||"")}</td><td>${clean(j.detail||"")}</td></tr>`).join("")}</tbody></table></div>`:'<p class="billing-padding">Ingen salgsordrer endnu.</p>';
    }else{
      panel.innerHTML=`<div class="billing-padding"><button type="button" class="button" id="new-billing-plan">Opret pakke</button></div><div class="table-wrap"><table class="data-table"><thead><tr><th>Navn</th><th>Type</th><th>Dokumenter</th><th>Pris ekskl. moms</th><th>Synlig</th><th></th></tr></thead><tbody>${model.plans.map(p=>`<tr><td>${clean(p.name)}</td><td>${p.kind==="subscription"?"Abonnement":"Dokumentpakke"}</td><td>${p.allowance}</td><td>${billingMoney(p.price_ore)}</td><td>${p.enabled?"Ja":"Nej"}</td><td>${billingBtn("Rediger","data-billing-edit-plan",p.id)}</td></tr>`).join("")}</tbody></table></div>`;
      panel.querySelector("#new-billing-plan").onclick=()=>planModal(null,save);
      panel.querySelectorAll("[data-billing-edit-plan]").forEach(b=>b.onclick=()=>planModal(model.plans.find(p=>p.id===b.dataset.billingEditPlan),save));
    }
  }
  await refresh();
}
function configModal(a,plans,save){
  const modes=[["unlimited","Ubegrænset adgang"],["monthly","Månedligt abonnement"],["credits","Kun dokumentkreditter"],["paused","Sæt nye dokumenter på pause"]];
  if(a.mode==="pilot")modes.unshift(["pilot","Åben adgang (pilot)"]);
  const selected=a.mode==="pending"?"paused":a.mode;
  openModal("Rediger · "+a.name,`<form class="stack"><p class="muted">Ændringen gælder straks. Dokumenthistorik og eksisterende dokumenter bevares. Forbrug nulstilles ikke ved skift i samme måned.</p>
    <label class="field">Adgang<select class="control" name="mode">${billingSelect(modes,selected)}</select></label>
    <label class="field" id="billing-plan-field">Abonnement<select class="control" name="planId">${billingSelect(plans.filter(p=>p.kind==="subscription").map(p=>[p.id,`${p.name} · ${p.allowance} dokumenter · ${billingMoney(p.price_ore)}${p.enabled?"":" (skjult)"}`]),a.planId)}</select></label>
    <label class="field">Betalingsmetode<select class="control" name="paymentMethod">${billingSelect(Object.entries(billingMethods),a.paymentMethod)}</select></label>
    ${billingError}<button type="submit" class="button">Gem adgang</button></form>`);
  const form=modal.querySelector("form");
  const change=()=>{form.querySelector("#billing-plan-field").hidden=form.elements.mode.value!=="monthly";};
  form.elements.mode.onchange=change;change();
  bindForm(form,async data=>{if(!confirm("Ændre kontoens dokumentadgang?"))return;await save({...data,action:"configure",scope:a.scope,subject:a.subject});});
}
function grantModal(a,save){
  openModal("Tildel kreditter · "+a.name,`<form class="stack"><p>Saldo: ${a.creditBalance} kreditter. Kreditterne løber ikke ud ved månedsskiftet. Kontoen skal have adgang via abonnement eller dokumentkreditter, før saldoen bruges.</p>
    <label class="field">Antal<input class="control" name="quantity" type="number" min="1" max="1000000" step="1" required></label>
    <label class="field">Bemærkning<input class="control" name="note" maxlength="250" required></label>${billingError}<button type="submit" class="button">Tildel</button></form>`);
  bindForm(modal.querySelector("form"),data=>save({...data,quantity:Number(data.quantity),action:"grant",scope:a.scope,subject:a.subject}));
}
function planModal(p,save){
  openModal(p?"Rediger pakke":"Opret pakke",`<form class="stack"><p class="muted">Prisændringer gælder nye bestillinger. Eksisterende abonnementer og anmodninger bevarer deres aftalte vilkår.</p>
    <label class="field">Navn<input class="control" name="name" maxlength="80" required value="${clean(p?.name)}"></label>
    <label class="field">Type<select class="control" name="kind" ${p?"disabled":""}>${billingSelect([["subscription","Abonnement"],["credit","Dokumentpakke"]],p?.kind)}</select></label>
    <label class="field">Dokumentantal<input class="control" name="allowance" type="number" min="1" max="1000000" step="1" value="${p?.allowance||1}" required></label>
    <label class="field">Pris i kr. ekskl. moms<input class="control" name="price" inputmode="decimal" pattern="[0-9]+([,.][0-9]{1,2})?" value="${p?(p.price_ore/100).toFixed(2).replace(".",","):""}" required></label>
    <label class="check"><input name="enabled" type="checkbox" ${p?.enabled?"checked":""}> Synlig for brugere</label>${billingError}<button type="submit" class="button">Gem pakke</button></form>`);
  bindForm(modal.querySelector("form"),data=>{
    const [whole,cents=""]=data.price.replace(",",".").split(".");
    return save({action:"savePlan",id:p?.id,name:data.name,kind:p?.kind||data.kind,allowance:Number(data.allowance),price_ore:Number(whole)*100+Number(cents.padEnd(2,"0")),enabled:data.enabled==="on"});
  });
}
function reviewModal(o,save,model={}) {
  if(model.invoiceConnected&&o.payment_method==="invoice"&&o.status==="pending"){
    if(model.salesOrderJobs?.some(j=>j.order_id===o.id)){openModal("Salgsordre",`<p>${clean(o.account_name)} · ${clean(o.plan_name)}</p><p>Salgsordren er under behandling eller kræver manuel kontrol. Se fanen Salgsordrer; opret ikke en dublet.</p>`);return;}
    openModal("Fakturaanmodning",`<form class="stack"><p>${clean(o.account_name)} · ${clean(o.plan_name)} · ${billingMoney(o.quantity*o.price_ore)} ekskl. moms</p><p>CVR: ${clean(o.cvr)} · ${clean(o.company)} · ${clean(o.invoice_email)}</p><p>Opret en salgsordre for en tidligere anmodning. Pakken aktiveres efter bekræftet oprettelse; fakturering sker manuelt i Uniconta.</p>${billingError}<button type="submit" class="button">Opret salgsordre</button></form>`);
    bindForm(modal.querySelector("form"),()=>save({action:"invoice",id:o.id}));return;
  }
  if(model.cardConnected&&o.payment_method==="card"&&o.status==="pending"){
    openModal("Kortbetaling",`<p>${clean(o.account_name)} · ${clean(o.plan_name)}</p><p>Afventer bekræftelse fra Stripe. Kan ikke aktiveres manuelt.</p>`);return;
  }
  const details=[["Konto",o.account_name],["Pakke",o.plan_name],["Dokumenter",o.quantity*o.allowance+(o.kind==="subscription"?" pr. måned":"")],["Beløb ekskl. moms",billingMoney(o.quantity*o.price_ore)],["Betalingsønske",billingMethods[o.payment_method]],["Virksomhed",o.company],["CVR",o.cvr],["EAN",o.ean],["Faktura-e-mail",o.invoice_email],["Rekvisition",o.reference],["Status",billingStatuses[o.status]],["Betaling",({paid:"Betalt",invoiced:"Faktureret",ordered:"Salgsordre oprettet",order_queued:"Salgsordre behandles",invoice_queued:"Ældre fakturakø",review:"Kræver kontrol",failed:"Mislykket",cancelled:"Annulleret"}[o.payment_state]||"Ikke bekræftet")]];
  openModal("Anmodning",`<dl class="billing-detail">${details.filter(([,v])=>v).map(([k,v])=>`<dt>${clean(k)}</dt><dd>${clean(v)}</dd>`).join("")}</dl>
    ${o.status==="pending"?`<form class="stack"><p class="billing-notice">Godkendelse ${o.kind==="subscription"?"aktiverer abonnementet med det samme.":"tildeler dokumentkreditter og skifter en åben eller pauseret konto til kreditadgang."} Ingen korttransaktion eller faktura oprettes.</p>${billingError}<div class="billing-actions"><button class="button" type="submit">Godkend manuelt</button><button type="button" class="button secondary" id="billing-reject">Afvis</button></div></form>`:""}`);
  if(o.status==="pending"){
    bindForm(modal.querySelector("form"),async()=>{if(confirm("Godkende anmodningen og ændre kontoens adgang?"))await save({action:"approve",id:o.id});});
    modal.querySelector("#billing-reject").onclick=async e=>{if(!confirm("Afvise anmodningen?"))return;e.currentTarget.disabled=true;try{await save({action:"reject",id:o.id});}catch(error){notify(error.message);}};
  }
}
