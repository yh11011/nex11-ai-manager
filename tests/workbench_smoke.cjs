const {chromium}=require('playwright');
const fs=require('fs'),path=require('path'),assert=require('assert');
(async()=>{
 const browser=await chromium.launch({headless:true});
 const page=await browser.newPage({viewport:{width:1280,height:900}}),errors=[];
 page.on('pageerror',e=>errors.push(String(e)));
 const root=path.resolve(__dirname,'../static');
 let created=0,answerPosts=0,stops=0;
 const w={project_id:'p1',coordinator_task_id:'main',state:'active',project_status:'stage_running',stages:[{task_id:'worker',stage:'execute',provider:'agy',model:'gemini-demo',effort:'low',state:'running'}],inputs:[],requests:[]};
 const task={id:'worker',title:'工作 AI',provider:'agy',machine:'vps',cwd:'/tmp/project',status:'running',phase:'work',prompt:'任務',output:'逐段回覆',workbench:w,interactive:false,created_at:1,updated_at:1};
 const project={id:'p1',title:'測試工作台',workflow_mode:'codex',status:'stage_running',workbench:w,stages:w.stages,coordination:{acceptance:'測試通過',policies:{}},jobs:[],plan:'',version:1};
 await page.route('https://aim.test/ai/',r=>r.fulfill({contentType:'text/html',body:fs.readFileSync(path.join(root,'index.html'),'utf8')}));
 await page.route('**/ai/assets/*',r=>{const name=new URL(r.request().url()).pathname.split('/').pop();return r.fulfill({contentType:name.endsWith('.css')?'text/css':'application/javascript',body:fs.readFileSync(path.join(root,name),'utf8')})});
 await page.route('**/ai/api/**',async r=>{
  const req=r.request(),p=new URL(req.url()).pathname.replace('/ai/api','');let value=[];
  if(p==='/me')value={username:'test',capabilities:{workbench:true}};
  else if(p==='/machines')value=[{name:'vps',last_seen:Math.floor(Date.now()/1000)}];
  else if(p==='/workspaces')value=[{name:'project',cwd:'/tmp/project'}];
  else if(p==='/workbenches'){created++;assert.equal(req.postDataJSON().cwd,'/tmp/project');value=project}
  else if(p==='/tasks/main')value={...task,id:'main',title:'Codex 統籌',provider:'codex'};
  else if(p==='/tasks/worker')value=task;
  else if(p==='/projects/p1')value=project;
  else if(p==='/workbenches/p1/stop'){stops++;w.state='stopped';value=project}
  else if(p.includes('/workbench-requests/')){answerPosts++;if(p.includes('/question/'))assert.deepEqual(req.postDataJSON().result,{action:'accept',content:{q1:'1'}});else assert.equal(req.postDataJSON().result.outcome.optionId,'once');w.requests[0].state='answered';value={state:'answered'}}
  else if(p==='/preferences')value={model_switch_default:'next_turn'};
  else if(p==='/codex/models')value={data:[]};
  else if(p==='/quota')value={};
  await r.fulfill({json:value});
 });
 await page.goto('https://aim.test/ai/');await page.waitForFunction(()=>typeof WorkbenchUI!=='undefined');
 await page.click('#navProjects');
 await page.fill('#workbenchTitle','新工作');await page.fill('#workbenchGoal','完成測試');await page.fill('#workbenchAcceptance','測試通過');
 await page.selectOption('#workbenchCwdProject','/tmp/project');await page.click('#workbenchCreate');
 await page.waitForFunction(()=>document.querySelector('#detailTitle').textContent==='Codex 統籌');assert.equal(created,1);
 await page.selectOption('#workbenchTaskBar select','worker');await page.waitForFunction(()=>document.querySelector('#detailTitle').textContent==='工作 AI');
 w.requests=[{id:'req',method:'session/request_permission',state:'pending',params:{toolCall:{title:'<script>unsafe()</script>',rawInput:{command:'echo test'}},options:[{optionId:'once',name:'僅允許這次',kind:'allow_once'}]}}];
 await page.evaluate(t=>{WorkbenchUI.task(t)},task);
 assert.equal(await page.locator('#workbenchTaskBar script').count(),0);
 await page.getByRole('button',{name:'僅允許這次'}).click();await page.waitForFunction(()=>document.querySelector('#workbenchTaskBar').textContent.includes('回答已儲存'));
 assert.equal(answerPosts,1);
 w.requests=[{id:'question',method:'elicitation/create',state:'pending',params:{mode:'form',message:'Choose',requestedSchema:{type:'object',properties:{q1:{type:'string',title:'選擇',oneOf:[{const:'1',title:'ALPHA'},{const:'2',title:'BETA'}]},q1_other:{type:'string',title:'其他'}}}}}];
 await page.evaluate(t=>WorkbenchUI.task(t),task);
 await page.locator('[data-request-id="question"] select').selectOption('1');
 await page.evaluate(t=>WorkbenchUI.task(t),task);
 assert.equal(await page.locator('[data-request-id="question"] select').inputValue(),'1');
 await page.getByRole('button',{name:'提交回答',exact:true}).click();await page.waitForFunction(()=>document.querySelector('#workbenchTaskBar').textContent.includes('回答已儲存'));assert.equal(answerPosts,2);
 await page.getByRole('button',{name:'停止整個工作',exact:true}).click();await page.waitForFunction(()=>document.querySelector('#workbenchTaskBar').textContent.includes('已停止'));assert.equal(stops,1);
 await page.setViewportSize({width:390,height:844});
 await page.screenshot({path:'/tmp/ai-manager-workbench-mobile.png',fullPage:true});
 assert.equal(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth+1),false);
 assert.deepEqual(errors,[]);
 console.log('PASS: workbench creation, direct AI navigation, scoped ACP answer, stop, XSS text rendering and mobile viewport');
 await browser.close();
})().catch(e=>{console.error(e);process.exit(1)});
