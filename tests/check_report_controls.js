/* Exercise the shipped HTML's filtering with a minimal DOM in Node. */
const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");
const path = require("node:path");
const markup = fs.readFileSync(path.join(__dirname, "../examples/batch-live/report.html"), "utf8");
const script = markup.match(/<script>([\s\S]+)<\/script>/)[1];
const rows = [...markup.matchAll(/<details class="[^"]+" data-status="([^"]+)" data-hash="([^"]+)">/g)]
    .map(r => ({dataset:{status:r[1],hash:r[2]},hidden:false}));
function control(value) {
    return {value, listener:null, addEventListener(type, fn) { this.listener=fn; }};
}
const filter = control("all");
const query = control("");
const count = {textContent:""};
const empty = {hidden:true};
const controls = {hidden:true};
const elements = {"#filter":filter,"#query":query,"#count":count,"#empty":empty,"#controls":controls};
vm.runInNewContext(script,{document:{querySelector:(id)=>elements[id],querySelectorAll:()=>rows}},{timeout:200});
assert.equal(controls.hidden,false);
assert.equal(count.textContent,"3 of 3 transactions shown");
filter.value = "confirmed"; filter.listener();
assert.equal(count.textContent,"1 of 3 transactions shown");
assert.match(rows.find(row=>!row.hidden).dataset.hash,/877f652f/);
filter.value = "all"; filter.listener();
query.value = " F37F5D3B "; query.listener();
assert.equal(count.textContent,"1 of 3 transactions shown");
assert.equal(rows.find(row=>!row.hidden).dataset.status,"review");
query.value = "no matching hash"; query.listener();
assert.equal(count.textContent,"0 of 3 transactions shown");
assert.equal(empty.hidden,false);
console.log("Live sample: status filter, hash search and empty-state controls passed.");
