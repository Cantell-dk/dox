"use strict";

const legacyData = JSON.parse(document.querySelector("#bootstrap").textContent);
const legacyValues = new Map(Object.entries(legacyData.draft));
const changes = new Map();
let clearLegacy = false, legacyTimer;
const legacyEscape = value => String(value).replace(/[&<>"']/g, c =>
  ({"&":"&amp;", "<":"&lt;", ">":"&gt;", '"':"&quot;", "'":"&#39;"}[c]));
function legacyStatus(text) {
  const status = document.querySelector("#legacy-status");
  status.textContent = text;
  status.hidden = !text;
}
function persistLegacy(reset = false) {
  clearTimeout(legacyTimer);
  const items = [...(clearLegacy ? [["clear"]] : []),...changes];
  if (items.length) parent.postMessage({type:"cantell:draft",changes:items,reset},"*");
  clearLegacy = false;
  changes.clear();
}
function updateLegacy(key,value) {
  changes.set(key,value);
  clearTimeout(legacyTimer);
  legacyTimer = setTimeout(persistLegacy,35);
}
const legacyStorage = {
  getItem(key) {return legacyValues.get(key) ?? null;},
  setItem(key,value) {
    value = String(value);
    if (legacyValues.get(key) === value) return;
    legacyValues.set(key,value);
    updateLegacy(key,value);
  },
  removeItem(key) {legacyValues.delete(key);updateLegacy(key,null);},
  clear() {clearLegacy = true;legacyValues.clear();changes.clear();}
};
addEventListener("message", event => {
  if (event.source !== parent) return;
  if (event.data?.type === "cantell:save-now") persistLegacy();
  if (event.data?.type === "cantell:pdf-result") {
    legacyStatus(event.data.error || "PDF klar til gennemsyn.");
  }
});
addEventListener("DOMContentLoaded", () => {
  new ResizeObserver(() => parent.postMessage({type:"cantell:height",height:document.body.scrollHeight},"*")).observe(document.body);
});
