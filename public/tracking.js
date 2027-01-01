"use strict";

function productMetadata(product) {
  const fields = [["sku","Varenummer",80],["supplier","Leverandør",150],["density","Densitet (kg/L)",16],
    ["flashpoint","Flammepunkt (°C, lukket kop)",16],["internalNote","Interne bemærkninger",1000]];
  return `<div class="report-grid">${fields.map(([name,label,max])=>
    `<label class="field">${label}<input class="control" name="${name}" maxlength="${max}" value="${clean(product?.[name])}"></label>`).join("")}</div>
    <small class="muted">Densitet og flammepunkt bruges ved produktvalg. Tilføj PDF-filer under SDS og bilag, når produktet er gemt.</small>`;
}

function attachmentStatus(files,id,today) {
  const sheets = files.filter(f=>f.product===id && f.kind==="SDS");
  if (!sheets.length) return '<small class="review">SDS mangler</small>';
  const due = sheets.some(f=>f.review && f.review<=today);
  return `<small class="${due?"review":"muted"}">SDS · ${clean(sheets.map(f=>f.lang).join(", "))}${due?" · Skal gennemgås":""}</small>`;
}

async function productFiles(product,reload) {
  const {files} = await api("/api/tracking/files?product="+encodeURIComponent(product));
  const seen = new Set();
  const current = [], previous = [];
  files.forEach(f=>{
    (seen.has(f.series) ? previous : current).push(f);
    seen.add(f.series);
  });
  const list = (items,edit=false)=>items.map(f=>{
    const url = "/api/tracking/pdf?id="+encodeURIComponent(f.id);
    return `<article class="file-entry"><strong>${clean(f.kind)} · ${clean(f.lang)} · v${f.version}</strong>
      <div>${clean(f.title)}</div><small>Revideret ${clean(f.revision)}${f.review?" · Gennemgang "+clean(f.review):""}</small>
      <div class="report-actions"><a class="button secondary small" target="_blank" rel="noopener" href="${url}">Vis</a>
      <a class="button secondary small" href="${url}&amp;download=1">Hent</a>
      ${edit?`<button class="button secondary small" data-replace="${f.id}">Erstat</button>`:""}</div></article>`;
  }).join("");
  openModal(reload?"SDS og bilag":"Sikkerhedsdatablade",`<div class="stack">
    ${list(current.filter(f=>reload||f.kind==="SDS"),!!reload)||"Ingen dokumenter tilgængelige."}
    ${reload && previous.length?`<details><summary>Tidligere versioner (${previous.length})</summary>${list(previous)}</details>`:""}
    ${reload?'<button class="button" id="new-file">Upload dokument</button>':""}</div>`);
  if (!reload) return;
  function upload(old) {
    openModal(old?"Erstat dokument":"Upload dokument",`<form class="stack">
      <label class="field">Dokumenttype<select name="kind" class="control"><option>SDS</option><option>Teknisk datablad</option><option>Andet bilag</option></select></label>
      <label class="field">Sprogkode<input class="control" name="lang" required pattern="[A-Za-z]{2,3}" value="${clean(old?.lang||"DA")}"></label>
      <label class="field">Revisionsdato<input class="control" name="revision" type="date" required></label>
      <label class="field">Næste gennemgang (valgfri)<input class="control" name="review" type="date"></label>
      <label class="field">PDF · maks. 9 MB<input class="control" name="file" type="file" accept=".pdf,application/pdf" required></label>
      <small>Alle med adgang til produktet kan se bilag og tidligere versioner. Aktuelle SDS medtages i ZIP-filer.</small>
      <p class="error" hidden role="alert"></p><button class="button" type="submit">Gem dokument</button></form>`);
    const form = modal.querySelector("form");
    if (old) {
      form.elements.kind.value=old.kind;
      form.elements.kind.disabled=true;
      form.elements.lang.readOnly=true;
    }
    bindForm(form,async ({file,...fields})=>{
      if (file.size>9000000) throw new Error("Filen må højst fylde 9 MB.");
      await api("/api/product-files",{...fields,kind:old?.kind||fields.kind,product,previous:old?.id,
        title:file.name,pdf:await readPdf(file)});
      await reload();
      await productFiles(product,reload);
    });
  }
  modal.querySelector("#new-file").onclick=()=>upload();
  modal.querySelectorAll("[data-replace]").forEach(b=>b.onclick=()=>upload(current.find(f=>f.id===b.dataset.replace)));
}

async function statistics() {
  const {docs,today} = await api("/api/tracking/stats");
  const year=today.slice(0,4);
  const fields={account:"Bruger",location:"Lokation",mode:"Transportform",sender:"Afsender",recipient:"Modtager / destination"};
  const goods={product:"Produkt",un:"UN / ID",cl:"Klasse",tc:"Transportkategori",lq:"Begrænset mængde"};
  const fmt=n=>n.toLocaleString("da-DK",{maximumFractionDigits:0});
  const all=docs.flatMap(d=>d.lines);
  const value=(r,k)=>k==="lq"?(r.lq?"Ja":"Nej"):r[k];
  function select(key,label,values) {
    const options=[...new Set(values.filter(Boolean))].sort((a,b)=>a.localeCompare(b,"da"));
    return `<label class="field">${label}<select name="${key}" class="control"><option value="">Alle</option>
      ${options.map(x=>`<option value="${clean(x)}">${clean(x)}</option>`).join("")}</select></label>`;
  }
  shell(`<header class="intro"><h1>Statistik</h1><p class="muted">Udstedte transportdokumenter tæller automatisk med. Du kan udelade enkelte dokumenter i <a href="/#documents">dokumenthistorikken</a>.</p></header>
    <section class="surface stack report-panel"><form class="report-grid" id="period">
      <label class="field">Fra<input class="control" required type="date" name="from" value="${year}-01-01"></label>
      <label class="field">Til<input class="control" required type="date" name="to" value="${year}-12-31"></label>
      ${Object.entries({...fields,...goods}).map(([k,label])=>select(k,label,(k in fields?docs:all).map(r=>value(r,k)))).join("")}
    </form><div class="report-actions"><button class="button secondary small" id="back-year">Forrige år</button>
    <button class="button secondary small" id="reset-period">Nulstil filtre</button>
    <a class="button" id="export">Hent tal til årsrapporten (.xlsx)</a>
    </div></section><div id="metrics"></div>`);
  const form=document.querySelector("#period");
  const metrics=document.querySelector("#metrics");
  const shift=s=>s.replace(/^\d{4}/,y=>String(Number(y)-1).padStart(4,"0")).replace(/(\d{4})-02-29$/,(_,y)=>y+"-02-28");
  function paint() {
    const f=Object.fromEntries(new FormData(form));
    const valid=form.checkValidity() && f.from<=f.to;
    const link=document.querySelector("#export");
    link.hidden=!valid;
    link.href="/api/tracking/excel?"+new URLSearchParams(f);
    if (!valid) {metrics.textContent="Kontrollér perioden.";return;}
    const match=(row,keys)=>Object.keys(keys).every(k=>!f[k]||f[k]===value(row,k));
    const filtered=docs.filter(d=>match(d,fields)).map(d=>({...d,lines:d.lines.filter(l=>match(l,goods))})).filter(d=>d.lines.length);
    const period=(a,b)=>filtered.filter(d=>d.date>=a && d.date<=b);
    const now=period(f.from,f.to), before=period(shift(f.from),shift(f.to));
    function totals(items) {
      const lines=items.flatMap(d=>d.lines);
      const sum=k=>lines.reduce((n,l)=>n+l[k],0);
      const unique=k=>new Set(lines.map(l=>l[k]).filter(Boolean)).size;
      return {"Udstedte dokumenter":items.length,"Mængde (kg / L)":sum("amount"),"NEM (kg)":sum("nem"),
        "UN / ID":unique("un"),"Produkter":unique("product"),"Under frimængdegrænsen (ADR)":items.filter(d=>d.exempt).length,
        "Med LQ":items.filter(d=>d.lines.some(l=>l.lq)).length};
    }
    const last=totals(before);
    const warnings=now.filter(d=>d.lines.some(l=>l.missing.length)).map(d=>{
      const path=d.owner ? "/api/team/"+encodeURIComponent(d.owner) : "/api";
      const problems=d.lines.filter(l=>l.missing.length).map(l=>
        `Linje ${l.index}${l.un?" ("+clean(l.un)+")":""} mangler ${clean(l.missing.join(", "))}`).join("<br>");
      return `<li><a href="${path}/documents/${encodeURIComponent(d.id)}/pdf" target="_blank" rel="noopener">${clean(d.date)} · ${clean(d.mode)} · ${clean(d.reference)} (PDF)</a><br>${problems}</li>`;
    });
    const monthLabel=new Intl.DateTimeFormat("da-DK",{month:"short",year:"numeric",timeZone:"UTC"});
    function graph(k,label,unit) {
      const sums=new Map(), counts=new Map();
      const quantities=unit==="amount" && k!=="cl";
      for (const d of now) {
        const keys=new Set();
        for (const l of d.lines) {
          const key=(k==="month"?d.date.slice(0,7):d[k]||l[k])||"";
          if (!keys.has(key)) counts.set(key,(counts.get(key)||0)+1);
          else if (!unit) continue;
          keys.add(key);
          sums.set(key,(sums.get(key)||0)+(unit?l[unit]:1));
        }
      }
      const rows=[...sums].sort((a,b)=>k==="month"?a[0].localeCompare(b[0]):b[1]-a[1]);
      const max=rows.reduce((m,[,n])=>Math.max(m,n),0)||1;
      return `<article class="surface report-panel" data-graph="${k}"><h3>${label}</h3>
        <div class="report-bars${quantities?" quantity-bars":""}">${rows.map(([key,n])=>{
          const count=counts.get(key);
          const title=k==="month" ? monthLabel.format(new Date(key+"-01T00:00:00Z")) : key || (k==="product" ? "Uden produktnavn" : "Ikke angivet");
          const note=quantities?`<small class="muted">${fmt(count)} ${count===1?"dokument":"dokumenter"}</small>`:"";
          return `<div><span title="${clean(title)}">${clean(title)}${note}</span>
            <progress aria-label="${clean(title)}" max="${max}" value="${n}"></progress><b>${fmt(n)}</b></div>`;
        }).join("")}</div></article>`;
    }
    metrics.innerHTML=`<div class="report-grid">${Object.entries(totals(now)).map(([k,n])=>
      `<article class="surface report-panel"><small>${k}</small><h2>${fmt(n)}</h2><small class="muted">Samme periode året før · ${fmt(last[k])}</small></article>`).join("")}</div>
      <p class="muted">Hver godslinje tæller én gang med nettovægt i kg, ellers volumen i L. NEM vises særskilt. Frimængde viser beregnet resultat for hele ADR-dokumentet. Grafer tæller dokumenter pr. gruppe, medmindre en enhed er angivet.</p>
      ${warnings.length?`<details class="review surface report-panel" open><summary>Manglende oplysninger (${warnings.length})</summary><ul>${warnings.join("")}</ul></details>`:""}
      ${now.length?`<div class="report-grid graphs">${graph("month","Pr. måned · kg / L","amount")}${graph("mode","Transportform · kg / L","amount")}${graph("cl","Klasse · kg / L","amount")}${graph("un","UN / ID · kg / L","amount")}${graph("product","Produkt · kg / L","amount")}${graph("tc","Transportkategori · kg / L","amount")}${["sender","recipient"].map(k=>graph(k,goods[k]||fields[k])).join("")}</div>`:""}`;
  }
  form.onchange=paint;
  form.onsubmit=e=>e.preventDefault();
  document.querySelector("#reset-period").onclick=()=>{form.reset();paint();};
  document.querySelector("#back-year").onclick=()=>{for(const k of ["from","to"]) form.elements[k].value=shift(form.elements[k].value);paint();};
  paint();
}
