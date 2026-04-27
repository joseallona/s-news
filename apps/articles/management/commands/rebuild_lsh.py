from django.core.management.base import BaseCommand
from dedup import minhash


class Command(BaseCommand):
    help = 'Rebuild the MinHash LSH index in Redis from stored article signatures'

    def handle(self, *args, **options):
        self.stdout.write("Rebuilding MinHash LSH index from DB...")
        count = minhash.rebuild_from_db()
        self.stdout.write(self.style.SUCCESS(f"Done. Inserted {count} articles into LSH index."))
