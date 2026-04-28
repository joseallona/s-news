import json

from django.contrib import admin, messages
from django.utils.html import format_html
from unfold.admin import ModelAdmin

from .models import ScrapeJob, APIKey


@admin.register(ScrapeJob)
class ScrapeJobAdmin(ModelAdmin):
    list_display = ['source', 'status_badge', 'articles_found', 'duplicates_found', 'duration', 'started_at']
    list_filter = ['status', 'source__topics']
    readonly_fields = ['source', 'status', 'started_at', 'finished_at',
                       'articles_found', 'duplicates_found', 'errors_display', 'created_at']
    fields = ['source', 'status', 'articles_found', 'duplicates_found',
              'started_at', 'finished_at', 'errors_display', 'created_at']

    def has_add_permission(self, request):
        return False

    def status_badge(self, obj):
        colors = {
            ScrapeJob.Status.COMPLETED: '#2e7d32',
            ScrapeJob.Status.RUNNING: '#1565c0',
            ScrapeJob.Status.FAILED: '#c62828',
            ScrapeJob.Status.PENDING: '#757575',
        }
        color = colors.get(obj.status, '#000')
        return format_html(
            '<span style="color:{};font-weight:bold">{}</span>',
            color, obj.get_status_display(),
        )
    status_badge.short_description = 'Estado'

    def duration(self, obj):
        if obj.started_at and obj.finished_at:
            secs = int((obj.finished_at - obj.started_at).total_seconds())
            if secs < 60:
                return f'{secs}s'
            return f'{secs // 60}m {secs % 60}s'
        if obj.status == ScrapeJob.Status.RUNNING:
            return '⏳ en curso'
        return '—'
    duration.short_description = 'Duración'

    def errors_display(self, obj):
        if not obj.errors:
            return format_html('<span style="color:#2e7d32">Sin errores</span>')
        text = '\n'.join(str(e) for e in obj.errors[:10])
        return format_html(
            '<pre style="color:#c62828;white-space:pre-wrap;max-height:200px;overflow-y:auto">{}</pre>',
            text,
        )
    errors_display.short_description = 'Errores'


@admin.register(APIKey)
class APIKeyAdmin(ModelAdmin):
    list_display = ['name', 'active', 'last_used_at', 'created_at']
    list_filter = ['active']
    readonly_fields = ['key_hash', 'last_used_at', 'created_at']
    fields = ['name', 'active', 'key_hash', 'last_used_at', 'created_at']

    def save_model(self, request, obj, form, change):
        if not change:
            instance, raw_key = APIKey.generate(obj.name)
            obj.pk = instance.pk
            obj.key_hash = instance.key_hash
            messages.warning(
                request,
                f'Clave API generada para "{instance.name}". '
                f'Cópiela ahora — no se mostrará de nuevo: {raw_key}',
            )
            # Do not call super() — generate() already persisted the record
        else:
            super().save_model(request, obj, form, change)
