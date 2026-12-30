"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const root = path.join(__dirname,"..");
const context = vm.createContext({assert,
  table:JSON.parse(fs.readFileSync(path.join(root,"imdg-segregation.json"),"utf8")),
  rows:JSON.parse(fs.readFileSync(path.join(root,"catalog-2027.json"),"utf8"))});
vm.runInContext(fs.readFileSync(path.join(root,"public/adr-display.js"),"utf8"),context);
vm.runInContext(fs.readFileSync(path.join(root,"public/segregation.js"),"utf8"),context);
vm.runInContext(`
  const index = imdgSegregationIndex(table);
  const row = un => rows.find(r => r.un === un);
  const eligible = un => mayAssignSgg(row(un),0,index.get(un));
  assert.equal(sggNames.size,18);
  for (const un of ["1760","1993","2922","3082"]) assert.ok(eligible(un),un);
  for (const un of ["1789","1824","3264","3266","2742","2988","3362","3537"]) assert.ok(!eligible(un),un);
  assert.ok(listedSgg("2742",index.get("2742")).includes("SGG1"));
  assert.equal(normalizedSgg("SGG1 SGG7 SGG1"),"SGG1 SGG7");
  assert.equal(normalizedSgg("SGG99"),"");
  assert.equal(normalizedSgg("none"),"none");
  assert.equal(chosenSgg("none").length,0);
  assert.equal(chosenSgg("SGG18")[0],"SGG18");
  const acid = {number:"UN 1789",labels:["8"],sea:index.get("1789"),lq:false,bulk:false};
  const alkali = {number:"UN 1760",labels:["8"],sea:[...index.get("1760"),...chosenSgg("SGG18")],lq:false,bulk:false};
  assert.ok(checkGoodsPair(acid,alkali,"multimodal","").some(x=>x.text.includes("SG36 og SGG18")));
  assert.ok(!checkGoodsPair(acid,{...alkali,sea:index.get("1760")},"multimodal","").some(x=>x.text.includes("SG36 og SGG18")));
`,context);
console.log("IMDG segregation group tests passed");
