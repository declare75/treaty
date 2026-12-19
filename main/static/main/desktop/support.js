const thread=document.getElementById('thread'), reply=document.getElementById('respond');
function append(r) {
    if('closed' in r) return location.reload();
    if(thread.querySelector(`[data-id="${r.id}"]`)) return;
    const node=document.createElement('article');
    node.className='message'+(String(r.sender)===thread.dataset.user?' sent':'');
    node.dataset.id=r.id;
    for (const [tag,text] of [['b',r.name],['small',r.time],['div',r.text]]) {
        const el=document.createElement(tag);
        el.textContent=text;
        node.append(el);
    }
    thread.append(node);
    thread.scrollTop=thread.scrollHeight;
}
thread.scrollTop=thread.scrollHeight;
function listen() {
    const ws=new WebSocket(`${location.protocol==='https:'?'wss':'ws'}://${location.host}/ws/ticket/${thread.dataset.pk}/`);
    ws.onmessage=e=>append(JSON.parse(e.data));
    ws.onclose=e=>{if(![4401,4403].includes(e.code)) setTimeout(listen,3000);};
}
listen();
if(reply) reply.onsubmit=async e=>{
    e.preventDefault();
    const btn=reply.querySelector('button');
    btn.disabled=true;
    try {
        const res=await fetch(location.href,{method:'POST',body:new FormData(reply),headers:{Accept:'application/json'}});
        if(!res.ok) throw Error();
        append(await res.json());
        reply.reset();
    } catch {reply.querySelector('output').textContent='Ошибка отправки. Обновите страницу.';}
    finally {btn.disabled=false;}
};
