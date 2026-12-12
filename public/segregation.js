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

function checkGoodsPair(a,b,mode,edition) {
  const issues = [];
  const note = (text,block=false) => issues.push({text,block});
  const explosive = line => line.labels.some(label => label.startsWith("1"));
  if (mode !== "iata") {
    const [ex,other] = explosive(a) ? [a,b] : [b,a];
    if (a.empty || b.empty) note("ADR · Kontrollér betingelserne for tomme, urensede emballager.");
    else if (a.bulk || b.bulk) note("ADR · Tank- eller bulktransport kræver særskilt vurdering.");
    else if (!a.labels.length || !b.labels.length) note("ADR · Faresedler mangler til kontrollen.");
    else if (explosive(ex)) {
      if (ex.lq || other.lq) {
        if (other.lq && /^1\.[12356]/.test(ex.labels[0]) && !["UN 0161","UN 0499"].includes(ex.number)) {
          note("ADR · Sammenlæsning med begrænsede mængder er forbudt efter 7.5.2.4.",mode === "adr");
        } else note("ADR · Kontrollér betingelserne for begrænsede mængder efter 7.5.2.4.");
      }
      else if (explosive(other) && /^1\.\d[A-Z]$/.test(ex.labels[0]) && /^1\.\d[A-Z]$/.test(other.labels[0])) {
        const groups = [ex.labels[0].at(-1),other.labels[0].at(-1)];
        const restricted = groups[0] !== groups[1] && (groups.includes("A") || groups.includes("L") ||
          (groups.some(group => ["F","H","J"].includes(group)) && !groups.includes("S")));
        if (restricted) note("ADR · Forenelighedsgrupperne må ikke sammenlæsses efter 7.5.2.2.",mode === "adr");
        else note("ADR · Kontrollér betingelserne for forenelighedsgrupperne efter 7.5.2.2.");
      }
      else if (ex.labels[0].startsWith("1.") && ex.labels[0] !== "1.4S" && !explosive(other) &&
          ["2.1","2.2","2.3","3","4.1","4.2","4.3","5.2","6.1","6.2","7","8"].includes(other.labels[0])) {
        note("ADR · Sammenlæsning af disse kolli er forbudt efter 7.5.2.1. Brug særskilte transportdokumenter efter 5.4.1.4.2.",mode === "adr");
      } else note("ADR · Kontrollér faresedler, forenelighedsgrupper og eventuelle særbestemmelser efter 7.5.2.");
    }
  }
  if (mode === "multimodal") {
    if (!a.sea || !b.sea || a.lq || b.lq || a.bulk || b.bulk) {
      note("IMDG · Kontrollér de konkrete tabelposter og transportvilkår efter kapitel 7.2.");
    } else {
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
          else if (!group && !segregationClasses[code]) note("IMDG · Vurder særbestemmelse " + code + " i kolonne 16b.");
        }
      }
    }
  }
  if (mode === "iata") {
    if (edition !== "67" || !a.labels.length || !b.labels.length) {
      note("IATA · Kontrollér de valgte poster efter DGR 9.3.2 og den gældende tabel 9.3.A.");
    } else {
      const classOneConflict = (left,right) => /^1\.\d[A-Z]$/.test(left.labels[0]) && left.labels[0] !== "1.4S" &&
        right.labels.some(label => ["2.1","2.2","2.3","3","4.1","4.2","4.3","5.1","5.2","8"].includes(label));
      if (explosive(a) && explosive(b)) note("IATA · Kontrollér klasse 1-bestemmelserne efter 9.3.2.2.");
      const pairs = ["3/5.1","4.2/5.1","4.3/8"];
      const battery = line => ["UN 3090","UN 3480","UN 3551"].includes(line.number);
      const batteryConflict = (left,right) => battery(left) && right.labels.some(x => (["2.1","3","4.1","5.1"].includes(x) || (x.startsWith("1.") && x !== "1.4S")));
      const conflict = a.labels.some(x => b.labels.some(y => pairs.includes([x,y].sort().join("/")))) ||
        batteryConflict(a,b) || batteryConflict(b,a) || classOneConflict(a,b) || classOneConflict(b,a);
      if (conflict) {
        const shared = a.overpacks.some(id => id && b.overpacks.includes(id));
        note(shared ? "IATA · Disse kolli kræver adskillelse og må ikke være i samme overpack (tabel 9.3.A)." :
          "IATA · Disse kolli kræver adskillelse ved lastning efter tabel 9.3.A.",shared);
      }
    }
  }
  return issues.filter((item,index) => issues.findIndex(other => other.text === item.text) === index);
}
