"use strict";

const iataFields = ["iataAircraft","iataWaybill","iataDeparture","iataDestination","iataEdition","iataHandling","iataCarriageClause"];
const radFields = () => ({category:"",ti:"",dimensions:"",radDescription:"",radContent:"",radActivity:"",radFissile:"",radNuclide:"",radForm:"",radActivityUnit:"",radExclusive:"",radA2:"",radCert:"",radAdr:"",radRid:"",radImdg:""});
const iataLine = () => ({number:"",entry:"",option:"",
  ...radFields(),authorization:"",quantity:"",unit:"",net:"",notes:"",overpack:"",
  classification:"",label:"",source:"",search:""});
const iataOptionNames = {lq:"Begrænset mængde",pax:"Passenger and Cargo Aircraft",cao:"Cargo Aircraft Only",
  "cao-ia":"Cargo Aircraft Only","cao-ib":"Cargo Aircraft Only"};
const positive = value => Number.isFinite(Number(value)) && Number(value) > 0;
const airNumber = value => value.trim().toUpperCase().replace(/^(?:(UN|ID)\s*)?(\d{4})$/,(_,type,num) => (type || "UN") + " " + num);
const airQuantityFormat = new Intl.NumberFormat("en",{useGrouping:false,maximumFractionDigits:12});
const airAmount = value => airQuantityFormat.format(Number(value));
const airClass = line => line.hazard.trim().split(/[ (]/)[0];
const airCargo = () => draft.iataAircraft === "cao";

function currentIataEntries() {
  return boot.iataCatalogs[draft.iataEdition]?.entries || [];
}

function paintIataEdition() {
  const box = document.getElementById("iata-edition-status");
  const edition = draft.iataEdition;
  const messages = [];
  if (mode === "iata") {
    if (!currentIataEntries().length) {
      messages.push("DGR " + edition + " · Tabel 4.2 er ikke tilsluttet. Der kan ikke dannes en erklæring for denne udgave.");
    } else if (edition === "68") {
      messages.push("DGR 68 · Kun kontrollerede poster kan bruges. Kontrollér særlige bestemmelser samt landes og operatørers afvigelser.");
    }
    if (draft.date && Number(draft.date.slice(0,4)) !== Number(edition) + 1959)
      messages.push("Dokumentdatoen ligger uden for udgavens kalenderår. Kontrollér udgaven for forsendelsen.");
  }
  box.textContent = messages.join(" ");
  box.hidden = !messages.length;
}

function changes68(number,record) {
  if (draft.iataEdition !== "68") return "";
  const parts = [];
  if (["UN 3561","UN 3562","UN 3563","UN 3564"].includes(number))
    parts.push("Ny post i DGR 68." + (["UN 3561","UN 3562"].includes(number) ? " Teknisk betegnelse kræves." : ""));
  if (number === "UN 2941") parts.push("Kontrollér den specifikke fluoranilinvariant i tabel 4.2.");
  const provisions = String(record?.specialProvisions || "").match(/\bA(?:26|88|103|107|185|213|214|225|228|235|236|239|801)\b/g) || [];
  if (provisions.includes("A801")) parts.push("A801 er udgået. Kontrollér A239.");
  if (provisions.includes("A235")) parts.push("Kontrollér klassificeringen af hybridbatterier efter A235.");
  if (provisions.includes("A236")) parts.push("Kontrollér betingelserne for MR-scannere efter A236.");
  const revised = new Set("130 200 220 222 378 459 497 570 603 650 950 951 952 955 962 Y963 964 965 966 967 968 969 970 972 975 978".split(" "));
  const pis = [...new Set((record?.options || []).map(option => String(option[1]).split(" ")[0]).filter(pi => revised.has(pi)))];
  if (pis.length) parts.push("Ændret i DGR 68. Kontrollér PI " + pis.join(", ") + ".");
  if (pis.some(pi => ["967","970","978"].includes(pi)))
    parts.push("Ved Section II tæller knapceller i udstyret ikke med i grænsen på fire celler eller to batterier.");
  return parts.join(" ");
}

function iataRecord(line,roadRow) {
  const number = airNumber(line.number);
  if (roadRow?.names.length && number !== "UN " + roadRow.un) return;
  return currentIataEntries().find(entry => entry.id === line.entry && entry.number === number &&
    (!roadRow?.names.length || (entry.group || "") === (roadRow.c["4"] || "")));
}

const iataName = record => record.name.replace(/[*∗★]\s*$/, "").trim();
const needsIataTechnical = record => Boolean(record && (record.technicalRequired ?? /[*∗★]\s*$/.test(record.name)));
const cargoInstruction = type => ["cao","cao-ia","cao-ib"].includes(type);

function applyIataRecord(model,record) {
  const line = model.air;
  const entry = record?.id || "";
  if (line.entry !== entry || (record && airNumber(line.number) !== record.number)) {
    Object.assign(line,{entry,option:"",authorization:""});
    for (const packing of model.packages) Object.assign(packing,{option:"",authorization:""});
  }
  if (record) line.number = record.number;
}

function clearIataSelection(model) {
  for (const line of [model.air,...model.packages]) Object.assign(line,radFields());
  Object.assign(model,{id:"",search:"",productId:"",productName:""});
  applyIataRecord(model,undefined);
  Object.assign(model.air,{number:"",classification:"",label:"",search:""});
}

function iataCount(model,packing) {
  return Number(model.together ? packageOwner(draft.rows.indexOf(model)).count : packing.count);
}

function iataPackageAmount(model,packing,airAmount,airUnit) {
  if (airAmount || model.bulk || model.empty || !["L","kg"].includes(airUnit)) return airAmount;
  const unit = packing === model ? model.unit : packing.roadUnit;
  const key = airUnit === "L" ? "litres" : "net";
  const values = seaQuantities(model,packing);
  const quantity = values[key] || (airUnit === unit && !Object.hasOwn(packing.seaValues,key) ? packing.amount : "");
  return packing.perPackage ? quantity : scaleSeaQuantity(quantity,1 / iataCount(model,packing));
}

function storeIataPackageAmount(model,packing,value,unit) {
  if (model.bulk || model.empty || !["L","kg"].includes(unit)) return value;
  const key = unit === "L" ? "litres" : "net";
  const unitKey = packing === model ? "unit" : "roadUnit";
  const amount = packing.perPackage ? value : scaleSeaQuantity(value,iataCount(model,packing));
  if (value && !packing.perPackage && !positive(iataCount(model,packing))) return value;
  if (!value && packing[unitKey] !== unit) {
    packing.seaValues[key] = "";
    return "";
  }
  if (packing[unitKey] !== unit && packing.amount) {
    const previousKey = packing[unitKey] === "L" ? "litres" : "net";
    if (!Object.hasOwn(packing.seaValues,previousKey)) packing.seaValues[previousKey] = packing.amount;
  }
  packing[unitKey] = unit;
  packing.amount = amount;
  packing.seaValues[key] = amount;
  return "";
}


function iataDetails(line) {
  const record = iataRecord(line);
  const option = (record?.options || []).find(([type]) => type === line.option);
  return {record,option,number:record?.number,name:record ? iataName(record) : "",
    hazard:record?.hazard,group:record?.group,instruction:option?.[1]};
}

// ADR supplies the selectable description. IATA only supplies the declaration data.
function iataNameKey(name) {
  return searchFold(name).replace(/n\.\s*o\.\s*s\./g,"nos").replace(/\s+/g," ").trim();
}

// Printed tables may hyphenate or split chemical names across lines.
function compactIataName(name) {
  return iataNameKey(name).replace(/,\s+|[\s\p{Dash_Punctuation}]/gu,"");
}

function matchesIataClassification(entry,row,model) {
  if (entry.number !== "UN " + row.un || (entry.group || "") !== (row.c["4"] || "")) return false;
  if (row.un === "3507" && row.cl === "6.1" && entry.hazard === "6.1 (7, 8)") return true;
  const hazard = labels(row,model).replace(/\s/g,"");
  return hazard && entry.hazard.replace(/\s/g,"") === hazard;
}

function adrIataMatches(row,index,model) {
  const name = row.names[index];
  if (row.cl === "7") {
    const matches = currentIataEntries().filter(entry => entry.number === "UN " + row.un && entry.hazard.startsWith("7"));
    if (matches.length === 1 && row.names.length === 1 && name &&
        (matches[0].radioactive || matches[0].note)) return matches;
  }
  if (!name) return [];
  if (row.seaOnly) return iataReferenceOptions()
    .filter(item => item.sea?.row.id === row.id && item.sea.index === index).map(item => item.record);
  const compatible = currentIataEntries().filter(entry => matchesIataClassification(entry,row,model));
  // Do not match the long DGR qualifier as part of the proper shipping name.
  // ADR also uses parenthetical synonyms (e.g. ETHANOL (ETHYL ALCOHOL)).
  const english = iataNameKey(row.un === "0014" ? name[1].replace(/^cartridge for tools,/i,"Cartridges for tools,") : name[1]);
  const exact = compatible.filter(entry => iataNameKey(iataName(entry)) === english);
  if (exact.length > 1) {
    // A duplicated name may carry a different ADR synonym in its qualifier.
    return exact.filter(entry => !row.names.some(([da,en]) => da !== name[0] &&
      compactIataName(entry.qualifier) === compactIataName(en)));
  }
  if (exact.length) return exact;
  const aliases = row.names.filter(([da]) => da === name[0]).flatMap(([,en]) =>
    [compactIataName(en),compactIataName(en.replace(/\s+\([^()]+\)(?=,|$)/,""))]);
  const related = compatible.filter(entry => aliases.includes(compactIataName(iataName(entry))));
  if (related.length) return related;
  if (row.un === "1950") return compatible.filter(entry => /^aerosols\b/i.test(entry.name));
  // Do not substitute another PSN based on UN number, hazards and PG alone.
  return [];
}

function iataCondition(entry) {
  const qualifier = entry.qualifier || "";
  const group = qualifier.match(/packing group (III|II|I)\b/i)?.[1];
  if (entry.number === "UN 1950") {
    if (/engine starting fluid/i.test(entry.name)) return "Startvæske til motorer";
    if (/heat test/i.test(qualifier)) return "Beskadiges ved varmeprøvning";
    if (/other than tear gas/i.test(qualifier)) return "Uden tåregas" + (group ? " · PG " + group : "");
    if (/tear gas/i.test(entry.name)) return "Tåregas";
    if (group) return "Indhold i PG " + group;
    if (/^Aerosols, (non-)?flammable$/i.test(entry.name)) return "Øvrige aerosoler";
  }
  return entry.qualifierDa || entry.nameDa || "";
}

function iataConditions(entries) {
  if (entries.length < 2) return [];
  const labels = entries.map(iataCondition);
  if (labels.some(label => !label) || new Set(labels).size !== labels.length) return [];
  return entries.map((entry,i) => new Option(labels[i],entry.id));
}

// Some ADR references (e.g. hay and dry ice) have no selectable road row.
// Preserve those and genuinely air-only IDs without mixing English results into ADR.
function iataReferenceOptions() {
  const result = [];
  for (const record of currentIataEntries()) {
    const road = referenceByNumber.get(record.number);
    if (!road && !["UN 2941","ID 8000"].includes(record.number)) continue;
    const sea = seaOptions.find(({row,index}) => "UN " + row.un === record.number &&
      (row.names.length === 1 || iataNameKey(row.names[index][1]) === iataNameKey(iataName(record))));
    const danish = sea?.row.names[sea.index][0] || road?.da || record.nameDa ||
      (record.number === "ID 8000" ? "FORBRUGERVARER" : "");
    if (!danish) continue;
    const label = record.number + " " + danish;
    const text = searchFold([label,road?.en,record.name].join(" "));
    const previous = result.find(item => item.label === label);
    if (previous) previous.text += " " + text;
    else result.push({record,label,text,sea});
  }
  const numbers = new Set(result.map(item => item.record.number));
  return result.concat(roadReferences.filter(({row}) => !numbers.has("UN " + row.un)).map(item =>
    ({...item,note:"Ingen IATA-post i det tilsluttede opslag for den valgte DGR-udgave."})));
}

function selectIataGoods(model,row,index,product) {
  const line = model.air;
  const number = "UN " + row.un;
  const classification = row.id + ":" + index;
  const entries = adrIataMatches(row,index,model);
  const match = entries.length === 1 ? entries[0] : entries.find(entry =>
    line.classification === classification && entry.id === line.entry);
  applyIataRecord(model,match);
  Object.assign(line,{number,classification,label:product ? productLabel(product.name,row.un) : optionText(row,index),
    source:product && products.length ? "products" : "catalog",search:""});
  if (product && !model.pack) model.pack = product.packaging;
}

function restoreIataSelection(card,model) {
  const line = model.air;
  if (line.search || !currentIataEntries().length) return false;
  let row = byId.get(model.id);
  const previous = iataRecord(line);
  // Old drafts could store only an English IATA ID, with no ADR selection.
  if (!row?.names.length && previous) {
    if (iataReferenceOptions().some(item => item.record === previous)) return false;
    const matches = options.filter(item => "UN " + item.row.un === previous.number &&
      adrIataMatches(item.row,item.index,model).includes(previous));
    if (matches.length !== 1) {
      applyIataRecord(model,undefined);
      line.label = "";
      return true;
    }
    row = matches[0].row;
    model.id = card.dataset.selectedId = row.id;
    model.name = matches[0].index;
    line.classification = row.id + ":" + model.name;
  }
  if (!row?.names[model.name]) return false;
  const existing = JSON.stringify(line);
  let cleared = false;
  selectIataGoods(model,row,model.name,model.productName ?
    {name:model.productName,packaging:model.pack} : undefined);
  // A legacy 'See 965/968' selection did not identify a section.
  if (iataRecord(line)?.options.some(([type]) => type === "cao-ia")) {
    for (const packing of [line,...model.packages]) {
      if (packing.option === "cao") {
        packing.option = "";
        cleared = true;
      }
    }
  }
  return cleared || existing !== JSON.stringify(line);
}

function chooseIataReference(card,model,{record,label,sea}) {
  if (sea) applyRoadSelection(card,model,sea.row,sea.index);
  else {
    if (model.air.entry !== record.id) {
      model.techDa = model.techEn = "";
      card.querySelector('[data-field="techDa"]').value = "";
      card.querySelector('[data-field="techEn"]').value = "";
    }
    Object.assign(model,{id:"",name:0,productId:"",productName:"",source:"catalog",search:record.number});
    card.dataset.selectedId = card.dataset.productId = "";
  }
  applyIataRecord(model,record);
  Object.assign(model.air,{classification:sea ? model.id + ":" + model.name : "",label,source:"catalog",search:""});
  refreshIataSelection(card,model);
}

function refreshIataSelection(card,model) {
  for (const input of card.querySelectorAll("[data-air]")) input.value = model.air[input.dataset.air];
  card.querySelector(".suggestions").hidden = true;
  paintSelection(card,model,true);
  paintIataLine(card,model);
  paintPackageControls(card,model);
  paintPackaging(card,model);
  save();
}

function paintIataLookup(card,model,restoreInput = false) {
  const line = model.air;
  const row = byId.get(model.id);
  const record = iataRecord(line,row);
  const number = airNumber(line.number);
  const reference = !row?.names.length && record && iataReferenceOptions().find(item => item.record?.id === record.id);
  const label = row?.names[model.name] ? model.productName ?
    productLabel(model.productName,row.un) : optionText(row,model.name) :
    reference?.label || number;
  const source = line.source || model.source;
  card.querySelector(".goods-source").value = source;
  card.querySelector(".search-label").textContent = source === "products" ? "Produktnavn" : "UN-nummer eller godsbetegnelse";
  const search = card.querySelector(".search");
  search.placeholder = source === "products" ? "Søg på produktnavn" : "Fx 1088 eller aerosoler";
  if (restoreInput) search.value = line.search || label;
  const selection = card.querySelector(".selection-heading");
  selection.hidden = !record || Boolean(line.search);
  selection.querySelector(".selection").textContent = record ?
    [record.number + " " + iataName(record).toUpperCase(),record.hazard,record.group].filter(Boolean).join(" · ") : "";
  card.querySelector(".goods-info-toggle").hidden = true;
  card.querySelector(".goods-info").hidden = true;
}

function ensureIataOverpacks() {
  while (draft.iataOverpacks.length < draft.rows.length) {
    draft.iataOverpacks.push({id:transportId(),mark:"",radInfo:""});
  }
}

function availableOverpacks(model) {
  const assigned = new Set();
  const usedByOthers = new Set();
  for (const row of draft.rows) {
    if (row.together) continue;
    for (const id of [row.air.overpack,...row.packages.map(line => line.overpack)]) {
      if (!id) continue;
      assigned.add(id);
      if (row !== model) usedByOthers.add(id);
    }
  }
  const options = draft.iataOverpacks.filter(pack => assigned.has(pack.id));
  if (model && usedByOthers.size === assigned.size && options.length < draft.rows.length) {
    const next = draft.iataOverpacks.find(pack => !assigned.has(pack.id));
    if (next) options.push(next);
  }
  return options.map((overpack,index) => ({overpack,index}));
}

function overpackLabel(overpack,index) {
  if (draft.rows.length === 1) return "Overpack";
  const label = "Overpack #" + (index + 1);
  return overpack.mark.trim() ? label + " · " + overpack.mark.trim() : label;
}

function radioactiveInstruction(line) {
  const values = [line.category];
  if (line.category !== "I-WHITE") values.push("TI " + line.ti, line.dimensions);
  if (line.radFissile.trim()) values.push(line.radFissile.trim());
  return values.join("\n");
}

function showRadioactiveFields(scope, record, line) {
  const box = scope.querySelector(".rad-fields");
  box.hidden = !record?.radioactive;
  for (const field of box.querySelectorAll(".rad-yellow")) field.hidden = !["II-YELLOW","III-YELLOW"].includes(line.category);
}

function paintIataLine(card,model) {
  const line = model.air;
  const row = byId.get(model.id);
  const entries = row?.names[model.name] ? adrIataMatches(row,model.name,model) : [];
  const record = iataRecord(line,row);
  showRadioactiveFields(card,record,line);
  const option = iataDetails(line).option;
  const options = record?.options || [];
  const standard = options.find(([type]) => type === "pax") || options.find(([type]) => cargoInstruction(type)) || options[0];
  const mixed = model.together || draft.rows[draft.rows.indexOf(model)+1]?.together;
  const limitUnit = option ? option[3] : standard?.[3];
  const unit = mixed && limitUnit === "kg G" ? "kg" : limitUnit;
  const unitInput = card.querySelector('[data-air="unit"]');
  if (unit && line.unit !== unit) {
    if (line.unit) line.quantity = "";
    line.unit = unit;
  }
  if (!line.unit && ["kg","L"].includes(model.unit) && record) line.unit = model.unit;
  unitInput.value = record ? line.unit : "";
  card.querySelector('[data-air="quantity"]').value = iataPackageAmount(model,model,line.quantity,line.unit);
  unitInput.disabled = Boolean(unit) || !record;
  if (record?.radioactive) {
    unitInput.value = "";
    unitInput.disabled = true;
  }
  const amountInput = card.querySelector('[data-air="quantity"]');
  amountInput.disabled = Boolean(record?.radioactive);
  if (amountInput.disabled) amountInput.value = "";
  const picker = card.querySelector(".iata-entry");
  const conditions = iataConditions(entries);
  picker.replaceChildren(new Option("Vælg præcisering",""),...conditions);
  picker.value = record?.id || "";
  picker.closest("label").hidden = !conditions.length || Boolean(line.search);
  if (mode === "iata") paintIataLookup(card,model);
  const note = card.querySelector(".iata-catalog-note");
  note.hidden = Boolean(line.search) || (!record?.note && !record?.specialProvisions && (!line.number || Boolean(record) || Boolean(conditions.length)));
  note.textContent = record?.note || (record?.specialProvisions && "Særlige bestemmelser: " + record.specialProvisions) ||
    "Der er ingen entydig IATA-post for " + airNumber(line.number) + " med den valgte klassificering i denne DGR-udgave.";
  const change = changes68(airNumber(line.number),record);
  if (change && !line.search) {
    note.textContent = change + (note.hidden ? "" : " " + note.textContent);
    note.hidden = false;
  }
  const pi = card.querySelector(".iata-pi");
  pi.replaceChildren(new Option(record && !record.options.length ? (record.allForbidden ? "Forbudt for passager- og fragtfly" : "Ingen pakkeinstruktion angivet") : "Vælg pakkeinstruktion",""),
    ...(record?.options || []).map(([type,instruction,limit,unit,limitText]) =>
      new Option([iataInstructionLabel(type,instruction),iataOptionNames[type],
        limitText || (limit ? limit + " " + unit + " pr. kolli" : "")].filter(Boolean).join(" · "),type)));
  if (record?.radioactive) pi.replaceChildren(new Option("IATA DGR 10.3",""));
  if (record?.note && !record.radioactive && !record.options.length && !record.allForbidden) {
    pi.replaceChildren(new Option(record.number === "UN 3373" ? "650" : "Se stofoplysninger",""));
  }
  pi.value = record && !record.options.length ? "" : line.option;
  pi.disabled = Boolean(line.search) || !record?.options.length;
  card.querySelector(".iata-technical").hidden = !needsIataTechnical(record);
  card.querySelector(".iata-net-total").hidden = !line.overpack || line.unit !== "kg G";
  const assignment = card.querySelector(".iata-assignment");
  assignment.replaceChildren(new Option("Ikke i overpack",""),...availableOverpacks(model).map(({overpack,index}) =>
    new Option(overpackLabel(overpack,index),overpack.id)));
  assignment.value = packageOwner(draft.rows.indexOf(model)).air.overpack;
  card.querySelector(".iata-overpack-split").hidden = model.packages.every(packing => packing.overpack === line.overpack);
}

function readIataOverpacks(source) {
  if (!Array.isArray(source)) return [];
  const unique = new Map();
  for (const entry of source.slice(0,30)) {
    if (/^[a-f0-9]{32}$/.test(entry?.id) && typeof entry.mark === "string") {
      unique.set(entry.id,{id:entry.id,mark:entry.mark.slice(0,40),radInfo:typeof entry.radInfo === "string" ? entry.radInfo.slice(0,240) : ""});
    }
  }
  return [...unique.values()];
}

function paintIataControls() {
  const area = document.querySelector("#iata-overpacks");
  area.replaceChildren();
  const used = new Set(draft.rows.filter(model => !model.together).flatMap(model =>
    [model.air.overpack,...model.packages.map(line => line.overpack)].filter(Boolean)));
  const naming = document.querySelector("#iata-overpack-names");
  const radIds = new Set(documentLines().filter(model => iataRecord(model.air)?.radioactive && model.air.overpack)
    .map(model => model.air.overpack));
  naming.hidden = used.size < 2 && !radIds.size;
  if (naming.hidden) return;
  for (const {overpack,index} of availableOverpacks().filter(({overpack}) => used.has(overpack.id))) {
    const label = document.createElement("label");
    label.textContent = "Navn for Overpack #" + (index + 1);
    const input = document.createElement("input");
    input.value = overpack.mark;
    input.maxLength = 40;
    input.placeholder = "Fx A1";
    input.addEventListener("input", () => {
      overpack.mark = input.value;
      for (const card of rowArea.children) {
        const option = [...card.querySelector(".iata-assignment").options].find(item => item.value === overpack.id);
        if (option) option.textContent = overpackLabel(overpack,index);
      }
      save();
    });
    label.append(input);
    if (used.size > 1) area.append(label);
    if (radIds.has(overpack.id)) {
      const field = document.createElement("label");
      field.textContent = "Overpack #" + (index + 1) + " – kategori samt TI, dimensioner og CSI, hvor relevant (engelsk)";
      const info = document.createElement("input");
      info.maxLength = 240;
      info.value = overpack.radInfo || "";
      info.addEventListener("input", () => { overpack.radInfo = info.value; save(); });
      field.append(info);
      area.append(field);
    }
  }
}

function selectCargoAircraft() {
  if (airCargo()) return;
  draft.iataAircraft = "cao";
  document.querySelector("#iataAircraft").value = "cao";
  status("Flytypen er sat til Cargo Aircraft Only.");
}

function bindIata() {
  const editions = new Set([Number(today.slice(0,4)) - 1960,Number(today.slice(0,4)) - 1959,
    Number(today.slice(0,4)) - 1958,68,...Object.keys(boot.iataCatalogs).map(Number),Number(draft.iataEdition)]);
  for (const edition of [...editions].filter(value => value > 0).sort((a,b) => a - b)) {
    const available = boot.iataCatalogs[edition]?.entries.length;
    document.getElementById("iataEdition").add(new Option(edition + " (" + (edition + 1959) + ")" +
      (available ? "" : " · mangler katalog"),edition));
  }
  const repaint = event => {
    for (const card of rowArea.children) {
      const model = cards.get(card);
      if (event.target.id === "iataEdition") {
        // Even when two editions share a record id the instructions and limits can differ.
        for (const packing of [model.air,...model.packages]) Object.assign(packing,{option:"",authorization:""});
        restoreIataSelection(card,model);
        paintIataLookup(card,model,true);
      }
      paintIataLine(card,model);
    }
    paintPackageCards();
    save();
  };
  for (const key of ["iataEdition","iataAircraft"]) {
    document.getElementById(key).addEventListener("change", repaint);
  }
  rowArea.addEventListener("input", event => {
    const key = event.target.dataset.air;
    if (!key) return;
    const card = event.target.closest(".goods-card");
    const model = cards.get(card);
    if (key === "quantity") {
      model.air.quantity = storeIataPackageAmount(model,model,event.target.value,model.air.unit);
      card.querySelector('[data-field="amount"]').value = model.amount;
      paintRoadUnit(card.querySelector('[data-field="unit"]'),model.unit,model.perPackage);
      if (!model.air.quantity) model.amountFromNet = false;
    } else {
      model.air[key] = event.target.value;
    }
    if (model.nemFactor && key === "quantity") applyProductWeights(card,model);
    else if (model.nemFactor) paintNem(card,model);
    if (key === "category") showRadioactiveFields(card,iataRecord(model.air),model.air);
    if (key === "unit") {
      model.air.quantity = "";
      paintIataLine(card,model);
    }
    save();
  });
  rowArea.addEventListener("change", event => {
    const {target} = event;
    if (!target.matches(".iata-assignment,.iata-entry,.iata-pi")) return;
    const card = target.closest(".goods-card");
    const model = cards.get(card);
    const line = model.air;
    if (target.matches(".iata-assignment")) {
      const existing = availableOverpacks().map(item => item.overpack);
      if (target.value && !existing.some(pack => pack.id === target.value)) {
        draft.iataOverpacks = [...existing,...draft.iataOverpacks.filter(pack => !existing.includes(pack))];
      }
      line.overpack = target.value;
      for (const packing of model.packages) packing.overpack = target.value;
      paintMode();
      save();
      return;
    }
    if (target.matches(".iata-entry")) {
      const record = adrIataMatches(byId.get(model.id),model.name,model).find(entry => entry.id === target.value);
      applyIataRecord(model,record);
      refreshIataSelection(card,model);
      if (record) card.querySelector(".iata-pi").focus();
      return;
    }
    if (target.matches(".iata-pi")) {
      line.option = target.value;
      if (cargoInstruction(line.option)) selectCargoAircraft();
    }
    paintIataLine(card,model);
    save();
  });
}

// Keep exact fractions until the final upward rounding to a tenth.
function decimalFraction(value) {
  const [base,exp] = String(Number(value)).split("e");
  const places = (base.split(".")[1]?.length || 0) - Number(exp || 0);
  return [BigInt(base.replace(".","")) * 10n ** BigInt(Math.max(-places,0)),10n ** BigInt(Math.max(places,0))];
}

function iataMixedStatus(lines) {
  const items = lines.map(({air}) => ({...iataDetails(air),unit:air.unit,quantity:air.quantity}));
  if (items.some(item => item.record?.radioactive))
    return {error:"Sammenpakning med radioaktivt gods kræver særskilt kontrol og understøttes ikke."};
  // Read the selected catalogue option, never infer an unlimited allowance from missing data.
  const options = items.map(item => item.option);
  if (options.some(option => !option)) return {error:"Vælg pakkeinstruktion for alle stoffer i kolliet."};
  const lq = options[0][0] === "lq";
  if (options.some(([type]) => (type === "lq") !== lq || cargoInstruction(type) !== cargoInstruction(options[0][0])))
    return {error:"Vælg samme type mængdegrænse for hele kolliet (LQ, passagerfly eller fragtfly)."};
  let grossLimit = lq ? 30 : Infinity;
  let numerator = 0n, denominator = 1n;
  const identities = new Set();
  for (const [i,item] of items.entries()) {
    const {number,group,unit,quantity,hazard} = item;
    const option = options[i];
    if (!positive(quantity) || !["kg","L"].includes(unit))
      return {error:"Angiv nettomængden pr. kolli i kg eller L for hvert stof."};
    if (number === "UN 1845" || /^no limit$/i.test(option[4] || "")) continue;
    if (option[3] === "kg G") {
      if (!positive(option[2])) return {error:"Der mangler en bruttovægtgrænse."};
      grossLimit = Math.min(grossLimit,Number(option[2]));
      continue;
    }
    const limit = option[5]?.[unit] ?? (option[3] === unit ? option[2] : null);
    if (!positive(limit)) return {error:"Der mangler en entydig mængdegrænse for " + number + "."};
    if (lq && (/^9/.test(hazard) || (/^2/.test(hazard) && !["UN 2037","UN 3478","UN 3479"].includes(number)))) continue;
    identities.add(JSON.stringify([number,group,unit,limit,liquidClassification(lines[i])]));
    const [a,b] = decimalFraction(quantity), [c,d] = decimalFraction(limit);
    numerator = numerator * b * c + denominator * a * d;
    denominator *= b * c;
  }
  const needsGross = Number.isFinite(grossLimit);
  const gross = lines[0].mixedGross;
  const same = identities.size === 1 && items.every(item => item.number === items[0].number);
  const q = numerator && !same ? (Number((10n*numerator + denominator - 1n)/denominator)/10).toFixed(1) : "";
  if (numerator > denominator) return {needsGross,error:same ? "Samlet nettomængde overstiger kolligrænsen." :
    "Q = " + q + " overstiger 1,0. Reducér mængderne eller fordel godset på flere kolli."};
  const net = items.reduce((sum,item) => sum + (item.unit === "kg" ? Number(item.quantity) : 0),0);
  if (needsGross && (!positive(gross) || Number(gross) > grossLimit || Number(gross) < Number(weightText(net))))
    return {needsGross,error:"Angiv kolliets bruttovægt, mindst nettovægten og højst " + grossLimit + " kg."};
  return {needsGross,q,message:q ? "Q = " + q + " pr. kolli" : "Q-værdi er ikke påkrævet for dette kolli."};
}

function iataGroups() {
  const lines = documentLines();
  const groups = draft.iataOverpacks.map(overpack => ({
    ...overpack,lines:lines.filter(model => model.air.overpack === overpack.id)
  })).filter(group => group.lines.length);
  const loose = lines.filter(model => !model.air.overpack);
  return {groups,loose};
}

function validateIata(report) {
  if (!currentIataEntries().length)
    return report("DGR " + draft.iataEdition + " · Der mangler et katalog for den valgte udgave.","#iataEdition");
  if (!draft.issuerName.trim()) report("Angiv underskriverens navn under udsteder.","#issuerName");
  if (!["pax","cao"].includes(draft.iataAircraft)) report("Vælg flytype.","#iataAircraft");
  if (!/^\d{2,3}$/.test(draft.iataEdition)) report("Vælg en IATA DGR-udgave.","#iataEdition");
  const {groups} = iataGroups();
  if (groups.length > 1) {
    const marks = groups.map(group => group.mark.trim().toUpperCase());
    if (marks.some(mark => !mark) || new Set(marks).size !== marks.length) {
      report("Angiv en unik mærkning for hver overpack. Brug samme mærkning som på selve overpacken.","#iata-overpacks input");
    }
  }
  for (const group of groups) {
    if (group.lines.some(model => iataRecord(model.air)?.radioactive) && !group.radInfo?.trim())
      report("Angiv overpackens kategori og relevante klasse 7-oplysninger under Overpacks.","#iata-overpacks input");
  }
  const radioactive = new Set();
  for (const {id,air:line,pack,count,nem,techEn,lineLabel,goodsIndex} of documentLines()) {
    const prefix = lineLabel + " · ";
    const {hazard,record,option} = iataDetails(line);
    const row = byId.get(id);
    const model = draft.rows[goodsIndex];
    if (line.search || !record || !(row?.names[model.name] ?
        adrIataMatches(row,model.name,model).includes(record) :
        iataReferenceOptions().some(item => item.record === record))) {
      report(prefix + "Vælg en dansk godsbetegnelse med en entydig IATA-post, og udfyld eventuel præcisering.",".iata-entry,.search");
      continue;
    }
    if (record.blocked) {
      report(prefix + record.note,".iata-catalog-note");
      continue;
    }
    const primary = airClass({hazard});
    radioactive.add(primary === "7");
    if (record.number === "UN 3507" && (line.unit !== "kg" || Number(line.quantity) >= 0.1)) report(prefix + "UN 3507 kræver mindre end 0,1 kg pr. kolli.","[data-air=quantity],[data-package=amount]");
    if (needsIataTechnical(record) && !techEn.trim()) report(prefix + "Angiv den påkrævede tekniske betegnelse.","[data-field=techEn]");
    validatePackageIdentity(count,pack,prefix,report);
    if (record.radioactive) {
      if (!["I-WHITE","II-YELLOW","III-YELLOW"].includes(line.category) || !line.radContent.trim() || !line.radActivity.trim())
        report(prefix + "Angiv kollikategori, radionuklid, form og aktivitet under IATA-oplysninger.",".rad-package,.rad-fields");
      if (line.category !== "I-WHITE" && (!/^\d+(?:\.\d+)?$/.test(line.ti) || !line.dimensions.trim()))
        report(prefix + "Angiv transportindeks og kolliets dimensioner med enhed.","[data-air=ti],[data-package=ti],[data-air=dimensions],[data-package=dimensions]");
      if (/, fissile(?:,|$)/i.test(record.name) && !line.radFissile.trim()) report(prefix + "Angiv Criticality Safety Index (CSI).","[data-rad=radFissile],[data-air=radFissile],[data-package=radFissile]");
      continue;
    }
    if (!option) {
      report(prefix + (record.note || (record.options.length ? "Vælg den relevante pakkeinstruktion." :
        "Der er ingen tilladt pakkeinstruktion i den valgte tabelpost.")),".iata-pi,[data-package=option]");
    }
    if (cargoInstruction(option?.[0]) && !airCargo()) report(prefix + "Den valgte pakkeinstruktion kræver Cargo Aircraft Only.",".iata-pi,[data-package=option]");
    if (/^1(?:\.|$)/.test(primary) && (!positive(nem) || (line.unit.startsWith("kg") && Number(nem) > Number(line.quantity) * Number(count)))) {
      report(prefix + "Angiv positiv NEM pr. kolli, højst kolliets mængde i kg.","[data-field=nem],[data-package=nem]");
    }
    const customQuantity = primary === "7" && line.notes.trim();
    if (!customQuantity && (!positive(line.quantity) || !["kg","L","kg G"].includes(line.unit))) {
      report(prefix + "Indtast mængde pr. kolli og enhed.","[data-air=quantity],[data-package=amount]");
    }
    const mixedGross = option?.[3] === "kg G" && (model.together || draft.rows[goodsIndex+1]?.together);
    if (!mixedGross && option?.[3] && (option[3] !== line.unit || (option[2] && Number(line.quantity) > option[2]))) {
      report(prefix + "Mængden pr. kolli skal være højst " + option[2] + " " + option[3] + ".","[data-air=quantity],[data-package=amount]");
    }
    const alternativeLimits = option?.[5];
    if (alternativeLimits && (!(line.unit in alternativeLimits) || Number(line.quantity) > alternativeLimits[line.unit])) {
      report(prefix + "Mængdegrænsen pr. kolli er " + option[4] + ".","[data-air=quantity],[data-package=amount]");
    }
    if (groups.length > 1 && line.overpack && line.unit === "kg G" &&
        (!positive(line.net) || Number(line.net) > Number(line.quantity))) {
      report(prefix + "Indtast nettomængden pr. kolli til overpackens total.","[data-air=net],[data-package=airNet]");
    }
  }
  if (radioactive.size > 1) report("Brug særskilte IATA-erklæringer for radioaktivt og øvrigt gods.",".goods-card");
}

function iataTotals(lines) {
  const totals = new Map();
  for (const {air:line,count} of lines) {
    const unit = line.unit === "kg G" ? "kg" : line.unit;
    const amount = Number(line.unit === "kg G" ? line.net : line.quantity) * Number(count);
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
  // Only strip a leading code from the packaging catalogue. Keep other prefixes in free text.
  const codes = new Set(Object.keys(packNames).filter(key => /^\d/.test(key)).map(key => key.split(" ")[0]));
  const packagingName = (pack,count) => {
    const name = packageText({pack,count},true);
    const prefix = name.match(/^(\S+)\s+/);
    return prefix && codes.has(prefix[1]) ? name.slice(prefix[0].length) : name;
  };
  const cells = ({air:line,pack,count,nem,techEn,goodsIndex},keep,mixed = false) => {
    const data = iataDetails(line);
    const packaging = packagingName(pack,count);
    const quantity = data.record?.radioactive ? " × " + line.radActivity.trim() : line.quantity ? (mixed ? "" : " × ") + airAmount(line.quantity) + " " + line.unit : "";
    const fields = [data.number,data.name + (data.record?.radioactive && line.radDescription.trim() ? " (" + line.radDescription.trim() + ")" : "") + (needsIataTechnical(data.record) && techEn.trim() ? " (" + techEn.trim() + ")" : ""),
      data.hazard,data.group];
    const identification = fields.map(value => '<td class="lines"><span class="iata-identification">' + h(value) + '</span></td>').join("");
    const content = data.record?.radioactive ? h(line.radContent.trim()) + "<br>" : "";
    const packing = '<td class="lines">' + content + (mixed ? h(quantity) : h(Number(count)) + '<span class="iata-packaging"> ' + h(packaging) +
      '</span>' + h(quantity)) + (/^1(?:\.|$)/.test(data.hazard) && positive(nem) ? " (" + h(airAmount(Number(nem) / Number(count))) + " kg NEM)" : "") + (line.notes.trim() ? "\n" + h(line.notes.trim()) : "") + '</td>';
    return '<tr data-iata-goods="' + h(data.record?.radioactive ? goodsIndex + ":" + line.radDescription.trim() : goodsIndex) + '" data-iata-pack="' + h(packagingName(pack,1)) + '"' +
      (keep ? ' data-keep-next=""' : '') + '>' + identification + packing +
      [data.record?.radioactive ? radioactiveInstruction(line) : data.instruction,line.authorization].map(value => '<td class="lines">' + h(value) + '</td>').join("") + '</tr>';
  };
  const renderPackages = (lines,overpack) => packageGroups(lines).map(group => {
    const last = overpack && group.at(-1) === lines.at(-1);
    if (group.length === 1) return cells(group[0],last);
    const {pack,count,mixedGross} = group[0];
    const {q,needsGross} = iataMixedStatus(group);
    const summary = ["All packed in one " + packagingName(pack,1) + (Number(count)>1 ? " × " + count : ""),
      q && "Q = " + q,needsGross && airAmount(mixedGross) + " kg G"].filter(Boolean).join("\n");
    return group.map(line => cells(line,true,true)).join("") +
      '<tr' + (last ? ' data-keep-next' : '') + '><td></td><td></td><td></td><td></td><td class="lines">' +
      h(summary) + '</td><td></td><td></td></tr>';
  }).join("");
  const overpacks = groups.map(group => {
    const isRadioactive = group.lines.some(model => iataRecord(model.air)?.radioactive);
    const totals = groups.length > 1 && !isRadioactive ? iataTotals(group.lines) : [];
    const label = ["Overpack Used" + (group.mark.trim() ? " · " + group.mark.trim() : ""),
      totals.length ? "Total net quantity per overpack: " + totals.join("; ") : ""].filter(Boolean).join("\n");
    return renderPackages(group.lines,true) +
      '<tr class="iata-overpack-marker"><td></td><td></td><td></td><td></td><td class="lines">' + h(label) + '</td><td class="lines">' + h(isRadioactive ? group.radInfo : "") + '</td><td></td></tr>';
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
    '</tr></thead><tbody>' + overpacks + renderPackages(loose,false) +
    '</tbody></table><div class="iata-blank">' + columnSizes.map(width => '<span style="width:' + width + '%"></span>').join("") +
    '</div></div>';
  const choice = (label,selected) => selected ? '<strong>' + label + '</strong>' : '<del>' + label + '</del>';
  const radio = documentLines().every(model => airClass(iataDetails(model.air)) === "7");
  const content = `<div class="pdf-paper pdf-iata">
    <div class="pdf-top"><h1>SHIPPER’S DECLARATION FOR DANGEROUS GOODS</h1></div>
    <div class="pdf-form">
      <div class="iata-quad">
        <div><b>Shipper</b><div class="lines">${h(draft.sender)}</div></div>
        <div><b>Air Waybill No.</b> ${h(draft.iataWaybill)}<p class="pdf-page-number"></p>
          <div>Shipper’s Reference No. ${h(draft.reference)}</div></div>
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
      <div class="iata-handling">Additional Handling Information<div class="lines">${h([draft.emergencyPhone && "24-hour number / emergency contact: " + draft.emergencyPhone,
        draft.iataCarriageClause && adrCarriageStatement,pointsEnglish(),draft.iataHandling].filter(Boolean).join("\n"))}</div></div>
      <div class="iata-declaration">
        <div>I hereby declare that the contents of this consignment are fully and accurately described above by the proper shipping name, and are classified, packaged, marked and labelled/placarded, and are in all respects in proper condition for transport according to applicable international and national governmental regulations. I declare that all of the applicable air transport requirements have been met.</div>
        <div><div>Name of Signatory</div><b class="iata-signatory-value">${h(draft.issuerName)}</b><div>Date</div><b class="iata-signatory-value">${h(draft.date)}</b>
          <div class="pdf-signature">Signature <i>(See warning above)</i>${signature}</div>
        </div>
      </div>
    </div></div>`;
  const pages = document.createElement("div");
  pages.innerHTML = content;
  return pages;
}
