from django.contrib import admin, messages
from django.db.models import Count
from django.db.models.expressions import RawSQL
from django.utils import timezone
from django.utils.html import format_html
from unfold.admin import ModelAdmin
from .models import Source, Proxy


@admin.register(Source)
class SourceAdmin(ModelAdmin):
    list_display = ['name', 'country_flag', 'last_scrape_display', 'articles_display', 'topics_display', 'discovery_note']
    list_filter = ['active', 'rewrite_enabled', 'topics', 'country']
    search_fields = ['name', 'url', 'discovery_note']
    readonly_fields = ['last_scraped_at', 'created_at']
    filter_horizontal = ['topics']
    actions = ['activate_and_scrape', 'run_now', 'deactivate', 'stop_article_tasks']

    def get_queryset(self, request):
        qs = super().get_queryset(request)
        return qs.annotate(
            total_articles=Count('articles', distinct=True),
            last_scrape_articles=RawSQL(
                """(
                    SELECT COUNT(*) FROM articles_article a
                    WHERE a.source_id = sources_source.id
                    AND sources_source.last_scraped_at IS NOT NULL
                    AND a.scraped_at >= sources_source.last_scraped_at
                        - (sources_source.scrape_interval * interval '1 minute')
                )""",
                [],
            ),
        )

    def last_scrape_display(self, obj):
        if not obj.last_scraped_at:
            return '—'
        local_dt = timezone.localtime(obj.last_scraped_at)
        delta = timezone.now() - obj.last_scraped_at
        total_minutes = int(delta.total_seconds() // 60)
        if total_minutes < 60:
            elapsed = f'{total_minutes}m ago'
        else:
            h, m = divmod(total_minutes, 60)
            elapsed = f'{h}h {m}m ago'
        return format_html(
            '<span>{}<br><small style="opacity:.5;font-size:.75em">{}</small></span>',
            elapsed,
            local_dt.strftime('%d %b %H:%M'),
        )
    last_scrape_display.short_description = 'Last Scrape'
    last_scrape_display.admin_order_field = 'last_scraped_at'

    def articles_display(self, obj):
        last = getattr(obj, 'last_scrape_articles', 0) or 0
        total = getattr(obj, 'total_articles', 0) or 0
        return f'{last}/{total}'
    articles_display.short_description = 'Articles'
    articles_display.admin_order_field = 'total_articles'

    def topics_display(self, obj):
        return ', '.join(t.name for t in obj.topics.all()) or '—'
    topics_display.short_description = 'Topic'

    def activate_and_scrape(self, request, queryset):
        from tasks.scrape import scrape_source
        queryset.update(active=True)
        for source in queryset:
            scrape_source.delay(source.id)
        self.message_user(request, f"{queryset.count()} source(s) activated and scrape queued.", messages.SUCCESS)
    activate_and_scrape.short_description = 'Activate + scrape now'

    def country_flag(self, obj):
        from apps.topics.models import COUNTRY_CHOICES
        flags = {code: label.split(' ')[0] for code, label in COUNTRY_CHOICES}
        flag = flags.get(obj.country.upper() if obj.country else '', '🌍')
        return format_html('<span title="{}">{}</span>', obj.country or 'INT', flag)
    country_flag.short_description = 'País'

    def run_now(self, request, queryset):
        from tasks.scrape import scrape_source
        for source in queryset:
            scrape_source.delay(source.id)
        self.message_user(request, f"Scrape queued for {queryset.count()} source(s).", messages.SUCCESS)
    run_now.short_description = 'Run scrape now (async)'

    def deactivate(self, request, queryset):
        queryset.update(active=False)
    deactivate.short_description = 'Deactivate selected sources'

    def stop_article_tasks(self, request, queryset):
        from celery import current_app
        from apps.articles.models import Article

        # Purge all queued tasks (scrape, dedup, rewrite)
        current_app.control.purge()

        # Mark pending/processing rewrites as skipped so any in-flight workers bail early
        skipped = Article.objects.filter(
            source__in=queryset,
            rewrite_status__in=[Article.RewriteStatus.PENDING, Article.RewriteStatus.PROCESSING],
        ).update(rewrite_status=Article.RewriteStatus.SKIPPED)

        self.message_user(
            request,
            f'Todas las colas vaciadas. {skipped} artículo(s) marcados como omitidos.',
            messages.SUCCESS,
        )
    stop_article_tasks.short_description = 'Detener tareas de artículos (vaciar colas)'


@admin.register(Proxy)
class ProxyAdmin(ModelAdmin):
    list_display = ['address', 'protocol', 'active', 'fail_count', 'last_used_at']
    list_filter = ['active', 'protocol']
    search_fields = ['address']
    actions = ['reset_fail_count', 'deactivate']

    def reset_fail_count(self, request, queryset):
        queryset.update(fail_count=0, active=True)
    reset_fail_count.short_description = 'Reset fail count and reactivate'

    def deactivate(self, request, queryset):
        queryset.update(active=False)
    deactivate.short_description = 'Deactivate selected proxies'
