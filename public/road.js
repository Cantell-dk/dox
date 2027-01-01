"use strict";

const boot = JSON.parse(document.querySelector("#bootstrap").textContent);
const catalog = JSON.parse(document.querySelector("#catalog").textContent);
const imdgById = new Map(
  JSON.parse(document.querySelector("#imdg-defaults").textContent).flatMap(([ems,flags,ids]) =>
    ids.split(" ").map(id => [id, {ems,marine:Boolean(flags & 1),tank:Boolean(flags & 2),bulk:Boolean(flags & 4)}]))
);
const seaSegregation = imdgSegregationIndex(boot.segregation);
const byId = new Map(catalog.map(row => [row.id, row]));
const seaRows = imdgSupplementRows(catalog, boot.imdg);
const seaById = new Map(seaRows.map(row => [row.id, row]));
for (const row of seaRows) {
  const data = boot.imdg[row.un];
  if (data.ems) imdgById.set(row.id, {ems:data.ems, tank:Boolean(data.tank)});
}
function documentRow(id) {
  return (mode === "multimodal" && seaById.get(id)) || byId.get(id);
}
const pyrotechnicNames = new Map([
  ["Signalblus", "Signal flares"],
  ["Signalpatroner", "Signal cartridges"],
  ["Raketter, linebærende", "Line-throwing rockets"],
  ["Nødsignaler", "Distress signals"],
  ["Røgsignaler", "Smoke signals"]
]);
const pyrotechnicOptions = document.querySelector("#row-template").content.querySelector(".pyrotechnic-name");
for (const name of pyrotechnicNames.keys()) pyrotechnicOptions.add(new Option(name,name));
const sggMenu = document.querySelector("#row-template").content.querySelector('[data-field="segregationGroup"]');
for (const [code,name] of sggNames) sggMenu.add(new Option(code + " · " + name,code));
const packNames = boot.packaging;
const products = boot.products;
const rowArea = document.querySelector("#rows");
const addressDialog = document.querySelector("#address-modal");
const searchFold = value => String(value ?? "").normalize("NFD").replace(/\p{Diacritic}/gu,"").toLowerCase();
function syncPyrotechnicName(model) {
  const name = [...pyrotechnicNames.keys()].find(value => searchFold(value) === searchFold(model.techDa.trim()));
  if (!name) return;
  model.techDa = name;
  model.techEn = pyrotechnicNames.get(name);
}
const inflectPackaging = (text, plural) => text.replace(/\(([^()]+)\)$/, (_, ending) => plural ? ending : "");
const packageKeys = new Map(Object.keys(packNames).flatMap(key =>
  [key,inflectPackaging(key,false),inflectPackaging(key,true)].map(value => [searchFold(value),key])));
function packageText(model, english = false) {
  const value = model.pack.trim();
  const key = packageKeys.get(searchFold(value));
  return key ? inflectPackaging(english ? packNames[key] : key, Number(model.count) > 1) : value;
}
function paintPackaging(card, model) {
  const input = card.querySelector('[data-field="pack"]');
  const count = model.count;
  input.setAttribute("list", Number(count) > 1 ? "packaging-many" : "packaging-single");
  input.value = input.disabled ? "" : packageText({pack:model.pack,count});
}
function setPackagingDisabled(card, model, disabled) {
  const count = card.querySelector('[data-field="count"]');
  count.disabled = disabled;
  count.value = disabled ? "" : model.count;
  card.querySelector('[data-field="pack"]').disabled = disabled;
  paintPackaging(card,model);
}
const escapeHtml = value => String(value ?? "").replace(/[&<>"']/g, c =>
  ({"&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;"}[c]));
const todayInCopenhagen = () => new Intl.DateTimeFormat("sv-SE", {timeZone:"Europe/Copenhagen"}).format(new Date());
const today = todayInCopenhagen();
const multimodalFields = ["documentNumber","forwarder","emergencyPhone","vessel","loadingPort","dischargePort",
  "destination","container","seal","containerType","tare","totalGross","issuerPlace","issuerRole","carriageClause"];
const common = ["sender","recipient","issuer","issuerName","date","reference","additional",...multimodalFields,...iataFields];
const requestedMode = new URLSearchParams(location.search).get("mode");
let mode = ["rid","multimodal","iata"].includes(requestedMode) ? requestedMode : "adr";
const maxLines = 30;
const seaFields = ["litres","net","gross"];
const expandedBoxes = new WeakSet();
const innerLine = () => ({count:"",type:"",custom:"",amount:"",unit:"mL"});
const packageLine = () => ({count:"",pack:"",amount:"",roadUnit:"kg",seaValues:{},perPackage:true,airAmount:"",unit:"",nem:"",nemPerPackage:false,net:"",gross:"",volume:"",marks:"",
  innerPackages:[],...radFields(),option:"",overpack:"",airNet:"",authorization:"",notes:""});
const defaultRow = () => ({id:"", name:0, pack:"", count:"", amount:"", unit:"kg", nem:"",nemPerPackage:false, techDa:"", techEn:"", firework:"",
  hayCondition:"", hazards:"", residue:"", emptyTransport:"", bulk:false, waste:false, env:false, empty:false, lq:false, together:false, mixedGross:"", search:"", source:boot.police && products.length ? "products" : "catalog", productName:"", productId:"", productNote:"", battery376:false, batteryCategory:"", marks:"",gross:"",net:"",volume:"",flashpoint:"",flashEdited:false,density:"",densityEdited:false,segregationGroup:"",
  standardNet:"", standardGross:"", standardNem:"", nemFactor:"", nemManual:false, amountFromNet:false,perPackage:false,seaLiquid:false,seaValues:{},innerPackages:[],packages:[],air:iataLine()});
const transportId = () => Array.from(crypto.getRandomValues(new Uint8Array(16)),
  byte => byte.toString(16).padStart(2,"0")).join("");
const initialDoc = () => ({transportId:transportId(),iataTransportId:transportId(),ridTransportId:transportId(),iataOverpacks:[],sender:"", recipient:"", issuer:"", issuerName:"", date:todayInCopenhagen(), reference:"",
  additional:"", logo:"", signature:"",
  iataAircraft:"pax", iataWaybill:"", iataDeparture:"", iataDestination:"",
  iataEdition:defaultIataEdition(), iataHandling:"", iataCarriageClause:false,
  ...Object.fromEntries(multimodalFields.map(key => [key, key === "carriageClause" ? false : ""])), rows:[defaultRow()]});
const userDefaults = boot.defaults || {};
const newDocument = () => ({...initialDoc(),...userDefaults,iataEdition:defaultIataEdition()});
const load = (key, fallback) => {
  try {return JSON.parse(boot.draft[key]) ?? fallback;}
  catch {return fallback;}
};
const savedDraft = load("roadDocument",{});
let draft = boot.draft.roadDocument ? sanitizeDraft(savedDraft) : newDocument();
if (boot.historyId && !/^[a-f0-9]{32}$/.test(savedDraft.transportId)) draft.transportId = boot.historyId;
let storedDocument = boot.draft.roadDocument;
const addresses = {sender:load("afsenderAddresses",[]),recipient:load("modtagerAddresses",[])};
const message = document.querySelector("#editor-message");
let cards = new WeakMap();

function post(type, data) {
  parent.postMessage({type:"cantell:" + type,...data},"*");
}
function save() {
  paintIataEditionStatus();
  paintLiquids();
  paintSegregation();
  paintMixedPackages();
  const serialized = JSON.stringify(draft);
  if (serialized === storedDocument) return;
  storedDocument = serialized;
  post("draft",{changes:[["roadDocument",serialized]]});
}
function status(text, error = false) {
  message.textContent = text;
  message.dataset.error = String(error);
  message.hidden = !text;
  post("editor-status",{text,error});
}
function imageData(value) {
  return typeof value === "string" && /^data:image\/(?:png|jpeg|webp);base64,[A-Za-z0-9+/=]+$/.test(value);
}
function docName(extension) {
  const sender = draft.sender.trim().split("\n")[0].trim();
  const recipient = draft.recipient.trim().split("\n")[0].trim();
  if (!sender && !recipient) return null;
  return [...[sender,recipient].filter(Boolean).map(s => s.slice(0,55)),draft.date || today, {adr:"ADR",rid:"RID",multimodal:"Multimodal",iata:"IATA"}[mode]]
    .join(" - ").replace(/[<>:"/\\|?*\u0000-\u001f]/g,"_") + "." + extension;
}
function labels(row, model) {
  if (row.cl === "1") {
    const subsidiary = (row.c["5"] || "").split(/\s*\+\s*/).filter(value => value && !["1","1.4","1.5","1.6"].includes(value));
    return row.c["3b"] + (subsidiary.length ? " (" + subsidiary.join(", ") + ")" : "");
  }
  const values = (row.c["5"] || "").split(/\s*\+\s*/);
  if (values[0].startsWith("Se ")) return model.hazards.trim();
  const main = values.shift();
  const standard = main === "9A" ? "9" : (main === "7X" ? "7" : (/^\d/.test(main) ? main : row.cl));
  return standard + (values.length ? " (" + values.join(", ") + ")" : "");
}
function hasClassThree(row, model) {
  return Boolean(row && /(?:^|[ (])3(?=$|[, )])/.test(labels(row,model)));
}
function liquidData(model) {
  if (model.waste || model.productId || model.productName) return {};
  const data = boot.liquids[model.id + ":" + model.name];
  return data && data.name === documentRow(model.id)?.names[model.name]?.[1] ? data : {};
}
function density(model) {
  if (!allowsSeaLitres(model)) return null;
  if (!model.densityEdited && !model.density) return liquidData(model).kgL ?? null;
  const raw = model.density.trim().replace(",",".");
  if (!/^(?:\d+(?:\.\d+)?|\.\d+)$/.test(raw)) return null;
  const value = Number(raw);
  // Reject kg/m³ accidentally entered as kg/L.
  return value > 0 && value <= 25 ? value : null;
}
function converted(model,amount,target) {
  const rho = density(model);
  return rho ? weightText(target === "L" ? Number(amount) / rho : Number(amount) * rho) : "";
}
function needsFlashpoint(row,model) {
  return hasClassThree(row,model) && liquidClassification(model) !== false;
}
function flashValue(model) {
  if (model.flashEdited || model.flashpoint) return model.flashpoint.trim().replace(",",".").replace("−","-");
  const data = liquidData(model);
  return data.cc == null ? "" : (data.below ? "<" : "") + data.cc;
}
function paintFlashpoint(card,row,model) {
  const field = card.querySelector(".flashpoint");
  field.hidden = !needsFlashpoint(row,model);
  const input = field.querySelector("input");
  input.disabled = field.hidden;
  if (field.hidden) {
    field.closest("details").querySelector("summary").textContent = "Multimodale oplysninger for godslinjen";
    return;
  }
  const data = liquidData(model);
  if (input !== document.activeElement) input.value = flashValue(model);
  const source = data.cc == null ? "Angiv produktets flammepunkt fra sikkerhedsdatabladet." :
    "IMDG 42-24 · " + (data.below ? "under " : "") + data.cc +
    (data.max != null ? " til " + data.max : "") + " °C c.c. · Kontrollér mod sikkerhedsdatabladet.";
  field.querySelector("small").textContent = source;
  const summary = field.closest("details").querySelector("summary");
  summary.textContent = "Multimodale oplysninger for godslinjen · Flammepunkt " +
    (input.value ? input.value + " °C c.c." : "mangler");
}
function paintLiquids() {
  for (const card of rowArea.children) {
    const model = cards.get(card);
    const panel = card.querySelector(".liquid-info");
    panel.hidden = mode === "iata" || model.empty || !allowsSeaLitres(model);
    if (panel.hidden) {
      panel.open = false;
      continue;
    }
    const input = panel.querySelector("input");
    const rho = density(model);
    if (input !== document.activeElement) input.value = model.densityEdited ? model.density : (rho ?? "");
    const automatic = !model.densityEdited && !model.density && rho;
    const invalid = Boolean(model.density && !rho);
    panel.querySelector(".density-summary").textContent = rho ?
      "Densitet: " + Number(rho).toLocaleString("da-DK",{maximumSignificantDigits:15}) + " kg/L" :
      model.density ? "Ret densitet" : "Angiv densitet";
    const hints = [];
    if (invalid) hints.push("Kontrollér densiteten i kg/L.");
    else if (automatic) hints.push("Rent stof ved 20 °C · Kontrollér mod sikkerhedsdatabladet.");
    else if (rho) hints.push("Produktspecifik densitet");
    // IMDG accepts net mass, but ADR's small-load calculation for a liquid
    // requires litres. Do not silently substitute kilograms for litres.
    if (mode === "multimodal" && !rho && !model.bulk && !model.lq && model.id &&
        ["1","2","3","4"].includes(category(byId.get(model.id) || {c:{}})) &&
        [model,...model.packages].some(line => {
          const sea = seaQuantities(model,line,true);
          return positive(sea.net) && !positive(sea.litres);
        })) {
      hints.push("ADR-frimængde: Angiv nettovolumen eller densitet.");
    }
    for (const [i,line] of [model,...model.packages].entries()) {
      const unit = line === model ? line.unit : line.roadUnit;
      const target = unit === "L" ? "kg" : "L";
      const other = converted(model,line.amount,target);
      if (other && mode !== "multimodal") {
        hints.push((model.packages.length ? "Linje " + (i+1) + " · " : "") +
          "≈ " + Number(other).toLocaleString("da-DK",{maximumSignificantDigits:7}) + " " + target + (line.perPackage ? " pr. kolli" : " i alt"));
      }
    }
    panel.classList.toggle("density-warning",invalid);
    panel.querySelector(".density-hints").textContent = hints.join("  ·  ");
  }
}
const category = row => (row.c["15"] || "").match(/^[0-4](?=\s|$)/)?.[0];
const tunnel = row => row.c["15"]?.match(/\([^)]*\)/)?.[0] || "";

const special = (row, code) => row.c["6"]?.split(/\s+/).includes(String(code));
const fireworks = row => /^033[3-7]$/.test(row?.un);
function allowsLq(row) {
  return Boolean(row?.c["7a"] && row.c["7a"] !== "0");
}
function listedEnvironmental(row) {
  return Boolean(imdgById.get(row?.id)?.marine);
}
const weightText = value => value > 0 && Number.isFinite(value) ? String(Number(value.toPrecision(14))) : "";
function paintNetLocation(card, model) {
  const adrNet = card.querySelector(".adr-net");
  const shared = landMode() && Boolean(model.id && model.nemFactor);
  adrNet.hidden = !shared;
  const destination = shared ? adrNet : card.querySelector(".multimodal-line");
  const label = card.querySelector(".net-weight");
  label.hidden = !shared && !(mode === "multimodal" && model.bulk && model.unit === "L");
  label.querySelector("span").textContent = mode === "multimodal" && model.packages.length ?
    "Nettovægt i alt (kg)" : "Nettovægt (kg)";
  label.querySelector("input").disabled = label.hidden;
  if (label.parentElement !== destination) {
    if (shared) adrNet.append(label);
    else destination.querySelector(".flashpoint").before(label);
  }
}
function nemForBasis(packing,perPackage) {
  if (!packing.nem || packing.nemPerPackage === perPackage) return packing.nem;
  const count = Number(packing.count);
  return count > 0 ? weightText(Number(packing.nem) * (perPackage ? 1 / count : count)) : "";
}

function productNem(model,packing,perPackage) {
  const primary = model === packing;
  if (!model.nemFactor || !model.id || (primary ? model.nemManual : packing.nem)) {
    return nemForBasis(packing,perPackage);
  }
  const count = Number(packing.count);
  const roadUnit = primary ? model.unit : packing.roadUnit;
  let per = packing.perPackage && !model.bulk && !model.together;
  let net = roadUnit === "kg" ? packing.amount : "";
  if (mode === "multimodal" && !model.bulk && Object.hasOwn(packing.seaValues,"net")) {
    net = packing.seaValues.net;
  } else if (mode === "iata") {
    const unit = primary ? model.air.unit : packing.unit;
    if (unit === "kg") {
      const amount = iataPackageAmount(model,packing,primary ? model.air.quantity : packing.airAmount,unit);
      if (amount) { net = amount; per = true; }
    } else if (unit === "kg G" && (primary ? model.air.net : packing.airNet)) {
      net = primary ? model.air.net : packing.airNet;
      per = true;
    }
  }
  if (!net && packing.net && roadUnit !== "kg") { net = packing.net; per = false; }
  if (!net && model.standardNet && (primary ? model.amountFromNet : !packing.amount)) {
    net = model.standardNet;
    per = true;
  }
  if (per !== perPackage && !positive(count)) return "";
  const quantity = Number(net) * Number(model.nemFactor);
  return weightText(per === perPackage ? quantity : perPackage ? quantity / count : quantity * count);
}

const nemLabel = perPackage => perPackage ? "NEM (kg pr. kolli)" : "NEM (kg i alt)";
function paintNem(card,model) {
  const basis = mode === "iata" || (model.perPackage && !model.bulk && !model.together);
  const mixed = mode !== "iata" && model.packages.some(line => line.perPackage !== basis);
  card.classList.toggle("mixed-nem",mixed);
  card.querySelector(".package-nem-heading").textContent = mixed ? "NEM (kg)" : nemLabel(basis);
  card.querySelector(".nem .package-field-label").textContent = nemLabel(basis);
  card.querySelector('[data-field="nem"]').value = productNem(model,model,basis);
}

function applyProductWeights(card, model) {
  const count = Number(model.count);
  const hasCount = Number.isSafeInteger(count) && count > 0;
  const totals = {};
  if (model.standardNet) totals.net = hasCount ? weightText(Number(model.standardNet) * count) : "";
  if (model.nemFactor && !model.amountFromNet && model.unit === "kg") {
    const per = model.perPackage && !model.bulk && !model.together;
    totals.net = per ? (hasCount ? weightText(Number(model.amount) * count) : "") : model.amount;
  }
  if (model.standardGross) totals.gross = hasCount ? weightText(Number(model.standardGross) * count) : "";
  if (model.standardNem) totals.nem = hasCount ? weightText(Number(model.standardNem) * count) : "";
  if ("nem" in totals) model.nemPerPackage = false;
  if (model.amountFromNet) {
    const net = totals.net ?? model.net;
    totals.amount = model.perPackage ? weightText(Number(net) / count) : net;
  }
  for (const [field,value] of Object.entries(totals)) {
    model[field] = value;
    card.querySelector(`[data-field="${field}"]`).value = value;
  }
  paintNem(card,model);
}
function transportOptions(row) {
  if (mode === "multimodal" || row.seaOnly) return imdgById.get(row.id) || {};
  const instruction = row.c["10"] || "";
  return {tank:Boolean(row.c["12"]) || /\bT(?:\d+|[A-Z])\b/.test(instruction),
    bulk:Boolean(row.c["17"]) || /\bBK[123]\b/.test(instruction)};
}
function qualification(row, name) {
  const remainder = row.da.startsWith(name) ? row.da.slice(name.length).replace(/^[, ]+/, "").trim() : "";
  return remainder && !/^eller\s/i.test(remainder) ? remainder : "";
}
const productLabel = (name, un) => name + " · UN " + un;
function optionText(row, nameIndex) {
  const name = row.names[nameIndex][0];
  const classInfo = row.cl === "1" ? row.c["3b"] : (row.c["5"] || row.cl).replace(/\s*\+\s*/g, " + ");
  const classification = ["1950","2037"].includes(row.un) ? row.c["3b"] : "";
  return ["UN " + row.un + " " + name, qualification(row,name), classInfo,
    row.c["4"],classification].filter(Boolean).join(" · ");
}
function rowOptions(row) {
  const unique = new Map();
  row.names.forEach(([da,en],index) => {
    const label = optionText(row,index);
    const text = searchFold(["UN " + row.un,row.da,row.en,da,en,row.c["3b"],row.c["4"]].filter(Boolean).join(" "));
    const existing = unique.get(label);
    if (existing) existing.text += " " + text;
    else unique.set(label,{row,index,label,text});
  });
  return [...unique.values()];
}
const options = catalog.flatMap(rowOptions);
const seaOptions = seaRows.flatMap(rowOptions);
function referenceOption(row) {
  return {row, reference:true, label:"UN " + row.un + " " + row.da,
    text:searchFold(["UN " + row.un,row.da,row.en].join(" "))};
}
const roadReferences = catalog.filter(row => !row.names.length).map(referenceOption);
const referenceByNumber = new Map(roadReferences.map(({row}) => ["UN " + row.un,row]));
const seaReferences = seaRows.filter(row => !row.names.length).map(referenceOption);
const repetitions = new Map();
for (const option of options) repetitions.set(option.label,(repetitions.get(option.label) || 0)+1);
for (const option of options) {
  if (repetitions.get(option.label) > 1) {
    const row = option.row;
    const variant = row.c["6"]?.match(/\b640[A-Z]\b/)?.[0] || row.c["15"] || row.c["8"];
    if (variant) option.label += " · " + variant;
  }
}
function landMode() { return mode === "adr" || mode === "rid"; }
function ridTank(row,model) {
  const {tank,bulk} = transportOptions(row);
  return model.bulk && tank && (!bulk || model.emptyTransport === "tank");
}
function paintTransport(card, model, row) {
  const {tank,bulk} = row ? transportOptions(row) : {};
  const input = card.querySelector('[data-field="bulk"]');
  const label = input.closest("label");
  input.disabled = !tank && !bulk;
  label.hidden = input.disabled;
  label.querySelector("span").textContent = tank && bulk ? "Tank eller bulk" : (tank ? "Tanktransport" : "Bulktransport");
  input.checked = model.bulk && !input.disabled;
  const carriage = card.querySelector('[data-field="emptyTransport"]');
  carriage.closest("label").firstChild.textContent = mode === "rid" ? "Transportform" : "Transportform for tom, urenset transport";
  carriage.options[1].textContent = mode === "rid" ? "Tank" : "Tankvogn";
  carriage.closest("label").hidden = !((mode === "rid" || mode === "adr" && model.empty) && input.checked && tank && bulk);
  setPackagingDisabled(card,model,input.checked);
  const lq = card.querySelector('[data-field="lq"]');
  lq.disabled = !allowsLq(row) || model.bulk;
  lq.closest("label").hidden = lq.disabled;
  lq.checked = model.lq && !lq.disabled;
}

function needsSgg(row,model) {
  return mode === "multimodal" && mayAssignSgg(row,model.name,seaSegregation.get(row?.un));
}
function paintSgg(card,row,model) {
  const panel = card.querySelector(".sgg-control");
  const input = panel.querySelector("select");
  panel.hidden = input.disabled = !needsSgg(row,model);
  const groups = chosenSgg(model.segregationGroup);
  input.value = groups[0] || normalizedSgg(model.segregationGroup);
  const more = panel.querySelector(".sgg-more");
  more.hidden = panel.hidden || !groups.length;
  if (more.hidden) more.open = false;
  else if (groups.length > 1) more.open = true;
  const extra = panel.querySelector(".sgg-extra");
  extra.replaceChildren();
  if (more.hidden) return;
  // Additional groups are optional; the main select remains a compact single
  // choice for the common case. An empty additional select removes that group.
  for (let index = 1; index <= groups.length && index < sggNames.size; index++) {
    const label = document.createElement("label");
    label.textContent = "Yderligere gruppe";
    const select = document.createElement("select");
    select.dataset.sggExtra = String(index);
    select.add(new Option(index < groups.length ? "Fjern denne gruppe" : "Tilføj en gruppe (valgfri)",""));
    for (const [code,name] of sggNames) if (!groups.includes(code) || groups[index] === code) {
      select.add(new Option(code + " · " + name,code));
    }
    select.value = groups[index] || "";
    label.append(select);
    extra.append(label);
  }
}
function selectedSgg(row,model) {
  return needsSgg(row,model) ? chosenSgg(model.segregationGroup) : [];
}
function paintSelection(card, model, restoreInput) {
  paintSgg(card,documentRow(model.id),model);
  const hay = card.querySelector(".hay-condition");
  hay.hidden = mode !== "multimodal" || documentRow(model.id)?.un !== "1327";
  hay.querySelector('option[value="exempt"]').disabled = model.name !== 0;
  let sheets = card.querySelector(".product-sheets");
  if (!sheets) {
    sheets = document.createElement("button");
    sheets.type = "button";
    sheets.className = "product-sheets";
    sheets.textContent = "Vis sikkerhedsdatablade";
    sheets.onclick = () => post("sheets",{product:card.dataset.productId});
    card.querySelector(".transport-rule").before(sheets);
  }
  sheets.hidden = !products.some(p=>p.id===model.productId && p.hasSds);
  const rule = card.querySelector(".transport-rule");
  const active = documentRow(model.id);
  const road = byId.get(model.id);
  rule.textContent = mode === "multimodal" && active?.seaOnly ? active.note :
    landMode() && road && !road.names.length ? road.note :
    landMode() && seaById.has(model.id) && !road ? "Posten findes ikke i ADR 2027." : "";
  rule.hidden = !rule.textContent;
  if (mode === "iata") return paintIataLookup(card,model,restoreInput);
  card.querySelector(".goods-info-toggle").hidden = false;
  const row = documentRow(model.id);
  const valid = row?.names[model.name];
  const selection = card.querySelector(".selection");
  const info = card.querySelector(".goods-info");
  const toggle = card.querySelector(".goods-info-toggle");
  const search = card.querySelector(".search");
  const ownProduct = model.source === "products";
  card.querySelector(".goods-source").value = model.source;
  card.querySelector(".search-label").textContent = ownProduct ? "Produktnavn" : "UN-nummer eller godsbetegnelse";
  search.placeholder = ownProduct ? "Søg på produktnavn" : "Fx 1203 eller benzin";
  if (restoreInput) search.value = valid ? model.productName || "UN " + row.un + " " + valid[0] :
    model.search || (model.id && (row || seaById.get(model.id)) ? "UN " + (row || seaById.get(model.id)).un : "");
  selection.parentElement.hidden = !valid;
  info.hidden = true;
  toggle.setAttribute("aria-expanded","false");
  const technical = card.querySelector(".technical");
  const is274 = valid && special(row,274);
  const is318 = valid && special(row,318);
  technical.hidden = !is274 && !is318;
  technical.querySelector(".technical-english").hidden = domesticAdr();
  for (const label of technical.querySelectorAll(".term-label")) {
    label.textContent = is274 ? "Teknisk betegnelse" : "Smitstof (SP 318)";
  }
  const usePyrotechnicNames = Boolean(valid && row.un === "0478");
  technical.querySelector(".copy-technical").hidden = usePyrotechnicNames || mode === "multimodal" || mode === "rid";
  const picker = technical.querySelector(".pyrotechnic-name");
  const danish = technical.querySelector('[data-field="techDa"]');
  const english = technical.querySelector('[data-field="techEn"]');
  picker.closest("label").hidden = picker.disabled = !usePyrotechnicNames;
  danish.closest("label").hidden = danish.disabled = usePyrotechnicNames || mode === "multimodal" || mode === "rid";
  english.readOnly = usePyrotechnicNames;
  if (usePyrotechnicNames) {
    picker.value = pyrotechnicNames.has(model.techDa) ? model.techDa : "";
    english.value = pyrotechnicNames.get(picker.value) || "";
  }
  card.querySelector(".fireworks").hidden = !valid || !fireworks(row);
  card.querySelector(".battery-condition").hidden = !valid || !model.battery376;
  paintTransport(card,model,valid ? row : null);
  paintFlashpoint(card,valid ? row : null,model);
  card.querySelector(".variable").hidden = !valid || !row.c["5"]?.startsWith("Se ");
  const nem = card.querySelector(".nem");
  nem.hidden = !valid || row.cl !== "1";
  nem.querySelector("input").disabled = nem.hidden;
  card.querySelector(".residues").hidden = !valid || row.un !== "3509";
  const env = card.querySelector('[data-field="env"]');
  env.disabled = !valid || listedEnvironmental(row);
  env.checked = model.env || listedEnvironmental(row);
  paintNetLocation(card,model);
  if (!valid) return;
  selection.textContent = model.productName ? productLabel(model.productName,row.un) :
    optionText(row,model.name) + (tunnel(row) ? " · " + tunnel(row) : "");
  const details = [
    ["Særlige bestemmelser",adrFieldText("6", row.c["6"]) || "Ingen angivet"],
    ["Emballeringsforskrifter",adrFieldText("8", row.c["8"]) || "Ingen angivet"],
    ["Særlige emballeringsbestemmelser",adrFieldText("9a", row.c["9a"])],
    ["Sammenpakning",adrFieldText("9b", row.c["9b"])]
  ];
  info.innerHTML = details.filter(([,value]) => value).map(([label,value]) =>
    `<div><dt>${label}</dt><dd>${escapeHtml(value)}</dd></div>`).join("") +
    [model.productNote,row.seaOnly ? "" : adrNoteText(row.note)].filter(Boolean).map(note =>
      `<div class="goods-info-note"><dt>Bemærkning</dt><dd>${escapeHtml(note)}</dd></div>`).join("");
}
const lineCount = () => draft.rows.reduce((count,model) => count + 1 + model.packages.length,0);


function scaleSeaQuantity(value,factor) {
  const result = Number(value) * factor;
  return value && Number.isFinite(result) ? String(Number(result.toPrecision(14))) : "";
}

const liquidCodes = {
  "4.2": /^(?:S[13]|ST[13]|SC[13])$/,
  "4.3": /^(?:W1|WF1|WT1|WC1|WFC)$/,
  "5.1": /^(?:O1|OT1|OC1)$/,
  "6.1": /^(?:T[146]|TFC|TF[12]|TC[13]|TO1|TW1|TFW)$/,
  "8": /^(?:C[13579]|CT1|CF1|CO1|CW1|CS1|COT|CFT)$/,
  "9": /^M[269]$/
};
const nonLiquidCodes = {
  "4.1": /^(?:F[134]|D|DT|FT[12]|FC[12]|FO)$/,
  "4.2": /^(?:S[246]|ST[24]|SC[24]|SO|SW2)$/,
  "4.3": /^(?:W[23]|WF2|WT2|WC2|WS|WO)$/,
  "5.1": /^(?:O[23]|OT2|OC2|OS|OW|OF)$/,
  "6.1": /^(?:T[2579]|T10|TF[34]|TC[245]|TO2|TW2|TS)$/,
  "8": /^(?:C[2468]|C1[01]|CT[23]|CF2|CO2|CW2|CS2)$/,
  "9": /^(?:M[134578]|M10)$/
};

function liquidClassification(model) {
  const row = documentRow(model.id);
  if (!row) return false;
  const code = (byId.get(model.id) || row).c["3b"] || "";
  if (row.cl === "1" || row.cl === "2" || (row.cl === "3" && code === "F3")) return false;
  if (row.cl === "3" || (row.cl === "4.1" && code === "F2") || liquidCodes[row.cl]?.test(code)) return true;
  if (nonLiquidCodes[row.cl]?.test(code)) return false;
  const name = row.names[model.name]?.[1] || "";
  const liquid = /\b(?:LIQUID|MOLTEN|SOLUTION)\b/i.test(name);
  const solid = /\bSOLID\b/i.test(name);
  return liquid === solid ? null : liquid;
}

function allowsAdrLitres(model) {
  const row = documentRow(model.id);
  if (!row) return true;
  // Preserve the existing unit choices for gases and articles without a known solid state.
  const code = row.c["3b"] || "";
  const otherArticle = (row.cl === "3" && code === "F3") || (row.cl === "8" && code === "CT3") ||
    (row.cl === "9" && ["M5","M8"].includes(code));
  return row.cl === "2" || otherArticle || liquidClassification(model) !== false;
}

function allowsSeaLitres(model) {
  return liquidClassification(model) ?? model.seaLiquid;
}

function seaQuantities(model,packing,total = false) {
  const unit = packing === model ? model.unit : packing.roadUnit;
  const per = packing.perPackage && !model.bulk && !model.together;
  const count = Number(packing.count);
  const legacyNet = packing !== model || model.packages.length || unit === "L" ? packing.net : "";
  const fromTotal = value => per && !total ? scaleSeaQuantity(value,1 / count) : value;
  const fromBasis = value => per && total ? scaleSeaQuantity(value,count) : value;
  const defaults = {
    litres:unit === "L" ? fromBasis(packing.amount) : "",
    net:legacyNet ? fromTotal(legacyNet) : unit === "kg" ? fromBasis(packing.amount) : "",
    gross:fromTotal(packing.gross)
  };
  const values = Object.fromEntries(seaFields.map(key => [key,
    !model.bulk && Object.hasOwn(packing.seaValues,key) ? fromBasis(packing.seaValues[key]) : defaults[key]]));
  if (!allowsSeaLitres(model)) values.litres = "";
  else if (density(model)) {
    // A previously cleared quantity is not an authoritative measurement.
    // Derive it from the other positive quantity and a verified density,
    // even if an empty override is present in the saved draft.
    if (!values.litres && positive(values.net)) {
      values.litres = converted(model,values.net,"L");
      values.litresDerived = Boolean(values.litres);
    }
    if (!values.net && positive(values.litres)) {
      values.net = converted(model,values.litres,"kg");
      values.netDerived = Boolean(values.net);
    }
  }
  return values;
}

function readSeaValues(source) {
  return Object.fromEntries(seaFields.filter(key => typeof source?.[key] === "string")
    .map(key => [key,source[key].slice(0,40)]));
}

function clearIataQuantityOverride(model,packing,unit) {
  if (packing === model && model.air.unit === unit) model.air.quantity = "";
  else if (packing !== model && packing.unit === unit) packing.airAmount = "";
}

function switchRoadUnit(model,packing,unitKey,unit,litresAllowed = true) {
  const key = unit === "L" ? "litres" : "net";
  if (packing[unitKey] !== unit) {
    if (Object.hasOwn(packing.seaValues,key)) packing.amount = packing.seaValues[key];
    else if (allowsSeaLitres(model)) packing.amount = converted(model,packing.amount,unit);
    else if (!litresAllowed && packing[unitKey] === "L") packing.amount = "";
  }
  packing[unitKey] = unit;
}

function syncSeaAmount(packing,unit) {
  const key = unit === "L" ? "litres" : "net";
  if (Object.hasOwn(packing.seaValues,key)) packing.seaValues[key] = packing.amount;
}

function paintSeaQuantities(grid,model,packing,editing) {
  const controls = grid.querySelectorAll("[data-sea]");
  const values = seaQuantities(model,packing);
  for (const control of controls) {
    if (control === editing) continue;
    const key = control.dataset.sea;
    if (key === "litres") control.disabled = !allowsSeaLitres(model);
    control.value = key === "basis" ? (packing.perPackage ? "per" : "total") : values[key];
  }
  const basis = grid.querySelector('[data-sea="basis"]');
  basis.disabled = model.together || (!positive(packing.count) &&
    seaFields.some(key => Boolean(seaQuantities(model,packing,true)[key])));
}

function bindSeaQuantities(grid,card,model,packing) {
  const template = document.querySelector("#sea-quantity-template");
  const unit = grid.querySelector(".road-quantity select").closest("label");
  unit.after(template.content.cloneNode(true));
  grid.addEventListener("input",event => {
    const key = event.target.dataset.sea;
    if (!key) return;
    if (key === "basis") {
      setAmountBasis(packing,event.target.value === "per");
    } else {
      packing.seaValues[key] = event.target.value;
      const unitKey = packing === model ? "unit" : "roadUnit";
      const enteredUnit = key === "litres" ? "L" : "kg";
      if (key !== "gross") clearIataQuantityOverride(model,packing,enteredUnit);
      if (key !== "gross" && (packing[unitKey] === enteredUnit || (!packing.amount && event.target.value))) {
        packing[unitKey] = enteredUnit;
        packing.amount = event.target.value;
        if (packing === model) model.amountFromNet = false;
      }
    }
    const selector = packing === model ? "field" : "package";
    grid.querySelector(`[data-${selector}="amount"]`).value = packing.amount;
    paintRoadUnit(grid.querySelector(`[data-${selector}="unit"]`),
      packing === model ? model.unit : packing.roadUnit,packing.perPackage,model.together);
    paintNem(card,model);
    if (packing !== model) {
      grid.querySelector('[data-package="nem"]').value = productNem(model,packing,packing.perPackage);
      grid.querySelector(".package-nem .package-field-label").textContent = nemLabel(packing.perPackage);
    } else if (model.nemFactor) {
      applyProductWeights(card,model);
    }
    paintSeaQuantities(grid,model,packing,event.target);
    save();
  });
  // Keep the active input editable, then show its derived value on blur.
  // This also restores calculated quantities after clearing an override.
  grid.addEventListener("focusout",event => {
    if (mode === "multimodal" && ["litres","net"].includes(event.target.dataset.sea))
      paintSeaQuantities(grid,model,packing);
  });
}

function hasPackingInput(packing, air) {
  const values = [packing.count,packing.pack,packing.amount,packing.net,packing.gross,packing.nem,
    packing.volume,packing.marks,...Object.values(packing.seaValues),
    air.quantity,air.airAmount,air.airNet,air.notes,air.authorization,air.radContent,air.radActivity,
    air.category,air.ti,air.dimensions,air.radDescription,air.radCert,air.radExclusive,air.radA2,air.radAdr,air.radRid,air.radImdg,air.radFissile];
  return values.some(value => String(value ?? "").trim()) ||
    packing.innerPackages.some(item => item.count || item.type || item.amount || item.custom);
}

function packageOwner(index) {
  while (index > 0 && draft.rows[index].together) index--;
  return draft.rows[index];
}

function packageGroups(lines) {
  const groups = [];
  for (const line of lines) {
    if (line.together && groups.at(-1)?.at(-1).goodsIndex === line.goodsIndex - 1) groups.at(-1).push(line);
    else groups.push([line]);
  }
  return groups;
}

function mixedStatus(lines) {
  if (lines.some(line => line.bulk || line.empty || line.packages.length))
    return {error:"Sammenpakning kræver stykgods med én emballagelinje pr. godslinje."};
  if (mode === "iata") return iataMixedStatus(lines);
  if (mode !== "multimodal") return {};
  const gross = lines[0].sea.gross;
  if (!positive(lines[0].mixedGross) || !positive(gross)) return {error:"Angiv bruttovægt for det samlede kolli."};
  const net = lines.reduce((sum,line) => sum + Number(line.sea.net),0);
  if (Number(gross) < Number(weightText(net))) return {error:"Bruttovægten er mindre end den samlede nettovægt."};
  return {message:"Samlet bruttovægt for sammenpakningen " + gross + " kg."};
}

function paintMixedPackages() {
  const statuses = new Map();
  if (draft.rows.some(row => row.together)) {
    for (const lines of packageGroups(documentLines())) {
      if (lines.length > 1) statuses.set(lines[0].goodsIndex,mixedStatus(lines));
    }
  }
  for (const [index,card] of [...rowArea.children].entries()) {
    const status = statuses.get(index);
    const model = draft.rows[index];
    const label = card.querySelector(".mixed-gross");
    label.hidden = !(status && (mode === "multimodal" || status.needsGross));
    const note = card.querySelector(".mixed-status");
    note.textContent = model.together ? "Fælles kolli med godslinje " + (draft.rows.indexOf(packageOwner(index))+1) + "." :
      status?.error || status?.message || "";
    note.hidden = !note.textContent;
    if (mode === "iata" && model.together) {
      const owner = packageOwner(index);
      card.querySelector(".iata-assignment").value = owner.air.overpack;
      const input = card.querySelector('[data-air="quantity"]');
      if (document.activeElement !== input) input.value = iataPackageAmount(model,model,model.air.quantity,model.air.unit);
    }
  }
}

function documentLines() {
  return draft.rows.flatMap((model,index) => {
    const label = "Godslinje " + (index + 1);
    const total = (amount,count) => weightText(Number(amount) * Number(count));
    const extras = model.packages.map((line,packageIndex) => ({line,packageIndex}))
      .filter(({line}) => hasPackingInput(line,line));
    const primary = hasPackingInput(model,model.air) || model.bulk || model.together;
    const identified = model.id || model.search || model.air.number || model.air.search || model.air.entry;
    if (!primary && !extras.length && !identified &&
        ![model.techDa,model.techEn,model.firework,model.residue,model.hazards,model.waste,model.empty,model.lq,model.env].some(Boolean)) return [];
    const first = {...model,lineLabel:label,goodsIndex:index,sea:seaQuantities(model,model,true),
      air:{...model.air,quantity:iataPackageAmount(model,model,model.air.quantity,model.air.unit)},
      nem:productNem(model,model,false),amount:model.perPackage && !model.bulk && !model.together ? total(model.amount,model.count) : model.amount};
    if (model.together) {
      first.sea.gross = "";
      const owner = packageOwner(index);
      first.count = owner.count;
      first.pack = owner.pack;
      first.air.overpack = owner.air.overpack;
    } else if (draft.rows[index+1]?.together) {
      first.sea.gross = total(model.mixedGross,model.count);
    }
    return [...(primary || !extras.length ? [first] : []),...extras.map(({line,packageIndex}) => ({
      ...model, goodsIndex:index, sea:seaQuantities(model,line,true), count:line.count, pack:line.pack, amount:line.perPackage ? total(line.amount,line.count) : line.amount,
      unit:line.roadUnit, nem:productNem(model,line,false), gross:line.gross, volume:line.volume, marks:line.marks, net:line.net, innerPackages:line.innerPackages,
      bulk:false, together:false, lineLabel:label + " · Emballagelinje " + (packageIndex + 2),
      air:{...model.air,quantity:iataPackageAmount(model,line,line.airAmount,line.unit),
        unit:line.unit,option:line.option,overpack:line.overpack,
        ...Object.fromEntries(Object.keys(radFields()).map(key => [key,line[key]])),net:line.airNet,authorization:line.authorization,notes:line.notes}
    }))];
  });
}

function paintRoadUnit(select,unit,perPackage,totalOnly = false,litresAllowed = true) {
  const units = litresAllowed ? ["kg","L"] : ["kg"];
  const options = units.flatMap(symbol => totalOnly ? [new Option(symbol,symbol)] : [
    new Option(symbol + " pr. kolli",symbol + ":per"),
    new Option(symbol + " i alt",symbol)
  ]);
  if (!units.includes(unit)) {
    const placeholder = new Option("Vælg enhed i kg","");
    placeholder.disabled = true;
    options.unshift(placeholder);
  }
  select.replaceChildren(...options);
  select.value = units.includes(unit) ? unit + (perPackage && !totalOnly ? ":per" : "") : "";
}

function setAmountBasis(packing,perPackage) {
  if (packing.perPackage === perPackage) return;
  const count = Number(packing.count);
  if (count > 0) {
    const factor = perPackage ? 1 / count : count;
    if (packing.amount) packing.amount = weightText(Number(packing.amount) * factor);
    for (const key of seaFields) {
      if (Object.hasOwn(packing.seaValues,key)) packing.seaValues[key] = scaleSeaQuantity(packing.seaValues[key],factor);
    }
  }
  const nem = nemForBasis(packing,perPackage);
  if (nem) {
    packing.nem = nem;
    packing.nemPerPackage = perPackage;
  }
  packing.perPackage = perPackage;
}

function readInnerPackages(value) {
  if (!Array.isArray(value)) return [];
  return value.slice(0,maxLines).map(source => {
    const item = innerLine();
    for (const key of Object.keys(item)) {
      if (typeof source?.[key] === "string") item[key] = source[key].slice(0,70);
    }
    if (!innerTypes.has(item.type) && item.type !== "other") item.type = "";
    if (!["mL","L","g","kg"].includes(item.unit)) item.unit = "";
    return item;
  });
}

function isMultimodalBox(packing) {
  const key = packageKeys.get(searchFold(packing.pack.trim()));
  return mode === "multimodal" && !packing.bulk && !packing.together && /(?:^| )Papkasse\(r\)$/.test(key);
}

function boxContents(packing) {
  return isMultimodalBox(packing) ? packing.innerPackages.filter(item => item.count || item.type || item.amount) : [];
}

function innerDescription(item,english = false) {
  const {count,type,amount,unit,custom} = item;
  if (!Number.isSafeInteger(Number(count)) || !positive(count) || !positive(amount) || !unit ||
      !(type === "other" ? custom.trim() : innerTypes.has(type))) return "";
  const kind = type === "other" ? custom.trim() :
    inflectPackaging(english ? innerTypes.get(type) : type.toLowerCase(),Number(count) > 1);
  const quantity = english ? String(Number(amount)) : String(Number(amount)).replace(".",",");
  return Number(count) + (english ? " " : " × ") + kind + (english ? " of " : " à ") + quantity + " " + unit;
}

function paintInnerPackages(group,packing,refresh = false) {
  const actions = group.querySelector(".package-actions");
  const existing = actions.querySelector("[data-inner-toggle]");
  if (refresh || !isMultimodalBox(packing)) {
    existing?.remove();
    group.querySelector(".inner-panel")?.remove();
    group.querySelector(".inner-summary")?.remove();
    if (!isMultimodalBox(packing)) return;
  }
  if (existing && !refresh) return;
  const fragment = document.querySelector("#inner-packages-template").content.cloneNode(true);
  const toggle = fragment.querySelector("[data-inner-toggle]");
  const panel = fragment.querySelector(".inner-panel");
  const summary = fragment.querySelector(".inner-summary");
  const list = panel.querySelector(".inner-list");
  const add = panel.querySelector("[data-add-inner]");
  panel.id = "inner-" + transportId();
  toggle.setAttribute("aria-controls",panel.id);
  actions.prepend(toggle);
  group.append(fragment);
  const items = packing.innerPackages;
  function showContents() {
    const open = expandedBoxes.has(packing);
    const contents = boxContents(packing);
    panel.hidden = !open;
    toggle.setAttribute("aria-expanded",String(open));
    summary.hidden = open || !contents.length;
    summary.textContent = "Pr. papkasse · " + contents.map(item => innerDescription(item) || "Udfyld indvendig emballage").join(" + ");
    add.disabled = items.length >= maxLines;
  }
  function appendLine(item) {
    const line = document.querySelector("#inner-line-template").content.firstElementChild.cloneNode(true);
    const type = line.querySelector('[data-inner="type"]');
    for (const name of innerTypes.keys()) type.add(new Option(inflectPackaging(name,true),name));
    type.add(new Option("Anden type","other"));
    for (const input of line.querySelectorAll("[data-inner]")) input.value = item[input.dataset.inner];
    const custom = line.querySelector(".inner-custom");
    custom.hidden = item.type !== "other";
    line.addEventListener("input",event => {
      item[event.target.dataset.inner] = event.target.value;
      custom.hidden = item.type !== "other";
      save();
    });
    line.querySelector("[data-remove-inner]").addEventListener("click",() => {
      items.splice(items.indexOf(item),1);
      line.remove();
      showContents();
      add.focus();
      save();
    });
    list.append(line);
  }
  function addLine() {
    if (items.length >= maxLines) return;
    const item = innerLine();
    items.push(item);
    appendLine(item);
    showContents();
    list.lastElementChild.querySelector("input").focus();
  }
  toggle.addEventListener("click",() => {
    if (expandedBoxes.has(packing)) expandedBoxes.delete(packing);
    else expandedBoxes.add(packing);
    showContents();
    if (!panel.hidden && !items.length) addLine();
  });
  add.addEventListener("click",addLine);
  items.forEach(appendLine);
  showContents();
}

// Earlier drafts can carry marks and volume on an extra package line.
// Keep printed values visible until the user removes them.
function showLegacyPackageData(group,line) {
  const values = [line.marks && "Kollimærker " + line.marks, line.volume && "Rumfang " + line.volume + " m³"].filter(Boolean);
  if (!values.length) return;
  const note = document.createElement("div");
  note.className = "buttons legacy-package";
  note.textContent = "Fra tidligere kladde · " + values.join(" · ");
  const clear = document.createElement("button");
  clear.type = "button";
  clear.textContent = "Fjern fra emballagelinjen";
  clear.addEventListener("click",() => {
    line.marks = line.volume = "";
    note.remove();
    save();
  });
  note.append(clear);
  group.append(note);
}

const exceptedClass7 = row => ["2908","2909","2910","2911"].includes(row.un);
const fissileClass7 = row => /(?:^|\+)\s*7E\b/.test(row.c["5"] || "");
const needsA2 = row => ["2913","3321","3322","3324","3325","3326"].includes(row.un);
const categoryDa = {"I-WHITE":"I-HVID","II-YELLOW":"II-GUL","III-YELLOW":"III-GUL"};
const activityUnits = ["Bq","kBq","MBq","GBq","TBq","PBq","EBq"];
const massUnits = ["mg","g","kg"];
const splitActivity = value => value.trim().match(/^(\d+(?:[.,]\d+)?(?:e[+-]?\d+)?)\s*(Bq|kBq|MBq|GBq|TBq|PBq|EBq|mg|g|kg)$/i);

function paintRoadRadiation(card,model,row) {
  const section = card.querySelector(".road-radiation");
  section.replaceChildren();
  section.hidden = mode === "iata" || row?.cl !== "7";
  if (section.hidden) return;
  const exempt = exceptedClass7(row);
  [model.air,...model.packages].forEach((line,index) => {
    const box = document.querySelector("#road-radiation-template").content.firstElementChild.cloneNode(true);
    box.querySelector("legend").textContent = "Klasse 7 · " + (model.bulk ? "Tank/bulk" : "Emballagelinje " + (index + 1));
    const input = key => box.querySelector('[data-rad="' + key + '"]');
    for (const node of box.querySelectorAll("[data-rad]")) {
      node.value = line[node.dataset.rad] || "";
      node.addEventListener("input", () => {
        line[node.dataset.rad] = node.value;
        if (node.dataset.rad === "category") showTi();
        save();
      });
    }
    input("radA2").closest("label").hidden = !needsA2(row);
    const showTi = () => { input("ti").closest("label").hidden = !["II-YELLOW","III-YELLOW"].includes(line.category); };
    showTi();
    const nuclide = box.querySelector("[data-rad-nuclide]");
    const form = box.querySelector("[data-rad-form]");
    // Legacy IATA drafts keep their original, potentially multi-nuclide description intact.
    const structured = [line.radNuclide,line.radForm].filter(Boolean).join(", ") === line.radContent;
    nuclide.value = structured ? line.radNuclide : line.radContent;
    form.value = structured ? line.radForm : "";
    const updateContent = () => {
      line.radNuclide = nuclide.value.trim();
      line.radForm = form.value.trim();
      line.radContent = [line.radNuclide,line.radForm].filter(Boolean).join(", ");
      save();
    };
    nuclide.oninput = form.oninput = updateContent;
    const amount = box.querySelector("[data-rad-amount]");
    const unit = box.querySelector("[data-rad-unit]");
    const units = fissileClass7(row) ? activityUnits.concat(massUnits) : activityUnits;
    for (const symbol of units) unit.add(new Option(symbol,symbol));
    unit.add(new Option("Fritekst med enhed","text"));
    const match = splitActivity(line.radActivity);
    unit.value = match && units.includes(match[2]) ? match[2] : line.radActivity ? "text" : line.radActivityUnit || "MBq";
    amount.value = unit.value === "text" ? line.radActivity : match?.[1] || "";
    const update = () => {
      line.radActivityUnit = unit.value;
      line.radActivity = [amount.value.trim(),amount.value.trim() && unit.value !== "text" ? unit.value : ""].filter(Boolean).join(" ");
      save();
    };
    amount.oninput = update;
    unit.onchange = update;
    const remarks = box.querySelector("[data-rad-remarks]");
    const key = mode === "rid" ? "radRid" : mode === "adr" ? "radAdr" : "radImdg";
    remarks.value = line[key];
    remarks.oninput = () => { line[key] = remarks.value; save(); };
    if (exempt) {
      for (const label of box.querySelectorAll("label")) label.hidden = !["radCert","radFissile","radExclusive"].some(key => label.contains(input(key))) && !label.contains(remarks);
    }
    section.append(box);
  });
}

function validateRoadRadiation(row,line,prefix,report) {
  if (exceptedClass7(row)) return;
  if (!line.radContent.trim() || !line.radActivity.trim() || !["I-WHITE","II-YELLOW","III-YELLOW"].includes(line.category))
    report(prefix + "Udfyld radionuklid og form, aktivitet samt kategori under Klasse 7.",".rad-package,.rad-fields");
  if ((line.radNuclide || line.radForm) && [line.radNuclide,line.radForm].filter(Boolean).join(", ") === line.radContent &&
      (!line.radNuclide || !line.radForm)) report(prefix + "Angiv både radionuklid og materialets form.",".rad-package,.rad-fields");
  const match = splitActivity(line.radActivity);
  const allowed = fissileClass7(row) ? activityUnits.concat(massUnits) : activityUnits;
  if (match ? !allowed.includes(match[2]) || !(Number(match[1].replace(",",".")) > 0) :
      !/(?:^|[\s;:])(?:[1-9]\d*(?:[.,]\d+)?|0[.,]\d*[1-9]\d*)\s*(?:[kMGTPEmµun]?Bq)\b/.test(line.radActivity))
    report(prefix + "Angiv positiv aktivitet med enhed, fx 50 MBq.","[data-rad-amount]");
  if (line.category !== "I-WHITE" && !/^\d+(?:[.,]\d+)?$/.test(line.ti))
    report(prefix + "Angiv transportindeks (TI) for kategori II eller III.","[data-rad=ti],[data-air=ti],[data-package=ti]");
  if (needsA2(row) && (!line.radA2.trim() || !Number.isFinite(Number(line.radA2)) || Number(line.radA2) < 0)) report(prefix + "Angiv forsendelsens samlede aktivitet som multiplum af A₂.","[data-rad=radA2]");
  if (fissileClass7(row) && !line.radFissile.trim()) report(prefix + "Udfyld CSI eller oplysninger om fissil undtagelse.","[data-rad=radFissile],[data-air=radFissile],[data-package=radFissile]");
}

function roadRadiationText(row,line,lang) {
  if (row.cl !== "7") return "";
  const en = lang === "en";
  const values = exceptedClass7(row) ? [line.radFissile] : [line.radContent, line.radActivity + (en ? " per package" : " pr. kolli"),
    en ? line.category : categoryDa[line.category], line.category !== "I-WHITE" && "TI " + line.ti, line.radFissile];
  values.push(line.radCert && (en ? "Certificate " : "Certifikat ") + line.radCert,line.radExclusive === "yes" && (en ? "EXCLUSIVE USE SHIPMENT" : "FORSENDELSE UNDER ENEANVENDELSE"),
    needsA2(row) && line.radA2 && (en ? "Total consignment activity: " : "Forsendelsens samlede aktivitet: ") + line.radA2 + " × A₂",
    mode === "rid" ? line.radRid : mode === "adr" ? line.radAdr : line.radImdg);
  return values.filter(Boolean).join(" · ");
}

function paintPackageControls(card,model) {
  const air = mode === "iata";
  const row = documentRow(model.id);
  paintRoadRadiation(card,model,row);
  const index = draft.rows.indexOf(model);
  const packedTogether = model.together || draft.rows[index + 1]?.together;
  const canAdd = (air || !model.bulk) && !packedTogether;
  setPackagingDisabled(card,model,model.together || (!air && model.bulk));
  card.querySelector(".iata-assignment").disabled = model.together;
  const litresAllowed = !landMode() || allowsAdrLitres(model);
  const liquid = liquidClassification(model);
  const liquidChoice = card.querySelector(".sea-liquid-choice");
  liquidChoice.hidden = air || liquid !== null;
  card.classList.toggle("sea-without-litres",!(liquid ?? model.seaLiquid));
  paintNetLocation(card,model);
  const add = card.querySelector("[data-add-package]");
  add.parentElement.hidden = !canAdd;
  add.disabled = lineCount() >= maxLines;
  const tank = !air && model.bulk;
  const tankAmounts = card.querySelector(".tank-amounts");
  tankAmounts.hidden = !tank;
  card.querySelector(".package-table").hidden = tank;
  card.querySelector(".tank-gross").hidden = !tank;
  const quantityLabels = ["amount","unit","nem"].map(field =>
    card.querySelector(`[data-field="${field}"]`).closest("label"));
  if (tank) tankAmounts.append(...quantityLabels);
  else card.querySelector(".road-quantity-slot").after(...quantityLabels);
  if (!tank) {
    const grid = card.querySelector(".road-amounts");
    if (!grid.querySelector("[data-sea]")) bindSeaQuantities(grid,card,model,model);
    grid.append(quantityLabels[2],grid.querySelector(".package-actions"));
    const gross = grid.querySelector('[data-sea=gross]');
    gross.disabled = Boolean(packedTogether);
    card.querySelector(".gross-heading").hidden = mode !== "multimodal" || Boolean(packedTogether);
    gross.closest("label").hidden = Boolean(packedTogether);
    if (mode === "multimodal") paintSeaQuantities(grid,model,model);
  }
  const hasNem = air ? /^1(?:\.|$)/.test(iataDetails(model.air).hazard) : row?.cl === "1";
  const nemField = quantityLabels[2];
  nemField.hidden = nemField.querySelector("input").disabled = !hasNem;
  if (air) card.querySelector(".iata-pi").closest("label").before(nemField);
  card.classList.toggle("package-has-nem",hasNem);
  card.querySelector(".package-nem-heading").hidden = !hasNem;
  paintNem(card,model);
  card.querySelector(".amount-label").textContent = tank ? "Mængde i tank/bulk" : "Mængde";
  card.querySelector(".package-quantity-heading").textContent = air ? "Mængde pr. kolli" : "Mængde";
  paintRoadUnit(card.querySelector('[data-field="unit"]'),model.unit,model.perPackage,tank || model.together,litresAllowed);
  for (const field of ["bulk","together"]) {
    const input = card.querySelector(`[data-field="${field}"]`);
    const locked = (model.packages.length > 0 ||
      (field === "together" && draft.rows[index - 1]?.packages.length > 0));
    input.disabled = (locked && !input.checked) || (field === "bulk" && input.closest("label").hidden);
  }
  const area = card.querySelector(".extra-packages");
  const iataPackingDetails = card.querySelector(".iata-packing-details");
  iataPackingDetails.replaceChildren();
  paintInnerPackages(card.querySelector(".primary-package"),model);
  area.replaceChildren();
  model.packages.forEach((line,packageIndex) => {
    const group = document.querySelector("#package-template").content.firstElementChild.cloneNode(true);
    group.setAttribute("aria-label","Emballagelinje " + (packageIndex + 2));
    group.querySelector(".package-air").hidden = !air;
    group.querySelector(".package-pi").hidden = !air;
    paintInnerPackages(group,line);
    group.querySelector(".package-nem").hidden = !hasNem;
    const field = name => group.querySelector(`[data-package="${name}"]`);
    const unit = field("unit");
    const paintLineNem = () => {
      field("nem").value = productNem(model,line,air || line.perPackage);
      group.querySelector(".package-nem .package-field-label").textContent = nemLabel(air || line.perPackage);
    };
    if (air) {
      showRadioactiveFields(group,iataRecord(model.air),line);
      const option = field("option");
      option.disabled = !iataRecord(model.air)?.options.length;
      option.replaceChildren(...Array.from(card.querySelector(".iata-pi").options, item => item.cloneNode(true)));
      unit.add(new Option("kg G","kg G"));
      const selected = iataDetails({...model.air,option:line.option}).option;
      const requiredUnit = selected?.[3];
      if (requiredUnit) {
        if (line.unit !== requiredUnit && line.unit) line.airAmount = "";
        line.unit = requiredUnit;
      }
      if (!line.unit) line.unit = line.roadUnit;
      unit.disabled = Boolean(requiredUnit);
      group.querySelector(".package-air-net").hidden = !line.overpack || line.unit !== "kg G";
    }
    for (const input of group.querySelectorAll("[data-package]")) {
      const key = input.dataset.package;
      input.value = key === "amount" && air ? iataPackageAmount(model,line,line.airAmount,line.unit) : line[key];
    }
    if (air && iataRecord(model.air)?.radioactive) {
      field("amount").value = unit.value = "";
      field("amount").disabled = unit.disabled = true;
      field("option").value = "";
    }
    if (!air) paintRoadUnit(unit,line.roadUnit,line.perPackage,false,litresAllowed);
    paintLineNem();
    const grid = group.querySelector(".package-grid");
    if (mode === "multimodal") {
      bindSeaQuantities(grid,card,model,line);
      paintSeaQuantities(grid,model,line);
      showLegacyPackageData(group,line);
    }
    const paintPack = () => {
      const pack = field("pack");
      pack.setAttribute("list",Number(line.count) > 1 ? "packaging-many" : "packaging-single");
      pack.value = packageText(line);
    };
    paintPack();
    const onInput = event => {
      const key = event.target.dataset.package;
      if (!key) return;
      const storageKey = key === "amount" && air ? "airAmount" : key === "unit" && !air ? "roadUnit" : key;
      if (storageKey === "airAmount") {
        line.airAmount = storeIataPackageAmount(model,line,event.target.value,line.unit);
      } else if (storageKey === "roadUnit") {
        const [unit,basis] = event.target.value.split(":");
        switchRoadUnit(model,line,"roadUnit",unit,litresAllowed);
        setAmountBasis(line,basis === "per");
        field("amount").value = line.amount;
        paintNem(card,model);
        paintLineNem();
      } else {
        line[storageKey] = event.target.value;
      }
      if (key === "category") showRadioactiveFields(event.target.closest(".package-air"),iataRecord(model.air),line);
      if (key === "pack") paintInnerPackages(group,line);
      if (key === "amount" && !air) {
        syncSeaAmount(line,line.roadUnit);
        clearIataQuantityOverride(model,line,line.roadUnit);
      }
      if (key === "nem") line.nemPerPackage = air || line.perPackage;
      if (key === "count") {
        if (air && line.airAmount && !line.perPackage && positive(line.count)) {
          line.airAmount = storeIataPackageAmount(model,line,line.airAmount,line.unit);
          field("amount").value = iataPackageAmount(model,line,line.airAmount,line.unit);
        }
        paintPack();
        paintLineNem();
        if (mode === "multimodal") paintSeaQuantities(grid,model,line);
      }
      if (model.nemFactor) paintLineNem();
      save();
    };
    group.addEventListener("input",onInput);
    group.addEventListener("change", event => {
      const key = event.target.dataset.package;
      if (key === "pack") paintPack();
      if (!air || !["option","unit"].includes(key)) return;
      if (key === "unit") line.airAmount = "";
      if (key === "option" && cargoInstruction(line.option)) selectCargoAircraft();
      paintPackageControls(card,model);
      fieldFocus(area,packageIndex,key);
      save();
    });
    group.querySelector("[data-remove-package]").addEventListener("click", () => {
      model.packages.splice(packageIndex,1);
      paintPackageCards();
      (area.children[packageIndex]?.querySelector("[data-package=count]") || add).focus();
      save();
    });
    if (air) {
      const details = group.querySelector(".package-air");
      const heading = document.createElement("strong");
      heading.textContent = "Emballagelinje " + (packageIndex + 2);
      heading.className = "package-details-heading";
      details.prepend(heading);
      details.addEventListener("input",onInput);
      iataPackingDetails.append(details);
    }
    area.append(group);
  });
}

function fieldFocus(area,index,key) {
  area.children[index]?.querySelector(`[data-package="${key}"]`)?.focus({preventScroll:true});
}

function paintPackageCards() {
  for (const card of rowArea.children) paintPackageControls(card,cards.get(card));
  document.querySelector("#add").disabled = lineCount() >= maxLines;
  post("actions",{canAdd:lineCount() < maxLines,canPreview:!pdfButton.disabled});
}

function paintRows() {
  rowArea.replaceChildren();
  cards = new WeakMap();
  draft.rows.forEach((model,index) => {
    const card = document.querySelector("#row-template").content.firstElementChild.cloneNode(true);
    cards.set(card,model);
    if (!products.length) {
      model.source = model.air.source = "catalog";
      const choice = card.querySelector(".goods-source");
      choice.disabled = choice.closest("label").hidden = true;
      choice.closest(".lookup").classList.add("catalog-only");
    }
    card.dataset.selectedId = model.id;
    card.dataset.productId = model.productId;
    card.querySelector("h3").textContent = "Godslinje " + (index+1);
    card.querySelector(".copy-technical").addEventListener("click", () => {
      if (!model.techDa.trim()) return;
      if (model.techEn !== model.techDa) model.segregationGroup = "";
      model.techEn = model.techDa;
      card.querySelector('[data-field="techEn"]').value = model.techEn;
      paintSgg(card,documentRow(model.id),model);
      save();
    });
    const info = card.querySelector(".goods-info");
    const toggle = card.querySelector(".goods-info-toggle");
    info.id = "goods-info-" + (index+1);
    toggle.setAttribute("aria-controls",info.id);
    toggle.addEventListener("click", () => {
      info.hidden = !info.hidden;
      toggle.setAttribute("aria-expanded",String(!info.hidden));
    });
    card.querySelector("[data-remove]").hidden = draft.rows.length === 1;
    card.querySelector('[data-field="together"]').closest("label").hidden = index === 0;
    for (const input of card.querySelectorAll("[data-field]")) {
      const value = model[input.dataset.field];
      if (input.type === "checkbox") input.checked = value;
      else input.value = value;
    }
    for (const input of card.querySelectorAll("[data-air]")) input.value = model.air[input.dataset.air];
    paintPackaging(card,model);
    rowArea.append(card);
  });
  paintMode();
}
function paintMode() {
  const air = mode === "iata";
  document.querySelector(air ? "#air-phone-slot" : "#sea-phone-slot").after(document.querySelector("#emergencyPhone").closest("label"));
  document.body.classList.toggle("is-iata",air);
  for (const field of document.querySelectorAll("[data-iata]")) field.hidden = !air;
  if (air) ensureIataOverpacks();
  const multimodal = mode === "multimodal";
  document.body.classList.toggle("is-multimodal",multimodal);
  for (const field of document.querySelectorAll("[data-multimodal]")) field.hidden = !multimodal;
  let seeded = air && ensureActiveIataEdition();
  for (const card of rowArea.children) {
    const model = cards.get(card);
    card.querySelector(".suggestions").hidden = true;
    const english = card.querySelector('[data-field="techEn"]');
    card.querySelector(air ? ".iata-technical" : ".technical-english label").append(english);
    if (air) english.readOnly = false;
    const pack = card.querySelector('[data-field="pack"]');
    const count = card.querySelector('[data-field="count"]');
    card.querySelector(air ? ".iata-pack-slot" : ".road-pack-slot").after(count.closest("label"),pack.closest("label"));
    if (air) {
      setPackagingDisabled(card,model,false);
      if (restoreIataSelection(card,model)) seeded = true;
      for (const input of card.querySelectorAll(".rad-fields [data-air]")) input.value = model.air[input.dataset.air];
      paintIataLine(card,model);
    }
    paintSelection(card,model,true);
    paintPackaging(card,model);
  }
  if (air) paintIataControls();
  paintPackageCards();
  paintLiquids();
  paintSegregation();
  paintMixedPackages();
  paintIataEditionStatus();
  if (seeded) save();
}
function paintForm() {
  for (const key of common) {
    const node = document.getElementById(key);
    if (node.type === "checkbox") node.checked = draft[key];
    else node.value = draft[key];
  }
  paintRows();
  for (const key of ["logo","signature"]) {
    document.querySelector("#" + key + "-input").value = "";
    paintImage(key);
  }
}
const applyDefaults = document.querySelector("#apply-defaults");
applyDefaults.hidden = !Object.keys(userDefaults).length;
applyDefaults.addEventListener("click", () => {
  Object.assign(draft,userDefaults);
  paintForm();
  save();
  status("Dine standardoplysninger er indsat.");
});
function select(card, row, nameIndex, product) {
  const model = cards.get(card);
  applyRoadSelection(card,model,row,nameIndex,product);
  selectIataGoods(model,row,nameIndex,product);
  refreshIataSelection(card,model);
}

function applyRoadSelection(card,model,row,nameIndex,product) {
  if (model.air.number && model.air.number !== "UN " + row.un) {
    for (const line of [model.air,...model.packages]) Object.assign(line,radFields());
  }
  if (card.dataset.selectedId !== row.id || model.name !== nameIndex) {
    model.emptyTransport = "";
    model.hayCondition = "";
    card.querySelector('[data-field="hayCondition"]').value = "";
    model.seaLiquid = false;
    card.querySelector('[data-field="seaLiquid"]').checked = false;
  }
  card.querySelector('[data-field="emptyTransport"]').value = model.emptyTransport;
  const productChanged = card.dataset.productId !== (product?.id || "");
  if (model.id !== row.id || model.name !== nameIndex || productChanged) {
    Object.assign(model,{flashpoint:product?.flashpoint || "",flashEdited:Boolean(product?.flashpoint),
      density:product?.density || "",densityEdited:Boolean(product?.density),segregationGroup:""});
  }
  if (card.dataset.selectedId !== row.id || productChanged) {
    const {tank,bulk} = transportOptions(row);
    if (!tank && !bulk) model.bulk = false;
    model.env = listedEnvironmental(row) || Boolean(product?.environmental);
    model.firework = product?.firework || "";
    model.techDa = product?.techDa || "";
    const resolvedAirVariant = !productChanged && !card.dataset.selectedId && iataRecord(model.air);
    if (!resolvedAirVariant || !adrIataMatches(row,nameIndex,model).includes(resolvedAirVariant)) {
      model.techEn = product?.techEn || "";
    }
    if (row.un === "0478") syncPyrotechnicName(model);
    model.productNote = product?.note || "";
    model.battery376 = Boolean(product?.special376);
    model.batteryCategory = "";
    if (model.amountFromNet) model.amount = "";
    model.amountFromNet = Boolean(row.cl === "1" && (product?.net || product?.nemFactor) && !model.amount && model.unit === "kg");
    if (model.standardNet || product?.net) model.net = "";
    if (model.standardGross || product?.gross) model.gross = "";
    model.nem = "";
    model.nemPerPackage = false;
    model.standardNet = product?.net || "";
    model.standardGross = product?.gross || "";
    model.standardNem = product?.nem || "";
    model.nemFactor = product?.nemFactor || "";
    model.nemManual = false;
    if (productChanged) {
      model.innerPackages = readInnerPackages(product?.innerPackages);
      if (product) model.pack = product.packaging;
      paintInnerPackages(card.querySelector(".primary-package"),model,true);
      if (row.cl === "7") {
        Object.assign(model.air,radFields(),product?.radiation);
        model.air.radContent = [model.air.radNuclide,model.air.radForm].filter(Boolean).join(", ");
      }
    }
    for (const field of ["firework","flashpoint","techDa","techEn","amount","net","gross","nem","batteryCategory"]) {
      card.querySelector(`[data-field="${field}"]`).value = model[field];
    }
    card.dataset.selectedId = row.id;
    paintPackaging(card,model);
    applyProductWeights(card,model);
  }
  if (!allowsLq(row) || model.bulk) model.lq = false;
  model.productName = product?.name || "";
  model.productId = product?.id || "";
  model.source = product ? "products" : "catalog";
  card.dataset.productId = model.productId;
  model.id = row.id;
  model.name = nameIndex;
  model.search = "";
}

function searchGoods(input, card, model, selectedId) {
  const list = card.querySelector(".suggestions");
  const words = searchFold(input.value.trim()).replace(/^un(?=\d)/,"un ").split(/\s+/).filter(Boolean);
  list.replaceChildren();
  const source = mode === "iata" ? model.air.source || model.source : model.source;
  const productSearch = source === "products" && !selectedId;
  if (!words.length && !productSearch) {
    list.hidden = true;
    return;
  }
  const available = productSearch ? products.flatMap(product => {
    const row = byId.get(product.classification);
    const index = product.nameIndex ?? 0;
    return row?.names[index] ? [{product,row,index,label:productLabel(product.name,row.un),
      text:searchFold(product.name + " " + (product.sku || "") + " UN " + row.un)}] : [];
  }) : mode === "multimodal" ? [...seaOptions, ...options, ...seaReferences] :
    landMode() ? [...roadReferences, ...options] : [...options, ...iataReferenceOptions()];
  const candidates = selectedId ? available.filter(option => option.row?.id === selectedId) : available;
  const found = catalogMatches(candidates, words);
  const matches = found.slice(0, productSearch && boot.police ? 60 : 30);
  for (const option of matches) {
    if (option.reference) {
      const result = document.createElement("p");
      result.className = "reference-result";
      result.textContent = option.label + " · " + (option.note || option.row.note);
      list.append(result);
      continue;
    }
    const button = document.createElement("button");
    button.type = "button";
    button.textContent = option.label;
    button.addEventListener("click", () => {
      if (option.record) chooseIataReference(card,model,option);
      else select(card,option.row,option.index,option.product);
      input.focus();
    });
    list.append(button);
  }
  if (!matches.length) {
    const no = document.createElement("p");
    no.className = "no-result";
    no.textContent = productSearch ? "Ingen produkter fundet. Tilføj produkter under Produktliste." :
      "Ingen valgbare poster. Kontrollér UN-nummeret i stoflisten.";
    list.append(no);
  }
  list.hidden = false;
}
rowArea.addEventListener("input", event => {
  const input = event.target;
  const card = input.closest(".goods-card");
  if (!card) return;
  const model = cards.get(card);
  if (input.matches(".search") && mode === "iata") {
    model.air.search = input.value.slice(0,300);
    if (!model.air.search) clearIataSelection(model);
    paintIataLine(card,model);
    searchGoods(input,card,model);
  } else if (input.matches(".search")) {
    model.id = "";
    model.segregationGroup = "";
    model.productName = model.productId = "";
    model.search = input.value.slice(0,300);
    paintSelection(card,model,false);
    searchGoods(input,card,model);
  } else if (input.dataset.sggExtra) {
    const groups = chosenSgg(model.segregationGroup);
    const index = Number(input.dataset.sggExtra);
    if (index >= 1 && index <= groups.length && (!input.value || sggNames.has(input.value))) {
      groups.splice(index,1,...(input.value ? [input.value] : []));
      model.segregationGroup = normalizedSgg(groups.join(" "));
      paintSgg(card,documentRow(model.id),model);
      save();
    }
  } else if (input.dataset.field) {
    if (input.dataset.field === "segregationGroup") {
      const extras = chosenSgg(model.segregationGroup).slice(1);
      model.segregationGroup = sggNames.has(input.value) ?
        normalizedSgg([input.value,...extras].join(" ")) : normalizedSgg(input.value);
      paintSgg(card,documentRow(model.id),model);
    } else if (input.dataset.field === "unit") {
      const [unit,basis] = input.value.split(":");
      switchRoadUnit(model,model,"unit",unit,!landMode() || allowsAdrLitres(model));
      setAmountBasis(model,basis === "per");
      paintNem(card,model);
      card.querySelector('[data-field="amount"]').value = model.amount;
    } else {
      model[input.dataset.field] = input.type === "checkbox" ? input.checked : input.value;
    }
    if (input.dataset.field === "flashpoint") {
      model.flashEdited = true;
      paintFlashpoint(card,documentRow(model.id),model);
    }
    if (input.dataset.field === "density") {
      model.densityEdited = true;
      if (mode === "multimodal") paintPackageControls(card,model);
    }
    if (["techDa","techEn","waste"].includes(input.dataset.field) && model.segregationGroup) {
      model.segregationGroup = "";
      paintSgg(card,documentRow(model.id),model);
    }
    if (input.dataset.field === "waste") {
      Object.assign(model,{flashpoint:"",flashEdited:false,density:"",densityEdited:false});
      paintFlashpoint(card,documentRow(model.id),model);
      if (mode === "multimodal") paintPackageControls(card,model);
    }
    if (input.dataset.field === "pack") paintInnerPackages(card.querySelector(".primary-package"),model);
    if (input.dataset.field === "count") {
      paintPackaging(card,model);
      if (mode === "iata") {
        if (model.air.quantity && positive(model.count)) {
          model.air.quantity = storeIataPackageAmount(model,model,model.air.quantity,model.air.unit);
          card.querySelector('[data-field="amount"]').value = model.amount;
          paintRoadUnit(card.querySelector('[data-field="unit"]'),model.unit,model.perPackage);
        }
        paintIataLine(card,model);
      }
    }
    if (input.dataset.field === "amount" && !model.bulk) {
      syncSeaAmount(model,model.unit);
      clearIataQuantityOverride(model,model,model.unit);
    }
    if (input.dataset.field === "net") {
      model.standardNet = "";
      if (model.nemFactor && model.unit === "kg") model.amountFromNet = true;
    }
    if (input.dataset.field === "gross") model.standardGross = "";
    if (input.dataset.field === "nem") {
      model.standardNem = "";
      model.nemPerPackage = mode === "iata" || model.perPackage;
      model.nemManual = Boolean(input.value);
      if (!input.value) applyProductWeights(card,model);
    }
    if (input.dataset.field === "amount" || input.dataset.field === "unit") model.amountFromNet = false;
    if (input.dataset.field === "unit") paintNetLocation(card,model);
    if (["bulk","empty"].includes(input.dataset.field)) {
      if (model.bulk) model.lq = false;
      paintTransport(card,model,documentRow(model.id));
    }
    if (["count","net"].includes(input.dataset.field) || (model.nemFactor && ["amount","unit"].includes(input.dataset.field))) {
      applyProductWeights(card,model);
      if (mode === "multimodal" && !model.bulk) paintSeaQuantities(card.querySelector(".road-amounts"),model,model);
    }
    if (input.dataset.field === "hazards") paintFlashpoint(card,documentRow(model.id),model);
  }
  if (["bulk","together"].includes(input.dataset.field) && input.checked) {
    setAmountBasis(model,false);
    card.querySelector('[data-field="amount"]').value = model.amount;
  }
  if (mode === "iata" && input.dataset.field === "together") paintMode();
  if (input.matches(".search") || ["bulk","together","seaLiquid"].includes(input.dataset.field)) paintPackageCards();
  if (model.nemFactor && input.dataset.field) paintNem(card,model);
  if (input.matches(".search,[data-field]")) save();
});
rowArea.addEventListener("change", event => {
  const input = event.target;
  const card = input.closest(".goods-card");
  if (!card) return;
  const model = cards.get(card);
  if (input.matches(".pyrotechnic-name")) {
    model.techDa = input.value;
    model.techEn = pyrotechnicNames.get(input.value) || "";
    model.segregationGroup = "";
    paintSgg(card,documentRow(model.id),model);
    card.querySelector('[data-field="techEn"]').value = model.techEn;
    save();
  }
  if (input.dataset.field === "pack") paintPackaging(card,model);
  if (input.matches(".goods-source")) {
    if (mode === "iata") {
      model.air.source = input.value;
      clearIataSelection(model);
      paintIataLine(card,model);
      paintPackageControls(card,model);
      const search = card.querySelector(".search");
      search.value = "";
      search.focus();
      searchGoods(search,card,model);
      save();
      return;
    }
    model.source = input.value;
    model.id = model.search = model.productName = model.productId = model.segregationGroup = "";
    paintSelection(card,model,true);
    const search = card.querySelector(".search");
    search.focus();
    searchGoods(search,card,model);
    save();
  }
});
rowArea.addEventListener("focusin", event => {
  const input = event.target;
  if (!input.matches(".search")) return;
  const card = input.closest(".goods-card");
  const model = cards.get(card);
  if (mode === "iata" ? (model.air.source || model.source) === "products" :
      !model.id && (model.source === "products" || model.search)) searchGoods(input,card,model);
});
rowArea.addEventListener("keydown", event => {
  const card = event.target.closest(".goods-card");
  const list = card?.querySelector(".suggestions");
  if (!list || list.hidden) return;
  if (event.key === "Escape") {
    list.hidden = true;
    card.querySelector(".search").focus();
  } else if (event.key === "ArrowDown" || event.key === "ArrowUp") {
    const buttons = [...list.querySelectorAll("button")];
    const current = buttons.indexOf(event.target);
    const next = event.key === "ArrowDown" ? current+1 : current-1;
    if (buttons[next]) {
      event.preventDefault();
      buttons[next].focus();
    }
  } else if (event.key === "Enter" && event.target.matches(".search")) {
    event.preventDefault();
    if (list.querySelectorAll("button").length === 1) list.querySelector("button").click();
  }
});
document.addEventListener("click", event => {
  for (const list of rowArea.querySelectorAll(".suggestions:not([hidden])")) {
    if (!list.closest(".lookup").contains(event.target)) list.hidden = true;
  }
});
document.querySelector("#add").addEventListener("click", () => {
  if (lineCount() >= maxLines) return;
  draft.rows.push(defaultRow());
  paintRows();
  rowArea.lastElementChild.querySelector(".search").focus();
  save();
});
rowArea.addEventListener("click", event => {
  if (event.target.matches("[data-add-package]") && lineCount() < maxLines) {
    const card = event.target.closest(".goods-card");
    const model = cards.get(card);
    model.packages.push({...packageLine(),roadUnit:model.unit,option:model.air.option,unit:model.air.unit,overpack:model.air.overpack});
    paintPackageCards();
    fieldFocus(card.querySelector(".extra-packages"),model.packages.length - 1,"count");
    save();
    return;
  }
  if (!event.target.matches("[data-remove]") || draft.rows.length === 1) return;
  const model = cards.get(event.target.closest(".goods-card"));
  const next = draft.rows[draft.rows.indexOf(model)+1];
  if (!model.together && next) next.together = false;
  draft.rows = draft.rows.filter(row => row !== model);
  draft.rows[0].together = false;
  paintRows();
  save();
});
for (const key of common) document.getElementById(key).addEventListener("input", event => {
  const input = event.target;
  draft[key] = input.type === "checkbox" ? input.checked : input.value;
  if (mode === "adr" && (key === "sender" || key === "recipient")) {
    for (const field of rowArea.querySelectorAll(".technical-english")) field.hidden = domesticAdr();
  }
  save();
});
for (const [id,plural] of [["packaging-single",false],["packaging-many",true]]) {
  const list = document.getElementById(id);
  for (const value of Object.keys(packNames)) {
    const option = document.createElement("option");
    option.value = inflectPackaging(value,plural);
    list.append(option);
  }
}

function addressChanges(key) {
  post("draft",{changes:[[key === "sender" ? "afsenderAddresses" : "modtagerAddresses",JSON.stringify(addresses[key])]]});
}
for (const button of document.querySelectorAll("[data-save-address]")) button.addEventListener("click", () => {
  const key = button.dataset.saveAddress;
  const value = draft[key].trim();
  if (!value) return document.getElementById(key).focus();
  if (!addresses[key].includes(value) && addresses[key].length < 150) {
    addresses[key].push(value);
    addressChanges(key);
  }
  status(addresses[key].includes(value) ? "Adressen er i adressebogen." : "Adressebogen har nået grænsen på 150 adresser.");
});
function addressList(key) {
  const list = document.querySelector("#address-list");
  list.replaceChildren();
  if (!addresses[key].length) {
    const item = document.createElement("li");
    item.textContent = "Adressebogen er tom.";
    list.append(item);
  }
  addresses[key].forEach((value,index) => {
    const item = document.createElement("li");
    const text = document.createElement("p");
    text.textContent = value;
    const load = document.createElement("button");
    load.type = "button";
    load.textContent = "Brug adresse";
    load.addEventListener("click", () => {
      draft[key] = value;
      document.getElementById(key).value = value;
      addressDialog.close();
      save();
    });
    const del = document.createElement("button");
    del.type = "button";
    del.textContent = "Slet";
    del.addEventListener("click", () => {
      addresses[key].splice(index,1);
      addressChanges(key);
      addressList(key);
    });
    item.append(text, load, del);
    list.append(item);
  });
}
for (const button of document.querySelectorAll("[data-load-address]")) button.addEventListener("click", () => {
  const key = button.dataset.loadAddress;
  document.querySelector("#address-title").textContent = key === "sender" ? "Gemte afsendere" : "Gemte modtagere";
  addressList(key);
  // The frame spans the full form, so centre the address book on its opener.
  const buttonTop = button.getBoundingClientRect().top;
  addressDialog.showModal();
  const height = addressDialog.offsetHeight;
  addressDialog.style.top = Math.max(0, Math.min(innerHeight - height, buttonTop - height / 2)) + "px";
});
document.querySelector("#address-close").addEventListener("click", () => addressDialog.close());

function paintImage(key) {
  const preview = document.querySelector("#" + key + "-preview");
  preview.replaceChildren();
  if (!imageData(draft[key])) return;
  const img = document.createElement("img");
  img.alt = key === "logo" ? "Udstederens logo" : "Udstederens signatur";
  img.src = draft[key];
  const remove = document.createElement("button");
  remove.type = "button";
  remove.textContent = "Fjern";
  remove.addEventListener("click", () => {
    draft[key] = "";
    document.querySelector("#" + key + "-input").value = "";
    paintImage(key);
    save();
  });
  preview.append(img,remove);
}
for (const key of ["logo","signature"]) document.querySelector("#" + key + "-input").addEventListener("change", event => {
  const input = event.currentTarget;
  const file = input.files[0];
  if (!file) return;
  if (!/^image\/(png|jpeg|webp)$/.test(file.type) || file.size > 700_000) {
    status("Vælg en PNG-, JPG- eller WebP-fil på højst 700 kB.",true);
    input.value = "";
    return;
  }
  const reader = new FileReader();
  reader.addEventListener("load", () => {
    if (input.files[0] !== file || !imageData(reader.result)) return;
    draft[key] = reader.result;
    paintImage(key);
    status("");
    save();
  });
  reader.addEventListener("error", () => status("Billedet kunne ikke læses.",true));
  reader.readAsDataURL(file);
});

function sanitizeDraft(source) {
  const result = initialDoc();
  for (const key of ["transportId","iataTransportId","ridTransportId"]) {
    if (/^[a-f0-9]{32}$/.test(source[key])) result[key] = source[key];
  }
  result.iataOverpacks = readIataOverpacks(source.iataOverpacks);
  for (const key of common) {
    if (typeof source[key] === typeof result[key]) result[key] = typeof source[key] === "string" ? source[key].slice(0,2500) : source[key];
  }
  for (const key of ["logo","signature"]) if (imageData(source[key]) && source[key].length < 1_000_000) result[key] = source[key];
  let remaining = maxLines;
  if (Array.isArray(source.rows) && source.rows.length) result.rows = source.rows.slice(0,maxLines).map(input => {
    remaining--;
    const model = defaultRow();
    for (const key of Object.keys(model)) {
      if (key !== "air" && key !== "packages" && typeof input?.[key] === typeof model[key]) {
        model[key] = typeof input[key] === "string" ? input[key].slice(0,300) : input[key];
      }
    }
    model.segregationGroup = normalizedSgg(model.segregationGroup);
    model.seaValues = readSeaValues(input?.seaValues);
    model.innerPackages = readInnerPackages(input?.innerPackages);
    if (!byId.get(model.id)?.names[model.name] && !seaById.get(model.id)?.names[model.name]) {
      if (model.id && !model.search) model.search = "UN " + model.id.split("-")[0];
      model.id = "";
      model.name = 0;
      model.segregationGroup = "";
    }
    if (!["kg","L"].includes(model.unit)) model.unit = "kg";
    if (!["catalog","products"].includes(model.source)) model.source = "catalog";
    const row = documentRow(model.id);
    model.env = model.env || input?.marine === true || listedEnvironmental(row);
    if (row && (!allowsLq(seaById.get(model.id) || row) || model.bulk)) model.lq = false;
    if (row?.un === "0478") syncPyrotechnicName(model);
    for (const key of Object.keys(model.air)) {
      if (typeof input?.air?.[key] === "string") model.air[key] = input.air[key].slice(0,240);
    }
    const legacyEnglish = input?.air?.technical;
    if (typeof legacyEnglish === "string" && legacyEnglish.trim() &&
        (!model.techEn.trim() || (boot.historyId && boot.historyId === source.iataTransportId))) {
      model.techEn = legacyEnglish.slice(0,240);
    }
    if (typeof input?.air?.count === "string" && (!model.count || (boot.historyId && boot.historyId === source.iataTransportId))) {
      model.count = input.air.count || model.count;
    }
    if (!model.pack.trim() && typeof input?.air?.pack === "string") model.pack = input.air.pack.slice(0,140);
    if (!result.iataOverpacks.some(overpack => overpack.id === model.air.overpack)) model.air.overpack = "";
    if (Array.isArray(input?.packages)) {
      model.packages = input.packages.slice(0,maxLines).map(sourceLine => {
        const line = packageLine();
        for (const key of Object.keys(line)) {
          if (typeof sourceLine?.[key] === "string") line[key] = sourceLine[key].slice(0,240);
        }
        line.seaValues = readSeaValues(sourceLine?.seaValues);
        line.innerPackages = readInnerPackages(sourceLine?.innerPackages);
        if (typeof sourceLine?.nemPerPackage === "boolean") line.nemPerPackage = sourceLine.nemPerPackage;
        if (typeof sourceLine?.perPackage === "boolean") line.perPackage = sourceLine.perPackage;
        if (!["kg","L"].includes(line.roadUnit)) line.roadUnit = "kg";
        if (!result.iataOverpacks.some(overpack => overpack.id === line.overpack)) line.overpack = "";
        return line;
      });
    }
    return model;
  });
  for (const model of result.rows) {
    model.packages = model.packages.slice(0,remaining);
    remaining -= model.packages.length;
  }
  return result;
}
document.querySelector("#reset").addEventListener("click", () => post("confirm-reset"));
function resetDocument() {
  draft = newDocument();
  paintForm();
  status("Kladden er ryddet.");
  save();
}

// Round the printed quantity/value only. Eligibility always uses the
// original quantities and calculated points, including at the limits.
const formatPoint = value => value.toLocaleString("da-DK",{maximumFractionDigits:1});
function pointsResult() {
  const totals = new Map();
  let sum = 0;
  let incomplete = false;
  for (const model of documentLines()) {
    const row = byId.get(model.id);
    if (!row?.names[model.name]) {incomplete = true; continue;}
    if (model.lq && allowsLq(row) && !model.bulk) continue;
    const tc = model.battery376 ? model.batteryCategory : category(row);
    let amount = Number(row.cl === "1" ? model.nem : model.amount);
    let unit = row.cl === "1" ? "kg" : model.unit;
    if (!landMode() && row.cl !== "1" && row.cl !== "2") {
      const liquid = liquidClassification(model) ?? (model.seaLiquid ? true : null);
      unit = liquid === true ? "L" : liquid === false ? "kg" : model.unit;
      if (mode === "iata" && model.air.unit === unit) {
        amount = Number(model.air.quantity) * Number(model.count);
      } else {
        amount = Number(unit === "L" ? model.sea.litres : model.sea.net);
      }
    }
    // ADR 2027, 1.1.3.6.3. Calculate per packaging line before grouping.
    if (landMode() && allowsSeaLitres(model) && unit !== "L" && !model.empty && !model.bulk) {
      const litres = converted(model,amount,"L");
      if (!litres) return {error:"Angiv liter eller densitet for UN " + row.un + " for at beregne frimængden."};
      amount = Number(litres);
      unit = "L";
    }
    const gasType = row.cl === "2" ? row.c["3b"]?.[0] : "";
    const expected = ["1","8","9"].includes(gasType) ? "L" : ["2","3","4","5","6"].includes(gasType) ? "kg" : "";
    if (expected && unit !== expected) {
      return {error:`Angiv mængden for UN ${row.un} i ${expected}${expected === "L" ? " (beholdernes vandkapacitet)" : ""} for at beregne frimængden.`};
    }
    if (!tc || model.empty || model.bulk || !Number.isFinite(amount) || amount <= 0) {
      incomplete = true;
      continue;
    }
    if (tc === "0") return {error:"Gods i transportkategori 0 kan ikke transporteres efter frimængdereglen."};
    const factor = {1:50,2:3,3:1,4:0}[tc];
    const current = totals.get(tc) || {quantities:new Map(),amount:0,points:0};
    current.quantities.set(unit,(current.quantities.get(unit) || 0) + amount);
    current.amount += amount;
    current.points += amount * factor;
    totals.set(tc,current);
    sum += amount * factor;
  }
  if (incomplete) return {error:"Frimængdeberegningen kræver transportkategori og mængde for alle relevante linjer. Vurder tank, bulk og tomt, urenset gods særskilt."};
  if (!totals.size) return {error:"Der er ingen godslinjer, der skal med i frimængdeberegningen."};
  if (totals.size === 1 && totals.has("2") && totals.get("2").amount > 333) {
    return {error:"Mængden overstiger 333 for transportkategori 2 efter ADR 1.1.3.6.3."};
  }
  if (Math.abs(sum - 1000) <= Number.EPSILON * 1000 * lineCount()) sum = 1000;
  return {sum,totals,eligible:sum <= 1000};
}
function quantityText(quantities, format) {
  return [...quantities].map(([unit,amount]) => format(amount) + " " + unit).join(" + ");
}
const adrCarriageStatement = "Carriage in accordance with ADR 1.1.4.2.1";
function pointsEnglish() {
  const result = pointsResult();
  if (!result.eligible) return "";
  const format = value => value.toLocaleString("en-GB",{maximumFractionDigits:1});
  const lines = [...result.totals].sort().map(([tc,{quantities,points}]) =>
    `ADR transport category ${tc}: ${quantityText(quantities,format)} · ${format(points)} points`);
  if (result.totals.size > 1) lines.push(`Total: ${format(result.sum)} points`);
  return lines.join("\n");
}
function fireworkNotes() {
  const references = new Set(draft.rows.filter(model => fireworks(documentRow(model.id)))
    .map(model => model.firework.trim()).filter(Boolean));
  return [...references].map(ref => {
    const country = ref.split("/")[0].toUpperCase();
    return {da:`Klassificering af fyrværkeri foretaget af den kompetente myndighed i ${country} med fyrværkerireference ${ref}`,
      en:`Classification of fireworks by the competent authority of ${country} with the firework reference ${ref}`};
  });
}

function segregationResult() {
  const active = [];
  for (const [index,model] of draft.rows.entries()) {
    const row = byId.get(model.id), seaRow = seaById.get(model.id);
    const air = mode === "iata" && iataRecord(model.air);
    const number = mode === "iata" ? air?.number || model.air.number : (row || seaRow)?.un;
    if (!number || (mode === "iata" && model.air.search)) continue;
    const un = number.replace(/^UN /,"");
    const seaCodes = seaSegregation.get(un);
    const combinedSea = [...new Set([...(seaCodes || []),...listedSgg(un,seaCodes),...selectedSgg(documentRow(model.id),model)])];
    active.push({index, number:mode === "iata" ? number : "UN " + un,
      labels:hazardNumbers(mode === "iata" ? air?.hazard : row && labels(row,model)),
      sea:combinedSea.length ? combinedSea : undefined, lq:model.lq, bulk:model.bulk, empty:model.empty,
      packageOwner:packageOwner(index), overpacks:[packageOwner(index).air.overpack,...model.packages.filter(line => hasPackingInput(line,line)).map(line => line.overpack)]});
  }
  const findings = [];
  for (const [i,a] of active.entries()) {
    for (const b of active.slice(i+1)) {
      for (const item of checkGoodsPair(a,b,mode,String(draft.iataEdition))) {
        findings.push({...item,label:`Godslinje ${a.index+1} (${a.number}) og ${b.index+1} (${b.number})`});
      }
    }
  }
  return findings;
}

function paintSegregation() {
  const box = document.querySelector("#segregation");
  const findings = segregationResult();
  box.hidden = !findings.length;
  if (box.hidden) {
    box.replaceChildren();
    delete box.dataset.last;
    box.removeAttribute("aria-invalid");
    return;
  }
  const html = '<h3>Sammenlæsning</h3><ul>' + findings.map(item =>
    '<li><strong>' + escapeHtml(item.label) + '</strong> · ' + escapeHtml(item.text) + '</li>').join("") + '</ul>';
  if (box.dataset.last !== html) {
    box.innerHTML = html;
    box.dataset.last = html;
  }
}

function validatePackageIdentity(count,pack,prefix,report) {
  if (!Number.isSafeInteger(Number(count)) || !positive(count)) {
    report(prefix + "Indtast antal kolli.","[data-field=count],[data-package=count]");
  }
  if (!pack.trim()) report(prefix + "Vælg eller indtast emballage.","[data-field=pack],[data-package=pack]");
}

function validate(report) {
  for (const item of segregationResult()) {
    if (item.block) report(item.label + " · " + item.text,"#segregation");
  }
  if (!documentLines().length) report("Vælg gods til mindst én godslinje.",".search");
  if (!draft.date || !/^\d{4}-\d{2}-\d{2}$/.test(draft.date)) report("Indtast dato for dokumentet under udsteder.","#date");
  for (const lines of packageGroups(documentLines())) {
    const first = lines[0];
    if (first.together) report(first.lineLabel + " · Udfyld den foregående godslinje.",".mixed-status");
    if (lines.length > 1) {
      const status = mixedStatus(lines);
      if (status.error) report(first.lineLabel + " · " + status.error,".mixed-status");
    }
  }
  if (mode === "iata") return validateIata(report);
  for (const [index,model] of draft.rows.entries()) {
    if (model.packages.some(line => hasPackingInput(line,line)) && (model.bulk || model.together || draft.rows[index + 1]?.together)) {
      report("Godslinje " + (index + 1) + " · Fjern valget for tank, bulk eller sammenpakning for at bruge flere emballagelinjer.",".package-table");
    }
  }
  for (const model of documentLines()) {
    const prefix = model.lineLabel + " · ";
    const row = documentRow(model.id);
    if (!row?.names[model.name]) {
      report(prefix + (row?.note || "Vælg en post fra stoflisten for denne transportform."),".search");
      continue;
    }
    if (needsSgg(row,model) && !normalizedSgg(model.segregationGroup)) {
      report(prefix + "Vælg IMDG-segregationsgruppe eller angiv, at ingen gruppe er relevant.","[data-field=segregationGroup]");
    }
    if (mode === "multimodal" && needsFlashpoint(row,model)) {
      const flash = flashValue(model);
      if (!/^<?-?(?:\d+(?:\.\d+)?|\.\d+)$/.test(flash) || !Number.isFinite(Number(flash.replace("<","")))) {
        report(prefix + "Angiv flammepunktet i °C (lukket kop) fra sikkerhedsdatabladet.","[data-field=flashpoint]");
      }
    }
    if (!model.empty && allowsSeaLitres(model) && model.density && !density(model)) {
      report(prefix + "Kontrollér densiteten i kg/L, fx 0,79 for acetone ved 20 °C.","[data-field=density]");
    }
    if (mode === "multimodal" && row.un === "1327" && model.hayCondition !== "regulated") {
      const condition = model.hayCondition;
      const message = condition === "refused" ? "Løst, vådt, fugtigt eller olieforurenet gods afvises." :
        condition === "exempt" && model.name === 0 ? "Ved SP 954 skal afsenderens attest følge godsoplysningerne efter 5.4.4.2." :
        "Angiv godsets tilstand for UN 1327.";
      report(prefix + message,"[data-field=hayCondition]");
    }
    if (model.battery376 && (landMode() || draft.carriageClause) && !["0","2"].includes(model.batteryCategory)) {
      report(prefix + "Angiv transportkategori efter vurdering af det beskadigede eller defekte batteri.","[data-field=batteryCategory]");
    }
    const {tank,bulk} = transportOptions(row);
    if ((mode === "rid" || mode === "adr" && model.empty) && model.bulk && tank && bulk && !["tank","bulk"].includes(model.emptyTransport)) {
      report(prefix + "Vælg tankvogn eller bulktransport.","[data-field=emptyTransport]");
    }
    if (model.bulk && !tank && !bulk) {
      report(prefix + "Den valgte tabelpost angiver ingen tank- eller bulktransport.","[data-field=bulk]");
    }
    if (!model.together && !model.bulk) validatePackageIdentity(model.count,model.pack,prefix,report);
    if (boxContents(model).some(item => !innerDescription(item))) {
      report(prefix + "Udfyld antal, emballagetype, mængde og enhed for hver indvendig emballage.",".inner-panel,[data-inner-toggle]");
    }
    if (mode === "multimodal" && seaFields.some(key => Number(model.sea[key]) < 0)) {
      report(prefix + "Mængde og vægt må ikke være negative.","[data-sea]");
    }
    if (landMode() && model.unit === "L" && positive(model.amount) && !allowsAdrLitres(draft.rows[model.goodsIndex])) {
      report(prefix + "Angiv mængden i kg for den valgte stofpost.","[data-field=unit],[data-package=unit]");
    }
    const quantities = mode === "multimodal" ? [model.sea.litres,model.sea.net] : [model.amount];
    if (!model.empty && row.cl !== "7" && row.un !== "3509" && !quantities.some(positive)) report(prefix + "Indtast en positiv mængde.","[data-field=amount],[data-package=amount],[data-sea=net],[data-sea=litres]");
    if (row.cl === "1" && !model.empty && Number(model.nem)<=0) report(prefix + "Indtast NEM i kg.","[data-field=nem],[data-package=nem]");
    const {net,gross} = mode === "multimodal" ? model.sea : model;
    if (net && gross && Number(gross) < Number(net)) {
      report(prefix + "Bruttovægten må ikke være mindre end nettovægten.","[data-field=gross],[data-sea=gross]");
    }
    if (row.cl === "1" && net && Number(model.nem) > Number(net)) {
      report(prefix + "NEM må ikke være højere end nettovægten.","[data-field=nem],[data-package=nem]");
    }
    if (row.c["5"]?.startsWith("Se ") && !/^\d(?:\.\d)?(?: \(\d(?:\.\d)?(?:, \d(?:\.\d)?)*\))?$/.test(model.hazards.trim())) {
      report(prefix + "Indtast hovedfare og eventuelle sekundærfarer, fx 3 (8).","[data-field=hazards]");
    }
    if (row.un === "0478" && !pyrotechnicNames.has(model.techDa)) {
      report(prefix + "Vælg en teknisk betegnelse i menuen.",".pyrotechnic-name");
    }
    if (special(row,274) || special(row,318)) {
      const missing = [];
      if (mode === "adr" && !model.techDa.trim()) missing.push(["dansk","[data-field=techDa]"]);
      if (!domesticAdr() && !model.techEn.trim()) missing.push(["engelsk","[data-field=techEn]"]);
      if (missing.length) {
        const term = special(row,274) ? "teknisk betegnelse" : "oplysninger om smitstoffet (SP 318)";
        report(prefix + "Indtast " + term + " på " + missing.map(([language]) => language).join(" og ") + ".",
          missing.map(([,selector]) => selector).join(","));
      }
    }
    if (fireworks(row) && !/^[A-Z]{1,3}\/\S.+$/i.test(model.firework.trim())) {
      report(prefix + "Indtast fyrværkerireferencen med landekode, fx DK/…","[data-field=firework]");
    }
    if (model.lq && !allowsLq(row)) report(prefix + "ADR tabel A angiver ingen tilladt begrænset mængde.","[data-field=lq]");
    if (model.lq && model.bulk) report(prefix + "Begrænset mængde kan ikke vælges sammen med tank- eller bulktransport.","[data-field=lq]");
    if (row.un === "3509" && !/^(?:3|4\.1|5\.1|6\.1|8|9)(?:\s*,\s*(?:3|4\.1|5\.1|6\.1|8|9))*$/.test(model.residue.trim())) {
      report(prefix + "Angiv resternes klasser og sekundærfarer i feltet til UN 3509.","[data-field=residue]");
    }
    if (row.cl === "7" && model.empty) report(prefix + "Brug den relevante klasse 7-post for tomt udstyr eller undtagelseskolli.","[data-field=empty]");
    if (row.cl === "7") validateRoadRadiation(row,model.air,prefix,report);
  }

}

function goodsText(row, model, lang, multimodal = false) {
  const en = lang === "en";
  const name = row.names[model.name][en ? 1 : 0];
  const tech = (en ? model.techEn : model.techDa).trim();
  const waste = model.waste && row.cl !== "7" && !["3509","3549"].includes(row.un) &&
    !row.names[model.name][en ? 1 : 0].includes(en ? "WASTE" : "AFFALD");
  const residue = row.un === "3509" ? " (" + (en ? "WITH RESIDUES OF " : "MED RESTER AF ") +
    [...new Set(model.residue.split(",").map(value => value.trim()))].sort((a,b) => Number(a)-Number(b)).join(", ") + ")" : "";
  const marked = model.bulk || ["3536","3563","3564"].includes(row.un);
  const hazard = mode === "rid" && marked && row.c["20"] ? row.c["20"] + ", " : "";
  const description = hazard + "UN " + row.un + " " + (waste ? (en ? "WASTE, " : "AFFALD, ") : "") + name +
    (tech && (special(row,274) || special(row,318)) ? " (" + tech + ")" : "") + residue;
  const group = row.c["4"];
  const restrictions = [[labels(row,model),group].filter(Boolean).join(", "),multimodal || mode === "rid" ? "" : tunnel(row)].filter(Boolean).join(" ");

  const environment = (model.env || listedEnvironmental(row)) && (multimodal ? "MARINE POLLUTANT" :
    !["3077","3082"].includes(row.un) && (en ? "ENVIRONMENTALLY HAZARDOUS" : "MILJØFARLIGT"));
  const rest = [environment,
    model.lq && (en ? "LIMITED QUANTITY" : "BEGRÆNSET MÆNGDE")].filter(Boolean);
  const goods = [description,restrictions,roadRadiationText(row,model.air,lang),...rest].filter(Boolean).join(", ");
  if (!model.empty || row.un === "3509") return goods;
  if (!multimodal && model.bulk) {
    const {tank,bulk} = transportOptions(row);
    if (tank && (!bulk || model.emptyTransport === "tank")) {
      return (mode === "rid" ? "EMPTY TANK-WAGON, LAST LOAD: " : en ? "EMPTY TANK-VEHICLE, LAST LOAD: " : "TOM TANKVOGN, HAR SIDST INDEHOLDT: ") + goods;
    }
  }
  return (en ? "EMPTY, UNCLEANED, " : "TOM, URENSET, ") + goods;
}

function pdfImage(value, cls, alt) {
  return imageData(value) ? `<img class="${cls}" src="${value}" alt="${alt}">` : "";
}

function hyphenatePackaging(text) {
  return text.replace(/\b(aluminium|blik|bulk|gas|glas|krydsfiner|metal|papir|pap|plast|stor|stål|træ|wrap)(?=dunk|kasse|tromle|emballage|container|flaske|beholder|spand|sæk|palle|balle)/gi,"$1\u00ad");
}

function domesticAdr() {
  const denmark = /(?<![\p{L}\p{N}])(?:danmark|denmark)(?![\p{L}\p{N}])/iu;
  return mode === "adr" && denmark.test(draft.sender) && denmark.test(draft.recipient);
}

function printedDate(iso,format) {
  if (!iso) return "";
  const [year,month,day] = iso.split("-");
  const months = ["JAN","FEB","MAR","APR","MAY","JUN","JUL","AUG","SEP","OCT","NOV","DEC"];
  return [day,format === "multimodal" ? months[Number(month)-1] : month,year].join("-");
}

function makePdfNode() {
  const node = document.createElement("div");
  node.className = "pdf-paper";
  const domestic = domesticAdr();
  const rail = mode === "rid";
  const caption = (da,en,separator = " / ") => rail ? en : da + separator + "<i>" + en + "</i>";
  const contents = documentLines().map(model => {
    const row = documentRow(model.id);
    const pack = packageText(model);
    const englishPack = packageText(model,true);
    const count = model.together || model.bulk ? "" : model.count;
    const packaging = model.bulk ? "Tank/bulk" : model.together ? "Sammenpakket" : pack;
    const packagingEn = model.bulk ? (rail ? (ridTank(row,model) ? "Tank" : "Bulk") : "Tank/bulk") : model.together ? "Packed together" : englishPack;
    const quantity = !model.empty && row.un !== "3509" && model.amount.trim() ? model.amount + " " + model.unit : "";
    const nem = row.cl === "1" && model.nem && escapeHtml(model.nem) + (rail ? " kg NEQ" : domestic ? " kg NEM" : " kg NEM / <i>NEQ</i>");
    return `<tr><td>${escapeHtml(count)}</td>
      <td>${rail ? escapeHtml(packagingEn) : `<span class="pdf-pack-da" lang="da">${escapeHtml(hyphenatePackaging(packaging))}</span>${packagingEn !== packaging ? `<span class="pdf-en">${escapeHtml(packagingEn)}</span>` : ""}`}</td>
      <td><strong>${escapeHtml(goodsText(row,model,rail ? "en" : "da"))}</strong>${rail ? "" : `<span class="pdf-en">${escapeHtml(goodsText(row,model,"en"))}</span>`}
      ${model.battery376 ? `${rail ? "" : `<span>Transport i overensstemmelse med særlig bestemmelse 376${model.batteryCategory === "0" ? " · Transportkategori 0" : ""}</span>`}
        <span class="pdf-en">Carriage in accordance with special provision 376${model.batteryCategory === "0" ? " · Transport category 0" : ""}</span>` : ""}</td>
      <td>${escapeHtml(quantity)}${nem ? "<br>" + nem : ""}</td></tr>`;
  }).join("");
  const points = pointsResult();
  const pointDetails = points.eligible ? [...points.totals].sort().map(([tc,value]) =>
    `<p>ADR-transportkategori ${tc}${domestic ? "" : ` / <i>ADR transport category ${tc}</i>`} · ${quantityText(value.quantities,formatPoint)} · ${formatPoint(value.points)} point</p>`).join("") : "";
  const fireworksNotes = fireworkNotes();
  node.innerHTML = `<header class="pdf-top"><h1>${caption("Transportdokument","Transport document")}</h1>
    <span class="pdf-page-number"></span></header>
    <div class="pdf-form">
      <div class="pdf-addresses">
        <div class="pdf-box"><p class="pdf-label">${caption("Afsender","Shipper"," ")}</p><p class="lines">${escapeHtml(draft.sender)}</p></div>
        <div class="pdf-adr"><span class="pdf-transport-mark pdf-${rail ? "rid" : "adr"}-mark" role="img" aria-label="${rail ? "RID" : "ADR"}"></span></div>
        <div class="pdf-box"><p class="pdf-label">${caption("Modtager","Consignee"," ")}</p><p class="lines">${escapeHtml(draft.recipient)}</p></div>
        <div class="pdf-brand">${pdfImage(draft.logo,"logo","Logo")}</div>
      </div>
      <div class="pdf-goods-box">
        <table class="pdf-goods"><thead><tr>
          <th>${caption("Antal","Number"," ")}</th><th>${caption("Emballage","Packaging"," ")}</th>
          <th>${caption("Godsidentifikation","Description of dangerous goods"," ")}</th><th>${caption("Mængde","Quantity"," ")}</th>
        </tr></thead><tbody>${contents}</tbody></table>
        <div class="pdf-goods-space" aria-hidden="true"><span></span><span></span><span></span><span></span></div>
      </div>
      <section class="pdf-notes"><h2>${caption("Yderligere informationer","Additional information")}</h2>
        ${!rail && points.eligible ? `${pointDetails}${points.totals.size > 1 ? `<p><strong>I alt${domestic ? "" : " / <i>Total</i>"} · ${formatPoint(points.sum)} point</strong></p>` : ""}` : ""}
        ${fireworksNotes.map(({da,en}) => `<p>${escapeHtml(rail ? en : da)}${rail ? "" : `<span class="pdf-en">${escapeHtml(en)}</span>`}</p>`).join("")}
        <p class="lines">${escapeHtml(draft.additional)}</p>
      </section>
      <footer class="pdf-footer"><h2>${caption("Udstedt af","Issued by")}</h2>
        <div class="pdf-footer-fields">
          <span>${caption("Virksomhed","Company:")}</span><span>${escapeHtml(draft.issuer)}</span>
          <p>${caption("Dato","Date:")} ${escapeHtml(printedDate(draft.date,"adr"))}</p>
          <span>${caption("Navn","Name:")}</span><span>${escapeHtml(draft.issuerName)}</span>
          <p class="pdf-signature">${caption("Underskrift","Signature:")} ${pdfImage(draft.signature,"signature","Signatur")}</p>
          ${draft.reference ? `<span>Reference:</span><span>${escapeHtml(draft.reference)}</span>` : ""}
        </div>
      </footer>
    </div>`;
  if (domestic) node.querySelectorAll(".pdf-en").forEach(translation => translation.remove());
  return node;
}
function makeMultimodalPdf() {
  const documentPages = document.createElement("div");
  const field = (label, value = "", cls = "") => {
    let text = escapeHtml(value);
    if (cls === "imdg-shipper" || cls === "imdg-consignee") {
      text = text.replace(/^[^\r\n]+/, name => "<strong>" + name + "</strong>");
    }
    return `<div class="imdg-field ${cls}"><span>${label}</span><p class="lines">${text}</p></div>`;
  };
  const header = continuation => `<header class="pdf-top imdg-title">
    <h1>Multimodal dangerous goods form</h1>${continuation ? "<span>Continuation Sheet</span>" : ""}</header>`;
  const top = `<div class="imdg-top">
    ${field("1. Shipper / Consignor / Sender",draft.sender,"imdg-shipper")}
    ${field("2. Transport document number",draft.documentNumber,"imdg-docno")}
    <div class="imdg-field imdg-paging"><span>3.</span><p class="pdf-page-number"></p></div>
    ${field("4. Shipper’s reference",draft.reference,"imdg-reference")}
    ${field("5. Freight Forwarder’s reference",draft.forwarder,"imdg-forwarder")}
  </div>`;
  const handling = [draft.carriageClause && adrCarriageStatement,
    draft.emergencyPhone && "Emergency telephone: " + draft.emergencyPhone,
    ...fireworkNotes().map(note => note.en),
    pointsEnglish(),draft.additional].filter(Boolean).join("\n");
  const details = `<div class="imdg-details">
    ${field("6. Consignee",draft.recipient,"imdg-consignee")}
    ${field("7. Carrier (to be completed by the carrier)")}
    <div class="imdg-field imdg-logo">${pdfImage(draft.logo,"logo","Logo")}</div>
    <div class="imdg-field imdg-declaration"><strong>SHIPPER’S DECLARATION</strong>
    <p>I hereby declare that the contents of this consignment are fully and accurately described below by the proper shipping name, and are classified, packaged, marked and labelled/placarded, and are in all respects in proper condition for transport according to the applicable international and national governmental regulations.</p></div>
    <div class="imdg-route"><div class="imdg-field imdg-air"><span>8. This shipment is within the limitations prescribed for:</span><p>PASSENGER AND CARGO AIRCRAFT &nbsp; / &nbsp; CARGO AIRCRAFT ONLY</p></div>
    ${field("10. Vessel / flight no. and date",draft.vessel)}
    ${field("11. Port / place of loading",draft.loadingPort)}
    ${field("12. Port / place of discharge",draft.dischargePort)}
    ${field("13. Destination",draft.destination)}</div>
    ${field("9. Additional handling information",handling,"imdg-handling")}
  </div>`;
  const goods = `<div class="pdf-goods-box"><table class="imdg-goods"><thead><tr>
    <th>14. Shipping marks</th><th>Number and kind of packages; description of goods</th>
    <th>Gross mass (kg)</th><th>Net quantity</th><th>Cube (m³)</th>
    </tr></thead><tbody>${documentLines().map(model => {
      const row = documentRow(model.id);
      const packaging = model.bulk ? "Tank/bulk" :
        model.together ? "Packed together" : [model.count,packageText(model,true)].filter(Boolean).join(" × ");
      const description = goodsText(row,model,"en",true);
      const sgg = selectedSgg(row,model).map(code => "IMDG Code segregation group " + code).join(" · ");
      const contents = boxContents(model).map(item => innerDescription(item,true)).join(" + ");
      const ems = imdgById.get(row.id)?.ems;
      const hazard = [needsFlashpoint(row,model) && flashValue(model) && `${flashValue(model)} °C c.c.`,ems && "EmS: " + ems,
        row.cl === "1" && model.nem && model.nem + " kg NEQ",
        model.battery376 && draft.carriageClause && ("Carriage in accordance with special provision 376" +
          (model.batteryCategory === "0" ? " · Transport category 0" : ""))].filter(Boolean).join(" · ");
      const {gross} = model.sea;
      // Only tidy the display of density-derived measurements; keep manually
      // entered quantities unchanged and never print a non-zero amount as zero.
      const printed = (value,derived) => derived && Number(value) >= 0.05
        ? Number(value).toLocaleString("en-GB",{maximumFractionDigits:1,useGrouping:false}) : value;
      const litres = printed(model.sea.litres,model.sea.litresDerived);
      const net = printed(model.sea.net,model.sea.netDerived);
      const quantity = net ? net + " kg" + (litres ? "\n(" + litres + " L)" : "") :
        litres ? litres + " L" : "";
      return `<tr${draft.rows[model.goodsIndex+1]?.together ? " data-keep-next" : ""}><td class="lines">${escapeHtml(model.marks)}</td>
        <td>${escapeHtml(packaging)}${contents ? "<br>(Per box: " + escapeHtml(contents) + ")" : ""}<br><strong>${escapeHtml(description)}</strong>
        ${sgg ? "<br>" + escapeHtml(sgg) : ""}
        ${hazard ? "<br>" + escapeHtml(hazard) : ""}</td>
        <td>${escapeHtml(gross)}</td><td class="lines">${escapeHtml(quantity)}</td><td>${escapeHtml(model.volume)}</td></tr>`;
    }).join("")}</tbody></table></div>`;
  const footer = `<div class="imdg-container">
    ${field("15. Container identification / vehicle registration",draft.container)}
    ${field("16. Seal number(s)",draft.seal)}
    ${field("17. Container/vehicle size and type",draft.containerType)}
    ${field("18. Tare (kg)",draft.tare)}
    ${field("19. Total gross mass (including tare) (kg)",draft.totalGross)}
    </div><div class="imdg-footer">
    <div class="imdg-field"><strong>CONTAINER/VEHICLE PACKING CERTIFICATE</strong><p>I hereby declare that the goods described above have been packed/loaded into the container/vehicle identified above in accordance with the applicable provisions.</p></div>
    <div class="imdg-field imdg-receipt"><strong>21. RECEIVING ORGANISATION RECEIPT</strong><p>Received the above number of packages/containers/trailers in apparent good order and condition unless stated hereon.</p></div>
    ${field("20. Name of company")}${field("Haulier’s name")}${field("22. Name of company (of shipper preparing this note)",draft.issuer)}
    ${field("Name / Status of declarant")}${field("Vehicle reg. no.")}${field("Name / Status of declarant",[draft.issuerName,draft.issuerRole].filter(Boolean).join(" · "))}
    ${field("Place and date")}${field("Signature and date")}${field("Place and date",[draft.issuerPlace,printedDate(draft.date,"multimodal")].filter(Boolean).join(" · "))}
    ${field("Signature of declarant")}${field("Driver’s signature")}<div class="imdg-field"><span>Signature of declarant</span>${pdfImage(draft.signature,"signature","Signature")}</div></div>`;
  documentPages.innerHTML = `<div class="pdf-paper pdf-multimodal">${header(false)}
    <div class="pdf-form">${top}${details}${goods}${footer}</div></div>
    <div class="pdf-paper pdf-multimodal pdf-continuation">${header(true)}
    <div class="pdf-form">${top}${goods}</div></div>`;
  return documentPages;
}

function showInvalidFields(error,focus) {
  if (!error.selector) return;
  const line = /^Godslinje (\d+)(?: · Emballagelinje (\d+))?/.exec(error.message);
  const card = error.selector !== "#segregation" && line ? rowArea.children[Number(line[1]) - 1] : null;
  const index = Number(line?.[2] || 1) - 1;
  const scope = card || document;
  const packageGroup = card?.querySelectorAll(".package-line")[index];
  const airGroup = index ? card?.querySelectorAll(".iata-packing-details > .package-air")[index - 1] : card?.querySelector(".iata-row-details");
  const radGroup = card?.querySelectorAll(".rad-package")[index];
  const fields = [...scope.querySelectorAll(error.selector)].filter(node => {
    const group = node.closest(".package-line,.package-air,.rad-package,.iata-row-details");
    return !group || group === packageGroup || group === airGroup || group === radGroup ||
      (!index && group.classList.contains("iata-row-details"));
  });
  const targets = fields.filter(node => !node.closest("[hidden]"));
  if (!targets.length && card) targets.push(packageGroup || card);
  for (const target of targets) {
    for (let parent = target.parentElement; parent; parent = parent.parentElement) {
      if (parent.tagName === "DETAILS") parent.open = true;
    }
  }
  const visible = targets.filter(node => node.getClientRects().length);
  for (const node of visible) node.setAttribute("aria-invalid","true");
  if (focus) {
    visible[0]?.scrollIntoView({block:"center"});
    visible[0]?.focus({preventScroll:true});
  }
}

function clearInvalidFields() {
  for (const node of document.querySelectorAll('[aria-invalid="true"]')) node.removeAttribute("aria-invalid");
}
document.addEventListener("input",event => event.target.closest('[aria-invalid="true"]')?.removeAttribute("aria-invalid"));
const pdfButton = document.querySelector("#pdf");
pdfButton.addEventListener("click", () => {
  status("");
  try {
    clearInvalidFields();
    const errors = [];
    validate((message,selector) => errors.push({message,selector}));
    if (errors.length) {
      errors.forEach((error,index) => showInvalidFields(error,index === 0));
      throw new Error(errors[0].message);
    }
    pdfButton.disabled = true;
    post("actions",{canAdd:lineCount() < maxLines,canPreview:false});
    status("Klargør PDF…");
    const design = mode === "adr" ? "road" : mode;
    const node = boot.serverPdf ? null : {road:makePdfNode,rid:makePdfNode,multimodal:makeMultimodalPdf,iata:makeIataPdf}[design]();
    save();
    post("render",{transportId:mode === "iata" ? draft.iataTransportId : mode === "rid" ? draft.ridTransportId : draft.transportId,design,html:node?.outerHTML||"",name:docName("pdf"),snapshot:shipmentSnapshot()});
  } catch (error) {
    if (mode === "iata") {
      if (error.message?.includes("Vælg flytype") || error.message?.includes("Cargo Aircraft Only")) {
        document.querySelector("#iata-details").open = true;
      }
    }
    status(error.message || "PDF'en kunne ikke oprettes.",true);
    pdfButton.disabled = false;
    post("actions",{canAdd:lineCount() < maxLines,canPreview:true});
  }
});
addEventListener("message", event => {
  if (event.source !== parent) return;
  if (event.data?.type === "cantell:products" && Array.isArray(event.data.products)) {
    const changed = Boolean(products.length) !== Boolean(event.data.products.length);
    products.splice(0,products.length,...event.data.products);
    for (const card of rowArea.children) {
      const model = cards.get(card);
      if (changed) {
        const choice = card.querySelector(".goods-source");
        choice.disabled = choice.closest("label").hidden = !products.length;
        choice.closest(".lookup").classList.toggle("catalog-only",!products.length);
        if (!products.length) model.source = model.air.source = "catalog";
        paintSelection(card,model,true);
      }
      const search = card.querySelector(".search");
      if (document.activeElement === search) searchGoods(search,card,model);
    }
  }
  if (event.data?.type === "cantell:save-now") save();
  if (event.data?.type === "cantell:editor-action" && ["add","pdf","reset"].includes(event.data.action)) {
    if (event.data.action === "reset") resetDocument();
    else document.getElementById(event.data.action).click();
  }
  if (event.data?.type === "cantell:mode" && ["adr","rid","multimodal","iata"].includes(event.data.mode)) {
    if (mode !== event.data.mode) {
      mode = event.data.mode;
      paintMode();
    }
  }
  if (event.data?.type === "cantell:pdf-result") {
    pdfButton.disabled = false;
    post("actions",{canAdd:lineCount() < maxLines,canPreview:true});
    status(event.data.error || "PDF klar til gennemsyn.",Boolean(event.data.error));
  }
});
if (boot.team) post("team-products",{});
if (boot.historyId) post("revision",{revision:boot.revision});
new ResizeObserver(() => post("height",{height:document.body.scrollHeight})).observe(document.body);

bindIata();
paintForm();
function applyLinkedSelection() {
  const search = new URLSearchParams(location.search);
  const productId = search.get("pickProduct");
  const product = productId ? products.find(item => item.id === productId) : undefined;
  const row = documentRow(productId ? product?.classification : search.get("pick"));
  const pickEdition = search.get("pickAirEdition");
  if (mode === "iata" && pickEdition && pickEdition !== defaultIataEdition()) {
    status("Stofopslaget bruger en tidligere DGR-udgave. Foretag et nyt opslag i den gældende udgave.",true);
    return;
  }
  const air = mode === "iata" && currentIataEntries().find(entry => entry.id === search.get("pickAir"));
  const nameIndex = product?.nameIndex ?? 0;
  if (productId && !row?.names[nameIndex]) {
    status("Produktet blev ikke fundet i din produktliste.",true);
    return;
  }
  if (!air && !row?.names.length) return;
  const last = draft.rows.at(-1);
  if (last.id || last.search || last.air.number || last.air.search) {
    if (draft.rows.length >= 30) {
      status("Kladden har allerede 30 godslinjer. Fjern en godslinje, hvis du vil tilføje flere.",true);
      return;
    }
    draft.rows.push(defaultRow());
    paintRows();
  }
  const card = rowArea.lastElementChild;
  if (air) {
    const model = cards.get(card);
    const references = iataReferenceOptions().filter(item => item.record?.number === air.number);
    const choices = options.filter(item => "UN " + item.row.un === air.number);
    if (references.length === 1) chooseIataReference(card,model,references[0]);
    else if (choices.length === 1) select(card,choices[0].row,choices[0].index);
    else {
      model.air.source = "catalog";
      model.air.search = air.number;
      paintIataLookup(card,model,true);
      searchGoods(card.querySelector(".search"),card,model);
    }
  } else if (product || row.names.length === 1) {
    select(card,row,nameIndex,product);
  } else {
    const input = card.querySelector(".search");
    const model = cards.get(card);
    model.search = "UN " + row.un;
    if (mode === "iata") {
      model.air.source = "catalog";
      model.air.search = model.search;
      paintIataLookup(card,model,true);
    }
    input.value = model.search;
    searchGoods(input,card,model,row.id);
  }
}
applyLinkedSelection();

// Freeze the same expanded packing lines used for the PDF, including per-package conversions.
function shipmentSnapshot() {
  const lines = documentLines().map(m => {
    const row = documentRow(m.id);
    const air = mode === "iata" ? iataRecord(m.air) : null;
    const tc = m.battery376 ? m.batteryCategory : byId.has(m.id) ? category(byId.get(m.id)) : "";
    const line = {empty:m.empty,un:air?.number?.replace(/^UN +/,"") || row?.un,
      cl:air?.hazard?.split(" ")[0] || row?.cl,tc,product:m.productName,lq:mode !== "iata" && m.lq};
    if (!m.empty) {
      if (mode === "iata") {
        const unit = m.air.unit;
        if (unit === "L") line.litres = Number(m.air.quantity)*Number(m.count);
        if (unit === "kg" || unit === "kg G") line.kg = Number(unit === "kg G" ? m.air.net : m.air.quantity)*Number(m.count);
        line.lq = /^Y/.test(iataDetails(m.air).instruction || "");
      } else if (mode === "multimodal") {
        line.kg = m.sea.net;
        line.litres = m.sea.litres;
      } else {
        if (m.unit === "kg") line.kg = m.amount;
        if (m.unit === "L") line.litres = m.amount;
        if (allowsSeaLitres(m) && density(m)) {
          if (line.kg) line.litres = converted(m,m.amount,"L");
          if (line.litres && !line.kg) line.kg = converted(m,m.amount,"kg");
        }
      }
      if (row?.cl === "1") line.nem = m.nem;
    }
    return line;
  });
  const exempt = mode === "adr" && pointsResult().eligible === true;
  return JSON.stringify({...draft,shipmentReport:{lines,exempt}});
}
