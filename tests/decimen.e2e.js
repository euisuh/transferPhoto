import assert from 'node:assert/strict';
import { execFile } from 'node:child_process';
import { mkdir, mkdtemp, readFile, rm, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { pathToFileURL } from 'node:url';
import { promisify } from 'node:util';
import { test } from 'node:test';
import { launchCamera, sampleJPEG, serve, writeCameraVideo } from '../tools/optical-fixture.js';

const run = promisify(execFile);
const size = 640;

test('bundled Decimen sender transfers a portable ZIP through the cached receiver', { timeout: 120_000 }, async t => {
  const work = await mkdtemp(join(tmpdir(), 'decimen-camera-'));
  t.after(() => rm(work, { recursive: true, force: true }));
  const source = join(work, 'photos');
  const prepared = join(work, 'prepared');
  const site = join(work, 'site');
  await mkdir(source);
  await writeFile(join(source, 'sample.jpg'), await sampleJPEG());
  await Promise.all([
    run('python3', ['-I', '-S', 'transfer_photos.py', source, '--output', prepared, '--no-open']),
    run('python3', ['tools/build_receiver.py', site]),
  ]);

  const archive = join(prepared, 'photos-001.zip');
  const sender = await launchCamera();
  let frames;
  try {
    const page = await sender.newPage({ viewport: { width: 1200, height: 1000 } });
    await page.goto(pathToFileURL(join(prepared, 'sender.html')).href);
    await page.locator('#cfg-file').setInputFiles(archive);
    await page.waitForFunction(() => document.querySelector('#qr').width > 16);
    // Sample the production canvas. Convert it to luma without filtering module edges.
    frames = await page.locator('#qr').evaluate(async (qr, size) => {
      const rgb = document.createElement('canvas');
      rgb.width = rgb.height = size;
      const ctx = rgb.getContext('2d', { willReadFrequently: true });
      ctx.imageSmoothingEnabled = false;
      const frames = [];
      for (let i = 0; i < 48; i++) {
        ctx.fillStyle = 'white';
        ctx.fillRect(0, 0, size, size);
        ctx.drawImage(qr, 20, 20, size - 40, size - 40);
        const { data } = ctx.getImageData(0, 0, size, size);
        let gray = '';
        for (let offset = 0; offset < data.length; offset += 4) {
          gray += data[offset] < 128 ? '\x10' : '\xeb';
        }
        frames.push(btoa(gray));
        await new Promise(resolve => setTimeout(resolve, 43));
      }
      return frames;
    }, size);
  } finally {
    await sender.close();
  }

  const video = join(work, 'decimen.y4m');
  await writeCameraVideo(video, frames.map(frame => Buffer.from(frame, 'base64')), size, 24);
  const { server, url } = await serve(site);
  t.after(() => server.kill());
  const receiver = await launchCamera(video);
  try {
    const context = await receiver.newContext({ acceptDownloads: true });
    const page = await context.newPage();
    const base = url + '/decimen/v0.5.3/';
    await page.goto(base + 'receive/');
    await page.waitForFunction(() => navigator.serviceWorker.controller);
    await page.goto(url + '/decimen/setup-v0.5.3.html');
    await page.getByText('Receiver cached.', { exact: false }).waitFor();
    await context.setOffline(true);
    await page.goto(base + 'receive/');
    await page.locator('#start').click();
    const save = page.locator('#result a.download');
    await save.waitFor({ timeout: 60_000 });
    const [download] = await Promise.all([page.waitForEvent('download'), save.click()]);
    assert.equal(download.suggestedFilename(), 'photos-001.zip');
    assert.deepEqual(await readFile(await download.path()), await readFile(archive));
  } finally {
    await receiver.close();
  }
});
