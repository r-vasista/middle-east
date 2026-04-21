from django.core.management.base import BaseCommand
from django.db import transaction
from post_management.models import Tag, NewsPost


class Command(BaseCommand):
    help = "Deduplicate tags by case-insensitive name (handles M2M safely)"

    def handle(self, *args, **options):
        self.stdout.write(self.style.WARNING("Starting tag deduplication..."))

        tags = Tag.objects.all()
        normalized_map = {}

        # Step 1: Group by normalized name
        for tag in tags:
            normalized_name = tag.name.strip().casefold()

            if normalized_name not in normalized_map:
                normalized_map[normalized_name] = []
            normalized_map[normalized_name].append(tag)

        total_deleted = 0
        total_conflicts_removed = 0

        through_model = NewsPost.tags.through

        with transaction.atomic():
            for name, duplicates in normalized_map.items():
                if len(duplicates) <= 1:
                    continue

                # Sort → keep lowest ID
                duplicates.sort(key=lambda x: x.id)
                keep_tag = duplicates[0]
                remove_tags = duplicates[1:]

                self.stdout.write(
                    f"\nDuplicate group: {name}\n"
                    f"Keeping: {keep_tag.id} ({keep_tag.name})\n"
                    f"Merging & deleting: {[t.id for t in remove_tags]}"
                )

                for dup in remove_tags:
                    self.stdout.write(f"Merging tag {dup.id} → {keep_tag.id}")

                    # STEP 1: Find conflicts (same newspost already has keep_tag)
                    conflicts = through_model.objects.filter(
                        tag_id=dup.id,
                        newspost_id__in=through_model.objects.filter(tag_id=keep_tag.id)
                                                            .values_list('newspost_id', flat=True)
                    )

                    conflict_count = conflicts.count()

                    # STEP 2: Delete conflicts FIRST
                    if conflict_count > 0:
                        conflicts.delete()
                        total_conflicts_removed += conflict_count
                        self.stdout.write(f"Removed {conflict_count} conflicting M2M rows")

                    # STEP 3: Update remaining relations
                    updated_count = through_model.objects.filter(tag_id=dup.id).update(tag_id=keep_tag.id)
                    self.stdout.write(f"Updated {updated_count} relations")

                    # STEP 4: Delete duplicate tag
                    dup.delete()
                    total_deleted += 1

                # STEP 5: Normalize final name
                keep_tag.name = name
                keep_tag.save()

        self.stdout.write(
            self.style.SUCCESS(
                f"\nDeduplication complete.\n"
                f"Removed {total_deleted} duplicate tags\n"
                f"Removed {total_conflicts_removed} M2M conflicts"
            )
        )