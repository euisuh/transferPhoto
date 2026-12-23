import { execFile, spawn } from 'node:child_process';
import { createWriteStream } from 'node:fs';
import { once } from 'node:events';
import { promisify } from 'node:util';
import QRCode from 'qrcode';
import { chromium } from 'playwright-core';
import { frame } from '../web/protocol.js';

const run = promisify(execFile);

export async function sampleJPEG() {
  const { stdout } = await run('ffmpeg', [
    '-hide_banner', '-loglevel', 'error', '-f', 'lavfi', '-i', 'testsrc2=size=160x120',
    '-frames:v', '1', '-c:v', 'mjpeg', '-f', 'image2pipe', 'pipe:1',
  ], { encoding: 'buffer' });
  return new Uint8Array(stdout);
}

export async function serve(directory) {
  const args = directory
    ? ['-u', '-m', 'http.server', '0', '--bind', '127.0.0.1', '--directory', directory]
    : ['serve.py', '--port', '0'];
  const server = spawn('python3', args, { stdio: ['ignore', 'pipe', 'inherit'] });
  const [address] = await Promise.race([
    once(server.stdout, 'data'),
    once(server, 'exit').then(([code]) => { throw new Error(`serve.py exited with status ${code}`); }),
  ]);
  return { server, url: address.toString().match(/http:\/\/127\.0\.0\.1:\d+/)[0] };
}

export async function cameraVideo(path, transfer, { fps = 3, cameraFPS = 30, drop = 0, blur = 0, moire = 0, ecc = 'M' } = {}) {
  const size = 480;
  const pictures = Array.from({ length: transfer.count }, (_, index) => {
    const modules = QRCode.create(frame(transfer, index), { errorCorrectionLevel: ecc }).modules;
    const scale = Math.floor(size / (modules.size + 8));
    const margin = Math.floor((size - modules.size * scale) / 2);
    const gray = Buffer.alloc(size * size, 235);
    for (let row = 0; row < modules.size; row++) for (let col = 0; col < modules.size; col++) {
      if (!modules.get(row, col)) continue;
      const left = margin + col * scale;
      for (let y = margin + row * scale; y < margin + (row + 1) * scale; y++) {
        gray.fill(16, y * size + left, y * size + left + scale);
      }
    }
    if (!blur && !moire) return gray;
    return gray.map((value, offset) => {
      const x = offset % size;
      const average = blur && x >= blur && x < size - blur
        ? (gray[offset - blur] + value + gray[offset + blur]) / 3 : value;
      const band = moire * Math.sin((x + Math.floor(offset / size)) * 0.7);
      return Math.max(16, Math.min(235, Math.round(average + band)));
    });
  });
  const blank = Buffer.alloc(size * size, 235);
  const samples = Array.from({ length: Math.ceil(2 * transfer.count * cameraFPS / fps) }, (_, sample) => {
    const slot = Math.floor(sample * fps / cameraFPS);
    const missing = drop && slot < transfer.count && (slot + 1) % drop === 0;
    return missing ? blank : pictures[slot % transfer.count];
  });
  await writeCameraVideo(path, samples, size, cameraFPS);
}

export async function writeCameraVideo(path, samples, size, fps) {
  const chroma = Buffer.alloc(size * size / 2, 128);
  const frameHeader = Buffer.from('FRAME\n');
  const video = createWriteStream(path);
  const done = once(video, 'finish');
  video.write(`YUV4MPEG2 W${size} H${size} F${fps}:1 Ip A1:1 C420jpeg\n`);
  for (const gray of samples) {
    if (!video.write(Buffer.concat([frameHeader, gray, chroma]))) await once(video, 'drain');
  }
  video.end();
  await done;
}

export function launchCamera(path) {
  return chromium.launch({
    ...(process.env.CHROME_CHANNEL && { channel: process.env.CHROME_CHANNEL }),
    args: path ? [
      '--use-fake-device-for-media-stream', '--use-fake-ui-for-media-stream',
      `--use-file-for-fake-video-capture=${path}`,
    ] : [],
  });
}
