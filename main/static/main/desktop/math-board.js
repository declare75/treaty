// Only arithmetic and explicitly supported functions. No dynamically evaluated JS.
function expression(source) {
    const text=source.toLowerCase().replace(/\s/g,'').replace(/^y=/,'').replace(/²/g,'^2').replace(/π/g,'pi');
    const tokens=text.match(/(?:\d+\.?\d*|\.\d+)|sin|cos|tan|sqrt|abs|log|exp|pi|x|[()+*/^-]/g);
    if (!tokens || tokens.join('')!==text || tokens.length>100) throw Error();
    const functions={sin:Math.sin,cos:Math.cos,tan:Math.tan,sqrt:Math.sqrt,abs:Math.abs,log:Math.log,exp:Math.exp};
    const priority={'+':1,'-':1,'*':2,'/':2,'^':3};
    let index=0;
    function parse(min=1) {
        const token=tokens[index++];
        let left;
        if (token==='x') left=x=>x;
        else if (token==='pi') left=()=>Math.PI;
        else if (Number.isFinite(Number(token))) left=()=>Number(token);
        else if (token==='-') {
            const value=parse(3);
            left=x=>-value(x);
        } else if (token==='(' || functions[token]) {
            if (token!=='(' && tokens[index++]!=='(') throw Error();
            const arg=parse();
            if (tokens[index++]!==')') throw Error();
            left=token==='('?arg:x=>functions[token](arg(x));
        } else throw Error();
        while (priority[tokens[index]]>=min) {
            const op=tokens[index++], prev=left, right=parse(priority[op]+(op==='^'?0:1));
            left=x=>{
                const a=prev(x), b=right(x);
                return op==='+'?a+b:op==='-'?a-b:op==='*'?a*b:op==='/'?a/b:a**b;
            };
        }
        return left;
    }
    const result=parse();
    if (index!==tokens.length) throw Error();
    return result;
}

function graph(ctx,source) {
    const fn=expression(source);
    ctx.fillStyle='#fff';
    ctx.fillRect(0,0,1600,900);
    ctx.font='20px sans-serif';
    ctx.fillStyle='#52628b';
    for(let i=-16;i<=16;i++) {
        ctx.beginPath();
        ctx.strokeStyle=i===0?'#344567':'#dae2f3';
        ctx.lineWidth=i===0?3:1;
        ctx.moveTo(800+50*i,0);ctx.lineTo(800+50*i,900);
        ctx.moveTo(0,450+50*i);ctx.lineTo(1600,450+50*i);
        ctx.stroke();
        if(i%2===0) ctx.fillText(String(i),795+50*i,478);
        if(i && i%2===0) ctx.fillText(String(-i),810,457+50*i);
    }
    ctx.beginPath();
    ctx.lineWidth=5;
    ctx.strokeStyle='#3956db';
    let prev=NaN;
    for(let i=0;i<1600;i++) {
        const y=450-50*fn((i-800)/50);
        if(Number.isFinite(y)) {
            if(Math.abs(y-prev)<600) ctx.lineTo(i,y);
            else ctx.moveTo(i,y);
        }
        prev=y;
    }
    ctx.stroke();
    ctx.font='32px sans-serif';
    ctx.fillText('y = '+source.replace(/^y=/,''),30,50,720);
}

async function formula(source) {
    if(!window.MathJax?.tex2svgPromise) {
        window.MathJax={startup:{typeset:false},svg:{fontCache:'none'},tex:{packages:['base','ams']}};
        await new Promise((resolve,reject)=>{
            const script=document.createElement('script');
            script.src='/static/main/desktop/tex-svg.js';
            script.onload=resolve;
            script.onerror=reject;
            document.head.append(script);
        });
        await window.MathJax.startup.promise;
    }
    const svg=(await window.MathJax.tex2svgPromise(source)).querySelector('svg');
    if(!svg || svg.querySelector('[data-mjx-error]')) throw Error();
    const [, , w,h]=svg.getAttribute('viewBox').split(/\s+/).map(Number);
    const ratio=Math.min(1450/w,320/h,0.06);
    svg.setAttribute('width',w*ratio);
    svg.setAttribute('height',h*ratio);
    svg.setAttribute('color','#172344');
    const image=new Image();
    image.src='data:image/svg+xml;charset=utf-8,'+encodeURIComponent(new XMLSerializer().serializeToString(svg));
    await image.decode();
    return image;
}

export function boardExtras(canvas,commit,notify) {
    const $=id=>document.getElementById(id);
    const ctx=canvas.getContext('2d');
    let top=40;
    $('sheet').onchange=async e=>{
        const file=e.target.files[0];
        if(!file) return;
        e.target.value='';
        if(file.size>10000000 || !['image/png','image/jpeg','image/webp'].includes(file.type))
            return notify('Выберите PNG, JPG или WebP до 10 МБ');
        try {
            const img=await createImageBitmap(file);
            const scale=Math.min(1600/img.width,900/img.height);
            ctx.fillStyle='white';ctx.fillRect(0,0,1600,900);
            ctx.drawImage(img,(1600-img.width*scale)/2,(900-img.height*scale)/2,img.width*scale,img.height*scale);
            img.close();
            top=40;
            commit();
        } catch { notify('Не удалось прочитать изображение'); }
    };
    $('mathTools').onclick=()=>$('mathDialog').showModal();
    $('mathKind').onchange=e=>{
        $('expression').placeholder={text:'Условие задачи',formula:'\\frac{a}{b} + x^2',graph:'x^2 - 4 или sin(x)'}[e.target.value];
        $('expression').value='';
    };
    $('mathForm').onsubmit=async e=>{
        e.preventDefault();
        const text=$('expression').value.trim();
        $('mathError').textContent='';
        try {
            if ($('mathKind').value==='graph') {
                graph(ctx,text);
                top=86;
            }
            else if ($('mathKind').value==='formula') {
                const image=await formula(text);
                if(top+image.height>880) top=40;
                ctx.drawImage(image,45,top);
                top+=image.height+22;
            } else {
                ctx.fillStyle=$('ink').value;
                ctx.font='34px Manrope, sans-serif';
                for(const line of text.split('\n')) {
                    for(const part of line.match(/.{1,78}/g)||[]) {
                        if(top>830) top=40;
                        ctx.fillText(part,45,top+34,1500);
                        top+=50;
                    }
                }
            }
            commit();
            $('mathDialog').close();
        } catch { $('mathError').textContent='Проверьте формулу. Умножение записывается через *.'; }
    };
    if ($('writeNotes')) {
        $('writeNotes').onclick=()=>$('notesDialog').showModal();
        $('saveNotes').onsubmit=async e=>{
            e.preventDefault();
            const form=e.target, body=new FormData(form);
            body.set('drawing',await new Promise(resolve=>canvas.toBlob(resolve)),'board.png');
            try {
                const res=await fetch(form.action,{method:'POST',body});
                if(!(await res.json()).success) throw Error();
                $('notesDialog').close();
                notify('Конспект сохранён в кабинете');
            } catch { alert('Не удалось сохранить конспект'); }
        };
    }
}
