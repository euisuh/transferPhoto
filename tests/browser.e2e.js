import assert from 'node:assert/strict';
import { mkdtemp, readFile, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { test } from 'node:test';
import jsQR from 'jsqr';
import { cameraVideo, launchCamera, sampleJPEG, serve } from '../tools/optical-fixture.js';
import { createTransfer } from '../web/protocol.js';

test('camera saves a byte-identical JPEG and withholds an undecodable image', { timeout: 60_000 }, async t => {
  const directory = await mkdtemp(join(tmpdir(), 'qr-camera-'));
  t.after(() => rm(directory, { recursive: true, force: true }));
  const { server, url } = await serve();
  t.after(() => server.kill());

  const jpeg = await sampleJPEG();
  const oversized = Uint8Array.of(0xff, 0xd8, 0xff, 0xc0, 0, 11, 8, 0x40, 0, 0x40, 0, 1, 1, 0x11, 0, 0xff, 0xd9);
  for (const bytes of [jpeg, Uint8Array.of(0xff, 0xd8, 0xff, 0xd9), oversized]) {
    const valid = bytes === jpeg;
    const transfer = await createTransfer(bytes, 'photos/camera.JPEG');
    const video = join(directory, valid ? 'valid.y4m' : 'invalid.y4m');
    await cameraVideo(video, transfer, { drop: 3 });
    const browser = await launchCamera(video);
    try {
      const page = await browser.newPage({ acceptDownloads: true });
      if (valid) {
        await page.goto(url);
        await page.locator('#photos').setInputFiles({ name: 'camera.jpg', mimeType: 'image/jpeg', buffer: Buffer.from(jpeg) });
        await page.waitForFunction(() => !document.querySelector('#next').disabled);
        for (let index = 0; index < transfer.count; index++) {
          const pixels = await page.locator('#qr').evaluate(canvas => {
            const { width, height } = canvas;
            return { width, height, data: new Uint8Array(canvas.getContext('2d').getImageData(0, 0, width, height).data.buffer).toBase64() };
          });
          const code = jsQR(new Uint8ClampedArray(Buffer.from(pixels.data, 'base64')), pixels.width, pixels.height);
          assert.equal(JSON.parse(code.data)[4], index);
          await page.locator('#next').click();
        }
      } else {
        await page.addInitScript(() => {
          window.createImageBitmap = () => { throw new Error('Unexpected JPEG allocation'); };
        });
      }
      await page.goto(url + '/#receive');
      await page.reload();
      assert.equal(await page.locator('#save').isHidden(), true);
      await page.locator('#camera').click();
      if (valid) {
        await page.locator('#save').waitFor({ state: 'visible', timeout: 20_000 });
        const [download] = await Promise.all([page.waitForEvent('download'), page.locator('#save').click()]);
        assert.equal(download.suggestedFilename(), 'camera.jpg');
        assert.deepEqual(new Uint8Array(await readFile(await download.path())), jpeg);
      } else {
        const error = bytes === oversized ? 'exceeds the supported dimensions' : 'could not be decoded';
        await page.getByText(error, { exact: false }).waitFor({ timeout: 10_000 });
        assert.equal(await page.locator('#save').isHidden(), true);
      }
    } finally {
      await browser.close();
    }
  }
});
