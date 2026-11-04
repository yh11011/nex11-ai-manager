/* Workbench navigation uses task snapshots; no cross-task mutable send target. */
window.WorkbenchUI=(()=>{
  const stages=new Set(),answers=new Map();
  function node(tag,text){const n=document.createElement(tag);if(text)n.textContent=text;return n}
  function button(text,fn){const b=node('button',text);b.type='button';b.className='secondary';b.onclick=async()=>{b.disabled=true;try{await fn()}catch(e){msg(e)}finally{b.disabled=false}};return b}
  function controls(p,holder){
    const w=p.workbench;
    holder.append(button('Codex 主對話',()=>show(w.coordinator_task_id)));
    const active=p.stages?.find(s=>s.state==='running');
    if(active)holder.append(button('前往 '+(active.provider==='agy'?'Antigravity':'Codex')+' 工作對話',()=>show(active.task_id)));
    if(p.status!=='complete'&&w.state!=='terminal')holder.append(button(w.state==='active'?'停止整個工作':'恢復統籌',async()=>{
      await api('/workbenches/'+p.id+'/'+(w.state==='active'?'stop':'resume'),'POST',{});
      await showProject(p.id);
    }));
  }
  function project(p){
    const holder=$('workbenchProjectActions');holder.replaceChildren();holder.hidden=p.workflow_mode!=='codex';
    $('coordinationHeading').textContent=p.workflow_mode==='codex'?'Codex 統籌工作台':'ChatGPT 分工協調';
    if(!holder.hidden)controls(p,holder);
  }
  function task(t){
    const bar=$('workbenchTaskBar'),signature=JSON.stringify([t.id,t.workbench]);
    if(bar.dataset.signature===signature)return;bar.dataset.signature=signature;
    bar.replaceChildren();bar.hidden=!t.workbench;
    if(!t.workbench){stages.delete(t.id);return}
    const w=t.workbench;
    if(t.id!==w.coordinator_task_id)stages.add(t.id);
    bar.append(node('strong',w.state==='terminal'?'tmux 接手中':w.state==='stopped'?'工作台已停止':'Codex 統籌工作台'));
    const select=node('select');select.setAttribute('aria-label','切換工作對話');select.add(new Option('Codex 主對話',w.coordinator_task_id));
    for(const s of w.stages)select.add(new Option(`${s.provider==='agy'?'Antigravity':'Codex'} · ${s.stage} · ${s.model} / ${s.effort} · ${s.state}`,s.task_id));
    select.value=t.id;select.onchange=()=>show(select.value);bar.append(select);
    bar.append(button('工作總覽',async()=>{setView('projects');await loadProjects();await showProject(w.project_id)}));
    if(w.project_status!=='complete'&&w.state!=='terminal')bar.append(button(w.state==='active'?'停止整個工作':'恢復統籌',async()=>{
      await api('/workbenches/'+w.project_id+'/'+(w.state==='active'?'stop':'resume'),'POST',{});await show(t.id,false);
    }));
    if(t.provider==='agy'&&t.thread_agy&&w.state==='stopped')bar.append(button('以 tmux 接手同一對話',async()=>{
      const result=await api('/tasks/'+t.id+'/workbench-terminal/takeover','POST',{});await show(t.id,false);
      if(selected===t.id)bar.append(node('pre',result.attach_command));
    }));
    if(w.terminal_task_id===t.id){bar.append(node('pre',t.attach_command||''));bar.append(button('已離開終端，交回網頁',async()=>{
      await api('/tasks/'+t.id+'/workbench-terminal/return','POST',{});await show(t.id,false);
    }))}
    if(t.provider==='agy')bar.append(node('p','補充要求會在目前回合結束後送入。原生提問與權限請求會顯示在下方；送達不明時不會自動重送。'));
    for(const request of w.requests||[])renderRequest(t.id,request,bar);
    const labels={queued:'等待下一回合',sending:'傳送中，待確認',submitted:'AI 已接受',resolved:'回合已結束',uncertain:'送達待確認',canceled:'已取消'};
    for(const input of w.inputs||[])bar.append(node('small','補充要求：'+(labels[input.state]||input.state)+' '));
  }
  function renderRequest(taskId,r,holder){
    if(['resolved','expired'].includes(r.state))return;
    const box=node('section'),p=r.params;box.className='card section-card';box.dataset.requestId=r.id;
    box.append(node('strong','Antigravity '+(r.method==='session/request_permission'?'權限請求':'提問')));
    if(r.state!=='pending'){box.append(node('p',({answered:'回答已儲存，等待送出',sending:'回答正在送出',sent:'回答已送出，等待回合結束',uncertain:'回答送達不明，請核對後處理'})[r.state]||r.state));holder.append(box);return}
    const error=node('p');error.setAttribute('role','alert');
    const send=async result=>{try{await api('/tasks/'+taskId+'/workbench-requests/'+r.id+'/answer','POST',{result});answers.delete(r.id);if(selected===taskId)await show(taskId,false)}catch(e){error.textContent=String(e)}};
    if(r.method==='session/request_permission'){
      box.append(node('p',p.toolCall?.title||'確認工具操作'),node('pre',JSON.stringify(p.toolCall||{},null,2)));
      for(const option of p.options||[])box.append(button(option.name,()=>send({outcome:{outcome:'selected',optionId:option.optionId}})));
      box.append(button('取消',()=>send({outcome:{outcome:'cancelled'}})));
    }else{
      box.append(node('p',p.message||'請回答下列問題'));
      const form=node('form'),fields=new Map(),schema=p.requestedSchema||{},draft=answers.get(r.id)||{};
      for(const [key,desc] of Object.entries(schema.properties||{})){
        const choices=desc.enum?.map(value=>({value,name:String(value)}))||desc.oneOf?.filter(o=>'const' in o).map(o=>({value:o.const,name:o.title||String(o.const)}));
        const label=node('label',desc.title||key),input=node(choices?'select':'input');
        if(choices){input.add(new Option('請選擇',''));for(const option of choices)input.add(new Option(option.name,String(option.value)))}
        else input.type=desc.type==='boolean'?'checkbox':['integer','number'].includes(desc.type)?'number':'text';
        input.required=(schema.required||[]).includes(key)&&desc.type!=='boolean';
        if(input.type==='checkbox')input.checked=!!draft[key];else input.value=draft[key]??'';
        input.oninput=()=>{draft[key]=input.type==='checkbox'?input.checked:input.value;answers.set(r.id,draft)};
        label.append(input);form.append(label);fields.set(key,{input,desc,choices});
      }
      const submit=node('button','提交回答');submit.type='submit';submit.className='primary';form.append(submit);
      form.onsubmit=async e=>{e.preventDefault();const content={};for(const [key,{input,desc,choices}] of fields){if(input.value===''&&!input.required&&input.type!=='checkbox')continue;content[key]=choices?choices.find(o=>String(o.value)===input.value)?.value:input.type==='checkbox'?input.checked:['number','integer'].includes(desc.type)?Number(input.value):input.value}submit.disabled=true;try{await send({action:'accept',content})}finally{submit.disabled=false}};
      box.append(form,button('婉拒',()=>send({action:'decline'})),button('取消',()=>send({action:'cancel'})));
    }
    box.append(error);holder.append(box);
  }
  document.addEventListener('DOMContentLoaded',()=>{
    $('workbenchForm').onsubmit=async event=>{
      event.preventDefault();const b=$('workbenchCreate');b.disabled=true;$('workbenchCreateStatus').textContent='建立中…';
      try{
        const p=await api('/workbenches','POST',{title:$('workbenchTitle').value.trim(),idea:$('workbenchGoal').value.trim(),acceptance:$('workbenchAcceptance').value.trim(),cwd:$('workbenchCwd').value.trim()});
        $('workbenchCreateStatus').textContent='已建立';$('workbenchForm').reset();selectedProject=p.id;await refresh();await show(p.workbench.coordinator_task_id);
      }catch(e){$('workbenchCreateStatus').textContent=String(e)}finally{b.disabled=false}
    };
  });
  return {project,task,isStage:id=>stages.has(id)};
})();
