import assert from 'node:assert/strict';
import { mkdtemp, readFile, rm } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { createTransfer } from '../web/protocol.js';
import { cameraVideo, launchCamera, sampleJPEG, serve } from './optical-fixture.js';

const directory = await mkdtemp(join(tmpdir(), 'qr-bench-'));
const { server, url } = await serve();
try {
  const transfer = await createTransfer(await sampleJPEG(), 'benchmark.jpg');
  for (const profile of [
    { fps: 3, cameraFPS: 30, ecc: 'M' },
    { fps: 6, cameraFPS: 24, ecc: 'M', blur: 1, moire: 15, drop: 3 },
    { fps: 6, cameraFPS: 24, ecc: 'Q', blur: 1, moire: 15, drop: 3 },
  ]) {
    const video = join(directory, 'camera.y4m');
    await cameraVideo(video, transfer, profile);
    const browser = await launchCamera(video);
    let successes = 0;
    let totalSeconds = 0;
    try {
      for (let trial = 0; trial < 3; trial++) {
        const page = await browser.newPage({ acceptDownloads: true });
        try {
          await page.goto(url + '/#receive');
          const started = performance.now();
          await page.locator('#camera').click();
          await page.locator('#save').waitFor({ state: 'visible', timeout: 20_000 });
          const seconds = (performance.now() - started) / 1000;
          const [download] = await Promise.all([page.waitForEvent('download'), page.locator('#save').click()]);
          assert.deepEqual(new Uint8Array(await readFile(await download.path())), transfer.bytes);
          successes++;
          totalSeconds += seconds;
        } catch (error) {
          console.error(error.message);
        } finally {
          await page.context().close();
        }
      }
    } finally {
      await browser.close();
    }
    console.log(JSON.stringify({ ...profile, bytes: transfer.bytes.length, successes, trials: 3,
      bytesPerSecond: successes ? Math.round(successes * transfer.bytes.length / totalSeconds) : null }));
    if (!successes) process.exitCode = 1;
  }
} finally {
  server.kill();
  await rm(directory, { recursive: true, force: true });
}
