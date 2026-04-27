import json

from django.core.management.base import BaseCommand, CommandError
from apps.topics.models import Topic
from ontology import generator


class Command(BaseCommand):
    help = 'Generate or regenerate the ontology for a topic'

    def add_arguments(self, parser):
        parser.add_argument('topic_id', type=int, help='Topic ID')
        parser.add_argument('--force', action='store_true', help='Regenerate even if ontology already exists')

    def handle(self, *args, **options):
        try:
            topic = Topic.objects.get(pk=options['topic_id'])
        except Topic.DoesNotExist:
            raise CommandError(f"Topic {options['topic_id']} not found")

        if topic.ontology and not options['force']:
            self.stdout.write(self.style.WARNING(f"'{topic.name}' already has an ontology. Use --force to regenerate."))
            return

        self.stdout.write(f"Generating ontology for '{topic.name}'...")
        try:
            topic.ontology = generator.generate(topic.description)
            topic.save(update_fields=['ontology', 'updated_at'])
        except RuntimeError as exc:
            raise CommandError(str(exc))

        self.stdout.write(self.style.SUCCESS("Done."))
        self.stdout.write(json.dumps(topic.ontology, ensure_ascii=False, indent=2))
