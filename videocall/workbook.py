"""Private workbooks for the two participants in a lesson."""
from io import BytesIO
import threading

from asgiref.sync import async_to_sync
from channels.layers import get_channel_layer
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import F
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import get_object_or_404
from django.views.decorators.cache import never_cache
from django.views.decorators.http import require_http_methods
from PIL import Image, ImageOps
import pypdfium2 as pdfium

from chat.models import BoardPage, Lesson
from chat.study import mine

PDF_LOCK = threading.Lock()
LIMIT = 24


def jpeg(image):
    frame = Image.new("RGB",(1600,900),"white")
    image = ImageOps.contain(image,(1600,900))
    frame.paste(image,((1600-image.width)//2,(900-image.height)//2))
    buffer = BytesIO()
    frame.save(buffer,"JPEG",quality=95)
    return buffer.getvalue()


def render_document(file):
    if not file or file.size>10*1024*1024:
        raise ValueError
    with PDF_LOCK, pdfium.PdfDocument(file.read()) as doc:
        if not 1<=len(doc)<=12:
            raise ValueError
        pages = []
        for i in range(len(doc)):
            page = doc[i]
            width,height = page.get_size()
            if not (1<=width<=30000 and 1<=height<=30000):
                raise ValueError
            bitmap = page.render(scale=min(1600/width,900/height))
            pages.append(jpeg(bitmap.to_pil()))
            bitmap.close()
            page.close()
        return pages


def broadcast(lesson,kind,**data):
    channel = "videocall_"+lesson.call_link.split("roomID=")[-1]
    transaction.on_commit(lambda:async_to_sync(get_channel_layer().group_send)(
        channel,{"type":"room.work","data":{"kind":kind,**data}}),robust=True)


@login_required
@never_cache
def picture(request,pk):
    page = get_object_or_404(BoardPage,pk=pk,lesson__in=mine(request.user).filter(
        status__in=["in_progress","completed"]))
    if not page.picture:
        raise Http404
    return HttpResponse(bytes(page.picture),content_type="image/jpeg")


@login_required
@never_cache
@require_http_methods(["GET","POST"])
def workbook(request,pk):
    user = request.user
    lesson = get_object_or_404(mine(user),pk=pk,status="in_progress")
    data = request.POST
    action = data.get("action") if request.method=="POST" else "read"
    teacher = lesson.teacher_id == user.pk
    if action not in ("read","init","solution") and not teacher:
        raise Http404
    if action=="pdf":
        try:
            images = render_document(request.FILES.get("pdf"))
        except (ValueError,RuntimeError,OSError,pdfium.PdfiumError):
            return JsonResponse({"error":"Нужен PDF без пароля, не более 12 страниц и 10 МБ."},status=400)
    if action=="save":
        file = request.FILES.get("image")
        try:
            if not file or file.size>5000000:
                raise ValueError
            with Image.open(file) as im:
                if im.size!=(1600,900) or im.format!="PNG":
                    raise ValueError
                content = jpeg(im)
        except (OSError,ValueError,Image.DecompressionBombError):
            return JsonResponse({"error":"Не удалось сохранить снимок."},status=400)
    with transaction.atomic():
        if action != "read":
            lesson = get_object_or_404(Lesson.objects.select_for_update(),pk=pk,status="in_progress")
        pages = lesson.pages
        if action=="init" and not pages.exists():
            pages.create(title="Доска 1",active=True)
        if action in ("new","pdf","select"):
            count = pages.count()
            if action!="select" and count+(len(images) if action=="pdf" else 1)>LIMIT:
                return JsonResponse({"error":"Максимум 24 доски на урок."},status=400)
            pages.update(active=False)
            if action=="select":
                ref = data.get("page","")
                if not ref.isdecimal() or len(ref)>18:
                    raise Http404
                page = get_object_or_404(pages,pk=ref)
                pages.filter(pk=page.pk).update(active=True)
            elif action=="new":
                pages.create(title=f"Доска {count+1}",active=True)
            else:
                for n,image in enumerate(images):
                    pages.create(title=f"{request.FILES['pdf'].name[:70]} · {n+1}",active=n==0,
                                 picture=image,version=1)
            broadcast(lesson,"page")
        elif action in ("save","problem","solution","hint"):
            # A student may still be typing when the teacher turns the page.
            ref = data.get("page","")
            if not ref.isdecimal() or len(ref)>18:
                raise Http404
            page = pages.defer("picture").filter(pk=ref).first()
            if not page or (not page.active and action!="solution"):
                return JsonResponse({"error":"Доска уже переключена."},status=409)
            if action=="save":
                if str(page.version)!=data.get("version"):
                    return JsonResponse({"error":"Доска изменилась в другой вкладке. Обновите страницу."},status=409)
                pages.filter(pk=page.pk).update(picture=content,version=F("version")+1)
                return JsonResponse({"version":page.version+1})
            if action=="solution" and teacher:
                raise Http404
            text = data.get("text","")[:8000]
            pages.filter(pk=page.pk).update(**{action:text})
            broadcast(lesson,"text",page=page.pk,field=action,text=text)
            return JsonResponse({"ok":True})
        elif action not in ("init","read"):
            raise Http404
        return JsonResponse({"pages":list(pages.values("id","title","active","version","problem","solution","hint"))})
