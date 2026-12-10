from django.core.management.base import BaseCommand

from config import storage


class Command(BaseCommand):
    help = "Create the private files bucket in MinIO if it doesn't exist yet."

    def handle(self, *args, **options):
        created = storage.ensure_bucket()
        self.stdout.write("Bucket created." if created else "Bucket already exists.")
