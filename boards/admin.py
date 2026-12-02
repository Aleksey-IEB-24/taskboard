from django.contrib import admin
from .models import Board, BoardMember, BoardColumn, Task, TaskHistory

# Пока панель только для просмотра: запись через services.py сохраняет историю.
class ReadOnlyAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False
    def has_change_permission(self, request, obj=None):
        return False
    def has_delete_permission(self, request, obj=None):
        return False
    def has_view_permission(self, request, obj=None):
        return request.user.is_active and request.user.is_superuser

for model in [Board, BoardMember, BoardColumn, Task, TaskHistory]:
    admin.site.register(model, ReadOnlyAdmin)
