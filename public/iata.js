"use strict";

const iataFields = ["iataAircraft","iataWaybill","iataDeparture","iataDestination","iataEdition","iataHandling"];
const iataLine = () => ({number:"",entry:"",name:"",hazard:"",group:"",technical:"",option:"",instruction:"",transport:"",
  authorization:"",count:"",pack:"",quantity:"",unit:"",net:"",notes:"",overpack:"",
  classification:"",label:"",source:"",search:""});
const iataOptionNames = {lq:"Begrænset mængde",pax:"Passenger and Cargo Aircraft",cao:"Cargo Aircraft Only"};
const iataMarks = new Set();
const positive = value => Number.isFinite(Number(value)) && Number(value) > 0;
const airNumber = value => value.trim().toUpperCase().replace(/^(?:(UN|ID)\s*)?(\d{4})$/,(_,type,num) => (type || "UN") + " " + num);
const airQuantityFormat = new Intl.NumberFormat("en",{useGrouping:false,maximumFractionDigits:12});
const airAmount = value => airQuantityFormat.format(Number(value));
const airClass = line => line.hazard.trim().split(/[ (]/)[0];
const airCargo = () => draft.iataAircraft === "cao";

function iataEntries(line) {
  return boot.iata.edition === draft.iataEdition ?
    boot.iata.entries.filter(entry => entry.number === airNumber(line.number)) : [];
}

function iataRecord(line) {
  return iataEntries(line).find(entry => entry.id === line.entry);
}

function iataDetails(line) {
  const record = iataRecord(line);
  const option = record?.options.find(([type]) => type === line.option);
  return {record,option,number:airNumber(line.number),name:record?.name ?? line.name.trim(),
    hazard:record?.hazard ?? line.hazard.trim(),group:record?.group ?? line.group,
    instruction:record ? option?.[1] : line.instruction.trim().toUpperCase()};
}

function selectIataGoods(model,row,index,product) {
  const line = model.air;
  const number = "UN " + row.un;
  const [danish,english] = row.names[index];
  const classification = row.id + ":" + index;
  const entries = iataEntries({number});
  const candidates = entries.filter(entry => {
    if (row.un === "1950" && entry.id === "1950-flammable") return row.c["3b"] === "5F";
    return english && !entry.qualifier && searchFold(english) === searchFold(entry.name) &&
      entry.group === (row.c["4"] || "") && entry.hazard === labels(row,model);
  });
  const match = candidates.length === 1 ? candidates[0] : undefined;
  const entry = match?.id || "";
  if (line.classification !== classification && (airNumber(line.number) !== number || !entry || line.entry !== entry)) {
    const defaults = iataLine();
    for (const key of ["name","hazard","group","technical","option","instruction","transport","authorization"]) {
      line[key] = defaults[key];
    }
    line.entry = entry;
  }
  Object.assign(line,{number,classification,label:product ? productLabel(product.name,row.un) : number + " " + (match?.nameDa || danish),
    source:product ? "products" : "catalog",search:""});
  if (product && !line.pack) line.pack = product.packaging;
}

function paintIataLookup(card,model,restoreInput = false) {
  const line = model.air;
  const record = iataRecord(line);
  const number = airNumber(line.number);
  const name = record?.nameDa || record?.name || line.name.trim();
  const label = line.label || [number,name].filter(Boolean).join(" ");
  const source = line.source || model.source;
  card.querySelector(".goods-source").value = source;
  card.querySelector(".search-label").textContent = source === "products" ? "Produktnavn" : "UN-nummer eller godsbetegnelse";
  const search = card.querySelector(".search");
  search.placeholder = source === "products" ? "Søg på produktnavn" : "Fx 1088 eller aerosoler";
  if (restoreInput) search.value = line.search || label;
  const selection = card.querySelector(".selection-heading");
  selection.hidden = !label || Boolean(line.search);
  selection.querySelector(".selection").textContent = label;
  card.querySelector(".goods-info-toggle").hidden = true;
  card.querySelector(".goods-info").hidden = true;
}

function makeOverpackOption(overpack,index) {
  return new Option("Overpack " + (overpack.mark.trim() || (index + 1)),overpack.id);
}

function paintIataLine(card,model) {
  const line = model.air;
  const entries = iataEntries(line);
  const {record} = iataDetails(line);
  const picker = card.querySelector(".iata-entry");
  picker.replaceChildren(new Option("Manuel indtastning fra Section 4.2",""),
    ...entries.map(entry => new Option([entry.nameDa || entry.name,entry.hazard,entry.group,entry.qualifier].filter(Boolean).join(" · "),entry.id)));
  if (line.entry && !record) picker.add(new Option("Tidligere opslag · vælg igen","stale"));
  picker.value = record?.id || (line.entry ? "stale" : "");
  picker.disabled = !entries.length && !line.entry;
  const note = card.querySelector(".iata-catalog-note");
  note.hidden = !line.number || Boolean(record);
  note.textContent = line.entry ?
    "Den gemte IATA-post findes ikke i den valgte udgave. Vælg posten igen, eller udfyld felterne fra Section 4.2." :
    "Vælg en IATA-post, eller angiv den engelske godsbetegnelse og klassifikationen fra Section 4.2.";
  const pi = card.querySelector(".iata-pi");
  pi.replaceChildren(new Option("Vælg pakkeinstruktion",""),
    ...(record?.options || []).map(([type,instruction,limit,unit]) => {
      const item = new Option([instruction,iataOptionNames[type],limit ? limit + " " + unit + " pr. kolli" : ""].filter(Boolean).join(" · "),type);
      item.disabled = type === "cao" && !airCargo();
      return item;
    }));
  pi.value = line.option;
  card.querySelector(".iata-pi-picker").hidden = !record;
  for (const field of card.querySelectorAll(".iata-pi-manual")) field.hidden = Boolean(record);
  card.querySelector(".iata-net-total").hidden = !line.overpack || line.unit !== "kg G";
  for (const key of ["name","hazard","group"]) {
    const input = card.querySelector('[data-air="' + key + '"]');
    input.disabled = Boolean(record);
    input.value = record?.[key] ?? line[key];
  }
  const assignment = card.querySelector(".iata-assignment");
  assignment.replaceChildren(new Option("Ingen overpack",""),...draft.iataOverpacks.map(makeOverpackOption));
  assignment.value = line.overpack;
  card.querySelector(".iata-mark").checked = iataMarks.has(model);
  const pack = card.querySelector('[data-air="pack"]');
  pack.setAttribute("list", Number(line.count) > 1 ? "packaging-many" : "packaging-single");
  pack.value = packageText(line);
}

function readIataOverpacks(source) {
  if (!Array.isArray(source)) return [];
  const unique = new Map();
  for (const entry of source.slice(0,30)) {
    if (/^[a-f0-9]{32}$/.test(entry?.id) && typeof entry.mark === "string") {
      unique.set(entry.id,{id:entry.id,mark:entry.mark.slice(0,40)});
    }
  }
  return [...unique.values()];
}

function paintIataControls() {
  const area = document.querySelector("#iata-overpacks");
  area.replaceChildren();
  draft.iataOverpacks.forEach((overpack,index) => {
    const box = document.createElement("div");
    box.className = "iata-overpack";
    const label = document.createElement("label");
    label.textContent = "Mærkning for overpack " + (index + 1);
    const input = document.createElement("input");
    input.value = overpack.mark;
    input.maxLength = 40;
    input.placeholder = "Fx A1";
    input.addEventListener("input", () => {
      overpack.mark = input.value;
      for (const card of rowArea.children) {
        const picker = card.querySelector(".iata-assignment");
        picker.options[index + 1].textContent = makeOverpackOption(overpack,index).textContent;
      }
      save();
    });
    label.append(input);
    const remove = document.createElement("button");
    remove.type = "button";
    remove.textContent = "Opløs overpack";
    remove.addEventListener("click", () => {
      for (const model of draft.rows) if (model.air.overpack === overpack.id) model.air.overpack = "";
      draft.iataOverpacks = draft.iataOverpacks.filter(item => item !== overpack);
      paintMode();
      save();
    });
    box.append(label,remove);
    area.append(box);
  });
  document.querySelector("#iata-group").disabled = !iataMarks.size || draft.iataOverpacks.length >= 30;
}

function bindIata() {
  const editions = new Set([Number(today.slice(0,4)) - 1960,Number(today.slice(0,4)) - 1959,
    Number(today.slice(0,4)) - 1958,Number(boot.iata.edition),Number(draft.iataEdition)]);
  for (const edition of [...editions].filter(value => value > 0).sort((a,b) => a - b)) {
    document.getElementById("iataEdition").add(new Option(edition + " (" + (edition + 1959) + ")",edition));
  }
  const repaint = () => {
    for (const card of rowArea.children) paintIataLine(card,cards.get(card));
  };
  document.querySelector("#iata-group").addEventListener("click", () => {
    if (!iataMarks.size || draft.iataOverpacks.length >= 30) return;
    const overpack = {id:transportId(),mark:""};
    draft.iataOverpacks.push(overpack);
    for (const model of iataMarks) model.air.overpack = overpack.id;
    iataMarks.clear();
    paintMode();
    document.querySelector("#iata-overpacks .iata-overpack:last-child input").focus();
    save();
  });
  for (const key of ["iataEdition","iataAircraft"]) {
    document.getElementById(key).addEventListener("change", repaint);
  }
  rowArea.addEventListener("input", event => {
    const key = event.target.dataset.air;
    if (!key) return;
    const card = event.target.closest(".goods-card");
    const model = cards.get(card);
    const line = model.air;
    if (key === "number" || key === "name") {
      line.search = "";
      if (key === "number" && airNumber(line.number) !== airNumber(event.target.value)) {
        line.classification = line.label = "";
      }
    }
    if (key === "number" && airNumber(line.number) !== airNumber(event.target.value)) {
      Object.assign(line,{entry:"",option:"",name:"",hazard:"",group:"",technical:"",instruction:"",transport:"",authorization:""});
      for (const field of ["technical","instruction","transport","authorization"]) card.querySelector('[data-air="' + field + '"]').value = "";
    }
    line[key] = event.target.value;
    if (["number","unit","count"].includes(key)) paintIataLine(card,model);
    if (key === "name" || key === "number") paintIataLookup(card,model,true);
    save();
  });
  rowArea.addEventListener("change", event => {
    const {target} = event;
    if (!target.matches('.iata-mark,.iata-assignment,.iata-entry,.iata-pi,[data-air="pack"]')) return;
    const card = target.closest(".goods-card");
    const model = cards.get(card);
    const line = model.air;
    if (target.matches(".iata-mark")) {
      if (target.checked) iataMarks.add(model);
      else iataMarks.delete(model);
      document.querySelector("#iata-group").disabled = !iataMarks.size || draft.iataOverpacks.length >= 30;
      return;
    }
    if (target.matches(".iata-assignment")) line.overpack = target.value;
    if (target.matches(".iata-entry")) {
      if (target.value === "stale") return;
      line.entry = target.value;
      line.search = "";
      line.option = "";
      line.instruction = "";
      card.querySelector('[data-air="instruction"]').value = "";
    }
    if (target.matches(".iata-pi")) {
      line.option = target.value;
      const unit = iataDetails(line).option?.[3];
      if (unit && line.unit !== unit) {
        if (line.unit) line.quantity = "";
        line.unit = unit;
        card.querySelector('[data-air="unit"]').value = unit;
        card.querySelector('[data-air="quantity"]').value = line.quantity;
      }
    }
    paintIataLine(card,model);
    if (target.matches(".iata-entry")) paintIataLookup(card,model,true);
    save();
  });
}

function iataGroups() {
  const groups = draft.iataOverpacks.map(overpack => ({
    ...overpack,lines:draft.rows.filter(model => model.air.overpack === overpack.id).map(model => model.air)
  })).filter(group => group.lines.length);
  const loose = draft.rows.filter(model => !model.air.overpack).map(model => model.air);
  return {groups,loose};
}

function validateIata() {
  if (!draft.issuerName.trim()) throw new Error("Angiv underskriverens navn under udsteder.");
  if (!["pax","cao"].includes(draft.iataAircraft)) throw new Error("Vælg flytype.");
  if (!/^\d{2,3}$/.test(draft.iataEdition)) throw new Error("Vælg en IATA DGR-udgave.");
  const {groups} = iataGroups();
  if (groups.length > 1) {
    const marks = groups.map(group => group.mark.trim().toUpperCase());
    if (marks.some(mark => !mark) || new Set(marks).size !== marks.length) {
      throw new Error("Angiv en unik mærkning for hver overpack. Brug samme mærkning som på selve overpacken.");
    }
  }
  const radioactive = new Set();
  for (const [index,{air:line}] of draft.rows.entries()) {
    const prefix = "Godslinje " + (index + 1) + " · ";
    const {number,name,hazard,group,record,option,instruction} = iataDetails(line);
    if (line.search) throw new Error(prefix + "Vælg en post fra stoflisten, eller indtast IATA-oplysningerne manuelt.");
    if (!/^(?:UN|ID) \d{4}$/.test(number)) throw new Error(prefix + "Indtast et gyldigt UN- eller ID-nummer.");
    if (line.entry && !record) throw new Error(prefix + "Vælg en IATA-post fra den aktuelle udgave eller indtast den manuelt.");
    if (!name || !/^[1-9](?:\.\d)?[A-S]?(?: \([1-9](?:\.\d)?(?:,\s*[1-9](?:\.\d)?)*\))?$/.test(hazard) ||
        !["","I","II","III"].includes(group)) {
      throw new Error(prefix + "Udfyld Proper Shipping Name, klasse og evt. sekundærfare og emballagegruppe.");
    }
    const primary = airClass({hazard});
    radioactive.add(primary === "7");
    if (record?.technicalRequired && !line.technical.trim()) throw new Error(prefix + "Angiv den påkrævede tekniske betegnelse.");
    if (!/^(?:Y?\d{3}(?:\s+IB)?|See attached (?:approval|authorization))$/i.test(instruction || "")) {
      throw new Error(prefix + (record && !record.options.length ? "Der er ingen tilladt pakkeinstruktion i den valgte tabelpost." :
        "Vælg eller indtast den relevante pakkeinstruktion."));
    }
    if (!record && (!Object.hasOwn(iataOptionNames,line.transport) ||
        (instruction.startsWith("Y") !== (line.transport === "lq")))) {
      throw new Error(prefix + "Vælg den kolonne i Section 4.2, der svarer til pakkeinstruktionen.");
    }
    if ((option?.[0] ?? line.transport) === "cao" && !airCargo()) throw new Error(prefix + "Den valgte pakkeinstruktion kræver Cargo Aircraft Only.");
    if (!Number.isSafeInteger(Number(line.count)) || !positive(line.count) || !line.pack.trim()) {
      throw new Error(prefix + "Udfyld antal kolli og emballagetype på engelsk.");
    }
    const customQuantity = primary === "7" && line.notes.trim();
    if (!customQuantity && (!positive(line.quantity) || !["kg","L","kg G"].includes(line.unit))) {
      throw new Error(prefix + "Indtast mængde pr. kolli og enhed.");
    }
    if (option?.[3] && (option[3] !== line.unit || (option[2] && Number(line.quantity) > option[2]))) {
      throw new Error(prefix + "Mængden pr. kolli skal være højst " + option[2] + " " + option[3] + ".");
    }
    if (groups.length > 1 && line.overpack && line.unit === "kg G" &&
        (!positive(line.net) || Number(line.net) > Number(line.quantity))) {
      throw new Error(prefix + "Indtast nettomængden pr. kolli til overpackens total.");
    }
  }
  if (radioactive.size > 1) throw new Error("Brug særskilte IATA-erklæringer for radioaktivt og øvrigt gods.");
}

function iataTotals(lines) {
  const totals = new Map();
  for (const line of lines) {
    const unit = line.unit === "kg G" ? "kg" : line.unit;
    const amount = Number(line.unit === "kg G" ? line.net : line.quantity) * Number(line.count);
    if (!unit || !amount) continue;
    const number = airNumber(line.number);
    const key = number + "|" + unit;
    const item = totals.get(key) || {number,unit,amount:0};
    item.amount += amount;
    totals.set(key,item);
  }
  return [...totals.values()].map(({number,unit,amount}) => number + ": " + airAmount(amount) + " " + unit);
}

function makeIataPdf() {
  const h = escapeHtml;
  const logo = imageData(draft.logo) ? '<img alt="" src="' + h(draft.logo) + '">' : "";
  const signature = imageData(draft.signature) ? '<img alt="" src="' + h(draft.signature) + '">' : "";
  const {groups,loose} = iataGroups();
  const cells = (line,keep) => {
    const data = iataDetails(line);
    const quantity = Number(line.count) + " " + packageText(line,true) + (line.quantity ? " × " + airAmount(line.quantity) + " " + line.unit : "");
    const fields = [data.number,data.name + (line.technical.trim() ? " (" + line.technical.trim() + ")" : ""),
      data.hazard,data.group,[quantity,line.notes.trim()].filter(Boolean).join("\n"),data.instruction,line.authorization];
    return '<tr' + (keep ? ' data-keep-next=""' : '') + '>' +
      fields.map(value => '<td class="lines">' + h(value) + '</td>').join("") + '</tr>';
  };
  const overpacks = groups.map(group => {
    const totals = groups.length > 1 ? iataTotals(group.lines) : [];
    const label = ["Overpack Used" + (group.mark.trim() ? " · " + group.mark.trim() : ""),
      totals.length ? "Total net quantity per overpack: " + totals.join("; ") : ""].filter(Boolean).join("\n");
    return group.lines.map((line,index) => cells(line,index === group.lines.length - 1)).join("") +
      '<tr class="iata-overpack-marker"><td></td><td></td><td></td><td></td><td class="lines">' + h(label) + '</td><td></td><td></td></tr>';
  }).join("");
  const heading = '<h2 class="iata-heading">NATURE AND QUANTITY OF DANGEROUS GOODS</h2>';
  const labels = ["UN or ID No.","Proper Shipping Name","Class or Division (subsidiary hazard)","Packing Group",
    "Quantity and Type of Packing","Packing Inst.","Authorization"];
  const columnSizes = [8,29,12,8,24,8,11];
  const goods = '<div class="iata-goods">' + heading + '<table><colgroup>' +
    columnSizes.map(width => '<col style="width:' + width + '%">').join("") +
    '</colgroup><thead><tr><th colspan="4">Dangerous Goods Identification</th><th rowspan="2" scope="col">' + labels[4] +
    '</th><th rowspan="2" scope="col">' + labels[5] + '</th><th rowspan="2" scope="col">' + labels[6] + '</th></tr><tr>' +
    labels.slice(0,4).map(label => '<th scope="col">' + label + '</th>').join("") +
    '</tr></thead><tbody>' + overpacks + loose.map(line => cells(line,false)).join("") +
    '</tbody></table><div class="iata-blank">' + columnSizes.map(width => '<span style="width:' + width + '%"></span>').join("") +
    '</div></div>';
  const choice = (label,selected) => selected ? '<strong>' + label + '</strong>' : '<del>' + label + '</del>';
  const radio = draft.rows.every(model => airClass(iataDetails(model.air)) === "7");
  const content = `<div class="pdf-paper pdf-iata">
    <div class="pdf-top"><h1>SHIPPER’S DECLARATION FOR DANGEROUS GOODS</h1></div>
    <div class="pdf-form">
      <div class="iata-quad">
        <div><b>Shipper</b><div class="lines">${h(draft.sender)}</div></div>
        <div><b>Air Waybill No.</b> ${h(draft.iataWaybill)}<p class="pdf-page-number"></p>
          <div>Shipper’s Reference No. (optional)</div><div class="lines">${h(draft.reference)}</div></div>
        <div><b>Consignee</b><div class="lines">${h(draft.recipient)}</div></div>
        <div class="iata-brand">${logo}</div>
        <div class="iata-transport">
          <div class="iata-copy">Two completed and signed copies of this Declaration must be handed to the operator.</div>
          <h2 class="iata-heading">TRANSPORT DETAILS</h2>
          <div class="iata-route"><div>This shipment is within the limitations prescribed for:<br><i>(delete non-applicable)</i>
            <div class="iata-choices">${choice("PASSENGER AND CARGO AIRCRAFT",!airCargo())}${choice("CARGO AIRCRAFT ONLY",airCargo())}</div>
          </div><div>Airport of Departure (optional)<div class="lines">${h(draft.iataDeparture)}</div></div></div>
          <div class="iata-destination">Airport of Destination (optional)<div class="lines">${h(draft.iataDestination)}</div></div>
        </div>
        <div class="iata-warning"><b>WARNING</b><p>Failure to comply in all respects with the applicable Dangerous Goods Regulations may be in breach of the applicable law, subject to legal penalties.</p>
          <div class="iata-shipment">Shipment type: <i>(delete non-applicable)</i>
            <div class="iata-choices">${choice("NON-RADIOACTIVE",!radio)}${choice("RADIOACTIVE",radio)}</div>
          </div>
        </div>
      </div>
      ${goods}
      <div class="iata-handling">Additional Handling Information<div class="lines">${h(draft.iataHandling)}</div></div>
      <div class="iata-declaration">
        <div>I hereby declare that the contents of this consignment are fully and accurately described above by the proper shipping name, and are classified, packaged, marked and labelled/placarded, and are in all respects in proper condition for transport according to applicable international and national governmental regulations. I declare that all of the applicable air transport requirements have been met.</div>
        <div><div>Name of Signatory</div><b>${h(draft.issuerName)}</b><div>Date</div><b>${h(draft.date)}</b>
          <div class="pdf-signature">Signature <i>(See warning above)</i>${signature}</div>
        </div>
      </div>
    </div></div>`;
  const pages = document.createElement("div");
  pages.innerHTML = content;
  return pages;
}
