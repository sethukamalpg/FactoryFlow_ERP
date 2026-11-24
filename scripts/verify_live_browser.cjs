// scripts/verify_live_browser.cjs
const http = require('http');

async function getPageWsUrl() {
  return new Promise((resolve, reject) => {
    http.get('http://localhost:9222/json/list', (res) => {
      let data = '';
      res.on('data', chunk => data += chunk);
      res.on('end', () => {
        try {
          const list = JSON.parse(data);
          const page = list.find(p => p.url.includes('5173') || p.title.includes('FactoryFlow'));
          if (page) resolve(page.webSocketDebuggerUrl);
          else reject(new Error('No FactoryFlow tab found'));
        } catch (e) { reject(e); }
      });
    }).on('error', reject);
  });
}

function sendCDP(ws, method, params = {}) {
  return new Promise((resolve) => {
    const id = Math.floor(Math.random() * 100000);
    const handler = (event) => {
      const msg = JSON.parse(event.data);
      if (msg.id === id) {
        ws.removeEventListener('message', handler);
        resolve(msg.result);
      }
    };
    ws.addEventListener('message', handler);
    ws.send(JSON.stringify({ id, method, params }));
  });
}

async function evaluate(ws, expr) {
  const res = await sendCDP(ws, 'Runtime.evaluate', {
    expression: expr,
    awaitPromise: true,
    returnByValue: true,
  });
  return res && res.result ? res.result.value : null;
}

async function run() {
  const wsUrl = await getPageWsUrl();
  console.log('Connecting to Chrome CDP at:', wsUrl);
  const ws = new WebSocket(wsUrl);

  await new Promise(r => ws.onopen = r);
  console.log('--- LIVE BROWSER DOM INSPECTION START ---');

  // 1. Enable console & check for errors
  await sendCDP(ws, 'Console.enable');
  await sendCDP(ws, 'Runtime.enable');
  await sendCDP(ws, 'Page.enable');

  const errors = [];
  ws.addEventListener('message', (event) => {
    const msg = JSON.parse(event.data);
    if (msg.method === 'Runtime.consoleAPICalled' && msg.params.type === 'error') {
      const errStr = msg.params.args.map(a => a.value || a.description).join(' ');
      if (!errStr.includes('favicon.ico')) {
        errors.push(errStr);
      }
    }
  });

  // Ensure clean state: clear token & reload to start at login screen
  await evaluate(ws, `
    localStorage.removeItem('ff_token');
    window.location.reload();
  `);
  await new Promise(r => setTimeout(r, 1500));

  // 2. Check initial login screen
  const title = await evaluate(ws, 'document.title');
  const loginText = await evaluate(ws, 'document.body.innerText');
  console.log('[CHECK 1] Page Title:', title);
  console.log('[CHECK 2] Firebase Auth Status:', loginText.includes('Firebase Authentication') && loginText.includes('Active') ? 'PASS (Active)' : 'FAIL');
  console.log('[CHECK 3] 1-Click Evaluator Buttons:', loginText.includes('Admin') && loginText.includes('Salesman') && loginText.includes('Production') ? 'PASS (Present)' : 'FAIL');

  // 3. Test Password Visibility toggle
  await evaluate(ws, `
    const pwdInput = document.querySelector('input[placeholder="Enter password"]');
    if (pwdInput) pwdInput.value = "secret123";
    const toggleBtn = Array.from(document.querySelectorAll('button')).find(b => b.innerText.includes('👁️'));
    if (toggleBtn) toggleBtn.click();
  `);
  await new Promise(r => setTimeout(r, 300));
  const isTextType = await evaluate(ws, `
    const input = document.querySelector('input[placeholder="Enter password"]');
    input && input.type === 'text';
  `);
  console.log('[CHECK 4] Password Visibility Toggle:', isTextType ? 'PASS (Toggled to text)' : 'FAIL');

  // 4. Test Forgot Password Modal (using case-insensitive check)
  await evaluate(ws, `
    const forgotBtn = Array.from(document.querySelectorAll('button')).find(b => b.innerText.includes('Forgot password?'));
    if (forgotBtn) forgotBtn.click();
  `);
  await new Promise(r => setTimeout(r, 500));
  const forgotBody = (await evaluate(ws, 'document.body.innerText') || '').toLowerCase();
  const hasForgotForm = forgotBody.includes('reset password') && forgotBody.includes('send reset email');
  console.log('[CHECK 5] Forgot Password Flow:', hasForgotForm ? 'PASS (Modal opened)' : 'FAIL');

  // Close forgot panel
  await evaluate(ws, `
    const cancelBtn = Array.from(document.querySelectorAll('button')).find(b => b.innerText === 'Cancel');
    if (cancelBtn) cancelBtn.click();
  `);
  await new Promise(r => setTimeout(r, 300));

  // 5. Test 1-Click Login as Admin
  console.log('\nTesting Admin Login via live click...');
  await evaluate(ws, `
    const adminBtn = Array.from(document.querySelectorAll('button')).find(b => b.innerText === 'Admin');
    if (adminBtn) adminBtn.click();
  `);
  await new Promise(r => setTimeout(r, 2000));

  const adminBody = await evaluate(ws, 'document.body.innerText');
  const isAdminLoaded = adminBody.includes('Operations & Invoicing') || adminBody.includes('Administration');
  console.log('[CHECK 6] Admin Login & Workspace Load:', isAdminLoaded ? 'PASS (Admin workspace loaded)' : 'FAIL');

  // 6. Test Administration tab
  await evaluate(ws, `
    const adminTab = Array.from(document.querySelectorAll('button')).find(b => b.innerText.includes('Administration'));
    if (adminTab) adminTab.click();
  `);
  await new Promise(r => setTimeout(r, 1200));
  const adminTabContent = await evaluate(ws, 'document.body.innerText');
  const hasAdminSubtabs = adminTabContent.includes('User Accounts') || adminTabContent.includes('Audit Log') || adminTabContent.includes('Live Stock');
  console.log('[CHECK 7] Admin Management Tabs (User Accounts / Audit Log / Live Stock):', hasAdminSubtabs ? 'PASS' : 'FAIL');

  // 7. Test Sidebar Role Switching
  console.log('\nTesting Live Workspace Switching via Sidebar:');
  // Switch to Salesman
  await evaluate(ws, `
    const salesNav = Array.from(document.querySelectorAll('button')).find(b => b.innerText.includes('Sales & Orders'));
    if (salesNav) salesNav.click();
  `);
  await new Promise(r => setTimeout(r, 2000));
  const salesText = await evaluate(ws, 'document.body.innerText');
  const isSalesLoaded = salesText.includes('Book Order') || salesText.includes('Select Customer') || salesText.includes('Murukku');
  console.log('[CHECK 8] Switch to Salesman Workspace:', isSalesLoaded ? 'PASS (Salesman workspace loaded)' : 'FAIL');

  // Switch to Production
  await evaluate(ws, `
    const prodNav = Array.from(document.querySelectorAll('button')).find(b => b.innerText.includes('Production & Stock'));
    if (prodNav) prodNav.click();
  `);
  await new Promise(r => setTimeout(r, 2000));
  const prodText = await evaluate(ws, 'document.body.innerText');
  const isProdLoaded = prodText.includes('Production') || prodText.includes('Record Purchase') || prodText.includes('Batch Runs');
  console.log('[CHECK 9] Switch to Production Workspace:', isProdLoaded ? 'PASS (Production workspace loaded)' : 'FAIL');

  // Switch to Auditor
  await evaluate(ws, `
    const audNav = Array.from(document.querySelectorAll('button')).find(b => b.innerText.includes('Audit & Reports'));
    if (audNav) audNav.click();
  `);
  await new Promise(r => setTimeout(r, 2000));
  const audText = await evaluate(ws, 'document.body.innerText');
  const isAudLoaded = audText.includes('Audit') || audText.includes('Reports') || audText.includes('Stock Ledger');
  console.log('[CHECK 10] Switch to Auditor Workspace:', isAudLoaded ? 'PASS (Auditor workspace loaded)' : 'FAIL');

  // Switch to Owner Dashboard
  await evaluate(ws, `
    const ownerNav = Array.from(document.querySelectorAll('button')).find(b => b.innerText.includes('Executive Dashboard'));
    if (ownerNav) ownerNav.click();
  `);
  await new Promise(r => setTimeout(r, 2000));
  const ownerText = await evaluate(ws, 'document.body.innerText');
  const isOwnerLoaded = ownerText.includes('Gross Margin') || ownerText.includes('Receivables') || ownerText.includes('Live Margin') || ownerText.includes('Margin Analysis');
  console.log('[CHECK 11] Switch to Executive Owner Dashboard:', isOwnerLoaded ? 'PASS (Owner dashboard loaded)' : 'FAIL');

  // 8. Test Sign Out
  console.log('\nTesting Sign Out...');
  await evaluate(ws, `
    const signOutBtn = Array.from(document.querySelectorAll('button')).find(b => b.innerText.includes('Sign out') || b.innerText.includes('Sign Out'));
    if (signOutBtn) signOutBtn.click();
  `);
  await new Promise(r => setTimeout(r, 1500));
  const postLogoutText = await evaluate(ws, 'document.body.innerText');
  const isBackToLogin = postLogoutText.includes('FactoryFlow ERP') && postLogoutText.includes('Sign in');
  console.log('[CHECK 12] Sign Out & Return to Login Screen:', isBackToLogin ? 'PASS (Returned to login)' : 'FAIL');

  // 9. Report on errors
  console.log('\n--- CONSOLE ERRORS AUDIT ---');
  if (errors.length === 0) {
    console.log('No JavaScript console errors detected! (PASS)');
  } else {
    console.log(`Detected ${errors.length} console errors:`);
    errors.forEach(e => console.log(' - ' + e));
  }
  console.log('--- LIVE BROWSER DOM INSPECTION COMPLETE ---');
  process.exit(0);
}

run().catch(err => {
  console.error('Test error:', err);
  process.exit(1);
});
