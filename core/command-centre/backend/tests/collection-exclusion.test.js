const test = require('node:test');
const assert = require('node:assert');
const { permittedRows } = require('../connectors/collection-exclusion');

const KEY = 'INTELLIGENCE_METADATA_ONLY_SOURCES';
const REGISTRY = [{ source_id: 'id-a', source_name: 'Made-up Wire' }, { source_id: 'id-b', source_name: 'Open Source' }];
const ROWS = [{ source_id: 'id-a' }, { source_id: 'id-b' }, { source_id: 'unknown' }];
const read = async () => REGISTRY;
const ids = async (value, reader = read) => (await permittedRows(ROWS, reader, { [KEY]: value })).map((r) => r.source_id);

test('unrestricted settings change nothing', async () => {
  for (const value of [undefined, '', 'none', 'Made-up Wire=full']) assert.deepStrictEqual(await ids(value), ['id-a', 'id-b', 'unknown']);
});

test('a listed source and unidentifiable rows are left out; headline permission keeps it', async () => {
  for (const value of ['Made-up Wire', 'id-a', 'id-a=metadata']) assert.deepStrictEqual(await ids(value), ['id-b']);
  assert.deepStrictEqual(await ids('id-a=metadata+ai'), ['id-a', 'id-b']);
});

test('an untrusted setting or unreadable registry excludes every row', async () => {
  assert.deepStrictEqual(await ids('No such source'), []);
  assert.deepStrictEqual(await ids('id-a,id-a=metadata+ai'), []);
  assert.deepStrictEqual(await ids('id-a', async () => { throw new Error('down'); }), []);
});
