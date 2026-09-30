// Optional browser regression: NODE_PATH=<installed playwright node_modules> node tests/frontend_smoke.cjs
// All API requests are mocked; no production writes or credentials.
const {chromium}=require('playwright');
const fs=require('fs');
function expect(locator){
 const check=async(test,options={})=>{const deadline=Date.now()+(options.timeout||5000);while(Date.now()<deadline){if(await test())return;await new Promise(r=>setTimeout(r,100))}throw Error('Assertion failed: '+locator)};
 return {toBeVisible:()=>check(()=>locator.isVisible()),toHaveText:(text,opts)=>check(async()=>await locator.textContent()===text,opts),toContainText:(text,opts)=>check(async()=>(await locator.textContent()).includes(text),opts),not:{toContainText:(text)=>check(async()=>!(await locator.textContent()).includes(text))}};
} 
(async()=>{
 const browser=await chromium.launch({headless:true});
 const page=await browser.newPage({viewport:{width:1440,height:1000}});
 const errors=[];page.on('pageerror',e=>errors.push(e.message));
 const now=Math.floor(Date.now()/1000);
 let task={id:'a123',title:'修正後續對話回傳',status:'waiting_input',phase:'work',machine:'vps',provider:'codex',cwd:'/tmp/demo',attempts:1,created_at:now-1000,updated_at:now,output:'首輪結果',error:null,interactive:true,backup:true,codex_model:'gpt-6-sol',codex_effort:'high',github_url:'https://github.com/example/demo',prompt:'修正後續對話',review:false};
 Object.assign(task,{tmux_session:'ai-task-a123',attach_command:'tmux -S /tmp/demo.sock attach -t ai-task-a123',worker_pid:12345,ai_pid:12346,controller_seen:now,max_concurrency:4,pane:{pane_dead:false}});
 const tasks=[task,{...task,id:'b123',title:'正在改善控制台',status:'running',interactive:false},{...task,id:'c123',title:'準備新增功能',status:'queued'},{...task,id:'d123',title:'驗證部署失敗',status:'failed',error:'失敗原因',output:'部分成果'}];
 tasks.push({...task,id:'approved',title:'本人已確認',status:'delivered',human_approved:1,cwd:'/home/ubuntu/tw-stock-agent'}, {...task,id:'auto-delivered',title:'自動交付待審',status:'delivered',human_approved:0,cwd:''});
 let messages=Array.from({length:20},(_,i)=>({id:i,client_id:'message-'+i,role:i%2?'assistant':'user',text:'既有對話內容\n'.repeat(7),state:'received',created_at:now-i,turn_id:'first'}));
 let nativeGoal=null;
 let round=1,events=[{id:1,kind:'created',message:'任務已排隊',created_at:now-1000},{id:2,kind:'start',message:'AI 開始',created_at:now-999},{id:3,kind:'progress',message:'驗證：測試成功',created_at:now-1},{id:4,kind:'finished',message:'本回合完成',created_at:now}];
 const commandCatalog=[{name:'plan',description:'只產生執行計畫，不修改程式',available:true,requires_confirmation:false},{name:'status',description:'查詢任務狀態',available:true,requires_confirmation:false},{name:'help',description:'列出指令',available:true,requires_confirmation:false}];
 const draft={id:'project1',title:'整理股票代理文件',idea:'整理文件',status:'draft',jobs:[],plan:'',review_round:0};
 await page.route('**/ai/api/**',async route=>{
   const req=route.request(),path=new URL(req.url()).pathname.replace('/ai/api','');let value=[];
   if(path==='/commands')value=commandCatalog.map(c=>({...c,available:c.name==='plan'||new URL(req.url()).searchParams.get('context')==='conversation'}));
   else if(path==='/tasks/a123/commands'){
     const data=req.postDataJSON(),name=data.text.trim().split(/\s/)[0];
     if(name==='/foo'){await route.fulfill({status:400,json:{detail:'未知指令 /foo；可用指令：/plan、/status、/help'}});return}
     if(name==='/status')value={command:'status',message:'真實狀態：'+task.status};
     else if(name==='/help')value={command:'help',message:'/plan、/status、/help'};
     else {round++;task.status='running';task.phase='plan';messages.push({id:messages.length,client_id:data.client_id,role:'user',text:data.text,state:'submitted',created_at:now});value={command:'plan',plan_only:1,state:'queued'};
       setTimeout(()=>{task.status='waiting_input';task.output='規劃結果 '+round;messages.push({id:messages.length,client_id:'plan-answer-'+round,role:'assistant',text:task.output,state:'received',created_at:now})},300);
     }
   }
   else if(path==='/me')value={username:'yh'};
   else if(path==='/tasks')value=tasks;
   else if(path==='/machines')value=[{name:'vps',last_seen:now},{name:'windows',last_seen:now-1000,disabled:false}];
   else if(path==='/projects')value=[draft];
   else if(path==='/projects/project1')value=draft;
   else if(path==='/projects/project1/coordinate'){const body=req.postDataJSON();if(body.action!=='approve_result'||body.expected_version!==draft.version)throw Error('invalid human acceptance');draft.human_approved_by='user';draft.version++;value={status:'complete'}}
   else if(path==='/schedules')value=[{title:'每日研究',enabled:true,next_at:now+3600}];
   else if(path==='/codex/models')value={available:false,models:[]};
   else if(path==='/quota')value={available:false,error:'test'};
   else if(path==='/tasks/a123')value=task;
   else if(path==='/tasks/a123/events'){const after=Number(new URL(req.url()).searchParams.get('after'));value=events.filter(e=>e.id>after)}
   else if(path==='/tasks/a123/conversation')value={state:'open',runtime_state:task.status==='running'?'running':'idle',messages,turn_plan_only:task.phase==='plan',goal:nativeGoal,attach_command:'tmux attach',terminal_alive:true};
   else if(path==='/tasks/a123/messages'){
      const data=req.postDataJSON();round++;task.status='running';task.phase='work';messages.push({id:messages.length,client_id:data.client_id,role:'user',text:data.text,state:'submitted',created_at:now});value={state:'submitted'};
      setTimeout(()=>{task.status='waiting_input';task.output='後續結果 '+round;messages.push({id:messages.length,client_id:'answer-'+round,role:'assistant',text:task.output,state:'received',created_at:now});events.push({id:events.length+1,kind:'finished',message:task.output,created_at:now})},300);
   }
   else if(path==='/tasks/d123')value=tasks[3];
   else if(path==='/tasks/d123/events')value=[];
   await route.fulfill({json:value});
 });
 await page.route('https://aim.test/ai/',r=>r.fulfill({contentType:'text/html',body:fs.readFileSync(require('path').resolve(__dirname,'../static/index.html'),'utf8')}));
 await page.goto('https://aim.test/ai/');
 await expect(page.locator('#taskCategories')).toContainText('正在改善控制台');
 await expect(page.locator('#taskCategories')).toContainText('整理股票代理文件');
 await expect(page.locator('#taskCategories')).toContainText('修正後續對話回傳');
 await expect(page.locator('#taskCategories')).not.toContainText('/tmp/demo');
 const columns=page.locator('#taskCategories > section');
 const heads=await columns.locator('h3').allTextContents();
 if(!heads[0].startsWith('草稿')||!heads[1].startsWith('正在執行')||!heads[2].startsWith('已完成待審查')||!heads[3].startsWith('已審查確認'))throw Error('lifecycle order');
 await expect(columns.nth(2)).toContainText('自動交付待審');await expect(columns.nth(2)).toContainText('修正後續對話回傳');
 await expect(columns.nth(3)).toHaveText('已審查確認 · 1本人已確認');
 const boxes=await Promise.all([0,1,2,3].map(i=>columns.nth(i).boundingBox()));
 if(!boxes.every((box,i)=>!i||box.x>boxes[i-1].x))throw Error('desktop columns not left-to-right');
 const projects=page.locator('#tasks .workspace-entry');
 await expect(page.locator('#tasks')).toContainText('tw-stock-agent');
 if(await page.locator('#tasks button.task').count())throw Error('sidebar has inline history');
 const stock=projects.filter({hasText:'tw-stock-agent'});await stock.hover();
 await expect(page.locator('#historyFlyout')).toBeVisible();await expect(page.locator('#historyItems')).toContainText('本人已確認');
 await expect(page.locator('#historyItems')).not.toContainText('修正後續對話回傳');
 const anchorBox=await stock.boundingBox(),flyoutBox=await page.locator('#historyFlyout').boundingBox();if(flyoutBox.x<=anchorBox.x+anchorBox.width)throw Error('flyout is not to the right');
 await stock.click();await page.evaluate(()=>refresh());await expect(page.locator('#historyFlyout')).toBeVisible();
 await page.keyboard.press('Escape');if(await page.locator('#historyFlyout').isVisible())throw Error('Escape did not close');
 await stock.press('ArrowRight');await expect(page.locator('#historyFlyout')).toBeVisible();
 await page.setViewportSize({width:800,height:500});
 await page.waitForFunction(()=>{const r=document.querySelector('#historyFlyout').getBoundingClientRect();return r.x>=0&&r.y>=0&&r.right<=innerWidth&&r.bottom<=innerHeight});
 const bounded=await page.locator('#historyFlyout').boundingBox();if(bounded.x<0||bounded.y<0||bounded.x+bounded.width>800||bounded.y+bounded.height>500)throw Error('flyout viewport bounds');
 await page.locator('#dashboardFreshness').click();if(await page.locator('#historyFlyout').isVisible())throw Error('outside click did not close');
 await page.setViewportSize({width:1440,height:1000});
 tasks.push({...task,id:'legacy',title:'請改善目前的 Dashboard 並整合所有歷史工作與專案資訊',display_title:'強化任務總覽'});
 await page.evaluate(()=>refresh());
 await expect(page.locator('#taskCategories')).toContainText('強化任務總覽');
 if(await page.locator('#taskCategories button[title="'+tasks.at(-1).title+'"]').textContent()!==tasks.at(-1).display_title)throw Error('legacy title not compact');
 const demo=projects.filter({hasText:'demo'});await demo.click();
 await page.locator('#historySearch').fill('所有歷史工作');await expect(page.locator('#historyItems')).toContainText('強化任務總覽');
 if(await page.locator('#historyItems button').count()!==1)throw Error('full title search failed');
 await page.keyboard.press('Escape');
 await page.screenshot({path:'/tmp/ai-manager-dashboard-desktop.png',fullPage:true});
 await page.locator('#navCreate').click();await page.locator('#chooseTask').click();
 if(await page.locator('#codexMode').inputValue()!=='direct')throw Error('native mode default changed');
 for(const mode of ['plan','goal','direct']){
   await page.locator('#codexMode').selectOption(mode);
   if(await page.evaluate(()=>taskSettingsPayload().codex_mode)!==mode)throw Error('mode missing from create payload');
 }
 await page.locator('#taskPrompt').fill('/');
 await expect(page.locator('#taskPromptCommands')).toBeVisible();
 await expect(page.locator('#taskPromptCommands')).toContainText('只產生執行計畫');
 await page.locator('#taskPrompt').press('ArrowDown');await page.locator('#taskPrompt').press('ArrowUp');await page.locator('#taskPrompt').press('Enter');
 if(await page.locator('#taskPrompt').inputValue()!=='/plan ')throw Error('create command keyboard selection failed');
 await page.locator('#taskPrompt').fill('/foo');await expect(page.locator('#taskPrompt').locator('..')).toContainText('未知指令 /foo');
 await page.locator('#taskPrompt').fill('檢查 https://example.com/a/b 與 /tmp/repo');
 if(await page.locator('#taskPromptCommands').isVisible())throw Error('normal slash text opened command menu');
 await page.locator('#navTasks').click();
 await page.locator('#taskCategories button').filter({hasText:'修正後續對話回傳'}).click();
 await expect(page.locator('#conversationPanel')).toBeVisible();
 await expect(page.locator('#runtimePanel')).toBeVisible();
 await expect(page.locator('#runtimeState')).toContainText('ai-task-a123');
 await expect(page.locator('#runtimeState')).toContainText('worker PID 12345');
 await expect(page.locator('#runtimeAttach')).toContainText('tmux -S /tmp/demo.sock attach -t ai-task-a123');
 await expect(page.locator('#taskOverview')).toContainText('Attempts');
 await expect(page.locator('#taskFlow')).toContainText('Started');
 await expect(page.locator('#output')).toHaveText('首輪結果');
 await page.locator('#conversationMessages').evaluate(el=>el.scrollTop=90);
 messages.push({id:messages.length,client_id:'background',role:'assistant',text:'背景訊息',state:'received',created_at:now});
 await page.evaluate(()=>show('a123',false));
 const preserved=await page.locator('#conversationMessages').evaluate(el=>Math.abs(el.scrollTop-90)<3);
 if(!preserved)throw Error('reading position lost on new message');
 for(const n of [2,3]){
   await page.locator('#comment').fill('追加訊息 '+n);
   await page.locator('#commentForm button.primary').click();
   await expect(page.locator('#conversationMessages')).toContainText('後續結果 '+n,{timeout:12000});
   await expect(page.locator('#output')).toHaveText('後續結果 '+n);
   const atBottom=await page.locator('#conversationMessages').evaluate(el=>el.scrollHeight-el.scrollTop-el.clientHeight<3);
   if(!atBottom)throw Error('new reply not brought into view');
 }
 await page.locator('#comment').fill('/');await expect(page.locator('#commentCommands')).toBeVisible();
 await page.locator('#comment').press('ArrowDown');await page.locator('#comment').press('Enter');
 if(await page.locator('#comment').inputValue()!=='/status ')throw Error('conversation keyboard selection failed');
 await page.locator('#commentForm button.primary').click();
 await expect(page.locator('#commentForm')).toContainText('真實狀態：waiting_input');
 await page.locator('#comment').fill('/');await expect(page.locator('#commentCommands')).toBeVisible();
 await page.locator('#comment').press('Escape');
 if(await page.locator('#commentCommands').isVisible())throw Error('Escape failed to close menu');
 for(const [text,number] of [['/plan',4],['/plan 重構登入流程',5]]){
   await page.locator('#comment').fill(text);await page.locator('#commentForm button.primary').click();
   await expect(page.locator('#conversationMessages')).toContainText('規劃結果 '+number,{timeout:12000});
   await expect(page.locator('#output')).toHaveText('規劃結果 '+number);
   await expect(page.locator('#conversationState')).toContainText('Codex plan');
 }
 const before=messages.length;
 await page.locator('#comment').fill('/foo');await page.locator('#commentForm button.primary').click();
 await expect(page.locator('#error')).toContainText('未知指令 /foo');
 if(messages.length!==before)throw Error('unknown command was sent as ordinary message');
 await page.locator('#comment').fill('/tmp/repo');await page.locator('#commentForm button.primary').click();
 if(!messages.some(m=>m.text==='/tmp/repo'))throw Error('leading path not accepted as ordinary text');
 task.codex_mode='goal';nativeGoal={status:'complete',objective:'已驗證的原生目標',tokensUsed:23,timeUsedSeconds:2};
 await page.evaluate(()=>show('a123',false));
 await expect(page.locator('#taskOverview')).toContainText('goal');
 await expect(page.locator('#conversationState')).toContainText('Goal complete');
 await expect(page.locator('#conversationState')).toContainText('23 tokens');
 await page.setViewportSize({width:390,height:844});
 await page.locator('#comment').fill('/');await expect(page.locator('#commentCommands')).toBeVisible();
 await page.locator('#commentCommands button').filter({hasText:'/plan'}).click();
 if(await page.locator('#comment').inputValue()!=='/plan ')throw Error('touch command selection failed');
 if(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth))throw Error('mobile slash menu overflow');
 await page.screenshot({path:'/tmp/ai-manager-slash-mobile.png',fullPage:true});
 await page.setViewportSize({width:1440,height:1000});
 await page.screenshot({path:'/tmp/ai-manager-conversation-desktop.png',fullPage:true});
 await page.locator('#navTasks').click();
 await expect(page.locator('#dashboardView')).toBeVisible();
 await page.locator('#taskCategories button').filter({hasText:'整理股票代理文件'}).click();
 await expect(page.locator('#projectDraftEditor')).toBeVisible();
 Object.assign(draft,{workflow_mode:'chatgpt',status:'complete',version:9,autonomous:1,accepted_plan_by:'chatgpt:test:owner',completed_by:'chatgpt:test:owner',human_approved_by:null,waiting_for:null,plan:'Accepted implementation plan',coordination:{acceptance:'Tests pass',policies:{research:{providers:['agy']},plan:{providers:['codex']},execute:{providers:['codex']},review:{providers:['codex']}}},stages:[{stage:'research',state:'completed',model:'gemini-test',effort:'low',difficulty:'simple',selection_reason:'Simple evidence gathering',result:'Verified sources'}]});
 await page.evaluate(()=>showProject('project1'));
 await expect(page.locator('#projectCoordination')).toBeVisible();
 await expect(page.locator('#projectCoordinationPolicy')).toContainText('自動選模型');
 await expect(page.locator('#projectCoordinationApproval')).toContainText('AI 自主完成，待人工驗收');
 await expect(page.locator('#projectStages')).toContainText('gemini-test / low');
 await expect(page.locator('#projectStages')).toContainText('Simple evidence gathering');
 if(await page.locator('#projectDraftEditor').isVisible()||await page.locator('#projectResolution').isVisible())throw Error('legacy controls shown for coordinated project');
 await page.screenshot({path:'/tmp/ai-manager-coordination-desktop.png',fullPage:true});
 await page.setViewportSize({width:390,height:844});
 if(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth))throw Error('coordinated mobile overflow');
 await page.screenshot({path:'/tmp/ai-manager-coordination-mobile.png',fullPage:true});
 await page.locator('#approveCoordinatedResult').click();
 await expect(page.locator('#projectCoordinationApproval')).toContainText('使用者已驗收');
 await page.setViewportSize({width:1440,height:1000});

 await page.locator('#navTasks').click();
 await page.evaluate(()=>show('d123'));
 await expect(page.locator('#output')).toHaveText('部分成果');
 await expect(page.locator('#taskError')).toHaveText('失敗原因');
 await page.setViewportSize({width:390,height:844});await page.locator('#mobileMenu').click();await page.locator('#navTasks').click();
 await expect(page.locator('#mobileConsole')).toBeVisible();
 if(await page.locator('#taskCategories').isVisible()||await page.locator('#workflowSummary').isVisible()||await page.locator('#tasks').isVisible())throw Error('mobile homepage has desktop/history information');
 await page.locator('#mobileMenu').click();await page.locator('#navHistory').click();
 await expect(page.locator('#historyView')).toBeVisible();
 if(await page.locator('#historyPageItems .task').count())throw Error('history root flattens tasks');
 await page.locator('#historyPageItems button').filter({hasText:'demo'}).click();
 await expect(page.locator('#historyPageItems')).toContainText('強化任務總覽');
 await page.locator('#historyPageItems .task').filter({hasText:'修正後續對話回傳'}).click();
 await expect(page.locator('#detailTitle')).toHaveText(task.title);
 await page.locator('#mobileDetailBack').click();await expect(page.locator('#historyPageTitle')).toHaveText('demo');
 await page.locator('#historyBack').click();await expect(page.locator('#historyPageTitle')).toHaveText('選擇專案／workspace');
 for(const [nav,view] of [['navProjects','projectsView'],['navSchedules','schedulesView']]){await page.locator('#mobileMenu').click();await page.locator('#'+nav).click();await expect(page.locator('#'+view)).toBeVisible()}
 await page.locator('#mobileMenu').click();await page.locator('#navTasks').click();
 await page.screenshot({path:'/tmp/ai-manager-dashboard-mobile.png',fullPage:true});
 if(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth))throw Error('mobile horizontal overflow');
 if(errors.length)throw Error(errors.join('\n'));
 console.log('PASS: workspace flyout hover/click/keyboard/outside close and viewport bounds, compact legacy titles/full-title search, mobile focused console/grouped history/back/menu navigation; desktop/mobile dashboard, draft navigation, timeline, separate output/error, first result → two followups → /plan rounds; slash menu, keyboard/mouse/Escape, unknown commands and regular slashes; no JS exceptions');
 await browser.close();
})().catch(e=>{console.error(e);process.exit(1)});
