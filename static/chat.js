/* Codex task client. Render untrusted Markdown through DOM APIs, never innerHTML. */
const ChatUI=(()=>{
  const byId=id=>document.getElementById(id);
  const el=(tag,className,text)=>{const node=document.createElement(tag);if(className)node.className=className;if(text!==undefined)node.textContent=text;return node};
  let task=null,state=null,source=null,streamTask=null,cursor=0,items=new Map(),requests=new Map(),nodes=new Map(),frame=null,settingsSignature='',stateCursor=0,connectionTimer=null,lastContact=0,answerFloor=0;
  let skillUsage=new Map();
  const drafts=new Map(),settingsJobs=new Map(),sendingTasks=new Set(),sendNotices=new Map();
  const nearBottom=()=>{const box=byId('conversationMessages');return box.scrollHeight-box.scrollTop-box.clientHeight<75};
  function safeLink(url){try{const parsed=new URL(url,location.origin);return ['https:','http:'].includes(parsed.protocol)?parsed.href:null}catch{return null}}
  function inline(parent,text){
    const pattern=/(`[^`\n]+`|\*\*[^*\n]+\*\*|__[^_\n]+__|\*[^*\n]+\*|\[[^\]\n]+\]\([^\s)]+\))/g;
    let offset=0;
    for(const match of text.matchAll(pattern)){
      parent.append(document.createTextNode(text.slice(offset,match.index)));const token=match[0];let node;
      if(token.startsWith('`'))node=el('code','',token.slice(1,-1));
      else if(token.startsWith('**')||token.startsWith('__'))node=el('strong','',token.slice(2,-2));
      else if(token.startsWith('*'))node=el('em','',token.slice(1,-1));
      else{const link=token.match(/^\[([^\]]+)\]\(([^)]+)\)$/);const href=safeLink(link[2]);node=el(href?'a':'span','',link[1]);if(href){node.href=href;node.target='_blank';node.rel='noopener noreferrer'}}
      parent.append(node);offset=match.index+token.length;
    }
    parent.append(document.createTextNode(text.slice(offset)));
  }
  function codeBlock(text,language=''){
    const block=el('div','code-block'),head=el('div','code-heading'),copy=el('button','','複製');copy.type='button';head.append(el('span','',language||'程式碼'),copy);
    copy.onclick=async()=>{try{await navigator.clipboard.writeText(text);copy.textContent='已複製';setTimeout(()=>copy.textContent='複製',1800)}catch{copy.textContent='無法複製'}};
    block.append(head,el('pre','',text));return block;
  }
  function markdown(text){
    const root=el('div','markdown'),lines=String(text||'').replace(/\r\n/g,'\n').split('\n');let index=0;
    const cells=line=>line.trim().replace(/^\||\|$/g,'').split('|').map(x=>x.trim());
    while(index<lines.length){
      const line=lines[index];if(!line.trim()){index++;continue}
      const fence=line.match(/^\s*(`{3,}|~{3,})(.*)$/);
      if(fence){const body=[];index++;while(index<lines.length&&!lines[index].trim().startsWith(fence[1]))body.push(lines[index++]);if(index<lines.length)index++;root.append(codeBlock(body.join('\n'),fence[2].trim()));continue}
      if(index+1<lines.length&&line.includes('|')&&/^\s*\|?\s*:?-{3,}/.test(lines[index+1])){
        const wrap=el('div','table-wrap'),table=el('table'),head=el('tr');for(const cell of cells(line)){const td=el('th');inline(td,cell);head.append(td)}table.append(head);index+=2;
        while(index<lines.length&&lines[index].includes('|')&&lines[index].trim()){const row=el('tr');for(const cell of cells(lines[index++])){const td=el('td');inline(td,cell);row.append(td)}table.append(row)}wrap.append(table);root.append(wrap);continue;
      }
      const heading=line.match(/^(#{1,6})\s+(.+)$/);if(heading){const node=el('h'+Math.min(heading[1].length,4));inline(node,heading[2]);root.append(node);index++;continue}
      if(/^\s*([-*_])(?:\s*\1){2,}\s*$/.test(line)){root.append(el('hr'));index++;continue}
      if(/^\s*>\s?/.test(line)){const node=el('blockquote');while(index<lines.length&&/^\s*>/.test(lines[index])){inline(node,lines[index++].replace(/^\s*>\s?/,''));node.append(el('br'))}root.append(node);continue}
      const list=line.match(/^\s*(?:([-*+])|\d+[.)])\s+(.+)$/);
      if(list){const node=el(list[1]?'ul':'ol');while(index<lines.length){const next=lines[index].match(/^\s*(?:([-*+])|\d+[.)])\s+(.+)$/);if(!next||!!next[1]!==!!list[1])break;const li=el('li');inline(li,next[2]);node.append(li);index++}root.append(node);continue}
      const paragraph=el('p');inline(paragraph,line);index++;
      while(index<lines.length&&lines[index].trim()&&!/^\s*(?:#{1,6}\s|`{3,}|~{3,}|>|[-*+]\s|\d+[.)]\s)/.test(lines[index])){paragraph.append(el('br'));inline(paragraph,lines[index++])}root.append(paragraph);
    }
    return root;
  }
  function close(){
    if(task)drafts.set(task.id,byId('comment').value);
    if(connectionTimer)clearInterval(connectionTimer);connectionTimer=null;stateCursor=0;lastContact=0;answerFloor=0;
    if(source)source.close();source=null;streamTask=null;task=null;state=null;cursor=0;items.clear();requests.clear();skillUsage.clear();nodes.clear();settingsSignature='';
    document.body.classList.remove('chat-active','info-open','rail-collapsed','legacy-task');
    if(frame){cancelAnimationFrame(frame);frame=null}
  }
  function view(name){if(name!=='detail')close()}
  function latest(){const box=byId('conversationMessages');box.scrollTop=box.scrollHeight;byId('latestConversation').hidden=true;box.dataset.followLatest='true'}
  function requestRender(){if(!frame)frame=requestAnimationFrame(()=>{frame=null;render()})}
  function deliveryText(message){
    if(message.role!=='user')return '';
    const label={queued:'Manager 已收到，等待提交',submitting:'正在提交給 Codex',submitted:'Codex 已接受',failed:'提交失敗',uncertain:'送達結果待確認，未自動重送',canceled:'已取消'}[message.state]||'';
    if(message.state==='queued'&&message.command&&['running','finalizing'].includes(state.runtime_state))return label+' · 模式指令等待回合結束';
    if(message.state!=='submitted')return label;
    const kind={steer:'已加入當前回合',start:'已啟動新回合',control:'原生指令已接受'}[message.dispatch_kind]||'提交方式未記錄';
    return label+' · '+kind+(message.accepted_at?' · '+new Date(message.accepted_at*1000).toLocaleTimeString():'');
  }
  function messageNode(entry){
    const {role,text,streaming,delivery}=entry;
    const card=el('article','chat-message '+role+(streaming?' streaming':''));card.dataset.role=role;
    const head=el('div','chat-message-head');head.append(el('strong','',role==='user'?'你':task?.provider==='agy'?'Antigravity':task?.provider==='both'?'AI':'Codex'),el('span','',streaming?'正在生成':delivery||''));card.append(head);
    if(role==='user')card.append(el('div','markdown',text));else card.append(markdown(text));return card;
  }
  function toolNode(item){
    const node=el('details','chat-tool'),summary=el('summary');
    const labels={commandExecution:'執行命令',fileChange:'修改檔案',mcpToolCall:'使用工具',dynamicToolCall:'使用工具',webSearch:'搜尋網頁',turnDiff:'本回合修改',turnPlan:'工作計畫',collabAgentToolCall:'協作進度',imageGeneration:'產生圖片'};
    const title=item.command||item.tool||item.query||labels[item.type]||item.type;
    const status={inProgress:'執行中',completed:'已完成',failed:'失敗',declined:'已拒絕',interrupted:'已停止'}[item.status]||'';
    summary.append(el('span','tool-title',(item.type==='commandExecution'?'⌘ ':'◇ ')+title),el('span','tool-state',status));node.append(summary);
    if(item.type==='fileChange'){
      const files=el('div','tool-files');for(const change of item.changes||[])files.append(el('div','',(change.kind?.type||'修改')+' · '+change.path));node.append(files);
      node.append(el('pre','',(item.changes||[]).map(x=>x.diff||'').join('\n')));
    }else if(item.type==='turnPlan')node.append(el('pre','',item.plan.map(x=>(x.status==='completed'?'✓ ':x.status==='inProgress'?'◉ ':'○ ')+x.step).join('\n')));
    else if(item.type==='turnDiff')node.append(el('pre','',item.diff||''));
    else{const parts=[item.command?`$ ${item.command}`:'',item.aggregatedOutput||'',item.error?JSON.stringify(item.error,null,2):'',item.result?JSON.stringify(item.result,null,2):''];if(item.cwd)parts.unshift(item.cwd);node.append(el('pre','',parts.filter(Boolean).join('\n')||JSON.stringify(item,null,2)))}
    return node;
  }
  function render(){
    if(!task||byId('detailView').hidden)return;
    const box=byId('conversationMessages'),follow=box.dataset.followLatest==='true'||nearBottom(),scroll=box.scrollTop;
    const entries=[],messages=state.messages||[],represented=new Set();
    const firstItemTime=Math.min(...[...items.values()].map(x=>x.created_at||Date.now()/1000));
    for(const row of items.values()){
      const item=row.item;
      if(item.type==='userMessage'){
        const raw=(item.content||[]).filter(x=>x.type==='text').map(x=>x.text).join('\n'),marker=raw.match(/\[AI Manager message ([^\]]+)\]/),message=marker?messages.find(m=>m.client_id===marker[1]):null;
        if(message){represented.add(message.id);entries.push({key:'message:'+message.id,role:'user',text:message.text,delivery:deliveryText(message)})}
        else if(!marker)entries.push({key:'item:'+item.id,role:'user',text:raw});
      }else if(item.type==='agentMessage'||item.type==='plan'){
        for(const message of messages)if(message.item_id===item.id||message.client_id==='codex:'+item.id)represented.add(message.id);
        entries.push({key:'item:'+item.id,role:'assistant',text:item.text||'',streaming:!item._complete});
      }else if(item.type!=='reasoning')entries.push({key:'item:'+item.id,tool:item});
    }
    const legacy=[],pending=[];
    for(const message of messages){
      if(represented.has(message.id)||((message.client_id||'').startsWith('codex:')&&message.role==='user'&&message.text.includes('[AI Manager message ')))continue;
      const delivery=deliveryText(message);
      const entry={key:'message:'+message.id,role:message.role,text:message.text,delivery};
      if(['queued','submitting','uncertain','failed','canceled'].includes(message.state)||message.role==='user'&&message.state==='submitted'&&items.size&&message.created_at>=firstItemTime)pending.push(entry);else legacy.push(entry);
    }
    if(state.plan?.length)entries.push({key:'active-plan',tool:{type:'turnPlan',plan:state.plan,status:state.runtime_state==='running'?'inProgress':'completed'}});
    const all=[...legacy,...entries,...pending],activeKeys=new Set();let previous=null;
    for(const entry of all){
      activeKeys.add(entry.key);const signature=JSON.stringify(entry);let saved=nodes.get(entry.key);
      if(!saved||saved.signature!==signature){const node=entry.tool?toolNode(entry.tool):messageNode(entry);if(saved?.node.open)node.open=true;if(saved)saved.node.replaceWith(node);saved={signature,node};nodes.set(entry.key,saved)}
      const target=previous?previous.nextSibling:box.firstChild;if(target!==saved.node)box.insertBefore(saved.node,target);previous=saved.node;
    }
    for(const [key,saved] of nodes)if(!activeKeys.has(key)){saved.node.remove();nodes.delete(key)}
    if(!all.length&&!box.querySelector('.chat-empty'))box.append(el('p','chat-empty muted','Codex 正在準備對話…'));
    if(all.length)box.querySelector('.chat-empty')?.remove();
    box.scrollTop=follow?box.scrollHeight:scroll;delete box.dataset.followLatest;
    byId('latestConversation').hidden=nearBottom();
    renderRequests();renderState();
  }
  function renderComposer(){
    if(!task)return;
    const workbenchClosed=task.workbench&&(task.workbench.state!=='active'||task.workbench.project_status==='complete'||task.id!==task.workbench.coordinator_task_id&&!task.workbench.stages.some(s=>s.task_id===task.id&&s.state==='running'));
    const closed=workbenchClosed||task.interactive&&['closing','closed'].includes(state?.state);
    const loading=selected!==task.id;
    byId('comment').disabled=!!closed||loading;byId('chatSend').disabled=!!closed||loading||sendingTasks.has(task.id);
    for(const control of byId('chatControls').querySelectorAll('select'))control.disabled=!!closed||loading;
    byId('chatSendState').textContent=sendNotices.get(task.id)||'';
    byId('chatRetrySettings').hidden=!task.interactive||(settingsJobs.get(task.id)?.status!=='failed'&&state?.settings_status!=='failed');
  }
  function loading(){renderComposer()}
  function submitted(id,text,notice){
    if(task?.id===id&&byId('comment').value===text){byId('comment').value='';resizeComposer();drafts.set(id,'')}
    else if(drafts.get(id)===text)drafts.set(id,'');
    sendNotices.set(id,notice);if(task?.id===id)renderComposer();
  }
  function submissionFailed(id,error,retryable=false){
    sendNotices.set(id,'尚未確認送出成功：'+(error.message||String(error))+'。原文已保留。'+(retryable?'相同文字重試會沿用訊息編號。':''));
    if(task?.id===id){msg(error);renderComposer()}
  }
  function renderSkills(){
    const panel=byId('skillsPanel'),host=byId('skillUsageList');panel.hidden=!task?.interactive;
    if(panel.hidden)return;
    const signature=JSON.stringify([...skillUsage.values()]);if(host.dataset.signature===signature)return;host.dataset.signature=signature;host.replaceChildren();
    const groups=new Map();for(const skill of skillUsage.values()){const group=groups.get(skill.path)||[];group.push(skill);groups.set(skill.path,group)}
    for(const entries of groups.values()){
      const skill=entries.at(-1),card=el('details','skill-record'),summary=el('summary','',skill.name+' · '+entries.length+' 筆紀錄');card.append(summary,el('p','muted',skill.path));
      for(const evidence of entries){const button=el('button','text-button',(evidence.evidence==='loaded'?'已載入指引':'已讀取指引')+' · 回合 '+(evidence.turn_id||'未記錄'));button.type='button';button.onclick=()=>{const node=nodes.get('item:'+evidence.item_id)?.node;if(node){if(matchMedia('(max-width:650px)').matches)info(false);if(node.tagName==='DETAILS')node.open=true;node.scrollIntoView({block:'center'});node.tabIndex=-1;node.focus()}};card.append(button)}
      host.append(card);
    }
    if(!groups.size)host.append(el('p','muted','尚未捕捉到 skill 指引讀取或載入紀錄。'));
  }
  function loadSkills(skills){skillUsage=new Map((skills||[]).map(x=>[x.item_id+':'+x.path,x]))}
  function renderState(){
    renderComposer();renderSkills();
    if(!task?.interactive)return;
    const running=state.runtime_state==='running';
    const pending=[...requests.values()].filter(x=>x.state==='pending').length;
    const labels={starting:'準備對話中',idle:'等待你的訊息',running:'Codex 正在工作',finalizing:'整理成果與備份',finalize_failed:'整理成果失敗',interrupt_requested:'正在停止',stopped:'對話已結束'};
    const lifecycle={opening:'正在恢復或準備對話',interrupted:'對話已中斷，需要恢復',closing:'正在關閉對話',closed:'對話已結束'}[state.state];
    const queued=(state.messages||[]).filter(x=>['queued','submitting'].includes(x.state)).length;
    byId('chatStatus').textContent=lifecycle||(pending?`Codex 有 ${pending} 個問題需要你回答`:state.runtime_state==='idle'&&queued?`${queued} 則訊息等待提交`:labels[state.runtime_state]||state.runtime_state);
    const uncertain=[...requests.values()].filter(x=>x.state==='uncertain').length+(state.messages||[]).filter(x=>x.state==='uncertain').length;
    const delivering=[...requests.values()].filter(x=>['answered','sending','sent'].includes(x.state)).length;
    const notice=byId('chatAttention');notice.hidden=!(pending||uncertain||delivering);
    byId('chatAttentionText').textContent=[pending?`${pending} 個問題待回答`:'',delivering?`${delivering} 個回答等待 Codex 確認`:'',uncertain?`${uncertain} 筆傳送結果待確認`:''].filter(Boolean).join(' · ');
    byId('chatAttentionJump').textContent=pending?'查看問題':delivering?'查看回答狀態':'查看待確認項目';
    byId('chatStop').hidden=!running;byId('chatStop').disabled=false;
    const mode=state.native_mode||(state.turn_plan_only?'plan':'direct');
    byId('conversationState').textContent=`Codex ${mode}${state.goal?' · Goal '+state.goal.status+' · '+state.goal.tokensUsed+' tokens · '+state.goal.objective:''}${state.error?' · '+state.error:''}`;
    const applied=state.applied_settings||{model:task.codex_model,effort:task.codex_effort,mode},job=settingsJobs.get(task.id),chosen=job&&job.status!=='saved'?job.settings:state.pending_settings||applied;
    const signature=JSON.stringify([chosen,codexCatalog]);
    if(signature!==settingsSignature&&!byId('chatControls').contains(document.activeElement)){
      settingsSignature=signature;byId('chatMode').value=chosen.mode||mode;
      const model=byId('chatModel');model.replaceChildren(new Option(applied.model||'目前模型',applied.model||''));
      for(const entry of codexCatalog||[])if(entry.id!==applied.model)model.add(new Option(entry.name,entry.id));
      if(chosen.model&&![...model.options].some(x=>x.value===chosen.model))model.add(new Option(chosen.model,chosen.model));model.value=chosen.model||applied.model||'';
      renderEfforts(chosen.effort);
    }
    const actual=applied.source==='codex'?`Codex 已確認：${applied.model} · ${applied.effort||'預設推理'}`:`模型尚未取得確認：${applied.model||'CLI 預設'}`;
    const waiting=state.pending_settings,requested=waiting?`${waiting.model||'目前模型'} · ${waiting.effort||'預設推理'}`:'';
    const switchStatus=state.settings_status==='failed'?`切換未確認／流程未完成，待執行訊息已保留：${state.settings_error||'請重試'}`:state.settings_status==='interrupting'?'正在停止目前回合，之後以新模型接續':state.settings_status==='applying'?'正在等待 Codex 確認設定':waiting?`等待套用：${requested}（${waiting.apply_when==='immediate'?'立即停止並接續':'下一回合套用'}）`:'';
    byId('chatSettingsState').textContent=[actual,job?.status==='failed'?'設定尚未保存，送出前請重試：'+job.error:job?.status==='saving'?'正在更新設定…':switchStatus].filter(Boolean).join(' · ');
  }
  function renderEfforts(current){
    const model=(codexCatalog||[]).find(x=>x.id===byId('chatModel').value),select=byId('chatEffort');select.replaceChildren(new Option('預設推理',''));
    for(const value of model?.efforts||['low','medium','high','xhigh'])select.add(new Option(value,value));
    if(current&&![...select.options].some(x=>x.value===current))select.add(new Option(current,current));select.value=current||'';
  }
  function queueSettings(id,settings){
    const previous=settingsJobs.get(id),job={settings,status:'saving',error:null,promise:null};
    settingsJobs.set(id,job);
    job.promise=(previous?.promise||Promise.resolve()).then(async()=>{
      try{
        const result=await api('/tasks/'+id+'/conversation/settings','PUT',settings);job.status='saved';
        if(sendNotices.get(id)==='訊息尚未送出。請先重試保存設定，原文已保留。')sendNotices.set(id,'設定已保存，請送出訊息。');
        if(task?.id===id&&settingsJobs.get(id)===job&&(result.cursor==null||result.cursor>=Math.max(cursor,stateCursor))){Object.assign(state,result);stateCursor=Math.max(stateCursor,result.cursor||0)}
      }catch(error){job.status='failed';job.error=error.message||String(error)}
      if(task?.id===id&&settingsJobs.get(id)===job){settingsSignature='';renderState()}
    });
    if(task?.id===id)renderState();return job.promise;
  }
  function createRequest(request){
    const params=request.params,card=el('form','chat-request'),error=el('p','request-error');card.dataset.requestId=request.id;
    card.append(el('h3','',request.method==='item/tool/requestUserInput'?'Codex 想確認':'需要你的確認'));
    const fields=new Map();
    if(request.method==='item/tool/requestUserInput'){
      for(const question of params.questions){
        const group=el('fieldset'),legend=el('legend','',question.question);group.append(legend);const radios=[];
        for(const [index,option] of (question.options||[]).entries()){
          const label=el('label','request-option'),radio=el('input');radio.type='radio';radio.name=request.id+':'+question.id;radio.value=option.label;
          const text=el('span','',option.label);text.append(el('small','',option.description||''));label.append(radio,text);group.append(label);radios.push(radio);
        }
        const custom=el(question.isSecret?'input':'textarea');if(question.isSecret)custom.type='password';custom.placeholder=radios.length?'或輸入自己的回答…':'輸入回答…';custom.setAttribute('aria-label',question.question);custom.maxLength=20000;group.append(custom);fields.set(question.id,{radios,custom});card.append(group);
      }
    }else{
      card.append(el('p','',params.reason||params.message||'Codex 需要你確認後繼續。'));
      if(params.command)card.append(codeBlock(params.command,'命令'));
      if(params.networkApprovalContext)card.append(el('p','',params.networkApprovalContext.protocol+' · '+params.networkApprovalContext.host));
      if(params.permissions)card.append(el('pre','',JSON.stringify(params.permissions,null,2)));
      if(request.method==='mcpServer/elicitation/request'){
        if(params.mode==='url'){const href=safeLink(params.url);if(href){const link=el('a','','開啟驗證頁面 ↗');link.href=href;link.target='_blank';link.rel='noopener noreferrer';card.append(link)}}
        else for(const [key,spec] of Object.entries(params.requestedSchema?.properties||{})){
          const label=el('label','',spec.title||key),choices=spec.enum||spec.oneOf?.map(x=>x.const)||spec.items?.enum||spec.items?.anyOf?.map(x=>x.const);
          let input;
          if(choices){input=el('select');if(spec.type==='array')input.multiple=true;else input.add(new Option('請選擇',''));for(const choice of choices)input.add(new Option(spec.oneOf?.find(x=>x.const===choice)?.title||choice,choice))}
          else{input=el('input');input.type=spec.type==='boolean'?'checkbox':['number','integer'].includes(spec.type)?'number':'text';if(spec.type==='integer')input.step='1';else if(spec.type==='number')input.step='any';if(spec.minimum!=null)input.min=spec.minimum;if(spec.maximum!=null)input.max=spec.maximum;if(spec.minLength!=null)input.minLength=spec.minLength;if(spec.maxLength!=null)input.maxLength=spec.maxLength}
          input.setAttribute('aria-label',spec.title||key);if((params.requestedSchema.required||[]).includes(key)&&spec.type!=='boolean')input.required=true;
          if(spec.default!=null){if(spec.type==='boolean')input.checked=spec.default;else if(input.multiple)for(const option of input.options)option.selected=spec.default.includes(option.value);else input.value=spec.default}
          label.append(input);card.append(label);fields.set(key,{input,spec});
        }
      }
    }
    const actions=el('div','request-actions');card.append(actions,error);
    const submit=async result=>{
      error.textContent='';const id=task?.id;if(!id)return;for(const button of actions.querySelectorAll('button'))button.disabled=true;
      try{const value=await api('/tasks/'+id+'/conversation/requests/'+request.id+'/answer','POST',{result});if(task?.id===id){if(requests.get(request.id)?.state==='pending'){answerFloor=Math.max(answerFloor,value.cursor||cursor);requests.set(request.id,{...request,state:value.state,_cursor:value.cursor||cursor})}renderRequests();renderState()}}
      catch(failure){error.textContent=failure.message||String(failure);for(const button of actions.querySelectorAll('button'))button.disabled=false}
    };
    const button=(text,decision,primary=false)=>{const node=el('button',primary?'primary':'secondary',text);node.type='button';node.onclick=()=>submit(decision);actions.append(node)};
    if(request.method==='item/tool/requestUserInput'){
      const send=el('button','primary','提交回答');send.type='submit';actions.append(send);
      card.onsubmit=event=>{event.preventDefault();const answers={};for(const [id,{radios,custom}] of fields){const value=custom.value.trim()||radios.find(x=>x.checked)?.value;if(!value){error.textContent='請回答所有問題';return}answers[id]={answers:[value]}}submit({answers})};
    }else if(request.method==='mcpServer/elicitation/request'){
      const send=el('button','primary',params.mode==='url'?'已完成驗證':'確認');send.type='submit';actions.append(send);
      card.onsubmit=event=>{event.preventDefault();const content={};for(const [key,{input,spec}] of fields){if(!input.value&&input.type!=='checkbox'&&!input.multiple)continue;content[key]=input.multiple?[...input.selectedOptions].map(x=>x.value):spec.type==='boolean'?input.checked:['integer','number'].includes(spec.type)?Number(input.value):input.value}submit({action:'accept',content:params.mode==='url'?null:content})};button('拒絕',{action:'decline',content:null});button('取消',{action:'cancel',content:null});
    }else{
      const available=params.availableDecisions||['accept','acceptForSession','decline','cancel'];
      for(const [choice,label] of [['accept','允許這次'],['acceptForSession','本次對話允許'],['decline','拒絕'],['cancel','取消回合']])if(available.includes(choice)&&(request.method!=='item/permissions/requestApproval'||['accept','decline'].includes(choice)))button(label,{decision:choice},choice==='accept');
    }
    return card;
  }
  function renderRequests(){
    const host=byId('chatRequests'),active=new Set();
    const labels={answered:'回答已保存，等待送出',sending:'正在送出回答',sent:'回答已送出，等待 Codex 確認',resolved:'Codex 已結束此提問',expired:'提問已失效，不能再提交',uncertain:'回答傳送結果待確認，未自動重送'};
    for(const request of requests.values()){
      active.add(request.id);
      const existing=[...host.children].find(x=>x.dataset.requestId===request.id);
      if(existing?.dataset.state===request.state)continue; // Preserve drafts and expanded history.
      let node;
      if(request.state==='pending')node=createRequest(request);
      else{
        const ended=['resolved','expired'].includes(request.state);
        node=el(ended?'details':'article','chat-request request-status');
        node.append(el(ended?'summary':'strong','',labels[request.state]||request.state));
        for(const question of request.params.questions||[])node.append(el('p','',question.question));
        if(!(request.params.questions||[]).length)node.append(el('p','',request.params.reason||request.params.message||'Codex 確認要求'));
        if(request.state==='uncertain')node.append(el('p','', '請核對後續對話；此要求不會自動重送。需要繼續時，可在對話中請 Codex 重新確認。'));
        if(request.state==='expired')node.append(el('p','', '原回合或連線已結束；若仍需決策，請 Codex 重新提問。'));
      }
      node.dataset.requestId=request.id;node.dataset.state=request.state;node.tabIndex=-1;
      if(existing)existing.replaceWith(node);else host.append(node);
    }
    for(const node of [...host.children])if(!active.has(node.dataset.requestId))node.remove();
  }
  function apply(payload,eventId){
    if(eventId&&Number(eventId)<=cursor)return;if(eventId)cursor=Number(eventId);
    if(payload.type==='state'&&payload.cursor!=null&&payload.cursor<Math.max(cursor,stateCursor))return;
    if(payload.type==='item'){
      const previous=items.get(payload.item.id);items.set(payload.item.id,{...previous,item:payload.item,turn_id:payload.turn_id,created_at:previous?.created_at||Date.now()/1000});
    }else if(payload.type==='delta'){
      const row=items.get(payload.item_id)||{item:{id:payload.item_id,type:payload.item_type,status:'inProgress'},turn_id:payload.turn_id,created_at:Date.now()/1000};
      if(!row.item._complete){row.item[payload.field]=(row.item[payload.field]||'')+payload.delta;items.set(payload.item_id,row)}
    }else if(payload.type==='skill_usage'){
      for(const [key,value] of skillUsage)if(value.item_id===payload.item_id)skillUsage.delete(key);for(const skill of payload.skills||[])skillUsage.set(skill.item_id+':'+skill.path,skill);
    }else if(payload.type==='message'){
      if(!eventId||Number(eventId)>=stateCursor){const list=state.messages||[],index=list.findIndex(x=>x.id===payload.message.id);if(index<0)list.push(payload.message);else list[index]=payload.message;state.messages=list}
    }else if(payload.type==='request'){if(!eventId||Number(eventId)>=(requests.get(payload.request.id)?._cursor||0))requests.set(payload.request.id,payload.request);}
    else if(payload.type==='state'||payload.type==='settings'){Object.assign(state,payload);if(payload.type==='state')stateCursor=Math.max(stateCursor,payload.cursor||0);if(payload.type==='settings'&&payload.error)msg(payload.error)}
    else if(payload.type==='progress'){
      const params=payload.params;if(payload.method==='turn/plan/updated'){state.plan=params.plan;}
      else if(params.itemId&&items.has(params.itemId)){const row=items.get(params.itemId);row.item.aggregatedOutput=(row.item.aggregatedOutput||'')+'\n'+(params.message||'');}
    }
    requestRender();
  }
  function connect(id){
    if(source)source.close();streamTask=id;
    source=new EventSource('/ai/api/tasks/'+id+'/conversation/stream?after='+cursor);
    const current=source;
    const contact=()=>{lastContact=Date.now();byId('chatConnection').textContent='即時連線 · '+new Date(lastContact).toLocaleTimeString()+' 更新'};
    byId('chatConnection').textContent='正在連線，等待同步…';
    current.onopen=()=>{if(source===current)byId('chatConnection').textContent='已連線，正在同步…'};
    if(connectionTimer)clearInterval(connectionTimer);
    connectionTimer=setInterval(()=>{if(source===current&&lastContact&&Date.now()-lastContact>45000)byId('chatConnection').textContent='超過 45 秒未收到更新，資訊可能過期'},5000);
    current.addEventListener('heartbeat',()=>{if(source===current)contact()});
    current.onerror=()=>{if(source===current)byId('chatConnection').textContent='重新連線中，顯示上次狀態…'};
    current.addEventListener('snapshot',event=>{if(task?.id!==id||source!==current)return;const snapshot=JSON.parse(event.data);contact();if(snapshot.cursor<Math.max(cursor,stateCursor,answerFloor))return;cursor=snapshot.cursor;stateCursor=cursor;items=new Map((snapshot.items||[]).map(x=>[x.item_id,x]));requests=new Map((snapshot.requests||[]).map(x=>[x.id,x]));Object.assign(state,snapshot);loadSkills(snapshot.skills);requestRender()});
    current.addEventListener('update',event=>{if(task?.id===id&&source===current){contact();apply(JSON.parse(event.data),event.lastEventId)}});
    current.addEventListener('auth-expired',()=>{if(source===current){current.close();clearInterval(connectionTimer);byId('chatConnection').textContent='登入已過期，請重新登入'}});
  }
  function open(nextTask,nextState,reset){
    if(byId('detailView').hidden)return;
    const changed=task?.id!==nextTask.id;
    if(changed){close();task=nextTask;state=nextState;loadSkills(nextState.skills);byId('chatApplyWhen').value=nextState.model_switch_default||'next_turn';byId('comment').value=drafts.get(nextTask.id)||'';byId('conversationMessages').replaceChildren();byId('chatRequests').replaceChildren();nodes.clear();items=new Map((nextState.items||[]).map(x=>[x.item_id,x]));requests=new Map((nextState.requests||[]).map(x=>[x.id,x]));cursor=nextState.cursor||0;stateCursor=cursor;byId('conversationMessages').dataset.followLatest='true'}
    else{
      task=nextTask;
      // A polling response can precede newer SSE events; don't overwrite newer projections.
      if((nextState.cursor||0)>=Math.max(cursor,stateCursor,answerFloor)){items=new Map((nextState.items||[]).map(x=>[x.item_id,x]));requests=new Map((nextState.requests||[]).map(x=>[x.id,x]));cursor=nextState.cursor||cursor;stateCursor=cursor;state=nextState;loadSkills(nextState.skills)}
    }
    document.body.classList.remove('legacy-task');
    byId('comment').placeholder='詢問 Codex，或描述接下來的工作…';
    document.body.classList.add('chat-active');byId('chatBack').textContent=detailReturnView==='history'?'← 歷史':'← 任務';byId('chatWorkspace').textContent=workspaceName(nextTask.cwd)||'VPS';
    if(changed||streamTask!==nextTask.id)connect(nextTask.id);
    render();resizeComposer();
  }
  function openLegacy(nextTask,events){
    if(byId('detailView').hidden)return;
    const changed=task?.id!==nextTask.id;
    if(changed){close();byId('comment').value=drafts.get(nextTask.id)||'';byId('conversationMessages').replaceChildren();byId('chatRequests').replaceChildren()}
    task=nextTask;renderComposer();renderSkills();
    document.body.classList.add('chat-active','legacy-task');
    byId('chatWorkspace').textContent=workspaceName(task.cwd)||task.machine;
    byId('chatBack').textContent=detailReturnView==='history'?'← 歷史':'← 任務';
    byId('chatStatus').textContent=statusLabels[task.status]||task.status;
    byId('chatConnection').textContent='任務紀錄';
    byId('conversationState').textContent=task.machine+' · '+task.provider;
    byId('comment').placeholder='補充這項任務的要求…';
    byId('chatStop').hidden=true;
    const box=byId('conversationMessages'),follow=changed||nearBottom(),scroll=box.scrollTop;
    const signature=JSON.stringify([task.prompt,task.output,task.error,events]);
    if(box.dataset.legacySignature!==signature||changed){
      box.replaceChildren(messageNode({role:'user',text:task.prompt}));
      for(const event of events){
        if(event.kind==='comment')box.append(messageNode({role:'user',text:event.message}));
        else if(event.kind.startsWith('acp_')){const detail=el('details',''),summary=el('summary','','Antigravity 工具／設定／進度');detail.append(summary,el('pre','',event.message));box.append(detail)}
        else if(['start','progress','finished','error','canceled','resume','approved'].includes(event.kind))box.append(renderEvent(event));
      }
      if(task.output)box.append(messageNode({role:'assistant',text:task.output}));
      if(task.error)box.append(el('p','request-error',task.error));
      box.dataset.legacySignature=signature;
    }
    box.scrollTop=follow?box.scrollHeight:scroll;
    byId('latestConversation').hidden=nearBottom();resizeComposer();
  }
  function resizeComposer(){const input=byId('comment');if(!document.body.classList.contains('chat-active'))return;input.style.height='auto';input.style.height=Math.min(180,Math.max(52,input.scrollHeight))+'px'}
  function info(open){document.body.classList.toggle('info-open',open);byId('chatInfoToggle').setAttribute('aria-expanded',String(open));if(open)byId('taskInfoPanel').scrollTop=0;if(!open)byId('chatInfoToggle').focus()}
  document.addEventListener('DOMContentLoaded',()=>{
    new ResizeObserver(()=>byId('conversationPanel').style.setProperty('--chat-request-offset',(byId('chatRequests').offsetHeight+12)+'px')).observe(byId('chatRequests'));
    byId('chatAttentionJump').onclick=()=>{
      const node=byId('chatRequests').querySelector('[data-state="pending"], [data-state="uncertain"], [data-state="answered"], [data-state="sending"], [data-state="sent"]');
      if(node){node.scrollIntoView({block:'nearest'});node.focus()}else latest();
    };
    byId('chatBack').onclick=()=>setView(detailReturnView);
    byId('chatInfoToggle').onclick=()=>info(!document.body.classList.contains('info-open'));byId('chatInfoClose').onclick=()=>info(false);
    byId('chatRailToggle').onclick=()=>{if(matchMedia('(max-width:650px)').matches){document.body.classList.toggle('menu-open');byId('mobileMenu').setAttribute('aria-expanded',String(document.body.classList.contains('menu-open')))}else{document.body.classList.toggle('rail-collapsed');byId('chatRailToggle').setAttribute('aria-expanded',String(!document.body.classList.contains('rail-collapsed')))}};
    byId('chatStop').onclick=async()=>{if(!task)return;const id=task.id;byId('chatStop').disabled=true;try{await api('/tasks/'+id+'/conversation/interrupt','POST',{});if(task?.id===id){state.runtime_state='interrupt_requested';renderState()}}catch(error){msg(error);byId('chatStop').disabled=false}};
    const changeSettings=()=>{if(!task?.interactive||task.id!==selected)return;return queueSettings(task.id,{model:byId('chatModel').value||null,effort:byId('chatEffort').value||null,mode:byId('chatMode').value,apply_when:byId('chatApplyWhen').value})};
    byId('chatMode').onchange=changeSettings;byId('chatModel').onchange=()=>{renderEfforts('');changeSettings()};byId('chatEffort').onchange=changeSettings;
    byId('chatApplyWhen').onchange=()=>{if(state?.pending_settings||settingsJobs.get(task?.id)?.status==='saving')changeSettings()};
    byId('chatRetrySettings').onclick=()=>{const job=settingsJobs.get(task?.id),retry=job?.status==='failed'?job.settings:state?.pending_settings;if(retry){const {model,effort,mode,apply_when}=retry;queueSettings(task.id,{model,effort,mode,apply_when:apply_when||byId('chatApplyWhen').value})}};
    byId('comment').addEventListener('input',()=>{if(task)drafts.set(task.id,byId('comment').value);resizeComposer()});
    byId('comment').addEventListener('keydown',event=>{if(!task||event.isComposing||event.keyCode===229||event.defaultPrevented||!byId('commentCommands').hidden)return;if(event.key==='Enter'&&!event.shiftKey){event.preventDefault();if(!byId('chatSend').disabled)byId('commentForm').requestSubmit()}});
    byId('conversationMessages').addEventListener('scroll',()=>{byId('latestConversation').hidden=nearBottom()});
    document.addEventListener('keydown',event=>{if(event.key==='Escape'&&!event.defaultPrevented&&document.body.classList.contains('info-open'))info(false)});
    const form=byId('commentForm'),handler=form.onsubmit;
    form.onsubmit=async event=>{
      event.preventDefault();const id=task?.id,text=byId('comment').value;
      if(!id||selected!==id||byId('detailView').hidden||sendingTasks.has(id)||!text.trim())return;
      const submission={id,text,interactive:!!task.interactive};drafts.set(id,text);sendingTasks.add(id);
      sendNotices.set(id,'正在確認設定並準備送出…');byId('error').textContent='';renderComposer();
      try{
        let job;
        do{job=settingsJobs.get(id);if(job)await job.promise}while(job!==settingsJobs.get(id));
        if(job?.status==='failed'){sendNotices.set(id,'訊息尚未送出。請先重試保存設定，原文已保留。');return}
        if(selected!==id||task?.id!==id||byId('detailView').hidden){sendNotices.set(id,'切換頁面前尚未送出，原文已保留。');return}
        sendNotices.set(id,'正在送到 Manager…');renderComposer();await handler(event,submission);
      }finally{if(sendNotices.get(id)==='正在送到 Manager…')sendNotices.set(id,'尚未送出，原文已保留。');sendingTasks.delete(id);if(task?.id===id)renderState()}
    };
  });
  return {open,openLegacy,close,view,latest,resizeComposer,markdown,apply,submitted,submissionFailed,loading};
})();
