"use strict";

const settings = {
  margin:0,image:{type:"jpeg",quality:.96},html2canvas:{scale:2,scrollY:0},
  jsPDF:{unit:"mm",format:"a4",orientation:"portrait"},pagebreak:{mode:[]}
};
const blockedTags = ["a","base","button","embed","form","frame","iframe","input","link",
  "meta","object","script","select","source","template","textarea","video"];
DOMPurify.addHook("uponSanitizeAttribute", (node,data) => {
  if (data.attrName === "id" || data.attrName === "name" ||
      (data.attrName === "src" && data.attrValue !== "/assets/logo.png" && !/^data:image\/(?:png|jpeg|webp);base64,[A-Za-z0-9+/=]+$/.test(data.attrValue))) {
    data.keepAttr = false;
  }
});
let rendering = false;

async function renderPages(source, template, continuation) {
  const rows = [...template.querySelector("tbody").rows];
  for (const design of new Set([template,continuation])) {
    design.remove();
    design.querySelector("tbody").replaceChildren();
  }
  document.body.append(source);
  const pages = [];
  const appendPage = () => {
    const page = (pages.length ? continuation : template).cloneNode(true);
    pages.push(page);
    source.append(page);
    return page;
  };
  const pageFits = page => {
    const form = page.querySelector(".pdf-form");
    return form.scrollHeight <= form.clientHeight + 1;
  };

  const measure = document.createElement("canvas").getContext("2d");
  function wrapPackaging(row) {
    const label = row.querySelector(".pdf-pack-da");
    if (!label || !label.textContent.includes("\u00ad")) return;
    const cell = label.parentElement;
    const style = getComputedStyle(cell);
    const width = cell.clientWidth - parseFloat(style.paddingLeft) - parseFloat(style.paddingRight);
    measure.font = style.fontSize + " " + style.fontFamily;
    const runs = label.textContent.split(/(\s+)/);
    label.replaceChildren();
    for (const run of runs) {
      const plain = run.replaceAll("\u00ad","");
      if (run.includes("\u00ad") && measure.measureText(plain).width > width) {
        const parts = run.split("\u00ad");
        label.append(parts.shift());
        for (const part of parts) label.append("-",document.createElement("br"),part);
      } else {
        label.append(plain);
      }
    }
  }

  function appendRows(body, block) {
    for (const row of block) {
      const previous = body.lastElementChild;
      const sameGoods = row.dataset.iataGoods !== undefined && row.dataset.iataGoods === previous?.dataset.iataGoods;
      row.classList.toggle("iata-repeat-identification",sameGoods);
      row.classList.toggle("iata-repeat-packaging",sameGoods && row.dataset.iataPack === previous.dataset.iataPack);
      body.append(row);
      wrapPackaging(row);
    }
  }

  let current = appendPage();
  let body = current.querySelector("tbody");
  for (let index = 0; index < rows.length; index++) {
    const row = rows[index];
    const block = [row];
    while (block.at(-1).hasAttribute("data-keep-next") && index + 1 < rows.length) block.push(rows[++index]);
    appendRows(body,block);
    if (!pageFits(current)) {
      if (body.rows.length === block.length) throw new Error("Godslinjen er for lang til en side.");
      current = appendPage();
      body = current.querySelector("tbody");
      for (const row of block) row.remove();
      appendRows(body,block);
    }
    if (!pageFits(current)) throw new Error("Godslinjen er for lang til en side.");
  }
  pages.forEach((page,index) => {
    page.querySelector(".pdf-page-number").textContent = `Page ${index + 1} of ${pages.length}`;
  });

  const first = html2pdf().set(settings).from(pages[0]).toCanvas();
  const pdf = await first.toPdf().get("pdf");
  const preview = [];
  for (const [index,page] of pages.entries()) {
    const canvas = index === 0 ? await first.get("canvas") :
      await html2pdf().set(settings).from(page).toCanvas().get("canvas");
    const image = await new Promise(resolve => canvas.toBlob(resolve,"image/jpeg",.96));
    if (image) preview.push(image);
    if (index > 0) {
      pdf.addPage("a4","portrait");
      pdf.addImage(canvas.toDataURL("image/jpeg",.96),"JPEG",0,0,210,210 * canvas.height / canvas.width);
    }
  }
  return {blob:pdf.output("blob"),pages:preview.length === pages.length ? preview : []};
}

addEventListener("message", async event => {
  if (event.source !== parent || event.origin !== location.origin) return;
  const {type, html, design, id} = event.data || {};
  if (type !== "cantell:render" || rendering || !["road","rid","multimodal","iata"].includes(design)
      || typeof html !== "string" || html.length > 4_500_000) return;
  rendering = true;
  const source = document.createElement("div");
  try {
    source.append(DOMPurify.sanitize(html,{FORCE_BODY:true,RETURN_DOM_FRAGMENT:true,
      USE_PROFILES:{html:true},ADD_TAGS:["style"],FORBID_TAGS:blockedTags}));
    const node = source.querySelector(".pdf-paper:not(.pdf-continuation)");
    const continuation = source.querySelector(".pdf-continuation") || node;
    if (!node) throw new Error("Dokumentindholdet mangler.");
    const result = await renderPages(source,node,continuation);
    parent.postMessage({type:"cantell:render-result",id,...result},location.origin);
  } catch (error) {
    console.error(error);
    parent.postMessage({type:"cantell:render-result",id,error: error.message === "Godslinjen er for lang til en side." ? error.message : "PDF’en kunne ikke oprettes."},location.origin);
  } finally {
    source.remove();
    rendering = false;
  }
});
