"use strict";

function adrFieldText(column, value = "") {
  if (column === "6") return value.trim().replace(/,?\s+(?=\d)/g, ", ");
  if (["8", "9a", "9b"].includes(column)) {
    return value.trim().replace(/,?\s+(?=[A-Z]+\d)/g, ", ");
  }
  return value;
}

function adrNoteText(note = "") {
  return (note || "").replace("Kontrollér de særlige dokumentkrav til klasse 1 i ADR 5.4.1.2.1.", "").trim();
}

// Show the section in the picker and catalogue, leaving the declaration value intact.
function iataInstructionLabel(type, instruction) {
  return type === "cao-ia" ? instruction + " IA" : instruction;
}

// Keep exact words such as “hø” ahead of partial matches such as “højst”.
function catalogMatches(items, words) {
  if (!words.length) return items;
  const exact = [], partial = [];
  for (const item of items) {
    if (!words.every(word => item.text.includes(word))) continue;
    const tokens = item.text.split(/[^\p{L}\p{N}]+/u);
    (words.every(word => tokens.includes(word)) ? exact : partial).push(item);
  }
  return exact.concat(partial);
}

function imdgSupplementRows(catalog, supplement) {
  const adr = new Map(catalog.map(row => [row.un, row]));
  return Object.entries(supplement).map(([un, sea]) => {
    const road = adr.get(un);
    const names = sea.names || [];
    return {un, id:road?.id || un + "-imdg", cl:sea.c?.["5"]?.split(" ")[0] || road?.cl,
      da:road?.da || names[0][0], en:road?.en || names[0][1], names, c:sea.c || {},
      note:sea.note || "", seaOnly:true};
  });
}

const innerTypes = new Map([
  ["Spraydåse(r)","spray can(s)"],["Glasflaske(r)","glass bottle(s)"],
  ["Plastflaske(r)","plastic bottle(s)"],["Metalflaske(r)","metal bottle(s)"],
  ["Metaldåse(r)","metal can(s)"],["Plastdunk(e)","plastic jerrican(s)"],
  ["Glasbeholder(e)","glass container(s)"],["Plastbeholder(e)","plastic container(s)"],
  ["Pose(r)","bag(s)"],["Tube(r)","tube(s)"]
]);

// IMDG 42-24, Dangerous Goods List. Only unambiguous extracted combinations
// of class, subsidiary risks and segregation codes are indexed by UN number.
function imdgSegregationIndex(groups) {
  return new Map(Object.entries(groups || {}).flatMap(([signature,numbers]) =>
    numbers.split(" ").map(number => [number,signature.split(" ")])));
}
