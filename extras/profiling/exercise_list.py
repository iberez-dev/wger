"""Profile the exercise list using an isolated Django test database.

Run from the repository root with its Python environment:
python extras/profiling/exercise_list.py --output PATH --label before
Use --compare-baseline after optimizing to verify identical API responses.
"""

# Django must be initialized before importing model-dependent modules below.
# ruff: noqa: E402

import argparse
import cProfile
import io
import json
import os
from pathlib import Path
import platform
import pstats
import statistics
import sys
import time
from unittest import mock


ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
os.environ['DJANGO_SETTINGS_MODULE'] = 'settings.ci'

import django

django.setup()

from django.core.cache import cache
from django.db import connection
from django.test.runner import DiscoverRunner
from django.test.utils import CaptureQueriesContext
from django.urls import reverse

from rest_framework.test import APITestCase

from wger.core.tests.base_testcase import BaseTestCase
from wger.exercises.api.views import ExerciseViewSet
from wger.exercises.models import Exercise, Translation


parser = argparse.ArgumentParser(description=__doc__)
parser.add_argument('--output', type=Path, required=True)
parser.add_argument('--label', required=True)
parser.add_argument('--compare-baseline', action='store_true')
args = parser.parse_args()
args.output.mkdir(parents=True, exist_ok=True)


class ExerciseListBenchmark(BaseTestCase, APITestCase):
    def test_profile(self):
        # Mixed empty, single and multiple relations. Preparation is not timed.
        category_id = Exercise.objects.first().category_id
        language_id = Translation.objects.first().language_id
        exercises = Exercise.objects.bulk_create(
            [Exercise(category_id=category_id) for _ in range(100)]
        )
        Translation.objects.bulk_create(
            [
                Translation(exercise=ex, language_id=language_id, name=f'Benchmark {i}')
                for i, ex in enumerate(exercises)
            ]
        )
        for i, ex in enumerate(exercises):
            ids = ([], [1], [1, 2])[i % 3]
            ex.equipment.set(ids)
            ex.muscles.set(ids)
            ex.muscles_secondary.set(ids)

        url = reverse('exercise-list')

        def request(size):
            response = self.client.get(url, {'limit': size, 'ordering': '-id'})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(len(response.json()['results']), size)
            return response.json()

        results = []
        for size in (10, 50, 100):
            cache.clear()
            request(size)  # Warm imports/URL routing; the endpoint itself is not cached.
            with CaptureQueriesContext(connection) as queries:
                payload = request(size)
            captured_queries = list(queries.captured_queries)
            relation_queries = [
                query
                for query in captured_queries
                if any(
                    field in query['sql'] for field in ('exercise_equipment', 'exercise_muscles')
                )
            ]
            samples = []
            baseline_samples = []
            for repeat in range(15):
                # Alternate order to reduce timing drift in paired comparisons.
                order = ('current', 'baseline') if repeat % 2 else ('baseline', 'current')
                for variant in order:
                    if variant == 'baseline':
                        if not args.compare_baseline:
                            continue
                        with mock.patch.object(
                            ExerciseViewSet, 'queryset', Exercise.with_translations.all()
                        ):
                            start = time.perf_counter()
                            original = request(size)
                            baseline_samples.append((time.perf_counter() - start) * 1000)
                        self.assertEqual(original, payload)
                    else:
                        start = time.perf_counter()
                        current = request(size)
                        samples.append((time.perf_counter() - start) * 1000)
                        self.assertEqual(current, payload)

            profiler = cProfile.Profile()
            profiler.runcall(request, size)
            profiler.dump_stats(str(args.output / f'{args.label}-{size}.prof'))
            stream = io.StringIO()
            pstats.Stats(profiler, stream=stream).strip_dirs().sort_stats('cumulative').print_stats(
                35
            )
            (args.output / f'{args.label}-{size}-profile.txt').write_text(
                stream.getvalue(), encoding='utf-8'
            )
            (args.output / f'{args.label}-{size}-sql.json').write_text(
                json.dumps(captured_queries, indent=2), encoding='utf-8'
            )
            results.append(
                {
                    'page_size': size,
                    'queries': len(captured_queries),
                    'relation_queries': len(relation_queries),
                    'samples_ms': samples,
                    'median_ms': statistics.median(samples),
                    'baseline_samples_ms': baseline_samples,
                    'baseline_median_ms': statistics.median(baseline_samples)
                    if baseline_samples
                    else None,
                    'response_equal_to_baseline': True if args.compare_baseline else None,
                }
            )
        report = {
            'label': args.label,
            'python': platform.python_version(),
            'django': django.get_version(),
            'database': connection.vendor,
            'repeats': 15,
            'scope': 'Local Django test client GET + JSON decoding; no network or browser',
            'results': results,
        }
        (args.output / f'{args.label}.json').write_text(
            json.dumps(report, indent=2), encoding='utf-8'
        )
        print(json.dumps(report, indent=2))


if __name__ == '__main__':
    failures = DiscoverRunner(verbosity=1, interactive=False).run_tests(
        ['__main__.ExerciseListBenchmark']
    )
    raise SystemExit(bool(failures))
