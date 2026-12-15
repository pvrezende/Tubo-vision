const test = require('node:test')
const assert = require('node:assert/strict')
const {buildSync} = require('esbuild')
const path = require('node:path')
const code = buildSync({entryPoints: [path.join(__dirname, '../src/productionShifts.js')], bundle:true, write:false, format:'cjs', platform:'node'}).outputFiles[0].text
const loaded = {exports:{}}
new Function('module','exports',code)(loaded,loaded.exports)
test('Elgin boundaries use Manaus regardless of browser timezone', () => {
  for (const [time, expected] of [['06:59:59','3'],['07:00:00','1'],['08:41:00','1'],['15:20:00','2'],['23:27:00','3'],['00:00:00','3']]) {
    assert.equal(loaded.exports.determineElginShift(new Date(`2026-10-01T${time}-04:00`)), expected)
  }
})
