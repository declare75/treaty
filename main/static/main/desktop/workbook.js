export function workbook(board, notify, displayChat) {
    const $=id=>document.getElementById(id);
    const teacher=document.body.dataset.teacher===document.body.dataset.user;
    const fields=['problem','solution','hint'];
    const canvas=document.querySelector('canvas');
    let active, dirty=false, saving, timer, zoom=1, queue=Promise.resolve();
    const edits=new Map();
    async function request(action,fields={}) {
        const body=new FormData();
        body.set('csrfmiddlewaretoken',document.querySelector('[name=csrfmiddlewaretoken]').value);
        body.set('action',action);
        for(const [key,value] of Object.entries(fields)) body.set(key,value);
        const response=await fetch(document.body.dataset.work,{method:'POST',body});
        if(response.redirected) throw Error('Войдите снова');
        const result=await response.json();
        if(!response.ok) throw Error(result.error||'Ошибка сохранения');
        return result;
    }
    function changed() {
        if(!teacher || !active) return;
        dirty=true;
        $('saved').textContent='Сохраняем…';
        clearTimeout(timer);
        timer=setTimeout(()=>save().catch(e=>notify(e.message)),700);
    }
    async function save() {
        if(saving) await saving;
        if(!dirty) return;
        dirty=false;
        const page=active;
        saving=(async()=>{
            const image=await new Promise(resolve=>canvas.toBlob(resolve));
            const data=await request('save',{image,page:page.id,version:page.version});
            page.version=data.version;
            $('saved').textContent='Сохранено';
        })();
        try {await saving;}
        catch(error) {
            dirty=true;
            $('saved').textContent='Не сохранено';
            throw error;
        } finally {saving=null;}
    }
    function tab(work) {
        $('practice').hidden=!work;
        $('messages').hidden=$('send').hidden=work;
        $('chatTab').setAttribute('aria-pressed',String(!work));
        $('workTab').setAttribute('aria-pressed',String(work));
        displayChat(true);
    }
    $('practiceBtn').onclick=()=>$('chat').hidden || $('practice').hidden ? tab(true) : displayChat(false);
    $('workTab').onclick=()=>tab(true);
    $('chatTab').onclick=()=>tab(false);
    function edit(field) {
        if(!active) return;
        edits.set(field,{page:active.id,text:$(field).value});
        $('workState').textContent='Сохраняем…';
        clearTimeout($(field).timeout);
        $(field).timeout=setTimeout(()=>flush().catch(e=>notify(e.message)),450);
    }
    for(const field of fields) $(field).oninput=()=>edit(field);
    if(teacher) $('previousTask').onchange=e=>{
        if(!e.target.value) return;
        $('problem').value=e.target.value;
        edit('problem');
    };
    function flush() {
        queue=queue.catch(()=>{}).then(async()=>{
            for(const [field,item] of edits) {
                await request(field,item);
                if(edits.get(field)===item) edits.delete(field);
            }
            $('workState').textContent='Сохранено в конспекте';
        });
        return queue;
    }
    function scale(value) {
        zoom=Math.min(3,Math.max(1,value));
        $('surface').style.setProperty('--zoom',zoom);
        $('zoom').textContent=`${zoom*100}%`;
        if(zoom===1) {
            $('paperView').scrollTo(0,0);
            if($('shape').value==='pan') $('pen').click();
        }
    }
    $('zoomIn').onclick=()=>{
        if(zoom===1 && navigator.maxTouchPoints) notify('Выберите «Сдвиг» в инструментах, чтобы перемещать доску пальцем.');
        scale(zoom+.25);
    };
    $('zoomOut').onclick=()=>scale(zoom-.25);
    $('zoom').onclick=()=>scale(1);
    async function refresh(action='init',body={}) {
        try {
            if(action!=='init') {
                await flush();
                await save();
            }
            const {pages}=await request(action,body);
            const next=pages.find(p=>p.active);
            $('pages').replaceChildren(...pages.map(p=>new Option(p.title,p.id,false,p.active)));
            if(active?.id!==next.id) {
                active=next;
                scale(1);
                for(const field of fields) $(field).value=active[field];
                if(teacher) $('previousTask').value='';
                await board.load(next.id,next.version?`/videocall/page/${next.id}/?v=${next.version}`:null);
                $('saved').textContent=teacher?'Автосохранение':'';
                if(action!=='init') board.show(true);
            } else {
                for(const field of fields) if($(field).readOnly) $(field).value=next[field];
            }
            return true;
        } catch(e) {
            if(active) $('pages').value=active.id;
            notify(e.message);
            return false;
        }
    }
    if(teacher) {
        $('newPage').onclick=()=>refresh('new');
        $('pages').onchange=e=>refresh('select',{page:e.target.value});
        $('pdf').onchange=async e=>{
            const pdf=e.target.files[0];
            if(!pdf) return;
            e.target.value='';
            if(pdf.size>10485760) return notify('Выберите PDF до 10 МБ');
            $('saved').textContent='Открываем PDF…';
            if(!await refresh('pdf',{pdf})) $('saved').textContent='';
        };
        $('finish').onsubmit=async e=>{
            e.preventDefault();
            if(!confirm('Сохранить доску и завершить занятие для обоих участников?')) return;
            try {await flush();await save();$('finish').submit();}
            catch(error){notify(error.message);}
        };
    }
    $('leave').onclick=async e=>{
        e.preventDefault();
        try {await flush();await save();location.assign($('leave').href);}
        catch(error){notify(error.message);}
    };
    function receive(event) {
        if(event.kind==='page' && !teacher) return refresh('read');
        if(event.kind==='text' && active?.id===event.page && fields.includes(event.field) && $(event.field).readOnly) {
            $(event.field).value=event.text;
            if($('practice').hidden || $('chat').hidden) notify('Обновление в разделе «Практика»');
        }
    }
    window.addEventListener('beforeunload',event=>{
        if(dirty||saving||edits.size) {event.preventDefault();event.returnValue=true;}
    });
    return {changed,refresh,receive,tab};
}
