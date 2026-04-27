from django.contrib import admin, messages
from django.utils.html import format_html
from unfold.admin import ModelAdmin, TabularInline

from ontology import generator
from .models import Topic
from .forms import TopicAdminForm


class SourceInline(TabularInline):
    model = None  # assigned in get_inlines
    extra = 0
    fields = ['name', 'url', 'active', 'scrape_interval', 'last_scraped_at']
    readonly_fields = ['last_scraped_at']
    show_change_link = True
    verbose_name = 'Fuente'
    verbose_name_plural = 'Fuentes descubiertas'
    help_texts = {'scrape_interval': 'Frecuencia de scraping en minutos (ej. 60 = cada hora, 1440 = una vez al día)'}

    def get_queryset(self, request):
        return super().get_queryset(request).order_by('active', 'name')


@admin.register(Topic)
class TopicAdmin(ModelAdmin):
    form = TopicAdminForm
    list_display = ['name', 'focus_country', 'international_pct', 'active', 'relevance_threshold', 'discovery_status_badge', 'source_count', 'article_count', 'created_at']
    list_filter = ['active', 'discovery_status', 'focus_country']
    search_fields = ['name', 'description']
    readonly_fields = ['discovery_banner', 'created_at', 'updated_at']
    fields = [
        'name', 'description', 'active', 'relevance_threshold',
        'focus_country', 'international_pct',
        'discovery_banner',
        'core_terms', 'entities', 'related_concepts', 'exclusion_terms',
        'created_at', 'updated_at',
    ]
    actions = ['generate_ontology', 'discover_sources', 'regenerate_taxonomy']

    def get_inlines(self, request, obj):
        if obj is None:
            return []
        from apps.sources.models import Source
        SourceInline.model = Source
        return [SourceInline]

    # --- list display ---

    def discovery_status_badge(self, obj):
        cfg = {
            Topic.DiscoveryStatus.IDLE:        ('#757575', '—'),
            Topic.DiscoveryStatus.PENDING:      ('#1565c0', '⏳ En cola…'),
            Topic.DiscoveryStatus.GENERATING:   ('#1565c0', '⚙️ Generando ontología…'),
            Topic.DiscoveryStatus.DISCOVERING:  ('#1565c0', '🔍 Descubriendo fuentes…'),
            Topic.DiscoveryStatus.COMPLETED:    ('#2e7d32', '✅ Completado'),
            Topic.DiscoveryStatus.FAILED:       ('#c62828', '❌ Error'),
        }
        color, label = cfg.get(obj.discovery_status, ('#000', obj.discovery_status))
        return format_html('<span style="color:{};font-weight:bold">{}</span>', color, label)
    discovery_status_badge.short_description = 'Estado'

    def source_count(self, obj):
        return obj.sources.count()
    source_count.short_description = 'Fuentes'

    def article_count(self, obj):
        return obj.articles.count()
    article_count.short_description = 'Artículos'

    # --- detail view ---

    def discovery_banner(self, obj):
        in_progress = obj.discovery_status in (
            Topic.DiscoveryStatus.PENDING,
            Topic.DiscoveryStatus.GENERATING,
            Topic.DiscoveryStatus.DISCOVERING,
        )

        status_labels = {
            Topic.DiscoveryStatus.IDLE:        ('grey',   '—'),
            Topic.DiscoveryStatus.PENDING:      ('blue',   '⏳ Tarea en cola — el worker la procesará en breve…'),
            Topic.DiscoveryStatus.GENERATING:   ('blue',   '⚙️  Generando ontología con Qwen2.5…'),
            Topic.DiscoveryStatus.DISCOVERING:  ('blue',   '🔍 Descubriendo fuentes relevantes…'),
            Topic.DiscoveryStatus.COMPLETED:    ('green',  f'✅ Completado — {obj.sources.count()} fuente(s) encontrada(s). Revísalas abajo y activa las que desees.'),
            Topic.DiscoveryStatus.FAILED:       ('red',    f'❌ Error: {obj.discovery_error or "desconocido"}'),
        }

        bg = {'blue': '#e3f2fd', 'green': '#e8f5e9', 'red': '#ffebee', 'grey': '#f5f5f5'}
        border = {'blue': '#1565c0', 'green': '#2e7d32', 'red': '#c62828', 'grey': '#bbb'}

        color, text = status_labels.get(obj.discovery_status, ('grey', obj.discovery_status))

        auto_refresh = ''
        if in_progress:
            auto_refresh = '<script>setTimeout(() => location.reload(), 5000);</script>'

        return format_html(
            '{}<div style="padding:10px 14px;background:{};border-left:4px solid {};'
            'border-radius:3px;font-size:13px">{}</div>',
            format_html(auto_refresh),
            bg[color], border[color], text,
        )
    discovery_banner.short_description = 'Estado del descubrimiento'

    def save_model(self, request, obj, form, change):
        weights = (obj.ontology or {}).get('relevance_weights', {
            'core_terms': 1.0, 'entities': 0.7, 'related_concepts': 0.4,
        })
        obj.ontology = {
            'core_terms':        form.cleaned_data.get('core_terms', []),
            'entities':          form.cleaned_data.get('entities', []),
            'related_concepts':  form.cleaned_data.get('related_concepts', []),
            'exclusion_terms':   form.cleaned_data.get('exclusion_terms', []),
            'relevance_weights': weights,
        }
        super().save_model(request, obj, form, change)

    # --- actions ---

    def generate_ontology(self, request, queryset):
        for topic in queryset:
            try:
                topic.ontology = generator.generate(topic.description)
                topic.discovery_status = Topic.DiscoveryStatus.COMPLETED
                topic.save(update_fields=['ontology', 'discovery_status', 'updated_at'])
                self.message_user(request, f"Ontología generada para '{topic.name}'.", messages.SUCCESS)
            except RuntimeError as exc:
                self.message_user(request, f"Error en '{topic.name}': {exc}", messages.ERROR)
    generate_ontology.short_description = 'Generar ontología manualmente'

    def discover_sources(self, request, queryset):
        from tasks.discover import generate_ontology_and_discover
        for topic in queryset:
            Topic.objects.filter(pk=topic.pk).update(
                discovery_status=Topic.DiscoveryStatus.PENDING,
                discovery_error='',
            )
            generate_ontology_and_discover.delay(topic.id)
            self.message_user(
                request,
                f"Descubrimiento encolado para '{topic.name}'. La página se actualizará automáticamente.",
                messages.SUCCESS,
            )
    discover_sources.short_description = 'Redescubrir fuentes (async)'

    def regenerate_taxonomy(self, request, queryset):
        from tasks.categorize import generate_topic_taxonomy
        for topic in queryset:
            generate_topic_taxonomy.delay(topic.id)
            self.message_user(
                request,
                f"Regeneración de categorías encolada para '{topic.name}'.",
                messages.SUCCESS,
            )
    regenerate_taxonomy.short_description = 'Regenerar categorías (async)'
