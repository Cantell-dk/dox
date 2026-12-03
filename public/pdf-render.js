"use strict";

const options = Object.freeze({
  road: {
    margin:8,image:{type:"jpeg",quality:.95},html2canvas:{scale:2,scrollY:0},
    jsPDF:{unit:"mm",format:"a4",orientation:"portrait"},
    pagebreak:{mode:["css"],avoid:["tr",".pdf-footer",".pdf-notes"]}
  },
  multimodal: {
    margin:0,image:{type:"jpeg",quality:.96},html2canvas:{scale:2,scrollY:0},
    jsPDF:{unit:"mm",format:"a4",orientation:"portrait"},pagebreak:{mode:[]}
  }
});
const blockedTags = ["a","base","button","embed","form","frame","iframe","input","link",
  "meta","object","script","select","source","template","textarea","video"];
DOMPurify.addHook("uponSanitizeAttribute", (node,data) => {
  if (data.attrName === "id" || data.attrName === "name" ||
      (data.attrName === "src" && !/^data:image\/(?:png|jpeg|webp);base64,[A-Za-z0-9+/=]+$/.test(data.attrValue))) {
    data.keepAttr = false;
  }
});
let rendering = false;

addEventListener("message", async event => {
  if (event.source !== parent || event.origin !== location.origin) return;
  const {type, html, design, id} = event.data || {};
  if (type !== "cantell:render" || rendering || !Object.hasOwn(options,design)
      || typeof html !== "string" || html.length > 3_000_000) return;
  rendering = true;
  try {
    const source = document.createElement("div");
    source.append(DOMPurify.sanitize(html,{FORCE_BODY:true,RETURN_DOM_FRAGMENT:true,
      USE_PROFILES:{html:true},ADD_TAGS:["style"],FORBID_TAGS:blockedTags}));
    const node = design === "road" ? source.querySelector(".pdf-paper") : source;
    if (!node) throw new Error("Dokumentindholdet mangler.");
    const blob = await html2pdf().from(node).set(options[design]).outputPdf("blob");
    parent.postMessage({type:"cantell:render-result",id,blob},location.origin);
  } catch (error) {
    console.error(error);
    parent.postMessage({type:"cantell:render-result",id,error:"PDF’en kunne ikke oprettes."},location.origin);
  } finally {rendering = false;}
});
