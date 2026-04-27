from django.db import models

COUNTRY_CHOICES = [
    ('AR', '🇦🇷 Argentina'),
    ('BO', '🇧🇴 Bolivia'),
    ('CL', '🇨🇱 Chile'),
    ('CO', '🇨🇴 Colombia'),
    ('CR', '🇨🇷 Costa Rica'),
    ('CU', '🇨🇺 Cuba'),
    ('DO', '🇩🇴 Rep. Dominicana'),
    ('EC', '🇪🇨 Ecuador'),
    ('ES', '🇪🇸 España'),
    ('GT', '🇬🇹 Guatemala'),
    ('HN', '🇭🇳 Honduras'),
    ('MX', '🇲🇽 México'),
    ('NI', '🇳🇮 Nicaragua'),
    ('PA', '🇵🇦 Panamá'),
    ('PE', '🇵🇪 Perú'),
    ('PR', '🇵🇷 Puerto Rico'),
    ('PY', '🇵🇾 Paraguay'),
    ('SV', '🇸🇻 El Salvador'),
    ('UY', '🇺🇾 Uruguay'),
    ('VE', '🇻🇪 Venezuela'),
    ('INT', '🌍 Internacional'),
]

COUNTRY_NAMES = {code: name.split(' ', 1)[1] for code, name in COUNTRY_CHOICES}
COUNTRY_ALIASES = {
    'AR': ['argentina', 'argentino', 'argentina', 'buenos aires', 'casa rosada', 'baires'],
    'MX': ['méxico', 'mexico', 'mexicano', 'ciudad de méxico', 'cdmx', 'palacio nacional'],
    'CO': ['colombia', 'colombiano', 'bogotá', 'bogota', 'casa de nariño'],
    'CL': ['chile', 'chileno', 'santiago', 'la moneda'],
    'PE': ['perú', 'peru', 'peruano', 'lima', 'palacio de gobierno'],
    'ES': ['españa', 'espana', 'español', 'madrid', 'moncloa', 'congreso'],
    'UY': ['uruguay', 'uruguayo', 'montevideo'],
    'VE': ['venezuela', 'venezolano', 'caracas'],
    'EC': ['ecuador', 'ecuatoriano', 'quito'],
    'BO': ['bolivia', 'boliviano', 'la paz'],
    'PY': ['paraguay', 'paraguayo', 'asunción'],
    'CU': ['cuba', 'cubano', 'la habana'],
    'DO': ['república dominicana', 'dominicano', 'santo domingo'],
    'GT': ['guatemala', 'guatemalteco'],
    'HN': ['honduras', 'hondureño', 'tegucigalpa'],
    'SV': ['el salvador', 'salvadoreño', 'san salvador'],
    'NI': ['nicaragua', 'nicaragüense', 'managua'],
    'CR': ['costa rica', 'costarricense', 'san josé'],
    'PA': ['panamá', 'panama', 'panameño'],
    'PR': ['puerto rico', 'puertorriqueño'],
}


class Topic(models.Model):
    class DiscoveryStatus(models.TextChoices):
        IDLE = 'idle', 'Inactivo'
        PENDING = 'pending', 'En cola…'
        GENERATING = 'generating', 'Generando ontología…'
        DISCOVERING = 'discovering', 'Descubriendo fuentes…'
        COMPLETED = 'completed', 'Completado'
        FAILED = 'failed', 'Error'

    name = models.CharField(max_length=200)
    description = models.TextField(help_text="Describe what news you want to track. The ontology will be generated from this.")
    ontology = models.JSONField(default=dict, blank=True)
    categories = models.JSONField(default=list, blank=True, help_text="Auto-generated taxonomy: list of {name, description, count}")
    taxonomy_refreshed_at = models.DateTimeField(null=True, blank=True)
    relevance_threshold = models.FloatField(default=0.5, help_text="Articles below this score go to the review queue (0-1)")
    active = models.BooleanField(default=True)

    # Geographic focus
    focus_country = models.CharField(
        max_length=3, blank=True,
        choices=COUNTRY_CHOICES,
        help_text="Primary country of interest. Domestic sources and articles score higher."
    )
    international_pct = models.IntegerField(
        default=30,
        help_text="% weight given to international articles (0=block, 100=treat equally, default 30)"
    )

    discovery_status = models.CharField(
        max_length=20, choices=DiscoveryStatus.choices, default=DiscoveryStatus.IDLE,
    )
    discovery_error = models.TextField(blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return self.name

    class Meta:
        ordering = ['name']
