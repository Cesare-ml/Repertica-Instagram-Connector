import unittest
from datetime import datetime, timezone
from zoneinfo import ZoneInfo

from repertica_instagram.queueing import fixed_date_suggested, next_slot


class TestQueueSlots(unittest.TestCase):
    def test_date_bound_post_does_not_push_the_queue_past_christmas(self):
        tz = ZoneInfo('Europe/Rome')
        plans = [{'planned_at': f'2026-12-{day:02d}T{hour:02d}:00:00+01:00'}
                 for day in (10, 11, 12, 25) for hour in (9, 13, 19)]
        active = [{'publish_at': '2026-12-10T09:00:00+01:00', 'title': 'Arte', 'fixed_date': '0'},
                  {'publish_at': '2026-12-25T09:00:00+01:00', 'title': 'Merry Christmas', 'fixed_date': '1'}]
        slot = next_slot(plans, active, tz, datetime(2026, 12, 9, tzinfo=timezone.utc))
        self.assertEqual(slot.isoformat(), '2026-12-10T12:00:00+00:00')

    def test_no_invented_slot_when_calendar_is_full(self):
        tz = ZoneInfo('Europe/Rome')
        plans = [{'planned_at': '2026-12-10T09:00:00+01:00'}]
        active = [{'publish_at': plans[0]['planned_at'], 'title': '', 'fixed_date': '0'}]
        self.assertIsNone(next_slot(plans, active, tz, datetime(2026, 12, 9, tzinfo=timezone.utc)))

    def test_owner_can_override_a_holiday_suggestion(self):
        self.assertTrue(fixed_date_suggested('Merry Christmas'))
        self.assertTrue(fixed_date_suggested('', 'Pubblicalo l’11 dic'))
        self.assertFalse(fixed_date_suggested('Merry Christmas', tags={'fixed_date': '0'}))
