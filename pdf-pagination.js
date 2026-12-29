"use strict";
function paginatePages(source,template,continuation) {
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

  return pages;
}
