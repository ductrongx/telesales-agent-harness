#!/usr/bin/env node
/* Chạy toàn bộ kiểm thử frontend:  node frontend/tests/run.cjs
   Thêm kiểm thử với backend thật:  SUDO_API_BASE=http://127.0.0.1:8000 node frontend/tests/run.cjs */
const files = ['./presentation.test.cjs', './ui.test.cjs', './contract.test.cjs', './states.test.cjs', './realtime.test.cjs', './demo.test.cjs', './voice.test.cjs', './callbacks.test.cjs', './multiline.test.cjs', './learning.test.cjs', './copilot.test.cjs'];
if (process.env.SUDO_API_BASE) files.push('./live.test.cjs');

(async () => {
  let total = 0, failed = 0;
  for (const file of files) {
    const name = file.replace('./', '');
    console.log('\n▶ ' + name);
    try {
      const result = await require(file)();
      total += result.total; failed += result.failed;
    } catch (err) {
      console.log('  FAIL ' + name + ' → ' + err.message);
      total += 1; failed += 1;
    }
  }
  console.log(`\n═══ Tổng: ${total - failed}/${total} kiểm thử đạt ═══`);
  process.exit(failed ? 1 : 0);
})();
