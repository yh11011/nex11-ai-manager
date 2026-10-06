/* Passive journal viewer. All untrusted data is rendered as text, never commands/HTML. */
window.ExternalRecords = (() => {
  const el = id => document.getElementById(id);
  const states = {unknown:'尚無狀態',running:'執行中',waiting_input:'等待下一輪',blocked:'受阻',completed:'工作完成',failed:'失敗',interrupted:'已中斷'};
  const roles = {user:'完整提示詞',assistant:'助手回覆',event:'事件',status:'狀態事件'};
  let rows = [], offset = null, selected = null, cursor = 0, generation = 0, listGeneration = 0;
  let messages = new Map();
  const text = (tag, value, cls='') => { const node=document.createElement(tag);node.textContent=value;node.className=cls;return node; };
  const time = value => value ? new Date(typeof value==='number'?value*1000:value).toLocaleString() : '尚未回報';
  function renderList() {
    const query = el('externalSearch').value.trim().toLowerCase();
    const list = el('externalList');list.replaceChildren();
    for(const row of rows.filter(row=>[row.metadata.title,row.metadata.cwd,row.metadata.session,row.metadata.conversation_id].join(' ').toLowerCase().includes(query))) {
      const button = text('button','','task external-record');button.type='button';
      button.append(text('strong',row.metadata.title,'task-title'),text('span',`外部紀錄 · ${states[row.state]||row.state}`,'task-sub'),text('span',row.metadata.cwd,'muted'));
      button.onclick=()=>show(row.id).catch(msg);list.append(button);
    }
    if(!list.children.length)list.append(text('p',query?'目前已載入的紀錄沒有符合結果。':'尚無已補傳的外部紀錄。本機離線紀錄不會自動出現在這裡。','muted'));
    el('externalListMore').hidden=offset===null;
  }
  async function load(more=false) {
    const version=++listGeneration;
    const result=await api('/external-records?offset='+(more?(offset||0):0));
    if(version!==listGeneration)return;
    rows=more?[...rows,...result.records.filter(x=>!rows.some(y=>y.id===x.id))]:result.records;
    offset=result.next_offset;renderList();
  }
  function renderMetadata(record) {
    const meta=record.metadata;el('externalTitle').textContent=meta.title;
    el('externalState').textContent=`${states[record.state]||record.state} · 來源觀察：${time(record.observed_at)} · 收到更新：${time(record.updated_at)}`;
    const fields={ '工作目錄':meta.cwd,'工具':meta.tool,'對話 ID':meta.conversation_id,'tmux session':meta.session,'window':meta.window,'pane':meta.pane,'啟動命令':meta.launch_command,'attach 命令':record.attach_command };
    const target=el('externalMetadata');target.replaceChildren();
    for(const [label,value] of Object.entries(fields))target.append(text('dt',label),text('dd',value));
    el('externalCopyAttach').disabled=false;
    el('externalCopyAttach').onclick=()=>navigator.clipboard.writeText(record.attach_command).then(()=>msg('已複製 attach 命令')).catch(msg);
  }
  async function show(id) {
    selected=id;const version=++generation;cursor=0;messages=new Map();
    el('externalCopyAttach').disabled=true;
    el('externalDetail').hidden=false;el('externalEntries').replaceChildren();el('externalEntriesMore').hidden=true;
    el('externalTitle').textContent='載入中…';el('externalMetadata').replaceChildren();el('externalState').textContent='';
    const record=await api('/external-records/'+id);if(version!==generation)return;
    renderMetadata(record);await moreEntries(version);
    if(version===generation)el('externalDetail').scrollIntoView({block:'start'});
  }
  async function moreEntries(version=generation) {
    if(!selected)return;
    const id=selected, after=cursor;
    const result=await api(`/external-records/${id}/entries?after=${after}`);
    if(version!==generation||id!==selected||after!==cursor)return;
    for(const entry of result.entries) {
      let message=messages.get(entry.message_id);
      if(!message) {
        const article=text('article','','external-message');
        const title=text('h3',`${roles[entry.kind]} · ${time(entry.at)}`);
        const body=text('pre','');const pending=text('span','','muted');
        article.append(title,body,pending);el('externalEntries').append(article);
        message={body,pending};messages.set(entry.message_id,message);
      }
      message.body.append(document.createTextNode(entry.text));
      message.pending.textContent=entry.final?'':'（此訊息尚有後續段落；請載入更多或等待補傳）';
    }
    cursor=result.next_after;el('externalEntriesMore').hidden=!result.has_more;
    el('externalEmpty').hidden=messages.size>0;
  }
  function bind() {
    el('externalSearch').oninput=renderList;
    el('externalRefresh').onclick=async()=>{try{await load();if(selected)await show(selected)}catch(error){msg(error)}};
    el('externalListMore').onclick=()=>load(true).catch(msg);
    el('externalEntriesMore').onclick=()=>moreEntries().catch(msg);
    el('externalClose').onclick=()=>{generation++;selected=null;el('externalDetail').hidden=true;};
  }
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',bind);else bind();
  return {load};
})();
