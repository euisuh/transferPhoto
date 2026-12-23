import assert from 'node:assert/strict';
import { mkdtemp, readFile, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { test } from 'node:test';
import { cameraVideo, launchCamera, sampleJPEG, serve } from '../tools/optical-fixture.js';
import { createTransfer } from '../web/protocol.js';

test('camera saves a byte-identical JPEG and withholds an undecodable image', { timeout: 60_000 }, async t => {
  const directory = await mkdtemp(join(tmpdir(), 'qr-camera-'));
  t.after(() => rm(directory, { recursive: true, force: true }));
  const { server, url } = await serve();
  t.after(() => server.kill());

  const jpeg = await sampleJPEG();
  for (const bytes of [jpeg, Uint8Array.of(0xff, 0xd8, 0xff, 0xd9)]) {
    const valid = bytes === jpeg;
    const transfer = await createTransfer(bytes, 'photos/camera.JPEG');
    const video = join(directory, valid ? 'valid.y4m' : 'invalid.y4m');
    await cameraVideo(video, transfer, { drop: 3 });
    const browser = await launchCamera(video);
    try {
      const page = await browser.newPage({ acceptDownloads: true });
      await page.goto(url + '/#receive');
      assert.equal(await page.locator('#save').isHidden(), true);
      await page.locator('#camera').click();
      if (valid) {
        await page.locator('#save').waitFor({ state: 'visible', timeout: 20_000 });
        const [download] = await Promise.all([page.waitForEvent('download'), page.locator('#save').click()]);
        assert.equal(download.suggestedFilename(), 'camera.jpg');
        assert.deepEqual(new Uint8Array(await readFile(await download.path())), jpeg);
      } else {
        await page.getByText('could not be decoded', { exact: false }).waitFor({ timeout: 10_000 });
        assert.equal(await page.locator('#save').isHidden(), true);
      }
    } finally {
      await browser.close();
    }
  }
});
