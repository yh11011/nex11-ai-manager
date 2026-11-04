// Optional browser regression: NODE_PATH=<installed playwright node_modules> node tests/frontend_smoke.cjs
// All API requests are mocked; no production writes or credentials.
const {chromium}=require('playwright');
const fs=require('fs');
function expect(locator){
 const check=async(test,options={})=>{const deadline=Date.now()+(options.timeout||5000);while(Date.now()<deadline){if(await test())return;await new Promise(r=>setTimeout(r,100))}throw Error('Assertion failed: '+locator)};
 return {toBeVisible:()=>check(()=>locator.isVisible()),toHaveText:(text,opts)=>check(async()=>await locator.textContent()===text,opts),toContainText:(text,opts)=>check(async()=>(await locator.textContent()).includes(text),opts),not:{toContainText:(text)=>check(async()=>!(await locator.textContent()).includes(text))}};
} 
(async()=>{
 const smokeOrigin=process.env.AI_MANAGER_SMOKE_ORIGIN||'https://aim.test';
 const browser=await chromium.launch({headless:true});
 const page=await browser.newPage({viewport:{width:1440,height:1000}});
 let externalAssetRequests=0;
 const errors=[];page.on('pageerror',e=>errors.push(e.message));
 await page.addInitScript(()=>{
   window.__streams=[];
   window.EventSource=class {constructor(url){this.url=url;this.listeners={};this.closed=false;window.__streams.push(this);setTimeout(()=>this.onopen?.(),0)}addEventListener(name,callback){this.listeners[name]=callback}close(){this.closed=true}};
   window.__chatEvent=(payload,id='')=>{const stream=window.__streams.filter(x=>!x.closed).at(-1);stream?.listeners.update?.({data:JSON.stringify(payload),lastEventId:String(id)})};
 });
 await page.route('https://aim.test/ai/assets/*',r=>{const name=new URL(r.request().url()).pathname.split('/').at(-1);if(name.startsWith('external-records'))externalAssetRequests++;return r.fulfill({contentType:name.endsWith('.css')?'text/css':'application/javascript',body:fs.readFileSync(require('path').resolve(__dirname,'../static',name),'utf8')})});
 const now=Math.floor(Date.now()/1000);
 let task={id:'a123',title:'修正後續對話回傳',status:'waiting_input',phase:'work',machine:'vps',provider:'codex',cwd:'/tmp/demo',attempts:1,created_at:now-1000,updated_at:now,output:'首輪結果',error:null,interactive:true,backup:true,codex_model:'gpt-6-sol',codex_effort:'high',github_url:'https://github.com/example/demo',prompt:'修正後續對話',review:false};
 Object.assign(task,{tmux_session:'ai-task-a123',attach_command:'tmux -S /tmp/demo.sock attach -t ai-task-a123',worker_pid:12345,ai_pid:12346,controller_seen:now,max_concurrency:4,pane:{pane_dead:false}});
 const tasks=[task,{...task,id:'b123',title:'正在改善控制台',status:'running',interactive:false,pending_request_count:2},{...task,id:'c123',title:'準備新增功能',status:'queued'},{...task,id:'d123',title:'驗證部署失敗',status:'failed',interactive:false,error:'失敗原因',output:'部分成果'}];
 tasks.push({...task,id:'approved',title:'本人已確認',status:'delivered',human_approved:1,cwd:'/home/ubuntu/tw-stock-agent'}, {...task,id:'auto-delivered',title:'自動交付待審',status:'delivered',human_approved:0,cwd:''});
 let messages=Array.from({length:20},(_,i)=>({id:i,client_id:'message-'+i,role:i%2?'assistant':'user',text:'既有對話內容\n'.repeat(7),state:'received',created_at:now-i,turn_id:'first'}));
 let switchDefault='next_turn';
 let nativeGoal=null,pendingSettings=null,answerPosts=0,stopPosts=0,settingsPosts=0;
 let legacyCommentPosts=0;
 let round=1,events=[{id:1,kind:'created',message:'任務已排隊',created_at:now-1000},{id:2,kind:'start',message:'AI 開始',created_at:now-999},{id:3,kind:'progress',message:'驗證：測試成功',created_at:now-1},{id:4,kind:'finished',message:'本回合完成',created_at:now}];
 const commandCatalog=[{name:'plan',description:'只產生執行計畫，不修改程式',available:true,requires_confirmation:false},{name:'status',description:'查詢任務狀態',available:true,requires_confirmation:false},{name:'help',description:'列出指令',available:true,requires_confirmation:false}];
 const externalId='ext-'+ 'a'.repeat(32);
 const external={id:externalId,kind:'external_work',state:'waiting_input',observed_at:'2026-10-06T12:00:00Z',updated_at:now,metadata:{title:'tmux 外部紀錄 <script>bad()</script>',cwd:'/tmp/direct-codex',tool:'codex',conversation_id:'11111111-1111-4111-8111-111111111111',session:'h-codex',window:'0',pane:'%1',launch_command:'codex; $(touch /tmp/never-run)'},attach_command:'tmux attach-session -t =h-codex'};
 const externalLong='完整助手回覆🚀\n'.repeat(9000)+'全文結尾';
 let externalWrites=0,externalAvailable=true;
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
   else if(path==='/me')value={username:'yh',capabilities:{external_records:externalAvailable}};
   else if(path.startsWith('/external-records')){
     if(req.method()!=='GET')externalWrites++;
     if(path==='/external-records')value={records:[external],next_offset:null};
     else if(path.endsWith('/entries')){const after=Number(new URL(req.url()).searchParams.get('after'));value=after?{entries:[{seq:3,message_id:'assistant',kind:'assistant',part:1,final:true,text:externalLong.slice(16000),at:external.observed_at}],next_after:3,has_more:false}:{entries:[{seq:1,message_id:'prompt',kind:'user',part:0,final:true,text:'<img src=x onerror="window.externalXss=1">完整提示詞',at:external.observed_at},{seq:2,message_id:'assistant',kind:'assistant',part:0,final:false,text:externalLong.slice(0,16000),at:external.observed_at}],next_after:2,has_more:true}}
     else value=external;
   }
   else if(path==='/preferences'){if(req.method()==='PUT')switchDefault=req.postDataJSON().model_switch_default;value={model_switch_default:switchDefault}}
   else if(path==='/tasks')value=tasks;
   else if(path==='/machines')value=[{name:'vps',last_seen:now},{name:'windows',last_seen:now-1000,disabled:false}];
   else if(path==='/projects')value=[draft];
   else if(path==='/projects/project1')value=draft;
   else if(path==='/projects/project1/coordinate'){const body=req.postDataJSON();if(body.action!=='approve_result'||body.expected_version!==draft.version)throw Error('invalid human acceptance');draft.human_approved_by='user';draft.version++;value={status:'complete'}}
   else if(path==='/schedules')value=[{title:'每日研究',enabled:true,next_at:now+3600}];
   else if(path==='/codex/models')value={available:false,models:[]};
   else if(path==='/quota')value={available:false,error:'test'};
   else if(path==='/tasks/a123')value=task;
   else if(path==='/tasks/a123/desktop-jobs')value=[{id:'step1',machine:'windows',status:'queued',waiting_reason:'等待電腦上線',reason:'Android SDK 在本機',artifacts:[]}];
   else if(path==='/tasks/a123/events'){const after=Number(new URL(req.url()).searchParams.get('after'));value=events.filter(e=>e.id>after)}
   else if(path==='/tasks/a123/conversation/settings'){settingsPosts++;pendingSettings=req.postDataJSON();value={pending_settings:pendingSettings}}
   else if(path==='/tasks/a123/conversation/interrupt'){stopPosts++;task.status='waiting_input';value={runtime_state:'interrupt_requested'}}
   else if(path.includes('/conversation/requests/')){answerPosts++;const result=req.postDataJSON().result;if(!result.answers?.direction?.answers?.[0])throw Error('missing answer');value={state:'answered',cursor:1003.5}}
   else if(path==='/tasks/a123/conversation')value={model_switch_default:switchDefault,state:'open',runtime_state:task.status==='running'?'running':'idle',messages,turn_plan_only:task.phase==='plan',goal:nativeGoal,pending_settings:pendingSettings,attach_command:'tmux attach',terminal_alive:true};
   else if(path==='/tasks/a123/messages'){
      const data=req.postDataJSON();round++;task.status='running';task.phase='work';messages.push({id:messages.length,client_id:data.client_id,role:'user',text:data.text,state:'submitted',created_at:now});value={state:'submitted'};
      setTimeout(()=>{task.status='waiting_input';task.output='後續結果 '+round;messages.push({id:messages.length,client_id:'answer-'+round,role:'assistant',text:task.output,state:'received',created_at:now});events.push({id:events.length+1,kind:'finished',message:task.output,created_at:now})},300);
   }
   else if(path==='/tasks/d123')value=tasks[3];
   else if(path==='/tasks/d123/events')value=[];
   else if(path==='/tasks/d123/comments'){legacyCommentPosts++;value={ok:true}}
   else if(path==='/tasks/b123')value={...tasks[1],machine:'windows',provider:'agy'};
   else if(path==='/tasks/b123/events')value=[{id:10,kind:'progress',message:'實作：桌面端進行中',created_at:now}];
   await route.fulfill({json:value});
 });
 await page.route('https://aim.test/ai/',r=>r.fulfill({contentType:'text/html',body:fs.readFileSync(require('path').resolve(__dirname,'../static/index.html'),'utf8')}));
 await page.goto(smokeOrigin+'/ai/');
 await expect(page.locator('#taskCategories')).toContainText('正在改善控制台');
 await expect(page.locator('#taskCategories')).toContainText('2 個問題待回答');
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
 await page.locator('#historySearch').fill('強化任務總覽');
 await expect(page.locator('#historyItems')).toContainText('強化任務總覽');
 if(await page.locator('#historyItems button').count()!==1)throw Error('display title search failed');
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
 await page.locator('#chatInfoToggle').click();
 await expect(page.locator('#runtimePanel')).toBeVisible();
 await expect(page.locator('#runtimeState')).toContainText('ai-task-a123');
 await expect(page.locator('#runtimeState')).toContainText('worker PID 12345');
 await expect(page.locator('#runtimeAttach')).toContainText('tmux -S /tmp/demo.sock attach -t ai-task-a123');
 await expect(page.locator('#taskOverview')).toContainText('Attempts');
 await expect(page.locator('#taskFlow')).toContainText('Started');
 await expect(page.locator('#desktopJobsPanel')).toBeVisible();
 await expect(page.locator('#desktopJobs')).toContainText('等待電腦上線');
 await expect(page.locator('#desktopJobs')).toContainText('Android SDK 在本機');
 await page.screenshot({path:'/tmp/ai-manager-desktop-handoff.png',fullPage:true});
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
 await page.locator('#chatInfoClose').click();
 await page.setViewportSize({width:390,height:844});
 await page.locator('#comment').fill('/');await expect(page.locator('#commentCommands')).toBeVisible();
 await page.locator('#commentCommands button').filter({hasText:'/plan'}).click();
 if(await page.locator('#comment').inputValue()!=='/plan ')throw Error('touch command selection failed');
 if(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth))throw Error('mobile slash menu overflow');
 await page.screenshot({path:'/tmp/ai-manager-slash-mobile.png',fullPage:true});
 await page.mouse.move(380,20);
 await page.setViewportSize({width:1440,height:1000});
 await page.mouse.move(1300,20);await page.keyboard.press('Escape');
 await page.screenshot({path:'/tmp/ai-manager-conversation-desktop.png',fullPage:true});
 // Structured streaming, AI prompts and native composer controls, without live API calls.
 await page.evaluate(()=>window.__chatEvent({type:'state',state:'open',runtime_state:'running',native_mode:'direct',goal:null}));
 await page.evaluate(()=>window.__chatEvent({type:'item',turn_id:'live',item:{id:'live-answer',type:'agentMessage',text:'',_complete:false}},1000));
 await page.evaluate(()=>window.__chatEvent({type:'delta',item_id:'live-answer',item_type:'agentMessage',turn_id:'live',field:'text',delta:'**即時生成**\n\n```python\nprint("hello")\n```'},1001));
 await expect(page.locator('[data-role="assistant"]').last()).toContainText('即時生成');
 await expect(page.locator('.chat-message.streaming').last()).toBeVisible();
 if(await page.locator('.chat-message.streaming strong').filter({hasText:'即時生成'}).count()!==1)throw Error('Markdown emphasis missing');
 await expect(page.locator('.code-block pre').last()).toContainText('print("hello")');
 const request={id:'request-test',method:'item/tool/requestUserInput',state:'pending',params:{questions:[{id:'direction',header:'方向',question:'選擇實作方向',options:[{label:'方案 A',description:'保留既有資料'},{label:'方案 B',description:'建立新資料'}]}]}};
 await page.evaluate(request=>window.__chatEvent({type:'request',request},1002),request);
 await expect(page.locator('#chatRequests')).toContainText('選擇實作方向');
 if(await page.locator('#chatRequests input:checked').count())throw Error('AI prompt silently selected an answer');
 await page.locator('#chatRequests textarea').fill('我的方向');
 await page.setViewportSize({width:390,height:844});
 await expect(page.locator('#chatAttention')).toContainText('1 個問題待回答');
 await page.locator('#chatAttentionJump').click();
 await expect(page.locator('#chatRequests textarea')).toBeVisible();
 await page.screenshot({path:'/tmp/ai-manager-trust-question-mobile.png',fullPage:true});
 await page.setViewportSize({width:1440,height:1000});
 await page.screenshot({path:'/tmp/ai-manager-trust-question-desktop.png',fullPage:true});
 await page.evaluate(()=>window.__chatEvent({type:'delta',item_id:'live-answer',item_type:'agentMessage',field:'text',delta:'\n持續生成'},1003));
 if(await page.locator('#chatRequests textarea').inputValue()!=='我的方向')throw Error('streaming erased draft answer');
 await page.locator('#chatRequests button.primary').click();
 await expect(page.locator('#chatStatus')).toContainText('正在工作');
 if(answerPosts!==1||await page.locator('#chatRequests form').count())throw Error('AI answer not submitted exactly once');
 await expect(page.locator('#chatRequests')).toContainText('回答已保存，等待送出');
 await page.evaluate(request=>{
   window.__streams.filter(x=>!x.closed).at(-1).listeners.snapshot({data:JSON.stringify({cursor:1003,messages:[],items:[],requests:[request]})});
   window.__chatEvent({type:'request',request},1003.1);
 },request);
 await expect(page.locator('#chatRequests')).toContainText('回答已保存，等待送出');
 await expect(page.locator('#chatAttention')).toContainText('回答等待 Codex 確認');

 await page.evaluate(()=>window.__chatEvent({type:'item',turn_id:'live',item:{id:'live-answer',type:'agentMessage',text:'正式回覆 <img src=x onerror="window.__unsafe=1">\n[危險連結](javascript:alert(1))',_complete:true,status:'completed'}},1004));
 await expect(page.locator('[data-role="assistant"]').last()).toContainText('正式回覆');
 if(await page.locator('.chat-message.streaming').count())throw Error('final text remained streaming');
 if(await page.locator('#conversationMessages img').count()||await page.locator('#conversationMessages a[href^="javascript:"]').count()||await page.evaluate(()=>!!window.__unsafe))throw Error('unsafe Markdown executed');
 await page.evaluate(()=>window.__chatEvent({type:'delta',item_id:'live-answer',item_type:'agentMessage',field:'text',delta:'重複內容'},1003));
 if((await page.locator('#conversationMessages').textContent()).includes('重複內容'))throw Error('replayed delta duplicated');
 await page.evaluate(()=>window.__chatEvent({type:'item',turn_id:'live',item:{id:'live-command',type:'commandExecution',command:'python -m unittest',aggregatedOutput:'checks passed',status:'completed',_complete:true}},1005));
 await page.locator('.chat-tool summary').last().click();
 await expect(page.locator('.chat-tool pre').last()).toContainText('checks passed');
 await page.evaluate(request=>window.__chatEvent({type:'request',request:{...request,state:'sent'}},1006),request);
 await expect(page.locator('#chatRequests')).toContainText('回答已送出，等待 Codex 確認');
 await page.evaluate(request=>window.__chatEvent({type:'request',request:{...request,state:'uncertain'}},1007),request);
 await expect(page.locator('#chatAttention')).toContainText('傳送結果待確認');
 await page.evaluate(request=>window.__chatEvent({type:'request',request:{...request,state:'resolved'}},1008),request);
 await expect(page.locator('#chatRequests summary')).toContainText('Codex 已結束此提問');
 await page.evaluate(()=>{
   window.__chatEvent({type:'message',message:{id:900,client_id:'delivery',role:'user',text:'追加要求',state:'submitted',dispatch_kind:'steer',accepted_at:1}},1009);
   window.__chatEvent({type:'item',turn_id:'live',item:{id:'delivery-item',type:'userMessage',content:[{type:'text',text:'[AI Manager message delivery]\n追加要求'}]}},1010);
 });
 await expect(page.locator('.chat-message.user').filter({hasText:'追加要求'})).toContainText('Codex 已接受 · 已加入當前回合');
 if(!await page.locator('.chat-message.user').filter({hasText:'追加要求'}).locator('.chat-message-head').isVisible())throw Error('delivery evidence hidden by CSS');
 await page.evaluate(()=>window.__chatEvent({type:'state',cursor:1000,runtime_state:'idle',messages:[]}));
 await expect(page.locator('#chatStatus')).toContainText('正在工作');
 await expect(page.locator('.chat-message.user').filter({hasText:'追加要求'})).toContainText('Codex 已接受');
 await page.evaluate(()=>window.__streams.filter(x=>!x.closed).at(-1).onerror());
 await expect(page.locator('#chatConnection')).toContainText('顯示上次狀態');
 await page.evaluate(()=>window.__streams.filter(x=>!x.closed).at(-1).listeners.heartbeat({data:'{}'}));
 await expect(page.locator('#chatConnection')).toContainText('即時連線');
 await page.locator('#chatMode').selectOption('plan');
 await expect(page.locator('#chatSettingsState')).toContainText('下一回合套用');
 if(settingsPosts!==1||pendingSettings.mode!=='plan')throw Error('mode setting not queued');
 if(pendingSettings.apply_when!=='next_turn')throw Error('next-turn switch was not the default');
 await page.locator('#chatApplyWhen').selectOption('immediate');
 await page.waitForFunction(()=>document.getElementById('chatSettingsState').textContent.includes('立即停止並接續'));
 if(pendingSettings.apply_when!=='immediate')throw Error('immediate switch policy not sent');
 await page.evaluate(()=>window.__chatEvent({type:'settings',settings_status:'failed',settings_error:'模型確認逾時',pending_settings:{model:'gpt-6-sol',effort:'high',mode:'plan',apply_when:'immediate'}}));
 await expect(page.locator('#chatSettingsState')).toContainText('切換未確認');
 await expect(page.locator('#chatRetrySettings')).toBeVisible();
 await page.evaluate(()=>window.__chatEvent({type:'settings',settings_status:'applied',settings_error:null,pending_settings:null,applied_settings:{model:'gpt-6-sol',effort:'high',mode:'plan',source:'codex',verified_at:1}}));
 await expect(page.locator('#chatSettingsState')).toContainText('Codex 已確認：gpt-6-sol');
 if(await page.locator('#chatRetrySettings').isVisible())throw Error('confirmed switch still offers retry');
 await page.evaluate(()=>{
  window.__chatEvent({type:'item',turn_id:'live',item:{id:'skill-evidence',type:'commandExecution',command:'cat /skills/demo/SKILL.md',status:'completed',exitCode:0,_complete:true}},1011);
  window.__chatEvent({type:'skill_usage',item_id:'skill-evidence',skills:[{name:'demo <img onerror=bad()>',path:'/skills/demo/SKILL.md',evidence:'read',item_id:'skill-evidence',turn_id:'live'}]},1012);
 });
 await page.locator('#chatInfoToggle').click();
 await expect(page.locator('#skillsPanel')).toContainText('demo <img onerror=bad()>');
 if(await page.locator('#skillUsageList img').count())throw Error('skill metadata injected HTML');
 await page.locator('#skillUsageList summary').click();
 await page.locator('#skillUsageList button').click();
 await expect(page.locator('#skillUsageList')).toContainText('回合 live');
 await page.screenshot({path:'/tmp/ai-manager-skills-desktop.png',fullPage:true});
 await page.setViewportSize({width:390,height:844});
 await expect(page.locator('#skillsPanel')).toBeVisible();
 await page.screenshot({path:'/tmp/ai-manager-skills-mobile.png',fullPage:true});
 await page.setViewportSize({width:1440,height:1000});await page.locator('#chatInfoClose').click();

 await page.locator('#chatStop').click();
 if(stopPosts!==1)throw Error('stop not dispatched');
 await page.locator('#comment').fill('換行測試');await page.locator('#comment').press('Shift+Enter');
 if(!(await page.locator('#comment').inputValue()).includes('\n'))throw Error('Shift+Enter did not insert newline');
 const countBefore=messages.length;
 await page.locator('#comment').dispatchEvent('keydown',{key:'Enter',code:'Enter',isComposing:true});
 if(messages.length!==countBefore)throw Error('IME composition sent a message');
 await page.locator('#comment').fill('鍵盤送出');await page.locator('#comment').press('Enter');
 await page.waitForFunction(()=>document.getElementById('comment').value==='');
 if(!messages.some(m=>m.text==='鍵盤送出'))throw Error('Enter did not send message');
 await page.locator('#comment').fill('');
 await page.evaluate(()=>{
   const stream=window.__streams.filter(x=>!x.closed).at(-1);
   stream.listeners.snapshot({data:JSON.stringify({cursor:2000,messages:[{id:501,client_id:'demo',role:'user',text:'把任務對話改成即時串流，保留既有驗收流程。',state:'submitted',created_at:0}],requests:[],items:[
     {item_id:'demo-user',created_at:0,item:{id:'demo-user',type:'userMessage',content:[{type:'text',text:'[AI Manager message demo]\n把任務對話改成即時串流'}]}},
     {item_id:'demo-command',created_at:1,item:{id:'demo-command',type:'commandExecution',command:'python -m unittest discover -s tests -v',aggregatedOutput:'All regression checks passed.',status:'completed',_complete:true}},
     {item_id:'demo-answer',created_at:2,item:{id:'demo-answer',type:'agentMessage',text:'已完成任務對話更新。\n\n- 回覆會即時顯示，執行中可以補充指示。\n- 命令與檔案修改可展開查看。\n- 重整頁面後，仍能接續同一個 VPS Codex 對話。\n\n原有審查、備份與人工驗收流程均已保留。',_complete:true,status:'completed'}}
   ]})});
   window.__chatEvent({type:'state',state:'open',runtime_state:'idle',native_mode:'direct',pending_settings:null});
 });
 await expect(page.locator('#conversationMessages')).toContainText('已完成任務對話更新');
 await page.screenshot({path:'/tmp/ai-manager-chat-desktop.png',fullPage:true});
 await page.setViewportSize({width:390,height:844});
 await page.screenshot({path:'/tmp/ai-manager-chat-mobile.png',fullPage:true});
 if(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth))throw Error('streaming mobile view overflow');
 await page.setViewportSize({width:1440,height:1000});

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
 await expect(page.locator('#conversationMessages')).toContainText('部分成果');
 if(await page.locator('#chatControls').isVisible())throw Error('legacy task exposes unsupported settings');
 if(await page.evaluate(()=>window.__streams.some(s=>!s.closed)))throw Error('legacy task opens conversation stream');
 await page.screenshot({path:'/tmp/ai-manager-legacy-task.png',fullPage:true});
 await page.locator('#chatInfoToggle').click();
 await expect(page.locator('#output')).toHaveText('部分成果');
 await expect(page.locator('#taskError')).toHaveText('失敗原因');
 await page.locator('#comment').fill('補充舊任務');await page.locator('#comment').press('Enter');
 await page.waitForTimeout(200);if(legacyCommentPosts!==1)throw Error('legacy comment did not use existing API');
 await page.evaluate(()=>show('b123'));
 await expect(page.locator('#conversationMessages')).toContainText('實作：桌面端進行中');
 await expect(page.locator('#conversationMessages')).toContainText('Antigravity');
 if(await page.locator('#chatControls').isVisible())throw Error('desktop task exposes Codex settings');
 await page.setViewportSize({width:390,height:844});
 await page.screenshot({path:'/tmp/ai-manager-desktop-task-mobile.png',fullPage:true});
 await page.locator('#chatInfoToggle').click();await expect(page.locator('#taskInfoPanel')).toBeVisible();
 await page.locator('#chatInfoClose').click();await page.locator('#chatBack').click();
 await page.setViewportSize({width:1440,height:1000});
 for(const [nav,view] of [['navSettings','settingsView'],['navUsage','usageView'],['navDevices','devices'],['navCreate','newTaskView']]){
   await page.locator('#'+nav).click();await expect(page.locator('#'+view)).toBeVisible();
   const style=await page.evaluate(()=>({page:getComputedStyle(document.documentElement).getPropertyValue('--page').trim(),rail:getComputedStyle(document.querySelector('.sidebar')).width}));
   if(!['#fff','#191919'].includes(style.page)||style.rail!=='248px')throw Error('shared design missing: '+nav);
   await page.screenshot({path:'/tmp/ai-manager-'+view+'.png',fullPage:true});
 }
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
 await page.locator('#chatBack').click();await expect(page.locator('#historyPageTitle')).toHaveText('demo');
 await page.locator('#historyBack').click();await expect(page.locator('#historyPageTitle')).toHaveText('選擇專案／workspace');
 for(const [nav,view] of [['navProjects','projectsView'],['navSchedules','schedulesView']]){await page.locator('#mobileMenu').click();await page.locator('#'+nav).click();await expect(page.locator('#'+view)).toBeVisible()}
 await page.locator('#mobileMenu').click();await page.locator('#navTasks').click();
 await page.screenshot({path:'/tmp/ai-manager-dashboard-mobile.png',fullPage:true});
 if(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth))throw Error('mobile horizontal overflow');
 // Passive external records: mobile navigation, safe text, full paginated content and desktop layout.
 await page.locator('#mobileMenu').click();await page.locator('#navExternal').click();
 await expect(page.locator('#externalView')).toBeVisible();
 await page.locator('#externalSearch').fill('missing');await expect(page.locator('#externalList')).toContainText('沒有符合');
 await page.locator('#externalSearch').fill('direct-codex');
 await page.locator('#externalList button').click();
 await expect(page.locator('#externalMetadata')).toContainText('codex; $(touch /tmp/never-run)');
 await expect(page.locator('#externalState')).toContainText('等待下一輪');
 await expect(page.locator('#externalEntries')).toContainText('完整提示詞');
 await page.locator('#externalEntriesMore').click();
 await expect(page.locator('#externalEntries')).toContainText('全文結尾');
 if(await page.locator('#externalEntries pre').nth(1).textContent()!==externalLong)throw Error('external conversation truncated');
 if(await page.locator('#externalView img,#externalView script').count()||await page.evaluate(()=>window.externalXss))throw Error('external HTML executed');
 if(await page.evaluate(()=>document.documentElement.scrollWidth>innerWidth))throw Error('external mobile overflow');
 await page.evaluate(()=>document.getElementById('externalDetail').scrollIntoView({block:'start'}));
 await page.screenshot({path:'/tmp/ai-manager-external-mobile.png',fullPage:false});
 await page.setViewportSize({width:1440,height:1000});
 await page.evaluate(()=>document.getElementById('externalDetail').scrollIntoView({block:'start'}));
 await page.screenshot({path:'/tmp/ai-manager-external-desktop.png',fullPage:false});
 await page.locator('#externalClose').click();await page.locator('#externalRefresh').click();
 if(externalWrites)throw Error('external viewer attempted a write');
 await page.evaluate(()=>setView('settings'));
 await page.waitForFunction(()=>document.getElementById('modelSwitchDefault').value==='next_turn');
 await page.locator('#modelSwitchDefault').selectOption('immediate');
 await page.locator('#switchPreferenceForm button').click();
 await expect(page.locator('#switchPreferenceStatus')).toContainText('已儲存');
 await page.evaluate(()=>show('a123'));
 if(await page.locator('#chatApplyWhen').inputValue()!=='immediate')throw Error('saved switch preference not loaded into conversation');
 const assetsBeforeLegacy=externalAssetRequests;externalAvailable=false;await page.reload();
 await expect(page.locator('#dashboardView')).toBeVisible();
 if(await page.locator('#navExternal').isVisible())throw Error('external feature exposed before backend deployment');
 if(externalAssetRequests!==assetsBeforeLegacy)throw Error('new assets requested from legacy backend');
 if(errors.length)throw Error(errors.join('\n'));
 console.log('PASS: external journal desktop/mobile, search, paginated full text, XSS protection and no execution writes; streaming text/final correction, AI questions and draft preservation, safe Markdown, next-turn settings, stop, Enter/Shift+Enter/IME; workspace flyout hover/click/keyboard/outside close and viewport bounds, compact legacy titles/full-title search, mobile focused console/grouped history/back/menu navigation; desktop/mobile dashboard, draft navigation, timeline, separate output/error, first result → two followups → /plan rounds; slash menu, keyboard/mouse/Escape, unknown commands and regular slashes; no JS exceptions');
 await browser.close();
})().catch(e=>{console.error(e);process.exit(1)});
