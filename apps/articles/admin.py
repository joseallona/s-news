import json

from django.contrib import admin, messages
from django.contrib.admin import SimpleListFilter
from django.http import JsonResponse
from django.urls import path
from django.utils.html import format_html, mark_safe
from unfold.admin import ModelAdmin

from .models import Article


class RewriteScoreFilter(SimpleListFilter):
    title = 'Puntuación de reescritura'
    parameter_name = 'rewrite_score'

    def lookups(self, request, model_admin):
        return [
            ('has_score',  'Con puntuación'),
            ('no_score',   'Sin puntuación'),
            ('good',       'Buena (0.3 – 0.92)'),
            ('too_similar','Demasiado similar (> 0.92)'),
            ('too_different','Demasiado diferente (< 0.3)'),
        ]

    def queryset(self, request, queryset):
        v = self.value()
        if v == 'has_score':
            return queryset.exclude(rewrite_score=None)
        if v == 'no_score':
            return queryset.filter(rewrite_score=None)
        if v == 'good':
            return queryset.filter(rewrite_score__gte=0.3, rewrite_score__lte=0.92)
        if v == 'too_similar':
            return queryset.filter(rewrite_score__gt=0.92)
        if v == 'too_different':
            return queryset.filter(rewrite_score__lt=0.3)
        return queryset


class StatusFilter(SimpleListFilter):
    title = 'Cola de revisión'
    parameter_name = 'queue'

    def lookups(self, request, model_admin):
        return [
            ('pending_review', 'Pendiente de revisión'),
            ('failed_rewrite', 'Reescritura fallida'),
            ('needs_attention', 'Requiere atención (ambos)'),
        ]

    def queryset(self, request, queryset):
        if self.value() == 'pending_review':
            return queryset.filter(status=Article.Status.PENDING_REVIEW)
        if self.value() == 'failed_rewrite':
            return queryset.filter(rewrite_status=Article.RewriteStatus.FAILED)
        if self.value() == 'needs_attention':
            return queryset.filter(
                status=Article.Status.PENDING_REVIEW
            ) | queryset.filter(
                rewrite_status=Article.RewriteStatus.FAILED
            )
        return queryset


@admin.register(Article)
class ArticleAdmin(ModelAdmin):
    change_list_template = 'admin/articles/article/change_list.html'

    list_display = [
        'title_short', 'author', 'source', 'topic',
        'status_badge', 'relevance_score',
        'rewrite_badge', 'rewrite_score',
        'pin_badge', 'word_count', 'published_at',
    ]
    list_filter = [StatusFilter, RewriteScoreFilter, 'status', 'rewrite_status', 'geo_relevant', 'topic', 'source']
    search_fields = ['title', 'url']
    date_hierarchy = 'published_at'
    readonly_fields = [
        'url', 'url_hash', 'canonical_url', 'scraped_at', 'relevance_score',
        'word_count', 'reading_time_display',
        'minhash_signature', 'canonical',
        'rewrite_score', 'rewrite_verified',
        'content_diff', 'verification_display',
        'images_display', 'tags_display',
    ]
    fieldsets = (
        (None, {'fields': (
            'title', 'author', 'section',
            'url', 'url_hash', 'canonical_url',
            'source', 'topic', 'published_at', 'scraped_at',
        )}),
        ('Métricas', {'fields': ('relevance_score', 'status', 'word_count', 'reading_time_display')}),
        ('Fijar artículo', {'fields': ('pin_order', 'pinned_until'), 'description': 'Pin order: número menor = posición más alta. Dejar vacío para no fijar.'}),
        ('Taxonomía', {'fields': ('tags_display',)}),
        ('Imágenes', {'fields': ('images_display',)}),
        ('Contenido', {'fields': ('content_diff', 'summary')}),
        ('Reescritura', {'fields': (
            'rewrite_status', 'rewrite_score', 'rewrite_verified', 'verification_display',
        )}),
        ('Deduplicación', {'fields': ('canonical',), 'classes': ('collapse',)}),
    )
    actions = ['approve', 'reject', 'queue_rewrite', 'approve_rewrite', 'pin_1h', 'pin_custom', 'unpin']

    # --- list display ---

    def title_short(self, obj):
        return obj.title[:70] + '…' if len(obj.title) > 70 else obj.title
    title_short.short_description = 'Título'

    def status_badge(self, obj):
        colors = {
            Article.Status.PUBLISHED: '#2e7d32',
            Article.Status.PENDING_REVIEW: '#e65100',
            Article.Status.DUPLICATE: '#757575',
            Article.Status.REJECTED: '#c62828',
        }
        color = colors.get(obj.status, '#000')
        return format_html('<span style="color:{};font-weight:bold">{}</span>', color, obj.get_status_display())
    status_badge.short_description = 'Estado'

    def rewrite_badge(self, obj):
        labels = {
            Article.RewriteStatus.APPROVED:   ('✅', 'Aprobado'),
            Article.RewriteStatus.FAILED:      ('❌', 'Falló la verificación'),
            Article.RewriteStatus.PROCESSING:  ('⏳', 'Procesando…'),
            Article.RewriteStatus.PENDING:     ('🕐', 'En cola'),
            Article.RewriteStatus.SKIPPED:     ('—',  'Omitido'),
        }
        icon, tip = labels.get(obj.rewrite_status, ('?', obj.rewrite_status))
        return format_html('<span title="{}" style="cursor:default">{}</span>', tip, icon)
    rewrite_badge.short_description = 'Reescritura'

    def pin_badge(self, obj):
        from django.utils import timezone
        if obj.pin_order is None:
            return '—'
        now = timezone.now()
        if obj.pinned_until and obj.pinned_until < now:
            return format_html('<span style="color:#9ca3af" title="Pin expirado">📌 #{}</span>', obj.pin_order)
        return format_html('<span style="color:#d97706;font-weight:bold" title="Fijado">📌 #{}</span>', obj.pin_order)
    pin_badge.short_description = 'Pin'

    def reading_time_display(self, obj):
        return f"{obj.reading_time} min de lectura"
    reading_time_display.short_description = 'Tiempo de lectura'

    def tags_display(self, obj):
        if not obj.tags:
            return '—'
        return mark_safe(' '.join(
            f'<span style="display:inline-block;background:#e0e7ff;border-radius:4px;'
            f'padding:1px 8px;margin:2px;font-size:12px">{t}</span>'
            for t in obj.tags
        ))
    tags_display.short_description = 'Etiquetas'

    def images_display(self, obj):
        if not obj.images:
            return format_html('<em style="color:#999">Sin imágenes</em>')
        parts = []
        for img in obj.images[:8]:
            url = img.get('url', '')
            caption = img.get('caption') or img.get('alt') or ''
            parts.append(format_html(
                '<div style="display:inline-block;margin:4px;vertical-align:top;max-width:180px">'
                '<img src="{}" style="max-width:180px;max-height:120px;object-fit:cover;'
                'border-radius:4px;display:block" onerror="this.style.display=\'none\'">'
                '<p style="margin:2px 0 0;font-size:11px;color:#666;word-break:break-word">{}</p>'
                '</div>',
                url, caption[:80] if caption else '',
            ))
        return mark_safe(''.join(str(p) for p in parts))
    images_display.short_description = 'Imágenes'

    # --- detail view ---

    def content_diff(self, obj):
        col_style = (
            'padding:12px;border-radius:4px;font-size:13px;line-height:1.6;'
            'white-space:pre-wrap;overflow-y:auto;max-height:500px;'
        )
        original = format_html(
            '<div style="{}background:#f9f9f9;border:1px solid #ddd">{}</div>',
            col_style, obj.content_original,
        )
        if obj.content_rewritten:
            rewritten = format_html(
                '<div style="{}background:#f0f7f0;border:1px solid #c8e6c9">{}</div>',
                col_style, obj.content_rewritten,
            )
            rewrite_label = format_html(
                '<p style="margin:0 0 6px;font-weight:bold;color:#2e7d32">✅ Reescrito</p>'
            )
        else:
            rewritten = format_html(
                '<div style="{}background:#fff8e1;border:1px solid #ffe082;color:#999;'
                'display:flex;align-items:center;justify-content:center">'
                '<em>Reescritura pendiente…</em></div>',
                col_style,
            )
            rewrite_label = format_html(
                '<p style="margin:0 0 6px;font-weight:bold;color:#999">⏳ Pendiente</p>'
            )

        return mark_safe(
            '<div style="display:grid;grid-template-columns:1fr 1fr;gap:16px;width:100%">'
            f'<div><p style="margin:0 0 6px;font-weight:bold;color:#555">📄 Original</p>{original}</div>'
            f'<div>{rewrite_label}{rewritten}</div>'
            '</div>'
        )
    content_diff.short_description = 'Contenido'

    def verification_display(self, obj):
        if not obj.rewrite_diff_json:
            if obj.rewrite_status == Article.RewriteStatus.APPROVED:
                return format_html('<span style="color:#2e7d32">✅ Verificación superada</span>')
            return '—'

        d = obj.rewrite_diff_json
        parts = []
        if 'error' in d:
            parts.append(format_html('<li><strong>Error:</strong> {}</li>', d['error']))
        if 'missing_entities' in d:
            parts.append(format_html('<li><strong>Entidades faltantes:</strong> {}</li>', ', '.join(d['missing_entities'])))
        if 'missing_quotes' in d:
            parts.append(format_html('<li><strong>Citas faltantes ({}):</strong> {}</li>',
                len(d['missing_quotes']), d['missing_quotes'][0][:80] if d['missing_quotes'] else ''))
        if 'similarity' in d:
            s = d['similarity']
            parts.append(format_html('<li><strong>Similitud fuera de rango:</strong> {} (esperado: {})</li>', s['score'], s['expected']))

        if not parts:
            return format_html('<pre>{}</pre>', json.dumps(d, ensure_ascii=False, indent=2))

        return format_html(
            '<ul style="color:#c62828;margin:0;padding-left:16px">{}</ul>',
            mark_safe(''.join(str(p) for p in parts)),
        )
    verification_display.short_description = 'Resultado de verificación'

    def get_urls(self):
        return [
            path('stats/', self.admin_site.admin_view(self.stats_view), name='article_stats'),
            path('row-status/', self.admin_site.admin_view(self.row_status_view), name='article_row_status'),
            path('system-status/', self.admin_site.admin_view(self.system_status_view), name='article_system_status'),
        ] + super().get_urls()

    def stats_view(self, request):
        return JsonResponse({
            'total':           Article.objects.count(),
            'published':       Article.objects.filter(status=Article.Status.PUBLISHED).count(),
            'pending_review':  Article.objects.filter(status=Article.Status.PENDING_REVIEW).count(),
            'rewritten':       Article.objects.filter(rewrite_status=Article.RewriteStatus.APPROVED).count(),
            'rewrite_pending': Article.objects.filter(rewrite_status__in=[
                Article.RewriteStatus.PENDING, Article.RewriteStatus.PROCESSING,
            ]).count(),
        })

    def row_status_view(self, request):
        raw = request.GET.get('ids', '')
        try:
            ids = [int(i) for i in raw.split(',') if i.strip()]
        except ValueError:
            return JsonResponse({'updates': []})
        rows = Article.objects.filter(pk__in=ids).values('id', 'rewrite_status')
        return JsonResponse({'updates': list(rows)})

    def system_status_view(self, request):
        import redis as redis_lib
        from django.conf import settings
        from urllib.parse import urlparse
        from django.utils import timezone
        from datetime import timedelta

        # --- Active: articles currently being rewritten ---
        processing = list(
            Article.objects.filter(rewrite_status=Article.RewriteStatus.PROCESSING)
            .values('id', 'title')[:10]
        )

        # --- Active: scrape jobs running ---
        from apps.jobs.models import ScrapeJob
        running_jobs = list(
            ScrapeJob.objects.filter(status=ScrapeJob.Status.RUNNING)
            .select_related('source')
            .values('id', 'source__name', 'started_at')[:5]
        )

        # --- Queue depths from Redis ---
        queues = {'rewrite': 0, 'celery': 0}
        try:
            p = urlparse(settings.CELERY_BROKER_URL)
            r = redis_lib.Redis(host=p.hostname, port=p.port or 6379, db=int((p.path or '/0').lstrip('/') or 0))
            queues['rewrite'] = r.llen('rewrite')
            queues['celery'] = r.llen('celery')
        except Exception:
            pass

        # --- Recent completions (last 5 min) ---
        recent = []
        try:
            from django_celery_results.models import TaskResult
            cutoff = timezone.now() - timedelta(minutes=5)
            _task_labels = {
                'tasks.rewrite.rewrite_article': ('✅', 'Reescritura completada'),
                'tasks.dedup.semantic_dedup': ('🔍', 'Dedup semántico'),
                'tasks.scrape.scrape_source': ('📰', 'Scraping completado'),
                'tasks.discover.generate_ontology_and_discover': ('🧠', 'Ontología generada'),
            }
            results = TaskResult.objects.filter(
                date_done__gte=cutoff
            ).order_by('-date_done')[:8]
            for r in results:
                icon, label = _task_labels.get(r.task_name, ('⚙️', r.task_name.split('.')[-1]))
                delta = timezone.now() - r.date_done
                secs = int(delta.total_seconds())
                elapsed = f"{secs}s" if secs < 60 else f"{secs // 60}m {secs % 60}s"
                recent.append({
                    'icon': icon,
                    'label': label,
                    'status': r.status,
                    'elapsed': elapsed,
                    'task_name': r.task_name,
                })
        except Exception:
            pass

        return JsonResponse({
            'processing': processing,
            'running_jobs': [
                {
                    'id': j['id'],
                    'source': j['source__name'],
                    'since': j['started_at'].strftime('%H:%M:%S') if j['started_at'] else '—',
                }
                for j in running_jobs
            ],
            'queues': queues,
            'recent': recent,
        })

    def changelist_view(self, request, extra_context=None):
        extra_context = extra_context or {}
        extra_context['stats'] = {
            'total':          Article.objects.count(),
            'published':      Article.objects.filter(status=Article.Status.PUBLISHED).count(),
            'pending_review': Article.objects.filter(status=Article.Status.PENDING_REVIEW).count(),
            'rewritten':      Article.objects.filter(rewrite_status=Article.RewriteStatus.APPROVED).count(),
            'rewrite_pending': Article.objects.filter(rewrite_status__in=[
                Article.RewriteStatus.PENDING, Article.RewriteStatus.PROCESSING,
            ]).count(),
        }
        return super().changelist_view(request, extra_context=extra_context)

    # --- actions ---

    def approve(self, request, queryset):
        updated = queryset.update(status=Article.Status.PUBLISHED)
        self.message_user(request, f"{updated} artículo(s) publicado(s).", messages.SUCCESS)
    approve.short_description = 'Aprobar → Publicado'

    def reject(self, request, queryset):
        updated = queryset.update(status=Article.Status.REJECTED)
        self.message_user(request, f"{updated} artículo(s) rechazado(s).", messages.WARNING)
    reject.short_description = 'Rechazar artículos'

    def queue_rewrite(self, request, queryset):
        from tasks.rewrite import rewrite_article
        count = 0
        for article in queryset:
            Article.objects.filter(pk=article.pk).update(rewrite_status=Article.RewriteStatus.PENDING)
            rewrite_article.delay(article.id)
            count += 1
        self.message_user(request, f"{count} reescritura(s) encolada(s).", messages.SUCCESS)
    queue_rewrite.short_description = 'Encolar reescritura'

    def pin_1h(self, request, queryset):
        from django.utils import timezone
        from datetime import timedelta
        until = timezone.now() + timedelta(minutes=60)
        for i, article in enumerate(queryset.order_by('id'), start=1):
            Article.objects.filter(pk=article.pk).update(pin_order=i, pinned_until=until)
        self.message_user(request, f"{queryset.count()} artículo(s) fijado(s) por 60 min.", messages.SUCCESS)
    pin_1h.short_description = 'Fijar 60 min (pin automático)'

    def pin_custom(self, request, queryset):
        from django.utils import timezone
        for i, article in enumerate(queryset.order_by('id'), start=1):
            Article.objects.filter(pk=article.pk).update(pin_order=i, pinned_until=None)
        self.message_user(request, f"{queryset.count()} artículo(s) fijado(s) permanentemente.", messages.SUCCESS)
    pin_custom.short_description = 'Fijar permanentemente'

    def unpin(self, request, queryset):
        queryset.update(pin_order=None, pinned_until=None)
        self.message_user(request, f"{queryset.count()} artículo(s) desanclado(s).", messages.SUCCESS)
    unpin.short_description = 'Desanclar artículos'

    def approve_rewrite(self, request, queryset):
        updated = queryset.filter(
            rewrite_status=Article.RewriteStatus.FAILED
        ).update(rewrite_status=Article.RewriteStatus.APPROVED, rewrite_verified=True)
        self.message_user(request, f"{updated} reescritura(s) aprobada(s) manualmente.", messages.SUCCESS)
    approve_rewrite.short_description = 'Aprobar reescritura manualmente'
