// Isolated browser regression for task drafts, failed settings and slow submissions.
// NODE_PATH=<installed playwright node_modules> node tests/chat_submission_smoke.cjs
const {chromium}=require('playwright');
const fs=require('fs'),path=require('path'),assert=require('node:assert/strict');
const origin=process.env.AI_MANAGER_SMOKE_ORIGIN||'https://aim.test';
const delay=ms=>new Promise(resolve=>setTimeout(resolve,ms));
async function until(check){for(let i=0;i<100;i++){if(await check())return;await delay(50)}throw Error('Timed out waiting for assertion')}
(async()=>{
 const browser=await chromium.launch({headless:true});
 try{
  const page=await browser.newPage({viewport:{width:1200,height:900}}),errors=[];
  page.on('pageerror',e=>errors.push(e.message));
  await page.addInitScript(()=>{window.EventSource=class{addEventListener(){}close(){}}});
  const now=Math.floor(Date.now()/1000),tasks=['a','b'].map(id=>({id,title:'工作 '+id,status:'waiting_input',phase:'work',machine:'vps',provider:'codex',cwd:'/tmp/'+id,interactive:true,created_at:now,updated_at:now,codex_model:'test-model',codex_effort:'low',prompt:'Test',output:'',attempts:1}));
  let rejectSettings=false,holdSettings=null,holdMessage=null,failMessage=false,holdTask=null;
  const writes=[],settings=[],messages={a:[],b:[]};
  await page.route('https://aim.test/ai/',r=>r.fulfill({contentType:'text/html',body:fs.readFileSync(path.resolve(__dirname,'../static/index.html'),'utf8')}));
  await page.route('https://aim.test/ai/assets/*',r=>{const name=new URL(r.request().url()).pathname.split('/').at(-1);return r.fulfill({contentType:name.endsWith('.css')?'text/css':'application/javascript',body:fs.readFileSync(path.resolve(__dirname,'../static',name),'utf8')})});
  await page.route('**/ai/api/**',async route=>{
   const req=route.request(),url=new URL(req.url()),p=url.pathname.replace('/ai/api','');let value=[];
   if(p==='/me')value={username:'yh',capabilities:{}};
   else if(p==='/tasks')value=tasks;
   else if(p==='/machines')value=[{name:'vps',last_seen:now}];
   else if(p==='/codex/models')value={available:false,models:[]};
   else if(p==='/quota')value={available:false};
   else if(/^\/tasks\/[ab]$/.test(p)){if(p==='/tasks/b'&&holdTask)await holdTask;value=tasks.find(t=>t.id===p.split('/')[2])}
   else if(/^\/tasks\/[ab]\/conversation$/.test(p))value={state:'open',runtime_state:'idle',native_mode:'direct',messages:messages[p.split('/')[2]],items:[],requests:[],cursor:0};
   else if(p.endsWith('/conversation/settings')){
    settings.push(req.postDataJSON());if(holdSettings)await holdSettings;
    if(rejectSettings){await route.fulfill({status:503,json:{detail:'設定服務暫時失敗'}});return}
    value={pending_settings:req.postDataJSON()};
   }else if(p.endsWith('/messages')){
    const id=p.split('/')[2],body=req.postDataJSON();writes.push({id,...body});
    if(holdMessage)await holdMessage;
    if(failMessage){await route.fulfill({status:503,json:{detail:'訊息提交結果不明'}});return}
    const message={id:messages[id].length+1,role:'user',state:'queued',created_at:now,...body};messages[id].push(message);value=message;
   }
   await route.fulfill({json:value});
  });
  await page.goto(origin+'/ai/');
  await until(()=>page.locator('#taskCategories').textContent().then(s=>s.includes('工作 a')));
  const open=async id=>{await page.evaluate(id=>show(id),id);await until(()=>page.locator('#detailTitle').textContent().then(s=>s==='工作 '+id))};
  await open('a');await page.locator('#comment').fill('A 的草稿');
  await open('b');assert.equal(await page.locator('#comment').inputValue(),'','draft leaked into task B');
  await page.locator('#comment').fill('B 的草稿');await open('a');assert.equal(await page.locator('#comment').inputValue(),'A 的草稿');

  let releaseTask;holdTask=new Promise(resolve=>releaseTask=resolve);
  await page.evaluate(()=>{window.__opening=show('b')});
  assert.equal(await page.locator('#comment').isDisabled(),true,'old composer remains editable while another task loads');
  assert.equal(await page.locator('#chatSend').isDisabled(),true);
  releaseTask();holdTask=null;await page.evaluate(()=>window.__opening);
  await open('a');assert.equal(await page.locator('#comment').inputValue(),'A 的草稿');

  rejectSettings=true;await page.locator('#chatMode').selectOption('plan');
  await until(()=>page.locator('#chatSettingsState').textContent().then(s=>s.includes('尚未保存')));
  await page.locator('#chatSend').click();await delay(100);
  assert.equal(writes.length,0,'failed settings silently allowed old-mode execution');
  assert.equal(await page.locator('#comment').inputValue(),'A 的草稿');
  rejectSettings=false;await page.locator('#chatRetrySettings').click();
  await until(()=>page.locator('#chatRetrySettings').isHidden());

  let releaseSettings;holdSettings=new Promise(resolve=>releaseSettings=resolve);
  await page.locator('#chatEffort').selectOption('high');
  await page.locator('#comment').fill('按送出時的內容');await page.locator('#chatSend').click();
  await page.locator('#comment').fill('稍後才輸入的內容');releaseSettings();holdSettings=null;
  await until(()=>writes.length===1);assert.equal(writes[0].text,'按送出時的內容','submission read changed draft after async settings');
  await until(()=>page.locator('#chatSend').isEnabled());
  assert.equal(await page.locator('#comment').inputValue(),'稍後才輸入的內容','receipt cleared newer typing');

  let releaseMessage;holdMessage=new Promise(resolve=>releaseMessage=resolve);
  await page.locator('#comment').fill('慢速傳送 A');await page.locator('#chatSend').click();await until(()=>writes.length===2);
  await open('b');assert.equal(await page.locator('#comment').inputValue(),'B 的草稿');
  await page.locator('#comment').fill('B 新內容');releaseMessage();holdMessage=null;
  await delay(150);assert.equal(await page.locator('#detailTitle').textContent(),'工作 b');
  assert.equal(await page.locator('#comment').inputValue(),'B 新內容');
  await open('a');assert.equal(await page.locator('#comment').inputValue(),'','accepted draft returned as unsent');

  failMessage=true;await page.locator('#comment').fill('同一則重試');await page.locator('#chatSend').click();
  await until(()=>writes.length===3);await until(()=>page.locator('#chatSend').isEnabled());
  await open('b');await open('a');assert.equal(await page.locator('#comment').inputValue(),'同一則重試');
  failMessage=false;await page.locator('#chatSend').click();await until(()=>writes.length===4);
  assert.equal(writes[2].client_id,writes[3].client_id,'task switch lost idempotency key');
  await until(()=>page.locator('#chatSend').isEnabled());
  assert.equal(await page.locator('#comment').inputValue(),'');
  holdSettings=new Promise(resolve=>releaseSettings=resolve);
  await page.locator('#chatMode').selectOption('goal');await page.locator('#comment').fill('等待設定期間離開');
  await page.locator('#chatSend').click();await open('b');releaseSettings();holdSettings=null;
  await delay(100);assert.equal(writes.length,4,'navigation while waiting for settings still sent a message');
  await open('a');assert.equal(await page.locator('#comment').inputValue(),'等待設定期間離開');
  assert.match(await page.locator('#chatSendState').textContent(),/尚未送出/);
  await page.setViewportSize({width:390,height:844});await open('b');
  assert.equal(await page.locator('#comment').inputValue(),'B 新內容');
  await page.screenshot({path:'/tmp/ai-manager-submission-mobile.png',fullPage:true});
  assert.deepEqual(errors,[]);console.log('PASS: isolated drafts; settings failure blocks sends and retries; captured message text; late receipts preserve other tasks/new typing; retry retains client_id across navigation; mobile composer');
 }finally{await browser.close()}
})().catch(error=>{console.error(error);process.exit(1)});
