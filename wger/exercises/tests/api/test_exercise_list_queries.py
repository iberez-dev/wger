# This file is part of wger Workout Manager.
# Licensed under the GNU Affero General Public License, version 3 or later.

# Standard Library
from unittest import mock

# Django
from django.db import connection
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

# wger
from wger.core.tests.api_base_test import ApiBaseTestCase
from wger.core.tests.base_testcase import BaseTestCase
from wger.exercises.api.views import ExerciseViewSet
from wger.exercises.models import Exercise


class ExerciseListQueriesTestCase(BaseTestCase, ApiBaseTestCase):
    def test_list_query_count_does_not_grow_with_page_size(self):
        url = reverse('exercise-list')
        self.client.get(url)  # Initialize middleware caches outside the measurement.
        for size in (1, 4):
            with self.subTest(size=size):
                with CaptureQueriesContext(connection) as queries:
                    response = self.client.get(url, {'limit': size})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(len(response.data['results']), size)
                # Count + exercise rows + one query per many-to-many relation.
                self.assertEqual(len(queries), 5)

    def test_prefetch_preserves_list_response(self):
        url = reverse('exercise-list')
        optimized = self.client.get(url, {'limit': 100}).json()
        with mock.patch.object(ExerciseViewSet, 'queryset', Exercise.with_translations.all()):
            original = self.client.get(url, {'limit': 100}).json()
        self.assertEqual(optimized, original)
