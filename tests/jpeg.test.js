import assert from 'node:assert/strict';
import { test } from 'node:test';
import { checkDimensions, jpegDimensions } from '../web/jpeg.js';
import { sampleJPEG } from '../tools/optical-fixture.js';

test('JPEG headers expose dimensions before decode and reject invalid sizes', async () => {
  assert.deepEqual(jpegDimensions(await sampleJPEG()), { width: 160, height: 120 });
  assert.equal(jpegDimensions(Uint8Array.of(0xff, 0xd8, 0xff, 0xe0, 0xff, 0xff)), undefined);
  assert.throws(() => checkDimensions({ width: 16384, height: 16384 }), /dimensions/);
  assert.throws(() => checkDimensions({ width: 0, height: 120 }), /dimensions/);
  assert.doesNotThrow(() => checkDimensions({ width: 160, height: 120 }));
});
