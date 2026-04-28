from django.contrib import admin, messages
from django.utils.html import format_html
from unfold.admin import ModelAdmin
from .models import Source, Proxy


@admin.register(Source)
class SourceAdmin(ModelAdmin):
    list_display = ['name', 'country_flag', 'topics_display', 'active', 'rewrite_enabled', 'scrape_interval', 'last_scraped_at', 'discovery_note']
    list_filter = ['active', 'rewrite_enabled', 'topics', 'country']
    search_fields = ['name', 'url', 'discovery_note']
    readonly_fields = ['last_scraped_at', 'created_at']
    filter_horizontal = ['topics']
    actions = ['activate_and_scrape', 'run_now', 'deactivate', 'stop_article_tasks']

    def topics_display(self, obj):
        return ', '.join(t.name for t in obj.topics.all()) or '—'
    topics_display.short_description = 'Topics'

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
