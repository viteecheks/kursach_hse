(() => {
  'use strict';
  const $ = (s) => document.querySelector(s);
  const $$ = (s) => [...document.querySelectorAll(s)];
  const esc = (x) => String(x ?? '').replace(/[&<>"']/g, c => ({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
  const icon = id => `<svg aria-hidden="true"><use href="#${id}"/></svg>`;
  const money = (n, decimals=0) => new Intl.NumberFormat('ru-RU',{minimumFractionDigits:decimals,maximumFractionDigits:decimals}).format(n)+' ₽';
  const day = iso => iso ? new Date(`${iso}T12:00:00`).toLocaleDateString('ru-RU') : 'Без срока';
  const csrf = () => document.cookie.split('; ').find(x=>x.startsWith('csrftoken='))?.split('=')[1] || '';
  let data = null, page = 'home', selectedSaving = null, selectedOffer = null, eventFilter = 'all', lastFocus = null;
  async function api(path, payload) {
    const response = await fetch(path, payload === undefined ? {credentials:'same-origin'} : {
      method:'POST', credentials:'same-origin', headers:{'Content-Type':'application/json','X-CSRFToken':decodeURIComponent(csrf())}, body:JSON.stringify(payload)
    });
    if (response.redirected && response.url.includes('/login/')) { location.href=response.url; throw new Error('Войдите в кабинет.'); }
    let json; try { json=await response.json(); } catch { throw new Error('Не удалось получить ответ сервера.'); }
    if (!response.ok) {
      const field = json.fields && Object.values(json.fields)[0]?.[0]?.message;
      throw new Error(field || json.error || 'Не удалось сохранить данные.');
    }
    return json;
  }
  function toast(message) { const el=$('#toast'); el.textContent=message; el.classList.add('show'); clearTimeout(toast.timer); toast.timer=setTimeout(()=>el.classList.remove('show'),4000); }
  function error(err) { toast(err.message || 'Ошибка соединения.'); }
  async function refresh() { data=await api('/app/api/state/'); render(); }
  function route(name) {
    page=['home','goals','savings','compare','inbox','settings'].includes(name)?name:'home';
    $$('.page').forEach(el=>el.classList.toggle('active',el.id==='page-'+page));
    $$('[data-page]').forEach(el=>el.classList.toggle('active',el.dataset.page===page));
    $('#crumb').textContent='Личный кабинет / '+({home:'Обзор',goals:'Мои цели',savings:'Мои сбережения',compare:'Сравнения',inbox:'События',settings:'Настройки'}[page]);
    history.replaceState(null,'','#'+page);
    if(data) render();
  }
  function card(item, editable) {
    const fixed=item.kind==='fixed';
    return `<article class="card"><div class="product-top"><div class="product-icon">${icon(fixed?'i-bank':'i-wallet')}</div><div class="product-title"><h3>${esc(item.name)}</h3><div class="meta">${esc(item.bank)} · ${fixed?'Вклад':'Накопительный счёт'}</div></div>${editable?`<div class="card-actions"><button class="edit-btn" data-edit="${item.id}" aria-label="Изменить ${esc(item.name)}">${icon('i-edit')}</button><button class="delete-btn" data-delete="${item.id}" aria-label="Удалить ${esc(item.name)}">${icon('i-trash')}</button></div>`:`<span class="chip ${fixed?'':'green'}">${fixed?'Срочный':'Гибкий'}</span>`}</div><div class="amount-row"><div><div class="amount">${money(item.amount)}</div><div class="amountlabel">Текущая сумма</div></div>${editable?`<span class="chip ${fixed?'':'green'}">${fixed?'Срочный':'Гибкий'}</span>`:''}</div><div class="card-divider"></div><div class="card-foot"><span>${item.rate}% годовых · ${fixed?'До '+day(item.maturity):'Без срока'}</span><button class="btn text small" data-open-compare="${item.id}">Сравнить ${icon('i-arrow')}</button></div></article>`;
  }
  function renderCards() {
    const empty=`<div class="card empty" style="grid-column:1/-1">${icon('i-wallet')}<h3>Сбережений пока нет</h3><p>Добавьте вклад или счёт для сравнения.</p><button class="btn primary" data-action="add">Добавить сбережение</button></div>`;
    $('#home-cards').innerHTML=data.savings.length?data.savings.slice(0,2).map(x=>card(x,false)).join(''):empty;
    $('#savings-cards').innerHTML=data.savings.length?data.savings.map(x=>card(x,true)).join(''):empty;
    const check=data.checks.length ? data.checks.map(x=>x.outcome).join(' · ') : 'После включения наблюдения результаты появятся здесь.';
    $('#monitor-state').textContent=check;
    $('#page-home .hero').style.display=data.savings.length&&data.offers.length?'':'none';
    if(data.savings.length&&data.offers.length) renderHomeComparison();
  }
  async function renderHomeComparison() {
    const saving=data.savings.find(x=>x.kind==='daily')||data.savings[0];
    const offer=data.offers[0];
    try {
      const r=await api(`/app/api/compare/${saving.id}/${offer.id}/`);
      const hero=$('#page-home .hero');
      hero.querySelector('h2').textContent=r.delta>0?'Переход может принести больше дохода':r.delta<0?'Переход снизит доход':'Доход одинаков';
      hero.querySelector('p:not(.eyebrow)').textContent=`${r.contract.name} и ${r.offer.bank} · ${r.offer.name}. Сравнение к ${day(r.horizon)}.`;
      hero.querySelector('.hero-stat .big').textContent=(r.delta>0?'+':r.delta<0?'−':'')+money(Math.abs(r.delta),2);
      hero.querySelectorAll('.hero-stat .big')[1].textContent=r.offer.days+' дней';
      hero.style.display='';
    } catch { $('#page-home .hero').style.display='none'; }
  }
  function progressColor(p) { return p<=10?'#d64550':p<=30?'#df763b':p<=55?'#d5a91c':p<=80?'#84a72f':'#1f9f71'; }
  function goalCard(g) {
    const p=Math.min(100,Math.max(0,Math.round(g.savedAmount/g.targetAmount*100)));
    const done=g.completed;
    return `<li class="goal-card"><div class="goal-ring" style="--progress:${p}%;--goal-color:${progressColor(p)}"><strong>${p}%</strong></div><div><div class="goal-title"><button class="goal-check ${done?'done':''}" ${done&&!g.canUndo?'disabled':''} data-goal-${done?'undo':'complete'}="${g.id}" aria-label="${done?'Вернуть цель в работу':'Отметить цель достигнутой'}"><span class="goal-check-box">${done?icon('i-check'):''}</span></button><h3>${esc(g.name)}</h3></div><p class="goal-description">${esc(g.description)}</p><div class="goal-meta"><span>Накоплено <strong>${money(g.savedAmount)}</strong></span><span>Цель <strong>${money(g.targetAmount)}</strong></span><span>${g.deadline?'Срок '+day(g.deadline):'Без срока'}</span></div>${done?'<span class="goal-status green">Цель достигнута</span>':''}</div><div class="card-actions"><button class="edit-btn" data-goal-edit="${g.id}" aria-label="Изменить ${esc(g.name)}">${icon('i-edit')}</button><button class="delete-btn" data-goal-delete="${g.id}" aria-label="Удалить ${esc(g.name)}">${icon('i-trash')}</button></div></li>`;
  }
  function renderGoals() {
    const current=data.goals.filter(x=>!x.completed), completed=data.goals.filter(x=>x.completed);
    $('#goal-list').innerHTML=current.length?current.map(goalCard).join(''):'<li class="card empty">Пока нет текущих целей. Добавьте первую цель.</li>';
    $('#completed-goal-list').innerHTML=completed.length?completed.map(goalCard).join(''):'<li class="card empty">Достигнутые цели появятся здесь.</li>';
    $('#completed-count').textContent=completed.length;
  }
  function renderSettings() {
    const s=data.settings;
    $('#goal').value=s.goal; $('#target').value=s.target; $('#threshold').value=s.threshold;
    $('#liquid').checked=s.liquid; $('#delivery-mode').value=s.delivery;
    for (const key of ['gain','rate','due','news']) $('#event-'+key).checked=s.types[key];
    if (!$('#monitor-toggle')) {
      $('#settings-form .form-actions').insertAdjacentHTML('beforebegin',`<div class="toggle-row"><div><strong>Следить за ставками и выгодой</strong><span>Проверки выполняет отдельный серверный процесс.</span></div><input class="switch" id="monitor-toggle" type="checkbox" aria-label="Включить мониторинг"></div><div class="toggle-row"><div><strong>Напоминать об окончании вклада</strong><span>За 1–14 дней до срока.</span></div><input class="switch" id="reminders-toggle" type="checkbox" aria-label="Включить напоминания"></div>`);
    }
    $('#monitor-toggle').checked=s.monitor; $('#reminders-toggle').checked=s.reminders;
    $('#events-preview').innerHTML=`${icon('i-info')}<div><strong>${s.delivery==='digest'?'Сводка за вчерашний день':'Каждое событие отдельно'}</strong>События хранятся в кабинете. Внешняя доставка не подключена.</div>`;
  }
  function renderEvents() {
    const s=data.settings;
    const events=data.events.filter(x=>eventFilter==='all'||(eventFilter==='unread'?!x.read:x.read));
    const unread=data.events.filter(x=>!x.read).length;
    $('#nav-count').textContent=unread; $('#nav-count').style.display=unread?'':'none';
    $('#event-summary').textContent=unread?`${unread} непрочитанных`:'Все события прочитаны';
    $('#delivery-summary').innerHTML=`${icon('i-info')}<div><strong>${s.delivery==='digest'?'Сводка за вчерашний день':'Каждое событие отдельно'}</strong>Показаны выбранные типы событий. <button class="linkbtn" data-page="settings">Изменить настройки</button></div>`;
    const markup=e=>`<article class="event"><div class="event-dot ${e.type==='rate'?'blue':e.type==='due'?'red':''}">${icon(e.type==='due'?'i-bell':e.type==='rate'?'i-chart':e.type==='news'?'i-info':'i-check')}</div><div class="event-body">${e.type==='news'?'<span class="article-tag">Статья редакции</span>':''}<h3>${esc(e.title)} ${e.read?'<span class="chip gray">Прочитано</span>':''}</h3><p>${esc(e.text)}</p><div class="event-actions">${e.articleId?`<a class="btn secondary small" data-article-read="${e.articleId}" href="/app/articles/${e.articleId}/" target="_blank" rel="noopener">Читать подробнее ${icon('i-arrow')}</a>`:`<button class="linkbtn" data-event-compare="${e.contractId}">Открыть расчёт →</button>${e.read?'':`<button class="linkbtn" data-event-read="${e.id.split('-')[1]}">Отметить прочитанным</button>`}`}</div></div><span class="event-time">${esc(e.time)}</span></article>`;
    if(s.delivery==='digest') {
      const groups=events.reduce((acc,x)=>{(acc[x.time.slice(0,10)] ||= []).push(x);return acc;},{});
      $('#events-list').innerHTML=events.length?Object.entries(groups).sort((a,b)=>b[0].localeCompare(a[0])).map(([date,items])=>`<details class="digest" open><summary>Сводка за ${esc(date)} · ${items.length} событий</summary>${items.map(markup).join('')}</details>`).join(''):'<div class="empty">Событий пока нет.</div>';
    } else $('#events-list').innerHTML=events.length?events.map(markup).join(''):'<div class="empty">Событий пока нет.</div>';
  }
  function selectOptions() {
    const selected=data.savings.some(x=>x.id===selectedSaving)?selectedSaving:data.savings[0]?.id;
    selectedSaving=selected;
    const bar=$('#page-compare .segmented');
    bar.innerHTML=data.savings.map(s=>`<button role="tab" data-compare="${s.id}" class="${s.id===selected?'active':''}" aria-selected="${s.id===selected}">${esc(s.name)}</button>`).join('');
    const offerSelect=$('#offer-select');
    offerSelect.innerHTML=data.offers.map(o=>`<option value="${o.id}">${esc(o.bank)} · ${esc(o.name)} · ${o.rate}%</option>`).join('');
    selectedOffer=data.offers.some(x=>x.id===selectedOffer)?selectedOffer:data.offers[0]?.id;
    offerSelect.value=selectedOffer||'';
  }
  async function renderCompare() {
    selectOptions();
    if (!selectedSaving || !selectedOffer) { $('#page-compare .compare-grid').innerHTML='<div class="card empty" style="grid-column:1/-1">Добавьте сбережение и подтвердите учебное предложение, чтобы получить расчёт.</div>'; return; }
    try {
      const r=await api(`/app/api/compare/${selectedSaving}/${selectedOffer}/`);
      if(page!=='compare') return;
      const original=$('#compare-content-template')?.innerHTML;
      if(!$('#compare-heading') && original) $('#page-compare .compare-grid').innerHTML=original;
      $('#compare-heading').textContent=`${r.contract.name} и ${r.offer.name}`;
      $('#compare-sub').textContent=`К ${day(r.horizon)} · ${r.offer.days} дней предложения`;
      $('#compare-delta').textContent=(r.delta>0?'+':r.delta<0?'−':'')+money(Math.abs(r.delta),2);
      $('#compare-delta').classList.toggle('negative',r.delta<0);
      $('#compare-chip').textContent=r.delta>0?'Доход выше':r.delta<0?'Доход ниже':'Доход равен';
      $('#compare-chip').className='chip '+(r.delta>0?'green':'gray');
      $('#compare-explain').textContent=r.contract.kind==='fixed'?`Потеря начисленных процентов ${money(r.lost,2)} уже учтена в результате.`:'Для счёта прошлый доход сохраняется; сравниваем доход с сегодняшнего дня.';
      const keep=r.contract.amount+r.keepIncome, switched=r.contract.amount+r.switchIncome;
      $('#keep-total').textContent=money(keep,2); $('#switch-total').textContent=money(switched,2);
      $('#keep-bar').style.width=Math.max(12,keep/Math.max(keep,switched)*100)+'%';
      $('#switch-bar').style.width=Math.max(12,switched/Math.max(keep,switched)*100)+'%';
      const details=[['Ваше сбережение',r.contract.name],['Сумма',money(r.contract.amount,2)],['Текущая ставка',r.contract.rate+'% годовых'],['Новое предложение',r.offer.bank+' · '+r.offer.name],['Ставка предложения',r.offer.rate+'% годовых'],['Дата сравнения',day(r.horizon)],['Доход без перехода',money(r.keepIncome,2)],['Доход при переходе',money(r.switchIncome,2)],['Потеря процентов',money(r.lost,2)],['Действует до',day(r.offer.until)]];
      $('#compare-details').innerHTML=details.map(([a,b])=>`<div class="detail-row"><span>${esc(a)}</span><strong>${esc(b)}</strong></div>`).join('');
    } catch(e) { $('#page-compare .compare-grid').innerHTML=`<div class="card empty" style="grid-column:1/-1"><h3>Расчёт недоступен</h3><p>${esc(e.message)}</p></div>`; }
  }
  function render() { if(!data) return; renderCards(); renderGoals(); renderEvents(); renderSettings(); if(page==='compare') renderCompare(); }
  function modal(html,title,eyebrow='') { lastFocus=document.activeElement; $('#modal-title').textContent=title; $('#modal-eyebrow').textContent=eyebrow; $('#modal-content').innerHTML=html; $('#modal-layer').classList.add('show'); $('#modal-layer').setAttribute('role','presentation'); $('#modal-close').focus(); }
  function closeModal() { $('#modal-layer').classList.remove('show'); $('#modal-content').innerHTML=''; lastFocus?.focus?.(); }
  function field(id,label,value='',type='text',extra='') { return `<div class="field"><label for="${id}">${label}</label><input id="${id}" type="${type}" value="${esc(value)}" ${extra}></div>`; }
  function savingModal(id) {
    const s=data.savings.find(x=>x.id===id);
    const today=new Date().toISOString().slice(0,10);
    const opened=new Date(Date.now()-90*86400000).toISOString().slice(0,10);
    const maturity=new Date(Date.now()+90*86400000).toISOString().slice(0,10);
    modal(`<form id="saving-form" data-id="${s?.id||''}"><input type="hidden" id="saving-token" value="${crypto.randomUUID()}"><div class="form-grid"><div class="field full"><label for="saving-kind">Тип сбережения</label><select id="saving-kind"><option value="fixed" ${!s||s.kind==='fixed'?'selected':''}>Вклад</option><option value="daily" ${s?.kind==='daily'?'selected':''}>Накопительный счёт</option></select></div>${field('saving-name','Название',s?.name||'','text','required maxlength="60"')}${field('saving-bank','Банк',s?.bank||'','text','required maxlength="60"')}${field('saving-amount','Сумма, ₽',s?.amount||100000,'number','required min="0.01" max="1000000000" step="0.01"')}${field('saving-rate','Ставка, % годовых',s?.rate||12,'number','required min="0" max="100" step="0.01"')}${field('saving-opened','Дата открытия',s?.opened||opened,'date','required')}${field('saving-maturity','Окончание вклада',s?.maturity||maturity,'date')}${field('saving-early','Ставка при досрочном закрытии, %',s?.early??0,'number','min="0" max="100" step="0.01"')}</div><p class="smallnote">Изменение условий создаёт новую запись договора. Старые события сохраняют исходные данные.</p><div class="form-actions"><button class="btn ghost" type="button" data-action="close">Отмена</button><button class="btn primary" type="submit">Сверить условия</button></div></form>`,s?'Изменить сбережение':'Добавить сбережение','Условия договора'); toggleSavingFields();
  }
  function toggleSavingFields() { const fixed=$('#saving-kind')?.value==='fixed'; if(!$('#saving-maturity'))return; $('#saving-maturity').closest('.field').hidden=!fixed; $('#saving-early').closest('.field').hidden=!fixed; $('#saving-maturity').required=fixed; }
  function reviewSaving(form) {
    const fixed=$('#saving-kind').value==='fixed';
    const rows=[['Вид',fixed?'Вклад':'Накопительный счёт'],['Название',$('#saving-name').value],['Банк',$('#saving-bank').value],['Сумма',money(Number($('#saving-amount').value),2)],['Ставка',$('#saving-rate').value+'%'],['Дата открытия',day($('#saving-opened').value)]];
    if(fixed)rows.push(['Окончание',day($('#saving-maturity').value)],['Досрочная ставка',$('#saving-early').value===''?'Не указана':$('#saving-early').value+'%']);
    form.querySelector('.form-grid').style.display='none';
    form.querySelector('.smallnote').style.display='none';
    form.querySelector('.form-actions').insertAdjacentHTML('beforebegin',`<div id="saving-review" class="card" style="padding:16px;box-shadow:none"><strong>Проверьте условия перед сохранением</strong><div class="detail-list">${rows.map(([a,b])=>`<div class="detail-row"><span>${esc(a)}</span><strong>${esc(b)}</strong></div>`).join('')}</div></div>`);
    form.dataset.reviewed='yes';
    form.querySelector('.form-actions [data-action=close]').dataset.action='review-back';
    form.querySelector('.form-actions [data-action=review-back]').textContent='Назад к полям';
    form.querySelector('button[type=submit]').textContent='Подтвердить и сохранить';
  }
  function backToSavingFields() {
    const form=$('#saving-form'); if(!form)return;
    form.querySelector('.form-grid').style.display='';
    form.querySelector('.smallnote').style.display='';
    $('#saving-review')?.remove();
    form.dataset.reviewed='';
    form.querySelector('.form-actions [data-action=review-back]').dataset.action='close';
    form.querySelector('.form-actions [data-action=close]').textContent='Отмена';
    form.querySelector('button[type=submit]').textContent='Сверить условия';
  }
  function goalModal(id) {
    const g=data.goals.find(x=>x.id===id);
    modal(`<form id="goal-form" data-id="${g?.id||''}"><div class="form-grid">${field('goal-name','Название',g?.name||'','text','required maxlength="60"')}<div class="field full"><label for="goal-description">Описание</label><textarea id="goal-description" required maxlength="240">${esc(g?.description||'')}</textarea></div>${field('goal-target','Сумма цели, ₽',g?.targetAmount||'','number','required min="0.01" max="1000000000" step="0.01"')}${field('goal-saved','Накоплено, ₽',g?.savedAmount??0,'number','required min="0" max="1000000000" step="0.01"')}${field('goal-deadline','Срок истечения цели',g?.deadline||'','date')}</div><div class="form-actions"><button class="btn ghost" type="button" data-action="close">Отмена</button><button class="btn primary" type="submit">Сохранить</button></div></form>`,g?'Изменить цель':'Добавить новую цель','Мои цели');
  }
  function confirmDelete(type,id,name) { modal(`<p class="subtitle">Удалить «${esc(name)}»?</p><div class="form-actions"><button class="btn ghost" type="button" data-action="close">Отмена</button><button class="btn primary" type="button" data-confirm-delete="${type}:${id}">Удалить</button></div>`,'Подтвердите удаление'); }
  document.addEventListener('click',async e=>{
    const nav=e.target.closest('[data-page]'); if(nav) {e.preventDefault();route(nav.dataset.page);return;}
    const action=e.target.closest('[data-action]'); if(action) {if(action.dataset.action==='add') savingModal(); else if(action.dataset.action==='goal-add') goalModal(); else if(action.dataset.action==='close')closeModal(); else if(action.dataset.action==='review-back')backToSavingFields(); else if(action.dataset.action==='source')toast('Источник и редакция предложения указаны в условиях сравнения.');return;}
    const edit=e.target.closest('[data-edit]'); if(edit){savingModal(Number(edit.dataset.edit));return;}
    const del=e.target.closest('[data-delete]'); if(del){const s=data.savings.find(x=>x.id===Number(del.dataset.delete));confirmDelete('saving',s.id,s.name);return;}
    const ge=e.target.closest('[data-goal-edit]'); if(ge){goalModal(Number(ge.dataset.goalEdit));return;}
    const gd=e.target.closest('[data-goal-delete]'); if(gd){const g=data.goals.find(x=>x.id===Number(gd.dataset.goalDelete));confirmDelete('goal',g.id,g.name);return;}
    const confirmed=e.target.closest('[data-confirm-delete]'); if(confirmed){const [type,id]=confirmed.dataset.confirmDelete.split(':');try{await api(`/app/api/${type==='goal'?'goals':'savings'}/${id}/`,{action:'delete'});closeModal();await refresh();toast('Удалено');}catch(x){error(x);}return;}
    const gc=e.target.closest('[data-goal-complete],[data-goal-undo]'); if(gc){const undo=gc.hasAttribute('data-goal-undo'), id=gc.dataset.goalUndo||gc.dataset.goalComplete;try{await api(`/app/api/goals/${id}/`,{action:undo?'undo':'complete'});await refresh();toast(undo?'Последние данные цели восстановлены':'Цель достигнута');}catch(x){error(x);}return;}
    const oc=e.target.closest('[data-open-compare],[data-event-compare]'); if(oc){selectedSaving=Number(oc.dataset.openCompare||oc.dataset.eventCompare);if(!data.savings.some(x=>x.id===selectedSaving)){toast('Договор сохранён в истории события, но больше не действует.');return;}route('compare');return;}
    const article=e.target.closest('[data-article-read]'); if(article){api(`/app/api/articles/${article.dataset.articleRead}/read/`,{}).then(refresh).catch(error);return;}
    const cmp=e.target.closest('[data-compare]'); if(cmp){selectedSaving=Number(cmp.dataset.compare);renderCompare();return;}
    const filter=e.target.closest('[data-filter]'); if(filter){eventFilter=filter.dataset.filter;$$('[data-filter]').forEach(x=>x.classList.toggle('active',x===filter));renderEvents();return;}
    const read=e.target.closest('[data-event-read]'); if(read){try{await api(`/app/api/events/${read.dataset.eventRead}/read/`,{});await refresh();}catch(x){error(x);}return;}
  });
  document.addEventListener('change',e=>{if(e.target.id==='saving-kind')toggleSavingFields();if(e.target.id==='offer-select'){selectedOffer=Number(e.target.value);renderCompare();}});
  document.addEventListener('submit',async e=>{
    if(!['saving-form','goal-form','settings-form','events-settings-form'].includes(e.target.id))return;
    e.preventDefault();
    if(e.target.id==='saving-form' && e.target.dataset.reviewed!=='yes') {reviewSaving(e.target);return;}
    const submit=e.target.querySelector('button[type=submit]');
    if(submit.disabled)return;
    submit.disabled=true;
    try{
      if(e.target.id==='saving-form') {
        const id=e.target.dataset.id;
        await api(`/app/api/savings/${id?id+'/':''}`,{token:$('#saving-token').value,kind:$('#saving-kind').value,name:$('#saving-name').value.trim(),bank:$('#saving-bank').value.trim(),amount:$('#saving-amount').value,rate:$('#saving-rate').value,opened:$('#saving-opened').value,maturity:$('#saving-maturity').value,early:$('#saving-early').value});
        closeModal();await refresh();toast('Сбережение сохранено');route('savings');
      } else if(e.target.id==='goal-form') {
        const id=e.target.dataset.id;
        await api(`/app/api/goals/${id?id+'/':''}`,{name:$('#goal-name').value.trim(),description:$('#goal-description').value.trim(),targetAmount:$('#goal-target').value,savedAmount:$('#goal-saved').value,deadline:$('#goal-deadline').value});
        closeModal();await refresh();toast('Цель сохранена');
      } else {
        await api('/app/api/settings/',{goal:$('#goal').value,target:$('#target').value,threshold:$('#threshold').value,liquid:$('#liquid').checked,monitor:$('#monitor-toggle').checked,reminders:$('#reminders-toggle').checked,delivery:$('#delivery-mode').value,types:Object.fromEntries(['gain','rate','due','news'].map(k=>[k,$('#event-'+k).checked]))});
        await refresh();toast('Настройки сохранены');
      }
    }catch(x){error(x);}finally{submit.disabled=false;}
  });
  $('#modal-close').addEventListener('click',closeModal);
  $('#modal-layer').addEventListener('click',e=>{if(e.target.id==='modal-layer')closeModal();});
  document.addEventListener('keydown',e=>{if(e.key==='Escape')closeModal();});
  const compareGrid=$('#page-compare .compare-grid');
  compareGrid.insertAdjacentHTML('beforebegin',`<template id="compare-content-template">${compareGrid.innerHTML}</template>`);
  $('#page-compare .toolbar .meta').outerHTML='<div class="field" style="min-width:220px"><label for="offer-select">Предложение</label><select id="offer-select"></select></div>';
  route(location.hash.slice(1)||'home');
  refresh().catch(error);
})();
