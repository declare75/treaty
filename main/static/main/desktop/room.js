import {setupBoard} from './board.js';
import {workbook} from './workbook.js';

const $ = id => document.getElementById(id);
const {room, user, peer, start} = document.body.dataset;
const caller = Number(user) < Number(peer);
let socket, pc, channel, remoteId, remoteName = $('remoteName').textContent;
let camera, microphone, screen, toastTimer, retry, leaving = false;
let signals = Promise.resolve();
const senders = {};

function icon(id, symbol, label, title) {
    const node = $(id);
    const svg = document.createElementNS('http://www.w3.org/2000/svg', 'svg');
    const use = document.createElementNS(svg.namespaceURI, 'use');
    use.setAttribute('href', `/static/main/desktop/call-icons.svg#${symbol}`);
    svg.setAttribute('class','icon');
    svg.setAttribute('width',22);
    svg.setAttribute('height',22);
    svg.setAttribute('stroke','currentColor');
    svg.setAttribute('stroke-width',1.8);
    svg.setAttribute('stroke-linecap','round');
    svg.setAttribute('stroke-linejoin','round');
    svg.setAttribute('fill','none');
    svg.append(use);
    node.replaceChildren(svg);
    if (label) node.append(label);
    node.title = title || node.title || label;
    node.setAttribute('aria-label',node.title);
}
icon('share','monitor-up','Экран','Показать экран');
icon('draw','presentation','Доска');
icon('full','maximize','','На весь экран');
icon('eraser','eraser');
icon('undo','undo-2');
icon('clear','trash-2');
icon('save','download');
icon('leave','phone-off','Выйти');
const board = setupBoard(send,notify,()=>work.changed());
const work = workbook(board,notify,displayChat);

function notify(message) {
    clearTimeout(toastTimer);
    $('toast').textContent = message;
    $('toast').hidden = false;
    toastTimer = setTimeout(() => $('toast').hidden = true, 4300);
}
function status(text, online=false) {
    $('status').textContent = text;
    document.body.classList.toggle('online', online);
}
function send(data) {
    if (channel?.readyState !== 'open') return false;
    channel.send(JSON.stringify(data));
    return true;
}
function signal(action, message={}) {
    if (socket?.readyState === WebSocket.OPEN) socket.send(JSON.stringify({action, message}));
}
function publishState() {
    send({type:'state', name:$('username').value.trim(), video:!!(screen || camera),
        audio:!!microphone, sharing:!!screen});
}
async function updateMedia() {
    const video = screen || camera;
    $('localVideo').hidden = !video;
    $('localVideo').classList.toggle('sharing',!!screen);
    $('localVideo').srcObject = video ? new MediaStream([video]) : null;
    icon('cam',camera?'video':'video-off','Камера',camera?'Выключить камеру':'Включить камеру');
    if (camera) $('cam').querySelector('use').setAttribute('href','/static/main/desktop/icons.svg#video');
    icon('mic',microphone?'mic':'mic-off','Звук',microphone?'Выключить микрофон':'Включить микрофон');
    icon('share',screen?'monitor-off':'monitor-up','Экран',screen?'Завершить показ':'Показать экран');
    for (const [id,track] of [['mic',microphone],['cam',camera],['share',screen]]) {
        $(id).setAttribute('aria-pressed',String(!!track));
    }
    if (senders.video) await senders.video.replaceTrack(video || null);
    if (senders.audio) await senders.audio.replaceTrack(microphone || null);
    publishState();
}
async function toggle(id) {
    const current = {cam:camera,mic:microphone,share:screen}[id];
    $(id).disabled = true;
    try {
        let next;
        if (current) current.stop();
        else {
            const stream = id === 'share'
                ? await navigator.mediaDevices.getDisplayMedia({video:true,audio:false})
                : await navigator.mediaDevices.getUserMedia({video:id==='cam',audio:id==='mic'});
            next = stream.getTracks()[0];
            next.onended = () => toggle(id);
        }
        if (id === 'cam') camera = next;
        if (id === 'mic') microphone = next;
        if (id === 'share') {
            screen = next;
            if (screen) board.hide();
        }
        await updateMedia();
    } catch (error) {
        notify(id==='share' ? 'Показ экрана не запущен' : 'Проверьте устройство и разрешения браузера');
    } finally {
        $(id).disabled = false;
    }
}
for (const id of ['mic','cam','share']) $(id).onclick = () => toggle(id);
updateMedia();

function displayChat(visible) {
    $('chat').hidden = !visible;
    $('toggleChat').setAttribute('aria-pressed',String(visible && $('practice').hidden));
    $('practiceBtn').setAttribute('aria-pressed',String(visible && !$('practice').hidden));
    if (visible && $('practice').hidden) {
        $('toggleChat').classList.remove('unread');
        $('messages').scrollTop = $('messages').scrollHeight;
    }
}
$('toggleChat').onclick = () => {
    if($('chat').hidden || !$('practice').hidden) work.tab(false);
    else displayChat(false);
};
$('closeChat').onclick = () => displayChat(false);
$('draw').addEventListener('click',()=>{
    if (matchMedia('(max-width:780px),(max-height:525px)').matches) displayChat(false);
});
$('full').onclick = async () => {
    try {
        if (document.fullscreenElement) await document.exitFullscreen();
        else await document.documentElement.requestFullscreen();
    } catch { notify('Полноэкранный режим недоступен'); }
};
document.onfullscreenchange = () => icon('full',document.fullscreenElement?'minimize':'maximize','',
    document.fullscreenElement?'Свернуть':'На весь экран');
function appendMessage(text,mine) {
    $('empty').hidden = true;
    const row = document.createElement('article');
    row.classList.toggle('mine',mine);
    const label = document.createElement('small');
    const time = new Date().toLocaleTimeString('ru-RU',{hour:'2-digit',minute:'2-digit'});
    label.textContent = `${mine?'Вы':remoteName} · ${time}`;
    row.append(label,text);
    $('messages').append(row);
    $('messages').scrollTop = $('messages').scrollHeight;
    if ($('chat').hidden || !$('practice').hidden) $('toggleChat').classList.add('unread');
}
$('send').onsubmit = event => {
    event.preventDefault();
    const text = $('msg').value.trim();
    if (!text) return;
    if (!send({type:'chat', text})) return notify('Дождитесь подключения');
    appendMessage(text,true);
    $('msg').value = '';
};
function enableChat(enabled) {
    $('msg').disabled = $('send').querySelector('button').disabled = !enabled;
    $('msg').placeholder = enabled ? 'Сообщение…' : 'Ждём собеседника…';
}
function attachChannel(dc) {
    channel = dc;
    dc.onopen = () => {
        if (dc !== channel) return;
        status('На связи',true);
        enableChat(true);
        publishState();
        if(user===document.body.dataset.teacher) board.sync();
    };
    dc.onmessage = event => {
        if (dc !== channel) return;
        let data;
        try { data = JSON.parse(event.data); } catch { return; }
        if (!data || typeof data !== 'object') return;
        if (data.type === 'state') {
            if (typeof data.name === 'string') remoteName = data.name.slice(0,40);
            $('remoteName').textContent = remoteName + (data.audio?'':' · без звука');
            $('waiting').textContent = 'Камера выключена';
            $('remoteVideo').hidden = !data.video;
            if (data.sharing) board.hide();
        } else if (data.type === 'chat' && typeof data.text === 'string') {
            appendMessage(data.text.slice(0,4000),false);
        } else board.receive(data);
    };
    dc.onclose = () => { if (dc === channel) enableChat(false); };
}
function resetPeer() {
    const old = pc;
    pc = channel = remoteId = null;
    delete senders.audio;
    delete senders.video;
    old?.close();
    enableChat(false);
    $('remoteVideo').srcObject = null;
    $('remoteVideo').hidden = true;
    $('waiting').textContent = 'Ждём подключения…';
    status('Ожидание');
}

// Keep two transceivers even when the devices are initially off. Switching
// between camera and screen then only needs replaceTrack, not renegotiation.
function createPeer(source) {
    resetPeer();
    remoteId = source;
    const current = pc = new RTCPeerConnection({iceServers:JSON.parse($('ice-servers').textContent)});
    const stream = new MediaStream();
    $('remoteVideo').srcObject = stream;
    current.ontrack = event => stream.addTrack(event.track);
    current.onicecandidate = event => {
        if (current === pc && event.candidate) signal('candidate',{candidate:event.candidate});
    };
    current.onconnectionstatechange = () => {
        if (current !== pc) return;
        if (current.connectionState === 'failed') {
            resetPeer();
            notify('Восстанавливаем видеосвязь…');
            socket?.close();
        } else if (current.connectionState === 'disconnected') status('Связь прервана');
        else if (current.connectionState === 'connected') status('На связи',true);
    };
    return current;
}
async function handleSignal({action,source,message}) {
    if(action==='work') return work.receive(message);
    if (action === 'left') {
        if (remoteId === source) resetPeer();
        return;
    }
    if (action === 'hello' && !caller) return signal('ready');
    if (caller && (action === 'hello' || action === 'ready')) {
        if (remoteId === source) return;
        const current = createPeer(source);
        for (const kind of ['audio','video']) {
            senders[kind] = current.addTransceiver(kind,{direction:'sendrecv'}).sender;
        }
        attachChannel(current.createDataChannel('lesson'));
        await updateMedia();
        await current.setLocalDescription(await current.createOffer());
        signal('offer',{sdp:current.localDescription});
    } else if (!caller && action === 'offer') {
        const current = createPeer(source);
        current.ondatachannel = e => attachChannel(e.channel);
        await current.setRemoteDescription(message.sdp);
        for (const transceiver of current.getTransceivers()) {
            transceiver.direction = 'sendrecv';
            senders[transceiver.receiver.track.kind] = transceiver.sender;
        }
        await updateMedia();
        await current.setLocalDescription(await current.createAnswer());
        signal('answer',{sdp:current.localDescription});
    } else if (source === remoteId && pc) {
        if (action === 'answer') await pc.setRemoteDescription(message.sdp);
        if (action === 'candidate') await pc.addIceCandidate(message.candidate);
    }
}
function connect() {
    const protocol = location.protocol === 'https:' ? 'wss:' : 'ws:';
    socket = new WebSocket(`${protocol}//${location.host}/ws/videocall/${room}/`);
    socket.onopen = async () => {
        status('Ожидание');
        await work.refresh();
        signal('hello');
    };
    socket.onmessage = event => {
        signals = signals.then(() => handleSignal(JSON.parse(event.data)))
            .catch(() => notify('Ошибка подключения. Обновите страницу.'));
    };
    socket.onclose = event => {
        resetPeer();
        if (leaving) return;
        if ([4001,4401,4403].includes(event.code)) {
            location.replace($('leave').href);
            return;
        }
        status('Переподключение…');
        retry = setTimeout(connect,3000);
    };
}
function tick() {
    const seconds = Math.max(0,Math.floor(Date.now()/1000)-Number(start));
    $('elapsed').textContent = [Math.floor(seconds/3600), Math.floor(seconds/60)%60, seconds%60]
        .map(n => String(n).padStart(2,'0')).join(':');
}
$('btn-join').onclick = async () => {
    if (!$('username').value.trim()) return $('username').focus();
    $('btn-join').disabled=true;
    if(!await work.refresh()) {
        $('btn-join').disabled=false;
        return;
    }
    if($('finish')) $('finish').hidden=false;
    document.body.classList.add('joined');
    $('lobby').hidden = true;
    $('actions').hidden = $('leave').hidden = document.querySelector('.timer').hidden = false;
    displayChat(!matchMedia('(max-width:780px),(max-height:525px)').matches);
    enableChat(false);
    tick();
    setInterval(tick,1000);
    connect();
};
$('username').onkeydown = event => { if (event.key === 'Enter') $('btn-join').click(); };
window.addEventListener('pagehide',() => {
    leaving = true;
    clearTimeout(retry);
    socket?.close();
    pc?.close();
    for (const track of [screen,camera,microphone]) track?.stop();
});
