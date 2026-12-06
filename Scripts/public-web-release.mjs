import assert from 'node:assert/strict';
import { writeFile } from 'node:fs/promises';
import { chromium } from 'playwright';

const origin = 'https://play.wolvestv.com/';
const browser = await chromium.launch({ channel: 'chrome' });
const page = await browser.newPage();
const errors = [];
const measurements = [];
page.on('pageerror', error => errors.push(error.name));

async function play(kind, button) {
  const video = page.locator('video');
  await video.evaluate(element => { element.muted = true; });
  const start = Date.now();
  await button.click();
  await page.waitForFunction(() => {
    const player = document.querySelector('video');
    return !player.paused && player.readyState >= 2 && player.videoWidth > 0;
  });
  const firstFrame = await video.evaluate(element => new Promise(resolve => {
    element.requestVideoFrameCallback(() => resolve(Date.now()));
  }));
  const sample = await video.evaluate(async element => {
    const start = element.currentTime;
    const frames = element.getVideoPlaybackQuality().totalVideoFrames;
    let waits = 0;
    function recordWait() { waits += 1; }
    element.addEventListener('waiting', recordWait);
    await new Promise(resolve => setTimeout(resolve, 6000));
    element.removeEventListener('waiting', recordWait);
    return {
      secondsPlayed: element.currentTime - start,
      frames: element.getVideoPlaybackQuality().totalVideoFrames - frames,
      waits
    };
  });
  assert.ok(sample.frames > 10 && sample.secondsPlayed > 4.5, kind);
  measurements.push({ kind, firstFrameMs: firstFrame - start, ...sample });
}

try {
  assert.equal((await page.goto(origin)).status(), 200);
  await page.locator('#demo').click();
  await page.locator('#source').waitFor({ state: 'hidden' });
  const search = page.locator('#search');
  await search.fill('North test signal');
  const north = page.locator('.row').filter({ hasText: 'North test signal' }).first();
  await north.focus();
  await page.keyboard.press('ArrowRight');
  await page.keyboard.press('Enter');
  const rows = page.locator('#programme[open] #programme-list p');
  await rows.first().waitFor();
  const guideRows = await rows.count();
  assert.ok(guideRows > 0);
  await page.keyboard.press('Escape');
  await play('live', north);
  await search.fill('South test signal');
  await play('channel change', page.locator('.row').filter({ hasText: 'South test signal' }).first());
  await page.locator('[data-view="movies"]').click();
  await search.fill('Motion test film');
  await play('movie', page.getByRole('button', { name: 'Motion test film', exact: true }));
  await page.locator('[data-view="series"]').click();
  await search.fill('Studio tests');
  await page.getByRole('button', { name: 'Studio tests', exact: true }).click();
  await play('episode', page.locator('.row').filter({ hasText: /^S\d+ · E\d+ · / }).first());
  await page.locator('#stop').click();
  assert.equal(await page.locator('#status').innerText(), 'Stopped');
  assert.deepEqual(errors, []);
  const result = { origin, guideRows, measurements, scriptErrors: errors.length };
  await writeFile(process.env.WOLVES_SMOKE_RESULT || 'web-smoke.json', JSON.stringify(result, null, 2));
  console.log(JSON.stringify(result));
} finally {
  await browser.close();
}
