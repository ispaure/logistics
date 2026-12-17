'use strict';
(() => {
  const el = id => document.getElementById(id);
  const make = (tag, text, className) => {
    const node = document.createElement(tag);
    if (text !== undefined) node.textContent = text;
    if (className) node.className = className;
    return node;
  };
  let model = {}, pending = null, buildCommand = null, origin = null;
  let initialDraft = '', lastDirty = false;
  const modal = el('editor');
  const bridge = 'https://logistics.invalid/bases/BRIDGE_TOKEN/';
  const notify = event => {
    if (HOST_MOBILE) location.href = bridge + event;
    else console.info(bridge + event);
  };
  function send(action, args = {}) {
    if (pending) return;
    pending = {action, args};
    el('apply').disabled = true;
    el('cancel').disabled = true;
    notify('command');
  }
  function button(text, click, label) {
    const b = make('button', text);
    b.type = 'button';
    b.onclick = click;
    if (label) b.setAttribute('aria-label', label);
    return b;
  }
  function select(options, value, label) {
    const node = make('select');
    node.setAttribute('aria-label', label);
    for (const [id, text] of options) {
      const option = make('option', text);
      option.value = id;
      node.append(option);
    }
    node.value = value;
    return node;
  }
  function field(label, node) {
    const line = make('label', label);
    line.append(node);
    el('fields').append(line);
    return node;
  }
  function input(value, multiline = false) {
    const node = make(multiline ? 'textarea' : 'input');
    node.value = value;
    if (multiline) node.className = 'code';
    return node;
  }
  function dialog(title, build, {focusHeading = false} = {}) {
    el('menu').open = false;
    origin = document.activeElement;
    el('fields').replaceChildren();
    const heading = el('title');
    heading.textContent = title;
    heading.autofocus = focusHeading;
    el('error').textContent = '';
    buildCommand = build();
    el('apply').hidden = !buildCommand;
    el('apply').disabled = false;
    el('cancel').disabled = false;
    el('cancel').textContent = buildCommand ? 'Cancel' : 'Close';
    modal.showModal();
    initialDraft = JSON.stringify(draft());
    lastDirty = false;
  }
  function closeDialog() {
    if (modal.open) modal.close();
    buildCommand = null;
    lastDirty = false;
    if (origin && origin.isConnected) origin.focus();
  }
  function cancel() {
    if (pending) return;
    closeDialog();
    notify('clean');
  }
  modal.oncancel = event => { event.preventDefault(); cancel(); };
  el('cancel').onclick = cancel;
  function draft() {
    if (!buildCommand) return null;
    return buildCommand();
  }
  function dirty() {
    return !!buildCommand && JSON.stringify(draft()) !== initialDraft;
  }
  function draftChanged() {
    if (!modal.open) return;
    const changed = dirty();
    if (changed !== lastDirty) {
      lastDirty = changed;
      notify(changed ? 'draft' : 'clean');
    }
  }
  for (const event of ['input','change','click']) modal.addEventListener(event, draftChanged);
  function save() {
    const command = draft();
    if (command) send(command.action, command.args);
  }
  el('apply').onclick = save;
  document.addEventListener('keydown', event => {
    if (editorKey('save', event) && modal.open) {
      event.preventDefault(); save();
    }
  });
  el('results').addEventListener('keydown', event => {
    if (event.ctrlKey || event.metaKey || event.altKey) return;
    const cell = event.target.closest('td,th');
    if (!cell) return;
    const lines = [...cell.closest('table').rows].filter(line => !line.querySelector('.group'));
    const row = lines.indexOf(cell.parentElement);
    let i = row, j = cell.cellIndex;
    if (editorKey('previous-row', event)) i--;
    else if (editorKey('next-row', event)) i++;
    else if (editorKey('previous-column', event)) j--;
    else if (editorKey('next-column', event)) j++;
    else if (editorKey('first-column', event)) j = 0;
    else if (editorKey('last-column', event)) j = lines[row].cells.length - 1;
    else return;
    const target = lines[i]?.cells[j];
    if (!target) return;
    event.preventDefault();
    (target.querySelector('button:not(:disabled)') || target).focus();
  });
  function editSource() {
    dialog('Base YAML', () => {
      const node = field('Configuration', input(model.source, true));
      node.rows = 15; node.readOnly = !model.writable;
      return model.writable ? () => ({action:'source', args:{source:node.value}}) : null;
    });
  }
  function filters() {
    dialog('Filters', () => {
      const scope = field('Add a condition to', select([['view','This view'],['global','All views']], 'view', 'Condition scope'));
      const property = field('Property',select([['','Choose a property'],...(model.available || []).map(k=>[k,k])], '', 'Filter property'));
      const operator = field('Condition',select([['==','equals'],['!=','does not equal'],['contains','contains'],
        ['startsWith','starts with'],['>','is greater than'],['<','is less than'],['empty','is empty'],['filled','has a value']], '==', 'Operator'));
      const value = field('Value',input(''));
      const mode = field('Compare as',select([['text','Text'],['typed','Number or checkbox']], 'text', 'Comparison type'));
      const advanced = make('details');
      advanced.append(make('summary','Edit filter expressions'));
      el('fields').append(advanced);
      const global = field('All views', input(model.globalFilter || '', true));
      const local = field('This view', input(model.viewFilter || '', true));
      advanced.append(global.parentElement,local.parentElement);
      const example = 'file.ext == "md"';
      global.placeholder = example; local.placeholder = 'status == "Open"';
      return () => {
        const args = {};
        if (global.value !== model.globalFilter) args.global = global.value;
        if (local.value !== model.viewFilter) args.view = local.value;
        if (property.value) args.condition = {scope:scope.value,property:property.value,
          operator:operator.value,value:value.value,numeric:mode.value==='typed'};
        return {action:'filters', args};
      };
    });
  }
  function ranked(action) {
    const sorting = action === 'sort';
    dialog(sorting ? 'Sort rows' : 'Visible columns', () => {
      const chosen = sorting ? model.sort.map(item => ({...item})) :
        model.columns.map(col => ({property:col.key}));
      const list = make('div'), extras = make('div', undefined, 'criterion');
      el('fields').append(list, extras);
      function drawList() {
        list.replaceChildren();
        chosen.forEach((spec, i) => {
          const row = make('div', undefined, 'criterion');
          row.append(make('span', spec.property, 'name'));
          if (sorting) {
            const dir = select([['ASC','Ascending'],['DESC','Descending']], spec.direction, 'Sort direction for '+spec.property);
            dir.onchange = () => { spec.direction = dir.value; };
            row.append(dir);
          }
          for (const [delta, text] of [[-1,'↑'],[1,'↓']]) {
            const command = button(text, () => {
              chosen.splice(i+delta,0,chosen.splice(i,1)[0]); drawList();
              list.children[i+delta]?.querySelector('button:not(:disabled)')?.focus();
            }, 'Move '+spec.property+(delta<0 ? ' up' : ' down'));
            command.disabled = i+delta < 0 || i+delta >= chosen.length;
            row.append(command);
          }
          row.append(button(sorting?'Remove':'Hide', () => { chosen.splice(i,1); drawList(); }, 'Remove '+spec.property));
          list.append(row);
        });
        extras.replaceChildren();
        const keys = model.available.filter(k => !chosen.some(v => v.property === k));
        if (keys.length) {
          const picker = select(keys.map(k => [k,k]), keys[0], 'Property to add');
          extras.append(picker,button(sorting?'Add sort':'Show column', () => {
            chosen.push({property:picker.value,direction:'ASC'}); drawList();
          }));
        }
      }
      drawList();
      return () => ({action, args: sorting ? {sort:chosen} : {columns:chosen.map(x=>x.property)}});
    }, {focusHeading: sorting});
  }
  function rename(create) {
    dialog(create?'New view':'Rename view', () => {
      const name = field('Name', input(create ? '' : model.views[model.index]));
      return () => ({action:create?'new_view':'rename_view', args:{name:name.value}});
    });
  }
  function editProperty(value) {
    pending = null;
    dialog(value.column + ' · ' + value.name, () => {
      const type = field('Value type', select([['text','Text'],['yaml','Number, checkbox, date or list']], value.valueType, 'Value type'));
      const editor = field('Value', input(value.value, true));
      const remove = make('input'); remove.type = 'checkbox';
      field('Remove this property', remove);
      return () => ({action:'property', args:{row:value.row,column:value.column,value:editor.value,valueType:type.value,remove:remove.checked}});
    });
  }
  function cell(row, col, i) {
    const c = row.cells[i];
    if (col.key === 'file.name') {
      const node = button(c.text || row.name, () => send('open',{row:row.id}), 'Open '+row.name);
      node.className = 'open'; return node;
    }
    if (c.edit) return button(c.text || '—', () => send('inspect',{row:row.id,column:col.key}), 'Edit '+col.label+' in '+row.name);
    return make('span', c.text || '—', 'cell');
  }
  function table(data) {
    const t = make('table');
    t.setAttribute('aria-label', data.views[data.index]);
    const header = t.createTHead().insertRow();
    for (const col of data.columns) {
      const i = data.sort.findIndex(s=>s.property===col.key), dir = i<0 ? null : data.sort[i].direction;
      const title = col.label+(dir ? (dir==='ASC'?' ↑':' ↓')+(data.sort.length>1 ? i+1 : '') : '');
      const th = make('th'); th.scope='col'; th.style.minWidth=col.width+'px'; th.style.width=col.width+'px';
      if (i===0) th.setAttribute('aria-sort',dir==='ASC'?'ascending':'descending');
      const command = button(title, () => {
        const order = data.sort.map(s=>({...s}));
        if (i<0) order.unshift({property:col.key,direction:'ASC'});
        else order[i].direction=dir==='ASC'?'DESC':'ASC';
        send('sort',{sort:order});
      }, 'Sort by '+col.label);
      command.disabled=!data.writable; th.append(command); header.append(th);
    }
    const extraOpen = !data.columns.some(c=>c.key==='file.name');
    if (extraOpen) header.append(make('th','File'));
    const body=t.createTBody(); let group;
    for (const row of data.rows) {
      if (data.grouped && (group === undefined || group !== row.group)) {
        group=row.group; const section=body.insertRow().insertCell(); section.colSpan=data.columns.length+Number(extraOpen);
        section.className='group'; section.textContent=group || 'No value';
      }
      const line=body.insertRow();
      data.columns.forEach((col,i)=>{
        const target=line.insertCell(); target.tabIndex=-1; target.append(cell(row,col,i));
      });
      if (extraOpen) line.insertCell().append(button(row.name,()=>send('open',{row:row.id}),'Open '+row.name));
    }
    return t;
  }
  function collection(data) {
    const list=make('div',undefined,data.layout==='cards'?'cards':'list');
    let group;
    for (const row of data.rows) {
      if (data.grouped && (group===undefined || group!==row.group)) {
        group=row.group; list.append(make('h3',group || 'No value','group'));
      }
      const item=make('article');
      if (!data.columns.some(c=>c.key==='file.name')) item.append(button(row.name,()=>send('open',{row:row.id})));
      data.columns.forEach((col,i)=>{
        const line=make('div',undefined,'item-field');
        line.append(make('small',col.label),cell(row,col,i)); item.append(line);
      });
      list.append(item);
    }
    return list;
  }
  function draw(data) {
    const viewport=el('results'), x=viewport.scrollLeft, y=viewport.scrollTop;
    const samePage=model.page===data.page && model.index===data.index;
    pending=null; closeDialog(); model=data;
    el('status').textContent=data.error || data.notice || '';
    const views=el('views'); views.replaceChildren();
    data.views.forEach((name,i)=>{const opt=make('option',name);opt.value=i;views.append(opt);});
    views.value=data.index; views.disabled=!data.views.length;
    views.onchange=()=>send('view',{index:Number(views.value)});
    el('count').textContent=data.error?'':data.total+' '+(data.total===1?'file':'files');
    el('tools').replaceChildren();
    el('sort').hidden=!data.writable || !data.available;
    el('sort').textContent=data.sort?.length ? 'Sort ('+data.sort.length+')' : 'Sort';
    el('sort').onclick=()=>ranked('sort');
    el('filter').hidden=!data.writable || !data.views.length;
    el('filter').onclick=filters;
    const tool=(text,fn)=>el('tools').append(button(text,()=>{el('menu').open=false;fn();}));
    if (data.views.length && data.writable) {
      if (data.available) { tool('Sort rows',()=>ranked('sort')); tool('Columns',()=>ranked('columns')); }
      tool('Filters',filters); tool('New view',()=>rename(true)); tool('Rename view',()=>rename(false));
    }
    tool(data.writable?'Edit base YAML':'View base YAML',editSource);
    tool('Refresh',()=>send('refresh'));
    viewport.replaceChildren();
    if (data.rows.length) viewport.append(['list','cards'].includes(data.layout)?collection(data):table(data));
    else if (!data.error) viewport.append(make('p','No files match this view.','empty'));
    viewport.scrollTo(samePage?x:0,samePage?y:0);
    el('pager').hidden=!(data.pages>1); el('pager').style.display=data.pages>1?'flex':'none';
    el('position').textContent=(Number(data.page)+1)+' / '+data.pages;
    el('previous').disabled=data.page===0; el('next').disabled=data.page+1>=data.pages;
    el('previous').onclick=()=>send('page',{page:data.page-1}); el('next').onclick=()=>send('page',{page:data.page+1});
    return true;
  }
  function failed(message) {
    pending=null; el('apply').disabled=false;el('cancel').disabled=false;
    el(modal.open?'error':'status').textContent=message || 'Could not complete the operation.';
  }
  function setSideInsets([left, right]) {
    const style = document.documentElement.style;
    style.setProperty('--rail-left', left + 'px');
    style.setProperty('--rail-right', right + 'px');
  }
  window.Base={token:'BRIDGE_TOKEN',draw,failed,editProperty,setSideInsets,payload:()=>JSON.stringify(pending),draft:()=>JSON.stringify(draft()),dirty,save,
    released:()=>{pending=null;}};
})();
