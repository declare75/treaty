from django.contrib import admin
from .models import Lesson, Hold, Operation
from .billing import settle


@admin.register(Lesson)
class LessonAdmin(admin.ModelAdmin):
    list_display = ('topic', 'date_time', 'duration', 'student', 'teacher')
    list_filter = ('date_time', 'teacher', 'student')
    search_fields = ('topic', 'teacher__email', 'student__email')


@admin.register(Hold)
class HoldAdmin(admin.ModelAdmin):
    list_display = ("lesson","amount","status","release_at")
    list_filter = ("status",)
    readonly_fields = ("lesson","package","amount","status","dispute","release_at")
    actions = ("return_payment","resolve")

    @admin.action(description="Спор: возврат ученику")
    def return_payment(self, request, queryset):
        if self.has_change_permission(request):
            for pk in queryset.values_list("pk",flat=True):
                settle(pk,"refund")

    @admin.action(description="Спор: зачислить преподавателю")
    def resolve(self, request, queryset):
        if self.has_change_permission(request):
            for pk in queryset.values_list("pk",flat=True):
                settle(pk,"release")

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Operation)
class OperationAdmin(admin.ModelAdmin):
    list_display = ("pk","user","kind","amount","status","created")
    list_filter = ("kind","status")
    def has_change_permission(self, request, obj=None):
        return False
    has_delete_permission = has_change_permission
    has_add_permission = has_change_permission
