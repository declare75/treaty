(() => {
    const byId = id => document.getElementById(id);
    const box = byId('chat-box');
    const peer = Number(box.dataset.peer);
    const user = Number(box.dataset.user);
    const actions = byId('lesson-actions');
    const list = document.querySelector('.lessons-list');
    const form = byId('message-form');
    const input = byId('editable-input');
    const files = byId('files-input');
    const older = byId('older');
    const seen = new Set();
    const versions = new Map();
    let first = Infinity, last = 0, socket, delay = 1000, pending, timer;
    const pins = new Map(JSON.parse(byId('initial-pins').textContent).map(m => [m.id,m]));
    let reply, online=false, typingTimer, lastTyping=0, recorder, recordingTimer;
    const replyBar=byId('reply-bar');
    function setReply(m) {
        reply=m?.id;
        replyBar.hidden=!m;
        replyBar.querySelector('span').textContent=m ? `Ответ: ${m.content.slice(0,90)||'Вложение'}` : '';
        input.focus();
    }
    replyBar.querySelector('button').onclick=()=>setReply(null);
    function signal(data) {
        if (socket?.readyState===WebSocket.OPEN) socket.send(JSON.stringify(data));
    }
    function read() {
        if (last && !document.hidden) signal({type:'read',id:last});
    }
    function presence() {
        byId('presence').textContent=online?'В сети':'Не в сети';
    }
    document.addEventListener('visibilitychange',read);
    setInterval(()=>signal({type:'presence'}),15000);
    input.addEventListener('input',()=>{
        if (Date.now()-lastTyping>1800) {
            signal({type:'typing'});
            lastTyping=Date.now();
        }
    });
    async function manage(m,action) {
        const body=new FormData();
        body.set('csrfmiddlewaretoken',form.elements.csrfmiddlewaretoken.value);
        body.set('action',action);
        if (action==='edit') {
            const content=prompt('Изменить сообщение',m.content);
            if (!content?.trim()) return;
            body.set('content',content);
        }
        if (action==='delete' && !confirm('Удалить сообщение для обоих участников?')) return;
        try {
            const response=await fetch(`/chats/message/${m.id}/`,{method:'POST',body});
            if (!response.ok) notify('Не удалось изменить сообщение');
        } catch { notify('Ошибка сети'); }
    }
    function showPins() {
        const list=byId('pin-list');
        list.replaceChildren();
        if (!pins.size) list.textContent='Пока ничего не закреплено.';
        for (const m of pins.values()) {
            const line=element('div','line');
            line.append(element('p','',m.content||'Вложение'));
            if (m.file) {
                const link=element('a','accent','Скачать файл');
                link.href=m.file;
                link.download='';
                line.append(link);
            }
            const unpin=element('button','soft','Открепить');
            unpin.onclick=()=>manage(m,'pin');
            line.append(unpin);
            list.append(line);
        }
    }
    showPins();

    function notify(text) {
        byId('notification-text').textContent = text;
        byId('notification').classList.remove('hidden');
        clearTimeout(timer);
        timer = setTimeout(() => byId('notification').classList.add('hidden'), 5000);
    }

    function element(tag, cls, text = '') {
        const node = document.createElement(tag);
        node.className = cls;
        node.textContent = text;
        return node;
    }

    function message(m,changed=false) {
        if (changed) {
            if (m.pinned) pins.set(m.id,m);
            else pins.delete(m.id);
            showPins();
            for (const ref of box.querySelectorAll(`[data-ref="${m.id}"]`)) ref.textContent=m.content.slice(0,140);
            if (!seen.has(m.id)) return;
        } else if (seen.has(m.id)) return;
        seen.add(m.id);
        byId('empty').hidden = true;
        const row = element('div', 'message ' + (m.sender === user ? 'sent' : 'received'));
        row.dataset.messageId = m.id;
        const header = element('p', '');
        header.append(element('strong', 'username2', m.sender_name), ' ', element('small', '', m.timestamp));
        const text = element('p', 'message-content', m.content);
        text.style.whiteSpace = 'pre-wrap';
        row.append(header);
        if (m.edited&&!m.deleted) header.append(element('small','','изменено'));
        if (m.reply) {
            const quote=element('blockquote','',m.reply.text);
            quote.dataset.ref=m.reply.id;
            row.append(quote);
        }
        row.append(text);
        if (m.file) {
            const url = new URL(m.file, location.href);
            if (url.origin === location.origin) {
                const image = /\.(jpe?g|png|gif)$/i.test(url.pathname);
                const video = /\.(mp4|webm|ogg)$/i.test(url.pathname);
                if (image || video) {
                    const media = element(image ? 'img' : m.voice?'audio':'video', image ? 'message-image' : 'message-video');
                    media.controls = true;
                    media.preload = m.voice ? 'metadata' : 'none';
                    media.src = url.href;
                    row.append(media);
                } else {
                    const link = element('a', 'message-file', 'Скачать: ' + url.pathname.split('/').pop());
                    link.href = url.href;
                    link.download = '';
                    row.append(link);
                }
            }
        }
        if (!m.deleted) {
            const controls=element('div','message-actions');
            const options=[['Ответить',()=>setReply(m)],[m.pinned?'Открепить':'Закрепить',()=>manage(m,'pin')]];
            if (m.sender===user) {
                if (m.content) options.push(['Изменить',()=>manage(m,'edit')]);
                options.push(['Удалить',()=>manage(m,'delete')]);
            }
            for (const [label,action] of options) {
                const button=element('button','',label);
                button.onclick=action;
                controls.append(button);
            }
            row.append(controls);
        }
        if (changed) {
            box.querySelector(`[data-message-id="${m.id}"]`)?.replaceWith(row);
            return;
        }
        let next = actions;
        if (m.id < first) next = older.nextElementSibling;
        else if (m.id < last) {
            next = Array.from(box.querySelectorAll('[data-message-id]'))
                .find(n => Number(n.dataset.messageId) > m.id) || actions;
        }
        box.insertBefore(row, next);
        first = Math.min(first, m.id);
        last = Math.max(last, m.id);
    }

    function lesson(l) {
        if (versions.get(l.id) >= l.version) return;
        versions.set(l.id, l.version);
        byId(`lesson-${l.id}`)?.remove();
        const teacher = l.teacher === user;
        const pending = l.status === 'pending';
        if (l.status === 'declined' || (pending && teacher)) return;
        const row = element('div', teacher ? 'lesson-item' : 'contentzone');
        row.id = `lesson-${l.id}`;
        row.append(element('div', 'lessonitem', `${l.topic} — ${l.date_time} (${l.duration}, ${l.price} ₽)`));
        function button(action, label, cls) {
            const post = document.createElement('form');
            post.method = 'post';
            post.action = `/chats/chat/${peer}/${action}/${l.id}/`;
            if (action === 'start') post.target = '_blank';
            post.append(form.elements.csrfmiddlewaretoken.cloneNode(), element('button', cls, label));
            row.append(post);
        }
        if (pending) {
            button('confirm', 'Подтвердить', 'approvelesson');
            button('decline', 'Отказаться', 'declinelesson');
        }
        if (teacher && l.status === 'scheduled') button('start', 'Начать занятие', 'lessonitem1');
        if (teacher && l.status === 'in_progress') button('end', 'Завершить занятие', 'lessonitem2');
        if (l.status === 'in_progress' && l.link) {
            const url = new URL(l.link, location.href);
            const link = element('a', 'approvelesson', 'Перейти к занятию');
            link.href = '/videocall/?roomID=' + encodeURIComponent(url.searchParams.get('roomID'));
            link.target = '_blank';
            row.append(link);
        }
        if (teacher && list) list.append(row);
        else if (pending || l.status === 'in_progress') actions.append(row);
    }

    function sent() {
        if (input.innerText.trim() === pending) input.textContent = '';
        pending = undefined;
        form.reset();
        files.nextElementSibling.textContent = '';
        if (reply) setReply(null);
    }

    function connect() {
        const scheme = location.protocol === 'https:' ? 'wss' : 'ws';
        socket = new WebSocket(`${scheme}://${location.host}/ws/chat/${peer}/?after=${last}`);
        socket.onopen=()=>signal({type:'presence'});
        socket.onmessage = event => {
            const {type, data, error} = JSON.parse(event.data);
            if (type==='presence') { online=data; presence(); return; }
            if (type==='typing') {
                byId('presence').textContent='Печатает…';
                clearTimeout(typingTimer);
                typingTimer=setTimeout(presence,2800);
                return;
            }
            if (type==='changed') return message(data,true);
            if (type === 'reload') return location.reload();
            if (type === 'error') {
                older.disabled = false;
                pending = undefined;
                return notify(error);
            }
            if (type === 'older') {
                const height = box.scrollHeight;
                data.forEach(item => message(item));
                older.disabled = false;
                older.hidden = data.length < 100;
                box.scrollTop += box.scrollHeight - height;
                return;
            }
            if (type === 'lessons') {
                delay = 1000;
                actions.replaceChildren();
                list?.replaceChildren();
                versions.clear();
                data.forEach(lesson);
                read();
            }
            if (type === 'lesson') lesson(data);
            if (type === 'message' || type === 'ack') message(data);
            if (type==='message' && data.sender!==user) read();
            if (type === 'ack') sent();
            box.scrollTop = box.scrollHeight;
        };
        socket.onclose = ({code}) => {
            pending = undefined;
            older.disabled = false;
            if ([4400, 4401, 4404].includes(code)) return notify('Чат недоступен. Обновите страницу.');
            notify('Соединение прервано. Переподключение…');
            setTimeout(connect, delay + Math.random() * 500);
            delay = Math.min(30000, delay * 2);
        };
    }

    JSON.parse(byId('initial-messages').textContent).forEach(item => message(item));
    box.scrollTop = box.scrollHeight;
    connect();
    older.onclick = () => {
        if (socket.readyState !== WebSocket.OPEN) return;
        older.disabled = true;
        socket.send(JSON.stringify({type: 'older', before: first}));
    };
    input.onkeydown = event => {
        if (event.key === 'Enter' && !event.shiftKey && !event.isComposing) {
            event.preventDefault();
            form.requestSubmit();
        }
    };
    byId('record').onclick=async () => {
        if (recorder?.state==='recording') return recorder.stop();
        if (pending!==undefined || files.files.length) return notify('Сначала отправьте вложение');
        if (!window.MediaRecorder?.isTypeSupported('audio/webm')) return notify('Запись WebM недоступна');
        let stream;
        try {
            stream=await navigator.mediaDevices.getUserMedia({audio:true});
            recorder=new MediaRecorder(stream,{mimeType:'audio/webm'});
            const chunks=[];
            recorder.ondataavailable=e=>chunks.push(e.data);
            recorder.onstop=()=>{
                clearTimeout(recordingTimer);
                stream.getTracks().forEach(track=>track.stop());
                byId('record').textContent='Голос';
                if (confirm('Отправить голосовое сообщение?')) {
                    upload(new File(chunks,'voice.webm',{type:'audio/webm'}));
                }
            };
            recorder.start();
            byId('record').textContent='Стоп';
            recordingTimer=setTimeout(()=>recorder.stop(),120000);
        } catch {
            stream?.getTracks().forEach(t=>t.stop());
            notify('Микрофон недоступен');
        }
    };
    form.onsubmit = event => {
        event.preventDefault();
        upload();
    };
    async function upload(voice) {
        if (pending !== undefined) return;
        const content = input.innerText.trim();
        if (!content && !files.files.length && !voice) return notify('Введите сообщение!');
        if (content.length > 4000) return notify('Максимум 4000 символов');
        if (socket.readyState !== WebSocket.OPEN) return notify('Дождитесь подключения');
        pending = content;
        if (!files.files.length&&!voice) return socket.send(JSON.stringify({content,reply}));
        const body = new FormData(form);
        if (reply) body.set('reply',reply);
        if (voice) {
            body.set('file',voice);
            body.set('voice','1');
        }
        body.set('content', content);
        try {
            const result = await (await fetch(form.action, {method: 'POST', body})).json();
            if (!result.success) throw new Error(result.error);
            message(result.message);
            box.scrollTop = box.scrollHeight;
            sent();
        } catch (e) {
            pending = undefined;
            notify(e.message || 'Ошибка при отправке файла');
        }
    };
    const schedule = byId('schedule-lesson-form');
    if (schedule) schedule.onsubmit = async event => {
        event.preventDefault();
        try {
            const result = await (await fetch(schedule.action, {method: 'POST', body: new FormData(schedule)})).json();
            if (result.success) {
                schedule.reset();
                schedule.closest('dialog').close();
            }
            if (!result.success) {
                schedule.querySelector('output').textContent = result.error;
                return;
            }
            notify(result.success ? 'Занятие успешно создано!' : result.error);
        } catch {
            notify('Не удалось создать занятие');
        }
    };
    if (new URLSearchParams(location.search).get('error') === 'balance') notify('Недостаточно средств');
})();
