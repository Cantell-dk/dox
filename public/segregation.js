"use strict";

// IMDG 42-24, 7.2.4. X requires consulting the individual DGL entries.
const seaClasses = ["2.1","2.2","2.3","3","4.1","4.2","4.3","5.1","5.2","6.1","6.2","7","8","9"];
const seaMatrix = [
  "XXX212222X421X","XXX1X1XX1X21XX","XXX2X2XX2X21XX","212XX2222X32XX",
  "1XXXX1X12X321X",
  "21221X1221321X","2XX2X1X22X221X","2XX2122X21312X","21222222X1322X",
  "XXXXX1X11X1XXX","4223332331X33X","211222212X3X2X","1XXX11122X32XX","XXXXXXXXXXXXXX"
];
const separatedGroups = {SG35:"SGG1",SG36:"SGG18",SG38:"SGG2",SG42:"SGG3",SG45:"SGG4",
  SG47:"SGG5",SG49:"SGG6",SG51:"SGG8",SG54:"SGG11",SG56:"SGG12",SG58:"SGG13",
  SG59:"SGG14",SG60:"SGG16",SG61:"SGG15"};
const awayGroups = {SG20:"SGG1",SG21:"SGG18",SG24:"SGG17",SG30:"SGG7",SG31:"SGG9",SG32:"SGG10",SG33:"SGG15"};
const segregationClasses = {SG7:"3",SG8:"4.1",SG9:"4.3",SG10:"5.1",SG11:"6.2",SG12:"7",SG13:"8",
  SG15:"3",SG16:"4.1",SG17:"5.1",SG18:"6.2",SG19:"7"};
const hazardNumbers = text => String(text || "").match(/\b[1-9](?:\.\d)?[A-Z]?\b/g) || [];

// IMDG 42-24, 7.2.5.2. The consignor, not the software, assesses an
// unassigned N.O.S. substance under 3.1.4.2 and 5.4.1.5.11.1.
const sggNames = new Map([
  ["SGG1","Syrer"],["SGG2","Ammoniumforbindelser"],["SGG3","Bromater"],
  ["SGG4","Chlorater"],["SGG5","Chloritter"],["SGG6","Cyanider"],
  ["SGG7","Tungmetaller og deres salte (inkl. organometalliske forbindelser)"],
  ["SGG8","Hypochloritter"],["SGG9","Bly og dets forbindelser"],
  ["SGG10","Flydende halogenerede kulbrinter"],["SGG11","Kviksølv og dets forbindelser"],
  ["SGG12","Nitritter og blandinger heraf"],["SGG13","Perchlorater"],
  ["SGG14","Permanganater"],["SGG15","Pulveriserede metaller"],
  ["SGG16","Peroxider"],["SGG17","Azider"],["SGG18","Alkalier"]
]);
// Supplement the unambiguous DGL index with group memberships explicitly
// listed in 3.1.4.4 of MSC.556(108) but absent from imdg-segregation.json.
// Do not infer the other stowage/segregation codes for these entries.
const listedSggSupplement = {
  SGG1:"1182 1183 1238 1242 1295 1722 1745 1746 1796 1826 2031 2032 2407 2438 2495 2740 2742 2743 2744 2988 3362",
  SGG2:"0004 0222 0402 1835 2683",
  SGG7:"0129 0130 0135", SGG9:"0129 0130", SGG11:"0135",
  SGG17:"0129 0224", SGG18:"1163 1244 1835 2029 2683 3073"
};
function listedSgg(un,codes) {
  return [...new Set([...(codes || []).filter(code => sggNames.has(code)),
    ...Object.entries(listedSggSupplement).filter(([,numbers]) => numbers.split(" ").includes(un)).map(([code]) => code)])];
}
function mayAssignSgg(row,nameIndex,codes) {
  const name = row?.names?.[nameIndex]?.[1] || "";
  // The provision addresses substances, mixtures, solutions and preparations,
  // not articles. DGL entries already assigned to a group need no declaration.
  return /\bN\.\s*O\.\s*S\./i.test(name) && !/^(?:ARTICLES?|COMPONENTS)\b/i.test(name) &&
    !listedSgg(row.un,codes).length;
}
function normalizedSgg(value) {
  if (value === "none") return value;
  if (typeof value !== "string" || !value) return "";
  const codes = value.split(" ");
  return codes.every(code => sggNames.has(code)) ? [...new Set(codes)].join(" ") : "";
}
function chosenSgg(value) {
  const choice = normalizedSgg(value);
  return choice && choice !== "none" ? choice.split(" ") : [];
}


function checkGoodsPair(a,b,mode,edition) {
  const issues = [];
  const note = (text,block=false) => issues.push({text,block});
  const explosive = line => line.labels.some(label => label.startsWith("1"));
  if (mode !== "iata") {
    const regulation = mode === "rid" ? "RID" : "ADR";
    const [ex,other] = explosive(a) ? [a,b] : [b,a];
    if (!a.empty && !b.empty && !a.bulk && !b.bulk && a.labels.length && b.labels.length && explosive(ex)) {
      if (ex.lq || other.lq) {
        if (other.lq && /^1\.[12356]/.test(ex.labels[0]) && !["UN 0161","UN 0499"].includes(ex.number)) {
          note(regulation + " · Sammenlæsning med begrænsede mængder er forbudt efter 7.5.2.4.",mode === "adr" || mode === "rid");
        }
      }
      else if (explosive(other) && /^1\.\d[A-Z]$/.test(ex.labels[0]) && /^1\.\d[A-Z]$/.test(other.labels[0])) {
        const groups = [ex.labels[0].at(-1),other.labels[0].at(-1)];
        const restricted = groups[0] !== groups[1] && (groups.includes("A") || groups.includes("L") ||
          (groups.some(group => ["F","H","J"].includes(group)) && !groups.includes("S")));
        if (restricted) note(regulation + " · Forenelighedsgrupperne må ikke sammenlæsses efter 7.5.2.2.",mode === "adr" || mode === "rid");
      }
      else if (ex.labels[0].startsWith("1.") && ex.labels[0] !== "1.4S" && !explosive(other) &&
          ["2.1","2.2","2.3","3","4.1","4.2","4.3","5.2","6.1","6.2","7","8"].includes(other.labels[0])) {
        note(regulation + " · Sammenlæsning af disse kolli er forbudt efter 7.5.2.1. Brug særskilte transportdokumenter efter 5.4.1.4.2.",mode === "adr" || mode === "rid");
      }
    }
  }
  if (mode === "multimodal" && a.sea && b.sea && !a.lq && !b.lq && !a.bulk && !b.bulk) {
    let level = 0;
    for (const x of a.sea) for (const y of b.sea) {
      const value = seaMatrix[seaClasses.indexOf(x)]?.[seaClasses.indexOf(y)];
      level = Math.max(level,Number(value) || 0);
    }
    if (level) note("IMDG · Den generelle klasseregel i 7.2.4 angiver adskillelseskode " + level + ". Kontrollér kolonne 16b og den faktiske stuvning.");
    for (const [left,right] of [[a,b],[b,a]]) {
      for (const code of left.sea.filter(c => /^SG\d/.test(c))) {
        const group = separatedGroups[code] || awayGroups[code];
        if (group && right.sea.includes(group)) note("IMDG · " + code + " og " + group + " medfører krav om adskillelse. Kontrollér stuvningen efter kolonne 16b.");
        else if (segregationClasses[code] && right.sea.includes(segregationClasses[code]))
          note("IMDG · " + code + " kræver adskillelse fra klasse " + segregationClasses[code] + ".");
      }
    }
  }
  if (mode === "iata" && edition === "67" && a.labels.length && b.labels.length) {
    const classOneConflict = (left,right) => /^1\.\d[A-Z]$/.test(left.labels[0]) && left.labels[0] !== "1.4S" &&
      right.labels.some(label => ["2.1","2.2","2.3","3","4.1","4.2","4.3","5.1","5.2","8"].includes(label));
    const pairs = ["3/5.1","4.2/5.1","4.3/8"];
    const battery = line => ["UN 3090","UN 3480","UN 3551"].includes(line.number);
    const batteryConflict = (left,right) => battery(left) && right.labels.some(x => (["2.1","3","4.1","5.1"].includes(x) || (x.startsWith("1.") && x !== "1.4S")));
    const conflict = a.labels.some(x => b.labels.some(y => pairs.includes([x,y].sort().join("/")))) ||
      batteryConflict(a,b) || batteryConflict(b,a) || classOneConflict(a,b) || classOneConflict(b,a);
    if (conflict) {
      const shared = a.overpacks.some(id => id && b.overpacks.includes(id));
      if (a.packageOwner && a.packageOwner === b.packageOwner)
        note("IATA · Disse stoffer kræver adskillelse og må ikke sammenpakkes.",true);
      else note(shared ? "IATA · Disse kolli kræver adskillelse og må ikke være i samme overpack (tabel 9.3.A)." :
        "IATA · Disse kolli kræver adskillelse ved lastning efter tabel 9.3.A.",shared);
    }
  }
  return issues.filter((item,index) => issues.findIndex(other => other.text === item.text) === index);
}
