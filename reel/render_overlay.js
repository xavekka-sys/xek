// Render overlay.html frame by frame to transparent PNGs.
// usage: node render_overlay.js <outDir> <fps> <duration> [workers] | node render_overlay.js --stills t1,t2,...
const { chromium } = require('playwright');
const path = require('path'); const fs = require('fs');
const url = 'file://' + path.resolve(__dirname, 'overlay.html');
(async () => {
  const browser = await chromium.launch({ args: ['--allow-file-access-from-files'] });
  const mk = async () => { const p = await browser.newPage({ viewport: { width: 1080, height: 1920 } });
    await p.goto(url); await p.evaluate(() => document.fonts.ready); return p; };
  if (process.argv[2] === '--stills') {
    const p = await mk();
    for (const t of process.argv[3].split(',').map(Number)) {
      await p.evaluate(t => render(t), t);
      await p.screenshot({ path: `${process.argv[4] || '.'}/still_${t}.png`, omitBackground: true });
    }
  } else {
    const [out, fps, dur, workers = 4] = [process.argv[2], +process.argv[3], +process.argv[4], +(process.argv[5] || 4)];
    fs.mkdirSync(out, { recursive: true });
    const n = Math.ceil(fps * dur);
    await Promise.all([...Array(workers).keys()].map(async w => {
      const p = await mk();
      for (let i = w; i < n; i += workers) {
        await p.evaluate(t => render(t), i / fps);
        await p.screenshot({ path: `${out}/f${String(i).padStart(5, '0')}.png`, omitBackground: true });
      }
    }));
  }
  await browser.close();
})();
