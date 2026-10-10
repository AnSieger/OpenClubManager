// Lightweight DOM fixture exercises the real progressive script without browser dependencies.
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
class Node {
  constructor(text = '') { this.textContent = text; this.children = []; this.attrs = {}; this.dataset = {}; this.handlers = {}; }
  append(node) { this.children.push(node); }
  replaceChildren(...nodes) { this.children = nodes; }
  setAttribute(key, value) { this.attrs[key] = value; }
  getAttribute(key) { return this.attrs[key]; }
  addEventListener(event, handler) { this.handlers[event] = handler; }
  querySelector(selector) { return selector === '.sort-button span' ? this.children[0]?.children[1] : null; }
}
function table(labels, data, server = false) {
  const cells = labels.map(label => Object.assign(new Node(label), {classList:{contains:() => false}}));
  const rows = data.map(values => ({cells:values.map(text => Object.assign(new Node(text), {colSpan:1})), selection:{checked:true}}));
  const body = {rows:[...rows], append(row) { this.rows.splice(this.rows.indexOf(row),1); this.rows.push(row); }};
  return {tHead:{rows:[{cells, querySelector:() => server ? {} : null, querySelectorAll:() => cells}]}, tBodies:[body], rows};
}
const dates = table(['Datum'], [['01.12.2026'], ['30.01.2026'], ['07.10.26']]);
const amounts = table(['Betrag'], [['9,00 EUR'], ['1.234,56 EUR'], ['-26,05 EUR'], ['-100,00 EUR']]);
const text = table(['Name'], [['Zulu'], ['äpfel'], ['Alpha']]);
const server = table(['Betrag'], [['100'], ['1']], true);
const document = {documentElement:{lang:'de'}, querySelectorAll:() => [dates,amounts,text,server], createElement:() => new Node(), createTextNode:text => new Node(text)};
vm.runInNewContext(fs.readFileSync('static/sorting.js','utf8'), {document,Intl});
function click(t) { t.tHead.rows[0].cells[0].children[0].handlers.click(); }
function displayed(t) { return t.tBodies[0].rows.map(row => row.cells[0].textContent); }
click(dates); assert.deepEqual(displayed(dates), ['30.01.2026','07.10.26','01.12.2026']);
click(dates); assert.deepEqual(displayed(dates), ['01.12.2026','07.10.26','30.01.2026']);
click(amounts); assert.deepEqual(displayed(amounts), ['-100,00 EUR','-26,05 EUR','9,00 EUR','1.234,56 EUR']);
click(amounts); assert.deepEqual(displayed(amounts), ['1.234,56 EUR','9,00 EUR','-26,05 EUR','-100,00 EUR']);
assert.equal(amounts.tHead.rows[0].cells[0].getAttribute('aria-sort'),'descending');
click(text); assert.deepEqual(displayed(text), ['Alpha','äpfel','Zulu']);
assert.ok(amounts.tBodies[0].rows.every(row => amounts.rows.includes(row) && row.selection.checked));
assert.equal(server.tHead.rows[0].cells[0].children.length,0);
console.log('Preview sorting: dates, signed amounts, thousands, text, toggling, selection retention and server isolation passed.');
