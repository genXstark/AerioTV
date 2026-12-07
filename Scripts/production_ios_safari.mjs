import { execFileSync } from 'node:child_process';
import { stat, writeFile } from 'node:fs/promises';
import { setTimeout as wait } from 'node:timers/promises';
import { createRemoteDebugger } from 'appium-remote-debugger';

const origin = 'https://play.wolvestv.com';
const udid = process.env.QA_SIMULATOR_UDID;
const socketPath = execFileSync('xcrun',
  ['simctl', 'spawn', udid, 'launchctl', 'getenv', 'RWI_LISTEN_SOCKET'],
  {encoding: 'utf8', timeout: 30000}).trim();
if (!socketPath || !(await stat(socketPath)).isSocket()) {
  throw new Error('The booted iPhone did not provide its Web Inspector socket');
}
const version = execFileSync('xcrun', ['simctl', 'getenv', udid, 'SIMULATOR_RUNTIME_VERSION'],
  {encoding: 'utf8', timeout: 30000}).trim();
const checkingSimulator = process.argv[2] === '--check-simulator';
const createInspector = () => createRemoteDebugger({
  bundleId: 'com.apple.mobilesafari', isSafari: true, platformVersion: version, socketPath,
  garbageCollectOnExecute: false, logAllCommunication: false, logAllCommunicationHexDump: false,
  pageReadyTimeout: 30000, targetCreationTimeoutMs: 65000
}, false);
let driver;
const execute = (script, args = []) => driver.executeAtom('execute_script', [script, args]);
let input;
if (!checkingSimulator) {
  let contents = '';
  for await (const chunk of process.stdin) contents += chunk;
  input = JSON.parse(contents);
}
const address = origin + '/?check=iphone&test=' + Date.now();
let attached = false;
let stage = 'opening Mobile Safari';
try {
  execFileSync('xcrun', ['simctl', 'openurl', udid, address], {timeout: 90000});
  stage = 'connecting to Web Inspector';
  for (let attempt = 0; attempt < 3 && !attached; attempt++) {
    driver = createInspector();
    try {
      const apps = await driver.connect(30000);
      attached = Boolean(apps && Object.keys(apps).length);
    } catch {
      // The simulator can publish its socket before Mobile Safari accepts the connection.
    }
    if (!attached) {
      await driver.disconnect().catch(() => {});
      await wait(1000);
    }
  }
  if (!attached) throw new Error('Mobile Safari did not connect to Web Inspector');
  stage = 'finding the production tab';
  let page;
  const tabDeadline = Date.now() + 60000;
  let reopenAt = Date.now() + 18000;
  while (!page && Date.now() < tabDeadline) {
    // The initial app dictionary can arrive before WebKit publishes its tabs.
    // A single lookup can throw as well as returning an empty list.
    const pages = await driver.selectApp(address, 1, true).catch(() => []);
    page = pages.find(item => item.url === address);
    if (!page && Date.now() >= reopenAt) {
      execFileSync('xcrun', ['simctl', 'openurl', udid, address], {timeout: 30000});
      reopenAt = Date.now() + 18000;
    }
    if (!page) await wait(900);
  }
  if (!page) throw new Error('The production Wolves TV tab did not load');
  const [appId, pageId] = String(page.id).split('.').map(Number);
  stage = 'attaching to the production tab';
  await driver.selectPage(appId, pageId);
  if (await execute('return location.href') !== address) throw new Error('The selected test tab has the wrong URL');
  const renderDeadline = Date.now() + 20000;
  let rendered = false;
  while (!rendered && Date.now() < renderDeadline) {
    rendered = await execute("return document.title === 'Wolves TV' && Boolean(document.getElementById('load'))").catch(() => false);
    if (!rendered) await wait(500);
  }
  if (!rendered) throw new Error('The production player did not render in Mobile Safari');
  if (checkingSimulator) {
    console.log('Verified the production page and Web Inspector in Mobile Safari on iOS ' + version);
  } else {
    stage = 'measuring the production player';
    await execute(input.source, [input.profile]);
    const deadline = Date.now() + 245000;
    let result;
    while (!result && Date.now() < deadline) {
      await wait(1500);
      result = await execute('return window.wolvesPlaybackResult || null');
    }
    if (!result) throw new Error('Mobile Safari did not finish the UI measurements');
    result.origin = origin;
    result.platform = 'iphone';
    result.service = input.service;
    result.ios = version;
    result.client = 'Mobile Safari';
    await writeFile(process.argv[2], JSON.stringify(result, null, 2));
  }
} catch (error) {
  if (checkingSimulator) console.error('Mobile Safari setup failed while ' + stage);
  else {
    await writeFile(process.argv[2], JSON.stringify({
      origin, platform: 'iphone', service: input.service, failed_stage: stage,
      error_type: error instanceof TypeError ? 'TypeError' : 'DebuggerError'
    }));
  }
  process.exitCode = 1;
} finally {
  if (attached) {
    if (!checkingSimulator) await execute("document.getElementById('stop')?.click(); localStorage.clear(); sessionStorage.clear()").catch(() => {});
    await driver.disconnect();
  }
}
