from celery import shared_task

from . import schedules


@shared_task
def fill_collection_days() -> int:
    """Nightly: keep every region's collection days generated DAYS_AHEAD ahead, so a
    new week becomes bookable each night. Only adds days; see regions.schedules."""
    return schedules.fill_all_regions()
