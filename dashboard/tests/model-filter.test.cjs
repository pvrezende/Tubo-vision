const { test } = require('node:test')
const assert = require('node:assert/strict')
const { buildSync } = require('esbuild')
const path = require('node:path')

function loadApi(fetch) {
  const compiled = buildSync({
    entryPoints: [path.join(__dirname, '../src/api.js')],
    bundle: true, write: false, format: 'cjs', platform: 'node',
    define: { 'import.meta.env': '{}' },
  }).outputFiles[0].text
  const module = { exports: {} }
  new Function('module', 'exports', 'fetch', compiled)(module, module.exports, fetch)
  return module.exports
}

test('model options use only tests from the selected date, across the whole day', async () => {
  const requests = []
  const api = loadApi(async (url) => {
    requests.push(new URL(url))
    return { ok: true, json: async () => ({ models: [
      { model: '2517', total: 12 },
      { model: '2501', total: 5 },
      { model: '0458', total: 1 },
      { model: '2517', total: 3 },
      { model: '9999', total: 0 },
    ] }) }
  })
  const models = await api.getModels({ date: '2026-09-30' })
  assert.deepEqual(models, ['0458', '2501', '2517'])
  assert.equal(requests[0].pathname, '/api/dashboard/model-ranking')
  assert.equal(requests[0].searchParams.get('date'), '2026-09-30')
  assert.equal(requests[0].searchParams.get('turno'), 'todos')
})

test('a day without tests has no individual model options', async () => {
  const api = loadApi(async (url) => ({ ok: true, json: async () => ({
    models: new URL(url).pathname === '/api/dashboard/model-ranking' ? [] : ['2517'],
  }) }))
  assert.deepEqual(await api.getModels({ date: '2026-09-29' }), [])
})

test('failure loading the day does not fall back to registered or older models', async () => {
  const urls = []
  const api = loadApi(async (url) => {
    urls.push(url)
    throw new Error('offline')
  })
  await assert.rejects(api.getModels({ date: '2026-09-30' }), /offline/)
  assert.equal(urls.length, 1)
})

test('changing the date replaces the models instead of accumulating them', async () => {
  const api = loadApi(async (url) => ({ ok: true, json: async () => ({ models: [
    { model: new URL(url).searchParams.get('date') === '2026-09-30' ? '2517' : '2501', total: 1 },
  ] }) }))
  assert.deepEqual(await api.getModels({ date: '2026-09-30' }), ['2517'])
  assert.deepEqual(await api.getModels({ date: '2026-09-29' }), ['2501'])
})

test('summary and chart requests support individual models and all models for the full day', async () => {
  const requests = []
  const api = loadApi(async (url) => {
    requests.push(new URL(url))
    return { ok: true, json: async () => new URL(url).pathname.endsWith('/hourly') ? [] : { kpis: {} } }
  })
  for (const model of ['2517', '']) {
    await api.getSummary('2026-09-30', 'todos', '', model)
    await api.getHourly('2026-09-30', 'todos', '', model)
  }
  assert.equal(requests.length, 4)
  assert.deepEqual(requests.map(url => url.searchParams.get('model') || ''), ['2517', '2517', '', ''])
  assert.ok(requests.every(url => url.searchParams.get('turno') === 'todos'))
})

test('side comparison preserves selected filters and uses full aggregate totals', async () => {
  const requests = []
  const api = loadApi(async url => {
    requests.push(new URL(url))
    return {ok: true, json: async () => ({total: 828, aprovado: 826, reprovado: 2})}
  })
  for (const side of ['A', 'B']) {
    const result = await api.getSideSummary({date: '2026-10-01', turno: '2', model: '2517', side})
    assert.equal(result.total, 828)
  }
  assert.deepEqual(requests.map(url => url.searchParams.get('side')), ['A', 'B'])
  for (const url of requests) {
    assert.equal(url.pathname, '/api/dashboard/summary')
    assert.equal(url.searchParams.get('date'), '2026-10-01')
    assert.equal(url.searchParams.get('turno'), '2')
    assert.equal(url.searchParams.get('model'), '2517')
    assert.equal(url.searchParams.has('limit'), false)
  }
})
test('inspection result filter is sent together with other pagination filters',async()=>{
 let requested
 const api=loadApi(async url=>{requested=new URL(url);return{ok:true,json:async()=>({items:[],total:0,pages:1,page:1})}})
 await api.getInspectionPage({date:'2026-10-20',page:2,side:'B',model:'2517',turno:'1',result:'REPROVADO'})
 assert.equal(requested.searchParams.get('result'),'REPROVADO')
 assert.equal(requested.searchParams.get('side'),'B')
 assert.equal(requested.searchParams.get('page'),'2')
})
