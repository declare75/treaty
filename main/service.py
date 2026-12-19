from asgiref.sync import async_to_sync
from channels.generic.websocket import JsonWebsocketConsumer
from channels.layers import get_channel_layer
from django import forms
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.validators import FileExtensionValidator
from django.db import transaction
from django.db.models import Q
from django.http import Http404,JsonResponse
from django.shortcuts import get_object_or_404,redirect,render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from chat.models import TeacherRequest,Ticket,Reply,Lesson
from .models import CustomUser
from .office import allowed,record


class ApplicationForm(forms.ModelForm):
    document=forms.FileField(label="Документ об образовании · PDF, JPG или PNG до 8 МБ",
        widget=forms.FileInput(attrs={"accept":".pdf,.jpg,.jpeg,.png"}),
        validators=[FileExtensionValidator(["pdf","jpg","jpeg","png"])])

    class Meta:
        model=TeacherRequest
        fields=["subject","education","experience","document"]
        labels={"subject":"Предмет","education":"Образование","experience":"Опыт преподавания"}

    def clean_document(self):
        file=self.cleaned_data["document"]
        if file.size>8*1024*1024:
            raise forms.ValidationError("Файл больше 8 МБ.")
        return file


@login_required
@transaction.atomic
def application(request):
    user=CustomUser.objects.select_for_update().get(pk=request.user.pk)
    item=TeacherRequest.objects.filter(user=user).first()
    form=ApplicationForm(request.POST or None,request.FILES or None,instance=item)
    if request.method=="POST":
        if user.verified or (item and item.status!="rejected"):
            raise Http404
        if form.is_valid():
            saved=form.save(commit=False)
            saved.user=user
            saved.status="pending"
            saved.reason=""
            saved.save()
            return redirect("apply")
    return render(request,"desktop/application.html",{"item":item,"form":form})


def accessible(user):
    return Ticket.objects.all() if allowed(user,"support") else Ticket.objects.filter(author=user)


def payload(reply):
    return {"id":reply.pk,"sender":reply.sender_id,"name":reply.sender.get_display_name(),
            "text":reply.text,"time":timezone.localtime(reply.created).strftime("%d.%m %H:%M")}


class SupportSocket(JsonWebsocketConsumer):
    groups=None

    def connect(self):
        user=self.scope["user"]
        pk=self.scope["url_route"]["kwargs"]["pk"]
        if not user.is_authenticated or pk>=2**63 or not accessible(user).filter(pk=pk).exists():
            return self.close(4403)
        self.groups=[f"ticket.{pk}",f"session.{self.scope['session'].session_key}"]
        for group in self.groups:
            async_to_sync(self.channel_layer.group_add)(group,self.channel_name)
        self.accept()
        for reply in Reply.objects.filter(ticket_id=pk).select_related("sender").order_by("-pk")[:50][::-1]:
            self.send_json(payload(reply))

    def ticket_event(self,event):
        self.send_json(event["data"])

    def session_closed(self,event):
        self.close(4401)

    def disconnect(self,code):
        for group in self.groups or []:
            async_to_sync(self.channel_layer.group_discard)(group,self.channel_name)


@login_required
@never_cache
@transaction.atomic
def support(request,pk=None):
    user=request.user
    staff=allowed(user,"support")
    ticket=get_object_or_404(accessible(user).select_for_update(),pk=pk) if pk else None
    if request.method=="POST":
        data=request.POST
        text=data.get("text","").strip()[:4000]
        if ticket and data.get("action") in ("close","open"):
            ticket.closed=data["action"]=="close"
            ticket.save()
            if staff:
                record(user,("Закрыто" if ticket.closed else "Открыто")+f" обращение №{pk}",ticket.author)
            event={"closed":ticket.closed}
        else:
            if not text or (ticket and ticket.closed):
                raise Http404
            if not ticket:
                subject=data.get("subject","").strip()[:150]
                if not subject:
                    raise Http404
                lesson=target=None
                for key in ("lesson","target"):
                    ref=data.get(key,"")
                    if ref and (not ref.isdecimal() or len(ref)>18):
                        raise Http404
                if data.get("lesson"):
                    lesson=get_object_or_404(Lesson.objects.filter(Q(student=user)|Q(teacher=user)),pk=data["lesson"])
                if data.get("target"):
                    target=get_object_or_404(CustomUser.objects.exclude(pk=user.pk),pk=data["target"])
                ticket=Ticket.objects.create(author=user,subject=subject,lesson=lesson,target=target)
            reply=Reply.objects.create(ticket=ticket,sender=user,text=text)
            ticket.save(update_fields=["updated"])
            if staff and ticket.author_id!=user.pk:
                record(user,f"Ответ в обращении №{pk}",ticket.author)
            event=payload(reply)
        transaction.on_commit(lambda:async_to_sync(get_channel_layer().group_send)(
            f"ticket.{ticket.pk}",{"type":"ticket.event","data":event}),robust=True)
        if request.headers.get("Accept")=="application/json":
            return JsonResponse(event)
        return redirect("ticket",ticket.pk)
    target=None
    ref=request.GET.get("target","")
    if ref.isdecimal() and len(ref)<19:
        target=CustomUser.objects.exclude(pk=user.pk).filter(pk=ref).first()
    return render(request,"desktop/support.html",{"ticket":ticket,"staff":staff,"target":target,
        "threads":user.tickets.order_by("-updated"),"lessons":Lesson.objects.filter(
            Q(student=user)|Q(teacher=user)).order_by("-date_time"),
        "replies":ticket.replies.select_related("sender").order_by("pk") if ticket else []})
