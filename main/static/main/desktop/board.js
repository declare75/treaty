import {boardExtras} from './math-board.js';

// Coordinates use a fixed 16:9 canvas so both desks share the same drawing space.
export function setupBoard(emit, notify, changed) {
    const canvas = document.querySelector('canvas');
    const ctx = canvas.getContext('2d');
    const get = id => document.getElementById(id);
    const panel = get('board');
    const mine = document.body.dataset.user;
    const other = document.body.dataset.peer;
    const teacher = mine === document.body.dataset.teacher;
    const strokePrefix = `${mine}:${Date.now()}:`;
    const strokes = new Map();
    let page=0,laserTimeout;
    function send(event) {return emit({...event,page});}
    function laser(x,y) {
        const dot=get('laser');
        dot.hidden=false;
        dot.style.left=`${x/16}%`;
        dot.style.top=`${y/9}%`;
        clearTimeout(laserTimeout);
        laserTimeout=setTimeout(()=>dot.hidden=true,700);
    }
    let base, incoming='', version=0;
    const background=document.createElement('canvas');
    background.width=canvas.width;
    background.height=canvas.height;
    function transmit(replay=false) {
        if (!base) return;
        for(let i=0;i<base.length;i+=12000) {
            send({type:'sheet',replay,reset:i===0,part:base.slice(i,i+12000),end:i+12000>=base.length});
        }
    }
    boardExtras(canvas,()=>{
        version++;
        strokes.clear();
        background.getContext('2d').drawImage(canvas,0,0);
        base=canvas.toDataURL('image/jpeg',.91);
        transmit();
        changed();
    },notify);
    let active, pan, erasing = false, sequence = 0, pending = [];

    function show(open) {
        panel.hidden = !open;
        get('draw').setAttribute('aria-pressed', String(open));
    }

    get('draw').onclick = () => {
        show(panel.hidden);
        if (!panel.hidden) send({type: 'board-open'});
    };
    get('closeBoard').onclick = () => show(false);
    function mode(erase) {
        erasing = erase;
        canvas.classList.toggle('panning',get('shape').value==='pan');
        get('pen').setAttribute('aria-pressed', String(!erase));
        get('eraser').setAttribute('aria-pressed', String(erase));
    }
    get('pen').onclick = () => {get('shape').value='';mode(false);};
    get('shape').onchange = get('ink').oninput = () => mode(false);
    get('eraser').onclick = () => {get('shape').value='';mode(true);};

    function paint(stroke, start = 0) {
        const {points, color} = stroke;
        const [x,y] = points[start];
        ctx.strokeStyle = color;
        ctx.lineWidth = color === 'white' ? 34 : 5;
        ctx.lineCap = ctx.lineJoin = 'round';
        ctx.beginPath();
        ctx.moveTo(x,y);
        for (let i=start; i<points.length; i++) ctx.lineTo(...points[i]);
        ctx.stroke();
    }
    function redraw() {
        ctx.fillStyle = 'white';
        ctx.fillRect(0,0,canvas.width,canvas.height);
        if(base) ctx.drawImage(background,0,0);
        for (const stroke of strokes.values()) paint(stroke);
    }
    redraw();

    function point(event) {
        const rect = canvas.getBoundingClientRect();
        return [Math.round((event.clientX - rect.left)*canvas.width/rect.width),
                Math.round((event.clientY - rect.top)*canvas.height/rect.height)];
    }
    function flush() {
        if (!active || !pending.length) return;
        send({type:'ink', id:active.id, color:active.color, points:pending});
        pending = [];
    }
    canvas.onpointerdown = e => {
        if (e.button !== 0 || active || pan) return;
        if(get('shape').value==='laser') return;
        canvas.setPointerCapture(e.pointerId);
        if(get('shape').value==='pan') {
            const view=get('paperView');
            pan={id:e.pointerId,x:e.clientX+view.scrollLeft,y:e.clientY+view.scrollTop};
            return;
        }
        const origin=point(e);
        active = {id:strokePrefix + (++sequence), color:erasing ? 'white' : get('ink').value, origin, points:[origin]};
        strokes.set(active.id,active);
        pending = [...active.points];
        paint(active);
        flush();
    };
    canvas.onpointermove = e => {
        if(pan?.id===e.pointerId) {
            get('paperView').scrollTo(pan.x-e.clientX,pan.y-e.clientY);
            return;
        }
        if(get('shape').value==='laser') {
            const [x,y]=point(e);
            laser(x,y);
            send({type:'laser',x,y});
            return;
        }
        if (!active || !canvas.hasPointerCapture(e.pointerId)) return;
        const p = point(e);
        if(get('shape').value) {
            const [x,y]=active.origin, dx=p[0]-x, dy=p[1]-y;
            active.points=get('shape').value==='circle' ? Array.from({length:101},(_,i)=>[
                x+dx*(1+Math.cos(i*Math.PI/50))/2,y+dy*(1+Math.sin(i*Math.PI/50))/2])
                :get('shape').value==='rect'?[[x,y],[p[0],y],p,[x,p[1]],[x,y]]:[[x,y],p];
            redraw();
            return;
        }
        active.points.push(p);
        paint(active,active.points.length-2);
        if (!pending.length) requestAnimationFrame(flush);
        pending.push(p);
    };
    canvas.onlostpointercapture = e => {
        if(pan?.id===e.pointerId) pan=null;
        if (!active) return;
        if(get('shape').value) {
            send({type:'undo',id:active.id});
            pending=active.points;
        }
        flush(); active = null; changed();
        send({type:'finished'});
    };
    get('undo').onclick = () => {
        const id = Array.from(strokes.keys()).reverse().find(key => key.startsWith(mine+':'));
        if (!id) return;
        strokes.delete(id);
        redraw();
        send({type:'undo', id});
        changed();
    };
    get('clear').onclick = () => {
        if (!confirm('Очистить доску у обоих участников?')) return;
        base=null;
        version++;
        strokes.clear();
        redraw();
        send({type:'clear'});
        changed();
    };
    get('save').onclick = () => {
        const link = document.createElement('a');
        link.download = 'Treaty.png';
        link.href = canvas.toDataURL();
        link.click();
    };
    function receive(data) {
        if(data.page!==page) return;
        if(teacher && data.replay) return;
        if(data.type==='laser' && Number.isFinite(data.x) && Number.isFinite(data.y)) return laser(data.x,data.y);
        if(data.type==='finished') return changed();
        if(data.type==='sheet') {
            if(data.reset) incoming='';
            if(typeof data.part!=='string'||incoming.length>4000000) return;
            incoming+=data.part;
            if(data.end && incoming.startsWith('data:image/jpeg;base64,')) {
                const image=new Image(), revision=++version;
                if (!data.replay) strokes.clear();
                image.onload=()=>{
                    if(version!==revision || image.width!==1600 || image.height!==900) return;
                    base=image.src;
                    background.getContext('2d').drawImage(image,0,0);
                    redraw();
                    if(!data.replay) changed();
                };
                image.src=incoming;
                incoming='';
            }
            return;
        }
        if (data.type === 'sync') {
            if(teacher) return;
            version++;
            base=null;
            strokes.clear();
            active=null;
            pending=[];
            return redraw();
        }
        if (data.type === 'board-open') return show(true);
        if (data.type === 'clear') {
            changed();
            version++;
            base=null;
            strokes.clear();
            active = null;
            return redraw();
        }
        const {id, color, points} = data;
        if (typeof id !== 'string' || !(id.startsWith(other+':') ||
                (data.replay && id.startsWith(mine+':')))) return;
        if (data.type === 'undo') {
            changed();
            strokes.delete(id);
            return redraw();
        }
        if (data.type !== 'ink' || !Array.isArray(points) || !points.length ||
            !points.every(p => Array.isArray(p) && p.length === 2 && p.every(Number.isFinite)) ||
            !/^(white|#[0-9a-f]{6})$/i.test(color)) return;
        const stroke = strokes.get(id) || {id,color,points:[]};
        const start = Math.max(0,stroke.points.length-1);
        stroke.points.push(...points);
        strokes.set(id,stroke);
        paint(stroke,start);
        if (panel.hidden && !start && !data.replay) notify('Собеседник рисует на доске');
    }
    function sync() {
        send({type:'sync'});
        transmit(true);
        if (!panel.hidden) send({type:'board-open'});
        for (const stroke of strokes.values()) {
            for (let i=0; i<stroke.points.length; i+=500) {
                send({type:'ink', id:stroke.id, color:stroke.color, replay:true,
                      points:stroke.points.slice(i,i+500)});
            }
        }
    }
    async function load(id,url) {
        const revision=++version;
        page=id;
        active=null; pan=null; pending=[]; incoming=''; strokes.clear(); base=null;
        redraw();
        if(url) {
            const image=new Image();
            image.src=url;
            await image.decode();
            if(revision!==version) return;
            background.getContext('2d').drawImage(image,0,0);
            base=background.toDataURL('image/jpeg',.94);
            redraw();
        }
    }
    return {receive, sync, load, show, hide:() => show(false)};
}
