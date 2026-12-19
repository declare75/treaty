for (const modal of document.querySelectorAll('dialog')) {
    const close = document.createElement('button');
    close.textContent = '×';
    close.className = 'close soft';
    close.title = 'Закрыть';
    close.onclick = () => modal.close();
    modal.prepend(close);
    if (modal.querySelector('.errorlist')) modal.showModal();
}
for (const button of document.querySelectorAll('[data-open]')) {
    button.onclick = () => {
        button.closest('dialog')?.close();
        document.getElementById(button.dataset.open).showModal();
    };
}
for (const form of document.querySelectorAll('[data-json],[data-post]')) {
    form.onsubmit = async event => {
        event.preventDefault();
        const body = new FormData(form);
        const options = {method:'POST', body};
        if (form.hasAttribute('data-json')) {
            options.headers = {'X-CSRFToken':body.get('csrfmiddlewaretoken'),
                               'Content-Type':'application/json'};
            options.body = JSON.stringify(Object.fromEntries(body));
        }
        await submitForm(form, options);
    };
}
async function submitForm(form, options) {
    const output = form.querySelector('output');
    const submit = form.querySelector('button:not([type=button])');
    submit.disabled = true;
    try {
        const response = await fetch(form.action, options);
        const data = await response.json();
        if(data.otp) {
            document.getElementById('otpField').hidden=false;
            form.elements.otp.focus();
        }
        if (data.redirect_url || data.success) {
            location.assign(data.redirect_url || '/profile/');
            return;
        }
        output.textContent = data.error || data.message || 'Проверьте поля формы';
        if (response.ok && !data.error && data.success !== false) {
            form.reset();
            output.style.color = 'var(--blue)';
        }
    } catch {
        output.textContent = 'Ошибка сети. Обновите страницу.';
    } finally {
        submit.disabled = false;
    }
}

for (const link of document.querySelectorAll('nav a')) {
    if (location.pathname === link.pathname) link.setAttribute('aria-current', 'page');
}
if(location.search==='?login=1') document.getElementById('login')?.showModal();

// Schedule the next in-app reminder without polling or interrupting an open form.
const bell = document.querySelector('.bell');
if (bell) {
    let alarm;
    function scheduleReminder() {
        clearTimeout(alarm);
        if (!bell.dataset.next) return;
        const delay = Number(bell.dataset.next)*1000 - Date.now() + 1500;
        alarm = setTimeout(() => refreshNotices().catch(() => {}), Math.max(5000,Math.min(delay,2147483647)));
    }
    async function refreshNotices() {
        const response = await fetch(bell.href + '?summary=1');
        if (!response.ok || response.redirected) return;
        const data = await response.json();
        const increased = data.count > Number(bell.querySelector('b')?.textContent || 0);
        bell.querySelector('b')?.remove();
        if (data.count) {
            const count = document.createElement('b');
            count.textContent = data.count;
            bell.append(count);
        }
        bell.dataset.next = data.next;
        scheduleReminder();
        if (increased) {
            const link = document.createElement('a');
            link.className = 'reminder';
            link.href = bell.href;
            link.textContent = data.label || 'Новое уведомление';
            document.body.append(link);
            setTimeout(() => link.remove(),12000);
        }
    }
    scheduleReminder();
    window.addEventListener('focus', () => refreshNotices().catch(() => {}));
}
for (const form of document.querySelectorAll('.favorite')) {
    form.onsubmit = async e => {
        e.preventDefault();
        const button = form.querySelector('button');
        const body = new FormData(form);
        body.set('save',button.getAttribute('aria-pressed')==='true'?'0':'1');
        button.disabled=true;
        try {
            const result = await (await fetch(form.action,{method:'POST',body})).json();
            for (const other of document.querySelectorAll('.favorite')) {
                if (other.action===form.action) other.querySelector('button').setAttribute('aria-pressed',String(result.favorite));
            }
            if (!result.favorite && location.search.includes('favorites=')) location.reload();
        } catch { alert('Не удалось обновить избранное. Проверьте соединение.'); }
        finally { button.disabled=false; }
    };
}
for (const select of document.querySelectorAll('[data-price]')) {
    const promo=select.form.elements.promo;
    select.onchange = promo.oninput = () => {
        promo.disabled=select.value!=='1';
        select.form.querySelector('.charge').textContent = !promo.disabled && promo.value.trim() ?
            'Забронировать со скидкой' : `Забронировать за ${(select.value * select.dataset.price).toFixed(2)} ₽`;
    };
}
const generate = document.getElementById('generate');
if (generate) generate.onclick = async () => {
    const form = generate.form;
    const result = form.querySelector('output');
    const assignment = form.elements.assignment;
    const solution = form.elements.teacher_solution;
    const submit = form.querySelector('button[type=submit]');
    const topic = form.elements.topic;
    result.classList.remove('errorlist');
    if (!topic.value.trim()) {
        result.textContent = 'Укажите тему и уровень ученика.';
        return topic.focus();
    }
    if ((assignment.value.trim() || solution.value.trim()) && !confirm('Заменить задания и решения новым черновиком?')) return;
    generate.disabled = true;
    assignment.readOnly = solution.readOnly = topic.readOnly = true;
    submit.disabled = true;
    result.textContent = 'Готовим три задания с решениями…';
    const body = new FormData();
    body.set('topic',form.elements.topic.value);
    body.set('csrfmiddlewaretoken',form.elements.csrfmiddlewaretoken.value);
    try {
        const data = await (await fetch('/chats/draft/',{method:'POST',body})).json();
        if (data.text && data.teacher_solution) {
            assignment.value = data.text;
            solution.value = data.teacher_solution;
            assignment.scrollTop = solution.scrollTop = 0;
        }
        result.classList.toggle('errorlist',!!data.error);
        result.textContent = data.error || 'Проверьте условия и решения перед отправкой.';
    } catch { result.textContent = 'Ошибка сети'; }
    finally {
        generate.disabled = assignment.readOnly = solution.readOnly = topic.readOnly = false;
        submit.disabled = false;
    }
};
for (const form of document.querySelectorAll('.key-form')) {
    const key = form.elements.teacher_solution;
    const status = form.querySelector('output');
    const solve = form.querySelector('.solve');
    const save = form.querySelector('[type=submit]');
    key.oninput = () => status.textContent = '';
    async function update(generating) {
        if (generating && key.value.trim() && !confirm('Заменить текущие решения ответом ИИ?')) return;
        const body = new FormData(form);
        body.set('action', generating ? 'generate' : 'save');
        if (generating) body.delete('teacher_solution');
        key.readOnly = save.disabled = true;
        if (solve) solve.disabled = true;
        status.classList.remove('errorlist');
        status.textContent = generating ? 'Qwen3 решает задания…' : 'Сохраняем…';
        try {
            const data = await (await fetch(form.action,{method:'POST',body})).json();
            if (data.teacher_solution) {
                key.value = data.teacher_solution;
                key.style.height = 'auto';
                key.style.height = `${key.scrollHeight + 2}px`;
                key.scrollTop = 0;
            }
            status.classList.toggle('errorlist',!!data.error);
            status.textContent = data.error || (data.saved ? 'Сохранено. Видно только вам.' : 'Проверьте решения и сохраните их.');
        } catch { status.textContent = 'Не удалось получить ответ сервера.'; }
        finally {
            key.readOnly = save.disabled = false;
            if (solve) solve.disabled = false;
        }
    }
    if (solve) solve.onclick = () => update(true);
    form.onsubmit = event => { event.preventDefault(); update(false); };
}
if (document.getElementById('unread')) {
    const badge = document.getElementById('unread');
    let active;
    function connectActivity() {
        active = new WebSocket(`${location.protocol==='https:'?'wss':'ws'}://${location.host}/ws/activity/`);
        active.onmessage = event => {
            const {unread} = JSON.parse(event.data);
            badge.hidden = !unread;
            badge.textContent = unread;
        };
        active.onclose = e => { if (e.code !== 4401) setTimeout(connectActivity,5000); };
    }
    connectActivity();
    setInterval(() => {
        if (active.readyState===1 && !document.hidden) active.send('ping');
    },20000);
}
const pushButton=document.getElementById('push');
if (pushButton) {
    const result=document.getElementById('push-result');
    let subscribed=false;
    function state(value) {
        subscribed=value;
        pushButton.textContent=value?'Отключить Push':'Включить Push';
    }
    if (!window.PushManager || !navigator.serviceWorker) pushButton.disabled=true;
    else {
        navigator.serviceWorker.getRegistration('/').then(async registration=>{
            if (registration) state(!!await registration.pushManager.getSubscription());
        });
        pushButton.onclick=async()=>{
            try {
                if (!subscribed && await Notification.requestPermission()!=='granted') throw new Error();
                await navigator.serviceWorker.register('/worker.js');
                const worker=await navigator.serviceWorker.ready;
                let sub=await worker.pushManager.getSubscription();
                if (!sub) sub=await worker.pushManager.subscribe({userVisibleOnly:true,applicationServerKey:pushButton.dataset.key});
                const res=await fetch('/subscribe/',{method:'POST',
                    headers:{'X-CSRFToken':document.querySelector('[name=csrfmiddlewaretoken]').value,'Content-Type':'application/json'},
                    body:JSON.stringify({...sub.toJSON(),remove:subscribed})});
                if (!res.ok||res.redirected) throw new Error();
                if (subscribed) await sub.unsubscribe();
                state(!subscribed);
                result.textContent='';
            } catch { result.textContent='Не удалось изменить Push. Проверьте разрешения браузера.'; }
        };
    }
}
const menuToggle=document.getElementById('menuToggle');
function menu(open) {
    menuToggle.setAttribute('aria-expanded',String(open));
}
menuToggle.onclick=()=>menu(menuToggle.getAttribute('aria-expanded')!=='true');
document.addEventListener('keydown',e=>{if(e.key==='Escape') menu(false);});
document.addEventListener('click',e=>{if(!e.target.closest('nav')) menu(false);});
