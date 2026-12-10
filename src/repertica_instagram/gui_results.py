"""The app's Results screen: how each published post did, what kind of post does best, and what is still waiting.

Everything comes from the archive. The scheduled task reads Instagram's numbers at 1, 3, 7, 14 and 30 days after
publication (``Service.sync_insights``); this module only arranges them for the window and never talks to Meta.
The judging rule is the one in ``analytics``: shares, saves and new followers per person reached, compared at the
same age, not likes.
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta

from . import analytics

WAITING_LISTED = 30          # posts still without numbers named on screen; the others are only counted
FOLLOWER_POINTS = 90         # follower readings sent for the trend (one a day: about three months)
SYNC_FILE = 'insights-status.json'


class ResultsMixin:
    """``Bridge`` methods for the Results screen (see gui_bridge.py)."""

    def do_results(self, milestone: int | str = 'auto') -> dict:
        """Every published post compared at the same age. ``milestone`` is 'auto' or an age in hours."""
        if milestone != 'auto' and milestone not in analytics.MILESTONES:
            raise ValueError('Scegli un confronto fra: automatico, 1, 3, 7, 14 o 30 giorni')
        service = self.service
        posts = service._published_inputs()
        snapshots = {post['draft_id']: service.store.snapshots(post['draft_id']) for post in posts}
        tags = {post['draft_id']: service.store.tags_get(post['draft_id']) for post in posts}
        found = analytics.analyze(posts, snapshots, tags, service.tz, milestone)
        hours = found['milestone_hours']
        by_draft = {post['draft_id']: post for post in posts}
        rows = [{**self._result_head(by_draft[row['draft_id']]), **self._result_numbers(row)} for row in found['rows']]
        compared = {row['draft_id'] for row in rows}
        waiting = [self._result_waiting(post, snapshots[post['draft_id']], hours)
                   for post in posts if post['draft_id'] not in compared]
        # The next numbers to arrive first; posts Meta refused to give numbers for go last.
        waiting.sort(key=lambda item: (item['no_data'], item['compare_at']))
        groups = analytics.grouped(found['rows'])
        return {
            'milestone_hours': hours, 'requested': milestone,
            'provisional': bool(rows) and hours < analytics.DEFAULT_MILESTONE,
            'published': len(posts), 'posts': rows,
            'waiting': waiting[:WAITING_LISTED], 'waiting_total': len(waiting),
            'no_data_total': sum(1 for item in waiting if item['no_data']),
            'medians': found['medians'], 'groups': groups, 'signals': analytics.signals(groups),
            'followers': self._followers(), 'sync': self._insights_sync(),
            'instagram_ready': service.settings.meta_ready(),
        }

    # --- helpers ---------------------------------------------------------------------
    def _result_head(self, post: dict) -> dict:
        local = self.service._local(post['published_at'])
        return {'draft_id': post['draft_id'], 'key': post['key'], 'title': post['title'], 'published_at': local,
                'when': self._when(local), 'thumb': self._thumb(post['draft_id'], post['cover'])}

    @staticmethod
    def _result_numbers(row: dict) -> dict:
        return {'age_hours': row['age_hours'], 'late': row['late'], 'reach': row['base'], 'basis': row['basis'],
                'metrics': {key: value for key, value in row['metrics'].items() if isinstance(value, (int, float))},
                'viral_index': row['viral_index'], 'format': row['tags'].get('format'), 'slot': row['tags'].get('slot')}

    def _result_waiting(self, post: dict, readings: list[dict], hours: int) -> dict:
        """A published post without numbers at the compared age: when they should arrive, or that Meta gave none."""
        published = datetime.fromisoformat(post['published_at'])
        usable = [reading for reading in readings if analytics.has_data(reading)]

        def after(age: int) -> str:
            return self.service._local((published + timedelta(hours=age)).isoformat())

        return {**self._result_head(post), 'first_at': after(analytics.MILESTONES[0]), 'compare_at': after(hours),
                'has_numbers': bool(usable), 'no_data': bool(readings) and not usable}

    def _followers(self) -> list[dict]:
        found = [{'at': self.service._local(item['taken_at']), 'followers': item['followers']}
                 for item in self.service.store.account_snapshots() if isinstance(item['followers'], int)]
        return found[-FOLLOWER_POINTS:]

    def _insights_sync(self) -> dict | None:
        """How the last reading of Instagram's numbers went, as the scheduled task wrote it down."""
        try:
            status = json.loads((self.service.store.base / SYNC_FILE).read_text(encoding='utf-8'))
            error = status.get('error')
            return {'at': self.service._local(status['at']), 'ok': bool(status['ok']),
                    'error': str(error)[:300] if error else None}
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            return None
